"""Title ladders -- the catalogue, the per-kind rules, the per-game credit.

An upgradeable title: you buy the first rung of a ladder (an ordinary shop
title), wear it, and every RANKED GAME you finish while a rung of that ladder
is worn can count toward the next rung. What a game counts for depends on the
ladder's KIND (``KIND_THRESHOLDS``): one per game, one per win, one per loss,
the play gold that game paid, one per 1v1 game with a card of the ladder's
family in the build, one per 1v1 win meeting a playstyle condition, or the
best run of consecutive 1v1 wins. Cross a threshold and the next rung is
granted, owned for ever, and auto-equipped.

Every ladder has exactly five tiers: tier 1 is the entry rung (bought), tiers
2-5 are earned (granted only). The names, the kinds and the thresholds are
the approved proposal for board row 29 (its v2); the
one name that differs is recorded on the Grinder ladder below.

Four pieces live here:

  * ``LADDERS`` -- the whole catalogue as data. Migration 365 is GENERATED
    from this structure and ``backend/tests/test_title_ladders.py`` re-derives
    the migration's rows from it, so the table and this file cannot drift
    apart silently.
  * the pure rules -- ``tier_for_games``, ``rungs_at_tier``, ``next_rung``,
    ``game_row_1v1`` and the ``meets_*`` conditions -- which take numbers and
    rows and return numbers, no database, no clock.
  * ``record_completed_games`` -- the hook the three ranked game-reporting
    paths call once per GAME.
  * the ``GET /api/v1/players/{steam_id}/title-ladders`` read route.

HOW PRODUCTION REACHES THIS MODULE. In three places, and no others:

  1. THE HOOK. main.py calls ``record_completed_games`` once in each of the
     three ranked game-reporting paths -- ``submit_match`` (1v1),
     ``_settle_team_report`` (2v2) and ``submit_ffa_match`` (FFA) -- each call
     inside a savepoint of its own, so a failed credit is logged as
     ``[LADDER-CREDIT] ... dropped`` and never costs the report. The
     reference_id is the GAME's id at all three: the 1v1 ``matches`` row,
     the 2v2 ``team_matches`` row and the FFA match id. The after-the-fact
     2v2 settlement (``_complete_team_series_with_ratings``) completes no
     game and is not hooked; 1v2 (``submit_ovt_match``) reports unrated and
     is not hooked. ``backend/tests/test_title_ladders.py`` asserts the set
     per mode, each call's reference expression, and that main.py holds
     exactly those three calls.
  2. THE ROUTER. main.py includes the ``router`` defined below exactly once, so
     ``GET /api/v1/players/{steam_id}/title-ladders`` is served. Its 404 for
     an unknown account carries ``NO_ACCOUNT_MARKER`` so the client can tell
     that 404 from an unmounted route and say so.
  3. THE CARVE-OUT. ``main`` reads ``NOT_AUTO_OWNED_SKUS`` to take the earned
     rungs and the two retired titles out of the shop-owner exemption, on the
     ``/shop/items`` listing and on the set-active ownership check.

WHAT IS NOT HERE. No mail. ``record_completed_games`` prints one ``[LADDER]``
line and RETURNS one event per rung-up; no caller reads the event today. No
client rendering: rung
names are ``shop_items`` rows like every other title.
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from models import Player, PlayerItem, ShopItem
from read_gate import ReadGateRoute

# Verified reads: the GET route here carries the read gate (read_gate.py).
router = APIRouter(tags=["Titles"], route_class=ReadGateRoute)

# The read route's own 404 carries this in its detail so the client can tell
# "this account has no ladder yet" from "this server has no such route". Both
# are 404 with a JSON body, and the only other difference is wording. Never put
# it in anything a player reads: the whole value of a probe is that nothing
# else has a reason to touch it (#306).
NO_ACCOUNT_MARKER = "ladder_no_account"


# -- The hidden pool ---------------------------------------------------
#
# Rungs above the first are granted by progress and must not be buyable. The
# repo has exactly one mechanism for "granted only, still equippable by its
# owner": `shop_items.rotation_pool = 'achievement'`. `/shop/items` appends an
# item of this pool that the requesting steam_id owns (so the Shop tab can
# render its Set Active button) and the purchase endpoint 403s the pool by
# name. main.py knows the string 'achievement' and no other, which is why a
# rung reuses it rather than a new 'ladder' pool (a new name would be matched
# by neither gate). If a 'ladder' pool is ever introduced, both main.py sites
# move together with this constant.
HIDDEN_POOL = "achievement"

# The first rung sits in the ORDINARY POOL and is on sale. A new entry sku
# costs ENTRY_PRICE; an existing shop title that becomes a ladder's first rung
# keeps the price its buyers paid (the proposal names no prices).
ENTRY_POOL = None
ENTRY_PRICE = 1000

TIERS = (1, 2, 3, 4, 5)

# Rarity for a NEW rung, climbing the shop's palette (no 'mythic' exists).
# An existing shop title keeps the rarity it was sold with.
TIER_RARITY = {1: "rare", 2: "rare", 3: "epic", 4: "epic", 5: "legendary"}


# -- Kinds: what one game counts for, and the thresholds ---------------
#
# Cumulative count needed for each tier, tier 1 first (always 0: it is the
# rung you buy). WHERE A THRESHOLD ACTUALLY LIVES: here AND in the
# ``title_ladders.threshold`` column. The granting path and the GET read THIS
# table, so a change means editing here, regenerating 365's rows and
# redeploying; the column exists so the schedule can be read out of the
# database on its own, not as the source of truth.
KIND_THRESHOLDS = {
    "games":     (0, 15, 40, 100, 200),    # ranked games worn, any mode
    "wins":      (0, 8, 20, 50, 100),      # ranked wins worn, any mode
    "losses":    (0, 8, 20, 50, 100),      # ranked losses worn, any mode
    "gold":      (0, 500, 1500, 3000, 6000),   # play gold of ranked games worn
    "card":      (0, 10, 25, 60, 120),     # ranked 1v1 games worn, family card in the build
    "sniper":    (0, 3, 8, 18, 35),        # ranked 1v1 wins, hit rate >= 30 pct over >= 40 shots
    "berserker": (0, 3, 8, 20, 40),        # ranked 1v1 wins 5-0
    "blitz":     (0, 3, 8, 16, 30),        # ranked 1v1 wins in 210 s or less
    "phoenix":   (0, 2, 4, 8, 15),         # ranked 1v1 wins after trailing by 5 points
    "specter":   (0, 2, 5, 10, 20),        # ranked 1v1 wins conceding 2 points or fewer
    "streak":    (0, 5, 8, 12, 20),        # best run of consecutive ranked 1v1 wins
}

# The unit a ladder's count is in, for the client's "12 / 15 <unit>".
KIND_UNIT = {
    "games": "games", "wins": "wins", "losses": "losses", "gold": "gold",
    "card": "games", "sniper": "wins", "berserker": "wins", "blitz": "wins",
    "phoenix": "wins", "specter": "wins", "streak": "streak",
}

# Kinds measured on a ranked 1v1 game's own row. A 2v2 or FFA game is claimed
# but counts nothing for them: the stats they read exist only on the 1v1
# `matches` row.
ONE_V_ONE_KINDS = frozenset({"card", "sniper", "berserker", "blitz", "phoenix",
                             "specter", "streak"})

# The per-kind condition text, shown in the client's dropdown and used as the
# shop description of every rung this file creates. English source strings:
# the client renders them through I18n.Tr (section 5 of the build notes lists
# them). "Wear it" is the rule for every ladder: progress is credited only to
# the ladder whose rung is equipped when the game is reported.
KIND_CONDITION = {
    "games": "Wear it and play ranked games",
    "wins": "Wear it and win ranked games",
    "losses": "Wear it and lose ranked games",
    "gold": "Wear it and earn gold from ranked play",
    "sniper": "Wear it and win ranked 1v1 with 30% accuracy over 40+ shots",
    "berserker": "Wear it and win ranked 1v1 games 5-0",
    "blitz": "Wear it and win ranked 1v1 games in 3:30 or less",
    "phoenix": "Wear it and win ranked 1v1 after trailing by 5 points",
    "specter": "Wear it and win ranked 1v1 conceding 2 points or fewer",
    "streak": "Wear it and win ranked 1v1 games in a row",
}

# Gold that counts for a "gold" ladder: what ranked PLAY pays for THIS game,
# never bets, refunds, boosters, grants or purchases. The hook does not look
# it up: each of the three game-reporting callers already holds the amounts it
# credited to each player for the game it is recording and passes their sum
# as the row's `play_gold` -- the xp gold, the level reward, the series result
# (1v1, 2v2) or the placement (FFA), and the achievement gold newly paid
# while recording that game (main._ladder_achievement_gold). A 1v1 game's
# achievement gold paid after the claim, by the post-commit rating pass, is
# added once per source by record_late_play_gold (round 3 finding 1). So the
# hook's work per player is fixed by the catalogue, not by the player's
# ledger history (round 2, findings 3 and 9).
PLAY_GOLD_KEY = "play_gold"


def play_gold_of(row) -> int:
    """The row's play gold for this game, as a non-negative int. A row without
    it (a caller that pays no play gold) counts 0."""
    try:
        return max(0, int((row or {}).get(PLAY_GOLD_KEY) or 0))
    except (TypeError, ValueError):
        return 0


# -- Building the catalogue ---------------------------------------------

def _rung(line, tier, spec, *, kind, color, condition):
    """One catalogue entry. `spec` is a tier name (a NEW rung, sku
    title_ladder_<line>_<tier>) or a dict naming an EXISTING shop title: its
    sku, the name it now carries, and the rarity, colour, description and
    price it already has on the shop row (an existing sku's row is renamed and
    re-pooled, never re-priced at tier 1 or re-coloured)."""
    if isinstance(spec, str):
        spec = {"name": spec}
    existing = "sku" in spec
    sku = spec.get("sku") or f"title_ladder_{line}_{tier}"
    if tier == 1:
        price = spec.get("price", ENTRY_PRICE)
    else:
        price = 0
    return {
        "line": line,
        "tier": tier,
        "sku": sku,
        "name": spec["name"],
        "description": spec.get("description", condition),
        "threshold": KIND_THRESHOLDS[kind][tier - 1],
        "rarity": spec.get("rarity", TIER_RARITY[tier]),
        "preview_color": spec.get("color", color),
        "price": price,
        "rotation_pool": ENTRY_POOL if tier == 1 else HIDDEN_POOL,
        "existing": existing,
    }


def _ladder(line, display, group, kind, color, specs, *, family=None, condition=None):
    """specs: exactly five, tier 1 first."""
    assert len(specs) == len(TIERS), line
    cond = condition or KIND_CONDITION[kind]
    return {
        "line": line,
        "display": display,
        "group": group,
        "kind": kind,
        "unit": KIND_UNIT[kind],
        "modes": "1v1" if kind in ONE_V_ONE_KINDS else "any",
        "condition": cond,
        "family": tuple(family or ()),
        "rungs": [_rung(line, t, s, kind=kind, color=color, condition=cond)
                  for t, s in zip(TIERS, specs)],
    }


def _x(sku, name, rarity, color, description, price=None):
    """An existing shop title, with the values its live row carries."""
    d = {"sku": sku, "name": name, "rarity": rarity, "color": color,
         "description": description}
    if price is not None:
        d["price"] = price
    return d


def _animal(line, display, names, colors):
    """An animal ladder. Its five skus are the existing title_ladder_<line>_<n>
    rows (migration 331), renamed in place; nobody holds any of them."""
    return _ladder(line, display, "animal", "games", colors[0],
                   [{"name": n, "color": c} for n, c in zip(names, colors)])


def _card(line, display, family, names, color, entry):
    """A card ladder: ranked 1v1 games worn with any card of the family."""
    cond = "Wear it and play ranked 1v1 with " + _or_list(family)
    return _ladder(line, display, "card", "card", color, [entry] + list(names[1:]),
                   family=family, condition=cond)


def _or_list(names):
    names = list(names)
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]


def _numeral(line, sku, base, price, color, description):
    """A pronoun title climbing I to V like the rank titles."""
    numerals = ("I", "II", "III", "IV", "V")
    specs = [_x(sku, f"{base} {numerals[0]}", "common", color, description, price)]
    specs += [f"{base} {n}" for n in numerals[1:]]
    return _ladder(line, base, "numeral", "games", color, specs)


# -- The catalogue ------------------------------------------------------
#
# A rename is NOT just an UPDATE of ``shop_items.name``: the names below are
# also what the upgrade event, ``next_names`` and the GET response return, so
# a database-only rename leaves this module reporting the old name. Group
# order (animal, card, playstyle, shop, numeral) is the order the read route
# answers in.
LADDERS = [
    # Animal (proposal: "Animal ladders"); colours are the 331 rows' own.
    _animal("rat", "Rat", ["Baby Mouse", "Mouse", "Rat", "Rat Lord", "CAPYBARA"],
            ["#9AA0A6", "#B6BDC6", "#A88CE0", "#E0B33A", "#FFE066"]),
    _animal("cat", "Cat", ["Stray", "Prowler", "Alley King", "Sabertooth", "Sekhmet"],
            ["#F2C1A0", "#E8A87C", "#C97B4A", "#B25E2E", "#E5A83B"]),
    _animal("dog", "Dog", ["Pup", "Dog", "Hound", "Hellhound", "Cerberus"],
            ["#C7A87B", "#B08D5A", "#98703C", "#D4913A", "#E9AE45"]),
    _animal("turtle", "Turtle", ["Hatchling", "Turtle", "Snapper", "Leatherback", "World Turtle"],
            ["#8FBF9F", "#6FA882", "#4E8C66", "#3F7A57", "#6BC49A"]),
    _animal("rabbit", "Rabbit", ["Bunny", "Rabbit", "Jackrabbit", "Jackalope", "Moon Rabbit"],
            ["#F3C6D6", "#E3A0BC", "#CE7A9E", "#B85C86", "#C79BF0"]),
    _animal("bear", "Bear", ["Cub", "Bear", "Grizzly", "Kodiak", "Ursa Major"],
            ["#C59A6B", "#A87A4E", "#8A5C35", "#6F4526", "#D9A85C"]),
    _animal("eagle", "Eagle", ["Eaglet", "Eagle", "Golden Eagle", "Roc", "Thunderbird"],
            ["#D9CBA3", "#BFA96B", "#D4AF37", "#9FC6E8", "#7FA9FF"]),
    _animal("shark", "Shark", ["Shark Pup", "Reef Shark", "Great White", "Megalodon", "Leviathan"],
            ["#A9C6D6", "#7FA8BF", "#5B88A3", "#416B87", "#2F5570"]),

    # Card (one effect family each; any family card qualifies, decision 2).
    _card("tracker", "Tracker", ("Homing", "Target Bounce", "Remote"),
          ["Homing User", "Target Bouncer", "Remote Killer", "Elite Tracker", "No Escape"], "#FF6677",
          _x("title_tracker", "Homing User", "rare", "#FF6677", "Homing main", 2000)),
    _card("poisoner", "Poisoner", ("Poison", "Toxic Cloud", "Decay"),
          ["Poison", "Toxic Cloud", "Decay", "Plague Doctor", "Pestilence"], "#66CC44",
          _x("title_poisoner", "Poison", "rare", "#66CC44", "Poison main", 1500)),
    _card("windup", "Windup", ("Wind Up", "Quick Shot", "Fastball", "Steady Shot"),
          ["Wind Up", "Quick Shot", "Fastball", "Steady Shot", "Railgun"], "#AA66FF",
          _x("title_windup", "Wind Up", "rare", "#AA66FF", "Windup main", 1500)),
    _card("reloader", "Reloader", ("Quick Reload", "Refresh", "Scavenger", "Tactical Reload"),
          ["Quick Reload", "Refresh", "Scavenger", "Tactical", "Bottomless"], "#99CCDD",
          _x("title_reloader", "Quick Reload", "rare", "#99CCDD", "Quick Reload main", 1500)),
    _ladder("colossus", "Colossus", "card", "card", "#FFCC33", [
        _x("title_huge", "Huge", "rare", "#FFCC33", "Huge main", 1500),
        "Brawler",
        _x("title_tank", "Tank", "rare", "#88AA88", "Eats damage"),
        "Pristine",
        "Colossus",
    ], family=("Huge", "Brawler", "Tank", "Pristine Perseverance", "Defender"),
        condition="Wear it and play ranked 1v1 with "
                  + _or_list(("Huge", "Brawler", "Tank", "Pristine Perseverance", "Defender"))),
    _card("hasty", "Hasty", ("Fast Forward", "Chase", "Sneaky", "Thruster"),
          ["Fast Forward", "Chase", "Sneaky", "Thruster", "Lightspeed"], "#FF6633",
          _x("title_hasty", "Fast Forward", "rare", "#FF6633", "Fast Forward main", 1500)),
    _ladder("bounce", "Bounce", "card", "card", "#66CCEE", [
        _x("title_bouncy", "Bouncy", "rare", "#66CCEE", "Bouncy main", 1500),
        _x("title_bouncer", "Bouncer", "rare", "#BBDD44", "Target Bounce main"),
        "Ricochet",
        "Mayhem",
        "Trick Shot",
    ], family=("Bouncy", "Ricochet", "Mayhem", "Trickster"),
        condition="Wear it and play ranked 1v1 with "
                  + _or_list(("Bouncy", "Ricochet", "Mayhem", "Trickster"))),
    _card("healer", "Healer", ("Healing Field", "Leech", "Lifestealer", "Parasite"),
          ["Healing Field", "Leech", "Lifestealer", "Parasite", "Immortal"], "#44DD99",
          _x("title_healer", "Healing Field", "rare", "#44DD99", "Healing Field main", 2000)),
    _card("echo", "Echo", ("Echo", "Empower", "Shockwave", "Supernova"),
          ["Echo", "Empower", "Shockwave", "Supernova", "Big Bang"], "#88FFCC",
          _x("title_echo", "Echo", "rare", "#88FFCC", "Echo main", 2000)),

    # Playstyle (ranked 1v1 only; Pacifist stays single, decision 4). The
    # existing title carries the tier-2 name (tier 3 for Apex), so its owners
    # land there; tier 1 is a new entry rung.
    _ladder("sniper", "Sniper", "playstyle", "sniper", "#88CCFF", [
        "Marksman",
        _x("title_sniper", "Sniper", "rare", "#88CCFF", "Precision shooter"),
        "Sharpshooter", "Deadeye", "Headhunter"]),
    _ladder("berserker", "Berserker", "playstyle", "berserker", "#FF3333", [
        "Bruiser",
        _x("title_berserker", "Berserker", "rare", "#FF3333", "Pure aggression"),
        "Rampage", "Bloodbath", "Warlord"]),
    _ladder("blitz", "Blitz", "playstyle", "blitz", "#FFEE33", [
        "Rush",
        _x("title_blitz", "Blitz", "rare", "#FFEE33", "Fast finisher"),
        "Lightning", "Speedrunner", "Warp Speed"]),
    _ladder("phoenix", "Phoenix", "playstyle", "phoenix", "#FF8833", [
        "Ember",
        _x("title_phoenix", "Phoenix", "epic", "#FF8833", "Reborn after defeat"),
        "Rebirth", "From the Ashes", "Undying"]),
    _ladder("specter", "Specter", "playstyle", "specter", "#AABBFF", [
        "Shade",
        _x("title_specter", "Specter", "epic", "#AABBFF", "Hard to hit"),
        "Phantom", "Wraith", "Untouchable"]),
    _ladder("apex", "Apex", "playstyle", "streak", "#FFAA00", [
        "Contender", "Predator",
        _x("title_apex", "Apex", "epic", "#FFAA00", "Top of the food chain"),
        "Alpha", "Undefeated"]),

    # Shop titles that become ladders.
    _ladder("clown", "Clown", "shop", "games", "#FF6688", [
        _x("title_clown", "Clown", "common", "#FF6688", "Honk honk.", 800),
        "Jester", "Harlequin", "Ringmaster", "The Joker"]),
    _ladder("idiot", "Idiot", "shop", "losses", "#DDAA33", [
        _x("title_idiot", "Idiot", "uncommon", "#DDAA33", "Self-awareness is a virtue.", 1000),
        "Moron", "Buffoon", "Village Idiot", "Idiot Savant"]),
    _ladder("grandma", "Grandma", "shop", "games", "#FF66EE", [
        _x("title_grandma", "Grandma", "uncommon", "#FF66EE", "Wise beyond your years.", 1000),
        "Nana", "Great-Grandma", "Ancestor", "Ancient One"]),
    _ladder("decent", "Decent", "shop", "wins", "#88CC44", [
        _x("title_decent", "Decent", "uncommon", "#88CC44", "Not great. Not terrible.", 1000),
        "Fine", "Pretty Good", "Actually Good", "Too Good"]),
    # title_gold_rush (named Royal by 022, 0 holders) carries the tier-2 name
    # the proposal gives, "Gold Rush"; tier 1 is a new entry rung.
    _ladder("gold_rush", "Gold Rush", "shop", "gold", "#FFD94D", [
        "Prospector",
        _x("title_gold_rush", "Gold Rush", "legendary", "#FFD94D",
           "Worn by those who climbed the mountain."),
        "Forty-Niner", "Tycoon", "Midas"]),
    # Grinder: the five existing titles, owners landing on the tier they own.
    # Tier 1 stays "Noobie", NOT the proposal's "Beginner": migration 105
    # renamed title_beginner per Sid because "Beginner" is an Elo rank tier
    # name and a wearer looked like a player at that rank (bug #49). Recorded
    # as a deviation in the build notes for Sid.
    _ladder("grinder", "Grinder", "shop", "games", "#AAAAAA", [
        _x("title_beginner", "Noobie", "common", "#AAAAAA", "Everyone starts somewhere.", 500),
        _x("title_regular", "Regular", "common", "#FFFFFF", "You show up."),
        _x("title_active", "Active", "common", "#44CC88", "More ranked than not."),
        _x("title_sweaty", "Sweaty", "rare", "#FFCC33", "Sweat is just XP in liquid form."),
        _x("title_tryhard", "Tryhard", "rare", "#FF9933", "Trying, hard."),
    ]),

    # Numeral ladders: the pronoun titles climb I to V.
    _numeral("pronoun_he", "title_pronoun_he", "He/him", 100, "#EEEEEE", "Pronoun title."),
    _numeral("pronoun_she", "title_pronoun_she", "She/her", 100, "#EEEEEE", "Pronoun title."),
    _numeral("pronoun_they", "title_pronoun_they", "They/them", 100, "#EEEEEE", "Pronoun title."),
]

GROUPS = ("animal", "card", "playstyle", "shop", "numeral")

# The titles the proposal removes. Their buyers are refunded by migration 366,
# their shop rows are retired (catalog_ready FALSE), and the shop-owner
# exemption must not cover them either, or an exempt account could still
# equip one by sku.
RETIRED_SKUS = frozenset({"title_voidshot", "title_regicide"})

# Skus 331 created that this catalogue no longer has: rat's two tier-4 rungs
# and every line's tier 6. Migration 365 deletes them after proving nobody
# holds one.
DROPPED_SKUS = ("title_ladder_rat_4_king", "title_ladder_rat_4_queen",
                "title_ladder_cat_6", "title_ladder_dog_6", "title_ladder_turtle_6",
                "title_ladder_rabbit_6", "title_ladder_bear_6", "title_ladder_eagle_6",
                "title_ladder_shark_6")


# -- Derived indexes ----------------------------------------------------

LINES = {ld["line"]: ld for ld in LADDERS}
ALL_RUNGS = [r for ld in LADDERS for r in ld["rungs"]]
SKU_TO_RUNG = {r["sku"]: r for r in ALL_RUNGS}
ALL_SKUS = tuple(r["sku"] for r in ALL_RUNGS)
ENTRY_SKUS = tuple(r["sku"] for r in ALL_RUNGS if r["tier"] == 1)
# The rungs above the first. EARNED, never bought and never auto-owned:
# `main._is_shop_owner` treats its accounts as owning every cosmetic, which is
# wrong for a progression rung -- an account that holds every rung by fiat has
# no ladder left, and wearing "Leviathan" stops meaning "200 ranked games".
GRANTED_ONLY_SKUS = frozenset(r["sku"] for r in ALL_RUNGS if r["tier"] > 1)
# What main's shop-owner exemption must never cover: the earned rungs and the
# retired titles. main.py reads this one set on every surface that asks.
NOT_AUTO_OWNED_SKUS = GRANTED_ONLY_SKUS | RETIRED_SKUS


def ladder_count() -> int:
    """How many ladders this build serves -- the /health `title_ladders` word."""
    return len(LADDERS)


def max_tier(line: str) -> int:
    """Highest tier defined for a line (5 for every ladder)."""
    return max(r["tier"] for r in LINES[line]["rungs"])


def rungs_at_tier(line: str, tier: int) -> list:
    """Every rung at this tier (one per tier in this catalogue; a list so a
    shared tier would not need a new reader)."""
    return [r for r in LINES[line]["rungs"] if r["tier"] == tier]


def threshold(line: str, tier: int) -> int:
    rows = rungs_at_tier(line, tier)
    return rows[0]["threshold"] if rows else 0


def tier_for_games(line: str, games: int) -> int:
    """Highest tier whose threshold this count has reached (never below 1).
    `games` is the ladder's count in its own unit (games, wins, gold, ...)."""
    earned = 1
    for r in LINES[line]["rungs"]:
        if games >= r["threshold"] and r["tier"] > earned:
            earned = r["tier"]
    return earned


def next_rung(line: str, tier: int):
    """The (tier, threshold, names) after this one, or None at the top."""
    nxt = tier + 1
    rows = rungs_at_tier(line, nxt)
    if not rows:
        return None
    return {"tier": nxt, "threshold": rows[0]["threshold"],
            "names": [r["name"] for r in rows]}


def line_of_sku(sku):
    """Which ladder a sku belongs to, or None if it is not a rung."""
    r = SKU_TO_RUNG.get(sku or "")
    return r["line"] if r else None


# -- The per-game evaluator (pure) -------------------------------------
#
# One game row per player per game. `game_row_1v1` builds it from the 1v1
# `matches` row the report just inserted; 2v2 and FFA callers build the small
# row (`won`, `lost`, `play_gold`) themselves. Every condition below is a pure
# function of ONE row.

def _norm_card(name) -> str:
    return " ".join(str(name or "").split()).lower()


def parse_timeline(raw):
    """`point_timeline` -> [(a, b), ...] cumulative points, or None when it is
    absent or malformed (a malformed timeline answers no condition). Read
    under THE stream rule (sample_rule.sample_values): one "v2|" marker is
    stripped there and nowhere else (SR-CEIL5)."""
    from sample_rule import sample_values
    rows = sample_values(raw, 2)
    return [(a, b) for a, b in rows] if rows else None


def raw_points(pts):
    """[(a, b), ...] running POINTS SCORED per side, one per timeline token,
    or None when a token is not exactly one point.

    The timeline's values are not points scored: each is the side's
    `rounds_won * 2 + points in the current round` (models.Match), so the
    side that LOSES a round drops back to its rounds * 2 -- "5:1,4:2" is the
    second side scoring and taking the round. Every token is exactly one
    point: the scorer's value rises by one and the other side's holds or
    falls. A token that is not (both rise, neither rises, a jump of two) is
    malformed, and a malformed timeline answers no condition."""
    a = b = 0
    pa = pb = 0
    out = []
    for x, y in pts:
        da, db = x - pa, y - pb
        if da == 1 and db <= 0:
            a += 1
        elif db == 1 and da <= 0:
            b += 1
        else:
            return None
        pa, pb = x, y
        out.append((a, b))
    return out or None


def game_row_1v1(match, player_id, cards=()) -> dict:
    """The one-player view of a 1v1 game. `match` is the `matches` row (any
    object with its attributes); `cards` the canonical names of this player's
    picks in that game.

    The timeline is read ORIENTATION-FREE: the winning side is the side whose
    final value is larger, so no p1/p2 mapping can be wrong. Both timeline
    conditions are in POINTS SCORED (raw_points): `worst_deficit` is the most
    points the winner was ever behind by, `loser_points` how many points the
    loser scored in the whole game. A tied, absent or malformed timeline
    answers neither the comeback nor the conceded-points condition."""
    pid = str(player_id)
    is_p1 = str(match.player1_id) == pid
    me, opp = ("p1", "p2") if is_p1 else ("p2", "p1")
    winner = getattr(match, "winner_id", None)
    won = winner is not None and str(winner) == pid
    lost = winner is not None and not won
    duration = getattr(match, "duration_seconds", None)
    if duration is None:
        duration = getattr(match, "match_duration", None)
    worst_deficit = None
    loser_points = None
    pts = parse_timeline(getattr(match, "point_timeline", None))
    raw = raw_points(pts) if pts else None
    if raw:
        fa, fb = pts[-1]
        if fa != fb:
            w = 0 if fa > fb else 1
            loser_points = raw[-1][1 - w]
            worst_deficit = max([0] + [(b - a) if w == 0 else (a - b) for a, b in raw])
    return {
        "won": won,
        "lost": lost,
        "own_rounds": getattr(match, f"{me}_rounds_won", None),
        "opp_rounds": getattr(match, f"{opp}_rounds_won", None),
        "shots": getattr(match, f"{me}_bullets_fired", None),
        "hits": getattr(match, f"{me}_bullets_hit", None),
        "duration_s": duration,
        "worst_deficit": worst_deficit,
        "loser_points": loser_points,
        "cards": frozenset(_norm_card(c) for c in (cards or ()) if c),
    }


def meets_sniper(row) -> bool:
    shots = row.get("shots") or 0
    hits = row.get("hits") or 0
    return bool(row.get("won")) and shots >= 40 and hits * 100 >= 30 * shots


def meets_berserker(row) -> bool:
    """Exactly 5-0: a won game of five rounds to none. An accepted 4-0 or 1-0
    (a shorter game the report still carries) is not a sweep."""
    return (bool(row.get("won")) and row.get("own_rounds") == 5
            and row.get("opp_rounds") == 0)


def meets_blitz(row) -> bool:
    d = row.get("duration_s")
    return bool(row.get("won")) and d is not None and 0 < d <= 210


def meets_phoenix(row) -> bool:
    w = row.get("worst_deficit")
    return bool(row.get("won")) and w is not None and w >= 5


def meets_specter(row) -> bool:
    lp = row.get("loser_points")
    return bool(row.get("won")) and lp is not None and lp <= 2


def holds_family(row, family) -> bool:
    fam = {_norm_card(c) for c in family}
    return bool(fam & set(row.get("cards") or ()))


_CONDITIONS = {
    "sniper": meets_sniper, "berserker": meets_berserker, "blitz": meets_blitz,
    "phoenix": meets_phoenix, "specter": meets_specter,
}


def counted_delta(line: str, row) -> int:
    """What one claimed game adds to this ladder's count, for every kind but
    `gold` (the caller's play_gold scalar, play_gold_of) and `streak` (needs
    the stored run). Pure."""
    ld = LINES[line]
    kind = ld["kind"]
    row = row or {}
    if kind == "games":
        return 1
    if kind == "wins":
        return 1 if row.get("won") else 0
    if kind == "losses":
        return 1 if row.get("lost") else 0
    if kind == "card":
        return 1 if holds_family(row, ld["family"]) else 0
    if kind in _CONDITIONS:
        return 1 if _CONDITIONS[kind](row) else 0
    raise ValueError(f"counted_delta does not answer kind {kind!r}")


# -- The per-game hook -------------------------------------------------

# The Apex run (round 3 finding 2). `streak` is the current run of
# consecutive ranked 1v1 games each WON while an Apex rung is worn; `games`
# is the best run reached. The ORDER is the server's: the order in which this
# hook claims each (player, game) under the player's row lock, i.e. the order
# the server recorded the games. No client clock is read (a report's
# started_at is optional and unsigned). In that order a worn win extends the
# run and every other recorded ranked 1v1 outcome -- a loss, a game played
# wearing anything else or nothing -- ends it. There is no out-of-order case:
# the recorded order is the order. `streak_at` is the server's clock when the
# run was last written; nothing reads it for a decision.
APEX_LINE = "apex"


async def _held_tiers(db: AsyncSession, pid, line: str, worn_sku=None) -> list:
    """The tiers of `line` this player holds (player_items), with the worn
    rung's when `worn_sku` is a rung of the line. Reads only."""
    ld = LINES[line]
    held = [s for (s,) in (await db.execute(text(
        "SELECT si.sku FROM player_items pi "
        "  JOIN shop_items si ON si.id = pi.item_id "
        " WHERE pi.player_id = :pid AND si.sku = ANY(CAST(:skus AS text[]))"
    ), {"pid": pid, "skus": [r["sku"] for r in ld["rungs"]]})).all()]
    tiers = [SKU_TO_RUNG[s]["tier"] for s in held if s in SKU_TO_RUNG]
    if worn_sku is not None:
        tiers.append(SKU_TO_RUNG[worn_sku]["tier"])
    return tiers


async def record_completed_games(db: AsyncSession, player_ids, *, mode: str,
                                 reference_id: str, rows=None, late_of=None) -> list:
    """Credit one completed RANKED GAME to every listed player's worn ladder.
    Returns one event dict per rung-up (usually none).

    WHAT ONE CREDIT IS. One row of `title_ladder_credits`, keyed
    (player_id, reference_id), and every caller passes the GAME's id: a 1v1
    series of two games credits two. The CLAIM COMES FIRST: it is taken for
    every listed player, whatever they wear (line NULL when no ladder rung),
    before any ladder read or write, Apex included. Only the call that wins
    the insert does anything more, so a re-reported game, or the same game
    arriving twice, changes nothing -- whatever title is worn at the replay.
    `mode` is stored but is not part of the key.

    `rows` maps str(player_id) -> that player's game row: `won`, `lost`,
    `play_gold` (the play gold the caller credited this player for this game,
    see PLAY_GOLD_KEY) and, for 1v1, everything `game_row_1v1` reads. A 2v2 or FFA game
    is claimed but counts nothing for a 1v1-only kind (card, playstyle, Apex),
    and neither extends nor ends an Apex run.

    WHERE IT IS CALLED. Inside the reporting transaction, after the game row
    and its gold are written, before the commit, in a savepoint of its own.
    Its WRITE FOOTPRINT is four tables: `title_ladder_credits`,
    `title_ladder_progress`, `players.active_title_id` (the auto-equip) and
    `player_items` (every granted rung goes through `main._grant_title_item`).

    LATE PLAY GOLD (round 3 finding 1, `late_of`). A 1v1 game's post-commit
    rating pass can pay achievement gold (rating tier, Slayer, streak) after
    this hook claimed the game. record_late_play_gold passes that amount
    here with `late_of` = the game's id and `reference_id` = a supplement key
    of its own. The supplement counts only on the line of the game's OWN
    claim, and only when that line is a `gold` ladder; with no claim of the
    game it counts nothing. It is claimed like a game, so a replay of it
    changes nothing. It is not a game: it neither extends nor ends an Apex
    run. Its tier base is the highest rung of that line the player holds
    (with the worn rung when it is of that line); a player who holds none
    any more is credited nothing. A rung it crosses is granted, and
    auto-equipped only when the worn title is of that line.

    WHAT IT DOES NOT CHECK. It does not know whether the game was ranked. The
    caller does, and calls only from a ranked game.

    A FIRST PROGRESS ROW starts at the highest tier of this ladder the player
    holds (at least the worn rung's), with the count at that tier's
    threshold: an owner of an existing title that became a higher rung starts
    there, and no rung at or below one they hold is granted or auto-equipped
    by a later game.

    LOCKING. Players are processed in canonical `str(pid)` order and the only
    row lock taken is `FOR NO KEY UPDATE` on `players` -- the weakest mode that
    still conflicts with this function's own later write of
    `active_title_id` (#202). The progress row is an upsert (it may not exist
    yet, and a gate on a row that does not exist locks nothing, #203/#207).
    Counts move by a delta (#326); the Apex best run moves by GREATEST over
    the stored run inside the same statement. The row lock is also what
    ORDERS a player's games for the Apex run: two games of one player are
    claimed and consumed one after the other, in the order the server
    recorded them.
    """
    # Late import: `main` imports THIS module at its own module level (to
    # mount `router` and to read NOT_AUTO_OWNED_SKUS), so a module-level
    # `from main import ...` here would be an import cycle.
    from main import _grant_title_item

    # The two Apex statements are defined HERE, not at module level: every
    # statement that writes a ladder table lives in this function
    # (test_the_ladder_tables_have_no_writer_but_the_hook). Neither takes a
    # time from the caller: the order is the order of the claims.
    # Both keep the run they end as the best run. A void's recount can raise
    # `streak` above `games` and pays nothing: the rung that this run earned
    # is paid below, at this game or at the next one played on an Apex rung.
    # Without a recount the run is never above the best run.
    _APEX_WORN_SQL = (
        "INSERT INTO title_ladder_progress (player_id, line, games, tier, streak, streak_at) "
        "VALUES (:pid, :line, "
        "        GREATEST(CAST(:base AS integer), CASE WHEN CAST(:won AS boolean) THEN 1 ELSE 0 END), "
        "        CAST(:wt AS integer), CASE WHEN CAST(:won AS boolean) THEN 1 ELSE 0 END, NOW()) "
        "ON CONFLICT (player_id, line) DO UPDATE "
        "   SET streak = CASE WHEN CAST(:won AS boolean) THEN title_ladder_progress.streak + 1 "
        "                     ELSE 0 END, "
        "       games = GREATEST(title_ladder_progress.games, "
        "                        title_ladder_progress.streak "
        "                        + CASE WHEN CAST(:won AS boolean) THEN 1 ELSE 0 END), "
        "       streak_at = NOW(), "
        "       tier = GREATEST(title_ladder_progress.tier, CAST(:wt AS integer)), "
        "       updated_at = NOW() "
        "RETURNING games, tier")
    # A claimed ranked 1v1 game that is not played wearing an Apex rung: the
    # run ends (a no-op for a player with no Apex row or no run).
    _APEX_BREAK_SQL = (
        "UPDATE title_ladder_progress "
        "   SET streak = 0, streak_at = NOW(), updated_at = NOW(), "
        "       games = GREATEST(title_ladder_progress.games, "
        "                        title_ladder_progress.streak) "
        " WHERE player_id = :pid AND line = :line AND streak <> 0")

    rows = {str(k): v for k, v in (rows or {}).items()}
    events = []
    for pid in sorted(player_ids, key=lambda p: str(p)):
        row = (await db.execute(text(
            "SELECT p.active_title_id, si.sku "
            "  FROM players p "
            "  LEFT JOIN shop_items si ON si.id = p.active_title_id "
            " WHERE p.id = :pid "
            "   FOR NO KEY UPDATE OF p"
        ), {"pid": pid})).first()
        if row is None:
            continue
        worn_line = line_of_sku(row[1])
        line = worn_line
        game = rows.get(str(pid)) or {}
        if late_of is not None:
            # A late supplement counts on the line of the game's own claim,
            # and only on a gold ladder (round 3 finding 1).
            orig = (await db.execute(text(
                "SELECT line FROM title_ladder_credits "
                " WHERE player_id = :pid AND reference_id = :ref"
            ), {"pid": pid, "ref": str(late_of)})).first()
            if orig is None or orig[0] not in LINES or LINES[orig[0]]["kind"] != "gold":
                continue   # the game was not claimed on a gold ladder: nothing to add
            line = orig[0]

        # VOID-COUNTERS-1 (B3): what this claim adds to its count ladder, worked
        # out BEFORE the claim and stored WITH it (title_ladder_credits.delta),
        # so that a later void takes back exactly that much (void_recount_ladders)
        # and the credit row is written once (#1215). 0 = counts nothing;
        # NULL = an Apex claim (a run, not a count). The held-rung read is a
        # read of player_items, no ladder table: the claim still comes before
        # any ladder read or write.
        held_tiers = None
        if line is None:
            claim_delta = 0
        elif LINES[line]["kind"] == "streak":
            claim_delta = None
        elif LINES[line]["kind"] in ONE_V_ONE_KINDS and mode != "1v1":
            claim_delta = 0
        else:
            claim_delta = max(0, int(play_gold_of(game) if LINES[line]["kind"] == "gold"
                                     else counted_delta(line, game)))
            held_tiers = await _held_tiers(db, pid, line, row[1] if worn_line == line else None)
            if not held_tiers:
                claim_delta = 0   # a late supplement for a player holding no rung of the line

        # THE CLAIM, FIRST (round 3 finding 2): every participant of every
        # ranked game, worn or not, any title or none, before any Apex read
        # or write. A replay of a claimed game stops here, whatever is worn.
        # credited_at is read here, after the player's row lock: the column's
        # own NOW() is the transaction's start, before a wait for that lock.
        claimed = (await db.execute(text(
            "INSERT INTO title_ladder_credits (player_id, reference_id, line, mode, delta, credited_at) "
            "VALUES (:pid, :ref, :line, :mode, CAST(:delta AS integer), clock_timestamp()) "
            "ON CONFLICT (player_id, reference_id) DO NOTHING "
            "RETURNING 1"
        ), {"pid": pid, "ref": str(reference_id), "line": line, "mode": mode,
            "delta": claim_delta})).first()
        if claimed is None:
            continue   # this game was already claimed for this player

        if late_of is None and mode == "1v1" and (line is None or LINES[line]["kind"] != "streak"):
            # A claimed ranked 1v1 game played wearing anything but an Apex
            # rung ends the run, in the order the server recorded it.
            await db.execute(text(_APEX_BREAK_SQL), {"pid": pid, "line": APEX_LINE})
        if line is None:
            continue   # claimed; not wearing a ladder rung: nothing to credit
        ld = LINES[line]
        kind = ld["kind"]
        if kind in ONE_V_ONE_KINDS and mode != "1v1":
            continue   # claimed; measured on the 1v1 row only: counts nothing

        # The tier a first progress row starts at: the highest rung of this
        # ladder the player HOLDS (the read route reports the same number),
        # never below the one being worn when it is of this ladder (it always
        # is, but for a late supplement).
        tiers = held_tiers if held_tiers is not None else await _held_tiers(
            db, pid, line, row[1] if worn_line == line else None)
        if not tiers:
            continue   # a late supplement for a player holding no rung of the line now
        worn_tier = max(tiers)
        base = threshold(line, worn_tier)

        if kind == "streak":
            # One statement consumes this game in the order it was claimed: a
            # worn win extends the run, anything else ends it. The best run
            # (`games`) only rises. A game that is not a win raises it only to
            # a run that a recount joined, and that run is paid here.
            won = bool(game.get("won"))
            res = (await db.execute(text(_APEX_WORN_SQL), {
                "pid": pid, "line": line, "base": base, "wt": worn_tier,
                "won": won})).one()
        else:
            # The amount stored with the claim (gold: the caller's per-game
            # scalar; any other count kind: counted_delta), so the count and
            # the stored delta cannot differ.
            delta = claim_delta
            if delta <= 0:
                continue   # claimed, counts nothing: the game is spent for this player
            res = (await db.execute(text(
                "INSERT INTO title_ladder_progress (player_id, line, games, tier) "
                "VALUES (:pid, :line, CAST(:base AS integer) + CAST(:d AS integer), CAST(:wt AS integer)) "
                "ON CONFLICT (player_id, line) DO UPDATE "
                "   SET games = title_ladder_progress.games + CAST(:d AS integer), "
                "       tier = GREATEST(title_ladder_progress.tier, CAST(:wt AS integer)), "
                "       updated_at = NOW() "
                "RETURNING games, tier"
            ), {"pid": pid, "line": line, "base": base, "d": delta, "wt": worn_tier})).one()

        games, tier_before = res
        earned = tier_for_games(line, games)
        if earned <= tier_before:
            continue

        # Grant every rung CROSSED, not just the top one. A hole in the middle
        # of a ladder is not repairable by playing on -- the player is already
        # past that threshold for ever.
        granted = []
        reached = tier_before
        for t in range(tier_before + 1, earned + 1):
            missing = []
            for r in rungs_at_tier(line, t):
                if await _grant_title_item(db, pid, r["sku"]):
                    granted.append(r["sku"])
                else:
                    missing.append(r["sku"])
            if missing:
                # STOP at the last tier actually held; the count keeps
                # climbing and the next credited game retries (#276).
                print(f"[LADDER] {line} tier {t} NOT granted to {pid}: "
                      f"{missing} absent from shop_items. Holding at tier "
                      f"{reached}; the next credited game retries.")
                break
            reached = t

        if reached == tier_before:
            continue   # nothing landed: no tier write, no equip, no event
        earned = reached

        await db.execute(text(
            "UPDATE title_ladder_progress SET tier = GREATEST(tier, :t), updated_at = NOW() "
            " WHERE player_id = :pid AND line = :line"
        ), {"t": earned, "pid": pid, "line": line})

        # Auto-equip the new top rung. `row[1]` was read under the FOR NO KEY
        # UPDATE this transaction still holds, and it was a rung of `line`
        # (a late supplement for a player now wearing another line grants
        # the rung and leaves the worn title alone).
        top = rungs_at_tier(line, earned)
        equipped_sku = None
        if top and worn_line == line:
            equipped_sku = top[0]["sku"]
            await db.execute(text(
                "UPDATE players SET active_title_id = si.id "
                "  FROM shop_items si "
                " WHERE si.sku = :sku AND players.id = :pid"
            ), {"sku": equipped_sku, "pid": pid})

        # The log's one line for a rung that was reached: all three callers
        # drop the events. Printed in the report's own transaction, so a
        # report that is undone later has left the line as well.
        print(f"[LADDER] {line} tier {tier_before} -> {earned} for {pid} at "
              f"{games}: granted {granted}, "
              f"{'now wearing ' + equipped_sku if equipped_sku else 'the worn title kept'}")
        events.append({
            "player_id": str(pid),
            "line": line,
            "line_display": ld["display"],
            "games": games,
            "from_tier": tier_before,
            "to_tier": earned,
            "from_name": (rungs_at_tier(line, tier_before) or [{}])[0].get("name"),
            "to_name": top[0]["name"] if top else None,
            "granted_skus": granted,
            "equipped_sku": equipped_sku,
        })
    return events


# -- A void's recount of the ladders (VOID-COUNTERS-1, B1 (3) and (4)) --

# The kinds whose past delta (a claim made before title_ladder_credits.delta
# existed) is known from the game row alone. A card, playstyle or gold claim
# on a 1v1 game made before the column carries no recoverable amount: the
# recount leaves it and counts it (`unknown`; the staff answers repeat it, and
# migration 443 leaves and prints the same ones). A new claim stores its delta.
_PAST_DELTA_KINDS = ("games", "wins", "losses")

# A credit's reference as an id: NULL when it is no uuid as the server writes
# one. The credit is turned, never the table's id: `m.id::text = reference_id`
# can use no key and reads the whole table at every recount, once per player.
# The CASE keeps the cast from a reference of another shape. The statements
# below stay ONE literal each: the streak census reads a statement by it.
_UUID_FORM = "'^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$'"
_REF_AS_ID = ("CASE WHEN c.reference_id ~ " + _UUID_FORM + " THEN CAST(c.reference_id AS uuid) END")
_GAME_REF_AS_ID = ("CASE WHEN split_part(c.reference_id, '#', 1) ~ " + _UUID_FORM
                   + " THEN CAST(split_part(c.reference_id, '#', 1) AS uuid) END")


async def void_recount_ladders(db: AsyncSession, player_ids) -> dict:
    """Put the ladder state of the listed players right after a void, inside
    the void's own transaction, after the void has stamped invalidated_at and
    flushed. Called only by main._void_recount; the second writer of the
    ladder tables besides record_completed_games, and it never grants.

    APEX (B1 (3)). `streak` becomes the walk over the player's claimed ranked
    1v1 games in claim order (credited_at DESC, reference_id DESC), VALID games
    only: a win worn on an Apex rung extends the run, any other claimed game
    ends it. `games` (the best run) and `tier` are never written, so nothing
    is lowered; a run that the walk raises grants nothing here. The hook pays
    its rung once, at the player's next ranked 1v1 game on an Apex rung, won
    or lost; a game played wearing anything else ends the run and keeps it as
    the best run until then.

    COUNT LADDERS (B1 (4)). Every credit of the player whose game (or, for
    claims made before per-game ids, whose series) is voided and whose delta
    is not yet 0 is taken back once: `games` = GREATEST(0, games - delta),
    `tier` never written, then the credit's delta is set to 0, which makes a
    second recount a no-op. A delta of NULL (a claim made before the column)
    is worked out from the game row for the games / wins / losses kinds and is
    0 for a 1v1-only kind claimed on another mode; any other NULL is left as it
    is and counted in `unknown`. A late play gold supplement of a voided 1v1
    game (late_reference: "<game>#late-<source>") is taken back with the game.

    LOCKS. The caller holds every listed player's row FOR NO KEY UPDATE (or
    stronger) in submit_match's order. Players are taken in str(pid) order and
    each player's progress rows in line order; no row of anyone else is read
    for update (#204)."""
    out = {"apex_rows": 0, "count_rows": 0, "credits_spent": 0, "unknown": 0}
    for pid in sorted({str(p) for p in player_ids}):
        # (3) The Apex run, walked again over valid claimed 1v1 games.
        run = (await db.execute(text(
            "WITH w AS ("
            "  SELECT COALESCE(c.line = :apex AND m.winner_id = CAST(:pid AS uuid), false) AS ext,"
            "         ROW_NUMBER() OVER (ORDER BY c.credited_at DESC, c.reference_id DESC) AS rn"
            "    FROM title_ladder_credits c"
            f"    JOIN matches m ON m.id = {_REF_AS_ID}"
            "   WHERE c.player_id = CAST(:pid AS uuid) AND c.mode = '1v1'"
            "     AND m.invalidated_at IS NULL"
            ") SELECT COALESCE(MIN(rn) FILTER (WHERE NOT ext) - 1, COUNT(*)) FROM w"
        ), {"pid": pid, "apex": APEX_LINE})).scalar() or 0
        if (await db.execute(text(
            "UPDATE title_ladder_progress SET streak = CAST(:run AS integer),"
            "       streak_at = NOW(), updated_at = NOW()"
            " WHERE player_id = CAST(:pid AS uuid) AND line = :apex"
            "   AND streak IS DISTINCT FROM CAST(:run AS integer)"
            " RETURNING 1"
        ), {"pid": pid, "apex": APEX_LINE, "run": int(run)})).first() is not None:
            out["apex_rows"] += 1

        # (4) The count ladders, through the stored delta.
        credits = (await db.execute(text(
            "SELECT c.reference_id, c.line, c.mode, c.delta,"
            "       COALESCE(m.winner_id = CAST(:pid AS uuid),"
            "                tm.winner_team = CASE WHEN CAST(:pid AS uuid) IN (tm.t1a_id, tm.t1b_id) THEN 1 ELSE 2 END,"
            "                rs.winner_id = CAST(:pid AS uuid),"
            "                ts.winner_team = CASE WHEN CAST(:pid AS uuid) IN (ts.t1a_id, ts.t1b_id) THEN 1 ELSE 2 END,"
            "                false) AS won,"
            # `lost`: no IS NOT NULL test in an arm. It answers false, not
            # NULL, where the table has no row, and ends the COALESCE there.
            "       COALESCE(m.winner_id <> CAST(:pid AS uuid),"
            "                tm.winner_team"
            "                    <> CASE WHEN CAST(:pid AS uuid) IN (tm.t1a_id, tm.t1b_id) THEN 1 ELSE 2 END,"
            "                rs.winner_id <> CAST(:pid AS uuid),"
            "                ts.winner_team"
            "                    <> CASE WHEN CAST(:pid AS uuid) IN (ts.t1a_id, ts.t1b_id) THEN 1 ELSE 2 END,"
            "                false) AS lost"
            "  FROM title_ladder_credits c"
            f"  LEFT JOIN matches m ON m.id = {_GAME_REF_AS_ID}"
            f"  LEFT JOIN team_matches tm ON tm.id = {_REF_AS_ID}"
            f"  LEFT JOIN ranked_series rs ON rs.id = {_REF_AS_ID}"
            f"  LEFT JOIN team_series ts ON ts.id = {_REF_AS_ID}"
            " WHERE c.player_id = CAST(:pid AS uuid)"
            "   AND c.line IS NOT NULL"
            "   AND c.delta IS DISTINCT FROM 0"
            "   AND (m.invalidated_at IS NOT NULL OR tm.invalidated_at IS NOT NULL"
            "        OR rs.invalidated_at IS NOT NULL OR ts.invalidated_at IS NOT NULL)"
            " ORDER BY c.line, c.reference_id"
        ), {"pid": pid})).all()
        take = {}    # line -> the sum to take back: one UPDATE per progress row (#1215)
        spent = []   # the credits whose delta becomes 0
        for ref, line, mode, stored, won, lost in credits:
            kind = (LINES.get(line) or {}).get("kind")
            if kind is None or kind == "streak":
                continue   # not a count ladder (Apex is walked above)
            if stored is not None:
                d = int(stored)
            elif kind in ONE_V_ONE_KINDS and mode != "1v1":
                d = 0
            elif kind in _PAST_DELTA_KINDS:
                d = 1 if kind == "games" else int(bool(won if kind == "wins" else lost))
            else:
                out["unknown"] += 1
                print(f"[VOID-RECOUNT] {line} credit {ref} of {pid}: no stored delta and "
                      f"kind {kind!r} has none to work out; left as it is")
                continue
            if d > 0:
                take[line] = take.get(line, 0) + d
                # The amount is kept nowhere else once the credit is spent.
                print(f"[VOID-RECOUNT] {line} credit {ref} of {pid}: {d} taken back")
            spent.append(ref)
        for line in sorted(take):
            if (await db.execute(text(
                "UPDATE title_ladder_progress"
                "   SET games = GREATEST(0, games - CAST(:d AS integer)), updated_at = NOW()"
                " WHERE player_id = CAST(:pid AS uuid) AND line = :line"
                " RETURNING 1"
            ), {"pid": pid, "line": line, "d": take[line]})).first() is not None:
                out["count_rows"] += 1
        for ref in spent:
            await db.execute(text(
                "UPDATE title_ladder_credits SET delta = 0"
                " WHERE player_id = CAST(:pid AS uuid) AND reference_id = :ref"
            ), {"pid": pid, "ref": ref})
            out["credits_spent"] += 1
    return out


# -- Late 1v1 play gold (round 3 finding 1) ----------------------------

# The hook's own implementation, bound once: the late supplement is not one
# of the three per-mode game sites, so a test that replaces the module's
# `record_completed_games` to observe those sites does not see it.
_RECORD_GAME = record_completed_games
LATE_SOURCES = ("rating", "slayer", "streak")


def late_reference(game_ref, source) -> str:
    """The supplement key of one late payout source for one game."""
    if source not in LATE_SOURCES:
        raise ValueError(f"late play gold source {source!r}")
    return f"{game_ref}#late-{source}"


async def record_late_play_gold(db: AsyncSession, player_id, *, game_ref,
                                source: str, amount: int) -> list:
    """Add achievement gold that a ranked 1v1 game's post-commit rating pass
    paid AFTER the game was claimed (`source`: rating tier, Slayer or streak)
    to that game's Gold Rush count, once per (player, game, source). Runs
    inside the caller's transaction; the caller commits it with the payout.
    See record_completed_games, LATE PLAY GOLD."""
    if int(amount or 0) <= 0:
        return []
    return await _RECORD_GAME(
        db, [player_id], mode="1v1", reference_id=late_reference(game_ref, source),
        rows={str(player_id): {PLAY_GOLD_KEY: int(amount)}}, late_of=str(game_ref))


# -- The build word main.py derives from the hook ---------------------

_HOOK_NAME = record_completed_games.__name__


def hooked_site_count(functions) -> int:
    """How many of `functions` load the name record_completed_games in their
    own compiled code (a call does; a comment or a docstring does not).
    main.py binds its /health `ladder_hook` word to this."""
    return sum(1 for fn in functions if _HOOK_NAME in fn.__code__.co_names)


# -- The read route -----------------------------------------------------

@router.get("/api/v1/players/{steam_id}/title-ladders")
async def get_title_ladders(steam_id: str, db: AsyncSession = Depends(get_db)):
    """Every ladder, what this player owns on it, and how far to the next
    rung. Pure read -- safe on the read replica.

    THE ANSWER'S SHAPE IS APPEND-ONLY. The client parses it with depth-aware
    manual string splitting (ApiClient.ParseTitleLadders); every key an older
    client reads keeps its name, object and meaning. Appended in the title
    ladders build: per ladder `group`, `kind`, `unit`, `modes`, `condition`,
    `streak`; per rung `reached`. `games` is the ladder's count in its own
    `unit`.

    Unknown steam_id is a 404 rather than an empty board.

    That 404 carries ``NO_ACCOUNT_MARKER`` because the client has to tell it
    apart from the 404 a server WITHOUT this route answers, and the two are
    otherwise the same status with the same JSON shape. Telling them apart by
    the wording beside them -- "Player not found" versus FastAPI's stock "Not
    Found" -- is the check that keeps passing after a rewording, so the marker
    exists for no other purpose and appears in no player-facing text. The
    client's half is ``ApiClient.TitleLadderFailure``; until a server carrying
    this marker is deployed it presumes rather than proves, and says so.
    """
    # One snapshot per request: every read below sees the first SELECT's
    # snapshot, and READ ONLY makes any write here an error. Must stay first.
    await db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
    from main import _auto_owned

    player = (await db.execute(
        select(Player).where(Player.steam_id == steam_id)
    )).scalar_one_or_none()
    if player is None:
        raise HTTPException(status_code=404,
                            detail={"error": NO_ACCOUNT_MARKER,
                                    "message": "Player not found"})

    owned_skus = {
        s for (s,) in (await db.execute(
            select(ShopItem.sku)
            .join(PlayerItem, PlayerItem.item_id == ShopItem.id)
            .where(PlayerItem.player_id == player.id,
                   ShopItem.sku.in_(ALL_SKUS))
        )).all()
    }
    item_ids = {
        sku: iid for (sku, iid) in (await db.execute(
            select(ShopItem.sku, ShopItem.id).where(ShopItem.sku.in_(ALL_SKUS))
        )).all()
    }
    progress = {
        line: (games, tier, streak) for (line, games, tier, streak) in (await db.execute(text(
            "SELECT line, games, tier, streak FROM title_ladder_progress WHERE player_id = :pid"
        ), {"pid": player.id})).all()
    }
    active_sku = None
    if player.active_title_id is not None:
        active_sku = (await db.execute(
            select(ShopItem.sku).where(ShopItem.id == player.active_title_id)
        )).scalar_one_or_none()

    out = []
    for ld in LADDERS:
        line = ld["line"]
        # The highest rung the player HOLDS on this ladder: an owner of an
        # existing title that became a higher rung is at that tier before
        # the first credited game writes a progress row.
        held = max([r["tier"] for r in ld["rungs"] if r["sku"] in owned_skus] or [1])
        if line in progress:
            games, tier, streak = progress[line]
            tier = max(tier, held)
        else:
            tier = held
            games, streak = threshold(line, tier), 0
        nxt = next_rung(line, tier)
        out.append({
            "line": line,
            "name": ld["display"],
            "games": games,
            "tier": tier,
            "max_tier": max_tier(line),
            "next_tier": nxt["tier"] if nxt else None,
            "next_threshold": nxt["threshold"] if nxt else None,
            "next_names": nxt["names"] if nxt else [],
            "games_to_next": max(0, nxt["threshold"] - games) if nxt else None,
            "rungs": [{
                "tier": r["tier"],
                "sku": r["sku"],
                "item_id": item_ids.get(r["sku"]),
                "name": r["name"],
                "description": r["description"],
                "rarity": r["rarity"],
                "preview_color": r["preview_color"],
                "threshold": r["threshold"],
                "price": r["price"],
                "owned": r["sku"] in owned_skus or _auto_owned(steam_id, r["sku"]),
                "active": r["sku"] == active_sku,
                # appended (title ladders build)
                "reached": r["tier"] <= tier,
            } for r in ld["rungs"]],
            # appended (title ladders build)
            "group": ld["group"],
            "kind": ld["kind"],
            "unit": ld["unit"],
            "modes": ld["modes"],
            "condition": ld["condition"],
            "streak": streak if ld["kind"] == "streak" else None,
        })
    return {"steam_id": steam_id, "active_line": line_of_sku(active_sku), "ladders": out}

"""The Cheats tab's play read of one player: how they block, aim, are dealt
cards and build, beside how many games that is known for. It is a picture of
play, not a verdict; only `findings_daily` speaks of checks.

admin_cheat_tab.py's route calls build_play after the same steps as the tab's
player read (the signature, the audit row, the read's snapshot and limits);
every statement here goes through that read's own runner
(admin_cheat_page._cp_rows), so the read's one deadline holds for all of them.

States. Every measure carries a state word:
  "ok"       measured, and it happened;
  "none"     measured, and it never happened (its numbers are true zeros);
  "missing"  not recorded: its numbers are null, never 0. `reason` always names
             the condition; `why` (`used_why` beside `used_state`, and so on)
             names the cause when stored data proves one for every game read,
             and is absent otherwise. The words and their proofs are
             play_why.py's, the session report's too: "nomod", "old", "gone",
             "lost". Its "mode" cannot occur: every game read here is a ranked
             1v1.
Every measure names its own count of games beside `games_played`, because the
sources differ: right-click blocks come with the match report, the shots that
reached the player from the seat record, refused presses and aim from the
combat record, cards from the card record.

The games are the tab's own: the player's ranked 1v1 games that ended in the
window and stand (admin_cheat_page._PLAYER_WINDOW), the newest PL_GAMES_MAX of
them (`games_capped` says when there were more). A record is a game's by the
lane's own attachment, as _records_sql of that module states it. One that is
stored and waits for its lane's pass (a page opened right after the game) gives
no value yet, and no cause either: it is not "lost" (PL_BUILDS_SQL). Two blocks
have another window and say so: `build.all_time`, and `findings_daily` (the
cheats read's fixed days). `luck` reads the per-day sums of every UTC day the
window touches, whatever clock the read's own days go by (admin_cheat_page.cp_clock);
those sums are kept per UTC day, not per game, so a game invalidated later is
still in them.

`games` lists the newest of those games with a few values each, and
`games_usual` holds the ranges those values are read against (pl_games_usual).
"""

from __future__ import annotations

import json as _pl_json

import admin_cheat_page as _pl_cp
import aim_normal as _pl_an
import card_measures as _pl_card
import combat_measures as _pl_combat
import play_why as _pl_pw

PL_GAMES_MAX = 1000           # the newest window games read
PL_GAMES_SHOWN = 200          # of them, the newest that `games` lists
PL_CARD_NAMES_MAX = 5000      # distinct card names of one player's picks; more are said (`partial`)

PL_OK, PL_NONE, PL_MISSING = "ok", "none", "missing"
PL_SEATS = ("self", "other")  # whose record it is: the player's own, the opponent's
PL_RARITIES = tuple(_pl_card.RARITIES)
PL_TIERS = PL_RARITIES + ("unknown",)


PL_GAMES_SQL = ("WITH " + _pl_cp._PLAYER_WINDOW + """
SELECT m.id, m.ended_at, """ + _pl_cp.GAME_DAY + """ AS day,
       CASE WHEN m.player1_id = CAST(:pid AS uuid) THEN m.p1_blocks_activated
            ELSE m.p2_blocks_activated END used,
       CASE WHEN m.player1_id = CAST(:pid AS uuid) THEN m.p1_bullets_fired
            ELSE m.p2_bullets_fired END bullets,
       CASE WHEN m.player1_id = CAST(:pid AS uuid) THEN m.p1_bullets_hit
            ELSE m.p2_bullets_hit END hit,
       CASE WHEN m.player1_id = CAST(:pid AS uuid) THEN m.p1_ping_avg
            ELSE m.p2_ping_avg END ping,
       m.reporter_mod_version ver, o.display_name opponent, count(*) OVER () total
  FROM matches m
  LEFT JOIN players o ON o.id = CASE WHEN m.player1_id = CAST(:pid AS uuid) THEN m.player2_id
                                     ELSE m.player1_id END
 WHERE m.id IN (SELECT id FROM pm)
 ORDER BY m.ended_at DESC, m.id LIMIT CAST(:lim AS int)""")

# Both players of each game: `never` when the mod never signed in for the account (not
# said of a deleted one), `filed` when it sent the match report, and the report's build.
# `seat_stored`, `combat_stored`, `card_stored`: a record of that player about the other one
# is stored for the game's room, attached to the game or not. Each table has an index on
# attach_key.
PL_RECORD_LANES = ("seat", "combat", "card")
PL_BUILDS_SQL = """
SELECT m.id AS match_id, (p.id = CAST(:pid AS uuid)) own,
       (p.mod_seen_at IS NULL AND p.mod_version IS NULL AND p.steam_auth_seen_at IS NULL
        AND p.deleted_at IS NULL) never,
       (m.reported_by IS NOT DISTINCT FROM p.id) filed, m.reporter_mod_version ver,
       """ + ",\n       ".join(
    "EXISTS (SELECT 1 FROM %s_evidence e WHERE e.attach_key = m.photon_room_id AND e.seat_player_id = p.id "
    "AND e.other_player_id IN (m.player1_id, m.player2_id)) %s_stored" % (lane, lane)
    for lane in PL_RECORD_LANES) + """
  FROM matches m JOIN players p ON p.id IN (m.player1_id, m.player2_id)
 WHERE m.id = ANY(CAST(:ids AS uuid[]))
 ORDER BY m.id, p.id LIMIT CAST(:lim AS int)"""

# Both seats' records of a game, one a seat (the newest received, should a game hold
# more than one): `own` true for the player's own. `told`: the opponent's build, as the
# record names it.
PL_SHOTS_SQL = """
SELECT DISTINCT ON (g.match_id, e.seat_player_id) g.match_id, (e.seat_player_id = CAST(:pid AS uuid)) own,
       CAST(e.payload->'imp' AS text) imp, e.payload->>'other_build' told
  FROM matches m
  JOIN seat_evidence e ON e.attach_key = m.photon_room_id
   AND e.seat_player_id IN (m.player1_id, m.player2_id) AND e.other_player_id IN (m.player1_id, m.player2_id)
  JOIN seat_evidence_games g ON g.match_id = m.id AND g.stable_game_key = e.stable_game_key
   AND g.pair_lo = LEAST(e.seat_player_id, e.other_player_id)
   AND g.pair_hi = GREATEST(e.seat_player_id, e.other_player_id)
 WHERE m.id = ANY(CAST(:ids AS uuid[]))
 ORDER BY g.match_id, e.seat_player_id, e.received_at DESC, e.id DESC LIMIT CAST(:lim AS int)"""

PL_COMBAT_SQL = """
SELECT DISTINCT ON (g.match_id) g.match_id, e.consts_version cv,
       (e.lists_purged_at IS NOT NULL) purged, CAST(e.payload->'tot_s' AS text) totals,
       CAST(e.payload->'caps' AS text) caps, CAST(e.payload->'drop' AS text) lost,
       CAST(e.payload->'a1s' AS text) hist, CAST(e.payload->'a1sum'->0 AS text) summed,
       CAST(e.payload->'gun_s' AS text) guns, CAST(e.payload->'omit'->'gun_s' AS text) guns_cut,
       CAST(e.payload->'b5_tot' AS text) blocks
  FROM combat_evidence e
  JOIN combat_games g ON g.stable_game_key = e.stable_game_key
   AND g.pair_lo = LEAST(e.seat_player_id, e.other_player_id)
   AND g.pair_hi = GREATEST(e.seat_player_id, e.other_player_id)
  JOIN matches m ON m.id = g.match_id AND m.photon_room_id = e.attach_key
   AND e.seat_player_id IN (m.player1_id, m.player2_id) AND e.other_player_id IN (m.player1_id, m.player2_id)
 WHERE e.seat_player_id = CAST(:pid AS uuid) AND g.match_id = ANY(CAST(:ids AS uuid[]))
 ORDER BY g.match_id, e.received_at DESC, e.id DESC LIMIT CAST(:lim AS int)"""

# Both seats' records of a game: `own` true for the player's own.
PL_HANDS_SQL = """
SELECT DISTINCT ON (g.match_id, e.seat_player_id) g.match_id,
       (e.seat_player_id = CAST(:pid AS uuid)) own,
       (e.lists_purged_at IS NOT NULL) purged, CAST(e.payload->'hd' AS text) hands, CAST(e.payload->'cards' AS text) cards,
       CAST(e.payload->'omit' AS text) omitted, CAST(e.payload->'inc' AS text) inc
  FROM card_games g
  JOIN card_evidence e ON e.stable_game_key = g.stable_game_key
   AND LEAST(e.seat_player_id, e.other_player_id) = g.pair_lo
   AND GREATEST(e.seat_player_id, e.other_player_id) = g.pair_hi
  JOIN matches m ON m.id = g.match_id AND m.photon_room_id = e.attach_key
   AND e.seat_player_id IN (m.player1_id, m.player2_id) AND e.other_player_id IN (m.player1_id, m.player2_id)
 WHERE CAST(:pid AS uuid) IN (e.seat_player_id, e.other_player_id)
   AND g.match_id = ANY(CAST(:ids AS uuid[]))
 ORDER BY g.match_id, e.seat_player_id, e.received_at DESC, e.id DESC LIMIT CAST(:lim AS int)"""

PL_TAKEN_SQL = """
SELECT mc.match_id, mc.card_rarity rarity, count(*) n
  FROM match_cards mc
 WHERE mc.player_id = CAST(:pid AS uuid) AND mc.match_id = ANY(CAST(:ids AS uuid[]))
 GROUP BY mc.match_id, mc.card_rarity
 ORDER BY mc.match_id, mc.card_rarity LIMIT CAST(:lim AS int)"""

PL_LUCK_SQL = """
SELECT d.source, sum(d.games) games, sum(d.hands) hands, sum(d.slots) slots, sum(d.notrun_hands) notrun,
       sum(d.obs_common) obs_common, sum(d.obs_uncommon) obs_uncommon, sum(d.obs_rare) obs_rare,
       sum(d.exp_common) exp_common, sum(d.exp_uncommon) exp_uncommon, sum(d.exp_rare) exp_rare,
       sum(d.var_common) var_common, sum(d.var_uncommon) var_uncommon, sum(d.var_rare) var_rare
  FROM card_player_daily d
 WHERE d.subject_player_id = CAST(:pid AS uuid) AND d.rules_rev = CAST(:rev AS varchar)
   AND d.day >= CAST(:d0 AS date) AND d.day <= CAST(:d1 AS date)
 GROUP BY d.source ORDER BY d.source LIMIT CAST(:lim AS int)"""

# The picks of every game that counts for the public build picture (ranked, not
# invalidated), and of them those of the window: the window's cards first, so that a cut takes older ones.
PL_BUILD_SQL = """
SELECT mc.card_name, count(*) n_all, count(*) FILTER (WHERE """ + _pl_cp.WINDOW_GAME + """) n_window
  FROM match_cards mc JOIN matches m ON m.id = mc.match_id
 WHERE mc.player_id = CAST(:pid AS uuid) AND m.is_ranked IS TRUE AND m.invalidated_at IS NULL
 GROUP BY mc.card_name ORDER BY n_window DESC, n_all DESC, mc.card_name LIMIT CAST(:lim AS int)"""

# Of the games :ids, those a lane's pass worked through under the loaded rule set.
PL_JUDGED_SQL = " UNION ".join(
    "SELECT g.match_id id FROM %s g WHERE g.match_id = ANY(CAST(:ids AS uuid[])) AND %s"
    % (_pl_cp.PROGRESS_TABLE[lane], _pl_cp.JUDGED_TEST) for lane in _pl_cp.LANES) + """
 LIMIT CAST(:lim AS int)"""


# -- stored values ------------------------------------------------------------------

def _pl_load(raw):
    """A json column read as text; None for one that is absent."""
    return _pl_json.loads(raw) if isinstance(raw, str) else None


_pl_count = _pl_an.an_count


def _pl_counts(raw, width):
    """A json row of `width` counts, or None when it is absent or not that."""
    v = _pl_load(raw)
    if not isinstance(v, list) or len(v) != width or any(_pl_count(x) is None for x in v):
        return None
    return v


def pl_state(games, happened):
    """The state of a measure known for `games` games."""
    if not games:
        return PL_MISSING
    return PL_OK if happened else PL_NONE


def _pl_reason(state, games_played, word="not_recorded"):
    if state != PL_MISSING:
        return None
    return word if games_played else "no_games"


# -- why a measure is missing ---------------------------------------------------------

def pl_one_word(words):
    """The cause of a whole part: the word when every game gives the same one."""
    ws = set(words)
    return ws.pop() if len(ws) == 1 else None


def _pl_record_word(lane, records, stored, known, lists=False):
    """play_why's word for a value of the record `lane` of one seat of one
    game. `records`: {lane: that seat's record as it was read, or None};
    `stored`: {lane: whether that record is stored, read or not}; `lists`: the
    value is one of the lists that are removed after the keeping time."""
    r = records[lane]
    return _pl_pw.pw_record(came=stored[lane], purged=bool(lists and r and r["purged"]),
                            sibling=any(there for k, there in stored.items() if k != lane), **known)


def pl_causes(games, builds, shots, combat, hands):
    """{measure: {game id: word or None}}; the card measures per seat."""
    who = {(r["match_id"], r["own"]): r for r in builds}
    shot_of, card_of = ({(r["match_id"], r["own"]): r for r in rows} for rows in (shots, hands))
    combat_of = {(r["match_id"], True): r for r in combat}
    out = {k: {} for k in ("used", "shots", "refused", "aim", "gun") + PL_SEATS}
    for g in games:
        m = g["id"]
        for seat in PL_SEATS:
            k = (m, seat == "self")
            p, told = who.get(k) or {}, (shot_of.get((m, seat != "self")) or {}).get("told")
            known = {"never": bool(p.get("never")), "build": _pl_pw.pw_game_build(p.get("filed"), p.get("ver"), told)}
            # the opponent's combat record is not read, only whether it is stored
            records = {"seat": shot_of.get(k), "combat": combat_of.get(k), "card": card_of.get(k)}
            stored = {lane: r is not None or bool(p.get(lane + "_stored")) for lane, r in records.items()}
            out[seat][m] = _pl_record_word("card", records, stored, known, lists=True)
            if seat != "self":
                continue
            out["shots"][m] = _pl_record_word("seat", records, stored, known)
            out["refused"][m] = out["aim"][m] = _pl_record_word("combat", records, stored, known)
            out["gun"][m] = _pl_record_word("combat", records, stored, known, lists=True)
            fired = _pl_counts(records["combat"]["totals"], len(_pl_combat.TOT)) if records["combat"] else None
            out["used"][m] = _pl_pw.pw_counter(
                record=any(stored.values()),
                own_volleys=fired[_pl_combat.TOT["volleys"]] if fired else None, **known)
    return out


def _pl_why(part, state_key, words):
    """Set the `why` key beside `state_key` when that state is missing and the cause is proved."""
    word = pl_one_word(words) if part[state_key] == PL_MISSING else None
    if word is not None:
        part[state_key[:-len("state")] + "why"] = word


# -- blocking -----------------------------------------------------------------------

def _pl_block_sums(games, shots, refused, causes):
    """The block measures over `games`: `used` right-click blocks; `faced` and
    `absorbed`, the shots that reached the player and those a block of any kind
    took; `refused`, block presses while the block was not ready."""
    used = [g["used"] for g in games if _pl_count(g["used"]) is not None]
    hit = [shots[g["id"]] for g in games if g["id"] in shots]
    ref = [refused[g["id"]] for g in games if g["id"] in refused]
    out = {"games_played": len(games)}
    out.update(used_state=pl_state(len(used), sum(used)), used=sum(used) if used else None,
               used_games=len(used))
    faced = sum(h[0] for h in hit)
    out.update(shots_state=pl_state(len(hit), faced), faced=faced if hit else None,
               absorbed=sum(h[1] for h in hit) if hit else None, shots_games=len(hit))
    out.update(refused_state=pl_state(len(ref), sum(ref)), refused=sum(ref) if ref else None,
               refused_games=len(ref))
    for k in ("used", "shots", "refused"):
        out[k + "_reason"] = _pl_reason(out[k + "_state"], len(games))
        _pl_why(out, k + "_state", [causes.get(k, {}).get(g["id"]) for g in games])
    return out


def pl_blocking(games, day_list, shots, refused, causes=None):
    """The window's sums and one row per day of `day_list`, oldest first."""
    by_day = {}
    for g in games:
        by_day.setdefault(g["day"], []).append(g)
    causes = causes or {}
    return {"total": _pl_block_sums(games, shots, refused, causes),
            "daily": [dict({"day": d.isoformat()}, **_pl_block_sums(by_day.get(d, []), shots, refused, causes))
                      for d in day_list]}


# -- the usual share of shots a block takes ---------------------------------------------

# The least shots a player must have faced to be one of the range. The share seen over n shots wanders
# around the player's own by sqrt(share * (1 - share) / n), at most 0.5 / sqrt(n): 100 shots keep that
# within 5 points of 100. That holds for shots that stand alone; these come in volleys, and one block
# can take several at once: over the stored days the games of one player varied 2.18 times as much as
# shots that stand alone would (query C07, 22 Dec 2026). So 100 times that, rounded down to 200; the
# same count found 38 players with as many shots, above the 30 a range needs.
PL_USUAL_MIN_FACED = 200
PL_USUAL_HELD = "usual_blocking"        # its place in aim_normal's cache, beside the bands of aim

# Per player and game: the shots that reached them and those a block took, from the player's own newest
# record of each game, as PL_SHOTS_SQL, over the games of the tab's own kind that ended in the days read:
# the newest of them, one less than :lim. The one row without a player holds the number of games found, up
# to :lim, so that a cut is seen (_pl_usual_both). pl_usual adds a player's games up and only then asks
# for the least shots; pl_one_range takes each game by itself.
PL_USUAL_SQL = """
WITH newest AS (
SELECT m.id, m.photon_room_id, m.player1_id, m.player2_id, row_number() OVER (ORDER BY m.ended_at DESC, m.id DESC) nth
  FROM matches m WHERE """ + _pl_cp.WINDOW_GAME + """
 ORDER BY m.ended_at DESC, m.id DESC LIMIT CAST(:lim AS int)),
one AS (
SELECT DISTINCT ON (g.match_id, e.seat_player_id) e.seat_player_id pid, e.payload->'imp' imp
  FROM newest m
  JOIN seat_evidence e ON e.attach_key = m.photon_room_id
   AND e.seat_player_id IN (m.player1_id, m.player2_id) AND e.other_player_id IN (m.player1_id, m.player2_id)
  JOIN seat_evidence_games g ON g.match_id = m.id AND g.stable_game_key = e.stable_game_key
   AND g.pair_lo = LEAST(e.seat_player_id, e.other_player_id)
   AND g.pair_hi = GREATEST(e.seat_player_id, e.other_player_id)
 WHERE m.nth < CAST(:lim AS int)
 ORDER BY g.match_id, e.seat_player_id, e.received_at DESC, e.id DESC)
SELECT CAST(NULL AS text) p, count(*) faced, CAST(0 AS bigint) absorbed FROM newest
UNION ALL
SELECT CAST(one.pid AS text), CAST(one.imp->>0 AS bigint), CAST(one.imp->>1 AS bigint)
  FROM one WHERE one.imp->2 IS NOT NULL"""


def pl_usual_answer(state, reason, players, bounds=(None, None, None), capped=False):
    """The one shape of the range, the aim band's with shares for its numbers.
    `players_capped`: older games of the days were left out, so there may be
    more such players; None when no player was counted because none was read."""
    return {"state": state, "reason": reason, "p10_share": bounds[0], "p50_share": bounds[1], "p90_share": bounds[2],
            "players": players, "players_capped": None if players is None else capped,
            "min_players": _pl_an.AN_MIN_PLAYERS, "min_faced": PL_USUAL_MIN_FACED, "days": _pl_an.AN_DAYS}


def pl_usual(rows, capped=False):
    """The range over the players of `rows` (one row per player and game):
    each with enough shots counts once, by their own share. `players` counts
    those, whether or not they are enough players; `capped`: older games are
    not among the rows."""
    faced, absorbed = {}, {}
    for r in rows:
        faced[r["p"]] = faced.get(r["p"], 0) + int(r["faced"])
        absorbed[r["p"]] = absorbed.get(r["p"], 0) + int(r["absorbed"])
    shares = [absorbed[p] / n for p, n in faced.items() if n >= max(1, PL_USUAL_MIN_FACED)]
    if len(shares) < max(1, _pl_an.AN_MIN_PLAYERS):
        return pl_usual_answer(PL_MISSING, "few_players", len(shares), capped=capped)
    return pl_usual_answer(PL_OK, None, len(shares), [_pl_an.an_percentile(shares, s, 4) for s in (0.1, 0.5, 0.9)],
                           capped)


async def _pl_usual_rows(db, now, run=None):
    return await (run or _pl_cp._cp_rows)(db, PL_USUAL_SQL, {
        "since": _pl_cp._since(_pl_an.AN_DAYS, now), "now": now, "lim": PL_ONE_GAMES_MAX + 1})


def _pl_usual_both(rows):
    """One reading, two ranges: over the players, and over their single games."""
    cut = any(r["p"] is None and int(r["faced"]) > PL_ONE_GAMES_MAX for r in rows)
    rows = [r for r in rows if r["p"] is not None]
    return pl_usual(rows, cut), pl_one_range("block_share", [
        (r["p"], int(r["faced"]), pl_share(int(r["absorbed"]), int(r["faced"]))) for r in rows if int(r["faced"])])


async def _pl_usual_held(db, now, run=None):
    """(until when, the range over players, the range over single games),
    held in the aim band's cache for the band's time. A read that fails is
    not held."""
    held = _pl_an._AN_CACHE.get(PL_USUAL_HELD)
    if held is None or _pl_an._an_clock() >= held[0]:
        both = await _pl_cp._cp_off_loop(_pl_usual_both, await _pl_usual_rows(db, now, run))
        held = _pl_an._AN_CACHE[PL_USUAL_HELD] = (_pl_an._an_clock() + _pl_an.AN_CACHE_S,) + both
    return held


async def pl_usual_blocks(db, now):
    """The range over players, over the aim band's days. The read runs under
    the play read's own deadline."""
    return dict((await _pl_usual_held(db, now))[1])


# -- the usual value of ONE game ----------------------------------------------------------

# One game's value is held against the values of single games, never against players' averages: a game
# wanders far more than an average of sixty days. Every game counts by its own value and every player
# weighs the same, however many games they played.
# The least counts are 20, from a count of the stored games on 22 December 2026 (query C08): 98 players have
# a game of 20 bullets, 69 one of 20 shots faced, 73 a game with aims. The block shares spread 0.107 there, of
# which chance alone gives 0.057; at 40 two thirds of the games would have no reading. The chance left in a
# range makes it wider, so it errs on the careful side.
PL_ONE_LEAST = {"hit_share": 20, "block_share": 20, "aim_middle_mrad": 20, "ping_ms": 0}
PL_ONE_DIGITS = {"hit_share": 4, "block_share": 4, "aim_middle_mrad": 1, "ping_ms": 0}
PL_ONE_GAMES_MAX = 5000       # the newest games of the days read
PL_ONE_AIMS_MAX = 2 * PL_ONE_GAMES_MAX  # their two players' aims
PL_ONE_HELD = "usual_one_game"          # its place in aim_normal's cache
PL_ONE_AGAIN_S = 60.0         # a read that failed is not tried again before
PL_ONE_KEEP_MS = 3000         # of the read's time, left for what follows the range
PL_ONE_LEAST_MS = 250         # a statement with less time than this is not sent
PL_CONSTS_NOW = max(_pl_combat.W["consts_known"])       # the measurement version aims are compared in

PL_LIMIT_SQL = "SELECT set_config('statement_timeout', CAST(:ms AS text), true) ms"

PL_ONE_GAMES_SQL = """
SELECT CAST(m.player1_id AS text) p1, m.p1_bullets_fired fired1, m.p1_bullets_hit hit1, m.p1_ping_avg ping1,
       CAST(m.player2_id AS text) p2, m.p2_bullets_fired fired2, m.p2_bullets_hit hit2, m.p2_ping_avg ping2,
       m.reporter_mod_version ver
  FROM matches m WHERE """ + _pl_cp.WINDOW_GAME + """
 ORDER BY m.ended_at DESC, m.id DESC LIMIT CAST(:lim AS int)"""

# The aim histogram of each game as its lane's pass stores it for the daily sums, so that no combat
# record is opened. One row per game and player, and a game without an aim takes no place in the limit.
PL_ONE_AIM_SQL = """
SELECT CAST(c.subject_player_id AS text) p, CAST(c.sums->'a1s' AS text) hist
  FROM combat_contrib c
 WHERE c.source = 'self' AND c.consts_version = CAST(:cv AS smallint)
   AND c.utc_day >= CAST(:d0 AS date) AND c.utc_day <= CAST(:d1 AS date)
   AND jsonb_path_exists(c.sums, '$.a1s[*] ? (@ > 0)')
 ORDER BY c.utc_day DESC, c.stable_game_key, c.subject_player_id LIMIT CAST(:lim AS int)"""


def pl_one_answer(key, state, reason, players=None, games=None, marks=(None, None, None)):
    """The one shape of a range over single games."""
    out = {"state": state, "reason": reason, "p10": marks[0], "p50": marks[1], "p90": marks[2],
           "players": players, "games": games, "min_players": _pl_an.AN_MIN_PLAYERS, "min_count": PL_ONE_LEAST[key]}
    return dict(out, consts_version=PL_CONSTS_NOW) if key == "aim_middle_mrad" else out


def pl_one_range(key, values):
    """The range of (player, count, value) over single games: a game below the
    least count is left out, and a player's games share one weight."""
    by_player = {}
    for pid, count, value in values:
        if count is None or count >= max(1, PL_ONE_LEAST[key]):
            by_player.setdefault(pid, []).append(value)
    n_games = sum(len(v) for v in by_player.values())
    if len(by_player) < max(1, _pl_an.AN_MIN_PLAYERS):
        return pl_one_answer(key, PL_MISSING, "few_players", len(by_player), n_games)
    weighed = sorted((v, 1.0 / len(vs)) for vs in by_player.values() for v in vs)
    marks = []
    for share in (0.1, 0.5, 0.9):
        want, seen, mark = share * len(by_player) - 1e-9, 0.0, weighed[-1][0]
        for value, weight in weighed:
            seen += weight
            if seen >= want:
                mark = value
                break
        marks.append(round(mark, PL_ONE_DIGITS[key]))
    return pl_one_answer(key, PL_OK, None, len(by_player), n_games, marks)


def pl_share(part, whole):
    """`part` of `whole` as 0 to 1; None when either is not recorded or
    nothing happened."""
    return round(part / whole, 4) if whole and part is not None else None


PL_OLD_BULLETS = "old_counting"         # the reason of bullets that pl_bullets_clean leaves out


def pl_bullets_clean(version):
    """Whether a game's stored bullets make a hit share: `version` is the reporter's, and the lifetime totals' own rule
    decides (main.BULLET_STATS_CLEAN_MIN_VERSION). A client before it counted hits it had counted no shot for, and a
    game that names no version is taken as one of those, as there."""
    from main import BULLET_STATS_CLEAN_MIN_VERSION, _parse_version     # late import: main mounts this read
    return _parse_version(version or "0") >= _parse_version(BULLET_STATS_CLEAN_MIN_VERSION)


def pl_one_usual(games, blocks, aims, cut=False):
    """The four ranges from the rows of the two statements and the range of
    the block shares, which comes with the reading of `blocking.usual`; `cut`:
    that reading left out older games. `partial`: one of the readings did."""
    hits, pings, middles = [], [], []
    for g in games[:PL_ONE_GAMES_MAX]:
        clean = pl_bullets_clean(g["ver"])
        for side in ("1", "2"):
            pid, ping = g["p" + side], _pl_count(g["ping" + side])
            share = pl_share(_pl_count(g["hit" + side]), _pl_count(g["fired" + side]))
            if share is not None and clean:
                hits.append((pid, g["fired" + side], share))
            if ping:                             # a stored 0 is no measured ping
                pings.append((pid, None, ping))
    for r in aims[:PL_ONE_AIMS_MAX]:
        bins = _pl_counts(r["hist"], _pl_an.AN_BINS)
        if bins is not None and sum(bins):
            middles.append((r["p"], sum(bins), _pl_an.an_hist_bound(bins, 0.5)))
    return {"days": _pl_an.AN_DAYS, "partial": cut or len(games) > PL_ONE_GAMES_MAX or len(aims) > PL_ONE_AIMS_MAX,
            "hit_share": pl_one_range("hit_share", hits), "block_share": blocks,
            "aim_middle_mrad": pl_one_range("aim_middle_mrad", middles), "ping_ms": pl_one_range("ping_ms", pings)}


def _pl_left_ms(db):
    """What is left of the read's one deadline (cp_deadline_start)."""
    ends = (getattr(db, "info", None) or {}).get(_pl_cp._CP_DEADLINE)
    return _pl_cp.CP_REQUEST_MS if ends is None else (ends - _pl_cp._cp_clock()) * 1000.0


async def _pl_one_run(db, sql, params):
    """_cp_rows under a time limit that leaves PL_ONE_KEEP_MS of the read."""
    ms = min(_pl_cp.CP_STATEMENT_TIMEOUT_MS, _pl_left_ms(db) - PL_ONE_KEEP_MS)
    if ms < PL_ONE_LEAST_MS:
        raise TimeoutError("no time left for the range")
    await _pl_cp._cp_rows(db, PL_LIMIT_SQL, {"ms": str(int(ms))})
    return await _pl_cp._cp_rows(db, sql, params)


async def pl_games_usual(db, now):
    """The four ranges over single games, held as the aim band is. The LAST
    read of a page: it runs in a savepoint and never fails the page. When it
    fails its ranges say `not_read`, held for PL_ONE_AGAIN_S."""
    held = _pl_an._AN_CACHE.get(PL_ONE_HELD)
    if held is None or _pl_an._an_clock() >= held[0]:
        since, keep = _pl_cp._since(_pl_an.AN_DAYS, now), _pl_an.AN_CACHE_S
        try:
            async with db.begin_nested():
                games = await _pl_one_run(db, PL_ONE_GAMES_SQL, {"since": since, "now": now, "lim": PL_ONE_GAMES_MAX + 1})
                _until, players, blocks = await _pl_usual_held(db, now, _pl_one_run)
                aims = await _pl_one_run(db, PL_ONE_AIM_SQL, {
                    "cv": PL_CONSTS_NOW, "d0": since.date(), "d1": now.date(), "lim": PL_ONE_AIMS_MAX + 1})
                await _pl_cp._cp_rows(db, PL_LIMIT_SQL, {"ms": str(_pl_cp.CP_STATEMENT_TIMEOUT_MS)})
            usual = await _pl_cp._cp_off_loop(pl_one_usual, games, blocks, aims, players["players_capped"])
        except Exception as ex:
            _pl_cp._cp_log.warning("the ranges over single games were not read: %s", type(ex).__name__)
            usual = dict({"days": _pl_an.AN_DAYS, "partial": False},
                         **{k: pl_one_answer(k, PL_MISSING, "not_read") for k in PL_ONE_LEAST})
            keep = PL_ONE_AGAIN_S
        held = _pl_an._AN_CACHE[PL_ONE_HELD] = (_pl_an._an_clock() + keep, usual)
    return {k: dict(v) if isinstance(v, dict) else v for k, v in held[1].items()}


# -- aim ----------------------------------------------------------------------------

_PL_REFUSED = _pl_combat.IX["b5_tot"]["own_refused"]
PL_B5_WIDTH = len(_pl_combat.IX["b5_tot"])


def pl_aim(games_played, rows, causes=None):
    """The summed histogram of the player's own volleys. Only games of ONE
    measurement version are added, the newest among the records; the games of
    another version and those whose record is a part are counted beside it.
    The gun's own spread stands beside the aim of all the games added, so with
    the list of its states cut in one of them it is not known."""
    versions = {r["cv"] for r in rows}
    cv = max(versions) if versions else None
    hist, volleys, no_sight, listed, n_games, partial = [0] * _pl_an.AN_BINS, 0, 0, [], 0, 0
    for r in rows:
        if r["cv"] != cv:
            continue
        whole = _pl_an.an_own_volleys(*(_pl_load(r[k]) for k in ("hist", "summed", "caps", "lost")))
        if whole is None:
            partial += 1
            continue
        n_games += 1
        hist = [a + b for a, b in zip(hist, whole[0])]
        volleys += whole[1]
        no_sight += whole[2]
        listed.append(_pl_an.an_spreads(_pl_load(r["guns"]), _pl_load(r["guns_cut"])))
    cut = None in listed
    spreads = [] if cut else [s for game in listed for s in game]
    state = pl_state(n_games, volleys)
    lacks = "record_partial" if partial else "not_recorded"
    known, ok = state != PL_MISSING, state == PL_OK
    # the gun's own spread is a list of the record, and leaves it before the histogram does
    g_state, causes = PL_OK if spreads else PL_MISSING, causes or {}
    out = {"state": state,
            "reason": _pl_reason(state, games_played, lacks),
            "consts_version": cv, "games_played": games_played, "games_recorded": n_games,
            "games_partial": partial, "games_other_version": sum(1 for r in rows if r["cv"] != cv),
            "volleys": volleys if known else None, "edges_mrad": list(_pl_an.AN_EDGES),
            "hist": hist if known else None,
            "no_sight": no_sight if known else None,
            "no_sight_share": round(no_sight / volleys, 4) if ok else None,
            "middle_mrad": _pl_an.an_hist_bound(hist, 0.5) if ok else None,
            "bound80_mrad": _pl_an.an_hist_bound(hist, 0.8) if ok else None,
            "gun_state": g_state, "gun_reason": _pl_reason(
                g_state, games_played, "record_partial" if cut else lacks if state == PL_MISSING else "not_recorded"),
            "gun_spread_mrad": _pl_an.an_lower_middle(spreads), "gun_points": len(spreads)}
    _pl_why(out, "state", causes.get("aim", {}).values())
    _pl_why(out, "gun_state", causes.get("gun", {}).values())
    return out


# -- cards --------------------------------------------------------------------------

def pl_luck_seat(row, listed=False):
    """One seat's part: per rarity the cards seen, and the mean and variance
    the loaded weights give for the same hands. `listed`: a record of this
    seat is there with its lists; with no sum under the loaded rule set the
    reason is then "not_weighed" (not worked through yet, a list of it was
    cut, or no weights for its deal profile), never "not_recorded"."""
    row = row or {}
    hands, notrun = int(row.get("hands") or 0), int(row.get("notrun") or 0)
    if not hands:
        return {"state": PL_MISSING, "reason": "hands_not_run" if notrun else "not_weighed" if listed else "not_recorded",
                "games": None, "hands": None, "slots": None, "hands_not_run": notrun if notrun else None,
                "rarities": []}
    fix = _pl_card.W["fixed_point"]
    return {"state": PL_OK, "reason": None, "games": int(row["games"]), "hands": hands,
            "slots": int(row["slots"]), "hands_not_run": notrun,
            "rarities": [{"rarity": r, "observed": int(row["obs_" + r]), "expected": int(row["exp_" + r]) / fix,
                          "variance": int(row["var_" + r]) / fix} for r in PL_RARITIES]}


def pl_luck_off(rules_state, rs):
    """Why no hand can be weighed under the loaded rule set, or None."""
    if rs is None:
        return "rules_" + rules_state
    return None if rs.params.get(_pl_card.WEIGHTS) else "no_weights"


def pl_luck_of(reason, rows, causes, hand_rows):
    """Self and other-seat records apart, never added: the same hand can stand
    in both."""
    if reason is not None:
        return {"state": PL_MISSING, "reason": reason,
                **{seat: dict(pl_luck_seat(None), reason=reason) for seat in PL_SEATS}}
    rows = {r["source"]: r for r in rows}
    listed = {r["own"] for r in hand_rows if not r["purged"]}
    out = {"self": pl_luck_seat(rows.get(_pl_card.WORD["self"]), True in listed),
           "other": pl_luck_seat(rows.get(_pl_card.WORD["meas"]), False in listed)}
    for seat in PL_SEATS:
        if out[seat]["reason"] == "not_recorded":
            _pl_why(out[seat], "state", causes[seat].values())
    first = next((out[s] for s in PL_SEATS if out[s]["state"] == PL_OK), out["self"])
    return dict({k: first[k] for k in ("state", "reason", "why") if k in first}, **out)


async def _pl_luck(db, pid, rules_state, rs, day_list, causes, hand_rows):
    reason = pl_luck_off(rules_state, rs)
    rows = [] if reason is not None else await _pl_cp._cp_rows(db, PL_LUCK_SQL, {
        "pid": pid, "rev": rs.rev, "d0": day_list[0], "d1": day_list[-1], "lim": len(PL_SEATS)})
    return pl_luck_of(reason, rows, causes, hand_rows)


def _pl_hands_of(row):
    """(hands, cards shown per tier, partial) of the player's hands in one
    record, or None when its lists are not there. A hand is the player's by its
    role: 0 in their own record, 1 in the opponent's; one of unknown role (-1)
    may be the player's, so it makes the record a part."""
    hands, cards = _pl_load(row["hands"]), _pl_load(row["cards"])
    if not isinstance(hands, list) or not isinstance(cards, list):
        return None
    tier = {c[0]: PL_RARITIES[c[2]] for c in cards if _pl_count(c[2]) is not None and c[2] < len(PL_RARITIES)}
    role, n, short, shown = 0 if row["own"] else 1, 0, False, dict.fromkeys(PL_TIERS, 0)
    for e in hands:
        f = _pl_card._hand_fields(e)
        if f["w"] != role:
            short = short or f["w"] == -1
            continue
        n += 1
        # the hand had more cards than its list holds; one of no card is a hand whose cards were not captured
        # (CardDrawEvidenceCore.cs: opened by a spawn that is not kept, it closes empty), never a hand of none
        short = short or len(f["sl"]) < max(1, f["n"])
        # without an end pick the list holds the spawns that were kept, and `ds` 0 then has one cause: another
        # actor's spawn was not (CloseHand: Foreign); with an end pick the list is the pick's own, and whole
        short = short or (f["ds"] == 0 and f["pk"] == _pl_card.W["pk_none"])
        for ix in f["sl"]:
            shown[tier.get(ix, "unknown")] += 1
    omitted, inc = _pl_load(row["omitted"]), _pl_load(row["inc"])
    # hands left out, cards of a hand left out, or a collector that missed something, the first pick included
    partial = (short or any((omitted or {}).get(k) for k in ("hd", "sl"))
               or bool((inc or 0) & _pl_card.INC["all"]))
    return n, shown, partial


def pl_offers(games_played, hand_rows, taken_rows, causes=None):
    """Per seat: the cards of the player's hands by rarity, and the cards the
    match report says they took in the SAME games. No card read is "missing",
    its counts null, and never "none": a hand that was read has a card."""
    taken = {}
    for r in taken_rows:
        t = taken.setdefault(r["match_id"], dict.fromkeys(PL_TIERS, 0))
        word = (r["rarity"] or "").lower()
        t[word if word in PL_RARITIES else "unknown"] += int(r["n"])
    out = {"games_played": games_played}
    for seat in PL_SEATS:
        got, lacking = {}, False            # lacking: a record that is a part holds no hand of the player's
        for r in hand_rows:
            try:
                h = _pl_hands_of(r) if r["own"] == (seat == "self") else None
            except (TypeError, LookupError, ValueError, AttributeError):
                h = None                    # a record of another shape: its hands are not recorded
            if h is not None and h[0]:
                got[r["match_id"]] = h
            elif h is not None:
                lacking = lacking or h[2]
        both = [taken[m] for m in got if m in taken]
        shown = {t: sum(h[1][t] for h in got.values()) for t in PL_TIERS}
        took = {t: sum(x[t] for x in both) for t in PL_TIERS}
        known = any(shown.values())
        s_state, t_state = PL_OK if known else PL_MISSING, pl_state(len(both), sum(took.values()))
        out[seat] = {
            "shown_state": s_state,
            "shown_reason": _pl_reason(s_state, games_played, "record_partial" if got or lacking else "not_recorded"),
            "shown_games": len(got), "shown_games_partial": sum(1 for h in got.values() if h[2]),
            "hands": sum(h[0] for h in got.values()) if got else None,
            "cards_shown": sum(shown.values()) if known else None,
            "taken_state": t_state, "taken_reason": _pl_reason(t_state, games_played, "not_recorded" if got else "no_hands"),
            "taken_games": len(both), "cards_taken": sum(took.values()) if both else None,
            "rarities": [{"rarity": t, "shown": shown[t] if known else None, "taken": took[t] if both else None}
                         for t in PL_TIERS] if got else []}
        _pl_why(out[seat], "shown_state", (causes or {}).get(seat, {}).values())
    return out


def pl_build(rows):
    """The public build picture's own buckets (main._build_bucket_counts), over
    the window and over every ranked game. `partial`: a card name with picks of
    that block is not among the PL_CARD_NAMES_MAX counted here. The rows hold
    the window's names first, so the first row left out says it."""
    from main import BUILD_TYPE_BUCKETS, _build_bucket_counts    # late import: main mounts this read
    out = {"buckets": list(BUILD_TYPE_BUCKETS)}
    left, rows = rows[PL_CARD_NAMES_MAX:PL_CARD_NAMES_MAX + 1], rows[:PL_CARD_NAMES_MAX]
    for key, col in (("window", "n_window"), ("all_time", "n_all")):
        picks = {r["card_name"]: int(r[col]) for r in rows if r[col]}
        counts = _build_bucket_counts(picks)
        out[key] = {"state": PL_OK if picks else PL_MISSING, "reason": None if picks else "not_recorded",
                    "total_picks": sum(picks.values()) if picks else None,
                    "counts": [counts[b] for b in BUILD_TYPE_BUCKETS] if picks else None,
                    "partial": any(r[col] > 0 for r in left)}
    return out


# -- findings per day ---------------------------------------------------------------

async def _pl_findings_daily(db, pid, steam, rules_state, rs, now, named=None):
    """The cheats read's daily series, for this player: per counted check, its
    findings per day of the game over BOUNDS["DAILY_DAYS"] days, oldest
    first. A finding that names the other player is not this player's, as in
    the player read. What was cut is said: `partial` when findings were left
    out (`findings_cut`: the counts may be too low) or the look for those about
    our own test builds was cut (`own_builds_partial`: such findings may then
    be counted here), and
    `sitting_checks_cut`, the sitting checks with more games than are read
    (`games_judged` may then be too low). `own_build_findings` counts the
    findings about our own test builds that are left out here, with their
    sentence (`own_build_words`); null where `games_judged` is. Findings left out and none counted
    is "missing" (reason `findings_cut`), not "none". `named`, when given, is filled
    with {game id: [findings of any check that name the player, those of them
    posted]} of the same days."""
    n_days = _pl_cp.BOUNDS["DAILY_DAYS"]
    days = [d.isoformat() for d in reversed(_pl_cp._day_list(n_days, now))]
    out = {"state": PL_MISSING, "reason": None, "days": days, "games_judged": None, "findings": None,
           "partial": False, "findings_cut": False, "own_builds_partial": False, "sitting_checks_cut": 0, "checks": [],
           "own_build_findings": None, "own_build_words": None}
    if rs is None:
        return dict(out, reason="rules_" + rules_state)
    rules = {r.id: r for r in rs.rules}
    since = _pl_cp._since(n_days, now)
    cut = set()
    sit = await _pl_cp.sitting_base(db, rules, since, now, pid, cut)
    out["sitting_checks_cut"] = len(cut)
    binds = dict(_pl_cp.base_binds(rules, sit=sit), pid=pid, since=since, now=now, rev=rs.rev)
    judged = {r["lane"]: int(r["n"] or 0) for r in await _pl_cp._cp_rows(db, _pl_cp.PLAYER_GAMES_SQL, binds)}
    if not judged.get("all"):
        return dict(out, reason="not_judged" if judged.get("games") else "no_games")
    # findings about our own test builds are no findings of play, as in the player read (own_look)
    look = await _pl_cp.own_look(db, rs, rules, since, now, pid)
    scan = _pl_cp.BOUNDS["SITTING_SCAN"]
    rows = await _pl_cp._cp_rows(db, _pl_cp.PLAYER_FINDINGS_SQL, dict(binds, own=look["ids"], lim=scan + 1))
    orders = await _pl_cp.seat_orders(db, rows[:scan], rules)
    declared = await _pl_cp.declared_cheats(db, rs.rev)
    facts = await _pl_cp._cp_off_loop(_pl_cp._facts_of, rows[:scan], rules, orders, declared)
    checks, at = {}, {d: i for i, d in enumerate(days)}
    for row, it in zip(rows, facts):
        if named is not None and it["game"] and _pl_cp._class_of(it, steam) == "named":
            tally = named.setdefault(it["game"]["match_id"], [0, 0])
            tally[0] += 1
            tally[1] += row["flag_id"] is not None
        rule = rules.get(it["check"]["rule_id"])
        if rule is None or rule.effect != "flag" or not it["game"] or _pl_cp._class_of(it, steam) is None:
            continue
        c = checks.setdefault(rule.id, {"rule_id": rule.id, "label": _pl_cp.rule_label(rule),
                                        "cheat": it["check"]["cheat"], "daily": [0] * n_days})
        c["daily"][at[_pl_cp.cp_day(row["ended_at"], now).isoformat()]] += 1
    total, cut_rows = sum(sum(c["daily"]) for c in checks.values()), len(rows) > scan
    out.update(games_judged=judged["all"], partial=cut_rows or look["partial"], findings_cut=cut_rows,
               own_builds_partial=look["partial"], own_build_findings=len(look["ids"]),
               own_build_words=_pl_cp.own_block(look, "left_out")["words"])
    if cut_rows and not total:
        return dict(out, reason="findings_cut")
    return dict(out, state=PL_OK if total else PL_NONE, findings=total, checks=[checks[k] for k in sorted(checks)])


# -- the games, one by one ------------------------------------------------------------

def pl_games(games, shots, combat, judged, named, cut=False):
    """One row per game of `games`, newest first: a few values of the player in
    that game, None where not recorded. `judged`: the ids of the games worked
    through under the loaded rule set, or None without one; `named`: {game id:
    [findings that name the player, those of them posted]}. A game nobody
    judged has no count of findings, never 0; nor has any game when `cut` says
    that `named` was made from a part of the findings. `hit_share_reason` says
    why recorded bullets give no share (pl_bullets_clean), else None."""
    whole, shown = {}, {g["id"] for g in games}
    for r in combat:
        if r["match_id"] not in shown or r["cv"] != PL_CONSTS_NOW:
            continue
        aims = _pl_an.an_own_volleys(*(_pl_load(r[k]) for k in ("hist", "summed", "caps", "lost")))
        if aims is not None:
            whole[r["match_id"]] = aims
    out = []
    for g in games:
        gid = str(g["id"])
        imp, aims = shots.get(g["id"]), whole.get(g["id"])
        seen = None if judged is None else gid in judged or gid in named
        count = named.get(gid, (0, 0)) if seen and not cut else (None, None)
        bullets = _pl_count(g["bullets"])
        old = bullets is not None and not pl_bullets_clean(g["ver"])
        bullets = None if old else bullets
        out.append({"match_id": gid, "code": _pl_cp._ae._code(g["id"]), "ended_at": _pl_cp._ae._iso(g["ended_at"]),
                    "opponent": _pl_cp._cp_name(g["opponent"]),
                    "judged": seen, "findings": count[0], "posted": count[1],
                    "fired": bullets, "hit_share": pl_share(_pl_count(g["hit"]), bullets),
                    "hit_share_reason": PL_OLD_BULLETS if old else None,
                    "faced": imp[0] if imp else None, "block_share": pl_share(imp[1], imp[0]) if imp else None,
                    "volleys": aims[1] if aims else None,
                    "aim_middle_mrad": _pl_an.an_hist_bound(aims[0], 0.5) if aims else None,
                    "ping_ms": _pl_count(g["ping"]) or None})
    return out


# -- /play --------------------------------------------------------------------------

async def build_play(db, args, now=None):
    """`args`: the handler's own cp_args values (the steam id and the window)."""
    now = now or _pl_cp._cp_now()
    steam, days = args["id"], args["days"]
    p = await _pl_cp._cp_player_id(db, steam)
    pid = str(p["id"])
    word, rs, _why = _pl_cp.loaded_rules()
    rules_state, rev = _pl_cp.rules_words(word, rs)
    day_list = list(reversed(_pl_cp._day_list(days, now)))
    # what is stored per UTC day (the draws, the aim band's days) or held for every reader (the usual ranges)
    # is read by the UTC clock
    utc = now.astimezone(_pl_cp._dt.timezone.utc)
    window = {"pid": pid, "since": _pl_cp._since(days, now), "now": now}
    # from the UTC day in which the window begins, so that no day of the window is left out
    touched = (utc.date() - _pl_cp.cp_day(window["since"])).days + 1
    utc_days = list(reversed(_pl_cp._day_list(touched, utc)))
    games = await _pl_cp._cp_rows(db, PL_GAMES_SQL, dict(window, lim=PL_GAMES_MAX, off=_pl_cp.cp_offset(now)))
    played = int(games[0]["total"]) if games else 0
    # `read`: the games every measure below is out of (games_played of each block)
    read, mine = len(games), {"pid": pid, "ids": [str(g["id"]) for g in games]}
    shot_rows, combat, hands, taken, builds = [], [], [], [], []
    if games:
        builds = await _pl_cp._cp_rows(db, PL_BUILDS_SQL, dict(mine, lim=read * len(PL_SEATS)))
        shot_rows = await _pl_cp._cp_rows(db, PL_SHOTS_SQL, dict(mine, lim=read * len(PL_SEATS)))
        combat = await _pl_cp._cp_rows(db, PL_COMBAT_SQL, dict(mine, lim=read))
        hands = await _pl_cp._cp_rows(db, PL_HANDS_SQL, dict(mine, lim=read * len(PL_SEATS)))
        # a game's picks fall in at most one row per stored rarity word
        taken = await _pl_cp._cp_rows(db, PL_TAKEN_SQL, dict(mine, lim=read * 8))

    def from_records():
        """The parts made of the rows read above, thousands of stored records for a player of many games: no
        statement, no session and nothing shared, so they run in a thread (_cp_off_loop)."""
        shots = {r["match_id"]: i for r in shot_rows if r["own"]
                 for i in [_pl_counts(r["imp"], 3)] if i is not None}
        refused = {r["match_id"]: b[_PL_REFUSED] for r in combat
                   for b in [_pl_counts(r["blocks"], len(_pl_combat.IX["b5_tot"]))] if b is not None}
        causes = pl_causes(games, builds, shot_rows, combat, hands)
        return (causes, shots, pl_aim(read, combat, causes),
                pl_blocking(games, day_list, shots, refused, causes), pl_offers(read, hands, taken, causes))

    causes, shots, aim, blocking, offers = await _pl_cp._cp_off_loop(from_records)
    # no record of the player's own aim, no version to compare it in
    aim["aim_normal"] = (await _pl_an.aim_normal(db, aim["consts_version"], utc_days[-1], rows=_pl_cp._cp_rows)
                         if aim["consts_version"] is not None else _pl_an.an_missing(None, "not_recorded"))
    # no shot recorded for the player, nothing to hold against the range
    blocking["usual"] = await pl_usual_blocks(db, utc) if shots else pl_usual_answer(PL_MISSING, "not_recorded", None)
    named = {}
    body = {"generated_at": _pl_cp._ae._iso(now), "rules_state": rules_state, "rules_rev": rev, "days": days,
            "utc_offset_min": _pl_cp.cp_offset(now),
            "mode": "ranked_1v1", "player": {"steam_id": steam, "name": _pl_cp._cp_name(p["display_name"])},
            "games_played": played, "games_read": read, "games_capped": played > read,
            "blocking": blocking,
            "aim": aim,
            "luck": await _pl_luck(db, pid, rules_state, rs, utc_days, causes, hands),
            "offers_vs_taken": offers,
            "build": pl_build(await _pl_cp._cp_rows(db, PL_BUILD_SQL, dict(window, lim=PL_CARD_NAMES_MAX + 1))),
            "findings_daily": await _pl_findings_daily(db, pid, steam, rules_state, rs, now, named)}
    newest, judged = games[:PL_GAMES_SHOWN], None
    if newest and rs is not None:
        judged = {str(r["id"]) for r in await _pl_cp._cp_rows(db, PL_JUDGED_SQL, {
            "ids": mine["ids"][:PL_GAMES_SHOWN], "rev": rev, "lim": PL_GAMES_SHOWN})}
    cut = body["findings_daily"]["partial"]
    body.update(games=await _pl_cp._cp_off_loop(pl_games, newest, shots, combat, judged, named, cut),
                games_findings_partial=cut, games_cut=played > len(newest),
                games_usual=await pl_games_usual(db, utc) if newest else None)
    return _pl_cp.cp_whole(db, body)

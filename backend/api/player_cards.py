"""Player Cards — the pure rules (no I/O, no clock).

Everything a pack open, a discard, an earned-pack grant or the pool snapshot
decides is decided here, from explicit inputs, so the endpoints in main.py
only move rows and money and the tests exercise the rule itself:

  * ``PC_ECONOMY`` — every tunable in one place (prices, cap, odds, shard
    values, band edges, earned-pack odds).
  * ``rarity_for_rank`` — the fixed bands: Legendary = pool ranks 1-2, Epic
    3-10, Rare 11-20, Uncommon 21-40, Common 41+. (Legendary was rank 1 alone
    until the Sept 14 batch; this line is recomputed from ``band_max_rank`` by
    test_player_cards_rules.py, so it cannot go stale again.)
  * ``roll_slot`` — one print: an independent band roll, then the band
    actually used (the rolled band, else ONE band down, then further down —
    never up; None when the pool is empty), then a uniform index inside it.
  * ``roll_flags`` — foil and signed are two further independent rolls per
    print (nothing about the band changes their odds).
  * ``earned_pack_kind`` — the deterministic earned-pack roll from an HMAC of
    ``{mode}:{reference_id}``: 'win' or None at that mode's odds, with
    nothing about the score line as an input (the 2-0 sweep roll was removed
    in v4.13).
  * the canonical strings every signed request carries.
  * ``PC_TRADE`` -- every trading tunable (caps, cooldowns, windows,
    the traded discard value) -- and ``trade_items`` / ``trade_digest``,
    the canonical item list of a trade and its SHA-256, which the
    client mirrors byte for byte.

No pity, no floors, no streaks. A print's rolled fields are fixed at the pull
and no api path writes them again: the ``pc_prints_immutable`` trigger refuses
any UPDATE that touches one. The single documented exception is a migration
that disables that trigger for its own transaction and proves it re-armed
before committing -- ``backend/sql/321_pc_rank2_legendary.sql``, the one-time
band conversion of the rank-2 prints minted while Legendary was rank 1 alone.
"""

import hashlib
import hmac
import uuid as _uuid

RARITIES = ("common", "uncommon", "rare", "epic", "legendary")   # ascending

PC_ECONOMY = {
    "pack_price_gold": 100,
    "pack_price_shards": 100,
    "paid_packs_per_day": 5,
    "prints_per_pack": 5,
    # Band odds per print, in percent. They sum to 100.
    "tier_pct": {"common": 60.0, "uncommon": 25.0, "rare": 11.0, "epic": 3.5, "legendary": 0.5},
    # Independent per-print rolls, in percent (1 in 200; 1 in 2000).
    "foil_pct": 0.5,
    "signed_pct": 0.05,
    # Shards a discarded print is worth — by the PRINT's rarity, nothing else.
    "shards": {"common": 5, "uncommon": 15, "rare": 40, "epic": 150, "legendary": 600},
    # Highest pool rank of each band; Common is everything past Uncommon.
    # Legendary is the top TWO since the Sept 14 batch (one before): the pool
    # is now the players who have run the mod, and its second place is a
    # Legendary card too (product owner, 2026-09-13). The rank-2 prints minted
    # before this line are converted by backend/sql/321_pc_rank2_legendary.sql,
    # which must run AFTER the deploy that carries it (#236).
    "band_max_rank": {"legendary": 2, "epic": 10, "rare": 20, "uncommon": 40},
    # Earned packs: per ranked mode, the percent chance that the earned-pack
    # roll of a won ranked series (a won ranked FFA match) hits; a mode not
    # listed earns none. One roll whatever the score line: there is no 2-0
    # sweep roll (removed in v4.13, 2026-09-14, review round 14 -- the Sept 14
    # branch still carried the (win, sweep) tuple form and the flat odds are
    # the later decision). Pack rows the sweep roll wrote before then keep
    # kind 'sweep'.
    "earned_pct": {"1v1": 20.0, "team": 20.0, "ovt": 20.0, "ffa": 20.0},
    # A rolled subject that left the pool since the snapshot is re-rolled this
    # many times before the open is rejected as pool_changed (before any debit).
    "reroll_attempts": 3,
    "snapshot_keep": 14,
}

# Card trading (migration 353): cards for cards between two players and
# nothing else. The server enforces every value; the client only displays
# them, read from the bounds of the full trades read, and hardcodes none.
PC_TRADE = {
    "enabled": True,                    # the kill switch for propose and accept (3.13)
    "prints_per_side_max": 3,           # Q2; the first generation's bound, the released client's
    "prints_per_side_max_gen2": 15,     # the second generation's bound (Sid, 25 Nov)
    "ttl_hours": 48,                    # Q3
    "open_sent_max": 5,                 # open proposals one player has sent
    "open_received_max": 10,            # open proposals one player can be sent
    "proposals_per_day": 20,            # proposals one player may create per UTC day
    "executed_per_day": 5,              # executed trades per player per UTC day, either role; reversed ones count (Q1)
    "executed_per_pair_day": 2,         # executed trades per pair per UTC day (Q1)
    "decline_cooldown_hours": 24,       # a declined proposer to that receiver (Q5)
    "reversal_window_minutes": 60,      # the admin window AND the re-trade freeze on a moved print
    "reversal_cooldown_hours": 72,      # both parties of a reversed trade (Q5)
    "min_ranked_series": 3,             # Q6
    "min_mod_age_days": 7,              # Q6
    "traded_discard_shards": 0,         # shards for discarding a print ever received by trade, any rarity (Q7, ruled)
    "recent_days": 7,                   # closed trades the full read returns
    "retention_closed_days": 30,
    "retention_executed_days": 180,
    # Gold in a trade (TRADE-GOLD-1, migration 434): at most one side pays
    # gold, 1..gold_max, and only for cards. The two receive caps count the
    # gold one account received by trade, read from its own gold ledger (the
    # receipts less their reversals) over any 24 hours and any 7 days.
    "gold_max": 2000,                   # Sid's number
    "gold_received_day_max": 4000,
    "gold_received_week_max": 10000,
}

# The second trade generation: a trade a first-generation client cannot
# show (one holding gold, migration 434). Three gates hold it: a reader
# that does not state TRADE_GEN2_CAPS in its caps field sees no such trade;
# its accept is signed with TRADE_GEN2_ACCEPT (a plain accept answers
# outdated); and a proposal of one is refused unless the OTHER player's
# recorded client version (players.mod_version) is at least
# PC_TRADE_GEN2_MIN_CLIENT. None: no client knows the second generation
# yet, and gold is off (main._pc_trade_gold_state).
PC_TRADE_GEN2_MIN_CLIENT = None
TRADE_GEN2_CAPS = "trade2"
TRADE_GEN2_ACCEPT = "accept2"

# An amount as a request carries it: decimal, no sign, no leading zero.
TRADE_GOLD_RE = r"^(0|[1-9][0-9]{0,3})$"

PACK_PAY = ("gold", "shards")
# No opt-out and no picture choice (2026-09-13): no player leaves the pool by
# choice. Who IS a subject is main._PC_POOL_MEMBER_SQL's word, and since the
# 2026-09-15 merge that word is the INTERSECTION of two decisions: an
# unbanned, undeleted player who has run the mod (mod_seen_at set,
# 2026-09-13) AND whose id is a public individual SteamID64 (v4.13). Since
# _PC_POOL_RULE = 4 (migration 417), "unbanned" means under no active ban by
# the one definition (models.player_ban_active_sql), so a ban whose end has
# passed no longer excludes the player.
# Every card carries a picture, and deleting all data is the one way such a
# player's card leaves the binders.
# trades_open (migration 353) is the trader-side consent of card trading;
# like the other two it moves no picture and takes no card out of a binder.
SETTINGS_KEYS = ("collection_public", "announce", "trades_open")


def rarity_for_rank(pool_rank: int) -> str:
    """The fixed band of a pool rank (1-based)."""
    edges = PC_ECONOMY["band_max_rank"]
    if pool_rank <= edges["legendary"]:
        return "legendary"
    if pool_rank <= edges["epic"]:
        return "epic"
    if pool_rank <= edges["rare"]:
        return "rare"
    if pool_rank <= edges["uncommon"]:
        return "uncommon"
    return "common"


def roll_rarity(rng) -> str:
    """One weighted band roll (``rng.random()`` in [0, 1))."""
    r = rng.random() * 100.0
    acc = 0.0
    for name in ("legendary", "epic", "rare", "uncommon", "common"):
        acc += PC_ECONOMY["tier_pct"][name]
        if r < acc:
            return name
    return "common"


def fall_back(rarity: str, available) -> str | None:
    """The band actually used for a roll of ``rarity``: itself when it has
    members, else the next band DOWN, and so on to Common. Never up. None
    when no band at or below it has a member."""
    i = RARITIES.index(rarity)
    for j in range(i, -1, -1):
        if RARITIES[j] in available:
            return RARITIES[j]
    return None


def roll_flags(rng) -> tuple[bool, bool]:
    """(foil, signed) — two independent rolls."""
    foil = rng.random() * 100.0 < PC_ECONOMY["foil_pct"]
    signed = rng.random() * 100.0 < PC_ECONOMY["signed_pct"]
    return foil, signed


def roll_slot(rng, band_sizes: dict) -> tuple[str, str, int] | None:
    """One print from a snapshot whose bands hold ``band_sizes[rarity]``
    members: (rolled rarity, rarity used, uniform index inside the used
    band). None when the pool is empty."""
    rolled = roll_rarity(rng)
    available = {k for k, n in band_sizes.items() if n and n > 0}
    used = fall_back(rolled, available)
    if used is None:
        return None
    return rolled, used, rng.randrange(band_sizes[used])


def shards_for(rarity: str) -> int:
    return int(PC_ECONOMY["shards"][rarity])


def earned_roll(secret: bytes, mode: str, reference_id: str) -> int:
    """Deterministic 0..9999 from HMAC-SHA256(secret, "{mode}:{reference_id}")."""
    digest = hmac.new(secret, f"{mode}:{reference_id}".encode(), hashlib.sha256).digest()
    return int.from_bytes(digest[:4], "big") % 10000


def earned_pack_kind(secret: bytes, mode: str, reference_id: str) -> str | None:
    """'win' | None: one roll at the mode's odds; None for a mode that earns
    nothing. The word is what an earned pack row's ``kind`` stores. Nothing
    about the series' score line is an input."""
    pct = PC_ECONOMY["earned_pct"].get(mode)
    if pct is None:
        return None
    return "win" if earned_roll(secret, mode, reference_id) < pct * 100 else None


# ── canonical strings (every term of an operation is inside the signed string) ──

def canon_open_purchase(steam_id: str, nonce: str, pay: str, expected_price: int) -> str:
    return f"pcopen:{steam_id}:{nonce}:{pay}:{expected_price}"


def canon_open_pack(steam_id: str, pack_id: str) -> str:
    return f"pcopen:{steam_id}:pack:{pack_id}"


def canon_result(steam_id: str, ref: str) -> str:
    return f"pcresult:{steam_id}:{ref}"


def canon_daily(steam_id: str, nonce: str) -> str:
    return f"pcdaily:{steam_id}:{nonce}"


def canon_discard(steam_id: str, print_id: str) -> str:
    return f"pcdiscard:{steam_id}:{print_id}"


# Board row 25 (whole-pack quick shard): the most prints one batch shard may
# name. A pack is prints_per_pack (5) and a binder page ten tiles; the client
# caps a selection here as well, so a request past it is a refusal (422
# too_many), never a partial shard.
PC_DISCARD_BATCH_CAP = 40

# The batch shard's body ceiling, in bytes. The route reads its body itself
# and refuses one past this before parsing it (413 body_too_large). A body
# naming the cap's 40 ids in their 36-character form and a 64-character key
# is under 1.8 KB of JSON; the ceiling leaves room for whitespace and for the
# longer spellings of a UUID the route also accepts.
PC_DISCARD_BATCH_BODY_MAX = 8192


def canon_discard_batch(steam_id: str, key: str, print_ids) -> str:
    """The batch shard's signed line: the idempotency key and every print id
    in the order the body lists them, comma-joined (no id contains a comma;
    the route refuses any that is not a UUID)."""
    return f"pcdiscardn:{steam_id}:{key}:{','.join(print_ids)}"


def canon_settings(steam_id: str, nonce: str, revision: int, key: str, value: int) -> str:
    return f"pcset:{steam_id}:{nonce}:{revision}:{key}:{value}"


def canon_portrait(steam_id: str, nonce: str, upload_sha256: str, descriptor: str) -> str:
    """The portrait writer's signed line: the server hashes the RECEIVED body
    itself (upload_sha256), so a body cannot be swapped under a signature."""
    return f"pcport:{steam_id}:{nonce}:{upload_sha256}:{descriptor}"


def canon_read(steam_id: str, what: str, target: str) -> str:
    return f"pcread:{steam_id}:{what}:{target}"


# -- card trading: the canonical item list, its digest, the signed term --

def trade_items(steam_id: str, give, to: str, get, gold=None) -> str:
    """The canonical item list of a trade in which `steam_id` gives the prints
    `give` and `to` gives the prints `get`:

        items = "pctl1|" + block(X) + "|" + block(Y)
        block = steam_id + ":" + ",".join(print ids this party gives, ascending)

    X and Y are the two parties in ascending steam id text order (both are
    17-digit SteamID64 strings, so text order is numeric order), and every id
    is its lowercase 8-4-4-4-12 text. The client builds the same string with
    Guid.ToString("D"). Raises ValueError on an id that is not a UUID.

    `gold` is (payer steam id, amount) or None. With an amount above 0 the
    text is the second version, which names who pays and how much:

        items = "pctl2|" + block(X) + "|" + block(Y) + "|gold:" + payer + ":" + amount

    (an empty side's block is "steam_id:"; the amount is decimal, no sign,
    no leading zero). A trade of the second generation without gold (a
    side above the first generation's bound) is pctl2 too, its gold term
    "gold:-:0". Without gold and within the first bound the text is pctl1,
    unchanged.
    Raises ValueError on a payer that is neither party or an amount outside
    1..gold_max."""
    def block(party, ids):
        return str(party) + ":" + ",".join(sorted(str(_uuid.UUID(str(v))) for v in ids))
    first, second = sorted(((str(steam_id), give), (str(to), get)), key=lambda side: side[0])
    amount = 0 if gold is None else int(gold[1])
    gen1 = int(PC_TRADE["prints_per_side_max"])
    if amount == 0 and len(list(give)) <= gen1 and len(list(get)) <= gen1:
        return "pctl1|" + block(*first) + "|" + block(*second)
    if amount == 0:
        return "pctl2|" + block(*first) + "|" + block(*second) + "|gold:-:0"
    payer = str(gold[0])
    if payer not in (str(steam_id), str(to)) or not 1 <= amount <= int(PC_TRADE["gold_max"]):
        raise ValueError("a trade's gold names a payer of the trade and 1..gold_max")
    return "pctl2|" + block(*first) + "|" + block(*second) + "|gold:" + payer + ":" + str(amount)


def trade_digest(items: str) -> str:
    """Lowercase hex SHA-256 of the ASCII bytes of the canonical item list."""
    return hashlib.sha256(items.encode("ascii")).hexdigest()


def canon_trade(steam_id: str, nonce: str, action: str, target: str, digest: str) -> str:
    """The signed term of every trade action: `target` is the counterparty's
    steam id for a propose (no trade id exists yet) and the trade id for an
    accept, a decline or a cancel. Every field but the nonce has a fixed
    format with no colon, and the nonce's grammar excludes it too, so the
    string is injective."""
    return f"pctrade:{steam_id}:{nonce}:{action}:{target}:{digest}"


# -- the trade pattern check (TRADE-GOLD-1, G9): public measures, a small
# evaluator, and the bounds a parameters document must meet. Every NUMBER
# and the choice of comparison live in the document, which is one database
# row an admin route writes and no file of this repository holds.

REVIEW_ACCOUNT_MEASURES = ("value_in", "value_out", "net_in", "ratio_in_out", "gold_in", "gold_out", "trades")
REVIEW_RECEIVER_MEASURES = ("accounts", "value_in_sum", "net_in_sum", "gold_in_sum", "trades_sum")
REVIEW_OPS = (">=", ">", "<=", "<")
REVIEW_BOUNDS = {"window_hours": (1, 2160), "terms": (1, 8), "value": (-10_000_000, 10_000_000)}
REVIEW_KEYS = ("version", "window_hours", "account_terms", "receiver_terms")


def review_params_problem(doc) -> str | None:
    """None when `doc` is a valid parameters document, else a short word for
    what is wrong (never a value). Exactly the four keys; version 1; an
    integer window_hours in bounds; each term list 1..8 terms of exactly
    {measure, op, value}, a measure of its list, an op of REVIEW_OPS and a
    finite number in bounds (a bool is not a number here)."""
    if not isinstance(doc, dict) or set(doc) != set(REVIEW_KEYS):
        return "keys"
    if doc["version"] != 1 or isinstance(doc["version"], bool):
        return "version"
    w = doc["window_hours"]
    lo, hi = REVIEW_BOUNDS["window_hours"]
    if isinstance(w, bool) or not isinstance(w, int) or not lo <= w <= hi:
        return "window_hours"
    for key, names in (("account_terms", REVIEW_ACCOUNT_MEASURES), ("receiver_terms", REVIEW_RECEIVER_MEASURES)):
        terms = doc[key]
        tlo, thi = REVIEW_BOUNDS["terms"]
        if not isinstance(terms, list) or not tlo <= len(terms) <= thi:
            return key
        for term in terms:
            if not isinstance(term, dict) or set(term) != {"measure", "op", "value"}:
                return key
            v = term["value"]
            vlo, vhi = REVIEW_BOUNDS["value"]
            if (term["measure"] not in names or term["op"] not in REVIEW_OPS
                    or isinstance(v, bool) or not isinstance(v, (int, float))
                    or v != v or not vlo <= v <= vhi):
                return key
    return None


def review_params_digest(doc) -> str:
    """sha256 hex of the document's canonical JSON (sorted keys, separators
    ',' and ':'): what the admin route signs and the moderator log keeps."""
    import json
    return hashlib.sha256(json.dumps(doc, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode("utf-8")).hexdigest()


def trade_value(rarities, gold: int = 0) -> int:
    """The reference value of one side of a trade: each print at the public
    shard value of its rarity (an unknown rarity counts 0), gold at face."""
    return sum(int(PC_ECONOMY["shards"].get(r, 0)) for r in rarities) + int(gold or 0)


def review_measures(legs) -> dict:
    """Per other account, the neutral measures of one receiver R over a
    window. `legs` holds one (other account, value R received, value R gave,
    gold R received, gold R gave) per executed trade."""
    out = {}
    for other, v_in, v_out, g_in, g_out in legs:
        m = out.setdefault(str(other), {"value_in": 0, "value_out": 0, "gold_in": 0, "gold_out": 0, "trades": 0})
        m["value_in"] += int(v_in)
        m["value_out"] += int(v_out)
        m["gold_in"] += int(g_in)
        m["gold_out"] += int(g_out)
        m["trades"] += 1
    for m in out.values():
        m["net_in"] = m["value_in"] - m["value_out"]
        m["ratio_in_out"] = m["value_in"] / max(m["value_out"], 1)
    return out


def _review_holds(value, op, bound) -> bool:
    return {">=": value >= bound, ">": value > bound, "<=": value <= bound, "<": value < bound}[op]


def review_evaluate(doc, per_account: dict) -> tuple[bool, dict]:
    """(fires, summary). The accounts that meet EVERY account term are
    counted; the receiver measures are taken over them; it fires when EVERY
    receiver term holds. The summary holds measures, never a parameter.
    The document must have passed review_params_problem."""
    met = {o: m for o, m in per_account.items()
           if all(_review_holds(m[t["measure"]], t["op"], t["value"]) for t in doc["account_terms"])}
    agg = {"accounts": len(met),
           "value_in_sum": sum(m["value_in"] for m in met.values()),
           "net_in_sum": sum(m["net_in"] for m in met.values()),
           "gold_in_sum": sum(m["gold_in"] for m in met.values()),
           "trades_sum": sum(m["trades"] for m in met.values())}
    fires = all(_review_holds(agg[t["measure"]], t["op"], t["value"]) for t in doc["receiver_terms"])
    return fires, {"receiver": agg, "accounts": met}

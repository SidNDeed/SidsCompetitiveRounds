"""Public review vocabulary: measures and operators.

A MEASURE describes what stored seat records and match rows say (a count, a
stamp difference, a stated build). An OPERATOR is a generic comparison. Neither
opens anything. Only a rule in the private rules revision (review_rules) turns
a description into a review item, and every value such a decision depends on
is a parameter that revision supplies. This module holds no such value; the
no-tunables guard (backend/tools/review_guard.py) refuses one here, whether it
is written inline, hoisted, imported, or carried in text.

A revision names the entries it uses and binds the digest of its whole
code closure BY FILE (review_rules.code_fingerprint): this file, which holds
every entry and every sitting template, and the loader's own file. Any byte
change in either makes a revision built against the old files stale (refused)
instead of silently reinterpreted; what a change reaches, and how, does not
matter.

Sitting operators are SQL templates over the measure registry. Every number
in them is a typed bind (CAST(:x AS ...), make_interval); no LATERAL.
"""

from __future__ import annotations

# Public contract bounds (the guard pins each name and value).
CONTRACT_BOUNDS = {
    "ready_lag_s": 120,
    "edges_max": 8,
    "label_max": 16,
    "show_max": 16,
    "eval_hex": 8,
}

# Which raised-block kinds open a window: a fact of the client contract.
WINDOW_KINDS = (0, 2, 3)

# The last-reset state a sent hit carries as its final element (the amended
# since/last rule of the contract): a closed enum, a fact of the client contract. NONE: the
# copy saw no reset this game; KEYED: its last reset named a block (last_*);
# UNKEYED: its last reset was real and named no block. Each state is read as
# itself: an unkeyed reset is never read as no reset, nor as a keyed one.
RESET_NONE = 0
RESET_KEYED = 1
RESET_UNKEYED = 2
HIT_SENT_LEN = 10

# The subjects a combat rule evaluates over (combat_measures builds their rows).
COMBAT_SUBJECTS = ("combat.direction", "combat.cycle", "combat.shot", "combat.refill",
                   "combat.stat", "combat.point", "combat.block", "combat.contact",
                   "combat.top", "combat.aim", "combat.push", "combat.vchange",
                   "combat.bounce", "combat.chain", "combat.death", "combat.regen",
                   "combat.b3", "combat.tbounce", "combat.homing", "combat.react",
                   "combat.interval", "combat.refused", "combat.record")

REGISTRY: dict = {}
SEATS = 2      # the two seats of a game


class Entry:
    """One vocabulary entry. kind: measure | operator | side | row | reporter
    | population | sitting | mode | counter | mode_sitting | params | core."""

    __slots__ = ("kind", "name", "impl", "subject", "family", "args", "outputs", "data")

    def __init__(self, kind, name, impl=(), *, subject=None, family=None, args=(),
                 outputs=(), data=None):
        self.kind = kind
        self.name = name
        self.impl = tuple(impl)
        self.subject = subject
        self.family = family
        self.args = tuple(args)
        self.outputs = tuple(outputs)
        self.data = data


def _register(entry: Entry) -> Entry:
    if entry.name in REGISTRY:
        raise ValueError("duplicate review vocabulary entry: " + entry.name)
    REGISTRY[entry.name] = entry
    return entry


class AtLeast:
    """Marks a number that is known only as a lower bound: the list it was
    counted from is cut, so the true number is this one or a greater one."""


class AtLeastInt(AtLeast, int):
    """A whole number that is a lower bound; stored as a plain one; a line and
    the page say 'at least'."""


class AtLeastFloat(AtLeast, float):
    """A fraction that is a lower bound; stored as a plain one; a line and the
    page say 'at least'."""


def at_least(v, cut):
    """`v` itself, or marked as a lower bound where `cut` (something counted is
    missing from the list)."""
    if not cut:
        return v
    return AtLeastInt(v) if isinstance(v, int) else AtLeastFloat(v)


def exact(v):
    """`v`, or None where it is only a lower bound: a distance, a sum or a
    difference of one has no known value."""
    return None if isinstance(v, AtLeast) else v


# -- registration helpers ------------------------------------------------------

def measure(name, subject, family=None):
    def deco(fn):
        _register(Entry("measure", name, (fn,), subject=subject, family=family))
        return fn
    return deco


def operator(name, args):
    def deco(fn):
        _register(Entry("operator", name, (fn,), args=args))
        return fn
    return deco


def sitting_operator(name, args, outputs):
    def deco(fn):
        _register(Entry("sitting", name, (fn,), args=args, outputs=outputs))
        return fn
    return deco


def _param_family(name, keys):
    _register(Entry("params", name, data=list(keys)))


def _sitting_sql(kind, name, *parts):
    _register(Entry(kind, name, data=list(parts)))


# -- small helpers on the record lists ----------------------------------------

def wrap_diff(a: int, b: int) -> int:
    """a minus b on the wrapping int32 Photon clock."""
    return ((a - b + 2 ** 31) % 2 ** 32) - 2 ** 31


def reset_state(hs) -> int:
    """The last-reset state of one sent hit (RESET_NONE, RESET_KEYED or
    RESET_UNKEYED). An entry without that element (the shape before the
    amendment) raises: it is never read as absent, nor as keyed."""
    if len(hs) != HIT_SENT_LEN:
        raise ValueError("hit_sent entry without its last-reset state")
    return hs[HIT_SENT_LEN - 1]


def median(xs):
    xs = sorted(xs)
    if not xs:
        return None
    n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) // 2


# -- parameterised descriptions (parameters come only from a revision) ----------

_param_family("params.case_table", ("pair_lo_ms", "pair_hi_ms", "late_margin_ms", "window_ms"))
_param_family("params.one_record", ("due_margin_ms", "due_hi_ms", "edge_span_ms", "own_window_ms"))
_param_family("params.age_sum", ("budget_slack_ms",))
_param_family("params.blocks_missing", ("in_flight_ms",))


def _shooter_case(hs, br, blk, shooter, s_age, p, counts) -> str:
    """The case of one unhonoured block the shooter has a record for (the
    table in classify_blocks), decided once: `hs` the shooter's sent hit and
    `br` its received copy of the block (either may be missing), `blk` the
    block's (time, kind, ordinal). A late single is counted here."""
    tb = blk[0]
    if hs is None:
        return "incomplete" if shooter["omit"]["hit_sent"] else "hit_unmatched"
    if br is None:
        return "incomplete" if shooter["omit"]["blk_recv"] else "disagree"
    if wrap_diff(hs[1], br[3]) < 0:
        if wrap_diff(br[3], tb) > s_age + p["late_margin_ms"]:
            counts["late_single"] += 1
        return "a"
    if br[4] == 0:
        return "b"
    state = reset_state(hs)
    if state == RESET_KEYED and (hs[6], hs[7], hs[8]) == blk:
        if hs[4] >= p["window_ms"]:
            return "expired"
        if hs[5] == 0 and 0 <= hs[4] < p["window_ms"]:
            return "c"
        return "disagree"     # the shooter's own decision contradicts its relayed flag
    if state == RESET_KEYED:
        return "other_window"
    if state == RESET_UNKEYED:
        return "unkeyed_reset"
    if state == RESET_NONE:
        return "no_reset"
    raise ValueError("hit_sent last-reset state outside its closed set")


def classify_blocks(victim: dict, shooter, p: dict) -> dict:
    """The block case table for blocks the VICTIM raised. With no shooter
    record only the one-record reading exists. `p` is params.case_table.

    Once the shooter's copy had this block dispatched before the hit and its
    reset ran (neither a nor b), the sent hit's last-reset state decides how
    its since_ms and last_* are read:
    KEYED naming this block is timed against this block's window (expired, c
    or disagree), KEYED naming another block is other_window, UNKEYED (a real
    reset whose block is not named) is unkeyed_reset, and NONE (the copy saw
    no reset at its decision) is no_reset."""
    hits = [h for h in victim["hit_recv"] if h[6] == 1]
    counts = {k: 0 for k in ("honoured", "unhonoured", "a", "b", "c", "expired",
                             "other_window", "unkeyed_reset", "no_reset", "disagree",
                             "incomplete", "hit_unmatched", "no_hit", "late_single")}
    rows = []
    b_faults = shooter["blk_faults"] if shooter else None
    if shooter is not None:
        recv = {(e[0], e[1], e[2]): e for e in shooter["blk_recv"]}
        sent = {(e[0], e[1], e[2], e[3]): e for e in shooter["hit_sent"]}
        s_age = max(shooter["age"]["blk"][0], shooter["age"]["rpc"][0])
    for blk in victim["blk_sent"]:
        tb, kind, ordv = blk[0], blk[1], blk[2]
        if kind not in WINDOW_KINDS:
            continue
        h = None
        for cand in hits:
            d = wrap_diff(cand[1], tb)
            if p["pair_lo_ms"] <= d <= p["pair_hi_ms"] and (h is None or wrap_diff(cand[1], h[1]) < 0):
                h = cand
        if h is None:
            counts["no_hit"] += 1
            continue
        d = wrap_diff(h[1], tb)
        if h[5] == 1:
            counts["honoured"] += 1
            rows.append({"tb": tb, "d": d, "cls": "honoured"})
            continue
        counts["unhonoured"] += 1
        if shooter is None:
            rows.append({"tb": tb, "d": d, "cls": "unhonoured"})
            continue
        hs = sent.get((h[0], h[1], h[2], h[3]))
        br = recv.get((tb, kind, ordv))
        cls = _shooter_case(hs, br, (tb, kind, ordv), shooter, s_age, p, counts)
        counts[cls] += 1
        row = {"tb": tb, "d": d, "cls": cls}
        if br is not None:
            row["ta_minus_tb"] = wrap_diff(br[3], tb)
        if cls == "b":
            row["faults"] = b_faults
        rows.append(row)
    return {"counts": counts, "rows": rows, "blk_faults": b_faults}


def one_record_view(victim: dict, shooter, two_way_l, p_case: dict, p_one: dict) -> dict:
    """The honour edge as an OBSERVED UPPER BOUND: the smallest stamp gap among
    honoured hits. Its uncertainty is the clock and asymmetry bound; the
    shooter-side extra delay is unknown without the shooter's own record.
    `p_case` is params.case_table, `p_one` params.one_record."""
    table = classify_blocks(victim, None, p_case)
    honoured = [r["d"] for r in table["rows"] if r["cls"] == "honoured"]
    unh = [r["d"] for r in table["rows"] if r["cls"] == "unhonoured"]
    rtt_v = victim["rtt"][0]
    if shooter is not None:
        rtt_s, rtt_src = shooter["rtt"][0], "shooter_record"
    elif victim["other_pub"] is not None:
        rtt_s, rtt_src = victim["other_pub"][1], "relayed_self_statement"
    else:
        rtt_s, rtt_src = None, "unknown"
    if two_way_l is not None:
        l_hat, l_src = two_way_l, "half_reciprocal_age_sum"
    else:
        l_hat, l_src = victim["age"]["hit"][0], "one_direction_age_hit_median"
    edge = min(honoured) if honoured else None
    out = {
        "honour_edge_ms": edge,
        "honour_edge_label": "observed_upper_bound",
        "honoured_n": len(honoured),
        "uncertainty_ms": (rtt_v + rtt_s) // 2 if rtt_v and rtt_s else None,
        "uncertainty_rtt_source": rtt_src,
        "l_hat_ms": l_hat, "l_hat_source": l_src,
        "due": sum(1 for d in unh if l_hat + p_one["due_margin_ms"] <= d <= p_one["due_hi_ms"]),
        "unhonoured_inside_edge": (sum(1 for d in unh if edge < d < edge + p_one["edge_span_ms"])
                                   if edge is not None else None),
        "lowest_unhonoured_d": min(unh) if unh else None,
        "own_window_unhonoured": sum(1 for h in victim["hit_recv"]
                                     if h[6] == 1 and h[5] == 0 and 0 <= h[7] < p_one["own_window_ms"]),
        "shooter_delay_D": "unknown",
    }
    if shooter is not None:
        recv = {(e[0], e[1], e[2]): e for e in shooter["blk_recv"]}
        arr = [wrap_diff(recv[(b[0], b[1], b[2])][3], b[0]) for b in victim["blk_sent"]
               if (b[0], b[1], b[2]) in recv]
        out["shooter_recorded_arrival_ms_median"] = median(arr)
        out["shooter_delay_D"] = "estimate_from_shooter_self_record"
    return out


def age_sum(a: dict, b: dict, p) -> dict:
    """The reciprocal age sum over OVERLAPPING buckets in which neither seat's
    own offset moved: per bucket min(A from B) plus min(B from A), and the
    median sum; the offsets cancel only within one epoch on each side. With
    no params (no revision) the budget and excess are unknown."""
    ba = {e[0]: e for e in a["age_b"] if e[1] == e[2] and e[3] > 0}
    bb = {e[0]: e for e in b["age_b"] if e[1] == e[2] and e[3] > 0}
    common = sorted(set(ba) & set(bb))
    mins = [ba[i][4] + bb[i][4] for i in common]
    p50s = [ba[i][5] + bb[i][5] for i in common]
    # a ping average of 0 is a record that took no ping: no budget from it
    pings = a["rtt"][0] and b["rtt"][0]
    budget = (a["rtt"][0] + b["rtt"][0]) // 2 + p["budget_slack_ms"] if p is not None and pings else None
    mid = median(p50s)
    return {"buckets": len(common), "min_sum_median": median(mins), "sum_median": mid,
            "budget_ms": budget,
            "excess_ms": None if (mid is None or budget is None) else mid - budget}


def blocks_missing(victim: dict, shooter: dict, p: dict):
    """Window-opening blocks the victim sent that the shooter never recorded
    receiving; None when the shooter's list has omissions, which cannot prove an
    absence. A block inside the in-flight span before the victim's latest stamp
    is excluded (it may still have been in flight at game end). With the
    victim's own blocks omitted the count is a lower bound; with received hits
    omitted it is one when an excluded block hangs on the latest stamp. That
    stamp can only be later than the one kept, so a counted block stays one."""
    if shooter["omit"]["blk_recv"]:
        return None
    short = victim["omit"]["blk_sent"]
    recv = {(e[0], e[1], e[2]) for e in shooter["blk_recv"]}
    stamps = [e[0] for e in victim["blk_sent"]] + [e[1] for e in victim["hit_recv"]]
    if not stamps:
        return at_least(0, short)
    latest = stamps[0]
    for s in stamps:
        if wrap_diff(s, latest) > 0:
            latest = s
    unseen = [wrap_diff(latest, b[0]) for b in victim["blk_sent"]
              if b[1] in WINDOW_KINDS and (b[0], b[1], b[2]) not in recv]
    late = [d for d in unseen if d > p["in_flight_ms"]]
    return at_least(len(late), short or (victim["omit"]["hit_recv"] and len(late) != len(unseen)))


# -- the evaluation context ----------------------------------------------------

class Ctx:
    """One subject of one game: a seat (`i`, `r`) or the game itself (`i` None).
    `other` is the record of the seat this one names; `pair_other` is the same
    only when both records name each other (a two-record game)."""

    __slots__ = ("records", "i", "r", "other", "pair_other", "two", "match", "registry",
                 "params", "cache")

    def __init__(self, records, i, match, registry, params, cache):
        self.records = records
        self.i = i
        self.match = match
        self.registry = registry
        self.params = params
        self.cache = cache
        by_seat = {r["seat"]: r for r in records}
        self.two = len(records) == SEATS and all(r["other"] in by_seat for r in records)
        self.r = records[i] if i is not None else None
        self.other = by_seat.get(self.r["other"]) if self.r is not None else None
        self.pair_other = self.other if self.two else None


def _family_params(ctx, family):
    return ctx.params[family]


def _case_table(ctx):
    key = ("case_table", ctx.i)
    if key not in ctx.cache:
        ctx.cache[key] = classify_blocks(ctx.r["rec"], ctx.pair_other["rec"], _family_params(ctx, "params.case_table"))
    return ctx.cache[key]


def _record_age(ctx):
    key = ("age_sum", None)
    if key not in ctx.cache:
        ctx.cache[key] = age_sum(ctx.records[0]["rec"], ctx.records[1]["rec"],
                                 _family_params(ctx, "params.age_sum"))
    return ctx.cache[key]


# -- seat measures -------------------------------------------------------------

@measure("seat.index", "seat")
def m_seat_index(ctx, p):
    return ctx.i


@measure("seat.record_conflict", "seat")
def m_record_conflict(ctx, p):
    return bool(ctx.r["conflict"])


@measure("seat.build_registered", "seat")
def m_build_registered(ctx, p):
    v, var, c = ctx.r["rec"]["build"]
    return (v, var, c, ctx.r["rec"]["dll"][0]) in ctx.registry


@measure("seat.build_version", "seat")
def m_build_version(ctx, p):
    return ctx.r["rec"]["build"][0]


@measure("seat.build_variant", "seat")
def m_build_variant(ctx, p):
    return ctx.r["rec"]["build"][1]


@measure("seat.build_commit", "seat")
def m_build_commit(ctx, p):
    return ctx.r["rec"]["build"][2]


@measure("seat.dll_state", "seat")
def m_dll_state(ctx, p):
    return ctx.r["rec"]["dll"][1]


@measure("seat.compat", "seat")
def m_compat(ctx, p):
    return ctx.r["rec"]["compat"]


@measure("seat.build_header_match", "seat")
def m_build_header_match(ctx, p):
    """The request header's mod version against the record's stated build;
    unknown when no header was recorded."""
    hv = ctx.r["header_version"]
    return None if hv is None else hv == ctx.r["rec"]["build"][0]


@measure("seat.build_relayed_match", "seat")
def m_build_relayed_match(ctx, p):
    """The build the OTHER seat relayed for this one against this record's own
    statement; unknown without the other record or a relayed build."""
    if ctx.other is None or not ctx.other["rec"]["other_build"]:
        return None
    v, var, c = ctx.r["rec"]["build"]
    return ctx.other["rec"]["other_build"] == "%s|%s|%s" % (v, var, c)


@measure("seat.build_differs", "seat")
def m_build_differs(ctx, p):
    out = []
    if m_build_header_match(ctx, p) is False:
        out.append("header_version")
    if m_build_relayed_match(ctx, p) is False:
        out.append("relayed_build")
    return out


@measure("seat.published_hits", "seat")
def m_published_hits(ctx, p):
    pub = ctx.r["rec"]["other_pub"]
    return None if pub is None else pub[3]


@measure("seat.observed_hits", "seat")
def m_observed_hits(ctx, p):
    return ctx.r["rec"]["imp"][2]


@measure("seat.published_fps", "seat")
def m_published_fps(ctx, p):
    pub = ctx.r["rec"]["other_pub"]
    return None if pub is None else pub[0] or None      # 0: published without a measurement


@measure("seat.cadence_interval_median", "seat")
def m_cadence_interval(ctx, p):
    """The median time between two of the other seat's batches; None when no
    gap was measured (the four gap figures then all read 0)."""
    cad = ctx.r["rec"]["cad"]
    return cad[1] if any(cad[:-1]) else None


@measure("seat.rounds_recorded", "seat")
def m_rounds_recorded(ctx, p):
    return list(ctx.r["rec"]["rounds"])


@measure("seat.rounds_match", "seat")
def m_rounds_match(ctx, p):
    """The match row's rounds from this seat's side; unknown with no match."""
    m = ctx.match
    if m is None:
        return None
    p1, p2 = m["p1_rounds_won"], m["p2_rounds_won"]
    return [p1, p2] if ctx.r["seat"] == m["player1_id"] else [p2, p1]


@measure("seat.decided_hits", "seat")
def m_decided_hits(ctx, p):
    return ctx.r["rec"]["dec"][0]


@measure("seat.other_received_hits", "seat")
def m_other_received_hits(ctx, p):
    """What the other seat recorded receiving from this one (two records only)."""
    return None if ctx.pair_other is None else ctx.pair_other["rec"]["imp"][0]


def _case_count(ctx, cls):
    """How many of this seat's blocks fall into class `cls`; None without the other
    record, and None with received hits missing (a block's class may be another
    then). A lower bound where the seat's own blocks are missing, or where a
    block is undecided for the other seat's cut list."""
    if ctx.pair_other is None:
        return None
    counts, omit = _case_table(ctx)["counts"], ctx.r["rec"]["omit"]
    if omit["hit_recv"]:
        return None
    return at_least(counts[cls], omit["blk_sent"] or counts["incomplete"])


@measure("seat.blocks_case_a_late", "seat", "params.case_table")
def m_blocks_late(ctx, p):
    return _case_count(ctx, "late_single")


@measure("seat.blocks_case_b", "seat", "params.case_table")
def m_blocks_b(ctx, p):
    return _case_count(ctx, "b")


@measure("seat.blocks_case_c", "seat", "params.case_table")
def m_blocks_c(ctx, p):
    return _case_count(ctx, "c")


@measure("seat.shooter_block_faults", "seat", "params.case_table")
def m_shooter_faults(ctx, p):
    return None if ctx.pair_other is None else _case_table(ctx)["blk_faults"]


@measure("seat.blocks_unrecorded_by_other", "seat", "params.blocks_missing")
def m_blocks_missing(ctx, p):
    if ctx.pair_other is None:
        return None
    return blocks_missing(ctx.r["rec"], ctx.pair_other["rec"], _family_params(ctx, "params.blocks_missing"))


# -- game measures (two records) -----------------------------------------------

@measure("game.age_sum_buckets", "game", "params.age_sum")
def m_age_buckets(ctx, p):
    return _record_age(ctx)["buckets"] if ctx.two else None


@measure("game.age_sum_min_median", "game", "params.age_sum")
def m_age_min(ctx, p):
    return _record_age(ctx)["min_sum_median"] if ctx.two else None


@measure("game.age_sum_median", "game", "params.age_sum")
def m_age_median(ctx, p):
    return _record_age(ctx)["sum_median"] if ctx.two else None


@measure("game.age_sum_budget", "game", "params.age_sum")
def m_age_budget(ctx, p):
    return _record_age(ctx)["budget_ms"] if ctx.two else None


@measure("game.age_sum_excess", "game", "params.age_sum")
def m_age_excess(ctx, p):
    return _record_age(ctx)["excess_ms"] if ctx.two else None


def _drift_of(rec):
    """The drift one record measured; None when fewer than two points gave no
    line (the rate then reads 0)."""
    rate, points, _jumps = rec["drift"]
    return rate if points - 1 > 0 else None


def _drift_rate(ctx, i):
    """_drift_of one record of the game; None without both records."""
    return _drift_of(ctx.records[i]["rec"]) if ctx.two else None


@measure("game.drift_first", "game")
def m_drift_first(ctx, p):
    return _drift_rate(ctx, 0)


@measure("game.drift_second", "game")
def m_drift_second(ctx, p):
    return _drift_rate(ctx, 1)


@measure("game.drift_sum", "game")
def m_drift_sum(ctx, p):
    first, second = _drift_rate(ctx, 0), _drift_rate(ctx, 1)
    return None if first is None or second is None else first + second


@measure("game.drift_sign", "game")
def m_drift_sign(ctx, p):
    return "positive = the measured seat's stamp clock runs fast" if ctx.two else None


@measure("match.refused_figures", "game")
def m_refused_figures(ctx, p):
    """How many figures of the game's report the server refused: the entries of
    the match row's list. None without a match, and None where the row holds no
    list. It says nothing of either player."""
    held = None if ctx.match is None else ctx.match.get("refused_figures")
    return len(held) if isinstance(held, list) else None


# -- whom a measure speaks about ------------------------------------------------
#
# The words are combat_measures' own and say whom the value DESCRIBES, not whose
# record holds it: `row`, the seat whose record the row is; `other`, the other
# seat of the pair; `none`, nobody (it says how the record was made). A measure
# without an entry is open and names nobody: it sets what one seat's game says
# against what the other's says, or it is what one seat saw the other's bullets
# do to it, or a count both have a part in, or the row's own connection moves it
# (the time between the other seat's batches).
# seat.blocks_case_c: the shooter's own record says that the block's window was
# open on its copy and that it did not count the hit as blocked. The row's own
# record only says which blocks are looked at.
# match.refused_figures: what the server refused of the game's one report, which
# is of no player.
MEASURE_ABOUT = dict.fromkeys(("seat.index", "seat.record_conflict", "match.refused_figures"), "none")
MEASURE_ABOUT.update(dict.fromkeys((
    "seat.build_registered", "seat.build_version", "seat.build_variant", "seat.build_commit",
    "seat.build_header_match", "seat.dll_state", "seat.compat", "seat.decided_hits"), "row"))
MEASURE_ABOUT.update(dict.fromkeys((
    "seat.published_hits", "seat.published_fps", "seat.blocks_case_c",
    "seat.shooter_block_faults"), "other"))
# Those of them that stand in the record of the player they do NOT describe: as
# good as that record is. A flag's text says so (seat_evidence.about_words).
RELAYED = frozenset(("seat.published_hits", "seat.published_fps"))

# Whom the check of a day operator is about: the `subject`, the player whose
# games were counted (the word its stored items hold), or their `opponent`; None,
# nobody. The same values as `about` in admin_cheat_page.SITTING_KINDS (a test
# holds the two equal).
# sitting.step_ratio names nobody: it follows, over a day, the updates a player
# RECEIVED from the other one, and the connection of either of them moves that.
# The same signal within one game (seat.cadence_interval_median and the identity
# lane's cad_step_*) is open for the same reason.
SITTING_ABOUT = {
    "sitting.rate_vs_own": "subject", "sitting.binomial_vs_own": "opponent", "sitting.step_ratio": None,
    "mode.rate_vs_own_days": "subject", "mode.opponents_shortfall": "subject",
}


def player_is_lo(ctx):
    """Whether the seat a row is about is the lower id of its pair; None for
    the row of the whole game."""
    return None if ctx.r is None else str(ctx.r["seat"]) < str(ctx.r["other"])


# -- operators (generic comparisons; no defaults) ------------------------------

def _num(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise TypeError("an ordering comparison needs numbers")
    return v


def _bound_cmp(bound, rel, b):
    """What a lower bound says about the true number against `b`: nothing until
    the bound has come up to `b` (ge, lt) or above it (the others); the true
    number is there or further up, so the answer stands from then on."""
    if rel in ("ge", "lt"):
        decided = _num(bound) >= _num(b)
    elif rel in ("gt", "le", "eq", "ne"):
        decided = _num(bound) > _num(b)
    else:
        raise ValueError("unknown relation")
    return rel in ("gt", "ge", "ne") if decided else None


@operator("op.cmp", (("a", "expr"), ("rel", "rel"), ("b", "expr")))
def op_cmp(a, rel, b):
    if a is None or exact(b) is None:
        return None
    if isinstance(a, AtLeast):
        return _bound_cmp(a, rel, b)
    if rel == "eq":
        return a == b
    if rel == "ne":
        return a != b
    a, b = _num(a), _num(b)
    if rel == "gt":
        return a > b
    if rel == "ge":
        return a >= b
    if rel == "lt":
        return a < b
    if rel == "le":
        return a <= b
    raise ValueError("unknown relation")


@operator("op.truth", (("a", "expr"),))
def op_truth(a):
    if a is None:
        return None
    if not isinstance(a, bool):
        raise TypeError("op.truth needs a boolean measure")
    return a


@operator("op.in_set", (("a", "expr"), ("set", "list")))
def op_in_set(a, values):
    return None if exact(a) is None else a in values


# -- sitting measures: per-game SQL over committed match rows -------------------
# side.*: one expression per seat of the match row (the first player's, then the second's
# column); row.*: one expression for the row; reporter.*: an expression from
# the reporting seat's side. They read only match columns.

_sitting_sql("side", "side.shots_fired", "m.p1_bullets_fired", "m.p2_bullets_fired")
_sitting_sql("side", "side.shots_hit", "m.p1_bullets_hit", "m.p2_bullets_hit")
_sitting_sql("side", "side.blocks_activated", "m.p1_blocks_activated", "m.p2_blocks_activated")
_sitting_sql("side", "side.blocks_successful", "m.p1_blocks_successful", "m.p2_blocks_successful")
_sitting_sql("side", "side.opponent_ping_avg", "m.p2_ping_avg", "m.p1_ping_avg")
_sitting_sql("row", "row.duration_s", "COALESCE(m.duration_seconds, m.match_duration)")
_sitting_sql("reporter", "reporter.observed_batches",
     "CASE WHEN m.reported_by = m.player1_id THEN m.p1_obs_batches ELSE m.p2_obs_batches END")
_sitting_sql("population", "pop.completed_series",
     "JOIN ranked_series rs ON rs.id = m.series_id",
     "rs.status = 'completed' AND rs.invalidated_at IS NULL")
_sitting_sql("population", "pop.reporter_is_player", "", "m.reported_by IN (m.player1_id, m.player2_id)")

# One population, written once: ranked, not invalidated, ended inside the
# rule's window and at least the ready lag ago. UTC days explicitly.
POP_BASE = ("m.is_ranked IS TRUE AND m.invalidated_at IS NULL"
            " AND m.ended_at > now() - make_interval(days => CAST(:window_days AS int))"
            " AND m.ended_at <= now() - make_interval(secs => CAST(:lag_s AS int))")
DAY = "(ended_at AT TIME ZONE 'UTC')::date"
# Which sittings a statement returns: those of the days back from today, whoever
# asks (the two passes of the worker and the tuning tool).
SCOPE_DAYS_BACK = "d >= (now() AT TIME ZONE 'UTC')::date - CAST(:days_back AS int)"


def _pop(filters, R):
    joins, wheres = [], [POP_BASE]
    for name in filters:
        join, where = R(name, "population").data
        if join:
            joins.append(join)
        wheres.append(where)
    return " ".join(joins), " AND ".join(wheres)


def _scope(mode):
    """The days a statement returns, by the caller's word for them: there is one."""
    days = {"days_back": SCOPE_DAYS_BACK}.get(mode)
    if days is None:
        raise ValueError("unknown days")
    return days


@sitting_operator("sitting.rate_vs_own",
         (("num", "side"), ("den", "side"), ("filters", "filters"), ("window_days", "int"),
          ("elig_min_den", "int"), ("quantile", "num"), ("min_games", "int"),
          ("min_q_games", "int"), ("other_min", "int"), ("margin", "num")),
         ("subject", "opponent", "d", "n", "n_all", "n_q", "rate", "own_rate", "other_n",
          "last_mid", "q_value"))
def sit_rate_vs_own(a, R, mode):
    """Per (subject, opponent, UTC day): the subject's pooled num/den rate over
    games whose den meets the eligibility floor, how many of them reach the
    ladder quantile of all eligible games, and the subject's own rate in every
    other sitting in the window."""
    n1, n2 = R(a["num"], "side").data
    d1, d2 = R(a["den"], "side").data
    join, pop = _pop(a["filters"], R)
    return f"""
WITH g AS (
  SELECT m.id mid, m.ended_at, m.player1_id a, m.player2_id b,
         {d1} f, {n1} h FROM matches m {join} WHERE {pop}
  UNION ALL
  SELECT m.id, m.ended_at, m.player2_id, m.player1_id,
         {d2}, {n2} FROM matches m {join} WHERE {pop}),
gd AS (SELECT mid, a, b, {DAY} d, ended_at, f, h,
              COALESCE(f >= CAST(:elig_min_den AS int) AND h IS NOT NULL AND h >= 0 AND h <= f, false) elig
         FROM g),
lad AS (SELECT percentile_cont(CAST(:quantile AS float)) WITHIN GROUP (ORDER BY h::float / f) q_value
          FROM gd WHERE elig),
sit AS (SELECT a, b, d, count(*) n_all, count(*) FILTER (WHERE elig) n,
               COALESCE(sum(h) FILTER (WHERE elig), 0) hh, COALESCE(sum(f) FILTER (WHERE elig), 0) ff,
               count(*) FILTER (WHERE elig AND h::float / f >= (SELECT q_value FROM lad)) n_q,
               (array_agg(mid ORDER BY ended_at DESC))[1] last_mid
          FROM gd GROUP BY a, b, d),
acct AS (SELECT a, sum(n_all) all_n, sum(hh) all_h, sum(ff) all_f FROM sit GROUP BY a),
fl AS (SELECT s.a, s.b, s.d, s.n, s.n_all, s.n_q, s.last_mid,
              (c.all_n - s.n_all) other_n,
              CASE WHEN c.all_f - s.ff > 0 THEN (c.all_h - s.hh)::float / (c.all_f - s.ff) END own_rate,
              CASE WHEN s.ff > 0 THEN s.hh::float / s.ff END rate
         FROM sit s JOIN acct c ON c.a = s.a
        WHERE s.n >= CAST(:min_games AS int) AND s.n_q >= CAST(:min_q_games AS int))
SELECT a subject, b opponent, d, n, n_all, n_q, rate, own_rate, other_n, last_mid,
       (SELECT q_value FROM lad) q_value
  FROM fl
 WHERE (other_n < CAST(:other_min AS int) OR rate >= own_rate + CAST(:margin AS float))
   AND {_scope(mode)}"""


@sitting_operator("sitting.binomial_vs_own",
         (("trials", "side"), ("successes", "side"), ("stratify", "side"), ("edges", "edges"),
          ("strata_label", "label"), ("filters", "filters"), ("window_days", "int"),
          ("min_games", "int"), ("min_trials", "int"), ("base_min", "int"), ("z", "num")),
         ("subject", "opponent", "d", "n", "trials", "successes", "stratum", "p", "basis", "z",
          "last_mid"))
def sit_binomial_vs_own(a, R, mode):
    """Per (subject, opponent, UTC day): successes against trials, as a
    binomial deviation from the subject's own record in every other sitting,
    first within the same stratum of the stratify measure (when that history
    meets the base floor), else over all of the subject's other sittings.
    The record of the other sittings is the subject's sum less the sitting's
    own: each sum is made once, whatever the number of sittings. Where nothing
    is left it is null, as a sum over no row is: "nothing left" equals "sum 0"
    only because s keeps games with trials above zero."""
    t1, t2 = R(a["trials"], "side").data
    s1, s2 = R(a["successes"], "side").data
    x1, x2 = R(a["stratify"], "side").data
    join, pop = _pop(a["filters"], R)
    case = ["CASE WHEN xp IS NULL THEN -1"]
    for i in range(len(a["edges"])):
        case.append("WHEN xp < CAST(:edge_%d AS numeric) THEN %d" % (i, i))
    case.append("ELSE %d END" % len(a["edges"]))
    bucket = " ".join(case)
    return f"""
WITH g AS (
  SELECT m.id mid, m.ended_at, m.player1_id v, m.player2_id o, {t1} ba,
         {s1} bs, {x1} xp FROM matches m {join} WHERE {pop}
  UNION ALL
  SELECT m.id, m.ended_at, m.player2_id, m.player1_id, {t2},
         {s2}, {x2} FROM matches m {join} WHERE {pop}),
s AS (SELECT mid, v, o, {DAY} d, ended_at, ba, bs, {bucket} bk
        FROM g WHERE ba > 0 AND bs IS NOT NULL AND bs >= 0 AND bs <= ba),
sit AS (SELECT v, o, d, count(*) n, sum(ba) aa, sum(bs) ss, mode() WITHIN GROUP (ORDER BY bk) bk,
               (array_agg(mid ORDER BY ended_at DESC))[1] last_mid FROM s GROUP BY v, o, d),
sb AS (SELECT v, o, d, bk, sum(ba) aa, sum(bs) ss FROM s GROUP BY v, o, d, bk),
tb AS (SELECT v, bk, sum(aa) aa, sum(ss) ss FROM sb GROUP BY v, bk),
ta AS (SELECT v, sum(aa) aa, sum(ss) ss FROM sb GROUP BY v),
base AS (SELECT x.*,
   CAST(tb.ss - sb.ss AS bigint)::float / NULLIF(CAST(tb.aa - sb.aa AS bigint), 0) pb,
   NULLIF(CAST(tb.aa - sb.aa AS bigint), 0) nb,
   CAST(ta.ss - x.ss AS bigint)::float / NULLIF(CAST(ta.aa - x.aa AS bigint), 0) pa,
   NULLIF(CAST(ta.aa - x.aa AS bigint), 0) na
   FROM sit x JOIN ta ON ta.v = x.v
   LEFT JOIN sb ON x.bk >= 0 AND sb.v = x.v AND sb.o = x.o AND sb.d = x.d AND sb.bk = x.bk
   LEFT JOIN tb ON x.bk >= 0 AND tb.v = x.v AND tb.bk = x.bk
  WHERE x.n >= CAST(:min_games AS int) AND x.aa >= CAST(:min_trials AS int)),
z AS (SELECT v, o, d, n, aa, ss, bk, last_mid,
             CASE WHEN nb >= CAST(:base_min AS int) THEN pb
                  WHEN na >= CAST(:base_min AS int) THEN pa END p,
             CASE WHEN nb >= CAST(:base_min AS int) THEN CAST(:strata_label AS varchar)
                  WHEN na >= CAST(:base_min AS int) THEN 'all' END basis FROM base)
SELECT v subject, o opponent, d, n, aa trials, ss successes, bk stratum, p, basis,
       (ss - aa * p) / sqrt(aa * p * (1 - p)) z, last_mid
  FROM z
 WHERE p > 0 AND p < 1 AND (ss - aa * p) / sqrt(aa * p * (1 - p)) <= CAST(:z AS float)
   AND {_scope(mode)}"""


@sitting_operator("sitting.step_ratio",
         (("num", "reporter"), ("den", "row"), ("filters", "filters"), ("window_days", "int"),
          ("min_den", "int"), ("pre_rows", "int"), ("post_rows", "int"), ("low", "num"),
          ("high", "num")),
         ("subject", "opponent", "d", "steps", "min_ratio", "max_ratio", "last_mid"))
def sit_step_ratio(a, R, mode):
    """Per (reporting seat, the seat it measured, UTC day): games where the
    mean of num/den over the following rows departs from the mean over the
    preceding rows by a ratio outside [low, high]."""
    (num,) = R(a["num"], "reporter").data
    (den,) = R(a["den"], "row").data
    join, pop = _pop(a["filters"], R)
    part = "PARTITION BY meas, subj, %s ORDER BY ended_at" % DAY
    return f"""
WITH g AS (
  SELECT m.id mid, m.ended_at,
         CASE WHEN m.reported_by = m.player1_id THEN m.player1_id ELSE m.player2_id END meas,
         CASE WHEN m.reported_by = m.player1_id THEN m.player2_id ELSE m.player1_id END subj,
         ({num})::float / NULLIF({den}, 0) r
    FROM matches m {join}
   WHERE {pop} AND {den} >= CAST(:min_den AS int)),
w AS (SELECT g.*, {DAY} d,
   avg(r) OVER ({part} ROWS BETWEEN CAST(:pre_rows AS int) PRECEDING AND 1 PRECEDING) pre,
   count(r) OVER ({part} ROWS BETWEEN CAST(:pre_rows AS int) PRECEDING AND 1 PRECEDING) npre,
   avg(r) OVER ({part} ROWS BETWEEN CURRENT ROW AND CAST(:post_follow AS int) FOLLOWING) post,
   count(r) OVER ({part} ROWS BETWEEN CURRENT ROW AND CAST(:post_follow AS int) FOLLOWING) npost
   FROM g WHERE r IS NOT NULL),
st AS (SELECT meas, subj, d, mid, ended_at, post / pre ratio FROM w
        WHERE npre = CAST(:pre_rows AS int) AND npost = CAST(:post_rows AS int) AND pre > 0
          AND (post / pre < CAST(:low AS float) OR post / pre > CAST(:high AS float)))
SELECT meas subject, subj opponent, d, count(*) steps, min(ratio) min_ratio, max(ratio) max_ratio,
       (array_agg(mid ORDER BY ended_at DESC))[1] last_mid
  FROM st WHERE {_scope(mode)} GROUP BY meas, subj, d"""


# -- mode sittings: a player's UTC day of ranked 2v2 or ranked FFA ---------------
# One rule judges one mode, and a mode entry carries the mode's word, its games
# and its seat rows. The population stands inside it: a rule cannot leave out
# "ranked, ended, not invalidated". One player has one row per game he has a
# seat in: seat is his place in the game from 0 (the columns' order in a 2v2;
# ascending Steam id over EVERY seat of an FFA game), side his team (in FFA
# each player is his own), live whether the seat played to the end, f and h the
# two counters the operator names. A counter that was not reported is null
# and stays null: no operator reads it as zero.

TEAM_SEATS = ("t1a_id", "t1b_id", "t2a_id", "t2b_id")

_sitting_sql("mode", "mode.2v2", "2v2",
     "SELECT m.id mid, m.ended_at, " + ", ".join("m." + c for c in TEAM_SEATS)
     + " FROM team_matches m JOIN team_series s ON s.id = m.series_id WHERE " + POP_BASE
     + " AND s.status = 'completed' AND s.invalidated_at IS NULL",
     " UNION ALL ".join(
         "SELECT q.mid, q.ended_at, q.%s pid, %d seat, %d side, true live, {f} f, {h} h FROM gm q "
         "LEFT JOIN team_match_telemetry t ON t.match_id = q.mid AND t.player_id = q.%s"
         % (c, i, i // SEATS, c) for i, c in enumerate(TEAM_SEATS)))
_sitting_sql("mode", "mode.ffa", "ffa",
     "SELECT m.id mid, m.ended_at FROM ffa_matches m LEFT JOIN ffa_lobbies l ON l.id = m.lobby_id WHERE "
     + POP_BASE + " AND l.invalidated_at IS NULL",
     "SELECT r.mid, r.ended_at, r.pid, r.seat, r.seat side, r.live, r.f, r.h FROM ("
     "SELECT q.mid, q.ended_at, t.player_id pid, "
     "row_number() OVER (PARTITION BY q.mid ORDER BY p.steam_id COLLATE \"C\") - 1 seat, "
     "NOT t.absent AND NOT t.left_early live, {f} f, {h} h FROM gm q "
     "JOIN ffa_match_players t ON t.match_id = q.mid JOIN players p ON p.id = t.player_id) r")
_sitting_sql("counter", "counter.shots_fired", "t.bullets_fired")
_sitting_sql("counter", "counter.shots_hit", "t.bullets_hit")
_sitting_sql("counter", "counter.blocks_activated", "t.blocks_activated")
_sitting_sql("counter", "counter.blocks_successful", "t.blocks_successful")


def _mode_rows(a, R, den, num):
    """The CTE gd every mode operator reads: one row per game and seat with its
    UTC day, and ok, whether the seat COUNTS: live, both counters reported,
    something tried, no more successes than trials."""
    _word, games, seats = R(a["mode"], "mode").data
    (f,) = R(a[den], "counter").data
    (h,) = R(a[num], "counter").data
    return f"""
WITH gm AS ({games}),
g AS ({seats.format(f=f, h=h)}),
gd AS (SELECT mid, ended_at, {DAY} d, pid, seat, side, live, f, h,
              COALESCE(live AND f > 0 AND h >= 0 AND h <= f, false) ok FROM g)"""


def mode_operator(name, args, outputs):
    def deco(fn):
        _register(Entry("mode_sitting", name, (fn,), args=args, outputs=outputs))
        return fn
    return deco


@mode_operator("mode.rate_vs_own_days",
         (("mode", "mode"), ("num", "counter"), ("den", "counter"), ("window_days", "int"),
          ("min_games", "int"), ("min_trials", "int"), ("base_min", "int"), ("margin", "num"),
          ("z", "num")),
         ("d", "games", "trials", "successes", "rate", "own_rate", "own_games", "own_trials", "z",
          "seat"))
def mode_rate_vs_own_days(a, R, mode):
    """Per (player, UTC day) of one mode: the player's pooled num/den rate that
    day against the same player's rate over every OTHER day of the window in
    the same mode. The player named is the player measured."""
    rows = _mode_rows(a, R, "den", "num")
    return f"""{rows},
dy AS (SELECT pid, d, count(*) n, sum(f) aa, sum(h) hh,
              (array_agg(mid ORDER BY ended_at DESC, mid DESC))[1] last_mid,
              (array_agg(seat ORDER BY ended_at DESC, mid DESC))[1] seat
         FROM gd WHERE ok GROUP BY pid, d),
al AS (SELECT pid, sum(n) n, sum(aa) aa, sum(hh) hh FROM dy GROUP BY pid),
j AS (SELECT y.pid, y.d, y.n, y.aa, y.hh, y.last_mid, y.seat, al.n - y.n own_n, al.aa - y.aa own_aa,
             (al.hh - y.hh)::float / NULLIF(al.aa - y.aa, 0) p
        FROM dy y JOIN al ON al.pid = y.pid),
z AS (SELECT j.*, hh::float / aa rate, (hh - aa * p) / NULLIF(sqrt(aa * p * (1 - p)), 0) z
        FROM j WHERE p > 0 AND p < 1)
SELECT pid subject, d, n games, aa trials, hh successes, rate, p own_rate, own_n own_games,
       own_aa own_trials, z, seat, last_mid
  FROM z
 WHERE n >= CAST(:min_games AS int) AND aa >= CAST(:min_trials AS int)
   AND own_aa >= CAST(:base_min AS int) AND rate >= p + CAST(:margin AS float)
   AND z >= CAST(:z AS float) AND {SCOPE_DAYS_BACK}"""


@mode_operator("mode.opponents_shortfall",
         (("mode", "mode"), ("trials", "counter"), ("successes", "counter"), ("window_days", "int"),
          ("min_games", "int"), ("min_trials", "int"), ("min_opponents", "int"), ("base_min", "int"),
          ("short_z", "num"), ("z", "num")),
         ("d", "games", "opponents", "short", "trials", "successes", "expected", "z", "seat"))
def mode_opponents_shortfall(a, R, mode):
    """Per (player X, UTC day) of one mode: the successes of X's OPPONENTS in
    X's games that day against what each one's own record says, the record of
    that opponent's games of the window in which X had no seat at all. X is
    named, the opponents are the witnesses: X's own counters are not read, and
    a partner is no witness. z sums over ALL counted opponents, so one who did
    better than his own record weighs against the finding. short counts only
    the opponents who each fell short by short_z of their own; min_opponents
    is a minimum of those, and one alone never names X. not_separable lists
    every other player the same rule names that day who shares a judged game
    with X."""
    rows = _mode_rows(a, R, "trials", "successes")
    return f"""{rows},
tot AS (SELECT pid, sum(f) aa, sum(h) ss FROM gd WHERE ok GROUP BY pid),
wx AS (SELECT x.pid x, o.pid o, sum(o.f) aa, sum(o.h) ss
         FROM gd x JOIN gd o ON o.mid = x.mid AND o.pid <> x.pid WHERE o.ok GROUP BY x.pid, o.pid),
own AS (SELECT wx.x, wx.o, (tot.ss - wx.ss)::float / NULLIF(tot.aa - wx.aa, 0) p
          FROM wx JOIN tot ON tot.pid = wx.o WHERE tot.aa - wx.aa >= CAST(:base_min AS int)),
jr AS (SELECT x.pid x, x.d, x.mid, x.ended_at, x.seat, o.pid o, o.f, o.h, own.p
         FROM gd x JOIN gd o ON o.mid = x.mid AND o.side <> x.side
         JOIN own ON own.x = x.pid AND own.o = o.pid
        WHERE x.live AND o.ok AND own.p > 0 AND own.p < 1),
wt AS (SELECT x, d, o, sum(f) aa, sum(h) ss, sum(f) * p ex, sum(f) * p * (1 - p) va
         FROM jr GROUP BY x, d, o, p),
su AS (SELECT x, d, count(*) opponents,
              count(*) FILTER (WHERE (ss - ex) / NULLIF(sqrt(va), 0) <= CAST(:short_z AS float)) short,
              sum(aa) aa, sum(ss) ss, sum(ex) ex, (sum(ss) - sum(ex)) / NULLIF(sqrt(sum(va)), 0) z
         FROM wt GROUP BY x, d),
gx AS (SELECT x, d, count(DISTINCT mid) n, (array_agg(mid ORDER BY ended_at DESC, mid DESC))[1] last_mid,
              (array_agg(seat ORDER BY ended_at DESC, mid DESC))[1] seat FROM jr GROUP BY x, d),
fd AS (SELECT su.*, gx.n, gx.last_mid, gx.seat FROM su JOIN gx ON gx.x = su.x AND gx.d = su.d
        WHERE gx.n >= CAST(:min_games AS int) AND su.aa >= CAST(:min_trials AS int)
          AND su.short > 1 AND su.short >= CAST(:min_opponents AS int)
          AND su.z <= CAST(:z AS float)),
jg AS (SELECT DISTINCT x, d, mid FROM jr),
ns AS (SELECT a.x, a.d, array_agg(DISTINCT CAST(b.x AS varchar)) others
         FROM jg a JOIN jg b ON b.mid = a.mid AND b.x <> a.x
         JOIN fd ON fd.x = b.x AND fd.d = b.d GROUP BY a.x, a.d),
nd AS (SELECT fd.*, ns.others FROM fd LEFT JOIN ns ON ns.x = fd.x AND ns.d = fd.d)
SELECT x subject, d, n games, opponents, short, aa trials, ss successes, ex expected, z, seat, last_mid,
       others not_separable
  FROM nd WHERE {SCOPE_DAYS_BACK}"""


def sitting_binds(entry: Entry, args: dict) -> dict:
    """The typed binds of one sitting statement: every int and num argument,
    the strata edges one by one, the label, the ready lag, and the follow
    span the step operator derives from its own post-row count."""
    binds = {"lag_s": CONTRACT_BOUNDS["ready_lag_s"]}
    for name, kind in entry.args:
        v = args[name]
        if kind in ("int", "num", "label"):
            binds[name] = v
        elif kind == "edges":
            for i, e in enumerate(v):
                binds["edge_%d" % i] = e
    if "post_rows" in args:
        binds["post_follow"] = args["post_rows"] - 1
    return binds


# -- the admin view (descriptions only; no rule, no decision) -------------------

# The record's event lists: the only part the retention purge removes.
LIST_KEYS = ("blk_sent", "hit_recv", "blk_recv", "hit_sent", "age_b")
UNAVAILABLE_ONE_SIDED = (
    "other_seat_measurements_of_the_capable_seat",
    "both_seat_agreement (missing blocks, decided against received hits, block cases a/b/c)",
    "reciprocal_age_sum_and_drift_cross_check",
    "old_seat_build_statement (unknown: an absent build statement identifies no build)",
)
UNAVAILABLE_PURGED = (
    "list_derived_measures (event lists purged: reciprocal age sum, block case table, "
    "one-record honour edge)",
)


def game_view(records: list, match, registry, params) -> dict:
    """What the admin read shows for one game, ALWAYS: the evidence class and
    its unavailable matrix (one-sided games), each seat's retained aggregate
    fields, and the drift cross-check (two records) -- all of which survive
    the retention purge -- plus, while the event lists are still stored, the
    list-derived parts: the reciprocal age sum, the block case table and the
    one-record view per victim. After the purge those parts read
    unavailable and nothing else changes. `params` are the loaded revision's
    measure parameters; without them the parameterised parts read None."""
    by_seat = {r["seat"]: r for r in records}
    two = len(records) == SEATS and all(r["other"] in by_seat for r in records)
    lists = all(all(k in r["rec"] for k in LIST_KEYS) for r in records)
    view = {"records": len(records), "lists": "present" if lists else "purged"}
    view["aggregates"] = [{k: v for k, v in r["rec"].items() if k not in LIST_KEYS}
                          for r in records]
    l_hat = None
    p_age = (params or {}).get("params.age_sum")
    p5 = (params or {}).get("params.case_table")
    p1 = (params or {}).get("params.one_record")
    view["age_sum"] = None
    if two:
        a, b = records[0]["rec"], records[1]["rec"]
        if lists:
            s = age_sum(a, b, p_age)
            view["age_sum"] = s
            if s["sum_median"] is not None:
                l_hat = s["sum_median"] // 2
        ra, rb = _drift_of(a), _drift_of(b)
        view["drift"] = {"a_sees_b_cppm": ra, "b_sees_a_cppm": rb,
                         "sum_cppm": None if ra is None or rb is None else ra + rb,
                         "sign": "positive = the measured seat's stamp clock runs fast"}
    view["case_table"] = []
    for i, victim_r in enumerate(records):
        shooter_r = by_seat.get(victim_r["other"]) if two else None
        entry = {"victim_index": i, "counts": None, "blk_faults": None, "one_record": None}
        if p5 is not None and lists:
            table = classify_blocks(victim_r["rec"], shooter_r["rec"] if shooter_r else None, p5)
            entry["counts"], entry["blk_faults"] = table["counts"], table["blk_faults"]
            if p1 is not None:
                entry["one_record"] = one_record_view(
                    victim_r["rec"], shooter_r["rec"] if shooter_r else None, l_hat, p5, p1)
        view["case_table"].append(entry)
    view["params"] = "loaded" if params else "absent"
    unavailable = []
    if not two:
        view["evidence"] = "one_sided_legacy"
        unavailable.extend(UNAVAILABLE_ONE_SIDED)
    else:
        view["evidence"] = "two_records"
    if not lists:
        unavailable.extend(UNAVAILABLE_PURGED)
    view["unavailable"] = unavailable
    return view


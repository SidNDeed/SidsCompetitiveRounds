"""Seat evidence, server half (contract V2; migration 368).

What this module holds, and what it never does:

  * the envelope and record checks the route applies (contract sections 1-2),
  * the deterministic byte budgeter both halves share (section 4),
  * storage: the first record per (stable game key, seat), the conflict
    marker, the compat-outcome store and the release-digest registry,
  * the background worker's database passes: attaching records to their
    match, per-game evaluation and per-sitting evaluation under the loaded
    review rules revision (review_rules), the posting step, the purge,
  * the admin read.

Judging is not here. The descriptions of the evidence are the public
vocabulary in review_measures; which of them opens a review item, at what
value and with what words, is a rules revision that is not part of this
repository. With no valid revision the worker attaches records to matches and
purges on schedule, evaluates nothing and opens nothing.

Outside this lane's own tables, statements here read `matches`,
`ranked_series`, `players` and `runtime_settings`, and write only
`flagged_matches` (advisory rows, `flag_reason = 'review'`,
`auto_invalidated = false`, only for a rule the revision arms). The lane's own
tables are `seat_evidence`, `seat_evidence_games`, `seat_evidence_findings`,
`client_compat_events` and `mod_release_digests`. No statement here touches a
match result, a rating or gold; a test scans every statement of this module
and finds only reads of those. (Migration 368 also made `review_sitting_dirty`,
`review_seen` and `review_cursor`; no statement of this module names them.)

A seat's record is a statement by that seat. Nothing here turns one into a
result, a rating, a reward, a refusal or a display; at most it opens a review
item.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import math
import re
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

import review_boot  # noqa: F401 -- first: the review closure executes from source only
import review_measures as rm
import review_rules as rr
import storable_text as _sev_stx

CONTRACT = 2
RECORD_MAX_BYTES = 12288
LIST_CAP = 160
LIST_ORDER = ("blk_sent", "hit_recv", "blk_recv", "hit_sent", "age_b")
SEAT_HOURLY_CAP = 40
DETAILS_MAX_BYTES = 2048
READY_LAG_S = rm.CONTRACT_BOUNDS["ready_lag_s"]   # a match row is read only this long after it ended
SEATS = 2                      # the two seats of a game
GAME_EXPIRY_DAYS = 14          # unattached records, and attached games still missing a record
LIST_RETENTION_DAYS = 120
COMPAT_RETENTION_DAYS = 365
FINDING_RETENTION_DAYS = 365
GAMES_PER_PASS = 500           # a scheduling bound: everything left is taken by a later pass
SITTING_PASS_EVERY_S = 0       # the sitting rules run at most this often in a process; 0: in every worker pass
SWITCHES = ("seat_evidence_accept", "seat_evidence_worker", "seat_evidence_purge")
JUDGING_LOCK_MS = 5000         # a judging waits this long for a row or a table that another session holds
JUDGING_STATEMENT_MS = 60000   # and one of its statements runs this long
FIRST_READING_MS = 300000      # but the first reading of a day rule's window this long: it holds no row
COMPAT_ROWS_SHOWN = 10

_STEAM = re.compile(r"\d{15,20}")
_KEY_CHARS = re.compile(r"[!#-\[\]-~]{1,60}")     # printable ASCII without '"' and '\'
_ATTACH_SUFFIX = re.compile(r"_r\d{1,2}")
_HEX64 = re.compile(r"[0-9a-f]{64}")
_BUILD_PART = re.compile(r"[A-Za-z0-9._+\-]*")
_CAP_NAME = re.compile(r"[A-Za-z0-9_]{1,32}")
_OTHER_BUILD = re.compile(r"[ -!#-\[\]-~]{0,46}")

I32_MIN, I32_MAX = -2147483648, 2147483647
BIG = 10_000_000


class EvidenceRefused(Exception):
    """A request the route refuses: `status` is the HTTP answer, `field` names
    what failed (the client logs it; contract section 5)."""

    def __init__(self, status: int, field: str):
        super().__init__(f"{status}:{field}")
        self.status = status
        self.field = field


# -- record shape (contract section 2) ---------------------------------------

def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _I(lo, hi):
    def check(v):
        return _is_int(v) and lo <= v <= hi
    return check


def _N(inner):
    def check(v):
        return v is None or inner(v)
    return check


def _S(pattern, maxlen):
    def check(v):
        return isinstance(v, str) and len(v) <= maxlen and pattern.fullmatch(v) is not None
    return check


def _ENUM(*values):
    def check(v):
        return isinstance(v, str) and v in values
    return check


def _A(*parts):
    def check(v):
        return (isinstance(v, list) and len(v) == len(parts)
                and all(p(x) for p, x in zip(parts, v)))
    return check


def _L(entry, cap=LIST_CAP):
    def check(v):
        return isinstance(v, list) and len(v) <= cap and all(entry(x) for x in v)
    return check


def _O(spec):
    def check(v):
        return (isinstance(v, dict) and list(v.keys()) == [k for k, _ in spec]
                and all(c(v[k]) for k, c in spec))
    return check


I32 = _I(I32_MIN, I32_MAX)
CNT = _I(0, BIG)
MS = _I(-600000, 600000)
B01 = _I(0, 1)
ORD = _I(0, 255)
# The last-reset state of a sent hit, its final element (the amended B7): a
# closed enum whose wire value is the index here. review_measures holds the
# same three values under its own names; a unit test pins the two equal.
RESET_NAMES = ("none", "keyed", "unkeyed")
KIND = _I(0, 9)
PID = _I(0, I32_MAX)
SINCE = _I(-1, 600000)
DLL = _A(_S(re.compile(r"(?:[0-9a-f]{64})?"), 64), _ENUM("ok", "no_location", "read_failed"))
# The module id that the compiler wrote into the file, as the client prints one, and the file's length in bytes
DLL_ID = _A(_S(re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"), 36), _I(1, 2 ** 26))

ENTRY = {
    "blk_sent": _A(I32, KIND, ORD, MS),
    "hit_recv": _A(B01, I32, PID, ORD, I32, B01, B01, SINCE),
    "blk_recv": _A(I32, KIND, ORD, I32, B01),
    "hit_sent": _A(B01, I32, PID, ORD, SINCE, B01, I32, _I(-1, 9), ORD, _I(0, len(RESET_NAMES) - 1)),
    "age_b": _A(_I(-1, 720), _I(0, 1000000), _I(0, 1000000), CNT, MS, MS),
}

RECORD_SPEC = (
    ("schema", _I(2, 2)),
    ("t0", I32),
    ("t0_src", _ENUM("m", "o")),
    ("master", B01),
    ("ranked", B01),
    ("rounds", _A(_I(0, 9), _I(0, 9))),
    # amendment A1: OPTIONAL, and when present exactly here (after rounds)
    ("end", _ENUM("left", "other_left", "lost", "closing")),
    ("build", _A(_S(_BUILD_PART, 16), _S(_BUILD_PART, 16), _S(_BUILD_PART, 12))),
    ("dll", DLL),
    # OPTIONAL, and when present exactly here (after dll); a client sends it once an answer said RECORD_TAKES
    ("dll_id", DLL_ID),
    ("game_dll", DLL),
    ("compat", _ENUM("pass", "not_run")),
    ("foreign", _A(_I(0, 9999), _I(0, 9999))),
    ("rtt", _A(_I(0, 60000), _I(0, 60000))),
    ("offset", _A(_I(0, 1000000), _I(0, 1000000))),
    ("clk_ppm", _N(_A(_I(-1000000, 1000000), _I(-1000000, 1000000), _I(-1000000, 1000000)))),
    ("mono_send", _I(0, 2 ** 63 - 1)),
    ("age", _O((("view", _A(MS, MS, MS, CNT)), ("rpc", _A(MS, MS, MS, CNT)),
                ("hit", _A(MS, MS, CNT)), ("blk", _A(MS, MS, CNT))))),
    ("age_b", _L(ENTRY["age_b"])),
    ("drift", _A(_I(-100000000, 100000000), CNT, CNT)),
    ("cad", _A(_I(0, 600000), _I(0, 600000), _I(0, 600000), _I(0, 600000), _I(0, 600000))),
    # null: no view batch of the other player was read. Ten numbers, zeros too, are a row as before
    ("obs", _N(_A(*([CNT] * 10)))),
    ("other_build", _S(_OTHER_BUILD, 46)),
    ("other_caps", _L(_S(_CAP_NAME, 32), 64)),
    ("other_pub", _N(_A(*([CNT] * 6)))),
    ("shots", _A(CNT, CNT, CNT)),
    ("fire_floor", CNT),
    ("imp", _A(CNT, CNT, CNT)),
    ("dec", _A(CNT, CNT)),
    ("push", _A(*([CNT] * 7))),
    ("blk_sent", _L(ENTRY["blk_sent"])),
    ("hit_recv", _L(ENTRY["hit_recv"])),
    ("blk_recv", _L(ENTRY["blk_recv"])),
    ("hit_sent", _L(ENTRY["hit_sent"])),
    ("blk_faults", CNT),
    ("unpair", _A(CNT, CNT)),
    ("omit", _O(tuple((k, CNT) for k in LIST_ORDER))),
)
RECORD_KEYS = tuple(k for k, _ in RECORD_SPEC)
OPTIONAL_KEYS = ("end", "dll_id")


# blk_sent's fourth element, `own_open`, in contract 2 AS SHIPPED (1.41.0): a
# raw signed millisecond difference on the Photon clock, clamped by the
# client to the MS bound (+-600000; SeatEvidenceCore.BlkSentEntry, Ms()), and
# accepted at intake as any integer inside that bound. It has no states. Its
# three writers (plugin/SeatEvidence.cs):
#   kind 0, this seat's own block (:360 stamps ServerNow() at the block, :415
#     writes WrapDiff(that stamp, the outgoing RPC's envelope stamp)): 0, or a
#     few ms BELOW 0 when the clock ticks between the two reads;
#   kind 0 or 1, the local leg of a keyed block (:341, WrapDiff(ServerNow(),
#     the block's stamp)): 0 or a few ms ABOVE 0;
#   kind 3, an echo block (:353, WrapDiff(ServerNow(), the ROOT block's
#     stamp)): about 200 ms per echo step plus jitter.
# The record is stored byte for byte as received; no reader may treat this
# field as a two-state value (the server's derivations read elements 0-2
# only). The two-state rule the contract text once stated (0 or -200) was
# never what the client wrote, and is gone.
#
# The event invariants the contract states beyond each element's own range
# (section 2.4 and amendment A2): a path-0 hit carries no projectile identity; a received hit is always path 0 (a
# path-1 hit is one-sided by construction and is counted in `unpair`, never
# listed); and a sent hit's (since_ms, last_*) is the one pair its last-reset
# state admits (the amended B7): none = (-1, the no-block tuple [0, -1, 0]),
# keyed = (0 or more, a block: last_kind not -1), unkeyed = (0 or more, the
# no-block tuple). Any other pair is refused naming the FIRST failing rule in
# the contract's order, `hit_sent.reset_<state>_since` before
# `hit_sent.reset_<state>_last`. Those six names replace the two of the old
# if-and-only-if coupling, which an unkeyed reset could not satisfy, and the
# old `hit_sent.last` (a last_kind of -1 with a tuple other than [0, -1, 0]),
# which the three `_last` rules now cover in every state.
NO_BLOCK = (0, -1, 0)
NO_SINCE = -1


def check_events(rec) -> None:
    """Raise EvidenceRefused(422, "<list>.<field>") for the first event entry
    that breaks an enumerated or cross-field invariant. Runs after every
    entry passed its own range check (blk_sent has no invariant beyond its
    ranges: own_open is any integer in the MS bound, see above)."""
    for e in rec["hit_recv"]:
        if e[0] != 0:
            raise EvidenceRefused(422, "hit_recv.path")
        if e[2] != 0:
            raise EvidenceRefused(422, "hit_recv.pid")
    for e in rec["hit_sent"]:
        if e[0] == 0 and e[2] != 0:
            raise EvidenceRefused(422, "hit_sent.pid")
        state = RESET_NAMES[e[-1]]          # the entry bound admitted exactly ten elements
        rule = "hit_sent.reset_" + state
        if (e[4] != NO_SINCE) != (state != "none"):
            raise EvidenceRefused(422, rule + "_since")
        if state == "keyed":
            last_ok = e[7] != NO_BLOCK[1]
        else:
            last_ok = (e[6], e[7], e[8]) == NO_BLOCK
        if not last_ok:
            raise EvidenceRefused(422, rule + "_last")


def check_record(rec) -> None:
    """Raise EvidenceRefused(422, <key>) for the first key outside its bound,
    or a key set / key order other than the contract's (an OPTIONAL key is
    either absent or in its exact place); then the event invariants
    (check_events), each refused under its own field name."""
    if not isinstance(rec, dict):
        raise EvidenceRefused(422, "record")
    keys = list(rec.keys())
    want = [k for k in RECORD_KEYS if k not in OPTIONAL_KEYS or k in rec]
    if keys != want:
        missing = [k for k in want if k not in rec]
        extra = [k for k in keys if k not in RECORD_KEYS]
        raise EvidenceRefused(422, (missing or extra or ["key_order"])[0])
    for key, check in RECORD_SPEC:
        if key in rec and not check(rec[key]):
            raise EvidenceRefused(422, key)
    for name in ("dll", "game_dll"):
        sha, state = rec[name]
        if (state == "ok") != bool(sha):
            raise EvidenceRefused(422, name)
    check_events(rec)


def parse_envelope(payload) -> dict:
    """The envelope (contract section 1) after its own checks, with the record
    parsed. Raises EvidenceRefused(400/413/422, field). The signature is
    checked separately (verify_sig), after this, so a 403 never depends on
    which field a malformed body broke."""
    if not isinstance(payload, dict):
        raise EvidenceRefused(400, "body")
    if isinstance(payload, SevTwice):
        raise EvidenceRefused(400, "body_dup")
    want = {"contract", "seat_steam_id", "other_steam_id", "stable_game_key",
            "attach_key", "record", "sig"}
    if set(payload.keys()) != want:
        raise EvidenceRefused(400, "envelope_keys")
    if not _is_int(payload["contract"]) or payload["contract"] != CONTRACT:
        raise EvidenceRefused(400, "contract")
    seat, other = payload["seat_steam_id"], payload["other_steam_id"]
    if (not isinstance(seat, str) or not _STEAM.fullmatch(seat)
            or not isinstance(other, str) or not _STEAM.fullmatch(other) or seat == other):
        raise EvidenceRefused(400, "steam_ids")
    stable, attach = payload["stable_game_key"], payload["attach_key"]
    if not isinstance(stable, str) or not _KEY_CHARS.fullmatch(stable):
        raise EvidenceRefused(400, "stable_game_key")
    if (not isinstance(attach, str) or len(attach.encode("ascii", "replace")) > 64
            or not attach.startswith(stable)
            or not _ATTACH_SUFFIX.fullmatch(attach[len(stable):])):
        raise EvidenceRefused(400, "attach_key")
    sig = payload["sig"]
    if not isinstance(sig, str) or not _HEX64.fullmatch(sig):
        raise EvidenceRefused(400, "sig")
    record_text = payload["record"]
    if not isinstance(record_text, str) or not record_text:
        raise EvidenceRefused(400, "record")
    if not record_text.isascii():
        raise EvidenceRefused(422, "record_ascii")
    record_bytes = record_text.encode("ascii")
    if len(record_bytes) > RECORD_MAX_BYTES:
        raise EvidenceRefused(413, "record_bytes")
    return {"seat": seat, "other": other, "stable": stable, "attach": attach,
            "sig": sig, "record_text": record_text, "record_bytes": record_bytes}


def parse_record(env: dict) -> dict:
    """Parse and check the record of an envelope parse_envelope accepted."""
    record_storable(env["record_text"])
    rec = sev_loads(env["record_text"])
    check_record(rec)
    return rec


def record_storable(record_text: str) -> None:
    """Refuse a record whose text holds an escaped NUL or an escaped lone
    surrogate, in a name or a value at any depth (ZERO-BYTE-2). The record is
    stored as jsonb, which takes neither, and a member that a repeated name
    overwrites is in the text but not in the parse. Raises
    EvidenceRefused(422, "record_json"). The card, combat and identity clock
    records call it too."""
    if _sev_stx.stx_body_holds(record_text):
        raise EvidenceRefused(422, "record_json")


def _refuse_float(_text):
    raise EvidenceRefused(422, "record_number")


def _sev_once(pairs) -> dict:
    """One object of a record, its members in their order. A name that stands
    twice in it is refused, with equal values too: json keeps the later value,
    so the signed text would hold a value that no check read."""
    out = dict(pairs)
    if len(out) != len(pairs):
        raise EvidenceRefused(422, "record_dup")
    return out


def sev_loads(record_text: str):
    """The JSON value of a record's text, decoded once and strictly. The one
    decode of the seat, card, combat and identity clock records, and of the
    team routes (team_evidence.strict_loads). Raises EvidenceRefused(422):
    `record_dup` for a name that stands twice in one object at any depth (two
    spellings of one name are one name), `record_number` for a fraction, an
    exponent, NaN or an Infinity, `record_json` for a text that is not one
    JSON value. Of several faults the first that the decoder meets is named;
    an object's names are looked at when it closes."""
    try:
        return json.loads(record_text, object_pairs_hook=_sev_once, parse_float=_refuse_float,
                          parse_constant=_refuse_float)
    except ValueError:
        raise EvidenceRefused(422, "record_json")


class SevTwice(dict):
    """A request body in which a name stands twice, holding the later value
    of each name as json does. The envelope checks refuse it by this
    type, 400 `body_dup`."""


def sev_body(raw):
    """The JSON value of a request body (main._sev_claimed_seat). A body in
    which a name stands twice comes back as SevTwice and raises nothing, so
    the session check still comes first and the envelope check refuses it
    after that. An object INSIDE the body stays the tuple of its pairs: no
    field of the envelopes or of the compat outcome takes an object, and
    their checks refuse a tuple with the word they have for a dict. So the
    outer object alone costs a step in Python, however large the body is."""
    value = json.loads(raw, object_pairs_hook=tuple)
    if not isinstance(value, tuple):
        return value
    out = dict(value)
    return out if len(out) == len(value) else SevTwice(out)


def record_canonical(env: dict) -> str:
    """Contract section 1. New and separate from the 7-field match HMAC."""
    h = lambda b: hashlib.sha256(b).hexdigest()  # noqa: E731
    return ("seat-evidence:v2:" + env["seat"] + ":" + env["other"] + ":"
            + h(env["stable"].encode("ascii")) + ":" + h(env["attach"].encode("ascii")) + ":"
            + h(env["record_bytes"]))


def record_sign(key: str, env: dict) -> str:
    return hmac.new(key.encode(), record_canonical(env).encode(), hashlib.sha256).hexdigest()


def verify_sig(key: str, env: dict) -> bool:
    if not key:
        return False
    return hmac.compare_digest(env["sig"], record_sign(key, env))


# -- the byte budgeter (contract section 4) ----------------------------------

def _dumps(obj) -> str:
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=True)


def budget_record(rec: dict, limit: int = RECORD_MAX_BYTES) -> str:
    """The reference budgeter. `rec` holds every section-2 key in order with
    full lists (an OPTIONAL key only when present, kept in its place); returns
    the record text, <= limit bytes, with `omit` counting every entry it
    dropped. Deterministic: the same input gives the same bytes."""
    out = {k: rec[k] for k in RECORD_KEYS if k in rec or k not in OPTIONAL_KEYS}
    omit = {k: int(rec["omit"].get(k, 0)) for k in LIST_ORDER}
    for k in LIST_ORDER:
        lst = list(out[k])
        if len(lst) > LIST_CAP:
            omit[k] += len(lst) - LIST_CAP
            lst = lst[:LIST_CAP]
        out[k] = lst
    out["omit"] = omit
    body = _dumps(out)
    while len(body) > limit:
        longest = max(LIST_ORDER, key=lambda k: (len(out[k]), -LIST_ORDER.index(k)))
        if not out[longest]:
            raise ValueError("the scalar fields alone exceed the limit")
        out[longest] = out[longest][:-1]
        omit[longest] += 1
        body = _dumps(out)
    return body


# The lists a finding may hold beside its items, one entry per item:
#   subject_is_lo  whom the check is about there (true: the pair's lower id), None
#                  for both players or not known. A day's items hold this word
#                  themselves, and there it is the player whose games were counted;
#   at_least       the labels of the item's numbers that are lower bounds;
#   relayed        whether the value stands in the other player's record, where
#                  the check's rows are of either record (review_rules.evaluate_combat);
#   kept           whether the item is kept from an earlier judging (with_unanswered).
BESIDE = ("subject_is_lo", "at_least", "relayed", "kept")
# And one key of a day's finding that is no list beside the items: the sides that
# its rule set has named on that day so far, in this run or an earlier one
# (with_named_so_far). It stands where that is more than the items say now, and
# in every list that was cut, which does not say itself whom it named.
# It is for _sitting_same alone: no flag carries it (review_flag_payload names the
# keys it takes), and no page shows it.
NAMED_SO_FAR = "named_so_far"
# And one of a game's finding: the ids of the records it was found on, those the
# judging that last produced it read (judged_with). It is for same_for_finding
# alone: a later judging of the same words leaves changed_at alone (the three
# upserts pass over it, written out there), and no flag and no page shows it.
JUDGED_WITH = "judged_with"


def bounded_details(details: dict) -> dict:
    """A finding's details, at most DETAILS_MAX_BYTES serialized. A cut finding
    keeps, beside the items it keeps, their entries of the lists of BESIDE, so
    a cut list never shifts one to another item. Of a day's finding, whose items
    say themselves whose games they counted, NAMED_SO_FAR then holds every side
    that stood in the whole list, beside those it held. JUDGED_WITH stays. The
    items go from the end. The notes stay whole, or go where the first item would
    not fit beside them."""
    body = _dumps(details)
    if len(body) <= DETAILS_MAX_BYTES:
        return details
    items = list(details.get("items") or [])
    beside = {k: list(details[k]) for k in BESIDE if details.get(k)}
    named = {it.get("subject_is_lo") for it in items} | set(details.get(NAMED_SO_FAR) or ())
    so_far = {NAMED_SO_FAR: sorted(side for side in named if isinstance(side, bool))}
    so_far = so_far if so_far[NAMED_SO_FAR] else {}
    judged = details.get(JUDGED_WITH)
    so_far.update({} if judged is None else {JUDGED_WITH: judged})

    def cut(n, notes):
        out = dict({"items": items[:n], "truncated": True}, **so_far, **{k: v[:n] for k, v in beside.items() if v[:n]})
        return dict(out, notes=notes) if notes else out

    notes, n = list(details.get("notes") or []), len(items)
    if len(_dumps(cut(1, notes))) > DETAILS_MAX_BYTES:
        notes = []
    while n and len(_dumps(cut(n, notes))) > DETAILS_MAX_BYTES:
        n -= 1
    return cut(n, notes)


# -- database passes (the worker; primary only) ------------------------------

async def setting(db, key: str, default: str = "0") -> str:
    """An operational switch (whether a part of the lane runs, never what it
    judges); only the names in SWITCHES are read."""
    if key not in SWITCHES:
        raise KeyError(key)
    row = (await db.execute(text("SELECT value FROM runtime_settings WHERE key = :k"),
                            {"k": key})).first()
    return default if row is None else str(row[0])


async def upsert_finding(db, scope: str, dedup_key: str, rule_id: str, rules_rev: str,
                         match_id, details: dict) -> int:
    """One row per normalized (scope, key, rule); a repeat with the same
    details leaves changed_at alone, so idempotent re-evaluation is a no-op."""
    det = _dumps(bounded_details(details))
    row = (await db.execute(text(
        "INSERT INTO seat_evidence_findings (scope, dedup_key, rule_id, rules_rev, match_id, details) "
        "VALUES (:s, :k, :rid, :rev, CAST(:m AS uuid), CAST(:d AS jsonb)) "
        "ON CONFLICT (scope, dedup_key, rule_id) DO UPDATE SET "
        "  details = EXCLUDED.details, rules_rev = EXCLUDED.rules_rev, "
        "  match_id = COALESCE(EXCLUDED.match_id, seat_evidence_findings.match_id), "
        "  changed_at = CASE WHEN seat_evidence_findings.details - 'judged_with' = EXCLUDED.details - 'judged_with' "
        "                    THEN seat_evidence_findings.changed_at ELSE now() END, "
        "  computed_at = now() "
        "RETURNING id"), {"s": scope, "k": dedup_key, "rid": rule_id, "rev": rules_rev,
                          "m": None if match_id is None else str(match_id), "d": det})).first()
    return int(row[0])


# A finding that raised a flag is never removed, so what a later judging says of
# it is stored beside it, in two columns:
#
#   unfound_rev, unfound_at null     no later judging failed to find it
#   both set                         judged under that revision, and not found
#   unfound_at alone                 judged again and not found, but the judging
#                                    does not answer for this check
#
# Behind the revision, or alone, unfound_rev can end in a word that is not about
# the last judging. It says whom the rule set that wrote the finding (rules_rev)
# has judged since it last found it, and did not find (_own_missed says where it need not be so):
#
#   ~      everybody the finding is about
#   ~lo    the pair's lower id; for the other player it has not answered
#   ~hi    the higher id, the same
#
# Each player's answer stands from the judging that gave it: a later one without
# an answer, one under another rule set and one that answers for the other player
# alone leave it, and the second player's makes ~ of it. A revision alone that is
# the finding's own says what ~ says. What the last judging said is unfound_under.
#
# Only a row with a flag is marked. The time is clock_timestamp(), not now():
# it is compared with the row's computed_at, the start of the transaction that
# last produced the finding, and the judgings of one key follow each other.
_UNFOUND_COLUMNS = ("unfound_at", "unfound_rev")
_UNFOUND_READY = text(
    "SELECT count(*) = cardinality(CAST(:cols AS varchar[])) FROM pg_attribute "
    "WHERE attrelid = to_regclass('seat_evidence_findings') AND NOT attisdropped "
    "  AND CAST(attname AS varchar) = ANY(CAST(:cols AS varchar[]))")
UNFOUND_OWN = "~"
UNFOUND_SIDE = {True: "~lo", False: "~hi"}         # by the stored word of an item (true: the pair's lower id)


def _own_missed(unfound_at, unfound_rev, computed_at, rules_rev, now=None) -> str:
    """SQL: whom the rule set that wrote a finding has judged and not found since the finding was last found, of the
    four columns named: UNFOUND_OWN, a word of UNFOUND_SIDE, or null for nobody. The word does not say whose it is and
    is read as that rule set's; where an api that clears no marks began before one and wrote the finding after it, it
    need not be. `now`: by side, the condition that the judging which is being written down says so of that player."""
    def missed(side):
        was = "%s >= %s AND (%s = %s OR right(%s, 1) = '%s' OR right(%s, 3) = '%s')" % (
            unfound_at, computed_at, unfound_rev, rules_rev, unfound_rev, UNFOUND_OWN, unfound_rev, UNFOUND_SIDE[side])
        return "(" + was + (" OR " + now[side] if now else "") + ")"
    return "CASE WHEN %s AND %s THEN '%s' WHEN %s THEN '%s' WHEN %s THEN '%s' END" % (
        missed(True), missed(False), UNFOUND_OWN, missed(True), UNFOUND_SIDE[True], missed(False), UNFOUND_SIDE[False])


def _mark(key) -> str:
    """SQL: what unfound_rev is to hold after a judging under :rev that did not
    produce the finding. `key`, the column by which the caller lists what it
    answered for: :judged, the findings it answered for altogether; :missed_lo and
    :missed_hi, those of which it judged that one player (missed_binds).

    Of the finding's own rule set (rules_rev) it records both: an answer about
    everybody by the revision, and one about a single player by a word behind it
    (UNFOUND_SIDE), which the later runs add to. Of another rule set it records an
    answer about everybody, by the revision, and an answer about one player not at
    all, also where the next run answers for the other one: the column's 16
    characters hold one revision and one word, and the word is the own rule
    set's. The page has no answer of that set then. No item comes back by it: a
    judging keeps only items that its own rule set wrote."""
    listed = {b: key + " = ANY(CAST(:" + b + " AS varchar[]))" for b in ("judged", "missed_lo", "missed_hi")}
    own = "rules_rev = CAST(:rev AS varchar)"
    said = _own_missed("unfound_at", "unfound_rev", "computed_at", "rules_rev", {
        True: "(" + own + " AND " + listed["missed_lo"] + ")", False: "(" + own + " AND " + listed["missed_hi"] + ")"})
    return ("NULLIF(CASE WHEN " + listed["judged"] + " THEN CAST(:rev AS varchar) ELSE '' END || CASE WHEN "
            + listed["judged"] + " AND " + own + " THEN '' ELSE COALESCE(" + said + ", '') END, '')")


def missed_binds(sides) -> dict:
    """The two lists of _mark, of {what the caller lists by: the players judged and
    not found (true: the pair's lower id)}."""
    return {"missed_lo": sorted(k for k, who in sides.items() if True in who),
            "missed_hi": sorted(k for k, who in sides.items() if False in who)}


def missed_sides(word) -> frozenset:
    """The players a word of _own_missed is about (true: the pair's lower id)."""
    return frozenset(side for side, one in UNFOUND_SIDE.items() if word in (UNFOUND_OWN, one))


def unfound_under(unfound_rev):
    """The rule set of a finding's last judging, where that judging answered and
    did not find it, out of its mark; None where it gave no answer."""
    return str(unfound_rev or "").split(UNFOUND_OWN)[0] or None


_FOUND_AGAIN = text(
    "UPDATE seat_evidence_findings SET unfound_rev = NULL, unfound_at = NULL "
    "WHERE scope = :s AND flag_id IS NOT NULL AND unfound_at IS NOT NULL "
    "  AND (dedup_key, rule_id) IN "
    "      (SELECT * FROM unnest(CAST(:pk AS varchar[]), CAST(:pr AS varchar[])))")
_UNFOUND = text((
    "UPDATE seat_evidence_findings SET "
    "  unfound_rev = {mark}, "
    "  unfound_at = clock_timestamp() "
    "WHERE scope = :s AND dedup_key = ANY(CAST(:keys AS varchar[])) AND flag_id IS NOT NULL "
    "  AND (dedup_key, rule_id) NOT IN "
    "      (SELECT * FROM unnest(CAST(:pk AS varchar[]), CAST(:pr AS varchar[]))) "
    "  AND (unfound_at IS NULL OR unfound_at < computed_at OR unfound_rev IS DISTINCT FROM {mark})"
).format(mark=_mark("rule_id")))


async def unfound_ready(db) -> bool:
    """Whether the findings table has the two columns. An api that is newer
    than its database marks nothing."""
    return bool((await db.execute(_UNFOUND_READY, {"cols": list(_UNFOUND_COLUMNS)})).scalar())


def flag_rule_ids(rs, scope) -> list:
    """The ids of the revision's rules of one scope that can raise a flag."""
    return [r.id for r in rs.rules if r.scope == scope and r.effect == "flag"]


def answered_rules(tally, ids) -> list:
    """Of the rules `ids`, those that answered every row they ranged over in one
    judging, and ranged over at least one (`tally`: what the evaluator filled,
    review_rules._tally_answers). A check over a value that is not known does
    not fire and does not fail; it answers nothing for that row. The tally does
    not say whose row that was, so a rule that left one open is not among them."""
    counts = [(rid, tally.get(rid)) for rid in ids]
    return [rid for rid, t in counts if t and t["rows"] and t["answered"] == t["rows"]]


def whom_named(details):
    """The sides a stored finding names (true: the pair's lower id), from its
    list `subject_is_lo` or from that word of each item; None where the list of
    items is cut or an item does not say it: the finding may then be about
    either player. In a day's finding the word means the player whose games were
    counted, and so do the statement's rows it is held against."""
    stored = _jsonv(details)
    if not stored:
        return None
    items = list(stored.get("items") or [])
    said = list(stored.get("subject_is_lo") or [it.get("subject_is_lo") for it in items])
    if not items or stored.get("truncated") or len(said) != len(items):
        return None
    return set(said) if all(isinstance(side, bool) for side in said) else None


def named_so_far(details) -> set:
    """The sides a day's finding has named under the rule set that wrote it: those
    of its items that say it, and those of its list NAMED_SO_FAR."""
    doc = _jsonv(details) or {}
    return {side for side in [*_item_sides(doc), *(doc.get(NAMED_SO_FAR) or ())] if isinstance(side, bool)}


def with_named_so_far(stored, det) -> dict:
    """The details `det` of a day's finding with the sides that the `stored` one,
    written under the same rule set, had named so far. As they are where that adds
    nobody: so the list never changes a finding whose items do not change."""
    named = named_so_far(stored) | named_so_far(det)
    return det if named == (whom_named(det) or set()) else dict(det, **{NAMED_SO_FAR: sorted(named)})


def answered_about(rows, named) -> bool:
    """Whether a check answered for every side in `named`: each has at least one
    row that may be about it, and every such row was answered. `rows` holds
    (side, answered) of each row, the side None where the row leaves it open."""
    mine = [[ok for side, ok in rows if side is None or side == who] for who in named]
    return bool(mine) and all(oks and all(oks) for oks in mine)


_JUDGING_LIMITS = text("SELECT set_config('lock_timeout', CAST(:lt AS text), true),"
                       " set_config('statement_timeout', CAST(:st AS text), true)")


async def judging_limits(db, statement_ms=None) -> None:
    """From here to the end of the transaction no statement waits without an
    end. Every game, and every rule of a day, is judged in a transaction of its
    own (games_pass, sitting_pass and those of the other lanes): one that runs
    into a limit is rolled back and counted as an error, the next one is judged,
    and a later pass asks for this one again. It is the first statement of a
    game's visit in every lane and of the record of a failed card visit
    (card_evidence._fault). A day's rule runs it after its first reading of the
    window, which locks no row and has a longer limit of its own
    (sitting_pass), and an upload before it writes
    (upload_limits)."""
    ms = JUDGING_STATEMENT_MS if statement_ms is None else statement_ms
    await db.execute(_JUDGING_LIMITS, {"lt": str(JUDGING_LOCK_MS), "st": str(ms)})


async def purge_limits(db) -> None:
    """The first statement of a lane's purge: it waits for a held row or table
    no longer than a judging does. How long it runs is not limited: its
    statements go over whole tables, and one that is cut removes nothing."""
    await db.execute(_JUDGING_LIMITS, {"lt": str(JUDGING_LOCK_MS), "st": "0"})


@asynccontextmanager
async def upload_limits(db):
    """Around the writes of an upload, the game's row first: its transaction
    waits no longer for a held row than a judging does. One that runs into that
    limit stores nothing and is answered as one that came too often: the client
    keeps the record and sends it again after the time that answer names."""
    await judging_limits(db)
    try:
        yield
    except Exception as exc:                  # noqa: BLE001 -- all but a lock that was not given goes on
        cause = getattr(getattr(exc, "orig", None), "__cause__", None)
        if type(cause).__name__ != "LockNotAvailableError":
            raise
        await db.rollback()
        raise EvidenceRefused(429, "game_in_work") from None


@asynccontextmanager
async def purge_errors(out):
    """Around a lane's purge: an error is not raised. The purge is rolled back
    with its session, `out` holds the error's name and the server's code of it
    alone, the worker prints it and goes on to the next lane, and its next pass
    runs the purges again (purges_failed)."""
    try:
        yield
    except Exception as exc:                  # noqa: BLE001 -- named in the worker's line
        out.clear()
        code = getattr(getattr(exc, "orig", None), "sqlstate", None)
        out["error"] = type(exc).__name__ + (" " + code if code else "")
        _PURGES["failed"] = True


_PURGES = {"failed": False}


def purges_failed() -> bool:
    """Whether a lane's purge ended in an error since this was last asked."""
    failed, _PURGES["failed"] = _PURGES["failed"], False
    return failed


async def lane_pass(run):
    """What one lane's pass answers. An error of the pass itself (its first
    statements, or its closing read) is not raised: the answer then holds the
    error's name as the count of a failed visit does, the worker prints it in
    the lane's line, and the next lane runs."""
    try:
        return await run
    except Exception as exc:                  # noqa: BLE001 -- named in the worker's line
        return {"error:" + type(exc).__name__: 1}


# Whom the rule set that wrote a finding has judged since it last found it, and
# did not find (_own_missed, with its exception; missed_sides reads it): what the finding holds of
# them is then nothing that rule set says, whatever judging came behind. Null
# where the finding was found since, where only other rule sets or judgings
# without an answer came, and where the table has no such columns
# (unfound_ready): they are read out of the row as JSON, in which a column that is
# not there is null.
_MISSED = _own_missed("CAST(to_jsonb(f) ->> 'unfound_at' AS timestamptz)", "(to_jsonb(f) ->> 'unfound_rev')",
                      "f.computed_at", "f.rules_rev")


async def stored_findings(db, dedup) -> dict:
    """The stored findings of one game's key: {rule id: (details, the id of the
    flag it raised or None, the rule set it was written under, the players that
    one has judged since and not found, when a judging last found it)}. No rule
    set where those players are both (_MISSED): nothing of the finding is kept
    then, and otherwise nothing of the one player (with_unanswered_rows). The time
    stays whatever was missed, and a record that came since is new to the finding
    (same_for_finding). Read before a judging writes its findings, for that moves
    all of it."""
    rows = (await db.execute(text(
        "SELECT f.rule_id, f.details, f.flag_id, f.rules_rev, " + _MISSED + ", f.computed_at "
        "FROM seat_evidence_findings f WHERE f.scope = 'game' AND f.dedup_key = :k"), {"k": dedup})).all()
    return {r[0]: (r[1], r[2], None if r[4] == UNFOUND_OWN else r[3], missed_sides(r[4]), r[5]) for r in rows}


def row_reader(rs, build):
    """A function that reads one rule's rows once more: (side, answered) of each
    (review_rules.rows_answered). `build` makes the rows by subject; it is
    called when the first rule is read, so a judging that asks for no rule
    makes none."""
    made = []

    def read(rule):
        if not made:
            made.append(build())
        return rr.rows_answered(rs, rule, made[0].get(rule.subject, ()))
    return read


def judged_rules(rs, ids, tally, stored, produced, rows_of) -> list:
    """Of the rules `ids`, those this judging of one game answered for
    (settle_unfound's `judged`). A rule whose flagged finding says of every item
    whom it is about, and was not produced now, is answered for when every row
    that may be about one of those players was; any other rule when it answered
    every row. `stored`: the game's findings (stored_findings); `rows_of`:
    row_reader's function."""
    whole = answered_rules(tally, ids)
    out = []
    for rid in ids:
        details, flag_id = stored.get(rid, (None, None))[:2]
        named = whom_named(details) if flag_id is not None and rid not in produced else None
        if rid in whole if named is None else answered_about(rows_of(rs.rule(rid)), named):
            out.append(rid)
    return out


def judged_sides(rs, ids, stored, produced, judged, rows_of) -> dict:
    """Of the rules `ids` whose flagged finding this judging of one game did not
    produce and did not answer for altogether (`judged`: judged_rules), the
    players an item of that finding names for whom every row that may be about
    them was answered: {rule id: the sides}. Each of them was judged and not
    found, whether or not the other one could be (settle_unfound's `sides`)."""
    out = {}
    for rid in ids:
        details, flag_id = stored.get(rid, (None, None))[:2]
        named = _named_sides(details) if flag_id is not None and rid not in produced and rid not in judged else ()
        rows = rows_of(rs.rule(rid)) if named else []
        sides = {side for side in named if answered_about(rows, {side})}
        if sides:
            out[rid] = sides
    return out


KEPT_NOTE = ("One or more items are kept from an earlier judging: this time the check could not be answered for "
             "every part of the game or day that may be about the player they name.")
KEPT_WORDS = "kept from an earlier judging"
CUT_WORDS = "The list was cut: items left out may be about the other player."
CUT_WINDOW = "The list was cut."                  # a card window counts one player's hands
EITHER_LINE = "this can come from either player's connection"


def _item_sides(details) -> list:
    """The stored word of each item of a finding (true: the pair's lower id),
    None where there is none: the player it is about, in a day's finding the
    player whose games were counted (flag_sides turns that round for a flag)."""
    items = list(details.get("items") or [])
    said = list(details.get("subject_is_lo") or [it.get("subject_is_lo") for it in items])
    return said if len(said) == len(items) else [None for _it in items]


def _named_sides(details) -> set:
    """The players that at least one stored item of a finding names, though
    another item may name nobody or be cut off (whom_named says nothing then)."""
    return {side for side in _item_sides(_jsonv(details) or {}) if isinstance(side, bool)}


def with_unanswered(stored, det, answered, same_rev) -> dict:
    """The details to store for a finding a judging produced (`det`): after its
    own items those of the `stored` finding that name a player `det` has no item
    of and for whom the check was not answered (`answered`, called with the side:
    this time, or by this rule set since it last found them, stored_findings), and
    a line that says so. A player the check did answer for loses their item, and
    so does an item that names nobody.

    The stored ones are kept only if they were written under the rule set of
    this judging (`same_rev`): under another one the check may read another
    value or say of the same row that it is about somebody else, and the stored
    item would go on naming a player whom the check does not name any more.
    Under one rule set the same row gets the same word again, unless the record
    itself was replaced: the item can then stand twice, named and not, until the
    check answers for the player.

    The kept ones stand last, so a list that is too long loses them first
    (bounded_details); the list `kept` beside the items says which they are. The
    line stands only over a kept item; where none has room the finding says that
    it is cut."""
    was = dict(_jsonv(stored) or {})
    items, sides, now = list(was.get("items") or []), _item_sides(was), set(_item_sides(det))
    keep = {s for s in set(sides) - now if same_rev and isinstance(s, bool) and not answered(s)}
    at = [j for j, side in enumerate(sides) if side in keep]
    if not at:
        return det
    new = list(det["items"])
    out = dict(det, items=new + [items[j] for j in at], notes=list(det.get("notes") or []) + [KEPT_NOTE],
               kept=[False] * len(new) + [True] * len(at))
    if det.get("subject_is_lo") is not None:           # a sitting's items hold the word themselves
        out["subject_is_lo"] = list(det["subject_is_lo"]) + [sides[j] for j in at]
    for name, none in (("at_least", []), ("relayed", False)):
        if was.get(name) or det.get(name):
            old = list(was.get(name) or [none] * len(items))
            out[name] = list(det.get(name) or [none] * len(new)) + [old[j] for j in at]
    if was.get("truncated"):
        out["truncated"] = True
    out = bounded_details(out)
    return out if len(out["items"]) > len(new) and out.get("notes") else dict(det, truncated=True)


def with_unanswered_rows(stored, rule, det, rows_of, rev) -> dict:
    """with_unanswered for a finding of one game: `stored`, the game's findings
    (stored_findings); `rows_of`, row_reader's function; `rev`, the rule set of
    this judging."""
    details, _flag_id, was_rev, missed = stored.get(rule.id, (None, None, None, ()))[:4]
    return with_unanswered(details, det, lambda side: side in missed or answered_about(rows_of(rule), {side}),
                           was_rev == rev)


def _game_rows(rs, records, match, registry) -> dict:
    """The rows a game rule ranges over, by subject, as review_rules.evaluate_game
    makes them."""
    cache = {}
    return {"seat": [rm.Ctx(records, i, match, registry, rs.params, cache) for i in range(len(records))],
            "game": [rm.Ctx(records, None, match, registry, rs.params, cache)]}


async def settle_unfound(db, scope, keys, produced, rev, judged, sides, errors) -> None:
    """After a judging of `keys` (finding keys of one scope): every flagged
    finding it produced (`produced`, (key, rule id)) is cleared of its mark,
    and every flagged finding of those keys it did not produce is marked.

    The mark names the revision only for a rule in `judged` (the caller's: the
    rules that answered, judged_rules) and only when no check of the judging
    failed (`errors`, a count that does not say which check it was). Otherwise
    the mark names none: the finding was not produced, and nobody can say what
    the check would have answered. Where it could be said of one of its players,
    `sides` (judged_sides, {rule id: the sides}; the caller gives none after a
    failed check) has them, and the mark holds it where `rev` is the finding's own
    rule set. Either way it keeps what that one answered before, for each player
    (_mark). A mark that says the same already is
    left as it stands."""
    if not keys or not await unfound_ready(db):
        return
    pairs = sorted(produced)
    b = {"s": scope, "pk": [k for k, _rid in pairs], "pr": [rid for _k, rid in pairs]}
    await db.execute(_FOUND_AGAIN, b)
    await db.execute(_UNFOUND, dict(b, keys=sorted(keys), rev=rev, judged=[] if errors else sorted(judged),
                                    **missed_binds(sides)))


def _with_marks(items, marks):
    """The stored items with their lower bounds marked again, so that a line
    worded from them says "at least" as one worded from the live items does.
    `marks`: a finding's `at_least`, None where it has none."""
    if marks is None:
        return items
    return [{k: rm.at_least(v, k in low) for k, v in it.items()} for it, low in zip(items, marks)]


def flag_sides(rule, details) -> list:
    """Whom the check is about on each item of a finding (true: the pair's lower
    id), None where that is both players or not known. A day's item holds the
    player whose games were counted; where the check is about their opponent
    (review_measures.SITTING_ABOUT) it is turned round here."""
    about = "subject" if rule.sitting is None else dict(rm.SITTING_ABOUT).get(rule.sitting[0].name)
    same = {"subject": True, "opponent": False}.get(about)
    return [side == same if same is not None and isinstance(side, bool) else None
            for side in _item_sides(details)]


def about_words(rule, steam_id, seen, hands=None) -> str:
    """What a flag's line says of an item: whom it is about, and that a figure of
    it is the other player's where the check, or the item (`seen`), shows that
    one is. `hands`: the player whose card hands a window counted. A window is a
    judgement of nobody, so it is said whose hands they were and no more."""
    if hands is not None:
        return "the hands of player %s were counted" % hands
    kind = None if rule.sitting is None else rule.sitting[0].name
    if steam_id is None:
        either = kind in rm.SITTING_ABOUT and rm.SITTING_ABOUT[kind] is None
        return EITHER_LINE if either else "about both players, or not known which"
    if kind is not None:
        turned = {"opponent": True}.get(dict(rm.SITTING_ABOUT).get(kind), False)
        return "about player %s%s" % (steam_id, "; the games counted are the other player's" if turned else "")
    return "about player %s%s" % (steam_id, "; a value is from the other player's record" if seen else "")


def _line_order(sides, kept) -> list:
    """The items in the order a flag's line shows them, which has room for some
    only: a new one, the kept ones, one of each player first, then the other new
    ones. Without a kept one the items' own order."""
    old = [j for j, k in enumerate(kept) if k]
    new = [j for j, k in enumerate(kept) if not k]
    first = [j for i, j in enumerate(old) if sides[j] not in [sides[x] for x in old[:i]]]
    return new[:1] + first + [j for j in old if j not in first] + new[1:]


def window_player(dedup_key):
    """The id of the player whose hands a card window's finding counted, from its
    key (card_evidence.window_key); None for any other key."""
    head, _sep, rest = str(dedup_key).partition("card win ")
    return rest.split("|")[0] if rest and not head else None


def review_flag_payload(rs, rule, finding_id, details, pair=None, hands=None) -> dict:
    """What a posted finding carries into flagged_matches: the rule id and
    revision, the rendered line (numbers and recorded text only), the items and,
    where the finding has them, the lists beside its items (BESIDE). A list that
    does not hold one entry per item is left out.

    With `pair`, the two players' Steam ids with the lower player id's first, it
    also says whom each item is about, which `subject_is_lo` cannot tell a
    reader who has no player ids: `about_steam_ids`, one entry per item, None
    for both or not known; and the same in words BEFORE each item of the line,
    whose end the feed cuts. An item kept from an earlier judging says so there
    too, and is among the items shown. A cut list says first that it was cut:
    the players named are those of the items that are there. `hands`: the Steam
    id of the player whose hands a card window counted."""
    items = list(details.get("items") or [])
    beside = {k: list(details[k]) for k in BESIDE if details.get(k) and len(details[k]) == len(items)}
    marked = _with_marks(items, beside.get("at_least"))
    kept = beside.get("kept") or [False for _it in items]
    sides = flag_sides(rule, details) if pair is not None else []
    if pair is None and not any(kept):
        line = rs.render_line(rule, marked)
    else:
        heads = [[KEPT_WORDS] if k else [] for k in kept]
        if pair is not None:
            lower, higher = pair
            about = beside["about_steam_ids"] = [{True: lower, False: higher}.get(side) for side in sides]
            named = rule.sitting is None and any(sid is not None for sid in about)
            seen = rr.relayed_items(rule, details) if named else [False for _it in items]
            for head, sid, far in zip(heads, about, seen):
                head.append(about_words(rule, sid, far, hands))
        said = ["%s%s" % ("(%s) " % "; ".join(head) if head else "", rs.render_line(rule, [it]))
                for head, it in zip(heads, marked)]
        order = _line_order(sides or _item_sides(details), kept)
        lead = [CUT_WORDS if hands is None else CUT_WINDOW] if pair is not None and details.get("truncated") else []
        line = "\n".join(lead + [said[j] for j in order[: int(rr._BOUNDS["render_items_max"])]])
    notes = details.get("notes") or []
    if notes:
        line = "\n".join([line] + [n for n in notes if n])
    out = {"rule_id": rule.id, "rules_rev": rs.rev, "line": line, "items": items,
           "seat_finding_id": int(finding_id), **beside}
    if details.get("truncated"):
        out["truncated"] = True
    return out


_RECORD_IDS = re.compile(r"(?:^|[|,])(\d+):")       # a game's signature holds each record as its id, a colon, its marks


def same_records(was_rev, rev, was_signature, signature):
    """What a visit to a game knows of its evidence, for post_finding: True,
    another rule set judged this game and no record has come since, so this
    judging reads the same records again; False, the game is judged for the
    first time, or holds a record that the last judging did not have, whichever
    rule set that was under; None, not known (the last visit failed), or the same
    records under this rule set again, and post_finding decides by the flag
    alone. `was_rev` and `was_signature`: what the game's row holds of its last
    judging. The word is about that judging and not about the flag's last post."""
    if was_rev is None:
        return False
    had = set(_RECORD_IDS.findall(was_signature or ""))
    if had and not had.issuperset(_RECORD_IDS.findall(signature)):
        return False
    return None if was_rev == rev or not had else True


def judged_with(det, rows) -> dict:
    """The details of a game's finding with the ids of `rows`, the records this
    judging read (JUDGED_WITH)."""
    return dict(det, **{JUDGED_WITH: sorted(r["id"] for r in rows)})


def same_for_finding(stored, rule_id, rows, same):
    """What same_records says of the game (`same`), for the finding of one rule:
    False where a record among `rows`, those this judging reads, was not read by
    the judging that last found it (`stored`, stored_findings). The game's word is
    about its last judging, and there this check may have failed, or have found
    nothing, on a record that came after its flag was raised: that record is new
    to the flag all the same. The finding says which records those were
    (JUDGED_WITH). One of an earlier api does not, and there the times are
    compared, until it is found again: a record of a transaction that began before
    that judging and ended behind its read counts as read there, and one that came
    between the judging's begin and its read as new. A finding that is not stored
    yet is posted whatever this says."""
    if rule_id not in stored:
        return same
    det, found = stored[rule_id][0], stored[rule_id][4]
    had = dict(_jsonv(det) or {}).get(JUDGED_WITH)
    if isinstance(had, list):
        return False if any(r["id"] not in had for r in rows) else same
    return False if found is not None and any(r["received_at"] > found for r in rows) else same


async def posted_at(db, finding_id: int):
    """When the finding's flag was last posted; None while there is no flag, or
    while the flag is due. The flag is locked, so an acknowledgement is either in
    the answer or refused once the flag is rewritten."""
    return (await db.execute(text(
        "SELECT discord_posted_at FROM flagged_matches WHERE id = "
        "(SELECT flag_id FROM seat_evidence_findings WHERE id = :i) FOR NO KEY UPDATE"), {"i": finding_id})).scalar()


def keeps_its_post(same, was, rev):
    """Whether a posted flag whose details were rewritten stays posted. The
    caller's word (`same`) decides where there is one: a game's judging knows its
    records (same_records), a run over days its games and, under one rule set,
    whom it has named so far (_sitting_same). Without
    one: not under the rule set that wrote the details before (new evidence), and
    under another one it does."""
    return was["rules_rev"] != rev if same is None else same


# Whether a match is a game of the pair and the UTC day in a day's key, there and
# not made invalid. No other finding's key has that form: for those it is false.
_STILL_OF_THE_DAY = text(
    "SELECT EXISTS (SELECT 1 FROM matches m WHERE m.id = CAST(:m AS uuid) AND m.invalidated_at IS NULL "
    "  AND CAST(:key AS text) IN ("
    "    concat_ws('|', m.player1_id, m.player2_id, to_char(m.ended_at AT TIME ZONE 'UTC', 'YYYY-MM-DD')), "
    "    concat_ws('|', m.player2_id, m.player1_id, to_char(m.ended_at AT TIME ZONE 'UTC', 'YYYY-MM-DD'))))")


async def post_finding(db, finding_id: int, rs, same=None) -> str:
    """The posting step: a finding reaches flagged_matches (and so the admin
    Discord feed) only while the loaded revision arms its rule (`post`), and
    only for a game that ended at or after the rule's `post_since`. Under the
    finding's row lock, so two passes cannot both insert. Returns what it did.

    `same`: whether the judging read records that were judged before
    (same_for_finding), or counted games that were counted before (_sitting_same),
    from a caller that knows. A flag that was posted is not posted again for
    them, and is for one that is new, whichever rule set wrote its details last;
    and always when a game's finding names another game now, or a day's does and
    the game its flag named is no game of that day any more (the game it names
    now: which one its last post named is not kept).
    A run over days also says no where it names a player whom no run under the
    same rule set has named for that day before.
    A caller that does not know leaves it out: then the flag decides
    (keeps_its_post)."""
    f = (await db.execute(text(
        "SELECT id, scope, rule_id, match_id, dedup_key, details, flag_id FROM seat_evidence_findings "
        "WHERE id = :i FOR UPDATE"), {"i": finding_id})).mappings().first()
    if f is None or f["match_id"] is None:
        return "no_match"
    rule = rs.rule(f["rule_id"]) if rs is not None else None
    if rule is None or rule.effect != "flag" or not rule.post:
        return "shadow"
    m = (await db.execute(text(
        "SELECT m.series_id, m.ended_at, p1.steam_id s1, p2.steam_id s2, p1.id p1_id, p2.id p2_id FROM matches m "
        "JOIN players p1 ON p1.id = m.player1_id JOIN players p2 ON p2.id = m.player2_id "
        "WHERE m.id = :m"), {"m": f["match_id"]})).mappings().first()
    if m is None:
        return "no_match"
    if await any_gone(db, (m["p1_id"], m["p2_id"])):
        return "closed"
    if rule.post_since is not None and m["ended_at"] < rule.post_since:
        return "shadow"
    pair = (m["s1"], m["s2"]) if str(m["p1_id"]) < str(m["p2_id"]) else (m["s2"], m["s1"])
    hands = {str(m["p1_id"]): m["s1"], str(m["p2_id"]): m["s2"]}.get(window_player(f["dedup_key"]))
    det = _dumps(review_flag_payload(rs, rule, f["id"], dict(_jsonv(f["details"]) or {}), pair, hands))
    if f["flag_id"] is not None:
        # A reviewed flag keeps the details its verdict was given on. A change
        # of an open flag's details raises discord_evidence_revision and
        # empties discord_posted_at in the database
        # (trg_flag_discord_evidence_revision), whoever writes it: new
        # evidence is posted again. A judging of the same records under another
        # rule set rewrites them without that: the flag gets back the time it had,
        # by a statement the trigger does not fire on. A day's numbers also move with
        # the games of others, under one rule set too. A card window is rewritten
        # once for each of its games, so whose details they were does not say it
        # there: the caller does (`same`). One that was never posted
        # had none, and is posted. The row is locked before that time is read,
        # so an acknowledgement is either in it or refused for its revision.
        was = (await db.execute(text(
            "SELECT flag_details ->> 'rules_rev' rules_rev, discord_posted_at, match_id FROM flagged_matches "
            "WHERE id = :fid FOR NO KEY UPDATE"), {"fid": f["flag_id"]})).mappings().first()
        # The finding may name another game than before: the flag follows it
        # there and is posted again, for the post names its game, also where
        # its details stayed the same and the trigger does nothing. A day's flag
        # follows without that while the game it named is still one of the day:
        # what is new to a day is the caller's word (_sitting_same). A card
        # window's finding names the game visited last, and every visit to a
        # game of the window writes it: that alone is nothing new. Its flag
        # goes to that game only when it is posted for its details, and else
        # stays on the game that the post names.
        window = window_player(f["dedup_key"]) is not None
        stays = was["discord_posted_at"] is not None and keeps_its_post(same, was, rs.rev)
        if stays and not window and was["match_id"] != f["match_id"]:
            stays = (await db.execute(_STILL_OF_THE_DAY, {"m": was["match_id"], "key": f["dedup_key"]})).scalar()
        written = (await db.execute(text(
            "UPDATE flagged_matches SET flag_details = CAST(:d AS jsonb), "
            "  match_id = CASE WHEN CAST(:hold AS boolean) THEN match_id ELSE CAST(:m AS uuid) END, "
            "  series_id = CASE WHEN CAST(:hold AS boolean) THEN series_id ELSE CAST(:s AS uuid) END, "
            "  player_steam_ids = CASE WHEN CAST(:hold AS boolean) THEN player_steam_ids "
            "                          ELSE CAST(:ids AS varchar[]) END, "
            "  discord_posted_at = CASE WHEN match_id = CAST(:m AS uuid) THEN discord_posted_at END, "
            "  discord_evidence_revision = discord_evidence_revision "
            "    + CASE WHEN flag_details IS NOT DISTINCT FROM CAST(:d AS jsonb) THEN 1 ELSE 0 END "
            "WHERE id = :fid AND reviewed_at IS NULL "
            "  AND (flag_details IS DISTINCT FROM CAST(:d AS jsonb) "
            "       OR (match_id IS DISTINCT FROM CAST(:m AS uuid) AND NOT CAST(:window AS boolean)))"),
            {"d": det, "fid": f["flag_id"], "m": f["match_id"], "s": m["series_id"],
             "ids": [m["s1"], m["s2"]], "window": window, "hold": window and stays})).rowcount
        if written and stays:
            await db.execute(text(
                "UPDATE flagged_matches SET discord_posted_at = CAST(:at AS timestamptz) WHERE id = :fid"),
                {"at": was["discord_posted_at"], "fid": f["flag_id"]})
        return "updated"
    fid = (await db.execute(text(
        "INSERT INTO flagged_matches (id, match_id, series_id, player_steam_ids, flag_reason, "
        "  flag_details, auto_invalidated, restoration_required, discord_evidence_revision, created_at) "
        "VALUES (gen_random_uuid(), :m, :s, CAST(:ids AS varchar[]), 'review', CAST(:d AS jsonb), "
        "  false, false, :one, now()) RETURNING id"),
        {"m": f["match_id"], "s": m["series_id"], "ids": [m["s1"], m["s2"]], "one": 1,
         "d": det})).scalar_one()
    await db.execute(text("UPDATE seat_evidence_findings SET flag_id = :fid WHERE id = :i"),
                     {"fid": fid, "i": finding_id})
    return "posted"


async def _registry(db) -> set:
    rows = (await db.execute(text(
        "SELECT version, variant, commit_sha, dll_sha256 FROM mod_release_digests"))).all()
    return {(r[0], r[1], r[2], r[3]) for r in rows}


# A game is CLOSED FOR JUDGING when one of its players has deleted the account
# (players.deleted_at): no lane judges it again, nor for the first time, and what
# is stored about its other players stays as it is, also under a later rule set.
# Without the deleted account's record a second judging would answer from half a
# game and take findings and sums from the player who is still there. It is tied
# to its match all the same, or the retention would remove the records of the
# player who is still there as records of no match. The question is asked where a
# judge takes its candidates (open_or_untied), before a visit, which then runs as
# without a rule set, and as the last statement before a judging's commit (visit).
# All that the judging read was read before that, so a deletion which ends in
# between is seen there, and the judging is rolled back. A deletion that has not
# ended is not seen by it: no_deletion_runs asks for those first. What is
# compared there is the list of all deleted accounts and not the game's two: a
# judging can also read a player's other games (a card window, a day), and which
# of those are closed hangs on accounts that are not in the game it judges.

def open_pair(a: str, b: str) -> str:
    """The SQL condition that neither player (two columns) is deleted."""
    return ("NOT EXISTS (SELECT 1 FROM players gone WHERE gone.deleted_at IS NOT NULL "
            "AND gone.id IN (%s, %s))" % (a, b))


def open_or_untied(a: str, b: str) -> str:
    """The same in a lane's candidate query, whose game row is `g`: a closed
    game comes until it is tied to its match."""
    return "(" + open_pair(a, b) + " OR (g.match_id IS NULL AND g.finalized_at IS NULL))"


class GameClosed(Exception):
    """A deletion closed a game while a day rule read it: the run is rolled back."""


async def any_gone(db, ids) -> bool:
    """Whether one of these players (ids) has deleted the account."""
    return bool((await db.execute(text(
        "SELECT EXISTS (SELECT 1 FROM players WHERE deleted_at IS NOT NULL AND id = ANY(CAST(:ids AS uuid[])))"),
        {"ids": [str(i) for i in ids]})).scalar())


# Every account deletion holds this key from before its first row lock to its commit (main.delete_player_data);
# the card pool's snapshot holds it for some moments once a day.
_NO_DELETION = text("SELECT pg_try_advisory_xact_lock_shared(hashtext('pc_snapshot'))")


async def no_deletion_runs(db) -> bool:
    """The first half of a judging's last question, asked before who is deleted.
    True: no deletion is under way, and one that begins now waits for this
    transaction's commit and then sees what it wrote. False: one is under way. It may
    have looked already and would miss this judging, which is therefore rolled
    back; the next pass judges again or finds the game closed. It never waits, so
    the rows held here stand in no circle; nothing but that question and the commit
    comes behind it."""
    return bool((await db.execute(_NO_DELETION)).scalar())


async def visit(db, ids, rs, judge) -> tuple:
    """One visit of a game of the players `ids`, to its end: `judge(rs)`, for a
    closed game `judge(None)`, which ties the records to the match and judges
    nothing. Rolled back when any account was deleted while it was judged, or when
    a deletion is under way at its end; the next pass judges it again."""
    gone = await gone_ids(db)
    rs = rs if gone.isdisjoint(str(i) for i in ids) else None
    answer = await judge(rs)
    if rs is not None and (not await no_deletion_runs(db) or await gone_ids(db) != gone):
        await db.rollback()
        return "closed", 0, 0, False
    await db.commit()
    return answer


async def gone_ids(db) -> frozenset:
    """The ids of all deleted accounts, as text."""
    return frozenset((await db.execute(text(
        "SELECT CAST(id AS text) FROM players WHERE deleted_at IS NOT NULL"))).scalars().all())


# The games of a lane whose last visit failed, each with the time of that visit:
# lane -> key -> time. A visit that ends writes its time on the game's row
# (processed_at). One that fails is rolled back and leaves no time there, so its
# game would stand first in every pass; its time is kept here. The candidate
# query orders by the later of the two (failed_games), so there is one queue and
# every visit, ended or failed, sends its game to the end of it. Nothing is
# stored and no reader sees it.
# An entry goes in two cases and in no other: a visit of its game ended
# (visit_ended), or the game waits for work no more, which the candidates of a
# pass show (_passed_over). There is no cap by count and no age: an entry that
# went while its game waits would put that game first again, and it could keep
# the others out, however long the queue takes to come round.
# What bounds the memory: a game has one entry at most, and the entry of a game
# that waits no more goes once the queue has come past its time. So the list
# holds games that wait and those that stopped waiting since the queue last came
# past them. A pass filled by new games alone (say_new_alone) does not move the
# queue on, and takes nothing out. A game that waits again after its entry went
# stands where the time on its row puts it, as after a restart. Twenty-five
# thousand entries take about seven megabytes here and are about four in the
# query's binds.
_FAILED_GAMES = {}


def failed_games(lane) -> dict:
    """The two binds of a lane's candidate query: the keys (their parts as text,
    joined by a bar) and the time of each one's failed visit. A key stands there
    once, so joining them adds no row.

    GUARANTEED, in one process with the worker on: a game that waits for work is
    visited again after at most N / GAMES_PER_PASS passes, rounded up, that visit
    every game they took, where N is the number of games that wait for work at
    any time until then, itself included, because each other game can stand
    before it once and then stands behind it. A game never visited stands before
    all, so N has an end only while fewer than GAMES_PER_PASS new ones come in
    each pass. A pass that breaks off changes the count and not the order. A
    restart forgets these times: each failed game may then stand before the
    others once more, and none is lost.

    The times here are this process's and processed_at is the database's, two
    readings of one host's clock. Were they some seconds apart, a game's place
    would move by the games visited in those seconds, and nothing else: the times
    are compared for the order alone, and decide no result."""
    kept = _FAILED_GAMES.setdefault(lane, {})
    return {"fk": list(kept), "ft": list(kept.values())}


def _passed_over(lane, cands, limit) -> None:
    """Forget the failed visits of the lane's games that wait for work no more.

    `cands` are the lane's candidates in the queue's order, at most `limit`: the
    parts of the key first, the time of the last visit last. Fewer than `limit`
    are all the games that wait. As many are all that wait and were last visited
    before the last one was: an entry with an earlier time whose game is not
    among them is of a game that does not wait. Where the last one is a new game
    they say nothing of the games visited before, and nothing goes. The times
    compared are the ones the query put in order, so no clock has a part in it."""
    kept = _FAILED_GAMES.setdefault(lane, {})
    waiting = {"|".join(str(part) for part in row[:3]) for row in cands}
    everyone = len(cands) < limit
    front = cands[-1][-1] if cands else None
    for key in [k for k, at in kept.items()
                if k not in waiting and (everyone or (front is not None and at < front))]:
        del kept[key]


def say_new_alone(lane, cands, limit) -> None:
    """Called with a pass's candidates before the first visit, which also say
    whose failed visit can be forgotten (_passed_over).

    One log line when a lane's pass is filled by new games alone: as many
    candidates as it takes, and none of them visited before (the last column of
    a candidate query is the time of the last visit, null when there was none,
    and after a restart for a game whose only visits failed).
    No game visited before has a turn in such a pass, so while they come one
    after the other the count of passes that failed_games gives has no end."""
    _passed_over(lane, cands, limit)
    if cands and len(cands) >= limit and all(row[-1] is None for row in cands):
        print(f"[REVIEW-QUEUE] {lane}: this pass is filled by {len(cands)} new games alone, "
              "none visited before has a turn", flush=True)


def visit_ended(lane, *key) -> None:
    """A visit of the game ended, or its failure was recorded on the game's row."""
    _FAILED_GAMES.setdefault(lane, {}).pop("|".join(str(part) for part in key), None)


def visit_failed(lane, *key) -> None:
    """A visit of the game failed and its row has no time of it. `key` is what
    the lane's candidate query puts together, part by part."""
    _FAILED_GAMES.setdefault(lane, {})["|".join(str(part) for part in key)] = datetime.now(timezone.utc)


# Games waiting for work, the one visited longest ago first, whether that visit
# ended (processed_at) or failed (:fk and :ft, failed_games); GREATEST passes
# over a time that is missing, and a game never visited stands before all. So a
# new game is taken in the next pass while fewer than GAMES_PER_PASS new ones
# wait, and a game visited before waits at most as many passes (main.
# REVIEW_PASS_S apart) as GAMES_PER_PASS goes into the number that wait. With a
# revision loaded: every game not yet final, and every final game still
# holding its lists whose last evaluation was under another revision. With none:
# only games not yet attached to their match (attachment continues; nothing is
# evaluated).
_CANDIDATES = text(
    "SELECT e.stable_game_key k, LEAST(e.seat_player_id, e.other_player_id) lo, "
    "       GREATEST(e.seat_player_id, e.other_player_id) hi, max(e.received_at) rx, "
    "       GREATEST(min(g.processed_at), min(u.t)) seen "
    "  FROM seat_evidence e "
    "  LEFT JOIN seat_evidence_games g ON g.stable_game_key = e.stable_game_key "
    "   AND g.pair_lo = LEAST(e.seat_player_id, e.other_player_id) "
    "   AND g.pair_hi = GREATEST(e.seat_player_id, e.other_player_id) "
    "  LEFT JOIN unnest(CAST(:fk AS text[]), CAST(:ft AS timestamptz[])) AS u(k, t) "
    "    ON u.k = CAST(e.stable_game_key AS text) "
    "            || '|' || CAST(LEAST(e.seat_player_id, e.other_player_id) AS text) "
    "            || '|' || CAST(GREATEST(e.seat_player_id, e.other_player_id) AS text) "
    " WHERE ((CAST(:rev AS varchar) IS NULL AND g.finalized_at IS NULL AND g.match_id IS NULL) "
    "    OR (CAST(:rev AS varchar) IS NOT NULL AND (g.finalized_at IS NULL "
    "        OR (g.evaluated_rev IS DISTINCT FROM CAST(:rev AS varchar) AND e.lists_purged_at IS NULL)))) "
    "   AND " + open_or_untied("e.seat_player_id", "e.other_player_id") + " "
    " GROUP BY e.stable_game_key, LEAST(e.seat_player_id, e.other_player_id), "
    "          GREATEST(e.seat_player_id, e.other_player_id) "
    " ORDER BY seen NULLS FIRST, rx LIMIT CAST(:lim AS int)")


def attached_records(rows, match) -> tuple:
    """The rows whose OWN attach key is the selected match's exact
    photon_room_id, and the rest. Only the first list is ever evaluated
    against that match: a record carrying another key (a different report id
    for the same stable game) stays incomplete, and is never read as evidence
    about a match its own key does not name."""
    if match is None:
        return [], list(rows)
    room = match["photon_room_id"]
    return ([r for r in rows if r["attach_key"] == room],
            [r for r in rows if r["attach_key"] != room])


async def evaluate_one(db, key: str, lo, hi, registry, rs) -> tuple:
    """One game, in the caller's transaction. Attaches the records to their
    ranked match (one ended at least READY_LAG_S ago); each record is
    evaluated only against the match its own attach key names exactly
    (attached_records). With a revision loaded, re-evaluates when the
    readiness signature (attached match, record set, conflict markers, which
    records the match's key names) or the revision changed; marks the game
    final once the match is attached AND both records name it, its age passed
    GAME_EXPIRY_DAYS, or its lists were purged. A game with no match is never
    final; the purge removes it after expiry. With no revision it attaches and
    evaluates nothing. Returns (state, fired, rule errors, evaluated)."""
    await judging_limits(db)
    await db.execute(text(
        "INSERT INTO seat_evidence_games (stable_game_key, pair_lo, pair_hi) "
        "VALUES (:k, :lo, :hi) ON CONFLICT DO NOTHING"), {"k": key, "lo": lo, "hi": hi})
    g = (await db.execute(text(
        "SELECT signature, first_seen_at, finalized_at, evaluated_rev, match_id FROM seat_evidence_games "
        "WHERE stable_game_key = :k AND pair_lo = :lo AND pair_hi = :hi FOR UPDATE"),
        {"k": key, "lo": lo, "hi": hi})).mappings().first()
    rev = rs.rev if rs is not None else None
    if g["finalized_at"] is not None and (rev is None or g["evaluated_rev"] == rev):
        return "final", 0, 0, False
    rows = (await db.execute(text(
        "SELECT id, seat_player_id, other_player_id, attach_key, payload, header_mod_version, "
        "       conflict_at, received_at FROM seat_evidence "
        "WHERE stable_game_key = :k AND LEAST(seat_player_id, other_player_id) = :lo "
        "  AND GREATEST(seat_player_id, other_player_id) = :hi ORDER BY id"),
        {"k": key, "lo": lo, "hi": hi})).mappings().all()
    if not rows:
        return "empty", 0, 0, False
    keys = sorted({r["attach_key"] for r in rows})
    match = (await db.execute(text(
        "SELECT id, player1_id, player2_id, p1_rounds_won, p2_rounds_won, ended_at, photon_room_id "
        "FROM matches "
        "WHERE photon_room_id = ANY(CAST(:keys AS varchar[])) AND is_ranked IS TRUE "
        "  AND ((player1_id = :lo AND player2_id = :hi) OR (player1_id = :hi AND player2_id = :lo)) "
        "  AND ended_at <= now() - make_interval(secs => CAST(:lag AS int)) "
        "ORDER BY ended_at LIMIT 1"),
        {"keys": keys, "lo": lo, "hi": hi, "lag": READY_LAG_S})).mappings().first()
    if rs is None:
        await db.execute(text(
            "UPDATE seat_evidence_games SET match_id = :m, processed_at = now() "
            "WHERE stable_game_key = :k AND pair_lo = :lo AND pair_hi = :hi"),
            {"m": match["id"] if match else None, "k": key, "lo": lo, "hi": hi})
        return ("attached" if match else "waiting"), 0, 0, False
    named, other_key = attached_records(rows, match)
    named_ids = {r["id"] for r in named}
    sig = "%s|%s" % (match["id"] if match else "-",
                     ",".join("%d:%d:%d" % (r["id"], 1 if r["conflict_at"] else 0,
                                            1 if r["id"] in named_ids else 0) for r in rows))
    now = datetime.now(timezone.utc)
    expired = (g["first_seen_at"] < now - timedelta(days=GAME_EXPIRY_DAYS))
    if sig == g["signature"] and g["evaluated_rev"] == rev and not (expired and match is not None):
        await db.execute(text(
            "UPDATE seat_evidence_games SET processed_at = now() "
            "WHERE stable_game_key = :k AND pair_lo = :lo AND pair_hi = :hi"),
            {"k": key, "lo": lo, "hi": hi})
        return "unchanged", 0, 0, False
    records = [{"seat": r["seat_player_id"], "other": r["other_player_id"],
                "rec": _jsonv(r["payload"]), "header_version": r["header_mod_version"],
                "conflict": r["conflict_at"] is not None} for r in named] if match is not None else []
    purged = any(not _has_lists(r["rec"]) for r in records)     # lists purged: nothing left to compare
    final = purged or (match is not None and ((len(named) >= SEATS and not other_key) or expired))
    fired = errors = 0
    evaluated = None
    if records and not purged:
        # Off the event loop: evaluation is CPU work bounded by the
        # revision's work cap.
        tally = {}
        findings, _fired, raised = await asyncio.to_thread(
            rs.evaluate_game, records, dict(match), registry, None, tally)
        errors = raised
        dedup = "%s|%s|%s" % (key, lo, hi)
        stored = await stored_findings(db, dedup)
        same = same_records(g["evaluated_rev"], rev, g["signature"], sig)
        rows_of = row_reader(rs, lambda: _game_rows(rs, records, dict(match), registry))
        produced = set()
        for rule, det in findings:
            det = with_unanswered_rows(stored, rule, judged_with(det, named), rows_of, rev)
            fid = await upsert_finding(db, "game", dedup, rule.id, rev, match["id"], det)
            produced.add(rule.id)
            await post_finding(db, fid, rs, same_for_finding(stored, rule.id, named, same))
        fired = len(findings)
        # The evaluator says how many rules raised, not which. A rule that
        # raised gave no answer, so then no finding of the game is removed:
        # each keeps its text, its revision and its times until an evaluation
        # in which no rule raised.
        if not raised:
            await db.execute(text(
                "DELETE FROM seat_evidence_findings WHERE scope = 'game' AND dedup_key = :k "
                "AND flag_id IS NULL AND NOT (rule_id = ANY(CAST(:ids AS varchar[])))"),
                {"k": dedup, "ids": sorted(produced) or [""]})
        ids = flag_rule_ids(rs, "game")
        judged = () if raised else judged_rules(rs, ids, tally, stored, produced, rows_of)
        sides = {} if raised else judged_sides(rs, ids, stored, produced, judged, rows_of)
        await settle_unfound(db, "game", [dedup], {(dedup, rid) for rid in produced}, rev, judged, sides, errors)
        evaluated = rev
    await db.execute(text(
        "UPDATE seat_evidence_games SET match_id = :m, signature = :s, processed_at = now(), "
        "  evaluated_rev = COALESCE(CAST(:ev AS varchar), evaluated_rev), "
        "  finalized_at = CASE WHEN :f THEN COALESCE(finalized_at, now()) ELSE NULL END "
        "WHERE stable_game_key = :k AND pair_lo = :lo AND pair_hi = :hi"),
        {"m": match["id"] if match else None, "s": sig, "f": bool(final), "ev": evaluated,
         "k": key, "lo": lo, "hi": hi})
    state = "final" if final else ("evaluated" if match else "waiting")
    return state, fired, errors, evaluated is not None


def _jsonv(v):
    """A jsonb value as Python, whichever form the driver returned it in."""
    return json.loads(v) if isinstance(v, (str, bytes)) else v


def _has_lists(rec) -> bool:
    return all(k in rec for k in LIST_ORDER)


async def games_pass(session_factory, state=None, limit: int = GAMES_PER_PASS) -> dict:
    """Games waiting for work, each in its own transaction so one bad game
    cannot hold back the rest. `state` is review_rules' published state; its
    ruleset is None unless a revision is loaded. A visit that failed sends its
    game to the end of the queue like any other (failed_games)."""
    rs = state.ruleset if state is not None else None
    stats = {"evaluated": 0, "fired": 0, "rule_errors": 0}
    async with session_factory() as db:
        if await setting(db, "seat_evidence_worker") != "1":
            return {"off": 1}
        cands = (await db.execute(_CANDIDATES, dict(failed_games("seat"), lim=limit,
                                                    rev=rs.rev if rs else None))).all()
        registry = await _registry(db)
    say_new_alone("seat", cands, limit)
    for key, lo, hi, *_ in cands:
        async with session_factory() as db:
            try:
                st, fired, errors, done = await visit(
                    db, (lo, hi), rs, lambda rules: evaluate_one(db, key, lo, hi, registry, rules))
                visit_ended("seat", key, lo, hi)
            except Exception as exc:          # noqa: BLE001 -- counted, next game
                visit_failed("seat", key, lo, hi)
                await db.rollback()
                st, fired, errors, done = "error:" + type(exc).__name__, 0, 0, False
        stats[st] = stats.get(st, 0) + 1
        stats["evaluated"] += 1 if done and st != "evaluated" else 0
        stats["fired"] += fired
        stats["rule_errors"] += errors
    return stats


# The unposted findings of one sitting rule, on the days its run judged, that the
# run did not produce. The day is the last part of a sitting finding's key
# (review_rules.sitting_items). Card and combat findings share the table and the
# scope word; their keys hold a space, which no seat key can, so the key form
# names the domain here as it does in purge_pass.
_SITTING_NOT_PRODUCED = text(
    "DELETE FROM seat_evidence_findings "
    "WHERE scope = 'sitting' AND rule_id = :rid AND flag_id IS NULL AND dedup_key NOT LIKE '% %' "
    "  AND substring(dedup_key from '[^|]*$') COLLATE \"C\" "
    "      >= to_char((now() AT TIME ZONE 'UTC')::date - CAST(:days_back AS int), 'YYYY-MM-DD') "
    "  AND NOT (dedup_key = ANY(CAST(:produced AS varchar[])))")
# The posted findings of the same rule and days that the run did not produce are
# marked instead (see _UNFOUND); the mark names the revision for the keys in
# :judged alone, and holds one player's answer for those in :missed_lo and
# :missed_hi (_sitting_answered). After a second reading that failed
# (:failed) nothing new is known of these days, so a mark that names this
# revision, with or without a word behind it, stands as an earlier run made it.
_SITTING_LEFT = text(
    "SELECT dedup_key, details FROM seat_evidence_findings "
    "WHERE scope = 'sitting' AND rule_id = :rid AND flag_id IS NOT NULL AND dedup_key NOT LIKE '% %' "
    "  AND substring(dedup_key from '[^|]*$') COLLATE \"C\" "
    "      >= to_char((now() AT TIME ZONE 'UTC')::date - CAST(:days_back AS int), 'YYYY-MM-DD') "
    "  AND NOT (dedup_key = ANY(CAST(:produced AS varchar[])))")
# What one sitting rule has stored under the keys a run produced again.
_SITTING_STORED = text(
    "SELECT f.dedup_key, f.details, f.rules_rev, " + _MISSED + " FROM seat_evidence_findings f "
    "WHERE f.scope = 'sitting' AND f.rule_id = :rid AND f.dedup_key = ANY(CAST(:keys AS varchar[]))")
_SITTING_UNFOUND = text((
    "UPDATE seat_evidence_findings SET "
    "  unfound_rev = {mark}, "
    "  unfound_at = clock_timestamp() "
    "WHERE scope = 'sitting' AND rule_id = :rid AND flag_id IS NOT NULL AND dedup_key NOT LIKE '% %' "
    "  AND substring(dedup_key from '[^|]*$') COLLATE \"C\" "
    "      >= to_char((now() AT TIME ZONE 'UTC')::date - CAST(:days_back AS int), 'YYYY-MM-DD') "
    "  AND NOT (dedup_key = ANY(CAST(:produced AS varchar[]))) "
    "  AND (unfound_at IS NULL OR unfound_at < computed_at OR unfound_rev IS DISTINCT FROM {mark}) "
    "  AND NOT (CAST(:failed AS boolean) "
    "           AND split_part(unfound_rev, '{own}', 1) IS NOT DISTINCT FROM CAST(:rev AS varchar) "
    "           AND unfound_at >= computed_at)"
).format(mark=_mark("dedup_key"), own=UNFOUND_OWN))
# A day rule's statement returns what fires and nothing else, so a day it could
# not judge (counters not reported, too little of the player's own record) looks
# like a day with nothing to find. The same statement with its LEVELS open, the
# binds below in place of the rule's own, returns every day it can judge: a
# comparison with infinity is true of every known number and of no unknown one.
# The binds that say how much must be known (games, trials, the player's own
# record, opponents) stay the rule's. An operator that is not here is answered
# for nowhere. mode_evidence reads the rows of its own two operators.
LEVELS_OPEN = {
    "sitting.rate_vs_own": {"quantile": 0.0, "margin": -math.inf},
    "sitting.binomial_vs_own": {"z": math.inf},
    "sitting.step_ratio": {"low": math.inf},
    "mode.rate_vs_own_days": {"margin": -math.inf, "z": -math.inf},
    "mode.opponents_shortfall": {"short_z": math.inf, "z": math.inf},
}
# What a rule has stored about days of a pair of which one is deleted: a closed
# day's finding is neither removed nor marked, so it goes into `produced` there.
_SITTING_KEYS = text("SELECT dedup_key FROM seat_evidence_findings "
                     " WHERE scope = 'sitting' AND rule_id = :rid AND dedup_key NOT LIKE '% %'")
_SITTINGS_RAN = {"at": None}   # this process's last run of the sitting rules (time.monotonic)


async def _sitting_rows(db, rs, rule, days_back, opened):
    """The rows of a sitting rule's statement over the days from `days_back` on,
    with the binds of `opened` in place of the rule's own."""
    sql, binds = rs.sitting_statement(rule, "days_back")
    binds.update(opened, days_back=days_back)
    return (await db.execute(text(sql), binds)).mappings().all()


async def _sitting_judged(db, rs, rule, days_back, failed) -> dict:
    """Whose games the rule's statement could judge on the days from `days_back`
    on, finding or not: {key: the sides (true: the pair's lower id)}.

    The read runs in a savepoint: one that fails, or runs into its time limit,
    costs this answer alone. Then nobody is answered for, the error's name goes
    into `failed` (the list of this rule's run) and the run does not try again."""
    opened = LEVELS_OPEN.get(rule.sitting[0].name)
    if opened is None or failed:
        return {}
    try:
        async with db.begin_nested():
            rows = await _sitting_rows(db, rs, rule, days_back, opened)
    except Exception as exc:                  # noqa: BLE001 -- counted by the pass, the rule's findings stand
        failed.append(type(exc).__name__)
        return {}
    return {key: set(_item_sides({"items": items})) for key, _mid, items in rs.sitting_items(rule, rows)}


async def _sitting_details(db, rs, rule, days_back, found, failed) -> list:
    """(key, match id, details) of each finding the run produced (`found`:
    sitting_items), with the items kept that with_unanswered keeps: none of a
    player whom this rule set has judged since and not found; and with the players
    that this rule set has named so far (with_named_so_far). The days are
    judged a second time, with the levels open, only where a stored finding of
    one of those keys names a player the run has no item of."""
    rows = (await db.execute(
        _SITTING_STORED, {"rid": rule.id, "keys": [key for key, _mid, _items in found]})).all() if found else []
    stored = {r[0]: _jsonv(r[1]) or {} for r in rows}
    own = {r[0] for r in rows if r[2] == rs.rev}                       # written under this rule set
    missed = {r[0]: missed_sides(r[3]) for r in rows}                  # whom the one that wrote it has missed since
    judged = {}
    if any(set(_item_sides(stored.get(key) or {})) - set(_item_sides({"items": items})) - {None}
           for key, _mid, items in found):
        judged = await _sitting_judged(db, rs, rule, days_back, failed)
    out = []
    for key, mid, items in found:
        det = with_unanswered(stored.get(key), {"items": items},
                              lambda side, key=key: side in missed[key] or side in judged.get(key, ()), key in own)
        out.append((key, mid, with_named_so_far(stored[key], det) if key in own else det))
    return out


async def _sitting_answered(db, rs, rule, days, failed) -> tuple:
    """Of the rule's flagged findings on the days of `days` (the binds of the
    removal) that the run did not produce: the keys of those that its statement
    could judge for every player the finding names, for both where the finding
    does not say; and of the others {key: the players an item names whom it could
    judge}. With no such finding nothing further is read."""
    left = (await db.execute(_SITTING_LEFT, days)).all()
    judged = await _sitting_judged(db, rs, rule, days["days_back"], failed) if left else {}
    whole, sides = [], {}
    for key, det in left:
        named, could = whom_named(det), judged.get(key, set())
        if len(could) == SEATS or (named is not None and named <= could):
            whole.append(key)
        else:
            sides[key] = _named_sides(det) & could
    return whole, sides


# Of one rule's findings under the keys a run produced: those with a flag,
# whichever rule set wrote it, each with the time up to which that flag can hold
# a game. That is the run that last produced the finding (computed_at, the start
# of its transaction) or the flag's post, whichever is earlier. With it the
# finding's details as that run stored them, and the rule set it ran under.
_SITTING_FLAGGED = text(
    "SELECT f.dedup_key, LEAST(f.computed_at, g.discord_posted_at), f.details, f.rules_rev "
    "FROM seat_evidence_findings f JOIN flagged_matches g ON g.id = f.flag_id "
    "WHERE f.scope = 'sitting' AND f.rule_id = :rid AND f.dedup_key = ANY(CAST(:keys AS varchar[]))")
# Of those days, the ones with a game that no run could count before that time: a
# game counts from the moment its row is there, the ready lag behind its end is
# over and, where the rule counts the games of completed series alone (:series),
# its series is completed.
_SITTING_LATER = text(
    "SELECT w.k FROM unnest(CAST(:keys AS text[]), CAST(:los AS uuid[]), CAST(:his AS uuid[]), "
    "                       CAST(:days AS date[]), CAST(:held AS timestamptz[])) AS w(k, lo, hi, d, held) "
    "WHERE EXISTS (SELECT 1 FROM matches m LEFT JOIN ranked_series s ON s.id = m.series_id "
    "  WHERE ((m.player1_id = w.lo AND m.player2_id = w.hi) OR (m.player1_id = w.hi AND m.player2_id = w.lo)) "
    "    AND (m.ended_at AT TIME ZONE 'UTC')::date = w.d "
    "    AND m.is_ranked IS TRUE AND m.invalidated_at IS NULL "
    "    AND m.ended_at <= now() - make_interval(secs => CAST(:lag AS int)) "
    "    AND (NOT CAST(:series AS boolean) OR (s.status = 'completed' AND s.invalidated_at IS NULL)) "
    "    AND GREATEST(m.created_at, m.ended_at + make_interval(secs => CAST(:lag AS int)), "
    "                 CASE WHEN CAST(:series AS boolean) THEN s.completed_at END) > w.held)")


def _names_more(stored, details) -> bool:
    """Whether a finding's new details name a player whom the stored one has not
    named so far (named_so_far). No, where the stored one does not say whom it
    named: neither its items (whom_named) nor, where they were cut, the list
    NAMED_SO_FAR. The new ones may be cut already, where items were kept
    (with_unanswered): they hold that list then."""
    was = _jsonv(stored) or {}
    known = whom_named(was) is not None or bool(was.get("truncated") and was.get(NAMED_SO_FAR))
    return known and not named_so_far(details) <= named_so_far(was)


async def _sitting_same(db, rs, rule, details) -> dict:
    """What a run knows of the flagged days it produced, for post_finding: {key:
    whether the flag has nothing new to post}. New is a game of the pair's day
    that this rule's population holds now and that the flag, by its times, cannot
    hold; and, where the finding was last written under this rule set too, a
    player whom it has not named so far (_names_more). `details`: the run's
    findings (_sitting_details). The numbers of a day also move with games of
    other days and other pairs, under one rule set as under two: those are
    written into the flag and post nothing by themselves. With them a day, or one
    of its players, can come and go from run to run: a player whom this rule set
    has named for the day is not new again, however often the day was not found
    in between; the page shows what holds now. So one rule set posts a day's flag
    once for each new game of the day and once for each player it names. Another
    rule set can name a player for the same games, so there the names are not
    asked, and what it has named so far begins with its first finding. A day that
    is not in the answer has no flag. Read before the findings are written, which
    moves the times and the details it compares."""
    named = {key: det for key, _mid, det in details}
    rows = (await db.execute(_SITTING_FLAGGED, {"rid": rule.id, "keys": list(named)})).all() if named else []
    if not rows:
        return {}
    held = {key: at for key, at, _stored, _wrote in rows}
    more = {key for key, _at, stored, wrote in rows if wrote == rs.rev and _names_more(stored, named[key])}
    _entry, args, refs = rule.sitting
    # a population filter that joins a table reads the game's series (review_measures)
    series = any(refs[name].data[0] for name in args["filters"])
    parts = [key.split("|") for key in held]
    later = {r[0] for r in (await db.execute(_SITTING_LATER, {
        "keys": list(held), "los": [lo for lo, _hi, _day in parts], "his": [hi for _lo, hi, _day in parts],
        "days": [datetime.fromisoformat(day).date() for _lo, _hi, day in parts], "held": list(held.values()),
        "lag": READY_LAG_S, "series": series})).all()}
    return {key: key not in later and key not in more for key in held}


async def sitting_pass(session_factory, state=None) -> dict:
    """Every sitting rule of the revision over every sitting inside the rule's
    own window, so that the stored findings equal the rule's answer on the
    committed data. A rule reads its whole window (the ladder, a player's own
    record elsewhere), so any game can change the answer for any sitting: no
    record of what changed is kept, and every run asks again.

    Each rule runs in one transaction: its statement and all that reads the
    window again, the findings it returns stored and posted, then the removal
    of that rule's unposted findings on the same days that it did not return.
    A statement's error rolls back that rule alone, its removal included; an
    error of the second reading of the window (_sitting_judged) costs only what
    that reading was asked for: the findings are stored all the same, the marks
    this run makes name no revision, and one that names this revision already
    stands. now() is one instant for the whole transaction, so the statement
    and the removal mean the same days.
    The days are the window's less one: the window opens in
    the middle of its oldest day, so a sitting on that day is neither judged nor
    removed, and its finding stands as last judged until the purge. A posted
    finding is never removed: one on those days that the statement did not return is marked, with
    the revision only where the statement could judge it, and with the one
    player it could judge where the finding names two (_sitting_answered),
    and one it returned is cleared of its mark. One it returned for one player
    alone keeps the item of the other where the statement could not judge them
    (_sitting_details). Nor is a finding removed of a rule this revision does
    not have.

    Runs at most every SITTING_PASS_EVERY_S seconds in a process; a call
    inside that time returns {"skipped": 1} and judges nothing. `evaluated`
    counts the rules judged, `fired` the findings their answers hold;
    `rule_errors` counts the rules rolled back and the second readings that
    failed (such a rule is counted as judged too)."""
    rs = state.ruleset if state is not None else None
    stats = {"evaluated": 0, "fired": 0, "removed": 0, "rule_errors": 0}
    if rs is None or not rs.sitting_rules:
        return stats
    async with session_factory() as db:
        if await setting(db, "seat_evidence_worker") != "1":
            return {"off": 1}
    started = time.monotonic()
    if _SITTINGS_RAN["at"] is not None and started - _SITTINGS_RAN["at"] < SITTING_PASS_EVERY_S:
        return {"skipped": 1}
    _SITTINGS_RAN["at"] = started
    for rule in rs.sitting_rules:
        async with session_factory() as db:
            try:
                days_back = rule.sitting[1]["window_days"] - 1
                # Nobody waits for this reading but the worker, whose other
                # lanes come after it: one that is too slow costs this rule.
                await judging_limits(db, FIRST_READING_MS)
                gone = await gone_ids(db)
                rows = await _sitting_rows(db, rs, rule, days_back, {})
                found = [f for f in rs.sitting_items(rule, rows) if gone.isdisjoint(f[0].split("|"))]
                produced = [key for key, _mid, _items in found]
                closed = [k for k in (await db.execute(_SITTING_KEYS, {"rid": rule.id})).scalars().all()
                          if not gone.isdisjoint(k.split("|"))]
                days = {"rid": rule.id, "days_back": days_back, "produced": produced + closed}
                # All that may read the whole window again stands before the first
                # write: post_finding locks a posted finding's flag until the
                # commit, and a verdict on that flag waits for it.
                await judging_limits(db)
                failed = []
                details = await _sitting_details(db, rs, rule, days_back, found, failed)
                same = await _sitting_same(db, rs, rule, details)
                marks = await unfound_ready(db)
                whole, sides = await _sitting_answered(db, rs, rule, days, failed) if marks else ([], {})
                for dedup, mid, det in details:
                    fid = await upsert_finding(db, "sitting", dedup, rule.id, rs.rev, mid, det)
                    await post_finding(db, fid, rs, same.get(dedup))
                removed = (await db.execute(_SITTING_NOT_PRODUCED, days)).rowcount
                if marks:
                    await db.execute(_FOUND_AGAIN, {"s": "sitting", "pk": produced,
                                                    "pr": [rule.id for _k in produced]})
                    await db.execute(_SITTING_UNFOUND, dict(days, rev=rs.rev, judged=whole, failed=bool(failed),
                                                            **missed_binds(sides)))
                if not await no_deletion_runs(db) or await gone_ids(db) != gone:
                    raise GameClosed()        # judged again by the next run
                await db.commit()
            except Exception:                 # noqa: BLE001 -- counted, next rule
                await db.rollback()
                stats["rule_errors"] += 1
                continue
        stats["evaluated"] += 1
        stats["rule_errors"] += len(failed)
        stats["fired"] += len(produced)
        stats["removed"] += removed
    return stats


async def purge_pass(session_factory) -> dict:
    """Retention: lists out of the payload after LIST_RETENTION_DAYS; records
    never attached after GAME_EXPIRY_DAYS; compat rows and unposted seat
    findings after a year. flagged_matches rows are never removed."""
    out = {}
    async with purge_errors(out), session_factory() as db:
        await purge_limits(db)
        if await setting(db, "seat_evidence_purge") != "1":
            return {"off": 1}
        out["lists"] = (await db.execute(text(
            "UPDATE seat_evidence SET payload = payload - 'blk_sent' - 'hit_recv' - 'blk_recv' "
            "  - 'hit_sent' - 'age_b', lists_purged_at = now() "
            "WHERE lists_purged_at IS NULL "
            "  AND received_at < now() - make_interval(days => CAST(:d AS int))"),
            {"d": LIST_RETENTION_DAYS})).rowcount
        out["unattached"] = (await db.execute(text(
            "DELETE FROM seat_evidence e "
            "WHERE e.received_at < now() - make_interval(days => CAST(:d AS int)) "
            "  AND NOT EXISTS (SELECT 1 FROM seat_evidence_games g "
            "    WHERE g.stable_game_key = e.stable_game_key "
            "      AND g.pair_lo = LEAST(e.seat_player_id, e.other_player_id) "
            "      AND g.pair_hi = GREATEST(e.seat_player_id, e.other_player_id) "
            "      AND g.match_id IS NOT NULL)"), {"d": GAME_EXPIRY_DAYS})).rowcount
        out["games"] = (await db.execute(text(
            "DELETE FROM seat_evidence_games g WHERE g.match_id IS NULL "
            "  AND NOT EXISTS (SELECT 1 FROM seat_evidence e "
            "    WHERE e.stable_game_key = g.stable_game_key "
            "      AND LEAST(e.seat_player_id, e.other_player_id) = g.pair_lo "
            "      AND GREATEST(e.seat_player_id, e.other_player_id) = g.pair_hi)"))).rowcount
        out["compat"] = (await db.execute(text(
            "DELETE FROM client_compat_events "
            "WHERE received_at < now() - make_interval(days => CAST(:d AS int))"),
            {"d": COMPAT_RETENTION_DAYS})).rowcount
        # Seat findings only. The table is shared with the card and combat
        # evidence lanes, whose keys hold a space ('card ...', 'combat ...'),
        # which no seat key can, and with the findings of 2v2 and FFA games,
        # which have two forms of key and one domain. The domain column comes
        # with the card lane's migration (370), which stands before this api.
        # Card, combat and mode findings follow their own lanes' purges.
        out["findings"] = (await db.execute(text(
            "DELETE FROM seat_evidence_findings WHERE flag_id IS NULL "
            "  AND dedup_key NOT LIKE 'card %' AND dedup_key NOT LIKE 'combat %' "
            "  AND domain <> 'mode' "
            "  AND changed_at < now() - make_interval(days => CAST(:d AS int))"),
            {"d": FINDING_RETENTION_DAYS})).rowcount
        await db.commit()
    return out


# -- the route's store (called by main.submit_seat_evidence) -----------------

# The optional keys a client may send only to a server that knows them: an older one refuses a record with a key it
# does not know. Each accept answer names them, since it comes from the box that stores the record.
RECORD_TAKES = ("dll_id",)


async def store_record(db, env: dict, rec: dict, seat_id, other_id, header_version) -> dict:
    """Insert the first record for (stable key, seat), or answer the repeat.
    Serialized per seat by a transaction advisory lock, so the hourly cap and
    the first-record rule hold under concurrent deliveries. A record stored and
    the first conflict mark of a record take the game back to not final
    (`reopen`). Returns the answer body; raises EvidenceRefused(409/429)."""
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"),
                     {"k": "seat_evidence:" + str(seat_id)})
    digest = hashlib.sha256(env["record_bytes"]).hexdigest()
    prior = (await db.execute(text(
        "SELECT id, attach_key, other_player_id, payload_sha256, conflict_at FROM seat_evidence "
        "WHERE stable_game_key = :k AND seat_player_id = :s"),
        {"k": env["stable"], "s": seat_id})).mappings().first()
    # A final game is not visited again, so what its judging did not read would
    # never be judged: the second record of a game that was final by its age, or
    # the first conflict mark of a record. Either takes the game's row back to not
    # final in this transaction; the signature then differs, and the next visit
    # judges the game and says anew whether it is final. It is the transaction's
    # first write: a visit in progress holds that row, and an upload that waits
    # for it holds no record and no player's row. A repeated conflict changes
    # nothing that is read and takes nothing back, and a game that has lost lists
    # to the purge stays final: it cannot be judged again.
    reopen = text(
        "UPDATE seat_evidence_games SET finalized_at = NULL "
        "WHERE stable_game_key = :k AND pair_lo = LEAST(CAST(:s AS uuid), CAST(:o AS uuid)) "
        "  AND pair_hi = GREATEST(CAST(:s AS uuid), CAST(:o AS uuid)) "
        "  AND NOT EXISTS (SELECT 1 FROM seat_evidence e "
        "    WHERE e.stable_game_key = seat_evidence_games.stable_game_key "
        "      AND LEAST(e.seat_player_id, e.other_player_id) = seat_evidence_games.pair_lo "
        "      AND GREATEST(e.seat_player_id, e.other_player_id) = seat_evidence_games.pair_hi "
        "      AND e.lists_purged_at IS NOT NULL)")
    if prior is not None:
        if (prior["attach_key"] == env["attach"] and prior["other_player_id"] == other_id
                and prior["payload_sha256"] == digest):
            return {"status": "already_recorded", "takes": list(RECORD_TAKES)}
        kind = ("attach_key" if prior["attach_key"] != env["attach"]
                else "other_seat" if prior["other_player_id"] != other_id else "payload")
        async with upload_limits(db):
            if prior["conflict_at"] is None:
                await db.execute(reopen, {"k": env["stable"], "s": seat_id, "o": prior["other_player_id"]})
            await db.execute(text(
                "UPDATE seat_evidence SET conflict_at = COALESCE(conflict_at, now()), "
                "  conflict_kind = COALESCE(conflict_kind, :ck) WHERE id = :i"),
                {"ck": kind, "i": prior["id"]})
        await db.commit()
        raise EvidenceRefused(409, "conflict")
    recent = (await db.execute(text(
        "SELECT count(*) FROM seat_evidence WHERE seat_player_id = :s "
        "AND received_at > now() - make_interval(hours => 1)"), {"s": seat_id})).scalar_one()
    if recent >= SEAT_HOURLY_CAP:
        raise EvidenceRefused(429, "seat_hourly_cap")
    build, dll = rec["build"], rec["dll"]
    async with upload_limits(db):
        await db.execute(reopen, {"k": env["stable"], "s": seat_id, "o": other_id})
        await db.execute(text(
            "INSERT INTO seat_evidence (stable_game_key, attach_key, seat_player_id, other_player_id, "
            "  header_mod_version, build_version, build_variant, build_commit, dll_sha256, "
            "  dll_hash_state, compat_outcome, payload, payload_sha256, payload_bytes) "
            "VALUES (:k, :a, :s, :o, :hv, :bv, :bvar, :bc, :sha, :st, :co, CAST(:p AS jsonb), :dg, :n)"),
            {"k": env["stable"], "a": env["attach"], "s": seat_id, "o": other_id,
             "hv": header_version, "bv": build[0], "bvar": build[1], "bc": build[2],
             "sha": dll[0] or None, "st": dll[1], "co": rec["compat"],
             "p": env["record_text"], "dg": digest, "n": len(env["record_bytes"])})
    await db.commit()
    return {"status": "recorded", "takes": list(RECORD_TAKES)}


# -- the compat-outcome store and the release registry -----------------------

COMPAT_OUTCOMES = ("finding", "not_run")
_GUID = re.compile(r"[A-Za-z0-9_.\-]{1,64}")


def compat_canonical(seat: str, outcome: str, plugins: list) -> str:
    joined = ",".join(plugins).encode("ascii")
    return "compat-outcome:v1:%s:%s:%s" % (seat, outcome, hashlib.sha256(joined).hexdigest())


def check_compat(payload) -> dict:
    """Contract section 5.1. An outcome outside the vocabulary is refused,
    never read as a pass: a check that threw reports not_run."""
    if not isinstance(payload, dict) or set(payload) != {"seat_steam_id", "outcome", "plugins", "sig"}:
        raise EvidenceRefused(400, "envelope_keys")
    seat, outcome, plugins, sig = (payload["seat_steam_id"], payload["outcome"],
                                   payload["plugins"], payload["sig"])
    if not isinstance(seat, str) or not _STEAM.fullmatch(seat):
        raise EvidenceRefused(400, "steam_ids")
    if outcome not in COMPAT_OUTCOMES:
        raise EvidenceRefused(422, "outcome")
    if (not isinstance(plugins, list) or len(plugins) > 16
            or not all(isinstance(p, str) and _GUID.fullmatch(p) for p in plugins)):
        raise EvidenceRefused(422, "plugins")
    if not isinstance(sig, str) or not _HEX64.fullmatch(sig):
        raise EvidenceRefused(400, "sig")
    return {"seat": seat, "outcome": outcome, "plugins": plugins, "sig": sig}


def verify_compat_sig(key: str, c: dict) -> bool:
    if not key:
        return False
    want = hmac.new(key.encode(), compat_canonical(c["seat"], c["outcome"], c["plugins"]).encode(),
                    hashlib.sha256).hexdigest()
    return hmac.compare_digest(c["sig"], want)


async def store_compat(db, c: dict, player_id, mod_version) -> dict:
    """One row per account per UTC hour; a later call inside the hour stores
    nothing and answers already_recorded."""
    got = (await db.execute(text(
        "INSERT INTO client_compat_events (player_id, outcome, other_plugin_count, other_plugins, "
        "  mod_version, hour_bucket) "
        "VALUES (:p, :o, :n, :pl, :mv, date_trunc('hour', now())) "
        "ON CONFLICT (player_id, hour_bucket) DO NOTHING RETURNING id"),
        {"p": player_id, "o": c["outcome"], "n": len(c["plugins"]),
         "pl": ",".join(c["plugins"]) or None, "mv": mod_version})).first()
    await db.commit()
    return {"status": "recorded" if got else "already_recorded"}


RELEASE_SOURCES = ("release", "beta")


async def register_digest(db, version, variant, commit, sha, source="release", module_id=None,
                          file_length=None) -> dict:
    """Admin registration of one release tuple (the uploaded release asset's
    digest is the authority, never a local rebuild). `source` is `release`,
    or `beta` for a tester build the maintainer names. `module_id` and
    `file_length`, both or neither, are that file's own (migration 523): a
    release that stands without them is given them (`completed`), one that has
    them keeps them, and `differs` says that they are others than the ones
    given. Without them no statement names their columns."""
    if source not in RELEASE_SOURCES:
        raise EvidenceRefused(422, "release_source")
    if not (isinstance(version, str) and _BUILD_PART.fullmatch(version) and 0 < len(version) <= 16
            and isinstance(variant, str) and _BUILD_PART.fullmatch(variant) and 0 < len(variant) <= 16
            and isinstance(commit, str) and _BUILD_PART.fullmatch(commit) and len(commit) <= 12
            and isinstance(sha, str) and _HEX64.fullmatch(sha)):
        raise EvidenceRefused(422, "release_tuple")
    given = module_id is not None or file_length is not None
    if given and not DLL_ID([module_id, file_length]):
        raise EvidenceRefused(422, "release_module")
    key = {"v": version, "var": variant, "c": commit, "s": sha}
    own = {"m": module_id, "l": file_length} if given else {}
    got = (await db.execute(text(
        "INSERT INTO mod_release_digests (version, variant, commit_sha, dll_sha256, source, module_id, file_length) "
        "VALUES (:v, :var, :c, :s, :src, :m, :l) ON CONFLICT DO NOTHING RETURNING version" if given else
        "INSERT INTO mod_release_digests (version, variant, commit_sha, dll_sha256, source) "
        "VALUES (:v, :var, :c, :s, :src) ON CONFLICT DO NOTHING RETURNING version"),
        {**key, "src": source, **own})).first()
    word = "registered" if got else "already_registered"
    if given and not got:
        if (await db.execute(text(
                "UPDATE mod_release_digests SET module_id = :m, file_length = :l "
                "WHERE version = :v AND variant = :var AND commit_sha = :c AND dll_sha256 = :s "
                "  AND module_id IS NULL RETURNING version"), {**key, **own})).first():
            word = "completed"
        elif not (await db.execute(text(
                "SELECT version FROM mod_release_digests "
                "WHERE version = :v AND variant = :var AND commit_sha = :c AND dll_sha256 = :s "
                "  AND module_id = :m AND file_length = :l"), {**key, **own})).first():
            word = "differs"
    await db.commit()
    return {"status": word}


# -- the admin read ----------------------------------------------------------

def _norm_pair(a, b):
    return (a, b) if str(a) < str(b) else (b, a)


# -- read-only: the admin view, and the stored-record helpers it, the other lanes' views and the cheat page share.
# No pass of the worker calls anything below this line.


class StoredJsonUnreadable(Exception):
    """A stored JSON value that cannot be decoded in this process (an integer
    longer than it converts, too deep a nesting), or a stored record that is
    not an object where one is read as a record."""


def stored_json(row, name):
    """ru (the one-decode class): the stored JSON column `name` of a row, decoded
    exactly once. A statement of this module or identity_clock_evidence reads
    such a column as text, named `<name>_text`: that text is decoded here
    (SQL NULL stays None). A row without it carries the value its reader
    already decoded (a caller's rows), which is never decoded again, so a
    stored JSON string stays that string. A text that cannot be decoded
    raises StoredJsonUnreadable."""
    t = name + "_text"
    if t not in row:
        return row[name]
    v = row[t]
    if not isinstance(v, (str, bytes)):
        return v
    try:
        return json.loads(v)
    except (ValueError, RecursionError):
        raise StoredJsonUnreadable(name) from None


def shown_json(row, name):
    """(the stored value decoded once, False), or (None, True) when it cannot
    be decoded: an admin view shows the value and marks only that one."""
    try:
        return stored_json(row, name), False
    except StoredJsonUnreadable:
        return None, True


def _shown_details(f) -> dict:
    """A finding's details as an admin view lists them, without JUDGED_WITH: decoded once; one that cannot be
    is null and marked `details_unreadable`."""
    value, bad = shown_json(f, "details")
    if isinstance(value, dict):
        value = dict(value)
        value.pop(JUDGED_WITH, None)
    return {"details": value, **({"details_unreadable": True} if bad else {})}


def compared_rows(rows, match) -> list:
    """The rows of one key and pair that a view compares: those the match's
    own key names, or, while no match is attached, the rows of ONE attach
    key, because two attach keys can be two games. The key that both seats
    name, else the one with the newest row; the others are listed only. Of
    no rows, none."""
    if match is not None:
        return attached_records(rows, match)[0]
    groups = {}
    for r in rows:
        groups.setdefault(r["attach_key"], []).append(r)
    return max(groups.values(), default=[],
               key=lambda g: (len({r["seat_player_id"] for r in g}), max(r["id"] for r in g)))


async def admin_view(db, *, match_id=None, stable_game_key=None, rs=None) -> dict:
    """Both records of a game, its findings (rule id, revision, details, the
    posted flag), the comparison computed now (descriptions only; the
    parameterised parts need a loaded revision), every record under the same
    stable key whether attached or not, and each account's latest compat rows.
    Steam ids only; no display name is read."""
    if match_id is not None:
        games = (await db.execute(text(
            "SELECT stable_game_key, pair_lo, pair_hi, match_id, finalized_at, evaluated_rev "
            "FROM seat_evidence_games WHERE match_id = CAST(:m AS uuid)"), {"m": match_id})).mappings().all()
    else:
        games = (await db.execute(text(
            "SELECT stable_game_key, pair_lo, pair_hi, match_id, finalized_at, evaluated_rev "
            "FROM seat_evidence_games WHERE stable_game_key = :k"), {"k": stable_game_key})).mappings().all()
    keys = sorted({g["stable_game_key"] for g in games} | ({stable_game_key} if stable_game_key else set()))
    registry = await _registry(db)
    out = {"review_rules": rs.rev if rs is not None else rr.health_word(), "games": []}
    for key in keys:
        rows = (await db.execute(text(
            "SELECT e.id, e.attach_key, e.seat_player_id, e.other_player_id, ps.steam_id seat_steam, "
            "       po.steam_id other_steam, CAST(e.payload AS text) payload_text, e.header_mod_version, e.conflict_at, "
            "       e.conflict_kind, e.received_at, e.lists_purged_at, e.payload_bytes "
            "  FROM seat_evidence e JOIN players ps ON ps.id = e.seat_player_id "
            "  JOIN players po ON po.id = e.other_player_id "
            " WHERE e.stable_game_key = :k ORDER BY e.id"), {"k": key})).mappings().all()
        by_pair = {}
        for r in rows:
            by_pair.setdefault(_norm_pair(r["seat_player_id"], r["other_player_id"]), []).append(r)
        for (lo, hi), rs_rows in by_pair.items():
            g = next((x for x in games if x["stable_game_key"] == key and x["pair_lo"] == lo
                      and x["pair_hi"] == hi), None)
            match = None
            if g is not None and g["match_id"] is not None:
                match = (await db.execute(text(
                    "SELECT id, player1_id, player2_id, p1_rounds_won, p2_rounds_won, is_ranked, "
                    "       photon_room_id FROM matches WHERE id = :m"),
                    {"m": g["match_id"]})).mappings().first()
            # The comparison reads the records of one attach key
            # (compared_rows), and it is ALWAYS rendered: after the purge the
            # retained aggregates and the availability metadata stay, and only
            # the list-derived parts read unavailable.
            named, _other = attached_records(rs_rows, match)
            view_rows = compared_rows(rs_rows, match)
            # ru: each record decoded once (shown_json); the comparison reads the records that are objects,
            # and one that cannot be decoded is listed, marked, and costs no other record
            # rw: a record with a fault of its stored shape (record_fault) is unreadable too
            shown = {r["id"]: (lambda v: (v[0], v[1] or not view_readable(v[0])))(shown_json(r, "payload"))
                     for r in rs_rows}
            compared = [r for r in view_rows if not shown[r["id"]][1]]
            records = [{"seat": r["seat_player_id"], "other": r["other_player_id"],
                        "rec": shown[r["id"]][0], "header_version": r["header_mod_version"],
                        "conflict": r["conflict_at"] is not None} for r in compared]
            view = rm.game_view(records, dict(match) if match else None, registry,
                                rs.params if rs is not None else None)
            named_ids = {r["id"] for r in named}
            dedup = "%s|%s|%s" % (key, lo, hi)
            findings = (await db.execute(text(
                "SELECT rule_id, rules_rev, CAST(details AS text) details_text, flag_id FROM seat_evidence_findings "
                "WHERE scope = 'game' AND dedup_key = :k ORDER BY rule_id"), {"k": dedup})).mappings().all()
            compat = (await db.execute(text(
                "SELECT * FROM (SELECT c.id, p.steam_id, c.outcome, c.other_plugin_count, c.other_plugins, "
                "    c.mod_version, c.received_at, "
                "    row_number() OVER (PARTITION BY c.player_id ORDER BY c.received_at DESC, c.id DESC) nth "
                "  FROM client_compat_events c JOIN players p ON p.id = c.player_id "
                "  WHERE c.player_id IN (:a, :b)) t "
                "WHERE t.nth <= CAST(:lim AS int) ORDER BY t.received_at DESC, t.id DESC"),
                {"a": lo, "b": hi, "lim": COMPAT_ROWS_SHOWN})).mappings().all()
            at = {r["id"]: i for i, r in enumerate(rs_rows)}
            own = [at[r["id"]] for r in compared]
            out["games"].append(seat_record_positions({
                "stable_game_key": key,
                "match_id": str(match["id"]) if match else None,
                "attached": match is not None,
                "final": bool(g and g["finalized_at"]),
                "evaluated_rev": g["evaluated_rev"] if g else None,
                "records": [{"seat_steam_id": r["seat_steam"], "other_steam_id": r["other_steam"],
                             "attach_key": r["attach_key"], "received_at": r["received_at"].isoformat(),
                             "conflict_kind": r["conflict_kind"], "payload_bytes": r["payload_bytes"],
                             "lists_purged": r["lists_purged_at"] is not None,
                             "names_the_match": (r["id"] in named_ids) if match else None,
                             "record": shown[r["id"]][0],
                             **({"record_unreadable": True} if shown[r["id"]][1] else {})} for r in rs_rows],
                "comparison": view,
                **({"compared_records": own}
                   if len(compared) != len(named if match is not None else rs_rows) else {}),
                "findings": [{"rule_id": f["rule_id"], "rules_rev": f["rules_rev"],
                              **_shown_details(f),
                              "posted_flag_id": str(f["flag_id"]) if f["flag_id"] else None}
                             for f in findings],
                "compat": [{"steam_id": c["steam_id"], "outcome": c["outcome"],
                            "other_plugin_count": c["other_plugin_count"],
                            "other_plugins": c["other_plugins"], "mod_version": c["mod_version"],
                            "received_at": c["received_at"].isoformat()} for c in compat],
            }, own))
    return out


# ONE shape check per record type, for a STORED record. Every lane's admin view (before it compares the
# records), the cheat page's full view (cp_record_fault) and the calibration count ask the same function:
# seat_evidence.record_fault, identity_clock_evidence.ice_record_fault, card_evidence.card_record_fault,
# combat_evidence.combat_record_fault. Each is the lane's intake check, read as stored: every key of
# the layout present (an optional key may be absent; the retention purge's lists are either all present
# or all absent, never some), no other key, every value inside its own field check, and the lane's
# cross-field rules over the record (with the purged lists read as empty). A stored object's keys are
# compared as a set (jsonb keeps its own key order), at every depth. A record with a fault is set
# aside alone by those readers. The passes do not ask it: intake refused such a record already.

def stored_spec_ok(check, v):
    """The record check `check` (one of this module's combinators _I _N _S _ENUM _A _L _O, which
    identity_clock_evidence's spec uses too) over the stored value `v`, an object's keys compared as a
    set at every depth."""
    kind = getattr(check, "__qualname__", "").split(".")[0]
    names = getattr(getattr(check, "__code__", None), "co_freevars", ())
    cells = dict(zip(names, (c.cell_contents for c in (getattr(check, "__closure__", None) or ()))))
    if kind == "_O" and "spec" in cells:
        spec = cells["spec"]
        return (isinstance(v, dict) and set(v) == {k for k, _c in spec}
                and all(stored_spec_ok(c, v[k]) for k, c in spec))
    if kind == "_A" and "parts" in cells:
        parts = cells["parts"]
        return isinstance(v, list) and len(v) == len(parts) and all(stored_spec_ok(p, x) for p, x in zip(parts, v))
    if kind == "_L" and "entry" in cells:
        return isinstance(v, list) and len(v) <= cells["cap"] and all(stored_spec_ok(cells["entry"], x) for x in v)
    if kind == "_N" and "inner" in cells:
        return v is None or stored_spec_ok(cells["inner"], v)
    return bool(check(v))


def stored_fault(rec, checks, *, optional=(), purged=(), fill=None, rules=None):
    """The first fault of the stored record `rec` against one lane's layout, or None. `checks` is the
    layout in order, (key, a test of the stored value); `optional` keys may be absent; `purged` keys are
    all present or all absent, and `fill` gives each its value as empty; `rules` (the lane's cross-field
    rules) is called on the record with any purged key filled and raises for a fault. A fault names a key, "record" when `rec` is no object, or
    "rules" when the cross-field rules refuse (or raise)."""
    if not isinstance(rec, dict):
        return "record"
    keys = [k for k, _c in checks]
    extra = [k for k in rec if k not in keys]
    if extra:
        return str(extra[0])
    held = [k for k in purged if k in rec]       # any purged key held: every purged key is required
    for key, ok in checks:
        if key not in rec:
            if key in optional or (not held and key in purged):
                continue
            return key
        try:
            good = ok(rec[key])
        except Exception:                     # noqa: BLE001 -- a check that cannot read the value
            good = False
        if not good:
            return key
    if rules is not None:
        full = dict(rec)
        if not held:
            full.update({k: fill[k] for k in purged})
        try:
            rules(full)
        except Exception:                     # noqa: BLE001 -- refused, or unreadable to the rules
            return "rules"
    return None


def _seat_rules(rec):
    for name in ("dll", "game_dll"):
        sha, state = rec[name]
        if (state == "ok") != bool(sha):
            raise EvidenceRefused(422, name)
    check_events(rec)


def record_fault(rec):
    """Seat: the first fault of a stored seat record (stored_fault over RECORD_SPEC, `end` optional, the
    five event lists purged together, check_record's cross-field rules),
    or None."""
    return stored_fault(rec, [(k, (lambda c: lambda v: stored_spec_ok(c, v))(c)) for k, c in RECORD_SPEC],
                        optional=OPTIONAL_KEYS, purged=LIST_ORDER, fill={k: [] for k in LIST_ORDER},
                        rules=_seat_rules)


def view_readable(rec) -> bool:
    """A decoded seat record a view compares: one with no fault (record_fault)."""
    return record_fault(rec) is None


# rv (record indexes): a view entry with every per-record position its view computed over the records it
# compared moved to the index of the record it came from in entry["records"]. `own[j]` is the index in
# entry["records"] of the j-th record compared; a position naming no compared record becomes null. One
# shared mover, one function per view: seat_evidence.admin_view, identity_clock_evidence.ice_admin_view and
# the cheat page's full view (card rows; seat and identity entries arrive already moved).

def _moved_positions(rows, key, own):
    """`rows` with each row's `key` moved from a compared position to its listed record's index."""
    pos = dict(enumerate(own))
    if not isinstance(rows, list):
        return rows
    return [dict(r, **{key: pos.get(r[key])}) if isinstance(r, dict) and key in r else r for r in rows]


def seat_record_positions(entry: dict, own: list) -> dict:
    """Seat: the comparison's aggregates (one slot per listed record, null for one not compared) and its
    case rows' `victim_index`."""
    comp = entry.get("comparison")
    if not isinstance(comp, dict):
        return entry
    comp = dict(comp)
    if isinstance(comp.get("aggregates"), list):
        slots = [None for _listed in entry.get("records") or []]
        for j, a in enumerate(comp["aggregates"]):
            at = own[j] if j < len(own) else None
            if at is not None and at < len(slots):
                slots[at] = a
        comp["aggregates"] = slots
    if comp.get("case_table") is not None:       # a comparison without a case table gains no key
        comp["case_table"] = _moved_positions(comp["case_table"], "victim_index", own)
    entry["comparison"] = comp
    return entry


def identity_record_positions(entry: dict, own: list) -> dict:
    """Identity clock: the clock fits' `seat_index` and the points' `seat`."""
    entry["fits"] = _moved_positions(entry.get("fits"), "seat_index", own)
    entry["points"] = _moved_positions(entry.get("points"), "seat", own)
    return entry


# rw W26: every card row field that names a compared record by its position (card_measures.card_view:
# the hand rows' and phase rows' recorder, the record rows' index); a test reads card_view for `rf.i`
CARD_POSITION_FIELDS = (("hands", "b4.hand.recorder"), ("phases", "b4.ph.recorder"), ("records", "b4.rec.index"))


def card_record_positions(entry: dict, own: list) -> dict:
    """Card: every CARD_POSITION_FIELDS field of the view's rows (measures.hands, .phases, .records)."""
    if isinstance(entry.get("measures"), dict):
        m = dict(entry["measures"])
        for rows, field in CARD_POSITION_FIELDS:
            m[rows] = _moved_positions(m.get(rows), field, own)
        entry["measures"] = m
    return entry


RECORD_POSITIONS = {"seat": seat_record_positions, "identity_clock": identity_record_positions,
                    "card": card_record_positions}


def keep_records(entry: dict, lane: str, keep: list) -> dict:
    """rw V6: the view entry `entry` of `lane` with its `records` cut to the indexes `keep` (in that
    order), and every position its view names moved with them: each record-index field of the lane
    (RECORD_POSITIONS, the same movers the views use) and `compared_records`. A position naming a record
    that is cut becomes null. A lane whose rows name no record by position (combat) moves nothing."""
    old = entry.get("records")
    if not isinstance(old, list):
        return entry
    at = {i: n for n, i in enumerate(keep)}
    own = [at.get(i) for i in range(len(old))]
    entry = dict(entry, records=[old[i] for i in keep])
    if isinstance(entry.get("compared_records"), list):
        entry["compared_records"] = [at.get(i) if isinstance(i, int) else None for i in entry["compared_records"]]
    mover = RECORD_POSITIONS.get(lane)
    return mover(entry, own) if mover is not None else entry

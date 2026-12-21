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
`auto_invalidated = false`, only for a rule the revision arms) and the active
revision's rows of `runtime_settings` (rx, the one authority: `review_active_rev`, its
reconciliation row and one-time markers; never a value that judges). The
lane's own tables are `seat_evidence`, `seat_evidence_games`,
`seat_evidence_findings`, `client_compat_events`, `mod_release_digests`,
`review_sitting_dirty`, `review_seen`, `review_judged`, `review_edits` and `review_cursor`. No
statement here touches a match result, a rating or gold; a test scans every
statement of this module and finds only reads of those.

A seat's record is a statement by that seat. Nothing here turns one into a
result, a rating, a reward, a refusal or a display; at most it opens a review
item.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import re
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
GAMES_PER_PASS = 500           # scheduling bounds: everything left is taken by a later pass
SITTINGS_PER_PASS = 500
MARK_ROWS_PER_PASS = 5000
RECEIPT_KEEP_DAYS = 30         # rw: the cheat tab's widest window (admin_cheat_page BOUNDS["DAYS"]; a test pins it)
SWITCHES = ("seat_evidence_accept", "seat_evidence_worker", "seat_evidence_purge")
CURSOR = "sittings"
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
    ("obs", _A(*([CNT] * 10))),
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
OPTIONAL_KEYS = ("end",)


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
    try:
        rec = json.loads(env["record_text"], parse_float=_refuse_float,
                         parse_constant=_refuse_float)
    except EvidenceRefused:
        raise
    except ValueError:
        raise EvidenceRefused(422, "record_json")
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


def stored_bytes(obj) -> int:
    """rx (the stored size): the bytes `obj` takes as stored: its compact JSON text in utf-8, each character as
    itself (the jsonb column and the Discord feed carry utf-8), never the six bytes of a \\u escape
    that an ASCII-only serialization spends on a letter outside ASCII."""
    return len(json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8", "surrogatepass"))


def bounded_details(details: dict) -> dict:
    """A finding's details, at most DETAILS_MAX_BYTES stored (stored_bytes: utf-8, rx; unless the
    labels of its first item alone, with no values, exceed it); details
    with items keep at least one item (rw, _cut_item). rv (the
    stored JSON ruling): every writer of seat_evidence_findings.details (this
    module's upsert_finding, card_evidence.upsert_card_finding,
    combat_evidence._upsert_combat_finding) stores what this returns, so a
    value that is not an object is refused here (TypeError) and never
    stored."""
    if not isinstance(details, dict):
        raise TypeError("finding details must be an object")
    if stored_bytes(details) <= DETAILS_MAX_BYTES:
        return details
    items = list(details.get("items") or [])
    while items[1:] and stored_bytes({"items": items, "truncated": True}) > DETAILS_MAX_BYTES:
        items.pop()                              # items[1:]: more than one item left
    if items and stored_bytes({"items": items, "truncated": True}) > DETAILS_MAX_BYTES:
        # rw (the repost): one item alone is over the bound: it is kept, its values cut (_cut_item), so the
        # details never lose every item (a repost never replaces a flag's evidence with none)
        items = [_cut_item(items[0])]
    return {"items": items, "truncated": True}


def _cut_item(item):
    """One finding item cut until {"items": [it], "truncated": true} fits DETAILS_MAX_BYTES: the longest list
    value loses its last element, then (no list left to cut) the longest text value is halved. A value
    that is cut keeps its label and its type. An item that is not an object is replaced by an empty one."""
    if not isinstance(item, dict):
        return {}
    it = dict(item)

    def size():
        return stored_bytes({"items": [it], "truncated": True})
    while size() > DETAILS_MAX_BYTES:
        lists = [k for k, v in it.items() if isinstance(v, list) and v]
        if lists:
            k = max(lists, key=lambda k: len(_dumps(it[k])))
            it[k] = it[k][:-1]
            continue
        texts = [k for k, v in it.items() if isinstance(v, str) and v]
        if not texts:
            break
        k = max(texts, key=lambda k: len(it[k]))
        it[k] = it[k][: len(it[k]) // 2]
    if size() > DETAILS_MAX_BYTES:
        # labels and numbers alone over the bound: the item keeps its labels with no values
        it = {k: None for k in it}
    return it


# -- database passes (the worker; primary only) ------------------------------

async def setting(db, key: str, default: str = "0") -> str:
    """An operational switch (whether a part of the lane runs, never what it
    judges); only the names in SWITCHES are read."""
    if key not in SWITCHES:
        raise KeyError(key)
    row = (await db.execute(text("SELECT value FROM runtime_settings WHERE key = :k"),
                            {"k": key})).first()
    return default if row is None else str(row[0])


# -- the active revision (rx: one database authority) -----------------------
#
# The row `review_active_rev` of runtime_settings names the ONE revision whose workers may judge:
# {"rev": <revision>, "activated_ns": <the activation stamp>, "horizon_days": <its widest window>}.
# The api that loads a revision claims the row when its activation is newer (claim_active: the row
# locked FOR UPDATE, which conflicts with every judging writer's FOR SHARE). Every judging writer (the
# seat, identity, card and combat game passes with their posting and game cleanup, the sitting batch
# with its receipts and deletes) first locks the row FOR SHARE through its commit (judging_guard) and
# writes nothing unless the row names its compiled revision. A worker of an older activation therefore
# never writes after a newer one claimed, whatever it has in memory; two processes of one activation
# both pass. The activation stamp is the change stamp of the rule root's `current` pointer while it
# names the loaded revision (activation_of): re-pointing, a deliberate restore of an older revision
# included, is a new activation and wins.
#
# A claim that changes the revision (or creates the row: the first deployment) seeds the work:
# review_seen is emptied (it is keyed by match only), so every game in the revision's window is folded
# and its sitting judged under the revision, and review_cursor is cleared, so the cheat page shows no
# receipt of the revision until its receipts are reconciled (_reconcile: the fold has read everything
# and every key dirty before then has been judged). Receipts of other revisions are kept: a restored
# revision keeps what its games earned, those that only aged out of a rule's window included, and the
# eligibility trigger (the review_judged migration) has revoked every receipt of a game whose eligibility was
# edited since, under every revision. review_cursor is no longer an authority: it mirrors the revision
# whose receipts are reconciled, the one the cheat page reads.

ACTIVE_KEY = "review_active_rev"
RECONCILE_KEY = "review_active_reconcile"
ICE_RELAY_REPLAY_KEY = "review_replay_ice_relay"     # the identity relay replay (identity_clock_evidence)


def activation_of(rs):
    """The activation stamp (ns) under which this process holds `rs`: the change stamp of the rule root's
    `current` pointer, read between two reads of its target, while both name rs's own directory. A
    pointer naming another target (the loader has not followed a re-point yet), one that cannot be
    read, or no pointer at all gives None: no claim, so this api judges nothing. The stamp is never the
    time of the call."""
    base = rr.rules_root()
    try:
        before = rr._pointer_target(base)
        st = os.lstat(os.path.join(base, rr.POINTER))
        after = rr._pointer_target(base)
    except (OSError, rr.Refused):
        return None
    mine = "rules-" + str(rs.rev)
    if before != mine or after != mine:
        return None
    return st.st_mtime_ns


def _decoded_setting(row):
    if row is None:
        return None
    try:
        v = json.loads(row[0])
    except ValueError:
        return None
    return v if isinstance(v, dict) else None


async def _authority_share(db):
    """The active revision's row, locked FOR SHARE through the caller's commit (None: no row)."""
    return _decoded_setting((await db.execute(text(
        "SELECT value FROM runtime_settings WHERE key = :k FOR SHARE"), {"k": ACTIVE_KEY})).first())


async def _authority_lock(db):
    """The active revision's row, created when absent and locked FOR UPDATE (the claim's lock)."""
    await db.execute(text(
        "INSERT INTO runtime_settings (key, value) VALUES (:k, :v) ON CONFLICT (key) DO NOTHING"),
        {"k": ACTIVE_KEY, "v": "{}"})
    return _decoded_setting((await db.execute(text(
        "SELECT value FROM runtime_settings WHERE key = :k FOR UPDATE"), {"k": ACTIVE_KEY})).first())


async def _authority_put(db, key: str, value: dict) -> None:
    """Write one of this section's rows (ACTIVE_KEY under the claim's lock, RECONCILE_KEY)."""
    await db.execute(text(
        "INSERT INTO runtime_settings (key, value, updated_at) VALUES (:k, :v, now()) "
        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()"),
        {"k": key, "v": _dumps(value)})


async def _authority_get(db, key: str):
    """One of this section's rows as written (None: no row), unlocked."""
    return _decoded_setting((await db.execute(text(
        "SELECT value FROM runtime_settings WHERE key = :k"), {"k": key})).first())


async def _authority_once(db, key: str) -> bool:
    """A one-time step's marker: True when this call created it (the step runs in this transaction)."""
    got = (await db.execute(text(
        "INSERT INTO runtime_settings (key, value) VALUES (:k, :v) ON CONFLICT (key) DO NOTHING "
        "RETURNING key"), {"k": key, "v": _dumps({"done": True})})).first()
    return got is not None


def _activation_id(row) -> list:
    """The reconciliation's key: the revision alone. Every claim that seeds (a revision other than the row's)
    writes a fresh reconciliation record, so a later claim of the same revision (a newer stamp, no seeding)
    keeps the record it is reconciling instead of orphaning it."""
    return [row.get("rev")]


async def claim_active(session_factory, rs) -> str:
    """Claim the active revision's row for `rs` when its activation is newer than the row's (its own
    transaction, committed). Returns `claimed`, `held` (the row names this activation), `newer` (the row
    names a newer one: this worker judges nothing) or `unknown` (no activation stamp: no claim)."""
    act = activation_of(rs)
    if act is None:
        return "unknown"
    async with session_factory() as db:
        row = await _authority_lock(db)
        stamp = row.get("activated_ns") if row else None
        if row and row.get("rev") == rs.rev and stamp == act:
            await db.rollback()
            return "held"
        if isinstance(stamp, int) and not isinstance(stamp, bool) and stamp >= act:
            await db.rollback()
            return "newer"
        seed = not row or row.get("rev") != rs.rev
        new = {"rev": rs.rev, "activated_ns": act, "horizon_days": rs.horizon_days()}
        await _authority_put(db, ACTIVE_KEY, new)
        if seed:
            await db.execute(text("DELETE FROM review_seen"))
            await db.execute(text(
                "INSERT INTO review_cursor (name) VALUES (:n) ON CONFLICT (name) DO NOTHING"), {"n": CURSOR})
            await db.execute(text(
                "UPDATE review_cursor SET rules_rev = NULL, updated_at = now() WHERE name = :n"), {"n": CURSOR})
            await _authority_put(db, RECONCILE_KEY, {"act": _activation_id(new), "folded_at": None})
        await db.commit()
    return "claimed"


async def judging_guard(db, rs):
    """The judging writers' guard, the first lock of their transaction: the active revision's row FOR SHARE
    through the caller's commit. Returns the row when it names rs's revision, else None (the caller
    writes nothing). A process whose rule pointer does not name rs (none at all included: activation_of)
    gets None as well, even while the row still names rs's revision from an earlier claim."""
    if rs is None or activation_of(rs) is None:
        return None
    row = await _authority_share(db)
    if row is None or row.get("rev") != rs.rev:
        return None
    return row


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
        "  changed_at = CASE WHEN seat_evidence_findings.details = EXCLUDED.details "
        "                    THEN seat_evidence_findings.changed_at ELSE now() END, "
        "  computed_at = now() "
        "RETURNING id"), {"s": scope, "k": dedup_key, "rid": rule_id, "rev": rules_rev,
                          "m": None if match_id is None else str(match_id), "d": det})).first()
    return int(row[0])


def review_flag_payload(rs, rule, finding_id, details) -> dict:
    """What a posted finding carries into flagged_matches: the rule id and
    revision, the rendered line (numbers and recorded text only), the items."""
    items = list(details.get("items") or [])
    line = rs.render_line(rule, items)
    notes = details.get("notes") or []
    if notes:
        line = "\n".join([line] + [n for n in notes if n])
    out = {"rule_id": rule.id, "rules_rev": rs.rev, "line": line, "items": items,
           "seat_finding_id": int(finding_id)}
    if details.get("truncated"):
        out["truncated"] = True
    return out


async def post_finding(db, finding_id: int, rs) -> str:
    """The posting step: a finding reaches flagged_matches (and so the admin
    Discord feed) only while the loaded revision arms its rule (`post`), and
    only for a game that ended at or after the rule's `post_since`. Under the
    finding's row lock, so two passes cannot both insert. Returns what it did."""
    f = (await db.execute(text(
        "SELECT id, rule_id, match_id, CAST(details AS text) details_text, flag_id FROM seat_evidence_findings "
        "WHERE id = :i FOR UPDATE"), {"i": finding_id})).mappings().first()
    if f is None or f["match_id"] is None:
        return "no_match"
    rule = rs.rule(f["rule_id"]) if rs is not None else None
    if rule is None or rule.effect != "flag" or not rule.post:
        return "shadow"
    m = (await db.execute(text(
        "SELECT m.series_id, m.ended_at, p1.steam_id s1, p2.steam_id s2 FROM matches m "
        "JOIN players p1 ON p1.id = m.player1_id JOIN players p2 ON p2.id = m.player2_id "
        "WHERE m.id = :m"), {"m": f["match_id"]})).mappings().first()
    if m is None:
        return "no_match"
    if rule.post_since is not None and m["ended_at"] < rule.post_since:
        return "shadow"
    # rv (stored JSON ruling): the details decoded once; a stored value that cannot be decoded, or is no object, is
    # unreadable: nothing is posted, and a flag already posted keeps the evidence it carries
    stored, bad = shown_json(f, "details")
    if bad or not isinstance(stored, dict):
        return "unreadable"
    det = _dumps(review_flag_payload(rs, rule, f["id"], dict(stored)))
    if f["flag_id"] is not None:
        # rw (the repost): a repost carries the finding's current game too: when a later game became the finding's
        # match (a sitting finding names its sitting's last game), the flag moves to that game and its series.
        # rx (a moved post): a move with unchanged details requeues the Discord post too (a new evidence revision,
        # the post cleared), as trg_flag_discord_evidence_revision does for changed details; when the details
        # changed as well that trigger sets the same revision, so the row advances once
        await db.execute(text(
            "UPDATE flagged_matches SET flag_details = CAST(:d AS jsonb), match_id = CAST(:m AS uuid), "
            "  series_id = CAST(:s AS uuid), player_steam_ids = CAST(:ids AS varchar[]), "
            "  discord_evidence_revision = discord_evidence_revision + CASE WHEN "
            "    match_id IS DISTINCT FROM CAST(:m AS uuid) OR series_id IS DISTINCT FROM CAST(:s AS uuid) "
            "    OR player_steam_ids IS DISTINCT FROM CAST(:ids AS varchar[]) THEN 1 ELSE 0 END, "
            "  discord_posted_at = CASE WHEN "
            "    match_id IS DISTINCT FROM CAST(:m AS uuid) OR series_id IS DISTINCT FROM CAST(:s AS uuid) "
            "    OR player_steam_ids IS DISTINCT FROM CAST(:ids AS varchar[]) THEN NULL ELSE discord_posted_at END "
            "WHERE id = :fid AND (flag_details IS DISTINCT FROM CAST(:d AS jsonb) "
            "  OR match_id IS DISTINCT FROM CAST(:m AS uuid) OR series_id IS DISTINCT FROM CAST(:s AS uuid) "
            "  OR player_steam_ids IS DISTINCT FROM CAST(:ids AS varchar[]))"),
            {"d": det, "fid": f["flag_id"], "m": str(f["match_id"]),
             "s": None if m["series_id"] is None else str(m["series_id"]), "ids": [m["s1"], m["s2"]]})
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


# Games waiting for work, least recently processed first. With a revision
# loaded: every game not yet final, and every final game still holding its
# lists whose last evaluation was under another revision. With none: only
# games not yet attached to their match (attachment continues; nothing is
# evaluated).
_CANDIDATES = text(
    "SELECT e.stable_game_key k, LEAST(e.seat_player_id, e.other_player_id) lo, "
    "       GREATEST(e.seat_player_id, e.other_player_id) hi, max(e.received_at) rx "
    "  FROM seat_evidence e "
    "  LEFT JOIN seat_evidence_games g ON g.stable_game_key = e.stable_game_key "
    "   AND g.pair_lo = LEAST(e.seat_player_id, e.other_player_id) "
    "   AND g.pair_hi = GREATEST(e.seat_player_id, e.other_player_id) "
    " WHERE (CAST(:rev AS varchar) IS NULL AND g.finalized_at IS NULL AND g.match_id IS NULL) "
    "    OR (CAST(:rev AS varchar) IS NOT NULL AND (g.finalized_at IS NULL "
    "        OR (g.evaluated_rev IS DISTINCT FROM CAST(:rev AS varchar) AND e.lists_purged_at IS NULL))) "
    " GROUP BY e.stable_game_key, LEAST(e.seat_player_id, e.other_player_id), "
    "          GREATEST(e.seat_player_id, e.other_player_id) ORDER BY min(g.processed_at) NULLS FIRST, rx LIMIT CAST(:lim AS int)")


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
    evaluates nothing. Returns (state, fired, rule errors, evaluated). rx (the one authority): with a revision loaded, the
    game is judged (evaluated, its findings posted and cleaned up) only while the active revision's row
    names that revision (judging_guard, held through the caller's commit); otherwise it returns None and
    writes nothing."""
    if rs is not None and await judging_guard(db, rs) is None:
        return None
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
        "SELECT id, seat_player_id, other_player_id, attach_key, CAST(payload AS text) payload_text, "
        "       header_mod_version, conflict_at, received_at, lists_purged_at FROM seat_evidence "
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
    # rv (stored JSON ruling): each record decoded once; one that cannot be, or is no object, makes this game
    # unreadable (mark_unreadable): nothing is evaluated and no finding of the game is touched
    try:
        records = [{"seat": r["seat_player_id"], "other": r["other_player_id"],
                    "rec": stored_record(r), "header_version": r["header_mod_version"],
                    "conflict": r["conflict_at"] is not None} for r in named] if match is not None else []
    except StoredJsonUnreadable:
        return await mark_unreadable(db, "seat_evidence_games", key, lo, hi, match)
    if any(record_fault(x["rec"], lists_kept=r["lists_purged_at"] is None) is not None
           for x, r in zip(records, named)):
        # rw (the pairing class): a record outside its stored shape is never paired or evaluated; rx
        # (swept here): a record the purge never touched must hold its lists
        return await mark_unreadable(db, "seat_evidence_games", key, lo, hi, match)
    purged = any(not _has_lists(r["rec"]) for r in records)     # lists purged: nothing left to compare
    final = purged or (match is not None and ((len(named) >= SEATS and not other_key) or expired))
    fired = errors = 0
    evaluated = None
    if records and not purged:
        # Off the event loop: evaluation is CPU work bounded by the
        # revision's work cap.
        findings, _fired, errors = await asyncio.to_thread(
            rs.evaluate_game, records, dict(match), registry)
        dedup = "%s|%s|%s" % (key, lo, hi)
        produced = set()
        for rule, det in findings:
            fid = await upsert_finding(db, "game", dedup, rule.id, rev, match["id"], det)
            produced.add(rule.id)
            await post_finding(db, fid, rs)
        fired = len(findings)
        await db.execute(text(
            "DELETE FROM seat_evidence_findings WHERE scope = 'game' AND dedup_key = :k "
            "AND flag_id IS NULL AND NOT (rule_id = ANY(CAST(:ids AS varchar[])))"),
            {"k": dedup, "ids": sorted(produced) or [""]})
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


_UNREADABLE_MARK = {
    "seat_evidence_games": text(
        "UPDATE seat_evidence_games SET match_id = :m, processed_at = now() "
        "WHERE stable_game_key = :k AND pair_lo = :lo AND pair_hi = :hi"),
    "identity_clock_games": text(
        "UPDATE identity_clock_games SET match_id = :m, processed_at = now() "
        "WHERE stable_game_key = :k AND pair_lo = :lo AND pair_hi = :hi"),
}


async def mark_unreadable(db, table: str, key: str, lo, hi, match) -> tuple:
    """rv (the stored JSON ruling): a game a record of which cannot be read
    (StoredJsonUnreadable) is marked in the caller's transaction, which then
    commits: its match is attached and processed_at is set, so the candidate
    order (least recently processed first) puts it behind every waiting game
    and it never holds back the rest. Nothing is evaluated: the game's
    findings, posted or not, are left as they are, and it is neither
    evaluated under the revision nor final, so a later pass reads it again.
    Returns games_pass's tuple with the state `unreadable`."""
    await db.execute(_UNREADABLE_MARK[table],
                     {"m": match["id"] if match else None, "k": key, "lo": lo, "hi": hi})
    return "unreadable", 0, 0, False


def _jsonv(v):
    """A jsonb value as Python, whichever form the driver returned it in."""
    return json.loads(v) if isinstance(v, (str, bytes)) else v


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


def stored_record(row):
    """The stored record (payload) of an evidence row as an object, decoded
    once (stored_json). One that cannot be decoded, or is not an object,
    raises StoredJsonUnreadable: the caller marks that record, or that game
    (a pass counts it as that game's error), never another."""
    rec = stored_json(row, "payload")
    if not isinstance(rec, dict):
        raise StoredJsonUnreadable("payload")
    return rec


def shown_json(row, name):
    """(the stored value decoded once, False), or (None, True) when it cannot
    be decoded: an admin view shows the value and marks only that one."""
    try:
        return stored_json(row, name), False
    except StoredJsonUnreadable:
        return None, True


def _shown_details(f) -> dict:
    """A finding's details as an admin view lists them: decoded once; one that cannot be is null and
    marked `details_unreadable`."""
    value, bad = shown_json(f, "details")
    return {"details": value, **({"details_unreadable": True} if bad else {})}


def _has_lists(rec) -> bool:
    return all(k in rec for k in LIST_ORDER)


async def games_pass(session_factory, state=None, limit: int = GAMES_PER_PASS) -> dict:
    """Games waiting for work, each in its own transaction so one bad game
    cannot hold back the rest. `state` is review_rules' published state; its
    ruleset is None unless a revision is loaded."""
    rs = state.ruleset if state is not None else None
    stats = {"evaluated": 0, "fired": 0, "rule_errors": 0}
    async with session_factory() as db:
        if await setting(db, "seat_evidence_worker") != "1":
            return {"off": 1}
    if rs is not None:
        await claim_active(session_factory, rs)
    async with session_factory() as db:
        cands = (await db.execute(_CANDIDATES, {"lim": limit,
                                                "rev": rs.rev if rs else None})).all()
        registry = await _registry(db)
    for key, lo, hi, _rx in cands:
        async with session_factory() as db:
            try:
                res = await evaluate_one(db, key, lo, hi, registry, rs)
                if res is None:               # rx: the active revision is not this worker's
                    await db.rollback()
                    stats["not_active"] = 1
                    break
                st, fired, errors, done = res
                await db.commit()
            except Exception as exc:          # noqa: BLE001 -- counted, next game
                await db.rollback()
                st, fired, errors, done = "error:" + type(exc).__name__, 0, 0, False
        stats[st] = stats.get(st, 0) + 1
        stats["evaluated"] += 1 if done else 0
        stats["fired"] += fired
        stats["rule_errors"] += errors
    return stats


async def _take_edits(db, horizon: int) -> int:
    """The eligibility edits waiting in review_edits (appended by the matches trigger of the review_judged
    migration, which marks nothing itself), taken under the caller's guard before anything else is read. Of
    a game the lane has folded (review_seen), the edited sitting, old and new, is marked, and every sitting
    of either player inside the revision's widest window (the sittings whose baseline the game is part of).
    An edit of a game not folded marks nothing: this transaction's fold, or a later one, reads the game as
    it now stands. An edit committed after this transaction's snapshot is not seen, so it stays for the next
    pass. Returns the rows taken."""
    edits = (await db.execute(text(
        "DELETE FROM review_edits e RETURNING e.player1_id, e.player2_id, "
        "       (e.ended_at AT TIME ZONE 'UTC')::date, "
        "       EXISTS (SELECT 1 FROM review_seen s WHERE s.match_id = e.match_id)"))).all()
    keys = sorted({(min(str(a), str(b)), max(str(a), str(b)), day) for a, b, day, seen in edits
                   if seen and a is not None and b is not None and a != b and day is not None})
    if keys:
        await db.execute(text(
            "INSERT INTO review_sitting_dirty (pair_lo, pair_hi, day) "
            "SELECT * FROM unnest(CAST(:klo AS uuid[]), CAST(:khi AS uuid[]), CAST(:kday AS date[])) "
            "UNION "
            "SELECT LEAST(m.player1_id, m.player2_id), GREATEST(m.player1_id, m.player2_id), "
            "       (m.ended_at AT TIME ZONE 'UTC')::date "
            "  FROM matches m "
            " WHERE (m.player1_id = ANY(CAST(:p AS uuid[])) OR m.player2_id = ANY(CAST(:p AS uuid[]))) "
            "   AND m.is_ranked IS TRUE AND m.player1_id <> m.player2_id "
            "   AND m.ended_at > now() - make_interval(days => CAST(:h AS int)) "
            "ON CONFLICT (pair_lo, pair_hi, day) DO UPDATE SET marked_at = now()"),
            dict(_key_binds(keys), p=sorted({p for lo, hi, _day in keys for p in (lo, hi)}), h=horizon))
    return len(edits)


async def _mark_dirty(db, rs, limit: int):
    """Fold committed ranked match rows into the persisted dirty-sitting set. The caller holds the active
    revision's row FOR SHARE (judging_guard) and it names rs's revision: which revision the ledger serves
    is decided there (claim_active seeds it), never here.

    The ledger is DURABLE and keyed by row, not by position: every ranked,
    not invalidated row created or ended inside the revision's widest window
    that review_seen does not yet hold is read (an anti-join), its sitting
    marked dirty and its id recorded in review_seen, in the same transaction.
    `created_at` is a transaction-time stamp, not commit order: a row whose
    transaction committed after a later-stamped row was already folded is
    still absent from review_seen, so the next pass reads it. A row is read at
    least READY_LAG_S after it was stamped. An invalidated row is not folded
    (rw, restored games): restored later, it is read as a new row and its
    sitting marked. A row edited after it was folded (an invalidation, a
    restore, a correction) is not this fold's: the eligibility trigger of
    the review_judged migration revokes its receipts and queues the edit (review_edits), and
    _take_edits, first here, marks its sittings and its players' comparison sittings. An id leaves review_seen once its row was created AND
    ended outside the window (the fold reads neither), receipts once their
    game ended outside both the window and RECEIPT_KEEP_DAYS (rw: the tab
    reads up to that many days back), or their game is gone. Returns the rows consumed."""
    horizon = rs.horizon_days()
    await _take_edits(db, horizon)               # first: it reads review_seen before the retention below
    await db.execute(text(
        "DELETE FROM review_seen s WHERE s.created_at <= now() - make_interval(days => CAST(:h AS int)) "
        "   AND NOT EXISTS (SELECT 1 FROM matches m WHERE m.id = s.match_id "
        "                     AND m.ended_at > now() - make_interval(days => CAST(:h AS int)))"),
        {"h": horizon})
    await db.execute(text(
        "DELETE FROM review_judged j WHERE NOT EXISTS (SELECT 1 FROM matches m WHERE m.id = j.match_id "
        "   AND m.ended_at > now() - make_interval(days => CAST(:k AS int)))"),
        {"k": max(horizon, RECEIPT_KEEP_DAYS)})
    rows = (await db.execute(text(
        "SELECT m.id, m.created_at, LEAST(m.player1_id, m.player2_id) lo, "
        "       GREATEST(m.player1_id, m.player2_id) hi, (m.ended_at AT TIME ZONE 'UTC')::date d "
        "  FROM matches m "
        " WHERE (m.created_at > now() - make_interval(days => CAST(:h AS int)) "
        "        OR m.ended_at > now() - make_interval(days => CAST(:h AS int))) "
        "   AND m.created_at <= now() - make_interval(secs => CAST(:lag AS int)) "
        "   AND m.is_ranked IS TRUE AND m.invalidated_at IS NULL "
        "   AND m.player1_id <> m.player2_id AND m.ended_at IS NOT NULL "
        "   AND NOT EXISTS (SELECT 1 FROM review_seen s WHERE s.match_id = m.id) "
        " ORDER BY m.created_at, m.id LIMIT CAST(:lim AS int)"),
        {"h": horizon, "lag": READY_LAG_S, "lim": limit})).mappings().all()
    if not rows:
        return 0
    keys = sorted({(str(r["lo"]), str(r["hi"]), r["d"]) for r in rows})
    await db.execute(text(
        "INSERT INTO review_sitting_dirty (pair_lo, pair_hi, day) "
        "SELECT * FROM unnest(CAST(:lo AS uuid[]), CAST(:hi AS uuid[]), CAST(:d AS date[])) "
        "ON CONFLICT (pair_lo, pair_hi, day) DO UPDATE SET marked_at = now()"),
        {"lo": [k[0] for k in keys], "hi": [k[1] for k in keys], "d": [k[2] for k in keys]})
    await db.execute(text(
        "INSERT INTO review_seen (match_id, created_at) "
        "SELECT * FROM unnest(CAST(:ids AS uuid[]), CAST(:ts AS timestamptz[])) "
        "ON CONFLICT (match_id) DO NOTHING"),
        {"ids": [str(r["id"]) for r in rows], "ts": [r["created_at"] for r in rows]})
    return len(rows)


# rv (the judged base): which games a sitting rule's own population admits, before any firing threshold.
# Each operator's admission is written from the same pieces its bound statement is built from
# (review_measures._pop over the rule's bound registry entries, the operator's own per-game test); the
# bound statement text itself is never changed, so the revision's code fingerprint holds. A test pins
# each admission test as a part of its operator's bound statement text.
def _admit_rate(a, R):
    return ""


def _admit_binomial(a, R):
    t1, t2 = R(a["trials"], "side").data
    s1, s2 = R(a["successes"], "side").data
    one = "(({t}) > 0 AND ({s}) IS NOT NULL AND ({s}) >= 0 AND ({s}) <= ({t}))"
    return " AND ({} OR {})".format(one.format(t=t1, s=s1), one.format(t=t2, s=s2))


def _admit_step(a, R):
    (num,) = R(a["num"], "reporter").data
    (den,) = R(a["den"], "row").data
    return " AND {d} >= CAST(:min_den AS int) AND ({n})::float / NULLIF({d}, 0) IS NOT NULL".format(n=num, d=den)


SITTING_ADMITS = {"sitting.rate_vs_own": _admit_rate, "sitting.binomial_vs_own": _admit_binomial,
                  "sitting.step_ratio": _admit_step}
# the games of the pass's own keys, final in the pass's snapshot: no series, or a series whose completion
# that snapshot sees (never a comparison with now())
_TARGET_KEYS = ("(LEAST(m.player1_id, m.player2_id), GREATEST(m.player1_id, m.player2_id), "
                "(m.ended_at AT TIME ZONE 'UTC')::date) IN (SELECT * FROM unnest(CAST(:klo AS uuid[]), "
                "CAST(:khi AS uuid[]), CAST(:kday AS date[]))) "
                "AND (m.series_id IS NULL OR EXISTS (SELECT 1 FROM ranked_series fin "
                "WHERE fin.id = m.series_id AND fin.completed_at IS NOT NULL))")


def sitting_targets(rule):
    """(sql, binds) selecting the ids of the games `rule`'s own population admits among the pass's keys
    (binds klo, khi, kday added by the caller). An operator with no admission written raises KeyError, so
    that rule writes no receipt and its keys stay dirty."""
    entry, args, refs = rule.sitting
    R = rr._bound_lookup(refs)
    join, pop = rm._pop(args["filters"], R)
    sql = "SELECT DISTINCT m.id FROM matches m %s WHERE %s%s AND %s" % (
        join, pop, SITTING_ADMITS[entry.name](args, R), _TARGET_KEYS)
    binds = rm.sitting_binds(entry, args)
    named = set(rr._BIND.findall(sql))
    return sql, {k: v for k, v in binds.items() if k in named}


def _retryable(exc) -> bool:
    """A serialization failure or a deadlock (asyncpg's own classes for those two states), anywhere in the
    batch, the driver's error found on the exception or the errors it was raised from: the whole batch is
    retried."""
    import asyncpg.exceptions as _pgx
    from sqlalchemy.exc import DBAPIError
    todo, seen = [exc], []
    while todo:
        e = todo.pop()
        if e is None or any(e is s for s in seen):
            continue
        if isinstance(e, (_pgx.SerializationError, _pgx.DeadlockDetectedError)):
            return True
        seen.append(e)
        todo.extend([e.__cause__, e.__context__] + ([e.orig] if isinstance(e, DBAPIError) else []))
    return False


SITTING_TRIES = 3


async def sitting_pass(session_factory, state=None, *, limit: int = SITTINGS_PER_PASS,
                       mark_limit: int = MARK_ROWS_PER_PASS) -> dict:
    """The revision's sitting rules over the oldest dirty sittings, in ONE transaction at REPEATABLE READ:
    the active revision's row locked FOR SHARE through the commit (judging_guard: a worker whose revision
    the row does not name writes nothing), the marking, the choice of at most `limit` whole keys in a
    fixed order, every rule (each in its own savepoint: its findings, the removal of the unposted findings
    of the chosen keys it no longer produces, and one receipt per game its own population admitted, final
    in the shared snapshot) and the clearing of the keys every rule judged. A rule that fails over more
    than one key is run again over each key alone (_judge_alone): a key it cannot judge stays dirty and
    goes to the back of the queue, and the other keys are judged and cleared. A key with a game not yet
    final (end lag, an open series) is marked again instead of cleared, so that game is judged once it is
    final. A serialization failure or a deadlock anywhere, the commit included, rolls the whole batch back
    and retries it from the guard, at most SITTING_TRIES times. The pass first claims the active revision's
    row for its revision (claim_active), so a revision with no sitting rule still takes the row."""
    rs = state.ruleset if state is not None else None
    if rs is None:
        return {"evaluated": 0, "fired": 0, "rule_errors": 0}
    async with session_factory() as db:
        if await setting(db, "seat_evidence_worker") != "1":
            return {"off": 1}
    await claim_active(session_factory, rs)
    if not rs.sitting_rules:
        return {"evaluated": 0, "fired": 0, "rule_errors": 0}
    last = None
    for _try in range(SITTING_TRIES):
        try:
            return await _sitting_batch(session_factory, rs, limit, mark_limit)
        except Exception as exc:              # noqa: BLE001 -- retried only when retryable
            if not _retryable(exc):
                raise
            last = exc
    return {"retry_exhausted": type(last).__name__, "evaluated": 0, "fired": 0, "rule_errors": 0}


def _key_binds(keys) -> dict:
    return {"klo": [str(k[0]) for k in keys], "khi": [str(k[1]) for k in keys], "kday": [k[2] for k in keys]}


def _key_name(k) -> str:
    return "%s|%s|%s" % (k[0], k[1], k[2])


async def _judge_rule(db, rs, rule, snap, keys) -> int:
    """One sitting rule over the dirty keys `keys` (the statement reads every dirty key marked at or before
    `snap`; the caller arranges that those are exactly `keys`), in the caller's savepoint: its findings
    upserted and posted, the unposted findings of these keys it no longer produces removed (rx: a corrected
    sitting rerun below its threshold), its receipts revoked for the games of these keys inside its window
    that its population no longer admits, and written for every game it admits. Returns the findings."""
    kb = _key_binds(keys)
    chosen = {_key_name(k) for k in keys}
    sql, binds = rs.sitting_statement(rule)
    binds["snap"] = snap
    rows = (await db.execute(text(sql), binds)).mappings().all()
    produced = set()
    for dedup, mid, items in rs.sitting_items(rule, rows):
        if dedup not in chosen:
            continue
        fid = await upsert_finding(db, "sitting", dedup, rule.id, rs.rev, mid, {"items": items})
        await post_finding(db, fid, rs)
        produced.add(dedup)
    await db.execute(text(
        "DELETE FROM seat_evidence_findings WHERE scope = 'sitting' AND rule_id = CAST(:rid AS varchar) "
        "   AND flag_id IS NULL AND dedup_key = ANY(CAST(:keys AS varchar[])) "
        "   AND NOT (dedup_key = ANY(CAST(:made AS varchar[])))"),
        {"rid": rule.id, "keys": sorted(chosen), "made": sorted(produced) or [""]})
    tsql, tbinds = sitting_targets(rule)
    # rw (eligibility): a game of these keys inside this rule's window that its population no longer admits (a
    # corrected input, an invalidation) loses this rule's receipt; a game past the window keeps the receipt it
    # earned (the tab reads it)
    await db.execute(text(
        "DELETE FROM review_judged j USING matches m "
        " WHERE j.rules_rev = CAST(:rev AS varchar) AND j.rule_id = CAST(:rid AS varchar) "
        "   AND m.id = j.match_id "
        "   AND m.ended_at > now() - make_interval(days => CAST(:wd AS int)) "
        "   AND (LEAST(m.player1_id, m.player2_id), GREATEST(m.player1_id, m.player2_id), "
        "        (m.ended_at AT TIME ZONE 'UTC')::date) IN (SELECT * FROM unnest("
        "        CAST(:klo AS uuid[]), CAST(:khi AS uuid[]), CAST(:kday AS date[]))) "
        "   AND j.match_id NOT IN (" + tsql + ")"),
        dict(tbinds, rev=rs.rev, rid=rule.id, wd=rule.sitting[1]["window_days"], **kb))
    await db.execute(text(
        "INSERT INTO review_judged (rules_rev, rule_id, match_id) "
        "SELECT CAST(:rev AS varchar), CAST(:rid AS varchar), t.id FROM (" + tsql + ") t "
        "ON CONFLICT (rules_rev, rule_id, match_id) DO UPDATE SET judged_at = now()"),
        dict(tbinds, rev=rs.rev, rid=rule.id, **kb))
    return len(produced)


async def _judge_alone(db, rs, rule, snap, key, others, stamps) -> int:
    """rx (a failing sitting): `rule` over the one dirty key `key`, in the caller's savepoint: the other
    chosen keys are moved past `snap` for the statement and put back at their own stamps (`stamps`) after
    it, so the statement reads `key` alone."""
    ob = _key_binds(others)
    if others:
        await db.execute(text(
            "UPDATE review_sitting_dirty SET marked_at = CAST(:after AS timestamptz) "
            " WHERE (pair_lo, pair_hi, day) IN (SELECT * FROM unnest(CAST(:klo AS uuid[]), "
            "       CAST(:khi AS uuid[]), CAST(:kday AS date[])))"),
            dict(ob, after=snap + timedelta(microseconds=1)))
    fired = await _judge_rule(db, rs, rule, snap, [key])
    if others:
        await db.execute(text(
            "UPDATE review_sitting_dirty d SET marked_at = s.at "
            "  FROM unnest(CAST(:klo AS uuid[]), CAST(:khi AS uuid[]), CAST(:kday AS date[]), "
            "              CAST(:kat AS timestamptz[])) AS s(lo, hi, day, at) "
            " WHERE d.pair_lo = s.lo AND d.pair_hi = s.hi AND d.day = s.day"),
            dict(ob, kat=[stamps[_key_name(k)] for k in others]))
    return fired


async def _reconcile(db, rs, active, marked) -> None:
    """rx (restore reconciliation): the revision's receipts are shown (review_cursor names it, the row the
    cheat page reads) only once they are reconciled after the claim that seeded them: the fold has read
    every row (a pass that folded none stamps `folded_at`) and no key marked before that stamp is still
    dirty (each was judged, or failed and went to the back of the queue). A claim that did not seed (the
    same revision activated again) leaves the shown revision as it is."""
    rec = await _authority_get(db, RECONCILE_KEY)
    if rec is None or rec.get("act") != _activation_id(active) or rec.get("done") is True:
        return
    folded = rec.get("folded_at")
    if folded is None:
        if marked:
            return
        folded = (await db.execute(text("SELECT CAST(now() AS text)"))).scalar()
        rec = dict(rec, folded_at=folded)
    left = (await db.execute(text(
        "SELECT EXISTS (SELECT 1 FROM review_sitting_dirty WHERE marked_at < CAST(CAST(:f AS text) AS timestamptz))"),
        {"f": folded})).scalar()
    if not left:
        rec = dict(rec, done=True)
        await db.execute(text(
            "INSERT INTO review_cursor (name) VALUES (:n) ON CONFLICT (name) DO NOTHING"), {"n": CURSOR})
        await db.execute(text(
            "UPDATE review_cursor SET rules_rev = :rev, updated_at = now() WHERE name = :n"),
            {"rev": rs.rev, "n": CURSOR})
    await _authority_put(db, RECONCILE_KEY, rec)


async def _sitting_batch(session_factory, rs, limit, mark_limit) -> dict:
    async with session_factory() as db:
        await db.connection(execution_options={"isolation_level": "REPEATABLE READ"})
        if await setting(db, "seat_evidence_worker") != "1":
            await db.rollback()
            return {"off": 1}
        active = await judging_guard(db, rs)
        if active is None:
            # rx (the one authority): the active revision's row does not name this worker's revision
            await db.rollback()
            return {"not_active": 1, "evaluated": 0, "fired": 0, "rule_errors": 0}
        marked = await _mark_dirty(db, rs, mark_limit)
        keys = (await db.execute(text(
            "SELECT pair_lo, pair_hi, day, marked_at FROM review_sitting_dirty "
            " ORDER BY marked_at, pair_lo, pair_hi, day LIMIT CAST(:lim AS int)"), {"lim": limit})).all()
        stats = {"marked_rows": marked, "evaluated": len(keys), "fired": 0, "rule_errors": 0}
        if not keys:
            await _reconcile(db, rs, active, marked)
            await db.commit()
            return stats
        # the bound statements read review_sitting_dirty up to `snap`; every key marked before the latest chosen
        # stamp `top` is chosen (the order), so only a key marked at `top` itself can lie beyond the limit. rx (tied
        # keys): the chosen keys at `top` alone move one microsecond earlier and `snap` is that stamp, so the
        # statements read the chosen keys alone and no key beyond the limit is rewritten; the next pass takes
        # those keys first, in the key order
        top = max(k[3] for k in keys)
        snap = top - timedelta(microseconds=1)
        kb = _key_binds(keys)
        await db.execute(text(
            "UPDATE review_sitting_dirty SET marked_at = CAST(:snap AS timestamptz) "
            " WHERE marked_at = CAST(:top AS timestamptz) AND (pair_lo, pair_hi, day) IN (SELECT * FROM unnest("
            "       CAST(:klo AS uuid[]), CAST(:khi AS uuid[]), CAST(:kday AS date[])))"),
            dict(kb, snap=snap, top=top))
        stamps = {_key_name(k): (snap if k[3] == top else k[3]) for k in keys}
        failed = set()
        for rule in rs.sitting_rules:
            try:
                async with db.begin_nested():
                    fired = await _judge_rule(db, rs, rule, snap, keys)
                stats["fired"] += fired
                continue
            except Exception as exc:          # noqa: BLE001 -- counted; retryable: whole batch
                if _retryable(exc):
                    raise
                stats["rule_errors"] += 1
            if not keys[1:]:
                failed.update(_key_name(k) for k in keys)
                continue
            for k in keys:
                others = [x for x in keys if x is not k]
                try:
                    async with db.begin_nested():
                        fired = await _judge_alone(db, rs, rule, snap, k, others, stamps)
                    stats["fired"] += fired
                except Exception as exc:      # noqa: BLE001 -- this key stays dirty; retryable: whole batch
                    if _retryable(exc):
                        raise
                    failed.add(_key_name(k))
        if failed:
            stats["keys_failed"] = len(failed)
        waiting = {_key_name(r) for r in (await db.execute(text(
            "SELECT DISTINCT LEAST(m.player1_id, m.player2_id), GREATEST(m.player1_id, m.player2_id), "
            "       (m.ended_at AT TIME ZONE 'UTC')::date FROM matches m "
            " WHERE m.is_ranked IS TRUE AND m.invalidated_at IS NULL AND m.player1_id <> m.player2_id "
            "   AND m.ended_at > now() - make_interval(days => CAST(:h AS int)) "
            "   AND (LEAST(m.player1_id, m.player2_id), GREATEST(m.player1_id, m.player2_id), "
            "        (m.ended_at AT TIME ZONE 'UTC')::date) IN (SELECT * FROM unnest(CAST(:klo AS uuid[]), "
            "        CAST(:khi AS uuid[]), CAST(:kday AS date[]))) "
            "   AND (m.ended_at > now() - make_interval(secs => CAST(:lag AS int)) "
            "        OR NOT (m.series_id IS NULL OR EXISTS (SELECT 1 FROM ranked_series fin "
            "                WHERE fin.id = m.series_id AND fin.completed_at IS NOT NULL)))"),
            dict(kb, h=rs.horizon_days(), lag=READY_LAG_S))).all()}
        # rw (a failing sitting): a key a rule failed over stays dirty and goes to the back of the queue, so a
        # failure that repeats on it never holds back the sittings behind it
        again = [k for k in keys if _key_name(k) in waiting or _key_name(k) in failed]
        done = [k for k in keys if not (_key_name(k) in waiting or _key_name(k) in failed)]
        for group, stmt in ((done, "DELETE FROM review_sitting_dirty WHERE (pair_lo, pair_hi, day) IN "),
                            (again, "UPDATE review_sitting_dirty SET marked_at = now() "
                                    "WHERE (pair_lo, pair_hi, day) IN ")):
            if group:
                await db.execute(text(
                    stmt + "(SELECT * FROM unnest(CAST(:klo AS uuid[]), CAST(:khi AS uuid[]), "
                    "CAST(:kday AS date[])))"), _key_binds(group))
        await _reconcile(db, rs, active, marked)
        await db.commit()
    return stats


async def purge_pass(session_factory) -> dict:
    """Retention: lists out of the payload after LIST_RETENTION_DAYS; records
    never attached after GAME_EXPIRY_DAYS; compat rows and unposted seat
    findings after a year. flagged_matches rows are never removed."""
    out = {}
    async with session_factory() as db:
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
        # which no seat key can; the key form names the domain whether or not
        # the domain column exists (it comes with the card lane's migration).
        # Card and combat findings follow their own lanes' purges.
        out["findings"] = (await db.execute(text(
            "DELETE FROM seat_evidence_findings WHERE flag_id IS NULL "
            "  AND dedup_key NOT LIKE 'card %' AND dedup_key NOT LIKE 'combat %' "
            "  AND changed_at < now() - make_interval(days => CAST(:d AS int))"),
            {"d": FINDING_RETENTION_DAYS})).rowcount
        await db.commit()
    return out


# -- the route's store (called by main.submit_seat_evidence) -----------------

async def store_record(db, env: dict, rec: dict, seat_id, other_id, header_version) -> dict:
    """Insert the first record for (stable key, seat), or answer the repeat.
    Serialized per seat by a transaction advisory lock, so the hourly cap and
    the first-record rule hold under concurrent deliveries. Returns the answer
    body; raises EvidenceRefused(409/429)."""
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"),
                     {"k": "seat_evidence:" + str(seat_id)})
    digest = hashlib.sha256(env["record_bytes"]).hexdigest()
    prior = (await db.execute(text(
        "SELECT id, attach_key, other_player_id, payload_sha256, conflict_at FROM seat_evidence "
        "WHERE stable_game_key = :k AND seat_player_id = :s FOR UPDATE"),
        {"k": env["stable"], "s": seat_id})).mappings().first()
    if prior is not None:
        if (prior["attach_key"] == env["attach"] and prior["other_player_id"] == other_id
                and prior["payload_sha256"] == digest):
            return {"status": "already_recorded"}
        kind = ("attach_key" if prior["attach_key"] != env["attach"]
                else "other_seat" if prior["other_player_id"] != other_id else "payload")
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
    return {"status": "recorded"}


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


async def register_digest(db, version, variant, commit, sha, source="release") -> dict:
    """Admin registration of one release tuple (the uploaded release asset's
    digest is the authority, never a local rebuild). `source` is `release`,
    or `beta` for a tester build the maintainer names."""
    if source not in RELEASE_SOURCES:
        raise EvidenceRefused(422, "release_source")
    if not (isinstance(version, str) and _BUILD_PART.fullmatch(version) and 0 < len(version) <= 16
            and isinstance(variant, str) and _BUILD_PART.fullmatch(variant) and 0 < len(variant) <= 16
            and isinstance(commit, str) and _BUILD_PART.fullmatch(commit) and len(commit) <= 12
            and isinstance(sha, str) and _HEX64.fullmatch(sha)):
        raise EvidenceRefused(422, "release_tuple")
    got = (await db.execute(text(
        "INSERT INTO mod_release_digests (version, variant, commit_sha, dll_sha256, source) "
        "VALUES (:v, :var, :c, :s, :src) ON CONFLICT DO NOTHING RETURNING version"),
        {"v": version, "var": variant, "c": commit, "s": sha, "src": source})).first()
    await db.commit()
    return {"status": "registered" if got else "already_registered"}


# -- the admin read ----------------------------------------------------------

def _norm_pair(a, b):
    return (a, b) if str(a) < str(b) else (b, a)


async def admin_view(db, *, match_id=None, stable_game_key=None, rs=None) -> dict:
    """Both records of a game, its findings (rule id, revision, details, the
    posted flag), the comparison computed now (descriptions only; the
    parameterised parts need a loaded revision), every record under the same
    stable key whether attached or not, and both accounts' latest compat rows.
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
            # The comparison reads the records the match's own key names (all
            # of them while no match is attached), and it is ALWAYS rendered:
            # after the purge the retained aggregates and the availability
            # metadata stay, and only the list-derived parts read unavailable.
            named, _other = attached_records(rs_rows, match)
            view_rows = named if match is not None else rs_rows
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
                "SELECT p.steam_id, c.outcome, c.other_plugin_count, c.other_plugins, c.mod_version, "
                "       c.received_at FROM client_compat_events c JOIN players p ON p.id = c.player_id "
                "WHERE c.player_id IN (:a, :b) ORDER BY c.received_at DESC, c.id DESC LIMIT CAST(:lim AS int)"),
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
                **({"compared_records": own} if len(compared) != len(view_rows) else {}),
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


# rw (the pairing class: W24-W28, V3, V6): ONE shape check per record type, for a STORED record. The
# pass (before it pairs or evaluates a game's records), every lane's admin view (before it compares
# them) and the cheat page's full view (cp_record_fault) all ask the same function of their lane:
# seat_evidence.record_fault, identity_clock_evidence.ice_record_fault, card_evidence.card_record_fault,
# combat_evidence.combat_record_fault. Each is the lane's intake check, read as stored: every key of
# the layout present (an optional key may be absent; the retention purge's lists are either all present
# or all absent, never some), no other key, every value inside its own field check, and the lane's
# cross-field rules over the record (with the purged lists read as empty). A stored object's keys are
# compared as a set (jsonb keeps its own key order), at every depth. A record with a fault is set
# aside alone: never paired, never compared, never evaluated.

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


def stored_fault(rec, checks, *, optional=(), purged=(), fill=None, rules=None, lists_kept=None):
    """The first fault of the stored record `rec` against one lane's layout, or None. `checks` is the
    layout in order, (key, a test of the stored value); `optional` keys may be absent; `purged` keys are
    all present or all absent, and `fill` gives each its value as empty; `rules` (the lane's cross-field
    rules) is called on the record with any purged key filled and raises for a fault. rx (the untouched record):
    `lists_kept` is True when the row's own purge stamp is unset (the retention purge never ran on it):
    then every purged key is required, so a record missing them is a fault; None (the stamp not read)
    leaves them all present or all absent. A fault names a key, "record" when `rec` is no object, or
    "rules" when the cross-field rules refuse (or raise)."""
    if not isinstance(rec, dict):
        return "record"
    keys = [k for k, _c in checks]
    extra = [k for k in rec if k not in keys]
    if extra:
        return str(extra[0])
    held = [k for k in purged if k in rec]       # any purged key held: every purged key is required
    if lists_kept is True:
        held = list(purged)                      # never purged: every purged key is required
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


def record_fault(rec, lists_kept=None):
    """Seat: the first fault of a stored seat record (stored_fault over RECORD_SPEC, `end` optional, the
    five event lists purged together, check_record's cross-field rules; `lists_kept` as stored_fault's),
    or None."""
    return stored_fault(rec, [(k, (lambda c: lambda v: stored_spec_ok(c, v))(c)) for k, c in RECORD_SPEC],
                        optional=OPTIONAL_KEYS, purged=LIST_ORDER, fill={k: [] for k in LIST_ORDER},
                        rules=_seat_rules, lists_kept=lists_kept)


def view_readable(rec) -> bool:
    """A decoded seat record a view or the pass compares: one with no fault (record_fault)."""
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

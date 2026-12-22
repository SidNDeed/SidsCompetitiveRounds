"""Team-game evidence, server half (slice A1 of the cheat-cover lane; migration 440).

What this module holds:

  * the team envelope check (contract team-evidence-v1, section 2.3), the team
    signing canonical and its digest (section 2.4),
  * the team form of each record kind it accepts (section 4): a self part `s`,
    one part per other fighter `o[j]` (slot j+1, named by the envelope's
    `others[j]`), and `x.late`; card keeps its one top-level shape with the
    role index widened to the slot index,
  * the body's reader for the five routes (read_body): at most body_cap(kind)
    bytes are taken from the request, and one strict decode (strict_loads) is
    used for the body and for the record alike,
  * storage: one row per (kind, evidence key, seat) in `team_evidence`, one row
    per slot in `team_evidence_others`, the retry rule (the stored
    `canon_digest` decides), the conflict stamp and the hourly cap.

What it never does: its statements read and write only `team_evidence` and
`team_evidence_others`, and read `runtime_settings`. It does not touch a
match, a series, a rating, gold or a flag. A record is a statement by the seat
that sent it; nothing here judges one.

The modes are 2v2 and FFA. 1v2 is neither judged nor recorded, so an
envelope that names it is refused with the word of any unknown mode, 400
`team.mode`.

The combat kind is open on this tree's combat wire: the layout and its first
amendment. A second wire amendment adds four values to the death rows and
marks its records with a caps bit of its own (COMBAT_A2_BIT). It is not in
this tree, so a record that carries that bit is refused 404 `team.wire` and
nothing of it is stored.

Not here yet (later parts of the slice): the attach of records to their game
row, the retention passes and the readers.
"""

from __future__ import annotations

import hashlib as _te_hashlib
import hmac as _te_hmac
import json as _te_json
import re as _te_re
import sys as _te_sys

from sqlalchemy import text as _te_text

import card_measures as _tcm
import combat_measures as _tcbm
import identity_clock_evidence as _tice
import seat_evidence as _tse

TEAM_CONTRACT = "team-evidence-v1"
SCHEMA = 1
TEAM_BUILD = 1
TEAM_SIGN_PREFIX = "team-evidence:v1:"
TEAM_KINDS = ("seat", "card", "combat", "identity_clock", "movement")
# The kinds whose routes store. A kind of TEAM_KINDS that is not named here is
# closed: its route answers 404 `team.kind`.
ACCEPTED_KINDS = ("seat", "card", "combat", "identity_clock", "movement")
TEAM_MODES = ("2v2", "ffa")
# The number of others each mode's roster has (contract 2.3: 1..9 others;
# 2v2 is four fighters, FFA up to ten). A roster of another length is refused
# 400 `team.others`.
ROSTER = {"2v2": (3, 3), "ffa": (1, 9)}
OTHERS_MAX = 9
LATE_MAX = 9
HOURLY_CAP = 40
SWITCH = "team_evidence_accept"
OFF_WORD = "team_evidence_off"     # the 503 answer's word while the switch is off
# Bytes per record: the self part's cap plus k times the other part's cap
# (contract 4.6). Card has no s/o split; its cap is the same sum over the
# whole record.
TEAM_CAPS = {"seat": (4096, 12288), "card": (4096, 8192), "combat": (16384, 16384),
        "identity_clock": (16384, 8192), "movement": (1536, 1536)}
# The census word of each kind (evidence_refusal_daily.kind, contract 2.6).
CENSUS_KIND = {"seat": "teamseat", "card": "teamcard", "combat": "teamcombat",
               "identity_clock": "teamident", "movement": "teammove"}
ROUTE_PATH = {"seat": "/api/v1/matches/team-evidence/seat",
              "card": "/api/v1/matches/team-evidence/card",
              "combat": "/api/v1/matches/team-evidence/combat",
              "identity_clock": "/api/v1/matches/team-evidence/identity-clock",
              "movement": "/api/v1/matches/team-evidence/movement"}
TEAM_ENVELOPE_KEYS = ("contract", "kind", "seat_steam_id", "others", "mode", "evidence_key",
                 "record", "sig")
TEAM_KEYS = ("schema", "s", "o", "x")

# A player id in its one canonical spelling: ASCII decimal digits only, 15 to
# 20 of them (the 1v1 bound, seat_evidence._STEAM), no sign and no leading
# zero. `[0-9]` is ASCII by construction; `\d` would also take every Unicode
# decimal digit.
_TEAM_STEAM = _te_re.compile(r"[1-9][0-9]{14,19}")
_EVIDENCE_KEY = _te_re.compile(r"[!#-\[\]-~]{1,53}_[0-9]{6}")
_TEAM_HEX64 = _te_re.compile(r"[0-9a-f]{64}")
_DECIMAL = _te_re.compile(r"[0-9]{1,20}")

# The body cap of each route: the largest request of its kind that the
# contract allows, in bytes, with every variable field at its bound:
#   121  the envelope's fixed characters: braces, the eight member names with
#        their quotes, colons and commas, the quotes of the six string values,
#        the brackets of `others`, and the contract word `team-evidence-v1`
#   + 20  `seat_steam_id`, at most 20 digits
#   + 206 `others`, 9 ids of at most 20 digits, each quoted, 8 commas
#   + 3   `mode`
#   + 60  `evidence_key`, at most 60 characters, none escaped (contract 2.5)
#   + 64  `sig`
#   = 474, plus the kind word, plus the record as a JSON string: the record's
#   characters are ' '..'~' only (contract 1.1), of which `"` and `\` take two
#   bytes inside the string, so at most 2 x record_cap(kind, 9).
BODY_FIXED = 474

# Counts kept by this process, for the lane's own log line (never /health).
COUNTS = {"others_unknown": 0}


class TeamRefused(_tse.EvidenceRefused):
    """A refusal of a team route: `field` is one of contract 2.6's words (the
    census counts it); `at` names the place inside the record, for the
    client's log only."""

    def __init__(self, status: int, field: str, at: str = ""):
        super().__init__(status, field)
        self.at = at


def answer_body(r: _tse.EvidenceRefused) -> dict:
    """The answer body of a refusal: the census word, and the place when one
    was named."""
    body = {"detail": r.field}
    if r.status == 409:
        # today's client queue reads a conflict by the word "conflict"
        body = {"status": "conflict", "detail": r.field}
    at = getattr(r, "at", "")
    if at:
        body["at"] = at
    return body


def evc_kinds() -> dict:
    """The five team kinds for main's evidence refusal census (_EVC_KINDS):
    the census word, this module, the route's path, and the modules whose
    literals are its refusal fields."""
    me = _te_sys.modules[__name__]
    return {CENSUS_KIND[k]: (me, ROUTE_PATH[k], (_tse, _tcm, _tcbm, _tice)) for k in TEAM_KINDS}


def health() -> dict:
    """What says the lane works, and nothing that moves with a player's
    records (contract 2.7)."""
    return {"team_evidence": {"build": TEAM_BUILD}}


# -- the one strict decode (both layers: the body and the record) -------------

class _Malformed(Exception):
    def __init__(self, word: str):
        super().__init__(word)
        self.word = word


def _team_members(pairs) -> dict:
    """An object's members in their order; a name that appears twice in one
    object is refused."""
    out = {}
    for name, value in pairs:
        if name in out:
            raise _Malformed("dup")
        out[name] = value
    return out


def _no_number(_text):
    raise _Malformed("number")


def strict_loads(raw: str, at: str):
    """The JSON value of `raw`, decoded once and strictly: a member name that
    appears twice in one object at any depth, a number with a fraction or an
    exponent, the constants NaN, Infinity and -Infinity, a nesting deeper
    than the decoder takes, and any text that is not one JSON value are each
    refused 422 `team.record` (place `<at>_dup`, `<at>_number`, `<at>_depth`,
    `<at>_json`). The body of a route and the record inside it are decoded
    here and nowhere else."""
    try:
        return _te_json.loads(raw, object_pairs_hook=_team_members, parse_float=_no_number,
                          parse_constant=_no_number)
    except _Malformed as ex:
        raise TeamRefused(422, "team.record", at + "_" + ex.word)
    except RecursionError:
        raise TeamRefused(422, "team.record", at + "_depth")
    except ValueError:
        raise TeamRefused(422, "team.record", at + "_json")


def stored_text(rec) -> str:
    """The text bound to `team_evidence.payload`: the serialization of the
    object the checks read, so the stored value is that object."""
    return _te_json.dumps(rec, separators=(",", ":"), ensure_ascii=True)


# -- the body's reader (the five routes) --------------------------------------

def body_cap(kind: str) -> int:
    """The largest request of `kind`, in bytes (the sum at BODY_FIXED)."""
    return BODY_FIXED + len(kind) + 2 * record_cap(kind, OTHERS_MAX)


async def read_body(chunks, declared, kind: str):
    """The body of a team route and the seat it names. `chunks` is the
    request's byte stream, `declared` its Content-Length header (or None).

    At most body_cap(kind) bytes are taken: a declared length over the cap is
    refused before a byte is read, and a stream at the first chunk that takes
    it over the cap; both 413 `team.cap`, before any decode. Then one strict
    decode (strict_loads, 422 `team.record`), then the body must be an object
    (400 `team.contract`) whose `seat_steam_id` has the canonical spelling
    (400 `team.steam_ids`). Nothing here reads the database. Raises
    TeamRefused."""
    cap = body_cap(kind)
    if isinstance(declared, str) and _DECIMAL.fullmatch(declared) and int(declared) > cap:
        raise TeamRefused(413, "team.cap", "body_bytes")
    raw = bytearray()
    async for chunk in chunks:
        raw += chunk[:cap + 1 - len(raw)]
        if len(raw) > cap:
            raise TeamRefused(413, "team.cap", "body_bytes")
    try:
        text_ = bytes(raw).decode("utf-8")
    except UnicodeDecodeError:
        raise TeamRefused(422, "team.record", "body_json")
    body = strict_loads(text_, "body")
    if not isinstance(body, dict):
        raise TeamRefused(400, "team.contract", "body")
    seat = body.get("seat_steam_id")
    if not isinstance(seat, str) or not _TEAM_STEAM.fullmatch(seat):
        raise TeamRefused(400, "team.steam_ids")
    return seat, body


# -- the envelope (contract 2.3) ---------------------------------------------

def parse_team_envelope(payload, route_kind: str) -> dict:
    """The envelope after its own checks. Raises TeamRefused(400/413/422).
    The signature is checked after this (verify_team_sig, which also holds its
    form); the record after the signature (parse_team_record)."""
    if not isinstance(payload, dict):
        raise TeamRefused(400, "team.contract", "body")
    if set(payload.keys()) != set(TEAM_ENVELOPE_KEYS):
        raise TeamRefused(400, "team.contract", "envelope_keys")
    if payload["contract"] != TEAM_CONTRACT:
        raise TeamRefused(400, "team.contract")
    kind = payload["kind"]
    if not isinstance(kind, str) or kind != route_kind or kind not in TEAM_KINDS:
        raise TeamRefused(400, "team.kind")
    if kind not in ACCEPTED_KINDS:
        # A closed kind: 404, which today's client queue keeps for its next
        # launch until the record's expiry.
        raise TeamRefused(404, "team.kind", "not_open")
    seat = payload["seat_steam_id"]
    if not isinstance(seat, str) or not _TEAM_STEAM.fullmatch(seat):
        raise TeamRefused(400, "team.steam_ids")
    others = payload["others"]
    if (not isinstance(others, list)
            or not all(isinstance(o, str) and _TEAM_STEAM.fullmatch(o) for o in others)):
        raise TeamRefused(400, "team.others")
    mode = payload["mode"]
    if not isinstance(mode, str) or mode not in TEAM_MODES:
        raise TeamRefused(400, "team.mode")
    least, most = ROSTER[mode]
    if not least <= len(others) <= most:
        raise TeamRefused(400, "team.others", "roster")
    key = payload["evidence_key"]
    if not isinstance(key, str) or not _EVIDENCE_KEY.fullmatch(key):
        raise TeamRefused(400, "team.evidence_key")
    # The signature's form is verify_team_sig's: a `sig` that is not 64 lowercase
    # hex digits is answered as a signature that does not hold (403).
    sig = payload["sig"]
    record_text = payload["record"]
    if not isinstance(record_text, str) or not record_text:
        raise TeamRefused(422, "team.record", "record")
    if not record_text.isascii():
        raise TeamRefused(422, "team.record", "record_ascii")
    record_bytes = record_text.encode("ascii")
    if len(record_bytes) > record_cap(kind, len(others)):
        raise TeamRefused(413, "team.cap")
    return {"kind": kind, "seat": seat, "others": list(others), "mode": mode, "key": key,
            "sig": sig, "record_text": record_text, "record_bytes": record_bytes}


def record_cap(kind: str, k: int) -> int:
    self_cap, other_cap = TEAM_CAPS[kind]
    return self_cap + k * other_cap


def check_others(env: dict) -> None:
    """DESIGN A1.1 step 6: `others` distinct, in ascending numeric order, and
    none equal to the seat. Every id here passed parse_team_envelope's canonical
    spelling (_TEAM_STEAM), and the seat is compared with the others by the same
    numbers that order the slots. Raises TeamRefused(422, "team.others")."""
    nums = [int(o) for o in env["others"]]
    if int(env["seat"]) in nums:
        raise TeamRefused(422, "team.others", "seat_in_others")
    if any(b <= a for a, b in zip(nums, nums[1:])):
        raise TeamRefused(422, "team.others", "order")


# -- the canonical (contract 2.4) --------------------------------------------

def _team_sha(b: bytes) -> str:
    return _te_hashlib.sha256(b).hexdigest()


def team_canonical(env: dict) -> str:
    return (TEAM_SIGN_PREFIX + env["kind"] + ":" + env["seat"] + ":" + ",".join(env["others"]) + ":"
            + _team_sha(env["key"].encode("ascii")) + ":" + env["mode"] + ":"
            + _team_sha(env["record_bytes"]))


def canon_digest(env: dict) -> str:
    return _team_sha(team_canonical(env).encode("ascii"))


def team_sign(key: str, env: dict) -> str:
    return _te_hmac.new(key.encode(), team_canonical(env).encode("ascii"), _te_hashlib.sha256).hexdigest()


def verify_team_sig(key: str, env: dict) -> bool:
    """True when `sig` is 64 lowercase hex digits (contract 2.3) and equals
    the HMAC of the canonical under `key`; any other `sig` is False, so the
    route answers it 403 `team.sig` as a signature that does not hold."""
    sig = env["sig"]
    if not key or not isinstance(sig, str) or not _TEAM_HEX64.fullmatch(sig):
        return False
    return _te_hmac.compare_digest(sig, team_sign(key, env))


# -- the record's team form (contract 4) -------------------------------------

_TI, _TA, _TL, _TO = _tse._I, _tse._A, _tse._L, _tse._O
TEAM_CNT = _TI(0, _tse.BIG)


def _split(spec, self_keys, other_keys, override=None):
    """The self part's spec and the other part's spec, each in the 1v1 order;
    `omit` stands in both (each part counts its own lists)."""
    override = override or {}
    out_s, out_o = [], []
    for key, check in spec:
        check = override.get(key, check)
        if key in self_keys or key == "omit":
            out_s.append((key, check))
        if key in other_keys or key == "omit":
            out_o.append((key, check))
    placed = set(self_keys) | set(other_keys) | {"omit"}
    if placed != {k for k, _ in spec}:
        raise AssertionError("every 1v1 key is placed exactly once")
    return tuple(out_s), tuple(out_o)


SEAT_SELF = ("schema", "t0", "t0_src", "master", "ranked", "end", "build", "dll", "game_dll",
             "compat", "foreign", "rtt", "offset", "clk_ppm", "mono_send", "blk_faults")
SEAT_OTHER = ("rounds", "age", "age_b", "drift", "cad", "obs", "other_build", "other_caps",
              "other_pub", "shots", "fire_floor", "imp", "dec", "push", "blk_sent", "hit_recv",
              "blk_recv", "hit_sent", "unpair")
# Contract 4.1, the one changed bound: each team score 0..10 (a game to 10).
TEAM_ROUNDS = _TA(_TI(0, 10), _TI(0, 10))
SEAT_SPEC_S, SEAT_SPEC_O = _split(_tse.RECORD_SPEC, SEAT_SELF, SEAT_OTHER, {"rounds": TEAM_ROUNDS})

IC_SELF = ("schema", "consts", "t0", "t0_src", "cost", "proc", "chk", "plug", "asm_n", "asm",
           "gdig", "aload", "ldir", "hp_all", "hp", "send_cfg", "pt_s", "unpair")
IC_OTHER = ("rpc_o", "gclk", "tdg", "cad_b", "pt_o")
IC_SPEC_S, IC_SPEC_O = _split(_tice.RECORD_SPEC, IC_SELF, IC_OTHER)

# Movement (contract 4.5), one part form for self and every other.
MOVE_BUCKETS = 32
MOVE_PEAKS = 8
MOVE_ROUNDS = 91
MOVE_PART = (
    ("h", _TA(*([TEAM_CNT] * MOVE_BUCKETS))),
    ("pk", _TL(TEAM_CNT, MOVE_PEAKS)),
    ("pv", _TL(TEAM_CNT, MOVE_PEAKS)),
    ("ms", _TL(_TI(0, 99999), MOVE_ROUNDS)),
    ("n", TEAM_CNT),
    ("g", TEAM_CNT),
    ("omit", _TO((("ms", TEAM_CNT),))),
)


def _check_part(part, spec, optional, at: str) -> None:
    if not isinstance(part, dict):
        raise TeamRefused(422, "team.record", at)
    keys = [k for k, _ in spec]
    want = [k for k in keys if k not in optional or k in part]
    if list(part.keys()) != want:
        missing = [k for k in want if k not in part]
        extra = [k for k in part if k not in keys]
        raise TeamRefused(422, "team.record", at + "." + (missing or extra or ["key_order"])[0])
    for key, check in spec:
        if key in part and not check(part[key]):
            raise TeamRefused(422, "team.record", at + "." + key)


def _check_x(x) -> None:
    if (not isinstance(x, dict) or list(x.keys()) != ["late"]
            or not _tse._is_int(x["late"]) or not 0 <= x["late"] <= LATE_MAX):
        raise TeamRefused(422, "team.record", "x")


def _check_split_form(rec, k: int, spec_s, spec_o, optional_s=()) -> None:
    if not isinstance(rec, dict) or list(rec.keys()) != list(TEAM_KEYS):
        raise TeamRefused(422, "team.record", "keys")
    if not _tse._is_int(rec["schema"]) or rec["schema"] != SCHEMA:
        raise TeamRefused(422, "team.record", "schema")
    _check_part(rec["s"], spec_s, optional_s, "s")
    if not isinstance(rec["o"], list) or len(rec["o"]) != k:
        raise TeamRefused(422, "team.record", "o")
    for j, part in enumerate(rec["o"]):
        _check_part(part, spec_o, (), "o[%d]" % j)
    _check_x(rec["x"])


def _check_omit_owner(rec, self_keys, other_keys) -> None:
    """Contract 4.1 `omit`, per part: `s` and each `o[j]` count their own
    lists. A part's counter for a list that the part does not hold (a list
    of the other place) must be 0; anything else is refused 422
    `team.record` at `<part>.omit.<list>`. Run after the form check, so every
    counter is already an int of its bound."""
    parts = [("s", rec["s"], self_keys)]
    parts += [("o[%d]" % j, part, other_keys) for j, part in enumerate(rec["o"])]
    for at, part, owned in parts:
        for name, count in part["omit"].items():
            if name not in owned and count != 0:
                raise TeamRefused(422, "team.record", at + ".omit." + name)


def _relabel(at: str, fn, *args) -> None:
    """Run a 1v1 invariant check; its refusal becomes team.record at `at`."""
    try:
        fn(*args)
    except _tse.EvidenceRefused as r:
        raise TeamRefused(422, "team.record", at + "." + r.field)


def _check_seat(rec, k: int, mode: str) -> None:
    _check_split_form(rec, k, SEAT_SPEC_S, SEAT_SPEC_O, _tse.OPTIONAL_KEYS)
    _check_omit_owner(rec, SEAT_SELF, SEAT_OTHER)
    for name in ("dll", "game_dll"):
        sha, state = rec["s"][name]
        if (state == "ok") != bool(sha):
            raise TeamRefused(422, "team.record", "s." + name)
    for j, part in enumerate(rec["o"]):
        _relabel("o[%d]" % j, _tse.check_events, part)


# An assembly version in ASCII digits only: the 1v1 entry check
# (identity_clock_evidence._VERSION) spells its digits `\d`, which also takes
# Unicode decimal digits; the team form holds them to `[0-9]`.
_IC_VERSION = _te_re.compile(r"(?:[0-9]{1,5}(?:\.[0-9]{1,5}){0,3})?")


def _check_identity_clock(rec, k: int, mode: str) -> None:
    _check_split_form(rec, k, IC_SPEC_S, IC_SPEC_O)
    _check_omit_owner(rec, IC_SELF, IC_OTHER)
    if not all(_IC_VERSION.fullmatch(e[1]) for e in rec["s"]["asm"]):
        raise TeamRefused(422, "team.record", "s.asm")
    # The 1v1 invariants over this seat's self part with each other part in
    # turn: the self rules read `s` (its `omit` too), the per-other rules
    # read that other's lists.
    for j, part in enumerate(rec["o"]):
        view = dict(rec["s"])
        view.update({key: part[key] for key in IC_OTHER})
        _relabel("o[%d]" % j, _tice.ice_check_invariants, view)


def _check_movement(rec, k: int, mode: str) -> None:
    _check_split_form(rec, k, MOVE_PART, MOVE_PART)
    for at, part in [("s", rec["s"])] + [("o[%d]" % j, p) for j, p in enumerate(rec["o"])]:
        for key in ("pk", "pv"):
            vals = part[key]
            if any(b > a for a, b in zip(vals, vals[1:])):
                raise TeamRefused(422, "team.record", at + "." + key)


# Combat (contract 4.3), built on this tree's wire (COMBAT_WIRE and its first
# amendment). Two rows are split and renamed, `bsel.target` names a slot
# (0 none, 1 self, 1+j slot j) and a death row's force senders name a slot
# (0 this seat, j slot j, -1 empty). The amendment's keys follow `omit` in the
# part that holds them when the self part's caps carry the amendment bit.
# The second wire amendment's four death-row values are not in this tree; a
# record that says it carries them is refused by _check_combat_wire.
COMBAT_SELF = ("schema", "consts", "caps", "t0", "t0_src", "frame_p50_us", "cost", "l_hat",
               "tb_tot", "tb", "gun_s", "tot_s", "ivl_s", "cx_s", "sh_s", "p3self", "b5_s",
               "b5_r", "push_s", "vchg", "bsel", "ch_s", "bd_s")
COMBAT_OTHER = ("a1s", "a1p", "a1m", "a1n", "a1sum", "rx_s", "rx_o", "gun_o", "tot_o", "ivl_o",
                "cx_o", "sh_o", "p3n", "p3dp0", "p3an0", "p3dp1", "p3an1", "p3hm", "p3top",
                "p3tb", "p3ht", "b5_o", "b5_h", "b5_c", "push_o", "ch_o", "bd_o")
# SPLIT rows: the 1v1 key, and the positions each part takes, under its name.
COMBAT_SPLIT = {"b5_tot": (("b5_tot_s", (0, 2, 3)), ("b5_tot_o", (1, 4, 5, 6, 7))),
                "r_tot": (("r_tot_s", (0, 2, 3, 4, 6)), ("r_tot_o", (1, 5, 7)))}
COMBAT_A1_SELF = ("drop", "cost_a1")
COMBAT_A1_OTHER = ("a1_tot",)
# The caps bit of the second wire amendment, the next one above the first
# amendment's highest (combat_measures.COMBAT_WIRE_A1, caps_hi 63).
COMBAT_A2_BIT = 64


def _combat_order(part: str) -> list:
    """The part's keys in the 1v1 order, a split row in its 1v1 place."""
    keys = []
    for key in _tcbm.KEYS:
        if key in COMBAT_SPLIT:
            keys.append(COMBAT_SPLIT[key][0 if part == "s" else 1][0])
        elif key == "omit" or key in (COMBAT_SELF if part == "s" else COMBAT_OTHER):
            keys.append(key)
    return keys


def _combat_fields(key: str, amend: bool, k: int):
    fields = []
    for f in _tcbm.fields_of(key, amend):
        name, lo, hi = f[0], f[1], f[2]
        if key == "bsel" and name == "target":
            hi = k + 1
        elif key in ("bd_s", "bd_o") and name.endswith("_snd"):
            hi = k
        fields.append((name, lo, hi) + tuple(f[3:]))
    return tuple(fields)


def _combat_key_ok(key: str, v, amend: bool, k: int) -> bool:
    for one, parts in COMBAT_SPLIT.items():
        for name, positions in parts:
            if key == name:
                fields = [_tcbm.SPEC[one][1][i] for i in positions]
                return _tcbm._row_ok(v, fields)
    if key in ("bsel", "bd_s", "bd_o"):
        spec = _tcbm.SPEC[key]
        fields = _combat_fields(key, amend, k)
        if not (isinstance(v, list) and len(v) <= spec[1]
                and all(_tcbm._row_ok(x, fields) for x in v)):
            return False
        return not (amend and key in _tcbm.DEATH_LISTS) or all(_tcbm._forces_ok(x, key) for x in v)
    if key in _tcbm.A1_KEYS:
        return _tcbm.check_amended_field(key, v)
    return _tcbm.check_field(key, v, amend)


def _check_combat_part(part, keys, amend, k, at):
    if not isinstance(part, dict):
        raise TeamRefused(422, "team.record", at)
    if list(part.keys()) != keys:
        missing = [key for key in keys if key not in part]
        extra = [key for key in part if key not in keys]
        raise TeamRefused(422, "team.record", at + "." + (missing or extra or ["key_order"])[0])
    for key in keys:
        if not _combat_key_ok(key, part[key], amend, k):
            raise TeamRefused(422, "team.record", at + "." + key)


def _check_combat_wire(s) -> None:
    """A self part whose caps carry the second amendment's bit and none above
    it (64..127) is refused 404 `team.wire`: a form this server does not read
    yet, answered with a closed kind's status. Any other caps value outside
    the wire is the form check's to refuse, 422 `team.record`."""
    caps = s.get("caps") if isinstance(s, dict) else None
    if _tse._is_int(caps) and COMBAT_A2_BIT <= caps < 2 * COMBAT_A2_BIT:
        raise TeamRefused(404, "team.wire", "s.caps")


def _check_combat(rec, k: int, mode: str) -> None:
    if not isinstance(rec, dict) or list(rec.keys()) != list(TEAM_KEYS):
        raise TeamRefused(422, "team.record", "keys")
    if not _tse._is_int(rec["schema"]) or rec["schema"] != SCHEMA:
        raise TeamRefused(422, "team.record", "schema")
    _check_combat_wire(rec["s"])
    amend = isinstance(rec["s"], dict) and _tcbm.amended(rec["s"])
    keys_s = _combat_order("s") + (list(COMBAT_A1_SELF) if amend else [])
    keys_o = _combat_order("o") + (list(COMBAT_A1_OTHER) if amend else [])
    _check_combat_part(rec["s"], keys_s, amend, k, "s")
    if not isinstance(rec["o"], list) or len(rec["o"]) != k:
        raise TeamRefused(422, "team.record", "o")
    for j, part in enumerate(rec["o"]):
        _check_combat_part(part, keys_o, amend, k, "o[%d]" % j)
    _check_x(rec["x"])
    _check_omit_owner(rec, COMBAT_SELF, COMBAT_OTHER)
    caps = rec["s"]["caps"]
    for section, needs in (_tcbm.A1_REQUIRES if amend else ()):
        if caps & _tcbm.W["caps"][section] and not caps & _tcbm.W["caps"][needs]:
            raise TeamRefused(422, "team.record", "s.caps")


# Card (contract 4.2): the 1v1 card record, schema 1 or 2, with every role
# index widened to the slot index 0..k (-1 unknown), then `x` last.
CW = _tcm.CARD_WIRE
CARD_SCHEMAS = (1, 2)
CARD_PO_CAP = 10
CARD_RG = (0, 2, 3)
CARD_KEYS = tuple(CW["keys"]) + ("x",)


def _team_rng(v, lo, hi) -> bool:
    return _tse._is_int(v) and lo <= v <= hi


def _card_checks(k: int, schema: int) -> dict:
    big, om, ixm = CW["big"], CW["ord_max"], CW["ix_max"]
    width = CW["widths"]
    caps = CW["caps"]
    plo, phi = CW["picks"]
    rmax = CW["rounds_max"]
    i32_hi = CW["int32"][1]

    def slot(v):
        return _team_rng(v, -1, k)

    def po(v):
        return isinstance(v, list) and len(v) <= CARD_PO_CAP and all(slot(x) for x in v)

    def held0(v):
        return (isinstance(v, list) and len(v) == k + 1
                and all(x is None or _tcm._ix_list(x, caps["held"]) for x in v))

    def ph(v):
        w_ph = width["ph"] + (1 if schema == 2 else 0)
        if not isinstance(v, list) or len(v) > caps["ph"]:
            return False
        for e in v:
            if not isinstance(e, list) or len(e) != w_ph:
                return False
            o, w, picks, rs_, ro, nd, done = e[:7]
            if not (_team_rng(o, 0, om) and slot(w) and _team_rng(picks, plo, phi) and _team_rng(rs_, 0, rmax)
                    and _team_rng(ro, 0, rmax) and _team_rng(nd, 0, om) and _team_rng(done, 0, 1)):
                return False
            if schema == 2 and not _team_rng(e[7], 0, 1):
                return False
        return True

    def hd_row(e):
        w_hd = width["hd"] + (1 if schema == 2 else 0)
        if not isinstance(e, list) or len(e) != w_hd:
            return False
        o, kk, w, wp, an, n, sl, sp_n, sp, pk, pi, ds, src, sq, vid, gl, gen, hn = e[:18]
        ok = (_team_rng(o, 0, om) and _team_rng(kk, 0, om) and slot(w) and slot(wp)
              and _team_rng(an, -1, big) and _team_rng(n, 0, big) and _tcm._ix_list(sl, caps["sl"])
              and _team_rng(sp_n, 0, big) and _tcm._ix_list(sp, caps["sp"])
              and _team_rng(pk, CW["pk_none"], om) and _team_rng(pi, -1, om) and _team_rng(ds, -1, 1)
              and _team_rng(src, -1, CW["src_max"]) and _team_rng(sq, -1, i32_hi)
              and _team_rng(vid, -1, i32_hi) and _team_rng(gl, -1, 1)
              and _team_rng(gen, CW["gen"]["unknown"], CW["gen"]["later"]) and _team_rng(hn, -1, big))
        if ok and schema == 2:
            ok = _tse._is_int(e[18]) and e[18] in CARD_RG
        return ok

    def hd(v):
        return isinstance(v, list) and len(v) <= caps["hd"] and all(hd_row(e) for e in v)

    def ap(v):
        if not isinstance(v, list) or len(v) > caps["ap"]:
            return False
        for e in v:
            if not isinstance(e, list) or len(e) != width["ap"]:
                return False
            w, ix, kind, vid = e
            if not (slot(w) and _team_rng(ix, -1, ixm) and _team_rng(kind, 0, 1) and _team_rng(vid, -1, i32_hi)):
                return False
        return True

    def tot(v):
        return (isinstance(v, list) and len(v) == k + 1
                and all(_tcm._ints(x, width["tot"], 0, big) for x in v))

    def omit(v):
        if not isinstance(v, dict) or list(v.keys()) != list(CW["omit_keys"]):
            return False
        for name, x in v.items():
            if name == CW["omit_pair"]:
                if not _tcm._ints(x, k + 1, 0, big):
                    return False
            elif not _team_rng(x, 0, big):
                return False
        return True

    checks = dict(_tcm._FIELD)
    checks.update({"schema": lambda v: _tse._is_int(v) and v == schema, "po": po, "held0": held0,
                   "ph": ph, "hd": hd, "ap": ap, "tot": tot, "omit": omit})
    return checks


def _check_card(rec, k: int, mode: str) -> None:
    if not isinstance(rec, dict):
        raise TeamRefused(422, "team.record", "record")
    schema = rec.get("schema")
    if not _tse._is_int(schema) or schema not in CARD_SCHEMAS:
        raise TeamRefused(422, "team.record", "schema")
    keys = list(rec.keys())
    want = [key for key in CARD_KEYS if key not in CW["optional"] or key in rec]
    if keys != want:
        missing = [key for key in want if key not in rec]
        extra = [key for key in keys if key not in CARD_KEYS]
        raise TeamRefused(422, "team.record", (missing or extra or ["key_order"])[0])
    checks = _card_checks(k, schema)
    for key in want[:-1]:
        if not checks[key](rec[key]):
            raise TeamRefused(422, "team.record", key)
    _check_x(rec["x"])
    if not _tcm._refs(rec) <= {c[0] for c in rec["cards"]}:
        raise TeamRefused(422, "team.record", "cards_named")
    if rec["inc"] & CW["inc"]["first"] and (rec["po"] or any(x is not None for x in rec["held0"])):
        raise TeamRefused(422, "team.record", "inc_first")
    # DESIGN 0.2: in FFA a seat never sees another fighter's candidate hand,
    # so its hands are its own (slot 0) only.
    if mode == "ffa" and any(e[2] != 0 for e in rec["hd"]):
        raise TeamRefused(422, "team.record", "hd.w")


_CHECK = {"seat": _check_seat, "card": _check_card, "combat": _check_combat,
          "identity_clock": _check_identity_clock, "movement": _check_movement}


def parse_team_record(env: dict) -> dict:
    """The record of an accepted envelope, decoded once by strict_loads and
    checked against its kind's team form. The object returned is the one
    the checks read; store_team_record binds its serialization (stored_text).
    Raises TeamRefused(422, "team.record", <place>), or for a combat record of
    the second wire amendment TeamRefused(404, "team.wire", "s.caps")."""
    try:
        _tse.record_storable(env["record_text"])
    except _tse.EvidenceRefused:
        raise TeamRefused(422, "team.record", "record_json")
    rec = strict_loads(env["record_text"], "record")
    _CHECK[env["kind"]](rec, len(env["others"]), env["mode"])
    return rec


# -- storage -----------------------------------------------------------------

async def team_setting(db) -> str:
    """The accept switch (contract 2.7): on unless set to anything but 1."""
    row = (await db.execute(_te_text("SELECT value FROM runtime_settings WHERE key = :k"),
                            {"k": SWITCH})).first()
    return "1" if row is None else str(row[0])


SEAT_LOCK_SQL = "SELECT pg_advisory_xact_lock(hashtext(:k))"


def seat_lock_key(seat_id) -> str:
    return "team_evidence:" + str(seat_id)


async def store_team_record(db, env: dict, rec, seat_id, other_ids: list) -> dict:
    """Insert the first record for (kind, evidence key, seat), or answer the
    repeat. `rec` is parse_team_record's object: its serialization (stored_text)
    is what `payload` stores, while `digest` and `canon_digest` are over the
    bytes as sent. `other_ids[j]` is slot j+1's player id, or None when its
    Steam id names no player. The seat's transaction advisory lock is taken
    first, so the hourly count and the insert of one seat's records run one
    transaction at a time. Returns the answer body; raises
    TeamRefused(409/429)."""
    await db.execute(_te_text(SEAT_LOCK_SQL), {"k": seat_lock_key(seat_id)})
    digest = _team_sha(env["record_bytes"])
    cdig = canon_digest(env)
    prior = (await db.execute(_te_text(
        "SELECT id, digest, canon_digest FROM team_evidence "
        "WHERE kind = :kind AND evidence_key = :key AND seat_player_id = :s "
        "FOR NO KEY UPDATE"),
        {"kind": env["kind"], "key": env["key"], "s": seat_id})).mappings().first()
    if prior is not None:
        if prior["canon_digest"] == cdig:
            await db.commit()
            return {"status": "already_recorded"}
        conflict = "payload" if prior["digest"] != digest else "others"
        await db.execute(_te_text(
            "UPDATE team_evidence SET conflict_at = COALESCE(conflict_at, now()), "
            "  conflict_kind = COALESCE(conflict_kind, :ck) WHERE id = :i"),
            {"ck": conflict, "i": prior["id"]})
        await db.commit()
        raise TeamRefused(409, "team.conflict", conflict)
    recent = (await db.execute(_te_text(
        "SELECT count(*) FROM team_evidence WHERE seat_player_id = :s AND kind = :kind "
        "AND received_at > now() - make_interval(hours => 1)"),
        {"s": seat_id, "kind": env["kind"]})).scalar_one()
    if recent >= HOURLY_CAP:
        await db.commit()
        raise TeamRefused(429, "team.rate")
    new_id = (await db.execute(_te_text(
        "INSERT INTO team_evidence (kind, mode, evidence_key, seat_player_id, n_others, "
        "  payload, digest, canon_digest, n_bytes) "
        "VALUES (:kind, :mode, :key, :s, :n, CAST(:p AS jsonb), :dg, :cd, :nb) RETURNING id"),
        {"kind": env["kind"], "mode": env["mode"], "key": env["key"], "s": seat_id,
         "n": len(env["others"]), "p": stored_text(rec), "dg": digest, "cd": cdig,
         "nb": len(env["record_bytes"])})).scalar_one()
    for slot, other_id in enumerate(other_ids, start=1):
        await db.execute(_te_text(
            "INSERT INTO team_evidence_others (evidence_id, slot, other_player_id) "
            "VALUES (:e, :slot, :o)"),
            {"e": new_id, "slot": slot, "o": other_id})
    await db.commit()
    unknown = sum(1 for o in other_ids if o is None)
    if unknown:
        COUNTS["others_unknown"] += unknown
    return {"status": "stored"}

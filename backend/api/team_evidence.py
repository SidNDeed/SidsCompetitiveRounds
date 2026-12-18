"""Team-game evidence, server half (slice A1 of the cheat-cover lane; migration 440).

What this module holds:

  * the team envelope check (contract team-evidence-v1, section 2.3), the team
    signing canonical and its digest (section 2.4),
  * the team form of each record kind it accepts (section 4): a self part `s`,
    one part per other fighter `o[j]` (slot j+1, named by the envelope's
    `others[j]`), and `x.late`; card keeps its one top-level shape with the
    role index widened to the slot index,
  * storage: one row per (kind, evidence key, seat) in `team_evidence`, one row
    per slot in `team_evidence_others`, the retry rule (the stored
    `canon_digest` decides), the conflict stamp and the hourly cap.

What it never does: it reads and writes only `team_evidence`,
`team_evidence_others`, `players` (read) and `runtime_settings` (read). It does
not touch a match, a series, a rating, gold or a flag. A record is a statement
by the seat that sent it; nothing here judges one.

It also holds `fill_key`, the statement that writes a report body's key onto
its game row (the call sites and the column are the wave-0 slice's).

Not here yet (later parts of the slice): the attach of records to their game
row, the retention passes and the readers. The combat kind's team form is
checked here on this tree's combat wire, but its death rows take four more
values from a wire amendment that is not in this tree yet, so the kind is not
open: its route answers 404 `team.kind` (see ACCEPTED_KINDS).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import sys

from sqlalchemy import text

import card_measures as cm
import combat_measures as cbm
import identity_clock_evidence as ice
import seat_evidence as se

CONTRACT = "team-evidence-v1"
SCHEMA = 1
BUILD = 1
SIGN_PREFIX = "team-evidence:v1:"
KINDS = ("seat", "card", "combat", "identity_clock", "movement")
# THE ONE LINE THAT OPENS THE COMBAT KIND: add "combat" here once the second
# combat wire amendment (the four death-row values) is in this tree and the
# combat team form below carries them. Until then a combat envelope is
# answered 404 `team.kind`.
ACCEPTED_KINDS = ("seat", "card", "identity_clock", "movement")
MODES = ("2v2", "1v2", "ffa")
OTHERS_MAX = 9
LATE_MAX = 9
HOURLY_CAP = 40
SWITCH = "team_evidence_accept"
OFF_WORD = "team_evidence_off"     # the 503 answer's word while the switch is off
# Bytes per record: the self part's cap plus k times the other part's cap
# (contract 4.6). Card has no s/o split; its cap is the same sum over the
# whole record.
CAPS = {"seat": (4096, 12288), "card": (4096, 8192), "combat": (16384, 16384),
        "identity_clock": (16384, 8192), "movement": (1536, 1536)}
# The census word of each kind (evidence_refusal_daily.kind, contract 2.6).
CENSUS_KIND = {"seat": "teamseat", "card": "teamcard", "combat": "teamcombat",
               "identity_clock": "teamident", "movement": "teammove"}
ROUTE_PATH = {"seat": "/api/v1/matches/team-evidence/seat",
              "card": "/api/v1/matches/team-evidence/card",
              "combat": "/api/v1/matches/team-evidence/combat",
              "identity_clock": "/api/v1/matches/team-evidence/identity-clock",
              "movement": "/api/v1/matches/team-evidence/movement"}
ENVELOPE_KEYS = ("contract", "kind", "seat_steam_id", "others", "mode", "evidence_key",
                 "record", "sig")
TEAM_KEYS = ("schema", "s", "o", "x")

_STEAM = re.compile(r"\d{15,20}")
_EVIDENCE_KEY = re.compile(r"[!#-\[\]-~]{1,53}_[0-9]{6}")
_HEX64 = re.compile(r"[0-9a-f]{64}")

# Counts kept by this process, for the lane's own log line (never /health).
COUNTS = {"others_unknown": 0}


class TeamRefused(se.EvidenceRefused):
    """A refusal of a team route: `field` is one of contract 2.6's words (the
    census counts it); `at` names the place inside the record, for the
    client's log only."""

    def __init__(self, status: int, field: str, at: str = ""):
        super().__init__(status, field)
        self.at = at


def answer_body(r: se.EvidenceRefused) -> dict:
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
    me = sys.modules[__name__]
    return {CENSUS_KIND[k]: (me, ROUTE_PATH[k], (se, cm, cbm, ice)) for k in KINDS}


def health() -> dict:
    """What says the lane works, and nothing that moves with a player's
    records (contract 2.7)."""
    return {"team_evidence": {"build": BUILD}}


# -- the envelope (contract 2.3) ---------------------------------------------

def parse_envelope(payload, route_kind: str) -> dict:
    """The envelope after its own checks. Raises TeamRefused(400/413/422).
    The signature is checked after this (verify_sig); the record after the
    signature (parse_record)."""
    if not isinstance(payload, dict):
        raise TeamRefused(400, "team.contract", "body")
    if set(payload.keys()) != set(ENVELOPE_KEYS):
        raise TeamRefused(400, "team.contract", "envelope_keys")
    if payload["contract"] != CONTRACT:
        raise TeamRefused(400, "team.contract")
    kind = payload["kind"]
    if not isinstance(kind, str) or kind != route_kind or kind not in KINDS:
        raise TeamRefused(400, "team.kind")
    if kind not in ACCEPTED_KINDS:
        # A kind whose form is not open yet: 404, which today's client queue
        # keeps for its next launch until the record's expiry.
        raise TeamRefused(404, "team.kind", "not_open")
    seat = payload["seat_steam_id"]
    if not isinstance(seat, str) or not _STEAM.fullmatch(seat):
        raise TeamRefused(400, "team.steam_ids")
    others = payload["others"]
    if (not isinstance(others, list) or not 1 <= len(others) <= OTHERS_MAX
            or not all(isinstance(o, str) and _STEAM.fullmatch(o) for o in others)):
        raise TeamRefused(400, "team.others")
    mode = payload["mode"]
    if not isinstance(mode, str) or mode not in MODES:
        raise TeamRefused(400, "team.mode")
    key = payload["evidence_key"]
    if not isinstance(key, str) or not _EVIDENCE_KEY.fullmatch(key):
        raise TeamRefused(400, "team.evidence_key")
    sig = payload["sig"]
    if not isinstance(sig, str) or not _HEX64.fullmatch(sig):
        raise TeamRefused(400, "team.sig")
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
    self_cap, other_cap = CAPS[kind]
    return self_cap + k * other_cap


def check_others(env: dict) -> None:
    """DESIGN A1.1 step 6: `others` distinct, in ascending numeric order, and
    none equal to the seat. Raises TeamRefused(422, "team.others")."""
    others = env["others"]
    if env["seat"] in others:
        raise TeamRefused(422, "team.others", "seat_in_others")
    nums = [int(o) for o in others]
    if any(b <= a for a, b in zip(nums, nums[1:])):
        raise TeamRefused(422, "team.others", "order")


# -- the canonical (contract 2.4) --------------------------------------------

def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def canonical(env: dict) -> str:
    return (SIGN_PREFIX + env["kind"] + ":" + env["seat"] + ":" + ",".join(env["others"]) + ":"
            + _sha(env["key"].encode("ascii")) + ":" + env["mode"] + ":"
            + _sha(env["record_bytes"]))


def canon_digest(env: dict) -> str:
    return _sha(canonical(env).encode("ascii"))


def sign(key: str, env: dict) -> str:
    return hmac.new(key.encode(), canonical(env).encode("ascii"), hashlib.sha256).hexdigest()


def verify_sig(key: str, env: dict) -> bool:
    if not key:
        return False
    return hmac.compare_digest(env["sig"], sign(key, env))


# -- the record's team form (contract 4) -------------------------------------

_I, _A, _L, _O = se._I, se._A, se._L, se._O
CNT = _I(0, se.BIG)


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
TEAM_ROUNDS = _A(_I(0, 10), _I(0, 10))
SEAT_SPEC_S, SEAT_SPEC_O = _split(se.RECORD_SPEC, SEAT_SELF, SEAT_OTHER, {"rounds": TEAM_ROUNDS})

IC_SELF = ("schema", "consts", "t0", "t0_src", "cost", "proc", "chk", "plug", "asm_n", "asm",
           "gdig", "aload", "ldir", "hp_all", "hp", "send_cfg", "pt_s", "unpair")
IC_OTHER = ("rpc_o", "gclk", "tdg", "cad_b", "pt_o")
IC_SPEC_S, IC_SPEC_O = _split(ice.RECORD_SPEC, IC_SELF, IC_OTHER)

# Movement (contract 4.5), one part form for self and every other.
MOVE_BUCKETS = 32
MOVE_PEAKS = 8
MOVE_ROUNDS = 91
MOVE_PART = (
    ("h", _A(*([CNT] * MOVE_BUCKETS))),
    ("pk", _L(CNT, MOVE_PEAKS)),
    ("pv", _L(CNT, MOVE_PEAKS)),
    ("ms", _L(_I(0, 99999), MOVE_ROUNDS)),
    ("n", CNT),
    ("g", CNT),
    ("omit", _O((("ms", CNT),))),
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
            or not se._is_int(x["late"]) or not 0 <= x["late"] <= LATE_MAX):
        raise TeamRefused(422, "team.record", "x")


def _check_split_form(rec, k: int, spec_s, spec_o, optional_s=()) -> None:
    if not isinstance(rec, dict) or list(rec.keys()) != list(TEAM_KEYS):
        raise TeamRefused(422, "team.record", "keys")
    if not se._is_int(rec["schema"]) or rec["schema"] != SCHEMA:
        raise TeamRefused(422, "team.record", "schema")
    _check_part(rec["s"], spec_s, optional_s, "s")
    if not isinstance(rec["o"], list) or len(rec["o"]) != k:
        raise TeamRefused(422, "team.record", "o")
    for j, part in enumerate(rec["o"]):
        _check_part(part, spec_o, (), "o[%d]" % j)
    _check_x(rec["x"])


def _relabel(at: str, fn, *args) -> None:
    """Run a 1v1 invariant check; its refusal becomes team.record at `at`."""
    try:
        fn(*args)
    except se.EvidenceRefused as r:
        raise TeamRefused(422, "team.record", at + "." + r.field)


def _check_seat(rec, k: int, mode: str) -> None:
    _check_split_form(rec, k, SEAT_SPEC_S, SEAT_SPEC_O, se.OPTIONAL_KEYS)
    for name in ("dll", "game_dll"):
        sha, state = rec["s"][name]
        if (state == "ok") != bool(sha):
            raise TeamRefused(422, "team.record", "s." + name)
    for j, part in enumerate(rec["o"]):
        _relabel("o[%d]" % j, se.check_events, part)


def _check_identity_clock(rec, k: int, mode: str) -> None:
    _check_split_form(rec, k, IC_SPEC_S, IC_SPEC_O)
    # The 1v1 invariants over this seat's self part with each other part in
    # turn: the self rules read `s` (its `omit` too), the per-other rules
    # read that other's lists.
    for j, part in enumerate(rec["o"]):
        view = dict(rec["s"])
        view.update({key: part[key] for key in IC_OTHER})
        _relabel("o[%d]" % j, ice.ice_check_invariants, view)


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
# The death rows' four values of the second wire amendment are not in this
# tree, which is why the combat kind is not in ACCEPTED_KINDS.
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


def _combat_order(part: str) -> list:
    """The part's keys in the 1v1 order, a split row in its 1v1 place."""
    keys = []
    for key in cbm.KEYS:
        if key in COMBAT_SPLIT:
            keys.append(COMBAT_SPLIT[key][0 if part == "s" else 1][0])
        elif key == "omit" or key in (COMBAT_SELF if part == "s" else COMBAT_OTHER):
            keys.append(key)
    return keys


def _combat_fields(key: str, amend: bool, k: int):
    fields = []
    for f in cbm.fields_of(key, amend):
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
                fields = [cbm.SPEC[one][1][i] for i in positions]
                return cbm._row_ok(v, fields)
    if key in ("bsel", "bd_s", "bd_o"):
        spec = cbm.SPEC[key]
        fields = _combat_fields(key, amend, k)
        if not (isinstance(v, list) and len(v) <= spec[1]
                and all(cbm._row_ok(x, fields) for x in v)):
            return False
        return not (amend and key in cbm.DEATH_LISTS) or all(cbm._forces_ok(x, key) for x in v)
    if key in cbm.A1_KEYS:
        return cbm.check_amended_field(key, v)
    return cbm.check_field(key, v, amend)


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


def _check_combat(rec, k: int, mode: str) -> None:
    if not isinstance(rec, dict) or list(rec.keys()) != list(TEAM_KEYS):
        raise TeamRefused(422, "team.record", "keys")
    if not se._is_int(rec["schema"]) or rec["schema"] != SCHEMA:
        raise TeamRefused(422, "team.record", "schema")
    amend = isinstance(rec["s"], dict) and cbm.amended(rec["s"])
    keys_s = _combat_order("s") + (list(COMBAT_A1_SELF) if amend else [])
    keys_o = _combat_order("o") + (list(COMBAT_A1_OTHER) if amend else [])
    _check_combat_part(rec["s"], keys_s, amend, k, "s")
    if not isinstance(rec["o"], list) or len(rec["o"]) != k:
        raise TeamRefused(422, "team.record", "o")
    for j, part in enumerate(rec["o"]):
        _check_combat_part(part, keys_o, amend, k, "o[%d]" % j)
    _check_x(rec["x"])
    caps = rec["s"]["caps"]
    for section, needs in (cbm.A1_REQUIRES if amend else ()):
        if caps & cbm.W["caps"][section] and not caps & cbm.W["caps"][needs]:
            raise TeamRefused(422, "team.record", "s.caps")


# Card (contract 4.2): the 1v1 card record, schema 1 or 2, with every role
# index widened to the slot index 0..k (-1 unknown), then `x` last.
CW = cm.CARD_WIRE
CARD_SCHEMAS = (1, 2)
CARD_PO_CAP = 10
CARD_RG = (0, 2, 3)
CARD_KEYS = tuple(CW["keys"]) + ("x",)


def _rng(v, lo, hi) -> bool:
    return se._is_int(v) and lo <= v <= hi


def _card_checks(k: int, schema: int) -> dict:
    big, om, ixm = CW["big"], CW["ord_max"], CW["ix_max"]
    width = CW["widths"]
    caps = CW["caps"]
    plo, phi = CW["picks"]
    rmax = CW["rounds_max"]
    i32_hi = CW["int32"][1]

    def slot(v):
        return _rng(v, -1, k)

    def po(v):
        return isinstance(v, list) and len(v) <= CARD_PO_CAP and all(slot(x) for x in v)

    def held0(v):
        return (isinstance(v, list) and len(v) == k + 1
                and all(x is None or cm._ix_list(x, caps["held"]) for x in v))

    def ph(v):
        w_ph = width["ph"] + (1 if schema == 2 else 0)
        if not isinstance(v, list) or len(v) > caps["ph"]:
            return False
        for e in v:
            if not isinstance(e, list) or len(e) != w_ph:
                return False
            o, w, picks, rs_, ro, nd, done = e[:7]
            if not (_rng(o, 0, om) and slot(w) and _rng(picks, plo, phi) and _rng(rs_, 0, rmax)
                    and _rng(ro, 0, rmax) and _rng(nd, 0, om) and _rng(done, 0, 1)):
                return False
            if schema == 2 and not _rng(e[7], 0, 1):
                return False
        return True

    def hd_row(e):
        w_hd = width["hd"] + (1 if schema == 2 else 0)
        if not isinstance(e, list) or len(e) != w_hd:
            return False
        o, kk, w, wp, an, n, sl, sp_n, sp, pk, pi, ds, src, sq, vid, gl, gen, hn = e[:18]
        ok = (_rng(o, 0, om) and _rng(kk, 0, om) and slot(w) and slot(wp)
              and _rng(an, -1, big) and _rng(n, 0, big) and cm._ix_list(sl, caps["sl"])
              and _rng(sp_n, 0, big) and cm._ix_list(sp, caps["sp"])
              and _rng(pk, CW["pk_none"], om) and _rng(pi, -1, om) and _rng(ds, -1, 1)
              and _rng(src, -1, CW["src_max"]) and _rng(sq, -1, i32_hi)
              and _rng(vid, -1, i32_hi) and _rng(gl, -1, 1)
              and _rng(gen, CW["gen"]["unknown"], CW["gen"]["later"]) and _rng(hn, -1, big))
        if ok and schema == 2:
            ok = se._is_int(e[18]) and e[18] in CARD_RG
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
            if not (slot(w) and _rng(ix, -1, ixm) and _rng(kind, 0, 1) and _rng(vid, -1, i32_hi)):
                return False
        return True

    def tot(v):
        return (isinstance(v, list) and len(v) == k + 1
                and all(cm._ints(x, width["tot"], 0, big) for x in v))

    def omit(v):
        if not isinstance(v, dict) or list(v.keys()) != list(CW["omit_keys"]):
            return False
        for name, x in v.items():
            if name == CW["omit_pair"]:
                if not cm._ints(x, k + 1, 0, big):
                    return False
            elif not _rng(x, 0, big):
                return False
        return True

    checks = dict(cm._FIELD)
    checks.update({"schema": lambda v: se._is_int(v) and v == schema, "po": po, "held0": held0,
                   "ph": ph, "hd": hd, "ap": ap, "tot": tot, "omit": omit})
    return checks


def _check_card(rec, k: int, mode: str) -> None:
    if not isinstance(rec, dict):
        raise TeamRefused(422, "team.record", "record")
    schema = rec.get("schema")
    if not se._is_int(schema) or schema not in CARD_SCHEMAS:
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
    if not cm._refs(rec) <= {c[0] for c in rec["cards"]}:
        raise TeamRefused(422, "team.record", "cards_named")
    if rec["inc"] & CW["inc"]["first"] and (rec["po"] or any(x is not None for x in rec["held0"])):
        raise TeamRefused(422, "team.record", "inc_first")
    # DESIGN 0.2: in FFA a seat never sees another fighter's candidate hand,
    # so its hands are its own (slot 0) only.
    if mode == "ffa" and any(e[2] != 0 for e in rec["hd"]):
        raise TeamRefused(422, "team.record", "hd.w")


_CHECK = {"seat": _check_seat, "card": _check_card, "combat": _check_combat,
          "identity_clock": _check_identity_clock, "movement": _check_movement}


def _refuse_number(_text):
    raise TeamRefused(422, "team.record", "record_number")


def parse_record(env: dict) -> dict:
    """The record of an accepted envelope, parsed and checked against its
    kind's team form. Raises TeamRefused(422, "team.record", <place>)."""
    try:
        se.record_storable(env["record_text"])
    except se.EvidenceRefused:
        raise TeamRefused(422, "team.record", "record_json")
    try:
        rec = json.loads(env["record_text"], parse_float=_refuse_number,
                         parse_constant=_refuse_number)
    except TeamRefused:
        raise
    except ValueError:
        raise TeamRefused(422, "team.record", "record_json")
    _CHECK[env["kind"]](rec, len(env["others"]), env["mode"])
    return rec


# -- the key's fill on the game row (PLAN 1.1 (b), DESIGN A1.4a) --------------

# The closed map from a report route's literal mode word to its game table.
# Nothing from a request body reaches a table name: a word outside the map
# writes nothing.
FILL_TABLES = {"team": "team_matches", "ovt": "ovt_matches", "ffa": "ffa_matches"}
FILL_OUTCOMES = ("filled", "same", "key_form", "key_differs", "key_taken", "fill_failed",
                 "mode_word")
FILL_ABSENT = "absent"   # the body sent no key: nothing to do, nothing counted
FILL_COUNTS = {w: 0 for w in FILL_OUTCOMES}
_FILL_SQL = {mode: text(
    "UPDATE %s SET evidence_key = :v WHERE id = :id AND evidence_key IS NULL "
    "RETURNING evidence_key" % table) for mode, table in FILL_TABLES.items()}
_HELD_SQL = {mode: text("SELECT evidence_key FROM %s WHERE id = :id" % table)
             for mode, table in FILL_TABLES.items()}


def key_form_ok(value) -> bool:
    """Contract 3.1: a text of 2.5's form, at most 60 bytes; anything else is
    no key."""
    return (isinstance(value, str) and len(value.encode("utf-8")) <= 60
            and _EVIDENCE_KEY.fullmatch(value) is not None)


def _fill_note(outcome: str) -> str:
    FILL_COUNTS[outcome] += 1
    return outcome


async def fill_key(db, mode_word: str, row_id, value) -> str:
    """Write the body's key onto its game row, only where the row holds none.
    Runs after the report's own commit, as its own statement: commit on
    success, rollback on any failure, and it never raises into the route
    (cancellation aside). A stored key is never replaced: an equal key is
    `same`, another key is counted `key_differs`, a key another row already
    holds (the partial unique index refuses it) is counted `key_taken`.
    Returns the outcome word; the report's answer and rows do not depend on
    it."""
    if mode_word not in FILL_TABLES:
        return _fill_note("mode_word")
    if value is None:
        return FILL_ABSENT
    if not key_form_ok(value):
        return _fill_note("key_form")
    try:
        got = (await db.execute(_FILL_SQL[mode_word], {"v": value, "id": row_id})).first()
        if got is not None:
            await db.commit()
            return _fill_note("filled")
        held = (await db.execute(_HELD_SQL[mode_word], {"id": row_id})).first()
        await db.commit()
        if held is not None and held[0] == value:
            return _fill_note("same")
        return _fill_note("key_differs")
    except Exception as ex:   # noqa: BLE001 -- the report stands whatever this meets
        try:
            await db.rollback()
        except Exception:      # noqa: BLE001
            pass
        if _unique_violation(ex):
            return _fill_note("key_taken")
        return _fill_note("fill_failed")


def _unique_violation(ex) -> bool:
    """SQLSTATE 23505 on the driver error under SQLAlchemy's wrapper. The one
    UPDATE above writes one column of one row, so the only unique rule it can
    meet is that column's partial unique index."""
    orig = getattr(ex, "orig", None)
    for obj in (orig, getattr(orig, "__cause__", None), ex):
        code = getattr(obj, "sqlstate", None) or getattr(obj, "pgcode", None)
        if code == "23505":
            return True
    return False


# -- storage -----------------------------------------------------------------

async def setting(db) -> str:
    """The accept switch (contract 2.7): on unless set to anything but 1."""
    row = (await db.execute(text("SELECT value FROM runtime_settings WHERE key = :k"),
                            {"k": SWITCH})).first()
    return "1" if row is None else str(row[0])


async def store_record(db, env: dict, seat_id, other_ids: list) -> dict:
    """Insert the first record for (kind, evidence key, seat), or answer the
    repeat. `other_ids[j]` is slot j+1's player id, or None when its Steam id
    names no player. Serialized per seat by a transaction advisory lock, so
    the hourly cap and the first-record rule hold under concurrent
    deliveries. Returns the answer body; raises TeamRefused(409/429)."""
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"),
                     {"k": "team_evidence:" + str(seat_id)})
    digest = _sha(env["record_bytes"])
    cdig = canon_digest(env)
    prior = (await db.execute(text(
        "SELECT id, digest, canon_digest FROM team_evidence "
        "WHERE kind = :kind AND evidence_key = :key AND seat_player_id = :s "
        "FOR NO KEY UPDATE"),
        {"kind": env["kind"], "key": env["key"], "s": seat_id})).mappings().first()
    if prior is not None:
        if prior["canon_digest"] == cdig:
            await db.commit()
            return {"status": "already_recorded"}
        conflict = "payload" if prior["digest"] != digest else "others"
        await db.execute(text(
            "UPDATE team_evidence SET conflict_at = COALESCE(conflict_at, now()), "
            "  conflict_kind = COALESCE(conflict_kind, :ck) WHERE id = :i"),
            {"ck": conflict, "i": prior["id"]})
        await db.commit()
        raise TeamRefused(409, "team.conflict", conflict)
    recent = (await db.execute(text(
        "SELECT count(*) FROM team_evidence WHERE seat_player_id = :s AND kind = :kind "
        "AND received_at > now() - make_interval(hours => 1)"),
        {"s": seat_id, "kind": env["kind"]})).scalar_one()
    if recent >= HOURLY_CAP:
        await db.commit()
        raise TeamRefused(429, "team.rate")
    new_id = (await db.execute(text(
        "INSERT INTO team_evidence (kind, mode, evidence_key, seat_player_id, n_others, "
        "  payload, digest, canon_digest, n_bytes) "
        "VALUES (:kind, :mode, :key, :s, :n, CAST(:p AS jsonb), :dg, :cd, :nb) RETURNING id"),
        {"kind": env["kind"], "mode": env["mode"], "key": env["key"], "s": seat_id,
         "n": len(env["others"]), "p": env["record_text"], "dg": digest, "cd": cdig,
         "nb": len(env["record_bytes"])})).scalar_one()
    for slot, other_id in enumerate(other_ids, start=1):
        await db.execute(text(
            "INSERT INTO team_evidence_others (evidence_id, slot, other_player_id) "
            "VALUES (:e, :slot, :o)"),
            {"e": new_id, "slot": slot, "o": other_id})
    await db.commit()
    unknown = sum(1 for o in other_ids if o is None)
    if unknown:
        COUNTS["others_unknown"] += unknown
    return {"status": "stored"}

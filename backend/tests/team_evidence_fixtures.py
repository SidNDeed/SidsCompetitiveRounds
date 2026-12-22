"""Team-evidence fixtures (slice A1, contract team-evidence-v1): team-form
records built from the 1v1 lanes' own well-formed fixtures, signed bodies,
and the shared vectors file (contract 4.9).

The team form of seat and identity_clock puts each 1v1 key in its place
(team_evidence's SEAT_SELF/SEAT_OTHER, IC_SELF/IC_OTHER): the self keys in
`s`, the other keys in every `o[j]`, `omit` in both. The team card is the 1v1
card record with its slot-indexed rows widened to k + 1, then `x`.

Steam ids here are 16-digit synthetic values (inside the contract's 15-20
digit bound); none is a Steam account id.

`python team_evidence_fixtures.py --write` rewrites data/team_evidence_vectors.json
from build_vectors(); the unit test holds the file equal to that output, and
one vector per kind is pinned by written values in the pure test."""

import base64
import copy
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import identity_clock_fixtures as icx  # noqa: E402
import seat_evidence_fixtures as sfx  # noqa: E402
import team_evidence as te  # noqa: E402

KEY = "test-hmac-key-team-evidence"
SEAT = "1000000000001100"
OTHERS9 = ["1000000000001101", "1000000000001102", "1000000000001103", "1000000000001104",
           "1000000000001105", "1000000000001106", "1000000000001107", "1000000000001108",
           "1000000000001109"]
EVIDENCE_KEY = "room_team_test_000417"
VECTORS_PATH = os.path.join(HERE, "data", "team_evidence_vectors.json")
CARD_FIXTURE = os.path.join(HERE, "fixtures", "card_evidence", "full_game.record.txt")
COMBAT_FIXTURE = os.path.join(HERE, "fixtures", "combat_evidence_a1", "seat1.rec.txt")
FIGHTERS = {"2v2": 4, "ffa": 6}


def dumps(obj) -> str:
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=True)


def others(k: int) -> list:
    return OTHERS9[:k]


def _split(rec: dict, self_keys, other_keys, k: int, late: int = 0) -> dict:
    s = {key: copy.deepcopy(v) for key, v in rec.items() if key in self_keys or key == "omit"}
    part = {key: copy.deepcopy(v) for key, v in rec.items() if key in other_keys or key == "omit"}
    return {"schema": te.SCHEMA, "s": s, "o": [copy.deepcopy(part) for _ in range(k)],
            "x": {"late": late}}


def seat_record(k: int, **over) -> dict:
    return _split(sfx.base_record(**over), te.SEAT_SELF, te.SEAT_OTHER, k)


# In 2v2 the fixtures' teammate is slot 1 (o[0]); the other two slots are
# the opposing team.
TEAMMATE_SLOT = 1


def seat_record_2v2() -> dict:
    """The seat record of a 2v2 game: contract 4.1 `rounds` in each o[j] is
    [this seat's team score, slot j+1's team score], so the teammate's slot
    carries this seat's own score twice."""
    rec = seat_record(3)
    own = rec["o"][0]["rounds"][0]
    rec["o"][TEAMMATE_SLOT - 1]["rounds"] = [own, own]
    return rec


def identity_clock_record(k: int) -> dict:
    return _split(icx.base_record(), te.IC_SELF, te.IC_OTHER, k)


def movement_part(seed: int = 0) -> dict:
    h = [0] * te.MOVE_BUCKETS
    h[4 + seed % 3] = 120
    h[10] = 40
    return {"h": h, "pk": [910, 880, 640], "pv": [1500, 1200], "ms": [1000, 1000, 1100],
            "n": 160, "g": 140, "omit": {"ms": 0}}


def movement_record(k: int) -> dict:
    return {"schema": te.SCHEMA, "s": movement_part(0),
            "o": [movement_part(j + 1) for j in range(k)], "x": {"late": 0}}


def card_record(k: int, schema: int = 1) -> dict:
    """The 1v1 full-game card fixture with its slot rows widened to k + 1."""
    with open(CARD_FIXTURE, encoding="utf-8") as f:
        rec = json.loads(f.read())
    rec["schema"] = schema
    rec["held0"] = rec["held0"] + [[] for _ in range(k - 1)]
    rec["tot"] = rec["tot"] + [[0] * 7 for _ in range(k - 1)]
    rec["omit"]["held0"] = rec["omit"]["held0"] + [0] * (k - 1)
    if schema == 2:
        rec["ph"] = [row + [0] for row in rec["ph"]]
        rec["hd"] = [row + [0 if i == 0 else 2] for i, row in enumerate(rec["hd"])]
    rec["x"] = {"late": 0}
    return rec


def card_record_ffa(k: int, schema: int = 1) -> dict:
    """FFA: every hand row is this seat's own (slot 0); others' picks stay."""
    rec = card_record(k, schema)
    rec["hd"] = [row for row in rec["hd"] if row[2] == 0]
    return rec


def combat_record(k: int) -> dict:
    """The amended 1v1 combat fixture (caps 63) in the team form: each key in
    its part, the two split rows by their positions, the amendment's keys
    after `omit` in the part that holds them."""
    with open(COMBAT_FIXTURE, encoding="utf-8") as f:
        rec = json.loads(f.read())

    def part(which):
        out = {}
        for key in te._combat_order(which):
            one = next((o for o, parts in te.COMBAT_SPLIT.items()
                        if key in (p[0] for p in parts)), None)
            if one is not None:
                positions = dict(te.COMBAT_SPLIT[one])[key]
                out[key] = [rec[one][i] for i in positions]
            else:
                out[key] = copy.deepcopy(rec[key])
        for key in (te.COMBAT_A1_SELF if which == "s" else te.COMBAT_A1_OTHER):
            out[key] = copy.deepcopy(rec[key])
        return out

    return {"schema": te.SCHEMA, "s": part("s"), "o": [part("o") for _ in range(k)],
            "x": {"late": 0}}


# Where a combat row names a slot: `target` in a bsel row, and the sender of
# the newest force (f1_snd) in an amended death row.
BSEL_TARGET, BD_F1_SND = 3, 23


def combat_record_last_slot(k: int) -> dict:
    """combat_record whose slot-naming fields name the last slot, k: a block's
    target is 1 + k, a death row's force sender is k (contract 4.3)."""
    rec = combat_record(k)
    rec["s"]["bsel"][0][BSEL_TARGET] = 1 + k
    rec["s"]["bd_s"][0][BD_F1_SND] = k
    rec["o"][k - 1]["bd_o"][0][BD_F1_SND] = k
    return rec


def record_for(kind: str, mode: str, k: int) -> dict:
    if kind == "seat":
        return seat_record_2v2() if mode == "2v2" and k == 3 else seat_record(k)
    if kind == "identity_clock":
        return identity_clock_record(k)
    if kind == "movement":
        return movement_record(k)
    if kind == "card":
        return card_record_ffa(k) if mode == "ffa" else card_record(k)
    if kind == "combat":
        return combat_record(k)
    raise KeyError(kind)


def env_of(kind, mode, record_text, *, seat=SEAT, others_=None, key=EVIDENCE_KEY) -> dict:
    others_ = list(others_ if others_ is not None else OTHERS9[:1])
    return {"kind": kind, "seat": seat, "others": others_, "mode": mode, "key": key,
            "record_text": record_text, "record_bytes": record_text.encode("ascii")}


def body(kind, mode, rec, *, seat=SEAT, others_=None, key=EVIDENCE_KEY, sign_key=KEY,
         text=None) -> dict:
    """A signed team envelope for `rec` (or the exact `text`)."""
    k = len(rec["o"]) if isinstance(rec, dict) and "o" in rec else (
        len(rec["held0"]) - 1 if isinstance(rec, dict) and "held0" in rec else 1)
    others_ = list(others_ if others_ is not None else OTHERS9[:k])
    record_text = text if text is not None else dumps(rec)
    env = env_of(kind, mode, record_text, seat=seat, others_=others_, key=key)
    # An id outside ASCII has no canonical to sign: such a body carries a
    # placeholder sig (the spelling rule refuses it before the signature).
    sig = te.team_sign(sign_key, env) if te.team_canonical(env).isascii() else "0" * 64
    return {"contract": te.TEAM_CONTRACT, "kind": kind, "seat_steam_id": seat, "others": others_,
            "mode": mode, "evidence_key": key, "record": record_text, "sig": sig}


def clone(x):
    return copy.deepcopy(x)


def largest_body(kind: str, *, seat=SEAT, others_=None, key=EVIDENCE_KEY) -> dict:
    """A signed FFA envelope of `kind` with nine others whose record text is
    the well-formed record padded with spaces to exactly
    te.record_cap(kind, 9) bytes."""
    rec = record_for(kind, "ffa", 9)
    text = dumps(rec)
    text += " " * (te.record_cap(kind, 9) - len(text))
    return body(kind, "ffa", rec, seat=seat, others_=others_ if others_ is not None else OTHERS9,
                key=key, text=text)


def body_bytes(b: dict, size: int = None) -> bytes:
    """The compact bytes of envelope `b`; with `size`, padded with spaces
    after the closing brace (outside the record) to exactly `size` bytes."""
    raw = dumps(b).encode("ascii")
    if size is not None:
        assert len(raw) <= size, (len(raw), size)
        raw += b" " * (size - len(raw))
    return raw


# -- the shared vectors file (contract 4.9) ---------------------------------------

def _vector(name, kind, mode, rec, k):
    text = dumps(rec)
    env = env_of(kind, mode, text, others_=OTHERS9[:k])
    return {"name": name, "kind": kind, "mode": mode, "fighters": k + 1,
            "inputs": {"seat": SEAT, "others": OTHERS9[:k], "evidence_key": EVIDENCE_KEY,
                       "record": rec},
            "bytes_b64": base64.b64encode(text.encode("ascii")).decode("ascii"),
            "sha256": hashlib.sha256(text.encode("ascii")).hexdigest(),
            "canonical": te.team_canonical(env)}


def build_vectors() -> dict:
    """Every kind in every team mode. The combat vectors are of this tree's
    combat wire (its first amendment, caps 63)."""
    out = []
    for kind in te.TEAM_KINDS:
        for mode, n in FIGHTERS.items():
            out.append(_vector("%s_%s" % (kind, mode), kind, mode, record_for(kind, mode, n - 1),
                               n - 1))
    # Ten fighters in FFA at every changed bound (contract 4.9).
    seat10 = seat_record(9)
    for part in seat10["o"]:
        part["rounds"] = [10, 9]
    out.append(_vector("seat_ffa10_rounds10", "seat", "ffa", seat10, 9))
    card10 = card_record_ffa(9, schema=2)
    card10["po"] = list(range(10))
    out.append(_vector("card_ffa10_po10_tot10", "card", "ffa", card10, 9))
    out.append(_vector("combat_ffa10_slot9", "combat", "ffa", combat_record_last_slot(9), 9))
    out.append(_vector("identity_clock_ffa10", "identity_clock", "ffa", identity_clock_record(9), 9))
    out.append(_vector("movement_ffa10", "movement", "ffa", movement_record(9), 9))
    # A card name outside ASCII, escaped by the one serialization rule (1.1).
    named = card_record(3)
    named["cards"][0][1] = "Kart\u00e9\u20ac"
    out.append(_vector("card_2v2_name_escaped", "card", "2v2", named, 3))
    # Every list's omission count non-zero in the part that holds the list
    # (contract 4.1: each part counts its own lists). The seat's five lists
    # are all other-part lists, so `s.omit` stays all 0.
    omitted = seat_record_2v2()
    for part in omitted["o"]:
        part["omit"] = {name: 1 for name in part["omit"]}
    out.append(_vector("seat_2v2_omit_all", "seat", "2v2", omitted, 3))
    mv = movement_record(3)
    for part in [mv["s"]] + mv["o"]:
        part["omit"] = {"ms": 2}
    out.append(_vector("movement_2v2_omit_ms", "movement", "2v2", mv, 3))
    late = movement_record(1)
    late["x"]["late"] = 9
    out.append(_vector("movement_ffa_late9", "movement", "ffa", late, 1))
    return {"contract": te.TEAM_CONTRACT, "vectors": out}


def vectors_text() -> str:
    """The file's text. Keys keep their insertion order (no sorting), so each
    `inputs.record` holds its keys in the record's own order and a builder
    that writes them in that order reaches `bytes_b64` byte for byte."""
    return json.dumps(build_vectors(), indent=1, ensure_ascii=True) + "\n"


if __name__ == "__main__":
    if sys.argv[1:] == ["--write"]:
        with open(VECTORS_PATH, "w", encoding="utf-8", newline="\n") as f:
            f.write(vectors_text())
        print("wrote", VECTORS_PATH)
    else:
        print("usage: team_evidence_fixtures.py --write")

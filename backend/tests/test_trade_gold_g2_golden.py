"""TRADE-GOLD-1 G2: the released client's answers do not change.

One fixed walk over the trade routes a released client calls (propose,
accept, decline, cancel and the read, summary and full) with no field of
the second generation. The answers were RECORDED on the base build (the
same walk, this file, run against the base tree) into
tests/data/trade_gold_g2_golden.json; this build must answer the same,
after the same normalisation (ids, digests and times become tokens by
order of first appearance, so equality also holds who is who).

TG_G2_RECORD=<path> writes the walk's answers to <path> instead of
comparing (the recording mode, used once at the base). Needs the
PostgreSQL of test_pc_trades (PC_TRADES_TEST_PG_DSN)."""
import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from test_pc_trades import (  # noqa: E402,F401  (env and pg_build are fixtures)
    _print, _world, accept, cancel, decline, env, pg_build, propose, read_trades, scenario)
import main  # noqa: E402  (the module test_pc_trades loaded)

GOLDEN = HERE / "data" / "trade_gold_g2_golden.json"

# The walk STATES its renderer instead of inheriting it from the folder. Every
# card face in a trade answer carries `face_rev`, and the face context takes
# the renderer's fingerprint from `main._pc_renderer_fp()` at every build: a
# key when backend/api/assets/fonts holds the font files, None when it does
# not (no fingerprint, no revision). The font files are not tracked, so the
# same tree answers face_rev null in one folder and a key in another. The
# recording was made without them, so the comparison holds the fingerprint at
# None, the recording's own state. That function is the only read of the fonts
# that reaches these answers: the labels come from pc_face.ENGLISH and the
# committed coverage manifest, and no trade route calls the renderer.
# The control holds it at a fixed value and proves the answers then differ
# from the recording in face_rev alone.
_FIXED_FP = "0123456789abcdef"
# pc_portrait.face_rev is h16(...): the first 16 hex digits of a SHA-256
_FACE_REV = re.compile(r"^[0-9a-f]{16}$")


def _hold_renderer(env, fp):
    env.monkeypatch.setattr(main, "_pc_renderer_fp", lambda: fp)

_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}")


def _normal(value, tokens):
    def tok(kind, v):
        key = (kind, v)
        if key not in tokens:
            tokens[key] = "<%s%d>" % (kind, sum(1 for k in tokens if k[0] == kind) + 1)
        return tokens[key]
    if isinstance(value, dict):
        return {k: _normal(v, tokens) for k, v in value.items()}
    if isinstance(value, list):
        return [_normal(v, tokens) for v in value]
    if isinstance(value, str):
        if _ISO.match(value):
            return "<time>"
        if _HEX64.match(value):
            return tok("hex", value)
        return _UUID.sub(lambda m: tok("id", m.group(0)), value)
    return value


async def _walk(ctx):
    (a, b, c), subject = await _world(ctx, n=3)
    out = []

    def keep(name, answer):
        out.append([name, answer[0], answer[1]])
        return answer
    p1, p2 = await _print(ctx, a, subject), await _print(ctx, b, subject)
    p3, p4 = await _print(ctx, a, subject), await _print(ctx, b, subject)
    p5, p6 = await _print(ctx, a, subject), await _print(ctx, c, subject)
    _s, t1 = keep("propose", await propose(ctx, "g1", a, b, [p1], [p2], nonce="g2nonce0001"))
    keep("read_summary_b", await read_trades(ctx, "g2", b, "summary"))
    keep("read_full_b", await read_trades(ctx, "g3", b, "full"))
    keep("accept", await accept(ctx, "g4", b, t1, nonce="g2nonce0002"))
    _s, t2 = keep("propose_2", await propose(ctx, "g5", a, b, [p3], [p4], nonce="g2nonce0003"))
    keep("decline", await decline(ctx, "g6", b, t2, nonce="g2nonce0004"))
    _s, t3 = keep("propose_3", await propose(ctx, "g7", a, c, [p5], [p6], nonce="g2nonce0005"))
    keep("cancel", await cancel(ctx, "g8", a, t3, nonce="g2nonce0006"))
    keep("read_full_a", await read_trades(ctx, "g9", a, "full"))
    keep("read_summary_a", await read_trades(ctx, "g10", a, "summary"))
    return out


# The walk above makes every digest a token, so it holds who is who but not
# the bytes. The first generation's canonical text and digest are pinned
# here as literals (fix 1, M9), computed once with main's player_cards
# (a07b60b5, git show of backend/api/player_cards.py): the text a released
# client signs, byte for byte. Invented steam ids and print ids.
_A, _B = "76500000000000101", "76500000000000102"
_P = ["00000000-0000-4000-8000-00000000000%d" % i for i in range(1, 7)]
_PCTL1 = [
    # (who gives, gives, to, gets, the text, its digest)
    (_A, [_P[0]], _B, [_P[1]],
     "pctl1|76500000000000101:00000000-0000-4000-8000-000000000001|76500000000000102:"
     "00000000-0000-4000-8000-000000000002",
     "7bb6c6eada45df60da3fd9da7d08ac1f1de797a1219dd4ba2659ddbd13bbeb38"),
    # the other party's view of the same trade: the same text
    (_B, [_P[1]], _A, [_P[0]],
     "pctl1|76500000000000101:00000000-0000-4000-8000-000000000001|76500000000000102:"
     "00000000-0000-4000-8000-000000000002",
     "7bb6c6eada45df60da3fd9da7d08ac1f1de797a1219dd4ba2659ddbd13bbeb38"),
    # three for one, given unsorted and one id in upper case
    (_A, [_P[4].upper(), _P[2], _P[0]], _B, [_P[1]],
     "pctl1|76500000000000101:00000000-0000-4000-8000-000000000001,00000000-0000-4000-8000-000000000003,"
     "00000000-0000-4000-8000-000000000005|76500000000000102:00000000-0000-4000-8000-000000000002",
     "9331dee7c7abe4732b3e1e23bd431f9714f3d2afd14ad7c1326caada5f20a471"),
    # two for three, from the higher steam id
    (_B, [_P[5], _P[3]], _A, [_P[0], _P[2], _P[4]],
     "pctl1|76500000000000101:00000000-0000-4000-8000-000000000001,00000000-0000-4000-8000-000000000003,"
     "00000000-0000-4000-8000-000000000005|76500000000000102:00000000-0000-4000-8000-000000000004,"
     "00000000-0000-4000-8000-000000000006",
     "d0a8806145de03a233a7eedc4791368cb7e14645e0a1cecb8e01487e62da7839"),
]
_PCTL1_CANON = ("pctrade:76500000000000101:g2nonce0001:propose:76500000000000102:"
                "7bb6c6eada45df60da3fd9da7d08ac1f1de797a1219dd4ba2659ddbd13bbeb38")


def test_g2_the_first_generations_text_and_digest_are_mains_byte_for_byte():
    import player_cards as _pc
    for steam, give, to, get, text, digest in _PCTL1:
        got = _pc.trade_items(steam, give, to, get)
        assert got == text, (steam, give, to, get, got)
        assert _pc.trade_digest(got) == digest, got
    assert _pc.canon_trade(_A, "g2nonce0001", "propose", _B, _PCTL1[0][5]) == _PCTL1_CANON


def _answers(env, fp):
    _hold_renderer(env, fp)
    answers = scenario(env, _walk)
    return _normal(json.loads(json.dumps(answers, default=str)), {})


def _diffs(got, want, path=""):
    """The paths at which two normalised answers differ (for the message)."""
    if isinstance(got, dict) and isinstance(want, dict):
        out = []
        for k in sorted(set(got) | set(want), key=str):
            if k not in got or k not in want:
                out.append("%s/%s: present on one side only" % (path, k))
            else:
                out += _diffs(got[k], want[k], "%s/%s" % (path, k))
        return out
    if isinstance(got, list) and isinstance(want, list):
        if len(got) != len(want):
            return ["%s: %d items, %d recorded" % (path, len(got), len(want))]
        return [d for i, (g, w) in enumerate(zip(got, want)) for d in _diffs(g, w, "%s/%d" % (path, i))]
    return [] if got == want else ["%s: %r, recorded %r" % (path, got, want)]


def _faces(value):
    """Every dict of the answers that carries `face_rev` (one per card face)."""
    if isinstance(value, dict):
        return ([value] if "face_rev" in value else []) + [f for v in value.values() for f in _faces(v)]
    if isinstance(value, list):
        return [f for v in value for f in _faces(v)]
    return []


def _assert_equal_to_recording(normal, golden):
    assert [row[0] for row in normal] == [row[0] for row in golden]
    for got, want in zip(normal, golden):
        assert got == want, (got[0], _diffs(got, want)[:12])


def test_g2_the_released_clients_answers_equal_the_base_recording(env):
    normal = _answers(env, None)
    record = os.environ.get("TG_G2_RECORD")
    if record:
        Path(record).write_text(json.dumps(normal, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        return
    _assert_equal_to_recording(normal, json.loads(GOLDEN.read_text(encoding="utf-8")))


def test_g2_with_a_renderer_the_answers_differ_from_the_recording_in_face_rev_alone(env):
    """The control of the hold above: with a fixed fingerprint every card face
    carries a face_rev of face_rev's form, as many faces as the recording
    holds, and with those set back to None the answers equal the recording.
    Red when the hold stops reaching the answers."""
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    normal = _answers(env, _FIXED_FP)
    faces = _faces(normal)
    assert len(faces) == len(_faces(golden)) > 0, (len(faces), len(_faces(golden)))
    bad = [f["face_rev"] for f in faces if not (isinstance(f["face_rev"], str) and _FACE_REV.match(f["face_rev"]))]
    assert not bad, bad
    for f in faces:
        f["face_rev"] = None
    _assert_equal_to_recording(normal, golden)

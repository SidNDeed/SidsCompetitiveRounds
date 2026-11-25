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

GOLDEN = HERE / "data" / "trade_gold_g2_golden.json"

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


def test_g2_the_released_clients_answers_equal_the_base_recording(env):
    answers = scenario(env, _walk)
    normal = _normal(json.loads(json.dumps(answers, default=str)), {})
    record = os.environ.get("TG_G2_RECORD")
    if record:
        Path(record).write_text(json.dumps(normal, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        return
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert [row[0] for row in normal] == [row[0] for row in golden]
    for got, want in zip(normal, golden):
        assert got == want, got[0]

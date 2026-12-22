"""1v1 movement evidence fixtures: a well-formed record (the team fixtures'
movement record with one other fighter) and signed bodies. Steam ids are
16-digit synthetic values; none is a Steam account id."""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import movement_evidence as mve  # noqa: E402
import team_evidence_fixtures as tfx  # noqa: E402

KEY = "test-hmac-key-movement-evidence"
SEAT, OTHER = "1000000000002200", "1000000000002201"
STABLE = "room_move_test_000417"

dumps = tfx.dumps


def record() -> dict:
    """{schema, s, o: [one part], x}, every part well-formed."""
    return tfx.movement_record(1)


def body(rec=None, *, text=None, seat=SEAT, other=OTHER, stable=STABLE, attach=None, sign_key=KEY) -> dict:
    """A signed envelope for `rec` (or the exact record `text`)."""
    record_text = text if text is not None else dumps(record() if rec is None else rec)
    attach = attach if attach is not None else stable + "_r1"
    env = {"seat": seat, "other": other, "stable": stable, "attach": attach,
           "record_bytes": record_text.encode("utf-8")}
    return {"contract": "movement-evidence-v1", "seat_steam_id": seat, "other_steam_id": other,
            "stable_game_key": stable, "attach_key": attach, "record": record_text,
            "sig": mve.mve_sign(sign_key, env)}


def padded(size: int) -> str:
    """The well-formed record's text with spaces after it, `size` bytes."""
    text = dumps(record())
    assert len(text) <= size, (len(text), size)
    return text + " " * (size - len(text))

"""What the released clients are answered is the same before and after set 5.

The comparison is that of test_read_gate_trunk_oracle, and its cases run here as
they stand: every request of v1.40.3, v1.41.0 and v1.41.1, each to the old api,
to this tree's api and to the old api again as the control. Only the side it
compares with is set here. That file takes the merge base with a branch named
main, which in a builder's clone can be an older main, or be missing. Here it is
the ground that set 5 was joined with (set5_ground).

WHAT THIS DOES NOT PROVE. Every POST carries an empty body, so what is held equal
for a report or an evidence record is its refusal, not the answer to a whole one.
The admin requests are those of a player who is no admin. All three databases
have this tree's tables: the old api on the tables before set 5 is the case of
test_set5_prefixes_main_api_pg.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import pytest  # noqa: E402

import set5_ground as ground  # noqa: E402
import test_read_gate_trunk_oracle as oracle  # noqa: E402
from test_read_gate_trunk_oracle import (  # noqa: E402, F401
    harvest,
    test_1403_replay_matches_trunk_oracle,
    test_1403_request_list_is_exhaustive,
    test_1411_replay_matches_trunk_oracle,
    test_1411_request_list_is_exhaustive,
    three_lanes,
)

BASE = "READ_GATE_ORACLE_BASE"


@pytest.fixture(scope="module", autouse=True)
def old_side():
    before, os.environ[BASE] = os.environ.get(BASE), ground.old_api()
    try:
        yield os.environ[BASE]
    finally:
        if before is None:
            del os.environ[BASE]
        else:
            os.environ[BASE] = before


def test_the_old_side_is_the_api_before_set_5(old_side):
    """The commit is set, the comparison takes it, and it is an api without set
    5's own files, which this tree has. Set 5's own frozen commit is the control:
    it holds them, so the look can tell the two apart."""
    print("\n[SET5-OLD] the old api is %s" % old_side)
    assert oracle._base_sha() == old_side and len(old_side) == 40
    for path in ("backend/api/report_play.py", "backend/sql/440_team_evidence.sql"):
        assert ground.has("HEAD", path) and ground.has(ground.SET5, path), path
        assert not ground.has(old_side, path), path
    assert ground.has(old_side, "backend/api/main.py")

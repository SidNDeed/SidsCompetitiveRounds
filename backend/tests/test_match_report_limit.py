"""The four routes that take a finished game share one request limit per
address, the sensitive one: a report of any mode writes a match, or a held copy
of the body. The 1v2 report stood under the general limit (150 in 10 s) alone.
"""
import pytest

import main
from test_pc_rate_bucket import Gate

REPORTS = ("/api/v1/matches", "/api/v1/team/matches", "/api/v1/ovt/matches", "/api/v1/ffa/matches")


@pytest.fixture
def gate(monkeypatch):
    return Gate(monkeypatch)


@pytest.mark.parametrize("path", REPORTS)
def test_a_match_report_has_the_sensitive_limit(gate, path):
    assert path in {getattr(r, "path", None) for r in main.app.routes}, "no such route"
    assert gate.bucket_of(path, "POST") == "s"
    gate.reset()
    limit, window = main._RL_SENSITIVE
    start = gate.now
    assert gate.statuses([(start + i * 0.01, path, "POST") for i in range(limit + 1)]) == [200] * limit + [429]
    assert gate.statuses([(start + window + 1.0, path, "POST")]) == [200]


def test_the_1v2_routes_a_sitting_repeats_keep_the_general_limit(gate):
    """Only the report moved: the queue poll and the continuation did not."""
    for path, method in (("/api/v1/ovt/queue/poll/1", "GET"), ("/api/v1/ovt/series/continuation", "POST")):
        assert gate.bucket_of(path, method) == "g", path

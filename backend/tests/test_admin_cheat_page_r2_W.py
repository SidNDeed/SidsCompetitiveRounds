"""ORDER-R2 lane W, the cases that need no database (admin_cheat_page.py): the
findings cursor's bounds (R2 44). Lane a's stand-in session
(test_admin_cheat_page_fix_a) answers the statements; a recorder keeps the
binds each statement was sent. Rules and players are made up."""
import pytest
from fastapi import HTTPException

import admin_cheat_page as cp
import cp_active  # noqa: E402
import test_admin_cheat_page_fix_a as fa

BIGINT_MAX = 9223372036854775807


class _RecDB(fa._DB):
    def __init__(self, world):
        super().__init__(world)
        self.sent = []

    async def execute(self, clause, params=None):
        self.sent.append((str(clause), dict(params or {})))
        return await super().execute(clause, params)


def _findings(monkeypatch, **q):
    cp_active.use(monkeypatch, lambda: ("loaded", fa._RS([fa._ix_rule("seat")]), None))
    db = _RecDB(fa._World())
    out = fa._run(cp.build_findings(db, fa._Req(**q)))
    sent = [p for sql, p in db.sent if sql == cp.FINDINGS_SQL]
    assert len(sent) == 1
    return out, sent[0]


def test_r2_44_no_before_sends_no_upper_bound_on_the_id(monkeypatch):
    out, p = _findings(monkeypatch)
    assert p["before"] is None and out["next_before"] is None


def test_r2_44_the_largest_bigint_is_an_accepted_before(monkeypatch):
    _out, p = _findings(monkeypatch, before=str(BIGINT_MAX))
    assert p["before"] == 9223372036854775807


def test_r2_44_a_before_past_the_bigint_range_is_refused_before_any_read(monkeypatch):
    cp_active.use(monkeypatch, lambda: ("loaded", fa._RS([fa._ix_rule("seat")]), None))
    db = _RecDB(fa._World())
    with pytest.raises(HTTPException) as e:
        fa._run(cp.build_findings(db, fa._Req(before="9223372036854775808")))
    assert (e.value.status_code, e.value.detail) == (400, "bad_argument (before)")
    assert not [sql for sql, _p in db.sent if sql == cp.FINDINGS_SQL]

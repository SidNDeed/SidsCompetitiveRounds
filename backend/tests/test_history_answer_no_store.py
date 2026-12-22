"""The paged 2v2 history answers by a request header (X-Reads-Not-Recorded), so no cache may keep an answer of it: each
one says `private, no-store`, in every mode of the read gate, filtered and empty pages included. The games route of the
player reports has its own test in test_player_reports_pg.py."""
import asyncio
import inspect
import textwrap

import pytest
from fastapi.testclient import TestClient
from starlette.responses import Response

import main
import read_gate_testkit as K
from test_not_recorded_readers import _HistoryDb, _Rows

PATH = "/api/v1/team/all-series-paged"
SET = '        response.headers["Cache-Control"] = read_gate.NO_STORE\n'


class _Db(_HistoryDb):
    """The history's fake with an account behind the filter: `known` or no row; `total` finished series."""

    def __init__(self, known=True, total=1):
        self.known, self.total = known, total

    async def execute(self, stmt, params=None):
        sql = str(stmt)
        if "SELECT id FROM players WHERE steam_id" in sql:
            return _Rows([("pid-t1a",)] if self.known else [])
        if "SELECT COUNT(*) FROM team_series" in sql:
            return _Rows(scalar=self.total)
        if "FROM team_series s" in sql and not self.total:
            return _Rows()
        return await super().execute(stmt, params)


# (the query, the fake, how many series the page holds)
PAGES = {"a page": ("", _Db(), 1), "an empty page": ("", _Db(total=0), 0),
         "one player's page": ("?participant_steam_id=sid-t1a", _Db(), 1),
         "one player's empty page": ("?participant_steam_id=sid-t1a", _Db(total=0), 0),
         "an account nobody knows": ("?participant_steam_id=sid-none", _Db(known=False), 0)}


def _directives(value):
    return sorted(x.strip() for x in (value or "").split(","))


@pytest.fixture(autouse=True)
def _no_colours(monkeypatch):
    async def none(db):
        return {}
    monkeypatch.setattr(main, "_rank_colors", none)


@pytest.mark.parametrize("mode", ("off", "log", "enforce"))
@pytest.mark.parametrize("page", PAGES)
def test_no_cache_keeps_a_page_of_the_2v2_history(monkeypatch, page, mode):
    query, db, series = PAGES[page]

    async def _db():
        yield db
    monkeypatch.setitem(main.app.dependency_overrides, main.get_db, _db)
    with K.gate_env(monkeypatch, mode=mode):
        r = TestClient(main.app, raise_server_exceptions=False).get(PATH + query, headers={"X-Internal-Key": K.INTERNAL_KEY})
    assert r.status_code == 200 and len(r.json()["series"]) == series, r.text
    assert _directives(r.headers.get("cache-control")) == ["no-store", "private"], (page, mode, dict(r.headers))


def _said(fn, db, **kw):
    """What the function writes on the response it is handed."""
    out = Response()
    asyncio.run(fn(page=0, page_size=3, participant_steam_id=kw.get("who"), db=db, request=None, response=out))
    return _directives(out.headers.get("cache-control"))


def test_mutant_the_header_set_after_the_empty_page_or_not_at_all_is_red():
    src = textwrap.dedent(inspect.getsource(main.team_all_series_paged))
    src = src[src.index("async def "):]
    guard = "    if response is not None:"
    assert src.count(SET) == 1 and src.count(guard) == 1

    def built(text):
        ns = dict(vars(main))
        exec(compile(text, "<mutant>", "exec"), ns)
        return ns["team_all_series_paged"]
    want = ["no-store", "private"]
    at = src.index(guard)
    set_line = src[at:src.index(SET) + len(SET)]
    total = "    total = total_q.scalar() or 0\n"
    late = src.replace(set_line, "").replace(total, total + set_line)
    assert late.count(set_line) == 1
    for who, db in ((None, _Db()), ("sid-none", _Db(known=False))):
        assert _said(built(src), db, who=who) == want
        assert _said(built(src.replace(set_line, "")), db, who=who) == [""]
    assert _said(built(late), _Db()) == want and _said(built(late), _Db(known=False), who="sid-none") == [""]


def test_a_call_from_code_needs_no_response():
    out = asyncio.run(main.team_all_series_paged(page=0, page_size=3, participant_steam_id=None, db=_Db(), request=None))
    assert len(out["series"]) == 1

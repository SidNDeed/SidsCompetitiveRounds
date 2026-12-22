"""The 2v2 leave report with one more word, `seats_left`, against the server as
it stands: the route takes it as if it were not there. No database is needed: the
first thing the handler asks the database for answers with a code of its own, so
that code means "the request passed the middleware, the query check and the
signature".

The file asks nothing of the client's sources, so it runs on any server tree,
one that knows the word included.
"""
import hashlib
import hmac

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import main

SECRET = "a-test-secret"
SID = "7d1f0c52-0000-4000-8000-000000000003"
ME, GONE = "76500000000000001", "76500000000000002"
ROUTE = "/api/v1/team/series/%s/report-dc" % SID
TAKEN = 418


class _Db:
    """Every statement ends the request with TAKEN."""

    async def execute(self, *a, **k):
        raise HTTPException(TAKEN, "the handler took the report")

    async def commit(self):
        return None

    async def rollback(self):
        return None


@pytest.fixture
def post(monkeypatch):
    async def fake_db():
        yield _Db()

    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", SECRET)
    monkeypatch.setitem(main.app.dependency_overrides, main.get_db, fake_db)
    client = TestClient(main.app, raise_server_exceptions=False)

    def _post(**more):
        q = {
            "reporter_steam_id": ME, "dc_player_steam_id": GONE,
            "t1_points_total": 3, "t2_points_total": 4, "photon_room_id": "team_0a1b2c",
            "hmac_sig": hmac.new(SECRET.encode(), ("%s:%s:%s:dc" % (ME, SID, GONE)).encode(),
                                 hashlib.sha256).hexdigest(),
        }
        q.update(more)
        q = {k: v for k, v in q.items() if v is not None}
        return client.post(ROUTE, params=q, headers={"X-Mod-Version": "1.41.0"})

    return _post


def test_the_report_without_the_word_reaches_the_handler(post):
    r = post()
    assert r.status_code == TAKEN, r.text


@pytest.mark.parametrize("left", [1, 2, 3])
@pytest.mark.parametrize("fallback", [None, "true"])
def test_the_word_changes_nothing(post, left, fallback):
    plain, more = post(is_fallback=fallback), post(is_fallback=fallback, seats_left=left)
    assert (more.status_code, more.text) == (plain.status_code, plain.text)
    assert more.status_code == TAKEN, more.text


def test_the_signature_is_judged_as_before(post):
    # the word is outside the signed part: the old signature stands beside it, and
    # a wrong one is refused beside it
    assert post(seats_left=3).status_code == TAKEN
    r = post(seats_left=3, hmac_sig="0" * 64)
    assert r.status_code == 403, r.text


def test_control_a_known_word_with_a_wrong_value_is_refused(post):
    # the query check is on the way: it refuses what it knows
    assert post(t1_points_total=-1).status_code == 422
    assert post(reporter_steam_id=None).status_code == 422

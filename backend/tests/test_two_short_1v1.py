"""The 1v1 queue poll says whether THIS player is ready (`my_ready`), and the
value `seen_ago_s` of a leave report is read strictly.

The poll is the real handler over the issuance suite's session, which answers
every SELECT on ranked_queue with the columns the projection names. The poll
that forms the pair itself, and the leave report's courses, run against
PostgreSQL in test_two_short_1v1_pg.py.
"""

import ast
import asyncio
import inspect
from types import SimpleNamespace

import pytest

import main
import schemas
from soft_check_standin import SoftCheckStandIn
from test_queue_region_pings import (  # noqa: F401  (issuance is a fixture)
    FakeIssuanceSession, ME_STEAM, _pair, _poll, issuance)


def _session(me_ready, opp_ready):
    rows = _pair(None, None, None, None)
    rows[0]["ready"], rows[1]["ready"] = me_ready, opp_ready
    return FakeIssuanceSession(rows, ME_STEAM)


@pytest.mark.parametrize("me_ready, opp_ready, status", [
    (False, False, "matched"),
    (True, False, "matched"),
    (False, True, "matched"),
    (True, True, "ready_join"),
])
def test_the_poll_answers_with_both_players_own_ready(issuance, me_ready, opp_ready, status):  # noqa: F811
    resp = _poll(_session(me_ready, opp_ready))
    assert (resp.status, resp.my_ready, resp.opponent_ready) == (status, me_ready, opp_ready)


def test_a_status_without_a_match_says_nothing_about_ready(issuance):  # noqa: F811
    """Not False: a client reads False as "the server does not hold you as
    ready", and there is nothing to be ready for here."""
    gone = FakeIssuanceSession(_pair(None, None, None, None)[:1], ME_STEAM)
    resp = _poll(gone)
    assert resp.status == "searching"
    assert resp.my_ready is None
    assert resp.model_dump(mode="json")["my_ready"] is None
    assert _poll(FakeIssuanceSession([], ME_STEAM)).status == "not_in_queue"
    for status in ("searching", "not_in_queue", "expired"):
        assert schemas.QueuePollResponse(status=status).my_ready is None


@pytest.mark.parametrize("sent, told", [
    ("1.41.0", True), ("1.42.0", True), ("1.40.3", False), (None, False)])
def test_the_version_answer_says_that_the_age_of_a_leave_is_read(monkeypatch, sent, told):
    """Only to a client new enough to use it; and only a build whose leave
    route takes the value may say it."""
    async def _mode():
        return "off"
    monkeypatch.setattr(main.read_gate, "current_mode", _mode)

    async def _no_switch(*_names):
        return 0
    monkeypatch.setattr(main.read_gate, "advert_switch_bits", _no_switch)      # no database here
    request = SimpleNamespace(headers={} if sent is None else {"x-mod-version": sent})
    body = asyncio.run(main.get_mod_version(request))
    assert body.get("leave_seen_ago") is (True if told else None)
    assert ("leave_seen_ago" in body) is told
    assert "seen_ago_s" in inspect.signature(main.report_disconnect).parameters


@pytest.mark.parametrize("raw, seconds", [
    (None, None), ("0", 0), ("7", 7), ("2400", 2400), ("86400", 86400)])
def test_the_age_of_a_leave_is_a_whole_number_of_seconds(raw, seconds):
    assert main._dc_seen_ago(raw) == seconds


@pytest.mark.parametrize("raw", [
    "", " ", "-1", "+5", "1.5", "5s", "0x10", "86401", "99999", "100000", "5\n", "\u0663", "nan"])
def test_any_other_age_is_a_400(raw):
    with pytest.raises(main.HTTPException) as caught:
        main._dc_seen_ago(raw)
    assert (caught.value.status_code, caught.value.detail) == (400, "invalid seen_ago_s")


def test_a_refused_caller_costs_no_statement(monkeypatch):
    """The session check comes first, also for a report that states an age."""
    async def _refuse(*_a, **_k):
        raise main.HTTPException(status_code=401, detail="session_required")
    refuses = SoftCheckStandIn(behave=_refuse)
    monkeypatch.setattr(main, "_check_steam_session", refuses)

    class _NoStatement:
        async def execute(self, *_a, **_k):
            raise AssertionError("a statement ran before the session check")
    with pytest.raises(main.HTTPException) as caught:
        asyncio.run(main.report_disconnect(
            SimpleNamespace(headers={}), ME_STEAM, "76561198000000002", None,
            _NoStatement(), seen_ago_s="5"))
    assert caught.value.status_code == 401


def test_the_last_ask_stands_behind_the_pairs_lock():
    """Read from the parsed function, statement by statement: the moment is
    asked about twice, and the second time between the pair's lock and the
    commit, with nothing between them that would let the lock go."""
    body = ast.parse(inspect.getsource(main._report_disconnect_once)).body[0].body
    src = [ast.unparse(statement) for statement in body]

    def at(words):
        return [i for i, statement in enumerate(src) if words in statement]
    asks, lock, commit = at("_dc_series_open_at("), at("pg_try_advisory_xact_lock"), at("await db.commit()")
    assert len(asks) == 2 and len(lock) == 1 and len(commit) == 1, (asks, lock, commit)
    assert asks[0] < lock[0] < asks[1] < commit[0], (asks, lock, commit)
    for i in range(lock[0] + 1, commit[0]):
        if "rollback" in src[i]:          # only on the way out of the function
            assert isinstance(body[i], ast.If) and isinstance(body[i].body[-1], ast.Raise), src[i]

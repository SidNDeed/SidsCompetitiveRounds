"""GROUP-ENDS part 10, 2v2: a finished game has a winner with five rounds.

The settle took 2-1 as a finished ranked game. No released client sends one:
its 2v2 report needs a decided game, and a leave ends a 2v2 without a report.
Such a report is held for the staff first (match_report_quarantine, reason
unfinished_game) and then refused with 409; it is 503 when nothing holds it,
and the client repeats. A repeat of a game already on record is still answered
as recorded, whatever its score. Needs CF_TEST_PG_DSN.
"""

import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))

import group_ends_pg as ge  # noqa: E402
import main  # noqa: E402
import test_leave_free_1_pg as LF  # noqa: E402
import test_match_hold_pg as hold_test  # noqa: E402
import test_match_hold_reports_pg as reports_test  # noqa: E402

REASON = "Not recorded: a finished 2v2 game has a winner with five rounds. The report is kept for the staff."
SENTENCE = "The game was not finished: its winner has too few rounds, so it was not recorded."
FIVE = "max(report.t1_rounds_won, report.t2_rounds_won) == 5"


async def written(env, g):
    """What a recorded game would have moved."""
    ids = [p.id for p in g.ps]
    return (
        await env.conn.fetchval("SELECT count(*) FROM team_matches WHERE series_id = $1", g.sid),
        tuple(await env.conn.fetchrow(
            "SELECT status, t1_series_wins, t2_series_wins FROM team_series WHERE id = $1", g.sid)),
        await env.conn.fetchval(
            "SELECT COALESCE(SUM(total_xp), 0) FROM players WHERE id = ANY($1::uuid[])", ids),
        await env.conn.fetchval(
            "SELECT count(*) FROM gold_transactions WHERE player_id = ANY($1::uuid[])", ids))


NOTHING = (0, ("active", 0, 0), 0, 0)


async def held(env, sid):
    """The series' reports in the staff's list: (word, answer, state, reporter, rounds)."""
    return [tuple(r) for r in await env.conn.fetch(
        "SELECT reason, http_status, status, reporter_id, payload ->> 't1_rounds_won', payload ->> 't2_rounds_won'"
        "  FROM match_report_quarantine WHERE mode = 'team' AND group_id = $1 ORDER BY created_at, id", sid)]


def in_the_list(g, t1, t2):
    return [("unfinished_game", 409, "pending", g.ps[0].id, str(t1), str(t2))]


@pytest.mark.parametrize("t1,t2", [(2, 1), (1, 3), (4, 0), (4, 3)])
def test_pg_a_score_below_five_is_held_for_the_staff_and_refused(monkeypatch, t1, t2):
    async def body(env):
        g = await LF.team_series(env)
        for _ in range(2):      # the same body again is held once
            ans = await env.call(ge.send2v2(ge.report2v2(g, t1, t2)))
            assert (ans.status, ans.body) == (409, REASON), ans
            assert await held(env, g.sid) == in_the_list(g, t1, t2)
        assert await written(env, g) == NOTHING
        # The game goes on: its real report is taken afterwards.
        ans = await env.call(ge.send2v2(ge.report2v2(g, 5, 2)))
        assert ans.status == 200 and ans.body.series_score == "1-0", ans
    LF.lf_case(monkeypatch, body, "ge10a")


@pytest.mark.parametrize("t1,t2", [(5, 0), (5, 4), (3, 5)])
def test_pg_a_finished_score_is_taken(monkeypatch, t1, t2):
    async def body(env):
        g = await LF.team_series(env)
        ans = await env.call(ge.send2v2(ge.report2v2(g, t1, t2)))
        assert ans.status == 200, ans
        assert (await written(env, g))[0] == 1 and await held(env, g.sid) == []
    LF.lf_case(monkeypatch, body, "ge10b")


def nothing_holds_it(monkeypatch, word):
    async def not_kept(*_a, **_k):
        return word
    monkeypatch.setattr(main, "_quarantine_report", not_kept)


@pytest.mark.parametrize("word", ["failed", "quota", "deleted"])
def test_pg_a_report_that_nothing_holds_is_asked_for_again(monkeypatch, word):
    async def body(env):
        g = await LF.team_series(env)
        rep = ge.report2v2(g, 2, 1)
        with monkeypatch.context() as patch:
            nothing_holds_it(patch, word)
            ans = await env.call(ge.send2v2(rep))
        assert (ans.status, ans.body) == (503, "report_not_kept"), ans
        assert await held(env, g.sid) == [] and await written(env, g) == NOTHING
        ans = await env.call(ge.send2v2(rep))
        assert (ans.status, await held(env, g.sid)) == (409, in_the_list(g, 2, 1)), ans
    LF.lf_case(monkeypatch, body, "ge10h")


def test_pg_a_game_on_record_and_a_series_that_ended(monkeypatch):
    async def body(env):
        g = await LF.team_series(env)
        rep = ge.report2v2(g, 3, 1)
        await env.conn.execute(LF.TEAM_MATCH_SQL, g.sid, *[p.id for p in g.ps], rep.photon_room_id)
        ans = await env.call(ge.send2v2(rep))
        assert ans.status == 200 and "duplicate" in ans.body.message, ans
        assert await held(env, g.sid) == []
        # Under a series that ended it lies under its own word, which no Accept serves.
        ended = await LF.team_series(env, status="cancelled")
        ans = await env.call(ge.send2v2(ge.report2v2(ended, 3, 1)))
        assert (ans.status, ans.body) == (409, REASON), ans
        assert await held(env, ended.sid) == in_the_list(ended, 3, 1)
    LF.lf_case(monkeypatch, body, "ge10c")


def test_pg_a_report_of_other_players_is_not_held(monkeypatch):
    async def body(env):
        g, other = await LF.team_series(env), await LF.team_series(env)
        ans = await env.call(ge.send2v2(ge.report2v2(LF.Group("team", g.sid, g.room, other.ps), 2, 1)))
        assert (ans.status, ans.body) == (403, "Report players must be exactly the series roster"), ans
        assert await held(env, g.sid) == []
    LF.lf_case(monkeypatch, body, "ge10i")


def test_no_accept_serves_its_word_and_the_list_says_why():
    assert main.REPORT_UNFINISHED == "unfinished_game"
    lists = [n for n in dir(main) if n.endswith("_SERVABLE_REASONS")]
    assert lists and [n for n in lists if main.REPORT_UNFINISHED in getattr(main, n)] == []
    row, read = {"mode": "team", "reason": main.REPORT_UNFINISHED}, {"unread": False, "malformed": None}
    assert main._qdig_reason_sentence(row, read, {}) == SENTENCE
    assert main._qdig_admin_reason(row, read, {}) == SENTENCE + " [unfinished_game]"


@pytest.mark.parametrize("five,score,red", [
    ("True", (2, 1), 200),                                                          # no floor
    (FIVE.replace("== 5", ">= 4"), (4, 0), 200),                                    # 1v1's floor
    (FIVE.replace("== 5", "== 4"), (5, 2), 409)])                                   # a real game
def test_pg_mutants_are_red(monkeypatch, five, score, red):
    async def body(env):
        g = await LF.team_series(env)
        env.mp.setattr(main, "_team_finished", LF._mutant_fn(main, "_team_finished", FIVE, five))
        ans = await env.call(ge.send2v2(ge.report2v2(g, *score)))
        print("RED", five, score, ans.status)
        assert ans.status == red, ans
    LF.lf_case(monkeypatch, body, "ge10m")


def test_pg_mutant_a_409_for_a_report_that_nothing_holds(monkeypatch):
    async def body(env):
        g = await LF.team_series(env)
        env.mp.setattr(main, "_team_unfinished", LF._mutant_fn(
            main, "_team_unfinished", 'if kept not in ("recorded", "variant", "already"):', "if False:"))
        nothing_holds_it(env.mp, "failed")
        ans = await env.call(ge.send2v2(ge.report2v2(g, 2, 1)))
        assert (ans.status, await held(env, g.sid)) == (409, []), ans
    LF.lf_case(monkeypatch, body, "ge10n")


# -- a room where a player may come back: no window waits for a game that was not finished --

KEY = "finished-2v2-internal-key"


def run(monkeypatch, body, prefix):
    async def inside(env):
        reports_test._mount(env, monkeypatch)
        monkeypatch.setenv("API_SECRET_KEY", KEY)
        await body(env)
    hold_test.run_env(monkeypatch, inside, prefix=prefix)


def by_steam_order(s):
    return sorted(range(len(s.seats)), key=lambda i: (len(s.steam(i)), s.steam(i)))


async def file(s, i, g=None, *, rounds=(5, 1)):
    """Seat i's signed report of one game that pair 1 won: (status, the refusal's text or the state)."""
    body = reports_test.team_report(s, i, g)
    room = "%s_123456_r%d" % (s.room, sum(rounds))
    body.update(t1_rounds_won=rounds[0], t2_rounds_won=rounds[1], photon_room_id=room)
    body["hmac_signature"] = reports_test._sig("%s:%s:%s:%s:%d:%d:true:%s:%s:1:%s" % (
        *(s.steam(n) for n in range(4)), *rounds, s.steam(i), room, s.sid))
    r = await reports_test._call("POST", "/api/v1/team/matches", s.steam(i), body)
    said = r.json()
    return r.status_code, said.get("detail") or said.get("status") or said.get("message")


async def aside(env, s):
    return [tuple(r) for r in await env.conn.fetch(
        "SELECT reason, status, payload ->> 't1_rounds_won' FROM match_report_quarantine"
        " WHERE mode = 'team' AND group_id = $1 ORDER BY created_at, id", s.sid)]


@pytest.mark.parametrize("way", ["no window", "the lowest seat", "another seat"])
def test_pg_in_a_room_with_windows_it_is_held_at_once(monkeypatch, way):
    """Also from a seat whose report of a finished game would wait for the lowest seat's."""
    async def body(env):
        s = await hold_test.seed_series(env.conn, "team")
        low, second, *_ = by_steam_order(s)
        g = None if way == "no window" else (await hold_test.game_start(env, s, 0))["game_id"]
        if g is not None:
            await hold_test.beat(env, s, low)
        for _ in range(2):
            ans = await file(s, second if way == "another seat" else low, g, rounds=(2, 1))
            assert ans == (409, REASON), ans
        assert await aside(env, s) == [("unfinished_game", "pending", "2")]
        assert g is None or (await reports_test.window_state(env, s, g))[1] == {}
        assert await reports_test.recorded(env, "team", s) == [] and tuple(await env.conn.fetchrow(
            "SELECT status, t1_series_wins, t2_series_wins FROM team_series WHERE id = $1", s.sid)) == ("active", 0, 0)
        # No window's place is spent: the same game's true report is recorded.
        ans = await file(s, low, g)
        assert ans[0] == 200 and len(await reports_test.recorded(env, "team", s)) == 1, ans
    run(monkeypatch, body, prefix="ge10e")


def test_pg_the_staff_see_it_in_the_digest(monkeypatch):
    async def body(env):
        s = await hold_test.seed_series(env.conn, "team", queue=False)
        # The digest reads no accounts but those whose ids have 17 digits.
        seats = [(pid, "9999%013d" % (s.sid.int % 10 ** 12 * 10 + n)) for n, (pid, _) in enumerate(s.seats)]
        for pid, steam in seats:
            await env.conn.execute("UPDATE players SET steam_id = $2 WHERE id = $1", pid, steam)
        s = hold_test.Series("team", s.sid, s.room, seats)
        assert await file(s, 0, rounds=(2, 1)) == (409, REASON)
        httpx = reports_test.httpx
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://r") as cl:
            r = await cl.get("/api/v1/internal/quarantine/digest", headers={"X-Internal-Key": KEY})
        assert r.status_code == 200, r.text[:300]
        assert [(q["mode"], q["reason"]) for q in r.json()["rows"] if q["group"] == str(s.sid)] == [("team", SENTENCE)]
    run(monkeypatch, body, prefix="ge10d")


def test_pg_mutant_a_window_waits_for_it(monkeypatch):
    async def body(env):
        monkeypatch.setattr(main, "_report_window_receive", LF._mutant_fn(
            main, "_report_window_receive", 'if mode == "team" and not _team_finished(report):', "if False:"))
        s = await hold_test.seed_series(env.conn, "team")
        g = (await hold_test.game_start(env, s, 0))["game_id"]
        ans = await file(s, by_steam_order(s)[1], g, rounds=(2, 1))
        assert (ans, await aside(env, s)) == ((202, "journaled"), []), ans
    run(monkeypatch, body, prefix="ge10p")

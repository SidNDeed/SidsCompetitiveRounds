"""TOURNAMENT-SETTLE 4 and 5 on PostgreSQL (tour_frame_pg, CF_TEST_PG_DSN; the
data invented): what an admin reads after a tournament's series was voided, and a
bracket match whose series ended without moving the bracket. Every expected word
and number is written here.
"""
import asyncio
import inspect
import json
import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import tour_frame_pg as F
import main  # noqa: E402  (the frame put the api on the path)
import modlog  # noqa: E402
import tournament_noshow as noshow  # noqa: E402
import tournament_stuck as stuck  # noqa: E402
import tournaments  # noqa: E402
from inv_pg import case  # noqa: E402
from read_gate import ReadGateRoute  # noqa: E402
from test_ban_record_tournament_rows_pg import _remove  # noqa: E402

KEY = "stuck-test-key"
H, MIN = F.H, F.MIN
WORST = "The series is void and the match has not moved on. Nobody can play it now."


def _run(monkeypatch, body):
    monkeypatch.setenv("API_SECRET_KEY", KEY)
    case(monkeypatch, body, prefix="tstk")


async def _won(w, sid, who, ago=3 * MIN):
    """The series is decided for `who`, `ago` ago, and nothing else has happened."""
    await w.env.conn.execute("UPDATE ranked_series SET status = 'completed', winner_id = $2, p1_series_wins = 2,"
                             " p2_series_wins = 0, completed_at = $3 WHERE id = $1",
                             sid, getattr(w, who).id, F._now() - ago)


async def _advance(w, sid):
    got, _ = await F._call(w.env, lambda db: tournaments.advance_tournament_match(db, sid))
    assert got[0] == "ok", got


async def _records(w, action):
    rows = await w.env.conn.fetch("SELECT admin_steam_id, action, details, affected_steam_ids, reason, target_series_id"
                                  "  FROM admin_actions WHERE action = $1 ORDER BY created_at", action)
    return [dict(r, details=json.loads(r["details"])) for r in rows]


# -- 5: what a reversal did not undo -------------------------------------------------

async def _reverse(w, sid, monkeypatch):
    async def admits(*a, **kw):
        return None
    monkeypatch.setattr(main, "_require_admin", admits)
    got, _ = await asyncio.wait_for(F._call(w.env, lambda db: main.admin_reverse_series(
        main._AdminReverseSeriesReq(admin_steam_id="1", series_id=str(sid), reason="test"), db=db)), 20)
    assert got[0] == "ok" and got[1]["status"] == "reversed", got
    return got[1]


def test_a_reversal_before_the_step_names_the_worst_case_in_the_record(monkeypatch):
    """Read without a lock: another session holds the match's row meanwhile."""
    async def body(env):
        w = await F.world(env)
        await _won(w, w.sid, "p")
        side = await env.side()
        await side.execute("BEGIN")
        await side.execute("SELECT 1 FROM tournament_matches WHERE id = $1 FOR UPDATE", w.mid)
        said = await _reverse(w, w.sid, monkeypatch)
        await side.execute("ROLLBACK")
        assert said["bracket"] == {"match": "ready", "open": True, "label": "Winners R1", "match_id": str(w.mid),
                                   "next": [], "prizes": [], "words": "Winners R1: " + WORST}
        (rec,) = await _records(w, "reverse_series")
        assert rec["details"]["bracket"] == said["bracket"] and rec["target_series_id"] == w.sid
        assert (await F.row(w))["status"] == "ready"                     # nothing of the bracket was changed
    _run(monkeypatch, body)


def test_a_reversal_after_the_step_names_who_sits_where(monkeypatch):
    async def body(env):
        w = await F.world(env)
        await _won(w, w.sid, "p")
        await _advance(w, w.sid)
        b = (await _reverse(w, w.sid, monkeypatch))["bracket"]
        assert (b["match"], b["open"]) == ("completed", False)
        assert b["next"] == [{"who": "winner", "label": "Winners R2", "status": "ready", "seated": True}]
        assert b["words"] == ("The bracket was not changed: Winners R1 stays 'completed'."
                              " Its winner is seated in Winners R2 (ready).")
        assert (await F.row(w, w.nxt))["p1_signup_id"] == w.sp
    _run(monkeypatch, body)


def test_a_reversed_final_names_the_prizes_that_stay_paid(monkeypatch):
    async def body(env):
        w = await F.finals(env)
        await _won(w, w.sid, "p")
        await _advance(w, w.sid)
        assert await F.podium(w) == ("completed", "p", "q", "r")
        b = (await _reverse(w, w.sid, monkeypatch))["bracket"]
        assert b["prizes"] == [{"who": "winner", "place": 1, "gold": 1000}, {"who": "loser", "place": 2, "gold": 600}]
        assert b["words"].endswith("Paid and not taken back: 1000 gold for place 1, to its winner."
                                   " Paid and not taken back: 600 gold for place 2, to its loser.")
        assert len((await F.paid(w))[0]) == 3
    _run(monkeypatch, body)


def test_a_reversed_final_that_was_conceded_names_the_winner_of_the_match(monkeypatch):
    """Such a final is paid, and its series stays open without a winner."""
    async def body(env):
        w = await F.finals(env, past=-F.DAY)
        await F.conceded(w, "q")
        await F.tick(w)
        assert await F.podium(w) == ("completed", "p", "q", "r")
        assert await env.conn.fetchval("SELECT winner_id FROM ranked_series WHERE id = $1", w.sid) is None
        b = (await _reverse(w, w.sid, monkeypatch))["bracket"]
        assert b["match"] == "forfeit"
        assert b["prizes"] == [{"who": "winner", "place": 1, "gold": 1000}, {"who": "loser", "place": 2, "gold": 600}]
    _run(monkeypatch, body)


def test_a_match_that_feeds_two_places_names_both(monkeypatch):
    async def body(env):
        w = await F.finals(env)                       # the winners' final feeds the losers' final and the grand final
        sid = (await F.row(w, w.wb))["series_id"]
        b = (await _reverse(w, sid, monkeypatch))["bracket"]
        assert [(n["who"], n["label"], n["seated"]) for n in b["next"]] == [
            ("winner", "Grand Final", True), ("loser", "Losers R4", True)]
    _run(monkeypatch, body)


def test_an_ordinary_series_and_a_bracket_that_cannot_be_read(monkeypatch):
    async def body(env):
        w = await F.world(env)
        plain = await F.series(env, None, w.r, w.s, (2, 0), "completed", w.r.id)
        await env.conn.execute("UPDATE ranked_series SET is_tournament = FALSE WHERE id = $1", plain)
        said = await _reverse(w, plain, monkeypatch)
        # the facts of the reversal are there for every series; the bracket's words for a bracket match alone
        assert {"status", "series_id", "matches_reversed"} <= set(said) and "bracket" not in said
        assert "bracket" not in (await _records(w, "reverse_series"))[0]["details"]

        async def breaks(*a):
            raise RuntimeError("planted")
        monkeypatch.setattr(stuck, "_bracket_facts", breaks)
        await _won(w, w.sid, "p")
        said = await _reverse(w, w.sid, monkeypatch)
        assert said["bracket"] == {"match": "unread", "words": "The bracket could not be read: look at it by hand."}
        assert await env.conn.fetchval("SELECT invalidated_at FROM ranked_series WHERE id = $1", w.sid) is not None
    _run(monkeypatch, body)


def test_the_log_says_it_in_one_sentence():
    facts = {"match": "ready", "open": True, "label": "Losers R2", "next": [], "prizes": []}
    assert modlog.bracket_text(facts) == "Losers R2: " + WORST
    assert modlog.bracket_text(None) == modlog.bracket_text({}) == ""
    assert modlog.bracket_text({"match": "none"}) == "No match of a bracket holds this series."


# -- 4: a step that failed is seen ----------------------------------------------------

STAFF = main.MAIL_ADMIN_CHANNEL_ID


async def _posts(w):
    rows = await w.env.conn.fetch("SELECT channel_id, content FROM pending_channel_posts ORDER BY id")
    return [(r["channel_id"], r["content"]) for r in rows]


async def _look(w):
    return await F.tick(w, [stuck.report_stuck])


def _step_fails(mp):
    """The advance function raises after its first write, as a failing hook does."""
    async def breaks(*a, **kw):
        raise RuntimeError("planted")
    mp.setattr(tournaments, "_activate_ready_matches", breaks)


def test_the_server_moves_a_stuck_match_on_by_itself_and_posts_nothing(monkeypatch):
    async def body(env):
        w = await F.world(env, past=-H)
        with pytest.MonkeyPatch.context() as mp:
            _step_fails(mp)
            await _won(w, w.sid, "p", ago=3 * MIN)
            async with env.sm() as db:
                with pytest.raises(RuntimeError):
                    await tournaments.advance_tournament_match(db, w.sid)
                await db.rollback()
        assert (await F.row(w))["status"] == "ready"
        for _ in range(2):
            await _look(w)
            m = await F.row(w)
            assert (m["status"], m["winner_signup_id"], m["stuck_posted_at"]) == ("completed", w.sp, None)
        assert (await F.row(w, w.nxt))["p1_signup_id"] == w.sp
        assert [p for p in await _posts(w) if p[0] == STAFF] == []
        (rec,) = await _records(w, "tournament_advance")
        assert (rec["admin_steam_id"], rec["details"]["result"], rec["target_series_id"]) == ("system", "moved_on", w.sid)
    _run(monkeypatch, body)


def test_the_servers_own_step_pays_a_final_once(monkeypatch):
    async def body(env):
        w = await F.finals(env)
        await _won(w, w.sid, "p")
        for _ in range(2):
            await _look(w)
        assert await F.podium(w) == ("completed", "p", "q", "r") and len((await F.paid(w))[0]) == 3
    _run(monkeypatch, body)


def test_two_stuck_matches_are_taken_one_a_tick(monkeypatch):
    """The step of one match holds no other match's row before it."""
    async def body(env):
        w = await F.world(env, past=-H)
        await env.conn.execute("UPDATE tournament_matches SET status = 'ready', winner_signup_id = NULL, series_id = $2"
                               " WHERE tournament_id = $1 AND round = 1 AND slot_idx = 1", w.tid,
                               await F.series(env, w.tid, w.r, w.s, (2, 0), "completed", w.r.id))
        await env.conn.execute("UPDATE ranked_series SET completed_at = NOW() - INTERVAL '3 minutes'")
        await _won(w, w.sid, "p")
        for done in (1, 2):
            await _look(w)
            assert await env.conn.fetchval("SELECT count(*) FROM tournament_matches WHERE tournament_id = $1"
                                           " AND round = 1 AND status = 'completed'", w.tid) == done
    _run(monkeypatch, body)


def test_a_step_that_fails_again_is_posted_once_and_not_repeated(monkeypatch):
    async def body(env):
        w = await F.world(env, past=-H)
        await _won(w, w.sid, "p", ago=3 * MIN)
        with pytest.MonkeyPatch.context() as mp:
            _step_fails(mp)
            await _look(w)
        ((channel, words),) = await _posts(w)
        assert channel == STAFF and "A tournament match is stuck." in words and "also when the server tried" in words
        (rec,) = await _records(w, "tournament_advance")
        assert (rec["admin_steam_id"], rec["details"]["result"]) == ("system", "failed")
        assert "Async tournament, Winners R1" in words and f"`/tournament-advance {str(w.mid)[:8]}`" in words
        m = await F.row(w)
        assert m["stuck_posted_at"] is not None and (m["status"], m["winner_signup_id"]) == ("ready", None)
        await _look(w)                                   # the mark is in the database: a new session posts nothing
        await F.tick(w)
        assert len([p for p in await _posts(w) if p[0] == STAFF]) == 1 and (await F.row(w))["status"] == "ready"
    _run(monkeypatch, body)


@pytest.mark.parametrize("status,ago,posts", [
    ("ready", 100, 0), ("ready", 121, 1), ("scheduled", 121, 1), ("noshow_ask", 121, 1), ("completed", 121, 0),
    ("forfeit", 121, 0)])
def test_which_matches_are_posted(monkeypatch, status, ago, posts):
    async def body(env):
        w = await F.world(env, past=-H)
        _step_fails(monkeypatch)
        await _look(w)
        assert await _posts(w) == []                     # its series is open: control
        await _won(w, w.sid, "p", ago=MIN * ago / 60)
        await env.conn.execute("UPDATE tournament_matches SET status = $2 WHERE id = $1", w.mid, status)
        await _look(w)
        assert len(await _posts(w)) == posts and ((await F.row(w))["stuck_posted_at"] is not None) == bool(posts)
    _run(monkeypatch, body)


@pytest.mark.parametrize("state", ["completed", "active"])
def test_a_series_voided_before_the_step_has_its_own_words(monkeypatch, state):
    async def body(env):
        w = await F.world(env, past=-H)
        _step_fails(monkeypatch)
        if state == "completed":
            await _won(w, w.sid, "p")
        for ago, posts in ((100, 0), (121, 1)):
            await env.conn.execute("UPDATE ranked_series SET invalidated_at = $2, invalidation_reason = 'test'"
                                   " WHERE id = $1", w.sid, F._now() - MIN * ago / 60)
            await _look(w)
            assert len(await _posts(w)) == posts
        words = (await _posts(w))[0][1]
        assert "cannot be played on" in words and "Nobody can play it now." in words and "is stuck" not in words
        assert "/tournament-advance" not in words and await _records(w, "tournament_advance") == []
    _run(monkeypatch, body)


def test_a_post_that_fails_leaves_no_mark(monkeypatch):
    async def body(env):
        w = await F.world(env, past=-H)
        _step_fails(monkeypatch)
        await _won(w, w.sid, "p")
        with env.rewriting("INSERT INTO pending_channel_posts", "INSERT INTO no_such_table") as hits:
            printed = await _look(w)
        assert len(hits) == 1 and "again next tick" in printed
        assert (await F.row(w))["stuck_posted_at"] is None and await _posts(w) == []
        await _look(w)
        assert (await F.row(w))["stuck_posted_at"] is not None and len(await _posts(w)) == 1
    _run(monkeypatch, body)


def test_the_staff_channel_is_mains_own_and_moves_with_it(monkeypatch):
    async def body(env):
        w = await F.world(env, past=-H)
        await _won(w, w.sid, "p")
        _step_fails(monkeypatch)
        monkeypatch.setattr(main, "MAIL_ADMIN_CHANNEL_ID", "123456789012345678")
        await _look(w)
        assert [channel for channel, _ in await _posts(w)] == ["123456789012345678"]
    _run(monkeypatch, body)


def test_a_match_someone_holds_waits_for_the_next_tick(monkeypatch):
    async def body(env):
        w = await F.world(env, past=-H)
        _step_fails(monkeypatch)
        await _won(w, w.sid, "p")
        side = await env.side()
        await side.execute("BEGIN")
        await side.execute("SELECT 1 FROM tournament_matches WHERE id = $1 FOR UPDATE", w.mid)
        await asyncio.wait_for(_look(w), 10)
        assert await _posts(w) == []
        await side.execute("ROLLBACK")
        await _look(w)
        assert len(await _posts(w)) == 1
    _run(monkeypatch, body)


def test_the_tick_looks_in_a_unit_of_its_own():
    src = inspect.getsource(tournaments.tournament_tick)
    assert src.count("_stuck_matches.report_stuck(db, _tid)") == 1
    assert src.index('await _safe(f"run:{tid}", _run)') < src.index('await _safe(f"stuck:{tid}", _stuck)')


# -- 4: the staff's action ------------------------------------------------------------

async def _staff(env, n=80, *, roster=True):
    who = await env.player("Staff %d" % n)
    did = str(900000000000002000 + n)
    await env.conn.execute("UPDATE players SET discord_id = $2 WHERE id = $1", who.id, did)
    if roster:
        await env.conn.execute("INSERT INTO admin_users (steam_id) VALUES ($1)", who.sid)
    return who, did


async def _act(w, did, ref=None, key=KEY):
    got, _ = await F._call(w.env, lambda db: stuck.advance_stuck_match(
        stuck.StuckAdvanceBody(actor_discord_id=did), match_ref=ref or str(w.mid)[:8], x_internal_key=key, db=db))
    return got


def test_the_action_moves_a_stuck_match_on_once_and_records_every_use(monkeypatch):
    async def body(env):
        w = await F.world(env)
        who, did = await _staff(env)
        await _won(w, w.sid, "p")
        got = await _act(w, did)
        assert got == ("ok", {"result": "moved_on", "match_id": str(w.mid), "label": "Winners R1",
                              "status": "completed"})
        assert (await F.row(w))["winner_signup_id"] == w.sp and (await F.row(w, w.nxt))["p1_signup_id"] == w.sp
        assert (await _act(w, did, ref=str(w.mid)))[1]["result"] == "already"
        recs = await _records(w, "tournament_advance")
        assert [r["details"]["result"] for r in recs] == ["moved_on", "already"]
        assert {r["admin_steam_id"] for r in recs} == {who.sid} and recs[0]["target_series_id"] == w.sid
        assert sorted(recs[0]["affected_steam_ids"]) == sorted([w.p.sid, w.q.sid])
    _run(monkeypatch, body)


def test_the_action_on_a_final_pays_once(monkeypatch):
    async def body(env):
        w = await F.finals(env)
        _, did = await _staff(env)
        await _won(w, w.sid, "p")
        assert [(await _act(w, did))[1]["result"] for _ in range(2)] == ["moved_on", "already"]
        assert await F.podium(w) == ("completed", "p", "q", "r") and len((await F.paid(w))[0]) == 3
    _run(monkeypatch, body)


def test_the_action_takes_a_match_whose_players_are_being_asked(monkeypatch):
    async def body(env):
        w = await F.world(env)
        _, did = await _staff(env)
        await env.conn.execute("UPDATE tournament_matches SET status = 'noshow_ask' WHERE id = $1", w.mid)
        await _won(w, w.sid, "q")
        assert (await _act(w, did))[1]["result"] == "moved_on"
        assert (await F.row(w))["winner_signup_id"] == w.sq
    _run(monkeypatch, body)


WHY = {"void": "series_void", "open": "no_result", "no series": "no_result", "raises": "failed"}


@pytest.mark.parametrize("what", list(WHY))
def test_the_action_says_why_a_match_did_not_move(monkeypatch, what):
    async def body(env):
        w = await F.world(env, with_series=what != "no series")
        who, did = await _staff(env)
        if what in ("void", "raises"):
            await _won(w, w.sid, "p")
        if what == "void":
            await env.conn.execute("UPDATE ranked_series SET invalidated_at = NOW() WHERE id = $1", w.sid)
        elif what == "raises":
            async def breaks(*a, **kw):
                raise RuntimeError("planted")
            monkeypatch.setattr(tournaments, "_activate_ready_matches", breaks)
        got = await _act(w, did)
        assert got[1]["result"] == WHY[what] and got[1]["status"] == "ready", got
        m = await F.row(w)
        assert (m["status"], m["winner_signup_id"]) == ("ready", None)
        (rec,) = await _records(w, "tournament_advance")
        assert (rec["admin_steam_id"], rec["details"]["result"]) == (who.sid, WHY[what])
    _run(monkeypatch, body)


def test_the_action_needs_the_key_and_the_roster(monkeypatch):
    async def body(env):
        w = await F.world(env)
        _, did = await _staff(env)
        _, plain = await _staff(env, 81, roster=False)
        await _won(w, w.sid, "p")
        assert (await _act(w, did, key="wrong"))[:2] == ("http", 403)
        for other in (plain, "900000000000009999"):
            assert await _act(w, other) == ("ok", {"result": "refused_not_staff"})
        assert (await F.row(w))["status"] == "ready" and await _records(w, "tournament_advance") == []
        assert await _act(w, did, ref=str(uuid.uuid4())) == ("ok", {"result": "no_match"})
        assert (await _act(w, did))[1]["result"] == "moved_on"          # control: the same call with both
    _run(monkeypatch, body)


def test_the_action_refuses_a_banned_and_a_removed_staff_account(monkeypatch):
    """The refusal is one sentence of the server's own, whatever an admin wrote as the ban's reason."""
    async def body(env):
        w = await F.world(env)
        w.t, did = await _staff(env)
        await _won(w, w.sid, "p")
        await F.ban(w, "t", void=False)
        await env.conn.execute("UPDATE player_bans SET reason = 'First sentence. Second one:\nsee case 12.'")
        assert await _act(w, did) == ("http", 409, "Banned: this account can do this again when its ban is over")
        await F.unban(w, "t")
        await _remove(env, w.t)
        assert await _act(w, did) == ("ok", {"result": "refused_not_staff"})
        assert (await F.row(w))["status"] == "ready" and await _records(w, "tournament_advance") == []
        _, other = await _staff(env, 81)
        assert (await _act(w, other))[1]["result"] == "moved_on"        # control: a live account of the staff
    _run(monkeypatch, body)


ADVANCE = "/api/v1/internal/tournaments/stuck/{match_ref}/advance"
ASKS = "/api/v1/internal/tournaments/noshow-asks/"
# the body as sent, its content type -> the field the answer names, and the framework's own status for it
REFUSED = {"a text that is no number": (b'{"actor_discord_id": "x1"}', "application/json", "actor_discord_id", 422),
           "no field": (b"{}", "application/json", "actor_discord_id", 422),
           "no JSON": (b'{"actor', "application/json", "body", 422),
           "nothing": (b"", "application/json", "body", 422),
           "NaN in the field": (b'{"actor_discord_id": NaN}', "application/json", "actor_discord_id", 500),
           "half of a letter pair": (b'{"actor_discord_id": "1\\ud800"}', "application/json", "actor_discord_id", 500),
           "a number past every float": (b'{"actor_discord_id": 1e999}', "application/json", "actor_discord_id", 500),
           "NaN alone": (b"NaN", "application/json", "body", 500),
           "bytes that are no text": (b"\xff\xfe", "text/plain", "body", 500)}


def _app(*routers):
    """The routers alone, without a database: a refused request never reaches the handler."""
    app = FastAPI()
    for r in routers:
        app.include_router(r)
    app.dependency_overrides[stuck.get_db] = lambda: None
    return app


@pytest.mark.parametrize("name", list(REFUSED))
def test_a_refused_request_is_one_sentence_and_never_a_500(name):
    content, kind, field, own = REFUSED[name]
    said = {"detail": field + " is missing or not valid"}
    app = _app(stuck.router, noshow.router)
    ref = str(uuid.uuid4())
    with TestClient(app, raise_server_exceptions=False) as c:
        for path in (ADVANCE.format(match_ref=ref), ASKS + ref + "/answer", ASKS + ref + "/organizer-decision"):
            r = c.post(path, content=content, headers={"Content-Type": kind})
            assert (r.status_code, r.json()) == (422, said), (path, r.text)
        r = c.post(ADVANCE.format(match_ref="no-code"), json={"actor_discord_id": "1"})
        assert (r.status_code, r.json()) == (422, {"detail": "match_ref is missing or not valid"}), r.text
    # (lib) the same route in the class it had: the framework repeats what was sent, and cannot write it out
    plain = _app()
    plain.router.add_api_route(ADVANCE, stuck.advance_stuck_match, methods=["POST"],
                               route_class_override=ReadGateRoute)
    with TestClient(plain, raise_server_exceptions=False) as c:
        assert c.post(ADVANCE.format(match_ref=ref), content=content,
                      headers={"Content-Type": kind}).status_code == own


# route -> a body as the bot sends it, without its last brace, and a second value for its last key
TWICE = {ADVANCE: ('{"actor_discord_id": "1"', '"actor_discord_id": "2"'),
         ASKS + "{match_ref}/answer": ('{"actor_discord_id": "1", "choice": "self"', '"choice": "opponent"'),
         ASKS + "{match_ref}/organizer-decision": ('{"actor_discord_id": "1", "advance": 1', '"advance": 2')}


@pytest.mark.parametrize("path", list(TWICE))
def test_a_body_with_two_values_for_one_key_is_refused(monkeypatch, path):
    """Neither value counts. Refused before the key is asked for; the control, the same body with one value, gets as far
    as the key."""
    monkeypatch.setenv("API_SECRET_KEY", KEY)
    once, again = TWICE[path]
    with TestClient(_app(stuck.router, noshow.router), raise_server_exceptions=False) as c:
        def sent(content):
            r = c.post(path.format(match_ref=uuid.uuid4()), content=content, headers={"Content-Type": "application/json"})
            return r.status_code, r.json()
        assert sent(once + ", " + again + "}") == (422, {"detail": "body is missing or not valid"})
        assert sent(once + "}")[0] == 403


@pytest.mark.parametrize("content,own", [(b"", 403), (b"{}", 403), (b'{"actor', 422), (b"\xff\xfe", 422)],
                         ids=["nothing", "a whole one", "no JSON", "bytes that are no text"])
def test_a_body_that_is_no_json_is_refused_where_none_is_declared(monkeypatch, content, own):
    """The list of what the bot owes takes no body, so the framework reads none. Refused before the key is asked for; the
    controls, without a body and with a whole one, get as far as the key."""
    monkeypatch.setenv("API_SECRET_KEY", KEY)
    with TestClient(_app(noshow.router), raise_server_exceptions=False) as c:
        r = c.request("GET", ASKS + "outbox", content=content, headers={"Content-Type": "application/json"})
    assert r.status_code == own, r.text
    assert own == 403 or r.json() == {"detail": "body is missing or not valid"}, r.text


@pytest.mark.parametrize("rev", [True, "1", 1.0, 0, 32768])
def test_the_revision_of_a_delivery_is_a_whole_number_and_nothing_that_reads_as_one(monkeypatch, rev):
    """Refused before the key is asked for; the control, a real 1, gets as far as the key."""
    monkeypatch.setenv("API_SECRET_KEY", KEY)
    path = ASKS + str(uuid.uuid4()) + "/delivery"
    with TestClient(_app(noshow.router), raise_server_exceptions=False) as c:
        r = c.post(path, json={"channel": "org", "outcome": "sent", "rev": rev})
        assert (r.status_code, r.json()) == (422, {"detail": "rev is missing or not valid"}), r.text
        assert c.post(path, json={"channel": "org", "outcome": "sent", "rev": 1}).status_code == 403

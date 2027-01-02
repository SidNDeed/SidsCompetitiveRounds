"""The ban session asks one clock, on PostgreSQL. NOW() is a transaction's start; the mint's waits for the identity key.

  SC1  a ban whose end passed since the transaction began is none for the session, though NOW() still counts it;
  SC2  a session that is written after a wait begins at its write: issued then, open for a whole day from then;
  SC3  a session whose end passed since the transaction began opens nothing;
  SC4  the spacing's wait is counted from the clock, not from the transaction's start."""
import os
import sys
from datetime import timedelta

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(HERE, "..", "api"), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from inv_pg import case  # noqa: E402

import ban_mail_kit as K  # noqa: E402
import main  # noqa: E402
from mail_watch_kit import red  # noqa: E402
from sqlalchemy import text  # noqa: E402
from test_ban_left_clock_pg import DAY_S, _clock_past, _held_while  # noqa: E402

LAG = timedelta(seconds=2)
CLOCK_WRITES = "clock_timestamp(),         clock_timestamp() + make_interval"


async def one_clock(env):
    K.world(env)
    K.steam(env), K.seen(env)
    admin = await K._admin(env, "Clock Admin")

    class _Req:
        headers = {}

    async with K._client(env) as c, env.sm() as db:
        async def opened():
            """The session's transaction is open, and the time its NOW() stands at."""
            await db.rollback()
            return (await db.execute(text("SELECT NOW()"))).scalar()

        p = await env.player("Clock Ended")
        await K._ban(c, admin, p.sid)
        t0 = await opened()
        await env.conn.execute("UPDATE player_bans SET expires_at = $2 WHERE steam_id = $1", p.sid, t0 + timedelta(seconds=1))
        await _clock_past(env.conn, t0 + LAG)
        assert await main._ban_session_ban(db, p.sid) is None, ("SC1", "an ended ban")

        p = await env.player("Clock Waited")
        await K._ban(c, admin, p.sid)
        waiters, _none, w, r = await _held_while(env, p.sid, lambda: K.mint(c, p.sid))
        row = await env.conn.fetchrow("SELECT issued_at, expires_at FROM ban_sessions WHERE steam_id = $1", p.sid)
        assert waiters and r.status_code == 200, (waiters, r)
        assert row["issued_at"] >= w and row["expires_at"] >= w + timedelta(seconds=DAY_S), ("SC2", w, dict(row))
        assert r.json()["expires_in"] == DAY_S, ("SC2", r.json())

        _Req.headers = {"X-Ban-Token": r.json()["ban_token"]}
        t0 = await opened()
        await env.conn.execute("UPDATE ban_sessions SET expires_at = $2 WHERE steam_id = $1", p.sid, t0 + timedelta(seconds=1))
        await _clock_past(env.conn, t0 + LAG)
        try:
            got = await main._ban_caller(_Req, db)
        except main.HTTPException as ex:
            assert (ex.status_code, ex.detail) == (401, "ban_session_required"), ex
        else:
            raise AssertionError(("SC3", "an ended session opened", got["steam_id"] == p.sid))

        t0 = await opened()
        await _clock_past(env.conn, t0 + 2 * LAG)
        await env.conn.execute("UPDATE ban_sessions SET issued_at = clock_timestamp() - make_interval(secs => $2)"
                               " WHERE steam_id = $1", p.sid, float(main.BAN_MINT_SPACING_S - 30))
        wait = await main._ban_mint_wait(db, p.sid)
        assert 15 < wait <= 30, ("SC4", wait)


# each: the tag it must turn red, the statement's text, what it was before
MUTANTS = {"the-ban-by-the-transaction": ("SC1", "AND (pb.expires_at IS NULL OR pb.expires_at > (SELECT t FROM ban_clock))", ""),
           "the-write-by-the-transaction": ("SC2", CLOCK_WRITES, "NOW(), NOW() + make_interval"),
           "the-end-by-the-transaction": ("SC3", "AND expires_at > clock_timestamp()", "AND expires_at > NOW()"),
           "the-spacing-by-the-transaction": ("SC4", " - clock_timestamp()))) AS BIGINT) AS wait", " - NOW()))) AS BIGINT) AS wait")}


def test_the_session_asks_one_clock(monkeypatch):
    case(monkeypatch, one_clock, prefix="mwbsc")


@pytest.mark.parametrize("name", sorted(MUTANTS))
def test_each_rule_is_seen(monkeypatch, name):
    tag, old, new = MUTANTS[name]
    seen = {}

    async def body(env):
        with env.rewriting(old, new) as hits:
            seen["hits"] = hits
            await one_clock(env)
    with red(tag):
        case(monkeypatch, body, prefix="mwbscm")
    assert seen["hits"], name

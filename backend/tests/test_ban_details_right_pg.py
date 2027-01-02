"""The right to edit a ban's details is asked again under the identity locks, on PostgreSQL, through main.app.

  DR1  an admin who is taken off the roster, or who is banned, while the call waits for the locks: 403, the ban's row and the
       moderator log as they were;
  DR2  an admin who stays one: the details are saved, with their one record."""
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(HERE, "..", "api"), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from inv_pg import case  # noqa: E402

import main  # noqa: E402
from mail_watch_kit import mutant, red  # noqa: E402
from test_ban_record_pg import _admin, _ban, _client, _details, _open, _records, _row  # noqa: E402

LOSSES = {"off the roster": "DELETE FROM admin_users WHERE steam_id = $1",
          "banned": "INSERT INTO player_bans (id, steam_id, reason, banned_by_steam_id, banned_at, expires_at)"
                    " VALUES (gen_random_uuid(), $1, 'the admin', $1, NOW(), NOW() + INTERVAL '1 day')"}


async def the_right_at_the_lock(env):
    _open(env)
    owner = await _admin(env, "Details Owner")
    real = main._ban_details_identities

    async def details(c, loss):
        admin, p = await _admin(env, "Details Admin"), await env.player("Details Target")
        await _ban(c, owner, p.sid)
        before = (await _row(env, p.sid), len(await _records(env)))

        async def held(db, *sids):
            if loss:                       # another connection's work, done before the locks are given
                await env.conn.execute(LOSSES[loss], admin)
            return await real(db, *sids)
        env.mp.setattr(main, "_ban_details_identities", held)
        r = await _details(c, admin, p.sid, details="A line about this ban")
        env.mp.setattr(main, "_ban_details_identities", real)
        return r, before, (await _row(env, p.sid), len(await _records(env)))

    async with _client(env) as c:
        for loss in sorted(LOSSES):
            r, before, after = await details(c, loss)
            assert (r.status_code, r.json().get("detail")) == (403, "Not an admin"), ("DR1", loss, r.status_code, r.text)
            assert after == before, ("DR1", loss, "something was written")
        r, before, after = await details(c, None)
        assert r.status_code == 200 and r.json()["details"] == "A line about this ban", ("DR2", r.status_code, r.text)
        assert after[1] == before[1] + 1, ("DR2", "one record", before[1], after[1])


def test_the_right_is_asked_under_the_locks(monkeypatch):
    case(monkeypatch, the_right_at_the_lock, prefix="mwdet")


def test_the_question_is_seen(monkeypatch):
    """MUTANT: the lattice's end alone, as before: the admin of a moment ago saves."""
    async def body(env):
        found = [r for r in main.app.routes if getattr(r, "path", None) == "/api/v1/admin/ban/details"]
        fn = mutant(env.mp, main, "admin_ban_details", [
            ("    if not await _is_admin(db, req.admin_steam_id):\n        raise HTTPException(status_code=403, "
             "detail=\"Not an admin\")\n    admin_w", "    admin_w")])
        env.mp.setattr(found[0].dependant, "call", fn)
        await the_right_at_the_lock(env)
    with red("DR1"):
        case(monkeypatch, body, prefix="mwdetm")

"""Lobby invites in the inbox, on PostgreSQL: a lobby is read once for an answer, however many invites name it.

  IL1  three invites to one lobby and one to another: the members are read twice;
  IL2  each invite shows its own lobby, and its own state."""
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(HERE, "..", "api"), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from inv_pg import Req, case  # noqa: E402

import main  # noqa: E402
from mail_watch_kit import mutant, red  # noqa: E402


async def inbox(env):
    lid, (host,) = await env.lobby("team", 1)
    far, (other,) = await env.lobby("ffa", 1)
    p = await env.player()
    for _ in range(2):
        ans = await env.cancel(host, await env.invite(host, p, "team", lid))
        assert ans.status == 200, ("the invite is taken back", ans)
    await env.invite(host, p, "team", lid)
    await env.invite(other, p, "ffa", far)
    read, real = [], main._invite_live_members

    async def counted(db, mode, lobby_id):
        read.append((mode, str(lobby_id)))
        return await real(db, mode, lobby_id)
    env.mp.setattr(main, "_invite_live_members", counted)
    got = await env.ok(lambda db: main.mail_inbox(Req(p.sid), cursor="", limit=main.MAIL_PAGE_MAX, db=db))
    assert sorted(read) == [("ffa", str(far)), ("team", str(lid))], ("IL1", read)
    shown = sorted((i["mode"], i["lobby_id"], i["state"], i["players"], i["max_players"])
                   for i in (m["invite"] for m in got["messages"]))
    team, ffa = main._invite_capacity("team"), main._invite_capacity("ffa")
    taken_back, waiting = (("team", str(lid), state, 1, team) for state in ("cancelled", "pending"))
    assert team != ffa and shown == [("ffa", str(far), "pending", 1, ffa), taken_back, taken_back, waiting], ("IL2", shown)


MUTANTS = {"read-for-each-invite": ("IL1", "if lobby not in views:", "if True:"),
           "the-first-lobby-for-all": ("IL2", "view = views[lobby]", "view = next(iter(views.values()))")}


def test_a_lobby_is_read_once_for_an_inbox(monkeypatch):
    case(monkeypatch, inbox, prefix="mwinv")


@pytest.mark.parametrize("name", sorted(MUTANTS))
def test_each_rule_is_seen(monkeypatch, name):
    tag, old, new = MUTANTS[name]

    async def body(env):
        mutant(monkeypatch, main, "_invite_object", [(old, new)])
        await inbox(env)
    with red(tag):
        case(monkeypatch, body, prefix="mwinvm")

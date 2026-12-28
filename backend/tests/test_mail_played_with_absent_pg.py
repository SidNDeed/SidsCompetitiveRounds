"""Who counts as somebody "I have played with" in an FFA game, on PostgreSQL.

  PW1  two players of one recorded FFA game, one of them recorded absent: the mail is not let in, whoever of them is the absent;
  PW2  both played: it is."""
import os
import sys
import uuid

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(HERE, "..", "api"), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from inv_pg import case  # noqa: E402

import main  # noqa: E402
import test_session_report_pg as rep  # noqa: E402  (its row writer)
from mail_watch_kit import red  # noqa: E402

ABSENT = " AND NOT (fa.absent OR fb.absent)"


async def played_with(env):
    async def game(sender_absent, reader_absent):
        a, b = await env.player(), await env.player(mail_from="played")
        mid = uuid.uuid4()
        await rep._ins(env.conn, "ffa_matches", id=mid, player_count=2, game_number=1)
        for p, gone in ((a, sender_absent), (b, reader_absent)):
            await rep._ins(env.conn, "ffa_match_players", match_id=mid, player_id=p.id, placement=1, absent=gone)
        ans = await env.mail(a, [b])
        assert ans.status == 200, ans
        return await env.delivery(uuid.UUID(ans["id"]), b)
    got = (await game(True, False), await game(False, True))
    assert got == ("suppressed", "suppressed"), ("PW1", got)
    assert await game(False, False) == "delivered", ("PW2", "both played")


def fanout(new):
    def plant(mp):
        assert main._MAIL_FANOUT_SQL.count(ABSENT) == 1
        mp.setattr(main, "_MAIL_FANOUT_SQL", main._MAIL_FANOUT_SQL.replace(ABSENT, new))
    return plant


MUTANTS = {"absent-is-not-asked": ("PW1", fanout("")), "only-the-sender-is-asked": ("PW1", fanout(" AND NOT fa.absent"))}


def test_an_absent_player_did_not_play(monkeypatch):
    case(monkeypatch, played_with, prefix="mwplay")


@pytest.mark.parametrize("name", sorted(MUTANTS))
def test_each_rule_is_seen(monkeypatch, name):
    tag, plant = MUTANTS[name]
    plant(monkeypatch)
    with red(tag):
        case(monkeypatch, played_with, prefix="mwplaym")

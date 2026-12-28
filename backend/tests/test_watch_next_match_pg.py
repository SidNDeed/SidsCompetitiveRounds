"""Watching a match: a seat that goes on into the room's next match is asked again whether its fighters allow it, on PostgreSQL.

  NM1  the room's row holds the next match, a fighter of which does not allow spectators: the master's validation answers no,
       binds nothing new and records no watch;
  NM2  fighters who allow it: the seat stays and the watch of the next match is recorded;
  NM3  grant, heartbeat and validation ask the one question, and the match that is always watched is not withheld."""
import inspect
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(HERE, "..", "api"), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import main  # noqa: E402
import test_session_report_pg as rep  # noqa: E402
from mail_watch_kit import mutant, red  # noqa: E402
from test_session_report_pg import lab, seat, session_ok  # noqa: E402,F401

pytestmark = rep.pytestmark
CONSENT = "\n                and not await _spectate_consent_withheld(db, game))"


@pytest.fixture
def allow(lab):
    """allow(key, yes): a fighter's own setting; everybody allows it again after the case."""
    def put(key, yes):
        rep._lab_sql("UPDATE players SET allow_spectators = $2 WHERE steam_id = $1 RETURNING 1", rep.STEAM[key], yes)
    yield put
    for key in ("A", "B", "C"):
        put(key, True)


def next_match(seat_id, allow, c_allows):
    """The seat watches A against B; the same row then holds A against C, and C's setting is `c_allows`."""
    w = rep._LiveWatch(seat_id, "K3")
    (first,) = w.validate([seat_id])["results"]
    assert first["ok"] and w.grants() == 1, ("NM2 the first match", first)
    allow("C", c_allows)
    rep._lab_sql("UPDATE spectate_games SET roster = $2 WHERE id = $1 RETURNING 1", w.wid,
                 ",".join(sorted((rep.STEAM["A"], rep.STEAM["C"]))))
    (then,) = w.validate([seat_id])["results"]
    return then["ok"], w.grants()


def withheld(seat_id, allow):
    got = next_match(seat_id, allow, False)
    assert got == (False, 1), ("NM1", got)


def test_the_next_match_is_asked_for(lab, seat, allow):
    withheld(seat, allow)


def test_without_the_question_it_is_seen(lab, seat, allow, monkeypatch):
    mutant(monkeypatch, main, "spectate_validate", [(CONSENT, ")")])
    with red("NM1"):
        withheld(seat, allow)


def test_a_seat_stays_when_the_next_fighters_allow_it(lab, seat, allow):
    assert next_match(seat, allow, True) == (True, 2), "NM2"


def test_one_question_and_its_one_exception(lab, seat, allow, monkeypatch):
    for name in ("_spectate_game_ready", "spectate_heartbeat", "spectate_validate"):
        src = inspect.getsource(getattr(main, name))
        assert src.count("_spectate_consent_withheld(db, ") == 1 and "allow_spectators" not in src, ("NM3", name)
    allow("B", False)
    game = {"roster": ",".join((rep.STEAM["A"], rep.STEAM["B"])), "mode": "1v1", "room_name": "r", "source_ref": ""}
    ask = lambda: rep._lab_call(lambda db: main._spectate_consent_withheld(db, game))  # noqa: E731
    assert ask() is True, "NM3 withheld"
    always = []

    async def always_watched(db, g):
        always.append(g["room_name"])
        return "sync_room"
    monkeypatch.setattr(main, "_spectate_mandatory_class", always_watched)
    assert ask() is False and always == ["r"], "NM3 the match that is always watched"
    allow("B", True)
    assert ask() is False and always == ["r"], "NM3 nobody withholds it: the class is not asked"

"""Watching a match: how long a granted seat may wait for the room master's first check (POST /api/v1/spectate/validate), on PostgreSQL.

  FC1  a seat that was checked once is checked again after the window, and stays;
  FC2  a first check inside the time it has is taken, also after the 60 s that the grant promised;
  FC3  a first check after that time is refused, although the lease was kept alive by heartbeats, and binds nothing."""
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
CLIENT_GIVES_UP_S, MASTER_CLOSES_S = 50, 150      # the broadcast seat (a watcher has 45); the cadence behind MasterSweepUnvalidated


def granted(seat_id, ago):
    """A live, unbound lease of the seat, granted `ago` seconds ago with the route's own windows, its heartbeats kept up."""
    rep._lab_sql("UPDATE spectate_leases SET revoked_at = NOW() WHERE spectator_steam_id = $1 AND revoked_at IS NULL"
                 " RETURNING 1", seat_id)      # one live seat an account
    w = rep._LiveWatch(seat_id, "K3")
    window(w, ago)
    return w


def window(w, ago):
    left = main.SPECTATE_JOIN_WINDOW_SECONDS - ago
    rep._lab_sql("UPDATE spectate_leases SET join_expires_at = NOW() + make_interval(secs => $2),"
                 " heartbeat_expires_at = NOW() + interval '1 minute' WHERE game_id = $1 RETURNING 1", w.wid, float(left))


def answer(w, seen=None):
    (got,) = w.validate([w.seat], seen=seen)["results"]
    return got["ok"], w.bound()


def seated(seat_id):
    w = granted(seat_id, 5)
    assert answer(w) == (True, 3), ("FC1 the first check", w.bound())
    for ago in (3600, 36000):
        window(w, ago)
        for seen in (None, w.OLD_SHAPE):
            assert answer(w, seen) == (True, 3), ("FC1", ago)


def in_time(seat_id):
    for ago in (0, main.SPECTATE_JOIN_WINDOW_SECONDS + 5, CLIENT_GIVES_UP_S + MASTER_CLOSES_S + 5):
        assert answer(granted(seat_id, ago)) == (True, 3), ("FC2", ago)


def too_late(seat_id):
    ago = main.SPECTATE_JOIN_WINDOW_SECONDS + main.SPECTATE_FIRST_CHECK_LATE_SECONDS + 5
    for seen in (None, rep._LiveWatch.OLD_SHAPE):
        w = granted(seat_id, ago)
        assert answer(w, seen) == (False, None), ("FC3", w.bound())
        assert w.grants() == 0, ("FC3", "a watch is recorded")


def test_a_seated_watcher_stays_after_the_window(lab, seat):
    seated(seat)


def test_the_first_check_has_its_time(lab, seat):
    in_time(seat)


def test_a_late_first_check_is_refused(lab, seat):
    too_late(seat)


FIRST = "(bound_actor = :actor OR (bound_actor IS NULL\n"


@pytest.mark.parametrize("tag,scene,pairs", [
    ("FC1", seated, [(FIRST, "(bound_actor = :actor OR bound_actor IS NULL)\n"),
                     ("AND join_expires_at + make_interval(secs => :late) > NOW()))",
                      "AND join_expires_at + make_interval(secs => :late) > NOW()")]),
    ("FC2", in_time, [('"late": SPECTATE_FIRST_CHECK_LATE_SECONDS', '"late": 0')]),
    ("FC3", too_late, [('"late": SPECTATE_FIRST_CHECK_LATE_SECONDS', '"late": 10 ** 6')]),
], ids=["asked-of-a-seated-one", "only-the-promise", "never-asked"])
def test_each_rule_is_seen(lab, seat, monkeypatch, tag, scene, pairs):
    mutant(monkeypatch, main, "spectate_validate", pairs)
    with red(tag):
        scene(seat)

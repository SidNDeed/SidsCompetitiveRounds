"""Round rt, lane SV (codex-rt/RT-JUDGED.md): the cheat page's server half.
Each test named test_rt_<n>_... is the proof of the finding on line <n> of
codex-rt/rt.out. No database here; the PostgreSQL cases are in
test_admin_cheat_page_rt_sv_db.py (every read) and
test_admin_cheat_page_rt_sv_g_db.py (the full game view), the door's own cases
in test_admin_cheat_tab.py. Rules, names and ids are MADE UP apart from Sid's
own test accounts (imported from the earlier test modules)."""
import asyncio
import datetime as dt
import json
import os
import signal
import sys
import types

import pytest
from fastapi import HTTPException

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import admin_cheat_page as cp  # noqa: E402
import review_calibrate as rc  # noqa: E402
import test_admin_cheat_page_fix_a as fa  # noqa: E402
import test_admin_cheat_page_r2_D as rd  # noqa: E402
import test_admin_cheat_page_r2_DX as dx  # noqa: E402
import test_admin_cheat_page_z2_wire as zw  # noqa: E402

NOW = zw.NOW


@pytest.fixture(autouse=True)
def _rules(monkeypatch):
    monkeypatch.setattr(cp, "loaded_rules", lambda: ("loaded", fa._RS([zw.IX, zw.PLUG]), None))

    async def _no_audit(*a, **k):
        return None
    monkeypatch.setattr(cp, "audit", _no_audit)


# -- T1, T2: the windows and the list length every read admits ----------------------------------------------

READERS = {"cheats-door": lambda q: cp._days(fa._Req(**q), 30),
           "findings": lambda q: cp.cp_read_args(fa._Req(**q), "findings"),
           "player": lambda q: cp.cp_read_args(fa._Req(id=fa.STEAM_A, **q), "player"),
           "players": lambda q: fa._run(cp.build_players(fa._DB(zw._world()), fa._Req(**q), now=NOW))}


@pytest.mark.parametrize("read", list(READERS))
def test_rt_1_a_window_is_one_of_three(read):
    for days in ("0", "2", "14", "31", "90", "365"):
        with pytest.raises(HTTPException) as e:
            READERS[read]({"days": days})
        assert (e.value.status_code, e.value.detail) == (400, "bad_argument (days)"), days
    for days in (1, 7, 30):
        got = READERS[read]({"days": str(days)})
        assert (got if read == "cheats-door" else got["days"]) == days


@pytest.mark.parametrize("read", ["findings", "players"])
def test_rt_2_a_list_length_is_1_to_100(read):
    for limit in ("0", "101", "200"):
        with pytest.raises(HTTPException) as e:
            READERS[read]({"limit": limit})
        assert (e.value.status_code, e.value.detail) == (400, "bad_argument (limit)"), limit
    for limit in (1, 100):
        assert READERS[read]({"limit": str(limit)})["limit"] == limit


def test_rt_1_the_player_reads_own_default_is_a_window_the_door_admits():
    assert cp.cp_read_args(fa._Req(id=fa.STEAM_A), "player")["days"] == 30


# -- T5: what ends after the last statement is held to the request deadline --------------------------------

class _TimedDB(fa._DB):
    """fa._DB with the session's `info`, counting its statements; `late` is
    the number of statements after which the clock has already run past the
    deadline once the last statement's own test was made."""

    def __init__(self, world, clock):
        super().__init__(world)
        self.info, self.n, self.clock = {}, 0, clock

    async def execute(self, clause, params=None):
        self.n += 1
        self.clock["after"] = 0
        return await super().execute(clause, params)


BUILDS = {"overview": lambda db: cp.build_overview(db, now=NOW),
          "cheats": lambda db: cp.build_cheats(db, 30, now=NOW),
          "findings": lambda db: cp.build_findings(db, fa._Req(), now=NOW),
          "game": lambda db: cp.build_game(db, fa._Req(match_id=fa.MID), fa.STEAM_A, now=NOW),
          "player": lambda db: cp.build_player(db, fa._Req(id=fa.STEAM_A), fa.STEAM_A, now=NOW),
          "players": lambda db: cp.build_players(db, fa._Req(), now=NOW)}


def _timed(monkeypatch, read, total):
    """One build. The clock stands still until the statement number `total`
    (None: never) has ended AND its own deadline test was made; every later
    look at the clock finds 15.1 s gone."""
    clock = {"after": 0}
    box = {}

    def now():
        db = box.get("db")
        if db is not None and total is not None and db.n == total:
            clock["after"] += 1
            if clock["after"] > 1:
                return 100.0 + 15.1
        return 100.0
    monkeypatch.setattr(cp, "_cp_clock", now)
    db = box["db"] = _TimedDB(zw._world(), clock)
    cp.cp_deadline_start(db)
    return db, fa._run(BUILDS[read](db))


@pytest.mark.parametrize("read", list(BUILDS))
def test_rt_5_a_read_whose_last_work_ends_past_the_deadline_is_503(monkeypatch, read):
    db, body = _timed(monkeypatch, read, None)               # control: in time, the whole body
    assert isinstance(body, dict) and db.n > 0
    with pytest.raises(HTTPException) as e:
        _timed(monkeypatch, read, db.n)
    assert (e.value.status_code, e.value.detail) == (503, "cheat_page_slow")


def test_rt_5_the_release_of_the_last_views_savepoint_is_held_to_the_deadline(monkeypatch):
    import card_evidence
    import combat_evidence
    import identity_clock_evidence
    import seat_evidence

    async def empty(db, **kw):
        return {"games": []}
    for mod, name in ((seat_evidence, "admin_view"), (card_evidence, "admin_view"),
                      (combat_evidence, "admin_view"), (identity_clock_evidence, "ice_admin_view")):
        monkeypatch.setattr(mod, name, empty)
    for cost, want in ((14.9, 200), (15.1, 503)):
        t = [100.0]
        monkeypatch.setattr(cp, "_cp_clock", lambda: t[0])
        released = []

        class _Slow(fa._Nested):
            async def __aexit__(self, et, ev, tb):
                released.append(1)
                if len(released) == len(cp.LANES):           # the last lane's RELEASE SAVEPOINT
                    t[0] += cost
                return await super().__aexit__(et, ev, tb)

        class _D(_TimedDB):
            def begin_nested(self):
                return _Slow(self.log)
        db = _D(zw._world(), {"after": 0})
        cp.cp_deadline_start(db)
        build = cp.build_game(db, fa._Req(match_id=fa.MID, full="1"), fa.STEAM_A, now=NOW)
        if want == 200:
            assert sorted(fa._run(build)["views"]) == sorted(cp.LANES)
        else:
            with pytest.raises(HTTPException) as e:
                fa._run(build)
            assert (e.value.status_code, e.value.detail) == (503, "cheat_page_slow")
        assert len(released) == 4


# -- T6: two long names that share their first 64 characters keep both values -------------------------------

def _asked(query):
    got = cp.cp_target(dx.fb._req(dx.ROOT + "game", query=("match_id=" + dx.MATCH + query).encode()), "game")
    return got[2]


def test_rt_6_two_names_equal_once_cut_keep_both_values():
    stem = "n" * 64
    asked = _asked("&%sone=v1&%stwo=v2&%sthree=v3" % (stem, stem, stem))
    assert asked[stem] == ["v1", "v2", "v3"], asked
    # control: names that differ inside the 64 characters stay apart
    asked = _asked("&aone=v1&atwo=v2")
    assert (asked["aone"], asked["atwo"]) == ("v1", "v2")


def test_rt_6_the_row_still_keeps_a_bounded_number_of_parameters():
    stem = "n" * 64
    asked = _asked("".join("&%s%02d=v%d" % (stem, i, i) for i in range(60)))
    own = [k for k, _parse in cp.CP_ARGS["game"]]
    assert len(asked[stem]) == cp.CP_ASKED_MAX - len(own), asked


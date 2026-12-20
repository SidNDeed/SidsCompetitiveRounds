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


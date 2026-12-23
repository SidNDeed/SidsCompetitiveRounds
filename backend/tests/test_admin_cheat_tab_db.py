"""The mod's Cheats tab door (admin_cheat_tab.py) against a real PostgreSQL 16.

The case, the made-up rules and the made-up data set are the cheat page's own
(test_admin_cheat_page_db.py: its `live` and `data` fixtures). The clock of the
builders (admin_cheat_page._cp_now) is held at one instant, so a tab read and
a direct call of the same read and query answer the same bytes:

  * each of the seven reads: the tab's body (admin signature) equals the body of
    the read called directly (cheat_page_direct.call) for the same query, the
    player named `steam_id` on the tab and `id` in the direct call;
  * the tab's game and player reads write one admin_actions row each, its
    actor the signing admin, its target the game or the player;
  * with another action's signature, or from a steam id off the roster, the
    tab answers 403 and writes no row.
Live cases FAIL rather than skip unless SEAT_EVIDENCE_TEST_PG_OPTOUT=1.
"""

import asyncio
import hashlib
import hmac
from datetime import datetime, timedelta, timezone

import pytest

import admin_cheat_page as cp
import cheat_page_direct
from test_admin_cheat_page_db import S_ADMIN, S_A, _audits, data, live  # noqa: F401 (fixtures)

SECRET = "made-up-tab-secret"
TAB = "/api/v1/admin/cheat-tab/"
ACTION = {"overview": "cheat_tab_overview", "cheats": "cheat_tab_cheats", "findings": "cheat_tab_findings",
          "players": "cheat_tab_players", "player": "cheat_tab_player", "game": "cheat_tab_game",
          "play": "cheat_tab_play"}


def _sig(steam, action, target):
    return hmac.new(SECRET.encode(), f"admin:{steam}:{action}:{target}".encode(), hashlib.sha256).hexdigest()


async def _tab(read, steam=S_ADMIN, action=None, **params):
    import httpx
    import main
    target = params.get("steam_id", "") if read in ("player", "play") else params.get("match_id", "") if read == "game" else ""
    q = dict(params, admin_steam_id=steam, hmac_signature=_sig(steam, action or ACTION[read], target))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://t") as c:
        r = await c.get(TAB + read, params=q, headers={"X-Mod-Version": main.LATEST_MOD_VERSION})
    return r.status_code, r.json(), r.content


@pytest.fixture
def held(live, monkeypatch):
    import database
    import main

    async def _case_db():                       # the door's own session is one of the case's database
        async with live.sm() as db:
            yield db
    monkeypatch.setitem(main.app.dependency_overrides, database.get_db, _case_db)
    monkeypatch.setattr(main, "ADMIN_HMAC_SECRET", SECRET)
    # rv: the per-address rate limiter's buckets are process state; each test starts with empty ones
    # of its own, so requests an earlier test file sent from the same test address never refuse these
    monkeypatch.setattr(main, "_RL_BUCKETS", __import__("collections").defaultdict(__import__("collections").deque))
    monkeypatch.setattr(main, "_RL_MOTION_LATCH", {})
    # one instant for the whole test, past the end of every game the data set holds (it is made at the run's own time)
    now = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(minutes=5)
    monkeypatch.setattr(cp, "_cp_now", lambda: now)
    return live


@pytest.fixture
def full_buckets(monkeypatch):
    """What an earlier test file leaves behind in the same process: every rate bucket of every address already
    at its limit (stamps in the future, so none ages out). Set up BEFORE `held`."""
    import collections
    import time
    import main
    monkeypatch.setattr(main, "_RL_BUCKETS", collections.defaultdict(
        lambda: collections.deque([time.monotonic() + 3600.0] * 1000)))


def test_rv_each_tab_test_starts_with_rate_buckets_of_its_own(full_buckets, held, data):
    assert held.run(_tab("game", match_id=data.g1))[0] == 200


def _cases(data):
    return [("overview", {}, {}),
            ("cheats", {"days": "7"}, {"days": "7"}),
            ("findings", {"days": "30", "limit": "2"}, {"days": "30", "limit": "2"}),
            ("findings", {"days": "30", "cheat": cp.CHEAT_KEYS[0]}, {"days": "30", "cheat": cp.CHEAT_KEYS[0]}),
            ("players", {"days": "30", "limit": "5"}, {"days": "30", "limit": "5"}),
            ("player", {"steam_id": data.sa, "days": "30"}, {"id": data.sa, "days": "30"}),
            ("play", {"steam_id": data.sa, "days": "30"}, {"id": data.sa, "days": "30"}),
            ("game", {"match_id": data.g1}, {"match_id": data.g1})]


def test_each_tab_read_answers_the_direct_reads_body_byte_for_byte(held, data):
    seen = []
    for read, tab_q, page_q in _cases(data):
        st, body, raw = held.run(_tab(read, **tab_q))
        pst, pbody = held.run(cheat_page_direct.call(held.sm, read, S_ADMIN, **page_q))
        assert (st, pst) == (200, 200), (read, body, pbody)
        assert body == pbody, read
        import json
        assert raw == json.dumps(pbody, separators=(",", ":"), ensure_ascii=False).encode(), read
        seen.append(read)
    assert seen == ["overview", "cheats", "findings", "findings", "players", "player", "play", "game"]
    # the data set is not empty for the reads that name it (a body of empty lists proves less)
    _st, fi, _r = held.run(_tab("findings", days="30", limit="2"))
    assert len(fi["items"]) == 2 and fi["next_before"] is not None


def test_a_tab_game_read_and_player_read_each_write_one_row_by_the_admin(held, data):
    g0, p0 = len(held.run(_audits(held.sm, "game"))), len(held.run(_audits(held.sm, "player")))
    assert held.run(_tab("game", match_id=data.g1))[0] == 200
    games = held.run(_audits(held.sm, "game"))
    assert len(games) == g0 + 1 and (games[-1]["admin_steam_id"], games[-1]["mid"]) == (S_ADMIN, data.g1)
    assert held.run(_tab("player", steam_id=data.sa, days="30"))[0] == 200
    players = held.run(_audits(held.sm, "player"))
    assert len(players) == p0 + 1
    assert (players[-1]["admin_steam_id"], players[-1]["target_steam_id"]) == (S_ADMIN, data.sa)
    import json
    details = players[-1]["details"]
    asked = (json.loads(details) if isinstance(details, str) else details)["asked"]
    assert asked["id"] == data.sa and asked["days"] == 30
    assert "hmac_signature" not in asked and "admin_steam_id" not in asked
    assert len(held.run(_audits(held.sm, "game"))) == g0 + 1


def test_a_refused_signature_or_a_steam_id_off_the_roster_writes_no_row(held, data):
    g0 = len(held.run(_audits(held.sm, "game")))
    st, body, _r = held.run(_tab("game", action="cheat_tab_player", match_id=data.g1))
    assert (st, body["detail"]) == (403, "Bad admin signature")
    st, body, _r = held.run(_tab("game", steam=S_A, match_id=data.g1))
    assert (st, body["detail"]) == (403, "Not an admin")
    assert len(held.run(_audits(held.sm, "game"))) == g0
    assert held.run(_tab("game", match_id=data.g1))[0] == 200           # control: the same read, signed, passes
    assert len(held.run(_audits(held.sm, "game"))) == g0 + 1

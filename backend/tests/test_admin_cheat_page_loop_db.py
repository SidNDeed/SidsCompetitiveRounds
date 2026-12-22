"""The full game view leaves the api's one loop free (board R-281), over the
four real admin views and a real PostgreSQL 16: the answer is the one the same
view gives when all of it runs on the loop, and the decoding and the walking
run in a thread.

The set-up and the records are lane SV's (test_admin_cheat_page_rt_sv_g_db.py).
Rules, players and keys are MADE UP."""

import json
import os
import sys
import threading

import pytest
from fastapi.encoders import jsonable_encoder

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import admin_cheat_page as cp  # noqa: E402
import card_evidence  # noqa: E402
import card_measures  # noqa: E402
import combat_evidence  # noqa: E402
import combat_measures  # noqa: E402
import identity_clock_evidence  # noqa: E402
import identity_clock_measures  # noqa: E402
import review_measures  # noqa: E402
import seat_evidence  # noqa: E402
from test_admin_cheat_page_rt_sv_g_db import (  # noqa: E402,F401  (live: the module fixture)
    FULL, LANES, R_ONE, _find, _game, _get, live)

VIEW = {"seat": (seat_evidence, "admin_view"), "card": (card_evidence, "admin_view"),
        "combat": (combat_evidence, "admin_view"), "identity_clock": (identity_clock_evidence, "ice_admin_view")}
WALK = {"seat": (review_measures, "game_view"), "card": (card_measures, "card_view"),
        "combat": (combat_measures, "pair_view"), "identity_clock": (identity_clock_measures, "icm_pair_view")}


def _bytes(value):
    """`value` as an answer sends it (the encoder, then JSON), its keys in their own order."""
    return json.dumps(jsonable_encoder(value))


def _all_on_the_loop(live, s, mid, lane, key, unreadable):  # noqa: F811
    """The lane's view as the page made it before R-281: the view awaits the
    deadline's session itself and every step runs here, on the loop."""
    mod, name = VIEW[lane]
    rs = live.state["rules"][1]
    pair = tuple(sorted((str(s.lo), str(s.hi))))
    room = s._do("SELECT photon_room_id FROM matches", {})
    dedup = cp.view_finding_key(lane, key, *pair)

    async def go():
        async with live.sm() as db:
            vdb = cp._CpDeadlineDb(db, pair)
            vdb.lane = lane
            view = await getattr(mod, name)(vdb, stable_game_key=key,
                                            **({} if lane == "identity_clock" else {"rs": rs}))
            return cp._cp_asides(view, vdb.out, room, lane, vdb.order)
    n = len(live.stmts)
    view = live.run(go())
    view = cp.game_only_view(view, mid, room, {live.ids["slo"], live.ids["shi"]}, lane=lane, pair=pair,
                             finding_keys={(dedup, R_ONE)})
    view = dict(view, keys_total=1, keys_cut=False, records_unreadable=unreadable)
    return cp._loaded_views({lane: view}, rs.rev)[lane], live.stmts[n:]


@pytest.mark.parametrize("hi_payload,unreadable", [(None, 0), ('"words"', 1)], ids=["whole", "one-unreadable"])
@pytest.mark.parametrize("lane", LANES)
def test_the_answer_is_the_one_made_on_the_loop(live, lane, hi_payload, unreadable):  # noqa: F811
    s, mid, key = _game(live, lane, hi_payload=hi_payload)
    _find(s, mid, lane, key, R_ONE, '{"items": [{"ms": 4}]}')
    want, own = _all_on_the_loop(live, s, mid, lane, key, unreadable)
    n = len(live.stmts)
    got = _get(live, "game", match_id=mid, full="1")["views"][lane]
    sent = live.stmts[n:]
    # what is compared is a whole answer: both records and the finding
    (g,) = got["games"]
    recs = {r["seat_steam_id"]: r for r in g["records"]}
    assert recs[live.ids["slo"]]["record"] == FULL[lane]
    assert recs[live.ids["shi"]]["record"] == (FULL[lane] if hi_payload is None else "words")
    assert ("record_unreadable" in recs[live.ids["shi"]]) is (hi_payload is not None)
    assert [f["details"] for f in g["findings"]] == [{"items": [{"ms": 4}]}]
    assert json.dumps(got) == _bytes(want)
    # and the same statements, in the same order, one after the other
    assert len(own) >= 3 and own in [sent[i:i + len(own)] for i in range(len(sent))]


@pytest.mark.parametrize("lane", LANES)
def test_the_decoding_and_the_walking_leave_the_loops_thread(live, lane, monkeypatch):  # noqa: F811
    s, mid, key = _game(live, lane)
    _find(s, mid, lane, key, R_ONE, '{"items": [{"ms": 4}]}')
    seen, sent, inside = {}, set(), [False]

    def note(mod, name, always=False):
        real = getattr(mod, name)

        def noted(*a, **k):
            if inside[0] or always:
                seen.setdefault(name, set()).add(threading.get_ident())
            return real(*a, **k)
        monkeypatch.setattr(mod, name, noted)
    for name in ("_cp_decoded", "cp_record_fault", "_cp_asides", "game_only_view"):
        note(cp, name)
    note(cp, "_cp_view_finite", always=True)             # after lane_views, in _loaded_views
    note(*WALK[lane])
    real_views, real_execute = cp.lane_views, cp._CpDeadlineDb.execute

    async def views(*a, **k):
        inside[0] = True
        try:
            return await real_views(*a, **k)
        finally:
            inside[0] = False

    async def execute(self, *a, **k):
        sent.add(threading.get_ident())
        return await real_execute(self, *a, **k)
    monkeypatch.setattr(cp, "lane_views", views)
    monkeypatch.setattr(cp._CpDeadlineDb, "execute", execute)
    body = _get(live, "game", match_id=mid, full="1")
    assert "error" not in body["views"][lane] and len(body["views"][lane]["games"]) == 1
    here = threading.get_ident()                         # the loop runs in the test's own thread
    assert sent == {here}
    assert sorted(seen) == sorted(["_cp_decoded", "cp_record_fault", "_cp_asides", "game_only_view",
                                   "_cp_view_finite", WALK[lane][1]])
    assert [name for name, idents in seen.items() if here in idents] == []

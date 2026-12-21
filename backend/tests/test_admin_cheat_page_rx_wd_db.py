"""Round rx (WD7), the overview's plugin scan against a real PostgreSQL 16.

The case and the made-up data set are test_admin_cheat_page_db.py's (its `live` and `data`
fixtures, imported: this module gets its own case of them). The rule set loaded here is that
file's checks plus three made-up plugin checks of the same shape and one mixed check (a clock
measure OR a plugin list, showing the list). Rules, ids and levels are MADE UP; steam ids are
synthetic. Live cases FAIL rather than skip unless SEAT_EVIDENCE_TEST_PG_OPTOUT=1.

Each test named test_rx_<n>_... is the proof of the review's finding on line <n> of
codex-rx/rx.out (32, 33).
"""

import json
import pytest
from sqlalchemy import text

import admin_cheat_page as cp
import test_admin_cheat_page_db as base
from test_admin_cheat_page_db import _get

live, data = base.live, base.data        # that file's fixtures: this module gets its own case of them

R_PLUG2, R_PLUG3, R_MIX = "r0d0c0201", "r0d0c0202", "r0d0c0203"
OTHER = "com.example.madeup.other"


def _plug(rid):
    return base._Rule(id=rid, scope="identity", when=base._cmp("ic.seat.plug_names", "ne", 0),
                      show=[("seat", base._m("ic.seat.index")), ("plugins", base._m("ic.seat.plug_names"))])


MIX = base._Rule(id=R_MIX, scope="identity",
                 when=("any", [base._cmp("ic.seat.gclk_rate_ppm", "gt", 9),
                               base._cmp("ic.seat.plug_names", "ne", 0)]),
                 show=[("seat", base._m("ic.seat.index")), ("plugins", base._m("ic.seat.plug_names"))])


class _RS(base._RS):
    rules = base.RULES + [_plug(R_PLUG2), _plug(R_PLUG3), MIX]


def _add(live, data, rule, items):
    """A finding of `rule` on G1's identity key, computed in the same evaluation as the data set's own
    plugin finding (its computed_at): proof I accepts only a finding its game row's evaluation numbered."""
    async def go():
        async with live.sm() as db:
            r = await db.execute(text(
                "INSERT INTO seat_evidence_findings (scope, domain, dedup_key, rule_id, rules_rev, match_id, "
                "  details, computed_at, changed_at) "
                "SELECT 'game', 'seat', CAST(:dk AS varchar), CAST(:r AS varchar), CAST(:rev AS varchar), "
                "  CAST(:m AS uuid), CAST(:d AS jsonb), p.computed_at, p.changed_at FROM seat_evidence_findings p "
                " WHERE p.rule_id = CAST(:plug AS varchar) AND p.dedup_key = CAST(:dk AS varchar)"),
                {"dk": "identity %s|%s|%s" % (base.KEY1, data.a, data.b), "r": rule, "rev": base.REV,
                 "m": data.g1, "d": json.dumps({"items": items}), "plug": base.R_PLUG})
            assert r.rowcount == 1, r.rowcount
            await db.commit()
    live.run(go())


def _drop(live, rules):
    async def go():
        async with live.sm() as db:
            await db.execute(text("DELETE FROM seat_evidence_findings WHERE rule_id = ANY(CAST(:r AS varchar[]))"),
                             {"r": list(rules)})
            await db.commit()
    live.run(go())


@pytest.fixture
def loaded(live, data, monkeypatch):
    saved = live.state["rules"]
    live.state["rules"] = ("loaded", _RS(), None)
    try:
        yield
    finally:
        live.state["rules"] = saved
        _drop(live, (R_PLUG2, R_PLUG3, R_MIX))


def _plugins(live):
    st, ov = _get(live, "overview")
    assert st == 200, ov
    return {p["steam_id"]: p["names"] for p in ov["plugins"]}


def test_rx_32_newer_findings_with_no_foreign_name_do_not_fill_the_scan(live, data, loaded, monkeypatch):
    # two NEWER findings of plugin checks that store no foreign name: an empty list, and only the mod's own
    _add(live, data, R_PLUG2, [{"seat": 0, "plugins": []}])
    _add(live, data, R_PLUG3, [{"seat": 0, "plugins": [cp.MOD_PLUGIN_ID, cp.HARMONY_AUTO_PREFIX + "0a1b"]}])
    # control: with room in the scan, the older finding naming a foreign plugin is listed
    assert _plugins(live) == {data.sa: [base.MADE_UP]}
    # a scan of two rows: the two newer findings would fill it; the statement keeps only foreign names
    monkeypatch.setitem(cp.BOUNDS, "SITTING_SCAN", 2)
    assert _plugins(live) == {data.sa: [base.MADE_UP]}
    # and the statement itself returns no row of the two newer checks
    st, ov = _get(live, "overview")
    assert st == 200 and ov["plugins"][0]["games"] == 1


def test_rx_33_a_mixed_clock_or_plugin_check_storing_a_foreign_name_is_on_the_overview(live, data, loaded):
    _add(live, data, R_MIX, [{"seat": 0, "plugins": [OTHER]}])
    got = _plugins(live)
    assert set(got) == {data.sa} and OTHER in got[data.sa] and base.MADE_UP in got[data.sa]
    # as in the player's own view
    st, pa = _get(live, "player", id=data.sa)
    assert st == 200 and any(OTHER in p["names"] for p in pa["plugins"])


# -- WD7b ruling 2: a collector default is no data only when the stored records cannot tell it from a measurement --

def _seat_payload(sent):
    return {"blk_sent": [[1000 + i, 1, i] for i in range(sent)], "hit_recv": [], "blk_recv": [],
            "omit": {"blk_sent": 0, "blk_recv": 0}}


def test_rx_b2_a_seat_finding_reads_its_two_records_for_a_default(live, data):
    async def go(sql, args):
        async with live.sm() as db:
            await db.execute(text(sql), args)
            await db.commit()
    put = ("INSERT INTO seat_evidence (stable_game_key, attach_key, seat_player_id, other_player_id, "
           "  header_mod_version, payload, payload_sha256, received_at) "
           "VALUES ('cdbpair1', :r, :s, :o, '1.41.0', CAST(:p AS jsonb), 'made-up', now() - interval '1 hour')")
    for s, o in ((data.a, data.b), (data.b, data.a)):
        live.run(go(put, {"r": data.rooms["g1"], "s": s, "o": o, "p": json.dumps(_seat_payload(1))}))
    try:
        it = base.pair_pass(live, data, [{"b": 0}], key="cdbpair1")
        b = next(n for n in it["numbers"][0] if n["name"] == "b")
        assert (b["value"], b["state"]) == (0, "measured")
        # control: the data set's own seat key has one record (no stamps, no lists): the default is no data
        it = base.pair_pass(live, data, [{"b": 0}])
        b = next(n for n in it["numbers"][0] if n["name"] == "b")
        assert (b["value"], b["state"]) == (None, "no_data")
        # a record received after the finding was computed is not one its evaluation read
        live.run(go("UPDATE seat_evidence SET received_at = now() + interval '1 day' "
                    "WHERE stable_game_key = 'cdbpair1' AND seat_player_id = :s", {"s": data.b}))
        it = base.pair_pass(live, data, [{"b": 0}], key="cdbpair1")
        b = next(n for n in it["numbers"][0] if n["name"] == "b")
        assert (b["value"], b["state"]) == (None, "no_data")
    finally:
        live.run(go("DELETE FROM seat_evidence WHERE stable_game_key = 'cdbpair1'", {}))

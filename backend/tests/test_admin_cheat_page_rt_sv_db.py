"""Round rt, lane SV against a real PostgreSQL 16: the sitting base, stored
integers at every conversion limit, the order of a player's flags, and the
added counts in and outside the judged base (admin_cheat_page.py).

The set-up is lane C's (test_admin_cheat_page_fix_c.py), imported whole. Each
test named test_rt_<n>_... is the proof of the finding on line <n> of
codex-rt/rt.out. Rules, ids and levels are MADE UP; steam ids are synthetic
16-digit ids.
"""

import os
import sys
from datetime import timedelta

import pytest
from sqlalchemy import text

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import admin_cheat_page as cp  # noqa: E402
import cheat_page_direct  # noqa: E402
import test_admin_cheat_page_fix_c as fc  # noqa: E402
from test_admin_cheat_page_fix_c import (  # noqa: E402,F401  (live: the module fixture)
    R_COMBAT, R_NOTE, R_SIT, REV, S_ADMIN, Seed, _cheat_of, _docs, _get, live)


def _cursor(s):
    s._do("INSERT INTO review_cursor (name, rules_rev) VALUES ('sittings', :r)", {"r": REV})


def _taken_in(s, mid, at):
    """The sitting pass took the game in at `at` (review_seen.seen_at)."""
    s._do("INSERT INTO review_seen (match_id, created_at, seen_at) VALUES (:m, :t, :t)", {"m": mid, "t": at})


# -- T9: a game is in a sitting check's base only when a pass that examined it has run ------------------------

def _sit(live):
    ch = _get(live, "cheats")
    d = _docs(ch)[R_SIT]
    assert ch["games_judged_sitting"] == d["games_judged_this_rule_set"]
    return d["games_judged_this_rule_set"], d["games_fired"]


# rv (the judged base): test_rt_9_the_end_lag_passing_puts_no_game_in_the_sitting_base is retired; it tested the end lag through review_seen.seen_at and a sitting check's window applied to that base; receipts carry the rule's own window and population (test_sitting_receipts_rv_sv_db.py, test_sitting_receipts_tab_rv_sv_db.py)


# rv (the judged base): test_rt_9_a_game_taken_in_at_its_lag_is_in_the_base_control is retired; it tested the end lag through review_seen.seen_at and a sitting check's window applied to that base; receipts carry the rule's own window and population (test_sitting_receipts_rv_sv_db.py, test_sitting_receipts_tab_rv_sv_db.py)


# -- T11: the stored integers at every conversion limit ------------------------------------------------------

@pytest.mark.parametrize("limit", [0, 640, 4300, 65535])
def test_rt_11_every_read_answers_at_every_conversion_limit(live, limit):
    s = Seed(live)
    mid = s.match()
    s.progress("combat_games", mid, REV)
    s._do("INSERT INTO seat_evidence_findings (scope, domain, dedup_key, rule_id, rules_rev, match_id, details, "
          " computed_at, changed_at) VALUES ('game', 'combat', :dk, :r, :rev, :m, CAST(:d AS jsonb), :t, :t)",
          {"dk": "combat rtbig|%s|%s" % (s.lo, s.hi), "r": R_COMBAT, "rev": REV, "m": mid,
           "d": '{"items":[{"ms":%s}]}' % ("9" * 5000), "t": s.now})
    small = s.finding(R_COMBAT, mid, [{"ms": 7}])
    old = sys.get_int_max_str_digits()
    sys.set_int_max_str_digits(limit)
    try:
        for read, params in (("overview", {}), ("cheats", {}), ("findings", {}), ("players", {}),
                             ("player", {"id": live.ids["slo"]}), ("game", {"match_id": mid})):
            st, body = live.run(cheat_page_direct.call(live.sm, read, S_ADMIN, **params))
            assert st == 200, (read, limit, st, str(body)[:200])
            if read == "findings":
                assert [it["unreadable"] for it in body["items"]] == [False, False]
                assert body["items"][0]["id"] == small
        # the reads' statements are built when the module is loaded: the columns as a process started with this
        # limit builds them
        for digits in (3, 700, 5000):
            async def one(d='{"items":[{"ms":%s}]}' % ("9" * digits)):
                async with live.sm() as db:
                    return dict((await db.execute(text("SELECT %s FROM (SELECT CAST(:d AS jsonb) d) x"
                                                       % cp.details_cols("x.d")), {"d": d})).mappings().one())
            ms = cp.row_details(live.run(one()))["items"][0]["ms"]
            assert ms == (int("9" * digits) if limit == 0 or digits <= limit else float("inf")), (limit, digits)
    finally:
        sys.set_int_max_str_digits(old)


# -- T17: a player's flags of one time are in one order --------------------------------------------------------

def test_rt_17_flags_posted_at_one_time_are_ordered_by_id(live):
    s = Seed(live)
    steams = [live.ids["slo"], live.ids["shi"]]
    ids = [s.flag(s.match(), steams) for _ in range(8)]
    got = [f["id"] for f in _get(live, "player", id=live.ids["slo"], days="7")["flags"]]
    assert got == sorted(ids), got


# -- the added counts ------------------------------------------------------------------------------------------

def _io(d, name="findings"):
    return d[name], d[name + "_in_base"], d[name + "_outside_base"]


def test_rt_keys_findings_in_and_outside_the_base_and_games_judged_by_anything(live):
    s = Seed(live)
    g1, g2, g3, g4, _g5 = (s.match() for _ in range(5))
    s.progress("combat_games", g1, REV)
    s.progress("combat_games", g4, REV)
    s.finding(R_COMBAT, g1, [{"ms": 0}])                   # judged by its check's lane
    s.finding(R_COMBAT, g2, [{"ms": 0}])                   # on a game its lane did not judge
    _cursor(s)
    # rv (the judged base): the sitting check judged g3 = its receipt under the loaded revision
    s._do("INSERT INTO review_judged (rules_rev, rule_id, match_id) VALUES (:r, :i, CAST(:m AS uuid))",
          {"r": REV, "i": R_SIT, "m": g3})
    s.sitting(g3, True, s.ended.date())                    # judged by the sitting check alone
    ov = _get(live, "overview")
    assert [sum(d[k] for d in ov["days"]) for k in ("games_ended", "judged_any", "games_judged_all")] == [5, 2, 3]
    assert [sum(d[k] for d in ov["days"]) for k in ("findings", "findings_in_base", "findings_outside_base")] \
        == [3, 2, 1]
    ch = _get(live, "cheats")
    assert (ch["games_judged_any"], ch["games_judged_all"]) == (2, 3)
    docs = _docs(ch)
    assert _io(docs[R_COMBAT], "times_fired") == (2, 1, 1) and _io(docs[R_SIT], "times_fired") == (1, 1, 0)
    assert _io(docs[R_NOTE], "times_fired") == (None, None, None)
    for c in ch["cheats"]:
        mine = {d["rule_id"] for d in c["checks"]}
        assert c["games_judged_by_checks"] == 2 * (R_COMBAT in mine) + (R_SIT in mine), c["key"]
        assert _io(c) == (2 * (R_COMBAT in mine) + (R_SIT in mine),
                          (R_COMBAT in mine) + (R_SIT in mine), int(R_COMBAT in mine)), c["key"]
        assert c["games_fired"] <= c["games_judged_by_checks"]
    assert _cheat_of(ch, R_COMBAT)["games_judged_by_checks"] >= 2
    pl = _get(live, "player", id=live.ids["slo"])
    assert (pl["games_judged_any"], pl["games_judged_all"]) == (2, 3)
    assert (pl["findings_total"], pl["findings_in_base"], pl["findings_outside_base"]) == (3, 2, 1)
    by = [sum(c[k] for c in pl["by_cheat"]) for k in ("findings", "findings_in_base", "findings_outside_base")]
    assert by == [3, 2, 1], by
    row = {p["steam_id"]: p for p in _get(live, "players")["players"]}[live.ids["slo"]]
    assert _io(row) == (3, 2, 1), row


# rv (the judged base): test_rt_keys_a_sitting_checks_own_window_bounds_the_games_judged_by_anything is retired; it tested the end lag through review_seen.seen_at and a sitting check's window applied to that base; receipts carry the rule's own window and population (test_sitting_receipts_rv_sv_db.py, test_sitting_receipts_tab_rv_sv_db.py)


# -- the game read says whether its game is valid ---------------------------------------------------------------

def test_rt_34_the_game_read_says_whether_its_game_is_valid(live):
    s = Seed(live)
    good, bad = s.match(), s.match(invalid=True)
    s.finding(R_COMBAT, bad, [{"ms": 0}])
    assert _get(live, "game", match_id=good)["game"]["game_valid"] is True
    body = _get(live, "game", match_id=bad)                  # it still opens, with its findings
    assert body["game"]["game_valid"] is False and body["findings_total"] == 1
    s._do("UPDATE matches SET invalidated_at = NULL WHERE id = :m", {"m": bad})
    assert _get(live, "game", match_id=bad)["game"]["game_valid"] is True

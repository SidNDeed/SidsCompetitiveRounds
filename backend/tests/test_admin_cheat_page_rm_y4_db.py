"""Round rm, lane Y4 against a real PostgreSQL 16: the player view's flags,
the sitting base and the worker's end lag, stored integers too long to
convert, and the ranking's `more` (admin_cheat_page.py).

The set-up is lane C's (test_admin_cheat_page_fix_c.py), imported whole, as
test_admin_cheat_page_r2_W_db.py does. Each test named test_rm_<n>_... is the
proof of the finding on line <n> of codex-rm/rm.out. Rules, ids and levels are
MADE UP; steam ids are synthetic 16-digit ids.
"""

import json
import os
import sys
from datetime import timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import admin_cheat_page as cp  # noqa: E402
import cheat_page_direct  # noqa: E402
from test_admin_cheat_page_fix_c import (  # noqa: E402,F401  (live: the module fixture)
    R_COMBAT, R_SIT, REV, S_ADMIN, Seed, _docs, _get, live)


# -- R16: a flag on a game that is not ranked is in no window ----------------------------------------------

def test_rm_16_a_flag_on_a_casual_game_is_not_counted(live):
    s = Seed(live)
    steams = [live.ids["slo"], live.ids["shi"]]
    casual = s.match(ranked=False)
    good = s.match()
    f_casual, f_good = s.flag(casual, steams), s.flag(good, steams)
    pl = _get(live, "player", id=live.ids["slo"], days="7")
    assert pl["games_played"] == 1
    assert ({f["id"] for f in pl["flags"]}, pl["flags_total"]) == ({f_good}, 1), pl["flags"]
    assert f_casual not in {f["id"] for f in pl["flags"]}
    # control: the same game made ranked counts its flag
    s._do("UPDATE matches SET is_ranked = true WHERE id = :m", {"m": casual})
    pl = _get(live, "player", id=live.ids["slo"], days="7")
    assert (pl["games_played"], pl["flags_total"]) == (2, 2)


# -- R17: a game that ended inside the worker's end lag is in no sitting base -------------------------------

def test_rm_17_a_game_that_ended_a_second_ago_is_not_yet_in_the_sitting_base(live):
    s = Seed(live)
    fresh = s.match(ended=s.now - timedelta(seconds=1))
    old = s.match()
    s._do("INSERT INTO review_cursor (name, rules_rev) VALUES ('sittings', :r)", {"r": REV})
    # rv (the judged base): a pass writes no receipt for a game inside its end lag (the rule's population,
    # review_measures.POP_BASE, admits none), so only `old` has one
    receipt = ("INSERT INTO review_judged (rules_rev, rule_id, match_id) VALUES (:r, :i, CAST(:m AS uuid))")
    s._do(receipt, {"r": REV, "i": R_SIT, "m": old})
    s.sitting(fresh, True, (s.now - timedelta(seconds=1)).date())
    ch = _get(live, "cheats")
    d = _docs(ch)[R_SIT]
    assert ch["games_judged_sitting"] == 1, ch["games_judged_sitting"]
    assert (d["games_judged_this_rule_set"], d["games_fired"]) == (1, 0), d
    # control: the same game ended past the lag, and a later pass wrote its receipt: it is in the base, and
    # its finding fires there
    s._do("UPDATE matches SET ended_at = :e WHERE id = :m",
          {"e": s.now - timedelta(seconds=cp.sitting_lag_s() + 60), "m": fresh})
    s._do(receipt, {"r": REV, "i": R_SIT, "m": fresh})
    ch = _get(live, "cheats")
    d = _docs(ch)[R_SIT]
    assert ch["games_judged_sitting"] == 2 and (d["games_judged_this_rule_set"], d["games_fired"]) == (2, 1), d


def test_rm_17_the_lag_is_the_workers_own_constant():
    import seat_evidence as se
    import review_measures as rm
    assert cp.sitting_lag_s() == se.READY_LAG_S == rm.CONTRACT_BOUNDS["ready_lag_s"] == 120


# -- R18: a stored integer too long to convert: every read still answers -----------------------------------

def _big_finding(s, mid, digits):
    s.n += 1
    text = '{"items":[{"ms":%s}]}' % ("9" * digits)
    return int(s._do(
        "INSERT INTO seat_evidence_findings (scope, domain, dedup_key, rule_id, rules_rev, match_id, "
        " details, computed_at, changed_at) "
        "VALUES ('game', 'combat', :dk, :r, :rev, :m, CAST(:d AS jsonb), :t, :t) RETURNING id",
        {"dk": "combat rmy4big%d|%s|%s" % (s.n, s.lo, s.hi), "r": R_COMBAT, "rev": REV, "m": mid, "d": text,
         "t": s.now}))


def test_rm_18_an_overlong_stored_integer_is_shown_as_unknown_on_every_read(live):
    s = Seed(live)
    mid = s.match()
    s.progress("combat_games", mid, REV)
    fid = _big_finding(s, mid, 5000)
    small = s.finding(R_COMBAT, mid, [{"ms": 7}])
    items = {it["id"]: it for it in _get(live, "findings")["items"]}
    assert ("9" * 60) not in json.dumps(items[fid]) and items[fid]["unreadable"] is False, items[fid]
    assert "7" in json.dumps(items[small]["numbers"])                     # control: an ordinary number shows
    for read, params in (("overview", {}), ("cheats", {}), ("players", {}), ("player", {"id": live.ids["slo"]}),
                         ("game", {"match_id": mid})):
        st, body = live.run(cheat_page_direct.call(live.sm, read, S_ADMIN, **params))
        assert st == 200, (read, st, body)


def test_rm_18_a_long_integer_the_process_converts_is_unchanged_control(live):
    s = Seed(live)
    mid = s.match()
    fid = _big_finding(s, mid, 300)
    items = {it["id"]: it for it in _get(live, "findings")["items"]}
    assert items[fid]["unreadable"] is False


# -- R19, rt T12 and T26: what the ranking knows (`more`, `players_total`) and that its scan was cut ---------

def test_rm_19_a_cut_scan_says_so_and_more_counts_only_players_the_scan_found(live):
    s = Seed(live)
    mp = __import__("pytest").MonkeyPatch()
    try:
        mp.setitem(cp.BOUNDS, "SITTING_SCAN", 2)
        older = s.match(p1=live.ids["c"], p2=live.ids["lo"])
        s.finding(R_COMBAT, older, [{"ms": 0}])                        # the oldest id: past the scan
        for _ in range(2):
            s.finding(R_COMBAT, s.match(), [{"ms": 0}])
        def ask(limit):
            b = _get(live, "players", limit=limit)
            return len(b["players"]), b["players_total"], b["more"], b["scan_capped"]
        # the scan was cut and found two players, both listed: there MAY be another, none is known
        assert ask("2") == (2, 2, False, True)
        # both facts at once: the list leaves out one the scan found, and the scan was cut
        assert ask("1") == (1, 2, True, True)
        # control: a scan that reaches every finding knows the third player
        mp.setitem(cp.BOUNDS, "SITTING_SCAN", 10)
        assert ask("2") == (2, 3, True, False)
        assert ask("3") == (3, 3, False, False)
        # control: exactly SITTING_SCAN findings is no cut
        mp.setitem(cp.BOUNDS, "SITTING_SCAN", 3)
        assert _get(live, "players", limit="3")["scan_capped"] is False
    finally:
        mp.undo()

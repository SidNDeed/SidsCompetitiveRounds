"""ORDER-R2 lane W against a real PostgreSQL 16: windows, flags, players, the
cursor (admin_cheat_page.py).

The set-up is lane C's (test_admin_cheat_page_fix_c.py), imported whole: the
combat lane's case schema, SEAT_EVIDENCE_TEST_PG_DSN with its opt-out (live
cases FAIL rather than skip unless SEAT_EVIDENCE_TEST_PG_OPTOUT=1), requests
through `main.app` with a page token, `loaded_rules` patched to a made-up rule
set. Each test empties the tables it seeds first (Seed). Rules, ids and levels
are MADE UP; steam ids are synthetic 16-digit ids.

Each test named test_r2_<n>_... is the proof of the finding on line <n> of
codex-r2/r2.out; test_z5_i_... is builder Z5's item i as ORDER-R2 rules it.
"""

import os
import sys
from datetime import timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import admin_cheat_page as cp  # noqa: E402,F401
from test_admin_cheat_page_fix_c import (  # noqa: E402,F401  (live: the module fixture)
    R_COMBAT, REV, Seed, _docs, _get, live)


# -- R2 28: every window is closed at both ends -------------------------------------------------------

def test_r2_28_a_game_that_ends_after_now_is_in_no_window(live):
    s = Seed(live)
    later = s.match(ended=s.now + timedelta(days=1))
    good = s.match()
    for mid in (later, good):
        s.progress("combat_games", mid, REV)
        s.finding(R_COMBAT, mid, [{"ms": 0}])
    ch = _get(live, "cheats")
    d = _docs(ch)[R_COMBAT]
    assert (ch["games_ended"], d["games_judged_this_rule_set"], d["times_fired"], d["games_fired"]) == (1, 1, 1, 1)
    assert sum(d["daily"]) == 1
    ov = _get(live, "overview")
    assert (ov["coverage"]["30"]["games"], ov["coverage"]["7"]["games"]) == (1, 1)
    assert (sum(x["games_ended"] for x in ov["days"]), ov["findings_in_window"]) == (1, 1)
    assert [it["game"]["match_id"] for it in _get(live, "findings")["items"]] == [good]
    pl = _get(live, "player", id=live.ids["slo"])
    assert (pl["games_played"], pl["findings_total"]) == (1, 1)
    row = {p["steam_id"]: p for p in _get(live, "players")["players"]}[live.ids["slo"]]
    assert (row["games_played"], row["findings"]) == (1, 1)
    # control: the same game ended an hour ago is in every window
    s._do("UPDATE matches SET ended_at = :e WHERE id = :m", {"e": s.now - timedelta(hours=1), "m": later})
    ch = _get(live, "cheats")
    assert (ch["games_ended"], _docs(ch)[R_COMBAT]["games_fired"]) == (2, 2)
    assert _get(live, "player", id=live.ids["slo"])["games_played"] == 2


# -- R2 27: the player view has one clock --------------------------------------------------------------

def test_r2_27_a_flag_counts_by_its_games_end_time_and_says_when_the_game_is_invalid(live):
    s = Seed(live)
    steams = [live.ids["slo"], live.ids["shi"]]
    old = s.match(ended=s.now - timedelta(days=400))          # flag posted now, game a year old
    later = s.match(ended=s.now + timedelta(days=1))
    bad = s.match(invalid=True)                               # ended in the window, made invalid later
    good = s.match()
    f_old, f_later, f_bad, f_good = (s.flag(m, steams) for m in (old, later, bad, good))
    pl = _get(live, "player", id=live.ids["slo"], days="2")
    assert {f["id"]: f["game_valid"] for f in pl["flags"]} == {f_bad: False, f_good: True}
    assert (pl["flags_total"], pl["flags_on_invalid_games"], pl["games_played"]) == (2, 1, 1)
    assert f_old not in {f["id"] for f in pl["flags"]} and f_later not in {f["id"] for f in pl["flags"]}
    # control: the year-old game inside a window that reaches it counts its flag
    s._do("UPDATE matches SET ended_at = :e WHERE id = :m", {"e": s.now - timedelta(days=20), "m": old})
    pl = _get(live, "player", id=live.ids["slo"], days="30")
    assert (pl["flags_total"], pl["flags_on_invalid_games"]) == (3, 1)


# -- R2 37: a finding counts once for a player in /players ---------------------------------------------

def test_r2_37_a_game_with_one_player_on_both_sides_counts_its_finding_once(live):
    s = Seed(live)
    lo = live.ids["lo"]
    same = s.match(p1=lo, p2=lo)
    fid = s.finding(R_COMBAT, same, [{"ms": 0}])
    row = {p["steam_id"]: p for p in _get(live, "players")["players"]}[live.ids["slo"]]
    pl = _get(live, "player", id=live.ids["slo"])
    assert (row["games_played"], row["games_with_finding"], row["findings"]) == (1, 1, 1)
    assert (pl["findings_total"], [it["id"] for it in pl["findings"]]) == (1, [fid])
    # control: a second finding on that game counts as a second finding
    s.finding(R_COMBAT, same, [{"ms": 1}])
    row = {p["steam_id"]: p for p in _get(live, "players")["players"]}[live.ids["slo"]]
    assert (row["games_with_finding"], row["findings"]) == (1, 2)


# -- R2 44: the findings cursor reaches every BIGSERIAL id ----------------------------------------------

def test_r2_44_a_finding_with_an_id_past_two_to_the_62_is_reached_by_findings(live):
    s = Seed(live)
    g = s.match()
    low = s.finding(R_COMBAT, g, [{"ms": 0}])
    big = 4611686018427387904
    s._do("INSERT INTO seat_evidence_findings (id, scope, domain, dedup_key, rule_id, rules_rev, match_id, "
          " details, computed_at, changed_at) VALUES (:i, 'game', 'combat', :dk, :r, :rev, :m, "
          " CAST('{\"items\": [{\"ms\": 0}]}' AS jsonb), :t, :t)",
          {"i": big, "dk": "combat r2wbig|%s|%s" % (s.lo, s.hi), "r": R_COMBAT, "rev": REV, "m": g, "t": s.now})
    assert [it["id"] for it in _get(live, "findings")["items"]] == [big, low]
    assert [it["id"] for it in _get(live, "findings", before="9223372036854775807")["items"]] == [big, low]
    # control: a before still cuts the list below it
    assert [it["id"] for it in _get(live, "findings", before=str(big))["items"]] == [low]
    page = _get(live, "findings", limit="1")
    assert ([it["id"] for it in page["items"]], page["next_before"]) == ([big], big)


# -- R2 45: the ranking says when it was cut at its limit --------------------------------------------

def test_r2_45_the_ranking_says_more_when_eligible_players_pass_the_limit(live):
    s = Seed(live)
    s.finding(R_COMBAT, s.match(), [{"ms": 0}])            # names nobody: both players are eligible
    one = _get(live, "players", limit="1")
    assert (len(one["players"]), one["more"], one["scan_capped"]) == (1, True, False)
    two = _get(live, "players", limit="2")
    assert (len(two["players"]), two["more"]) == (2, False)

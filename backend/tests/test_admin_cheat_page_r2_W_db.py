"""ORDER-R2 lane W against a real PostgreSQL 16: windows, flags, players, the
cursor (admin_cheat_page.py).

The set-up is lane C's (test_admin_cheat_page_fix_c.py), imported whole: the
combat lane's case schema, SEAT_EVIDENCE_TEST_PG_DSN with its opt-out (live
cases FAIL rather than skip unless SEAT_EVIDENCE_TEST_PG_OPTOUT=1), each read
called as the tab's door calls it (cheat_page_direct), `loaded_rules` patched
to a made-up rule set. Each test empties the tables it seeds first (Seed). Rules, ids and levels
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


def test_the_overviews_windows_each_count_their_own_games(live):
    """`coverage`: "1" is today from its first moment, as a read's days=1 is; "7" and "30" count back from today."""
    s = Seed(live)
    midnight = s.now.replace(hour=0, minute=0, second=0)
    for name, ended, records in (("today", midnight, 2), ("yesterday", midnight - timedelta(seconds=1), 0),
                                 ("three", midnight - timedelta(days=3), 1),
                                 ("twenty", midnight - timedelta(days=20), 1)):
        room = "windowroom_" + name
        mid = s.match(ended=ended, room=room)
        for seat, other in ((s.lo, s.hi), (s.hi, s.lo))[:records]:
            s.ident(name, room, seat, other)
        if name != "yesterday":
            s.ident_game(name, mid, records)
    n0 = len(live.stmts)
    cov = _get(live, "overview")["coverage"]
    assert {k: (c["games"], c["judged_any"], c["lanes"]["identity_clock"]) for k, c in cov.items()} == {
        "1": (1, 1, {"one": 1, "both": 1, "judged": 1}),
        "7": (3, 2, {"one": 2, "both": 1, "judged": 2}),
        "30": (4, 3, {"one": 3, "both": 1, "judged": 3})}
    assert set(cov["1"]) == set(cov["30"]) and set(cov["1"]["lanes"]) == set(cp.LANES)
    # the three windows are one statement
    assert sum("games_recent" in q or "games_today" in q for q in live.stmts[n0:]) == 1


# -- R2 27: the player view has one clock --------------------------------------------------------------

def test_r2_27_a_flag_counts_by_its_games_end_time_and_says_when_the_game_is_invalid(live):
    s = Seed(live)
    steams = [live.ids["slo"], live.ids["shi"]]
    old = s.match(ended=s.now - timedelta(days=400))          # flag posted now, game a year old
    later = s.match(ended=s.now + timedelta(days=1))
    bad = s.match(invalid=True)                               # ended in the window, made invalid later
    good = s.match()
    f_old, f_later, f_bad, f_good = (s.flag(m, steams) for m in (old, later, bad, good))
    pl = _get(live, "player", id=live.ids["slo"], days="7")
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


# -- R2 29 and Z5-i: a check's base is the games that check examines ---------------------------------

import contextlib  # noqa: E402

import cp_active  # noqa: E402
import test_admin_cheat_page_fix_c as fc  # noqa: E402

R_SIT1, R_SIT30 = "r0cfc0601", "r0cfc0630"


def _sit_rule(rid, days):
    # a loaded sitting rule always carries window_days (review_rules refuses one without it)
    return fc._Rule(id=rid, scope="sitting", show=[("r", "rate"), ("o", "own_rate")],
                    sitting=cp_active.sit_spec(days=days))


class _WindowRS(fc._RS):
    rules = fc.RULES + [_sit_rule(R_SIT1, 1), _sit_rule(R_SIT30, 30)]


@contextlib.contextmanager
def _rules(live, rs):
    saved = live.state["rules"]
    live.state["rules"] = ("loaded", rs, None)
    try:
        yield
    finally:
        live.state["rules"] = saved


def _sit_finding(s, rule, mid, day):
    return s.finding(rule, mid, [{"subject_is_lo": True, "r": 0.6, "o": 0.3}], scope="sitting", domain="seat",
                     dedup="%s|%s|%s" % (s.lo, s.hi, day))


def test_r2_29_a_sitting_checks_base_and_games_fired_stay_inside_its_own_window(live):
    s = Seed(live)
    recent, old = s.match(), s.match(ended=s.now - timedelta(days=20))
    old_day = (s.now - timedelta(days=20)).date().isoformat()
    _sit_finding(s, R_SIT1, old, old_day)       # outside the one-day rule's window
    _sit_finding(s, R_SIT30, old, old_day)
    with _rules(live, _WindowRS()):
        ch = _get(live, "cheats", days="30")
        pl = _get(live, "player", id=live.ids["slo"], days="30")
        row = {p["steam_id"]: p for p in _get(live, "players", days="30")["players"]}[live.ids["slo"]]
    d = _docs(ch)
    one, thirty = d[R_SIT1], d[R_SIT30]
    # the games EVERY sitting rule covers: only
    # `recent`, the one-day rule's window admitting no game twenty days old
    assert ch["games_judged_sitting"] == 1
    assert (one["games_judged"], one["games_judged_this_rule_set"], one["times_fired"], one["games_fired"]) == \
        (1, 1, 1, 0)
    assert (thirty["games_judged"], thirty["games_judged_this_rule_set"], thirty["times_fired"],
            thirty["games_fired"]) == (2, 2, 1, 1)
    assert (one["rate_pct"], thirty["rate_pct"]) == (0.0, 50.0)
    # the player tabs read the same base: the one-day rule's finding counts no game
    checks = {c["rule_id"]: c["games"] for c in row["by_check"]}
    assert checks == {R_SIT1: 0, R_SIT30: 1}
    cheat = fc._cheat_of(ch, R_SIT30)["key"]
    by = {c["key"]: c for c in pl["by_cheat"]}
    assert (by[cheat]["findings"], by[cheat]["games"], row["by_cheat"][cheat]) == (2, 1, 1)


def test_z5_i_player_and_players_count_a_cheats_games_only_inside_its_checks_bases(live):
    s = Seed(live)
    g_in, g_out = s.match(), s.match()
    s.progress("combat_games", g_in, REV)                     # g_out: no combat pass judged it
    for mid in (g_in, g_out):
        s.finding(R_COMBAT, mid, [{"ms": 0}])
    sit_out = s.match(ended=s.now - timedelta(days=1, hours=2))
    s.not_covered()                                           # sit_out: the check's own conditions do not admit it
    sit_in = s.match()
    s.sitting(sit_in, True, s.ended.date().isoformat())       # names lo (proof S)
    s.sitting(sit_out, True, (s.now - timedelta(days=1, hours=2)).date().isoformat())
    ch = _get(live, "cheats")
    pl = _get(live, "player", id=live.ids["slo"])
    row = {p["steam_id"]: p for p in _get(live, "players")["players"]}[live.ids["slo"]]
    d = _docs(ch)
    assert (d[R_COMBAT]["games_fired"], d[fc.R_SIT]["games_fired"]) == (1, 1)
    want = {}
    for rid in (R_COMBAT, fc.R_SIT):
        k = fc._cheat_of(ch, rid)["key"]
        want[k] = want.get(k, 0) + 1
    by = {c["key"]: c for c in pl["by_cheat"]}
    for c in ch["cheats"]:
        k = c["key"]
        # one data set, three tabs: the player's games of a cheat are the cheat's games here
        assert by[k]["games"] == row["by_cheat"].get(k, 0) == c["games_fired"] == want.get(k, 0), k
        assert by[k]["games_named"] + by[k]["games_source"] + by[k]["games_unnamed"] == by[k]["games"], k
    assert sum(by[k]["findings"] for k in want) == 4             # every finding still counts as a finding
    assert {c["rule_id"]: c["games"] for c in row["by_check"]} == {fc.R_SIT: 1}
    # control: once the combat pass judges g_out, it counts on all three tabs
    s.progress("combat_games", g_out, REV)
    k = fc._cheat_of(ch, R_COMBAT)["key"]
    pl = _get(live, "player", id=live.ids["slo"])
    row = {p["steam_id"]: p for p in _get(live, "players")["players"]}[live.ids["slo"]]
    assert {c["key"]: c["games"] for c in pl["by_cheat"]}[k] == row["by_cheat"][k] == want[k] + 1

"""A sitting check's covered games against a real PostgreSQL 16: the games of the window that meet the rule's OWN
conditions now, read by the page itself (admin_cheat_page.sitting_games_sql); no pass has run in these cases. The
set-up is lane C's (test_admin_cheat_page_fix_c.py), imported whole. Rules and ids are MADE UP."""
import contextlib
import os
import sys
from datetime import timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import cp_active  # noqa: E402
import review_measures as rm  # noqa: E402
import test_admin_cheat_page_fix_c as fc  # noqa: E402
from test_admin_cheat_page_fix_c import (  # noqa: E402,F401  (live: the module fixture)
    R_COMBAT, REV, Seed, _docs, _get, live)

R_ALL, R_SERIES, R_BIN, R_STEP, R_NEW = "r0sb00001", "r0sb00002", "r0sb00003", "r0sb00004", "r0sb00005"


def _rule(rid, spec):
    return fc._Rule(id=rid, scope="sitting", show=[("r", "rate"), ("o", "own_rate")], sitting=spec)


def _spec(op, **args):
    """A made-up specification of another operator: every argument of its entry, 1 where the test names none."""
    entry = rm.REGISTRY["sitting." + op]
    full = dict({n: 1 for n, _k in entry.args}, filters=[], window_days=30, **args)
    names = [full[n] for n, k in entry.args if k in ("side", "row", "reporter")]
    return entry, full, {n: rm.REGISTRY[n] for n in names}


BIN = _spec("binomial_vs_own", successes="side.shots_hit", trials="side.shots_fired", stratify="side.opponent_ping_avg",
            edges=[3], strata_label="made_up")
STEP = _spec("step_ratio", num="reporter.observed_batches", den="row.duration_s", min_den=60)
UNWRITTEN = (rm.Entry("sitting", "sitting.made_up", args=()), {"filters": [], "window_days": 30}, {})


@contextlib.contextmanager
def _rules(live, *rules):
    class _RS(fc._RS):
        pass
    _RS.rules = [r for r in fc.RULES if r.scope != "sitting"] + list(rules)
    saved = live.state["rules"]
    live.state["rules"] = ("loaded", _RS(), None)
    try:
        yield
    finally:
        live.state["rules"] = saved


def _covered(live, rid):
    d = _docs(_get(live, "cheats"))[rid]
    assert d["games_judged"] == d["games_judged_this_rule_set"]
    return d["games_judged"], d["games_fired"]


def _finding(s, rid, mid):
    s.finding(rid, mid, [{"subject_is_lo": True, "r": 0.6, "o": 0.3}], scope="sitting", domain="seat",
              dedup="%s|%s|%s" % (s.lo, s.hi, s.n))


def test_the_window_the_end_lag_and_a_correction_decide_with_no_pass_run(live):
    s = Seed(live)
    a, b = s.match(), s.match()
    s.match(ended=s.now - timedelta(seconds=1))                        # inside the end lag
    s.match(ranked=False)
    _finding(s, R_ALL, a), _finding(s, R_ALL, b)
    with _rules(live, _rule(R_ALL, cp_active.sit_spec(days=1))):
        assert _covered(live, R_ALL) == (2, 2)
        s._do("UPDATE matches SET invalidated_at = now() WHERE id = :m", {"m": a})   # corrected after its finding
        assert _covered(live, R_ALL) == (1, 1)
        s._do("UPDATE matches SET ended_at = :t WHERE id = :m", {"t": s.now - timedelta(days=2), "m": b})
        assert _covered(live, R_ALL) == (0, 0)                         # inside the page's 7 days, not the rule's one


def test_a_series_filter_admits_a_game_once_its_series_is_complete(live):
    import test_title_ladder_hooks_live as lh
    s = Seed(live)
    mid = s.match()
    s.match()                                                          # of no series

    async def series():
        async with live.sm() as db:
            row = await lh._insert(db, "ranked_series", {"player1_id": s.lo, "player2_id": s.hi, "status": "active"})
            await db.commit()
            return str(row["id"])
    s._do("UPDATE matches SET series_id = :x WHERE id = :m", {"x": live.run(series()), "m": mid})
    with _rules(live, _rule(R_SERIES, cp_active.sit_spec(["pop.completed_series"])), _rule(R_ALL, cp_active.sit_spec())):
        assert (_covered(live, R_SERIES), _covered(live, R_ALL)) == ((0, 0), (2, 0))
        assert _get(live, "cheats")["games_judged_sitting"] == 0       # no game BOTH checks cover
        s._do("UPDATE ranked_series SET status = 'completed'", {})
        assert _covered(live, R_SERIES) == (1, 0)
        assert _get(live, "cheats")["games_judged_sitting"] == 1


def test_an_operators_own_test_of_a_game_decides(live):
    s = Seed(live)
    good, bad = s.match(), s.match()
    s._do("UPDATE matches SET p1_bullets_fired = 10, p1_bullets_hit = 4, p1_obs_batches = 30, p2_obs_batches = 30, "
          " match_duration = 100 WHERE id = :m", {"m": good})
    s._do("UPDATE matches SET p1_bullets_fired = 10, p1_bullets_hit = 11, p2_bullets_fired = 0, p1_obs_batches = 30, "
          " p2_obs_batches = 30, match_duration = 59 WHERE id = :m", {"m": bad})
    with _rules(live, _rule(R_BIN, BIN), _rule(R_STEP, STEP)):
        assert (_covered(live, R_BIN), _covered(live, R_STEP)) == ((1, 0), (1, 0))
        s._do("UPDATE matches SET p1_bullets_hit = 10, match_duration = 60 WHERE id = :m", {"m": bad})
        assert (_covered(live, R_BIN), _covered(live, R_STEP)) == ((2, 0), (2, 0))


def test_a_step_rules_argument_wider_than_an_int_covers_no_game_and_every_read_answers(live):
    s = Seed(live)
    mid = s.match()
    s._do("UPDATE matches SET p1_obs_batches = 30, p2_obs_batches = 30, match_duration = 100 WHERE id = :m", {"m": mid})
    wide = _spec("step_ratio", num="reporter.observed_batches", den="row.duration_s", min_den=2 ** 31)
    with _rules(live, _rule(R_STEP, wide)):
        assert _covered(live, R_STEP) == (0, 0)
        for read, params in (("overview", {}), ("players", {}), ("player", {"id": live.ids["slo"]})):
            _get(live, read, **params)


def test_a_notes_finding_is_in_the_base_when_the_check_covers_its_game_and_fires_no_game(live):
    s = Seed(live)
    good, outside = s.match(), s.match()
    _finding(s, R_ALL, good), _finding(s, R_ALL, outside)
    s._do("UPDATE matches SET ended_at = :t WHERE id = :m", {"t": s.now - timedelta(days=2), "m": outside})
    note = _rule(R_ALL, cp_active.sit_spec(days=1))
    note.effect = "note"

    def io(d, name="findings"):
        return d[name], d[name + "_in_base"], d[name + "_outside_base"]
    with _rules(live, note):
        ch = _get(live, "cheats")
        d = _docs(ch)[R_ALL]
        assert (d["games_judged"], d["times_fired"], d["games_fired"], d["rate_pct"], d["times_fired_in_base"]) == \
            (1, None, None, None, None)
        (c,) = [c for c in ch["cheats"] if any(x["rule_id"] == R_ALL for x in c["checks"])]
        assert io(c) == (2, 1, 1) and c["games_fired"] == 0
        days = _get(live, "overview")["days"]
        assert (sum(x["findings_in_base"] for x in days), sum(x["findings_outside_base"] for x in days)) == (1, 1)
        pl = _get(live, "player", id=live.ids["slo"])
        assert (pl["findings_in_base"], pl["findings_outside_base"]) == (1, 1)
        assert sum(x["games"] for x in pl["by_cheat"]) == 0
        row = {p["steam_id"]: p for p in _get(live, "players")["players"]}[live.ids["slo"]]
        assert io(row) == (2, 1, 1) and set(row["by_cheat"].values()) == {0}


def test_a_check_whose_games_cannot_be_read_counts_null_and_the_answer_goes_out(live):
    s = Seed(live)
    mid = s.match()
    s.progress("combat_games", mid, REV)
    _finding(s, R_NEW, mid)
    with _rules(live, _rule(R_NEW, UNWRITTEN), _rule(R_ALL, cp_active.sit_spec())):
        docs = _docs(_get(live, "cheats"))
        d = docs[R_NEW]
        assert [d[k] for k in ("games_judged", "games_judged_this_rule_set", "games_fired", "rate_pct",
                               "times_fired_in_base", "times_fired_outside_base")] == [None] * 6
        assert d["times_fired"] == 1
        assert (docs[R_NEW]["base_kind"], docs[R_ALL]["base_kind"], docs[R_COMBAT]["base_kind"]) == \
            ("conditions", "conditions", "finished")
        assert _covered(live, R_ALL) == (1, 0)
        for read, params in (("overview", {}), ("players", {}), ("player", {"id": live.ids["slo"]})):
            _get(live, read, **params)


def test_the_player_view_covers_the_players_own_games(live):
    s = Seed(live)
    s.match()
    s.match(p1=live.ids["c"])                                          # c against hi: not lo's game
    with _rules(live, _rule(R_ALL, cp_active.sit_spec())):
        assert _covered(live, R_ALL) == (2, 0)
        assert _get(live, "player", id=live.ids["slo"])["games_judged_all"] == 1
        assert _get(live, "player", id=live.ids["shi"])["games_judged_all"] == 2

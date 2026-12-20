"""ORDER-R2 lane W2 against a real PostgreSQL 16: a sitting check's base and
games_fired are counted inside the rule's own POPULATION, its filters
included (finding 29 of codex-r2/r2.out, the part lane W left open).

The set-up is lane C's (test_admin_cheat_page_fix_c.py), imported whole, as
lane W's file does: SEAT_EVIDENCE_TEST_PG_DSN with its opt-out (live cases
FAIL rather than skip unless SEAT_EVIDENCE_TEST_PG_OPTOUT=1), each read called
as the tab's door calls it (cheat_page_direct), `loaded_rules` patched to a
made-up rule set.
Rules and ids are MADE UP.
"""

import contextlib
import os
import sys
import uuid
from datetime import timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import admin_cheat_page as cp  # noqa: E402,F401
import review_measures as rm  # noqa: E402
import test_admin_cheat_page_fix_c as fc  # noqa: E402
from test_admin_cheat_page_fix_c import (  # noqa: E402,F401  (live: the module fixture)
    REV, Seed, _docs, _get, live)

_RATE = rm.Entry("sitting", "sitting.rate_vs_own", args=(("num", "side"), ("den", "side")))
R_CTRL, R_CS, R_RP = "r0w2c0000", "r0w2c0001", "r0w2c0002"


def _rule(rid, filters):
    # a loaded rate_vs_own rule always carries `filters` and window_days (review_rules)
    return fc._Rule(id=rid, scope="sitting", show=[("r", "rate"), ("o", "own_rate")],
                    sitting=(_RATE, {"num": "side.shots_hit", "den": "side.shots_fired",
                                     "filters": list(filters), "window_days": 30}, {}))


RULES = {R_CTRL: _rule(R_CTRL, []),
         R_CS: _rule(R_CS, ["pop.completed_series"]),
         R_RP: _rule(R_RP, ["pop.reporter_is_player"])}


def _rs(rid):
    class _OneRS(fc._RS):
        rules = fc.RULES + [RULES[rid]]
    return _OneRS()


@contextlib.contextmanager
def _rules(live, rs):
    saved = live.state["rules"]
    live.state["rules"] = ("loaded", rs, None)
    try:
        yield
    finally:
        live.state["rules"] = saved


def _series(s, status, invalid=False, completed_at=None):
    import test_title_ladder_hooks_live as lh

    async def go():
        async with s.live.sm() as db:
            sid = uuid.uuid4()
            row = {"id": sid, "player1_id": s.lo, "player2_id": s.hi, "status": status, "created_at": s.now}
            if completed_at is not None:
                # a completed series records when it completed (ru U2 reads it)
                row["completed_at"] = completed_at
            if invalid:
                # only when meant: _insert writes NOW() for a value given as None
                row["invalidated_at"] = s.now
            await lh._insert(db, "ranked_series", row)
            await db.commit()
            return str(sid)
    return s.live.run(go())


def test_r2_29_w2_a_sitting_checks_base_and_games_fired_stay_inside_its_population_filters(live):
    s = Seed(live)
    games = {}
    # name -> (series status or None, series invalidated, reporter is a player of the game)
    shapes = {"in": ("completed", False, True),        # passes both filters
              "no_series": (None, False, True),        # outside pop.completed_series (no series row)
              "active": ("active", False, True),       # outside pop.completed_series (series not completed)
              "void": ("completed", True, True),       # outside pop.completed_series (series invalidated)
              "third_reporter": ("completed", False, False)}   # outside pop.reporter_is_player
    for i, (name, (status, inv, rep_player)) in enumerate(sorted(shapes.items())):
        ended = s.now - timedelta(days=i, hours=2)
        mid = s.match(ended=ended)
        sets = ["reported_by = :r"]
        binds = {"m": mid, "r": s.lo if rep_player else live.ids["c"]}
        if status:
            sets.append("series_id = :sid")
            binds["sid"] = _series(s, status, inv, completed_at=s.now if status == "completed" else None)
        s._do("UPDATE matches SET %s WHERE id = :m" % ", ".join(sets), binds)
        games[name] = (mid, ended.date().isoformat())
    s._do("INSERT INTO review_cursor (name, rules_rev) VALUES ('sittings', :r)", {"r": REV})
    for mid, day in games.values():
        # ru U1 U2: seen_at is the pass's stamp, written at s.now: every game ended at least the lag
        # before it, and every completed series completed at or before it
        s._do("INSERT INTO review_seen (match_id, created_at, seen_at) VALUES (:m, :t, :t)",
              {"m": mid, "t": s.now})
        for rid in RULES:
            s.finding(rid, mid, [{"subject_is_lo": True, "r": 0.6, "o": 0.3}], scope="sitting", domain="seat",
                      dedup="%s|%s|%s" % (s.lo, s.hi, day))
    # games of each check's population (written out, not computed). ru U2: the
    # "active" game's series had not completed when the pass stamped it, so it
    # is in no sitting check's base (not final); the control rule has no filter,
    # so every other game is its base. Each check still fires on all 5 games.
    want = {R_CTRL: 4, R_CS: 2, R_RP: 3}
    for rid in (R_CTRL, R_CS, R_RP):
        with _rules(live, _rs(rid)):
            ch = _get(live, "cheats", days="30")
            pl = _get(live, "player", id=live.ids["slo"], days="30")
            row = {p["steam_id"]: p for p in _get(live, "players", days="30")["players"]}[live.ids["slo"]]
        d = _docs(ch)[rid]
        n = want[rid]
        assert ch["games_judged_sitting"] == 4, rid                 # every final game the pass stamped
        assert (rid, d["games_judged"], d["games_judged_this_rule_set"], d["times_fired"], d["games_fired"]) == \
            (rid, n, n, 5, n)
        assert (rid, d["rate_pct"]) == (rid, 100.0)
        cheat = fc._cheat_of(ch, rid)["key"]
        assert (rid, {c["key"]: c["games_fired"] for c in ch["cheats"]}[cheat]) == (rid, n)
        # the player tabs read the same population
        by = {c["key"]: c for c in pl["by_cheat"]}
        assert (rid, by[cheat]["findings"], by[cheat]["games"]) == (rid, 5, n)
        assert (rid, row["by_cheat"][cheat], {c["rule_id"]: c["games"] for c in row["by_check"]}.get(rid)) == \
            (rid, n, n)

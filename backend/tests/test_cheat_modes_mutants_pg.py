"""The planted defects of the 2v2 and FFA checks: each one is put into the statement (or the function) a check of
test_cheat_modes_sql_pg.py runs, and that check must then fail by an assertion. A defect whose text is no longer in
the statement, or one PostgreSQL refuses to run, fails here instead of counting as seen.

The unchanged checks are the other file's; both need the same PostgreSQL (seat_evidence_pg.require_live_pg).
"""

import inspect
import os
import re
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

from sqlalchemy import text  # noqa: E402

import admin_cheat_page as cp  # noqa: E402
import admin_overview as ao  # noqa: E402
import cheat_modes_kit as mk  # noqa: E402
import flag_evidence as fe  # noqa: E402
import main  # noqa: E402
import mode_evidence as me  # noqa: E402
import review_measures as rm  # noqa: E402
import review_rules as rr  # noqa: E402
import seat_evidence as se  # noqa: E402
import test_cheat_modes_sql_pg as t  # noqa: E402
from test_cheat_modes_sql_pg import live, make_state, world  # noqa: E402,F401


def swap(*pairs):
    """Each (old, new) in the statement, every place of it; an old text that is gone is an error, never a pass."""
    def bend(sql):
        for old, new in pairs:
            if old not in sql:
                raise LookupError("the planted defect finds no place: %r" % old)
            sql = sql.replace(old, new)
        return sql
    return bend


def both_modes_in_one_base(sql):
    """The 2v2 statement reading the FFA games too: the mode left out of the population."""
    _word, games, seats = rm.REGISTRY["mode.ffa"].data
    head = re.match(r"\s*WITH gm AS \(", sql)
    end = "),\ngd AS ("
    if head is None or sql.count(end) != 1:
        raise LookupError("the planted defect finds no place")
    more = seats.format(f="t.bullets_fired", h="t.bullets_hit").replace("FROM gm q", "FROM gf q")
    sql = sql.replace(end, " UNION ALL (" + more + ")" + end)
    return "WITH gf AS (" + games + "), gm AS (" + sql[head.end():]


OWN = "(al.hh - y.hh)::float / NULLIF(al.aa - y.aa, 0) p"
X_OWN = "(tot.ss - wx.ss)::float / NULLIF(tot.aa - wx.aa, 0) p"
SUMS = "sum(aa) aa, sum(ss) ss, sum(ex) ex, (sum(ss) - sum(ex)) / NULLIF(sqrt(sum(va)), 0) z"
WITNESS = "(SELECT CAST(min(CAST(jr.o AS varchar)) AS uuid) FROM jr WHERE jr.x = nd.x AND jr.d = nd.d)"
two, ffa, both = ("2v2",), ("ffa",), mk.MODES
# the name -> (the check that must see it, the modes, its further arguments, the defect)
STATEMENT = {
    "the judged day stands in its own base": (
        t.test_one_high_day_fires_and_is_read_against_the_other_days_alone, both, {},
        swap((OWN, "al.hh::float / NULLIF(al.aa, 0) p"))),
    "the two modes are one record": (
        t.test_the_two_modes_are_never_one_record, (None,), {}, both_modes_in_one_base),
    "a missing hit count is read as zero": (
        t.test_a_counter_that_was_not_reported_is_no_zero_in_the_base, both, {},
        swap(("t.bullets_hit h", "COALESCE(t.bullets_hit, 0) h"))),
    "a missing block count is read as zero": (
        t.test_a_missing_block_count_is_no_failed_block, both, {},
        swap(("t.blocks_successful h", "COALESCE(t.blocks_successful, 0) h"))),
    "a seat with no telemetry row is read as zeros": (
        t.test_a_seat_with_no_telemetry_row_is_not_counted, (None,), {},
        swap(("t.blocks_successful h", "COALESCE(t.blocks_successful, 0) h"),
             ("t.blocks_activated f", "COALESCE(t.blocks_activated, 40) f"))),
    "the witness is named": (
        t.test_the_opponents_shortfall_names_x_and_not_the_witnesses, both, {},
        swap(("SELECT x subject,", "SELECT " + WITNESS + " subject,"))),
    "an opponent's own record holds the games against X": (
        t.test_the_opponents_shortfall_names_x_and_not_the_witnesses, both, {},
        swap((X_OWN, "tot.ss::float / NULLIF(tot.aa, 0) p"))),
    "one opponent is enough": (
        t.test_one_opponent_alone_never_fires_whatever_the_levels_say, both, {}, swap(("su.short > 1 AND ", ""))),
    "the partner is a witness": (
        t.test_the_partner_is_no_witness, (None,), {}, swap(("o.side <> x.side", "o.pid <> x.pid"))),
    "the sum leaves out the opponents who did better": (
        t.test_an_opponent_who_did_better_than_usual_weighs_against_the_finding, (None,), {},
        swap((SUMS, SUMS.replace("sum(ss)", "sum(ss) FILTER (WHERE ss < ex)")
              .replace("sum(ex)", "sum(ex) FILTER (WHERE ss < ex)")
              .replace("sum(va)", "sum(va) FILTER (WHERE ss < ex)")))),
    "the list of the ones not told apart is empty": (
        t.test_a_fixed_pair_cannot_be_told_apart_and_the_finding_says_so, both, {},
        swap(("others not_separable", "CAST(NULL AS varchar[]) not_separable"))),
    "an absent seat is counted": (
        t.test_an_absent_or_left_early_seat_is_neither_judged_nor_a_witness, (None,), {"flag": "absent"},
        swap(("NOT t.absent AND NOT t.left_early live", "NOT t.left_early live"))),
    "a seat that left early is counted": (
        t.test_an_absent_or_left_early_seat_is_neither_judged_nor_a_witness, (None,), {"flag": "left"},
        swap(("NOT t.absent AND NOT t.left_early live", "NOT t.absent live"))),
    "the place counts the seats that stayed": (
        t.test_the_place_in_an_ffa_game_counts_every_seat, (None,), {},
        swap(("PARTITION BY q.mid ORDER BY", "PARTITION BY q.mid, t.absent ORDER BY"))),
    "a game made invalid is counted": (
        t.test_a_game_that_does_not_count_is_out_of_both_checks, both, {"out": {"void": "game"}},
        swap((" AND m.invalidated_at IS NULL", ""))),
    "a game of a series made invalid is counted": (
        t.test_a_game_that_does_not_count_is_out_of_both_checks, two, {"out": {"void": "series"}},
        swap((" AND s.invalidated_at IS NULL", ""))),
    "a game of a lobby made invalid is counted": (
        t.test_a_game_that_does_not_count_is_out_of_both_checks, ffa, {"out": {"void": "series"}},
        swap((" AND l.invalidated_at IS NULL", ""))),
    "an unranked game is counted": (
        t.test_a_game_that_does_not_count_is_out_of_both_checks, both, {"out": {"ranked": False}},
        swap(("m.is_ranked IS TRUE AND ", ""))),
    "a game of an unfinished series is counted": (
        t.test_a_game_that_does_not_count_is_out_of_both_checks, two, {"out": {"status": "active"}},
        swap((" AND s.status = 'completed'", ""))),
}


# defect -> the made-up rules whose statement it leaves alone (the FFA statement holds no 2v2 place)
SKIP = {"the two modes are one record": (mk.ID_HIT["ffa"],)}


def seen_red(check, world, make_state, mode, **more):
    kw = dict(more, **({} if mode is None else {"mode": mode}))
    with pytest.raises(AssertionError):
        check(world, make_state, **kw)


@pytest.mark.parametrize("name, mode", [(n, m) for n, row in STATEMENT.items() for m in row[1]])
def test_a_defect_in_the_statement_is_seen(world, make_state, monkeypatch, name, mode):  # noqa: F811
    check, _modes, more, bend = STATEMENT[name]
    real = rr.Ruleset.mode_statement

    def bent(self, rule, *a, **k):
        sql, binds = real(self, rule, *a, **k)
        return (sql if rule.id in SKIP.get(name, ()) else bend(sql)), binds
    monkeypatch.setattr(rr.Ruleset, "mode_statement", bent)
    seen_red(check, world, make_state, mode, **more)


@pytest.mark.parametrize("mode", mk.MODES)
def test_the_refusal_to_post_taken_out_is_seen(world, make_state, monkeypatch, mode):  # noqa: F811
    monkeypatch.setattr(me, "MODE_POSTS", mk.MODES)
    seen_red(t.test_a_rule_that_asks_for_posting_still_posts_nothing, world, make_state, mode)


# a game made invalid later: for each table that can say it, its place in the page's lists, in the feed and in the
# statement of the checks
LATER = {("2v2", "game"): ("t.invalidated_at, ", "tm.invalidated_at, ", " AND m.invalidated_at IS NULL"),
         ("2v2", "series"): ("s.invalidated_at, ", ", ts.invalidated_at", " AND s.invalidated_at IS NULL"),
         ("ffa", "game"): ("a.invalidated_at, ", ", f.invalidated_at", " AND m.invalidated_at IS NULL"),
         ("ffa", "series"): (", l.invalidated_at", ", l.invalidated_at", " AND l.invalidated_at IS NULL")}


@pytest.mark.parametrize("member", ("lists", "feed", "judged"))
@pytest.mark.parametrize("mode, void", list(LATER))
def test_a_member_that_keeps_a_game_made_invalid_later_is_seen(world, make_state, monkeypatch,  # noqa: F811
                                                               mode, void, member):
    page, feed, judged = LATER[mode, void]
    if member == "lists":
        assert cp.MODE_FINDINGS_SQL.count(page) == 1
        monkeypatch.setattr(cp, "MODE_FINDINGS_SQL", cp.MODE_FINDINGS_SQL.replace(page, ""))
    elif member == "feed":
        head, cut, rest = str(fe.MODE_FLAGS_SQL).partition(" AS invalidated_at,")
        assert cut and head.count(feed) == 1
        monkeypatch.setattr(fe, "MODE_FLAGS_SQL", text(head.replace(feed, "") + cut + rest))
    else:
        real = rr.Ruleset.mode_statement

        def bent(self, rule, *a, **k):
            sql, binds = real(self, rule, *a, **k)
            if sql.count(judged) != 1:
                raise LookupError("the planted defect finds no place")
            return sql.replace(judged, ""), binds
        monkeypatch.setattr(rr.Ruleset, "mode_statement", bent)
    with pytest.raises(AssertionError, match="made invalid"):
        t.test_a_game_made_invalid_after_its_findings_were_stored_is_out_of_every_list_and_count(
            world, make_state, monkeypatch, mode, void)


REMOVAL = {"a flagged finding goes too": ("flag_id IS NULL", "TRUE"),
           "the answer's own go": ("AND NOT (dedup_key = ANY", "AND (dedup_key = ANY"),
           "nothing goes": ("domain = 'mode'", "domain = 'no such'"),
           "another rule's go": ("rule_id = :rid", "(rule_id = :rid OR TRUE)"),
           "the day the window opens in goes": ("CAST(:days_back AS int)", "CAST(:days_back AS int) - 1")}


@pytest.mark.parametrize("mode", mk.MODES)
@pytest.mark.parametrize("name", list(REMOVAL))
def test_a_defect_of_the_removal_is_seen(world, make_state, monkeypatch, mode, name):  # noqa: F811
    (old, new), sql = REMOVAL[name], str(me.NOT_PRODUCED)
    assert sql.count(old) == 1
    monkeypatch.setattr(me, "NOT_PRODUCED", text(sql.replace(old, new)))
    seen_red(t.test_a_day_that_no_longer_holds_loses_its_finding, world, make_state, mode)


def test_a_failed_rule_whose_findings_are_removed_is_seen(world, make_state, monkeypatch):  # noqa: F811
    """The defect: the removal runs although the rule failed, over an answer that names nothing."""
    src = inspect.getsource(me.mode_pass)
    part = "                await db.rollback()\n"
    assert src.count(part) == 1
    ns = {}
    exec(src.replace(part, part + "                await db.execute(NOT_PRODUCED, {'rid': rule.id, 'days_back': 39, "
                                  "'produced': []})\n                await db.commit()\n"), me.__dict__, ns)
    monkeypatch.setattr(me, "mode_pass", ns["mode_pass"])
    with pytest.raises(AssertionError):
        t.test_a_failing_rule_stops_no_other_and_keeps_its_findings(world, make_state, monkeypatch)


def test_a_failed_rule_that_is_not_undone_is_seen(world, make_state, monkeypatch):  # noqa: F811
    """The defect: what a rule wrote before it failed is kept."""
    src = inspect.getsource(me.mode_pass)
    part = "                await db.rollback()\n"
    assert src.count(part) == 1
    ns = {}
    exec(src.replace(part, "                await db.commit()\n"), me.__dict__, ns)
    monkeypatch.setattr(me, "mode_pass", ns["mode_pass"])
    with pytest.raises(AssertionError):
        t.test_a_failing_rule_stops_no_other_and_keeps_its_findings(world, make_state, monkeypatch)


def test_a_feed_that_ignores_the_switch_is_seen(world, make_state, monkeypatch):  # noqa: F811
    """An older bot asks without `modes`; a feed that sends the flags all the same is caught."""
    src = inspect.getsource(main.get_recent_flags)
    src = src[src.index("async def "):]
    assert src.count("if modes == 1 else []") == 1
    ns = {}
    exec(src.replace("if modes == 1 else []", "if True else []"), main.__dict__, ns)     # the module's own names
    monkeypatch.setattr(main, "get_recent_flags", ns["get_recent_flags"])
    with pytest.raises(AssertionError):
        t.test_the_flag_a_mode_would_open_holds_the_marked_player_alone(world, make_state, "2v2", monkeypatch)


def test_a_count_of_waiting_flags_that_takes_every_flag_is_seen(world, make_state, monkeypatch):  # noqa: F811
    part = " AND fm.match_id IS NOT NULL"
    assert ao.SQL_WAITING.count(part) == 1
    monkeypatch.setattr(ao, "SQL_WAITING", ao.SQL_WAITING.replace(part, ""))
    with pytest.raises(AssertionError):
        t.test_the_overviews_waiting_flags_are_the_ones_the_flag_list_shows(world, make_state, monkeypatch)


def test_a_1v1_purge_that_takes_the_modes_too_is_seen(world, make_state, monkeypatch):  # noqa: F811
    bent_purge(monkeypatch, "domain <> 'no such'")
    seen_red(t.test_each_purge_removes_its_own_findings_alone, world, make_state, None)


def bent_purge(monkeypatch, instead):
    src = inspect.getsource(se.purge_pass)
    part = "domain <> 'mode'"
    assert src.count(part) == 1
    ns = {}
    exec(src.replace(part, instead), se.__dict__, ns)
    monkeypatch.setattr(se, "purge_pass", ns["purge_pass"])


@pytest.mark.parametrize("place", ("the removal", "the page", "the 1v1 purge"))
def test_a_place_that_takes_a_pair_finding_for_a_days_is_seen(world, make_state, monkeypatch, place):  # noqa: F811
    """The defect: the place asks for the domain alone, or reads the key in one form only."""
    if place == "the 1v1 purge":
        bent_purge(monkeypatch, "dedup_key NOT LIKE 'mode %'")
    else:
        mod, name, part = {"the removal": (me, "NOT_PRODUCED", " AND scope = 'sitting'"),
                           "the page": (cp, "MODE_FINDINGS_SQL",
                                        " AND f.scope = ANY(CAST(:scopes AS varchar[]))")}[place]
        sql = getattr(mod, name)
        assert str(sql).count(part) == 1
        bent = str(sql).replace(part, "")
        monkeypatch.setattr(mod, name, bent if isinstance(sql, str) else text(bent))
    seen_red(t.test_a_pair_finding_is_no_days_finding, world, make_state, "ffa")

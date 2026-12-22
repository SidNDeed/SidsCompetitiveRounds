"""The counting tool's 2v2 and FFA rules: each counted by its own days-back
statement, pinned to the run's anchor, under its own id. No database (the
paged walk's fake); test_cheat_modes_sql_pg.py runs the pinned statements.
Rules and values are MADE UP (cheat_modes_kit)."""

import asyncio
import os
import re
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import test_review_calibrate as base  # noqa: E402
import test_review_calibrate_pages as pages  # noqa: E402
import cheat_modes_kit as mk  # noqa: E402
import review_calibrate as rc  # noqa: E402
import review_testkit as kit  # noqa: E402

DAYS = 41
P, Q, G = ("7%d000000-0000-0000-0000-00000000f6a1" % i for i in range(3))
TABLE = {"2v2": "team_matches", "ffa": "ffa_matches"}


@pytest.fixture(scope="module")
def rs(tmp_path_factory):
    store, rev = kit.build_revision(tmp_path_factory.mktemp("calib"), mk.mode_doc())
    return rc.rr.load_dir(os.path.join(store, "rules-" + rev))


def _row(subject):
    return {"subject": subject, "d": base.DAY0, "games": 2, "opponents": 3, "short": 2, "trials": 90, "successes": 9,
            "expected": 40.5, "rate": 0.1, "own_rate": 0.4, "z": -5.0, "seat": 1, "last_mid": G, "not_separable": None}


ROWS = {mk.ID_HIT["2v2"]: [_row(P)], mk.ID_HIT["ffa"]: [], mk.ID_BLOCK["2v2"]: [_row(P), _row(Q)],
        mk.ID_BLOCK["ffa"]: [_row(Q)]}


def _sent(rs, rule):
    """The text the tool must send, written here from the revision's own: every now() bound to the anchor, the one
    read of the mode's game table bounded to the games created by it, through the columns the text reads."""
    word = rc.rr.mode_word(rule)
    s = " ".join(rs.mode_statement(rule, "days_back")[0].split())
    cols = ", ".join(sorted(set(re.findall(r"\bm\.([a-z_][a-z0-9_]*)", s))))
    anchor = "CAST(:calib_anchor AS timestamptz)"
    read = "FROM %s m " % TABLE[word]
    assert s.count(read) == 1
    return s.replace("now()", anchor).replace(
        read, "FROM (SELECT %s FROM %s WHERE created_at <= %s) m " % (cols, TABLE[word], anchor))


def test_each_mode_rule_is_counted_by_its_own_pinned_statement(rs):
    world, sent = pages.World(), []
    want = {_sent(rs, r): r for r in rs.mode_rules}
    assert len(want) == 4

    class S(pages.PageSession):
        def _answer(self, sql, b):
            if sql in want:
                sent.append((want[sql].id, dict(b)))
                return [dict(r) for r in ROWS[want[sql].id]]
            if "review_mode_dirty" in sql or "gm AS" in sql:
                raise AssertionError("a mode statement that is not the pinned one: " + sql[:90])
            return super()._answer(sql, b)
    tally = asyncio.run(rc.walk_db(rs, lambda: S(world), DAYS))
    lines = rc.calibrate_render(tally)
    for rule in rs.mode_rules:
        n = len(ROWS[rule.id])
        assert ("rule %s scope=mode_sitting class=flag sittings=%d rows=%d errors=0 read=ok" % (rule.id, n, n)
                in lines), lines
        assert (rule.id, dict(rs.mode_statement(rule, "days_back")[1], days_back=DAYS,
                              calib_anchor=base.NOW_AT)) in sent
    assert "sitting rules read 5 of 5" in lines                     # the synthetic 1v1 rule and the four
    assert not any(ln.startswith("rules not counted") and not ln.endswith(" 0") for ln in lines)


@pytest.mark.parametrize("text", (
    "SELECT m.id FROM team_matches AS m WHERE m.created_at < now()",
    "SELECT m.id FROM ffa_matches m JOIN ffa_matches o ON o.id = m.id",
    "SELECT m.* FROM team_matches m"))
def test_a_statement_whose_mode_games_cannot_be_bounded_is_not_sent(text):
    assert rc.anchored_sitting_sql(text) is None


def test_a_1v1_statement_is_pinned_as_before(rs):
    rule = rs.rule(kit.ID_STEP)
    out = rc.anchored_sitting_sql(rs.sitting_statement(rule, "days_back")[0])
    assert "FROM matches WHERE created_at <= CAST(:calib_anchor AS timestamptz)) m" in out
    assert "team_matches" not in out and "ffa_matches" not in out

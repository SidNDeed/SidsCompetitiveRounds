"""A day check has one way to say which days it returns: the days back from today."""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import pytest  # noqa: E402

import review_rules as rr  # noqa: E402
import review_testkit as tk  # noqa: E402


def _rules(tmp_path):
    store, rev = tk.build_revision(tmp_path)
    return rr.load_dir(os.path.join(store, "rules-" + rev))


def test_a_statement_without_a_word_asks_for_the_days_back(tmp_path):
    rs = _rules(tmp_path)
    rule = rs.rule(tk.ID_STEP)
    sql, binds = rs.sitting_statement(rule)
    assert (sql, binds) == rs.sitting_statement(rule, "days_back")
    assert ":days_back" in sql and "days_back" not in binds      # the caller gives it
    assert ":snap" not in sql and "review_sitting_dirty" not in sql


def test_another_word_is_refused(tmp_path):
    rs = _rules(tmp_path)
    with pytest.raises(ValueError, match="unknown days"):
        rs.sitting_statement(rs.rule(tk.ID_STEP), "dirty")

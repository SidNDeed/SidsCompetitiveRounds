"""flag_now without a database: the state of a flag's finding under the loaded
rule set, the order the states are tested in, the words, and the page's
sentence about findings of earlier rule sets. Rules, ids and keys are MADE UP."""

import asyncio
import os
import sys
import types
from datetime import date, datetime, timezone

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import admin_cheat_page as cp  # noqa: E402
import flag_now as fn  # noqa: E402

TODAY = date(2026, 1, 20)
FLAG = "00000000-0000-0000-0000-0000000000f1"
FLAG2 = "00000000-0000-0000-0000-0000000000f2"


def _rule(rid, effect="flag", window=None):
    return types.SimpleNamespace(id=rid, effect=effect,
                                 sitting=None if window is None else ("made_up", {"window_days": window}))


RS = types.SimpleNamespace(rev="rnew", rules=[
    _rule("made01"), _rule("made02", effect="note"), _rule("made03", window=5)])


def _row(**over):
    """A finding last produced under an earlier rule set, with no later fact."""
    row = {"flag_id": FLAG, "rule_id": "made01", "rules_rev": "rold", "scope": "game", "dedup_key": "k|lo|hi",
           "has_marks": True, "unfound_rev": None, "later": False, "purged": False}
    row.update(over)
    return row


@pytest.mark.parametrize("over,want", [
    ({}, "no_answer"),
    ({"rules_rev": "rnew"}, "found"),
    ({"unfound_rev": "rnew", "later": True}, "not_found"),
    ({"purged": True}, "too_old"),
    ({"rule_id": "made99"}, "gone"),                                       # not in the loaded set
    ({"rule_id": "made02"}, "gone"),                                       # a note there
    # the order: each row holds the fact of a later state as well
    ({"rule_id": "made99", "unfound_rev": "rnew", "later": True}, "gone"),
    ({"rules_rev": "rnew", "unfound_rev": "rnew", "later": True}, "not_found"),
    ({"rules_rev": "rnew", "purged": True}, "found"),
    ({"unfound_rev": "rnew", "later": True, "purged": True}, "not_found"),
    # judged again without an answer: neither "still finds" nor "finds nothing"
    ({"rules_rev": "rnew", "later": True}, "no_answer"),
    ({"unfound_rev": "rold", "later": True}, "no_answer"),                 # a mark of another rule set
    ({"rules_rev": "rnew", "unfound_rev": "rnew", "later": False}, "found"),   # produced after its mark
])
def test_the_state_is_the_first_one_whose_fact_is_stored(over, want):
    assert fn.fn_state(_row(**over), RS, TODAY) == want


@pytest.mark.parametrize("day,want", [
    ("2026-01-16", "no_answer"),                 # five days read: the 16th to the 20th
    ("2026-01-15", "too_old"),
    ("not a day", "no_answer")])
def test_a_sitting_is_too_old_only_before_the_days_its_rule_reads(day, want):
    row = _row(rule_id="made03", scope="sitting", dedup_key="lo|hi|" + day)
    assert fn.fn_state(row, RS, TODAY) == want
    # a card window's key holds a space: its days are not read here
    assert fn.fn_state(dict(row, dedup_key="card win s|a|b|c|" + day), RS, TODAY) == "no_answer"
    # a rule without a window says nothing about days
    assert fn.fn_state(dict(row, rule_id="made01"), RS, TODAY) == "no_answer"


def test_nothing_is_said_without_a_rule_set_or_without_the_columns():
    assert fn.fn_state(_row(rules_rev="rnew"), None, TODAY) is None
    assert fn.fn_state(_row(rules_rev="rnew", has_marks=False), RS, TODAY) is None
    assert fn.fn_state(_row(rules_rev="rnew"), RS, TODAY) == "found"        # control


@pytest.mark.parametrize("state,rules_rev,words", [
    ("gone", "rold", "The check that raised this flag is no longer used to raise flags."),
    ("not_found", "rold", "Judged again with the current rules: this check finds nothing here now."),
    ("found", "rnew", "The current rules still find this."),
    ("too_old", "rold", "Too old to judge again with the current rules. This flag is from earlier rules."),
    ("no_answer", "rold", "No answer of the current rules is recorded here. This flag is from earlier rules."),
    ("no_answer", "rnew", "No answer of the current rules is recorded here.")])
def test_the_words(state, rules_rev, words):
    assert fn.fn_words(state, rules_rev, "rnew") == words


def _reader(rows):
    sent = []

    async def run(sql, binds):
        sent.append((sql, binds))
        return rows
    return run, sent


def _read(rows, ids, rs=RS):
    run, sent = _reader(rows)
    return asyncio.run(fn.fn_read(run, ids, rs, TODAY)), sent


def test_the_reader_answers_by_flag_and_sends_nothing_it_does_not_need():
    said, sent = _read([_row(rules_rev="rnew")], [FLAG, FLAG2, FLAG, None])
    assert said == {FLAG: {"state": "found", "words": "The current rules still find this."}}
    assert len(sent) == 1 and sent[0][1] == {"ids": [FLAG, FLAG2]}
    assert _read([_row()], []) == ({}, [])
    assert _read([_row()], [FLAG], rs=None) == ({}, [])


def test_a_flag_that_two_findings_name_gets_no_answer():
    said, _s = _read([_row(rules_rev="rnew"), _row(rule_id="made99")], [FLAG])
    assert said == {}


def test_the_page_puts_now_on_its_flags_and_on_a_findings_flag(monkeypatch):
    run, _sent = _reader([_row(rules_rev="rnew")])
    monkeypatch.setattr(cp, "_own_run", lambda db: run)
    flags = [{"id": FLAG, "reason": "made up"}, {"id": FLAG2, "reason": "made up"}]
    items = [{"id": 1, "flag": {"id": FLAG}}, {"id": 2, "flag": None}]
    now = datetime(2026, 1, 20, 12, tzinfo=timezone.utc)
    asyncio.run(cp.flags_now(None, RS, now, flags, items))
    want = {"state": "found", "words": "The current rules still find this."}
    assert flags == [{"id": FLAG, "reason": "made up", "now": want},
                     {"id": FLAG2, "reason": "made up", "now": None}]
    assert items == [{"id": 1, "flag": {"id": FLAG, "now": want}}, {"id": 2, "flag": None}]


@pytest.mark.parametrize("n,flagged,loaded,words", [
    (0, 0, True, None),
    (1, 1, True, "1 stored finding is from an earlier rule set and is in no list here; it raised a flag."),
    (1, 0, True, "1 stored finding is from an earlier rule set and is in no list here; it raised no flag."),
    (12, 3, True, "12 stored findings are from earlier rule sets and are in no list here; 3 of them raised a flag."),
    (12, 0, True, "12 stored findings are from earlier rule sets and are in no list here; "
                  "none of them raised a flag."),
    (5, 2, False, "5 stored findings are in no list here: no rule set is loaded; 2 of them raised a flag.")])
def test_the_sentence_about_earlier_rule_sets(n, flagged, loaded, words):
    assert cp.history_words(n, flagged, loaded) == words

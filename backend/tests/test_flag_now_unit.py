"""flag_now without a database: the state of a flag's finding under the loaded
rule set, the order the states are tested in, the words, and the page's
sentence about findings of earlier rule sets. Rules, ids and keys are MADE UP."""

import asyncio
import json
import os
import re
import sys
import types
from datetime import date, datetime, timezone

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import admin_cheat_page as cp  # noqa: E402
import flag_now as fn  # noqa: E402
import test_cheat_modes_flags as bot_feed  # noqa: E402  (the bot's own loop, run on a made-up feed)

TODAY = date(2026, 1, 20)
FLAG = "00000000-0000-0000-0000-0000000000f1"
FLAG2 = "00000000-0000-0000-0000-0000000000f2"


def _rule(rid, effect="flag", window=None):
    return types.SimpleNamespace(id=rid, effect=effect,
                                 sitting=None if window is None else ("made_up", {"window_days": window}))


RS = types.SimpleNamespace(rev="rnew", rules=[
    _rule("made01"), _rule("made02", effect="note"), _rule("made03", window=5)])


LO, HI = True, False                     # whom an item is about: the pair's lower id, or the higher


def _ev(*sides, n=1, **more):
    """Evidence with one item per side and the list of sides beside them; without sides, one item and no list."""
    doc = {"items": [{"n": n + i} for i in range(len(sides) or 1)], **more}
    return dict(doc, subject_is_lo=list(sides)) if sides else doc


def _day(side, n=1):
    """The evidence of a day: its item holds the word itself."""
    return {"items": [{"subject_is_lo": side, "n": n}]}


def _row(**over):
    """A finding last produced under an earlier rule set, with no later fact, and a flag that holds its evidence."""
    row = {"flag_id": FLAG, "rule_id": "made01", "rules_rev": "rold", "scope": "game", "dedup_key": "k|lo|hi",
           "has_marks": True, "unfound_rev": None, "later": False, "purged": False,
           "details": _ev(LO), "flag_details": _ev(LO)}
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
    ({"unfound_rev": "rnew~", "later": True}, "not_found"),               # the ~ is about the finding's own
    ({"unfound_rev": "~", "later": True}, "no_answer"),
    ({"rules_rev": "rnew", "unfound_rev": "~", "later": True}, "no_answer"),
    ({"unfound_rev": "rnew~lo", "later": True}, "not_found"),             # and so is one player's word
    ({"unfound_rev": "rnew~hi", "later": True}, "not_found"),
    ({"rules_rev": "rnew", "unfound_rev": "~hi", "later": True}, "no_answer"),
    ({"unfound_rev": "rold", "later": True}, "no_answer"),                 # a mark of another rule set
    ({"rules_rev": "rnew", "unfound_rev": "rnew", "later": False}, "found"),   # produced after its mark
])
def test_the_state_is_the_first_one_whose_fact_is_stored(over, want):
    assert fn.fn_state(_row(**over), RS, TODAY) == want


WINDOW, MODE = "card win s|a|b|c|2026-01-19", "mode 2v2|p|2026-01-19"
PAIR = "pair 2v2|g|combat|p"


@pytest.mark.parametrize("flag,finding,key,found,unfound", [
    # the flag's evidence, the finding's now; is it said of the flag that the rules find it, and that they do not?
    (_ev(LO), _ev(LO), None, True, True),                       # an open flag holds what its finding holds
    (_ev(LO), _ev(LO, n=7), None, True, True),                  # reviewed; the finding moved on, the same player
    (_ev(LO), _ev(HI), None, False, False),                     # it came to name the other player
    (_ev(HI), _ev(LO), None, False, False),
    (_ev(LO), _ev(LO, HI), None, False, True),                  # it names one more; not found: both were answered for
    (_ev(LO, HI), _ev(LO), None, False, False),                 # it names one of the two
    (_ev(LO, HI), _ev(HI, LO, n=7), None, True, True),          # the order of the items is nothing
    # a flag that names nobody: written before the items held names
    (_ev(), _ev(LO), None, False, False),
    (_ev(), _ev(LO, HI), None, False, True),
    (_ev(), _ev(n=7), None, False, True),                       # no name in either: a mark means both were answered
    (_ev(), _ev(), None, True, True),                           # and not judged again since: the same evidence
    # both players, or not known which
    (_ev(None), _ev(None), None, True, True),
    (_ev(None), _ev(None, n=7), None, False, True),
    (_ev(None), _ev(LO), None, False, False),
    # a cut list: the items left out may name the other player
    (_ev(LO, truncated=True), _ev(LO, truncated=True), None, True, True),
    (_ev(LO, truncated=True), _ev(LO), None, False, False),
    (_ev(LO), _ev(LO, truncated=True), None, False, True),
    # a day's items
    (_day(LO), _day(LO, 7), None, True, True),
    (_day(LO), _day(HI), None, False, False),
    # the key names the player
    (_ev(), _ev(n=7), WINDOW, True, True),
    (_ev(), _ev(n=7), MODE, True, True),
    (_ev(), _ev(n=7), PAIR, True, True),
    # what cannot be read
    (None, _ev(LO), None, False, False), ([], _ev(LO), None, False, False), ({}, {}, None, False, True),
    ({"items": [1]}, _ev(LO), None, False, False),
    ({"items": [{}], "subject_is_lo": [LO, HI]}, _ev(LO), None, False, False),
    (json.dumps(_ev(LO)), json.dumps(_ev(LO, n=7)), None, True, True)])       # as the driver gives it
def test_what_is_said_of_a_flag_is_true_of_the_player_its_evidence_names(flag, finding, key, found, unfound):
    row = _row(flag_details=flag, details=finding, **({} if key is None else {"dedup_key": key}))
    again, gone = dict(row, rules_rev="rnew"), dict(row, unfound_rev="rnew", later=True)
    assert fn.fn_state(again, RS, TODAY) == ("found" if found else "no_answer")
    assert fn.fn_state(gone, RS, TODAY) == ("not_found" if unfound else "no_answer")
    # lists purged since: still no answer, for the finding was judged under the loaded rules
    assert fn.fn_state(dict(again, purged=True), RS, TODAY) == ("found" if found else "no_answer")


@pytest.mark.parametrize("day,want", [
    ("2026-01-16", "no_answer"),                # five days read: the 16th to the 20th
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
    ("no_answer", "rold", "The last judging holds no answer of the current rules for this flag. "
                          "This flag is from earlier rules."),
    ("no_answer", "rnew", "The last judging holds no answer of the current rules for this flag.")])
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


def test_a_flag_is_from_earlier_rules_when_its_own_evidence_is():
    """The finding under a reviewed flag was produced again and names another player: the flag's evidence is still the
    earlier rules'. Where the flag does not say, its finding's rule set stands for it."""
    none = "The last judging holds no answer of the current rules for this flag."
    for flag, rev, words in ((_ev(LO, rules_rev="rold"), "rnew", none + " This flag is from earlier rules."),
                             (_ev(LO, rules_rev="rnew"), "rnew", none), (_ev(LO), "rnew", none),
                             (_ev(LO), "rold", none + " This flag is from earlier rules.")):
        said, _sent = _read([_row(rules_rev=rev, flag_details=flag, details=_ev(HI))], [FLAG])
        assert said == {FLAG: {"state": "no_answer", "words": words}}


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


class _Savepoint:
    """The part of a session that a look beside the flags opens and rolls back."""

    def begin_nested(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        return False

    async def rollback(self):
        pass


def test_the_admin_list_holds_the_finding_against_the_evidence_it_shows(monkeypatch):
    """The list has read an open flag that names one player. Before its second read the finding is produced again for
    the other player and the flag is written with it: that answer is not said beside the evidence the list shows."""
    monkeypatch.setattr(fn, "_fn_flag_payload", lambda r: {"id": str(r["id"]), "evidence_summary": "made-up text"})

    class Db(_Savepoint):
        async def execute(self, _sql, _binds):
            rows = [_row(rules_rev="rnew", details=_ev(HI), flag_details=_ev(HI))]
            return types.SimpleNamespace(mappings=lambda: types.SimpleNamespace(all=lambda: rows))

    def said(evidence):
        out = asyncio.run(fn.fn_admin_payloads(Db(), [{"id": FLAG, "flag_details": evidence}], RS))
        return out[0]["now"]["state"], out[0]["evidence_summary"]
    none = "The last judging holds no answer of the current rules for this flag."
    found = "The current rules still find this."
    assert said(_ev(LO)) == ("no_answer", none + "\nmade-up text")
    assert said(_ev(LO, rules_rev="rold")) == ("no_answer", none + " This flag is from earlier rules.\nmade-up text")
    assert said(_ev(HI)) == ("found", found + "\nmade-up text")          # control: the same player


def test_the_list_has_a_longer_limit_than_the_bots_feed(monkeypatch):
    """The bot gives up its whole poll after ten seconds and the feed sends four statements; the client waits twenty
    for the list, which sends one. A slow answer is then lost to the feed and not to the list."""
    async def limits(look):
        asked = []

        class Db(_Savepoint):
            async def execute(self, sql, binds):
                if str(sql) == fn._FN_LIMIT_SQL:
                    asked.append(binds["ms"])
                return types.SimpleNamespace(mappings=lambda: types.SimpleNamespace(all=lambda: []))
        await look(Db())
        return asked
    flag = {"id": FLAG, "match_id": "m1", "flag_reason": "review", "flag_details": {}}
    assert asyncio.run(limits(lambda db: fn.fn_beta_feed(db, [flag]))) == ["1500"]
    assert asyncio.run(limits(lambda db: fn.fn_admin_payloads(db, [], RS))) == ["5000"]
    # with a flag in it, the look for its mark comes after, with the short limit
    monkeypatch.setattr(fn, "_fn_flag_payload", dict)
    assert asyncio.run(limits(lambda db: fn.fn_admin_payloads(db, [flag], RS))) == ["5000", "1500"]


class _Feed(_Savepoint):
    """A session that answers the look for beta versions: `ran` for the 1v1 games, `teams` for the 2v2 and FFA games;
    None: that look fails. `table`: whether the table is there. `asked` holds the games of each look."""

    def __init__(self, ran, teams=(), table=True):
        self.ran, self.teams, self.table, self.asked = ran, teams, table, {}

    async def execute(self, sql, binds):
        if str(sql) == fn._fn_ob.OB_TABLE_SQL:
            rows = [{"t": self.table}]
        elif "FROM team_evidence e" in str(sql):
            self.asked["teams"], rows = binds["ids"], self.teams
        elif str(sql) == fn._FN_LIMIT_SQL:
            rows = []
        else:
            self.asked["ones"], rows = binds["ids"], self.ran
        if rows is None:
            raise RuntimeError("made up")
        return types.SimpleNamespace(mappings=lambda: types.SimpleNamespace(all=lambda: rows))


def test_the_feed_gives_the_mark_of_a_beta_game_beside_the_evidence():
    plain = {"line": "made-up line", "items": [1]}
    flag = {"match_id": "m1", "flag_reason": "review", "flag_details": plain, "p1_steam_id": "1", "p1_name": "One",
            "p2_steam_id": "2", "p2_name": "Two"}

    def added(ran, **over):
        came = dict(flag, **over)
        (out,) = asyncio.run(fn.fn_beta_feed(_Feed(ran), [dict(came)]))
        assert {k: out[k] for k in came} == came                              # the evidence is as it was
        return {k: v for k, v in out.items() if k not in came}
    two, marked = [{"game": "m1", "steam_id": "2"}], {"beta_words": "Beta version, run by Two"}
    assert added(two) == marked
    # evidence as text, whichever the driver returned, or with no line
    assert added(two, flag_details=json.dumps(plain)) == added(two, flag_details={"items": []}) == marked
    # another game, a look that failed, a flag of another detector: as they came
    assert added([{"game": "m2", "steam_id": "2"}]) == added(None) == added(two, flag_reason="made_up_reason") == {}


OLD_BOT = ('if f.get("beta_words"):', "if False:")


LONGEST = "*" * 64                                  # players.display_name holds as many


@pytest.mark.parametrize("words,old_bot,build", [
    ("Beta version, run by *Two*", False, "Beta version, run by \\*Two\\*"),
    ("Beta version, run by %s and %s" % (LONGEST, LONGEST), False,
     "Beta version, run by %s and %s" % ("\\*" * 64, "\\*" * 64)),
    # a name is never a link and opens no line
    ("Beta version, run by https://e.example/a_b\n# x", False,
     "Beta version, run by https:\u200b//e.example/a\\_b # x"),
    (None, False, None), ("Beta version, run by *Two*", True, None)],
    ids=["both-new", "two-longest-names", "address-and-break", "old-api", "old-bot"])
def test_the_bot_prints_the_mark_apart_and_the_evidence_whole(words, old_bot, build):
    """Either of the two may be deployed first. The evidence is as long as its field takes."""
    line = "made-up line " + "x" * 660 + " the end"
    assert len(line) <= 700
    flag = {"id": FLAG, "match_id": "m1", "flag_reason": "review", "flag_details": {"line": line},
            "auto_invalidated": False, "p1_name": "One", "p2_name": "Two", "discord_evidence_revision": 3}
    source = bot_feed.bt.TEXT
    if old_bot:
        assert source.count(OLD_BOT[0]) == 2             # a 1v1 flag's embed, and a 2v2 or FFA flag's
        source = source.replace(*OLD_BOT)
    sent, acked, _asked = bot_feed._poll(source, [flag if words is None else dict(flag, beta_words=words)])
    (e,) = sent
    assert acked == [(FLAG, 3)] and e.field("Detector evidence").replace("\\", "") == line
    assert [v for n, v in e.fields if n == "Build"] == ([] if build is None else [build])


@pytest.mark.parametrize("mode", ("2v2", "ffa"))
def test_a_2v2_or_ffa_flag_has_the_mark_beside_its_evidence_too(mode):
    details = {"line": "made-up line"}
    one = {"match_id": "m1", "flag_reason": "review", "flag_details": details, "p1_steam_id": "1",
           "p1_name": "One", "p2_steam_id": "2", "p2_name": "Two"}
    team = {"mode": mode, "match_id": None, "game_id": "g1", "flag_reason": "review", "flag_details": details,
            "players": [{"steam_id": str(i), "name": n, "marked": i == 3}
                        for i, n in enumerate(("One", "Two", "Three", "Four", "Five"), 1)]}

    def words(ran, teams):
        feed = _Feed(ran, teams)
        out = asyncio.run(fn.fn_beta_feed(feed, [one, team]))
        assert feed.asked.get("teams", ["g1"]) == ["g1"] and feed.asked["ones"] == ["m1"]
        assert [{k: v for k, v in f.items() if k != "beta_words"} for f in out] == [one, team]      # all else as it came
        return [f.get("beta_words") for f in out]

    def by(*ids, game="g1"):
        return [{"game": game, "steam_id": i} for i in ids]
    assert words(by("2", game="m1"), by("4")) == ["Beta version, run by Two", "Beta version, run by Four"]
    assert words([], by("1", "2", "3", "4")) == [None, "Beta version, run by One, Two, Three and Four"]
    assert words([], by("1", "2", "3", "4", "5")) == [None, "Beta version, run by 5 of its players"]
    # another game, and a look that failed: as they came
    assert words([], by("4", game="g2")) == words(by("2", game="m1"), None) == [None, None]


@pytest.mark.parametrize("mode", ("2v2", "ffa"))
@pytest.mark.parametrize("sent_words,old_bot", [(True, False), (False, False), (True, True)],
                         ids=["both-new", "old-api", "old-bot"])
def test_the_bot_prints_the_mark_of_a_2v2_or_ffa_flag_apart_too(mode, sent_words, old_bot):
    """Four players with the longest names, each of characters that are escaped: no name is cut."""
    names = [c * 64 for c in "*_~`"]
    line = "made-up line " + "x" * 660 + " the end"
    flag = bot_feed.flag_evidence.mode_flag_payload(bot_feed._row(
        mode, flag_details={"line": line}, players=[{"steam_id": str(i), "name": n} for i, n in enumerate(names)]))
    if sent_words:
        ran = [{"game": flag["game_id"], "steam_id": str(i)} for i in range(4)]
        (flag,) = asyncio.run(fn.fn_beta_feed(_Feed([], ran), [flag]))
        assert "beta_words" in flag
    source = bot_feed.bt.TEXT.replace(*OLD_BOT) if old_bot else bot_feed.bt.TEXT
    sent, _acked, _asked = bot_feed._poll(source, [flag])
    (e,) = sent
    assert e.field("Detector evidence").replace("\\", "") == line
    build = [v.replace("\\", "") for n, v in e.fields if n == "Build"]
    assert build == (["Beta version, run by " + ", ".join(names[:3]) + " and " + names[3]]
                     if sent_words and not old_bot else [])


def test_the_bots_feed_goes_through_the_mark():
    with open(os.path.join(HERE, "..", "api", "main.py"), encoding="utf-8") as f:
        api = f.read()
    assert api.count("await _fnow.fn_beta_feed(db, [flag_payload(r) for r in rows] + "
                     "(await _fnow.fn_mode_flags(db, limit) if modes == 1 else []))") == 1
    assert "mode_flag_payloads" not in api                            # nor read past the limit


def test_a_flag_of_the_admin_list_carries_the_mark_beside_an_unchanged_flag(monkeypatch):
    """Whatever detector raised it. Without a look the key is absent, and None is the answer that nobody ran one."""
    monkeypatch.setattr(fn, "_fn_flag_payload", dict)
    first = {"id": FLAG, "match_id": "m1", "flag_reason": "made_up_reason", "flag_details": {}, "p1_steam_id": "1",
             "p1_name": "One", "p2_steam_id": "2", "p2_name": "Two", "suspect_steam_ids": ["2"],
             "evidence_summary": "made-up text"}
    rows = [first, dict(first, id=FLAG2, match_id="m2")]

    def listed(feed):
        return asyncio.run(fn.fn_admin_payloads(feed, rows, None))
    ran = [{"game": "m1", "steam_id": "1"}]
    feed = _Feed(ran)
    got = listed(feed)
    assert [f.get("beta", "absent") for f in got] == [
        {"who": "other", "words": "beta version, run by One", "steam_ids": ["1"]}, None]
    assert feed.asked == {"ones": ["m1", "m2"]}
    assert [list(f)[-1] for f in got] == ["beta", "beta"]
    bare = [dict(r, now=None) for r in rows]
    assert [{k: v for k, v in f.items() if k != "beta"} for f in got] == bare
    assert listed(_Feed(None)) == listed(_Feed(ran, table=False)) == bare


def test_todays_client_reads_no_key_of_the_mark_from_a_flag():
    """It takes a key at the first place it stands in the flag's text, however deep that is. So no key inside `beta`
    may be one that it reads of the flag itself."""
    with open(os.path.join(HERE, "..", "..", "plugin", "ApiClient.cs"), encoding="utf-8-sig") as f:
        src = f.read()
    body = src[src.index("List<FlaggedMatchEntry> ParseFlaggedMatches(string json)"):
               src.index("List<BannedUserEntry> ParseBannedUsers(string json)")]
    read = set(re.findall(r'ExtractJson\w+\(\s*chunk,\s*"(\w+)"', body)
               + re.findall(r'chunk\.Contains\("\\"(\w+)\\"', body))
    assert {"id", "evidence_summary", "duration_seconds", "is_ranked"} <= read, read                  # control
    mark = fn._fn_ob.ob_beta_block([{"steam_id": "1", "name": "One", "marked": True}], {"1"})
    assert mark and not read & set(mark), read & set(mark)

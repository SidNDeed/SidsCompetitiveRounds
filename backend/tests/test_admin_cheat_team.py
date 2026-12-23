"""Ranked 2v2 and FFA in the Cheats tab without a database: one stored finding of one game becomes one entry of
`mode_findings`, and the counts, words and states of admin_cheat_team.

Every rule, id, name, count and value is MADE UP; no level of a real rule is here. The statements themselves run in
test_admin_cheat_team_db.py. MUTANTS holds, for each rule, the text without it; the check must then fail by its own
assertion.
"""

import asyncio
import inspect
import json
import os
import sys
import types
import uuid

import pytest
from fastapi import HTTPException

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import admin_cheat_page as cp  # noqa: E402
import admin_cheat_team as tm  # noqa: E402
import review_measures as rm  # noqa: E402
from test_cheat_modes_page import AT, GAME, P, FakeSession, seats  # noqa: E402

A, B, C, D = P
STEAMS = ["100000000000920%d" % i for i in range(4)]


def rule(rid="r0000d001", post=False):
    """A made-up combat check that shows one measure."""
    return types.SimpleNamespace(id=rid, scope="combat", sitting=None, effect="flag", post=post, post_since=None,
                                 when=None, show=[("value", rm.Entry("measure", "b1.hist.meas_volleys"))],
                                 raw={"line": "A made-up check."})


def revision(*rules):
    return types.SimpleNamespace(rev="made-up", rules=list(rules))


def details(**over):
    """What team_attach.finding_details stores."""
    d = {"player": C, "kind": "combat", "asked": [A, B, D], "witnesses": [A, B], "own": True, "own_asked": True,
         "records": [A, B, C, D], "one_sided": False, "items": [{"show": {"value": 41}, "with": [A], "n": 2}]}
    d.update(over)
    return d


def stored(rid="r0000d001", mode="ffa", n=5, **over):
    d = over.pop("details", details())
    row = {"id": n, "mode": mode, "game_id": uuid.UUID(GAME), "scope": "game", "domain": "mode",
           "dedup_key": "pair %s|%s|%s|%s" % (mode, GAME, d.get("kind"), d.get("player")), "rule_id": rid,
           "rules_rev": "made-up", "details_text": json.dumps(d), "first_found_at": AT, "computed_at": AT,
           "changed_at": AT, "ended_at": AT, "flag_id": None, "total": 1}
    row.update(over)
    return row


def entry(row=None, who=(0, 1, 2, 3), of=None):
    return cp.mode_item(row or stored(), seats(who), {}, of or rule(), {})


class Session(FakeSession):
    """FakeSession that keeps the binds of each statement beside its text."""

    async def execute(self, clause, params=None):
        self.binds = getattr(self, "binds", []) + [(str(clause), dict(params or {}))]
        return await super().execute(clause, params)


def session(answers=None):
    return Session({str(cp._cp_text(k)): v for k, v in (answers or {}).items()}, {})


LIST_SQL = "the worker's statement of its list"


def worker(mp):
    """Stand-ins for the two modules of the pair lane that the look asks."""
    mp.setitem(sys.modules, "rule_pair", types.SimpleNamespace(
        READ_SQL=types.SimpleNamespace(text=LIST_SQL), ENTRY_KEYS=("rule_id", "kind", "mode")))
    mp.setitem(sys.modules, "team_attach", types.SimpleNamespace(
        judged_as=lambda rev, entries: "%s|code|%s" % (rev, "+".join(e["rule_id"] for e in entries))))


READY = {tm.TM_READY_SQL: [{"ready": True}],
         LIST_SQL: [{"rule_id": "r1", "mode": "ffa", "kind": "combat", "most": 0.6}]}
OK = {"state": "ok", "listed": {"ffa": ["combat"]}, "ev": "made-up|code|r1"}
NOT_READY = {"state": "not_ready", "listed": {}, "ev": None}
UNREAD = {"state": "unread", "listed": {}, "ev": None}


# -- one finding of one game ---------------------------------------------------------------------------------------

def check_an_entry_names_the_player_and_whose_records_show_it(mp):
    it = entry()
    assert (it["scope"], it["mode"], it["match_id"], it["day"], it["not_separable"], it["unreadable"]) == (
        "mode_pair", "ffa", None, None, [], False)
    assert [(p["steam_id"], p["marked"]) for p in it["players"]][0] == (STEAMS[2], True)
    p = it["pair"]
    assert [x["steam_id"] for x in p["witnesses"]] == STEAMS[:2]
    assert [x["steam_id"] for x in p["asked"]] == [STEAMS[0], STEAMS[1], STEAMS[3]]
    assert (p["kind"], p["own"], p["own_asked"], len(p["records"]), p["one_sided"], p["items_cut"]) == (
        "combat", True, True, 4, False, 0)
    assert [(len(i["with"]), i["times"]) for i in p["items"]] == [(1, 2)] and len(it["numbers"]) == 1
    (num,) = it["numbers"][0]
    assert (num["name"], num["measure"], num["value"]) == ("value", "b1.hist.meas_volleys", 41)
    assert num["unreadable"] is False
    assert it["sentence"].startswith("Made-up C in one ranked FFA game. The player's own record and the records of 2 "
                                     "other players show it. Looks at ")


def check_a_lower_bound_is_said_as_one(mp):
    """`at_least` stands beside the items, one list of labels for each; a list of another length says nothing of any."""
    two = [{"show": {"value": 41}, "with": [A], "n": 2}, {"show": {"value": 43}, "with": [B], "n": 1}]
    for low, want in (([["value"], []], ["at least 41", 43]), ([[], ["value"]], [41, "at least 43"]),
                      ([["value"]], [41, 43])):
        it = entry(stored(details=details(items=two, at_least=low)))
        assert [n["value"] for nums in it["numbers"] for n in nums] == want and it["unreadable"] is False


def check_whose_records_show_it_is_said_in_words(mp):
    said = [cp.pair_words(details(witnesses=w, own=o)) for w, o in (
        ([], True), ([A], False), ([A, B], False), ([A], True), ([A, B], True))]
    assert said == ["The player's own record alone shows it.", "The record of 1 other player shows it.",
                    "The records of 2 other players show it.",
                    "The player's own record and the record of 1 other player show it.",
                    "The player's own record and the records of 2 other players show it."]


def check_a_row_that_disagrees_with_itself_names_nobody(mp):
    other = str(uuid.UUID(int=78))
    for row in (stored(details_text="[1]"), stored(details_text="{}"),
                stored(dedup_key="pair 2v2|%s|combat|%s" % (GAME, C)),
                stored(dedup_key="pair ffa|%s|combat|%s" % (other, C)),
                stored(dedup_key="pair ffa|%s|card|%s" % (GAME, C)),
                stored(dedup_key="pair ffa|%s|combat|%s" % (GAME, B)),
                stored(dedup_key="pair ffa|%s|combat" % GAME),
                stored(details=details(witnesses=["x"])), stored(details=details(own=None)),
                stored(details=details(items=[{"value": 1}])),
                stored(details=details(items=[{"show": {"value": 1}, "with": "x", "n": 1}]))):
        it = entry(row)
        assert it["unreadable"] is True and it["pair"] is None and it["numbers"] == []
        assert [p["marked"] for p in it["players"]] == [None] * 4 and it["sentence"] == cp.UNREADABLE_SENTENCE


def check_a_player_who_is_not_in_the_game_marks_nobody(mp):
    it = entry(who=(0, 1, 3))
    assert it["unreadable"] is True and it["pair"] is None and not any(p["marked"] for p in it["players"])


def check_no_finding_of_a_game_is_called_posted(mp):
    assert entry(of=rule(post=True))["check"]["grade"] == "recorded"
    assert cp.rule_grade(rule(post=True)) == "posts"                   # the check itself, in 1v1


def findings(rs, teams, answers=None):
    db = session(answers)
    return asyncio.run(cp.mode_findings(db, rs, AT, AT, {}, teams=teams)), db


def check_game_findings_are_read_without_a_day_check(mp):
    rs, rows = revision(rule()), {cp.MODE_FINDINGS_SQL: [stored()], cp.MODE_PLAYERS_SQL: seats()}
    got, _db = findings(rs, OK, rows)
    assert got is not None and got["total"] == 1 and [i["scope"] for i in got["items"]] == ["mode_pair"]
    for teams in (None, NOT_READY):
        got, db = findings(rs, teams, rows)
        assert got == {"items": [], "total": 0} and db.sent == []


def check_a_failed_look_leaves_the_list_to_the_findings_own_statement(mp):
    """Nothing stored stays an empty list, a finding is shown, and only their own failure is null."""
    rs, rows = revision(rule()), {cp.MODE_FINDINGS_SQL: [stored()], cp.MODE_PLAYERS_SQL: seats()}
    assert findings(rs, UNREAD)[0] == {"items": [], "total": 0}
    got = findings(rs, UNREAD, rows)[0]
    assert got is not None and got["total"] == 1
    assert findings(rs, UNREAD, {cp.MODE_FINDINGS_SQL: RuntimeError("made up")})[0] is None


def check_a_mode_is_judged_while_the_list_names_it(mp):
    rs = revision(rule())
    judged = {m["mode"]: m["judged"] for m in cp.page_modes(rs, OK["listed"])}
    assert (judged["ffa"], judged["ranked_2v2"], judged["1v2"]) == (True, False, False)
    assert not {m["mode"]: m["judged"] for m in cp.page_modes(rs)}["ffa"]
    said = asyncio.run(cp.mode_sign(session({cp.MODE_FINDINGS_SQL: [{"total": 3}]}), rs, 30, AT, OK["listed"]))
    assert said.startswith(" Ranked FFA: 3 findings in the last 30 days")


def check_a_list_that_could_not_be_read_makes_no_mode_judged(mp):
    """The words say that it could not be read, and the summary counts for both modes. With no rule set nothing is
    listed, whatever the look said."""
    rs = revision(rule())
    assert [tm.tm_listed(t, r) for t, r in ((OK, rs), (NOT_READY, rs), (UNREAD, None))] == [{"ffa"}, set(), set()]
    listed = tm.tm_listed(UNREAD, rs)
    assert listed is None
    said = {m["mode"]: (m["judged"], m["words"]) for m in cp.page_modes(rs, listed)}
    assert said["ranked_2v2"] == said["ffa"] == (False, cp.MODES_NOT_READ)
    assert said["1v2"] == (False, "Not judged: unrated.") and "Not judged" not in cp.MODES_NOT_READ
    words = asyncio.run(cp.mode_sign(session({cp.MODE_FINDINGS_SQL: [{"total": 3}]}), rs, 30, AT, listed))
    assert words.startswith(" Ranked 2v2 and FFA: 3 findings in the last 30 days")


# -- the state and the counts --------------------------------------------------------------------------------------

def look(mp, answers, rs):
    worker(mp)
    db = session(answers)
    return asyncio.run(tm.tm_look(db, rs)), db


def check_a_server_without_the_tables_says_so_and_asks_no_more(mp):
    got, db = look(mp, dict(READY, **{tm.TM_READY_SQL: [{"ready": False}]}), revision())
    assert got == NOT_READY and LIST_SQL not in db.sent
    body = asyncio.run(tm.tm_games(session(), got, revision(), AT, AT))
    assert body == {"state": "not_ready", "words": "This server does not keep these records yet.", "modes": None}


def check_the_look_says_what_is_listed(mp):
    assert look(mp, READY, revision())[0] == OK
    assert look(mp, READY, None)[0] == {"state": "ok", "listed": {}, "ev": None}
    for sql in READY:
        assert look(mp, dict(READY, **{sql: RuntimeError("made up")}), revision())[0] == UNREAD


def check_the_counts_ask_by_the_workers_own_mark(mp):
    """The revision, the code and the list: the text a game judged now carries."""
    db = session({})
    asyncio.run(tm.tm_games(db, OK, revision(), AT, AT))
    (binds,) = [b for sql, b in db.binds if sql == str(cp._cp_text(tm.TM_COUNTS_SQL))]
    assert (binds["ev"], binds["rev"], binds["listed"]) == ("made-up|code|r1", "made-up", ["ffa"])


WORDS = [{"mode": "ffa", "word": w, "n": n} for w, n in (
    ("finding", 1), ("no_finding", 2), ("no_answer", 4), ("answer_not_known", 8), ("judge_again", 16),
    ("waiting", 32), ("made_up", 64))]
RECORDS = [{"mode": "ffa", "kind": "combat", "word": w, "n": n} for w, n in (("given", 5), ("left_early", 2))] + [
    {"mode": "ffa", "kind": "made_up", "word": "not_known", "n": 1}]


def check_the_counts_of_a_mode(mp):
    two, ffa = tm.tm_modes(WORDS, RECORDS, OK["listed"])
    assert (two["mode"], two["games"], two["games_judged"]) == ("ranked_2v2", 0, 0)
    assert (two["by_word"], two["records"], two["kinds_listed"]) == ([], [], [])
    assert (ffa["mode"], ffa["games"], ffa["games_judged"], ffa["games_with_finding"], ffa["games_not_judged"]) == (
        "ffa", 127, 15, 1, 112)
    assert [(w["word"], w["games"]) for w in ffa["by_word"]] == [(w["word"], w["n"]) for w in WORDS]
    assert ffa["by_word"][-1]["words"] is None                         # a word this page does not know is counted
    assert [(r["kind"], r["given"], [(m["word"], m["records"]) for m in r["not_read"]]) for r in ffa["records"]] == [
        ("combat", 5, [("left_early", 2)]), ("made_up", 0, [("not_known", 1)])]


def check_counts_that_were_not_read_are_null(mp):
    good = {tm.TM_COUNTS_SQL: WORDS, tm.TM_RECORDS_SQL: RECORDS}
    assert asyncio.run(tm.tm_games(session(good), OK, revision(), AT, AT))["modes"][1]["games"] == 127
    for sql in good:
        body = asyncio.run(tm.tm_games(session(dict(good, **{sql: RuntimeError("made up")})), OK, revision(), AT, AT))
        assert (body["state"], body["modes"]) == ("unread", None)


def check_the_judged_games_of_each_mode_are_handed_on(mp):
    """What the overview's `modes` and summary are told: by the rule set's word of a mode; not read is no nought."""
    body = asyncio.run(tm.tm_games(session({tm.TM_COUNTS_SQL: WORDS, tm.TM_RECORDS_SQL: RECORDS}), OK, revision(), AT, AT))
    assert tm.tm_judged(body) == {"2v2": 0, "ffa": 15}
    assert tm.tm_judged({"state": "unread", "words": "x", "modes": None}) is None


GAME_SENTENCES = {
    "finding": "Judged: a finding stands.",
    "no_finding": "Judged: no finding.",
    "no_answer": "Judged, but not enough could be read or checked to say that nothing was found.",
    "answer_not_known": "Judged, no finding. Which players an answer was made about was not stored.",
    "judge_again": "Judged before; its records, the list of checks or the code changed since, so it is judged again.",
    "put_off": "The judging did not end. It is tried again a day later.",
    "waiting": "Waiting for its turn.",
    "older_rule_set": "Judged under an older rule set only.",
    "no_record": "Not judged: no card or combat record is tied to it.",
    "no_rule_listed": "Not judged: no check is listed for this mode.",
    "no_rule_set": "Not judged: this server has no rule set loaded.",
    "not_looked_at": "Not judged: the worker has not looked at this game."}
RECORD_SENTENCES = {
    "given": "Record received.",
    "twice": "Two records received. Neither is read.",
    "not_attached": "Record received, but not tied to this game.",
    "not_recording": "No record. The mod version last seen for this player does not send this record, or the player "
                     "has never run the mod.",
    "intake_off": "The server was not taking these records.",
    "left_early": "No record. The player left before the end.",
    "not_known": "No record, cause not known."}
PLAYER_SENTENCES = {
    "finding": "A finding names this player.",
    "no_finding": "Checked, no finding.",
    "no_answer": "Not enough could be read or checked to say that nothing was found about this player.",
    "answer_not_known": "Not known whether this player could be checked.",
    "not_judged": "Not judged."}


def check_every_word_has_its_sentence_and_the_kinds_are_the_records(mp):
    """The sentences are CONTRACT-TEAM.md's, written out here."""
    assert tm.TM_GAME_WORDS == GAME_SENTENCES
    assert tm.TM_RECORD_WORDS == RECORD_SENTENCES
    assert tm.TM_PLAYER_WORDS == PLAYER_SENTENCES
    assert set(tm.TM_JUDGED) < set(GAME_SENTENCES)
    for word in GAME_SENTENCES:
        assert sum(tm._TM_WORD.count("%s '%s'\n" % (at, word)) for at in ("THEN", "ELSE")) >= 1, word
    assert set(tm.TM_KIND_NAMES) == set(tm.TM_KINDS)
    te = pytest.importorskip("team_evidence")
    tp = pytest.importorskip("team_pairs")
    assert tm.TM_KINDS == te.TEAM_KINDS and tuple(cp.PAIR_KINDS) == tuple(tp.KINDS)


# -- the players the findings name ---------------------------------------------------------------------------------

def ranked_read(rows, *, seated=None, limit=50, total=None, mode_rule=False, state="ok"):
    rows = [dict(r, total=total or len(rows)) for r in rows]
    db = session({
        cp.MODE_FINDINGS_SQL: rows,
        tm.TM_SEATED_SQL: [{"n": i} for i in (range(len(rows)) if seated is None else seated)],
        cp.MODE_OTHERS_SQL: [{"id": uuid.UUID(p), "steam_id": s, "display_name": "Made"} for p, s in zip(P, STEAMS)],
        tm.TM_PLAYED_SQL: [{"mode": "ffa", "pid": uuid.UUID(C), "n": 9}]})
    teams = {"ok": dict(OK, listed={}), "not_ready": NOT_READY, "unread": UNREAD}[state]
    return asyncio.run(tm.tm_players(db, teams, revision(rule()), AT, AT, {}, limit)), db


THREE = [stored(n=1), stored(n=2), stored(n=3, details=details(player=B))]


def check_the_players_are_ranked_by_their_findings(mp):
    got, _db = ranked_read(THREE)
    assert [(p["steam_id"], p["findings"], p["games"], p["days"]) for p in got["players"]] == [
        (STEAMS[2], 2, 1, 0), (STEAMS[1], 1, 1, 0)]
    assert got["players"][0]["by_mode"] == [{"mode": "ranked_2v2", "findings": 0, "games_played": 0},
                                            {"mode": "ffa", "findings": 2, "games_played": 9}]
    assert [c["findings"] for c in got["players"][0]["by_cheat"]] == [2]
    assert (got["players_total"], got["more"], got["findings_total"], got["findings_unnamed"], got["scan_capped"]) == (
        2, False, 3, 0, False)
    got, _db = ranked_read(THREE, limit=1)
    assert (len(got["players"]), got["players_total"], got["more"]) == (1, 2, True)


def check_a_cut_scan_is_said(mp):
    assert ranked_read(THREE, total=4)[0]["scan_capped"] is True


def check_a_finding_that_names_nobody_is_counted_apart(mp):
    got, _db = ranked_read(THREE + [stored(n=4, details_text="{}")])
    assert (got["findings_total"], got["findings_unnamed"], got["players_total"]) == (4, 1, 2)
    got, _db = ranked_read(THREE, seated=(0, 1))                       # the third names a player of another game
    assert (got["findings_unnamed"], got["players_total"]) == (1, 1)


def check_nobody_is_claimed_when_nothing_could_be_read(mp):
    for state in ("not_ready", "unread"):
        got, db = ranked_read(THREE, state=state)
        assert (got["state"], got["players"], got["findings_total"], db.sent) == (state, None, None, [])


def check_no_rule_set_makes_no_nought_of_what_was_not_read(mp):
    for teams, want in ((NOT_READY, None), (UNREAD, None), (dict(OK, listed={}), 0)):
        db = session()
        got = asyncio.run(tm.tm_players(db, teams, None, AT, AT, {}, 50))
        assert (got["state"], got["players"], got["players_total"], got["findings_total"], db.sent) == (
            teams["state"], want if want is None else [], want, want, [])


def check_one_date_is_one_day(mp):
    """A finding of the same date in each mode, and one of the next date."""
    days = [({"mode": m, "game_id": GAME, "rule_id": "r1"}, C, d) for m, d in (
        ("2v2", "2026-12-20"), ("ffa", "2026-12-20"), ("ffa", "2026-12-21"))]
    ((pid, a),) = tm.tm_ranked(days, {})
    assert (pid, a["findings"], len(a["days"]), len(a["games"])) == (C, 3, 2, 0)


def check_the_details_are_read_off_the_loop(mp):
    seen = []

    async def off(fn, *args):
        seen.append(fn.__name__)
        return fn(*args)
    mp.setattr(cp, "_cp_off_loop", off)
    ranked_read(THREE)
    assert seen == ["tm_named"]


# -- one game ------------------------------------------------------------------------------------------------------

def check_what_the_judging_says_of_one_player(mp):
    judged = {"combat": {"answered": [A]}, "card": {"records": {}}}
    word = tm.tm_player_word
    assert word(judged, "combat", C, {("combat", C)}) == "finding"
    assert word(judged, "combat", A, set()) == "no_finding"
    assert word(judged, "combat", B, set()) == "no_answer"
    assert word(judged, "card", A, set()) == "answer_not_known"
    assert word({}, "combat", A, set()) == "not_judged"
    # not every finding of the game is in the answer: nobody is said to be without one
    assert word(judged, "combat", A, set(), False) == "answer_not_known"
    assert word(judged, "combat", B, {("combat", B)}, False) == "finding"


def one_game(row, current=True, named=(), mode="ffa"):
    ffa = [{"player_id": uuid.UUID(p), "absent": p == D, "left_early": p == B} for p in P] if mode == "ffa" else []
    return tm.tm_game_players(mode, seats(), ffa, row, set(named), current)


STORED = {"states": json.dumps({A: {"combat": "given", "card": "not_recording"}}),
          "seen": json.dumps({A: {"mod_version": "1.41.0"}}), "judged": json.dumps({"combat": {"answered": [A]}})}


def check_the_players_of_one_game(mp):
    a, b, _c, d = one_game(STORED)
    assert (a["steam_id"], a["seat"], a["team"], a["played"], a["left_early"], a["mod_version_seen"]) == (
        STEAMS[0], 0, None, True, False, "1.41.0")
    assert [(r["kind"], r["word"]) for r in a["records"]] == [("card", "not_recording"), ("combat", "given")]
    assert [(k["kind"], k["word"]) for k in a["checks"]] == [("card", "not_judged"), ("combat", "no_finding")]
    assert (b["left_early"], b["records"], b["mod_version_seen"], d["played"]) == (True, [], None, False)
    assert [p["team"] for p in one_game(STORED, mode="2v2")] == [1, 1, 2, 2]


def check_a_player_who_sat_the_game_out_was_not_judged(mp):
    """D is absent: not judged, but a finding that names D is not hidden. C played, and no answer was made about C."""
    assert [p["checks"][1]["word"] for p in one_game(STORED)[2:]] == ["no_answer", "not_judged"]
    assert one_game(STORED, named={("combat", D)})[3]["checks"][1]["word"] == "finding"


def check_an_old_judging_says_nothing_about_todays_records(mp):
    a, _b, c, _d = one_game(STORED, current=False, named={("combat", C)})
    assert [k["word"] for k in a["checks"]] == ["not_judged", "not_judged"]
    assert [k["word"] for k in c["checks"]] == ["not_judged", "finding"]          # a finding that stands is named


DECLARED = cp.declared_cheats                                # the real one; read_game puts a stand-in there


def game_row(**over):
    return dict({"mode": "ffa", "id": uuid.UUID(GAME), "ended_at": AT, "is_ranked": True, "series_id": None,
                 "valid": True}, **over)


def read_game(mp, rows, answers=None, raw=GAME.replace("-", ""), seen=None, declared=None):
    worker(mp)
    rs = revision(rule())
    mp.setattr(cp, "loaded_rules", lambda: ("loaded", rs, None))

    async def none(*_a):
        return {}
    mp.setattr(cp, "declared_cheats", declared or none)
    db = session({tm.TM_BY_ID_SQL: rows, tm.TM_BY_CODE_SQL: rows, cp.MODE_PLAYERS_SQL: seats(), **READY,
                  tm.TM_FFA_SEATS_SQL: [{"player_id": uuid.UUID(p), "absent": False, "left_early": False} for p in P],
                  **(answers or {})})
    if seen is not None:
        seen.append(db)
    return asyncio.run(tm.tm_game(db, raw, AT))


FULL = {tm.TM_WORD_SQL: [{"word": "finding"}], tm.TM_GAME_FINDINGS_SQL: [stored()], tm.TM_ROW_SQL: [
    dict(STORED, first_seen_at=AT, judged_at=AT, holds=True,
         judged=json.dumps({"combat": {"answered": [A, C],
                                       "counts": {"below_need": 1, "turned": 0, "rule_errors": 0}}}))]}


def check_the_read_of_one_game(mp):
    body = read_game(mp, [game_row()], FULL)
    assert (body["game"]["match_id"], body["game"]["game_id"], body["game"]["mode"], body["game"]["code"]) == (
        None, GAME, "ffa", GAME.replace("-", "")[:12])
    assert [f["scope"] for f in body["mode_findings"]["items"]] == ["mode_pair"]
    t = body["team_game"]
    assert (t["state"], t["word"], t["word_words"], t["kinds_listed"]) == (
        "ok", "finding", "Judged: a finding stands.", ["combat"])
    assert [(n["kind"], n["below_need"], n["turned"], n["rule_errors"]) for n in t["near"]] == [("combat", 1, 0, 0)]
    assert {p["steam_id"]: p["checks"][1]["word"] for p in t["players"]} == dict(
        zip(STEAMS, ("no_finding", "no_answer", "finding", "no_answer")))
    json.dumps(body, allow_nan=False)


def check_a_finding_of_a_game_says_who_ran_a_beta_version(mp):
    """A look that fails leaves the finding, and the answer says that it was not made."""
    ran = [{"game": GAME, "steam_id": STEAMS[1]}]
    by_b = {"who": "other", "words": "beta version, run by Made-up B", "steam_ids": [STEAMS[1]]}
    for rows, want in ((ran, (by_b, True)), ([], (None, True)), (RuntimeError("made up"), (None, False))):
        body = read_game(mp, [game_row()], dict(FULL, **{cp._ob.OB_TABLE_SQL: [{"t": True}],
                                                         cp._ob.OB_BETA_TEAM_SQL: rows}))
        assert [(it["beta"], body["beta_ready"]) for it in body["mode_findings"]["items"]] == [want]


def check_a_judging_that_did_not_end_has_no_time(mp):
    def at(judged, word):
        t = read_game(mp, [game_row()], {tm.TM_WORD_SQL: [{"word": word}], tm.TM_ROW_SQL: [
            dict(STORED, first_seen_at=AT, judged_at=AT, holds=False, judged=json.dumps(judged))]})["team_game"]
        return t["word"], t["judged_at"] is None, t["looked_at"] is None
    assert at({"put_off": "cut"}, "put_off") == ("put_off", True, False)
    assert at({"combat": {"answered": [A]}}, "no_finding") == ("no_finding", False, False)


def check_a_game_that_does_not_count_shows_no_finding(mp):
    for over, word, words in (
            ({"valid": False}, "invalid", "This game was made invalid. What was found in it is not shown."),
            ({"is_ranked": False}, "not_ranked", "Not judged: this game is not ranked.")):
        body = read_game(mp, [game_row(**over)], FULL)
        t = body["team_game"]
        assert (body["mode_findings"], t["word"], t["word_words"]) == (None, word, words)
        assert {k["word"] for p in t["players"] for k in p["checks"]} == {"not_judged"}


def check_a_game_read_before_the_tables_are_there(mp):
    for ready, state, words in (([{"ready": False}], "not_ready", "This server does not keep these records yet."),
                                (RuntimeError("made up"), "unread", "This could not be read this time.")):
        body = read_game(mp, [game_row()], {tm.TM_READY_SQL: ready})
        t = body["team_game"]
        assert (body["mode_findings"], t["state"], t["words"], t["word"]) == (None, state, words, None)
        assert len(t["players"]) == 4
        said = {k["word"] for p in t["players"] for k in p["checks"]}
        assert said == ({"not_judged"} if state == "not_ready" else set())


def by_player(body):
    return {p["steam_id"]: p["checks"][1]["word"] for p in body["team_game"]["players"]}


def check_a_finding_that_cannot_be_read_still_stands_for_its_player(mp):
    """The key names C; the details do not decode. The item marks nobody, and C is not said to be without a finding."""
    body = read_game(mp, [game_row()], dict(FULL, **{tm.TM_GAME_FINDINGS_SQL: [stored(details_text="{}")]}))
    assert [i["unreadable"] for i in body["mode_findings"]["items"]] == [True]
    assert by_player(body)[STEAMS[2]] == "finding" and by_player(body)[STEAMS[0]] == "no_finding"


def check_a_cut_list_of_findings_clears_nobody(mp):
    body = read_game(mp, [game_row()], dict(FULL, **{tm.TM_GAME_FINDINGS_SQL: [stored(total=300)]}))
    assert body["mode_findings"]["total"] == 300
    assert by_player(body) == dict(zip(STEAMS, ("answer_not_known", "answer_not_known", "finding", "answer_not_known")))


def status_of(mp, rows, raw):
    """200, the status of a refusal, or the name of what was raised instead."""
    try:
        read_game(mp, rows, FULL, raw=raw)
    except HTTPException as e:
        return e.status_code
    except Exception as e:             # noqa: BLE001 -- told by its name, so that the check fails by its assertion
        return type(e).__name__
    return 200


def check_an_id_the_look_cannot_answer_is_not_found(mp):
    """No game, a code of two games, a look that fails: what the 1v1 look alone said of the id."""
    for raw in (GAME.replace("-", ""), GAME.replace("-", "")[:12]):
        got = [status_of(mp, rows, raw) for rows in (
            [game_row()], [], [game_row(), game_row()], RuntimeError("made up"))]
        assert got == [200, 404, 404, 404], raw


def check_the_rest_of_the_game_read_has_the_reads_own_time(mp):
    seen = []
    read_game(mp, [game_row()], FULL, seen=seen)
    sent = seen[0].binds
    at = [i for i, (sql, _b) in enumerate(sent) if sql == str(cp._cp_text(cp.MODE_PLAYERS_SQL))][0]
    last = [b for sql, b in sent[:at] if sql == str(cp._cp_text(cp.MODE_LIMIT_SQL))][-1]
    assert last == {"ms": str(cp.CP_STATEMENT_TIMEOUT_MS)}


def limits_of(db):
    """[(the time limit in force, or None, the statement)] of what was sent, the limits' own statements left out."""
    out, last = [], None
    for sql, binds in db.binds:
        if sql == str(cp._cp_text(cp.MODE_LIMIT_SQL)):
            last = binds["ms"]
        else:
            out.append((last, sql))
            last = None
    return out


def check_the_judging_of_a_game_has_a_short_time_and_the_page_gets_its_own_back(mp):
    """A limit stands before each statement of the judging, the two of the declared cheats among them; the players'
    first statement and whatever comes after the judging have the page's own."""
    own, seen = str(cp.CP_STATEMENT_TIMEOUT_MS), []
    read_game(mp, [game_row()], dict(FULL, **{cp.RULE_CHEAT_TABLE_SQL: [{"t": True}]}), seen=seen, declared=DECLARED)
    sent = limits_of(seen[0])
    asked = [sql for _ms, sql in sent]
    assert sent[asked.index(str(cp._cp_text(cp.MODE_PLAYERS_SQL)))][0] == own
    judging = sent[asked.index(str(cp._cp_text(tm.TM_WORD_SQL))):]
    assert str(cp._cp_text(cp.RULE_CHEAT_SQL)) in [sql for _ms, sql in judging]
    assert all(ms is not None and int(ms) <= cp.CP_MODE_MS for ms, _sql in judging)
    assert seen[0].binds[-1] == (str(cp._cp_text(cp.MODE_LIMIT_SQL)), {"ms": own})


def check_a_judging_that_fails_leaves_the_game_and_its_players(mp):
    """Whichever statement fails: nothing is said of the judging, "not judged" neither."""
    for sql in (tm.TM_WORD_SQL, tm.TM_ROW_SQL, tm.TM_GAME_FINDINGS_SQL):
        body = read_game(mp, [game_row()], dict(FULL, **{sql: RuntimeError("made up")}))
        t = body["team_game"]
        assert (body["game"]["game_id"], body["mode_findings"], t["state"], t["words"], t["word"], t["word_words"]) == (
            GAME, None, "unread", "This could not be read this time.", None, None)
        assert [(p["steam_id"], p["checks"], p["records"]) for p in t["players"]] == [(s, [], []) for s in STEAMS]
        assert (t["near"], t["judged_at"]) == ([], None)



CHECKS = {n[6:]: f for n, f in list(globals().items()) if n.startswith("check_")}


@pytest.mark.parametrize("name", sorted(CHECKS))
def test_the_rule_holds(monkeypatch, name):
    CHECKS[name](monkeypatch)


# (name, module, its function or statement or table, the text there, the text without the rule, the check)
MUTANTS = [
    ("day-form", cp, "mode_item", 'pair_marked(row, details) if one_game else mode_marked(row, details)',
     "mode_marked(row, details)", "an_entry_names_the_player_and_whose_records_show_it"),
    ("key-game-free", cp, "pair_marked", 'or parts[1] != str(row.get("game_id")) ', "",
     "a_row_that_disagrees_with_itself_names_nobody"),
    ("key-player-free", cp, "pair_marked", ' or details.get("player") != parts[3]', "",
     "a_row_that_disagrees_with_itself_names_nobody"),
    ("not-in-the-game", cp, "mode_item", 'if got and got[0] not in {str(p["pid"]) for p in seats}:', "if False:",
     "a_player_who_is_not_in_the_game_marks_nobody"),
    ("posted", cp, "mode_item", 'if one_game and check["grade"] == "posts":', "if False:",
     "no_finding_of_a_game_is_called_posted"),
    ("own-alone-unsaid", cp, "pair_words", "if not n:", "if False:", "whose_records_show_it_is_said_in_words"),
    ("no-day-check-no-read", cp, "mode_findings", 'if rs is None or teams is None or teams["state"] == "not_ready":',
     "if True:", "game_findings_are_read_without_a_day_check"),
    ("unread-is-empty", cp, "mode_findings", 'teams["state"] == "not_ready"', 'teams["state"] != "ok"',
     "a_failed_look_leaves_the_list_to_the_findings_own_statement"),
    ("list-unheard", cp, "page_modes", " | set(listed or ())", "", "a_mode_is_judged_while_the_list_names_it"),
    ("list-uncounted", cp, "mode_sign", " | set(MODE_NAMES if listed is None else listed)", "",
     "a_mode_is_judged_while_the_list_names_it"),
    ("bound-unsaid", cp, "mode_item", "units, shown, {}, least)", "units, shown, {}, ())",
     "a_lower_bound_is_said_as_one"),
    ("unread-is-not-yet", cp, "page_modes", 'if listed is None and m["mode"] in names else dict(m)',
     "if False else dict(m)", "a_list_that_could_not_be_read_makes_no_mode_judged"),
    ("unread-uncounted", cp, "mode_sign", "MODE_NAMES if listed is None else listed", "listed or ()",
     "a_list_that_could_not_be_read_makes_no_mode_judged"),
    ("unread-is-nothing-listed", tm, "tm_listed", 'teams["state"] == "unread" and rs is not None', "False",
     "a_list_that_could_not_be_read_makes_no_mode_judged"),
    ("no-rule-set-unread", tm, "tm_listed", " and rs is not None", "",
     "a_list_that_could_not_be_read_makes_no_mode_judged"),
    ("no-ready", tm, "_tm_look", 'if not rows or rows[0]["ready"] is not True:', "if False:",
     "a_server_without_the_tables_says_so_and_asks_no_more"),
    ("unread-is-not-ready", tm, "tm_look", '{"state": "unread",', '{"state": "not_ready",',
     "the_look_says_what_is_listed"),
    ("mark-by-revision", tm, "_tm_binds", '"ev": teams["ev"]', '"ev": rs.rev',
     "the_counts_ask_by_the_workers_own_mark"),
    ("again-is-judged", tm, "tm_modes", 'judged = sum(games.get(w, 0) for w in TM_JUDGED)',
     'judged = sum(games.get(w, 0) for w in TM_JUDGED + ("judge_again",))', "the_counts_of_a_mode"),
    ("unknown-word-dropped", tm, "tm_words", " + sorted(w for w in counts if w not in table)", "",
     "the_counts_of_a_mode"),
    ("failed-count-zero", tm, "tm_games", 'else dict(tm_state({"state": "unread"}), modes=None)',
     "else dict(body, modes=[])", "counts_that_were_not_read_are_null"),
    ("cut-unsaid", tm, "tm_players", '"scan_capped": total > len(rows)', '"scan_capped": False', "a_cut_scan_is_said"),
    ("unnamed-unsaid", tm, "tm_players", '"findings_unnamed": len(rows) - len(named)', '"findings_unnamed": 0',
     "a_finding_that_names_nobody_is_counted_apart"),
    ("seat-unchecked", tm, "tm_players", "if i in seated]", "]", "a_finding_that_names_nobody_is_counted_apart"),
    ("more-unsaid", tm, "tm_players", '"more": len(ranked) > limit', '"more": False',
     "the_players_are_ranked_by_their_findings"),
    ("unread-is-nobody", tm, "tm_players", 'if teams["state"] == "unread":', "if False:",
     "nobody_is_claimed_when_nothing_could_be_read"),
    ("on-the-loop", tm, "tm_players", "await _tm_cp._cp_off_loop(tm_named, rows)", "tm_named(rows)",
     "the_details_are_read_off_the_loop"),
    ("no-answer-is-no-finding", tm, "tm_player_word", 'return "no_finding" if pid in who else "no_answer"',
     'return "no_finding"', "what_the_judging_says_of_one_player"),
    ("not-stored-is-no-answer", tm, "tm_player_word", 'return "answer_not_known"', 'return "no_answer"',
     "what_the_judging_says_of_one_player"),
    ("cut-list-clears", tm, "tm_player_word", " or not whole", "", "what_the_judging_says_of_one_player"),
    ("cut-list-unseen", tm, "tm_game", 'whole = findings["total"] <= len(stored)', "whole = True",
     "a_cut_list_of_findings_clears_nobody"),
    ("unreadable-names-nobody", tm, "tm_game", 'named = {tuple(r["dedup_key"].split("|")[2:]) for r in stored}',
     'named = {(r["dedup_key"].split("|")[2], p) for r, p, _d in tm_named(stored)}',
     "a_finding_that_cannot_be_read_still_stands_for_its_player"),
    ("short-time-left-on", tm, "tm_game", "await own_limit()\n    seats = ", "seats = ",
     "the_rest_of_the_game_read_has_the_reads_own_time"),
    ("declared-without-the-limit", tm, "tm_game", "declared_cheats(db, rev, read)", "declared_cheats(db, rev)",
     "the_judging_of_a_game_has_a_short_time_and_the_page_gets_its_own_back"),
    ("page-limit-not-back", tm, "tm_game", "await own_limit()\n        if got is None:", "if got is None:",
     "the_judging_of_a_game_has_a_short_time_and_the_page_gets_its_own_back"),
    ("unread-is-not-judged", tm, "tm_game", 'if teams["state"] == "unread":', "if False:",
     "a_judging_that_fails_leaves_the_game_and_its_players"),
    ("old-judging-speaks", tm, "tm_game_players", "judged if current and played else {}", "judged if played else {}",
     "an_old_judging_says_nothing_about_todays_records"),
    ("sat-out-judged", tm, "tm_game_players", "judged if current and played else {}", "judged if current else {}",
     "a_player_who_sat_the_game_out_was_not_judged"),
    ("put-off-timed", tm, "tm_game", 'None if "put_off" in judged else iso(row.get("judged_at"))',
     'iso(row.get("judged_at"))', "a_judging_that_did_not_end_has_no_time"),
    ("day-per-mode", tm, "tm_ranked", 'a["days"].add(day)', 'a["days"].add((r["mode"], day))', "one_date_is_one_day"),
    ("no-rule-set-nought", tm, "tm_players", 'if teams["state"] == "not_ready" and not _tm_cp.day_modes(rs):',
     'if rs is not None and teams["state"] == "not_ready" and not _tm_cp.day_modes(rs):',
     "no_rule_set_makes_no_nought_of_what_was_not_read"),
    ("not-read-is-nought", tm, "tm_judged", "return None", "return {m: 0 for m in _tm_cp.MODE_NAMES}",
     "the_judged_games_of_each_mode_are_handed_on"),
    ("absent-played", tm, "tm_game_players", '(pid in sat and not sat[pid]["absent"])', "(pid in sat)",
     "the_players_of_one_game"),
    ("invalid-shown", tm, "tm_game", 'elif g["valid"] is not True:', "elif False:",
     "a_game_that_does_not_count_shows_no_finding"),
    ("unranked-shown", tm, "tm_game", 'if g["is_ranked"] is not True:', "if False:",
     "a_game_that_does_not_count_shows_no_finding"),
    ("first-of-two", tm, "tm_game", "if rows is None or len(rows) != 1:", "if not rows:",
     "an_id_the_look_cannot_answer_is_not_found"),
    ("failed-look-goes-out", tm, "tm_game", "await _tm_cp._mode_apart(db, find)",
     "await find(lambda sql, binds: _tm_cp._cp_rows(db, sql, binds))", "an_id_the_look_cannot_answer_is_not_found"),

]


@pytest.mark.parametrize("name,mod,where,old,new,check", MUTANTS, ids=[m[0] for m in MUTANTS])
def test_a_mutant_is_caught(monkeypatch, name, mod, where, old, new, check):
    source = inspect.getsource(getattr(mod, where))
    assert source.count(old) == 1, "the mutant's text is not there exactly once"
    with monkeypatch.context() as mp:
        CHECKS[check](mp)                                              # green on the module itself
    made = {}
    exec(compile(source.replace(old, new), "<mutant>", "exec", dont_inherit=True), mod.__dict__, made)
    monkeypatch.setattr(mod, where, made[where])
    with pytest.raises(AssertionError):
        CHECKS[check](monkeypatch)

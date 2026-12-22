"""team_attach and rule_pair without a database: which record belongs to which
game, why a record is not there, what a finding keeps, and the list's checks.

Every id, time, version and number is made up. MUTANTS names, for each rule, the
module's text without it; the check must then fail by its own assertion."""

import json
import os
import sys
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import rule_pair as rp  # noqa: E402
import team_attach as ta  # noqa: E402
import team_evidence as te  # noqa: E402
import team_pairs as tp  # noqa: E402
import test_team_pairs as ttp  # noqa: E402

A, B, C, D, E = "ABCDE"


def game(gid="g1", reporter=A, key="room_120000", players=(A, B, C, D), gone=()):
    return {"id": gid, "reporter": reporter, "key": key, "players": list(players),
            "team": {A: 1, B: 1, C: 2, D: 2}, "gone": list(gone), "valid": True}


def rec(rid, seat, key, t0=None, kind="combat", match_id=None, conflict=False):
    return {"id": rid, "kind": kind, "key": key, "seat": seat, "match_id": match_id,
            "conflict": conflict, "t0": t0}


def ids(records):
    return sorted(r["id"] for r in records)


# -- which game ------------------------------------------------------------------

def check_an_ffa_record_needs_the_key_and_a_player_of_the_game():
    records = [rec(1, A, "room_000007"), rec(2, B, "room_000008"), rec(3, E, "room_000007")]
    assert ids(ta.fits_ffa(game(), "room_000007", records)) == [1]


def check_the_reporters_record_is_the_anchor():
    records = [rec(1, A, "room_120000", 5000), rec(2, B, "room_120001", 6000), rec(3, E, "room_120001", 6000)]
    assert ids(ta.fits_2v2(game(), [game()], records, 60)) == [1, 2]
    assert ids(ta.fits_2v2(game(), [game()], records, None)) == [1]            # the anchor rule alone
    assert ids(ta.fits_2v2(game(), [game()], records[1:], 60)) == []           # no anchor, no game


def check_a_start_time_must_lie_near_the_anchor():
    records = [rec(1, A, "room_120000", 5000), rec(2, B, "room_120001", 65000), rec(3, C, "room_120301", 65001)]
    assert ids(ta.fits_2v2(game(), [game()], records, 60)) == [1, 2]


def check_a_record_opened_on_a_return_is_not_the_next_games():
    """B comes back to g1 half a minute before g2 begins, and B's own record of g2 is missing. Also the other way
    round: the reporter comes back, so g1 carries that late start, and g2 has no record of its reporter."""
    games = [game(), game("g2", key="room_121020")]
    records = [rec(1, A, "room_120000", 100000), rec(2, A, "room_121020", 720000), rec(3, B, "room_120950", 690000)]
    assert [ids(ta.fits_2v2(g, games, records, ta.START_APART_S)) for g in games] == [[1], [2]]
    games = [game(key="room_120950"), game("g2", key="room_121020")]
    records = [rec(1, A, "room_120950", 690000), rec(2, B, "room_121020", 720000), rec(3, C, "room_121021", 721000)]
    assert [ids(ta.fits_2v2(g, games, records, ta.START_APART_S)) for g in games] == [[1], []]


def check_a_record_near_two_games_belongs_to_neither():
    games = [game(), game("g2", key="room_120100")]
    records = [rec(1, A, "room_120000", 5000), rec(2, A, "room_120100", 25000), rec(3, B, "room_120001", 15000)]
    assert [ids(ta.fits_2v2(g, games, records, 60)) for g in games] == [[1], [2]]


def check_the_room_clock_wraps():
    assert ta.wrap_ms(-2 ** 31 + 5, 2 ** 31 - 5) == 10 and ta.wrap_ms(2 ** 31 - 5, -2 ** 31 + 5) == -10
    assert ta.wrap_ms(7, 3) == 4 and ta.wrap_ms(3, 7) == -4


def check_a_kind_without_a_start_time_uses_its_players_other_record():
    records = [rec(1, A, "room_120000", 5000), rec(2, B, "room_120001", 6000),
               rec(3, B, "room_120001", None, "card"), rec(4, C, "room_120002", None, "card"),
               rec(5, D, "room_120003", 0)]                                    # a zero is no reading
    assert ids(ta.fits_2v2(game(), [game()], records, 60)) == [1, 2, 3]


def check_two_games_with_one_anchor_take_nothing():
    games = [game(), game("g2")]
    assert ids(ta.fits_2v2(game(), games, [rec(1, A, "room_120000", 5000)], 60)) == []


def check_a_record_with_a_game_is_not_given_to_another():
    given, twice = ta.choose(game(), [rec(1, A, "k", match_id="g2"), rec(2, B, "k", match_id="g1"), rec(3, C, "k")])
    assert ids(given) == [2, 3] and twice == []


def check_two_records_of_one_kind_are_neither_read():
    given, twice = ta.choose(game(), [rec(1, A, "k"), rec(2, A, "k2"), rec(3, A, "k", kind="card")])
    assert ids(given) == [3] and twice == [("combat", A)]


def check_the_index_holds_the_room_of_a_key():
    sql_dir = os.path.join(HERE, "..", "sql")
    (name,) = [n for n in os.listdir(sql_dir) if n.endswith("_team_evidence_games.sql") and n[0].isdigit()]
    with open(os.path.join(sql_dir, name), encoding="utf-8") as f:
        ddl = f.read()
    assert "ON team_evidence (%s);" % ta.ROOM.replace("e.evidence_key", "evidence_key") in ddl
    assert ta.ROOM == "left(e.evidence_key, -%d)" % len("_" + "0" * ta.KEY_DIGITS)
    for sql in (ta.RECORDS_2V2, ta.RECORDS_FFA, ta.ATTACH_CANDIDATES):
        assert ta.ROOM + " = " in sql.text


# -- the record that is not there ----------------------------------------------------

def cause(kind="combat", player=A, seen=None, loose=(), sent=(), gone=(), intake_off=False, first="1.42.0"):
    saved = ta.RECORDS_FROM[kind]
    ta.RECORDS_FROM[kind] = first
    try:
        return ta.missing_cause(kind, player, seen={player: seen}, loose=set(loose), sent=set(sent), gone=gone,
                                intake_off=intake_off)
    finally:
        ta.RECORDS_FROM[kind] = saved


NEW = {"mod_version": "1.42.0", "mod_seen_at": "2026-12-01", "last_seen": "2026-12-20"}
OLD = dict(NEW, mod_version="1.41.9")
NEVER = {"mod_version": None, "mod_seen_at": None, "last_seen": "2026-12-20"}


def check_not_recording_is_said_only_where_it_is_proved():
    assert cause(seen=OLD) == cause(seen=NEVER) == "not_recording"
    assert cause(seen=NEW) == cause(seen=dict(NEW, mod_version="1.100.0")) == "not_known"
    assert cause(seen=dict(NEVER, mod_seen_at="2026-12-01")) == "not_known"      # ran it once, version not stored
    assert cause(seen=dict(NEW, mod_version="odd")) == "not_known"
    assert cause(seen=None) == "not_known"                                       # nothing stored proves nothing


def check_no_released_version_sends_a_record_yet():
    assert cause(seen=NEW, first=None) == "not_recording"
    assert set(ta.RECORDS_FROM) == set(te.TEAM_KINDS) and set(ta.RECORDS_FROM.values()) == {None}


def check_a_stored_record_is_never_called_not_recording():
    assert cause(seen=NEVER, loose=[("combat", A)]) == "not_attached"


def check_a_record_speaks_before_a_version():
    mine = ("combat", A)
    for seen in (OLD, NEVER, dict(NEW, mod_version="odd"), dict(NEW, mod_version=None), None):
        for first in ("1.42.0", None):
            assert cause(seen=seen, sent=[mine], first=first) == "not_known"
            assert cause(seen=seen, loose=[mine], sent=[mine], first=first) == "not_attached"
            for given, twice, word in (([rec(1, A, "k")], [], "given"), ([], [mine], "twice")):
                saved, ta.RECORDS_FROM["combat"] = ta.RECORDS_FROM["combat"], first
                try:
                    states = ta.record_states(game(), given, twice, seen={A: seen}, loose=set(), sent={mine},
                                              intake_off=False)
                finally:
                    ta.RECORDS_FROM["combat"] = saved
                assert states[A]["combat"] == word
    assert cause(seen=OLD, sent=[("card", A), ("combat", B)]) == "not_recording"     # another kind, another player


def check_the_other_causes():
    assert cause(seen=NEW, intake_off=True) == "intake_off"
    assert cause(seen=NEW, gone=[A]) == "left_early" and cause(seen=NEW, gone=[B]) == "not_known"


def check_every_cause_is_a_word_of_team_pairs():
    assert {"not_attached", "not_recording", "intake_off", "left_early", "not_known"} <= set(tp.ABSENT)
    states = ta.record_states(game(), [rec(1, A, "k")], [("card", B)], seen={}, loose=set(), sent=set(),
                              intake_off=False)
    assert states[A]["combat"] == "given" and states[B]["card"] == "twice"
    assert set(states) == {A, B, C, D} and all(set(s) == set(te.TEAM_KINDS) for s in states.values())


def check_a_loose_record_of_a_room_with_two_games_names_none():
    records = [rec(1, A, "k"), rec(2, B, "k", match_id="g1")]
    assert ta.loose_records("ffa", game(), [game()], records, []) == {("combat", A)}
    assert ta.loose_records("2v2", game(), [game()], records, []) == {("combat", A)}
    assert ta.loose_records("2v2", game(), [game(), game("g2")], records, []) == set()


def check_the_signature_moves_with_what_the_judging_rests_on():
    base = ta.signature([rec(1, A, "k"), rec(2, B, "k")], [], False)
    assert ta.signature([rec(2, B, "k"), rec(1, A, "k")], [], False) == base and len(base) == 64
    others = [ta.signature([rec(1, A, "k")], [], False), ta.signature([rec(1, A, "k"), rec(2, B, "k")], [], True),
              ta.signature([rec(1, A, "k"), rec(2, B, "k", conflict=True)], [], False),
              ta.signature([rec(1, A, "k"), rec(2, B, "k")], [("combat", C)], False)]
    assert len({base, *others}) == 5


# -- judging and what is kept -------------------------------------------------------------

def load(mode="ffa", late_over=False, records=(), players=(A, B, C, D), **over):
    return dict({"mode": mode, "id": "g1", "game": game(players=players), "records": list(records), "registry": {},
                 "signature": "s", "late_over": late_over, "absent": {}, "pools_missing": []}, **over)


ENTRIES = [dict(ttp.listed(ttp.AIM, mode=m), most=0.6) for m in tp.MODES] \
    + [dict(ttp.listed(ttp.DUP, mode=m), most=0.7) for m in tp.MODES]


def asked(mode, late_over):
    calls, real = {}, tp.judge_game
    tp.judge_game = lambda *a, **kw: calls.setdefault(a[4][0]["kind"], kw)
    try:
        ta.judge_load(load(mode, late_over), None, ENTRIES, None)
    finally:
        tp.judge_game = real
    return calls


def check_only_a_late_combat_pair_is_judged_from_one_record():
    assert [asked("ffa", late)[kind]["one_sided"] for late in (False, True) for kind in ("card", "combat")] \
        == [False, False, False, True]


def check_a_third_hand_is_no_loss_in_2v2_only():
    assert asked("2v2", False)["card"]["uncounted"] == ("hd",)
    assert asked("ffa", False)["card"]["uncounted"] == () == asked("2v2", False)["combat"]["uncounted"]
    assert asked("ffa", False)["card"]["most"] == 0.7 and asked("ffa", False)["combat"]["most"] == 0.6


def check_the_judging_stops_when_it_is_told():
    players = ttp.P[:4]
    records = ttp.combat_game(players, hits={(players[0], players[1])})
    held = load(records=records, players=players)
    assert ttp.found(ta.judge_load(held, ttp.ruleset(), ENTRIES, lambda: False)["combat"]) == [(ttp.AIM, players[1])]
    said = iter([False, True])
    with pytest.raises(tp.Stopped):
        ta.judge_load(held, ttp.ruleset(), ENTRIES, lambda: next(said))


def finding(n, size=1):
    return {"kind": "combat", "rule": "r", "player": B, "asked": [A], "witnesses": [A], "own": False,
            "own_asked": True, "items": [{"show": {"v": "x" * size + str(i)}, "with": [A], "n": 1} for i in range(n)]}


def check_a_findings_items_have_a_ceiling_and_it_says_so():
    few = ta.finding_details(finding(3), [A], False)
    assert len(few["items"]) == 3 and "items_cut" not in few and few["records"] == [A]
    many = ta.finding_details(finding(50), [A], True)
    assert len(many["items"]) == ta.ITEMS_MAX and many.get("items_cut") == 50 - ta.ITEMS_MAX


def check_a_findings_details_have_a_size():
    big = ta.finding_details(finding(10, 1500), [A], False)
    assert len(json.dumps(big)) <= ta.DETAILS_MAX_BYTES and big["items"]
    assert big["items_cut"] == 10 - len(big["items"]) > 0
    assert ta.finding_details(finding(1, 9000), [A], False)["items"] == []


# -- the list ------------------------------------------------------------------------------

def listing(*pairs, rev="abc"):
    return {"rules_rev": rev, "pairs": list(pairs)}


def refused(doc):
    rs = ttp.ruleset()
    rs.rev = "abc"
    try:
        rp.check_list(doc, rs)
    except rp.RulePairRefused as r:
        return r.why
    return None


def check_the_list_is_checked_against_the_revision():
    good = dict(ttp.listed(ttp.AIM), most=0.6)
    assert refused(listing(good, dict(good, mode="2v2", most=0.9))) is None
    assert refused(listing(good, rev="other")) == "revision_mismatch"
    assert refused(listing(dict(good, rule_id="nope"))) == "unknown_rule"
    assert refused(listing(dict(good, kind="card"))) == "rule_kind"
    assert refused(listing(dict(good, mode="1v2"))) == "mode_or_about"
    assert refused(listing(dict(good, need=True))) == refused(listing(dict(good, need=10))) == "need"
    assert refused(listing(dict(good, most=0))) == refused(listing(dict(good, most=1.1))) == "most"
    assert refused(listing(good, good)) == "listed_twice"
    assert refused(listing(dict(good, more=1))) == "entry_keys"


def check_one_kind_and_mode_has_one_most():
    good = dict(ttp.listed(ttp.AIM), most=0.6)
    assert refused(listing(good, dict(ttp.listed(ttp.REFUSED), most=0.7))) == "most_differs"


def check_a_key_written_twice_is_refused():
    try:
        rp.parse_list(b'{"rules_rev": "a", "rules_rev": "b", "pairs": []}')
    except rp.RulePairRefused as r:
        assert r.why == "duplicate_key"
    else:
        raise AssertionError("taken")


CHECKS = {name[6:]: fn for name, fn in list(globals().items()) if name.startswith("check_")}

ATTACH, PAIR, PAIRS = "team_attach", "rule_pair", "team_pairs"
MUTANTS = [
    ("ffa-anyone", ATTACH, ' and r["seat"] in game["players"]]', "]",
     "an_ffa_record_needs_the_key_and_a_player_of_the_game"),
    ("wide-start", ATTACH, "START_APART_S = 5\n", "START_APART_S = 60\n",
     "a_record_opened_on_a_return_is_not_the_next_games"),
    ("any-start", ATTACH, "abs(wrap_ms(at, start)) <= apart_s * 1000", "True", "a_start_time_must_lie_near_the_anchor"),
    ("stranger-tied", ATTACH, 'if r["seat"] not in game["players"]:', "if False:",
     "the_reporters_record_is_the_anchor"),
    ("nearest-of-two", ATTACH, 'if near == [game["id"]]:', 'if game["id"] in near:',
     "a_record_near_two_games_belongs_to_neither"),
    ("no-wrap", ATTACH, "return (a - b + 2 ** 31) % 2 ** 32 - 2 ** 31", "return a - b", "the_room_clock_wraps"),
    ("zero-is-a-start", ATTACH, 'if r["kind"] == kind and r["t0"]:',
     'if r["kind"] == kind and r["t0"] is not None:',
     "a_kind_without_a_start_time_uses_its_players_other_record"),
    ("anchor-not-single", ATTACH, "for g in games) != 1:", "for g in games) < 1:",
     "two_games_with_one_anchor_take_nothing"),
    ("other-room", ATTACH, "KEY_DIGITS = 6 ", "KEY_DIGITS = 7 ", "the_index_holds_the_room_of_a_key"),
    ("moved", ATTACH, 'if r["match_id"] in (None, game["id"]):', "if True:",
     "a_record_with_a_game_is_not_given_to_another"),
    ("first-of-two", ATTACH, "if len(rs) == 1]", "]", "two_records_of_one_kind_are_neither_read"),
    ("last-seen-asked", ATTACH, 'return seen.get("mod_seen_at") is None', "return True",
     "not_recording_is_said_only_where_it_is_proved"),
    ("released-unknown", ATTACH, "    if first is None:\n        return True", "    if first is None:\n        return False",
     "no_released_version_sends_a_record_yet"),
    ("stored-not-asked", ATTACH, "if (kind, player) in loose:", "if False:",
     "a_stored_record_is_never_called_not_recording"),
    ("version-before-record", ATTACH, "if (kind, player) not in sent and not_recording(", "if not_recording(",
     "a_record_speaks_before_a_version"),
    ("switch-not-asked", ATTACH, "    if intake_off:", "    if False:", "the_other_causes"),
    ("twice-is-given", ATTACH, '"twice" if (kind, p) in twice else ', "", "every_cause_is_a_word_of_team_pairs"),
    ("loose-anywhere", ATTACH, 'if mode == "2v2" and len(games) != 1:', "if False:",
     "a_loose_record_of_a_room_with_two_games_names_none"),
    ("conflict-unsigned", ATTACH, '[r["id"], bool(r["conflict"])]', '[r["id"]]',
     "the_signature_moves_with_what_the_judging_rests_on"),
    ("early-one-sided", ATTACH, 'one_sided=kind == "combat" and load["late_over"], absent',
     'one_sided=kind == "combat", absent', "only_a_late_combat_pair_is_judged_from_one_record"),
    ("hand-always-uncounted", ATTACH, 'if kind == "card" and load["mode"] == "2v2" else ()', 'if kind == "card" else ()',
     "a_third_hand_is_no_loss_in_2v2_only"),
    ("never-stopped", PAIRS, "if stop is not None and stop():", "if False:", "the_judging_stops_when_it_is_told"),
    ("cut-unsaid", ATTACH, 'out["items_cut"] = cut', "pass", "a_findings_items_have_a_ceiling_and_it_says_so"),
    ("no-size", ATTACH, "or len(json.dumps(out)) <= DETAILS_MAX_BYTES:", "or True:", "a_findings_details_have_a_size"),
    ("other-revision", PAIR, 'if doc.get("rules_rev") != rs.rev or not isinstance(rs.rev, str):', "if False:",
     "the_list_is_checked_against_the_revision"),
    ("two-mosts", PAIR, '!= float(e["most"]):', "is None:", "one_kind_and_mode_has_one_most"),
    ("last-key-wins", PAIR, "if len(out) != len(pairs):", "if False:", "a_key_written_twice_is_refused"),
]


@pytest.mark.parametrize("name", sorted(CHECKS))
def test_the_module_holds(name):
    CHECKS[name]()


@pytest.mark.parametrize("name,module,old,new,check", MUTANTS, ids=[m[0] for m in MUTANTS])
def test_a_mutant_is_caught(monkeypatch, name, module, old, new, check):
    with open(os.path.join(HERE, "..", "api", module + ".py"), encoding="utf-8") as f:
        source = f.read()
    assert source.count(old) == 1, "the mutant's text is not in the module exactly once"
    CHECKS[check]()                                                  # green on the module itself
    mutant = types.ModuleType(module + "_mutant")
    mutant.__file__ = os.path.join(HERE, "..", "api", module + ".py")
    exec(compile(source.replace(old, new), module + "_mutant.py", "exec", dont_inherit=True), mutant.__dict__)
    here = {ATTACH: "ta", PAIR: "rp", PAIRS: "tp"}[module]
    monkeypatch.setattr(sys.modules[__name__], here, mutant)
    if module == PAIRS:
        monkeypatch.setattr(ta, "tp", mutant)
    with pytest.raises((AssertionError, pytest.fail.Exception)):
        CHECKS[check]()

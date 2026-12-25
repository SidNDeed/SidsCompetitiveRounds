"""R-009, server part: what one player's game counted about the other player.

A 1v1 report may carry five `seen_*` values. They are stored on the side of
the player who did not report, shown in the session report asked for with
stats=1 as state "seen", and read by nothing else. No database: the harness
and the fixture world are test_session_report.py's; test_seen_play_pg.py holds
the same rules against a real PostgreSQL.

Each rule's check is a function, run once on the real code (green) and once on
a mutant of it (red with that check's own message).
"""
import copy
import hashlib
import hmac
import inspect
import json
import re
import types
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import Boolean, Integer, insert
from sqlalchemy.dialects import postgresql

import aim_normal
import main
import models
import seen_play
import test_lifetime_both_seats_pg as both
import test_session_report as sr
import test_session_stats_route as ssr
from net_seat_contract import old_match_body
from schemas import MatchReport
from test_session_stats_build import _schemas_from

BACKEND = Path(__file__).resolve().parents[1]
API = BACKEND / "api"

COUNTS = ("bullets_fired", "bullets_hit", "blocks_activated", "blocks_successful")
FIELDS = tuple("seen_" + c for c in COUNTS)
COLUMNS = {f"{s}_{c}" for s in ("p1", "p2") for c in FIELDS + ("seen_blocks_about",)}
SENT = {"seen_bullets_fired": 41, "seen_bullets_hit": 17, "seen_blocks_activated": 9,
        "seen_blocks_successful": 5, "seen_blocks_about": True}
PART = {"state": "seen", "shots": 41, "hits": 17, "used": 9, "ok": 5, "about": True}


def _report(**extra):
    return MatchReport.model_validate({**old_match_body(), **extra})


def _mutant(old, new):
    """seen_play.py with `old`, standing once, replaced by `new`."""
    src = (API / "seen_play.py").read_text(encoding="utf-8").replace("\r\n", "\n")
    assert src.count(old) == 1, (src.count(old), old)
    mod = types.ModuleType("seen_play_mutant")
    exec(compile(src.replace(old, new), "seen_play_mutant", "exec"), mod.__dict__)
    return mod


# -- the request -----------------------------------------------------------------------

def test_an_old_clients_report_is_accepted_and_leaves_every_seen_column_null():
    report = _report()
    for name in FIELDS + ("seen_blocks_about",):
        assert not MatchReport.model_fields[name].is_required(), name
        assert getattr(report, name) is None, name
    assert seen_play.seenplay_columns(report, True) == dict.fromkeys(COLUMNS)


@pytest.mark.parametrize("name", FIELDS)
def test_each_count_takes_a_whole_number_from_0_to_a_million(name):
    for ok in (0, 1_000_000, None):
        assert getattr(_report(**{name: ok}), name) == ok
    for about in (True, False, None):
        assert _report(seen_blocks_about=about).seen_blocks_about is about


BAD_COUNTS = (-1, 1_000_001, 10 ** 30, True, False, "12", "x", "", 1.5, float("nan"), float("inf"), [], {})
BAD_ABOUTS = (0, 1, 1.0, "true", "", float("nan"), [], {})
BAD = [(name, v) for name in FIELDS for v in BAD_COUNTS] + [("seen_blocks_about", v) for v in BAD_ABOUTS]


def _accepted(cls, body):
    """The report the class makes of the body, or a failed check when it
    refuses it (the route would answer 422 and the result would be lost)."""
    try:
        return cls.model_validate(body)
    except ValidationError as ex:
        raise AssertionError("a bad side figure cost the match report") from ex


def _check_bad_value(cls, name, bad):
    """The report is accepted, that value is stored as NULL, and the good
    values beside it and the rest of the report are what they were."""
    good = _accepted(cls, {**old_match_body(), **SENT})
    got = _accepted(cls, {**old_match_body(), **SENT, name: bad})
    assert getattr(got, name) is None, "a bad side figure was stored"
    assert got.model_dump(exclude={name}) == good.model_dump(exclude={name}), "a good value was lost"
    row, want = seen_play.seenplay_columns(got, True), seen_play.seenplay_columns(good, True)
    want["p2_" + name] = None
    if name == "seen_blocks_activated":
        want["p2_seen_blocks_about"] = None       # it speaks of the count that is gone
    assert row == want


@pytest.mark.parametrize("name, bad", BAD)
def test_a_bad_value_is_dropped_and_the_report_is_taken(name, bad):
    _check_bad_value(MatchReport, name, bad)


def _without_the_validator():
    """MatchReport of schemas.py without the five fields' before-validator, and without the report's rule for every
    number out of its bounds (null_scalars_over_bound), which takes a bad count of these as well."""
    src = (API / "schemas.py").read_text(encoding="utf-8").replace("\r\n", "\n")
    start = src.index('    @field_validator("seen_bullets_fired"')
    last = "        return v if whole and 0 <= v <= 1_000_000 else None\n"
    assert src.count(last) == 1
    src = src[:start] + src[src.index(last) + len(last):]
    rule = '    null_over_bound = model_validator(mode="before")(null_scalars_over_bound)'
    at = src.index(rule, start)
    assert "\nclass " not in src[start:at], "the rule found is another model's"
    return _schemas_from(src[:at] + src[src.index("\n", at) + 1:]).MatchReport


def test_mutant_without_the_validator_a_bad_value_costs_the_report():
    cls = _without_the_validator()
    _accepted(cls, {**old_match_body(), **SENT})                 # control: good values pass without it
    for name, bad in (("seen_bullets_fired", -1), ("seen_blocks_activated", "x"), ("seen_blocks_about", [])):
        with pytest.raises(AssertionError, match="a bad side figure cost the match report"):
            _check_bad_value(cls, name, bad)


def test_a_bad_value_on_the_wire_answers_200_and_reads_null():
    """The same through FastAPI's own body reading, NaN written as JSON
    writers write it."""
    app = FastAPI()

    @app.post("/report")
    def _take(report: MatchReport):
        return {n: getattr(report, n) for n in SENT}
    client = TestClient(app)
    for name, bad in BAD:
        answer = client.post("/report", content=json.dumps({**old_match_body(), **SENT, name: bad}),
                             headers={"Content-Type": "application/json"})
        assert answer.status_code == 200, (name, bad, answer.status_code)
        assert answer.json() == {**SENT, name: None}, (name, bad)


def _check_signed_text(verify, monkeypatch):
    """The signed text is the seven fields and nothing else: one signature
    over them holds with and without the new fields."""
    key = "synthetic-test-key"
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", key)
    body = old_match_body()
    text = "%s:%s:%d:%d:%s:%s:%s" % (body["player1"]["steam_id"], body["player2"]["steam_id"],
                                     body["p1_rounds_won"], body["p2_rounds_won"], "true",
                                     body["reported_by_steam_id"], "room_r8")
    sig = hmac.new(key.encode(), text.encode(), hashlib.sha256).hexdigest()
    signed = dict(is_ranked=True, photon_room_id="room_r8", hmac_signature=sig)
    assert verify(_report(**signed)) is True, "the seven signed fields changed"
    assert verify(_report(**signed, **SENT)) is True, "a seen value is in the signed text"


def test_the_signed_text_stays_the_seven_fields(monkeypatch):
    _check_signed_text(main.verify_hmac, monkeypatch)


def test_mutant_a_seen_value_in_the_signed_text_is_caught(monkeypatch):
    src = inspect.getsource(main.verify_hmac).replace("\r\n", "\n")
    last = "f\"{report.photon_room_id or ''}\"\n"
    assert src.count(last) == 1
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "synthetic-test-key")
    ns = dict(vars(main))
    exec(compile(src.replace(last, last + "        f\"{'' if report.seen_bullets_fired is None else ':9'}\"\n"),
                 "verify_mutant", "exec"), ns)
    with pytest.raises(AssertionError, match="a seen value is in the signed text"):
        _check_signed_text(ns["verify_hmac"], monkeypatch)


# -- the intake ------------------------------------------------------------------------

def _check_side(mod, reporter_is_p1):
    """The values go to the side that did not report; the reporter's is NULL."""
    got = mod.seenplay_columns(_report(**SENT), reporter_is_p1)
    about, own = ("p2", "p1") if reporter_is_p1 else ("p1", "p2")
    assert set(got) == COLUMNS
    assert {k: v for k, v in got.items() if v is not None} == {
        f"{about}_{k}": v for k, v in SENT.items()}, "the values stand on the wrong side"
    assert all(v is None for k, v in got.items() if k.startswith(own))


@pytest.mark.parametrize("reporter_is_p1", (True, False))
def test_the_values_go_to_the_player_who_did_not_report(reporter_is_p1):
    _check_side(seen_play, reporter_is_p1)


@pytest.mark.parametrize("new, reporter_is_p1", [('"p2"', False), ('"p1"', True),
                                                 ('"p1" if reporter_is_p1 else "p2"', True)])
def test_mutant_a_fixed_or_swapped_side_is_caught(new, reporter_is_p1):
    mod = _mutant('about_seat = "p2" if reporter_is_p1 else "p1"', "about_seat = " + new)
    with pytest.raises(AssertionError, match="the values stand on the wrong side"):
        _check_side(mod, reporter_is_p1)


def _check_nothing_said(mod):
    """Four counts that are each 0 or absent store ten NULLs, whatever
    `about` says."""
    zeros = dict.fromkeys(FIELDS, 0)
    for sent in (zeros, {**zeros, "seen_blocks_about": True}, {"seen_blocks_about": True},
                 {"seen_bullets_fired": 0}, dict.fromkeys(FIELDS)):
        got = mod.seenplay_columns(_report(**sent), True)
        assert got == dict.fromkeys(COLUMNS), "nothing counted was stored as a value"


def test_counts_that_say_nothing_are_stored_as_null_never_as_zero():
    _check_nothing_said(seen_play)


def test_mutant_all_zero_counts_stored_is_caught():
    mod = _mutant("if not any(getattr(report, field) for _c, field, _k in SEENPLAY_COUNTS):", "if False:")
    with pytest.raises(AssertionError, match="nothing counted was stored as a value"):
        _check_nothing_said(mod)


def _check_one_counter_did_not_run(mod):
    """A counter that did not run stays NULL beside one that did, and `about`
    is stored only beside the block count it speaks of. A real 0 is kept."""
    got = mod.seenplay_columns(_report(seen_bullets_fired=12, seen_bullets_hit=0, seen_blocks_about=False), True)
    assert got["p2_seen_bullets_fired"] == 12 and got["p2_seen_bullets_hit"] == 0
    for c in ("seen_blocks_activated", "seen_blocks_successful", "seen_blocks_about"):
        assert got["p2_" + c] is None, "a counter that did not run was stored"


def test_a_counter_that_did_not_run_stays_null_beside_one_that_did():
    _check_one_counter_did_not_run(seen_play)


@pytest.mark.parametrize("old, new", [
    ("= getattr(report, field)\n", "= getattr(report, field) or 0\n"),
    ("if report.seen_blocks_activated is not None:", "if True:")])
def test_mutant_an_absent_counter_stored_is_caught(old, new):
    with pytest.raises(AssertionError, match="a counter that did not run was stored"):
        _check_one_counter_did_not_run(_mutant(old, new))


def test_every_column_is_declared_so_the_insert_names_it():
    """An undeclared column is silently not written: the ORM drops it from
    the INSERT without a word."""
    table = models.Match.__table__
    for name in COLUMNS:
        col = table.columns[name]
        assert col.nullable and col.default is None and col.server_default is None, name
        assert isinstance(col.type, Boolean if name.endswith("_about") else Integer), name
    sql = str(insert(table).values(**dict.fromkeys(COLUMNS)).compile(dialect=postgresql.dialect()))
    assert all(name in sql for name in COLUMNS)
    models.Match(**seen_play.seenplay_columns(_report(**SENT), True))


def test_the_match_row_takes_the_ten_columns_beside_the_unchanged_opp_values():
    src = inspect.getsource(main.submit_match)
    assert "**_seen_play.seenplay_columns(report, reporter_is_p1)" in src
    assert ("_opp = _side(report.opp_bullets_fired, report.opp_bullets_hit,\n"
            "                 report.opp_blocks_activated, report.opp_blocks_successful,\n"
            "                 report.opp_keys_pressed, report.opp_active_seconds)") in src.replace("\r\n", "\n")


# -- the session report ------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _no_range_in_memory():
    """The ranges of report_play.py are kept in memory between requests: each test starts without them."""
    aim_normal._AN_CACHE.clear()
    yield
    aim_normal._AN_CACHE.clear()


@pytest.fixture
def route(monkeypatch):
    """The route over the fixture world, and the reader of `pstats` planted."""
    async def _ok(request, steam_id, db):
        return steam_id in (sr.CALLER, sr.OPP)
    monkeypatch.setattr(main, "_strict_steam_session_ok", _ok)
    monkeypatch.setattr(main, "_pstats_reader", ssr.Reader())

    def ask(rows, **sel):
        return sr._call(sr.FakeDb(matches=rows), sr.CALLER, series=sr.SERIES, **sel)
    return ask


def _row(mid, minute, *, seat="p2", own=False, seen=True):
    """A's game against B, whose own game sent nothing (own=False) and about
    whom A's game counted (seen=True). `seat`: B's side of the row."""
    p1, p2 = (sr.PID_A, sr.PID_B) if seat == "p2" else (sr.PID_B, sr.PID_A)
    row = sr.match_row(mid, p1, p2, minute=minute, series_id=sr.SERIES)
    row.update(dict.fromkeys(COLUMNS))
    if not own:
        row.update({f"{seat}_{c}": None for c in COUNTS})
    if seen:
        row.update({f"{seat}_{k}": v for k, v in SENT.items()})
    return row


def _check_shown(ask, seat):
    """The part names the player the values are about, on either side."""
    (game,) = ask([_row(sr.M1, 0, seat=seat)], stats="1")["games"]
    assert game.get("seen") == [{"id": sr.OPP, **PART}], "the seen part is missing or wrong"
    return game


@pytest.mark.parametrize("seat", ("p1", "p2"))
def test_the_report_shows_the_part_on_the_player_it_speaks_about(route, seat):
    game = _check_shown(route, seat)
    assert "pstats" in game


def test_mutant_the_two_players_swapped_is_caught(route, monkeypatch):
    monkeypatch.setattr(main, "_seen_play", _mutant(
        "((str(reader), str(cpid)), (other, theirs))", "((str(reader), theirs), (other, str(cpid)))"))
    with pytest.raises(AssertionError, match="the seen part is missing or wrong"):
        _check_shown(route, "p2")


def test_a_value_that_is_null_has_no_key(route):
    row = _row(sr.M1, 0)
    row.update(p2_seen_blocks_activated=None, p2_seen_blocks_successful=None, p2_seen_blocks_about=None)
    (game,) = route([row], stats="1")["games"]
    assert game["seen"] == [{"id": sr.OPP, "state": "seen", "shots": 41, "hits": 17}]


def _check_own_wins(ask):
    """A player with any counter of their own gets no seen part, a stored 0
    included; a game with no such player has no `seen` key."""
    for own in COUNTS:
        row = _row(sr.M1, 0)
        row["p2_" + own] = 0
        (game,) = ask([row], stats="1")["games"]
        assert "seen" not in game, "a player with counters of their own got a seen part"


def test_a_players_own_counters_win(route):
    _check_own_wins(route)


def test_mutant_a_part_beside_own_counters_is_caught(route, monkeypatch):
    monkeypatch.setattr(main, "_seen_play", _mutant(
        'if any(row.get(f"{seat}_{own}") is not None for own in SEENPLAY_OWN):', "if False:"))
    with pytest.raises(AssertionError, match="a player with counters of their own got a seen part"):
        _check_own_wins(route)


def _check_apart(ask):
    """The values are in the seen part only: `totals`, the timelines and
    every other key are what they are without them; without the word the
    whole body is what it is without them."""
    rows = [_row(sr.M1, 0), _row(sr.M3, 10, own=True, seen=False)]
    bare = [_row(sr.M1, 0, seen=False), rows[1]]
    assert ask(rows) == ask(bare), "the body without stats=1 changed"
    got, want = ask(rows, stats="1"), ask(bare, stats="1")
    assert got["games"][0].pop("seen")
    assert got == want, "a seen value stands outside the seen part"


def test_the_values_stand_in_the_seen_part_and_nowhere_else(route):
    _check_apart(route)


ATTACHED = '        shown["seen"] = parts\n'          # the line that puts a game's parts in place


def test_mutant_a_seen_value_in_the_totals_is_caught(route, monkeypatch):
    monkeypatch.setattr(main, "_seen_play", _mutant(
        ATTACHED, ATTACHED + "        shown['totals'].setdefault(parts[0]['id'], {})['shots'] = 41\n"))
    with pytest.raises(AssertionError, match="a seen value stands outside the seen part"):
        _check_apart(route)


# -- the attach step ----------------------------------------------------------------------

LIVE = main._session_stats.pstats_live_id


def _world(n=3, blk=None, other=sr.OPP):
    """An envelope with n games, oldest first, and the loaded games of it."""
    games = [{"id": "g%d" % i, "slots": [{"pid": sr.PID_A}, {"pid": sr.PID_B}],
              "seen": {sr.PID_B: {"shots": 41 + i, "hits": 17, "used": 9, "ok": 5, "about": True}}}
             for i in range(n)]
    env = {"v": 1, "games": [{"match_id": "g%d" % i, "scores": {sr.CALLER: 2, other: 1}} for i in range(n)]}
    if blk is not None:
        for g in env["games"]:
            g["blk"] = copy.deepcopy(blk)
    return env, games


def _attach(mod, env, games, room=10 ** 6):
    return mod.seenplay_attach(env, games, sr.CALLER, sr.PID_A, live=LIVE, max_bytes=room,
                               wire_bytes=sr._wire_bytes)


def _check_bound(mod):
    """No game is dropped; the newest games keep their parts, older ones say
    "omit"; the body stays under the bound; when not even the omit forms fit
    the envelope is what it was."""
    env, games = _world()
    plain = sr._wire_bytes(env)
    full = sr._wire_bytes(_attach(mod, _world()[0], games))
    exact = _attach(mod, _world()[0], games, full)
    assert [g["seen"][0]["state"] for g in exact["games"]] == ["seen"] * 3, "an exact fit was refused"
    tight = _attach(mod, _world()[0], games, full - 1)
    assert sr._wire_bytes(tight) <= full - 1, "the body is over its bound"
    assert [g["seen"][0]["state"] for g in tight["games"]] == ["omit", "seen", "seen"], "not newest first"
    none = _attach(mod, _world()[0], games, plain + 5)
    assert none == env, "the envelope did not go back as it came"


def test_the_parts_fit_under_the_bodys_bound_and_drop_no_game():
    _check_bound(seen_play)


@pytest.mark.parametrize("old, new, says", [
    ("if size + grow > max_bytes:", "if False:", "the body is over its bound"),
    ("in reversed(todo):", "in todo:", "not newest first"),
    ("            del shown[\"seen\"]\n", "            pass\n", "the envelope did not go back as it came")])
def test_mutant_the_bound_is_caught(old, new, says):
    with pytest.raises(AssertionError, match=says):
        _check_bound(_mutant(old, new))


def _check_deleted(mod):
    env, games = _world(n=1, other="deleted_0123456789")
    assert "seen" not in _attach(mod, env, games)["games"][0], "a deleted account got a part"


def test_a_deleted_account_gets_no_part():
    _check_deleted(seen_play)


def test_mutant_a_part_for_a_deleted_account_is_caught():
    with pytest.raises(AssertionError, match="a deleted account got a part"):
        _check_deleted(_mutant("if pid in seen and live(name)]", "if pid in seen]"))


def _check_words(mod):
    """A seen part shows that the player's own counters are missing, not why:
    the block parts beside it stand as they came, with the word they had or
    with none."""
    missing = {"state": "missing", "hit_state": "missing", "ref_state": "missing", "echo_state": "missing",
               "card_state": "missing", "card_why": "card_blocks_not_recorded"}
    for b_part in ({"state": "missing"}, missing, {**missing, "hit_why": "mode"}, {**missing, "why": "nomod"},
                   {**missing, "why": "lost"}, {**missing, "ref_state": "none", "refused": 0},
                   {"state": "none", "used": 0}, {"state": "omit"}):
        blk = [{"id": sr.CALLER, "state": "missing"}, {"id": sr.OPP, **b_part}]
        env, games = _world(n=1, blk=blk)
        (game,) = _attach(mod, env, games)["games"]
        assert game["seen"][0]["state"] == "seen"                # control: the seen part is there
        assert game["blk"] == blk, "a seen part gave a missing value a reason"


BLANKET = ATTACHED + '        for b in shown.get("blk") or ():\n            if b["state"] == "missing":\n' \
                     '                b["why"] = "nomod"\n'


def test_a_seen_part_gives_no_missing_value_a_reason():
    _check_words(seen_play)


def test_mutant_no_mod_said_of_every_missing_part_is_caught():
    with pytest.raises(AssertionError, match="a seen part gave a missing value a reason"):
        _check_words(_mutant(ATTACHED, BLANKET))


def _check_no_mod(monkeypatch, never):
    """The route's block part of a player with a seen part: "nomod" for one the
    mod never signed in for, no word for one who has used the mod, and the same
    with and without the seen part."""
    async def _ok(request, steam_id, db):
        return steam_id == sr.CALLER
    monkeypatch.setattr(main, "_strict_steam_session_ok", _ok)
    monkeypatch.setattr(main, "_pstats_reader", ssr.Reader(own={sr.PID_A}))      # no record of the other player

    def part(seen):
        aim_normal._AN_CACHE.clear()
        db = sr.FakeDb(matches=[_row(sr.M1, 0, seen=seen)], play_never={sr.PID_B} if never else ())
        (game,) = sr._call(db, sr.CALLER, series=sr.SERIES, stats="1")["games"]
        assert ("seen" in game) == seen
        return next(p for p in game["blk"] if p["id"] == sr.OPP)
    beside, alone = part(True), part(False)
    assert beside["state"] == "missing"
    assert beside.get("why") == ("nomod" if never else None), "no mod is said without a fact, or not with one"
    assert beside == alone, "a seen part gave a missing value a reason"


@pytest.mark.parametrize("never", (True, False), ids=("never signed in", "has used the mod"))
def test_no_mod_is_said_only_of_a_player_the_mod_never_signed_in_for(monkeypatch, never):
    _check_no_mod(monkeypatch, never)


def test_mutant_no_mod_in_the_routes_answer_without_a_fact_is_caught(monkeypatch):
    monkeypatch.setattr(main, "_seen_play", _mutant(ATTACHED, BLANKET))
    _check_no_mod(monkeypatch, True)                             # control: here the fact is there
    with pytest.raises(AssertionError, match="no mod is said without a fact"):
        _check_no_mod(monkeypatch, False)


# -- the lifetime totals ---------------------------------------------------------------------

SEEN_ROW = ("(_other, (report.seen_bullets_fired, report.seen_bullets_hit, report.seen_blocks_activated, "
            "report.seen_blocks_successful), True)")
SEEN_SIDE = "_opp = _side(report.seen_bullets_fired, report.seen_bullets_hit,"


def _check_totals(swap=()):
    """submit_match's own statements for the lifetime totals of both players
    (migration 479): a seen value moves neither player's, whoever reports, and
    beside opp_* values the totals are those the opp_* values give."""
    for reporter in ("p1", "p2"):
        for fields in (both.LOCAL, both.BOTH):
            want = both._play(fields, reporter=reporter)
            got = both._play({**fields, **SENT}, reporter=reporter, swap=swap)
            assert got == want, "a lifetime total took a seen value"


def test_no_lifetime_total_of_either_player_takes_a_seen_value():
    _check_totals()


@pytest.mark.parametrize("old, new", [
    (both.OTHER_ROW, SEEN_ROW),
    ("_opp = _side(report.opp_bullets_fired, report.opp_bullets_hit,", SEEN_SIDE)])
def test_mutant_a_seen_value_in_the_totals_of_the_other_player_is_caught(old, new):
    with pytest.raises(AssertionError, match="a lifetime total took a seen value"):
        _check_totals(swap=[(old, new)])


# -- who may not read them -------------------------------------------------------------------

# Every name of a stored column and of a request field, and nothing else: the
# bare `_seen_` also stands in mod_seen_at and in names of other lanes.
SEEN_NAMES = re.compile(r"seen_bullets_|seen_blocks_")
MAY_NAME = {"seen_play.py", "models.py", "schemas.py", "main.py"}
MAY_NOT_NAME = (
    # checks, rules and findings
    "flag_evidence.py", "seat_evidence.py", "card_evidence.py", "combat_evidence.py",
    "identity_clock_evidence.py", "review_boot.py", "review_rules.py", "review_measures.py",
    "review_calibrate.py", "card_measures.py", "combat_measures.py", "identity_clock_measures.py",
    "rule_cheat.py", "alt_signals.py", "admin_evidence.py", "admin_cheat_page.py", "admin_cheat_tab.py",
    "admin_cheat_play.py", "admin_cheat_game.py", "aim_normal.py", "play_why.py", "player_reports.py", "player_report_rules.py",
    "admin_overview.py", "match_report_window.py", "modlog.py",
    # ratings, titles, ladders, tournaments, the players' figures
    "glicko2.py", "title_ladders.py", "tournaments.py", "tournament_bracket.py",
    "player_cards.py", "session_stats.py", "report_play.py", "combat_player_events.py")


def _check_nobody_reads(texts):
    named = sorted(n for n, t in texts.items() if n not in MAY_NAME and SEEN_NAMES.search(t))
    assert not named, "a file that must not read the seen values names one: %s" % named


def _api_texts():
    out = {p.name: p.read_text(encoding="utf-8") for p in sorted(API.glob("*.py"))}
    out["discord_bot.py"] = (BACKEND / "discord_bot.py").read_text(encoding="utf-8")
    return out


def test_no_check_rule_finding_or_ladder_names_a_seen_value():
    """The named files exist and none of them, nor any other module of the
    api or the bot, names a seen value."""
    texts = _api_texts()
    assert set(MAY_NOT_NAME) | MAY_NAME <= set(texts), sorted((set(MAY_NOT_NAME) | MAY_NAME) - set(texts))
    _check_nobody_reads(texts)


@pytest.mark.parametrize("name", MAY_NOT_NAME)
def test_mutant_a_file_that_reads_a_seen_value_is_caught(name):
    texts = _api_texts()
    texts[name] += "\nX = 'm.p2_seen_blocks_successful'\n"
    with pytest.raises(AssertionError, match=re.escape(name)):
        _check_nobody_reads(texts)


def _check_main_reads(src):
    """main.py holds compare, leaderboards, achievements and lifetime totals,
    so its places are named: the ten columns in _REPORT_1V1_SQL and nowhere
    else, and the module in one import and three functions."""
    import ast
    src = src.replace("\r\n", "\n")
    start = src.index('_REPORT_1V1_SQL = """')
    end = src.index('"""\n', start + len('_REPORT_1V1_SQL = """'))
    assert set(re.findall(r"m\.(p[12]_seen_\w+)", src[start:end])) == COLUMNS
    assert not SEEN_NAMES.search(src[:start] + src[end:]), "main.py names a seen value outside the report"
    nodes = list(ast.walk(ast.parse(src)))
    at = [n.lineno for n in nodes if isinstance(n, ast.Name) and n.id == "_seen_play"]
    users = sorted(n.name for n in nodes if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                   and any(n.lineno <= x <= n.end_lineno for x in at))
    assert users == ["_report_load_1v1", "_report_pstats_fit", "submit_match"], users


def test_main_reads_the_columns_in_the_session_report_only():
    _check_main_reads((API / "main.py").read_text(encoding="utf-8"))


def test_mutant_a_lifetime_total_fed_by_a_seen_value_is_caught():
    src = (API / "main.py").read_text(encoding="utf-8").replace("\r\n", "\n")
    line = "            _seatrow.blocks_activated = (_seatrow.blocks_activated or 0) + _cnt[2]\n"
    assert src.count(line) == 1
    with pytest.raises(AssertionError, match="main.py names a seen value outside the report"):
        _check_main_reads(src.replace(line, line.replace("_cnt[2]", "(report.seen_blocks_activated or 0)")))


# -- the migration's text ---------------------------------------------------------------------

def _sql(prefix):
    (path,) = (BACKEND / "sql").glob(prefix + "[0-9][0-9][0-9]_matches_seen_play.sql")
    return path.read_text(encoding="utf-8")


BOUNDS = ["BEGIN;", "SET LOCAL lock_timeout = '5s';", "SET LOCAL idle_in_transaction_session_timeout = '5s';",
          "SET LOCAL statement_timeout = '25s';", "SET LOCAL synchronous_commit = local;"]


def _check_shape(text, verb):
    """BEGIN, the four bounds, one DO block, COMMIT; one ALTER TABLE naming the
    ten columns, none with a default or NOT NULL."""
    body = [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("--")]
    assert body[:5] == BOUNDS and body[-1] == "COMMIT;", "the bounds are not right after BEGIN"
    assert re.match(r"DO \$\w+\$$", body[5]) and re.match(r"END \$\w+\$;$", body[-2]), "not one DO block"
    assert sum(ln.startswith("ALTER TABLE matches") for ln in body) == 1
    ddl = re.findall(verb + r" (\w+)([^,;]*)[,;]", "\n".join(body))
    assert {n for n, _ in ddl} == COLUMNS and len(ddl) == 10, "not the ten columns"
    assert {t.strip() for _, t in ddl} <= {"INTEGER", "BOOLEAN", ""}, "a column can rewrite or refuse rows"
    return dict(ddl)


def test_the_migration_and_its_rollback_are_one_bounded_transaction_over_the_orms_columns():
    kinds = _check_shape(_sql(""), "ADD COLUMN IF NOT EXISTS")
    for name, kind in kinds.items():
        assert kind.strip() == ("BOOLEAN" if name.endswith("_about") else "INTEGER"), name
    _check_shape(_sql("rollback_"), "DROP COLUMN IF EXISTS")


@pytest.mark.parametrize("old, new, says", [
    (BOUNDS[1] + "\n", "", "the bounds are not right after BEGIN"),
    (BOUNDS[3], "SET LOCAL statement_timeout = '60s';", "the bounds are not right after BEGIN"),
    ("p1_seen_blocks_about BOOLEAN,", "p1_seen_blocks_about BOOLEAN NOT NULL DEFAULT false,",
     "a column can rewrite or refuse rows")])
def test_mutant_the_migrations_shape_is_caught(old, new, says):
    text = _sql("").replace("\r\n", "\n")
    assert text.count(old) == 1
    with pytest.raises(AssertionError, match=says):
        _check_shape(text.replace(old, new), "ADD COLUMN IF NOT EXISTS")

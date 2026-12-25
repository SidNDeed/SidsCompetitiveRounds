"""The stricter count of successful blocks and the presses it is counted
against: accepted beside the older counts,
stored in columns of its own, read by nothing yet. No database;
test_strict_blocks_pg.py holds the same rules against a real PostgreSQL.

Each rule's check is a function, run once on the real code (green) and once on
a mutant of it (red with that check's own message).
"""
import hashlib
import hmac
import inspect
import json
import re
import types
from pathlib import Path
from typing import get_args

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import Integer, insert
from sqlalchemy.dialects import postgresql

import main
import models
import schemas
import strict_blocks
import test_lifetime_both_seats_pg as both
import test_migration_reruns as reruns
import test_observation_not_recorded as obs
from net_seat_contract import old_match_body
from schemas import MatchReport
from test_session_stats_build import _schemas_from

BACKEND = Path(__file__).resolve().parents[1]
API = BACKEND / "api"
FIELDS = ("local_blocks_strict", "opp_blocks_strict", "local_blocks_strict_presses", "opp_blocks_strict_presses")
COLUMNS = {"p1_blocks_strict", "p2_blocks_strict", "p1_blocks_strict_presses", "p2_blocks_strict_presses"}
PAIR = ("blocks_strict", "blocks_strict_presses")          # of a 2v2, 1v2 or FFA seat
SENT = {"local_blocks_strict": 3, "opp_blocks_strict": 1, "local_blocks_strict_presses": 7, "opp_blocks_strict_presses": 4}


def _text(name):
    return (API / name).read_text(encoding="utf-8").replace("\r\n", "\n")


def _report(**extra):
    return MatchReport.model_validate({**old_match_body(), **extra})


# -- the request -----------------------------------------------------------------------

def test_an_older_clients_report_leaves_both_columns_null():
    """Both columns of each side: the count and its presses."""
    report = _report()
    for name in FIELDS:
        assert not MatchReport.model_fields[name].is_required(), name
        assert getattr(report, name) is None, name
    assert strict_blocks.blkstrict_columns(report, True) == dict.fromkeys(COLUMNS)


@pytest.mark.parametrize("name", FIELDS)
def test_each_field_takes_a_whole_number_from_0_to_a_million(name):
    for ok in (0, 1, 1_000_000, None):
        got = getattr(_report(**{name: ok}), name)
        assert got == ok and type(got) is type(ok)


BAD_COUNTS = (-1, 1_000_001, 10 ** 30, True, False, "12", "x", "", 1.5, 2.0, float("nan"), float("inf"), [], {})
BAD = [(name, v) for name in FIELDS for v in BAD_COUNTS]


def _accepted(cls, body):
    """The report the class makes of the body, or a failed check when it
    refuses it (the route would answer 422 and the result would be lost)."""
    try:
        return cls.model_validate(body)
    except ValidationError as ex:
        raise AssertionError("a bad stricter count cost the match report") from ex


def _check_bad_value(cls, name, bad):
    """The report is accepted, that value reads as absent, and everything else
    of the report is what it was."""
    good = _accepted(cls, {**old_match_body(), **SENT})
    got = _accepted(cls, {**old_match_body(), **SENT, name: bad})
    assert getattr(got, name) is None, "a bad stricter count was taken"
    assert got.model_dump(exclude={name}) == good.model_dump(exclude={name}), "a good value was lost"


@pytest.mark.parametrize("name, bad", BAD)
def test_a_bad_value_is_dropped_and_the_report_is_taken(name, bad):
    _check_bad_value(MatchReport, name, bad)


def test_mutant_without_the_validator_a_bad_value_costs_the_report():
    src = _text("schemas.py")
    start = src.index('    @field_validator("local_blocks_strict"')
    last = "        return v if counted else None\n"
    assert src.count(last) == 1
    cls = _schemas_from((src[:start] + src[src.index(last) + len(last):]).replace(
        'frozenset({"game_points_at_leave"})', "frozenset(%r)" % [*FIELDS, "game_points_at_leave"])).MatchReport
    _accepted(cls, {**old_match_body(), **SENT})                 # control: good values pass without it
    for name, bad in zip(FIELDS, (-1, "x", 1.5, 1_000_001)):
        with pytest.raises(AssertionError, match="a bad stricter count cost the match report"):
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


@pytest.mark.parametrize("gone", FIELDS)
def test_each_number_of_a_1v1_report_may_be_left_out_alone(gone):
    """The other player's game may publish one of its two numbers or none; the
    three others are taken as they came."""
    report = _report(**{name: value for name, value in SENT.items() if name != gone})
    assert {name: getattr(report, name) for name in FIELDS} == {**SENT, gone: None}


def _check_blob(mod, names=PAIR):
    """A seat's telemetry keeps each of the two numbers, and drops a bad one
    alone: the other number of the pair and the older count stay."""
    tel = mod.TeamPlayerTelemetry
    for name in names:
        partner = PAIR[1 - PAIR.index(name)]
        assert getattr(tel.model_validate({}), name) is None
        for ok in (0, 7, 1_000_000):
            got = tel.model_validate({name: ok})
            assert (getattr(got, name), getattr(got, partner)) == (ok, None), "half a pair is changed"
        for bad in (-1, 1_000_001, 10 ** 30, True, False, "12", "x", 1.5, 2.0, float("nan"), [], {}):
            try:
                got = tel.model_validate({"blocks_successful": 4, partner: 5, name: bad})
            except ValidationError as ex:
                raise AssertionError("a bad stricter count cost the match report") from ex
            assert (getattr(got, name), getattr(got, partner), got.blocks_successful) == (None, 5, 4), (name, bad)


def test_a_seats_telemetry_takes_the_count_and_drops_a_bad_one():
    _check_blob(schemas)


@pytest.mark.parametrize("name", PAIR)
def test_mutant_a_telemetry_field_that_refuses_is_caught(name):
    src, old = _text("schemas.py"), 'SCALAR_REFUSAL_KEPT = frozenset({"game_points_at_leave"})'
    assert src.count(old) == 1
    with pytest.raises(AssertionError, match="a bad stricter count cost the match report"):
        _check_blob(_schemas_from(src.replace(old, old[:-2] + ', "%s"})' % name)), (name,))


@pytest.mark.parametrize("kind", ["2v2", "1v2", "FFA"])
@pytest.mark.parametrize("strict, presses, want", [
    (3, 7, (3, 7)), (0, 0, (0, 0)), (5, 2, (5, 2)), (3, None, (3, None)), (None, 7, (None, 7)),
    (3, "7", (3, None)), (-1, 7, (None, 7))])
def test_each_seat_of_a_report_keeps_the_pair_as_it_was_sent(kind, strict, presses, want):
    """A count above its presses, half a pair and a bad half included."""
    seats = [path for mode, path in obs._slots() if mode == kind]
    assert len(seats) == {"2v2": 4, "1v2": 3, "FFA": 2}[kind], seats
    body = obs._base(kind)
    for path in seats:
        obs._put(body, path, {"blocks_strict": strict, "blocks_strict_presses": presses})
    report = _accepted(obs.REPORTS[kind], body)
    for path in seats:
        blob = obs._get(report, path)
        assert (blob.blocks_strict, blob.blocks_strict_presses) == want, path


# -- what must not move ------------------------------------------------------------------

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
    assert verify(_report(**signed, **SENT)) is True, "a stricter count is in the signed text"


def test_the_signed_text_stays_the_seven_fields(monkeypatch):
    _check_signed_text(main.verify_hmac, monkeypatch)


@pytest.mark.parametrize("name", FIELDS)
def test_mutant_a_stricter_count_in_the_signed_text_is_caught(name, monkeypatch):
    src = inspect.getsource(main.verify_hmac).replace("\r\n", "\n")
    last = "f\"{report.photon_room_id or ''}\"\n"
    assert src.count(last) == 1
    ns = dict(vars(main), MATCH_HMAC_SECRET="synthetic-test-key")
    exec(compile(src.replace(last, last + "        f\"{'' if report.%s is None else ':9'}\"\n" % name),
                 "verify_mutant", "exec"), ns)
    with pytest.raises(AssertionError, match="a stricter count is in the signed text"):
        _check_signed_text(ns["verify_hmac"], monkeypatch)


def _check_totals(**kw):
    """The lifetime totals of both players are those of the older counts."""
    with_it = both._play(dict(both.BOTH, local_blocks_strict=1, opp_blocks_strict=0,
                              local_blocks_strict_presses=2, opp_blocks_strict_presses=9), **kw)
    assert with_it == ((140, 60, 26, 14), (130, 62, 25, 12)), "a stricter count moved a total"


def test_no_total_of_a_player_takes_the_stricter_count():
    _check_totals()


@pytest.mark.parametrize("seat, new", [("local", "report.local_blocks_activated, report.local_blocks_strict,"),
                                       ("local", "report.local_blocks_strict_presses, report.local_blocks_successful,"),
                                       ("opp", "report.opp_blocks_strict_presses, report.opp_blocks_successful,")])
def test_mutant_a_total_fed_by_the_stricter_count_is_caught(seat, new):
    old = "report.%s_blocks_activated, report.%s_blocks_successful," % (seat, seat)
    with pytest.raises(AssertionError, match="a stricter count moved a total"):
        _check_totals(swap=[(old, new)])


# -- the 1v1 row -------------------------------------------------------------------------

def _check_side(mod, reporter_is_p1):
    """Each number stands on the side of the player whose blocks it counts; a
    0 that was sent stays a 0, and one that was not sent is NULL, whatever the
    other number of the pair is."""
    own, other = ("p1", "p2") if reporter_is_p1 else ("p2", "p1")
    for local, opp, presses, theirs in ((3, 1, 7, 4), (0, 5, 0, None), (2, None, None, 0), (None, 0, 4, 9), (5, 2, 3, 1)):
        report = _report(local_blocks_strict=local, opp_blocks_strict=opp,
                         local_blocks_strict_presses=presses, opp_blocks_strict_presses=theirs)
        got = mod.blkstrict_columns(report, reporter_is_p1)
        assert got == {own + "_blocks_strict": local, other + "_blocks_strict": opp,
                       own + "_blocks_strict_presses": presses, other + "_blocks_strict_presses": theirs}, "wrong side or value"


@pytest.mark.parametrize("reporter_is_p1", (True, False))
def test_each_count_stands_on_its_own_players_side(reporter_is_p1):
    _check_side(strict_blocks, reporter_is_p1)


@pytest.mark.parametrize("old, new, reporter_is_p1", [
    ('("p1", "p2") if reporter_is_p1 else ("p2", "p1")', '("p1", "p2")', False),
    ('("p1", "p2") if reporter_is_p1 else ("p2", "p1")', '("p2", "p1") if reporter_is_p1 else ("p1", "p2")', True),
    ("report.local_blocks_strict,", "report.local_blocks_strict or None,", True),
    ("report.opp_blocks_strict,", "report.opp_blocks_strict or 0,", True),
    ("report.local_blocks_strict_presses,", "report.local_blocks_strict_presses or None,", True),
    ("report.local_blocks_strict_presses,", "report.local_blocks_strict_presses or 0,", False),
    ("report.local_blocks_strict_presses,", "report.local_blocks_activated,", True),
    ("report.local_blocks_strict_presses,",                              # dropped when the count is above it
     "report.local_blocks_strict_presses if (report.local_blocks_strict or 0) <= (report.local_blocks_strict_presses or 0) else None,",
     False),
    ("report.opp_blocks_strict_presses}", "None}", True),                 # the other player's presses not stored
    ("report.opp_blocks_strict_presses}", "report.local_blocks_strict_presses}", True),
    ("report.opp_blocks_strict_presses}", "report.opp_blocks_strict_presses or None}", False),
    ("report.opp_blocks_strict_presses}", "report.opp_blocks_strict_presses or 0}", True)])
def test_mutant_a_wrong_side_or_a_changed_value_is_caught(old, new, reporter_is_p1):
    src = _text("strict_blocks.py")
    assert src.count(old) == 1, old
    mod = types.ModuleType("strict_blocks_mutant")
    exec(compile(src.replace(old, new), "strict_blocks_mutant", "exec"), mod.__dict__)
    with pytest.raises(AssertionError, match="wrong side or value"):
        _check_side(mod, reporter_is_p1)


@pytest.mark.parametrize("table, names", [(models.Match.__table__, sorted(COLUMNS)),
                                          (models.TeamMatchTelemetry.__table__, sorted(PAIR))])
def test_every_column_is_declared_so_the_insert_names_it(table, names):
    """An undeclared column is silently not written: the ORM drops it from
    the INSERT without a word."""
    for name in names:
        col = table.columns[name]
        assert col.nullable and col.default is None and col.server_default is None, name
        assert isinstance(col.type, Integer), name
    sql = str(insert(table).values(**dict.fromkeys(names)).compile(dialect=postgresql.dialect()))
    assert all(re.search(r"\b%s\b" % name, sql) for name in names), sql


# -- who names the count -----------------------------------------------------------------

NAMED = re.compile(r"\b(?:local_|opp_|p1_|p2_)?blocks_strict(?:_presses)?\b|blkstrict", re.I)
TAKERS = {"strict_blocks.py", "schemas.py", "models.py"}
# main.py's places: the word of /mod-version, the 1v1 row, the FFA row's column and value, the 2v2 row, and the
# class of the leaf in a held report. Every one takes the count in; none reads it out of a table.
MAIN_PLACES = ('body["blocks_strict"] = _strict_blocks.BLKSTRICT_TAKEN',
               "**_strict_blocks.blkstrict_columns(report, reporter_is_p1),",
               "left_early_involuntary, deaths, death_times, blocks_strict, blocks_strict_presses)",
               '"bstr": tel.blocks_strict if tel else None, "bstrp": tel.blocks_strict_presses if tel else None,',
               "blocks_strict=tele.blocks_strict, blocks_strict_presses=tele.blocks_strict_presses,",
               '"kills", "deaths", "blocks_strict", "blocks_strict_presses"})')


def _check_named(sources):
    others = {name for name, src in sources.items() if NAMED.search(src)} - TAKERS - {"main.py"}
    assert not others, "the stricter count is read by %s" % sorted(others)
    lines = [ln.strip() for ln in sources["main.py"].splitlines() if NAMED.search(ln)]
    left = [ln for ln in lines if not any(ln.endswith(place) for place in MAIN_PLACES)]
    assert not left and len(lines) == len(MAIN_PLACES), "main.py names the stricter count at other places: %r" % left


def _sources():
    out = {p.name: p.read_text(encoding="utf-8").replace("\r\n", "\n") for p in sorted(API.glob("*.py"))}
    out["discord_bot.py"] = (BACKEND / "discord_bot.py").read_text(encoding="utf-8")
    assert "review_measures.py" in out and len(out) > 20, sorted(out)
    return out


def test_nothing_reads_the_stored_count():
    _check_named(_sources())


@pytest.mark.parametrize("name, line, says", [
    ("review_measures.py", "\nx = side.blocks_strict\n", "is read by"),
    ("discord_bot.py", "\nSQL = 'SELECT p1_blocks_strict FROM matches'\n", "is read by"),
    ("review_measures.py", "\nx = side.blocks_strict_presses\n", "is read by"),
    ("main.py", "\nx = row.p2_blocks_strict\n", "at other places"),
    ("main.py", "\nx = {'bstrp': tele.blocks_strict_presses}      # as a 1v2 row would take it\n", "at other places")])
def test_mutant_a_reader_is_caught(name, line, says):
    sources = _sources()
    sources[name] += line
    with pytest.raises(AssertionError, match=says):
        _check_named(sources)


def test_the_older_counts_are_written_as_before():
    """The older block count still comes from its own field in all three rows."""
    src = _text("main.py")
    for place in ('"bs": tel.blocks_successful if tel else None,', "blocks_successful=tele.blocks_successful,"):
        assert src.count(place) == 1, place
    assert "report.opp_blocks_activated, report.opp_blocks_successful," in inspect.getsource(main.submit_match)


# -- a held report sent again across a deploy --------------------------------------------

ROOM = "r227K_120000_r1"


def _held(mode, **tele):
    """What this build keeps of a 2v2 or FFA report: the model's dump, with
    telemetry on two seats."""
    live, blob = both.live, {"blocks_successful": 4, "hit_timeline": "", **tele}
    if mode == "team":
        body = live._report_2v2("5eed227b-0000-4000-8000-000000000227", ROOM).model_dump(mode="json")
        body.update(t1a_telemetry=dict(blob), t2b_telemetry=dict(blob))
        return schemas.TeamMatchReport.model_validate(body).model_dump()
    body = live._report_ffa("5eed227b-0000-4000-8000-000000000227", ROOM, live._ffa_game(), live.P1).model_dump(mode="json")
    for entry in body["players"][:2]:
        entry["telemetry"] = dict(blob)
    return schemas.FfaMatchReport.model_validate(body).model_dump()


def _left_out(node, gone):
    """The copy an earlier build kept: without each key for which gone(key,
    value) is true, at every depth."""
    if isinstance(node, dict):
        return {k: _left_out(v, gone) for k, v in node.items() if not gone(k, v)}
    return [_left_out(v, gone) for v in node] if isinstance(node, list) else node


def _text_of(body):
    return json.dumps(body, default=str)


def _with_nulls(node):
    """The copy a build without schemas.KeptReport would keep: the pair as
    null in every telemetry that lacks it."""
    if isinstance(node, dict):
        out = {k: _with_nulls(v) for k, v in node.items()}
        return {**dict.fromkeys(PAIR), **out} if "blocks_successful" in out else out
    return [_with_nulls(v) for v in node] if isinstance(node, list) else node


def _check_one_account(same, mode):
    """The pair as null, the pair left out and every null left out are one
    account, whichever of the copies is on file. This build keeps no null for
    the pair (test_kept_report_keys.py); for the older fields both forms are
    on file."""
    plain = _held(mode)
    null = _with_nulls(plain)
    for old in (plain, _left_out(plain, lambda k, v: v is None)):
        assert "blocks_strict" in _text_of(null) and "blocks_strict" not in _text_of(old)
        for stored, incoming in ((old, null), (null, old)):
            assert same(json.loads(_text_of(stored)), _text_of(incoming)), "one report is taken for two accounts"
            assert same(_text_of(stored), _text_of(incoming)), "one report is taken for two accounts"
    # a body that no report model takes: there the rule for nulls decides alone
    for old, null in (({"a": {}}, {"a": {"b": None}}), ({"a": [{}]}, {"a": [{"b": None}]})):
        for stored, incoming in ((old, null), (null, old)):
            assert same(stored, _text_of(incoming)), "one report is taken for two accounts"


def _check_two_accounts(same, mode):
    """A value is never the same as no value, and two values are never the
    same; again both ways round."""
    new = _held(mode)
    pairs = [(new, _held(mode, blocks_strict=n)) for n in (3, 0)]
    pairs += [(_with_nulls(new), _held(mode, blocks_strict=n)) for n in (3, 0)]
    pairs += [(new, _held(mode, blocks_strict_presses=n)) for n in (7, 0)]
    pairs += [(_held(mode, blocks_strict=3), _held(mode, blocks_strict=2))]
    pairs += [(_held(mode, blocks_strict=3, blocks_strict_presses=7), _held(mode, blocks_strict=3, **more))
              for more in ({}, {"blocks_strict_presses": 8})]
    # a field left out and the same field at its default are one account: schemas.report_as_stored
    pairs += [({"a": {"b": v}}, other) for v in (0, False, "", [], {}) for other in ({"a": {"b": None}}, {"a": {}})]
    pairs += [({"a": [1, None]}, {"a": [1]}), ({"a": None}, {"a": {}})]
    for one, two in pairs:
        for stored, incoming in ((one, two), (two, one)):
            assert not same(json.loads(_text_of(stored)), _text_of(incoming)), "two accounts are taken for one"


MODES = ("team", "ffa")


@pytest.mark.parametrize("mode", MODES)
def test_a_copy_from_before_a_field_came_is_the_same_account(mode):
    _check_one_account(main._quarantine_same_payload, mode)


@pytest.mark.parametrize("mode", MODES)
def test_a_real_value_is_never_the_same_as_none(mode):
    _check_two_accounts(main._quarantine_same_payload, mode)


def test_an_unreadable_copy_is_still_no_match():
    assert not main._quarantine_same_payload("{", "{}") and not main._quarantine_same_payload(None, "{}")
    assert not main._quarantine_same_payload("null", "{}") and not main._quarantine_same_payload({}, "{")


def test_the_admin_page_finds_the_repeat_of_a_reviewed_copy():
    """The second caller of the comparison: the triage of the held reports."""
    new = _held("ffa")
    row = {"room": ROOM, "payload": _text_of(_with_nulls(new))}
    assert main._triage_recapture(_text_of(new), ROOM, [row]) is row
    assert main._triage_recapture(_text_of(_held("ffa", blocks_strict=3)), ROOM, [row]) is None


def _same_mutant(compare=None, null=None):
    """_quarantine_same_payload on edited text: `compare` edits its own, `null`
    that of schemas.without_nulls."""
    def edited(fn, swap):
        src = inspect.getsource(fn).replace("\r\n", "\n")
        if swap:
            assert src.count(swap[0]) == 1, swap[0]
            src = src.replace(*swap)
        return src
    below = dict(vars(schemas))
    exec(compile(edited(schemas.without_nulls, null), "without_nulls_mutant", "exec"), below)
    ns = dict(vars(main), _schema_without_nulls=below["without_nulls"])
    exec(compile(edited(main._quarantine_same_payload, compare), "same_payload_mutant", "exec"), ns)
    return ns["_quarantine_same_payload"]


RETURN = "left, right = _schema_without_nulls(left), _schema_without_nulls(right)"


def test_control_the_comparison_on_unchanged_text_passes_both_checks():
    for mode in MODES:
        _check_one_account(_same_mutant(), mode)
        _check_two_accounts(_same_mutant(), mode)


@pytest.mark.parametrize("compare, null", [
    ((RETURN, "return left == right"), None),                            # as before this change
    ((RETURN, "return _schema_without_nulls(left) == right"), None),     # one side only
    ((RETURN, "return left == _schema_without_nulls(right)"), None),
    (None, ("{k: without_nulls(v) for", "{k: v for")),                   # the top level only
    (None, ("[without_nulls(v) for v in node]", "list(node)")),          # not inside a list
    ((RETURN, "pass"), None)])                                           # not at all
def test_mutant_a_comparison_that_counts_a_null_is_caught(compare, null):
    same = _same_mutant(compare, null)
    with pytest.raises(AssertionError, match="one report is taken for two accounts"):
        for mode in MODES:
            _check_one_account(same, mode)


@pytest.mark.parametrize("null", [
    ("if v is not None}", "if v}"),                                      # 0, false, "" and [] gone as well
    ("if v is not None}", 'if v is not None and k != "blocks_strict"}'),  # the count itself left out of the comparison
    ("if v is not None}", 'if v is not None and k != "blocks_strict_presses"}'),      # and its presses
    ("for v in node]", "for v in node if v is not None]")])              # a place in a list gone
def test_mutant_a_comparison_that_drops_a_value_is_caught(null):
    same = _same_mutant(null=null)
    with pytest.raises(AssertionError, match="two accounts are taken for one"):
        for mode in MODES:
            _check_two_accounts(same, mode)


def _models_in(annotation):
    """The models named anywhere in `annotation`."""
    here = [annotation] if isinstance(annotation, type) and issubclass(annotation, BaseModel) else []
    return here + [m for arg in get_args(annotation) for m in _models_in(arg)]


def _null_with_a_meaning(model, path=""):
    """The fields that may be null and are something else when left out: for
    them the comparison would join two different accounts."""
    out = []
    for name, info in model.model_fields.items():
        if type(None) in get_args(info.annotation) and info.default is not None:
            out.append(path + name)
        for inner in _models_in(info.annotation):
            out += _null_with_a_meaning(inner, path + name + ".")
    return out


@pytest.mark.parametrize("model", [schemas.TeamMatchReport, schemas.FfaMatchReport])
def test_in_a_kept_report_a_null_always_means_what_absence_means(model):
    """What the comparison rests on. A field that breaks it is named here
    before two accounts of a game can be taken for one."""
    assert _null_with_a_meaning(model) == []


def test_control_a_null_with_a_meaning_of_its_own_is_named():
    class Inner(BaseModel):
        zero: int | None = 0
        must: int | None
        fine: int | None = None
        plain: int = 0

    class Outer(BaseModel):
        rows: list[Inner] = Field(default_factory=list)
        one: Inner | None = None
    assert _null_with_a_meaning(Outer) == ["rows.zero", "rows.must", "one.zero", "one.must"]


# -- the migration's text ----------------------------------------------------------------

FILES = {"migration": "520_blocks_strict.sql", "rollback": "rollback_520_blocks_strict.sql"}
TABLES = ["matches", "team_match_telemetry", "ffa_match_players"]


def _sql(which):
    return (BACKEND / "sql" / FILES[which]).read_text(encoding="utf-8").replace("\r\n", "\n")


def _check_transactions(sql):
    """One transaction a table, in one order, each with its limits set before
    anything that can wait for a lock."""
    stmts = [" ".join(s.split()) for s in reruns._top_level_statements(sql)]
    assert len(stmts) == 7 * len(TABLES), "not three transactions of seven statements"
    for i, table in enumerate(TABLES):
        part = stmts[7 * i:7 * i + 7]
        assert part[0] == "BEGIN" and part[-1] == "COMMIT", "a transaction is not explicit"
        assert tuple(part[1:5]) == reruns._391_TIMEOUTS, "a transaction runs without its limits"
        assert part[5].startswith("DO $") and part[5].count("ALTER TABLE") == 1, part[5][:60]
        assert "ALTER TABLE %s " % table in part[5], "a table out of its order"


@pytest.mark.parametrize("which", sorted(FILES))
def test_each_table_has_a_transaction_of_its_own_with_its_limits(which):
    _check_transactions(_sql(which))


@pytest.mark.parametrize("old, new, says", [
    ("COMMIT;\n\nBEGIN;\n", "", "not three transactions"),
    ("SET LOCAL lock_timeout = '5s';", "SET LOCAL lock_timeout = '0';", "without its limits")])
def test_mutant_a_joined_or_unlimited_transaction_is_caught(old, new, says):
    sql = _sql("migration")
    assert sql.count(old) >= 2
    with pytest.raises(AssertionError, match=says):
        _check_transactions(sql.replace(old, new, 1))


def _check_no_old_row_written(sql):
    """No default, no column that must have a value and no statement that
    writes a row. `IS NOT NULL` is a question, not a column's rule."""
    code = "\n".join(ln for ln in sql.splitlines() if not ln.lstrip().startswith("--"))
    found = re.search(r"\bDEFAULT\b|\bUPDATE\b|\bINSERT\b|(?<!IS )\bNOT NULL\b", code)
    assert not found, "an old row is written: %s" % found.group(0)


@pytest.mark.parametrize("which", sorted(FILES))
def test_no_old_row_is_written(which):
    _check_no_old_row_written(_sql(which))


@pytest.mark.parametrize("name, end", [("p1_blocks_strict", ","), ("p2_blocks_strict_presses", ";")])
@pytest.mark.parametrize("rule", ["NOT NULL", "DEFAULT 0"])
def test_mutant_a_column_that_fills_old_rows_is_caught(name, end, rule):
    sql, old = _sql("migration"), "%s INTEGER%s" % (name, end)
    assert sql.count(old) == 1
    with pytest.raises(AssertionError, match="an old row is written"):
        _check_no_old_row_written(sql.replace(old, "%s INTEGER %s%s" % (name, rule, end)))


COLUMNS_OF = {"matches": sorted(COLUMNS), "team_match_telemetry": sorted(PAIR), "ffa_match_players": sorted(PAIR)}


def _check_every_column(sql):
    """Each table's block changes exactly its own columns, and the names it
    looks up in the catalog first are the same ones: a name left out there
    would leave a half-made table as it is, or its shape unread."""
    for block in (s for s in reruns._top_level_statements(sql) if s.lstrip().startswith("DO $")):
        table = re.search(r"ALTER TABLE (\w+)", block).group(1)
        changed = sorted(re.findall(r"COLUMN IF (?:NOT )?EXISTS (\w+)", block))
        asked = sorted(re.findall(r"'((?:p[12]_)?blocks_strict(?:_presses)?)'", block))
        assert changed == asked == COLUMNS_OF[table], "a column of %s is missing: %s" % (table, (changed, asked))


@pytest.mark.parametrize("which", sorted(FILES))
def test_the_file_names_every_column_where_it_looks_and_where_it_acts(which):
    _check_every_column(_sql(which))


@pytest.mark.parametrize("which, old, new", [
    ("migration", "ARRAY['blocks_strict', 'blocks_strict_presses']", "ARRAY['blocks_strict']"),
    ("migration", " INTEGER,\n      ADD COLUMN IF NOT EXISTS blocks_strict_presses INTEGER;", " INTEGER;"),
    ("rollback", "IN ('blocks_strict', 'blocks_strict_presses')", "IN ('blocks_strict')"),
    ("rollback", ",\n      DROP COLUMN IF EXISTS p2_blocks_strict_presses;", ";")])
def test_mutant_a_column_left_out_of_a_file_is_caught(which, old, new):
    sql = _sql(which)
    assert old in sql
    with pytest.raises(AssertionError, match="is missing"):
        _check_every_column(sql.replace(old, new, 1))

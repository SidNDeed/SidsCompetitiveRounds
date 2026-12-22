"""1v1 movement evidence, the server's checks without a database (migration
477): the envelope and its contract word, the byte bound, the canonical and
the signature, the record by the team movement check with one other fighter,
the words of a refusal, the switch, the migration's shape, and what the
module's statements name. Every refusal case has its control beside it: the
same input with the one change undone is accepted. Numbers that a test proves
are written in the test, never read from the module."""

import ast
import asyncio
import copy
import hashlib
import hmac
import json
import os
import re
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import movement_evidence as mve  # noqa: E402
import movement_evidence_fixtures as fx  # noqa: E402
import seat_evidence as se  # noqa: E402
import team_evidence as te  # noqa: E402
import test_activity_hourly_migration_shape as shape  # noqa: E402
import test_team_evidence_pure as tp  # noqa: E402

API = os.path.join(HERE, "..", "api")
SQL = os.path.join(HERE, "..", "sql")
FILES = (("477_movement_evidence.sql", "migration"),
         ("rollback_477_movement_evidence.sql", "rollback"))


def _sql(name):
    with open(os.path.join(SQL, name), encoding="utf-8") as fh:
        return fh.read()


def _accept(body):
    """The three steps of the route before its database work."""
    env = mve.mve_parse_envelope(body)
    assert mve.mve_verify_sig(fx.KEY, env)
    te.parse_team_record(env)
    return env


def _envelope_refused(body):
    with pytest.raises(se.EvidenceRefused) as ex:
        mve.mve_parse_envelope(body)
    return ex.value.status, ex.value.field


def _record_refused(rec=None, *, text=None):
    """The route's (status, word) for a record the shared check refuses."""
    env = mve.mve_parse_envelope(fx.body(rec, text=text))
    with pytest.raises(te.TeamRefused) as ex:
        te.parse_team_record(env)
    r = mve.mve_record_refusal(ex.value)
    assert type(r) is se.EvidenceRefused
    return r.status, r.field


# -- the envelope ----------------------------------------------------------------------

def test_a_well_formed_body_is_accepted_and_carries_what_the_record_check_reads():
    env = _accept(fx.body())
    assert (env["seat"], env["other"]) == (fx.SEAT, fx.OTHER)
    assert (env["stable"], env["attach"]) == (fx.STABLE, fx.STABLE + "_r1")
    assert (env["kind"], env["others"], env["mode"]) == ("movement", [fx.OTHER], "1v1")


@pytest.mark.parametrize("word", [2, "2", "movement-evidence-v2", "team-evidence-v1", None, True])
def test_any_other_contract_word_is_400_contract(word):
    body = fx.body()
    _accept(body)
    assert _envelope_refused(dict(body, contract=word)) == (400, "contract")


@pytest.mark.parametrize("edit,answer", [
    (lambda b: b.pop("sig"), (400, "envelope_keys")),
    (lambda b: b.update(extra=1), (400, "envelope_keys")),
    (lambda b: b.update(other_steam_id=b["seat_steam_id"]), (400, "steam_ids")),
    (lambda b: b.update(stable_game_key="with space"), (400, "stable_game_key")),
    (lambda b: b.update(attach_key="another_room_r1"), (400, "attach_key")),
    (lambda b: b.update(sig="0" * 63), (400, "sig")),
    (lambda b: b.update(record=""), (400, "record")),
    (lambda b: b.update(record="\u00e9"), (422, "record_ascii")),
])
def test_the_envelope_rules_are_the_seat_evidence_envelopes(edit, answer):
    body = fx.body()
    _accept(body)
    edit(body)
    assert _envelope_refused(body) == answer


def test_a_body_that_is_not_an_object_is_400_body():
    for body in (None, [], "x", 1):
        assert _envelope_refused(body) == (400, "body")


def test_a_body_that_names_a_member_twice_is_400_body_dup():
    """json keeps the later value, so the doubled body reads as the good one: the
    reader's mark (seat_evidence.sev_body) is what tells the two apart."""
    good = fx.body()
    raw = json.dumps(good)
    for name in good:
        twice = "{%s:0,%s" % (json.dumps(name), raw[1:])
        assert json.loads(twice) == good, name
        assert _envelope_refused(se.sev_body(twice)) == (400, "body_dup"), name
    _accept(se.sev_body(raw))


def test_the_envelope_check_does_not_change_the_body_it_is_given():
    body = fx.body()
    before = copy.deepcopy(body)
    mve.mve_parse_envelope(body)
    assert body == before


def test_a_record_of_3072_bytes_is_accepted_and_one_byte_more_is_413():
    """3072 is written here; it is the team movement record's bound for one
    other fighter (1536 + 1536), read from that module beside it."""
    assert te.record_cap("movement", 1) == 3072
    env = _accept(fx.body(text=fx.padded(3072)))
    assert len(env["record_bytes"]) == 3072
    assert _envelope_refused(fx.body(text=fx.padded(3073))) == (413, "record_bytes")


# -- the canonical and the signature ------------------------------------------------------

def test_the_canonical_is_the_written_string():
    env = mve.mve_parse_envelope(fx.body())
    sha = lambda s: hashlib.sha256(s.encode("ascii")).hexdigest()  # noqa: E731
    want = ("movement-evidence:v1:" + "1000000000002200" + ":" + "1000000000002201" + ":"
            + sha("room_move_test_000417") + ":" + sha("room_move_test_000417_r1") + ":"
            + sha(fx.dumps(fx.record())))
    assert mve.mve_canonical(env) == want
    assert env["sig"] == hmac.new(fx.KEY.encode(), want.encode(), hashlib.sha256).hexdigest()


def test_the_signature_holds_for_this_key_and_no_other_nor_for_no_key():
    env = mve.mve_parse_envelope(fx.body())
    assert mve.mve_verify_sig(fx.KEY, env) is True
    assert mve.mve_verify_sig("another-key", env) is False
    unsigned = dict(env, sig=mve.mve_sign("", env))
    assert mve.mve_verify_sig("", unsigned) is False


def test_the_seat_evidence_signature_of_the_same_values_does_not_hold():
    """The prefix keeps the two canonicals apart: the same seats, keys and
    record signed as seat evidence is no movement signature."""
    env = mve.mve_parse_envelope(fx.body())
    seat_sig = hmac.new(fx.KEY.encode(), se.record_canonical(env).encode(), hashlib.sha256).hexdigest()
    assert mve.mve_verify_sig(fx.KEY, dict(env, sig=seat_sig)) is False


@pytest.mark.parametrize("field,value", [
    ("seat", "1000000000002209"), ("other", "1000000000002209"),
    ("stable", "room_move_test_000418"), ("attach", "room_move_test_000417_r2"),
    ("record_bytes", b"{}")])
def test_the_signature_covers_every_field(field, value):
    env = mve.mve_parse_envelope(fx.body())
    assert mve.mve_verify_sig(fx.KEY, env)
    assert not mve.mve_verify_sig(fx.KEY, dict(env, **{field: value}))


# -- the record, by the team movement check -------------------------------------------------

def _set(path, value):
    def edit(rec):
        at = rec
        for p in path[:-1]:
            at = at[p]
        at[path[-1]] = value
    return edit


@pytest.mark.parametrize("edit,word", [
    (_set(("schema",), 2), "schema"),
    (_set(("extra",), 1), "keys"),
    (_set(("o",), []), "o"),
    (_set(("x", "late"), 10), "x"),
    (_set(("s", "h"), [0] * 31), "s.h"),
    (_set(("o", 0, "h"), [0] * 33), "o.h"),
    (_set(("s", "pk"), [1, 2]), "s.pk"),
    (_set(("o", 0, "pv"), [1, 2]), "o.pv"),
    (_set(("o", 0, "ms"), [0] * 92), "o.ms"),
    (_set(("s", "n"), -1), "s.n"),
])
def test_a_record_outside_the_form_is_422_with_its_place(edit, word):
    _accept(fx.body(fx.record()))
    rec = fx.record()
    edit(rec)
    assert _record_refused(rec) == (422, word)


def test_two_other_parts_are_refused_a_1v1_record_has_one():
    rec = fx.record()
    rec["o"].append(copy.deepcopy(rec["o"][0]))
    assert _record_refused(rec) == (422, "o")


def test_the_keys_of_a_part_stand_in_the_written_order():
    assert list(fx.record()["s"]) == ["h", "pk", "pv", "ms", "n", "g", "omit"]
    rec = fx.record()
    rec["s"] = {k: rec["s"][k] for k in ("pk", "h", "pv", "ms", "n", "g", "omit")}
    assert _record_refused(rec) == (422, "s.key_order")


@pytest.mark.parametrize("old,new,word", [
    ('{"schema":1,', '{"schema":1,"schema":1,', "record_dup"),
    ('"late":0', '"late":0.0', "record_number"),
    ('"late":0', '"late":NaN', "record_number"),
    ('"late":0', '"late":', "record_json"),
])
def test_a_text_the_strict_decode_refuses_is_422_with_its_word(old, new, word):
    text = fx.dumps(fx.record())
    assert text.count(old) == 1
    _accept(fx.body(text=text))
    assert _record_refused(text=text.replace(old, new)) == (422, word)


def test_a_place_outside_the_closed_list_is_answered_with_the_word_record():
    """Every answered word is one of the module's own literals, so a key name
    that a record carries is never in an answer."""
    inside = te.TeamRefused(422, "team.record", "o[0].pk")
    assert mve.mve_record_refusal(inside).field == "o.pk"
    for at in ("s.some_key", "o[1].h", "o[0].h[3]", ""):
        r = mve.mve_record_refusal(te.TeamRefused(422, "team.record", at))
        assert (r.status, r.field) == (422, "record"), at


# -- the switch ---------------------------------------------------------------------------

class _Db:
    def __init__(self, row):
        self.row, self.asked = row, []

    async def execute(self, _statement, params):
        self.asked.append(params)
        return self

    def first(self):
        return self.row


@pytest.mark.parametrize("row,is_open", [
    (None, False), (("0",), False), (("",), False), (("on",), False), (("11",), False), (("1",), True)])
def test_the_route_stores_only_while_the_switch_row_says_1(row, is_open):
    db = _Db(row)
    assert asyncio.run(mve.mve_open(db)) is is_open
    assert db.asked == [{"k": "movement_evidence_accept"}]


# -- the retention pass's own answers (the steps themselves: the PostgreSQL file) ----------

def test_an_error_in_the_retention_pass_is_a_word_not_an_exception():
    def broken():
        raise OSError("no database")
    assert asyncio.run(mve.mve_retention_pass(broken, True)) == {"error": "OSError"}


# -- the migration --------------------------------------------------------------------------

@pytest.mark.parametrize("name,kind", FILES)
def test_477_and_its_rollback_hold_the_house_shape(name, kind, monkeypatch):
    monkeypatch.setattr(shape, "TABLE", "movement_evidence")
    assert shape._problems(_sql(name), kind) == []


@pytest.mark.parametrize("name,kind,mutant", [
    (n, k, m) for n, k in FILES
    for m in ("no BEGIN", "no COMMIT", "lock_timeout 6s", "idle 6s", "statement_timeout 26s",
              "synchronous_commit on", "lock and idle swapped", "a second statement",
              "a bound set again later", "no sum in the comment", "no timer sentence",
              "no standby sentence")])
def test_each_house_mutant_of_477_turns_the_check_red(name, kind, mutant, monkeypatch):
    monkeypatch.setattr(shape, "TABLE", "movement_evidence")
    text = dict(shape._mutants(_sql(name), kind))[mutant]
    assert shape._problems(text, kind)


def test_477s_keys_to_players_are_its_last_statements():
    text = _sql("477_movement_evidence.sql")
    assert re.findall(r"\$\w*\$", text) == ["$$", "$$"]
    assert [s for s in tp._sql_literals(text) if "--" in s] == []
    assert tp._players_problems(text) == []
    inline = text.replace("seat_player_id     UUID        NOT NULL,",
                          "seat_player_id     UUID        NOT NULL REFERENCES players(id),", 1)
    assert inline != text and tp._players_problems(inline)


def test_477_writes_no_row_and_names_the_stores_three_conflict_words():
    text = _sql("477_movement_evidence.sql")
    code = "\n".join(tp._do_body(text))
    assert not re.search(r"\b(INSERT|UPDATE|DELETE)\b", code.replace("ON DELETE CASCADE", ""))
    assert tp._check_words(text, "conflict_kind") == ["attach_key", "other_seat", "payload"]


# -- what the module names -------------------------------------------------------------------

def _tree():
    with open(mve.__file__, encoding="utf-8") as fh:
        return ast.parse(fh.read())


def test_every_statement_writes_only_this_table():
    sql = [n.value for n in ast.walk(_tree()) if isinstance(n, ast.Constant)
           and isinstance(n.value, str) and re.match(r"\s*(SELECT|INSERT|UPDATE|DELETE|WITH)\b", n.value)]
    assert len(sql) == 10, len(sql)
    named, written = set(), set()
    for s in sql:
        named |= set(re.findall(r"\b(?:FROM|INTO|UPDATE|JOIN)\s+([a-z_]+)", s))
        written |= set(re.findall(r"\b(?:INTO|UPDATE|DELETE FROM)\s+([a-z_]+)", s))
    assert written == {"movement_evidence"}, written
    assert named == {"movement_evidence", "matches", "runtime_settings", "found"}, named
    assert not [n.lineno for n in ast.walk(_tree()) if isinstance(n, ast.JoinedStr)]


def test_every_top_level_name_carries_the_modules_prefix():
    """The route manifest's gate resolves a name in every module that binds
    it, so a name shared with another module would carry this module's code
    into routes that never call it."""
    names = {n for n, _line in tp._module_bindings(_tree())}
    assert len(names) > 20
    assert {n for n in names if not n.lstrip("_").lower().startswith("mve_")} == set()


def test_the_module_imports_only_the_seat_evidence_module_of_the_api():
    found = set()
    for n in ast.walk(_tree()):
        if isinstance(n, ast.Import):
            found |= {a.name for a in n.names}
        elif isinstance(n, ast.ImportFrom):
            found.add(n.module)
    assert found == {"__future__", "hashlib", "hmac", "sqlalchemy", "seat_evidence"}


def test_the_client_and_the_server_name_one_path():
    """The path is written here as the client lane writes it (ROUTE_MOVEMENT;
    this tree's client does not name the route yet)."""
    assert mve.MVE_PATH == "/api/v1/matches/movement-evidence"
    with open(os.path.join(API, "main.py"), encoding="utf-8") as fh:
        src = fh.read()
    assert src.count('@app.post("/api/v1/matches/movement-evidence"') == 1


def test_the_fixture_record_is_the_team_form_with_one_other():
    rec = json.loads(fx.body()["record"])
    assert list(rec) == ["schema", "s", "o", "x"] and len(rec["o"]) == 1

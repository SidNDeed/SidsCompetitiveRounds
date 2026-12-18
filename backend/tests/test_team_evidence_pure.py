"""Team-game evidence, the server's checks without a database (slice A1,
contract team-evidence-v1): the envelope, the canonical and its digest, each
kind's team form, the changed bounds, the cap by fighters, and the shared
vectors file. Every refusal case has its control beside it: the same input
with the one change undone is accepted."""

import base64
import hashlib
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import seat_evidence as se  # noqa: E402
import team_evidence as te  # noqa: E402
import team_evidence_fixtures as fx  # noqa: E402


def _accept(kind, mode, rec, **kw):
    b = fx.body(kind, mode, rec, **kw)
    env = te.parse_envelope(b, kind)
    assert te.verify_sig(fx.KEY, env)
    te.parse_record(env)
    te.check_others(env)
    return env


def _refused(kind, mode, rec=None, *, body=None, step="record", **kw):
    b = body if body is not None else fx.body(kind, mode, rec, **kw)
    with pytest.raises(se.EvidenceRefused) as ex:
        env = te.parse_envelope(b, kind)
        if step in ("record", "others"):
            te.parse_record(env)
        if step == "others":
            te.check_others(env)
    return ex.value


# -- each kind's team form ---------------------------------------------------------

@pytest.mark.parametrize("kind", te.ACCEPTED_KINDS)
@pytest.mark.parametrize("mode,k", [("2v2", 3), ("1v2", 2), ("ffa", 1), ("ffa", 5), ("ffa", 9)])
def test_each_kind_is_accepted_in_its_team_form(kind, mode, k):
    _accept(kind, mode, fx.record_for(kind, mode, k))


def test_the_combat_kind_answers_404_until_its_one_line_opens_it(monkeypatch):
    """The combat team form is checked, but the kind is not open: its route
    answers 404 `team.kind`. Adding "combat" to ACCEPTED_KINDS is the one
    change that opens it (the same well-formed record is then accepted)."""
    rec = fx.combat_record(3)
    r = _refused("combat", "2v2", rec, step="env")
    assert (r.status, r.field, r.at) == (404, "team.kind", "not_open")
    monkeypatch.setattr(te, "ACCEPTED_KINDS", te.ACCEPTED_KINDS + ("combat",))
    _accept("combat", "2v2", rec)


@pytest.mark.parametrize("k", [1, 3, 9])
def test_the_combat_team_form_on_this_trees_wire(monkeypatch, k):
    monkeypatch.setattr(te, "ACCEPTED_KINDS", te.ACCEPTED_KINDS + ("combat",))
    rec = fx.combat_record(k)
    _accept("combat", "ffa", rec)
    bad = fx.clone(rec)
    bad["o"][k - 1]["b5_tot_o"] = bad["o"][k - 1]["b5_tot_o"] + [0]      # a split row's width
    assert _refused("combat", "ffa", bad).at == "o[%d].b5_tot_o" % (k - 1)
    bad = fx.clone(rec)
    bad["s"]["b5_tot"] = bad["s"].pop("b5_tot_s")                         # the 1v1 name
    assert _refused("combat", "ffa", bad).at.startswith("s.")
    bad = fx.clone(rec)
    del bad["o"][0]["a1_tot"]                                             # amended: a1_tot per other
    assert _refused("combat", "ffa", bad).at == "o[0].a1_tot"


def test_a_self_key_inside_an_other_part_is_refused():
    rec = fx.seat_record(3)
    rec["o"][1] = dict(rec["o"][1], master=1)
    r = _refused("seat", "2v2", rec)
    assert (r.status, r.field, r.at) == (422, "team.record", "o[1].master")
    _accept("seat", "2v2", fx.seat_record(3))


def test_an_other_key_inside_the_self_part_is_refused():
    rec = fx.identity_clock_record(3)
    s = dict(rec["s"])
    s["gclk"] = rec["o"][0]["gclk"]
    rec["s"] = s
    assert _refused("identity_clock", "2v2", rec).at.startswith("s.")


def test_the_part_count_must_equal_the_others_count(monkeypatch):
    monkeypatch.setattr(te, "ACCEPTED_KINDS", te.ACCEPTED_KINDS + ("combat",))
    for kind, make in (("movement", fx.movement_record), ("combat", fx.combat_record)):
        rec = make(3)
        short, over = fx.clone(rec), fx.clone(rec)
        short["o"].pop()
        over["o"].append(fx.clone(rec["o"][-1]))
        for bad in (short, over):
            assert _refused(kind, "2v2", bad, others_=fx.OTHERS9[:3]).at == "o", kind
        _accept(kind, "2v2", rec)


@pytest.mark.parametrize("late,ok", [(0, True), (9, True), (10, False), (-1, False)])
def test_x_late_is_0_to_9(late, ok):
    rec = fx.movement_record(2)
    rec["x"]["late"] = late
    if ok:
        _accept("movement", "ffa", rec)
    else:
        assert _refused("movement", "ffa", rec).at == "x"


def test_seat_rounds_take_10_in_the_team_form_and_1v1_still_stops_at_9():
    rec = fx.seat_record(3)
    rec["o"][2]["rounds"] = [10, 7]
    _accept("seat", "2v2", rec)
    rec["o"][2]["rounds"] = [11, 7]
    assert _refused("seat", "2v2", rec).at == "o[2].rounds"
    with pytest.raises(se.EvidenceRefused):
        se.check_record(fx.sfx.base_record(rounds=[10, 7]))


def test_a_seat_event_rule_is_checked_in_each_other_part():
    rec = fx.seat_record(3)
    # a received hit is always path 0 (seat_evidence.check_events)
    rec["o"][1]["hit_recv"] = [[1, 5, 0, 1, 7, 0, 0, -1]]
    assert _refused("seat", "2v2", rec).at == "o[1].hit_recv.path"
    rec["o"][1]["hit_recv"] = [[0, 5, 0, 1, 7, 0, 0, -1]]
    _accept("seat", "2v2", rec)


def test_an_identity_clock_rule_is_checked_against_each_other_part():
    rec = fx.identity_clock_record(3)
    n, sat, bins = rec["o"][2]["tdg"]
    rec["o"][2]["tdg"] = [n + 1, sat, bins]
    assert _refused("identity_clock", "2v2", rec).at == "o[2].tdg"


def test_movement_peaks_are_descending():
    rec = fx.movement_record(1)
    rec["o"][0]["pk"] = [100, 200]
    assert _refused("movement", "ffa", rec).at == "o[0].pk"
    rec["o"][0]["pk"] = [200, 100]
    _accept("movement", "ffa", rec)


# -- card: role widened to slot (contract 4.2) ---------------------------------------

def test_card_po_holds_ten_slots_and_no_more():
    rec = fx.card_record_ffa(9)
    rec["po"] = list(range(10))
    _accept("card", "ffa", rec)
    rec["po"] = list(range(10)) + [0]
    assert _refused("card", "ffa", rec).at == "po"


def test_card_slot_values_stop_at_k():
    rec = fx.card_record(3)
    rec["ap"][0][0] = 3
    _accept("card", "2v2", rec)
    rec["ap"][0][0] = 4
    assert _refused("card", "2v2", rec).at == "ap"


@pytest.mark.parametrize("key", ["held0", "tot"])
def test_card_slot_rows_are_k_plus_one(key):
    rec = fx.card_record(3)
    assert len(rec[key]) == 4
    # one row short and one row over are both refused
    for rows in (rec[key][:-1], rec[key] + [rec[key][-1]]):
        bad = dict(rec)
        bad[key] = rows
        assert _refused("card", "2v2", bad, others_=fx.OTHERS9[:3]).at == key


def test_card_schema_2_appends_sk_and_rg_and_schema_1_refuses_them():
    _accept("card", "2v2", fx.card_record(3, schema=2))
    rec = fx.card_record(3, schema=2)
    rec["schema"] = 1
    assert _refused("card", "2v2", rec).at == "ph"
    rec = fx.card_record(3, schema=2)
    rec["hd"][1][18] = 1
    assert _refused("card", "2v2", rec).at == "hd"


def test_card_in_ffa_holds_only_this_seats_own_hands():
    rec = fx.card_record(3)
    assert any(row[2] != 0 for row in rec["hd"])
    assert _refused("card", "ffa", rec).at == "hd.w"
    _accept("card", "2v2", rec)
    _accept("card", "ffa", fx.card_record_ffa(3))


def test_card_x_is_last():
    rec = fx.card_record(3)
    x = rec.pop("x")
    rec = dict([("x", x)] + list(rec.items()))
    assert _refused("card", "2v2", rec).at == "key_order"
    rec = fx.card_record(3)
    rec["x"] = {"late": 10}
    assert _refused("card", "2v2", rec).at == "x"


# -- the envelope (contract 2.3) ------------------------------------------------------

def _good():
    return fx.body("movement", "2v2", fx.movement_record(3))


@pytest.mark.parametrize("edit,field,status", [
    (lambda b: b.update(contract="team-evidence-v2"), "team.contract", 400),
    (lambda b: b.pop("mode"), "team.contract", 400),
    (lambda b: b.update(extra=1), "team.contract", 400),
    (lambda b: b.update(kind="seat"), "team.kind", 400),
    (lambda b: b.update(kind="clock"), "team.kind", 400),
    (lambda b: b.update(seat_steam_id="12345"), "team.steam_ids", 400),
    (lambda b: b.update(others=[]), "team.others", 400),
    (lambda b: b.update(others=fx.OTHERS9 + ["1000000000001110"]), "team.others", 400),
    (lambda b: b.update(others=[1000000000001101]), "team.others", 400),
    (lambda b: b.update(mode="1v1"), "team.mode", 400),
    (lambda b: b.update(evidence_key="room_team_test_12345"), "team.evidence_key", 400),
    (lambda b: b.update(evidence_key="x" * 54 + "_000001"), "team.evidence_key", 400),
    (lambda b: b.update(sig="A" * 64), "team.sig", 400),
    (lambda b: b.update(record="{\"schema\":1,\"s\":\"\u00e9\"}"), "team.record", 422),
])
def test_envelope_refusals_each_with_its_word(edit, field, status):
    b = _good()
    edit(b)
    r = _refused("movement", "2v2", body=b, step="env")
    assert (r.status, r.field) == (status, field)
    te.parse_envelope(_good(), "movement")


def test_others_distinct_ascending_and_without_the_seat():
    rec = fx.movement_record(3)
    o = fx.OTHERS9
    # the seat case is in ascending order, so only the seat rule can refuse it
    for bad, seat, at in (([o[1], o[0], o[2]], fx.SEAT, "order"),
                          ([o[0], o[0], o[2]], fx.SEAT, "order"),
                          ([o[0], o[1], o[2]], o[1], "seat_in_others")):
        r = _refused("movement", "2v2", rec, others_=bad, seat=seat, step="others")
        assert (r.status, r.field, r.at) == (422, "team.others", at)
    _accept("movement", "2v2", rec, others_=o[:3])


def test_the_cap_is_self_plus_k_others():
    assert te.record_cap("seat", 9) == 114688
    assert te.record_cap("card", 9) == 77824
    assert te.record_cap("identity_clock", 9) == 90112
    assert te.record_cap("movement", 9) == 15360
    assert te.record_cap("combat", 9) == 163840
    for k in (1, 3, 9):
        cap = te.record_cap("movement", k)
        pad = " " * (cap - 2)
        b = fx.body("movement", "ffa", fx.movement_record(k), text="{}" + pad)
        te.parse_envelope(b, "movement")                     # at the cap: past the size check
        b = fx.body("movement", "ffa", fx.movement_record(k), text="{}" + pad + " ")
        r = _refused("movement", "ffa", body=b, step="env")
        assert (r.status, r.field) == (413, "team.cap")


def test_a_float_or_a_nul_in_the_record_is_refused():
    rec = fx.movement_record(1)
    text = fx.dumps(rec).replace('"n":160', '"n":160.0', 1)
    assert _refused("movement", "ffa", body=fx.body("movement", "ffa", rec, text=text)).at == "record_number"
    text = fx.dumps(rec).replace('"x":{"late":0}', '"x":{"late":0,"z":"\\u0000"}', 1)
    assert _refused("movement", "ffa", body=fx.body("movement", "ffa", rec, text=text)).at == "record_json"


# -- the canonical and its digest (contract 2.4) --------------------------------------

def test_the_canonical_is_the_contract_string_field_by_field():
    rec = fx.movement_record(2)
    b = fx.body("movement", "1v2", rec)
    env = te.parse_envelope(b, "movement")
    h = lambda s: hashlib.sha256(s).hexdigest()  # noqa: E731
    want = ("team-evidence:v1:movement:" + fx.SEAT + ":" + fx.OTHERS9[0] + "," + fx.OTHERS9[1]
            + ":" + h(fx.EVIDENCE_KEY.encode()) + ":1v2:" + h(b["record"].encode()))
    assert te.canonical(env) == want
    assert te.canon_digest(env) == h(want.encode())


@pytest.mark.parametrize("field,value", [("mode", "ffa"), ("evidence_key", "room_team_test_000418"),
                                         ("kind", "seat")])
def test_the_signature_covers_mode_key_and_kind(field, value):
    b = _good()
    env = te.parse_envelope(b, "movement")
    assert te.verify_sig(fx.KEY, env)
    env2 = dict(env, **{{"evidence_key": "key"}.get(field, field): value})
    assert not te.verify_sig(fx.KEY, env2)
    assert not te.verify_sig("", env)


def test_two_records_equal_in_bytes_differ_in_canon_digest_when_one_other_differs():
    """K25: two unknown Steam ids store NULL alike; the digest still tells them apart."""
    rec = fx.movement_record(3)
    a = te.parse_envelope(fx.body("movement", "2v2", rec), "movement")
    other = list(fx.OTHERS9[:2]) + ["1000000000001199"]
    b = te.parse_envelope(fx.body("movement", "2v2", rec, others_=other), "movement")
    assert a["record_bytes"] == b["record_bytes"]
    assert te.canon_digest(a) != te.canon_digest(b)


# -- the shared vectors file (contract 4.9) ------------------------------------------

def _vectors():
    with open(fx.VECTORS_PATH, encoding="utf-8") as f:
        return f.read()


def test_the_vectors_file_is_what_the_fixtures_build():
    assert _vectors() == fx.vectors_text()


def test_every_vector_is_accepted_and_its_canonical_rebuilt():
    doc = json.loads(_vectors())
    assert doc["contract"] == te.CONTRACT
    seen = set()
    for v in doc["vectors"]:
        raw = base64.b64decode(v["bytes_b64"])
        assert hashlib.sha256(raw).hexdigest() == v["sha256"], v["name"]
        text = raw.decode("ascii")
        ins = v["inputs"]
        assert json.loads(text) == ins["record"], v["name"]
        b = fx.body(v["kind"], v["mode"], ins["record"], others_=ins["others"], text=text)
        env = _accept(v["kind"], v["mode"], ins["record"], others_=ins["others"], text=text)
        assert te.canonical(env) == v["canonical"], v["name"]
        assert len(ins["others"]) + 1 == v["fighters"]
        assert b["record"] == text
        seen.add((v["kind"], v["mode"]))
    assert seen >= {(k, m) for k in te.ACCEPTED_KINDS for m in te.MODES}
    names = {v["name"] for v in doc["vectors"]}
    assert {"seat_ffa10_rounds10", "card_ffa10_po10_tot10", "card_2v2_name_escaped",
            "movement_ffa_late9"} <= names


def test_a_writer_with_a_space_after_a_comma_builds_bytes_no_vector_holds():
    doc = json.loads(_vectors())
    held = {v["bytes_b64"] for v in doc["vectors"]}
    for v in doc["vectors"]:
        spaced = json.dumps(v["inputs"]["record"], separators=(", ", ":"), ensure_ascii=True)
        assert base64.b64encode(spaced.encode()).decode() not in held


# -- fill_key without a database (its statements run in the pg file) ----------------

class _FakeDb:
    def __init__(self, fail=None):
        self.fail, self.calls = fail, []

    async def execute(self, stmt, params=None):
        self.calls.append(("execute", str(stmt)))
        if self.fail is not None:
            raise self.fail

    async def commit(self):
        self.calls.append(("commit", ""))

    async def rollback(self):
        self.calls.append(("rollback", ""))


class _Unique(Exception):
    sqlstate = "23505"


class _Wrapped(Exception):
    def __init__(self, orig):
        super().__init__("wrapped")
        self.orig = orig


def _fill(db, word, value):
    import asyncio
    return asyncio.new_event_loop().run_until_complete(te.fill_key(db, word, "row-1", value))


@pytest.mark.parametrize("value", [123, ["room_x_000001"], {"k": 1}, True, "room_x_12345",
                                   "x" * 54 + "_000001", "room x_000001"])
def test_fill_key_counts_a_value_of_another_form_and_touches_nothing(value):
    db = _FakeDb()
    before = te.FILL_COUNTS["key_form"]
    assert _fill(db, "team", value) == "key_form"
    assert te.FILL_COUNTS["key_form"] == before + 1 and db.calls == []


def test_fill_key_with_no_value_does_nothing_and_counts_nothing():
    db = _FakeDb()
    assert _fill(db, "ffa", None) == "absent" and db.calls == []


@pytest.mark.parametrize("word", ["matches", "team_matches", "", "TEAM"])
def test_fill_key_takes_only_its_closed_map_of_mode_words(word):
    db = _FakeDb()
    assert _fill(db, word, "room_x_000001") == "mode_word" and db.calls == []
    assert set(te.FILL_TABLES) == {"team", "ovt", "ffa"}


def test_fill_key_never_raises_and_ends_its_statement_on_failure():
    db = _FakeDb(fail=RuntimeError("statement failed"))
    assert _fill(db, "team", "room_x_000001") == "fill_failed"
    assert db.calls[-1] == ("rollback", "")
    db = _FakeDb(fail=_Wrapped(_Unique("dup")))
    assert _fill(db, "ovt", "room_x_000001") == "key_taken"
    assert db.calls[-1] == ("rollback", "")


def test_fill_key_writes_only_where_the_row_holds_none():
    for word, table in te.FILL_TABLES.items():
        sql = str(te._FILL_SQL[word])
        assert sql.startswith("UPDATE %s SET evidence_key = :v " % table)
        assert "WHERE id = :id AND evidence_key IS NULL" in sql


def test_a_conflict_answer_carries_the_word_todays_client_reads():
    body = te.answer_body(te.TeamRefused(409, "team.conflict", "payload"))
    assert body == {"status": "conflict", "detail": "team.conflict", "at": "payload"}
    assert te.answer_body(te.TeamRefused(422, "team.record")) == {"detail": "team.record"}


def test_every_statement_of_the_module_names_only_the_lanes_tables():
    """No statement here touches a match result, a rating, gold or a flag: the
    module's SQL names its own two tables, runtime_settings (read), and the
    three game tables only inside fill_key's closed map (one column)."""
    import ast
    import re
    src = open(te.__file__, encoding="utf-8").read()
    # a statement is a string that begins with a statement word (a docstring
    # that mentions one in prose is not SQL)
    sql = [n.value for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Constant)
           and isinstance(n.value, str) and re.match(r"\s*(SELECT|INSERT|UPDATE|DELETE|WITH)\b", n.value)]
    assert len(sql) >= 4, sql
    named = set()
    for s in sql:
        named |= set(re.findall(r"\b(?:FROM|INTO|UPDATE|JOIN)\s+([a-z_%]+)", s))
    assert named <= {"team_evidence", "team_evidence_others", "runtime_settings", "%s"}, named
    assert not re.search(r"\bDELETE\b", " ".join(sql))
    writes = [str(v) for v in te._FILL_SQL.values()]
    assert all(re.fullmatch(r"UPDATE (team|ovt|ffa)_matches SET evidence_key = :v WHERE id = :id "
                            r"AND evidence_key IS NULL RETURNING evidence_key", w) for w in writes)


def test_health_says_only_the_build():
    assert te.health() == {"team_evidence": {"build": te.BUILD}}

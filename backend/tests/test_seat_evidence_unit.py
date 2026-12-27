"""Seat evidence (contract V2), the parts that need no database: the record
bounds, the byte budgeter, the signing canonical, the compat outcome, the
statement scan that keeps match results, ratings and gold out of the lane,
the model columns, the worker's role wiring and its log markers, the health
words, the migration's switches and the bot's review line.

Judging is not tested here: it lives in a rules revision outside the
repository. The public machinery that evaluates a revision is tested in
test_review_rules.py over SYNTHETIC revisions."""

import ast
import asyncio
import hashlib
import inspect
import json
import os
import re
import sys
import textwrap
from datetime import datetime, timedelta, timezone

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import seat_evidence as se  # noqa: E402
import seat_evidence_fixtures as fx  # noqa: E402

API = os.path.normpath(os.path.join(HERE, "..", "api"))
BACKEND = os.path.normpath(os.path.join(HERE, ".."))
FIXTURE = os.path.join(HERE, "fixtures", "seat_evidence_budget.json")


def _read(*parts):
    with open(os.path.join(*parts), encoding="utf-8") as f:
        return f.read()


# -- the budgeter, worst case, and the shared fixture --------------------------

def test_worst_case_record_budgets_to_valid_json_within_the_limit():
    rec = fx.worst_case_record()
    text = se.budget_record(rec)
    assert len(text.encode("ascii")) <= se.RECORD_MAX_BYTES
    parsed = json.loads(text)
    se.check_record(parsed)
    for k in se.LIST_ORDER:
        assert len(parsed[k]) + parsed["omit"][k] == 400, k
        assert len(parsed[k]) <= se.LIST_CAP
    assert sum(parsed["omit"].values()) > 5 * (400 - se.LIST_CAP)
    assert se.budget_record(rec) == text          # deterministic


def test_the_server_refuses_one_byte_over_and_a_list_over_the_cap():
    rec = fx.base_record()
    body = fx.envelope(rec, text=" " * (se.RECORD_MAX_BYTES + 1))
    with pytest.raises(se.EvidenceRefused) as e:
        se.parse_envelope(body)
    assert e.value.status == 413
    rec = fx.base_record(blk_sent=[[1, 0, 0, 0]] * (se.LIST_CAP + 1))
    body = fx.envelope(rec, text=json.dumps(rec, separators=(",", ":")))
    env = se.parse_envelope(body)
    with pytest.raises(se.EvidenceRefused) as e:
        se.parse_record(env)
    assert (e.value.status, e.value.field) == (422, "blk_sent")


def test_the_rows_a_view_compares_are_of_one_attach_key():
    """With a match, those its room names. With none, the key both seats name, though another key's row is newer;
    without such a key, the one with the newest row."""
    def row(i, seat, room):
        return {"id": i, "seat_player_id": seat, "attach_key": room}
    first, second, other = row(1, "a", "k_r8"), row(2, "b", "k_r8"), row(3, "b", "k_r9")
    assert se.compared_rows([first, second, other], None) == [first, second]
    assert se.compared_rows([first, other], None) == [other]
    assert se.compared_rows([first], None) == [first]
    assert se.compared_rows([first, second, other], {"photon_room_id": "k_r9"}) == [other]
    assert se.compared_rows([first, second], {"photon_room_id": "k_r7"}) == []


@pytest.mark.parametrize("match", [None, {"photon_room_id": "k_r8"}], ids=["no-match", "match"])
def test_of_no_rows_a_view_compares_none(match):
    assert se.compared_rows([], match) == []


def test_the_attach_key_stays_within_64_bytes():
    rec = fx.base_record()
    body = fx.envelope(rec, stable="k" * 60, rounds=12)
    assert se.parse_envelope(body)["attach"].endswith("_r12")
    body["attach_key"] = "k" * 60 + "_r123"
    with pytest.raises(se.EvidenceRefused) as e:
        se.parse_envelope(body)
    assert e.value.field == "attach_key"


def test_the_shared_budget_fixture_pins_the_bytes_the_client_must_produce():
    with open(FIXTURE, encoding="utf-8") as f:
        fixture = json.load(f)
    text = se.budget_record(fixture["input"])
    assert len(text) <= se.RECORD_MAX_BYTES
    assert hashlib.sha256(text.encode("ascii")).hexdigest() == fixture["sha256"]
    assert len(text) == fixture["bytes"]
    # the fixture is contract-valid: every entry passes the cross-field
    # invariants, and the budgeted record passes the whole record check
    se.check_events(fixture["input"])
    se.check_record(json.loads(text))


# -- M-8: the enumerated and cross-field event invariants ------------------------

EVENT_CASES = [
    ("hit_recv", [1, 5, 7, 0, 5, 0, 1, -1], "hit_recv.path"),
    ("hit_recv", [0, 5, 7, 0, 5, 0, 1, -1], "hit_recv.pid"),
    ("hit_sent", [0, 5, 7, 0, -1, 0, 0, -1, 0, 0], "hit_sent.pid"),
    # pass 2b, the amended B7 (the old `hit_sent.last` and the two if-and-only-if
    # names are retired; test_seat_evidence_b7.py holds the whole state space)
    ("hit_sent", [0, 5, 0, 0, -1, 0, 3, -1, 0, 0], "hit_sent.reset_none_last"),
    ("hit_sent", [0, 5, 0, 0, -1, 0, 0, -1, 4, 0], "hit_sent.reset_none_last"),
    ("hit_sent", [0, 5, 0, 0, 10, 0, 0, -1, 0, 0], "hit_sent.reset_none_since"),
    ("hit_sent", [0, 5, 0, 0, -1, 0, 9, 2, 3, 1], "hit_sent.reset_keyed_since"),
    ("hit_sent", [0, 5, 0, 0, 10, 0, 9, -1, 3, 1], "hit_sent.reset_keyed_last"),
    ("hit_sent", [0, 5, 0, 0, -1, 0, 0, -1, 0, 2], "hit_sent.reset_unkeyed_since"),
    ("hit_sent", [0, 5, 0, 0, 10, 0, 9, 2, 3, 2], "hit_sent.reset_unkeyed_last"),
]
EVENT_CONTROLS = [
    ("blk_sent", [1, 0, 0, 0]), ("blk_sent", [1, 0, 0, -200]),
    # own_open is a raw signed ms difference (contract 2 as shipped): the two
    # values that once pinned a refusal are what an unmodified 1.41.0 client
    # writes (jitter on the own block, an echo step)
    ("blk_sent", [1, 0, 0, -1]), ("blk_sent", [1, 3, 0, 200]),
    ("hit_recv", [0, 5, 0, 0, 5, 0, 1, -1]),
    ("hit_sent", [1, 5, 7, 0, -1, 0, 0, -1, 0, 0]),
    # the three valid states: none (-1, [0,-1,0]), keyed (>= 0, a block), unkeyed (>= 0, [0,-1,0])
    ("hit_sent", [0, 5, 0, 0, -1, 0, 0, -1, 0, 0]),
    ("hit_sent", [0, 5, 0, 0, 10, 0, 9, 2, 3, 1]),
    ("hit_sent", [0, 5, 0, 0, 0, 0, 9, 2, 3, 1]),
    ("hit_sent", [0, 5, 0, 0, 10, 0, 0, -1, 0, 2]),
    ("hit_sent", [0, 5, 0, 0, 0, 0, 0, -1, 0, 2]),
]


@pytest.mark.parametrize("field,entry,name", EVENT_CASES)
def test_m8_an_event_breaking_an_invariant_is_refused_by_name(field, entry, name):
    rec = fx.base_record(**{field: [entry]})
    with pytest.raises(se.EvidenceRefused) as e:
        se.check_record(rec)
    assert (e.value.status, e.value.field) == (422, name)


@pytest.mark.parametrize("field,entry", EVENT_CONTROLS)
def test_m8_control_the_legal_forms_pass(field, entry):
    se.check_record(fx.base_record(**{field: [entry]}))


@pytest.mark.parametrize("own_open", [-600000, -201, -1, 1, 203, 600000])
def test_own_open_is_any_integer_inside_the_ms_bound(own_open):
    se.check_record(fx.base_record(blk_sent=[[1, 0, 0, own_open]]))
    # positive control on the same entry position: the check does run there
    # (the same record one step past the bound, on the same side, is refused)
    past = 600001 if own_open > 0 else -600001
    with pytest.raises(se.EvidenceRefused) as e:
        se.check_record(fx.base_record(blk_sent=[[1, 0, 0, past]]))
    assert (e.value.status, e.value.field) == (422, "blk_sent")


@pytest.mark.parametrize("own_open", [600001, -600001, 1.5, 200.0, "0", True, None])
def test_own_open_outside_the_ms_bound_is_refused_under_the_field_name(own_open):
    with pytest.raises(se.EvidenceRefused) as e:
        se.check_record(fx.base_record(blk_sent=[[1, 0, 0, own_open]]))
    assert (e.value.status, e.value.field) == (422, "blk_sent")


# -- round 2 new L: the optional `end` key (amendment A1) -------------------------

END_VALUES = ("left", "other_left", "lost", "closing")


def _with_end(value, after="rounds"):
    rec = fx.base_record()
    out = {}
    for k, v in rec.items():
        out[k] = v
        if k == after:
            out["end"] = value
    return out


@pytest.mark.parametrize("value", END_VALUES)
def test_end_each_closed_value_in_its_exact_place_is_accepted(value):
    rec = _with_end(value)
    assert list(rec).index("end") == list(rec).index("rounds") + 1
    se.check_record(rec)


def test_end_control_absent_is_accepted_and_byte_identical_to_v2():
    rec = fx.base_record()
    assert "end" not in rec
    se.check_record(rec)


@pytest.mark.parametrize("value", ["", "won", "LEFT", 1, None, ["left"]])
def test_end_a_value_outside_the_closed_set_is_refused_by_name(value):
    with pytest.raises(se.EvidenceRefused) as e:
        se.check_record(_with_end(value))
    assert (e.value.status, e.value.field) == (422, "end")


@pytest.mark.parametrize("after", ["schema", "build", "omit"])
def test_end_out_of_its_place_is_refused(after):
    with pytest.raises(se.EvidenceRefused) as e:
        se.check_record(_with_end("lost", after=after))
    assert (e.value.status, e.value.field) == (422, "key_order")


def test_end_survives_the_budgeter_and_the_envelope_parse_in_place():
    rec = _with_end("closing")
    body = fx.envelope(rec)
    text = body["record"]
    assert '"rounds":[5,3],"end":"closing","build"' in text           # the budgeter keeps it in place
    env = se.parse_envelope(body)
    parsed = se.parse_record(env)
    assert parsed["end"] == "closing" and list(parsed) == list(rec)
    assert env["record_text"] == text                                # stored bytes = sent bytes
    plain = fx.envelope(fx.base_record())["record"]
    assert '"end"' not in plain and plain == text.replace(',"end":"closing"', "")


# -- dll_id: the module id and the length of the file, OPTIONAL, after dll --------------------------------

MODULE_ID = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"                       # made up


def _with_id(value, after="dll"):
    out = {}
    for k, v in fx.base_record().items():
        out[k] = v
        if k == after:
            out["dll_id"] = value
    return out


@pytest.mark.parametrize("length", [1, 1234567, 2 ** 26])
def test_dll_id_in_its_exact_place_is_accepted_and_reads_back_clean(length):
    rec = _with_id([MODULE_ID, length])
    assert list(rec).index("dll_id") == list(rec).index("dll") + 1
    se.check_record(rec)
    assert se.record_fault(rec) is None
    assert "dll_id" not in fx.base_record()                       # control: absent, as every client sent it before
    se.check_record(fx.base_record())


@pytest.mark.parametrize("value", [
    None, "", MODULE_ID, [], [MODULE_ID], [MODULE_ID, 5, 5], [MODULE_ID, 0], [MODULE_ID, -1], [MODULE_ID, 2 ** 26 + 1],
    [MODULE_ID, True], [MODULE_ID, "5"], [MODULE_ID, None], ["", 5], [None, 5], [MODULE_ID.upper(), 5],
    [MODULE_ID.replace("-", ""), 5], ["{" + MODULE_ID + "}", 5], [MODULE_ID + "\n", 5], [MODULE_ID[:-1] + "g", 5]])
def test_dll_id_of_another_form_is_refused_by_name(value):
    with pytest.raises(se.EvidenceRefused) as e:
        se.check_record(_with_id(value))
    assert (e.value.status, e.value.field) == (422, "dll_id")


@pytest.mark.parametrize("after", ["schema", "build", "game_dll", "omit"])
def test_dll_id_out_of_its_place_is_refused(after):
    with pytest.raises(se.EvidenceRefused) as e:
        se.check_record(_with_id([MODULE_ID, 5], after=after))
    assert (e.value.status, e.value.field) == (422, "key_order")


def test_dll_id_survives_the_budgeter_and_the_envelope_parse_in_place():
    rec = _with_id([MODULE_ID, 5])
    body = fx.envelope(rec)
    assert '"ok"],"dll_id":["%s",5],"game_dll"' % MODULE_ID in body["record"]
    env = se.parse_envelope(body)
    parsed = se.parse_record(env)
    assert parsed["dll_id"] == [MODULE_ID, 5] and list(parsed) == list(rec)
    assert env["record_text"] == body["record"]


def test_no_measure_no_rule_and_no_lane_that_judges_reads_dll_id():
    """It is stored and said, and no rule reads it yet: a judging file that names it is another decision. The files of a
    rule set's closure, and the lanes that judge beside seat_evidence, which only takes and stores it."""
    import review_rules as rr
    for name in (*rr.CODE_REQUIRED, "card_evidence.py", "combat_evidence.py", "identity_clock_evidence.py", "mode_evidence.py",
                 "rule_pair.py", "team_pairs.py"):
        assert "dll_id" not in _read(API, name), name
    assert "dll_id" in _read(API, "seat_evidence.py")             # control: the same question of a file that names it


def test_what_the_accept_answer_names_is_optional():
    assert set(se.RECORD_TAKES) <= set(se.OPTIONAL_KEYS) <= set(se.RECORD_KEYS)


# -- obs: null when no view batch of the other player was read --------------------------------------------

@pytest.mark.parametrize("value", [None, [0] * 10, [3, 0, 0, 0, 0, 0, 0, 0, 0, 41], [se.BIG] * 10])
def test_obs_is_null_or_ten_numbers_and_reads_back_clean(value):
    """Null is `not observed`; ten zeros, which every released client sends for it, stay a record."""
    rec = fx.base_record(obs=value)
    body = fx.envelope(rec)
    env = se.parse_envelope(body)
    parsed = se.parse_record(env)
    assert parsed["obs"] == value and list(parsed) == list(rec) == list(fx.base_record())
    assert env["record_text"] == body["record"]
    assert se.record_fault(parsed) is None                                   # what every view asks of a stored record
    assert se.record_fault({k: v for k, v in parsed.items() if k not in se.LIST_ORDER}) is None      # its lists purged


@pytest.mark.parametrize("value", [
    [], [0] * 9, [0] * 11, [None] * 10, [0] * 9 + [None], [0] * 9 + [-1], [0] * 9 + [se.BIG + 1], [0] * 9 + [True],
    [0] * 9 + ["0"], [0] * 9 + [0.0], 0, False, "", {}])
def test_obs_of_another_form_is_refused_by_name(value):
    with pytest.raises(se.EvidenceRefused) as e:
        se.check_record(fx.base_record(obs=value))
    assert (e.value.status, e.value.field) == (422, "obs")
    assert se.record_fault(fx.base_record(obs=value)) == "obs"


def test_a_record_without_the_obs_key_is_still_refused():
    rec = fx.base_record()
    del rec["obs"]
    with pytest.raises(se.EvidenceRefused) as e:
        se.check_record(rec)
    assert (e.value.status, e.value.field) == (422, "obs")


def test_no_measure_and_no_reader_of_stored_records_reads_obs():
    """So none can fail on the null, nor take ten zeros for `no gaps`. A file that comes to name it has to say what
    null is to it. The `obs` of the card lane's files is another thing: the cards that a hand showed."""
    import review_rules as rr
    names = {*rr.CODE_REQUIRED, "combat_evidence.py", "flag_evidence.py", "flag_now.py", "identity_clock_evidence.py",
             "mode_evidence.py", "own_builds.py", "report_play.py", "rule_pair.py", "team_attach.py", "team_pairs.py",
             "admin_cheat_game.py", "admin_cheat_play.py", "admin_cheat_tab.py", "admin_cheat_team.py"} - {"card_measures.py"}
    for name in sorted(names):
        text = _read(API, name)
        assert '"obs"' not in text and "'obs'" not in text, name
    assert '"obs"' in _read(API, "seat_evidence.py")              # control: the same question of a file that names it


# -- the registration of a release's module id ------------------------------------------------------------

class _Answers:
    """A session that answers each statement with the next of `rows` and keeps what it was sent."""

    def __init__(self, *rows):
        self.rows, self.sent = list(rows), []

    async def execute(self, stmt, params=None):
        self.sent.append((" ".join(str(stmt).split()), params))
        return self

    def first(self):
        return self.rows.pop(0)

    async def commit(self):
        self.sent.append(("COMMIT", None))


def _register(db, *more):
    return asyncio.run(se.register_digest(db, "1.41.0", "standalone", "abc", "f" * 64, "release", *more))


def test_a_registration_without_a_module_id_names_no_new_column():
    for row, word in ((("1.41.0",), "registered"), (None, "already_registered")):
        db = _Answers(row)
        assert _register(db) == {"status": word}
        assert [s.split()[0] for s, _p in db.sent] == ["INSERT", "COMMIT"]
        assert "module_id" not in db.sent[0][0] and "file_length" not in db.sent[0][0]
        assert set(db.sent[0][1]) == {"v", "var", "c", "s", "src"}


@pytest.mark.parametrize("rows,word", [(((1,),), "registered"), ((None, (1,)), "completed"),
                                       ((None, None, (1,)), "already_registered"), ((None, None, None), "differs")])
def test_a_module_id_is_written_with_the_release_or_into_one_that_stands_without(rows, word):
    db = _Answers(*rows)
    assert _register(db, MODULE_ID, 5) == {"status": word}
    assert [s.split()[0] for s, _p in db.sent] == ["INSERT", *["UPDATE", "SELECT"][:len(rows) - 1], "COMMIT"]
    assert all((p["m"], p["l"]) == (MODULE_ID, 5) for _s, p in db.sent[:-1])
    if len(rows) > 1:
        assert db.sent[1][0].endswith("AND module_id IS NULL RETURNING version")        # one that has it keeps it
    if len(rows) > 2:
        assert db.sent[2][0].endswith("AND module_id = :m AND file_length = :l")


@pytest.mark.parametrize("module_id,length", [(MODULE_ID, None), (None, 5), (MODULE_ID.upper(), 5), ("", 5),
                                              (MODULE_ID, 0), (MODULE_ID, 2 ** 26 + 1), (MODULE_ID, True)])
def test_half_a_module_id_or_one_of_another_form_registers_nothing(module_id, length):
    db = _Answers()
    with pytest.raises(se.EvidenceRefused) as e:
        _register(db, module_id, length)
    assert (e.value.status, e.value.field) == (422, "release_module") and db.sent == []


def test_the_relayed_build_holds_the_complete_46_character_tuple():
    full = "9" * 16 + "|" + "V" * 16 + "|" + "c" * 12
    assert len(full) == 46
    se.check_record(fx.base_record(other_build=full))
    with pytest.raises(se.EvidenceRefused) as e:
        se.check_record(fx.base_record(other_build=full + "x"))
    assert e.value.field == "other_build"


def test_floats_key_order_and_unknown_keys_are_refused():
    env = se.parse_envelope(fx.envelope(fx.base_record(), text='{"schema": 2.0}'))
    with pytest.raises(se.EvidenceRefused) as e:
        se.parse_record(env)
    assert e.value.field == "record_number"
    rec = fx.base_record()
    with pytest.raises(se.EvidenceRefused):
        se.check_record(dict(reversed(list(rec.items()))))
    with pytest.raises(se.EvidenceRefused):
        se.check_record(dict(rec, extra=1))


def test_a_hash_state_other_than_ok_never_carries_a_digest():
    with pytest.raises(se.EvidenceRefused):
        se.check_record(fx.base_record(dll=["a" * 64, "read_failed"]))
    with pytest.raises(se.EvidenceRefused):
        se.check_record(fx.base_record(dll=["", "ok"]))
    se.check_record(fx.base_record(dll=["", "no_location"]))


def test_the_signing_canonical_is_new_and_separate_from_the_match_hmac():
    env = se.parse_envelope(fx.envelope(fx.base_record()))
    c = se.record_canonical(env)
    assert c.startswith("seat-evidence:v2:%s:%s:" % (fx.SEAT_A, fx.SEAT_B))
    assert len(c.split(":")) == 7 and all(len(p) == 64 for p in c.split(":")[4:])
    assert se.verify_sig(fx.KEY, env) and not se.verify_sig("other", env)
    assert not se.verify_sig("", env)


def test_the_compat_outcome_has_no_pass_and_a_thrown_check_is_not_run():
    ok = {"seat_steam_id": fx.SEAT_A, "outcome": "not_run", "plugins": [], "sig": "0" * 64}
    assert se.check_compat(ok)["outcome"] == "not_run"
    for bad, field in ((dict(ok, outcome="pass"), "outcome"),
                       (dict(ok, plugins=["a.b"] * 17), "plugins"),
                       (dict(ok, plugins=["has space"]), "plugins")):
        with pytest.raises(se.EvidenceRefused) as e:
            se.check_compat(bad)
        assert (e.value.status, e.value.field) == (422, field)
    c = se.check_compat(dict(ok, outcome="finding", plugins=["x.y", "z"]))
    assert se.compat_canonical(c["seat"], c["outcome"], c["plugins"]) == (
        "compat-outcome:v1:%s:finding:%s" % (fx.SEAT_A, hashlib.sha256(b"x.y,z").hexdigest()))


def test_details_are_bounded_and_say_so():
    big = {"items": [{"x": "y" * 100}] * 100}
    out = se.bounded_details(big)
    assert out["truncated"] is True and len(se._dumps(out)) <= se.DETAILS_MAX_BYTES
    small = {"items": [{"x": 1}]}
    assert se.bounded_details(small) is small
    assert se.bounded_details(dict(big, named_so_far=[True]))["named_so_far"] == [True]


def _day(*sides, **more):
    return dict({"items": [{"n": 1, "subject_is_lo": side} for side in sides]}, **more)


@pytest.mark.parametrize("stored,now,written,new", [
    (_day(True), _day(True), None, False),
    (_day(True), _day(True, False), None, True),
    (_day(True, False), _day(True), [False, True], False),
    (_day(True, named_so_far=[False, True]), _day(True), [False, True], False),
    (_day(True, named_so_far=[False, True]), _day(True, False), None, False),
    (_day(True), _day(False), [False, True], True),
    (_day(None), _day(True, False), None, False),
    (_day(None, named_so_far=[True]), _day(False), [False, True], False),
    (_day(True), _day(True, None), [True], False),
    (_day(True, truncated=True), _day(False), [False, True], False),
    (_day(True, truncated=True, named_so_far=[True]), _day(False), [False, True], True),
    (_day(True), _day(True, False, truncated=True), [False, True], True)],
    ids=["the-same", "one-more-and-no-list", "one-goes", "the-list-stays", "one-comes-back", "another-one",
         "stored-names-not-readable", "not-readable-beside-a-list", "new-names-not-readable",
         "stored-names-cut-and-no-list", "stored-names-cut-beside-a-list", "new-names-cut"])
def test_a_day_remembers_whom_its_rule_set_named(stored, now, written, new):
    """What the next finding of a day holds of the names before it: a list only where it is more than its own items
    say. New is who stands in neither; where the stored one does not say whom it named, nobody is."""
    out = se.with_named_so_far(json.dumps(stored), now)
    assert out == (now if written is None else dict(now, named_so_far=written))
    assert out is now or "named_so_far" not in now
    assert se._names_more(json.dumps(stored), now) is new


def test_a_name_that_the_cut_takes_off_a_day_is_not_new_again():
    """The round's example, with a line that has room for both players at nine games of the day and not at ten: both
    are posted at nine, the tenth game's finding is cut behind the first, then a run names that one alone and the
    next one both. The second player is not new to it. What is stored fits the limit each time."""
    room = se.DETAILS_MAX_BYTES - len(se._dumps({"items": [{"v": "", "subject_is_lo": s} for s in (True, False)]}))

    def run(stored, extra, *sides):
        """One run's finding as sitting_pass stores it, and whether it names somebody new."""
        det = {"items": [{"v": "x" * (room // 2 + extra), "subject_is_lo": s} for s in sides]}
        new = stored is not None and se._names_more(stored, det)
        det = se.bounded_details(se.with_named_so_far(stored, det) if stored is not None else det)
        assert len(se._dumps(det)) <= se.DETAILS_MAX_BYTES
        return json.dumps(det), new, det.get("truncated", False), len(det["items"]), det.get("named_so_far")
    first = run(None, 0, True)
    nine = run(first[0], 0, True, False)
    ten = run(nine[0], 5, True, False)
    alone = run(ten[0], 5, True)
    both = run(alone[0], 0, True, False)
    assert nine[1:] == (True, False, 2, None)                       # control: new, and whole
    assert ten[1:] == (False, True, 1, [False, True])
    assert alone[1:] == (False, False, 1, [False, True])
    assert both[1:] == (False, False, 2, None)
    # a game's finding, whose items do not say whose games were counted, holds no such list
    assert "named_so_far" not in se.bounded_details({"items": [{"v": "x" * room}] * 2, "subject_is_lo": [True, False]})


def test_a_day_cut_over_a_kept_item_says_whom_it_names():
    """The first player's posted item is kept, for their games could not be judged, beside the second's, who is new:
    together they do not fit. The second one is new all the same, and both are remembered."""
    size = se.DETAILS_MAX_BYTES * 3 // 5
    was, now = ({"items": [{"v": "x" * size, "subject_is_lo": s}]} for s in (True, False))
    det = se.with_unanswered(json.dumps(was), now, lambda side: False, True)
    assert det["truncated"] is True and [it["subject_is_lo"] for it in det["items"]] == [False]     # control: cut
    assert se._names_more(json.dumps(was), det) is True
    out = se.bounded_details(se.with_named_so_far(json.dumps(was), det))
    assert out["named_so_far"] == [False, True] and len(se._dumps(out)) <= se.DETAILS_MAX_BYTES


# -- A9: every statement of the lane and of the review modules ------------------

PROTECTED = ("matches", "ranked_series", "players", "rating_history", "glicko_ratings",
             "glicko_ratings_2v2", "player_gold", "gold_ledger", "player_items",
             "player_achievements", "team_series", "ffa_lobbies", "ffa_matches")
LANE_WRITES = {"seat_evidence", "seat_evidence_games", "seat_evidence_findings",
               "client_compat_events", "mod_release_digests", "flagged_matches"}
_WRITE = re.compile(r"\b(?:INSERT\s+INTO|(?<!DO\s)(?<!FOR\s)UPDATE|DELETE\s+FROM"
                    r"|TRUNCATE(?:\s+TABLE)?|ALTER\s+TABLE)"
                    r"\s+(?:ONLY\s+)?([A-Za-z_][A-Za-z0-9_]*)")
REVIEW_MODULES = ("seat_evidence.py", "review_measures.py", "review_rules.py")


def written_tables(source: str) -> set:
    tree = ast.parse(source)
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            for m in _WRITE.finditer(node.value):
                out.add(m.group(1).lower())
        if isinstance(node, ast.JoinedStr):
            lit = "".join(v.value for v in node.values
                          if isinstance(v, ast.Constant) and isinstance(v.value, str))
            for m in _WRITE.finditer(lit):
                out.add(m.group(1).lower())
    return out


def _main():
    import main
    return main


def _lane_sources():
    main = _main()
    mods = "\n\n".join(_read(API, m) for m in REVIEW_MODULES)
    routes = "\n\n".join(textwrap.dedent(inspect.getsource(fn)) for fn in (
        main.submit_seat_evidence, main.submit_compat_outcome, main.admin_seat_evidence,
        main.admin_register_release_digest, main.review_worker_loop, main.review_worker_pass,
        main.review_rules_refresh_loop, main._sev_claimed_seat, main._sev_refusal,
        main._sev_header_version))
    return mods, routes


def test_a9_no_statement_of_the_lane_or_the_review_modules_writes_a_match_rating_or_gold_table():
    mods, routes = _lane_sources()
    written = written_tables(mods) | written_tables(routes)
    assert written <= LANE_WRITES, sorted(written - LANE_WRITES)
    assert not (written & set(PROTECTED)), sorted(written & set(PROTECTED))
    reads = " ".join(n.value for n in ast.walk(ast.parse(mods))
                     if isinstance(n, ast.Constant) and isinstance(n.value, str))
    assert "FROM matches" in reads and "JOIN ranked_series" in reads and "JOIN players" in reads


def test_a9_the_statement_scan_sees_a_write_when_there_is_one():
    src = ('x = "UPDATE players SET gold = gold + 1"\n'
           'y = f"INSERT INTO gold_ledger (a) VALUES ({1})"\n')
    assert written_tables(src) == {"players", "gold_ledger"}


_INSERT_COLS = re.compile(r"INSERT\s+INTO\s+([a-z_]+)\s*\(([^)]*)\)")
_SET_COLS = re.compile(r"(?:\bSET|,)\s*([a-z_]+)\s*=(?!=)")
_UPDATE = re.compile(r"(?:^|[^O]\s)UPDATE\s+([a-z_]+)\s+SET\s+(.*?)(?:\bWHERE\b|$)", re.S)
_UPSERT = re.compile(r"INSERT\s+INTO\s+([a-z_]+)(?:(?!INSERT\s|DO\s+NOTHING).)*?DO\s+UPDATE\s+SET\s+"
                     r"(.*?)(?:\bRETURNING\b|(?=\bINSERT\s|(?<!DO\s)\bUPDATE\s+[a-z_]+\s+SET\b)|$)", re.S)


def assigned_columns(source: str) -> dict:
    lits = [n.value for n in ast.walk(ast.parse(source))
            if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    out = {}
    for sql in (" ".join(lits[i:i + 12]) for i in range(len(lits))):
        for t, cols in _INSERT_COLS.findall(sql):
            out.setdefault(t, set()).update(c.strip() for c in cols.split(",") if c.strip())
        for pat in (_UPDATE, _UPSERT):
            for t, body in pat.findall(sql):
                out.setdefault(t, set()).update(_SET_COLS.findall(" SET " + body))
    return out


def test_the_models_declare_every_column_the_lane_assigns():
    import models
    got = assigned_columns(_read(API, "seat_evidence.py"))
    assert set(got) == LANE_WRITES, sorted(got)
    for table, cols in got.items():
        declared = set(models.Base.metadata.tables[table].columns.keys())
        assert cols <= declared, (table, sorted(cols - declared))
    assert {"rule_id", "rules_rev"} <= got["seat_evidence_findings"]
    assert "evaluated_rev" in got["seat_evidence_games"]


def test_no_statement_of_the_api_assigns_the_first_found_time():
    """first_found_at is written by the column's default alone: every api file
    that writes the findings table assigns other columns of it, never this one."""
    writers = {}
    for name in sorted(os.listdir(API)):
        src = _read(API, name) if name.endswith(".py") else ""
        cols = assigned_columns(src).get("seat_evidence_findings") if "seat_evidence_findings" in src else None
        if cols:
            writers[name] = cols
    # an account's deletion cuts what a finding says of that account and judges nothing: the time it was last found
    # and the time its retention runs from stay as they were
    assert writers.pop("evidence_forget.py", None) == {"details"}, writers
    assert set(writers) == {"seat_evidence.py", "card_evidence.py", "combat_evidence.py", "mode_evidence.py",
                            "team_attach.py"}, sorted(writers)
    assert not [n for n, cols in writers.items() if "first_found_at" in cols], writers
    assert all({"computed_at", "changed_at"} <= cols for cols in writers.values()), writers
    # control: the reading sees the column where a statement assigns it
    bent = _read(API, "seat_evidence.py").replace('"  computed_at = now() "', '"  computed_at = now(), first_found_at = now() "')
    assert "first_found_at" in assigned_columns(bent)["seat_evidence_findings"]


def test_the_column_check_sees_an_undeclared_column():
    got = assigned_columns('q = "UPDATE seat_evidence SET reviewed_by = 1 WHERE id = 2"\n')
    assert got == {"seat_evidence": {"reviewed_by"}}


# -- the match path and the worker's role -------------------------------------

def test_the_match_report_path_names_nothing_of_the_lane():
    main = _main()
    for fn in (main.submit_match, main.submit_macro_evidence):
        src = inspect.getsource(fn)
        for word in ("_sev", "seat_evidence", "_review_rules", "review_"):
            assert word not in src, (fn.__name__, word)


def _lifespan_branches(source):
    tree = ast.parse(textwrap.dedent(source))
    for node in ast.walk(tree):
        if (isinstance(node, ast.If) and isinstance(node.test, ast.Name)
                and node.test.id == "IS_REPLICA"):
            return (" ".join(ast.unparse(n) for n in node.body),
                    " ".join(ast.unparse(n) for n in node.orelse))
    raise AssertionError("lifespan has no IS_REPLICA branch")


def test_the_worker_starts_on_the_primary_branch_only_and_the_standby_says_so():
    main = _main()
    replica, primary = _lifespan_branches(inspect.getsource(main.lifespan))
    assert "review_worker_loop" in primary and "review_worker_loop" not in replica
    assert "[REVIEW] worker=standby-disabled" in replica
    assert "[REVIEW] worker=primary" in primary
    assert "[REVIEW] worker=standby-disabled" not in primary


def test_a_pass_whose_purge_failed_is_followed_by_one_that_purges_again(monkeypatch):
    """The purges run about every 20 hours. One that failed is asked for again by the next pass, not a day later."""
    main, asked = _main(), []
    monkeypatch.setitem(se._PURGES, "failed", False)

    class Ended(BaseException):
        pass

    async def one_pass(_sessions, purge):
        asked.append(purge)
        if len(asked) < 3:                                    # the first two passes' purges fail
            async with se.purge_errors({}):
                raise RuntimeError("made up")

    async def no_sleep(_seconds):
        if len(asked) == 5:
            raise Ended
    monkeypatch.setattr(main, "review_worker_pass", one_pass)
    monkeypatch.setattr(main.asyncio, "sleep", no_sleep)
    with pytest.raises(Ended):
        asyncio.run(main.review_worker_loop())
    assert asked == [True, True, True, False, False]


@pytest.mark.parametrize("broken", ("seat", "sittings", "identity", "card", "combat"))
def test_an_error_of_one_lanes_pass_does_not_end_the_round(broken, monkeypatch, capsys):
    """Its line names the error, and every later lane has its turn."""
    import types
    main, ran = _main(), []
    steps = {"seat": (main._sev, "games_pass"), "sittings": (main._sev, "sitting_pass"),
             "identity": (main._ice, "ice_games_pass"), "card": (main._cev, "games_pass"),
             "combat": (main._cbev, "games_pass"), "movement": (main._mev, "mve_retention_pass"),
             "modes": (main._mode, "worker_step"), "pairs": (main._tatt, "worker_step")}

    def step(name):
        async def run(*_args):
            ran.append(name)
            if name == broken:
                raise RuntimeError("made up")
            return {}
        return run
    for name, (mod, attr) in steps.items():
        monkeypatch.setattr(mod, attr, step(name))
    monkeypatch.setattr(main._review_rules, "refresh_rules",
                        lambda: types.SimpleNamespace(word="absent", reason=None))
    asyncio.run(main.review_worker_pass(None, False))
    assert ran == list(steps)
    lines = capsys.readouterr().out.splitlines()
    named = [ln.split("]")[0] for ln in lines if "'error:RuntimeError': 1" in ln]
    assert named == [{"seat": "[SEAT-EVIDENCE", "sittings": "[SEAT-EVIDENCE", "identity": "[IDENTITY-CLOCK",
                      "card": "[CARD-EVIDENCE", "combat": "[COMBAT"}[broken]], lines
    counted = int(broken in ("seat", "sittings"))                # the pass line counts its own two
    assert "[REVIEW] pass rev=absent evaluated=0 fired=0 errors=%d" % counted in lines, lines


def test_the_branch_check_sees_a_worker_on_the_replica():
    src = ("async def f():\n    if IS_REPLICA:\n        go(review_worker_loop)\n"
           "    else:\n        go(review_worker_loop)\n")
    replica, _primary = _lifespan_branches(src)
    assert "review_worker_loop" in replica


def test_the_rules_loader_runs_on_both_roles():
    main = _main()
    src = textwrap.dedent(inspect.getsource(main.lifespan))
    replica, primary = _lifespan_branches(src)
    assert "review_rules_refresh_loop" in src
    assert "review_rules_refresh_loop" not in replica and "review_rules_refresh_loop" not in primary


def test_the_pass_line_names_the_revision_and_counts():
    main = _main()
    assert main._review_pass_line("absent", {"off": 1}, {"evaluated": 0, "fired": 0}) == \
        "[REVIEW] pass rev=absent evaluated=0 fired=0 errors=0"
    line = main._review_pass_line("0123456789ab", {"evaluated": 4, "fired": 2, "rule_errors": 1,
                                                   "error:ValueError": 1},
                                  {"evaluated": 3, "fired": 1, "rule_errors": 0})
    assert line == "[REVIEW] pass rev=0123456789ab evaluated=7 fired=3 errors=2"


@pytest.mark.parametrize("module,run,visit,switch", [
    ("seat_evidence", "games_pass", "evaluate_one", "setting"),
    ("combat_evidence", "games_pass", "evaluate_game", "setting"),
    ("identity_clock_evidence", "ice_games_pass", "ice_evaluate_one", "ice_setting"),
    ("card_evidence", "games_pass", "evaluate_card_game", "setting")])
def test_a_pass_counts_each_judged_game_once(module, run, visit, switch, monkeypatch):
    """Three games: judged and final, judged and not final yet, and waiting for
    its match. The pass and the visits are the module's; no database."""
    import importlib
    mod = importlib.import_module(module)
    answers = iter([("final", 1, 0, True), ("evaluated", 2, 1, True), ("waiting", 0, 0, False)])

    class Answer:
        def all(self):
            return [("key%d" % i, "lo", "hi", None) for i in range(3)]

        def one(self):                                        # the card pass's parked games
            return (0, 0)

        def scalars(self):                                    # nobody's account is deleted (gone_ids)
            return type("Nobody", (), {"all": staticmethod(list)})

    class Db:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_exc):
            return False

        async def execute(self, *_a):
            return Answer()

        async def commit(self):
            pass

    async def on(_db, _key):
        return "1"

    async def answer(*_a):
        return next(answers)

    async def nothing(_db):
        return {}
    monkeypatch.setattr(mod, switch, on)
    monkeypatch.setattr(mod, visit, answer)
    for name in ("_registry", "ice_registries"):
        if hasattr(mod, name):
            monkeypatch.setattr(mod, name, nothing)
    if hasattr(mod, "_PARKED"):
        monkeypatch.setattr(mod, "_PARKED", dict(mod._PARKED))
    stats = asyncio.run(getattr(mod, run)(Db, None))
    assert {k: stats[k] for k in ("final", "evaluated", "waiting", "fired", "rule_errors")} == {
        "final": 1, "evaluated": 2, "waiting": 1, "fired": 3, "rule_errors": 1}, stats


# -- the health words -----------------------------------------------------------

def test_the_seat_evidence_word_is_derived_from_the_routing_table(monkeypatch):
    main = _main()
    assert main._seat_evidence_health_word() == 1
    kept = [r for r in main.app.router.routes
            if getattr(r, "endpoint", None) is not main.submit_seat_evidence]
    monkeypatch.setattr(main.app.router, "routes", kept)
    assert main._seat_evidence_health_word() == 0


def test_the_health_words_are_declared_required():
    import schemas
    fields = schemas.HealthResponse.model_fields
    assert fields["seat_evidence"].annotation is int and fields["seat_evidence"].is_required()
    for k in ("review_eval", "review_rules"):
        assert fields[k].annotation is str and fields[k].is_required(), k


def test_both_health_arms_carry_the_review_words():
    main = _main()
    src = inspect.getsource(main.health_check)
    for k in ("seat_evidence=", "review_eval=", "review_rules="):
        assert src.count(k) == 2, k


# -- the migration and the bot -----------------------------------------------------

def test_the_migration_seeds_only_the_operational_switches():
    sql = _read(BACKEND, "sql", "368_seat_evidence.sql")
    seeded = re.findall(r"\('([a-z_]+)',\s*'[01]'\)", sql)
    assert sorted(seeded) == sorted(se.SWITCHES)
    assert "BEGIN;" in sql and "COMMIT;" in sql
    for word in ("rule_id", "rules_rev", "evaluated_rev", "review_sitting_dirty", "review_cursor",
                 "review_seen", "seat_evidence_seeded_keys"):
        assert word in sql, word
    assert not re.search(r"\bkind\s+VARCHAR", sql)
    assert "position_at" not in sql and "position_id" not in sql
    # the seeds are recorded as this file's own, in the same statement
    assert re.search(r"WITH seeded AS \(\s*INSERT INTO runtime_settings.*?RETURNING key\s*\)\s*"
                     r"INSERT INTO seat_evidence_seeded_keys", sql, re.S)


def test_the_rollback_states_its_assumption_and_deletes_only_seeded_keys():
    sql = _read(BACKEND, "sql", "rollback_368_seat_evidence.sql")
    head = sql.split("BEGIN;")[0]
    assert "ASSUMPTION" in head and "seat_evidence_seeded_keys" in head
    body = sql.split("BEGIN;")[1]
    deletes = re.findall(r"DELETE FROM runtime_settings.*?;", body, re.S)
    assert len(deletes) == 1 and "USING seat_evidence_seeded_keys" in deletes[0]
    assert "DROP TABLE IF EXISTS seat_evidence_seeded_keys" in body
    assert body.index("DELETE FROM runtime_settings") < body.index("DROP TABLE IF EXISTS seat_evidence_seeded_keys")


def test_l7_the_compat_route_checks_the_switch_right_after_the_session():
    """Static order inside the route: session, then the switch, then any
    validation, signature work or storage."""
    main = _main()
    src = textwrap.dedent(inspect.getsource(main.submit_compat_outcome))
    i_session = src.index("_strict_steam_session_ok")
    i_switch = src.index('"seat_evidence_accept"')
    assert i_session < i_switch
    for later in ("check_compat", "verify_compat_sig", "store_compat", "select(Player.id)"):
        assert i_switch < src.index(later), later
    assert '"seat_evidence_off"' in src


def test_the_bot_prints_the_rendered_line_and_adds_no_wording():
    src = _read(BACKEND, "discord_bot.py")
    tree = ast.parse(src)
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_review_flag_line")
    ns = {"json": json}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), "bot", "exec"), ns)
    line = ns["_review_flag_line"]
    assert line({"line": "synthetic 7 of 9", "items": []}) == "synthetic 7 of 9"
    assert line(json.dumps({"line": "x 1"})) == "x 1"
    assert line({"items": [{"a": 1}]}) == "review: no line"
    assert line("not json") == "review: no line"
    assert '"review"' in src and "_review_flag_line(f.get(\"flag_details\"))" in src


# -- M6 (fix pass 3): a retained sitting identity is its complete triple ----------

def _m6_entries():
    return [("a|b|2026-10-01", "anchor-1", {"items": [{"subject_is_lo": True, "n": 3}]}),
            ("a|c|2026-10-01", "anchor-2", {"items": [{"subject_is_lo": False, "n": 5}]})]


def _m6_render(items):
    return "sitting %d" % items[0]["n"]


def test_m6_retained_triple_unchanged_is_clean():
    base = fx.retained_triples(_m6_entries(), _m6_render)
    assert base["a|b|2026-10-01"] == ("anchor-1", {"items": [{"subject_is_lo": True, "n": 3}]}, "sitting 3")
    assert fx.retained_moved(base, fx.retained_triples(_m6_entries(), _m6_render)) == []


@pytest.mark.parametrize("part", ["anchor", "details", "line"])
def test_m6_each_part_of_a_retained_triple_moving_alone_is_caught(part):
    base = fx.retained_triples(_m6_entries(), _m6_render)
    entries, render = _m6_entries(), _m6_render
    if part == "anchor":
        entries[1] = (entries[1][0], "anchor-9", entries[1][2])
    elif part == "details":
        entries[1] = (entries[1][0], entries[1][1], {"items": [{"subject_is_lo": False, "n": 6}]})
        render = (lambda it: "sitting 5" if it[0]["n"] == 6 else _m6_render(it))   # same line
    else:
        render = (lambda it: _m6_render(it) + (" " if it[0]["n"] == 5 else ""))
    mut = fx.retained_triples(entries, render)
    assert fx.retained_moved(base, mut) == [("a|c|2026-10-01", [part])]


def test_m6_identities_gained_or_lost_are_not_retained_moves():
    base = fx.retained_triples(_m6_entries(), _m6_render)
    mut = fx.retained_triples(_m6_entries()[:1], _m6_render)
    assert fx.retained_moved(base, mut) == []


def test_m6_an_identity_twice_in_one_result_is_refused():
    with pytest.raises(AssertionError):
        fx.retained_triples(_m6_entries() + _m6_entries()[:1], _m6_render)


# -- the attribute names the connection census freezes are read as they were judged ------------------------

# The census freezes a row `str NAME` as the literal alone (ro_census.py, the kind `alias`), not the getattr around
# it. Two bounds hold the three reads for the rows of CHEAT_TAB_FROZEN over this module, whatever form an edit has:
# the function that holds them is frozen whole (JUDGED_FN), and each name is counted in the module's text
# (JUDGED_COUNTS). JUDGED_READS and the walk below are the readable record of what was judged.
JUDGED_READS = {"__closure__": None, "__code__": None, "__qualname__": ""}
# sha256 of ast.unparse (the form the census freezes) of stored_spec_ok without its docstring
JUDGED_FN = "9567a2e282193d10e15ff6405b6103e83a2a210330799254374d02e6e426baf1"
# how often each name stands in the text of seat_evidence.py, comments included: once, its read in stored_spec_ok
JUDGED_COUNTS = {"__closure__": 1, "__code__": 1, "__qualname__": 1}


def _fn_digest(fn):
    body = fn.body[1:] if ast.get_docstring(fn) is not None else fn.body
    whole = ast.FunctionDef(**dict({f: getattr(fn, f, None) for f in fn._fields}, body=body))
    return hashlib.sha256(ast.unparse(ast.fix_missing_locations(whole)).encode("utf-8")).hexdigest()


def _alias_read_faults(source, rows):
    """What differs from the judged reads, [] when nothing does. `rows` is the frozen rows of seat_evidence.py.
    First the two bounds: stored_spec_ok is the function that was judged, and each name stands in the module's text
    as often as it did. Then the record of the judgement: each `str NAME` row is known here, and its name is read
    inside stored_spec_ok as getattr(check, NAME, the judged constant), the code object for co_freevars alone, with
    an empty tuple for none."""
    tree = ast.parse(source)
    parent = {c: n for n in ast.walk(tree) for c in ast.iter_child_nodes(n)}
    out, names = [], [f[1] for f in rows if f[0] == "alias"]
    fns = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "stored_spec_ok"]
    if len(fns) != 1:
        return ["stored_spec_ok is defined %d times" % len(fns)]
    fn = fns[0]
    if _fn_digest(fn) != JUDGED_FN:
        out.append("stored_spec_ok is not the function that was judged: judge its three attribute reads again, then "
                   "freeze the new digest %s" % _fn_digest(fn))
    out += ["%s stands %d times in the module's text, not %d: judge every one, then freeze the new count"
            % (n, source.count(n), want) for n, want in sorted(JUDGED_COUNTS.items()) if source.count(n) != want]
    bound = [n for n in ast.walk(fn) if (isinstance(n, ast.arg) and n.arg == "check")
             or (isinstance(n, ast.Name) and n.id == "check" and not isinstance(n.ctx, ast.Load))]
    if bound != [fn.args.args[0]]:
        out.append("check is not the parameter alone")
    for row in names:
        name = row[len("str "):]
        if not row.startswith("str ") or name not in JUDGED_READS:
            out.append("no judgement for the row %r" % row)
            continue
        reads = [n for n in ast.walk(tree) if (isinstance(n, ast.Constant) and n.value == name)
                 or (isinstance(n, ast.Attribute) and n.attr == name)]
        if len(reads) != 1 or not isinstance(reads[0], ast.Constant):
            out.append("%s is read %d times" % (name, len(reads)))
            continue
        call, up = parent[reads[0]], reads[0]
        while up is not None and up is not fn:
            up = parent.get(up)
        default = JUDGED_READS[name]
        if not (up is fn and isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
                and call.func.id == "getattr" and not call.keywords and len(call.args) == 3
                and call.args[1] is reads[0]
                and isinstance(call.args[0], ast.Name) and call.args[0].id == "check"
                and isinstance(call.args[2], ast.Constant) and call.args[2].value == default
                and type(call.args[2].value) is type(default)):
            out.append("%s is not read as judged: %s" % (name, ast.unparse(call)))
        elif name == "__code__" and ast.unparse(parent[call]) != "getattr(%s, 'co_freevars', ())" % ast.unparse(call):
            out.append("the code object is read for something else: %s" % ast.unparse(parent[call]))
    return out


def _frozen_rows():
    import ro_census_frozen
    return ro_census_frozen.CHEAT_TAB_FROZEN["api/seat_evidence.py#complete"]


def test_the_frozen_attribute_names_are_read_as_they_were_judged():
    rows = _frozen_rows()
    assert sorted(f[1] for f in rows if f[0] == "alias") == sorted("str " + n for n in JUDGED_READS)
    assert set(JUDGED_COUNTS) == set(JUDGED_READS)
    assert _alias_read_faults(_read(API, "seat_evidence.py"), rows) == []


CODE_READ, CLOSURE_READ = 'getattr(check, "__code__", None)', 'getattr(check, "__closure__", None)'
QUAL_READ = 'getattr(check, "__qualname__", "")'
FN_FAULT = "stored_spec_ok is not the function that was judged"


def _in_place(src, fragment):
    """`fragment` as `src` spells it, in double or in single quotes: exactly one of the two stands, once."""
    forms = [fragment, fragment.replace('"', "'")]
    assert sorted(src.count(f) for f in forms) == [0, 1], fragment
    return next(f for f in forms if f in src)


def _quoted(src, mark):
    """`src` with its three reads and co_freevars spelled in the quotes `mark`."""
    for read in (CODE_READ, CLOSURE_READ, QUAL_READ, '"co_freevars"'):
        src = src.replace(_in_place(src, read), read.replace('"', mark))
    return src


def _with_line(src, line, before=None):
    """`src` with `line` put before the one line that holds `before`, in its indent; with none, at module level
    right after stored_spec_ok."""
    lines = src.split("\n")
    if before is None:
        fn = next(n for n in ast.parse(src).body if getattr(n, "name", "") == "stored_spec_ok")
        at, indent = fn.end_lineno, ""
    else:
        (at,) = [i for i, text in enumerate(lines) if before in text]
        indent = lines[at][:len(lines[at]) - len(lines[at].lstrip())]
    return "\n".join(lines[:at] + [indent + line] + lines[at:])


@pytest.mark.parametrize("old, new, says", [
    # a default that is no constant is evaluated whether or not the attribute is there
    (CODE_READ, 'getattr(check, "__code__", asyncio.get_running_loop().get_debug())', "__code__ is not read"),
    (CLOSURE_READ, 'getattr(check, "__closure__", os.environ)', "__closure__ is not read"),
    (QUAL_READ, 'getattr(check, "__qualname__", os.getcwd())', "__qualname__ is not read"),
    (QUAL_READ, 'getattr(check, "__qualname__", None)', "__qualname__ is not read"),
    (CODE_READ, 'getattr(v, "__code__", None)', "__code__ is not read"),
    (CODE_READ, 'getattr(check, "__code__")', "__code__ is not read"),
    (CODE_READ, "check.__code__", "__code__ is read 1 times"),
    ('"co_freevars"', '"co_consts"', "the code object is read for something else"),
    (QUAL_READ, 'getattr(check, "__qualname__", getattr(check, "__closure__", ""))', "__closure__ is read 2 times"),
    ("    kind = " + QUAL_READ, "    check = v\n    kind = " + QUAL_READ, "check is not the parameter alone"),
], ids=["code-default", "closure-default", "qualname-default", "other-constant", "other-object", "no-default",
        "attribute", "other-part", "second-read", "rebound"])
def test_an_edit_of_a_judged_read_is_seen(old, new, says):
    for mark in ('"', "'"):                 # whichever quotes the module spells its reads in
        src = _quoted(_read(API, "seat_evidence.py"), mark)
        got = _alias_read_faults(src.replace(_in_place(src, old), new), _frozen_rows())
        assert got[0].startswith(FN_FAULT) and any(g.startswith(says) for g in got), (mark, got)


CODE_TWICE = "__code__ stands 2 times in the module's text, not 1"
ALIAS_IMPORT = "from sys import dont_write_bytecode as check"
FORMAT_READ = "display = '{0.__code__.co_name}'.format(check)"


@pytest.mark.parametrize("line, before, want", [
    (ALIAS_IMPORT, "__closure__", [FN_FAULT]),
    (FORMAT_READ, "__closure__", [FN_FAULT, CODE_TWICE]),
    (FORMAT_READ, None, [CODE_TWICE]),
    ("# a check's __code__", None, [CODE_TWICE]),
    ("_unused = 1", "__closure__", [FN_FAULT]),
], ids=["import-alias", "format-inside", "format-at-module-level", "comment", "added-line"])
def test_an_added_line_that_no_listed_form_covers_is_seen(line, before, want):
    """The bounds alone see these: the walk over the judged forms finds nothing in any of them."""
    got = _alias_read_faults(_with_line(_read(API, "seat_evidence.py"), line, before), _frozen_rows())
    assert len(got) == len(want) and all(g.startswith(w) for g, w in zip(got, want)), got


@pytest.mark.parametrize("seen, size, said", [
    ((None, None), 2, True), ((None, None), 3, False), ((None, "visited"), 2, False), (("visited", None), 2, False),
    ((), 2, False)], ids=["filled-by-new", "room-left", "one-visited", "one-visited-first", "nothing-waits"])
def test_a_pass_filled_by_new_games_alone_is_said_once(capsys, seen, size, said):
    se.say_new_alone("made up", [("k", "lo", "hi", "rx", at) for at in seen], size)
    assert capsys.readouterr().out == (
        "[REVIEW-QUEUE] made up: this pass is filled by 2 new games alone, none visited before has a turn\n"
        if said else "")


@pytest.mark.parametrize("cands, size, left", [
    ([("x", 0), ("y", 2)], 2, ["b"]),               # the queue is past the time of a, and a did not wait in it
    ([("x", 0), ("y", 1)], 2, ["a", "b"]),          # it is at that time: another game of the same time may follow
    ([("a", 1), ("y", 2)], 2, ["a", "b"]),          # a waits and has its turn
    ([("x", None), ("y", 2)], 2, ["b"]),
    ([("x", None), ("y", None)], 2, ["a", "b"]),    # filled by new games: nobody was passed over
    ([("b", 3)], 2, ["b"]),                         # room left: every game that waits is here
    ([], 2, [])], ids=["passed", "same-time", "in-the-pass", "one-new", "all-new", "room-left", "nothing-waits"])
def test_a_failed_visit_is_forgotten_when_its_game_waits_no_more(monkeypatch, cands, size, left):
    """Two failed games, a at one o'clock and b at three; the times of a pass's candidates beside them."""
    def at(hour):
        return None if hour is None else datetime(2026, 1, 5, hour, tzinfo=timezone.utc)
    monkeypatch.setattr(se, "_FAILED_GAMES", {"made up": {"a|lo|hi": at(1), "b|lo|hi": at(3)},
                                              "another": {"a|lo|hi": at(1)}})
    se.say_new_alone("made up", [(k, "lo", "hi", "rx", at(hour)) for k, hour in cands], size)
    assert se.failed_games("made up")["fk"] == [k + "|lo|hi" for k in left]
    assert se.failed_games("another")["fk"] == ["a|lo|hi"]          # another lane's queue says nothing of it


def test_the_quotes_of_a_judged_read_are_no_edit():
    src = _read(API, "seat_evidence.py")
    single, double = _quoted(src, "'"), _quoted(src, '"')
    assert single != double and "getattr(check, '__code__', None)" in single
    for text in (single, double):
        assert _alias_read_faults(text, _frozen_rows()) == []
    # nor is a line added elsewhere in the module that spells none of the three names
    assert _alias_read_faults(_with_line(src, "_unused = 1"), _frozen_rows()) == []


def test_a_frozen_name_with_no_judgement_is_refused():
    rows = list(_frozen_rows()) + [("alias", "str __globals__")]
    assert _alias_read_faults(_read(API, "seat_evidence.py"), rows) == ["no judgement for the row 'str __globals__'"]


@pytest.mark.parametrize("was_rev,was,now,want", [
    (None, None, "m|7:0:1", False),                             # judged for the first time
    (None, "m|7:0", "m|7:0", False),                            # seen without a rule set, not judged
    ("r-old", "m|7:0:1", "m|7:0:1", True),
    ("r-old", "m|7:0:1", "m|7:0:1,8:0:1", False),               # a record came
    ("r-old", "m|7:0:1,8:0:1", "m|7:1:1,8:0:1", True),          # a conflict mark is no new record
    ("r-old", "m|7:0:1|4,5|2", "m|7:0:1|4,5,6|3", True),        # nor is another lane's, or a later game of the process
    ("r-old", "m|off|7:0:1|aa", "m|off|7:0:1|bb", True),        # nor a registered census
    ("r-old", "m|off|7:0:1|aa", "m|off|7:0:1,8:0:1|aa", False),
    ("r-old", "m|17:0:1", "m|17:0:1,7:0:1", False),             # whole ids
    ("r-old", None, "m|7:0:1", None),                           # the last visit failed
    ("r-old", "", "m|7:0:1", None),
    ("r-new", "m|7:0:1", "m|7:1:1", None),                      # this rule set's own judging
    ("r-new", "m|7:0:1", "m|7:0:1,8:0:1", False),               # and a record came: new under any rule set
])
def test_what_a_visit_knows_of_a_games_records(was_rev, was, now, want):
    """The four lanes' signatures: the match first, a record as its id and its
    marks, the lane's other parts around them."""
    assert se.same_records(was_rev, "r-new", was, now) is want


@pytest.mark.parametrize("same,wrote,want", [
    (True, "r-new", True),                                      # the caller's word goes before all else
    (False, "r-old", False),
    (None, "r-new", False),                                     # this rule set's own flag: new evidence
    (None, "r-old", True)])
def test_which_rewritten_flag_stays_posted(same, wrote, want):
    assert se.keeps_its_post(same, {"rules_rev": wrote}, "r-new") is want


@pytest.mark.parametrize("came,found,want", [
    ((1, 2), 3, "the game's word"), ((1, 4), 3, False), ((4, 1), 3, False), ((3,), 3, "the game's word"),
    ((), 3, "the game's word"), ((9,), None, "the game's word"),
], ids=["both-before", "second-after", "first-after", "at-the-same-time", "no-record", "not-stored"])
def test_a_record_after_the_judging_that_last_found_it_is_new_to_a_finding(came, found, want):
    """Whatever the game's last judging knew. The finding of another rule says nothing about this one."""
    at = [datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(hours=n) for n in range(10)]
    stored = {"r000another": ("{}", None, "r-was", frozenset(), at[0])}
    if found is not None:
        stored["r000this"] = ("{}", "made-up flag", "r-was", frozenset(), at[found])
    rows = [{"received_at": at[n]} for n in came]
    for word in (True, None, False):
        got = se.same_for_finding(stored, "r000this", rows, word)
        assert got is (word if want == "the game's word" else want)


@pytest.mark.parametrize("ids,want", [((1, 2), "the game's word"), ((2,), "the game's word"), ((), "the game's word"),
                                      ((1, 2, 3), False)])
def test_a_finding_that_says_what_it_was_judged_with_goes_by_that_and_not_by_the_times(ids, want):
    early, late = (datetime(2026, 1, d, tzinfo=timezone.utc) for d in (1, 2))
    det = se.judged_with({"items": [{"n": 1}]}, [{"id": 2}, {"id": 1}])
    assert det == {"items": [{"n": 1}], se.JUDGED_WITH: [1, 2]}
    for found, came in ((early, late), (late, early)):
        stored = {"r": (json.dumps(det), None, "r-was", frozenset(), found)}
        for word in (True, None, False):
            got = se.same_for_finding(stored, "r", [{"id": i, "received_at": came} for i in ids], word)
            assert got is (word if want == "the game's word" else want)


def test_the_records_of_a_finding_stay_when_it_is_cut_and_no_page_shows_them():
    det = se.judged_with({"items": [{"n": "x" * 400} for _ in range(400)], "subject_is_lo": [True] * 400}, [{"id": 7}])
    cut = se.bounded_details(det)
    assert cut["truncated"] and len(cut["items"]) < 400 and cut[se.JUDGED_WITH] == [7]
    assert se._shown_details({"details_text": json.dumps(cut)}) == {
        "details": {k: v for k, v in cut.items() if k != se.JUDGED_WITH}}

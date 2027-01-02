"""Item 43 (DELETE-HELD-REPORTS-1), the checks that need no database: the
leaf census (main._QSCRUB_LEAF_CLASS) against the report models, the ONE
form (main._qscrub_form) on bodies planted from the models themselves, the
digest's name rule, /health's three words, the walk's arm, the batch
literal, and the bot's freshness bound.

Ids and names are invented fixture values: ids from cf_asm.STEAM_BASE, names
made of letters no player chose. The live checks are in
test_delete_held_reports_pg.py. Each check's mutant and its red line are in
the lane's MUTANTS.md.
"""
import ast
import asyncio
import collections
import datetime
import functools
import inspect
import io
import itertools
import json
import os
import re
import sys
import textwrap
import time
import types
import typing
import uuid

import pytest
from pydantic import BaseModel, ValidationError

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import cf_asm  # noqa: E402
import main  # noqa: E402
import schemas  # noqa: E402

IDS = [str(cf_asm.STEAM_BASE + 43_000 + k) for k in range(4)]
TOKENS = ["Qzxv%sHeldToken" % c for c in "ABCD"]
MODELS = {"ffa": schemas.FfaMatchReport, "team": schemas.TeamMatchReport}
SEATS = main._QSCRUB_TEAM_SEATS
ROOM = "ffa_0123456789ab_r2"


# -- the models' leaves ------------------------------------------------------------------------------

def _unwrap(ann):
    """The non-None member of an Optional, else the annotation."""
    if typing.get_origin(ann) in (typing.Union, types.UnionType):
        args = [a for a in typing.get_args(ann) if a is not type(None)]
        return args[0] if len(args) == 1 else ann
    return ann


def _max_length(field):
    for m in field.metadata:
        if getattr(m, "max_length", None) is not None:
            return m.max_length
    return None


def model_leaves(model, prefix=()):
    """[(path, type, max_length)]: every leaf of `model`, a list index as "*"."""
    out = []
    for name, f in model.model_fields.items():
        out.extend(_leaf_walk(f.annotation, prefix + (name,), _max_length(f)))
    return out


def _leaf_walk(ann, path, mx):
    ann = _unwrap(ann)
    if typing.get_origin(ann) is list:
        return _leaf_walk(typing.get_args(ann)[0], path + ("*",), None)
    if isinstance(ann, type) and issubclass(ann, BaseModel):
        return model_leaves(ann, path)
    return [(path, ann, mx)]


def census_paths(mode):
    """Every concrete path the census names (frozenset segments expanded)."""
    out = {}
    for pat, cls in main._QSCRUB_LEAF_CLASS[mode]:
        segs = [sorted(s) if isinstance(s, frozenset) else [s] for s in pat]
        for p in itertools.product(*segs):
            out[tuple(p)] = cls
    return out


KIND_FIELDS = frozenset({"lobby_id", "series_id", "hmac_signature", "game_id_sig", "end_stats", "region", "card_rarity"})   # the seven fields of RULING-43-Q3 2.2
KIND_SAMPLES = {"uuid": "0e430000-0000-4000-8000-000000000043", "sig": "0123456789abcdef" * 4, "end_stats": "1" + "|-" * 21, "region": "qzxvheld", "rarity": "QzxvHeld"}   # one value inside each grammar, used as a deleted name
OUT_NAME = "wy"   # a deleted name in no other planted text; the out plant is OUT_NAME + " 1", outside every grammar


def _concrete(path):
    return tuple(0 if s == "*" else s for s in path)


@pytest.mark.parametrize("mode", ["ffa", "team"])
def test_census_classes_every_model_leaf_and_names_no_leaf_the_model_lacks(mode):
    leaves = {p for p, _t, _m in model_leaves(MODELS[mode])}
    unclassed = sorted(p for p in leaves if main._qscrub_path_class(mode, _concrete(p)) is None)
    assert not unclassed, ("model leaves the census does not class", unclassed)
    named = census_paths(mode)
    extra = sorted(p for p in named if p not in leaves)
    assert not extra, ("census paths no model leaf has", extra)
    # every id and every name of a participant is (a) or (b), never (d)
    for p, t, _m in model_leaves(MODELS[mode]):
        if p[-1] == "steam_id" or p[-1] in main._QSCRUB_REF_FIELDS[mode]:
            assert main._qscrub_path_class(mode, _concrete(p)) == "a", p
        if p[-1] == "display_name":
            assert main._qscrub_path_class(mode, _concrete(p)) == "b", p


# -- planted bodies ---------------------------------------------------------------------------------

def _owner_index(mode, path):
    if mode == "ffa" and len(path) > 1 and path[0] == "players" and type(path[1]) is int:
        return path[1]
    if mode == "team" and path and path[0] in SEATS:
        return SEATS.index(path[0])
    if mode == "team" and path and path[0].endswith("_telemetry"):
        return SEATS.index(path[0][:3])
    return None


def plant(mode, gone, *, note=True):
    """A body of `mode` built from its model in which participant k carries
    IDS[k] in its (a) leaves, TOKENS[k] in its (b) leaves, and its token and
    id (sized to the leaf's max_length) in every (c) leaf it owns; top-level
    (c) leaves and the reference fields carry the gone participant's. Returns
    (JSON text, {census path: planted}, [unplantable (c) paths])."""
    planted, unplantable = {}, []

    def text_for(path, cls, mx, k):
        sid, tok = IDS[k], TOKENS[k]
        if cls == "a":
            return sid
        if cls == "b":
            return tok
        if cls == "room":
            return ROOM
        if cls == "c":
            s = "%s %s" % (tok, sid)
            if mx is not None and mx < len(s):
                s = tok if mx >= len(tok) else None
            if s is None:
                unplantable.append(path)
                return "c"
            planted[path] = True
            return (s + "-" * (mx - len(s))) if mx is not None else s + " and more"
        return "d"

    def build(model, prefix, k_default):
        out = {}
        for name, f in model.model_fields.items():
            out[name] = value(f.annotation, prefix + (name,), _max_length(f), k_default)
        return out

    def value(ann, path, mx, k_default):
        if mode == "ffa" and path == ("players",):
            return [value(schemas.FfaPlayerEntry, ("players", k), None, k) for k in range(4)]
        ann = _unwrap(ann)
        if typing.get_origin(ann) is list:
            return [value(typing.get_args(ann)[0], path + ("*",), None, k_default)]
        if isinstance(ann, type) and issubclass(ann, BaseModel):
            return build(ann, path, k_default)
        if ann is bool:
            return False
        if ann is int:
            return 1
        if ann is float:
            return 1.5
        if ann is datetime.datetime:
            return "2026-11-22T00:00:00+00:00"
        cls = main._qscrub_path_class(mode, _concrete(path))
        if cls == "a" and len(path) == 1:
            return IDS[gone]
        k = _owner_index(mode, path)
        return text_for(path, cls, mx, gone if k is None else k)

    body = build(MODELS[mode], (), gone)
    body["photon_room_id"] = ROOM
    body.setdefault("x_unexpected", {"deep": [TOKENS[gone], IDS[gone]]})
    body["x_number"] = int(IDS[gone])
    return json.dumps(body), planted, unplantable


def leaf_items(node, path=()):
    if isinstance(node, dict):
        for k, v in node.items():
            yield from leaf_items(v, path + (k,))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from leaf_items(v, path + (i,))
    else:
        yield path, node


def keys_of(node, path=()):
    if isinstance(node, dict):
        out = {path + (k,) for k in node}
        for k, v in node.items():
            out |= keys_of(v, path + (k,))
        return out
    if isinstance(node, list):
        out = set()
        for i, v in enumerate(node):
            out |= keys_of(v, path + (i,))
        return out
    return set()


@pytest.mark.parametrize("mode,gone", [("ffa", 1), ("ffa", 0), ("team", 2), ("team", 3)])
def test_form_rewrites_every_planted_leaf_of_the_deleted_participant_and_nothing_else(mode, gone):
    src, planted, unplantable = plant(mode, gone)
    # the fixture's own coverage: every (c) path of the census it could hold the token in was planted
    c_paths = {p for p, cls in census_paths(mode).items() if cls == "c"}
    covered = {tuple("*" if type(s) is int else s for s in p) for p in planted}
    assert not unplantable, ("(c) leaves too short to hold a name: they hold no id either", unplantable)
    assert c_paths <= covered, ("(c) leaves the fixture did not plant", sorted(c_paths - covered))
    note = "seen with %s (%s)" % (TOKENS[gone].lower(), IDS[gone])
    f = main._qscrub_form(mode, src, note, [ROOM], None, {IDS[gone]})
    out = f["body"]
    low = out.casefold()
    assert IDS[gone] not in out and TOKENS[gone].casefold() not in low, "the deleted participant remains"
    assert f["note"] == main.QSCRUB_TEXT_GONE and f["changed"] and f["new"] and f["deleted"]
    assert f["slots"] == [gone + 1] and f["refs"] == [], f
    for k in range(4):
        if k != gone:
            assert IDS[k] in out and TOKENS[k] in out, k
    before, after = json.loads(src), json.loads(out)
    assert keys_of(before) == keys_of(after), "a key changed"
    b_leaves, a_leaves = dict(leaf_items(before)), dict(leaf_items(after))
    for path, v in b_leaves.items():
        cls = main._qscrub_path_class(mode, path)
        if cls in ("d", "room"):
            assert a_leaves[path] == v, ("a (d) or room leaf changed", path)
        k = _owner_index(mode, path)
        if k is not None and k != gone:
            assert a_leaves[path] == v, ("another participant's leaf changed", path)
    marker = main._qscrub_slot_marker(gone + 1)
    if mode == "ffa":
        assert after["players"][gone]["steam_id"] == marker
        assert after["players"][gone]["display_name"] == main.QSCRUB_DELETED_NAME
        assert after["winner_steam_id"] == marker and after["reported_by_steam_id"] == marker
    else:
        assert after[SEATS[gone]]["steam_id"] == marker and after["reported_by_steam_id"] == marker
    assert after["x_number"] == main.QSCRUB_TEXT_GONE, "an unclassed number that spells the id"


@pytest.mark.parametrize("mode", ["ffa", "team"])
def test_form_is_idempotent_and_output_equals_before_and_after(mode):
    src, _p, _u = plant(mode, 1)
    note = "about %s" % TOKENS[1]
    f1 = main._qscrub_form(mode, src, note, [ROOM], None, {IDS[1]})
    rec1 = main._qscrub_record_text(f1)
    f2 = main._qscrub_form(mode, f1["body"], f1["note"], [ROOM], rec1, {IDS[1]})
    assert (f2["body"], f2["note"], f2["changed"], f2["new"]) == (f1["body"], f1["note"], False, False)
    assert f2["gone"] == f1["gone"] and f2["deleted"] is True
    # a later deletion: step by step equals the direct form
    direct = main._qscrub_form(mode, src, note, [ROOM], None, {IDS[1], IDS[2]})
    step = main._qscrub_form(mode, f1["body"], f1["note"], [ROOM], rec1, {IDS[1], IDS[2]})
    assert (step["body"], step["note"], step["slots"]) == (direct["body"], direct["note"], direct["slots"])
    # a stored body read without a record: its marker-shaped id is an ordinary id
    g = main._qscrub_form(mode, f1["body"], None, [ROOM], None, set())
    assert g["deleted"] is False and g["gone"] == set() and g["body"] == f1["body"]
    # the every mode (an unread ledger) twice: the second application adds nothing
    e1 = main._qscrub_form(mode, src, note, [ROOM], None, None)
    erec = main._qscrub_record_text(e1)
    e2 = main._qscrub_form(mode, e1["body"], e1["note"], [ROOM], erec, None)
    assert (e2["body"], e2["new"], e2["changed"]) == (e1["body"], False, False)


def test_a_live_id_of_the_old_placeholder_shape_is_judged_by_the_ledger_alone():
    """A live account whose id has the shape round 1's placeholders had (17
    digits, zero-padded): with no record it is an ordinary id, rewritten
    only when the ledger names it."""
    shaped = "%017d" % 99
    body = json.dumps({"players": [{"steam_id": IDS[0], "display_name": TOKENS[0]},
                                   {"steam_id": IDS[1], "display_name": TOKENS[1]}],
                       "winner_steam_id": shaped, "reported_by_steam_id": IDS[0]})
    kept = main._qscrub_form("ffa", body, None, [ROOM], None, set())
    assert kept["deleted"] is False and kept["refs"] == [] and kept["body"] == body
    gone = main._qscrub_form("ffa", body, None, [ROOM], None, {shaped})
    assert gone["refs"] == ["winner_steam_id"] and gone["deleted"] is True
    assert json.loads(gone["body"])["winner_steam_id"] == main._qscrub_ref_marker(1)
    assert main._qscrub_open_ids("ffa", json.loads(body), None) == {IDS[0], IDS[1], shaped}
    # the same shaped id as a participant's entry: deleted only by the ledger, and the winner field follows it
    seated = json.dumps({"players": [{"steam_id": IDS[0], "display_name": TOKENS[0]},
                                     {"steam_id": shaped, "display_name": TOKENS[1]}],
                         "winner_steam_id": shaped, "reported_by_steam_id": IDS[0]})
    live = main._qscrub_form("ffa", seated, None, [ROOM], None, set())
    assert live["deleted"] is False and live["body"] == seated
    out = json.loads(main._qscrub_form("ffa", seated, None, [ROOM], None, {shaped})["body"])
    assert out["players"][1]["steam_id"] != shaped and out["winner_steam_id"] == out["players"][1]["steam_id"]


@pytest.mark.parametrize("mode", ["ffa", "team"])
def test_an_unread_ledger_shows_every_participant_deleted(mode):
    src, _p, _u = plant(mode, 1)
    f = main._qscrub_form(mode, src, None, [ROOM], None, None)
    for k in range(4):
        assert IDS[k] not in f["body"] and TOKENS[k] not in f["body"], k
    assert f["slots"] == [1, 2, 3, 4]


def test_an_empty_or_blank_carried_name_is_no_token():
    body = {"players": [{"steam_id": IDS[0], "display_name": "  "}, {"steam_id": IDS[1], "display_name": ""},
                        {"steam_id": IDS[2], "display_name": TOKENS[2]}],
            "timeline": "%s won;  a quiet game" % TOKENS[2], "game_version": "1.0"}   # two spaces: the blank name
    f = main._qscrub_form("ffa", json.dumps(body), "a note", [ROOM], None, {IDS[0], IDS[1]})
    after = json.loads(f["body"])
    assert after["timeline"] == body["timeline"] and after["game_version"] == "1.0", after
    assert f["note"] == "a note" and f["room_hidden"] is False
    assert after["players"][2] == body["players"][2]
    # the control: a real name in the same leaf is replaced
    g = main._qscrub_form("ffa", json.dumps(body), None, [ROOM], None, {IDS[2]})
    assert json.loads(g["body"])["timeline"] == main.QSCRUB_TEXT_GONE


def test_a_two_letter_name_is_a_token_whatever_its_length():
    body = {"players": [{"steam_id": IDS[0], "display_name": "Al"}, {"steam_id": IDS[1], "display_name": TOKENS[1]}],
            "timeline": "al left at 12s", "game_version": "1.0"}
    f = main._qscrub_form("ffa", json.dumps(body), "Al was late", [ROOM], None, {IDS[0]})
    after = json.loads(f["body"])
    assert after["timeline"] == main.QSCRUB_TEXT_GONE and f["note"] == main.QSCRUB_TEXT_GONE
    assert after["players"][1] == body["players"][1] and after["game_version"] == "1.0"


def test_the_room_text_hides_by_either_place_and_is_never_rewritten():
    src, _p, _u = plant("ffa", 1)
    for rooms in (["rm_%s" % TOKENS[1], None], [None, "rm_%s" % TOKENS[1].upper()]):
        f = main._qscrub_form("ffa", src, None, rooms, None, {IDS[1]})
        assert f["room_hidden"] is True and json.loads(f["body"])["photon_room_id"] == ROOM
    assert main._qscrub_form("ffa", src, None, [ROOM, ROOM], None, {IDS[1]})["room_hidden"] is False
    rec = json.dumps({"v": 1, "slots": [2], "refs": [], "room_hidden": True})
    assert main._qscrub_form("ffa", src, None, [ROOM], rec, set())["room_hidden"] is True


def test_the_view_row_hides_the_body_room_and_keeps_a_decoded_body_decoded():
    src, _p, _u = plant("ffa", 1)
    b = json.loads(src)
    b["photon_room_id"] = "rm_%s" % TOKENS[1]
    row = {"id": "q", "mode": "ffa", "payload": b, "review_note": None, "photon_room_id": None, "room": None}
    v = main._qscrub_view_row(row, {IDS[1]})
    assert isinstance(v["payload"], dict) and v["payload"]["photon_room_id"] == main.QSCRUB_ROOM_HIDDEN
    assert TOKENS[1] not in json.dumps(v["payload"]) and v["_qscrub_deleted"] and v["_qscrub_hits_read"]
    live = main._qscrub_view_row(dict(row, payload=json.loads(src)), set())
    assert live["payload"] == json.loads(src) and not live["_qscrub_deleted"]


def test_the_digest_names_a_row_deleted_value_deleted_and_no_other_rows_value():
    m2 = main._qscrub_slot_marker(2)
    facts = {"names": {}, "gone": frozenset({m2})}
    assert main._qdig_name(facts, m2, "anything") == "deleted player"
    other = main._qscrub_row_facts({"names": {}}, {"_qscrub_gone": frozenset()})
    assert main._qdig_name(other, m2, "Kept Name") == "Kept Name"


def test_the_admin_list_names_mask_by_steam_id_and_all_when_unread():
    names, sids = ["A", "B", "C"], [IDS[0], IDS[1], IDS[2]]
    assert main._qscrub_names_out({}, names, sids, {IDS[1]}) == ["A", main.QSCRUB_DELETED_NAME, "C"]
    assert main._qscrub_names_out({}, names, sids, None) == [main.QSCRUB_DELETED_NAME] * 3
    assert main._qscrub_steam_ids({"gone": None, "gone_open": {IDS[0]}}) == []
    assert main._qscrub_steam_ids({"gone": {IDS[1]}, "gone_open": {IDS[0], IDS[1]}}) == [IDS[0]]


# -- the walk's surroundings --------------------------------------------------------------------------

def test_health_carries_the_three_words_and_their_starting_values(monkeypatch):
    """The starting values are read from main's source: any janitor pass that
    ran earlier in this process has written its own word into the dict."""
    for f, t in (("held_report_rewrite_owed", int), ("held_report_rewrite_oldest_s", int),
                 ("held_report_rewrite_unable", str)):
        assert schemas.HealthResponse.model_fields[f].annotation is t, f
    (start,) = [ast.literal_eval(n.value) for n in _main_tree().body if isinstance(n, ast.Assign)
                and [ast.unparse(t) for t in n.targets] == ["_QSCRUB_HEALTH"]]
    assert start == {"owed": -1, "oldest_s": -1, "unable": "not run"}
    monkeypatch.setattr(main, "_QSCRUB_HEALTH", start)
    assert main._qscrub_health() == (-1, -1, "not run")


def test_the_arm_never_raises_even_with_a_failing_stdout_and_lets_a_cancel_through(monkeypatch):
    class Broken(io.TextIOBase):
        def write(self, s):
            raise OSError("stdout gone")

    async def boom():
        raise RuntimeError("pass failed here")
    monkeypatch.setattr(main, "_quarantine_scrub_pass", boom)
    monkeypatch.setattr(main, "_QSCRUB_HEALTH", {"owed": -1, "oldest_s": -1, "unable": ""})
    monkeypatch.setattr(sys, "stdout", Broken())
    asyncio.run(main._quarantine_scrub_arm())
    monkeypatch.setattr(sys, "stdout", sys.__stdout__)
    assert main._QSCRUB_HEALTH["unable"] == "pass failed"

    async def cancelled():
        raise asyncio.CancelledError()
    monkeypatch.setattr(main, "_quarantine_scrub_pass", cancelled)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(main._quarantine_scrub_arm())


def test_the_batch_literal_is_the_batch_constant_and_the_walk_lock_is_its_own_class():
    assert "LIMIT %d\n" % main._QSCRUB_BATCH in main._QSCRUB_SQL_PAGE
    assert main._QSCRUB_SQL_PAGE.count("LIMIT") == 1
    assert "hashtext('held_report_walk')" in main._QSCRUB_SQL_WALK_LOCK
    assert "pg_try_advisory_xact_lock(" in main._QSCRUB_SQL_WALK_LOCK


def test_the_pass_without_a_secret_or_on_a_standby_says_unable_and_reads_nothing(monkeypatch):
    monkeypatch.setattr(main, "_QSCRUB_HEALTH", {"owed": -1, "oldest_s": -1, "unable": "not run"})
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")
    assert asyncio.run(main._quarantine_scrub_pass())["unable"] == "no signing secret"
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "x")
    monkeypatch.setattr(main, "IS_REPLICA", True)
    assert asyncio.run(main._quarantine_scrub_pass())["unable"] == "standby"
    assert main._qscrub_health() == (-1, -1, "standby")


class _LedgerDb:
    """A session double for _qscrub_ledger_hits: it counts statements and
    fails every one when `fail` is set."""

    def __init__(self, fail):
        self.fail, self.statements = fail, 0

    def begin_nested(self):
        db = self

        class _Sp:
            async def __aenter__(self):
                return db

            async def __aexit__(self, *exc):
                return False
        return _Sp()

    async def execute(self, *_a, **_k):
        self.statements += 1
        if self.fail:
            raise RuntimeError("ledger table unreadable")

        class _Res:
            def scalars(self):
                return self

            def all(self):
                return []

            def scalar(self):
                return False
        return _Res()


def test_a_ledger_probe_with_no_id_runs_its_statement_and_reads_unreadable_as_none(monkeypatch):
    """[6]: with no id left (every participant rewritten) the gate's and the
    verdict's probe still runs the ledger statement, so a ledger that cannot
    be read answers None ("ledger") and a readable one the empty set; without
    the probe no statement runs."""
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "x")
    for fail, want in ((True, None), (False, set())):
        db = _LedgerDb(fail)
        assert asyncio.run(main._qscrub_ledger_hits(db, [], None, True)) == want, fail
        assert db.statements == 1, fail
        db = _LedgerDb(fail)
        assert asyncio.run(main._qscrub_ledger_hits(db, [])) == set(), fail
        assert db.statements == 0, fail


def _main_tree():
    import ast
    with open(main.__file__, encoding="utf-8") as f:
        return ast.parse(f.read())


def test_every_writer_of_review_note_is_under_the_gate_decides_in_its_statement_or_writes_server_text():
    """Method C's census: every statement of main.py that sets review_note of
    the held table, by its owner (a module constant or the function holding
    it). Accept's and Credit's run only after _qscrub_action_gate (the shared
    identity keys, then the ledger; a row with a record or a hit is refused
    "account"); Discard's decides with a CASE on the stored record inside its
    UPDATE; the janitor's filing and the walk write text the server built. A
    writer outside this table is refused."""
    import ast
    import re
    tree = _main_tree()
    pat = re.compile(r"update\s+match_report_quarantine\b.*?\bset\b.*?\breview_note\s*=", re.I | re.S)
    found = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            owner = node.targets[0].id
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            owner = node.name
        else:
            continue
        for c in ast.walk(node):
            if isinstance(c, ast.Constant) and isinstance(c.value, str) and pat.search(c.value):
                found[owner] = " ".join(c.value.split())
    assert sorted(found) == ["_QAPPLY_SQL_ACCEPTED", "_QAPPLY_SQL_CREDITED", "_QDIG_SQL_JANITOR_FILE",
                             "_QSCRUB_SQL_WRITE", "admin_discard_quarantine"], sorted(found)
    assert ("review_note=CASE WHEN scrub_record IS NULL THEN CAST(:note AS text) ELSE CAST(:gone AS text) END"
            in found["admin_discard_quarantine"]), found["admin_discard_quarantine"]
    assert "RETURNING player_ids, mode, scrub_record IS NOT NULL AS note_gone" in found["admin_discard_quarantine"]
    held = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "_qapply_held")
    assert "_qscrub_action_gate" in {c.func.id for c in ast.walk(held)
                                     if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)}
    for t in ("note_gone", "note_not_kept"):
        s = main._QAPPLY_TEXTS[t]
        assert 1 <= len(s) <= 180 and "_" not in s, t


# -- the bot's freshness bound -------------------------------------------------------------------------

def test_the_bot_posts_nothing_from_a_read_older_than_its_bound():
    import test_qdig_bot as tb
    for age, posts in ((61, 0), (0, 1)):
        feed = tb.FakeFeed(tb.live_feed())
        ns, channel, clock = tb.new_bot(feed)
        assert ns["QDIG_POST_FRESH_S"] == 60
        rows = tb.live_feed()
        totals = {"pending": len(rows), "at_quota": [], "reminder_due": False}
        tb.run(ns["_qdig_iteration"](rows, totals, True, read_at=clock.t - age))
        assert len(tb.texts(channel)) == posts, (age, tb.texts(channel))


# -- After round d43-r2, method E: the freshness bound holds through the send ---------------------------

class _SlowChannel:
    """A channel whose send waits (real time) longer than the bound leaves."""

    def __init__(self, wait_s):
        self.wait_s, self.accepted, self.attempts = wait_s, [], 0

    async def send(self, content, **kw):
        self.attempts += 1
        await asyncio.sleep(self.wait_s)
        self.accepted.append((0, content))


class _LateChannel:
    """A channel whose send returns at once but moves the bot's clock past
    the bound (the send came back after it); its message records a delete."""

    def __init__(self, clock, by_s):
        self.clock, self.by_s, self.accepted, self.deleted = clock, by_s, [], []

    async def send(self, content, **kw):
        self.clock.advance(self.by_s)
        self.accepted.append((self.clock.t, content))
        ch = self

        class _Msg:
            async def delete(self):
                ch.deleted.append(content)
        return _Msg()


def _bot_with(channel_of):
    import test_qdig_bot as tb
    import test_quarantine_digest_bot as qb
    clock = qb.Clock(1000.0)
    channel = channel_of(clock)
    ns, channel, clock = tb.new_bot(tb.FakeFeed(tb.live_feed()), channel=channel, clock=clock)
    return tb, ns, channel, clock


def test_a_round_send_that_waits_past_the_bound_is_not_sent_not_marked_and_the_next_poll_posts_it():
    tb, ns, channel, clock = _bot_with(lambda c: _SlowChannel(3.0))
    rows = tb.live_feed()
    totals = {"pending": len(rows), "at_quota": [], "reminder_due": False}
    t0 = time.monotonic()
    tb.run(ns["_qdig_iteration"](rows, totals, True, read_at=clock.t - (ns["QDIG_POST_FRESH_S"] - 0.3)))
    assert time.monotonic() - t0 < 2.5, "the send was waited for past the bound"
    assert channel.accepted == [] and ns["_qdigest"]["announced"] == set(), ns["_qdigest"]["announced"]
    assert "[QDIGEST] post not sent: the feed read passed its bound" in ns["_out"], ns["_out"]
    channel.wait_s = 0.0                        # the next poll's read: the same rows are posted
    ns["_qdigest"]["round_at"] = None
    tb.run(ns["_qdig_iteration"](rows, totals, True, read_at=clock.t))
    assert channel.accepted and ns["_qdigest"]["announced"], channel.accepted


def test_a_reminder_send_that_waits_past_the_bound_is_not_sent_and_not_marked():
    tb, ns, channel, clock = _bot_with(lambda c: _SlowChannel(3.0))
    rows = [dict(r, posted=True) for r in tb.live_feed()]
    totals = {"pending": len(rows), "at_quota": [], "reminder_due": True}
    marks = []

    async def mark(kind, ids):
        marks.append(kind)
        return True
    ns["_qdig_mark"] = mark
    tb.run(ns["_qdig_iteration"](rows, totals, True, read_at=clock.t - (ns["QDIG_POST_FRESH_S"] - 0.3)))
    assert channel.attempts == 1 and channel.accepted == [] and marks == [], (channel.attempts, marks)
    channel.wait_s = 0.0                        # the control: within the bound the reminder is sent and marked
    tb.run(ns["_qdig_iteration"](rows, totals, True, read_at=clock.t))
    assert len(channel.accepted) == 1 and marks == ["reminder"], (channel.accepted, marks)


def test_a_send_that_returns_after_the_bound_is_deleted_at_once_and_not_marked():
    tb, ns, channel, clock = _bot_with(lambda c: _LateChannel(c, 5.0))
    rows = tb.live_feed()
    totals = {"pending": len(rows), "at_quota": [], "reminder_due": False}
    tb.run(ns["_qdig_iteration"](rows, totals, True, read_at=clock.t - (ns["QDIG_POST_FRESH_S"] - 1.0)))
    assert len(channel.accepted) == 1 and channel.deleted == [channel.accepted[0][1]], channel.deleted
    assert ns["_qdigest"]["announced"] == set()
    assert "[QDIGEST] late post deleted: it returned after the feed read's bound" in ns["_out"], ns["_out"]


def test_every_send_of_the_qdig_functions_goes_through_the_bounded_helper():
    """The census of method E: in the bot's QDIG-1 functions (named _qdig_*),
    the only call of a send is the one inside _qdig_send_fresh, and nothing
    calls the unbounded _qdigest_send."""
    import ast
    import test_quarantine_digest_bot as qb
    sends = []
    for node in qb.TREE.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("_qdig_"):
            for c in ast.walk(node):
                if isinstance(c, ast.Call):
                    f = c.func
                    name = f.attr if isinstance(f, ast.Attribute) else (f.id if isinstance(f, ast.Name) else "")
                    if name in ("send", "edit", "_qdigest_send"):
                        sends.append((node.name, name))
    assert sends == [("_qdig_send_fresh", "send")], sends


# -- method A: the outputs read in one snapshot ---------------------------------------------------------

# The admin-facing outputs of the held bodies (SWEEP.md's list: the Admin list, the triage summary and group
# view, the digest feed), and the routes that read a held body under the row lock to act on it. Written here
# by hand, never derived from the code the census reads.
HELD_OUTPUT_ROUTES = {"admin_list_quarantine", "admin_quarantine_triage", "admin_quarantine_triage_group",
                      "internal_quarantine_digest"}
HELD_ACTION_ROUTES = {"admin_accept_quarantine", "admin_credit_quarantine"}
# A route that puts a body among the held ones and reads none: a ranked 1v1 game that nobody finished is kept for
# the staff. What it answers holds nothing of the body (_said_behind_the_store).
HELD_STORE_ROUTES = {"submit_match"}


def _held_body_texts():
    """The names of main's module-level strings that select a held body (the table and its payload)."""
    import re
    pat = re.compile(r"\bmatch_report_quarantine\b", re.I)
    return {k for k, v in vars(main).items()
            if isinstance(v, str) and pat.search(v) and re.search(r"\bpayload\b", v)}


def test_every_route_that_reads_a_held_body_is_an_output_that_begins_with_the_snapshot_helper():
    """Method A's census. A route of main.py reads a held body when it, or a module function it calls,
    names a module string or holds a literal that selects the held table's payload. That set is exactly
    the four outputs and the two actions written above and the one route that stores; a route outside them is refused. Each output's own
    body issues no statement of its own: the only use of its session is the call of _triage_read_txn, the
    one repeatable-read, read-only snapshot, and that call is what it returns."""
    import ast
    import re
    tree = _main_tree()
    texts = _held_body_texts()
    funcs = {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}

    def own_reads(fn):
        for c in ast.walk(fn):
            if isinstance(c, ast.Name) and c.id in texts:
                return True
            if (isinstance(c, ast.Constant) and isinstance(c.value, str)
                    and re.search(r"\bmatch_report_quarantine\b", c.value) and re.search(r"\bpayload\b", c.value)):
                return True
        return False

    def reads(fn):
        if own_reads(fn):
            return True
        called = {c.func.id for c in ast.walk(fn) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)}
        return any(own_reads(funcs[n]) for n in called if n in funcs)

    routes = {n.name: n for n in funcs.values()
              if any(isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute)
                     and isinstance(d.func.value, ast.Name) and d.func.value.id == "app" for d in n.decorator_list)}
    found = {name for name, fn in routes.items() if reads(fn)}
    named = HELD_OUTPUT_ROUTES | HELD_ACTION_ROUTES | HELD_STORE_ROUTES
    assert found == named, sorted(found ^ named)
    for name in sorted(HELD_OUTPUT_ROUTES):
        fn = routes[name]
        uses = []

        def visit(node, top):
            for ch in ast.iter_child_nodes(node):
                if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                    continue                       # the read and build closures run inside the helper
                if isinstance(ch, ast.Name) and ch.id == "db":
                    uses.append(ch)
                visit(ch, top)
        for st in fn.body:
            visit(st, st)
        helper = [c for c in ast.walk(fn.body[-1]) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)
                  and c.func.id == "_triage_read_txn"]
        assert isinstance(fn.body[-1], ast.Return) and len(helper) == 1, (name, "does not return the helper's call")
        assert len(uses) == 1 and uses[0] is helper[0].args[0], (name, "uses its session outside the helper",
                                                                  [u.lineno for u in uses])


def _said_behind_the_store(fn):
    """What `fn` can answer once it has put a report among the held ones: [(status, words)], and what is wrong. The block
    that stores ends in a refusal; each refusal of it is a status and fixed words, and nothing is returned there."""
    import ast
    blocks = [v for n in ast.walk(fn) for v in vars(n).values() if isinstance(v, list) and v and isinstance(v[0], ast.stmt)]
    stores = [(b, i) for b in blocks for i, st in enumerate(b)
              if not isinstance(st, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith, ast.Try))
              and any(isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id == "_quarantine_report"
                      for c in ast.walk(st))]
    said, wrong = [], [] if len(stores) == 1 else ["%d places store" % len(stores)]
    for block, i in stores:
        behind = block[i + 1:]
        if not behind or not isinstance(behind[-1], ast.Raise):
            wrong.append("the request goes on behind the store")
        for st in behind:
            for n in ast.walk(st):
                if isinstance(n, (ast.Return, ast.Yield)):
                    wrong.append("line %d: returned" % n.lineno)
                if isinstance(n, ast.Raise):
                    given = [*n.exc.args, *(k.value for k in n.exc.keywords)]
                    if ast.unparse(n.exc.func) == "HTTPException" and all(isinstance(a, ast.Constant) for a in given):
                        said.append(tuple(a.value for a in given))
                    else:
                        wrong.append("line %d: not fixed words" % n.lineno)
    return said, wrong


def test_the_route_that_stores_a_held_body_answers_in_fixed_words():
    """Nothing of the body, and not even the word under which it was kept, goes into the answer; the statuses and words
    themselves are held by test_finished_ranked_score_pg.py. Planted: words made of the report are seen."""
    import ast
    import copy
    funcs = {n.name: n for n in _main_tree().body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    for name in sorted(HELD_STORE_ROUTES):
        said, wrong = _said_behind_the_store(funcs[name])
        assert wrong == [] and sorted(status for status, _words in said) == [409, 503], (name, said, wrong)
        planted = copy.deepcopy(funcs[name])
        (last,) = [n for n in ast.walk(planted) if isinstance(n, ast.Raise) and n.exc is not None
                   and "The report is kept for the staff" in ast.unparse(n)]
        last.exc.keywords[-1].value = ast.parse("f'kept: {report}'", mode="eval").body
        assert _said_behind_the_store(planted)[1] != [], name


# -- method B: markers outside the id grammar, ownership in the record ---------------------------------

def _old_marker(k):
    """The shape of round 1's placeholder for entry k (17 digits, zero-padded), built, never written out."""
    return str(k).rjust(17, "0")


def _walk_steps(mode, src, note, steps):
    """The stored (body, note, record text) after the walk rewrote the row once per element of `steps`
    (each the set of ids the ledger records by then), feeding each stored body and record to the next."""
    body, rec = src, None
    for hits in steps:
        f = main._qscrub_form(mode, body, note, [ROOM], rec, hits)
        if f["new"] or f["changed"]:
            body, note, rec = f["body"], f["note"], main._qscrub_record_text(f)
    return body, note, rec


def _ffa_body(ids, names, winner, reporter):
    return json.dumps({"players": [{"steam_id": s, "display_name": n, "kill_timeline": "%s %s" % (n, s)}
                                   for s, n in zip(ids, names)],
                       "winner_steam_id": winner, "reported_by_steam_id": reporter,
                       "timeline": " ".join(names)})


def test_every_marker_is_longer_than_every_id_field_of_the_report_models_admits():
    """(m4), from the models: every field of FfaMatchReport and TeamMatchReport (and their nested models)
    that the census classes (a) has a max_length, the longest is the bound main names, and each marker for
    the entry and reference numbers a body can hold is longer, so the models refuse a marker as an id."""
    longest = 0
    for mode, model in MODELS.items():
        for path, _t, mx in model_leaves(model):
            if main._qscrub_path_class(mode, _concrete(path)) == "a":
                assert mx is not None, ("an id field without a bound", mode, path)
                longest = max(longest, mx)
    assert longest == main.QSCRUB_MARKER_ABOVE, longest
    for k in range(1, 11):
        assert len(main._qscrub_slot_marker(k)) > longest and len(main._qscrub_ref_marker(k)) > longest
    assert schemas.FfaPlayerEntry(steam_id=IDS[0]).steam_id == IDS[0], "control: an ordinary id is admitted"
    for marker in (main._qscrub_slot_marker(1), main._qscrub_ref_marker(1)):
        with pytest.raises(Exception):
            schemas.FfaPlayerEntry(steam_id=marker)


@pytest.mark.parametrize("k_gone", [0, 1])
def test_a_deleted_id_equal_to_an_old_placeholder_leaves_no_leaf_equal_to_it(k_gone):
    """(m1): the deleted participant's id is round 1's placeholder of its own entry (k_gone 0) or of
    another entry (k_gone 1); after the rewrite no leaf of the stored body equals that id or holds the
    participant's name, and the other participants' ids and names stay."""
    ids = [IDS[0], IDS[1], IDS[2]]
    ids[k_gone] = _old_marker(1)        # entry 1's old placeholder: its own (k_gone 0), another's (k_gone 1)
    names = TOKENS[:3]
    src = _ffa_body(ids, names, ids[k_gone], ids[2])
    body, _n, rec = _walk_steps("ffa", src, None, [{ids[k_gone]}])
    leaves = [v for _p, v in leaf_items(json.loads(body))]
    assert ids[k_gone] not in leaves and not any(type(v) is str and names[k_gone] in v for v in leaves), leaves
    assert json.loads(rec)["slots"] == [k_gone + 1] and json.loads(rec)["owned"] == {"winner_steam_id": k_gone + 1}
    for k in range(3):
        if k != k_gone:
            assert ids[k] in leaves and names[k] in leaves, k


def test_ownership_of_a_reference_is_read_from_the_record_not_from_the_stored_value():
    """(m2): a record that lists the winner field as owned by entry 1 makes the winner entry 1's marker and
    keeps it out of the ledger's question, whatever value the stored field holds; a stored field holding a
    marker's text that the record does not list is an ordinary value, asked about and kept."""
    live = IDS[2]
    m1 = main._qscrub_slot_marker(1)
    stored = json.dumps({"players": [{"steam_id": m1, "display_name": main.QSCRUB_DELETED_NAME},
                                     {"steam_id": IDS[1], "display_name": TOKENS[1]},
                                     {"steam_id": live, "display_name": TOKENS[2]}],
                         "winner_steam_id": live, "reported_by_steam_id": m1})
    owned = json.dumps({"v": 1, "slots": [1], "refs": [], "owned": {"winner_steam_id": 1,
                                                                    "reported_by_steam_id": 1}, "room_hidden": False})
    assert main._qscrub_open_ids("ffa", json.loads(stored), owned) == {IDS[1], live}
    f = main._qscrub_form("ffa", stored, None, [ROOM], owned, set())
    assert json.loads(f["body"])["winner_steam_id"] == m1, "the owned field follows its entry"
    unowned = json.dumps({"v": 1, "slots": [1], "refs": [], "owned": {"winner_steam_id": 1}, "room_hidden": False})
    assert main._qscrub_open_ids("ffa", json.loads(stored), unowned) == {IDS[1], live, m1}, \
        "a stored marker text the record does not own is asked about like any value"
    g = main._qscrub_form("ffa", stored, None, [ROOM], unowned, set())
    assert json.loads(g["body"])["reported_by_steam_id"] == m1 and g["owned"] == {"winner_steam_id": 1}


@pytest.mark.parametrize("mode", ["ffa", "team"])
def test_two_deletions_one_after_the_other_in_either_order_or_together_store_the_same_bytes(mode):
    """(m3): participants 0 and 1 deleted one after the other, in either order, and both in one walk,
    end in the same stored body, note and record text, byte for byte. Participant 0's id is round 1's
    placeholder of entry 2; the winner names participant 0 and the reporter participant 1 (FFA), the
    reporter participant 1 (team)."""
    a, b = _old_marker(2), IDS[1]
    if mode == "ffa":
        src = _ffa_body([a, b, IDS[2], IDS[3]], TOKENS, a, b)
    else:
        doc = {s: {"steam_id": x, "display_name": n} for s, x, n in zip(SEATS, [a, b, IDS[2], IDS[3]], TOKENS)}
        doc.update(reported_by_steam_id=b, game_version="%s v1" % TOKENS[0])
        src = json.dumps(doc)
    note = "about %s and %s" % (TOKENS[0], TOKENS[1])
    together = _walk_steps(mode, src, note, [{a, b}])
    first_a = _walk_steps(mode, src, note, [{a}, {a, b}])
    first_b = _walk_steps(mode, src, note, [{b}, {a, b}])
    assert first_a == together and first_b == together, (together, first_a, first_b)
    rec = json.loads(together[2])
    assert rec["slots"] == [1, 2] and "at" not in rec, rec
    for x in (a, b) + tuple(TOKENS[:2]):
        assert x not in together[0] and x not in together[1], x


def test_the_readers_parse_a_shown_body_through_its_deleted_set_and_refuse_a_marker_without_it():
    """Method B's readers: a valid FFA body, shown with participant 1 deleted, is read by the digest's and
    the Admin list's reader (_qdig_read_body) and by triage's (_triage_report) with the marker in place of
    the id; the same shown body without its deleted set is refused (the marker is no account id)."""
    rep = schemas.FfaMatchReport(
        lobby_id="11111111-2222-4333-8444-555555555555", winner_steam_id=IDS[1], reported_by_steam_id=IDS[1],
        players=[schemas.FfaPlayerEntry(steam_id=IDS[k], display_name=TOKENS[k], slot=k, rounds_won=4 - k,
                                        points_total=10 - k) for k in range(4)])
    row = {"id": "r1", "mode": "ffa", "reason": "lobby_completed", "group_id": None, "photon_room_id": None,
           "payload": rep.model_dump_json(), "review_note": None, "scrub_record": None}
    assert main._qdig_read_body(dict(row))["ok"], "control: the body as captured is read"
    view = main._qscrub_view_row(row, {IDS[1]})
    marker = main._qscrub_slot_marker(2)
    assert marker in view["_qscrub_gone"]
    b = main._qdig_read_body(view)
    assert b["ok"] and b["winner"] == marker and b["reporter"] == marker, b.get("why")
    assert [p["steam_id"] for p in b["players"]] == [IDS[0], marker, IDS[2], IDS[3]]
    assert b["report"].players[1].steam_id == marker and b["report"].winner_steam_id == marker
    t = main._triage_report(view["payload"], view)
    assert t is not None and t.players[1].steam_id == marker
    bare = dict(view, _qscrub_gone=frozenset())
    assert main._qdig_read_body(bare)["why"] == "account_id"
    assert main._triage_report(view["payload"]) is None


# -- item 43, rule C: the kinds, the date and number leaves, the id rule, the stored markers -----------------
# (TEXTS-R2-FIX-B.md G1-G21; each row's mutant and its red line are in the lane's records)

GONE_AT = 1       # the deleted participant, unless a row names another
OTHER_AT = 2      # the participant who stays, in a row that plants in another participant's entry


def _get(node, path):
    for s in path:
        node = node[s]
    return node


def _put(node, path, v):
    for s in path[:-1]:
        node = node[s]
    node[path[-1]] = v


def _label(path):
    return ".".join(map(str, path))


def green(mode, names=None):
    """A body of `mode` built from its model that the models and the readers take (the green control):
    participant k carries IDS[k] and names[k] (TOKENS by default), FFA slot k; the reference fields name
    participant 0; every other string is "x", every whole number 1, every fraction 1.5, the time one ISO text, a uuid the sample's."""
    names = list(TOKENS if names is None else names)

    def build(model, prefix):
        return {n: value(f.annotation, prefix + (n,)) for n, f in model.model_fields.items()}

    def value(ann, path):
        if mode == "ffa" and path == ("players",):
            return [dict(build(schemas.FfaPlayerEntry, ("players", k)), steam_id=IDS[k], display_name=names[k],
                         slot=k) for k in range(4)]
        ann = _unwrap(ann)
        if typing.get_origin(ann) is typing.Literal:
            return typing.get_args(ann)[0]
        if typing.get_origin(ann) is list:
            return [value(typing.get_args(ann)[0], path + ("*",))]
        if isinstance(ann, type) and issubclass(ann, BaseModel):
            return build(ann, path)
        if ann is bool:
            return False
        if ann is int:
            return 1
        if ann is float:
            return 1.5
        if ann is datetime.datetime:
            return "2026-11-22T00:00:00+00:00"
        if ann is uuid.UUID:
            return KIND_SAMPLES["uuid"]
        return "x"

    body = build(MODELS[mode], ())
    if mode == "team":
        for k, s in enumerate(SEATS):
            body[s]["steam_id"], body[s]["display_name"] = IDS[k], names[k]
    for f in main._QSCRUB_REF_FIELDS[mode]:
        body[f] = IDS[0]
    body["photon_room_id"] = ROOM
    return body


def _row(mode, body_text, note=None, record=None, room=None):
    return {"id": "r1", "mode": mode, "reason": "lobby_completed", "group_id": None, "photon_room_id": room,
            "payload": body_text, "review_note": note, "scrub_record": record}


def reads(mode, f, hits):
    """The rewritten row (f's body and note, stored with f's record) as the readers parse it: _qdig_read_rows
    over _qscrub_view_row of the row."""
    view = main._qscrub_view_row(_row(mode, f["body"], f["note"], main._qscrub_record_text(f)), hits)
    return main._qdig_read_rows([view])[0][1]


def _entry_path(mode, k):
    return ("players", k) if mode == "ffa" else (SEATS[k],)


def _seat_of(mode, pat):
    """The participant whose seat holds a team leaf pattern, else None."""
    if mode == "team" and pat[0] in SEATS:
        return SEATS.index(pat[0])
    return None


def _place(mode, pat, k):
    """The concrete path of a leaf pattern: a list index 0, an FFA participant's entry at index k."""
    out = [0 if s == "*" else s for s in pat]
    if mode == "ffa" and tuple(pat[:2]) == ("players", "*"):
        out[1] = k
    return tuple(out)


def _in_entry(mode, pat):
    return (mode == "ffa" and tuple(pat[:2]) == ("players", "*")) or _seat_of(mode, pat) is not None


def _marker_of(kind):
    return main.QSCRUB_TEXT_SHORT if kind in main._QSCRUB_SHORT_KINDS else main.QSCRUB_TEXT_GONE


def kind_leaves(mode):
    """[(path pattern, kind, bound)]: the string leaves of the model whose field is one of KIND_FIELDS."""
    return [(p, main._qscrub_path_class(mode, _concrete(p)), mx) for p, t, mx in model_leaves(MODELS[mode])
            if t is str and p[-1] in KIND_FIELDS]


def _owners(mode, pat):
    """[(owner, the deleted participant, the concrete path)]: a participant's leaf once in the deleted
    participant's entry and once in another participant's; a top-level leaf once."""
    seat = _seat_of(mode, pat)
    if seat is not None:
        return [("gone", seat, _place(mode, pat, seat)), ("other", (seat + 1) % 4, _place(mode, pat, seat))]
    if _in_entry(mode, pat):
        return [("gone", GONE_AT, _place(mode, pat, GONE_AT)), ("other", GONE_AT, _place(mode, pat, OTHER_AT))]
    return [("top", GONE_AT, _place(mode, pat, GONE_AT))]


def _id_plant(kind, gone):
    """The deleted id inside a value: inside the grammar where it admits the digits (a signature), else after
    a letter, outside it."""
    sid = IDS[gone]
    return sid + "0" * (64 - len(sid)) if kind == "sig" else "x" + sid


def _kind_rows():
    rows = []
    for mode in ("ffa", "team"):
        for pat, kind, mx in kind_leaves(mode):
            for owner, gone, place in _owners(mode, pat):
                last = "refused" if mx is not None and mx < len(IDS[gone]) else "id"
                for plant in ("in", "out", last):
                    rows.append((mode, pat, kind, mx, owner, gone, place, plant))
    return rows


# POINTS-TOTAL-1: the team body's two game-points leaves take any integer (no ge, no le), so the model has no least
# value there. Their floor row is -1: it validates, and the game-points helper always stores it as NULL.
GAME_POINTS_LEAVES = ("t1_game_points", "t2_game_points")


def number_leaves(mode):
    return [p for p, t, _m in model_leaves(MODELS[mode]) if t in (int, float)]


# The number leaves of both models that a report held BEFORE their bound can hold the deleted id in, although
# today's models do not store it. match_duration: until commit 3881b43eb a length above one day was stored as
# sent; since then schemas._length_or_not_known stores it as null. The walk reads the stored text, not the model,
# and returns a number without a floor row as it stands, so each leaf named here keeps its floor row.
HELD_BEFORE = (("match_duration",),)


def _model_stores_number(mode, pat):
    """Whether today's model stores the deleted id as the number at the leaf (in the green control body): it
    validates the body AND its dump holds a value at that place."""
    body = green(mode)
    place = _place(mode, pat, 0)
    _put(body, place, int(IDS[GONE_AT]))
    try:
        dumped = MODELS[mode].model_validate(body).model_dump()
    except ValidationError:
        return False
    return _get(dumped, place[:-1]).get(place[-1]) is not None      # a key that schemas.KeptReport leaves out stores nothing


def number_takes(mode, pat):
    """Whether a STORED body can hold the deleted id as the number at the leaf (in the green control body): the
    reader of a held body (main._qdig_strict_model: the fields' own types and bounds) takes it there. The intake
    model says less: it stores a figure outside its bound, or outside a stored integer's range, as null and never
    refuses the report, but a body held by an api before that rule (match_duration, the game points) can hold the
    id, and its floor row stays (JOIN-1; the join of landing 2 with the report intake batch). Every leaf of
    HELD_BEFORE is one of these."""
    body = green(mode)
    _put(body, _place(mode, pat, 0), int(IDS[GONE_AT]))
    try:
        main._qdig_strict_model(MODELS[mode], body)
        return True
    except main._QdigMalformed:
        return False


G2_ROWS = _kind_rows()
NAME_ROWS = [(m, p) for m in MODELS for p, _t, _x in model_leaves(MODELS[m])
             if main._qscrub_path_class(m, _concrete(p)) == "b"]
DATE_ROWS = [(m, p, form) for m in MODELS for p, t, _x in model_leaves(MODELS[m]) if t is datetime.datetime
             for form in ("iso", "float")]
ID_ROWS = [(m, p, form) for m in MODELS for p, _t, _x in model_leaves(MODELS[m])
           if main._qscrub_path_class(m, _concrete(p)) == "a" for form in ("whole", "longer")]
NUMBER_ROWS = [(m, p, plant) for m in MODELS for p in number_leaves(m)
               for plant in (("whole", "longer") if number_takes(m, p) else ("refused",))]


def _kind_case(row):
    """(body, planted value) of a G2 row; the deleted participant's carried name is the plant's own."""
    mode, pat, kind, mx, owner, gone, place, plant = row
    names = list(TOKENS)
    names[gone] = {"in": KIND_SAMPLES[kind], "out": OUT_NAME}.get(plant, TOKENS[gone])
    body = green(mode, names)
    value = {"in": KIND_SAMPLES[kind], "out": OUT_NAME + " 1", "id": _id_plant(kind, gone), "refused": IDS[gone]}[plant]
    _put(body, place, value)
    return body, value, names


@pytest.mark.parametrize("mode", ["ffa", "team"])
def test_every_string_leaf_of_the_held_models_has_a_class_that_agrees_with_its_type(mode):
    """Taken from the models' types (model_leaves), not from the table: every leaf has a row; a string leaf is a, b, c, room or a kind, and it is a kind exactly when its field is one of KIND_FIELDS; a leaf of any other type is d. Neither body holds a mapping with free keys: the walk rewrites values, never a key."""
    kinds = set(main._QSCRUB_KIND_GRAMMAR)
    leaves = model_leaves(MODELS[mode])
    assert leaves
    for p, t, _m in leaves:
        cls = main._qscrub_path_class(mode, _concrete(p))
        assert cls is not None, ("a model leaf without a row", p)
        assert t is not dict and typing.get_origin(t) is not dict, ("a mapping with free keys", p, t)
        if t is str:
            assert cls in {"a", "b", "c", "room"} | kinds, ("a string leaf outside a, b, c, room and the kinds", p, cls)
            assert (cls in kinds) == (p[-1] in KIND_FIELDS), ("a kind exactly when its field is a kind field", p, cls)
        else:
            assert cls == "d", ("a leaf whose type is not a string is d", p, t, cls)


@pytest.mark.parametrize("row", G2_ROWS, ids=["%s-%s-%s-%s" % (r[0], _label(r[1]), r[4], r[7]) for r in G2_ROWS])
def test_a_kinds_value_inside_its_grammar_stays_and_one_outside_it_or_holding_the_id_is_rewritten(row):
    """One row per kind leaf of the two models, per owner and per plant. Owner: a leaf of a participant's entry is planted once in the deleted participant's entry and once in another participant's; a top-level leaf once. Plant: in, a value inside the grammar equal to the deleted participant's name, stays; out, the name inside a value outside the grammar, becomes the leaf's marker; id, the deleted id inside the value (inside the grammar where it admits the digits, as for a signature), becomes the leaf's marker; refused, where the leaf's model bound is under the id's length, the id planted in the leaf is refused by the model."""
    mode, pat, kind, mx, owner, gone, place, plant = row
    assert set(KIND_SAMPLES) == set(main._QSCRUB_KIND_GRAMMAR)
    sample = KIND_SAMPLES[kind]
    assert main._QSCRUB_KIND_GRAMMAR[kind].fullmatch(sample), ("the sample stands outside its grammar", kind)
    for m in MODELS:
        for _p, k, bound in kind_leaves(m):
            assert k != kind or bound is None or len(sample) <= bound, ("the sample does not fit a leaf", kind, _p)
    body, value, names = _kind_case(row)
    if plant == "refused":
        with pytest.raises(ValidationError) as e:
            MODELS[mode].model_validate(body)
        assert [tuple(x["loc"]) for x in e.value.errors()] == [place], e.value.errors()
        _put(body, place, _get(green(mode, names), place))
        MODELS[mode].model_validate(body)          # the green control: the same body without the plant
        return
    f = main._qscrub_form(mode, json.dumps(body), None, [ROOM], None, {IDS[gone]})
    after = _get(json.loads(f["body"]), place)
    assert after == (value if plant == "in" else _marker_of(kind)), (plant, after)
    b = reads(mode, f, {IDS[gone]})
    assert b["ok"], b.get("why")


def test_the_kind_plant_set_is_every_kind_leaf_of_the_models_with_every_owner_and_plant():
    """The source is model_leaves of FfaMatchReport and TeamMatchReport: the string leaves whose field is in KIND_FIELDS (5 FFA and 12 team, 17 in all: 7 top-level, 10 in a participant's entry, each of those planted under two owners: 27 placings), their display_name leaves (1 FFA, 4 team: G7), their datetime leaves (1 FFA, 1 team: G8) their 8 id paths (3 FFA, 5 team: G9) and their number leaves (22 FFA, 64 team, t1_game_points and t2_game_points among them: G10; JOIN-1: the telemetry blob's damage_dealt, kills and deaths, once in the FFA entry and once per team seat, 3 + 12). Rows: 27 in, 27 out, 15 id, 12 refused, 5 another participant's name, 4 datetime (ISO and float form per leaf), 8 whole id, 8 longer id, 16 number whole, 16 number longer (match_duration of both models among them, by HELD_BEFORE), 70 number refused (the leaf's bound refuses the id; the intake stores it there as null, or refuses the report): 81 + 5 + 4 + 16 + 102 = 208. A new string field without a row turns the census test red; a new kind, name, datetime, id or number leaf turns this count red until it is pinned again with that leaf named here."""
    want, n = set(), collections.Counter()
    for mode, model in MODELS.items():
        for p, t, mx in model_leaves(model):
            cls = main._qscrub_path_class(mode, _concrete(p))
            if t is str and p[-1] in KIND_FIELDS:
                n["kind " + mode] += 1
                n["kind entry" if _in_entry(mode, p) else "kind top"] += 1
                for o in (("gone", "other") if _in_entry(mode, p) else ("top",)):
                    for plant in ("in", "out", "refused" if mx is not None and mx < len(IDS[0]) else "id"):
                        want.add(("kind", mode, p, o, plant))
                        n[plant] += 1
            if t is str and cls == "b":
                want.add(("name", mode, p))
                n["name"] += 1
            if t is datetime.datetime:
                for form in ("iso", "float"):
                    want.add(("date", mode, p, form))
                    n["datetime"] += 1
            if t is str and cls == "a":
                for form in ("whole", "longer"):
                    want.add(("id", mode, p, form))
                    n["id " + form] += 1
            if t in (int, float):
                n["number " + mode] += 1
                for plant in (("whole", "longer") if number_takes(mode, p) else ("refused",)):
                    want.add(("number", mode, p, plant))
                    n["number " + plant] += 1
    got = ({("kind", r[0], r[1], r[4], r[7]) for r in G2_ROWS} | {("name", m, p) for m, p in NAME_ROWS}
           | {("date", m, p, x) for m, p, x in DATE_ROWS} | {("id", m, p, x) for m, p, x in ID_ROWS}
           | {("number", m, p, x) for m, p, x in NUMBER_ROWS})
    assert got == want, (sorted(got - want, key=str)[:8], sorted(want - got, key=str)[:8])
    rows = len(G2_ROWS) + len(NAME_ROWS) + len(DATE_ROWS) + len(ID_ROWS) + len(NUMBER_ROWS)
    assert rows == len(got) == 218, (rows, len(got))      # 208, and five leaves (1 FFA, 4 team) of each of blocks_strict and blocks_strict_presses
    assert (n["kind ffa"], n["kind team"], n["kind top"], n["kind entry"]) == (5, 12, 7, 10), n
    assert (n["in"], n["out"], n["id"], n["refused"]) == (27, 27, 15, 12), n
    assert (n["name"], n["datetime"], n["id whole"], n["id longer"]) == (5, 4, 8, 8), n
    assert (n["number ffa"], n["number team"]) == (24, 72), n
    assert (n["number whole"], n["number longer"], n["number refused"]) == (16, 16, 80), n


def test_the_short_marker_fits_the_smallest_bound_and_stands_outside_every_grammar():
    """The kinds whose model bound is under len(QSCRUB_TEXT_GONE) are exactly _QSCRUB_SHORT_KINDS; QSCRUB_TEXT_SHORT fits the smallest of their bounds and QSCRUB_TEXT_GONE every other rewritable leaf's bound; neither marker stands inside any grammar."""
    long_len = len(main.QSCRUB_TEXT_GONE)
    bounds = collections.defaultdict(list)
    for mode in MODELS:
        for _p, kind, mx in kind_leaves(mode):
            bounds[kind].append(mx)
    short = {k for k, ms in bounds.items() if any(m is not None and m < long_len for m in ms)}
    assert short == set(main._QSCRUB_SHORT_KINDS), short
    assert len(main.QSCRUB_TEXT_SHORT) <= min(m for k in short for m in bounds[k] if m is not None)
    for mode in MODELS:
        for p, t, mx in model_leaves(MODELS[mode]):
            cls = main._qscrub_path_class(mode, _concrete(p))
            if t is str and mx is not None and (cls in ("b", "c") or (cls in main._QSCRUB_KIND_GRAMMAR
                                                                    and cls not in short)):
                assert long_len <= mx, ("QSCRUB_TEXT_GONE does not fit a rewritable leaf", mode, p, mx)
    for kind, g in main._QSCRUB_KIND_GRAMMAR.items():
        assert g.fullmatch(main.QSCRUB_TEXT_GONE) is None and g.fullmatch(main.QSCRUB_TEXT_SHORT) is None, kind


def test_a_rewritten_region_and_rarity_take_the_short_marker_and_the_readers_still_parse_the_body():
    """A held FFA row whose region and card rarity are rewritten parses in the readers of the Admin list and the digest (_qdig_read_rows) and of triage (_triage_report); the routes themselves run in the PG holders."""
    names = list(TOKENS)
    names[GONE_AT] = OUT_NAME
    body = green("ffa", names)
    body["region"] = OUT_NAME + " 1"
    body["players"][OTHER_AT]["cards"][0]["card_rarity"] = OUT_NAME + " 1"
    f = main._qscrub_form("ffa", json.dumps(body), None, [ROOM], None, {IDS[GONE_AT]})
    out = json.loads(f["body"])
    assert out["region"] == main.QSCRUB_TEXT_SHORT
    assert out["players"][OTHER_AT]["cards"][0]["card_rarity"] == main.QSCRUB_TEXT_SHORT
    view = main._qscrub_view_row(_row("ffa", f["body"], f["note"], main._qscrub_record_text(f)), {IDS[GONE_AT]})
    b = main._qdig_read_rows([view])[0][1]
    assert b["ok"], b.get("why")
    assert main._triage_report(view["payload"], view) is not None
    assert not main._END_STATS_RE.match("1|" + IDS[0] + "|-" * 20)


def test_a_rewritten_lobby_id_is_not_the_rows_lobby():
    """A lobby_id that became QSCRUB_TEXT_GONE no longer equals the row's group_id: the lobby test of Credit answers False."""
    gid = KIND_SAMPLES["uuid"]
    assert main._qapply_same_lobby(types.SimpleNamespace(lobby_id=gid), {"group_id": gid}) is True   # control
    report_with_marker = types.SimpleNamespace(lobby_id=main.QSCRUB_TEXT_GONE)
    assert main._qapply_same_lobby(report_with_marker, {"group_id": gid}) is False


def _name_case(mode, pat):
    seat = _seat_of(mode, pat)
    k, gone = (OTHER_AT, GONE_AT) if seat is None else (seat, (seat + 1) % 4)
    place = _place(mode, pat, k)
    body = green(mode)
    _put(body, place, "Wy" + IDS[gone] + "Qz")
    return body, place, k, gone


@pytest.mark.parametrize("mode,pat", NAME_ROWS, ids=["%s-%s" % (m, _label(p)) for m, p in NAME_ROWS])
def test_another_participants_name_holding_the_deleted_id_becomes_the_marker(mode, pat):
    """A display_name of a participant who stays, holding the deleted id inside, becomes QSCRUB_TEXT_GONE; its id and every other leaf of its entry stay, and the row parses as the readers parse it."""
    body, place, k, gone = _name_case(mode, pat)
    f = main._qscrub_form(mode, json.dumps(body), None, [ROOM], None, {IDS[gone]})
    out = json.loads(f["body"])
    assert _get(out, place) == main.QSCRUB_TEXT_GONE
    entry, before = _get(out, _entry_path(mode, k)), _get(body, _entry_path(mode, k))
    assert entry["steam_id"] == IDS[k]
    assert {key: v for key, v in entry.items() if key != "display_name"} == \
        {key: v for key, v in before.items() if key != "display_name"}
    b = reads(mode, f, {IDS[gone]})
    assert b["ok"], b.get("why")


def _date_text(form, gone):
    return ("2026-11-22 00:00:00." + IDS[gone] + "+00:00") if form == "iso" else ("1700000000." + IDS[gone])


@pytest.mark.parametrize("mode,pat,form", DATE_ROWS, ids=["%s-%s" % (m, x) for m, _p, x in DATE_ROWS])
def test_a_datetime_leaf_holding_the_deleted_id_becomes_null(mode, pat, form):
    """started_at is searched for the deleted id like any string leaf, because the model takes the id as a time's fraction: a stored text holding it becomes null, which the model takes, and the row parses as the readers parse it."""
    body = green(mode)
    _put(body, _concrete(pat), _date_text(form, GONE_AT))
    f = main._qscrub_form(mode, json.dumps(body), None, [ROOM], None, {IDS[GONE_AT]})
    assert _get(json.loads(f["body"]), _concrete(pat)) is None
    b = reads(mode, f, {IDS[GONE_AT]})
    assert b["ok"], b.get("why")


def _id_case(mode, pat, form):
    """(body, place, the deleted participant, the entry the plant stands in or None): the deleted participant's
    own id stands whole in its entry; whole plants it at the path, longer plants "x" + it in another
    participant's id leaf or in the reference."""
    seat = _seat_of(mode, pat)
    if len(pat) == 1:
        gone, k, place = GONE_AT, None, tuple(pat)
    elif seat is None:
        gone, k = GONE_AT, (GONE_AT if form == "whole" else OTHER_AT)
        place = _place(mode, pat, k)
    else:
        k, gone = seat, (seat if form == "whole" else (seat + 1) % 4)
        place = _place(mode, pat, k)
    body = green(mode)
    if form == "longer" and k is not None:      # the references name a participant who stays, whole
        stay = next(j for j in range(4) if j not in (gone, k))
        for f in main._QSCRUB_REF_FIELDS[mode]:
            body[f] = IDS[stay]
    _put(body, place, IDS[gone] if form == "whole" else "x" + IDS[gone])
    return body, place, gone, (None if form == "whole" else k)


# RULING-43-Q9: each row's expected verdict of the strict readers, the same before the walk and after it, is a
# literal column, written per row and never computed from the reader.
G9_EXPECTED = [
    ("ffa", "players.*.steam_id", "whole", "ok"), ("ffa", "players.*.steam_id", "longer", "ok"),
    ("ffa", "winner_steam_id", "whole", "ok"), ("ffa", "winner_steam_id", "longer", "winner"),
    ("ffa", "reported_by_steam_id", "whole", "ok"), ("ffa", "reported_by_steam_id", "longer", "ok"),
    ("team", "t1a.steam_id", "whole", "ok"), ("team", "t1a.steam_id", "longer", "ok"),
    ("team", "t1b.steam_id", "whole", "ok"), ("team", "t1b.steam_id", "longer", "ok"),
    ("team", "t2a.steam_id", "whole", "ok"), ("team", "t2a.steam_id", "longer", "ok"),
    ("team", "t2b.steam_id", "whole", "ok"), ("team", "t2b.steam_id", "longer", "ok"),
    ("team", "reported_by_steam_id", "whole", "ok"), ("team", "reported_by_steam_id", "longer", "reporter"),
]
_G9_GENERATED = {(m, _label(p), x): (m, p, x) for m, p, x in ID_ROWS}
G9_ROWS = [_G9_GENERATED[(m, lb, x)] + (want,) for m, lb, x, want in G9_EXPECTED]


def _verdict(view):
    b = main._qdig_read_rows([view])[0][1]
    return "ok" if b["ok"] else b.get("why")


@pytest.mark.parametrize("mode,pat,form,want", G9_ROWS, ids=["%s-%s-%s" % (m, _label(p), x) for m, p, x, _w in G9_ROWS])
def test_an_id_leaf_that_holds_the_deleted_id_makes_its_entry_or_reference_deleted(mode, pat, form, want):
    """For each of the 8 id paths: the deleted id as the whole value is rewritten by position; a longer value holding it, in another participant's id leaf (5 entry paths) or in a reference (3 paths), makes that entry a recorded slot or that reference its recorded marker.
    The strict readers' verdict, taken before the walk and after it, is the same and is the row's expected one: ok, except at [ffa-winner_steam_id-longer] and [team-reported_by_steam_id-longer], where the planted reference names no participant of the body, so _qdig_read_ffa refuses with the word winner and _qdig_read_sides with the word reporter, before the walk and after it; those two rows hold every other clause (the reference stands in the record's references with its recorded marker; the stored text holds the deleted id nowhere)."""
    assert {(m, lb, x) for m, lb, x, _w in G9_EXPECTED} == set(_G9_GENERATED), "the literal rows are the generated set"
    body, place, gone, k = _id_case(mode, pat, form)
    before = _verdict(main._qscrub_view_row(_row(mode, json.dumps(body)), {IDS[gone]}))
    f = main._qscrub_form(mode, json.dumps(body), None, [ROOM], None, {IDS[gone]})
    out = json.loads(f["body"])
    if form == "whole":
        assert _get(out, place) == main._qscrub_slot_marker(gone + 1)
    elif k is not None:
        assert k + 1 in f["slots"], f["slots"]
        assert _get(out, place) == main._qscrub_slot_marker(k + 1)
        assert _get(out, _entry_path(mode, k) + ("display_name",)) == main.QSCRUB_DELETED_NAME
    else:
        assert place[0] in f["refs"], f["refs"]
        assert _get(out, place) == main._qscrub_ref_marker(main._QSCRUB_REF_FIELDS[mode].index(place[0]) + 1)
    assert IDS[gone] not in f["body"], "the stored text still holds the deleted id"
    after = _verdict(main._qscrub_view_row(_row(mode, f["body"], f["note"], main._qscrub_record_text(f)), {IDS[gone]}))
    assert before == after == want, (before, after, want)


@pytest.mark.parametrize("mode,pat,plant", NUMBER_ROWS, ids=["%s-%s-%s" % (m, _label(p), x) for m, p, x in NUMBER_ROWS])
def test_a_number_leaf_is_refused_the_deleted_id_by_its_bound_or_becomes_its_least_value(mode, pat, plant):
    """Every number leaf of the two models, from model_leaves: the deleted id as the number is refused by the leaf's bound at that path, or stored as null by the intake's rule for a figure outside its bound (what a held row stores is the model's dump), or it is taken (match_duration by a report held before its bound: HELD_BEFORE); a taken leaf holding the id, whole or inside a longer number, becomes the least value the model takes there (_QSCRUB_NUMBER_FLOOR) and the row parses as the readers parse it. A refused row accepts exactly those two outcomes: a value the model clamps or changes is red."""
    place, body = _place(mode, pat, 0), green(mode)
    orig = _get(body, place)
    if plant == "refused":
        _put(body, place, int(IDS[GONE_AT]))
        try:
            dumped = MODELS[mode].model_validate(body).model_dump()
        except ValidationError as e:
            assert [tuple(x["loc"]) for x in e.errors()] == [place], e.errors()
        else:
            kept = _get(dumped, place[:-1]).get(place[-1])         # a key of schemas.KeptReport may be left out
            assert kept is None, ("neither refused nor stored as null", place, kept)
        _put(body, place, orig)
        MODELS[mode].model_validate(body)          # the green control: the unplanted body
        return
    _put(body, place, int(IDS[GONE_AT] if plant == "whole" else IDS[GONE_AT] + "7"))
    f = main._qscrub_form(mode, json.dumps(body), None, [ROOM], None, {IDS[GONE_AT]})
    assert IDS[GONE_AT] not in f["body"], "the stored text still holds the deleted id"
    assert _get(json.loads(f["body"]), place) == (1 if pat[-1] in ("pick_order", "round_number")
                                                  else -1 if pat[-1] in GAME_POINTS_LEAVES else 0)
    b = reads(mode, f, {IDS[GONE_AT]})
    assert b["ok"], b.get("why")


def _floor_rows():
    return [(m, p) for m in MODELS for p in number_leaves(m) if main._qscrub_number_floor(m, _concrete(p)) is not None]


def _field_at(model, path):
    """The model field that holds the leaf of a path pattern."""
    field = None
    for s in path:
        if s == "*":
            continue
        field = model.model_fields[s]
        ann = _unwrap(field.annotation)
        while typing.get_origin(ann) is list:
            ann = _unwrap(typing.get_args(ann)[0])
        model = ann if isinstance(ann, type) and issubclass(ann, BaseModel) else None
    return field


@pytest.mark.parametrize("mode", ["ffa", "team"])
def test_every_number_leaf_that_takes_the_deleted_id_has_a_floor_row(mode):
    """From model_leaves (24 FFA and 72 team number leaf paths): a leaf whose model takes the deleted id as its number (number_takes: the reader of a held body takes it, a leaf of HELD_BEFORE among them) has exactly one row of _QSCRUB_NUMBER_FLOOR; a leaf that refuses it has none. A new number field without an upper bound fails here until it has its row."""
    taken = refused = 0
    for p in number_leaves(mode):
        place = _concrete(p)
        rows = [v for pat, v in main._QSCRUB_NUMBER_FLOOR[mode]
                if len(pat) == len(place) and all(main._qscrub_seg(a, s) for a, s in zip(pat, place))]
        if number_takes(mode, p):
            taken += 1
            assert len(rows) == 1, ("a number leaf that takes the deleted id needs exactly one floor row", p, rows)
        else:
            refused += 1
            assert rows == [], ("a floor row for a leaf that refuses the deleted id", p)
    assert (taken, refused) == {"ffa": (3, 21), "team": (13, 59)}[mode], (taken, refused)


@pytest.mark.parametrize("mode", ["ffa", "team"])
def test_a_report_held_before_a_leafs_bound_loses_the_deleted_id_there(mode):
    """The deleted id, whole and inside a longer number, put into a STORED body at each leaf of HELD_BEFORE, past
    the model: today's model would not have stored it. The pass's form of the row holds 0 there and the id
    nowhere, and the row parses as the readers parse it."""
    gone = IDS[GONE_AT]
    for pat in HELD_BEFORE:
        assert pat in number_leaves(mode), ("no number leaf of the model", pat)
        assert not _model_stores_number(mode, pat), ("today's model stores it: HELD_BEFORE is not needed", pat)
        place = _place(mode, pat, 0)
        for sent in (gone, gone + "7"):
            body = green(mode)
            _put(body, place, int(sent))
            f = main._qscrub_form(mode, json.dumps(body), None, [ROOM], None, {gone})
            assert gone not in f["body"], ("the stored text still holds the deleted id", pat)
            assert _get(json.loads(f["body"]), place) == 0, (pat, _get(json.loads(f["body"]), place))
            b = reads(mode, f, {gone})
            assert b["ok"], b.get("why")


@pytest.mark.parametrize("mode", ["ffa", "team"])
def test_the_held_before_check_turns_red_without_the_floor_row(mode, monkeypatch):
    """The planted change of the check above, on a copy put in place by monkeypatch: the rows of HELD_BEFORE
    out of _QSCRUB_NUMBER_FLOOR. The check passes on the tree first (the control), then fails with its own words."""
    check = test_a_report_held_before_a_leafs_bound_loses_the_deleted_id_there
    check(mode)
    rows = [r for r in main._QSCRUB_NUMBER_FLOOR[mode] if r[0] not in HELD_BEFORE]
    assert len(rows) == len(main._QSCRUB_NUMBER_FLOOR[mode]) - len(HELD_BEFORE), "the planted change took no row out"
    monkeypatch.setitem(main._QSCRUB_NUMBER_FLOOR, mode, rows)
    with pytest.raises(AssertionError) as e:
        check(mode)
    assert "the stored text still holds the deleted id" in str(e.value), str(e.value)[:600]


# -- JOIN-1: the fold's telemetry and 2v2 text leaves -------------------------------------------------

TEXT_LEAF_NAMES = ("kill_timeline", "death_times", "point_timeline", "point_times")
TEXT_ROWS = [(m, p, form) for m in MODELS for p, t, _x in model_leaves(MODELS[m])
             if t is str and p[-1] in TEXT_LEAF_NAMES for form in ("whole", "entry")]


@pytest.mark.parametrize("mode,pat,form", TEXT_ROWS, ids=["%s-%s-%s" % (m, _label(p), x) for m, p, x in TEXT_ROWS])
def test_join1_a_text_leaf_holding_the_deleted_id_whole_or_as_one_entry_keeps_no_id_and_validates_strictly(
        mode, pat, form):
    """JOIN-1: the four text leaves kill_timeline, death_times, point_timeline and point_times, wherever the
    two models hold them (13 paths: FFA 3, team 10), with the deleted id planted as the whole value and as one
    entry among others ("12.4,<id>,47.0", a timeline's own form). The planted body is one the model takes
    strictly, so a held row can store it; after the rewrite the stored text holds no id, the leaf holds
    QSCRUB_TEXT_GONE, and the rewritten body validates strictly with the same model (_qdig_strict_model
    through _qscrub_model_of, as the readers validate it) and reads as the readers read it."""
    assert {p[-1] for _m, p, _f in TEXT_ROWS} == set(TEXT_LEAF_NAMES) and len(TEXT_ROWS) == 26, len(TEXT_ROWS)
    k = None if mode == "ffa" else _owner_index(mode, _place(mode, pat, 0))
    gone = GONE_AT if k is None else k                  # a team seat's own leaf: that seat's player is deleted
    place, gid = _place(mode, pat, gone), IDS[gone]
    body = green(mode)
    _put(body, place, gid if form == "whole" else "12.4,%s,47.0" % gid)
    main._qdig_strict_model(MODELS[mode], body)          # the plant is a stored form: the model takes it strictly
    f = main._qscrub_form(mode, json.dumps(body), None, [ROOM], None, {gid})
    assert gid not in f["body"], "the stored text still holds the deleted id"
    after = json.loads(f["body"])
    assert _get(after, place) == main.QSCRUB_TEXT_GONE, (place, _get(after, place))
    main._qscrub_model_of(MODELS[mode], after, {"mode": mode, "_qscrub_gone": f["gone"]}, main._qdig_strict_model)
    b = reads(mode, f, {gid})
    assert b["ok"], b.get("why")


def _number_takes_by_validation(mode, pat):
    """m3 of JOIN-1: number_takes as it read before JOIN-1 ("the model validates the body")."""
    body = green(mode)
    _put(body, _place(mode, pat, 0), int(IDS[GONE_AT]))
    try:
        MODELS[mode].model_validate(body)
        return True
    except ValidationError:
        return False


def _ffa_report_with_unbounded_kills():
    """m2 of JOIN-1: a copy of FfaMatchReport whose entries' telemetry holds kills without its bound and
    without NotRecordedWhenInvalid; the real models are not touched."""
    from pydantic import Field

    class Tele(schemas.TeamPlayerTelemetry):
        kills: int | None = None

    class Entry(schemas.FfaPlayerEntry):
        telemetry: Tele | None = None

    class Report(schemas.FfaMatchReport):
        players: list[Entry] = Field(..., min_length=2, max_length=10)

    return Report


@pytest.mark.parametrize("mutant", ["m1a", "m1b", "m2", "m3", "m4"])
def test_join1_each_mutant_turns_its_named_check_red_on_a_copy(mutant, monkeypatch):
    """JOIN-1's five mutants, each on a copy put in place by monkeypatch and taken away after the node: m1a
    kills out of _QSCRUB_TELEMETRY_NUM (one team census row set); m1b the team row of point_timeline and
    point_times dropped; m2 the FFA entry telemetry's kills without its bound (a model copy); m3
    number_takes back to "the model validates the body"; m4 death_times out of _QSCRUB_TELEMETRY_TEXT. The
    named check passes on the tree first (the control), then fails on the mutant with the named assertion."""
    census = test_census_classes_every_model_leaf_and_names_no_leaf_the_model_lacks
    strings = test_every_string_leaf_of_the_held_models_has_a_class_that_agrees_with_its_type
    floors = test_every_number_leaf_that_takes_the_deleted_id_has_a_floor_row
    num, txt = main._QSCRUB_TELEMETRY_NUM, main._QSCRUB_TELEMETRY_TEXT
    check, mode, want = {
        "m1a": (census, "team", ("model leaves the census does not class", "('t1a_telemetry', 'kills')")),
        "m1b": (census, "team", ("model leaves the census does not class", "('point_timeline',)")),
        "m2": (floors, "ffa", ("needs exactly one floor row", "('players', '*', 'telemetry', 'kills')")),
        "m3": (floors, "team", ("needs exactly one floor row", "('t1a_fps',)")),
        "m4": (strings, "team", ("a model leaf without a row", "('t1a_telemetry', 'death_times')")),
    }[mutant]
    check(mode)                                          # the control: green on the tree
    if mutant in ("m1a", "m1b", "m4"):
        swap = {"m1a": (num, num - {"kills"}), "m4": (txt, txt - {"death_times"})}.get(mutant)
        rows = []
        for pat, cls in main._QSCRUB_LEAF_CLASS[mode]:
            if mutant == "m1b" and frozenset({"point_timeline", "point_times"}) in pat:
                continue
            if swap is not None:
                pat = tuple(swap[1] if s is swap[0] else s for s in pat)
            rows.append((pat, cls))
        assert rows != list(main._QSCRUB_LEAF_CLASS[mode]), "the mutant changed nothing"
        monkeypatch.setitem(main._QSCRUB_LEAF_CLASS, mode, rows)
    elif mutant == "m2":
        monkeypatch.setitem(MODELS, "ffa", _ffa_report_with_unbounded_kills())
    else:
        monkeypatch.setitem(globals(), "number_takes", _number_takes_by_validation)
    with pytest.raises(AssertionError) as e:
        check(mode)
    assert all(w in str(e.value) for w in want), str(e.value)[:600]


@pytest.mark.parametrize("mode,pat", _floor_rows(), ids=["%s-%s" % (m, _label(p)) for m, p in _floor_rows()])
def test_the_model_takes_each_floor_rows_value_at_its_leaves(mode, pat):
    """For each of the 16 number leaf paths a row of _QSCRUB_NUMBER_FLOOR matches, the body with the row's value at that leaf validates."""
    assert len(_floor_rows()) == 16
    body = green(mode)
    _put(body, _place(mode, pat, 0), main._qscrub_number_floor(mode, _concrete(pat)))
    MODELS[mode].model_validate(body)


@pytest.mark.parametrize("mode,pat", _floor_rows(), ids=["%s-%s" % (m, _label(p)) for m, p in _floor_rows()])
def test_each_floor_rows_value_is_its_leafs_lower_bound_read_from_the_model(mode, pat):
    """For the same 16 paths, the row's value equals the lower bound of the model's field as read from its metadata (ge, or gt plus one), not typed a second time. The two game-points leaves have no lower bound: their row is -1, which the game-points helper stores as NULL."""
    field = _field_at(MODELS[mode], pat)
    lows = [m.ge for m in field.metadata if getattr(m, "ge", None) is not None]
    lows += [m.gt + 1 for m in field.metadata if getattr(m, "gt", None) is not None]
    if pat[-1] in GAME_POINTS_LEAVES:
        assert lows == [] and field.metadata == [], ("a game-points leaf has no bound", mode, pat, field.metadata)
        assert main._qscrub_number_floor(mode, _concrete(pat)) == -1
        assert main._game_points_or_none(-1, 0, 0, "floor") is None
        return
    assert len(lows) == 1, ("the field's lower bound is not read from its metadata", mode, pat, field.metadata)
    assert main._qscrub_number_floor(mode, _concrete(pat)) == lows[0]


def _n6b_base(mode):
    """N6B-MEASURE.txt's body: built from the model, participant k with IDS[k]; B (participant 1) carries a name
    that holds A's (participant 0's) id; the references name participant 3, who stays."""
    names = ["Wya", "Wyb" + IDS[0] + "Qz", "Wyc", "Wyd"]
    body = green(mode, names)
    for f in main._QSCRUB_REF_FIELDS[mode]:
        body[f] = IDS[3]
    return body, names[1]


def _n6b_places(mode, base):
    kinds = set(main._QSCRUB_KIND_GRAMMAR)
    third = _entry_path(mode, 2) + ("display_name",)
    places = [("note", None)]
    places += [("c:" + _label(p), p) for p, _v in leaf_items(base) if main._qscrub_path_class(mode, p) == "c"]
    places += [("kind:" + _label(p), p) for p, _v in leaf_items(base) if main._qscrub_path_class(mode, p) in kinds]
    places += [("third:" + _label(third), third), ("room", ("photon_room_id",))]
    return places


ORDERS = {"A-then-B": lambda a, b: [{a}, {a, b}], "B-then-A": lambda a, b: [{b}, {a, b}]}
N6B_ROWS = [(m, o, label) for m in ("ffa", "team") for o in ORDERS for label, _p in _n6b_places(m, _n6b_base(m)[0])]


def _n6b_case(mode, label):
    base, bname = _n6b_base(mode)
    path = dict(_n6b_places(mode, base))[label]
    note = "n"
    if path is None:
        note = bname
    else:
        _put(base, path, bname)
    return json.dumps(base), note, bname


@pytest.mark.parametrize("mode,order,label", N6B_ROWS, ids=["%s-%s-%s" % r for r in N6B_ROWS])
def test_a_staying_participants_name_holding_a_deleted_id_is_left_nowhere_but_the_room_after_both_walks(mode, order, label):
    """B's name holds A's id. B's whole name is planted in turn in the note, each (c) leaf, each kind leaf, a third participant's name leaf and the room's leaf; A and B are deleted in either order. After both walks no stored leaf and no note holds B's name, except the room's stored leaf in the room rows."""
    assert len(N6B_ROWS) == 230 and sum(r[0] == "ffa" for r in N6B_ROWS) == 120, len(N6B_ROWS)  # JOIN-1 class 1: 194 + 2 orders x 18 (c) leaves = 230; ffa 104 + 2 x 8 = 120
    src, note, bname = _n6b_case(mode, label)
    out_body, out_note, _rec = _walk_steps(mode, src, note, ORDERS[order](IDS[0], IDS[1]))
    kept = [p for p, v in leaf_items(json.loads(out_body)) if type(v) is str and bname.casefold() in v.casefold()]
    if type(out_note) is str and bname.casefold() in out_note.casefold():
        kept.append("note")
    assert kept == ([("photon_room_id",)] if label == "room" else []), kept


def _g12_case(mode):
    base, _bname = _n6b_base(mode)
    cpath = next(p for p, _v in leaf_items(base) if main._qscrub_path_class(mode, p) == "c")
    _put(base, cpath, "see " + main.QSCRUB_TEXT_GONE + " here")
    return json.dumps(base), "a note: " + main.QSCRUB_TEXT_GONE + " stays?"


@pytest.mark.parametrize("mode", ["ffa", "team"])
def test_a_walk_takes_no_token_from_a_stored_marker(mode):
    """A (c) leaf and the note hold QSCRUB_TEXT_GONE inside a longer text; B's name holds A's id. A then B, B then A and both together store the same bytes and the same record. After both walks A's id leaf holds the literal "[deleted participant 1]" and B's "[deleted participant 2]": two entries of one row, two texts (RULING-43-FIX-B-ROWS M5 (c))."""
    src, note = _g12_case(mode)
    a, b = IDS[0], IDS[1]
    together = _walk_steps(mode, src, note, [{a, b}])
    a_then_b = _walk_steps(mode, src, note, ORDERS["A-then-B"](a, b))
    b_then_a = _walk_steps(mode, src, note, ORDERS["B-then-A"](a, b))
    assert a_then_b == together and b_then_a == together, (together, a_then_b, b_then_a)
    stored = json.loads(together[0])
    ids = [_get(stored, _entry_path(mode, k) + ("steam_id",)) for k in (0, 1)]
    assert ids == ["[deleted participant 1]", "[deleted participant 2]"] and ids[0] != ids[1], ids


LONGER_ROWS = [(m, p) for m, p, x in ID_ROWS if x == "longer"]


def _g13_steps(sid, longer):
    return {"id-first": [{sid}, {sid, longer}], "longer-first": [{longer}, {sid, longer}], "together": [{sid, longer}]}


@pytest.mark.parametrize("mode,pat", LONGER_ROWS, ids=["%s-%s" % (m, _label(p)) for m, p in LONGER_ROWS])
def test_an_entry_or_reference_holding_a_deleted_id_ends_the_same_in_every_order(mode, pat):
    """One entry holds the deleted id whole, another id leaf (or a reference) holds it inside a longer value: the deleted id first, the longer value first, and both together store the same bytes and the same record."""
    body, place, gone, k = _id_case(mode, pat, "longer")
    src, sid = json.dumps(body), IDS[gone]
    ends = {name: _walk_steps(mode, src, None, steps) for name, steps in _g13_steps(sid, "x" + sid).items()}
    assert ends["id-first"] == ends["together"] and ends["longer-first"] == ends["together"], ends
    alone = main._qscrub_form(mode, src, None, [ROOM], None, {sid})
    if k is not None:
        assert k + 1 in alone["slots"], alone["slots"]
    else:
        assert place[0] in alone["refs"], alone["refs"]


def _pass_steps(mode, src, note, room, steps):
    """The stored (body, note, record) after one walk per element of `steps`, each called as the pass calls the
    form (_qscrub_rewrite_row: the row's room column and the body's room leaf)."""
    body, rec = src, None
    for hits in steps:
        f = main._qscrub_form(mode, body, note, [room, json.loads(body).get("photon_room_id")], rec, hits)
        if f["new"] or f["changed"]:
            body, note, rec = f["body"], f["note"], main._qscrub_record_text(f)
    return body, note, rec


@pytest.mark.parametrize("mode,order", [(m, o) for m in ("ffa", "team") for o in ORDERS])
def test_a_room_text_naming_a_deleted_participant_stays_stored_and_is_hidden_in_every_view(mode, order):
    """The measured room row: after both walks the body's photon_room_id and the room column still hold B's name, and the view of the row shows QSCRUB_ROOM_HIDDEN in both."""
    base, bname = _n6b_base(mode)
    base["photon_room_id"] = bname
    hits = ORDERS[order](IDS[0], IDS[1])
    out_body, out_note, rec = _pass_steps(mode, json.dumps(base), "n", bname, hits)
    assert json.loads(out_body)["photon_room_id"] == bname, "the body's stored room leaf is not rewritten"
    set_part = re.search(r"\bSET\b(.*)\bWHERE\b", main._QSCRUB_SQL_WRITE, re.S).group(1)
    assert set(re.findall(r"(\w+)\s*=", set_part)) == {"payload", "review_note", "scrub_record"}, set_part
    view = main._qscrub_view_row(_row(mode, out_body, out_note, rec, room=bname), hits[-1])
    assert json.loads(view["payload"])["photon_room_id"] == main.QSCRUB_ROOM_HIDDEN
    assert main._qscrub_room_out(view, view["photon_room_id"]) == main.QSCRUB_ROOM_HIDDEN


G19_TEXTS = {"QSCRUB_DELETED_NAME": main.QSCRUB_DELETED_NAME, "QSCRUB_TEXT_GONE": main.QSCRUB_TEXT_GONE,
             "QSCRUB_TEXT_SHORT": main.QSCRUB_TEXT_SHORT, "slot": main._qscrub_slot_marker(1),
             "ref": main._qscrub_ref_marker(1)}
G19_WRITTEN = {"name": set(), "id": {"slot"}, "ref": {"slot", "ref"}}   # what the (a) branch writes at the leaf
G19_PLANTS = {"marker": lambda m: m, "case": lambda m: m.swapcase(), "blank": lambda m: m + " ",
              "more": lambda m: m + "x"}


def _g19_leaf(mode, kind):
    """(concrete path, model bound) of a kind's leaf: a new entry's name or id (participant 1), or a reference."""
    if kind == "ref":
        f = main._QSCRUB_REF_FIELDS[mode][0]
        return (f,), _max_length(MODELS[mode].model_fields[f])
    entry = _entry_path(mode, 1)
    model = schemas.FfaPlayerEntry if mode == "ffa" else _unwrap(MODELS[mode].model_fields[SEATS[1]].annotation)
    leaf = "display_name" if kind == "name" else "steam_id"
    return entry + (leaf,), _max_length(model.model_fields[leaf])


def _g19_texts(mode, kind):
    _path, bound = _g19_leaf(mode, kind)
    return [t for t, v in G19_TEXTS.items() if (bound is not None and len(v) <= bound) or t in G19_WRITTEN[kind]]


G19_ROWS = [(m, k, t, p) for m in ("ffa", "team") for k in ("name", "id", "ref") for t in _g19_texts(m, k)
            for p in G19_PLANTS]
G19_CANNOT = [(m, k, t) for m in ("ffa", "team") for k in ("name", "id", "ref") for t in G19_TEXTS
              if t not in _g19_texts(m, k)]


def _g19_case(mode, kind, text, plant):
    """(body text, note, the (c) leaf's path, the longer text): the marker (or its near miss) stands at the
    kind's leaf; the note and one (c) leaf with room hold a longer text that contains it."""
    value = G19_PLANTS[plant](G19_TEXTS[text])
    body = green(mode)
    path, _bound = _g19_leaf(mode, kind)
    _put(body, path, value)
    longer = "seen " + value + " here"
    cpath = next(_place(mode, p, 0) for p, t, mx in model_leaves(MODELS[mode])
                 if t is str and main._qscrub_path_class(mode, _concrete(p)) == "c" and (mx is None or mx >= len(longer)))
    _put(body, cpath, longer)
    return json.dumps(body), longer, cpath, longer


def _a_branch():
    """The (a) branch of _qscrub_form's walk (its If node) and the function's tree."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(main._qscrub_form)))
    for node in ast.walk(tree):
        if isinstance(node, ast.If) and ast.unparse(node.test) == "cls == 'a'":
            return node, tree
    raise AssertionError("the (a) branch was not found")


G19_ALL = G19_ROWS + [(m, k, t, "cannot") for m, k, t in G19_CANNOT]


@pytest.mark.parametrize("mode,kind,text,plant", G19_ALL, ids=["%s-%s-%s-%s" % r for r in G19_ALL])
def test_a_stored_marker_gives_no_token_and_its_near_miss_does(mode, kind, text, plant):
    """A marker text stands as the stored value of a new entry's name leaf, a new entry's id leaf or a new reference, in a walk with hits None and the record unread (every entry new: _qscrub_form's `every = hits is None` and its `new = {...}` that reads `every or _qscrub_holds(e["steam_id"], hit_toks)`; every unlisted reference new: the reference loop's `elif v not in entry_vals and (every or _qscrub_holds(v, hit_toks))`); the note and one (c) leaf with room hold a longer text that contains the same marker. After the walk both are unchanged letter for letter. Controls: the same plant with the marker in another letter case, with a blank at its end, or with one more character ends with both rewritten."""
    assert [(m, k) for m, k, _t, p in G19_ROWS if p == "marker"].count(("ffa", "name")) == 5
    assert len(G19_ROWS) == 96 and len(G19_CANNOT) == 6, (len(G19_ROWS), len(G19_CANNOT))
    if plant == "cannot":
        _assert_no_walk_reaches(mode, kind, text)
        return
    src, note, cpath, longer = _g19_case(mode, kind, text, plant)
    f = main._qscrub_form(mode, src, note, [ROOM], None, None)
    leaf = _get(json.loads(f["body"]), cpath)
    if plant == "marker":
        assert (leaf, f["note"]) == (longer, longer), "a stored marker gave a token"
    else:
        assert (leaf, f["note"]) == (main.QSCRUB_TEXT_GONE, main.QSCRUB_TEXT_GONE), "a near miss of a marker gave no token"


def _assert_no_walk_reaches(mode, kind, text):
    """G19's six asserted rows: QSCRUB_TEXT_GONE and the reference marker in an entry's id leaf, QSCRUB_TEXT_GONE
    in a reference: longer than the model's bound, and the (a) branch writes only slot and reference markers
    (_qscrub_form's walk, its `if cls == "a":` branch) and the reference marker only at a top-level reference (that
    branch's `if len(path) == 1: return ref_mark.get(path[0], node)`)."""
    _path, bound = _g19_leaf(mode, kind)
    assert kind in ("id", "ref") and len(G19_TEXTS[text]) > bound, (kind, text, bound)
    branch, tree = _a_branch()
    calls = {ast.unparse(c.func) for c in ast.walk(branch) if isinstance(c, ast.Call)}
    assert calls <= {"ref_mark.get", "_qscrub_slot_marker", "len", "id"}, calls
    marks = {ast.unparse(a.value.func) for a in ast.walk(tree) if isinstance(a, ast.Assign)
             and any(ast.unparse(t).startswith("ref_mark[") for t in a.targets)}
    assert marks == {"_qscrub_ref_marker", "_qscrub_slot_marker"}, marks
    top = [s for s in branch.body if isinstance(s, ast.If) and ast.unparse(s.test) == "len(path) == 1"]
    assert len(top) == 1 and "ref_mark.get" in ast.unparse(top[0])
    rest = [ast.unparse(s) for s in branch.body if s is not top[0]]
    assert not any("ref_mark" in s for s in rest), "the reference marker is written below the top level"


def test_the_walks_token_lists_are_made_at_one_line_that_calls_the_exclusion():
    """The census row over _qscrub_form's own span (inspect.getsource): the token lists toks and id_toks are made at exactly one line; that line calls _qscrub_is_own_text; every _qscrub_holds call of the span reads toks or id_toks, except N6d's two id tests, which read hit_toks (the ledger's hits, never a stored value)."""
    src = textwrap.dedent(inspect.getsource(main._qscrub_form))
    made = [ln for ln in src.splitlines() if re.match(r"\s*(?:toks|id_toks)(?:\s*,\s*(?:toks|id_toks))*\s*=[^=]", ln)]
    assert len(made) == 1, made
    assert "_qscrub_is_own_text(" in made[0], made[0]
    args = [ast.unparse(c.args[1]) for c in ast.walk(ast.parse(src)) if isinstance(c, ast.Call)
            and ast.unparse(c.func) == "_qscrub_holds"]
    names = [{n.id for n in ast.walk(ast.parse(a)) if isinstance(n, ast.Name)} - {"cls", "node", "_qscrub_kind_keeps"}
             for a in args]
    assert all(n and n <= {"toks", "id_toks"} for n in names if n != {"hit_toks"}), args
    assert sum(n == {"hit_toks"} for n in names) == 2, args


G21_VALUES = {"n1": lambda w: w(1), "n9": lambda w: w(9), "n10": lambda w: w(10),
              "above": lambda w: w(main.QSCRUB_MARKER_ABOVE), "above1": lambda w: w(main.QSCRUB_MARKER_ABOVE + 1),
              "n17": lambda w: w(10 ** 16 + 43)}
G21_MISSES = {"lead0": "01", "zero": "0", "minus": "-1", "plus": "+1", "nonascii": "١"}
G21_WRITERS = {"slot": main._qscrub_slot_marker, "ref": main._qscrub_ref_marker}


def _g21_value(writer, label):
    if label in G21_VALUES:
        return G21_VALUES[label](writer)
    head, _one, tail = writer(1).partition("1")
    return writer(1) + "x" if label == "longer" else head + G21_MISSES[label] + tail


G21_ROWS = [(w, v, v in G21_VALUES) for w in G21_WRITERS for v in list(G21_VALUES) + list(G21_MISSES) + ["longer"]]


@pytest.mark.parametrize("writer,label,want", G21_ROWS, ids=["%s-%s" % (w, v) for w, v, _x in G21_ROWS])
def test_a_numbered_text_is_judged_through_its_writer(writer, label, want):
    """A value is a numbered marker when a whole number n of 1 or more exists for which the writer returns it letter for letter."""
    assert len(G21_ROWS) == 24
    w = G21_WRITERS[writer]
    value = _g21_value(w, label)
    assert main._qscrub_numbered(value, w) is want, value
    assert main._qscrub_is_own_text(value) is want, value


def _traced(mode, src, note, steps, rooms=None):
    """[(body, note, body after, note after)] of each walk that changed the row (as _walk_steps feeds them)."""
    body, rec, out = src, None, []
    for hits in steps:
        f = main._qscrub_form(mode, body, note, list(rooms or [ROOM]), rec, hits)
        if f["new"] or f["changed"]:
            out.append((body, note, f["body"], f["note"]))
            body, note, rec = f["body"], f["note"], main._qscrub_record_text(f)
    return out


@functools.lru_cache(maxsize=1)
def _generated_walks():
    """Every walk of the generated run of G2, G7-G14 and G19, as _traced gives it."""
    walks = []
    for row in G2_ROWS:
        if row[7] != "refused":
            body, _v, _n = _kind_case(row)
            walks += _traced(row[0], json.dumps(body), None, [{IDS[row[5]]}])
    for mode, pat in NAME_ROWS:
        body, _p, _k, gone = _name_case(mode, pat)
        walks += _traced(mode, json.dumps(body), None, [{IDS[gone]}])
    for mode, pat, form in DATE_ROWS:
        body = green(mode)
        _put(body, _concrete(pat), _date_text(form, GONE_AT))
        walks += _traced(mode, json.dumps(body), None, [{IDS[GONE_AT]}])
    for mode, pat, form in ID_ROWS:
        body, _p, gone, _k = _id_case(mode, pat, form)
        walks += _traced(mode, json.dumps(body), None, [{IDS[gone]}])
        if form == "longer":
            for steps in _g13_steps(IDS[gone], "x" + IDS[gone]).values():
                walks += _traced(mode, json.dumps(body), None, steps)
    for mode, pat, plant in NUMBER_ROWS:
        if plant != "refused":
            body = green(mode)
            _put(body, _place(mode, pat, 0), int(IDS[GONE_AT] if plant == "whole" else IDS[GONE_AT] + "7"))
            walks += _traced(mode, json.dumps(body), None, [{IDS[GONE_AT]}])
    for mode, order, label in N6B_ROWS:
        src, note, _b = _n6b_case(mode, label)
        walks += _traced(mode, src, note, ORDERS[order](IDS[0], IDS[1]))
    for mode in ("ffa", "team"):
        src, note = _g12_case(mode)
        for steps in ([{IDS[0], IDS[1]}], ORDERS["A-then-B"](IDS[0], IDS[1]), ORDERS["B-then-A"](IDS[0], IDS[1])):
            walks += _traced(mode, src, note, steps)
        base, bname = _n6b_base(mode)
        base["photon_room_id"] = bname
        for order in ORDERS:
            walks += _traced(mode, json.dumps(base), "n", ORDERS[order](IDS[0], IDS[1]), [bname, bname])
    for mode, kind, text, plant in G19_ROWS:
        src, note, _c, _l = _g19_case(mode, kind, text, plant)
        walks += _traced(mode, src, note, [None])
    return tuple(walks)


def _written(walks):
    """Every string a walk wrote: a leaf of a stored body whose value changed, or a changed note."""
    out = []
    for body, note, body2, note2 in walks:
        b1 = dict(leaf_items(json.loads(body)))
        for path, v in leaf_items(json.loads(body2)):
            if type(v) is str and b1.get(path) != v:
                out.append(v)
        if type(note2) is str and note2 != note:
            out.append(note2)
    return out


@pytest.mark.parametrize("side", ["a", "b"])
def test_every_text_a_walk_stores_is_one_of_the_five_and_each_of_the_five_is_stored(side):
    """The census of the texts the walk writes, over the generated run of G2, G7-G14 and G19: (a) every string leaf of a stored body (json.loads) or a note that a walk changed is a text _qscrub_is_own_text accepts; (b) QSCRUB_DELETED_NAME, QSCRUB_TEXT_GONE, QSCRUB_TEXT_SHORT and each numbered writer (for at least one number) are each stored by some walk of the run."""
    written = _written(_generated_walks())
    assert written
    if side == "a":
        outside = sorted({v for v in written if not main._qscrub_is_own_text(v)})
        assert outside == [], ("a walk stored a text outside the five", outside[:5])
    else:
        stored = set(written)
        for t in (main.QSCRUB_DELETED_NAME, main.QSCRUB_TEXT_GONE, main.QSCRUB_TEXT_SHORT):
            assert t in stored, t
        for w in (main._qscrub_slot_marker, main._qscrub_ref_marker):
            assert any(main._qscrub_numbered(v, w) for v in stored), w.__name__


def test_the_two_marker_writers_give_their_literal_texts_and_one_text_per_number():
    """RULING-43-FIX-B-ROWS M5 (b): the slot and the reference writer pinned once by their literal texts, read
    nowhere from the writers themselves: slot 1 and 2, reference 1 and 2; and for each writer, ten numbers give ten
    different texts."""
    assert [main._qscrub_slot_marker(k) for k in (1, 2)] == ["[deleted participant 1]", "[deleted participant 2]"]
    assert [main._qscrub_ref_marker(n) for n in (1, 2)] == ["[deleted reference 1]", "[deleted reference 2]"]
    for writer in (main._qscrub_slot_marker, main._qscrub_ref_marker):
        assert len({writer(k) for k in range(1, 11)}) == 10, writer.__name__


# -- a report that comes behind a deletion: _quarantine_kept_text and _quarantine_same_report ------------------------

LATE_SEAT, LATE_NEW_ID, ROW_KEY = 2, "deleted_0a1b2c3d", "photon_room_id"


def _late(mode, sent, seat=LATE_SEAT):
    """(the report as the renaming leaves it, what _report_as_sent notes of it) for a body that names IDS[seat]."""
    now = json.loads(json.dumps(sent))
    entry = now["players"][seat] if mode == "ffa" else now[SEATS[seat]]
    assert entry["steam_id"] == IDS[seat], "premise"
    entry["steam_id"], entry["display_name"] = LATE_NEW_ID, main.QSCRUB_DELETED_NAME
    for f in main._QSCRUB_REF_FIELDS[mode]:
        now[f] = LATE_NEW_ID if now.get(f) == IDS[seat] else now.get(f)
    return now, (json.dumps(sent), frozenset({IDS[seat]}))


def _named_body(mode, name, card):
    """A report in which the seat LATE_SEAT is called `name` and seat 0, another player, picked `card`."""
    seats = [{"steam_id": IDS[k], "display_name": name if k == LATE_SEAT else TOKENS[k],
              "cards": [{"card_name": card, "pick_order": 1, "round_number": 1}] if k == 0 else []} for k in range(4)]
    body = {ROW_KEY: ROOM, "reported_by_steam_id": IDS[0], "hmac_signature": "0123456789abcdef" * 4}
    if mode == "ffa":
        return dict(body, winner_steam_id=IDS[0], players=[dict(p, slot=k) for k, p in enumerate(seats)])
    return dict(body, **dict(zip(SEATS, seats)))


def _walked(mode, body):
    return main._qscrub_form(mode, json.dumps(body), None, [ROOM], None, {IDS[LATE_SEAT]})["body"]


@pytest.mark.parametrize("mode,seat", [("ffa", 0), ("ffa", 2), ("team", 2), ("team", 3)])
def test_a_late_report_is_kept_without_any_text_that_quotes_the_deleted_account(mode, seat):
    """Every text leaf of the model that the deleted player's texts were planted in, and a name of another player that
    holds the old id: the kept text has neither the old id nor the old name. The room, every id, the signature and the
    renamed seat are as the report has them, and the walk finds nothing to rewrite in what was kept."""
    sent = json.loads(plant(mode, seat)[0])
    other = sent["players"][1] if mode == "ffa" else sent[SEATS[1]]
    other["display_name"] = "x%s" % IDS[seat]
    now, as_sent = _late(mode, sent, seat)
    kept = main._quarantine_kept_text(mode, json.dumps(now), as_sent)
    assert not [t for t in (IDS[seat], TOKENS[seat]) if t.casefold() in kept.casefold()], "a quote is kept"
    kept = json.loads(kept)
    assert keys_of(kept) == keys_of(now)
    was = dict(leaf_items(now))
    for path, v in leaf_items(kept):
        if main._qscrub_path_class(mode, path) in ("a", "room", "sig"):
            assert v == was[path], path
        elif path[-1] == "display_name":
            assert v == (main.QSCRUB_TEXT_GONE if IDS[seat] in was[path] else was[path]), path
        elif v != was[path]:
            assert IDS[seat] in str(was[path]) or TOKENS[seat] in str(was[path]), ("a text without a quote changed", path)
    again = main._qscrub_form(mode, json.dumps(kept), None, [ROOM], None, set())
    assert again["changed"] is False and again["new"] is False


@pytest.mark.parametrize("mode", ["ffa", "team"])
def test_a_report_without_a_quote_or_without_a_deletion_is_kept_letter_for_letter(mode):
    """No renamed seat, whatever the texts say; and a renamed seat whose old name and id no other text holds."""
    quoting = json.dumps(_named_body(mode, "Poison", "Poison"))
    assert main._quarantine_kept_text(mode, quoting, None) is quoting
    now, as_sent = _late(mode, _named_body(mode, "Poison", "Buckshot"))
    text = json.dumps(now)
    assert main._quarantine_kept_text(mode, text, as_sent) is text


QUOTE_ROWS = [("Poison", "Poison", "Poison+"), ("ann", "Cannon", "Cannoneer"),
              ("Poison", IDS[LATE_SEAT], IDS[LATE_SEAT] + "+")]


@pytest.mark.parametrize("mode", ["ffa", "team"])
@pytest.mark.parametrize("name,card,other", QUOTE_ROWS, ids=["the whole name", "a part of a word", "the id"])
def test_two_reports_that_differ_in_a_card_quoting_the_deleted_player_are_not_one(mode, name, card, other):
    """The one on file was rewritten by the walk, or was kept late without the quote: the second one's text would become
    the same, and it is not taken for the same report. On a row that holds the first as it was sent, each is itself."""
    first, second = _named_body(mode, name, card), _named_body(mode, name, other)
    assert json.loads(_walked(mode, first)) == json.loads(_walked(mode, second)), "premise: one rewritten form"
    (now1, sent1), (now2, sent2) = _late(mode, first), _late(mode, second)
    kept1, kept2 = [main._quarantine_kept_text(mode, json.dumps(n), s) for n, s in ((now1, sent1), (now2, sent2))]
    assert main._quarantine_same_report(mode, _walked(mode, first), kept2, sent2) is False
    assert main._quarantine_same_report(mode, kept1, kept2, sent2) is False
    assert main._quarantine_same_report(mode, json.dumps(first), kept2, sent2) is False
    assert main._quarantine_same_report(mode, json.dumps(first), kept1, sent1) is True


@pytest.mark.parametrize("mode", ["ffa", "team"])
def test_a_repeat_behind_a_deletion_without_a_quote_is_the_report_on_file(mode):
    """In each of the three forms a row can have: as it was sent, as the walk rewrote it, as a late one is kept. A report
    with another card is another report in all three."""
    first, second = _named_body(mode, "Poison", "Buckshot"), _named_body(mode, "Poison", "Toxic Cloud")
    (now1, sent1), (now2, sent2) = _late(mode, first), _late(mode, second)
    for stored in (json.dumps(first), _walked(mode, first), json.dumps(now1)):
        assert main._quarantine_same_report(mode, stored, json.dumps(now1), sent1) is True
        assert main._quarantine_same_report(mode, stored, json.dumps(now2), sent2) is False


# -- a report that comes behind a deletion, before anything is written: main._report_unquoted --------------------------

LATE_OLD = "22123456789012"   # an id of the id domain that fits the sixteen letters of a rarity
LATE_MODELS = dict(MODELS, ovt=schemas.OvtMatchReport)
LATE_MODES = sorted(LATE_MODELS)
LATE_TEXTS = {"game_version": "1.41.0", "region": "us", "hmac_signature": "0123456789abcdef" * 4,
              "game_id": "0b9f4c1e-0000-4000-8000-00000000abcd", "game_id_sig": "ab" * 32, "display_name": "Living",
              "end_stats": None, "card_name": "Buckshot", "card_rarity": "Common", "death_times": "12,47"}
# The texts that main._report_unquoted leaves alone: ids, the room, and the streams of figures.
LATE_LEFT_ALONE = {"steam_id", "winner_steam_id", "reported_by_steam_id", "photon_room_id", "series_id", "lobby_id",
                   "timeline"} | set(schemas.SAMPLE_STREAM_FIELDS)
END_STATS = "1" + "|1" * 21


def _late_report(mode, name, **texts):
    """A report whose third seat has the id LATE_OLD and the name `name`. A text of `texts` stands in every field of that
    name, in the report and in every seat; the other seats' display names are the text "display_name"."""
    t = dict(LATE_TEXTS, **texts)
    seats = [{"steam_id": LATE_OLD if k == 2 else IDS[k], "display_name": name if k == 2 else t["display_name"],
              "end_stats": t["end_stats"], "card_offers": [{"card_name": t["card_name"], "round_number": 1}],
              "cards": [{"card_name": t["card_name"], "card_rarity": t["card_rarity"], "pick_order": 1, "round_number": 1}]}
             for k in range(4)]
    told = {"death_times": t["death_times"], "kills": 3}
    body = {"photon_room_id": ROOM, "reported_by_steam_id": IDS[0],
            **{k: t[k] for k in ("game_version", "region", "hmac_signature")}}
    if mode == "ffa":
        body.update(lobby_id=LATE_TEXTS["game_id"], winner_steam_id=IDS[0],
                    players=[dict(p, slot=k, telemetry=told) for k, p in enumerate(seats)])
    else:
        names = SEATS if mode == "team" else ("solo", "duo_a", "duo_b")
        body.update(series_id=LATE_TEXTS["game_id"], game_id=t["game_id"], game_id_sig=t["game_id_sig"],
                    **dict(zip(names, seats)), **{n + "_telemetry": told for n in names})
        body.update({"t1_rounds_won": 3, "t2_rounds_won": 1, "winner_team": 1} if mode == "team" else
                    {"solo_rounds_won": 2, "duo_rounds_won": 1, "winner_side": 1})
    return LATE_MODELS[mode].model_validate(body)


def _texts_named(node, field):
    """Every text that stands in a field of this name, at any depth."""
    if isinstance(node, dict):
        return {v for k, v in node.items() if k == field and isinstance(v, str)}.union(
            *(_texts_named(v, field) for v in node.values()))
    return set().union(*(_texts_named(v, field) for v in node)) if isinstance(node, list) else set()


def _text_fields(model):
    """The names of a model's fields that can hold a text, its nested models' included."""
    out = set()
    for name, field in model.model_fields.items():
        todo = [field.annotation]
        while todo:
            ann = todo.pop()
            args = typing.get_args(ann)
            if args:
                todo.extend(args)
            elif ann is str:
                out.add(name)
            elif isinstance(ann, type) and issubclass(ann, BaseModel):
                out |= _text_fields(ann)
    return out


@pytest.mark.parametrize("mode", LATE_MODES)
def test_a_late_report_loses_the_old_id_in_every_text_field_but_the_ones_named_here(mode):
    """The fields that can hold a text are read from the model, so a new one turns this red until it is judged. The old id
    is planted in each in turn, inside a longer text: the marker stands there afterwards, and nothing else has changed.
    The region is not planted: an id does not fit its eight letters. What is left passes the model and reads the same."""
    fields = _text_fields(LATE_MODELS[mode]) - LATE_LEFT_ALONE
    assert fields == set(LATE_TEXTS) - ({"game_id", "game_id_sig"} if mode == "ffa" else set())
    for field in sorted(fields - {"region"}):
        report = _late_report(mode, "Qzxvlate", **{field: "x" + LATE_OLD})
        main._report_unquoted(report, {LATE_OLD: "Qzxvlate"})
        got = report.model_dump(mode="json")
        marker = main.QSCRUB_TEXT_SHORT if field == "card_rarity" else main.QSCRUB_TEXT_GONE
        assert _texts_named(got, field) - {"Qzxvlate"} == {marker}, ("the old id stays", field)
        assert got == _late_report(mode, "Qzxvlate", **{field: marker}).model_dump(mode="json"), field


GONE_TEXT, SHORT_TEXT = main.QSCRUB_TEXT_GONE, main.QSCRUB_TEXT_SHORT
LATE_NAME_ROWS = [
    ("game_version", "a", "v1.1.2.a75ee335a", None), ("game_version", "1", "1.41.0", None),
    ("game_version", "a", "v1.1.2.a75ee335a by a", GONE_TEXT), ("game_version", "poison", "1.41.0-Poison", GONE_TEXT),
    ("region", "us", "us", None), ("region", "Ann", "by ann", SHORT_TEXT),
    ("card_rarity", "common", "Common", None), ("card_rarity", "ann", "by Ann", SHORT_TEXT),
    ("death_times", "12", "12,47.5", None), ("death_times", "ann", "12 Ann", GONE_TEXT),
    ("end_stats", "1", END_STATS, None), ("end_stats", "ann", "by Ann", GONE_TEXT),
    ("card_name", "Poison", "Poison", None), ("card_name", "ann", "Cannon", None),
    ("display_name", "ann", "Joanna", None), ("hmac_signature", "ab", "ab" * 32, None)]


@pytest.mark.parametrize("mode", LATE_MODES)
@pytest.mark.parametrize("field,name,text,left", LATE_NAME_ROWS,
                         ids=["%s-%s-%d" % (r[0], r[1], k) for k, r in enumerate(LATE_NAME_ROWS)])
def test_a_late_report_loses_the_old_name_only_where_it_tells_nothing_of_the_game(mode, field, name, text, left):
    """`left` None: the text stays as it was sent. A card called like the player, a version with its build, a row of
    figures and another player's name that has the old one as a piece stay; a text around the name goes."""
    report = _late_report(mode, name, **{field: text})
    main._report_unquoted(report, {LATE_OLD: name})
    want = _late_report(mode, name, **{field: text if left is None else left})
    assert report.model_dump(mode="json") == want.model_dump(mode="json")
    main._report_unquoted(report, {LATE_OLD: name})
    assert report.model_dump(mode="json") == want.model_dump(mode="json"), "a second time changes nothing"


@pytest.mark.parametrize("mode", LATE_MODES)
def test_a_journal_row_from_before_the_deletion_still_holds_the_same_report_sent_again(mode):
    """The row has the quote, the report sent again has the marker in its place: one report. A row that is itself without
    the quote holds it too. A report with another card is another one in both."""
    sent = _late_report(mode, "Qzxvlate", game_version="by Qzxvlate", region="Qzxvlate"[:8])
    again, other = sent.model_copy(deep=True), _late_report(
        mode, "Qzxvlate", game_version="by Qzxvlate", region="Qzxvlate"[:8], card_name="Poison")
    for report in (again, other):
        main._report_unquoted(report, {LATE_OLD: "Qzxvlate"})
    assert again.game_version == main.QSCRUB_TEXT_GONE and again.region == main.QSCRUB_TEXT_SHORT, "premise"
    for stored in (sent.model_dump(mode="json"), again.model_dump_json()):
        assert main._journal_holds_report(stored, again) is True
        assert main._journal_holds_report(stored, other) is False

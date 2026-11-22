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
import asyncio
import datetime
import io
import itertools
import json
import os
import sys
import time
import types
import typing

import pytest
from pydantic import BaseModel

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

def test_health_carries_the_three_words_and_their_starting_values():
    for f, t in (("held_report_rewrite_owed", int), ("held_report_rewrite_oldest_s", int),
                 ("held_report_rewrite_unable", str)):
        assert schemas.HealthResponse.model_fields[f].annotation is t, f
    assert main._QSCRUB_HEALTH == {"owed": -1, "oldest_s": -1, "unable": "not run"}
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


def _held_body_texts():
    """The names of main's module-level strings that select a held body (the table and its payload)."""
    import re
    pat = re.compile(r"\bmatch_report_quarantine\b", re.I)
    return {k for k, v in vars(main).items()
            if isinstance(v, str) and pat.search(v) and re.search(r"\bpayload\b", v)}


def test_every_route_that_reads_a_held_body_is_an_output_that_begins_with_the_snapshot_helper():
    """Method A's census. A route of main.py reads a held body when it, or a module function it calls,
    names a module string or holds a literal that selects the held table's payload. That set is exactly
    the four outputs and the two actions written above; a route outside them is refused. Each output's own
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
    assert found == HELD_OUTPUT_ROUTES | HELD_ACTION_ROUTES, sorted(found ^ (HELD_OUTPUT_ROUTES | HELD_ACTION_ROUTES))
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

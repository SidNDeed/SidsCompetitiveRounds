"""ORDER-R2 lane G (the game view), the cases that need no server: the request
deadline (22), a time-out inside a full view (18), the full view's cut to this
game (24) and to this game's findings (12). The proofs on PostgreSQL are in
test_admin_cheat_page_r2_G_db.py. Ids, rooms and names are made up."""

import ast
import asyncio
import io
import os
import sys

import pytest
from fastapi import HTTPException

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import admin_cheat_page as cp  # noqa: E402

MID = "1b2c3d4e-0000-4000-8000-0000000000a1"
MID_OTHER = "1b2c3d4e-0000-4000-8000-0000000000a2"
LO = "00000000-0000-4000-8000-00000000000a"
HI = "00000000-0000-4000-8000-00000000000b"
ROOM = "made-up-room"
STEAM_A, STEAM_B = "1000000000009721", "1000000000009722"


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


class _Res:
    def __init__(self, rows):
        self.rows = rows

    def mappings(self):
        return self

    def all(self):
        return self.rows

    def scalar(self):
        return None


class _Nested:
    def __init__(self, log):
        self.log = log

    async def __aenter__(self):
        self.log.append("SAVEPOINT")
        return self

    async def __aexit__(self, et, ev, tb):
        self.log.append("ROLLBACK TO SAVEPOINT" if et is not None else "RELEASE SAVEPOINT")
        return False


class _DB:
    """A session with `info` (as SQLAlchemy's has) that answers every
    statement with no rows; `tick` seconds pass on the patched clock per
    statement sent."""

    def __init__(self, clock, tick=0.0):
        self.info = {}
        self.sent = []
        self.log = []
        self.clock = clock
        self.tick = tick

    async def execute(self, clause, params=None):
        self.sent.append(str(clause))
        self.clock[0] += self.tick
        return _Res([])

    def begin_nested(self):
        return _Nested(self.log)

    async def rollback(self):
        self.log.append("ROLLBACK")


@pytest.fixture
def clock(monkeypatch):
    t = [1000.0]
    monkeypatch.setattr(cp, "_cp_clock", lambda: t[0], raising=False)
    return t


class _Cancelled(Exception):
    sqlstate = "57014"


def _views(monkeypatch, card):
    import card_evidence
    import combat_evidence
    import identity_clock_evidence
    import seat_evidence

    async def empty(db, **kw):
        return {"games": []}
    for mod, name in ((seat_evidence, "admin_view"), (combat_evidence, "admin_view"),
                      (identity_clock_evidence, "ice_admin_view")):
        monkeypatch.setattr(mod, name, empty)
    monkeypatch.setattr(card_evidence, "admin_view", card)


NO_KEYS = {lane: ([], 0) for lane in ("seat", "card", "combat", "identity_clock")}


def _lane_views(db):
    return _run(cp.lane_views(db, MID, None, ROOM, {STEAM_A, STEAM_B}, NO_KEYS, (LO, HI), frozenset()))


# -- 22 (i): one request deadline ---------------------------------------------------------------

def test_r2_22_the_request_deadline_is_a_module_constant_beside_the_statement_limit():
    tree = ast.parse(io.open(cp.__file__, encoding="utf-8").read())
    names = [t.id for n in tree.body if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)]
    assigns = [n for n in tree.body if isinstance(n, ast.Assign)
               and any(isinstance(t, ast.Name) and t.id == "CP_REQUEST_MS" for t in n.targets)]
    assert len(assigns) == 1 and isinstance(assigns[0].value, ast.Constant) and assigns[0].value.value == 15000
    assert names.index("CP_REQUEST_MS") == names.index("CP_STATEMENT_TIMEOUT_MS") + 1
    assert (cp.CP_FULL_KEYS, cp.CP_FULL_PAIRS) == (4, 2)


def test_r2_22_the_snapshot_starts_the_deadline_and_a_statement_past_it_is_503(clock):
    db = _DB(clock)
    _run(cp.begin_snapshot(db))
    n = len(db.sent)
    clock[0] += 14.9
    _run(cp._cp_rows(db, "SELECT 1"))                    # control: inside the 15 s
    assert len(db.sent) == n + 1
    clock[0] += 0.1
    with pytest.raises(HTTPException) as e:
        _run(cp._cp_rows(db, "SELECT 2"))
    assert (e.value.status_code, e.value.detail) == (503, "cheat_page_slow")
    assert db.sent[-1] == "SELECT 1"                     # the statement past the deadline was never sent


def test_r2_22_the_player_lookup_sent_outside_cp_rows_is_held_to_the_deadline(clock):
    db = _DB(clock)
    _run(cp.begin_snapshot(db))
    n = len(db.sent)
    clock[0] += 15.0
    with pytest.raises(HTTPException) as e:
        _run(cp._cp_player_id(db, STEAM_A))
    assert (e.value.status_code, e.value.detail) == (503, "cheat_page_slow")
    assert len(db.sent) == n                             # the lookup was never sent


def test_r2_22_a_session_with_no_snapshot_has_no_deadline_control(clock):
    db = _DB(clock)
    clock[0] += 10 ** 6
    _run(cp._cp_rows(db, "SELECT 1"))
    assert db.sent == ["SELECT 1"]


def test_r2_22_every_statement_a_full_view_sends_is_held_to_the_deadline(clock, monkeypatch):
    sent_by_view = []

    async def card(db, **kw):
        for i in range(5):
            await db.execute("SELECT %d" % i)
            sent_by_view.append(i)
        return {"games": []}
    _views(monkeypatch, card)
    db = _DB(clock, tick=4.0)
    _run(cp.begin_snapshot(db))
    with pytest.raises(HTTPException) as e:
        _lane_views(db)
    assert (e.value.status_code, e.value.detail) == (503, "cheat_page_slow")
    # the snapshot's two statements took 8 s (the deadline is set after them, at 8 s: 23 s);
    # the view's statements reach 12, 16, 20, 24 s: the fourth is sent but ends past the deadline, so the
    # view never gets its rows (rm R15); the fifth is not sent
    assert sent_by_view == [0, 1, 2], sent_by_view
    assert [s for s in db.sent if s in ("SELECT 3", "SELECT 4")] == ["SELECT 3"], db.sent


# -- 18: a time-out inside a full view ----------------------------------------------------------

def test_r2_18_a_statement_cut_by_the_time_limit_inside_a_view_is_raised(clock, monkeypatch):
    async def card(db, **kw):
        raise _Cancelled("canceling statement due to statement timeout")
    _views(monkeypatch, card)
    with pytest.raises(_Cancelled):
        _lane_views(_DB(clock))


def test_r2_18_another_failure_of_a_view_is_that_views_error_control(clock, monkeypatch):
    async def card(db, **kw):
        raise RuntimeError("made up")
    _views(monkeypatch, card)
    out = _lane_views(_DB(clock))
    assert out["card"] == {"error": "RuntimeError"}
    assert out["seat"]["games"] == [] and "error" not in out["seat"]


# -- 22 (ii): the keys a full view follows -----------------------------------------------------

def test_r2_22_a_key_with_more_pairs_than_the_bound_is_not_followed():
    rows = [{"k": "k1", "pairs": 1, "keys_total": 5}, {"k": "k2", "pairs": 3, "keys_total": 5},
            {"k": "k3", "pairs": 2, "keys_total": 5}]
    assert cp.full_follow(rows) == (["k1", "k3"], 5)
    assert cp.full_follow([]) == ([], 0)


# -- 24 and 12: a full view cut to this game and its findings ------------------------------------

def _rec(room=ROOM, a=STEAM_A, b=STEAM_B):
    return {"seat_steam_id": a, "other_steam_id": b, "attach_key": room}


def _cut(view, keys=frozenset()):
    return cp.game_only_view(view, MID, ROOM, {STEAM_A, STEAM_B}, lane="seat", pair=(LO, HI), finding_keys=keys)


def test_r2_24_a_full_view_leaves_out_an_entry_no_game_row_attaches():
    # its records are this pair's in this room, but no lane game row names this game: the lane has
    # attached them to no game, so they are not this game's (the columns' rule)
    view = {"games": [{"match_id": None, "stable_game_key": "k1", "records": [_rec(), _rec(a=STEAM_B, b=STEAM_A)]},
                      {"match_id": MID, "stable_game_key": "k2", "records": [_rec(), _rec(room="elsewhere")]},
                      {"match_id": MID_OTHER, "stable_game_key": "k3", "records": [_rec()]}]}
    out = _cut(view)
    assert [g["stable_game_key"] for g in out["games"]] == ["k2"]
    assert out["games"][0]["records"] == [_rec()]                # control: the attached entry's cut stands


def test_r2_12_a_full_view_keeps_only_findings_of_this_games_finding_keys():
    mine = {"rule_id": "r1", "rules_rev": "v1"}
    stale = {"rule_id": "r2", "rules_rev": "v1"}
    view = {"games": [{"match_id": MID, "stable_game_key": "k1", "records": [_rec()],
                       "findings": [mine, stale, "not a finding"]}]}
    out = _cut(view, frozenset({("k1|%s|%s" % (LO, HI), "r1"), ("k9|%s|%s" % (LO, HI), "r2")}))
    assert out["games"][0]["findings"] == [mine]


@pytest.mark.parametrize("lane,dedup", [("seat", "k1|{lo}|{hi}"), ("card", "card k1|{lo}|{hi}"),
                                        ("identity_clock", "identity k1|{lo}|{hi}")])
def test_r2_12_each_lanes_finding_key_is_the_lanes_own(lane, dedup):
    f = {"rule_id": "r1", "rules_rev": "v1"}
    view = {"games": [{"match_id": MID, "stable_game_key": "k1", "records": [_rec()], "findings": [f]}]}
    key = (dedup.format(lo=LO, hi=HI), "r1")
    out = cp.game_only_view(view, MID, ROOM, {STEAM_A, STEAM_B}, lane=lane, pair=(LO, HI), finding_keys={key})
    assert out["games"][0]["findings"] == [f]
    other = cp.game_only_view(view, MID, ROOM, {STEAM_A, STEAM_B}, lane="combat", pair=(LO, HI),
                              finding_keys={key})
    assert other["games"][0]["findings"] == []


# -- 22 (i), lane G2: every statement of a read goes through the deadline -------------------------

LAST_PASS_TEXT = "max(processed_at) at FROM"                       # written out: LAST_PASS_SQL's text
FIRST_FINDING_TEXT = "SELECT min(computed_at) FROM seat_evidence_findings"   # FIRST_FINDING_SQL's text


class _LoadedNoRules:
    rev = "r0g2made0001"
    rules = []


def _overview_db(clock, monkeypatch, jump):
    """A session for build_overview under a loaded rule set; `jump` seconds
    pass on the clock as the overview's LAST_PASS statement is sent (the
    statement just before FIRST_FINDING_SQL)."""
    monkeypatch.setattr(cp, "loaded_rules", lambda: ("loaded", _LoadedNoRules(), None))
    db = _DB(clock)
    plain = db.execute

    async def execute(clause, params=None):
        res = await plain(clause, params)
        if LAST_PASS_TEXT in str(clause):
            clock[0] += jump
        return res
    db.execute = execute
    _run(cp.begin_snapshot(db))
    return db


def test_r2_22_g2_the_overviews_first_finding_read_is_held_to_the_deadline(clock, monkeypatch):
    db = _overview_db(clock, monkeypatch, 15.0)
    with pytest.raises(HTTPException) as e:
        _run(cp.build_overview(db))
    assert (e.value.status_code, e.value.detail) == (503, "cheat_page_slow")
    assert LAST_PASS_TEXT in db.sent[-1], db.sent            # nothing was sent after the deadline passed
    assert not any(FIRST_FINDING_TEXT in s for s in db.sent), db.sent


def test_r2_22_g2_inside_the_deadline_the_overview_reads_its_first_finding_control(clock, monkeypatch):
    db = _overview_db(clock, monkeypatch, 14.0)
    body = _run(cp.build_overview(db))
    assert body["judging"]["rules"]["first_finding_at"] is None
    assert sum(FIRST_FINDING_TEXT in s for s in db.sent) == 1, db.sent
    after = db.sent[[i for i, s in enumerate(db.sent) if FIRST_FINDING_TEXT in s][0] + 1:]
    assert len(after) >= 3, after                             # DAYS, HISTORY and COVERAGE still follow


def _direct_senders():
    """Every function (Class.method for a method) of the module that calls
    execute/scalar/scalars/stream on anything itself, not by _cp_rows."""
    tree = ast.parse(io.open(cp.__file__, encoding="utf-8").read())
    found = set()

    def scan(fn, owner):
        for n in ast.walk(fn):
            if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                    and n.func.attr in ("execute", "scalar", "scalars", "stream", "exec_driver_sql")):
                found.add(owner)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            scan(node, node.name)
        elif isinstance(node, ast.ClassDef):
            for m in node.body:
                if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    scan(m, node.name + "." + m.name)
    return found


def test_r2_22_g2_no_read_sends_a_statement_except_by_the_deadlines_routes():
    # The written-out list: the two deadline routes, the snapshot's own SET
    # statements (before the deadline starts), and the steps outside a read's
    # snapshot (the account check's one statement, the reads' limits that it and
    # the audit row run under, the audit row, the session's account, the shell's mint).
    assert _direct_senders() == {"_cp_rows", "_CpDeadlineDb.execute", "begin_snapshot",
                                 "_account_facts", "cp_limits", "audit_write", "_linked_account",
                                 "_mint_cli"}

"""Round rt, lane SV (codex-rt/RT-JUDGED.md): the cheat page's server half.
Each test named test_rt_<n>_... is the proof of the finding on line <n> of
codex-rt/rt.out. No database here; the PostgreSQL cases are in
test_admin_cheat_page_rt_sv_db.py (every read) and
test_admin_cheat_page_rt_sv_g_db.py (the full game view), the door's own cases
in test_admin_cheat_tab.py. Rules, names and ids are MADE UP apart from Sid's
own test accounts (imported from the earlier test modules)."""
import asyncio
import datetime as dt
import json
import os
import signal
import sys
import types

import pytest
from fastapi import HTTPException

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import admin_cheat_page as cp  # noqa: E402
import cp_active  # noqa: E402
import review_calibrate as rc  # noqa: E402
import test_admin_cheat_page_fix_a as fa  # noqa: E402
import test_admin_cheat_page_r2_D as rd  # noqa: E402
import test_admin_cheat_page_r2_DX as dx  # noqa: E402
import test_admin_cheat_page_z2_wire as zw  # noqa: E402

NOW = zw.NOW


@pytest.fixture(autouse=True)
def _rules(monkeypatch):
    cp_active.use(monkeypatch, lambda: ("loaded", fa._RS([zw.IX, zw.PLUG]), None))

    async def _no_audit(*a, **k):
        return None
    monkeypatch.setattr(cp, "audit", _no_audit)


# -- T1, T2: the windows and the list length every read admits ----------------------------------------------

READERS = {"cheats-door": lambda q: cp._days(fa._Req(**q), 30),
           "findings": lambda q: cp.cp_read_args(fa._Req(**q), "findings"),
           "player": lambda q: cp.cp_read_args(fa._Req(id=fa.STEAM_A, **q), "player"),
           "players": lambda q: fa._run(cp.build_players(fa._DB(zw._world()), fa._Req(**q), now=NOW))}


@pytest.mark.parametrize("read", list(READERS))
def test_rt_1_a_window_is_one_of_three(read):
    for days in ("0", "2", "14", "31", "90", "365"):
        with pytest.raises(HTTPException) as e:
            READERS[read]({"days": days})
        assert (e.value.status_code, e.value.detail) == (400, "bad_argument (days)"), days
    for days in (1, 7, 30):
        got = READERS[read]({"days": str(days)})
        assert (got if read == "cheats-door" else got["days"]) == days


@pytest.mark.parametrize("read", ["findings", "players"])
def test_rt_2_a_list_length_is_1_to_100(read):
    for limit in ("0", "101", "200"):
        with pytest.raises(HTTPException) as e:
            READERS[read]({"limit": limit})
        assert (e.value.status_code, e.value.detail) == (400, "bad_argument (limit)"), limit
    for limit in (1, 100):
        assert READERS[read]({"limit": str(limit)})["limit"] == limit


def test_rt_1_the_player_reads_own_default_is_a_window_the_door_admits():
    assert cp.cp_read_args(fa._Req(id=fa.STEAM_A), "player")["days"] == 30


# -- T5: what ends after the last statement is held to the request deadline --------------------------------

class _TimedDB(fa._DB):
    """fa._DB with the session's `info`, counting its statements; `late` is
    the number of statements after which the clock has already run past the
    deadline once the last statement's own test was made."""

    def __init__(self, world, clock):
        super().__init__(world)
        self.info, self.n, self.clock = {}, 0, clock

    async def execute(self, clause, params=None):
        self.n += 1
        self.clock["after"] = 0
        return await super().execute(clause, params)


BUILDS = {"overview": lambda db: cp.build_overview(db, now=NOW),
          "cheats": lambda db: cp.build_cheats(db, 30, now=NOW),
          "findings": lambda db: cp.build_findings(db, fa._Req(), now=NOW),
          "game": lambda db: cp.build_game(db, fa._Req(match_id=fa.MID), fa.STEAM_A, now=NOW),
          "player": lambda db: cp.build_player(db, fa._Req(id=fa.STEAM_A), fa.STEAM_A, now=NOW),
          "players": lambda db: cp.build_players(db, fa._Req(), now=NOW)}


def _timed(monkeypatch, read, total):
    """One build. The clock stands still until the statement number `total`
    (None: never) has ended AND its own deadline test was made; every later
    look at the clock finds 15.1 s gone."""
    clock = {"after": 0}
    box = {}

    def now():
        db = box.get("db")
        if db is not None and total is not None and db.n == total:
            clock["after"] += 1
            if clock["after"] > 1:
                return 100.0 + 15.1
        return 100.0
    monkeypatch.setattr(cp, "_cp_clock", now)
    db = box["db"] = _TimedDB(zw._world(), clock)
    cp.cp_deadline_start(db)
    return db, fa._run(BUILDS[read](db))


@pytest.mark.parametrize("read", list(BUILDS))
def test_rt_5_a_read_whose_last_work_ends_past_the_deadline_is_503(monkeypatch, read):
    db, body = _timed(monkeypatch, read, None)               # control: in time, the whole body
    assert isinstance(body, dict) and db.n > 0
    with pytest.raises(HTTPException) as e:
        _timed(monkeypatch, read, db.n)
    assert (e.value.status_code, e.value.detail) == (503, "cheat_page_slow")


def test_rt_5_the_release_of_the_last_views_savepoint_is_held_to_the_deadline(monkeypatch):
    import card_evidence
    import combat_evidence
    import identity_clock_evidence
    import seat_evidence

    async def empty(db, **kw):
        return {"games": []}
    for mod, name in ((seat_evidence, "admin_view"), (card_evidence, "admin_view"),
                      (combat_evidence, "admin_view"), (identity_clock_evidence, "ice_admin_view")):
        monkeypatch.setattr(mod, name, empty)
    for cost, want in ((14.9, 200), (15.1, 503)):
        t = [100.0]
        monkeypatch.setattr(cp, "_cp_clock", lambda: t[0])
        released, sent = [], []

        class _Slow(fa._Nested):
            async def __aexit__(self, et, ev, tb):
                released.append(1)
                if len(released) == len(cp.LANES):           # the last lane's RELEASE SAVEPOINT
                    t[0] += cost
                    sent.append(db.n)
                return await super().__aexit__(et, ev, tb)

        class _D(_TimedDB):
            def begin_nested(self):
                return _Slow(self.log)
        db = _D(zw._world(), {"after": 0})
        cp.cp_deadline_start(db)
        build = cp.build_game(db, fa._Req(match_id=fa.MID, full="1"), fa.STEAM_A, now=NOW)
        if want == 200:
            assert sorted(fa._run(build)["views"]) == sorted(cp.LANES)
        else:
            with pytest.raises(HTTPException) as e:
                fa._run(build)
            assert (e.value.status_code, e.value.detail) == (503, "cheat_page_slow")
        # the look for the beta versions opens its savepoint, finds its time gone and sends nothing; after it only
        # the read's own time limit is set again, and past the deadline not even that
        assert len(released) == len(cp.LANES) + 1
        assert db.n - sent[0] == (1 if want == 200 else 0)


# -- T6: two long names that share their first 64 characters keep both values -------------------------------

def _asked(query):
    got = cp.cp_target(dx.fb._req(dx.ROOT + "game", query=("match_id=" + dx.MATCH + query).encode()), "game")
    return got[2]


def test_rt_6_two_names_equal_once_cut_keep_both_values():
    # ru U9: each value beside its own (cut) name, in the query's order, flat
    stem = "n" * 64
    asked = _asked("&%sone=v1&%stwo=v2&%sthree=v3" % (stem, stem, stem))
    # rv V5: the first keeps its own (cut) key; the ones that would share it are pairs, in order
    assert asked[stem] == "v1" and asked["others"] == [[stem, "v2"], [stem, "v3"]], asked
    # control: names that differ inside the 64 characters stay apart, each at its own key
    asked = _asked("&aone=v1&atwo=v2")
    assert (asked["aone"], asked["atwo"], "others" in asked) == ("v1", "v2", False), asked


def test_rt_6_the_row_still_keeps_a_bounded_number_of_parameters():
    stem = "n" * 64
    asked = _asked("".join("&%s%02d=v%d" % (stem, i, i) for i in range(60)))
    own = [k for k, _parse in cp.CP_ARGS["game"]]
    assert asked[stem] == "v0" and len(asked["others"]) == 16 - len(own) - 1, asked


# -- T10, T11, T13, T14: the one decoding of a stored value ----------------------------------------------------

@pytest.mark.parametrize("limit", [0, 640, 4300, 65535])
def test_rt_11_the_details_columns_are_one_statement_at_every_conversion_limit(limit):
    old = sys.get_int_max_str_digits()
    want = cp.details_cols()
    try:
        sys.set_int_max_str_digits(limit)
        assert cp.details_cols() == want and "{" not in want, want
        n = 700
        got = cp.row_details({"details": None, "details_text": '{"items":[{"ms":%s}]}' % ("9" * n)})
        value = got["items"][0]["ms"]
        assert value == (float("inf") if limit == 640 else int("9" * n))
    finally:
        sys.set_int_max_str_digits(old)


VIEW_SQL = {
    "SELECT rule_id, rules_rev, details, flag_id FROM t WHERE details IS NULL":
        "SELECT rule_id, rules_rev, CAST(details AS text) cp_text_details, flag_id FROM t WHERE details IS NULL",
    "SELECT e.id, e.payload, e.payload_bytes   FROM t e": "SELECT e.id, CAST(e.payload AS text) cp_text_payload, "
                                                          "e.payload_bytes   FROM t e",
    "SELECT evaluated_rev, record_faults FROM combat_games WHERE x = :k":
        "SELECT evaluated_rev, CAST(record_faults AS text) cp_text_record_faults FROM combat_games WHERE x = :k",
    "SELECT deal, measures FROM card_hand_outside": "SELECT deal, CAST(measures AS text) cp_text_measures "
                                                    "FROM card_hand_outside",
    "SELECT id, photon_room_id FROM matches": "SELECT id, photon_room_id FROM matches",
}


def test_rt_10_a_view_asks_for_its_stored_json_as_text():
    for sql, want in VIEW_SQL.items():
        assert cp._cp_view_as_text(sql) == want


def test_rt_14_every_stored_column_is_decoded_once_and_a_string_stays_that_string():
    import seat_evidence as se
    vdb = cp._CpDeadlineDb(object())
    for name in sorted(set(cp._CP_VIEW_JSONB) - {"payload"}):
        for text, want in (('"null"', "null"), ('"{\\"a\\": 1}"', '{"a": 1}'), ('"words"', "words"),
                           ("null", None), ('{"a": 1}', {"a": 1}), ("[1]", [1]), ("7", 7)):
            row = vdb.view_row({"x": 1, "cp_text_" + name: text})
            assert se._jsonv(row[name]) == want and "cp_text_" + name not in row, (name, text, row)


def test_rt_13_a_view_is_tried_again_only_for_a_values_shape_and_never_without_end():
    tries = []

    def call_of(exc, n, others=0):
        async def call(**kw):
            vdb.held.extend(range(n))
            vdb.held_other.extend(range(90, 90 + others))
            tries.append(sorted(vdb.aside))
            raise exc
        return call
    vdb = cp._CpDeadlineDb(object())
    # ru U3: no build without every record of the game: a failure no single record explains is raised
    for exc, n, want in ((KeyError("a"), 2, [[], [0], [1]]), (TypeError("a"), 0, [[]]),
                         (ValueError("a"), 1, [[], [0]]), (KeyError("a"), 9, [[]]),
                         (RuntimeError("a"), 2, [[]]), (HTTPException(503, "cheat_page_slow"), 2, [[]])):
        del tries[:]
        with pytest.raises(type(exc)) as e:
            fa._run(cp._cp_view_call(vdb, call_of(exc, n), "room"))
        assert e.value is exc and tries == want, (exc, n, tries)
    del tries[:]
    with pytest.raises(KeyError):
        fa._run(cp._cp_view_call(vdb, call_of(KeyError("a"), 2, 2), "room"))
    assert tries == [[], [90, 91], [0, 90, 91], [1, 90, 91]], tries


def test_rt_13_one_wrong_record_is_the_one_whose_absence_lets_the_view_stand():
    vdb = cp._CpDeadlineDb(object())

    def call_of(stands):
        async def call(**kw):
            vdb.held.extend((1, 2))
            if not stands(vdb.aside):
                raise TypeError("made up")
            return {"built_without": sorted(vdb.aside)}
        return call
    for stands, want in ((lambda a: 2 in a, [2]), (lambda a: 1 in a, [1]), (lambda a: True, [])):
        assert fa._run(cp._cp_view_call(vdb, call_of(stands), "room")) == {"built_without": want}
    # ru U3: each alone, or only both together: nothing says which record is wrong, none is marked for it
    for stands in (lambda a: bool(a), lambda a: a == {1, 2}):
        with pytest.raises(TypeError):
            fa._run(cp._cp_view_call(vdb, call_of(stands), "room"))


# -- T15: the notes of a finding are gathered in linear work -------------------------------------------------

class _Counted(str):
    eq = [0]

    def __eq__(self, other):
        _Counted.eq[0] += 1
        return str.__eq__(self, other)

    __hash__ = str.__hash__


def test_rt_15_distinct_notes_cost_comparisons_in_proportion_to_their_number(monkeypatch):
    n = 400
    notes = [_Counted("made-up note %04d" % i) for i in range(n)]
    monkeypatch.setattr(cp, "_str_notes", lambda v: list(v) if isinstance(v, list) else [])
    items = [{"seat": 0, "n": 2, "notes": [x]} for x in notes] + [{"seat": 0, "n": 2, "notes": notes[:3]}]
    _Counted.eq[0] = 0
    it = fa._item(zw.IX, {"items": items})
    assert it["notes"] == notes, it["notes"][:5]                        # each once, in order
    assert _Counted.eq[0] <= 20 * n, _Counted.eq[0]                    # a scan of the list makes n(n-1)/2 = 79800


def test_rt_17_a_players_flags_have_one_order():
    assert " ORDER BY pf.created_at DESC, pf.id LIMIT " in cp.PLAYER_FLAGS_SQL
    import re
    for name in dir(cp):
        sql = getattr(cp, name)
        if name.endswith("_SQL") and isinstance(sql, str) and "flagged_matches" in sql and "ORDER BY" in sql \
                and "LIMIT" in sql:
            for part in re.findall(r"ORDER BY ([^)]*?created_at[^)]*?) LIMIT", sql):
                assert re.search(r", \w+\.id( DESC)?$", part), (name, part)


# -- T16: a stop during the last rendering makes the cut report ------------------------------------------------

def _term_run(monkeypatch, mode, where, stop=True):
    """_calibrate_main over a planted cohort or a planted empty count, with a
    real SIGTERM raised inside `where`, the mode's last rendering."""
    members = rd._members41()
    rs = types.SimpleNamespace(rev="abcdefabcdef", rules=[])

    async def cohort(days, deadline_at=None, at=None, rev=None):
        return (rd.AT41, members, {d: 0 for d in rc.COHORT_DOMAINS})

    async def count(rs_, days, deadline_at=None):
        return rc.Tally(rs)
    monkeypatch.setattr(rc, "_run_cohort", cohort)
    monkeypatch.setattr(rc, "_calibrate_run", count)
    monkeypatch.setattr(rc, "revision_path", lambda p: p)
    monkeypatch.setattr(rc.rr, "load_dir", lambda p: rs)
    monkeypatch.setattr(rc, "_calib_timer", lambda: 0.0)
    real, calls = getattr(rc, where), []

    def termed(*a, **k):
        calls.append(1)
        if stop and len(calls) == 1:
            signal.raise_signal(signal.SIGTERM)
        return real(*a, **k)
    monkeypatch.setattr(rc, where, termed)
    outside = []
    old = signal.signal(signal.SIGTERM, lambda *_a: outside.append(1))
    try:
        argv = {"check": ["--cohort-check", "--rev", rd.REV41, "--at", rd.AT41, "--digest",
                          rc.cohort_digest(members)],
                "cohort": ["--cohort"], "count": ["--revision", "made-up"]}[mode]
        code, lines = rc._calibrate_main(argv + ["--days", "5", "--deadline-s", "100"], 0.0)
        assert signal.getsignal(signal.SIGTERM) is not rc._on_term       # given back
    finally:
        signal.signal(signal.SIGTERM, old)
        rc._STOP["word"] = None
    assert outside == []
    return code, lines


CUT = {"check": ("render_check", lambda ls: ls[0].endswith("; complete no")),
       "cohort": ("render_cohort", lambda ls: ls == [rc.cohort_cut_line("stopped")]),
       "count": ("calibrate_render", lambda ls: ls[1].startswith("run cut (stopped): ") and
                 ls[-1] == "report end" and all("whole" not in x for x in ls))}
WHOLE = {"check": lambda ls: ls[0].endswith("; complete yes"), "cohort": lambda ls: "complete no" not in ls[0],
         "count": lambda ls: ls[1].startswith("run whole: ")}


@pytest.mark.parametrize("mode", list(CUT))
def test_rt_16_a_stop_during_the_last_rendering_is_the_cut_report_and_no_zero(monkeypatch, mode):
    where, is_cut = CUT[mode]
    code, lines = _term_run(monkeypatch, mode, where)
    assert code == rc.EXIT_REFUSED != 0 and is_cut(lines), (code, lines[:3])


@pytest.mark.parametrize("mode", list(CUT))
def test_rt_16_without_a_stop_the_report_is_whole_control(monkeypatch, mode):
    code, lines = _term_run(monkeypatch, mode, CUT[mode][0], stop=False)
    assert code == 0 and WHOLE[mode](lines), (code, lines[:3])


# -- the added counts: the wire ------------------------------------------------------------------------------

class _InWorld(zw._WireWorld):
    def _answer(self, sql, p):
        out = super()._answer(sql, p)
        if sql == cp.DAYS_SQL:
            return [dict(r, j_all=5, n_in=2) for r in out]
        if sql == cp.RULE_STATS_SQL:
            key = "unlabelled"
            return [dict(r, n_in=r["n"] - 1) for r in out] + [
                {"kind": "cheat_judged", "k": key, "n": 21, "games": None, "players": None, "last_at": None},
                {"kind": "all", "k": "all", "n": 35, "games": None, "players": None, "last_at": None}]
        if sql == cp.PLAYER_GAMES_SQL:
            return out + [{"lane": "all", "n": 9}]
        if sql == cp.PLAYER_FINDINGS_TOTAL_SQL:
            return [dict(r, n_in=4) for r in out]
        return out


def _in_out(d, name="findings"):
    return d[name + "_in_base"], d[name + "_outside_base"]


def test_rt_keys_the_added_counts_are_on_the_wire():
    def run(read):
        return fa._run(BUILDS_J[read](fa._DB(_InWorld(**_world_rows()))))
    ov, ch, pl, ps = run("overview"), run("cheats"), run("player"), run("players")
    day = ov["days"][0]
    assert (day["games_judged_all"], day["judged_any"], day["findings"], _in_out(day)) == (5, 4, 3, (2, 1))
    assert (ch["games_judged_all"], ch["games_judged_any"]) == (35, 33)
    for c in ch["cheats"]:
        assert sum(_in_out(c)) == c["findings"]
        assert c["games_judged_by_checks"] == (21 if c["key"] == "unlabelled" else 0)
        for d in c["checks"]:
            assert sum(_in_out(d, "times_fired")) == d["times_fired"]
    assert pl["games_judged_all"] == 9 and _in_out(pl) == (4, pl["findings_total"] - 4)
    assert all(sum(_in_out(c)) == c["findings"] for c in pl["by_cheat"])
    assert ps["players"] and all(sum(_in_out(p)) == p["findings"] for p in ps["players"])


def test_rt_keys_a_note_has_no_fired_counts():
    note = fa._Rule(id="r0a0a0a0a", effect="note", when=fa._cmp("ic.seat.gdig_not_ok"))
    mp = pytest.MonkeyPatch()
    try:
        cp_active.use(mp, lambda: ("loaded", fa._RS([note]), None))
        ch = fa._run(cp.build_cheats(fa._DB(fa._World()), 30, now=NOW))
    finally:
        mp.undo()
    (d,) = [x for c in ch["cheats"] for x in c["checks"]]
    assert (d["times_fired"], _in_out(d, "times_fired")) == (None, (None, None))


BUILDS_J = {"overview": lambda db: cp.build_overview(db, now=NOW),
            "cheats": lambda db: cp.build_cheats(db, 30, now=NOW),
            "player": lambda db: cp.build_player(db, fa._Req(id=fa.STEAM_A), fa.STEAM_A, now=NOW),
            "players": lambda db: cp.build_players(db, fa._Req(), now=NOW)}


def _world_rows():
    w = zw._world()
    return {"findings": w.findings, "records": w.records, "games": w.games}

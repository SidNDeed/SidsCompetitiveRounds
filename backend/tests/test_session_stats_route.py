"""SESSION-STATS-1, server part: GET /api/v1/report?stats=1 (the "Your play" part).

Same harness as test_session_report.py (its scripted session and fixture
world, imported): no database. The one reader (combat_player_events,
REPORT-LEAD-1's R17) is planted through main._pstats_reader with answers of
the agreed signature (SIGNATURE-ANSWER-1), so these tests hold this lane's
code: the request word, the caller-only part, the fit order, the reshaping
and the state words. The bar items each test holds are named in its doc.
"""
import ast
import json
import re
from pathlib import Path

import pytest
from fastapi import HTTPException

import combat_evidence_fixtures as cfx
import combat_measures as cm
import main
import session_stats
import test_session_report as sr

API = Path(__file__).resolve().parents[1] / "api"
RANKED = (sr.M1, sr.M2, sr.M3)          # the ranked 1v1 series SERIES of A and B


# -- the planted reader ----------------------------------------------------------

def _answer(seed, *, n_press=3, cut=False, rx=True):
    """A builder answer of R17's shape (combat_player_events._one, commit
    9f1561a0: `record` is a state word, the reaction rows sit under `aim`)
    whose numbers carry `seed`, so a body that holds another player's numbers
    shows it."""
    presses = [{"offset_ms": -(seed * 10 + i), "active": i % 2 == 0, "contacts": 1}
               for i in range(n_press)]
    return {
        "record": "present", "cut": cut,
        "contacts": {"total": seed + 100, "listed": seed + 90, "active": seed + 1, "no_press": 2},
        "presses": presses,
        "aim": {"volley": {"n": seed + 7, "mean": 1.5, "sd": 0.5, "no_sight": 0,
                           "hist": [seed] + [0] * 15},
                "reaction": {"collected": rx, "omitted": 0,
                             "rows": [{"aim_on": seed + 300, "first": None, "err": 1},
                                      {"aim_on": None, "first": seed + 500, "err": 2}]}},
        "cycles": [{"units": seed % 7, "vol": 1, "mag": 6, "regen": 0, "reload_ms": seed + 1600,
                    "complete": True},
                   {"units": 2, "vol": 1, "mag": 6, "regen": 0, "reload_ms": None, "complete": False}],
    }


def _empty(word):
    """R17's answer when the subject's own record is "absent" or "purged"."""
    return {"record": word, "cut": False,
            "contacts": {"total": None, "listed": 0, "active": 0, "no_press": 0},
            "presses": [], "aim": {"volley": None,
                                   "reaction": {"collected": False, "omitted": 0, "rows": []}},
            "cycles": []}


class Reader:
    """combat_records_for_matches + player_block_aim, planted with R17's
    shapes. `seeds` maps a players.id to its seed; `own` lists the
    players.ids that have a record; `purged` the matches whose records are
    past retention."""

    def __init__(self, *, seeds=None, own=None, purged=(), answer=None):
        # seeds chosen so no number of one seat's answer is a substring of
        # the other's (A: 111 101 -110..-112 311 511 1611; B: 137 127 -370 337 1637)
        self.seeds = seeds or {sr.PID_A: 11, sr.PID_B: 37}
        self.own = set(self.seeds) if own is None else set(own)
        self.purged = set(purged)
        self.answer = answer
        self.loads, self.builds = [], []

    async def load(self, db, match_ids):
        self.loads.append(list(match_ids))
        assert len(match_ids) <= 24
        return {mid: [{"seat": pid, "other": "x", "rec": {"match": mid}, "purged": mid in self.purged}
                      for pid in sorted(self.own)] for mid in match_ids}

    def build(self, records, subject, *, only_met, source):
        self.builds.append((records[0]["rec"]["match"] if records else None, subject, only_met, source))
        assert only_met is True and source == "self"
        own = next((r for r in records if r["seat"] == subject), None)
        if own is None:
            return _empty("absent")
        if own["purged"]:
            return _empty("purged")
        if self.answer is not None:
            return self.answer
        return _answer(self.seeds[subject])

    def __call__(self):
        return self.load, self.build


@pytest.fixture
def ok_sessions(monkeypatch):
    async def _ok(request, steam_id, db):
        return steam_id in (sr.CALLER, sr.OPP, sr.OTHER, sr.XSTEAM, sr.YSTEAM, sr.GHOST,
                            sr.NOBODY, sr.BROADCAST)
    monkeypatch.setattr(main, "_strict_steam_session_ok", _ok)


@pytest.fixture
def reader(monkeypatch):
    r = Reader()
    monkeypatch.setattr(main, "_pstats_reader", r)
    return r


def _has_part(env):
    blob = json.dumps(env, default=str)
    return "pstats" in blob


# -- the bar's checks, each shared by its test (green) and its mutant (red) --------
# A7: a mutant test runs the SAME check its bar item's test runs and expects it
# to go red with that check's own message; the bar item's test is its control.

def _check_no_part(env, what):
    """A1: a body asked without the word carries no part."""
    assert not _has_part(env), f"A1: a body asked without the word holds the part ({what})"


def _check_viewer_gets_todays_body(plain, asked):
    """T11: the named-viewer form gets today's body, with no part."""
    assert not _has_part(asked), "T11: the part was built for a named viewer"
    assert asked == plain, "T11: the named viewer's body differs from today's"


def _check_own_numbers(env, asker, mine, theirs):
    """A2 (planted builder): the body is the asker's, holds the asker's
    seeded numbers and none of the other player's."""
    assert env["pstats_of"] == asker, "A2: the part names another owner"
    for g in env["games"]:
        p = g["pstats"]
        blob = json.dumps(p)
        for their in (theirs + 100, theirs + 90, -(theirs * 10), theirs + 300, theirs + 1600):
            assert str(their) not in blob, f"A2: the other player's number {their} is in the body"
        assert p["state"] == "ok" and p["hits"] == mine + 100, "A2: the part does not hold the asker's count"
        assert p["off"][0] == -(mine * 10) and p["aim"]["h"][0] == mine, "A2: the part does not hold the asker's numbers"


SELECTORS = (
    (sr.CALLER, {"series": sr.SERIES}), (sr.CALLER, {"match": sr.M1}),
    (sr.CALLER, {"session": sr.SESSION}), (sr.CALLER, {"sitting": sr.M1}),
    (sr.CALLER, {"sitting": sr.C1}), (sr.CALLER, {"sitting": sr.TM1}),
    (sr.CALLER, {"sitting": sr.FFA1}), (sr.CALLER, {"lobby": sr.FFA1}),
    (sr.CALLER, {"match": sr.TM1}), (sr.OPP, {"series": sr.SERIES}),
)


# -- A1: without the word, today's body -------------------------------------------

def test_a1_without_stats_every_answer_form_is_todays_body(ok_sessions, reader, monkeypatch):
    """A1: for every answer form the body without `stats` is the one the
    route returned before this lane (its return was `_report_fit({...})`):
    the same envelope, byte for byte, no part key, and the reader never ran."""
    ours = {}
    for who, sel in SELECTORS:
        env = sr._call(sr.FakeDb(), who, **sel)
        _check_no_part(env, sel)
        ours[(who, json.dumps(sel))] = sr._wire_bytes(env), json.dumps(env, default=str, sort_keys=False)
    ours_viewer = json.dumps(sr._call(sr.FakeDb(), sr.BROADCAST, sitting=sr.M1, viewer=sr.CALLER), default=str)
    assert reader.loads == [] and reader.builds == []
    # the base's return, over the same worlds
    monkeypatch.setattr(main, "_report_pstats_fit",
                        lambda db, stats, viewer, reader_, cpid, mode, games, env: _aw(main._report_fit(env)))
    for who, sel in SELECTORS:
        env = sr._call(sr.FakeDb(), who, **sel)
        assert ours[(who, json.dumps(sel))] == (sr._wire_bytes(env), json.dumps(env, default=str)), sel
    assert ours_viewer == json.dumps(sr._call(sr.FakeDb(), sr.BROADCAST, sitting=sr.M1, viewer=sr.CALLER),
                                     default=str)


async def _aw(value):
    return value


def test_a1_the_refusals_are_unchanged_by_the_word(ok_sessions, reader, monkeypatch):
    """A1: 400 / 403 / 404 answer the same with stats=1, or with any other
    value of the word, as without it."""
    for who, sel, code in ((sr.CALLER, {}, 400), (sr.CALLER, {"match": "not-a-uuid"}, 400),
                           (sr.OTHER, {"series": sr.SERIES}, 404),
                           (sr.CALLER, {"series": sr.SERIES, "viewer": sr.OPP}, 403)):
        for extra in ({}, {"stats": "1"}, {"stats": "2"}):
            with pytest.raises(HTTPException) as ei:
                sr._call(sr.FakeDb(), who, **sel, **extra)
            assert ei.value.status_code == code, (sel, extra)

    async def _no(request, steam_id, db):
        return False
    monkeypatch.setattr(main, "_strict_steam_session_ok", _no)
    with pytest.raises(HTTPException) as ei:
        sr._call(sr.FakeDb(), sr.CALLER, series=sr.SERIES, stats="1")
    assert ei.value.status_code == 401
    assert reader.loads == []


def test_a1_any_other_value_of_the_word_is_the_plain_report(ok_sessions, reader):
    """RULING-4 (successor of the former 400 case): only stats=1 asks for
    the part; any other value is read as if the word were absent, so the
    answer EQUALS the answer without it, byte for byte, and the reader is
    never asked. Control: stats=1 over the same world carries the part."""
    plain = sr._call(sr.FakeDb(), sr.CALLER, series=sr.SERIES)
    for other in ("0", "true", "", "11", "1 ", "2", "yes"):
        got = sr._call(sr.FakeDb(), sr.CALLER, series=sr.SERIES, stats=other)
        assert sr._wire_bytes(got) == sr._wire_bytes(plain), other
        assert json.dumps(got, default=str) == json.dumps(plain, default=str), other
        assert not _has_part(got), other
    assert reader.loads == [] and reader.builds == []
    assert _has_part(sr._call(sr.FakeDb(), sr.CALLER, series=sr.SERIES, stats="1"))


def test_a1_mutant_the_part_without_the_word_reds(ok_sessions, reader, monkeypatch):
    """A7 mutant 3: a route that attaches the part whatever the word is
    caught by A1's check (the part key in a body asked without it). Control:
    the same check on the real route, green."""
    _check_no_part(sr._call(sr.FakeDb(), sr.CALLER, series=sr.SERIES), "control")
    real = main._report_pstats_fit

    async def always(db, stats, viewer, reader_, cpid, mode, games, env):
        return await real(db, "1", viewer, reader_, cpid, mode, games, env)
    monkeypatch.setattr(main, "_report_pstats_fit", always)
    env = sr._call(sr.FakeDb(), sr.CALLER, series=sr.SERIES)
    with pytest.raises(AssertionError, match="A1: a body asked without the word holds the part"):
        _check_no_part(env, "mutant")


# -- A2 / T11: the part is the caller's ---------------------------------------------

def test_a2_each_player_gets_only_their_own_numbers(ok_sessions, reader):
    """A2: A and B each ask for the same series. Each body carries its own
    numbers (`pstats_of` is the asker) and none of the other's; the builder
    ran for the asker's players.id only."""
    a = sr._call(sr.FakeDb(), sr.CALLER, series=sr.SERIES, stats="1")
    builds_a = list(reader.builds)
    b = sr._call(sr.FakeDb(), sr.OPP, series=sr.SERIES, stats="1")
    assert a["pstats_v"] == 1
    assert {s for _, s, _, _ in builds_a} == {sr.PID_A}
    assert {s for _, s, _, _ in reader.builds[len(builds_a):]} == {sr.PID_B}
    _check_own_numbers(a, sr.CALLER, 11, 37)
    _check_own_numbers(b, sr.OPP, 37, 11)
    assert sorted(reader.loads[0]) == sorted(RANKED)


def test_a2_a_named_viewer_gets_todays_body_even_when_asking(ok_sessions, reader):
    """T11: the form that names a viewer gets today's body with no part, also
    with stats=1, and the reader is never asked."""
    plain = sr._call(sr.FakeDb(), sr.BROADCAST, sitting=sr.M1, viewer=sr.CALLER)
    asked = sr._call(sr.FakeDb(), sr.BROADCAST, sitting=sr.M1, viewer=sr.CALLER, stats="1")
    _check_viewer_gets_todays_body(plain, asked)
    assert reader.loads == [] and reader.builds == []


def test_a2_mutant_the_part_for_a_named_viewer_reds(ok_sessions, reader, monkeypatch):
    """A7 mutant 5: a tail that ignores the named viewer builds the part for
    the viewer's numbers on the broadcast account's request; T11's check
    reds on it. Control: the same check on the real route, green."""
    plain = sr._call(sr.FakeDb(), sr.BROADCAST, sitting=sr.M1, viewer=sr.CALLER)
    _check_viewer_gets_todays_body(
        plain, sr._call(sr.FakeDb(), sr.BROADCAST, sitting=sr.M1, viewer=sr.CALLER, stats="1"))
    real = main._report_pstats_fit

    async def for_viewer(db, stats, viewer, reader_, cpid, mode, games, env):
        return await real(db, stats, None, reader_, cpid, mode, games, env)
    monkeypatch.setattr(main, "_report_pstats_fit", for_viewer)
    asked = sr._call(sr.FakeDb(), sr.BROADCAST, sitting=sr.M1, viewer=sr.CALLER, stats="1")
    with pytest.raises(AssertionError, match="T11: the part was built for a named viewer"):
        _check_viewer_gets_todays_body(plain, asked)


def test_a2_mutant_the_part_for_the_other_seat_reds(ok_sessions, reader, monkeypatch):
    """A7 mutant 2: the part built for the opponent's players.id puts the
    opponent's seeded numbers in the caller's body, and A2's check reds on
    them. Control: the same check on the real route, green."""
    _check_own_numbers(sr._call(sr.FakeDb(), sr.CALLER, series=sr.SERIES, stats="1"), sr.CALLER, 11, 37)
    real = main._report_pstats_fit

    async def other_seat(db, stats, viewer, reader_, cpid, mode, games, env):
        return await real(db, stats, viewer, reader_, sr.PID_B, mode, games, env)
    monkeypatch.setattr(main, "_report_pstats_fit", other_seat)
    a = sr._call(sr.FakeDb(), sr.CALLER, series=sr.SERIES, stats="1")
    with pytest.raises(AssertionError, match="A2: the other player's number 137 is in the body"):
        _check_own_numbers(a, sr.CALLER, 11, 37)


# -- A2 with the REAL builder: only the loader's rows are planted ---------------------
# Both seats' records of one game, with disjoint values. The route calls
# main._cpe.player_block_aim (combat_player_events, R17) itself; the other
# seat's record comes FIRST in the loader's list, so a builder that read the
# first record instead of the subject's would show it.

def _seat_record(presses, contacts, total, rx_on):
    r = cfx.empty_record()
    r["b5_s"] = [cfx.named_row("b5_s", tb=tb, press=0, open=0, len=ln) for tb, ln in presses]
    r["b5_c"] = [cfx.named_row("b5_c", pid=1, cord=0, tc=tc, since_c=-1, own_since=-2) for tc in contacts]
    r["b5_tot"] = cfx.named_row("b5_tot", contacts=total)
    r["caps"] |= cm.CAPS_RX
    r["rx_s"] = [cfx.named_row("rx_s", onset=10, aim_on=v, first=v + 1, err=3) for v in rx_on]
    return r


# A: -50 (active) and -241 (active), 4 shots reached, reaction 211.
# B: -333 (active) and +23 (pressed after the contact), 9 shots reached, reaction 688.
_A_VALS = {"off": [-50, -241], "hits": 4, "rx": [211]}
_B_VALS = {"off": [-333, 23], "hits": 9, "rx": [688]}
_REC_A = _seat_record([(1000, 300), (3000, 300)], [1050, 3241], 4, [211])
_REC_B = _seat_record([(5000, 400), (7000, 100)], [5333, 6977], 9, [688])


def _real_builder_reader(builder, extra=None):
    async def load(db, match_ids):
        return {mid: [dict({"seat": sr.PID_B, "other": sr.PID_A, "rec": _REC_B, "purged": False}, **(extra or {})),
                      dict({"seat": sr.PID_A, "other": sr.PID_B, "rec": _REC_A, "purged": False}, **(extra or {}))]
                for mid in match_ids}
    return lambda: (load, builder)


def test_a5_no_room_text_in_any_byte_of_the_answer_with_and_without_the_word(ok_sessions, monkeypatch):
    """RULING-6, the room pin's purpose proved on the answer: the planted
    room text (sr.ROOM_SECRET) stands in the world's match rows and in every
    loader row the real builder is handed (as its attach key), and it is in
    no byte of the route's whole serialized answer, with stats=1 and
    without it. Control: the world carries the token, and the checker sees
    it in a body that holds it."""
    monkeypatch.setattr(main, "_pstats_reader",
                        _real_builder_reader(main._cpe.player_block_aim, {"attach_key": sr.ROOM_SECRET}))
    db = sr.FakeDb()
    assert sr.ROOM_SECRET in json.dumps(db.matches, default=str), "the token is planted in the rows"
    assert not sr._no_room_leak({"pstats": {"k": sr.ROOM_SECRET}})
    for extra in ({}, {"stats": "1"}):
        body = sr._call(sr.FakeDb(), sr.CALLER, series=sr.SERIES, **extra)
        assert _has_part(body) == bool(extra)
        wire = json.dumps(body, separators=(",", ":"), ensure_ascii=False, default=str)
        assert sr.ROOM_SECRET not in wire and sr.ROOM_SECRET not in json.dumps(body, default=str), extra
        assert sr._no_room_leak(body), extra


def _check_caller_part(env, mine, theirs):
    """A2 with the real builder: each game's part holds the caller's values
    and none of the other seat's."""
    assert env["games"], "no game"
    for g in env["games"]:
        p = g["pstats"]
        assert p["state"] == "ok", p
        rx = (p["rx"] or {}).get("on") or []
        assert not (set(p["off"]) & set(theirs["off"]) or p["hits"] == theirs["hits"]
                    or set(rx) & set(theirs["rx"])), \
            "A2 real builder: the other seat's numbers are in the caller's part"
        assert (p["off"], p["hits"], rx) == (mine["off"], mine["hits"], mine["rx"]), \
            "A2 real builder: the caller's part does not hold the caller's numbers"


def test_a2_the_real_builder_gives_each_caller_their_own_seat(ok_sessions, monkeypatch):
    """A2 through the route's part-building path with the REAL builder
    (main._cpe.player_block_aim) over both seats' records of each game; only
    the loader's rows are planted. Each asker's body holds that seat's values
    and none of the other's (the control of the mutant below)."""
    monkeypatch.setattr(main, "_pstats_reader", _real_builder_reader(main._cpe.player_block_aim))
    a = sr._call(sr.FakeDb(), sr.CALLER, series=sr.SERIES, stats="1")
    b = sr._call(sr.FakeDb(), sr.OPP, series=sr.SERIES, stats="1")
    assert len(a["games"]) == len(RANKED) == len(b["games"])
    _check_caller_part(a, _A_VALS, _B_VALS)
    _check_caller_part(b, _B_VALS, _A_VALS)
    assert [g["pstats"]["act"] for g in a["games"]] == [[1, 1]] * 3
    assert [g["pstats"]["act"] for g in b["games"]] == [[1, 0]] * 3


def test_a2_mutant_the_real_builder_asked_for_the_other_seat_reds(ok_sessions, monkeypatch):
    """A7 mutant 7: the real builder called with the other seat as subject
    puts the other seat's values in the caller's part, and the check reds for
    that reason. Control: the same check with the real builder, green."""
    monkeypatch.setattr(main, "_pstats_reader", _real_builder_reader(main._cpe.player_block_aim))
    _check_caller_part(sr._call(sr.FakeDb(), sr.CALLER, series=sr.SERIES, stats="1"), _A_VALS, _B_VALS)
    real = main._cpe.player_block_aim
    swap = {sr.PID_A: sr.PID_B, sr.PID_B: sr.PID_A}

    def other_seat(records, subject, **kw):
        return real(records, swap[str(subject)], **kw)
    monkeypatch.setattr(main, "_pstats_reader", _real_builder_reader(other_seat))
    a = sr._call(sr.FakeDb(), sr.CALLER, series=sr.SERIES, stats="1")
    with pytest.raises(AssertionError, match="A2 real builder: the other seat's numbers are in the caller's part"):
        _check_caller_part(a, _A_VALS, _B_VALS)


# -- A3: the five T2 cases, through the reshaping -------------------------------------

def _part(answer):
    recs = [{"seat": "me", "other": "you", "rec": {}, "purged": False}]
    return session_stats.pstats_game_part(recorded_mode=True, records=recs, subject="me",
                                   build=lambda r, s: answer)


def test_a3_a_press_with_no_shot_is_in_no_key_and_no_count():
    """T2 case 1: the builder (only_met=True) gives no such press; a stray
    `no_shot` key (the admin form) is read by nothing here."""
    ans = _answer(5, n_press=2)
    ans["no_shot"] = [{"start": 123}, {"start": 456}]
    p = _part(ans)
    assert len(p["off"]) == 2 and "123" not in json.dumps(p) and "456" not in json.dumps(p)
    assert "no_shot" not in p


def test_a3_blocked_early_contact_only_and_late_presses():
    """T2 cases 2-5: a press active at the contact is a line of the active
    form and counted in `on`; a just-too-early press is a line of the other
    form; a contact that met no press is counted in `hits`, with no line; a
    press after the contact is a positive offset."""
    ans = {"record": "present", "cut": False,
           "contacts": {"total": 4, "listed": 4, "active": 1, "no_press": 1},
           "presses": [{"offset_ms": -90, "active": True, "contacts": 1},
                       {"offset_ms": -260, "active": False, "contacts": 1},
                       {"offset_ms": 30, "active": False, "contacts": 1}],
           "aim": {"volley": None, "reaction": {"collected": False, "omitted": 0, "rows": []}},
           "cycles": []}
    p = _part(ans)
    assert p["off"] == [-90, -260, 30] and p["act"] == [1, 0, 0]
    assert p["hits"] == 4 and p["drawn"] == 4 and p["on"] == 1
    assert p["mid"] == -90, "the lower middle, an observed value"
    assert p["aim"] is None and p["rx"] is None and p["cyc"] is None and p["rl"] is None


def test_a3_reaction_cycles_and_reloads_are_reshaped_flat():
    p = _part(_answer(3))
    assert p["rx"] == {"on": [303], "first": [503]}, "a None (not reached) is dropped"
    assert p["cyc"] == {"units": [3], "mag": [6]} and p["rl"] == [1603], "complete cycles only"
    assert all(isinstance(v, list) for v in (p["off"], p["act"], p["aim"]["h"]))
    for v in p.values():
        if isinstance(v, list):
            assert all(isinstance(x, int) for x in v), "no nested arrays"


# -- A4: the state words ----------------------------------------------------------------

def _check_state_order(part_fn):
    """T5's order check over a pstats_game_part (the real one, or a mutant)."""
    def call(**kw):
        base = dict(recorded_mode=True, records=[{"seat": "me", "purged": False}], subject="me",
                    build=lambda r, s: _answer(1))
        base.update(kw)
        return part_fn(**base)
    assert call(recorded_mode=False) == {"state": "mode"}, "T5: a game of another mode is not mode"
    assert call(recorded_mode=False, build=lambda r, s: _empty("purged")) == {"state": "mode"}, \
        "T5: mode is decided before gone"
    return call


def _mutant_gone_before_mode():
    """A7 mutant 6: session_stats with its mode test moved after the purged
    test (gone decided before mode), built from the module's own source."""
    import inspect
    src = inspect.getsource(session_stats)
    mode = '    if not recorded_mode:\n        return {"state": "mode"}\n'
    anchor = '    if word != "present":\n'
    assert src.count(mode) == 1 and src.count(anchor) == 1
    ns = {}
    exec(compile(src.replace(mode, "").replace(anchor, mode + anchor), "session_stats_mutant6", "exec"), ns)
    return ns["pstats_game_part"]


def test_a4_mutant_gone_before_mode_reds():
    """A7 mutant 6: deciding gone before mode reds T5's order check, for that
    reason; control: the same check on the real module, green."""
    _check_state_order(session_stats.pstats_game_part)
    with pytest.raises(AssertionError, match="T5: mode is decided before gone"):
        _check_state_order(_mutant_gone_before_mode())


def test_a4_each_state_is_decided_in_order():
    """T5: mode, then the reader's record word (absent: none, purged: gone,
    present: ok); a cut record keeps its bar; an unknown word is none."""
    call = _check_state_order(session_stats.pstats_game_part)
    assert call(build=lambda r, s: _empty("absent")) == {"state": "none"}
    assert call(build=lambda r, s: dict(_answer(1), record="later-word")) == {"state": "none"}
    assert call(build=lambda r, s: _empty("purged")) == {"state": "gone"}, "no count the reader did not give"
    gone = dict(_empty("purged"), contacts={"total": 12})
    assert call(build=lambda r, s: gone) == {"state": "gone", "hits": 12}
    cut = call(build=lambda r, s: _answer(1, cut=True))
    assert cut["state"] == "ok" and cut["cut"] == 1 and cut["off"]
    seen = []
    call(recorded_mode=False, build=lambda r, s: seen.append(1))
    assert seen == [], "a game of another mode never asks the builder"


def test_a4_the_route_says_mode_for_casual_games_and_never_asks_the_reader(ok_sessions, reader):
    env = sr._call(sr.FakeDb(), sr.CALLER, session=sr.SESSION, stats="1")
    assert [g["pstats"] for g in env["games"]] == [{"state": "mode"}] * len(env["games"])
    team = sr._call(sr.FakeDb(), sr.CALLER, match=sr.TM1, stats="1")
    assert team["games"][0]["pstats"] == {"state": "mode"}
    assert reader.loads == [] and reader.builds == [], "the reader is imported only for a ranked 1v1 game"


def test_a4_the_route_says_none_and_gone(ok_sessions, monkeypatch):
    r = Reader(own=[sr.PID_B], purged=())
    monkeypatch.setattr(main, "_pstats_reader", r)
    env = sr._call(sr.FakeDb(), sr.CALLER, series=sr.SERIES, stats="1")
    assert [g["pstats"]["state"] for g in env["games"]] == ["none"] * 3
    r2 = Reader(purged=(sr.M2,))
    monkeypatch.setattr(main, "_pstats_reader", r2)
    env = sr._call(sr.FakeDb(), sr.CALLER, series=sr.SERIES, stats="1")
    by = {g["match_id"]: g["pstats"] for g in env["games"]}
    assert by[sr.M2] == {"state": "gone"} and by[sr.M1]["state"] == "ok"


# -- A5: asking never costs a game; the bound holds --------------------------------------

def _ranked_worst(card_prefix=None):
    db = sr._worst_1v1_world(card_prefix=card_prefix)
    for m in db.matches:
        m["is_ranked"] = True
    return db


def _max_answer():
    return {"record": "present", "cut": True,
            "contacts": {"total": 99999, "listed": 64, "active": 64, "no_press": 0},
            "presses": [{"offset_ms": -1999 + i, "active": True, "contacts": 3} for i in range(64)],
            "aim": {"volley": {"n": 99999, "mean": 1.0, "sd": 1.0, "no_sight": 0, "hist": [99999] * 16},
                    "reaction": {"collected": True, "omitted": 0,
                                 "rows": [{"aim_on": 99999, "first": 99999, "err": 9} for _ in range(48)]}},
            "cycles": [{"units": 99, "vol": 1, "mag": 99, "regen": 0, "reload_ms": 99999, "complete": True}
                       for _ in range(160)]}


def _strip(env):
    out = json.loads(json.dumps(env, default=str))
    out.pop("pstats_v", None)
    out.pop("pstats_of", None)
    for g in out["games"]:
        g.pop("pstats", None)
    return out


def _same_games_bound_and_greedy(plain, asked):
    """T10's three checks: the same games and game objects as the body
    without `stats`; the bound held as the route measures it; "omit" only on
    games older than every game with its part, and only when the next part
    would not have fitted."""
    assert [g["match_id"] for g in asked["games"]] == [g["match_id"] for g in plain["games"]], \
        "T10: asking changed the games kept"
    assert _strip(asked) == json.loads(json.dumps(plain, default=str)), "T10: asking changed a game object"
    size = sr._wire_bytes(asked)
    assert size <= main._REPORT_MAX_BYTES, size
    states = [g["pstats"]["state"] for g in asked["games"]]
    assert set(states) <= {"ok", "omit"}
    assert states == sorted(states, key=lambda s: s == "ok"), "omit only on the oldest games"
    if "omit" in states:
        ok_part = next(g["pstats"] for g in asked["games"] if g["pstats"]["state"] == "ok")
        grow = sr._wire_bytes(ok_part) - sr._wire_bytes(session_stats.PSTATS_OMIT)
        assert size + grow > main._REPORT_MAX_BYTES, "a part that fitted was left out"
    return states


@pytest.mark.parametrize("prefix", [None, "\U0001F600" * 60])
def test_a5_the_largest_case_keeps_the_same_games_within_the_bound(ok_sessions, monkeypatch, prefix):
    """T10 at the largest case: 30 ranked games, 24 kept, every list of every
    part at its record limit (64 presses, 16 bins, 48 reaction rows, 160
    cycles); with four-byte card names the body without the part is already
    near the bound and its fit kept fewer games."""
    monkeypatch.setattr(main, "_pstats_reader", Reader(answer=_max_answer()))
    world = _ranked_worst(prefix)
    plain = sr._call(world, sr.CALLER, session=sr.BIG_SESSION)
    asked = sr._call(world, sr.CALLER, session=sr.BIG_SESSION, stats="1")
    states = _same_games_bound_and_greedy(plain, asked)
    assert states[-1] == "ok", "the newest game has its part"
    if prefix is None:
        assert len(states) == 24
    ok = [g["pstats"] for g in asked["games"] if g["pstats"]["state"] == "ok"]
    assert all(len(p["off"]) == 64 and len(p["rx"]["on"]) == 48 and len(p["rl"]) == 160 for p in ok)


def _tight(monkeypatch, world, room):
    """Set the bound `room` bytes above the body without the part, so the
    fit keeps every game and only some parts can follow."""
    plain = sr._call(world, sr.CALLER, session=sr.BIG_SESSION)
    monkeypatch.setattr(main, "_REPORT_MAX_BYTES", sr._wire_bytes(plain) + room)
    return plain


def test_a5_under_a_tight_bound_the_parts_that_do_not_fit_say_omit(ok_sessions, monkeypatch):
    monkeypatch.setattr(main, "_pstats_reader", Reader(answer=_max_answer()))
    world = _ranked_worst()
    plain = _tight(monkeypatch, world, 5000)
    asked = sr._call(world, sr.CALLER, session=sr.BIG_SESSION, stats="1")
    states = _same_games_bound_and_greedy(plain, asked)
    assert states.count("ok") == 1 and states[-1] == "ok" and states.count("omit") == 23, states


def test_a5_mutant_the_part_attached_before_the_fit_costs_games(ok_sessions, monkeypatch):
    """A7 mutant 4 (T10): attach first, fit after, and the fit drops games the
    body without the part keeps; A5's own check reds on the games kept.
    Control: the same check on the real route under the same bound, green."""
    monkeypatch.setattr(main, "_pstats_reader", Reader(answer=_max_answer()))
    world = _ranked_worst()
    plain = _tight(monkeypatch, world, 5000)
    _same_games_bound_and_greedy(plain, sr._call(world, sr.CALLER, session=sr.BIG_SESSION, stats="1"))

    async def before(db, stats, viewer, reader_, cpid, mode, games, env):
        parts = {str(g["id"]): session_stats.pstats_game_part(
            recorded_mode=True, records=[{"seat": cpid, "purged": False}], subject=cpid,
            build=lambda r, s: _max_answer()) for g in games}
        for g in env["games"]:
            g["pstats"] = parts[g["match_id"]]
        return main._report_fit(env)
    monkeypatch.setattr(main, "_report_pstats_fit", before)
    asked = sr._call(world, sr.CALLER, session=sr.BIG_SESSION, stats="1")
    assert len(asked["games"]) < len(plain["games"])
    with pytest.raises(AssertionError, match="T10: asking changed the games kept"):
        _same_games_bound_and_greedy(plain, asked)


def test_a5_attach_is_exact_and_gives_up_cleanly():
    """The running size in attach() equals the measured one; when not even
    the omit form fits the envelope goes back without the part."""
    env = {"v": 1, "games": [{"match_id": "a"}, {"match_id": "b"}], "games_omitted": 0}
    parts = {"a": {"state": "ok", "off": [1, 2, 3]}, "b": {"state": "mode"}}
    out = session_stats.attach_pstats(json.loads(json.dumps(env)), parts, "7", max_bytes=10 ** 6,
                               wire_bytes=sr._wire_bytes)
    assert out["games"][0]["pstats"] == parts["a"] and out["games"][1]["pstats"] == parts["b"]
    full = sr._wire_bytes(out)
    tight = session_stats.attach_pstats(json.loads(json.dumps(env)), parts, "7", max_bytes=full - 1,
                                 wire_bytes=sr._wire_bytes)
    assert tight["games"][1]["pstats"] == {"state": "mode"} and tight["games"][0]["pstats"] == {"state": "omit"}
    assert sr._wire_bytes(tight) <= full - 1
    exact = session_stats.attach_pstats(json.loads(json.dumps(env)), parts, "7", max_bytes=full,
                                 wire_bytes=sr._wire_bytes)
    assert exact == out
    none = session_stats.attach_pstats(json.loads(json.dumps(env)), parts, "7", max_bytes=10,
                                wire_bytes=sr._wire_bytes)
    assert none == env


# -- A5 / T8: the census ------------------------------------------------------------------

_TAIL_MARK = '# -- The Session report\'s "Your play" part (SESSION-STATS-1)'
_PRIVATE = ("review_rules", "admin_evidence", "verdict", "rule_id", "family", "families")


def _tail():
    src = (API / "main.py").read_text(encoding="utf-8")
    assert src.count(_TAIL_MARK) == 1
    return src[src.index(_TAIL_MARK):]


def _imports(tree):
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            out.add(node.module or "")
    return out


def _code_words(tree):
    words = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            words.append(node.id)
        elif isinstance(node, ast.Attribute):
            words.append(node.attr)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            words.append(node.value)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            words.append(node.name)
    return " ".join(words).lower()


def test_a5_census_the_part_reads_no_rules_module_and_no_verdict_adapter():
    """T8: session_stats imports nothing; the route's tail imports
    session_stats only and reads the one reader through `_cpe` (the module
    joined the combat_evidence import line, RULING-3); neither names a rule,
    a verdict, a family or the admin report in its code."""
    mod = ast.parse((API / "session_stats.py").read_text(encoding="utf-8"))
    tail = ast.parse(_tail())
    _check_census(mod, tail)
    assert main._cpe.__name__ == "combat_player_events"
    assert main._pstats_reader() == (main._cpe.combat_records_for_matches, main._cpe.player_block_aim)


def _check_census(mod, tail):
    """T8's census over the module's tree and the route tail's tree."""
    assert _imports(mod) == set(), "T8: session_stats has an import line"
    assert _imports(tail) == {"session_stats"}, "T8: the route's tail imports more than session_stats"
    for tree in (mod, tail):
        text = _code_words(tree)
        for word in _PRIVATE:
            assert word not in text, "T8: a private word in the code: " + word


@pytest.mark.parametrize("which, src, reason", [
    ("mod", "import review_rules\n", "T8: session_stats has an import line"),
    ("tail", "import session_stats\nfrom admin_evidence_verdict import x\n",
     "T8: the route's tail imports more than session_stats"),
    ("mod", "x = 'verdict'\n", "T8: a private word in the code: verdict"),
])
def test_a5_census_mutants_red_the_census_check(which, src, reason):
    """A7: three planted mutants of the census's input (a rules import in the
    module, a verdict adapter import in the tail, a private word in the
    code), each red in the census's own check for its own reason; control:
    the planted clean pair, green (the real pair is the census test above)."""
    clean_mod, clean_tail = ast.parse("x = 1\n"), ast.parse("import session_stats\n")
    _check_census(clean_mod, clean_tail)
    mod, tail = (ast.parse(src), clean_tail) if which == "mod" else (clean_mod, ast.parse(src))
    with pytest.raises(AssertionError, match=re.escape(reason)):
        _check_census(mod, tail)


def test_the_tail_is_appended_and_the_route_changes_two_lines():
    """T9: the route's only in-place changes are its parameter line and its
    return; its selector check is the base's line again (RULING-4: no 400
    for another value of the word); the new code is the file's tail."""
    src = (API / "main.py").read_text(encoding="utf-8")
    assert "viewer: str | None = None, stats: str | None = None," in src
    assert "    if len(chosen) != 1:\n" in src.replace("\r\n", "\n")
    assert "stats not in" not in src[:src.index(_TAIL_MARK)]
    assert 'if stats != "1" or viewer is not None:' in src[src.index(_TAIL_MARK):]
    assert "return await _report_pstats_fit(db, stats, viewer, reader, cpid, mode, games, {" in src
    assert src.index("async def get_set_report(") < src.index(_TAIL_MARK)
    assert src.rstrip().endswith("wire_bytes=_report_wire_bytes)")
    assert re.search(r"def _report_pstats_fit\(", src[:src.index(_TAIL_MARK)]) is None
    lines = src.replace("\r\n", "\n").split("\n")
    # Q5 (RULING-3): the reader's module joins the combat_evidence import line
    # and its statement joins the _REPORT_CARD_STATEMENTS binding line.
    assert lines[42] == "import combat_evidence as _cbev, combat_player_events as _cpe"
    assert lines[82160].startswith("_REPORT_CARD_STATEMENTS = {") and lines[82160].endswith(
        "; _REPORT_COMBAT_RECORDS_SQL = _cpe.COMBAT_RECORDS_FOR_MATCHES_SQL")


def test_q5_the_readers_statement_is_named_to_the_health_probe():
    """Q5: the loader's statement constant lives in combat_player_events; its
    NAME joins the probe's named set here, so /health analyses it."""
    assert main._REPORT_COMBAT_RECORDS_SQL is main._cpe.COMBAT_RECORDS_FOR_MATCHES_SQL
    assert main._SESSION_REPORT_NAMED["_REPORT_COMBAT_RECORDS_SQL"] is main._REPORT_COMBAT_RECORDS_SQL
    assert main._REPORT_COMBAT_RECORDS_SQL in main._SESSION_REPORT_STATEMENTS
    assert "EXISTS (" + main._REPORT_COMBAT_RECORDS_SQL + ")" in main._SESSION_REPORT_PROBE
    assert {"ids", "n"} <= set(main._SESSION_REPORT_BINDS)

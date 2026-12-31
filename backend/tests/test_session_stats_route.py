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

import aim_normal
import combat_evidence_fixtures as cfx
import combat_measures as cm
import main
import report_play
import session_stats
import test_session_report as sr

API = Path(__file__).resolve().parents[1] / "api"
RANKED = (sr.M1, sr.M2, sr.M3)          # the ranked 1v1 series SERIES of A and B
SEED_A, SEED_B = 4111, 7337


def _seeded(seed):
    """The numbers of _answer(seed) that carry the seed (hits, drawn, on,
    the first press, aim n and bin 0, the reaction values, the reload)."""
    return {seed + 100, seed + 90, seed + 1, -(seed * 10), seed + 7, seed, seed + 300, seed + 500,
            seed + 1600}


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
        # seeds chosen so every seeded number of one seat's answer is a value
        # no other number of the world takes (_seeded above; the plain body
        # holds none of them, a test's precondition)
        self.seeds = seeds or {sr.PID_A: SEED_A, sr.PID_B: SEED_B}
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


@pytest.fixture(autouse=True)
def _no_band_in_memory():
    """R-008's band and usual ranges are kept in memory between requests: each test starts without them."""
    aim_normal._AN_CACHE.clear()
    yield
    aim_normal._AN_CACHE.clear()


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


def _values(obj):
    """Every scalar value of a JSON tree (numbers and strings, keys aside)."""
    if isinstance(obj, dict):
        for v in obj.values():
            yield from _values(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _values(v)
    elif not isinstance(obj, bool) and obj is not None:
        yield obj


def _outside(env):
    """Every scalar value of the body outside the `pstats` lists."""
    out = json.loads(json.dumps(env, default=str))
    for g in out["games"]:
        g.pop("pstats", None)
    return set(_values(out))


def _check_parts(env, asker, other, seeds):
    """FORM B, A2 (planted builder): every game's list holds one part per
    participant, the asker's first, each named by its body id only; each
    player's seeded numbers stand in that player's own part and in NO other
    value of the body (every number and string of the rest compared)."""
    assert env["pstats_v"] == 2 and "pstats_of" not in env, "FORM B: the part's form word"
    names = {p["id"] for p in env["players"]}
    for gi, g in enumerate(env["games"]):
        parts = g["pstats"]
        assert [p["of"] for p in parts] == [asker, other], "T7: the asker's part is not first"
        assert {p["of"] for p in parts} <= names, "T7: a part names a player the body does not"
        for pi, (who, seed) in enumerate(((asker, seeds[asker]), (other, seeds[other]))):
            p = parts[pi]
            mine = set(_values(p))
            assert p["state"] == "ok" and _seeded(seed) <= mine, \
                f"A2: {who}'s part does not hold {who}'s planted values"
            for qi, q in enumerate(parts):
                if qi != pi:
                    assert not (_seeded(seed) & set(_values(q))), \
                        f"A2: {who}'s planted values are in the other player's part"
            assert not (_seeded(seed) & _outside(env)), f"A2: {who}'s planted values stand outside {who}'s part"


SELECTORS = (
    (sr.CALLER, {"series": sr.SERIES}), (sr.CALLER, {"match": sr.M1}),
    (sr.CALLER, {"session": sr.SESSION}), (sr.CALLER, {"sitting": sr.M1}),
    (sr.CALLER, {"sitting": sr.C1}), (sr.CALLER, {"sitting": sr.TM1}),
    (sr.CALLER, {"sitting": sr.FFA1}), (sr.CALLER, {"lobby": sr.FFA1}),
    (sr.CALLER, {"match": sr.TM1}), (sr.OPP, {"series": sr.SERIES}),
)


# -- A1: without the word, today's body -------------------------------------------

def test_a1_without_the_word_the_route_returns_its_own_plain_fit_and_never_asks_the_reader(ok_sessions, reader,
                                                                                          monkeypatch):
    """A1, within this tree (RULING-16 F-C): for every answer form the body
    without `stats` equals, byte for byte, the body of the same route with
    its tail swapped for `_report_fit` alone; it holds no part key, and the
    reader never ran. Against the base commit's own bodies:
    test_a1_without_the_word_every_answer_form_is_the_base_commits_own_body."""
    ours = {}
    for who, sel in SELECTORS:
        env = sr._call(sr.FakeDb(), who, **sel)
        _check_no_part(env, sel)
        ours[(who, json.dumps(sel))] = sr._wire_bytes(env), json.dumps(env, default=str, sort_keys=False)
    ours_viewer = json.dumps(sr._call(sr.FakeDb(), sr.BROADCAST, sitting=sr.M1, viewer=sr.CALLER), default=str)
    assert reader.loads == [] and reader.builds == []
    # the base's return, over the same worlds
    monkeypatch.setattr(main, "_report_pstats_fit",
                        lambda db, stats, viewer, reader_, cpid, mode, games, bc, env: _aw(main._report_fit(env)))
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
        seen = []
        for extra in ({}, {"stats": "1"}, {"stats": "2"}):
            with pytest.raises(HTTPException) as ei:
                sr._call(sr.FakeDb(), who, **sel, **extra)
            assert ei.value.status_code == code, (sel, extra)
            seen.append(json.dumps([ei.value.status_code, ei.value.detail, ei.value.headers]))
        assert len(set(seen)) == 1, ("T7: a non-participant's answer moved with the word", sel)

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

    async def always(db, stats, viewer, reader_, cpid, mode, games, bc, env):
        return await real(db, "1", viewer, reader_, cpid, mode, games, bc, env)
    monkeypatch.setattr(main, "_report_pstats_fit", always)
    env = sr._call(sr.FakeDb(), sr.CALLER, series=sr.SERIES)
    with pytest.raises(AssertionError, match="A1: a body asked without the word holds the part"):
        _check_no_part(env, "mutant")


# -- A2 / T11: the part is the caller's ---------------------------------------------

_SEEDS = {sr.CALLER: SEED_A, sr.OPP: SEED_B}


def test_fix1_each_ranked_games_players_are_its_scores_keys_in_the_of_form(ok_sessions, reader):
    """RULING-17 FIX 1: for each ranked 1v1 game of the body with the word, the
    names its parts carry (`of`) are exactly the keys of that game's `scores`,
    so the client can keep a lane for a player whose part did not come."""
    body = sr._call(sr.FakeDb(), sr.CALLER, series=sr.SERIES, stats="1")
    ranked = [g for g in body["games"] if g["match_id"] in {str(m) for m in RANKED}]
    assert len(ranked) == len(RANKED)
    for g in ranked:
        assert sorted(p["of"] for p in g["pstats"]) == sorted(g["scores"]), \
            "FIX 1: a ranked game's scores do not name its two players as `of` does"
        assert len(g["scores"]) == 2


def test_a2_each_player_sees_both_parts_each_from_its_own_record(ok_sessions, reader):
    """FORM B, A2: A and B each ask for the same series. Each body holds one
    part per participant, the asker's first; each player's planted values
    stand in that player's part and in no other value of the body; the
    builder ran once per participant and game, for that player's players.id,
    with source="self". Precondition: the plain body holds no planted value."""
    plain = sr._call(sr.FakeDb(), sr.CALLER, series=sr.SERIES)
    assert not ((_seeded(SEED_A) | _seeded(SEED_B)) & set(_values(plain))), "the seeds are not distinct"
    a = sr._call(sr.FakeDb(), sr.CALLER, series=sr.SERIES, stats="1")
    builds_a = list(reader.builds)
    b = sr._call(sr.FakeDb(), sr.OPP, series=sr.SERIES, stats="1")
    assert sorted((m, s) for m, s, _, _ in builds_a) == sorted((m, p) for m in RANKED
                                                                for p in (sr.PID_A, sr.PID_B))
    assert len(reader.builds) == 2 * len(builds_a) == 12
    _check_parts(a, sr.CALLER, sr.OPP, _SEEDS)
    _check_parts(b, sr.OPP, sr.CALLER, _SEEDS)
    # both participants see the same two columns, each in its own place
    for ga, gb in zip(a["games"], b["games"]):
        assert ga["pstats"] == list(reversed(gb["pstats"]))
    assert sorted(reader.loads[0]) == sorted(RANKED)


def _swap_numbers(real):
    """Mutant: each part keeps its name but carries the other part's numbers."""
    def parts(**kw):
        out = real(**kw)
        if len(out) == 2:
            a, b = out
            out = [dict(b, of=a["of"]), dict(a, of=b["of"])]
        return out
    return parts


def _swap_order(real):
    """Mutant: the other player's part first."""
    return lambda **kw: list(reversed(real(**kw)))


@pytest.mark.parametrize("mutant, reason", [
    (_swap_numbers, "A2: " + sr.CALLER + "'s part does not hold " + sr.CALLER + "'s planted values"),
    (_swap_order, "T7: the asker's part is not first"),
])
def test_a2_mutant_the_two_parts_swapped_reds(ok_sessions, reader, monkeypatch, mutant, reason):
    """A7, FORM B: a tail that swaps the two parts (the numbers under the
    other name, or the other player's part first) reds A2's check for that
    reason. Control: the same check on the real route, green."""
    _check_parts(sr._call(sr.FakeDb(), sr.CALLER, series=sr.SERIES, stats="1"), sr.CALLER, sr.OPP, _SEEDS)
    monkeypatch.setattr(main._session_stats, "pstats_game_parts", mutant(session_stats.pstats_game_parts))
    a = sr._call(sr.FakeDb(), sr.CALLER, series=sr.SERIES, stats="1")
    with pytest.raises(AssertionError, match=re.escape(reason)):
        _check_parts(a, sr.CALLER, sr.OPP, _SEEDS)


#   (T11's two tests of the named-viewer form, and mutant 5, are replaced by
#   T12's tests at the end of this file: RULING-10.)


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
        if extra:   # FORM B: both parts were built over the planted rows
            assert [[p["state"] for p in g["pstats"]] for g in body["games"]] == [["ok", "ok"]] * 3
        wire = json.dumps(body, separators=(",", ":"), ensure_ascii=False, default=str)
        assert sr.ROOM_SECRET not in wire and sr.ROOM_SECRET not in json.dumps(body, default=str), extra
        assert sr._no_room_leak(body), extra


def _check_real_parts(env, asker, vals):
    """FORM B, A2 with the real builder: each game's list holds the asker's
    part first, then the other's; each part holds exactly its own seat's
    values (from that seat's own record) and none of the other seat's."""
    assert env["games"], "no game"
    for g in env["games"]:
        assert g["pstats"][0]["of"] == asker, "T7: the asker's part is not first"
        for p in g["pstats"]:
            who, other = p["of"], next(o for o in vals if o != p["of"])
            assert p["state"] == "ok", p
            rx = (p["rx"] or {}).get("on") or []
            theirs = vals[other]
            assert not (set(p["off"]) & set(theirs["off"]) or p["hits"] == theirs["hits"]
                        or set(rx) & set(theirs["rx"])), \
                "A2 real builder: the other seat's numbers are in a player's part"
            mine = vals[who]
            assert (p["off"], p["hits"], rx) == (mine["off"], mine["hits"], mine["rx"]), \
                "A2 real builder: a player's part does not hold that player's own record's numbers"


_VALS = {sr.CALLER: _A_VALS, sr.OPP: _B_VALS}


def test_a2_the_real_builder_gives_each_part_its_own_seat(ok_sessions, monkeypatch):
    """FORM B, A2 through the route's part-building path with the REAL
    builder (main._cpe.player_block_aim) over both seats' records of each
    game; only the loader's rows are planted. Each part holds its own seat's
    values (the control of the two mutants below)."""
    monkeypatch.setattr(main, "_pstats_reader", _real_builder_reader(main._cpe.player_block_aim))
    a = sr._call(sr.FakeDb(), sr.CALLER, series=sr.SERIES, stats="1")
    b = sr._call(sr.FakeDb(), sr.OPP, series=sr.SERIES, stats="1")
    assert len(a["games"]) == len(RANKED) == len(b["games"])
    _check_real_parts(a, sr.CALLER, _VALS)
    _check_real_parts(b, sr.OPP, _VALS)
    assert [[p["act"] for p in g["pstats"]] for g in a["games"]] == [[[1, 1], [1, 0]]] * 3
    assert [[p["act"] for p in g["pstats"]] for g in b["games"]] == [[[1, 0], [1, 1]]] * 3


def _other_seat(real):
    swap = {sr.PID_A: sr.PID_B, sr.PID_B: sr.PID_A}
    return lambda records, subject, **kw: real(records, swap[str(subject)], **kw)


def _measured_by_the_other(real, only):
    """Mutant: the part of `only` built from what the OTHER player's game
    measured about them (source="meas")."""
    def build(records, subject, **kw):
        if str(subject) == only:
            kw["source"] = "meas"
        return real(records, subject, **kw)
    return build


@pytest.mark.parametrize("mutant, reason", [
    (_other_seat, "A2 real builder: the other seat's numbers are in a player's part"),
    (lambda real: _measured_by_the_other(real, sr.PID_A),
     "A2 real builder: a player's part does not hold that player's own record's numbers"),
    (lambda real: _measured_by_the_other(real, sr.PID_B),
     "A2 real builder: a player's part does not hold that player's own record's numbers"),
], ids=["builder-asked-for-the-other-seat", "asker-part-from-the-other-game", "other-part-from-the-other-game"])
def test_a2_mutant_a_part_from_another_record_reds(ok_sessions, monkeypatch, mutant, reason):
    """A7, FORM B: the real builder asked for the other seat, or either
    part built from the other game's measurement of that player
    (source="meas"), reds the check for that reason. Control: the same
    check with the real builder, green."""
    monkeypatch.setattr(main, "_pstats_reader", _real_builder_reader(main._cpe.player_block_aim))
    _check_real_parts(sr._call(sr.FakeDb(), sr.CALLER, series=sr.SERIES, stats="1"), sr.CALLER, _VALS)
    monkeypatch.setattr(main, "_pstats_reader", _real_builder_reader(mutant(main._cpe.player_block_aim)))
    a = sr._call(sr.FakeDb(), sr.CALLER, series=sr.SERIES, stats="1")
    with pytest.raises(AssertionError, match=re.escape(reason)):
        _check_real_parts(a, sr.CALLER, _VALS)


# -- FORM B: the never-carried list, planted in both records --------------------------
# DESIGN.md section 2's list: no `why`, `excess`, verdict, finding, rule id,
# revision word, `b5_h`, `b5_o`, `b5_r`, push, chain, velocity, death or
# bullet-path section reaches either part.

_NEVER = ("why", "excess", "verdict", "finding", "rule", "rev", "b5_h", "b5_o", "b5_r",
          "push", "chain", "vel", "death", "path", "no_shot")


def _never_tokens(who):
    return {k: "NEVER_%s_%s" % (k.upper(), who) for k in _NEVER}


def test_formb_the_never_carried_list_reaches_neither_part(ok_sessions, monkeypatch):
    """FORM B: a token for every entry of the never-carried list planted in
    BOTH players' builder answers and in BOTH records the real builder
    reads; no token is in any byte of the answer, and both parts are built
    (control: the token stands in what was planted)."""
    class Planted(Reader):
        def build(self, records, subject, *, only_met, source):
            out = dict(super().build(records, subject, only_met=only_met, source=source))
            out.update(_never_tokens(subject))
            return out
    r = Planted()
    monkeypatch.setattr(main, "_pstats_reader", r)
    body = sr._call(sr.FakeDb(), sr.CALLER, series=sr.SERIES, stats="1")
    wire = json.dumps(body, default=str)
    assert {s for _, s, _, _ in r.builds} == {sr.PID_A, sr.PID_B}
    assert all(p["state"] == "ok" for g in body["games"] for p in g["pstats"])
    for who in (sr.PID_A, sr.PID_B):
        assert "NEVER_" not in wire and "NEVER_WHY_" + who in json.dumps(_never_tokens(who))
    rec_a, rec_b = dict(_REC_A, **_never_tokens("A")), dict(_REC_B, **_never_tokens("B"))

    async def load(db, match_ids):
        return {mid: [{"seat": sr.PID_B, "other": sr.PID_A, "rec": rec_b, "purged": False},
                      {"seat": sr.PID_A, "other": sr.PID_B, "rec": rec_a, "purged": False}]
                for mid in match_ids}
    monkeypatch.setattr(main, "_pstats_reader", lambda: (load, main._cpe.player_block_aim))
    body = sr._call(sr.FakeDb(), sr.CALLER, series=sr.SERIES, stats="1")
    _check_real_parts(body, sr.CALLER, _VALS)
    assert "NEVER_" not in json.dumps(body, default=str)


# -- FORM B: a player the body shows as a deleted account ---------------------------------

_DELETED_ID = "deleted_0a1b2c3d"


def _world_with_b_deleted():
    """The world with B's account deleted the way the account deletion
    writes it (main.py: steam_id becomes the placeholder, the name the
    deleted-user label); B's rows in the games stay."""
    players = [dict(p, steam_id=_DELETED_ID, display_name="[Deleted User]")
               if str(p["id"]) == sr.PID_B else p for p in sr.PLAYERS]
    return sr.FakeDb(players=players)


def _check_deleted_left_out(body, reader_):
    """The deleted player's part names them as the body does and carries no
    number; no planted value of their record reaches any byte; the builder
    was never called for them; the asker's part is whole."""
    assert _DELETED_ID in {p["id"] for p in body["players"]}, "the body shows the deleted account"
    for g in body["games"]:
        assert g["pstats"][1] == {"of": _DELETED_ID, "state": "gone"}, \
            "FORM B: the deleted player's part is not left out"
        assert g["pstats"][0]["state"] == "ok", "T5: the asker's part was blanked with the other's"
    assert not (_seeded(SEED_B) & set(_values(body))), "FORM B: a value of the deleted player's record is in the body"
    assert sr.PID_B not in {s for _, s, _, _ in reader_.builds}, "FORM B: the builder ran for the deleted player"


def test_formb_a_deleted_players_part_is_left_out(ok_sessions, reader):
    """RULING-7: a record is planted for the deleted player (B, seed
    SEED_B); the answer holds no value of it, B's part is the T5 state with
    no number, and A's part stands whole."""
    body = sr._call(_world_with_b_deleted(), sr.CALLER, series=sr.SERIES, stats="1")
    _check_deleted_left_out(body, reader)
    assert sr.PID_B in reader.own and reader.loads, "B's record was planted and loaded"


def test_formb_mutant_the_deleted_check_dropped_reds(ok_sessions, reader, monkeypatch):
    """A7, FORM B: a module whose live-account check passes every id puts the
    deleted player's planted values in the answer; the check reds for that
    reason. Control: the real module, green."""
    _check_deleted_left_out(sr._call(_world_with_b_deleted(), sr.CALLER, series=sr.SERIES, stats="1"), reader)
    monkeypatch.setattr(main._session_stats, "pstats_live_id", lambda body_id: True)
    reader.builds.clear()
    body = sr._call(_world_with_b_deleted(), sr.CALLER, series=sr.SERIES, stats="1")
    with pytest.raises(AssertionError, match="FORM B: the deleted player's part is not left out"):
        _check_deleted_left_out(body, reader)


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


# -- RULING-17 FIX 2: a missing measurement is never a zero ------------------------------

def _rec_with_one_shot_group(gun):
    """A's record with one complete shot group of four volleys at point 0 and
    `gun` as its gun list (the real builder rebuilds the cycle from them)."""
    rec = _seat_record([(1000, 300)], [1050], 1, [211])
    rec["sh_s"] = [cfx.cycle_group(0, 1, 4)]
    rec["gun_s"] = gun
    cfx.amend(rec)                      # the reaction bit stands only on an amended record
    cm.check_record(rec)                # the store's own record check takes it
    return rec


def _real_part(rec, part_fn):
    recs = [{"seat": "me", "other": "you", "rec": rec, "purged": False}]
    return part_fn(recorded_mode=True, records=recs, subject="me",
                   build=lambda r, s: main._cpe.player_block_aim(r, s, only_met=True, source="self"))


def _cycle_answer(*cycles):
    ans = _answer(2)
    ans["cycles"] = [dict({"vol": 1, "regen": 0, "reload_ms": 1500, "complete": True}, **c) for c in cycles]
    return ans


def _check_no_zero_measurement(part_fn):
    """FIX 2: a cycle adds to the units list only with a unit count and to the
    magazine list only with a magazine size; a list with nothing in it is
    left out, and a part with neither list has no `cyc`."""
    whole = _real_part(_rec_with_one_shot_group([cfx.gun(pt=0, mag=3)]), part_fn)
    assert whole["cyc"] == {"units": [4], "mag": [3]}, "FIX 2: the control record's cycle"
    for gun in ([cfx.gun(pt=5, mag=3)], []):      # no snapshot at or before the group's point; no snapshot at all
        p = _real_part(_rec_with_one_shot_group(gun), part_fn)
        assert p["cyc"] == {"units": [4]}, "FIX 2: a cycle without a magazine size became 0"
        assert p["rl"] == whole["rl"]
    p = _part_with(part_fn, _cycle_answer({"units": None, "mag": 6}, {"units": 5, "mag": None}))
    assert p["cyc"] == {"units": [5], "mag": [6]}, "FIX 2: a cycle without a unit count became 0"
    p = _part_with(part_fn, _cycle_answer({"units": None, "mag": None}))
    assert p["cyc"] is None, "FIX 2: a cycle with neither measurement sent a list"


def _part_with(part_fn, answer):
    recs = [{"seat": "me", "other": "you", "rec": {}, "purged": False}]
    return part_fn(recorded_mode=True, records=recs, subject="me", build=lambda r, s: answer)


def _mutant_zero_restored(line, old):
    """FIX 2 mutant: session_stats with one fixed line put back to the zero it
    gave before the fix, built from the module's own source."""
    import inspect
    src = inspect.getsource(session_stats)
    assert src.count(line) == 1
    ns = {}
    exec(compile(src.replace(line, old), "session_stats_fix2_mutant", "exec"), ns)
    return ns["pstats_game_part"]


_FIX2_UNITS = '    units = [int(c["units"]) for c in cyc if c.get("units") is not None]\n'
_FIX2_MAG = '    mag = [int(c["mag"]) for c in cyc if c.get("mag") is not None]\n'


def test_fix2_a_cycle_without_a_measurement_adds_nothing_and_an_empty_list_is_absent():
    """RULING-17 FIX 2 (C9, C14): with the real builder, a complete shot group
    whose gun list holds no snapshot at or before it, or no snapshot at all,
    gives a units list and no magazine list; planted cycles without a unit
    count, or without either value, add nothing to that list."""
    _check_no_zero_measurement(session_stats.pstats_game_part)


@pytest.mark.parametrize("line, old, reason", [
    (_FIX2_MAG, '    mag = [int(c.get("mag") or 0) for c in cyc]\n',
     "FIX 2: a cycle without a magazine size became 0"),
    (_FIX2_UNITS, '    units = [int(c.get("units") or 0) for c in cyc]\n',
     "FIX 2: a cycle without a unit count became 0"),
], ids=["mag", "units"])
def test_fix2_mutant_the_zero_restored_reds(line, old, reason):
    """RULING-17 FIX 2: each fixed line put back to its zero reds the check
    for its own reason; control: the same check on the real module."""
    _check_no_zero_measurement(session_stats.pstats_game_part)
    with pytest.raises(AssertionError, match=reason):
        _check_no_zero_measurement(_mutant_zero_restored(line, old))


# -- RULING-17 FIX 4: a total under the contacts kept for its game is not shown -----------

def _check_total_not_under_kept(part_fn):
    """FIX 4 (b): `hits` is the record's total when it is at least the count
    of the contacts kept for the game; a total under that count, or none, is
    not sent."""
    def hits(total, listed):
        ans = _answer(2)
        ans["contacts"] = dict(ans["contacts"], total=total, listed=listed)
        return _part_with(part_fn, ans)["hits"]
    assert hits(4, 4) == 4 and hits(9, 4) == 9, "FIX 4: a total at or over its kept contacts is not sent"
    assert hits(None, 4) is None
    assert hits(3, 4) is None, "FIX 4: a total under its kept contacts is sent"


_FIX4_HITS = '        "hits": _pstats_hits(contacts),\n'


def test_fix4_a_total_under_the_kept_contacts_is_not_sent():
    """RULING-17 FIX 4 (b): a planted answer whose total is under its listed
    contacts gives a part without `hits`; at or over, the total stands."""
    _check_total_not_under_kept(session_stats.pstats_game_part)


def test_fix4_mutant_the_total_sent_as_stated_reds():
    """RULING-17 FIX 4 (b): the part's `hits` taken from the total as stated
    (the line before the fix) reds the check; control: the real module."""
    import inspect
    _check_total_not_under_kept(session_stats.pstats_game_part)
    src = inspect.getsource(session_stats)
    assert src.count(_FIX4_HITS) == 1
    ns = {}
    exec(compile(src.replace(_FIX4_HITS, '        "hits": _pstats_int_or_none(contacts.get("total")),\n'),
                 "session_stats_fix4_mutant", "exec"), ns)
    with pytest.raises(AssertionError, match="FIX 4: a total under its kept contacts is sent"):
        _check_total_not_under_kept(ns["pstats_game_part"])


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
    assert call(build=lambda r, s: gone) == {"state": "gone"}, "FORM B: a part past retention carries no number"
    cut = call(build=lambda r, s: _answer(1, cut=True))
    assert cut["state"] == "ok" and cut["cut"] == 1 and cut["off"]
    seen = []
    call(recorded_mode=False, build=lambda r, s: seen.append(1))
    assert seen == [], "a game of another mode never asks the builder"


def test_a4_the_route_says_mode_for_casual_games_and_never_asks_the_reader(ok_sessions, reader):
    """T5 per player: every participant's part of a game of another mode is
    "mode", named, with no number; the reader is never asked."""
    env = sr._call(sr.FakeDb(), sr.CALLER, session=sr.SESSION, stats="1")
    ids = [sr.CALLER] + [p["id"] for p in env["players"] if p["id"] != sr.CALLER]
    assert [g["pstats"] for g in env["games"]] == [[{"of": i, "state": "mode"} for i in ids]] * len(env["games"])
    team = sr._call(sr.FakeDb(), sr.CALLER, match=sr.TM1, stats="1")
    assert len(team["players"]) >= 2 and team["games"][0]["pstats"][0] == {"of": sr.CALLER, "state": "mode"}
    assert {p["state"] for p in team["games"][0]["pstats"]} == {"mode"}
    assert [p["of"] for p in team["games"][0]["pstats"]][1:] == [p["id"] for p in team["players"] if p["id"] != sr.CALLER]
    assert reader.loads == [] and reader.builds == [], "the reader is imported only for a ranked 1v1 game"


def test_a4_the_route_says_none_and_gone_per_player(ok_sessions, monkeypatch):
    """T5 per player: one player's missing record never blanks the other's
    part (absent for A, then for B; past retention in one game)."""
    for own, ok_who, none_who in (([sr.PID_B], sr.OPP, sr.CALLER), ([sr.PID_A], sr.CALLER, sr.OPP)):
        monkeypatch.setattr(main, "_pstats_reader", Reader(own=own))
        env = sr._call(sr.FakeDb(), sr.CALLER, series=sr.SERIES, stats="1")
        for g in env["games"]:
            by = {p["of"]: p for p in g["pstats"]}
            assert by[none_who] == {"of": none_who, "state": "none"}
            assert by[ok_who]["state"] == "ok" and by[ok_who]["off"], "T5: one player's absence blanked the other's"
    monkeypatch.setattr(main, "_pstats_reader", Reader(purged=(sr.M2,)))
    env = sr._call(sr.FakeDb(), sr.CALLER, series=sr.SERIES, stats="1")
    by = {g["match_id"]: g["pstats"] for g in env["games"]}
    assert by[sr.M2] == [{"of": sr.CALLER, "state": "gone"}, {"of": sr.OPP, "state": "gone"}]
    assert [p["state"] for p in by[sr.M1]] == ["ok", "ok"]


def test_formb_parts_unit_order_deleted_and_seatless():
    """pstats_game_parts: the order given; mode before everything; a body id
    that is not a live account's is "gone" and never asks the builder; an
    id with no row in the game is "none"; the others are built from their
    own players.id."""
    asked = []

    def build(records, subject):
        asked.append(subject)
        return _answer(1)
    common = dict(records=[], pid_of={"76561198000000001": "pa", "76561198000000002": "pb",
                                      "76561198000000003": "pc"}, seats={"pa", "pb"}, build=build)
    order = ["76561198000000001", "deleted_ab12", "76561198000000003", "76561198000000002"]
    parts = session_stats.pstats_game_parts(order=order, recorded_mode=True, **common)
    assert [p["of"] for p in parts] == order
    assert [p["state"] for p in parts] == ["ok", "gone", "none", "ok"]
    assert parts[1] == {"of": "deleted_ab12", "state": "gone"} and parts[2] == {"of": order[2], "state": "none"}
    assert asked == ["pa", "pb"]
    assert session_stats.pstats_game_parts(order=order, recorded_mode=False, **common) == \
        [{"of": i, "state": "mode"} for i in order]
    assert [session_stats.pstats_live_id(x) for x in ("76561198000000001", "deleted_ab12", "7656119800000000",
                                                       "765611980000000011", "7656119800000000x", "")] == \
        [True, False, False, False, False, False]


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
    """The body without what stats=1 adds: `pstats`, and R-008's parts
    (test_report_play.py holds those)."""
    out = json.loads(json.dumps(env, default=str))
    for k in ("pstats_v", "aim_edges", "aim_normal", "blk_normal", "usual"):
        out.pop(k, None)
    for g in out["games"]:
        for k in ("pstats", "blk", "aim2"):
            g.pop(k, None)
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
    per_game = [{p["state"] for p in g["pstats"]} for g in asked["games"]]
    assert all(len(s) == 1 for s in per_game), "FORM B: a game's parts fit or are left out together"
    states = [s.pop() for s in per_game]
    assert set(states) <= {"ok", "omit"}
    assert states == sorted(states, key=lambda s: s == "ok"), "omit only on the oldest games"
    if "omit" in states:
        ok_parts = next(g["pstats"] for g in asked["games"] if g["pstats"][0]["state"] == "ok")
        grow = sr._wire_bytes(ok_parts) - sr._wire_bytes(session_stats.pstats_omit_form(ok_parts))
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
    ok = [p for g in asked["games"] for p in g["pstats"] if p["state"] == "ok"]
    assert ok and len(ok) % 2 == 0, "FORM B: two parts per game with its parts"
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
    plain = _tight(monkeypatch, world, 10000)
    asked = sr._call(world, sr.CALLER, session=sr.BIG_SESSION, stats="1")
    states = _same_games_bound_and_greedy(plain, asked)
    assert states.count("ok") == 1 and states[-1] == "ok" and states.count("omit") == 23, states


def test_a5_mutant_the_part_attached_before_the_fit_costs_games(ok_sessions, monkeypatch):
    """A7 mutant 4 (T10): attach first, fit after, and the fit drops games the
    body without the part keeps; A5's own check reds on the games kept.
    Control: the same check on the real route under the same bound, green."""
    monkeypatch.setattr(main, "_pstats_reader", Reader(answer=_max_answer()))
    world = _ranked_worst()
    plain = _tight(monkeypatch, world, 10000)
    _same_games_bound_and_greedy(plain, sr._call(world, sr.CALLER, session=sr.BIG_SESSION, stats="1"))

    async def before(db, stats, viewer, reader_, cpid, mode, games, bc, env):
        ids = [p["id"] for p in env["players"]]
        parts = {str(g["id"]): session_stats.pstats_game_parts(
            order=ids, recorded_mode=True, records=[], pid_of={i: i for i in ids}, seats=set(ids),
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
    parts = {"a": [{"of": "x", "state": "ok", "off": [1, 2, 3]}, {"of": "y", "state": "ok", "off": [4]}],
             "b": [{"of": "x", "state": "mode"}, {"of": "y", "state": "mode"}]}
    out = session_stats.attach_pstats(json.loads(json.dumps(env)), parts, max_bytes=10 ** 6,
                               wire_bytes=sr._wire_bytes)
    assert out["pstats_v"] == 2 and "pstats_of" not in out
    assert out["games"][0]["pstats"] == parts["a"] and out["games"][1]["pstats"] == parts["b"]
    full = sr._wire_bytes(out)
    tight = session_stats.attach_pstats(json.loads(json.dumps(env)), parts, max_bytes=full - 1,
                                 wire_bytes=sr._wire_bytes)
    assert tight["games"][1]["pstats"] == parts["b"]
    assert tight["games"][0]["pstats"] == [{"of": "x", "state": "omit"}, {"of": "y", "state": "omit"}]
    assert sr._wire_bytes(tight) <= full - 1
    exact = session_stats.attach_pstats(json.loads(json.dumps(env)), parts, max_bytes=full,
                                 wire_bytes=sr._wire_bytes)
    assert exact == out
    none = session_stats.attach_pstats(json.loads(json.dumps(env)), parts, max_bytes=10,
                                wire_bytes=sr._wire_bytes)
    assert none == env


# -- A5 / T8: the census ------------------------------------------------------------------

_TAIL_MARK = '# -- The Session report\'s "Your play" part (SESSION-STATS-1)'
_PRIVATE = ("review_rules", "admin_evidence", "verdict", "rule_id", "family", "families")


# The part's own last line. The part is bounded by it, never by the end of
# main.py: a later lane's block may stand after it (the admin pages' reads do).
_PART_END = "wire_bytes=_report_wire_bytes)"
_PART_NAMES = re.compile(r"\b(?:_session_stats|_report_pstats_fit)\b")


def _part_of(src):
    """The part: the text from _TAIL_MARK to the part's own last line, each
    standing once in the file."""
    assert src.count(_TAIL_MARK) == 1
    assert src.count(_PART_END) == 1, "T9: the part's last line stands more than once"
    start, end = src.index(_TAIL_MARK), src.index(_PART_END) + len(_PART_END)
    assert start < end, "T9: the part's last line stands before its mark"
    return src[start:end]


def _tail():
    return _part_of((API / "main.py").read_text(encoding="utf-8"))


def _t9_end_check(src):
    """T9's end: the part ends with its own last line, and the file's text
    after that line names neither _session_stats nor _report_pstats_fit."""
    assert _part_of(src).endswith(_PART_END)
    after = src[src.index(_PART_END) + len(_PART_END):]
    assert not _PART_NAMES.search(after), "T9: the text after the part names the part's code"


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
    for another value of the word); the new code is the part: it ends with its
    own last line, and the file's text after that line names neither
    _session_stats nor _report_pstats_fit."""
    src = (API / "main.py").read_text(encoding="utf-8")
    assert "viewer: str | None = None, stats: str | None = None," in src
    assert "    if len(chosen) != 1:\n" in src.replace("\r\n", "\n")
    assert "stats not in" not in src[:src.index(_TAIL_MARK)]
    assert 'if stats != "1" or (viewer is not None and not broadcast):' in _part_of(src)
    assert ("return await _report_pstats_fit(db, stats, viewer, reader, cpid, mode, games, "
            "_is_broadcast_account(steam_id), {") in src
    assert src.index("async def get_set_report(") < src.index(_TAIL_MARK)
    _t9_end_check(src)
    assert re.search(r"def _report_pstats_fit\(", src[:src.index(_TAIL_MARK)]) is None
    lines = src.replace("\r\n", "\n").split("\n")
    # Q5 (RULING-3): the reader's module joins the combat_evidence import line,
    # and its statement stands on a line of its own directly after the
    # _REPORT_CARD_STATEMENTS binding line (a statement joined onto that line
    # with ';' was hidden from every reader that works line by line). The two
    # are found by their text: every change above them moves their numbers.
    # The import line is found by its text too: the reversals (27 Dec 2026) bring an import above it, and it moved
    # from line 43 to 44.
    assert lines.count("import combat_evidence as _cbev, combat_player_events as _cpe") == 1
    pair = ["_REPORT_CARD_STATEMENTS = {mode: _report_card_sql(*spec) for mode, spec in _REPORT_CARD_TABLES.items()}",
            "_REPORT_COMBAT_RECORDS_SQL = _cpe.COMBAT_RECORDS_FOR_MATCHES_SQL"]
    assert [lines.count(line) for line in pair] == [1, 1]
    assert lines.index(pair[1]) == lines.index(pair[0]) + 1


def test_the_bounded_part_controls_each_red_on_a_copy_of_main():
    """The part's bound (_part_of), T8's census over it and T9's end check,
    each on a copy of main.py. Green control: the tree as it stands. Red:
    an import planted inside the part (the census); a line naming
    _session_stats planted after the part's last line (T9's end); the
    part's last line written a second time (the count)."""
    src = (API / "main.py").read_text(encoding="utf-8")
    mod = ast.parse((API / "session_stats.py").read_text(encoding="utf-8"))
    _check_census(mod, ast.parse(_part_of(src)))
    _t9_end_check(src)
    cut = src.index("\n", src.index(_TAIL_MARK)) + 1
    planted = src[:cut] + "import admin_evidence_verdict\n" + src[cut:]
    assert "import admin_evidence_verdict" in _part_of(planted)
    with pytest.raises(AssertionError, match=re.escape("T8: the route's tail imports more than session_stats")):
        _check_census(mod, ast.parse(_part_of(planted)))
    planted = src + "\n_PLANTED = _session_stats\n"
    _check_census(mod, ast.parse(_part_of(planted)))
    with pytest.raises(AssertionError, match=re.escape("T9: the text after the part names the part's code")):
        _t9_end_check(planted)
    planted = src + "\n# " + _PART_END + "\n"
    with pytest.raises(AssertionError, match=re.escape("T9: the part's last line stands more than once")):
        _part_of(planted)


def test_q5_the_readers_statement_is_named_to_the_health_probe():
    """Q5: the loader's statement constant lives in combat_player_events; its
    NAME joins the probe's named set here, so /health analyses it."""
    assert main._REPORT_COMBAT_RECORDS_SQL is main._cpe.COMBAT_RECORDS_FOR_MATCHES_SQL
    assert main._SESSION_REPORT_NAMED["_REPORT_COMBAT_RECORDS_SQL"] is main._REPORT_COMBAT_RECORDS_SQL
    assert main._REPORT_COMBAT_RECORDS_SQL in main._SESSION_REPORT_STATEMENTS
    assert "EXISTS (" + main._REPORT_COMBAT_RECORDS_SQL + ")" in main._SESSION_REPORT_PROBE
    assert {"ids", "n"} <= set(main._SESSION_REPORT_BINDS)


# -- T12 (RULING-10): the stream shows the page -------------------------------------------
# The broadcast seat is sr.BROADCAST: the first id of the spectate code's own
# set, main.SPECTATE_BROADCAST_STEAM_IDS, read by its existing name (no account
# id is written here); the fixture world's watched grant names it. Every other
# identity of these tests is an invented one of test_session_report.py.

def _bc(db=None, viewer=None, **sel):
    """The broadcast seat's request for a set as `viewer` is served it."""
    return sr._call(db or sr.FakeDb(), sr.BROADCAST, viewer=viewer, **sel)


def _check_broadcast_parts(env, viewer, other, own):
    """T12 (1): the broadcast form carries form B's list for the games of the
    body, the named viewer's part first, then the other player's; each
    player's planted values stand in their own part and in no other byte
    (A2's check); the body equals the viewer's own asked body, byte for byte."""
    assert _has_part(env), "T12: the broadcast form carries no part"
    _check_parts(env, viewer, other, _SEEDS)
    assert json.dumps(env, default=str) == json.dumps(own, default=str), \
        "T12: the broadcast form differs from the viewer's own body"


def _tail_told(broadcast):
    """The route with its tail told the caller is (True) or is not (False)
    the broadcast seat, whatever the caller is."""
    real = main._report_pstats_fit

    async def told(db, stats, viewer, reader_, cpid, mode, games, bc, env):
        return await real(db, stats, viewer, reader_, cpid, mode, games, broadcast, env)
    return told


def test_t12_the_broadcast_seat_naming_a_viewer_gets_both_parts(ok_sessions, reader):
    """T12 (1): the broadcast seat names A, then B, over one ranked game; each
    answer holds both parts, the named viewer's first, each player's planted
    values in their own part and in no other byte, and equals the viewer's
    own stats=1 answer byte for byte; over A's sitting likewise. The builder
    ran for each participant's players.id with only_met=True, source="self"
    (the Reader asserts both). Without the word the broadcast form is
    today's body and holds no planted value."""
    plain = _bc(viewer=sr.CALLER, sitting=sr.M1)
    assert not _has_part(plain)
    assert not ((_seeded(SEED_A) | _seeded(SEED_B)) & set(_values(plain))), "the seeds are not distinct"
    for viewer, other in ((sr.CALLER, sr.OPP), (sr.OPP, sr.CALLER)):
        got = _bc(viewer=viewer, match=sr.M1, stats="1")
        _check_broadcast_parts(got, viewer, other, sr._call(sr.FakeDb(), viewer, match=sr.M1, stats="1"))
        whole = _bc(viewer=viewer, sitting=sr.M1, stats="1")
        assert json.dumps(whole, default=str) == json.dumps(
            sr._call(sr.FakeDb(), viewer, sitting=sr.M1, stats="1"), default=str)
        assert whole["games"] and all(g["pstats"][0]["of"] == viewer for g in whole["games"])
    assert {s for _, s, _, _ in reader.builds} == {sr.PID_A, sr.PID_B}


@pytest.mark.parametrize("mutant, reason", [
    ("t11-kept-for-the-broadcast-seat", "T12: the broadcast form carries no part"),
    ("numbers-swapped", "A2: " + sr.CALLER + "'s part does not hold " + sr.CALLER + "'s planted values"),
    ("other-part-first", "T7: the asker's part is not first"),
])
def test_t12_mutants_of_the_broadcast_form_red(ok_sessions, reader, monkeypatch, mutant, reason):
    """A7, T12 (1): T11's gate kept for the broadcast seat (no part), the two
    parts' numbers swapped, or the other player's part first, each reds T12's
    check for that reason. Control: the same check on the real route, green."""
    own = sr._call(sr.FakeDb(), sr.CALLER, match=sr.M1, stats="1")
    _check_broadcast_parts(_bc(viewer=sr.CALLER, match=sr.M1, stats="1"), sr.CALLER, sr.OPP, own)
    if mutant.startswith("t11"):
        monkeypatch.setattr(main, "_report_pstats_fit", _tail_told(False))
    else:
        wrap = _swap_numbers if mutant == "numbers-swapped" else _swap_order
        monkeypatch.setattr(main._session_stats, "pstats_game_parts", wrap(session_stats.pstats_game_parts))
    got = _bc(viewer=sr.CALLER, match=sr.M1, stats="1")
    with pytest.raises(AssertionError, match=re.escape(reason)):
        _check_broadcast_parts(got, sr.CALLER, sr.OPP, own)


# T12 (2): every caller that is not the broadcast seat, naming a viewer: a
# participant naming the other, the other naming the first, a third player,
# an identity with no player row.
_OTHER_CALLERS = ((sr.OPP, sr.CALLER), (sr.CALLER, sr.OPP), (sr.OTHER, sr.CALLER), (sr.NOBODY, sr.CALLER))


def _grants_also(who):
    """The fixture world with the watched grant held by `who` as well, so a
    refusal of `who` is the caller check's alone."""
    return sr.FakeDb(watched=[dict(sr.WATCHED[0], grants=list(sr.WATCHED[0]["grants"]) + [who])])


def _answer_of(call):
    """A route answer as bytes: the body, or the refusal's code, detail and headers."""
    try:
        return "body", json.dumps(call(), default=str)
    except HTTPException as e:
        return "refused", json.dumps([e.status_code, e.detail, e.headers])


def _check_other_callers_get_todays_answer(reader_):
    """T12 (2): a caller that is not the broadcast seat, sending the
    broadcast form's request (a named viewer and stats=1), gets today's
    answer byte for byte: the answer without the word, the 403
    "broadcast_only" decided before any statement; the reader never runs."""
    for who, viewer in _OTHER_CALLERS:
        db = _grants_also(who)
        asked = _answer_of(lambda: sr._call(db, who, sitting=sr.M1, viewer=viewer, stats="1"))
        plain = _answer_of(lambda: sr._call(_grants_also(who), who, sitting=sr.M1, viewer=viewer))
        assert asked == plain and asked[0] == "refused" and json.loads(asked[1])[:2] == [403, "broadcast_only"], \
            "T12: a caller that is not the broadcast seat got the broadcast form"
        assert db.statements == [], "T12: a refused caller ran a statement"
    assert reader_.loads == [] and reader_.builds == [], "T12: the reader ran for another caller"


def test_t12_any_other_caller_gets_todays_answer(ok_sessions, reader):
    """T12 (2): every other caller's answer to the broadcast form's request is
    today's, byte for byte; a viewer who did not play the set is the same 404
    with the word as without it (a non-participant's answer unchanged)."""
    _check_other_callers_get_todays_answer(reader)
    db_of = lambda: sr.FakeDb(watched=[dict(sr.WATCHED[0], roster=sr.OTHER)])
    seen = {_answer_of(lambda: _bc(db_of(), viewer=sr.OTHER, sitting=sr.M1, **extra))
            for extra in ({}, {"stats": "1"})}
    assert len(seen) == 1 and json.loads(next(iter(seen))[1])[0] == 404, seen
    assert reader.loads == []


def test_t12_mutant_the_broadcast_form_widened_to_any_caller_reds(ok_sessions, reader, monkeypatch):
    """A7, T12 (2): the broadcast check admitting every caller (the spectate
    set's test widened) gives the others the broadcast form with its parts;
    T12 (2)'s check reds. Control: the same check on the real route, green."""
    _check_other_callers_get_todays_answer(reader)
    monkeypatch.setattr(main, "_is_broadcast_account", lambda sid: bool(sid))
    with pytest.raises(AssertionError, match="T12: a caller that is not the broadcast seat got the broadcast form"):
        _check_other_callers_get_todays_answer(reader)
    assert reader.builds, "the widened form built parts"


def _tail_gate_widened():
    """Mutant: the tail's own gate without its caller term (a named viewer
    gets the part whoever asks), compiled from the tail's own source over
    main's names."""
    import inspect
    src = inspect.getsource(main._report_pstats_fit)
    gate = "(viewer is not None and not broadcast)"
    assert src.count(gate) == 1
    ns = dict(vars(main))
    exec(compile(src.replace(gate, "(viewer is not None and not (broadcast or True))"), "t12_gate_mutant", "exec"), ns)
    return ns["_report_pstats_fit"]


def test_t12_the_tails_own_gate_holds_for_any_other_caller(ok_sessions, reader, monkeypatch):
    """T12 (2), the tail's gate on its own (without the route's refusal in
    front of it): the broadcast form's request, with the tail told the
    caller is NOT the broadcast seat, gets today's body with no part (T11 as
    built). Mutant: the gate without its caller term, red. Control green."""
    plain = _bc(viewer=sr.CALLER, sitting=sr.M1)
    widened = _tail_gate_widened()
    monkeypatch.setattr(main, "_report_pstats_fit", _tail_told(False))
    _check_viewer_gets_todays_body(plain, _bc(viewer=sr.CALLER, sitting=sr.M1, stats="1"))
    assert reader.loads == [] and reader.builds == []

    async def told_false(db, stats, viewer, reader_, cpid, mode, games, bc, env):
        return await widened(db, stats, viewer, reader_, cpid, mode, games, False, env)
    monkeypatch.setattr(main, "_report_pstats_fit", told_false)
    with pytest.raises(AssertionError, match="T11: the part was built for a named viewer"):
        _check_viewer_gets_todays_body(plain, _bc(viewer=sr.CALLER, sitting=sr.M1, stats="1"))


class _Planted(Reader):
    """The planted builder with a token for every never-carried entry in
    each player's answer."""
    def build(self, records, subject, *, only_met, source):
        out = dict(super().build(records, subject, only_met=only_met, source=source))
        out.update(_never_tokens(subject))
        return out


def _check_never_carried(body):
    assert all(p["state"] == "ok" for g in body["games"] for p in g["pstats"]), "both parts built"
    assert "NEVER_" not in json.dumps(body, default=str), "T12: a never-carried entry is in the broadcast body"


def _pass_through(real):
    """Mutant: a part that carries the builder's whole answer beside its own keys."""
    def part(**kw):
        out = real(**kw)
        if out.get("state") == "ok":
            out = dict(kw["build"](kw["records"], kw["subject"]), **out)
        return out
    return part


def test_t12_the_never_carried_list_is_absent_from_the_broadcast_body(ok_sessions, monkeypatch):
    """T12 (3): the never-carried tokens planted in both players' builder
    answers, then in both records the REAL builder reads; no token is in any
    byte of the broadcast body. Mutant: a part that passes the builder's
    answer through, red. Control green (the token stands in what was planted)."""
    r = _Planted()
    monkeypatch.setattr(main, "_pstats_reader", r)
    body = _bc(viewer=sr.CALLER, match=sr.M1, stats="1")
    assert {s for _, s, _, _ in r.builds} == {sr.PID_A, sr.PID_B}
    assert "NEVER_WHY_" + sr.PID_B in json.dumps(_never_tokens(sr.PID_B))
    _check_never_carried(body)
    rec_a, rec_b = dict(_REC_A, **_never_tokens("A")), dict(_REC_B, **_never_tokens("B"))

    async def load(db, match_ids):
        return {mid: [{"seat": sr.PID_B, "other": sr.PID_A, "rec": rec_b, "purged": False},
                      {"seat": sr.PID_A, "other": sr.PID_B, "rec": rec_a, "purged": False}]
                for mid in match_ids}
    monkeypatch.setattr(main, "_pstats_reader", lambda: (load, main._cpe.player_block_aim))
    real_body = _bc(viewer=sr.CALLER, match=sr.M1, stats="1")
    _check_real_parts(real_body, sr.CALLER, _VALS)
    _check_never_carried(real_body)
    monkeypatch.setattr(main, "_pstats_reader", _Planted())
    monkeypatch.setattr(main._session_stats, "pstats_game_part", _pass_through(session_stats.pstats_game_part))
    with pytest.raises(AssertionError, match="T12: a never-carried entry is in the broadcast body"):
        _check_never_carried(_bc(viewer=sr.CALLER, match=sr.M1, stats="1"))


def test_t12_the_census_covers_the_broadcast_path():
    """T8 on the stream: the broadcast form is built by the same tail the
    census parses (its gate names `broadcast`), so the census of
    test_a5_census_the_part_reads_no_rules_module_and_no_verdict_adapter
    holds for the broadcast path; run here over the same trees."""
    tail = ast.parse(_tail())
    assert "not broadcast" in _tail() and " broadcast " in " " + _code_words(tail) + " "
    _check_census(ast.parse((API / "session_stats.py").read_text(encoding="utf-8")), tail)


class _LeftOutReader(Reader):
    """T12 (4): `case` "absent" (B has no record of the game), "gone" (B's
    record is past retention), "deleted" (B's record planted, the body shows
    B as a deleted account). `mutant`: the builder answers for B anyway (the
    first record, A's, read in place of B's absent one; or B's numbers with
    the retention word not read)."""
    def __init__(self, case, mutant=False):
        super().__init__(own=[sr.PID_A] if case == "absent" else None)
        self.case, self.mutant = case, mutant

    async def load(self, db, match_ids):
        out = await super().load(db, match_ids)
        if self.case == "gone":
            for rows in out.values():
                for row in rows:
                    row["purged"] = row["seat"] == sr.PID_B
        return out

    def build(self, records, subject, *, only_met, source):
        got = super().build(records, subject, only_met=only_met, source=source)
        if self.mutant and subject == sr.PID_B and self.case in ("absent", "gone"):
            return _answer(SEED_A if self.case == "absent" else SEED_B)
        return got


def _bc_world_b_deleted():
    """_world_with_b_deleted with the watched grant's roster as the body now
    shows it (B's placeholder id)."""
    db = _world_with_b_deleted()
    db.watched = [dict(sr.WATCHED[0], roster=",".join(sorted((sr.CALLER, _DELETED_ID))))]
    return db


def _check_other_left_out(body, other, word):
    """T12 (4): on the broadcast form the other player's part is its state
    word and nothing else, the viewer's part stands whole (T5 per player),
    and no value of the other player's record is in any byte."""
    assert body["games"], "no game"
    for g in body["games"]:
        assert g["pstats"][1] == {"of": other, "state": word}, \
            "T12: the other player's part is not left out on the broadcast form"
        assert g["pstats"][0]["state"] == "ok", "T5: the viewer's part was blanked with the other's"
    assert not (_seeded(SEED_B) & set(_values(body))), "T12: a value of the other player's record is in the body"


_LEFT_OUT = {"absent": "none", "gone": "gone", "deleted": "gone"}


@pytest.mark.parametrize("case", sorted(_LEFT_OUT))
def test_t12_the_other_players_part_is_left_out_on_the_broadcast_form(ok_sessions, monkeypatch, case):
    """T12 (4): the three cases of RULING-7 on the broadcast form (record
    absent, no longer kept, a deleted account: the builder never asked for
    them), each green, and each case's mutant red for that reason (the
    builder answering for B anyway; the live-account check dropped)."""
    world = _bc_world_b_deleted if case == "deleted" else sr.FakeDb
    other = _DELETED_ID if case == "deleted" else sr.OPP
    r = _LeftOutReader(case)
    monkeypatch.setattr(main, "_pstats_reader", r)
    _check_other_left_out(_bc(world(), viewer=sr.CALLER, match=sr.M1, stats="1"), other, _LEFT_OUT[case])
    if case == "deleted":
        assert sr.PID_B not in {s for _, s, _, _ in r.builds}, "the builder ran for the deleted player"
    monkeypatch.setattr(main, "_pstats_reader", _LeftOutReader(case, mutant=True))
    if case == "deleted":
        monkeypatch.setattr(main._session_stats, "pstats_live_id", lambda body_id: True)
    with pytest.raises(AssertionError, match="T12: the other player's part is not left out on the broadcast form"):
        _check_other_left_out(_bc(world(), viewer=sr.CALLER, match=sr.M1, stats="1"), other, _LEFT_OUT[case])


def test_t12_the_fit_holds_the_broadcast_body(ok_sessions, monkeypatch):
    """T12, the envelope: the broadcast body with every part at its largest
    keeps the games the broadcast body without the word keeps and stays in
    the bound; under a bound just above the body without the word the parts
    that do not fit say "omit" (the route's own answer) and no game is
    dropped (A5's checks; one ranked game: the fixture's sitting of M1 is
    the casual one)."""
    monkeypatch.setattr(main, "_pstats_reader", Reader(answer=_max_answer()))
    plain = _bc(viewer=sr.CALLER, match=sr.M1)
    assert _same_games_bound_and_greedy(plain, _bc(viewer=sr.CALLER, match=sr.M1, stats="1")) == ["ok"]
    monkeypatch.setattr(main, "_REPORT_MAX_BYTES", sr._wire_bytes(plain) + 200)
    tight = _bc(viewer=sr.CALLER, match=sr.M1, stats="1")
    assert [g["match_id"] for g in tight["games"]] == [g["match_id"] for g in plain["games"]], \
        "T10: asking changed the games kept"
    assert _strip(tight) == json.loads(json.dumps(plain, default=str)), "T10: asking changed a game object"
    assert sr._wire_bytes(tight) <= main._REPORT_MAX_BYTES
    assert [p["state"] for g in tight["games"] for p in g["pstats"]] == ["omit", "omit"]


# -- RULING-16 F-D: the route asks the reader for presses that met a shot only -----------

def _spying_builder(real, asks):
    def build(records, subject, **kw):
        asks.append(kw.get("only_met"))
        return real(records, subject, **kw)
    return build


def _check_asks_met_presses_only(asks):
    """C10: every builder call the route made asked for presses that met a shot only."""
    assert asks, "F-D: the route asked the reader nothing"
    assert all(a is True for a in asks), "F-D: the route asked the reader for presses that met no shot"


def _route_asks(monkeypatch, fit):
    asks = []
    monkeypatch.setattr(main, "_pstats_reader", _real_builder_reader(_spying_builder(main._cpe.player_block_aim, asks)))
    monkeypatch.setattr(main, "_report_pstats_fit", fit)
    sr._call(sr.FakeDb(), sr.CALLER, series=sr.SERIES, stats="1")
    return asks


def _fit_asking_no_shot_presses():
    """DESIGN's mutant 1: the route's tail with only_met=False, built from main's own source."""
    import inspect
    src = inspect.getsource(main._report_pstats_fit)
    assert src.count("only_met=True") == 1
    ns = {}
    exec(compile(src.replace("only_met=True", "only_met=False"), "report_pstats_fit_mutant1", "exec"),
         main.__dict__, ns)
    return ns["_report_pstats_fit"]


def test_fd_the_route_asks_the_reader_for_presses_that_met_a_shot_only(ok_sessions, monkeypatch):
    """C10 (DESIGN's mutant 1 named): through the route with the real builder,
    every call asks only_met=True."""
    _check_asks_met_presses_only(_route_asks(monkeypatch, main._report_pstats_fit))


def test_fd_mutant_the_route_asking_for_presses_that_met_no_shot_reds(ok_sessions, monkeypatch):
    """A7: the route's tail with only_met=False reds the check for that
    reason. Control: the real tail, green."""
    _check_asks_met_presses_only(_route_asks(monkeypatch, main._report_pstats_fit))
    asks = _route_asks(monkeypatch, _fit_asking_no_shot_presses())
    with pytest.raises(AssertionError, match="F-D: the route asked the reader for presses that met no shot"):
        _check_asks_met_presses_only(asks)


# -- RULING-16 F-F: the cost is counted -------------------------------------------------

def _norm(sql):
    return " ".join(str(sql).split())


class _LoaderDb(sr.FakeDb):
    """The scripted session, answering the one reader's statement as well, so
    the real loader runs: both seats' records of every match it asks for."""

    async def execute(self, stmt, params=None):
        if _norm(stmt) == _norm(main._REPORT_COMBAT_RECORDS_SQL):
            self.statements.append((_norm(stmt), params))
            return sr._Res([{"match_id": mid, "seat_player_id": seat, "other_player_id": other, "payload": rec,
                             "lists_purged_at": None}
                            for mid in params["ids"]
                            for seat, other, rec in ((sr.PID_A, sr.PID_B, _REC_A), (sr.PID_B, sr.PID_A, _REC_B))])
        return await super().execute(stmt, params)


def _statements(db_factory, who, **sel):
    aim_normal._AN_CACHE.clear()
    db = db_factory()
    body = sr._call(db, who, **sel)
    return [s for s, _ in db.statements], body


def _usual_statements():
    """What the usual ranges cost while none is held: three statements, each after its own time limit, and the
    limit put back."""
    pl = report_play._rplay_pl
    return [_norm(s) for s in (pl.PL_LIMIT_SQL, pl.PL_ONE_GAMES_SQL, pl.PL_LIMIT_SQL, pl.PL_USUAL_SQL,
                               pl.PL_LIMIT_SQL, pl.PL_ONE_AIM_SQL, pl.PL_LIMIT_SQL)]


def _band_statements():
    """What the band costs while it is not held: its statement after its own time limit, and the limit put back."""
    limit = _norm(report_play._rplay_pl.PL_LIMIT_SQL)
    return [limit, _norm(aim_normal.AN_SQL), limit]


def _seats_statements():
    """What R-008's seats cost: their statement after its own limits, which the savepoint's rollback takes back."""
    return [_norm(report_play.RPLAY_LIMITS_SQL), _norm(report_play.RPLAY_SEATS_SQL)]


def test_ff_with_the_word_a_kept_ranked_1v1_set_costs_exactly_these_statements(ok_sessions):
    """C6: with stats=1 and kept ranked 1v1 games the route issues the plain
    report's statements, in order, then exactly these: the roster's, the one
    loader's, R-008's seats, and the band's and the usual ranges' while none
    is held. The real loader and builder run."""
    plain, _ = _statements(_LoaderDb, sr.CALLER, series=sr.SERIES)
    asked, body = _statements(_LoaderDb, sr.CALLER, series=sr.SERIES, stats="1")
    assert [p["state"] for g in body["games"] for p in g["pstats"]] == ["ok", "ok"] * 3
    assert asked[:len(plain)] == plain, "F-F: the plain report's statements moved with the word"
    assert asked[len(plain):] == [_norm(main._REPORT_ROSTER_SQL), _norm(main._REPORT_COMBAT_RECORDS_SQL)] \
        + _seats_statements() + _band_statements() + _usual_statements(), \
        "F-F: the word did not cost exactly the roster, the loader, the seats, the band and the usual ranges"


def test_ff_without_the_word_or_for_another_mode_no_statement_more(ok_sessions, monkeypatch):
    """C6: without the word the route issues the statements of its own plain
    fit (the tail swapped for _report_fit alone); for games of another mode
    the word adds none, and for casual 1v1 games R-008's seats statement only
    (it says why a value is missing)."""
    for sel in ({"series": sr.SERIES}, {"session": sr.SESSION}, {"match": sr.TM1}, {"sitting": sr.FFA1}):
        without, _ = _statements(_LoaderDb, sr.CALLER, **sel)
        with monkeypatch.context() as m:
            m.setattr(main, "_report_pstats_fit",
                      lambda db, stats, viewer, reader_, cpid, mode, games, bc, env: _aw(main._report_fit(env)))
            fit_only, _ = _statements(_LoaderDb, sr.CALLER, **sel)
        assert without == fit_only, ("F-F: a statement more without the word", sel)
    for sel, more in (({"session": sr.SESSION}, _seats_statements()),
                      ({"match": sr.TM1}, []), ({"sitting": sr.FFA1}, [])):
        without, _ = _statements(_LoaderDb, sr.CALLER, **sel)
        asked, _ = _statements(_LoaderDb, sr.CALLER, stats="1", **sel)
        assert asked == without + more, ("F-F: a statement more for a game of another mode", sel)


def _loader_world_b_deleted():
    players = [dict(p, steam_id=_DELETED_ID, display_name="[Deleted User]")
               if str(p["id"]) == sr.PID_B else p for p in sr.PLAYERS]
    return _LoaderDb(players=players)


def test_ff_a_deleted_account_costs_no_statement_more(ok_sessions):
    """C6: with the other player shown as a deleted account the word costs the
    same statements as with a live one, none more for the deleted account."""
    live, _ = _statements(_LoaderDb, sr.CALLER, series=sr.SERIES, stats="1")
    gone, body = _statements(_loader_world_b_deleted, sr.CALLER, series=sr.SERIES, stats="1")
    assert all(g["pstats"][1] == {"of": _DELETED_ID, "state": "gone"} for g in body["games"])
    assert gone == live, "F-F: a statement more for a deleted account"


# -- RULING-16 F-E: an older stored record never costs the answer -----------------------

# The keys whose absence makes the one reader raise for the players' page (only_met=True,
# source="self"), found by planting a record without each key, one at a time.
_INDEXED = ("a1s", "a1sum", "b5_c", "b5_tot", "caps", "omit", "rx_s", "sh_s",
            "omit.b5_c", "omit.b5_s", "omit.rx_s")
_UNREAD_MARK = "[PSTATS-UNREAD]"


def _without(rec, key):
    import copy
    out = copy.deepcopy(rec)
    top, _, sub = key.partition(".")
    del (out[top] if sub else out)[sub or top]
    return out


def _reader_with_old_record(match, key):
    """The real builder over both seats' records; in `match` A's record lacks `key`."""
    async def load(db, match_ids):
        return {mid: [{"seat": sr.PID_B, "other": sr.PID_A, "rec": _REC_B, "purged": False},
                      {"seat": sr.PID_A, "other": sr.PID_B,
                       "rec": _without(_REC_A, key) if mid == match else _REC_A, "purged": False}]
                for mid in match_ids}
    return lambda: (load, main._cpe.player_block_aim)


def _check_old_record(body, whole, plain, lines):
    by = {g["match_id"]: g["pstats"] for g in body["games"]}
    was = {g["match_id"]: g["pstats"] for g in whole["games"]}
    assert sr.CALLER not in [p["of"] for p in by[sr.M2]], "F-E: the unread record's player still has a part in its game"
    assert by[sr.M2] == [was[sr.M2][1]], "F-E: the other player's part of that game is not as it was"
    assert {m: v for m, v in by.items() if m != sr.M2} == {m: v for m, v in was.items() if m != sr.M2}, \
        "F-E: another game's parts moved"
    assert _strip(body) == _strip(plain), "F-E: the plain body moved"
    assert len(lines) == 1 and sr.M2 in lines[0], "F-E: not one marked log line for the unread record"


@pytest.mark.parametrize("key", _INDEXED)
def test_fe_a_record_lacking_a_key_the_reader_indexes_costs_only_its_players_part(ok_sessions, monkeypatch,
                                                                                  capsys, key):
    """C2/C7: A's stored record of M2 lacks one key the reader indexes. The
    route answers; A has no part in M2 (the client's words for a missing
    part); B's part of M2, every other game's parts and the plain body are
    as with whole records; one log line carries the marker."""
    monkeypatch.setattr(main, "_pstats_reader", _real_builder_reader(main._cpe.player_block_aim))
    whole = sr._call(sr.FakeDb(), sr.CALLER, series=sr.SERIES, stats="1")
    plain = sr._call(sr.FakeDb(), sr.CALLER, series=sr.SERIES)
    capsys.readouterr()
    monkeypatch.setattr(main, "_pstats_reader", _reader_with_old_record(sr.M2, key))
    body = sr._call(sr.FakeDb(), sr.CALLER, series=sr.SERIES, stats="1")
    lines = [ln for ln in capsys.readouterr().out.splitlines() if ln.startswith(_UNREAD_MARK)]
    _check_old_record(body, whole, plain, lines)


# -- RULING-16 F-G: one middle on both sides --------------------------------------------

_MIDDLE_VECTORS = Path(__file__).resolve().parents[2] / "tools" / "client-rules-harness" / "middle-vectors.txt"


def _middle_vectors():
    out = []
    for line in _MIDDLE_VECTORS.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        name, values, mid = (c.strip() for c in line.split("|"))
        out.append((name, [int(t) for t in values.split()], None if mid == "none" else int(mid)))
    return out


def test_fg_the_servers_middle_gives_each_shared_vectors_value():
    """C9: the vector file the client harness reads too ("middle F-G"):
    odd and even lengths, ties, one element, empty; the server's middle
    gives each vector's value."""
    vecs = _middle_vectors()
    assert {"odd", "even", "ties-even", "ties-odd", "one", "empty"} <= {n for n, _, _ in vecs}
    for name, values, mid in vecs:
        assert session_stats.pstats_lower_middle(values) == mid, "F-G: the server's middle differs: " + name


# -- RULING-16 F-C: today's body against the base commit's own ---------------------------

_BASE_BODIES = Path(__file__).resolve().parent / "report_base_bodies.json"
# The base is the tree the kept answers were made on. Made again at the side batch's own tip of 22 December: a game's
# answer has two keys more since then, block_era and game_points; no kept value moved.
_LANE_BASE = "4907e4950a4884ff4f2cfac924255d4cf09066e2"


def _check_base_bodies(got, kept):
    assert [n for n, _ in got] == kept["head"]["forms"] == [b["form"] for b in kept["bodies"]], \
        "F-C: the answer forms are not the kept file's"
    for (name, body), want in zip(got, kept["bodies"]):
        assert body == want["body"].encode("utf-8"), "F-C: the body differs from the base commit's own: " + name


def test_a1_without_the_word_every_answer_form_is_the_base_commits_own_body():
    """A1 (C8): report_base_bodies.json was made once by the lane's base
    commit's own route over the planted input (session_report_base_gen.py);
    over the same planted input, built from this tree, the route's answer
    without the word is those bytes for every form."""
    import session_report_base_gen as gen
    kept = json.loads(_BASE_BODIES.read_text(encoding="utf-8"))
    assert kept["head"]["base_commit"] == _LANE_BASE and kept["head"]["generator"] == gen.GENERATOR
    world = gen.planted_world(Path(__file__).resolve().parents[2])
    assert gen.input_digest(world) == kept["head"]["input_sha256"], "F-C: the planted input is not the base's"
    _check_base_bodies(gen.answer_bodies(world), kept)

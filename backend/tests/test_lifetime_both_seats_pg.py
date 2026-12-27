"""R-226: a 1v1 game adds to the lifetime hit and block totals of BOTH players.

One seat reports a 1v1 game. Its report holds its own counters (local_*) and
the last ones the other game sent it (opp_*). Before migration 479 only the first
were added.

Three groups. The first runs submit_match's own statements for the totals, taken
out of main.py by name, on plain objects: no database. Its mutants change the
text of exactly those statements; each must stand once, or the mutant is not
the one named. The second reads every api module for other writers of the four
totals. The third sends reports through the real routes against a
PostgreSQL built from the migrations (the kit, the DSN variable and the
fail-not-skip rule of test_title_ladder_hooks_live.py).

Every expected number is written here, not read from the code.
"""
import ast
import os
import re
import sys
from types import SimpleNamespace

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "api"))

import main  # noqa: E402
import test_title_ladder_hooks_live as live  # noqa: E402
from test_title_ladder_hooks_live import opened  # noqa: E402,F401  (fixture)

P1, P2 = live.P1, live.P2
NEW = "1.41.0"
TOTALS = ("bullets_fired", "bullets_hit", "blocks_activated", "blocks_successful")
DEFS = {"_side", "_obs", "_tl_clamp"}
NAMES = {"_loc", "_opp", "_opp_cmb", "_reporter_ver", "_bul_ok", "_blk_ok", "_other"}


# -- the statements, taken from submit_match ----------------------------------

def _source():
    with open(main.__file__, encoding="utf-8") as fh:
        src = fh.read()
    at = src.index("async def submit_match(")
    return src[at:src.index("\n@app.", at)]


def _is_totals_loop(st):
    return (isinstance(st, ast.For) and isinstance(st.target, ast.Tuple)
            and getattr(st.target.elts[0], "id", "") == "_seatrow")


def _statements(src):
    """The route's top-level statements that make and add the counters, in order."""
    out, seen = [], []
    for st in ast.parse(src).body[0].body:
        name = None
        if isinstance(st, ast.FunctionDef) and st.name in DEFS:
            name = st.name
        elif isinstance(st, ast.Assign) and getattr(st.targets[0], "id", "") in NAMES:
            name = st.targets[0].id
        elif _is_totals_loop(st):
            name = "loop"
        if name:
            out.append(st)
            seen.append(name)
    assert sorted(seen) == sorted(DEFS | NAMES | {"loop"}), seen
    return out


class _Report:
    """A report on which every field not given is absent."""

    def __init__(self, **kw):
        self.__dict__.update(kw)

    def __getattr__(self, name):
        return None


LOCAL = dict(local_bullets_fired=40, local_bullets_hit=10, local_blocks_activated=6,
             local_blocks_successful=4, local_keys_pressed=200, local_active_seconds=90.0)
OPP = dict(opp_bullets_fired=30, opp_bullets_hit=12, opp_blocks_activated=5,
           opp_blocks_successful=2, opp_keys_pressed=150, opp_active_seconds=90.0,
           opp_damage_dealt=300)


def _play(fields, *, version=NEW, reporter="p1", start=(100, 50, 20, 10), swap=()):
    """(p1's totals, p2's totals) after one report; `swap` is a mutant's text."""
    src = _source()
    for old, new in swap:
        assert src.count(old) == 1, (src.count(old), old)
        src = src.replace(old, new)
    p1, p2 = (SimpleNamespace(**dict(zip(TOTALS, start))) for _ in range(2))
    space = {"report": _Report(**fields), "p1": p1, "p2": p2,
             "reporter": p1 if reporter == "p1" else p2, "reporter_is_p1": reporter == "p1",
             "_current_mod_version": SimpleNamespace(get=lambda: version),
             "_parse_version": main._parse_version,
             "STATS_CLEAN_MIN_VERSION": main.STATS_CLEAN_MIN_VERSION,
             "BULLET_STATS_CLEAN_MIN_VERSION": main.BULLET_STATS_CLEAN_MIN_VERSION}
    exec(compile(ast.Module(body=_statements(src), type_ignores=[]), "submit_match", "exec"), space)
    return tuple(tuple(getattr(p, c) for c in TOTALS) for p in (p1, p2))


SAME = (100, 50, 20, 10)
BOTH = dict(LOCAL, **OPP)

# the rules' own texts, each the target of one mutant
OTHER_ROW = "(_other, _opp, _opp_cmb[0] is not None)"
OTHER_SEAT = "_other = p2 if reporter_is_p1 else p1"
OWN_ROW = "((reporter, _loc, True),"
PAIR = "if _bul_ok and _cnt[0] is not None and _cnt[1] is not None:"
BULLET_FLOOR = "_bul_ok = _reporter_ver >= _parse_version(BULLET_STATS_CLEAN_MIN_VERSION)"
BLOCK_FLOOR = "_blk_ok = _reporter_ver >= _parse_version(STATS_CLEAN_MIN_VERSION)"


def test_both_players_gain_their_own_numbers():
    assert _play(BOTH) == ((140, 60, 26, 14), (130, 62, 25, 12))


def test_the_same_when_the_second_seat_reports():
    assert _play(BOTH, reporter="p2") == ((130, 62, 25, 12), (140, 60, 26, 14))


def test_mutant_the_other_seat_left_out_is_seen():
    """The behaviour before migration 479's api."""
    got = _play(BOTH, swap=[(OTHER_ROW, "(reporter, (None,) * 6, False)")])
    assert got == ((140, 60, 26, 14), SAME)


def test_mutant_the_other_seats_numbers_on_the_reporter_are_seen():
    got = _play(BOTH, swap=[(OTHER_SEAT, "_other = p1 if reporter_is_p1 else p2")])
    assert got == ((170, 72, 31, 16), SAME)


def test_the_reporters_figures_are_what_they_were():
    """No opp_* field at all: the reporter gains as before, the other nothing."""
    assert _play(LOCAL) == ((140, 60, 26, 14), SAME)


def test_mutant_the_reporters_own_row_left_out_is_seen():
    assert _play(LOCAL, swap=[(OWN_ROW, "((reporter, (None,) * 6, True),")]) == (SAME, SAME)


@pytest.mark.parametrize("ranked", [True, False])
def test_a_casual_game_counts_as_a_ranked_one(ranked):
    assert _play(dict(BOTH, is_ranked=ranked)) == ((140, 60, 26, 14), (130, 62, 25, 12))


def test_mutant_casual_games_left_out_are_seen():
    only = [(BULLET_FLOOR, "_bul_ok = bool(report.is_ranked)"),
            (BLOCK_FLOOR, "_blk_ok = bool(report.is_ranked)")]
    assert _play(dict(BOTH, is_ranked=True), swap=only) == ((140, 60, 26, 14), (130, 62, 25, 12))
    assert _play(dict(BOTH, is_ranked=False), swap=only) == (SAME, SAME)


def test_tries_without_hits_add_neither():
    half = dict(BOTH, opp_bullets_hit=None)
    assert _play(half) == ((140, 60, 26, 14), (100, 50, 25, 12))


def test_mutant_a_half_pair_added_is_seen():
    half = dict(BOTH, opp_bullets_hit=None)
    got = _play(half, swap=[(PAIR, "if _bul_ok and _cnt[0] is not None:"),
                            ("(_seatrow.bullets_hit or 0) + _cnt[1]", "(_seatrow.bullets_hit or 0) + (_cnt[1] or 0)")])
    assert got == ((140, 60, 26, 14), (130, 50, 25, 12))   # 30 tries from a game with no hit count


def test_bullets_the_reporter_could_not_read_add_nothing_and_the_blocks_still_count():
    """What a client from 1.39.4 on sends beside a game that counts the old way."""
    got = _play(dict(BOTH, opp_bullets_fired=None, opp_bullets_hit=None))
    assert got == ((140, 60, 26, 14), (100, 50, 25, 12))


def test_a_side_of_zeros_only_is_not_recorded():
    """A game without the mod: the reporter sends 0 for the blocks and -1 for the damage."""
    quiet = dict(LOCAL, opp_blocks_activated=0, opp_blocks_successful=0, opp_keys_pressed=0,
                 opp_damage_dealt=-1)
    assert _play(quiet, start=(None, None, None, None))[1] == (None, None, None, None)


def test_mutant_a_side_not_recorded_taken_as_zero_is_seen():
    quiet = dict(LOCAL, opp_bullets_fired=0, opp_bullets_hit=0, opp_blocks_activated=0,
                 opp_blocks_successful=0, opp_keys_pressed=0, opp_damage_dealt=0)
    nothing = "if has_data else (None, None, None, None, None, None)"
    assert _play(quiet, start=(None,) * 4)[1] == (None,) * 4
    assert _play(quiet, start=(None,) * 4, swap=[(nothing, "if True else None")])[1] == (0, 0, 0, 0)


@pytest.mark.parametrize("damage", [None, -1])
def test_blocks_of_a_game_that_sent_no_damage_do_not_count(damage):
    assert _play(dict(BOTH, opp_damage_dealt=damage))[1] == (130, 62, 20, 10)


def test_blocks_count_when_the_damage_is_a_real_zero():
    assert _play(dict(BOTH, opp_damage_dealt=0))[1] == (130, 62, 25, 12)


def test_mutant_blocks_of_an_unknown_client_counted_are_seen():
    got = _play(dict(BOTH, opp_damage_dealt=-1), swap=[(OTHER_ROW, "(_other, _opp, True)")])
    assert got[1] == (130, 62, 25, 12)


@pytest.mark.parametrize("version,p1,p2", [
    ("1.39.4", (140, 60, 26, 14), (130, 62, 25, 12)),
    ("1.39.3", (100, 50, 26, 14), (100, 50, 25, 12)),    # bullets from 1.39.4
    ("1.33.9", SAME, SAME),                              # blocks from 1.34.0
    (None, SAME, SAME), ("abc", SAME, SAME)])
def test_an_older_reporter_feeds_neither_seat(version, p1, p2):
    assert _play(BOTH, version=version) == (p1, p2)


@pytest.mark.parametrize("floor,name,version,other", [
    (BULLET_FLOOR, "_bul_ok", "1.39.3", (130, 62, 25, 12)),
    (BLOCK_FLOOR, "_blk_ok", "1.33.9", (100, 50, 25, 12))])
def test_mutant_a_floor_taken_out_is_seen(floor, name, version, other):
    assert _play(BOTH, version=version, swap=[(floor, "%s = True" % name)])[1] == other


def _stored(src):
    (loop,) = [st for st in _statements(src) if _is_totals_loop(st)]
    return {t.attr for st in ast.walk(loop) if isinstance(st, (ast.Assign, ast.AugAssign))
            for t in (st.targets if isinstance(st, ast.Assign) else [st.target])
            if isinstance(t, ast.Attribute)}, [n for n in ast.walk(loop) if isinstance(n, (ast.Await, ast.Call))]


def test_only_the_four_totals_are_written():
    """No rating, result, gold, XP or achievement, and no call, in the loop."""
    names, calls = _stored(_source())
    assert names == {"bullets_fired", "bullets_hit", "blocks_activated", "blocks_successful"}
    assert calls == []


def test_mutant_another_column_written_is_seen():
    src = _source()
    line = "_seatrow.bullets_hit = (_seatrow.bullets_hit or 0) + _cnt[1]"
    assert src.count(line) == 1
    names, _calls = _stored(src.replace(line, line + "; _seatrow.total_xp = 1"))
    assert "total_xp" in names


# -- no other route adds to the totals ------------------------------------------

SQL_WRITE = re.compile(r"\bUPDATE\s+players\b(?:(?!\bWHERE\b).)*?\b(?:%s)\s*=" % "|".join(TOTALS), re.I | re.S)


def _api_sources():
    api = os.path.dirname(os.path.abspath(main.__file__))
    out = {}
    for name in sorted(os.listdir(api)):
        if name.endswith(".py"):
            with open(os.path.join(api, name), encoding="utf-8") as fh:
                out[name[:-3]] = fh.read()
    return out


def _stores(node):
    """True when the node writes one of the four names on an object or on the
    table players: an attribute store, setattr, .values(...) or SQL text."""
    if isinstance(node, ast.Attribute):
        return node.attr in TOTALS and isinstance(node.ctx, ast.Store)
    if isinstance(node, ast.Call):
        if getattr(node.func, "id", "") == "setattr":
            return any(isinstance(a, ast.Constant) and a.value in TOTALS for a in node.args)
        return getattr(node.func, "attr", "") == "values" and any(k.arg in TOTALS for k in node.keywords)
    return isinstance(node, ast.Constant) and isinstance(node.value, str) and bool(SQL_WRITE.search(node.value))


def _writers(sources):
    """{(module, top-level name)} of every such write in the sources."""
    return {(mod, getattr(top, "name", "<module>")) for mod, src in sources.items()
            for top in ast.parse(src).body if any(_stores(n) for n in ast.walk(top))}


def test_only_the_1v1_report_writes_the_totals():
    """The 2v2, 1v2 and FFA reports have handlers of their own; none is here."""
    sources = _api_sources()
    assert "main" in sources and len(sources) > 20, sorted(sources)
    assert _writers(sources) == {("main", "submit_match")}


@pytest.mark.parametrize("line", [
    "    p.bullets_fired = (p.bullets_fired or 0) + 1",
    "    setattr(p, 'bullets_hit', 1)",
    "    db.execute(update(Player).values(blocks_activated=1))",
    "    db.execute(text('UPDATE players SET gold_spent = 0, blocks_successful = 1 WHERE id = :p'))"])
def test_mutant_another_route_that_writes_a_total_is_seen(line):
    planted = "async def submit_ovt_match(report, db):\n    p = report\n%s\n" % line
    assert _writers({"other": planted}) == {("other", "submit_ovt_match")}


def test_control_reading_a_total_and_filling_a_games_own_row_are_no_writers():
    src = ("async def f(p, db):\n"
           "    row = Telemetry(bullets_fired=p.bullets_fired)\n"
           "    db.execute(text('UPDATE players SET gold_spent = 0 WHERE bullets_hit = 1'))\n"
           "    db.execute(text('UPDATE ffa_match_players SET bullets_fired = 1'))\n")
    assert _writers({"other": src}) == set()


# -- through the route, over a database ----------------------------------------

def _body(room, *, duration=300, ranked=False, **fields):
    out = live._report_1v1(room, ranked=ranked, duration=duration).model_dump(mode="json")
    out.update(fields)
    return out


async def _rows(schema, sql, *args):
    conn = await live.harness.connect_bound(live.DSN, schema)
    try:
        return [tuple(r) for r in await conn.fetch(sql, *args)]
    finally:
        await conn.close()


async def _totals(schema, steams):
    return dict((r[0], r[1:]) for r in await _rows(
        schema, "SELECT steam_id, bullets_fired, bullets_hit, blocks_activated, blocks_successful "
                "FROM players WHERE steam_id = ANY($1::text[])", list(steams)))


async def _send(bodies, extra_ddl=None):
    """Each answer, then both players' totals, then what pays or ranks."""
    async with live._case(extra_ddl=extra_ddl) as (schema, sm):
        await live._seed(sm, wear={}, plain=(P1, P2))
        answers = []
        async with live._app(schema) as client:
            for b in bodies:
                r = await client.post("/api/v1/matches", json=b, headers={"X-Mod-Version": NEW})
                answers.append((r.status_code, r.json().get("series_status") if r.status_code == 200 else r.text[:200]))
        totals = await _totals(schema, (P1, P2))
        pays = await _rows(
            schema, "SELECT p.steam_id, p.total_xp, p.gold_earned, g.rating, g.rating_deviation "
                    "FROM players p JOIN glicko_ratings g ON g.player_id = p.id "
                    "WHERE p.steam_id = ANY($1::text[]) ORDER BY 1", [P1, P2])
        won = await _rows(schema, "SELECT p1_rounds_won, p2_rounds_won FROM matches ORDER BY photon_room_id")
    return answers, totals, pays, won


def test_pg_one_report_feeds_both_players(opened):
    live._require_live_pg()
    answers, totals, _pays, _won = live._run(_send([_body("qp_r226A_000001", **BOTH)]))
    assert answers == [(200, "none")]
    assert totals == {P1: (40, 10, 6, 4), P2: (30, 12, 5, 2)}


def test_pg_a_repeated_report_counts_once(opened):
    live._require_live_pg()
    b = _body("qp_r226B_000001", **BOTH)
    answers, totals, _pays, _won = live._run(_send([b, b]))
    assert answers == [(200, "none"), (200, "duplicate")]
    assert totals == {P1: (40, 10, 6, 4), P2: (30, 12, 5, 2)}


def test_pg_a_side_not_recorded_is_null_in_the_match_and_adds_nothing(opened):
    """The first game has both sides. In the second the other game sent
    nothing: 0 for its blocks and keys, -1 for its damage, no bullets."""
    live._require_live_pg()
    quiet = dict(LOCAL, opp_blocks_activated=0, opp_blocks_successful=0, opp_keys_pressed=0,
                 opp_damage_dealt=-1)

    async def go():
        async with live._case() as (schema, sm):
            await live._seed(sm, wear={}, plain=(P1, P2))
            async with live._app(schema) as client:
                for body in (_body("qp_r226N_000001", **BOTH), _body("qp_r226N_000002", **quiet)):
                    r = await client.post("/api/v1/matches", json=body, headers={"X-Mod-Version": NEW})
                    assert (r.status_code, r.json()["series_status"]) == (200, "none"), r.text
            return (await _totals(schema, (P1, P2)), await _rows(
                schema, "SELECT p2_bullets_fired, p2_bullets_hit, p2_blocks_activated, p2_blocks_successful, "
                        "p2_damage_dealt FROM matches ORDER BY photon_room_id"))
    totals, stored = live._run(go())
    assert stored == [(30, 12, 5, 2, 300), (None, None, None, None, None)]
    assert totals == {P1: (80, 20, 12, 8), P2: (30, 12, 5, 2)}


# One half of a rate without the other: what the report holds, and the reporter's six counters of the match row behind
# it (shots, hits, blocks, successful blocks, keys, seconds). The last is a player who did nothing: not recorded.
ALONE = [(dict(local_bullets_hit=1), (None, 1, None, None, None, None)),
         (dict(local_blocks_successful=2), (None, None, None, 2, None, None)),
         (dict(local_active_seconds=90.0), (None, None, None, None, None, 90.0)),
         (dict(dict.fromkeys(LOCAL, 0), local_active_seconds=90.0), (None,) * 6)]


def test_pg_a_half_sent_alone_is_stored_and_adds_to_no_total(opened):
    """A half that was not sent leaves the other as sent, in the match row. A lifetime total takes whole pairs only."""
    live._require_live_pg()

    async def go():
        async with live._case() as (schema, sm):
            await live._seed(sm, wear={}, plain=(P1, P2))
            async with live._app(schema) as client:
                for i, (fields, _want) in enumerate(ALONE, 1):
                    r = await client.post("/api/v1/matches", json=_body("qp_r226H_00000%d" % i, **fields),
                                          headers={"X-Mod-Version": NEW})
                    assert (r.status_code, r.json()["series_status"]) == (200, "none"), (fields, r.text)
            return (await _totals(schema, (P1, P2)), await _rows(
                schema, "SELECT p1_bullets_fired, p1_bullets_hit, p1_blocks_activated, p1_blocks_successful, "
                        "p1_keys_pressed, p1_active_seconds FROM matches ORDER BY photon_room_id"))
    totals, stored = live._run(go())
    assert stored == [want for _fields, want in ALONE]
    assert totals == {P1: (0, 0, 0, 0), P2: (0, 0, 0, 0)}


def test_pg_a_2v2_room_on_the_1v1_route_is_refused_and_adds_nothing(opened):
    live._require_live_pg()
    answers, totals, _pays, won = live._run(_send([_body("team_r226M_000001", **BOTH)]))
    assert answers[0][0] == 400 and "/team/matches" in answers[0][1], answers
    assert won == [] and totals == {P1: (0, 0, 0, 0), P2: (0, 0, 0, 0)}


@pytest.mark.parametrize("mode", ["2v2", "FFA"])
def test_pg_a_2v2_and_an_ffa_game_add_nothing(opened, mode):
    """Every seat's counters arrive and are stored with the game; no
    player's lifetime total moves."""
    live._require_live_pg()
    tele = dict(bullets_fired=30, bullets_hit=12, blocks_activated=5, blocks_successful=2,
                keys_pressed=150, active_seconds=90.0, damage_dealt=300)
    four = (P1, P2, live.P3, live.P4)

    async def go():
        main._current_mod_version.set(NEW)
        async with live._case() as (schema, sm):
            ids = await live._seed(sm, wear={}, plain=four)
            if mode == "2v2":
                sid = await live._team_series(sm, ids, "team_r226T")
                body = live._report_2v2(sid, "team_r226T_000001_r1").model_dump(mode="json")
                body.update({"%s_telemetry" % seat: dict(tele) for seat in ("t1a", "t1b", "t2a", "t2b")})
                fn, report = main.submit_team_match, live.schemas.TeamMatchReport.model_validate(body)
                table = "team_match_telemetry"
            else:
                lid = await live._ffa_lobby(sm, ids)
                body = live._report_ffa(lid, "ffa_r226T_r1", live._ffa_game(), P1).model_dump(mode="json")
                for entry in body["players"]:
                    entry["telemetry"] = dict(tele)
                fn, report = main.submit_ffa_match, live.schemas.FfaMatchReport.model_validate(body)
                table = "ffa_match_players"
            answer, exc, lines = await live._submit(sm, fn, report)
            assert exc is None and answer is not None, (exc, lines)
            stored = await _rows(schema, "SELECT bullets_fired, bullets_hit, blocks_activated, "
                                         "blocks_successful FROM %s" % table)
            return stored, await _totals(schema, four)
    stored, totals = live._run(go())
    assert stored == [(30, 12, 5, 2)] * 4                      # the numbers did reach the server
    assert totals == {steam: (0, 0, 0, 0) for steam in four}


async def _no_game_key(conn, schema):
    await conn.execute("ALTER TABLE matches DROP CONSTRAINT unique_match")


def test_pg_control_without_the_game_key_the_repeat_counts_twice(opened, monkeypatch):
    """Two things keep a repeat out: the read of the stored game, and behind
    it the table's key. Here both are gone."""
    live._require_live_pg()

    async def _none(*_a, **_k):
        return None
    monkeypatch.setattr(main._game_identity, "recorded_game", _none)
    b = _body("qp_r226C_000001", **BOTH)
    answers, totals, _pays, _won = live._run(_send([b, b], extra_ddl=_no_game_key))
    assert [a[0] for a in answers] == [200, 200]
    assert totals == {P1: (80, 20, 12, 8), P2: (60, 24, 10, 4)}


def _short_pair(tag):
    return [_body("ranked_r226%s_00000%d_r1" % (tag, i), duration=20, ranked=True, **BOTH) for i in (1, 2)]


def test_pg_an_invalidated_game_adds_nothing_and_an_earlier_one_stays(opened):
    """The second ranked game under a minute is invalidated by its own report, and
    the first with it. The first was added when it came and is not taken back,
    for either seat."""
    live._require_live_pg()
    answers, totals, _pays, _won = live._run(_send(_short_pair("D")))
    assert answers[0][0] == 200 and answers[1] == (200, "invalidated"), answers
    assert totals == {P1: (40, 10, 6, 4), P2: (30, 12, 5, 2)}


def test_pg_control_without_the_invalidation_the_second_game_counts(opened, monkeypatch):
    live._require_live_pg()

    async def _clean(*_a, **_k):
        return {"invalidate": False, "flags": []}
    monkeypatch.setattr(main, "_check_anti_cheat", _clean)
    answers, totals, _pays, _won = live._run(_send(_short_pair("E")))
    assert [a[0] for a in answers] == [200, 200] and answers[1][1] != "invalidated", answers
    assert totals == {P1: (80, 20, 12, 8), P2: (60, 24, 10, 4)}


def test_pg_nothing_that_pays_or_ranks_moves_with_the_other_seats_counters(opened):
    """The same ranked games with and without the opp_* counters: the same XP,
    gold, rating and result, and only the totals differ."""
    live._require_live_pg()

    def games(tag, fields):
        return [_body("ranked_r226%s_00000%d_r%d" % (tag, i, i), ranked=True, **fields) for i in (1, 2)]
    a_with, t_with, pays_with, won_with = live._run(_send(games("F", BOTH)))
    a_out, t_out, pays_out, won_out = live._run(_send(games("G", LOCAL)))
    assert a_with == a_out and [a[0] for a in a_with] == [200, 200], (a_with, a_out)
    assert len(pays_with) == 2 and pays_with == pays_out
    assert won_with == won_out == [(5, 2), (5, 2)]
    assert (t_with[P1], t_out[P1]) == ((80, 20, 12, 8), (80, 20, 12, 8))
    assert (t_with[P2], t_out[P2]) == ((60, 24, 10, 4), (0, 0, 0, 0))

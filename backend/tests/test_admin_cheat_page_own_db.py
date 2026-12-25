"""PAGE-2 against a real PostgreSQL 16: every statement of own_builds.py, the reads that leave our own test builds out,
the cap of a sitting check's games, and migration 485's two files. The set-up is lane C's (test_admin_cheat_page_fix_c.py,
imported whole). Rules, build ids and players are MADE UP. Live cases FAIL rather than skip unless
SEAT_EVIDENCE_TEST_PG_OPTOUT=1."""
import json
import os
import sys
from datetime import timedelta, timezone

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import admin_cheat_page as cp  # noqa: E402
import admin_cheat_play as pl  # noqa: E402
import cp_active  # noqa: E402
import own_builds as ob  # noqa: E402
import test_admin_cheat_page_fix_c as fc  # noqa: E402
import release_module_id_pg as rmi  # noqa: E402
from test_admin_cheat_page_fix_c import REV, S_ADMIN, Seed, _docs, _get, live  # noqa: E402,F401
from test_admin_cheat_tab_db import _tab, held  # noqa: E402,F401  (the tab's own door, over this file's `live`)
from test_sitting_base_db import _rule, _rules  # noqa: E402

OURS, OTHER, RELEASED = "a" * 64, "b" * 64, "c" * 64
R_BUILD, R_SITS = "r0cbb0001", "r0cbb0002"
BUILD = fc._Rule(id=R_BUILD, scope="identity", when=fc._cmp("ic.seat.build_registered", "eq", 0),
                 show=[("seat", fc._m("ic.seat.index"))])


def _file(live, name):
    """The statements of one migration file, in one transaction of its own (its BEGIN and COMMIT)."""
    with open(os.path.join(HERE, "..", "sql", name), encoding="utf-8") as f:
        body = "\n".join(line for line in f.read().splitlines() if not line.lstrip().startswith("--"))
    parts = [s.strip() for s in body.split(";") if s.strip()]
    assert (parts[0], parts[-1]) == ("BEGIN", "COMMIT"), parts

    async def go():
        async with live.sm() as db:
            for s in parts[1:-1]:
                await db.execute(fc.text(s))
            await db.commit()
    live.run(go())


@pytest.fixture
def table(live):
    _file(live, "485_own_test_builds.sql")
    s = Seed(live)
    s._do("DELETE FROM own_test_builds", {})
    s._do("DELETE FROM mod_release_digests", {})
    s._do("INSERT INTO mod_release_digests (version, variant, commit_sha, dll_sha256) VALUES ('1.0', 'STANDALONE', "
          "'abc', :s)", {"s": RELEASED})
    yield s
    _file(live, "485_own_test_builds.sql")               # whatever a case left, the next one finds the table


def _record(s, key, room, seat, other, sha):
    s._do("INSERT INTO seat_evidence (stable_game_key, attach_key, seat_player_id, other_player_id, build_version, "
          " build_variant, build_commit, dll_sha256, payload, payload_sha256) "
          "VALUES (:k, :r, :s, :o, '1.0', 'STANDALONE', 'abc', :h, CAST('{}' AS jsonb), 'x')",
          {"k": key, "r": room, "s": seat, "o": other, "h": sha})


def _game(s, key, one, sha, other, other_sha, ended=None):
    """(match id, finding id): one game of `one` against `other`, with their seat records and a finding of BUILD."""
    room = "cfcown_" + key
    mid = s.match(p1=one, p2=other, room=room, ended=ended)
    _record(s, key, room, one, other, sha)
    if other_sha is not None:
        _record(s, key, room, other, one, other_sha)
    lo, hi = sorted((str(one), str(other)))
    return mid, s.finding(R_BUILD, mid, [{"seat": 0}], domain="seat", dedup="identity %s|%s|%s" % (key, lo, hi))


def _tied(s, key, one, sha, other, other_sha):
    """The match id of _game's game, its stable key tied to it as the seat pass ties it."""
    mid, _fid = _game(s, key, one, sha, other, other_sha)
    s._do("INSERT INTO seat_evidence_games (stable_game_key, pair_lo, pair_hi, match_id, processed_at, "
          " finalized_at, evaluated_rev) VALUES (:k, LEAST(CAST(:a AS uuid), CAST(:b AS uuid)), "
          " GREATEST(CAST(:a AS uuid), CAST(:b AS uuid)), :m, :t, :t, :rev)",
          {"k": key, "a": str(one), "b": str(other), "m": mid, "t": s.now, "rev": REV})
    return mid


def _register(s, sha, source="release", version="1.2", commit="def"):
    s._do("INSERT INTO mod_release_digests (version, variant, commit_sha, dll_sha256, source) "
          "VALUES (:v, 'STANDALONE', :c, :s, :src)", {"v": version, "c": commit, "s": sha, "src": source})


def _run_on(live, fn):
    async def go():
        async with live.sm() as db:
            async def run(sql, params):
                return [dict(r) for r in (await db.execute(fc.text(sql), params)).mappings().all()]
            out = await fn(run)
            await db.commit()
            return out
    return live.run(go())


def test_our_build_is_left_out_everywhere_on_every_account_and_another_build_is_not(live, table):
    s, admin, lo, hi = table, live.ids["admin"], live.ids["lo"], live.ids["hi"]
    _m1, own = _game(s, "own1", admin, OURS, lo, RELEASED)
    _m2, elsewhere = _game(s, "own2", lo, OURS, hi, RELEASED)
    _m3, unlisted = _game(s, "own3", admin, OTHER, lo, RELEASED)
    _m5, beside = _game(s, "own8", lo, OURS, hi, OTHER)             # our build against one nobody listed
    m4, other_check = _m1, s.finding(fc.R_COMBAT, _m1, [{"ms": 0}])
    ids = {own, elsewhere, unlisted, beside, other_check}
    with _rules(live, BUILD):
        assert _run_on(live, lambda run: ob.ob_add(run, [OURS], "made-up", S_ADMIN)) == [OURS]
        assert _run_on(live, lambda run: ob.ob_add(run, [OURS], None, S_ADMIN)) == []            # already there
        body = _get(live, "findings")
        assert {i["id"] for i in body["items"]} == ids - {own, elsewhere} and body["own_builds"]["findings"] == 2
        assert body["own_builds"]["beta_games"] == 3                # those two, and the one beside another build
        states = {i["id"]: (i["build"] or {}).get("state") for i in _get(live, "findings", own_builds="1")["items"]}
        assert states == {own: "own", elsewhere: "own", unlisted: "unlisted", beside: "listed", other_check: None}
        d = _docs(_get(live, "cheats"))[R_BUILD]
        assert [d[k] for k in ("times_fired", "open_findings", "own_build_findings", "open_games")] == [4, 2, 2, 2]
        head = _get(live, "overview")["head"]["30"]
        assert (head["findings"], head["own_build_findings"], head["open_findings"]) == (5, 2, 3)
        rows = {p["steam_id"]: p["findings"] for p in _get(live, "players")["players"]}
        assert rows[S_ADMIN] == 2                                  # the unlisted build and the other check
        me = _get(live, "player", id=S_ADMIN)
        assert me["findings_total"] == 2 and {f["id"] for f in me["findings"]} == {unlisted, other_check}
        game = _get(live, "game", match_id=m4)
        assert {f["id"]: (f["build"] or {}).get("state") for f in game["both"]} == {own: "own", other_check: None}
        assert OURS not in json.dumps(_get(live, "findings", own_builds="1"))
        assert _run_on(live, lambda run: ob.ob_remove(run, [OURS])) == [OURS]
        assert {i["id"] for i in _get(live, "findings")["items"]} == ids


def test_a_marked_build_of_twenty_days_ago_is_out_of_the_days_of_a_seven_day_read(live, table):
    s, admin, lo, hi = table, live.ids["admin"], live.ids["lo"], live.ids["hi"]
    then = s.now - timedelta(days=20)
    _game(s, "own9", lo, OURS, hi, RELEASED, ended=then)
    _game(s, "own10", admin, OTHER, lo, RELEASED, ended=then)
    _game(s, "own11", admin, OURS, lo, RELEASED)
    at = (then.date() - s.now.date()).days + 29

    def days():
        body = _get(live, "cheats", days="7")
        d = _docs(body)[R_BUILD]
        return body, d["daily"], d["daily_own"]
    with _rules(live, BUILD):
        body, daily, own = days()
        assert (daily[at], sum(daily), sum(own), body["daily_own_partial"]) == (2, 3, 0, False)
        assert _run_on(live, lambda run: ob.ob_add(run, [OURS], None, S_ADMIN)) == [OURS]
        body, after, own = days()
        assert (after[at], own[at], sum(after), sum(own)) == (1, 1, 1, 2)
        assert [a + b for a, b in zip(after, own)] == daily
        assert body["own_builds"]["findings"] == 1                  # the window's one, not the older one
        assert body["own_builds"]["beta_games"] == 1
        _file(live, "rollback_485_own_test_builds.sql")
        body, daily, own = days()
        assert (sum(daily), sum(own), body["own_builds"]["ready"]) == (3, 0, False)


@pytest.mark.parametrize("off", [0, -480, 330, 840])
def test_a_games_day_goes_by_the_reads_clock(live, table, off):
    """One game a minute before the clock's midnight and one at it: two days, in every statement with a day."""
    s, admin, lo = table, live.ids["admin"], live.ids["lo"]
    now = s.now.astimezone(timezone(timedelta(minutes=off)))
    midnight = now.replace(hour=0, minute=0, second=0)
    _game(s, "clk1", admin, OTHER, lo, RELEASED, ended=midnight - timedelta(minutes=1))
    _game(s, "clk2", admin, OTHER, lo, RELEASED, ended=midnight)

    async def both():
        async with live.sm() as db:
            return await cp.build_cheats(db, 30, now=now), await cp.build_overview(db, now=now)
    with _rules(live, BUILD):
        cheats, head = live.run(both())
    assert _docs(cheats)[R_BUILD]["daily"] == [0] * 28 + [1, 1]
    want = [now.date().isoformat(), (now.date() - timedelta(days=1)).isoformat()]
    assert [(r["day"], r["games_ended"], r["findings"]) for r in head["days"][:2]] == [(d, 1, 1) for d in want]
    games = _run_on(live, lambda run: run(pl.PL_GAMES_SQL, {
        "pid": str(admin), "since": cp._since(7, now), "now": now, "lim": 10, "off": off}))
    assert [g["day"].isoformat() for g in games] == want


def test_the_route_cuts_the_days_at_the_midnight_of_the_offset_it_is_sent(held, table, monkeypatch):  # noqa: F811
    """One set of three games around midnight, asked twice through the tab's route: by UTC days, and by the days of a
    clock eight hours behind. An offset no clock has gives the UTC days and says 0."""
    s, admin, lo = table, held.ids["admin"], held.ids["lo"]
    noon = (s.now - timedelta(days=1)).replace(hour=12, minute=0, second=0)
    monkeypatch.setattr(cp, "_cp_now", lambda: noon)
    # 23:00, 01:00 and 09:00 UTC, which are 15:00, 17:00 and 01:00 eight hours behind
    for key, before in (("rt1", 13), ("rt2", 11), ("rt3", 3)):
        _game(s, key, admin, OTHER, lo, RELEASED, ended=noon - timedelta(hours=before))

    def last_two(sent, named):
        body = {}
        for read in ("overview", "cheats", "players"):
            st, body[read], _raw = held.run(_tab(read, steam=S_ADMIN, utc_offset_min=sent))
            assert (st, body[read]["utc_offset_min"]) == (200, named), (read, body[read])
        (me,) = [p for p in body["players"]["players"] if p["steam_id"] == S_ADMIN]
        return ([d["findings"] for d in reversed(body["overview"]["days"][:2])],
                _docs(body["cheats"])[R_BUILD]["daily"][-2:], me["daily"][-2:])
    with _rules(held, BUILD):
        utc, behind, no_clock = last_two("0", 0), last_two("-480", -480), last_two("900", 0)
    assert utc == ([1, 2],) * 3
    assert behind == ([2, 1],) * 3
    assert no_clock == utc


def test_the_tile_the_grid_and_the_line_count_the_same_findings(live, table):
    """Findings of flags, one of a note of a player's day and one from our own test build: the tile's number is the
    sum of the grid's squares and the sum of the line's points. The squares and the points are added from the same
    days; the checks' own counts beside them come from another statement, which knows no day."""
    s, admin, lo, hi = table, live.ids["admin"], live.ids["lo"], live.ids["hi"]
    note = fc._Rule(id="r0cbb0003", scope="sitting", effect="note", show=[("r", "rate"), ("o", "own_rate")],
                    sitting=cp_active.sit_spec(["pop.reporter_is_player"]))
    then = s.now - timedelta(days=4)
    _game(s, "sum1", admin, OURS, lo, RELEASED)
    _game(s, "sum2", admin, OTHER, lo, RELEASED, ended=s.now - timedelta(days=1))
    mid, _fid = _game(s, "sum3", lo, OTHER, hi, RELEASED, ended=then)
    s.finding(fc.R_COMBAT, mid, [{"ms": 0}])
    s.finding(note.id, mid, [{"subject_is_lo": True, "r": 0.6, "o": 0.3}], scope="sitting", domain="seat",
              dedup="%s|%s|%s" % (s.lo, s.hi, then.date()))
    with _rules(live, BUILD, note):
        assert _run_on(live, lambda run: ob.ob_add(run, [OURS], None, S_ADMIN)) == [OURS]
        tile = _get(live, "overview")["head"]["30"]["open_findings"]
        body = _get(live, "cheats")
    # as the tab adds them up: every check that is counted, and every other one that has days
    rows = {c["key"]: [k["daily"] for k in c["checks"] if k["counted"] or k["daily"] is not None]
            for c in body["cheats"]}
    grid = {key: [sum(day) for day in zip(*checks)] for key, checks in rows.items()}
    line = [sum(day) for day in zip(*(check for checks in rows.values() for check in checks))]
    assert (tile, sum(map(sum, grid.values())), sum(line)) == (4, 4, 4)
    kept = [k for k in _docs(body).values() if k["daily"] is not None]
    assert [sum(k["daily"]) for k in kept] == [k["open_findings"] for k in kept]
    assert sum(k["open_findings"] for k in kept) == tile
    assert (line[-2], line[-5]) == (1, 3)
    d = _docs(body)[note.id]
    assert (d["counted"], sum(d["daily"])) == (False, 1)                   # control: the note's is one of them


def _by_day(live, steam, pid):
    async def go():
        async with live.sm() as db:
            word, rs, _why = cp.loaded_rules()
            return await pl._pl_findings_daily(db, str(pid), steam, cp.rules_words(word, rs)[0], rs, cp._cp_now())
    return live.run(go())


def test_the_play_reads_findings_by_day_leave_our_own_test_build_out(live, table):
    s, admin = table, live.ids["admin"]
    mid, _own = _game(s, "own7", admin, OURS, live.ids["lo"], RELEASED)
    s.finding(fc.R_COMBAT, mid, [{"ms": 0}])
    s.progress("combat_games", mid, REV)
    with _rules(live, BUILD):
        before = _by_day(live, S_ADMIN, admin)
        assert {c["rule_id"]: sum(c["daily"]) for c in before["checks"]} == {R_BUILD: 1, fc.R_COMBAT: 1}
        assert _run_on(live, lambda run: ob.ob_add(run, [OURS], None, S_ADMIN)) == [OURS]
        after = _by_day(live, S_ADMIN, admin)
        assert {c["rule_id"]: sum(c["daily"]) for c in after["checks"]} == {fc.R_COMBAT: 1}
        assert (before["findings"], after["findings"], after["games_judged"]) == (2, 1, before["games_judged"])


def test_a_marked_build_is_read_from_the_findings_own_game(live, table):
    s, admin, lo = table, live.ids["admin"], live.ids["lo"]
    _mid, fid = _game(s, "own4", admin, OTHER, lo, RELEASED)
    _record(s, "own5", "cfcown_own4", admin, lo, OURS)             # the same room, another stable key
    rows = _run_on(live, lambda run: run(ob.OB_FINDING_SQL, {"id": fid, "rev": REV}))
    assert [r["id"] for r in rows] == [fid]
    assert _run_on(live, lambda run: run(ob.OB_FINDING_SQL, {"id": fid, "rev": "other"})) == []
    recs, listed = _run_on(live, lambda run: ob.ob_read(run, cp._build_wants(rows, {R_BUILD: BUILD}), True))
    assert (ob.ob_markable(recs), listed, len(recs)) == ([OTHER], set(), 2)
    assert ob.ob_id_words(recs, listed) == "build bbbbbbbb, commit abc"          # the commit its own record states
    assert {(r["sha"], r["registered"], r["on_roster"]) for r in recs} == \
        {(OTHER, False, True), (RELEASED, True, False)}


def test_every_finding_of_a_beta_game_is_marked_with_who_ran_it(live, table):
    """A build on the list, a build registered as a beta, and a game on released builds in whose room another game was
    played on a build of the list."""
    s, admin, lo, hi, beta = table, live.ids["admin"], live.ids["lo"], live.ids["hi"], "d" * 64
    s._do("INSERT INTO mod_release_digests (version, variant, commit_sha, dll_sha256, source) VALUES ('1.1', "
          "'STANDALONE', 'abc', :s, 'beta')", {"s": beta})
    ours = _tied(s, "bt1", admin, OURS, lo, RELEASED)
    both = _tied(s, "bt2", lo, beta, hi, OURS)
    none = _tied(s, "bt3", lo, RELEASED, hi, RELEASED)
    _record(s, "bt9", "cfcown_bt3", hi, lo, OURS)
    s.finding(fc.R_COMBAT, ours, [{"ms": 0}])

    def ran(items):
        out = {}
        for it in items:
            out.setdefault(it["game"]["match_id"], []).append(it["beta"] and it["beta"]["steam_ids"])
        return out
    with _rules(live, BUILD):
        assert _run_on(live, lambda run: ob.ob_add(run, [OURS], None, S_ADMIN)) == [OURS]
        body = _get(live, "findings", own_builds="1")
        assert ran(body["items"]) == {ours: [[S_ADMIN]] * 2, both: [[live.ids["slo"], live.ids["shi"]]], none: [None]}
        assert body["beta_ready"] is True
        one = _get(live, "player", id=S_ADMIN)
        assert ran(one["findings"]) == {ours: [[S_ADMIN]]} and one["beta_ready"] is True
        game_of = _get(live, "game", match_id=ours)
        assert ran(game_of["both"]) == {ours: [[S_ADMIN]] * 2} and game_of["beta_ready"] is True
        _file(live, "rollback_485_own_test_builds.sql")
        body = _get(live, "findings")
        assert set(map(str, ran(body["items"]).values())) == {"[None]", "[None, None]"} and body["beta_ready"] is False


# -- a build registered as a release is no beta version -----------------------------------------------------------

BUILDS = {"listed": "1" * 64, "released": "2" * 64, "beta": "3" * 64, "neither": "4" * 64, "marked beta": "5" * 64}
ORDERS = pytest.mark.parametrize("first", ["marked", "registered"])


def _in_order(first, mark, register):
    for step in (mark, register) if first == "marked" else (register, mark):
        step()


def _every_build(live, s, first):
    """BUILDS as their names say. "released" is on the list too; `first` says which of the two came first."""
    def mark(*kinds):
        shas = [BUILDS[k] for k in kinds]
        assert _run_on(live, lambda run: ob.ob_add(run, shas, None, S_ADMIN)) == shas
    _in_order(first, lambda: mark("released"), lambda: _register(s, BUILDS["released"]))
    mark("listed", "marked beta")
    _register(s, BUILDS["beta"], "beta")
    _register(s, BUILDS["marked beta"], "beta")
    assert s._do("SELECT count(*) FROM own_test_builds", {}) == 3        # the release's row is there all the same


@ORDERS
def test_a_release_is_not_among_the_builds_of_the_list(live, table, first):
    _every_build(live, table, first)
    rows = _run_on(live, lambda run: run(ob.OB_LISTED_SQL, {"shas": sorted(BUILDS.values())}))
    assert sorted(r["sha"] for r in rows) == [BUILDS["listed"], BUILDS["marked beta"]]


@ORDERS
def test_a_game_on_a_release_is_no_game_on_a_beta_version(live, table, first):
    s, lo, hi = table, live.ids["lo"], live.ids["hi"]
    games = {kind: _tied(s, "rw%d" % n, lo, sha, hi, RELEASED) for n, (kind, sha) in enumerate(BUILDS.items())}
    _every_build(live, s, first)
    ran = _run_on(live, lambda run: ob.ob_beta(run, list(games.values())))
    assert {kind: ran.get(mid) for kind, mid in games.items()} == {
        "listed": {live.ids["slo"]}, "released": None, "beta": {live.ids["slo"]}, "neither": None,
        "marked beta": {live.ids["slo"]}}


@ORDERS
@pytest.mark.parametrize("version,commit", [("1.0", "abc"), ("1.2", "def")], ids=["as-stated", "another-name"])
def test_a_release_reads_as_a_release_on_every_page(live, table, first, version, commit):
    """Registered under the version and commit that its records state, and under others."""
    s, admin, lo = table, live.ids["admin"], live.ids["lo"]
    mid = _tied(s, "rel1", admin, OURS, lo, RELEASED)
    s.finding(fc.R_COMBAT, mid, [{"ms": 0}])

    def seen():
        body = _get(live, "findings", own_builds="1")
        (build,) = [i["build"] for i in body["items"] if i["build"]]
        one = _get(live, "game", match_id=mid)
        return {"marked": [i["beta"] is not None for i in body["items"] + one["both"]],
                "build": [build[k] for k in ("state", "words", "can_mark", "can_unmark")],
                "beside": [body["own_builds"][k] for k in ("findings", "beta_games")],
                "open": [len(_get(live, "findings")["items"]), _get(live, "overview")["head"]["30"]["open_findings"],
                         _get(live, "player", id=S_ADMIN)["findings_total"]]}
    beta = {"marked": [True] * 4, "build": ["own", "beta version", False, True], "beside": [1, 1], "open": [1, 1, 1]}
    release = {"marked": [False] * 4, "build": ["unlisted", None, False, False], "beside": [0, 0], "open": [2, 2, 2]}
    with _rules(live, BUILD):
        after = []

        def mark():
            assert _run_on(live, lambda run: ob.ob_add(run, [OURS], None, S_ADMIN)) == [OURS]
            after.append(seen())

        def register():
            _register(s, OURS, version=version, commit=commit)
            after.append(seen())
        _in_order(first, mark, register)
    assert after == [beta if first == "marked" else release, release]


def test_a_release_is_known_by_its_build_id_and_a_beta_is_no_release(live, table):
    """Both builds ran on an admin's account and are registered under another name than their records state."""
    s, admin, lo = table, live.ids["admin"], live.ids["lo"]
    fids = [_game(s, "nm1", admin, OURS, lo, RELEASED)[1], _game(s, "nm2", admin, OTHER, lo, None)[1]]
    _register(s, OURS)
    _register(s, OTHER, "beta")

    def recs_of(fid):
        rows = _run_on(live, lambda run: run(ob.OB_FINDING_SQL, {"id": fid, "rev": REV}))
        return _run_on(live, lambda run: ob.ob_read(run, cp._build_wants(rows, {R_BUILD: BUILD}), True))[0]
    recs = [recs_of(fid) for fid in fids]
    assert {(r["sha"], r["registered"], r["released"]) for rs in recs for r in rs} == \
        {(OURS, False, True), (RELEASED, True, True), (OTHER, False, False)}
    assert [ob.ob_markable(rs) for rs in recs] == [[], [OTHER]]


def test_what_a_record_states_of_its_file_is_said_beside_the_release_it_is_compared_with(live, table):
    s, lo, hi = table, live.ids["lo"], live.ids["hi"]
    ours, another = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d", "1a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"
    _mid, fid = _game(s, "own12", lo, OTHER, hi, RELEASED)

    def words(*stated):
        s._do("UPDATE seat_evidence SET payload = CAST(:p AS jsonb) WHERE stable_game_key = 'own12' "
              "AND dll_sha256 = :h", {"p": json.dumps({"dll_id": list(stated)} if stated else {}), "h": OTHER})
        (it,) = [i for i in _get(live, "findings")["items"] if i["id"] == fid]
        return it["build"]["file_words"]
    (named,) = _run_on(live, lambda run: run("SELECT display_name n FROM players WHERE steam_id = :s",
                                             {"s": live.ids["slo"]}))
    assert named["n"]
    who = 'The game of "%s" states ' % named["n"]                  # the player whose record it is, not the other one
    changed = who + "the module id of release 1.0 and another file, 512 bytes longer: "
    elsewhere = who + "version 1.0 and a module id that is not that release's: "
    with _rules(live, BUILD):
        assert words(ours, 1512) is None                           # the release stands without its module id
        s._do("UPDATE mod_release_digests SET module_id = :m, file_length = 1000 WHERE dll_sha256 = :h",
              {"m": ours, "h": RELEASED})
        assert words() is None                                     # an older client's record
        assert words(ours, 1512).startswith(changed) and words(another, 1512).startswith(elsewhere)
        assert words(another, 1512).endswith("It is no proof.")
        s._do("UPDATE mod_release_digests SET source = 'beta'", {})                  # a tester build is no release
        assert (words(ours, 1512), words(another, 1512)) == (None, None)
        s._do("UPDATE mod_release_digests SET source = 'release'", {})
        s._do("INSERT INTO mod_release_digests (version, variant, commit_sha, dll_sha256) VALUES ('1.0', 'STANDALONE', "
              "'abd', :h)", {"h": "d" * 64})                       # a second release of the version, without its own
        assert words(another, 1512) is None and words(ours, 1512).startswith(changed)
        s._do("INSERT INTO mod_release_digests (version, variant, commit_sha, dll_sha256) VALUES ('1.0', 'OTHER', "
              "'abc', :h)", {"h": OTHER})                          # the record's own file, under another variant
        assert words(ours, 1512) is None
        s._do("DELETE FROM mod_release_digests WHERE dll_sha256 <> :h", {"h": RELEASED})
        assert words(ours, 1512).startswith(changed)

        async def again():
            async with live.sm() as db:
                await db.execute(fc.text(rmi.block()))
                await db.commit()
        _file(live, rmi.ROLLBACK_NAME)
        try:
            assert words(ours, 1512) is None                       # a table without the columns: the page answers
        finally:
            live.run(again())


def test_before_and_after_the_rollback_every_read_answers(live, table):
    s = table
    _mid, fid = _game(s, "own6", live.ids["admin"], OURS, live.ids["lo"], RELEASED)
    _run_on(live, lambda run: ob.ob_add(run, [OURS], None, S_ADMIN))
    _file(live, "485_own_test_builds.sql")                         # a second run keeps the row
    with _rules(live, BUILD):
        assert _get(live, "findings")["own_builds"]["findings"] == 1
        _file(live, "rollback_485_own_test_builds.sql")
        _file(live, "rollback_485_own_test_builds.sql")            # and a second rollback drops nothing
        body = _get(live, "findings")
        assert [i["id"] for i in body["items"]] == [fid] and body["own_builds"]["ready"] is False
        for read, q in (("overview", {}), ("cheats", {}), ("players", {}), ("player", {"id": S_ADMIN})):
            assert _get(live, read, **q)["own_builds"]["ready"] is False, read


def test_a_sitting_checks_newest_games_are_kept_and_the_cut_is_said(live, monkeypatch):
    s = Seed(live)
    old, new = s.match(ended=s.ended - timedelta(hours=1)), s.match()
    for n, mid in enumerate((old, new)):
        s.finding(R_SITS, mid, [{"subject_is_lo": True, "r": 0.6, "o": 0.3}], scope="sitting", domain="seat",
                  dedup="%s|%s|%d" % (s.lo, s.hi, n))
    with _rules(live, _rule(R_SITS, cp_active.sit_spec())):
        body = _get(live, "cheats")
        d = _docs(body)[R_SITS]
        assert (d["games_judged"], d["games_cut"], body["sitting_checks_cut"]) == (2, False, 0)
        monkeypatch.setitem(cp.BOUNDS, "SITTING_GAMES", 1)
        for read, q in (("overview", {}), ("cheats", {}), ("players", {}), ("player", {"id": live.ids["slo"]})):
            assert _get(live, read, **q)["sitting_checks_cut"] == 1, read
        d = _docs(_get(live, "cheats"))[R_SITS]
        assert (d["games_judged"], d["games_cut"], d["times_fired"], d["times_fired_in_base"]) == (1, True, 2, 1)
        assert _covered_ids(live, s) == [new]


def test_the_newest_of_three_games_is_the_one_kept(live, monkeypatch):
    """One game more than the statement reads (the cap and one): only then does the statement's own order show."""
    s = Seed(live)
    for hours in (2, 1):
        s.match(ended=s.ended - timedelta(hours=hours))
    new = s.match()
    monkeypatch.setitem(cp.BOUNDS, "SITTING_GAMES", 1)
    with _rules(live, _rule(R_SITS, cp_active.sit_spec())):
        assert _covered_ids(live, s) == [new]


def _covered_ids(live, s):
    async def go():
        async with live.sm() as db:
            out = await cp.sitting_base(db, {R_SITS: _rule(R_SITS, cp_active.sit_spec())}, s.now - timedelta(days=7),
                                        s.now)
            return out["rjm"]
    return live.run(go())

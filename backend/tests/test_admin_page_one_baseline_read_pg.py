"""One read of the earlier games for a page of the admin report, not one a seat (admin_evidence.read_baselines), on PostgreSQL,
and the rank of a figure found by bisection (pop_measures).

  OB1  for every seat of the page the baseline is, row for row, what the seat's own read returns: other opponents, both seats of
       the account, a covered game, an invalidated game, equal times, more earlier games than the scan takes;
  OB2  a page asks three statements (the flags, the ids, the rows) whatever the number of its games;
  OB3  the rank is mid_rank's number, to the last bit;
  OB4  many games of one time around the scan's end, where the id alone decides, and a seat without any earlier game: the same
       rows as the seat's own read, and an empty baseline that is there;
  OB5  the statement reads through an index. Walked in the index's order it reads four times the scan a seat, however long the
       history is. By any plan it reads no game but the seat's earlier ones, once for the floor, and twice the scan of them again."""
import asyncio  # noqa: F401  (the fixture's loop)
import datetime as dt
import os
import random
import sys
import types
import uuid
from array import array

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(HERE, "..", "api"), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import admin_evidence as ae  # noqa: E402
import test_admin_evidence_explain_pg as plans  # noqa: E402
from mail_watch_kit import mutant, red  # noqa: E402
from test_admin_evidence_cells_pg import T0, live  # noqa: E402,F401  (its schema and its rows)
from test_admin_evidence_explain_pg import db  # noqa: E402,F401  (its 60,000 games, with their statistics)

SCAN = 6


class Counting:
    def __init__(self, conn):
        self.conn, self.said = conn, []

    async def execute(self, stmt, params=None):
        self.said.append(str(stmt))
        return await self.conn.execute(stmt, params)


async def page(live):
    """Accounts a, b, c and a page of three games of a, two of them against b; earlier games of each, more than the scan for a."""
    a, b, c = (uuid.uuid4() for _ in range(3))
    for i in range(14):                                  # a in both seats, against b and c, two games at one time
        at = T0 + dt.timedelta(hours=i // 2)
        p1, p2 = ((a, b), (c, a), (b, c))[i % 3]
        await live.match(p1, p2, at, reporter=p1, p1_net_hitch50=i, p2_net_hitch50=i + 50,
                         id=uuid.UUID(int=(i % 2 << 127) + i + 1))         # of two at one time, one sorts below a page's game
    await live.match(a, b, T0 + dt.timedelta(hours=5, minutes=1), reporter=a, invalidated_at=T0, p1_net_hitch50=999)
    ids = []
    for i, (p1, p2) in enumerate(((a, b), (c, a), (b, a))):
        ids.append(await live.match(p1, p2, T0 + dt.timedelta(hours=4 + 2 * i), reporter=p1, p1_net_hitch50=7,
                                    id=uuid.UUID(int=(1 << 126) + i)))
    covered = [ids[0], ids[2]]                           # the page's own first and last game
    games = await ae._game_rows(live.conn, ids[::-1])    # the page's own statement, newest first, as the page has them
    assert [g["id"] for g in games] == ids[::-1]
    return (a, b, c), games, covered


def shown(base):
    return [(str(r["id"]), r["ended_at"], r["p1_net_hitch50"]) for r in base.rows], base.read, str(base.account)


def rows_scene(live, mp):
    mp.setitem(ae.AER_CONTRACT_BOUNDS, "BASELINE_SCAN", SCAN - 1)

    async def go():
        _who, games, covered = await page(live)
        got = await ae.read_baselines(live.conn, games, covered)
        assert len(got) == 2 * len(games), ("OB1", len(got))
        full = 0
        for g in games:
            for seat in ("player1_id", "player2_id"):
                own = await ae.read_baseline(live.conn, g[seat], g["ended_at"], g["id"], covered=[str(c) for c in covered])
                assert shown(got[(str(g[seat]), str(g["id"]))]) == shown(own), ("OB1", g["ended_at"], seat)
                full += own.read == SCAN
        assert full >= 2, ("the scan was never reached", full)
    live.run(go())


def statements_scene(live):
    async def go():
        who, games, covered = await page(live)
        db = Counting(live.conn)
        subjects = {str(p): {"i": i, "steam_id": "steam-%d" % i, "name": "n"} for i, p in enumerate(who)}
        out = await ae._game_page(types.SimpleNamespace(db=db), games, covered, subjects, types.SimpleNamespace(values={}))
        assert len(out) == 3 and all(len(g["seats"]) == 2 for g in out), out
        assert len(db.said) == 3, ("OB2", len(db.said))
    live.run(go())


def test_the_page_reads_what_each_seat_read(live, monkeypatch):
    rows_scene(live, monkeypatch)


def test_the_page_asks_three_statements(live):
    statements_scene(live)


NOT_BEFORE = ("(r[\"ended_at\"], str(r[\"id\"])) < (ended, str(ident))", "True")
MUTANTS = {
    "a-later-game-is-in-it": [NOT_BEFORE],
    "only-the-time-decides": [(NOT_BEFORE[0], "r[\"ended_at\"] < ended")],
    "more-than-the-scan": [("rows[:scan]", "rows")],
    "another-accounts-games": [("str(r[\"id\"]) in mine and ", "")],
}


@pytest.mark.parametrize("name", sorted(MUTANTS))
def test_each_rule_is_seen(live, monkeypatch, name):
    mutant(monkeypatch, ae, "read_baselines", MUTANTS[name])
    with red("OB1"):
        rows_scene(live, monkeypatch)


@pytest.mark.parametrize("name,old,new", [
    ("covered", "      AND m.id <> ALL(CAST(:covered AS uuid[]))\n", ""),
    ("invalidated", " AND m.invalidated_at IS NULL", "")])
def test_each_condition_is_seen(live, monkeypatch, name, old, new):
    assert ae.SEAT_BASELINE_IDS_SQL.count(old) == 4, name        # the floor and the numbered rows, each for both columns
    sql = ae.SEAT_BASELINE_IDS_SQL.replace(old, new)
    if name == "covered":                                # the parameter stays named, so the statement still runs
        sql += " AND cardinality(CAST(:covered AS uuid[])) >= 0"
    monkeypatch.setattr(ae, "SEAT_BASELINE_IDS_SQL", sql)
    with red("OB1"):
        rows_scene(live, monkeypatch)


async def same_rows(live, games):
    """Every seat of `games` has its baseline, and it is what the seat's own read returns: {(account, match id): how many rows}."""
    got = await ae.read_baselines(live.conn, games, [])
    out = {}
    for g in games:
        for seat in ("player1_id", "player2_id"):
            key = (str(g[seat]), str(g["id"]))
            own = await ae.read_baseline(live.conn, g[seat], g["ended_at"], g["id"])
            assert key in got and shown(got[key]) == shown(own), ("OB4", seat, g["ended_at"], own.read)
            out[key] = own.read
    return out


def one_time_scene(live, mp):
    """20 games of a at ONE time, by turns in either column, and 4 older ones. One page's game has that same time too, with an id
    in the middle of theirs; the other is later. The scan (6) ends inside the 20 for both. d plays its first game on the page."""
    mp.setitem(ae.AER_CONTRACT_BOUNDS, "BASELINE_SCAN", SCAN - 1)

    async def go():
        a, b, c, d = (uuid.uuid4() for _ in range(4))
        for i in range(24):
            p1, p2 = ((a, b), (c, a))[i % 2]
            await live.match(p1, p2, T0 - dt.timedelta(hours=i // 20), id=uuid.UUID(int=(i * 7 % 20 << 120) + i + 1))
        among = await live.match(a, d, T0, id=uuid.UUID(int=(12 << 120) + 100))
        later = await live.match(b, a, T0 + dt.timedelta(hours=1))
        games = await live.rows("m.id = ANY(CAST(:ids AS uuid[]))", {"ids": [str(among), str(later)]})
        read = await same_rows(live, games)
        assert read[(str(a), str(among))] == read[(str(a), str(later))] == SCAN, ("the scan was never reached", read)
        assert read[(str(d), str(among))] == 0, ("d has an earlier game", read)
    live.run(go())


def test_games_of_one_time_and_a_seat_without_any(live, monkeypatch):
    one_time_scene(live, monkeypatch)


@pytest.mark.parametrize("name,old,new,times", [
    ("the-floors-own-time-is-left-out", "m.ended_at >= COALESCE(", "m.ended_at > COALESCE(", 2),
    ("the-lower-id-comes-first", "ORDER BY e.ended_at DESC, e.id DESC", "ORDER BY e.ended_at DESC, e.id", 1)])
def test_each_tie_is_seen(live, monkeypatch, name, old, new, times):
    assert ae.SEAT_BASELINE_IDS_SQL.count(old) == times, name
    monkeypatch.setattr(ae, "SEAT_BASELINE_IDS_SQL", ae.SEAT_BASELINE_IDS_SQL.replace(old, new))
    with red("OB4"):
        one_time_scene(live, monkeypatch)


def test_a_seat_that_is_not_there_is_seen(live, monkeypatch):
    """The baseline of a seat without any row must be an empty one: a page takes a missing one for a fault."""
    mutant(monkeypatch, ae, "read_baselines", [("        out[(str(account), str(ident))] = Baseline(",
                                                "        if rows: out[(str(account), str(ident))] = Baseline(")])
    with red("OB4"):
        one_time_scene(live, monkeypatch)


FORMS = {"the server's own": (), "walked": ("enable_bitmapscan", "enable_sort"), "sorted": ("enable_indexscan",)}


def reading_scene(db, mode, form):
    """Five games in a row of an account with 10,000, some 6,000 of them earlier, in the plan test's own tables: the rows of
    `matches` that the server read, by its own count. The plan is that of a first run or of a later one (`mode`), and the floor is
    found as `form` says: walked in the index's order, or all earlier games of the seat read by the index and sorted."""
    scan = ae.AER_CONTRACT_BOUNDS["BASELINE_SCAN"] + 1
    games = db.run(db.conn.fetch("SELECT id, player1_id, player2_id, ended_at FROM matches WHERE player1_id = $1 OR player2_id = $1"
                                 " ORDER BY ended_at DESC, id DESC OFFSET 4000 LIMIT 5", db.seed.D))
    seats = [(g[k], g["ended_at"], g["id"]) for g in games for k in ("player1_id", "player2_id")]
    params = {"s": [s for s, _e, _i in seats], "g_ended": [e for _s, e, _i in seats], "g_id": [i for _s, _e, i in seats],
              "covered": []}
    if mode == "generic":                                # its EXECUTE takes words, so a list is written as one
        params = {k: "{%s}" % ",".join('"%s"' % v for v in vals) for k, vals in params.items()}
    earlier = sum(db.run(db.conn.fetchval("SELECT count(*) FROM matches WHERE (player1_id = $1 OR player2_id = $1)"
                                          " AND (ended_at, id) < ($2, $3)", s, e, i)) for s, e, i in seats)
    assert earlier > 5 * 10 * scan, ("the history is not long", earlier)
    try:
        for name in FORMS[form]:
            db.run(db.conn.execute("SET %s = off" % name))
        plan = db.run(plans._explain(db.conn, ae.SEAT_BASELINE_IDS_SQL, dict(params, scan=scan), mode))
    finally:
        for name in FORMS[form]:
            db.run(db.conn.execute("RESET %s" % name))
    here = [n for n, _path in plans._walk(plan) if n.get("Relation Name") == "matches"]
    kinds, read = {n["Node Type"] for n in here}, sum(plans._touched(n) for n in here)
    assert {"walked": "Bitmap Heap Scan" not in kinds, "sorted": "Bitmap Heap Scan" in kinds}.get(form, True), (form, kinds)
    # the 100: five others' games, games of the floor's own time, and rounding
    bound = (5 * 4 * scan if form == "walked" else earlier + 5 * 2 * scan) + 100
    assert here and "Seq Scan" not in kinds and read <= bound, ("OB5", form, read, bound, plans._compact(plan))
    assert read > 5 * scan, ("nothing was measured", read)


@pytest.mark.parametrize("mode", plans.MODES)
def test_a_long_history_is_not_read_whole(db, mode):
    reading_scene(db, mode, "walked")


@pytest.mark.parametrize("form", ["the server's own", "sorted"])
@pytest.mark.parametrize("mode", plans.MODES)
def test_no_plan_reads_more_than_the_earlier_games_and_twice_the_scan(db, mode, form):
    reading_scene(db, mode, form)


def test_a_floor_over_the_later_games_too_is_seen(db, monkeypatch):
    """The floor without the anchor: sorted, it reads the account's later games as well."""
    anchor = "      AND (m.ended_at, m.id) < (a.g_ended, a.g_id)\n"
    assert ae.SEAT_BASELINE_IDS_SQL.count(anchor) == 4
    monkeypatch.setattr(ae, "SEAT_BASELINE_IDS_SQL", ae.SEAT_BASELINE_IDS_SQL.replace(anchor, "", 2))
    with red("OB5"):
        reading_scene(db, "custom", "sorted")


def test_without_the_floor_it_is_read_whole(db, monkeypatch):
    """The same rows come out, so the count alone shows it."""
    sql = ae.SEAT_BASELINE_IDS_SQL
    for floor in ("a.floor1,", "a.floor2,"):
        assert sql.count("COALESCE(" + floor) == 1, floor
        sql = sql.replace("COALESCE(" + floor, "COALESCE(CAST(NULL AS timestamptz),")
    monkeypatch.setattr(ae, "SEAT_BASELINE_IDS_SQL", sql)
    with red("OB5"):
        reading_scene(db, "custom", "walked")


def test_a_read_for_each_seat_is_seen(live, monkeypatch):
    async def seat_by_seat(db, games, covered):
        return {(str(g[k]), str(g["id"])): await ae.read_baseline(db, g[k], g["ended_at"], g["id"], covered=covered)
                for g in games for k in ("player1_id", "player2_id")}
    monkeypatch.setattr(ae, "read_baselines", seat_by_seat)
    with red("OB2"):
        statements_scene(live)


def ranks():
    rng = random.Random(22)
    for n in (1, 2, 3, 7, 100, 2000):
        vals = array("d", sorted(rng.choice((0.0, 1.0, rng.random() * 9, float(rng.randrange(12)))) for _ in range(n)))
        for value in {vals[0], vals[n // 2], vals[-1], -1.0, 0.0, 3, 5.5, 99.0}:
            got = ae.pop_measures(vals, value)
            assert got["pop_rank"] == ae.mid_rank(value, vals) and got["pop_n"] == n, ("OB3", n, value, got["pop_rank"])
    assert ae.pop_measures(array("d", [1.0]), None)["pop_rank"] is None, "OB3"
    assert ae.pop_measures(array("d"), 1.0) == {"pop_rank": None, "pop_n": 0, "pop_p50": None, "pop_p90": None,
                                                "pop_p99": None}, "OB3"


def test_the_rank_is_mid_rank():
    ranks()


def test_a_lower_rank_is_seen(monkeypatch):
    mutant(monkeypatch, ae, "pop_measures", [("bisect_right(values, value)) /", "bisect_left(values, value)) /")])
    with red("OB3"):
        ranks()


def test_the_rank_does_not_walk_the_population():
    class Once(array):
        reads = 0

        def __getitem__(self, i):
            type(self).reads += 1
            return super().__getitem__(i)

        def __iter__(self):
            raise AssertionError(("OB3", "it walks"))
    vals = Once("d", [float(i) for i in range(2000)])
    assert ae.pop_measures(vals, 1000.0)["pop_rank"] == 0.50025, "OB3"

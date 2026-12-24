"""PING-ONE-HOUR: a room issuance stores and prints no ping.

A player's ping map is deleted one hour after it arrived (player_region_pings)
or with the queue row it stands on (ranked_queue.region_pings). This file
drives every route that issues a room by the maps, end to end through main.app
over PostgreSQL, with maps of numbers that occur nowhere else, and asserts:

  * the picked region is the one the maps, or their absence, call for;
  * the pick line has exactly the fields named here, none of them a ping;
  * nothing the process printed during the issuance holds one of the numbers;
  * no row of a table that outlives the issuance holds one of them, the
    lobby row's region_detail included, whose whole key set is asserted.

Two controls: the maps ARE on the rows the route reads (each case reads them
back before it calls), and the check itself finds a number where one is put.

The setups are the routes' own, from test_match_hold_admission_routes_pg.
Runs under CF_TEST_PG_DSN as the other PostgreSQL suites.
"""

import json
import os
import re
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import main  # noqa: E402
import test_match_hold_admission_routes_pg as R  # noqa: E402

# Every seat measures eu lowest and us at least 46 ms above it, so the maps
# call for eu while every queue row says us. Three digits, all of them primes:
# no clock field, no version part and no count of these cases has the shape.
MAPS = ({"eu": 637, "us": 683}, {"eu": 641, "us": 691},
        {"eu": 643, "us": 701}, {"eu": 647, "us": 709})
NUMBERS = sorted({ms for m in MAPS for ms in m.values()})
# A number standing on its own: not a part of a longer run of letters, digits,
# dots, dashes or underscores (an id, a room name, a fraction of a second).
_TOKEN = re.compile(r"(?<![0-9A-Za-z_.\-])(?:%s)(?![0-9A-Za-z_.\-])" % "|".join(map(str, NUMBERS)))

GROUP_LINE = re.compile(
    r"\[GROUP-REGION\] (?P<label>[a-z-]+) room=\S+ pick=(?P<pick>[a-z]+) why=(?P<why>[a-z]+)"
    r" baseline=(?P<baseline>[a-z]+|-) legacy=(?P<legacy>[a-z]+) n=(?P<n>\d+|-) gain=(?P<gain>\d+|-)"
    r" tie=(?:measured|lexical|-) seats=(?P<seats>(?:\[[a-z_]+\])+|-)(?P<error> error=.*)?")
QUEUE_LINE = re.compile(
    r"\[QUEUE-REGION\] room=\S+ pick=(?P<pick>[a-z]+)"
    r" (?:rung=pings ladder=(?P<ladder>[a-z]+)|rung=ladder why=(?P<why>[a-z-]+))"
    r"(?: cand=(?P<cand>[a-z]+))?(?: refs=(?P<refs>[a-z,]+))?")

# setup -> (the label its line carries, the queue table of its seats)
GROUPS = {
    "team_queue_poll_issue": ("team", "team_queue"),
    "ovt_queue_poll": ("ovt", "ovt_queue"),
    "ovt_lobby_start": ("ovt-lobby", "ovt_queue"),
    "ffa_lock_roster": ("ffa-lobby", "ffa_queue"),
    "ffa_queue_poll": ("ffa", "ffa_queue"),
}
# branch -> (age of the maps in seconds or None for no map, pick, why)
GROUP_BRANCHES = {
    "fresh": (5, "eu", "baseline"),
    "stale": (main.REGION_PINGS_ISSUANCE_MAX_AGE_S + 60, "eu", "quorum"),
    "absent": (None, "us", "quorum"),
    "error": (5, "us", "error"),
}
PAIRS = ("ranked_queue_poll_issue", "queue_ready_formation")
PAIR_BRANCHES = {
    "fresh": (5, "eu", None),
    "stale": (main.REGION_PINGS_ROOM_MAX_AGE_S + 60, "us", "stale"),
    "absent": (None, "us", "no-maps"),
    "refused": (5, "us", "no-maps"),
}
# The tables an issuance writes. player_region_pings and ranked_queue are the
# two places where a map stands by design and are read by the first control.
KEPT = ("team_queue", "ovt_queue", "ffa_queue", "queue_leases", "ranked_series", "team_series",
        "ovt_series", "team_lobbies", "ovt_lobbies", "ffa_lobbies", "ffa_assembly_seats")


def _numbers_in(text):
    return sorted(set(_TOKEN.findall(text)))


async def _kept_rows(conn):
    out = {}
    for table in KEPT:
        for r in await conn.fetch("SELECT to_jsonb(t)::text AS row FROM %s t" % table):
            hit = _numbers_in(r["row"])
            if hit:
                out.setdefault(table, []).append((hit, r["row"]))
    return out


async def _store_group_maps(conn, pids, age):
    for pid, pmap in zip(pids, MAPS):
        await conn.execute(
            "INSERT INTO player_region_pings (player_id, pings, measured_at)"
            " VALUES ($1, $2::text::jsonb, now() - make_interval(secs => $3))",
            pid, json.dumps(pmap), float(age))
    stood = await conn.fetch("SELECT pings::text AS p FROM player_region_pings")
    assert sorted(json.loads(r["p"])["eu"] for r in stood) == [m["eu"] for m in MAPS[:len(pids)]], (
        "control: the maps are not on the rows the route reads", stood)


@pytest.mark.parametrize("branch", sorted(GROUP_BRANCHES))
@pytest.mark.parametrize("setup", sorted(GROUPS))
def test_a_group_issuance_stores_and_prints_no_ping(monkeypatch, capsys, setup, branch):
    """2v2, 1v2 (queue and hosted lobby) and FFA (Start and queue), with fresh
    maps, stale maps, no map, and an exception after the maps were read."""
    label, table = GROUPS[setup]
    age, want_pick, want_why = GROUP_BRANCHES[branch]

    async def body(w, sm):
        case = await R.SETUPS[setup](w, monkeypatch)
        await w.conn.execute(
            "UPDATE %s SET region = 'us' WHERE player_id = ANY($1::uuid[])" % table, case.pids)
        if age is not None:
            await _store_group_maps(w.conn, case.pids, age)
        if branch == "error":
            async def _raises(db):
                raise RuntimeError("volumes")
            monkeypatch.setattr(main, "_region_volumes", _raises)
        capsys.readouterr()
        r = await case.call()
        printed = "".join(capsys.readouterr())
        assert r.status_code == 200, (setup, branch, r.status_code, r.text[:400])

        lines = [ln for ln in printed.splitlines() if ln.startswith("[GROUP-REGION] ")]
        assert len(lines) == 1, (setup, branch, lines)
        assert _numbers_in(printed) == [], ("a ping was printed", setup, branch, lines)
        got = GROUP_LINE.fullmatch(lines[0])
        assert got, ("the pick line's fields", setup, branch, lines[0])
        n = len(case.pids)
        assert (got["label"], got["pick"], got["why"], got["legacy"]) == (label, want_pick, want_why, "us"), lines[0]
        if branch == "error":
            assert (got["n"], got["seats"], got["error"]) == ("-", "-", " error=RuntimeError: volumes"), lines[0]
        else:
            state = {"fresh": "[fresh]", "stale": "[stale]", "absent": "[absent]"}[branch]
            assert (got["baseline"], got["n"], got["seats"], got["error"]) == (
                want_pick, str(n), state * n, None), lines[0]

        assert await _kept_rows(w.conn) == {}, ("a ping was stored", setup, branch)
        if setup == "ffa_lock_roster":
            row = await w.conn.fetchrow("SELECT region, region_why, region_detail::text AS d FROM ffa_lobbies")
            assert (row["region"], row["region_why"]) == (want_pick, want_why), (branch, dict(row))
            detail = json.loads(row["d"])
            if branch == "error":
                assert detail == {"v": 2, "error": True}, detail
            else:
                detail["seats"] = sorted(detail["seats"], key=lambda s: s["slot"])
                fresh = branch == "fresh"
                assert detail == {
                    "v": 2, "baseline": want_pick, "tie": None, "n": 3, "gain": 0 if fresh else None,
                    "seats": [{"slot": i, "state": branch} for i in range(3)],
                    "candidates": [{"region": "us", "gain": 0, "admitted_by": None}] if fresh else []}, detail
    R._run(monkeypatch, body)


@pytest.mark.parametrize("branch", sorted(PAIR_BRANCHES))
@pytest.mark.parametrize("setup", PAIRS)
def test_a_pair_issuance_stores_and_prints_no_ping(monkeypatch, capsys, setup, branch):
    """1v1, by the poll and by the ready call, with fresh maps, one stale map,
    no map, and a map the validator refuses."""
    age, want_pick, want_why = PAIR_BRANCHES[branch]

    async def body(w, sm):
        case = await R.SETUPS[setup](w, monkeypatch)
        await w.conn.execute(
            "UPDATE ranked_queue SET region = 'us', home_region = NULL WHERE player_id = ANY($1::uuid[])", case.pids)
        if age is not None:
            for i, pid in enumerate(case.pids):
                pmap = dict(MAPS[i], **({"NOT A CODE": 719} if branch == "refused" else {}))
                await w.conn.execute(
                    "UPDATE ranked_queue SET region_pings = $2::text::jsonb,"
                    " region_pings_at = now() - make_interval(secs => $3) WHERE player_id = $1",
                    pid, json.dumps(pmap), float(age if i or branch != "stale" else 5))
            stood = await w.conn.fetch("SELECT region_pings::text AS p FROM ranked_queue")
            assert sorted(json.loads(r["p"])["eu"] for r in stood) == [637, 641], (
                "control: the maps are not on the rows the route reads", stood)
        capsys.readouterr()
        r = await case.call()
        printed = "".join(capsys.readouterr())
        assert r.status_code == 200, (setup, branch, r.status_code, r.text[:400])

        lines = [ln for ln in printed.splitlines() if ln.startswith("[QUEUE-REGION] ")]
        assert len(lines) == 2, (setup, branch, lines)
        assert _numbers_in(printed) == [], ("a ping was printed", setup, branch, lines)
        got = QUEUE_LINE.fullmatch(lines[0])
        assert got, ("the pick line's fields", setup, branch, lines[0])
        fresh = branch == "fresh"
        assert (got["pick"], got["ladder"], got["why"], got["cand"], got["refs"]) == (
            want_pick, "us" if fresh else None, want_why, "eu" if fresh else None,
            "eu" if fresh else None), lines[0]
        assert await _kept_rows(w.conn) == {}, ("a ping was stored", setup, branch)
    R._run(monkeypatch, body)


def test_the_number_check_finds_a_number_where_one_is_put():
    """The control of _numbers_in: the old forms of both lines and of the
    stored projection are found, and the look-alikes beside a pick are not."""
    for text in ("members=0a637b:fresh:637/683", "sum_b=637", "worst=641 ladder=us",
                 "cand_ms=637/641 ladder_ms=683/691", '{"cost_b": 643, "cost_pick": 643}',
                 "map={eu:637,us:683}", "bound=703/-,691"):
        assert _numbers_in(text), text
    for text in ("room=team_a637b", "0a637c-683d", "2026-12-22 05:37:41.637+00", "s2637641", "v1.683.0", "n=3 gain=2"):
        assert _numbers_in(text) == [], text

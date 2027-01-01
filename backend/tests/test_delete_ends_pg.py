"""A deleted account's Steam id is never written again; the deletion itself ends what the
account left open; and the account is casual only, for good (ruled 23 Dec 2026).

Against a real PostgreSQL built from the migrations, through the routes' own functions: the
world of test_report_room_kind_pg.py and the schema builder of test_title_ladder_hooks_live.py
(LADDER_TEST_PG_DSN, its fail-not-skip rule). `gone(...)` deletes an account through
main.delete_player_data. `naming` looks for a string in every column of every table.
"""
import asyncio
import contextlib
import hashlib
import hmac
import pathlib
import time
from datetime import datetime, timedelta, timezone

import asyncpg
import pytest
from fastapi import HTTPException
from sqlalchemy import select, text

import cf_asm  # noqa: E402
import ladder_pg_harness as harness  # noqa: E402
import main  # noqa: E402
import models  # noqa: E402
import schemas  # noqa: E402
import test_report_room_kind_pg as rooms  # noqa: E402
import test_title_ladder_hooks_live as live  # noqa: E402
import tournaments  # noqa: E402
from test_match_duplicate_report_pg import _changed, _tables  # noqa: E402
from test_title_ladder_hooks_live import opened  # noqa: E402,F401  (fixture)

P1, P2, P3, P4, BETTOR = rooms.P1, rooms.P2, rooms.P3, rooms.P4, rooms.BETTOR
NAMELESS = "deleted_nameless"
WIN_FROM = main.DELETED_SERIES_WIN_FROM   # the real moment; `armed` moves it back for the tests of the rule itself
NOT_REGISTERED = (404, "One or more players not registered")


@pytest.fixture
def armed(opened, monkeypatch):
    """The hashes of deleted ids need a secret; the reports' own signature is not the subject."""
    live._require_live_pg()
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", rooms.KEY)
    monkeypatch.setattr(main, "verify_hmac", lambda _report: True)
    monkeypatch.delenv("STEAM_WEB_API_KEY", raising=False)
    monkeypatch.setattr(main, "_presence_is_online", lambda _steam: False)
    monkeypatch.setattr(main, "DELETED_SERIES_WIN_FROM", datetime(2026, 1, 1, tzinfo=timezone.utc))


def _sig(canonical):
    return hmac.new(rooms.KEY.encode(), canonical.encode(), hashlib.sha256).hexdigest()


async def gone(sm, *steams):
    """Each account deleted, by its own route."""
    for steam in steams:
        async with sm() as db:
            answer, exc, lines = await live._call(
                main.delete_player_data, steam, cf_asm.FakeRequest(), sig=_sig("delete:" + steam), _slot=None, db=db)
        assert exc is None and answer["status"] == "anonymized", (answer, exc, lines[-3:])
    return lines


async def naming(schema, needle):
    """{table: rows in which `needle` stands, in any column of any type}."""
    conn = await harness.connect_bound(live.DSN, schema)
    try:
        names = [r[0] for r in await conn.fetch("SELECT tablename FROM pg_tables WHERE schemaname = $1", schema)]
        found = {t: await conn.fetchval('SELECT count(*) FROM "%s" x WHERE strpos(x::text, $1) > 0' % t, needle)
                 for t in names}
        return {t: n for t, n in found.items() if n}
    finally:
        await conn.close()


async def leftover(sm, steam):
    """The row that an earlier build made for the id of a deleted account: the raw id, Ranked ON."""
    async with sm() as db:
        row = await live._insert(db, "players", {
            "steam_id": steam, "display_name": "[Deleted User]", "ranked_enabled": True})
        await db.execute(text("UPDATE players SET deleted_at = NOW(), mod_seen_at = NOW() WHERE id = :i"), {"i": row["id"]})
        await db.execute(text("INSERT INTO glicko_ratings (player_id, rating, rating_deviation, volatility)"
                              " VALUES (:i, 1500, 350, 0.06)"), {"i": row["id"]})
        await db.commit()
        return row["id"]


async def purse(sm, pid):
    """What a game may move of one player: rating, deviation, gold and XP."""
    return (await rooms._rows(
        sm, "SELECT g.rating, g.rating_deviation, p.gold_earned, p.total_xp,"
            " (SELECT count(*) FROM gold_transactions t WHERE t.player_id = p.id)"
            " FROM players p JOIN glicko_ratings g ON g.player_id = p.id WHERE p.id = :p", p=pid))[0]


async def deleted_rows(sm):
    return await rooms._rows(sm, "SELECT steam_id, ranked_enabled FROM players"
                                 " WHERE display_name = '[Deleted User]' ORDER BY steam_id")


def told(room, by, number="777001", *, pair=(P1, P2), rounds=(5, 0), ago=900):
    a, b = pair
    return live._report_1v1("%s_%s_r%d" % (room, number, sum(rounds)), a=a, b=b, ranked=True).model_copy(update={
        "p1_rounds_won": rounds[0], "p2_rounds_won": rounds[1], "reported_by_steam_id": by,
        "started_at": datetime.now(timezone.utc) - timedelta(seconds=ago)})


# -- (a) a report that names a deleted account --------------------------------

@pytest.mark.parametrize("left_over", (False, True), ids=("no_row", "a_row_an_earlier_build_made"))
@pytest.mark.parametrize("room, issued", (("KQZRWA", False), ("ranked_0a1b2c3d4e5f", True), ("ranked_0a1b2c3d4e5f", False)),
                         ids=("private_room", "queue_room", "queue_room_whose_record_is_gone"))
def test_a_1v1_report_that_names_a_deleted_account(armed, room, issued, left_over):
    """RED BEFORE: a row with the raw id and Ranked ON; from the private room the game is rated. In
    the room whose record is gone the report's own kind stands, so there the rule itself is asked.
    THE CONDITION: casual, no series, nobody's rating, gold or XP moves, the id stands nowhere new."""
    async def _go():
        async with live._case() as (schema, sm):
            ids = await rooms._players(sm)
            await rooms._exec(sm, "UPDATE players SET mod_seen_at = NOW()")
            if issued:
                await rooms._issue(sm, room, ids[P1], ids[P2])
            await gone(sm, P2)
            if left_over:
                await leftover(sm, P2)
            stood, before = await naming(schema, P2), await purse(sm, ids[P1])
            got = await live._submit(sm, main.submit_match, told(room, P1))
            game = await rooms._rows(sm, "SELECT m.is_ranked, m.series_id, m.winner_id = :me, o.steam_id FROM matches m"
                                         " JOIN players o ON o.id IN (m.player1_id, m.player2_id) AND o.id <> :me", me=ids[P1])
            return (got, game, stood, await naming(schema, P2), before, await purse(sm, ids[P1]),
                    await rooms._rows(sm, "SELECT count(*) FROM ranked_series"), await deleted_rows(sm))
    got, game, stood, stands, before, after, series, rows = live._run(_go())
    assert rooms._verdict(got) == (200, "none"), got
    assert (got[0].xp_gained, got[0].gold_gained, got[0].series_score) == (0, 0, ""), got[0]
    assert game == [(False, None, True, NAMELESS)], game
    assert stands == stood, (stood, stands)
    assert "players" not in stood or left_over, stood
    assert before == after and series == [(0,)], (before, after, series)
    assert [r for r in rows if r[0] == NAMELESS] == [(NAMELESS, False)], rows


@pytest.mark.parametrize("record, says", (
    ("the pair", (200, "none")), ("the pair, listed the other way", (200, "none")), ("their bracket match", (200, "none")),
    ("the reporter and one who lives", (409, "this room was issued to other players")),
    ("two others, one of them deleted", (409, "this room was issued to other players"))))
def test_the_record_of_a_room_knows_the_seat_of_a_deleted_account(armed, record, says):
    """The report names P2, who deleted the account, so it stands with the nameless row. RED BEFORE: 409 in
    each. The room is theirs when its record has the reporter and a deleted account; no other record is."""
    async def _go():
        async with live._case() as (schema, sm):
            ids = await rooms._players(sm)
            room = "ranked_0a1b2c3d4e5f"
            if record == "their bracket match":
                room = (await rooms._bracket(sm, "async", ids[P1], ids[P2]))["room"]
            else:
                one, two = {"the pair": (P1, P2), "the pair, listed the other way": (P2, P1),
                            "the reporter and one who lives": (P1, P3)}.get(record, (P2, P3))
                await rooms._issue(sm, room, ids[one], ids[two])
            await gone(sm, P2)
            stood = await naming(schema, P2)
            got = await live._submit(sm, main.submit_match, told(room, P1))
            return (rooms._verdict(got), stood == await naming(schema, P2),
                    await rooms._rows(sm, "SELECT is_ranked, series_id FROM matches"), await deleted_rows(sm))
    verdict, unnamed, games, rows = live._run(_go())
    assert verdict == says and unnamed, (verdict, unnamed)
    assert games == ([(False, None)] if says[0] == 200 else []), games
    assert len(rows) == (2 if says[0] == 200 else 1), "a refused report makes no row: %r" % (rows,)


NEW_ID = "76561199000000771"


def test_a_new_opponent_who_deleted_nothing_still_gets_a_row_of_their_own(armed):
    """CONTROL on both trees: a player first named by the other one's report, with a deleted account in
    the ledger: their own id, Ranked ON, a rating row, and no nameless row is made."""
    async def _go():
        async with live._case() as (_schema, sm):
            await rooms._players(sm)
            await gone(sm, P2)
            got = await live._submit(sm, main.submit_match, told("KQZRWA", P1, pair=(P1, NEW_ID)))
            return got, await rooms._rows(
                sm, "SELECT p.ranked_enabled, p.deleted_at, (SELECT count(*) FROM glicko_ratings g WHERE g.player_id = p.id)"
                    " FROM players p WHERE p.steam_id = :s", s=NEW_ID), await deleted_rows(sm)
    got, row, rows = live._run(_go())
    assert rooms._verdict(got)[0] == 200 and row == [(True, None, 1)], (got, row)
    assert NAMELESS not in [r[0] for r in rows], rows


def test_three_short_games_against_three_deleted_accounts_are_no_pattern(armed):
    """RED with the nameless row taken for one person: the third game voids all three."""
    async def _go():
        async with live._case() as (_schema, sm):
            await rooms._players(sm)
            await gone(sm, P2, P3, P4)
            for n, other in enumerate((P2, P3, P4)):
                report = told("room%d" % n, P1, "77700%d" % n, pair=(P1, other), ago=600 - 100 * n)
                got = await live._submit(sm, main.submit_match, report.model_copy(update={"match_duration": 30}))
                assert rooms._verdict(got) == (200, "none"), got
            return await rooms._rows(sm, "SELECT count(*), count(invalidated_at) FROM matches")
    assert live._run(_go()) == [(3, 0)]


def test_the_live_player_as_player_2_who_lost(armed):
    """The deleted account is player 1 of the report and won. A game before the deletion is answered as
    recorded, a later one is recorded with the nameless row as its winner."""
    async def _go():
        async with live._case() as (_schema, sm):
            ids = await rooms._players(sm)
            first = await live._submit(sm, main.submit_match, told("roomA", P1, pair=(P2, P1)))
            await gone(sm, P2)
            again = await live._submit(sm, main.submit_match, told("roomA", P1, pair=(P2, P1)))
            later = await live._submit(sm, main.submit_match, told("roomB", P1, "777009", pair=(P2, P1), ago=300))
            return first, again, later, await rooms._rows(
                sm, "SELECT m.player2_id = :me, w.steam_id FROM matches m JOIN players w ON w.id = m.winner_id"
                    " WHERE m.photon_room_id LIKE 'roomB%'", me=ids[P1])
    first, again, later, row = live._run(_go())
    assert rooms._verdict(again) == (200, "duplicate") and again[0].match_id == first[0].match_id, again
    assert rooms._verdict(later) == (200, "none") and row == [(True, NAMELESS)], (later, row)


def test_two_deleted_accounts_share_one_nameless_row(armed):
    """RED BEFORE: a row for each. Nothing in the row says which account it was."""
    async def _go():
        async with live._case() as (_schema, sm):
            await rooms._players(sm)
            await gone(sm, P2, P3)
            for room, other in (("roomA", P2), ("roomB", P3), ("roomC", P2)):
                got = await live._submit(sm, main.submit_match, told(room, P1, pair=(P1, other)))
                assert rooms._verdict(got) == (200, "none"), got
            return await rooms._rows(sm, "SELECT count(DISTINCT player2_id), count(*) FROM matches"), await deleted_rows(sm)
    games, rows = live._run(_go())
    assert games == [(1, 3)], games
    assert len(rows) == 3 and rows.count((NAMELESS, False)) == 1, rows


@pytest.mark.parametrize("rounds", ((5, 0), (5, 1)), ids=("the_same_report", "another_total"))
def test_a_game_recorded_before_the_deletion_is_answered_as_recorded(armed, rounds):
    """RED BEFORE: the repeat finds no player under the id, so it is a second game."""
    async def _go():
        async with live._case() as (schema, sm):
            ids = await rooms._players(sm)
            first = await live._submit(sm, main.submit_match, told("roomA", P1))
            await gone(sm, P2)
            before = await _tables(schema)
            again = await live._submit(sm, main.submit_match, told("roomA", P1, rounds=rounds))
            other = await live._submit(sm, main.submit_match, told("roomA", P1, "777009", ago=300))
            return first, before, again, other, await rooms._rows(sm, "SELECT count(*) FROM matches"), ids
    first, _before, again, other, games, _ids = live._run(_go())
    assert rooms._verdict(first)[0] == 200, first
    assert rooms._verdict(again) == (200, "duplicate") and again[0].match_id == first[0].match_id, again
    assert rooms._verdict(other) == (200, "none"), "a later game in the room is a game of its own: %r" % (other,)
    assert games == [(2,)], games


def test_the_deleted_accounts_own_report_is_refused(armed):
    """RED BEFORE: 200, with a new row."""
    async def _go():
        async with live._case() as (schema, sm):
            await rooms._players(sm)
            await gone(sm, P2)
            before = await _tables(schema)
            got = await live._submit(sm, main.submit_match, told("roomA", P2))
            return rooms._verdict(got), _changed(before, await _tables(schema))
    assert live._run(_go()) == ((410, "account_deleted"), {})


def test_the_preflight_opens_nothing_against_a_deleted_account(armed, monkeypatch):
    """RED BEFORE: a row with the raw id and an open rated series."""
    async def _go():
        async with live._case() as (schema, sm):
            await rooms._players(sm)
            await rooms._exec(sm, "UPDATE players SET mod_seen_at = NOW()")
            await gone(sm, P2)
            before = await _tables(schema)
            answers = [await rooms._preflight(sm, monkeypatch, "KQZRWA", a=a, b=b) for a, b in ((P1, P2), (P2, P1))]
            return answers, _changed(before, await _tables(schema))
    answers, changed = live._run(_go())
    assert [a["status"] for a in answers] == ["not_ranked"] * 2 and changed == {}, (answers, changed)


def test_a_casual_leave_of_a_deleted_account_is_not_written(armed):
    """RED BEFORE: a row with the raw id, and a leave counted on it."""
    async def _go():
        async with live._case() as (schema, sm):
            await rooms._players(sm)
            await gone(sm, P2)
            before = await _tables(schema)
            async with sm() as db:
                got = await live._call(
                    main.report_casual_dc, live._FakeRequest(), reporter_steam_id=P1, leaver_steam_id=P2, room_id="roomA",
                    leaver_display_name="who", game_room_id=None, pts="5", rounds="1", db=db)
            return got, _changed(before, await _tables(schema))
    (answer, exc, _lines), changed = live._run(_go())
    assert exc is None and answer == {"status": "account_deleted"} and changed == {}, (answer, exc, changed)


# -- the doors to rated play ---------------------------------------------------

def _joins():
    return {
        "1v1 queue": (main.queue_join, schemas.QueueJoinRequest(steam_id=P2)),
        "2v2 queue": (main.team_queue_join, main.TeamQueueJoinRequest(steam_id=P2)),
        "1v2 queue": (main.ovt_queue_join, main._OvtQueueJoinReq(steam_id=P2)),
        "FFA queue": (main.ffa_queue_join, main._FfaQueueJoinReq(steam_id=P2)),
        "2v2 lobby": (main.team_lobby_create, main._LobbyCreateReq(steam_id=P2)),
        "1v2 lobby": (main.ovt_lobby_create, main._LobbyCreateReq(steam_id=P2)),
        "FFA lobby": (main.ffa_lobby_create, main._FfaLobbyCreateReq(steam_id=P2)),
    }


@pytest.mark.parametrize("left_over", (False, True), ids=("no_row", "a_row_an_earlier_build_made"))
def test_every_queue_and_lobby_refuses_a_deleted_account(armed, left_over):
    """CONTROL on both trees; red when the one question (_is_steam_id_purged) answers no."""
    async def _go():
        async with live._case() as (schema, sm):
            await rooms._players(sm)
            await gone(sm, P2)
            if left_over:
                await leftover(sm, P2)
            before, got = await _tables(schema), {}
            for name, (route, body) in _joins().items():
                async with sm() as db:
                    got[name] = await live._call(route, body, live._FakeRequest(), db=db)
            return got, _changed(before, await _tables(schema))
    got, changed = live._run(_go())
    assert {n: (getattr(r[1], "status_code", r), getattr(r[1], "detail", "")) for n, r in got.items()} == {
        n: (410, "account_deleted") for n in _joins()}, got
    assert changed == {}, changed


@pytest.mark.parametrize("left_over", (False, True), ids=("no_row", "a_row_an_earlier_build_made"))
def test_the_ranked_switch_and_a_tournament_refuse_a_deleted_account(armed, left_over):
    """CONTROL on both trees: 404, and nothing is written."""
    async def _go():
        async with live._case() as (schema, sm):
            ids = await rooms._players(sm)
            tour = await rooms._bracket(sm, "async", ids[P1], ids[P3])
            [(tid,)] = await rooms._rows(sm, "SELECT tournament_id FROM tournament_matches WHERE id = :m", m=tour["match"])
            await rooms._exec(sm, "UPDATE tournaments SET status = 'voting' WHERE id = :t", t=tid)
            await gone(sm, P2)
            if left_over:
                await leftover(sm, P2)
            before = await _tables(schema)
            async with sm() as db:
                switch = await live._call(main.toggle_ranked, P2, live._FakeRequest(), enabled=True,
                                          sig=_sig("toggle-ranked:%s:true" % P2), display_name=None, name_sig=None, db=db)
            async with sm() as db:
                sign_up = await live._call(tournaments.signup, tid, schemas.TournamentSignupRequest(steam_id=P2),
                                           live._FakeRequest(), db)
            return switch, sign_up, _changed(before, await _tables(schema))
    switch, sign_up, changed = live._run(_go())
    assert [getattr(r[1], "status_code", r) for r in (switch, sign_up)] == [404, 404], (switch, sign_up)
    assert changed == {}, changed


@pytest.mark.parametrize("mode", ("team", "ovt"))
def test_a_continuation_takes_no_leftover_row_for_a_player(armed, mode):
    """RED BEFORE: the leftover row counts as a registered player, and the route goes on (2v2 is
    rated). P1 is the lowest id and reports."""
    room = ("team_" if mode == "team" else "ovt_") + "0a1b2c3d4e5f"

    async def _go():
        async with live._case() as (schema, sm):
            await rooms._players(sm)
            await gone(sm, P2)
            await leftover(sm, P2)
            names = [P1, P2, P3, P4] if mode == "team" else [P1, P2, P3]
            req = main._TeamContinuationReq(
                reporter_steam_id=P1, room_id=room, t1a_steam=P1, t1b_steam=P2, t2a_steam=P3, t2b_steam=P4,
                hmac_signature=_sig("%s-continuation:%s:%s:%s" % (mode, ":".join(names), room, P1)))
            before = await _tables(schema)
            async with sm() as db:
                got = await live._call(
                    main.team_series_continuation if mode == "team" else main.ovt_series_continuation, req, db=db)
            return rooms._verdict(got), _changed(before, await _tables(schema))
    assert live._run(_go()) == (NOT_REGISTERED, {})


def test_an_artist_cannot_store_the_id_of_a_deleted_account(armed, monkeypatch):
    """RED BEFORE: 200, and the raw id in artist_item_blocks."""
    async def _yes(*_a, **_k):
        return True
    monkeypatch.setattr(main, "_strict_steam_session_ok", _yes)
    monkeypatch.setattr(main, "_is_artist", _yes)
    monkeypatch.setattr(main, "_artist_hmac_ok", lambda *_a: True)

    async def _go():
        async with live._case() as (schema, sm):
            await rooms._players(sm)
            await gone(sm, P2)
            before = await _tables(schema)
            async with sm() as db:
                got = await live._call(main.artist_block, live._FakeRequest(), steam_id=P1, target_steam_id=P2,
                                       block=True, sig="", db=db)
            return getattr(got[1], "status_code", got), _changed(before, await _tables(schema))
    assert live._run(_go()) == (404, {})


# -- (b) the deletion ends what the account left open ---------------------------

async def _team(sm, ids, confirmed=4):
    """A 2v2 series: one that began (4 of 4), with the four seats' leases, or one that did not."""
    sid = await live._team_series(sm, ids, "team_0a1b2c3d4e5%d" % confirmed)
    await rooms._exec(sm, "UPDATE team_series SET spawn_confirmations = :n WHERE id = :s", n=confirmed, s=sid)
    if confirmed < 4:
        return sid
    async with sm() as db:
        for steam in (P1, P2, P3, P4):
            await live._insert(db, "queue_leases", {
                "player_id": ids[steam], "mode": "team", "group_id": sid,
                "expires_at": datetime.now(timezone.utc) + timedelta(minutes=5)})
        await db.commit()
    return sid


async def _team_row(sm, sid):
    return (await rooms._rows(sm, "SELECT status, dc_player_id, dc_team_remaining, invalidation_reason"
                                  " FROM team_series WHERE id = :s", s=sid))[0]


async def _leases(sm, sid):
    return (await rooms._rows(sm, "SELECT count(*) FROM queue_leases WHERE group_id = :s", s=sid))[0][0]


@pytest.mark.parametrize("who, stayed", ((P2, 2), (P3, 1)), ids=("of_team_1", "of_team_2"))
def test_an_open_2v2_series_ends_at_the_deletion(armed, who, stayed):
    """RED BEFORE: the series stays 'active', and every later report of it is refused."""
    async def _go():
        async with live._case() as (_schema, sm):
            ids = await rooms._players(sm)
            sid = await _team(sm, ids)
            waiting = await _team(sm, ids, confirmed=0)
            lines = await gone(sm, who)
            return await _team_row(sm, sid), await _leases(sm, sid), await _team_row(sm, waiting), ids, lines
    row, leases, waiting, ids, lines = live._run(_go())
    assert row == ("dc_incomplete", ids[who], stayed, "dc_manual_pending"), row
    assert leases == 0, leases
    assert waiting[0] == "active", "a series that never began is not this rule's: %r" % (waiting,)
    assert [ln for ln in lines if "1 open series ended by the leave rule, 0 left" in ln], lines[-4:]


async def _deadline(sm, tour):
    return (await rooms._rows(sm, "SELECT ready_deadline_at <= clock_timestamp() FROM tournament_matches WHERE id = :m",
                              m=tour["match"]))[0][0]


@pytest.mark.parametrize("kind", ("async", "sync"))
def test_an_open_bracket_match_is_given_up_at_the_deletion(armed, kind):
    """RED BEFORE: the match waits for its deadline, seven days ahead here. Then the sweep's own
    decision: the other seat wins."""
    async def _go():
        async with live._case() as (_schema, sm):
            ids = await rooms._players(sm)
            tour = await rooms._bracket(sm, kind, ids[P1], ids[P2])
            await rooms._exec(sm, "UPDATE tournament_matches SET ready_deadline_at = NOW() + INTERVAL '7 days',"
                                  " deadline_at = NOW() + INTERVAL '7 days' WHERE id = :m", m=tour["match"])
            await gone(sm, P2)
            due = await _deadline(sm, tour)
            answers = await rooms._rows(sm, "SELECT player_id, answer FROM tournament_match_checkins")
            async with sm() as db:
                m = (await db.execute(select(models.TournamentMatch).where(
                    models.TournamentMatch.id == tour["match"]).with_for_update())).scalar_one()
                await tournaments._resolve_overdue_match(db, m)
                await db.commit()
            return due, answers, await rooms._match_row(sm, tour), tour, ids
    due, answers, row, tour, ids = live._run(_go())
    assert due is True and answers == [(ids[P2], "self_forfeit")], (due, answers)
    assert row == ("forfeit", tour["sig"][ids[P1]]), row


# -- the deletion is never stopped by it -----------------------------------------

_FAULT = """
CREATE FUNCTION ends_fault() RETURNS trigger LANGUAGE plpgsql AS $f$
BEGIN RAISE EXCEPTION 'planted: % cannot be written', TG_TABLE_NAME; END $f$;
CREATE TRIGGER ends_fault BEFORE UPDATE ON team_series FOR EACH ROW EXECUTE FUNCTION ends_fault();
"""


@contextlib.asynccontextmanager
async def _planted(schema, ddl, name):
    """The fault stands inside the block only: the schema's drop refuses what the build did not leave there."""
    conn = await harness.connect_bound(live.DSN, schema)
    try:
        await conn.execute(ddl)
        try:
            yield
        finally:
            await conn.execute("DROP FUNCTION %s() CASCADE" % name)
    finally:
        await conn.close()


async def _anonymised(sm, pid):
    return (await rooms._rows(sm, "SELECT deleted_at IS NOT NULL AND steam_id LIKE 'deleted\\_%' FROM players"
                                  " WHERE id = :p", p=pid))[0][0]


def test_an_error_in_one_series_does_not_stop_the_deletion_or_the_next_one(armed):
    """The 2v2 series cannot be written; the bracket match behind it is still given up."""
    async def _go():
        async with live._case() as (schema, sm):
            ids = await rooms._players(sm)
            sid = await _team(sm, ids)
            tour = await rooms._bracket(sm, "async", ids[P1], ids[P2])
            async with _planted(schema, _FAULT, "ends_fault"):
                lines = await gone(sm, P2)
            return (await _anonymised(sm, ids[P2]), await _team_row(sm, sid), await _leases(sm, sid),
                    await _deadline(sm, tour), lines)
    done, row, leases, due, lines = live._run(_go())
    assert done is True and row[0] == "active" and leases == 3 and due is True, (done, row, leases, due)
    assert [ln for ln in lines if "1 open series ended by the leave rule, 1 left" in ln], lines[-4:]


@pytest.mark.parametrize("held", ("the 2v2 row", "the match's row", "the match's key"))
def test_a_held_row_does_not_stop_the_deletion(armed, held):
    """Another transaction holds what the arm wants, for the whole deletion: 200, that one series
    is left as it was, and nothing waited for it (a wait ends in an error line, half a second later)."""
    async def _go():
        async with live._case() as (schema, sm):
            ids = await rooms._players(sm)
            sid = await _team(sm, ids)
            tour = await rooms._bracket(sm, "async", ids[P1], ids[P2])
            await rooms._exec(sm, "UPDATE tournament_matches SET ready_deadline_at = NOW() + INTERVAL '7 days'")
            side = await harness.connect_bound(live.DSN, schema)
            try:
                await side.execute("BEGIN")
                if held == "the 2v2 row":
                    await side.execute("SELECT 1 FROM team_series WHERE id = $1 FOR UPDATE", sid)
                elif held == "the match's row":
                    await side.execute("SELECT 1 FROM tournament_matches WHERE id = $1 FOR UPDATE", tour["match"])
                else:
                    await side.execute("SELECT pg_advisory_xact_lock(hashtext('tournament-match:' || $1::text))",
                                       str(tour["match"]))
                lines = await gone(sm, P2)
            finally:
                await side.close()
            return await _anonymised(sm, ids[P2]), (await _team_row(sm, sid))[0], await _deadline(sm, tour), lines
    done, team, due, lines = live._run(_go())
    assert done is True
    assert not [ln for ln in lines if " not ended (" in ln], lines[-4:]
    assert (team, due) == (("active", True) if held == "the 2v2 row" else ("dc_incomplete", False)), (team, due)


def test_the_time_for_it_is_bounded(armed, monkeypatch):
    """No time at all: nothing is ended, the deletion is done."""
    monkeypatch.setattr(main, "_DELETION_ENDS_S", 0.0)

    async def _go():
        async with live._case() as (_schema, sm):
            ids = await rooms._players(sm)
            sid = await _team(sm, ids)
            await gone(sm, P2)
            return await _anonymised(sm, ids[P2]), (await _team_row(sm, sid))[0]
    assert live._run(_go()) == (True, "active")


def test_the_attempts_own_deadline_goes_on_to_the_bound(armed, monkeypatch):
    """The one thing the arm hands on: 503, and nothing is written."""
    async def _late(_db, _pid, _key):
        raise main._DeletionPastDeadline()
    monkeypatch.setattr(main, "_deletion_end_team_series", _late)

    async def _go():
        async with live._case() as (schema, sm):
            ids = await rooms._players(sm)
            await _team(sm, ids)
            before = await _tables(schema)
            async with sm() as db:
                with pytest.raises(HTTPException) as e:
                    await main.delete_player_data(P2, cf_asm.FakeRequest(), sig=_sig("delete:" + P2), _slot=None, db=db)
            return (e.value.status_code, e.value.detail), _changed(before, await _tables(schema))
    assert live._run(_go()) == ((503, "account_cleanup_contended"), {})


# -- (a) the open 1v1 series of a deleted account --------------------------------

LAST_GAME = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)
SQL_518 = pathlib.Path(main.__file__).resolve().parents[1] / "sql" / "518_deleted_account_open_series.sql"
ROLLBACK_518 = SQL_518.with_name("rollback_" + SQL_518.name)


async def _open_series(sm, ids, first, second, wins, *, ended=None, **extra):
    """An open series `first` against `second` at `wins`, a game on record for each win."""
    sid = await rooms._series(sm, ids[first], ids[second], p1_series_wins=wins[0], p2_series_wins=wins[1], **extra)
    async with sm() as db:
        for n, winner in enumerate([first] * wins[0] + [second] * wins[1]):
            await live._insert(db, "matches", {
                "player1_id": ids[first], "player2_id": ids[second], "winner_id": ids[winner],
                "p1_rounds_won": 5 if winner == first else 1, "p2_rounds_won": 1 if winner == first else 5,
                "photon_room_id": "old%s_%06d_r6" % (sid.hex[:8], 100 + n), "is_ranked": True, "series_id": sid,
                "ended_at": ended or datetime.now(timezone.utc) - timedelta(minutes=30)})
        await db.commit()
    return sid


async def _with_a_bet_and_a_lease(sm, ids, sid, bet_on, seat):
    await rooms._exec(sm, "UPDATE players SET gold_earned = 100, gold_spent = 10 WHERE id = :p", p=ids[BETTOR])
    async with sm() as db:
        await live._insert(db, "bets", {"player_id": ids[BETTOR], "series_id": sid, "bet_on_player_id": ids[bet_on],
                                        "amount": 10, "odds_multiplier": 2.0})
        await live._insert(db, "queue_leases", {
            "player_id": ids[seat], "mode": "ranked", "group_id": sid,
            "expires_at": datetime.now(timezone.utc) + timedelta(minutes=5)})
        await db.commit()


async def _pass(sm):
    """One pass of the janitor of 1v1 series, by the route that runs it (at most once a minute: it is due here)."""
    main._series_sweep_next_mono = 0.0
    async with sm() as db:
        _answer, exc, lines = await asyncio.wait_for(live._call(main.get_active_series, db=db), 20)
    assert exc is None, (exc, lines[-4:])
    return lines


async def _stand(sm, sid):
    return (await rooms._rows(sm, "SELECT status, winner_id, invalidation_reason, invalidated_at IS NULL"
                                  " FROM ranked_series WHERE id = :s", s=sid))[0]


async def _bettor(sm, ids):
    """(how the bet ended, what the bettor's stakes still take)."""
    return (await rooms._rows(sm, "SELECT b.settlement_kind, p.gold_spent FROM bets b JOIN players p ON p.id = b.player_id"
                                  " WHERE b.player_id = :p", p=ids[BETTOR]))[0]


ABANDONED = ("abandoned", None, "member_deleted", False)


@pytest.mark.parametrize("first, second", ((P1, P2), (P2, P1)), ids=("the_stayer_is_listed_first", "listed_second"))
@pytest.mark.parametrize("stayer, deleted", ((1, 0), (0, 0), (0, 1), (1, 1)),
                         ids=("the_stayer_leads", "no_game", "the_deleted_account_leads", "one_each"))
def test_an_open_1v1_series_ends_after_the_deletion(armed, stayer, deleted, first, second):
    """RED BEFORE: the series stays 'active' for good. P1 stays, P2 deletes the account. P1 leads:
    P1 wins it, the ratings move and the bet is settled. Every other standing: abandoned, the stake
    is back and no rating moves. The open series of two live accounts is not touched."""
    async def _go():
        async with live._case() as (_schema, sm):
            ids = await rooms._players(sm)
            sid = await _open_series(sm, ids, first, second, (stayer, deleted) if first == P1 else (deleted, stayer))
            other = await _open_series(sm, ids, P3, P4, (1, 0))
            await _with_a_bet_and_a_lease(sm, ids, sid, P1, P1)
            await gone(sm, P2)
            left, before = await _stand(sm, sid), [await purse(sm, ids[p]) for p in (P1, P2)]
            await _pass(sm)
            return (ids, left, before, [await purse(sm, ids[p]) for p in (P1, P2)], await _stand(sm, sid),
                    await _stand(sm, other), await _bettor(sm, ids), await _leases(sm, sid),
                    await rooms._rows(sm, "SELECT count(*) FROM rating_history"))
    ids, left, before, after, row, other, bet, leases, history = live._run(_go())
    assert left[0] == "active", "the deletion itself writes nothing here: %r" % (left,)
    assert other[0] == "active" and leases == 0, (other, leases)
    if (stayer, deleted) == (1, 0):
        assert row == ("completed", ids[P1], None, True), row
        assert after[0][0] > before[0][0] and after[1][0] < before[1][0] and history == [(2,)], (before, after, history)
        assert bet == ("won", 10), bet
    else:
        assert row == ABANDONED, row
        assert before == after and history == [(0,)], (before, after, history)
        assert bet == ("refunded", 0), bet


@pytest.mark.parametrize("ended_first", (False, True), ids=("both_open", "the_first_one_is_won_already"))
def test_one_sitting_against_a_deleted_account_is_won_once(armed, ended_first):
    """The api before this one, given a report that names the deleted account, makes a row under the raw id
    (`leftover`, deleted_at = then) and opens a second series 1-0 against it. RED BEFORE: P1 wins both, two
    rating passes and two times the series gold for one sitting. THE CONDITION: the series against the account
    itself is won, the one against that row is abandoned."""
    async def _go():
        async with live._case() as (_schema, sm):
            ids = await rooms._players(sm)
            own = await _open_series(sm, ids, P1, P2, (1, 0))
            await gone(sm, P2)
            if ended_first:
                await _pass(sm)
            row = await leftover(sm, P2)
            again = await _open_series(sm, {**ids, P2: row}, P1, P2, (1, 0))
            for _ in range(2):
                await _pass(sm)
            return (ids[P1], await _stand(sm, own), await _stand(sm, again),
                    await rooms._rows(sm, "SELECT count(*) FROM rating_history WHERE player_id = :p", p=ids[P1]),
                    await rooms._rows(sm, "SELECT count(*) FROM gold_transactions WHERE player_id = :p"
                                          " AND reason = 'series_win'", p=ids[P1]))
    p1, own, again, rated, paid = live._run(_go())
    assert own == ("completed", p1, None, True) and again == ABANDONED, (own, again)
    assert rated == [(1,)] and paid == [(1,)], (rated, paid)


def test_the_win_pays_and_rates_as_a_played_one(armed):
    """P1 wins by the deletion of P2; P3 beats P4 by a report, all four at the first rating and nobody on
    the podium (a deleted account is on none): the same series gold and the same step of the winner's rating."""
    async def _won(sm, sid, pid):
        return (await rooms._rows(
            sm, "SELECT s.p1_rating_change, (SELECT array_agg(t.amount) FROM gold_transactions t WHERE t.player_id = :p"
                " AND t.reason = 'series_win' AND t.reference_id = CAST(s.id AS text)) FROM ranked_series s"
                " WHERE s.id = :s AND s.status = 'completed'", s=sid, p=pid))[0]

    async def _go():
        async with live._case() as (_schema, sm):
            ids = await rooms._players(sm)
            await rooms._exec(sm, "UPDATE players SET mod_seen_at = NOW()")
            main._podium_cache.update({"at": time.monotonic(), "ok": True, "ids": [], "map": {}, "refresh_failed": False})
            left, played = await _open_series(sm, ids, P1, P2, (1, 0)), await _open_series(sm, ids, P3, P4, (1, 0))
            got = await live._submit(sm, main.submit_match, told("KQZRWA", P3, pair=(P3, P4)))
            assert rooms._verdict(got) == (200, "completed"), got
            await gone(sm, P2)
            await _pass(sm)
            return await _won(sm, left, ids[P1]), await _won(sm, played, ids[P3])
    left, played = live._run(_go())
    assert left == played and left[0] > 0 and len(left[1]) == 1, (left, played)


@pytest.mark.parametrize("seconds, wins", ((-1, True), (0, True), (1, False)),
                         ids=("just_inside", "on_the_line", "just_past_it"))
def test_a_win_needs_a_game_of_the_last_seven_days_before_the_deletion(armed, seconds, wins):
    """The last game was 7 days before the DELETION, give or take a second; the pass that finds the
    series comes weeks later and counts for nothing."""
    async def _go():
        async with live._case() as (_schema, sm):
            ids = await rooms._players(sm)
            sid = await _open_series(sm, ids, P1, P2, (1, 0), ended=LAST_GAME)
            await gone(sm, P2)
            await rooms._exec(sm, "UPDATE players SET deleted_at = :t WHERE id = :p", p=ids[P2],
                              t=LAST_GAME + timedelta(days=7, seconds=seconds))
            before = await purse(sm, ids[P1])
            await _pass(sm)
            return ids, await _stand(sm, sid), before == await purse(sm, ids[P1])
    ids, row, unmoved = live._run(_go())
    assert main.DELETED_SERIES_WIN_DAYS == 7
    assert (row, unmoved) == ((("completed", ids[P1], None, True), False) if wins else (ABANDONED, True)), row


async def _decided_twice(moment, deleted_at):
    """P1 leads 1-0, the last game a day before P2's deletion at `deleted_at`; `moment` is where the win
    begins. (P1, what the first pass left, what the second left)"""
    async with live._case() as (_schema, sm):
        ids = await rooms._players(sm)
        sid = await _open_series(sm, ids, P1, P2, (1, 0), ended=deleted_at - timedelta(days=1))
        await gone(sm, P2)
        await rooms._exec(sm, "UPDATE players SET deleted_at = :t WHERE id = :p", p=ids[P2], t=deleted_at)
        left = []
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(main, "DELETED_SERIES_WIN_FROM", moment)
            for _ in range(2):
                await _pass(sm)
                left.append((await _stand(sm, sid), await purse(sm, ids[P1]),
                             await rooms._rows(sm, "SELECT count(*) FROM rating_history")))
        return ids[P1], left[0], left[1]


def _won(p1):
    return ("completed", p1, None, True)


@pytest.mark.parametrize("deleted_at, wins", (
    (datetime(2026, 11, 20, tzinfo=timezone.utc), False),
    (datetime(2026, 12, 28, 23, 59, 59, tzinfo=timezone.utc), False),
    (datetime(2026, 12, 29, tzinfo=timezone.utc), True)), ids=("in_november", "a_second_before", "the_moment_itself"))
def test_a_deletion_before_the_patch_gives_no_win_without_518(armed, deleted_at, wins):
    """The real moment, 29 Dec 2026 00:00 UTC, and no migration on these rows. A second pass changes nothing."""
    p1, first, second = live._run(_decided_twice(WIN_FROM, deleted_at))
    assert first[0] == (_won(p1) if wins else ABANDONED), first
    assert first == second, (first, second)


@pytest.mark.parametrize("days_late", (0, 5), ids=("a_prompt_pass", "a_pass_days_late"))
@pytest.mark.parametrize("seconds, wins", ((-1, False), (0, True)), ids=("deleted_before_the_moment", "at_the_moment"))
def test_a_late_pass_decides_what_a_prompt_one_does(armed, days_late, seconds, wins):
    """The moment lies `days_late` days back, the deletion a second before it or on it; the pass comes now,
    behind the moment in every case. The deletion decides, not the pass."""
    moment = datetime.now(timezone.utc) - timedelta(days=days_late)
    p1, first, second = live._run(_decided_twice(moment, moment + timedelta(seconds=seconds)))
    assert first[0] == (_won(p1) if wins else ABANDONED), first
    assert first == second, (first, second)


def test_a_voided_game_is_not_the_last_one(armed):
    """The game that counts was 10 days before the deletion, a voided one 2 days before it: no win."""
    async def _go():
        async with live._case() as (_schema, sm):
            ids = await rooms._players(sm)
            now = datetime.now(timezone.utc)
            sid = await _open_series(sm, ids, P1, P2, (1, 0), ended=now - timedelta(days=10))
            async with sm() as db:
                await live._insert(db, "matches", {
                    "player1_id": ids[P1], "player2_id": ids[P2], "winner_id": ids[P1], "p1_rounds_won": 5,
                    "p2_rounds_won": 1, "photon_room_id": "void_000200_r6", "is_ranked": True, "series_id": sid,
                    "ended_at": now - timedelta(days=2), "invalidated_at": now - timedelta(days=2)})
                await db.commit()
            await gone(sm, P2)
            await _pass(sm)
            return await _stand(sm, sid)
    assert live._run(_go()) == ABANDONED


@pytest.mark.parametrize("before, granted", ((24, ["on_fire"]), (23, [])), ids=("the_25th_win", "the_24th"))
def test_the_win_counts_for_the_streak_as_a_played_one(armed, before, granted):
    """P1 won `before` series in a row and leads P2 1-0: the win by the deletion is the next one."""
    async def _go():
        async with live._case() as (_schema, sm):
            ids = await rooms._players(sm)
            for n in range(before):
                at = datetime.now(timezone.utc) - timedelta(days=30, minutes=n)
                await rooms._series(sm, ids[P1], ids[P3], status="completed", winner_id=ids[P1], p1_series_wins=2,
                                    created_at=at, completed_at=at)
            await _open_series(sm, ids, P1, P2, (1, 0))
            await gone(sm, P2)
            await _pass(sm)
            return [r[0] for r in await rooms._rows(
                sm, "SELECT achievement_key FROM player_achievements WHERE player_id = :p"
                    " AND achievement_key IN ('on_fire', 'unstoppable', 'immortal')", p=ids[P1])]
    assert live._run(_go()) == granted


def test_the_series_of_a_bracket_match_is_the_matchs(armed):
    """The match's own end decides it (test_an_open_bracket_match_is_given_up_at_the_deletion)."""
    async def _go():
        async with live._case() as (_schema, sm):
            ids = await rooms._players(sm)
            await rooms._bracket(sm, "async", ids[P1], ids[P2])
            await gone(sm, P2)
            await _pass(sm)
            return await rooms._rows(sm, "SELECT status FROM ranked_series")
    assert live._run(_go()) == [("active",)]


_FAULT_1V1 = """
CREATE FUNCTION ends_fault_1v1() RETURNS trigger LANGUAGE plpgsql AS $f$
BEGIN RAISE EXCEPTION 'planted: the series cannot be written'; END $f$;
CREATE TRIGGER ends_fault_1v1 BEFORE UPDATE ON ranked_series FOR EACH ROW
WHEN (OLD.id = '%s') EXECUTE FUNCTION ends_fault_1v1();
"""


def test_an_error_in_one_1v1_series_does_not_stop_the_next_one(armed):
    """The newer series, which the pass takes first, cannot be written: the older one ends, the
    route answers; the next pass ends the other."""
    async def _go():
        async with live._case() as (schema, sm):
            ids = await rooms._players(sm)
            now = datetime.now(timezone.utc)
            older = await _open_series(sm, ids, P3, P2, (1, 0), created_at=now - timedelta(hours=1))
            newer = await _open_series(sm, ids, P1, P2, (1, 0), created_at=now)
            await gone(sm, P2)
            async with _planted(schema, _FAULT_1V1 % newer, "ends_fault_1v1"):
                lines = await _pass(sm)
                one = (await _stand(sm, newer))[0], (await _stand(sm, older))[0], await purse(sm, ids[P1])
            await _pass(sm)
            return one, (await _stand(sm, newer))[0], lines
    (newer, older, purse_p1), after, lines = live._run(_go())
    assert (newer, older, after) == ("active", "completed", "completed"), (newer, older, after)
    assert purse_p1[4] == 0, "nothing of the failed one stays: %r" % (purse_p1,)
    assert [ln for ln in lines if "was not ended (" in ln], lines[-4:]


@pytest.mark.parametrize("held", ("ranked_series", "players"))
def test_a_held_1v1_series_is_left_to_the_next_pass(armed, held):
    """Another transaction holds the series, or the row of the one who stays: the pass waits for
    neither, and the next one ends it."""
    async def _go():
        async with live._case() as (schema, sm):
            ids = await rooms._players(sm)
            sid = await _open_series(sm, ids, P1, P2, (1, 0))
            await gone(sm, P2)
            side = await harness.connect_bound(live.DSN, schema)
            try:
                await side.execute("BEGIN")
                await side.execute("SELECT 1 FROM %s WHERE id = $1 FOR UPDATE" % held,
                                   sid if held == "ranked_series" else ids[P1])
                lines = await _pass(sm)
                first = (await _stand(sm, sid))[0]
                await side.execute("ROLLBACK")
            finally:
                await side.close()
            await _pass(sm)
            return first, (await _stand(sm, sid))[0], lines
    first, second, lines = live._run(_go())
    assert (first, second) == ("active", "completed"), (first, second)
    assert not [ln for ln in lines if "was not ended (" in ln], lines[-4:]


# -- the open 2v2 series that the deletion had to leave ----------------------------

async def _began(sm, ids, room, roster):
    sid = await live._team_series(sm, ids, room, roster=roster)
    await rooms._exec(sm, "UPDATE team_series SET spawn_confirmations = 4 WHERE id = :s", s=sid)
    return sid


async def _version(sm, sid):
    return (await rooms._rows(sm, "SELECT CAST(xmin AS text) FROM team_series WHERE id = :s", s=sid))[0][0]


@pytest.mark.parametrize("why", ("the row is held", "no time is left"))
def test_a_2v2_series_the_deletion_left_is_ended_by_the_next_pass(armed, why):
    """RED BEFORE: it stays 'active' until somebody else ends it. The pass finds it by the database alone and
    ends it as the deletion ended the one beside it. While it is held the pass waits for nothing and leaves it.
    A series of four living players is not touched, and a second look writes nothing."""
    async def _go():
        async with live._case() as (schema, sm):
            ids = await rooms._players(sm)
            sid = await _team(sm, ids)
            direct = await _began(sm, ids, "team_000000000001", (P1, P2, P3, P4))
            living = await _began(sm, ids, "team_000000000002", (P1, BETTOR, P3, P4))
            stood = await _version(sm, living)
            side = await harness.connect_bound(live.DSN, schema)
            try:
                await side.execute("BEGIN")
                if why == "the row is held":
                    await side.execute("SELECT 1 FROM team_series WHERE id = $1 FOR UPDATE", sid)
                    await gone(sm, P2)
                    await _pass(sm)
                else:
                    with pytest.MonkeyPatch.context() as mp:
                        mp.setattr(main, "_DELETION_ENDS_S", 0.0)
                        await gone(sm, P2)
                left = await _team_row(sm, sid)
            finally:
                await side.close()
            lines = await _pass(sm)
            ended, leases, one = await _team_row(sm, sid), await _leases(sm, sid), await _version(sm, sid)
            await _pass(sm)
            return (ids, left, ended, await _team_row(sm, direct), leases, one == await _version(sm, sid),
                    stood == await _version(sm, living), lines)
    ids, left, ended, direct, leases, same, untouched, lines = live._run(_go())
    assert left[0] == "active", left
    assert ended == direct == ("dc_incomplete", ids[P2], 2, "dc_manual_pending") and leases == 0, (ended, direct, leases)
    assert same and untouched, (same, untouched)
    assert not [ln for ln in lines if "was not ended (" in ln], lines[-4:]


@pytest.mark.parametrize("case", ("an open report window", "deleted before the rule"))
def test_a_2v2_series_that_is_not_the_looks(armed, monkeypatch, case):
    """A game's report still waits in its window: passed over until the window has ended, then ended. And what a
    deletion before the first day of the rule left open stays as it is."""
    monkeypatch.setattr(main, "_DELETION_ENDS_S", 0.0)

    async def _go():
        async with live._case() as (_schema, sm):
            ids = await rooms._players(sm)
            sid = await _team(sm, ids)
            await gone(sm, P2)
            if case == "an open report window":
                await rooms._exec(
                    sm, "WITH g AS (INSERT INTO match_games (mode, series_id, room_name, seq)"
                        " VALUES ('team', :s, 'team_0a1b2c3d4e54', 1) RETURNING id, room_name),"
                        " w AS (INSERT INTO match_report_windows (room_name, game_id, mode, opened_at, settle_after)"
                        " SELECT room_name, id, 'team', clock_timestamp(), clock_timestamp() FROM g)"
                        " INSERT INTO match_report_journal (room_name, game_id, reporter_id, mode, reporter_steam, cls,"
                        "  payload, received_at)"
                        " SELECT room_name, id, CAST(:p AS uuid), 'team', CAST(:r AS varchar), 'u', CAST('{}' AS jsonb),"
                        " clock_timestamp() FROM g",
                    s=sid, p=ids[P1], r=P1)
            else:
                monkeypatch.setattr(main, "DELETED_SERIES_WIN_FROM", datetime.now(timezone.utc) + timedelta(days=1))
            await _pass(sm)
            first = (await _team_row(sm, sid))[0]
            await rooms._exec(sm, "UPDATE match_report_windows SET superseded_at = clock_timestamp()")
            await _pass(sm)
            return first, (await _team_row(sm, sid))[0]
    first, second = live._run(_go())
    assert (first, second) == ("active", "dc_incomplete" if case == "an open report window" else "active")


# -- migration 518: what deletions before this code left ---------------------------

async def _run_file(schema, path):
    conn = await harness.connect_bound(live.DSN, schema)
    try:
        await conn.execute(path.read_text(encoding="utf-8"))
        return None
    except asyncpg.PostgresError as ex:
        return str(ex)
    finally:
        await conn.close()


async def _old_ones(sm):
    ids = await rooms._players(sm)
    sids = [await _open_series(sm, ids, P1, P2, (1, 0)), await _open_series(sm, ids, P2, P3, (1, 0)),
            await _open_series(sm, ids, P4, P2, (1, 1)), await _open_series(sm, ids, P3, P4, (1, 0))]
    await gone(sm, P2)
    return ids, sids


def test_the_migration_abandons_what_old_deletions_left(armed):
    """All three of the deleted account, also where the one who stays leads; not the live pair's. No
    rating and no gold moves. The api's pass behind it finds nothing. The rollback opens them again."""
    async def _go():
        async with live._case() as (schema, sm):
            ids, sids = await _old_ones(sm)
            before = [await purse(sm, ids[p]) for p in (P1, P3, P4)]
            errors = [await _run_file(schema, SQL_518) for _ in range(2)]
            rows = [await _stand(sm, s) for s in sids]
            await _pass(sm)
            after, again = [await purse(sm, ids[p]) for p in (P1, P3, P4)], [await _stand(sm, s) for s in sids]
            errors.append(await _run_file(schema, ROLLBACK_518))
            return errors, rows, again, before == after, [(await _stand(sm, s))[0] for s in sids]
    errors, rows, again, unmoved, back = live._run(_go())
    assert errors == [None] * 3, errors
    assert rows == [("abandoned", None, "member_deleted_before_518", False)] * 3 + [("active", None, None, True)], rows
    assert again == rows and unmoved is True and back == ["active"] * 4, (again, unmoved, back)


@pytest.mark.parametrize("what, says", (
    ("a bet that is not settled", "hold an open bet"), ("a tournament's", "hold an open bet"),
    ("a rating change", "hold an open bet"), ("a row that is not written", "2 rows changed, 3 counted before")))
def test_the_migrations_check_block_stops_it(armed, what, says):
    """One row that is not what the count said: an error, and no row is changed."""
    async def _go():
        async with live._case() as (schema, sm):
            ids, sids = await _old_ones(sm)
            if what == "a bet that is not settled":
                await _with_a_bet_and_a_lease(sm, ids, sids[0], P1, P1)
            elif what == "a tournament's":
                await rooms._exec(sm, "UPDATE ranked_series SET is_tournament = TRUE WHERE id = :s", s=sids[0])
            elif what == "a rating change":
                await rooms._exec(sm, "UPDATE ranked_series SET p2_rating_change = 4 WHERE id = :s", s=sids[0])
            else:
                async with _planted(schema, _FAULT_1V1.replace(
                        "RAISE EXCEPTION 'planted: the series cannot be written'", "RETURN NULL") % sids[0], "ends_fault_1v1"):
                    return await _run_file(schema, SQL_518), [(await _stand(sm, s))[0] for s in sids]
            return await _run_file(schema, SQL_518), [(await _stand(sm, s))[0] for s in sids]
    error, rows = live._run(_go())
    assert error and error.startswith("518: ") and says in error, error
    assert rows == ["active"] * 4, rows

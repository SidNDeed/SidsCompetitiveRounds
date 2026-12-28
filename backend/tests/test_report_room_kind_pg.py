"""Which rooms the 1v1 report route accepts, and which games it records as
ranked (REPORT-ROOM-KIND and ASYNC-TOUR-CASUAL), against a real PostgreSQL
built from the migrations.

  K1  a room of another mode (team_, ovt_, ffa_, in any case) is refused with
      400 before the route takes the players' identity keys.
  K2  the server's own record of the room decides the kind: a room the 1v1
      queue issued, or a bracket match's own room, records a ranked game of
      exactly the pair it names, whatever the report says; a report that names
      anyone else is refused with 409. No record: as before.
  K3  a second delivery of the game that closed a bracket match, and the
      other seat's report of it, answer "already recorded" and write nothing;
      another game in that room is refused as before.
  K4  an OPEN bracket match of exactly this pair makes that match's games
      ranked in a private room, one player's Ranked setting off or not, in the
      report and in the preflight; nothing else does.
  K5  a room that the row of a 2v2 or 1v2 series of BOTH players carries is
      refused with 409, no name compared, while that sitting is on or ended
      less than an hour ago; later, or for other players, the same typed code
      is an ordinary private room.

The rule that a game made ranked is asked again whether the ban void ended its
sitting is tested beside the other rules of that question, in
test_ban_sweep_writers_pg.py.

Each test's docstring says RED BEFORE (it fails on the tree without the change)
or CONTROL (it passes on both). Every expected word and number is written here,
none is read from the module under test. Shares the schema builder, the
fixtures and the DSN rule of test_title_ladder_hooks_live.py.
"""
import hashlib
import hmac
import uuid

import pytest
from sqlalchemy import text

import main  # noqa: E402
import test_title_ladder_hooks_live as live  # noqa: E402
from test_match_duplicate_report_pg import _changed, _tables  # noqa: E402
from test_title_ladder_hooks_live import hook_calls, opened  # noqa: E402,F401  (fixtures)

P1, P2, P3, P4, BETTOR = live.P1, live.P2, live.P3, live.P4, live.BYSTANDER
KEY = "report-room-kind-test-key"
CLOSED = (409, "Tournament match is closed")
OTHERS = (409, "this room was issued to other players")


# -- the world ---------------------------------------------------------------

async def _players(sm):
    return await live._seed(sm, wear={}, plain=(P1, P2, P3, P4, BETTOR))


async def _exec(sm, sql, **params):
    async with sm() as db:
        await db.execute(text(sql), params)
        await db.commit()


async def _rows(sm, sql, **params):
    async with sm() as db:
        return [tuple(r) for r in (await db.execute(text(sql), params)).all()]


async def _ranked_off(sm, pid):
    await _exec(sm, "UPDATE players SET ranked_enabled = FALSE WHERE id = :p", p=pid)


async def _issue(sm, room, a, b):
    """The row /queue/ready writes when it issues a 1v1 room."""
    await _exec(sm, "INSERT INTO issued_room_regions (room_name, region, player1_id, player2_id)"
                    " VALUES (:r, 'eu', :a, :b)", r=room, a=a, b=b)


async def _series(sm, a, b, **extra):
    sid = uuid.uuid4()
    async with sm() as db:
        await live._insert(db, "ranked_series", dict(
            {"id": sid, "player1_id": a, "player2_id": b, "status": "active"}, **extra))
        await db.commit()
    return sid


async def _bracket(sm, kind, a, b, status="ready"):
    """A running tournament of `kind` with one first-round match of a and b in
    `status`, as its activation leaves it: both signups, the series, the room."""
    tid, mid, s1, s2 = (uuid.uuid4() for _ in range(4))
    room = "sct-" + mid.hex[:12]
    async with sm() as db:
        await live._insert(db, "tournaments", {"id": tid, "kind": kind, "status": "running"})
        for sig, pid in ((s1, a), (s2, b)):
            await live._insert(db, "tournament_signups",
                               {"id": sig, "tournament_id": tid, "player_id": pid})
        await db.commit()
    sid = await _series(sm, a, b, is_tournament=True, tournament_id=tid)
    async with sm() as db:
        await live._insert(db, "tournament_matches", {
            "id": mid, "tournament_id": tid, "round": 1, "bracket_side": "W", "slot_idx": 0,
            "p1_signup_id": s1, "p2_signup_id": s2, "status": status,
            "series_id": sid, "photon_room_name": room})
        await db.commit()
    return {"match": mid, "series": sid, "room": room, "sig": {a: s1, b: s2}}


# -- the calls ----------------------------------------------------------------

def _verdict(res):
    answer, exc, _lines = res
    if exc is None:
        return 200, answer.series_status
    return getattr(exc, "status_code", None), getattr(exc, "detail", repr(exc))


async def _report(sm, room, *, a=P1, b=P2, a_wins=True, ranked=False):
    return await live._submit(sm, main.submit_match,
                              live._report_1v1(room, a=a, b=b, a_wins=a_wins, ranked=ranked))


async def _preflight(sm, monkeypatch, room, a=P1, b=P2):
    lo, hi = sorted([a, b])
    sig = hmac.new(KEY.encode(), f"preflight:{lo}:{hi}".encode(), hashlib.sha256).hexdigest()
    with monkeypatch.context() as mp:
        mp.setattr(main, "MATCH_HMAC_SECRET", KEY)
        async with sm() as db:
            answer, exc, _lines = await live._call(
                main.series_preflight, p1_steam_id=a, p2_steam_id=b, sig=sig,
                p1_name=None, p2_name=None, room_id=room, db=db)
    assert exc is None, exc
    return answer


async def _games(sm):
    """Every recorded game: (room id, ranked, series id as text or None)."""
    return await _rows(sm, "SELECT photon_room_id, is_ranked, CAST(series_id AS text)"
                           "  FROM matches ORDER BY photon_room_id")


async def _ratings(schema):
    _ladder, econ = await live._look(schema)
    return {r[0]: r[1] for r in econ["glicko_ratings"]}, econ["rating_history"]


async def _match_row(sm, tour):
    return (await _rows(sm, "SELECT status, winner_signup_id FROM tournament_matches WHERE id = :m",
                        m=tour["match"]))[0]


# -- K1: rooms of the other modes ---------------------------------------------

OTHER_MODE = (
    ("ovt_0a1b2c3d4e5f_120000_r3", "1v2 matches must use /ovt/matches endpoint"),
    ("OVT_0a1b2c3d4e5f_120000_r3", "1v2 matches must use /ovt/matches endpoint"),
    ("ffa_0a1b2c3d4e5f_120000_r1", "FFA matches must use /ffa/matches endpoint"),
    ("FFA_0a1b2c3d4e5f_120000_r1", "FFA matches must use /ffa/matches endpoint"),
    ("TEAM_0a1b2c3d4e5f_120000_r1", "2v2 matches must use /team/matches endpoint"),
)


def test_pg_k1_a_room_of_another_mode_is_refused_before_the_players_are_locked(opened, monkeypatch):
    """RED BEFORE: each of the five answers 200 and writes a match row."""
    live._require_live_pg()
    real, locked = main._identity_lock_many, []

    async def _spy(db, sids, **kw):
        locked.append(tuple(sids))
        return await real(db, sids, **kw)

    async def _go():
        async with live._case() as (schema, sm):
            await _players(sm)
            monkeypatch.setattr(main, "_identity_lock_many", _spy)
            before, got = await _tables(schema), []
            for room, _detail in OTHER_MODE:
                got.append(_verdict(await _report(sm, room, ranked=True)))
            return got, _changed(before, await _tables(schema))
    got, changed = live._run(_go())
    assert got == [(400, detail) for _room, detail in OTHER_MODE], got
    assert len(got) == 5 and locked == [] and changed == {}, (locked, changed)


def test_pg_k1_control_the_rooms_of_1v1_games_are_accepted(opened):
    """CONTROL: team_ in lower case was refused before; a queue room, a bracket
    name without a match, a private code and a name with "ffa_" inside it are
    recorded."""
    live._require_live_pg()
    rooms = ("ranked_0a1b2c3d4e5f_120000_r1", "sct-0a1b2c3d4e5f_120000_r1",
             "KQZRWA_120000_r1", "my_ffa_room_120000_r1")

    async def _go():
        async with live._case() as (_schema, sm):
            await _players(sm)
            team = _verdict(await _report(sm, "team_0a1b2c3d4e5f_120000_r1", ranked=True))
            got = [_verdict(await _report(sm, r, ranked=True))[0] for r in rooms]
            return team, got, [g[0] for g in await _games(sm)]
    team, got, stored = live._run(_go())
    assert team == (400, "2v2 matches must use /team/matches endpoint"), team
    assert got == [200, 200, 200, 200] and sorted(stored) == sorted(rooms), (got, stored)


# -- K2: the server's own record of the room ----------------------------------

async def _issued_series(ledger, games):
    """A queue room issued to `ledger`, the pair's series with a bet on P1,
    then `games` = [(room id, reporter)], each reported casual and won by P1."""
    async with live._case() as (schema, sm):
        ids = await _players(sm)
        room = "ranked_0a1b2c3d4e5f"
        await _issue(sm, room, ids[ledger[0]], ids[ledger[1]])
        sid = await _series(sm, ids[P1], ids[P2])
        async with sm() as db:
            await live._insert(db, "bets", {"player_id": ids[BETTOR], "series_id": sid,
                                            "bet_on_player_id": ids[P1], "amount": 10,
                                            "odds_multiplier": 2.0})
            await db.commit()
        ratings0, _n = await _ratings(schema)
        got = []
        for suffix, reporter in games:
            other = P2 if reporter == P1 else P1
            got.append(_verdict(await _report(sm, room + suffix, a=reporter, b=other,
                                              a_wins=reporter == P1)))
        ratings, history = await _ratings(schema)
        return {"got": got, "sid": str(sid), "games": await _games(sm), "history": history,
                "moved": (ratings[P1] > ratings0[P1], ratings[P2] < ratings0[P2]),
                "series": await _rows(sm, "SELECT CAST(id AS text), status, p1_series_wins FROM ranked_series"),
                "bets": await _rows(sm, "SELECT settlement_kind FROM bets")}


def _assert_ranked_series(out):
    assert out["got"] == [(200, "active"), (200, "completed")], out
    assert [(g[1], g[2]) for g in out["games"]] == [(True, out["sid"])] * 2, out
    assert out["series"] == [(out["sid"], "completed", 2)], out
    assert out["moved"] == (True, True) and out["history"] == 2, out
    assert out["bets"] == [("won",)], out


def test_pg_k2_a_casual_report_from_the_pairs_issued_room_is_ranked(opened):
    """RED BEFORE: both games are stored casual, the series stays 0-0."""
    live._require_live_pg()
    _assert_ranked_series(live._run(_issued_series(
        (P1, P2), [("_120000_r1", P1), ("_120500_r2", P1)])))


def test_pg_k2_the_pair_in_the_other_order_and_the_bare_room_name(opened):
    """RED BEFORE. The ledger names the pair the other way round; the first
    report is the second player's, the second one carries the room name alone."""
    live._require_live_pg()
    _assert_ranked_series(live._run(_issued_series(
        (P2, P1), [("_120000_r1", P2), ("", P1)])))


def test_pg_k2_a_timed_bracket_room_is_ranked_and_the_bracket_advances(opened):
    """RED BEFORE: both games are stored casual and the match stays ready."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            ids = await _players(sm)
            tour = await _bracket(sm, "sync", ids[P1], ids[P2])
            await _ranked_off(sm, ids[P2])
            got = [_verdict(await _report(sm, tour["room"] + s)) for s in ("_120000_r1", "_120500_r2")]
            return got, await _games(sm), await _match_row(sm, tour), tour, ids
    got, games, row, tour, ids = live._run(_go())
    assert got == [(200, "active"), (200, "completed")], got
    assert [(g[1], g[2]) for g in games] == [(True, str(tour["series"]))] * 2, games
    assert row == ("completed", tour["sig"][ids[P1]]), row


def test_pg_k2_a_report_that_names_a_third_player_is_refused(opened, monkeypatch):
    """RED BEFORE: every one of the seven is recorded. Either player of the
    pair as the reporter with a third player, ranked and casual; two players of
    whom the record names neither; and a bracket match's room."""
    live._require_live_pg()
    inserts = []
    real = main._flush_new_match

    async def _spy(db, match):
        inserts.append(match.photon_room_id)
        return await real(db, match)
    monkeypatch.setattr(main, "_flush_new_match", _spy)

    async def _go():
        async with live._case() as (schema, sm):
            ids = await _players(sm)
            await _issue(sm, "ranked_0a1b2c3d4e5f", ids[P1], ids[P2])
            tour = await _bracket(sm, "sync", ids[P1], ids[P2])
            before, got = await _tables(schema), []
            for n, (a, b, ranked) in enumerate((
                    (P1, P3, True), (P1, P3, False), (P2, P3, True), (P2, P3, False),
                    (P3, P4, True), (P3, P4, False))):
                got.append(_verdict(await _report(
                    sm, "ranked_0a1b2c3d4e5f_12000%d_r1" % n, a=a, b=b, ranked=ranked)))
            got.append(_verdict(await _report(sm, tour["room"] + "_120000_r1", a=P1, b=P3, ranked=True)))
            return got, _changed(before, await _tables(schema))
    got, changed = live._run(_go())
    assert got == [OTHERS] * 7, got
    assert inserts == [] and changed == {}, (inserts, changed)


def test_pg_k2_one_players_setting_off_does_not_stop_an_issued_room(opened):
    """RED BEFORE: stored casual. Joining the queue was the consent."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            ids = await _players(sm)
            await _issue(sm, "ranked_0a1b2c3d4e5f", ids[P1], ids[P2])
            await _ranked_off(sm, ids[P2])
            got = _verdict(await _report(sm, "ranked_0a1b2c3d4e5f_120000_r1"))
            return got, await _games(sm)
    got, games = live._run(_go())
    assert got == (200, "active") and games[0][1] is True and games[0][2] is not None, (got, games)


def _signed(room, ranked):
    """A report signed over the seven fields as the client sends them."""
    rep = live._report_1v1(room, ranked=ranked)
    canonical = "%s:%s:5:2:%s:%s:%s" % (P1, P2, "true" if ranked else "false", P1, room)
    rep.hmac_signature = hmac.new(KEY.encode(), canonical.encode(), hashlib.sha256).hexdigest()
    return rep


async def _signature_case(monkeypatch, change):
    room = "ranked_0a1b2c3d4e5f_120000_r1"
    async with live._case() as (_schema, sm):
        ids = await _players(sm)
        await _issue(sm, "ranked_0a1b2c3d4e5f", ids[P1], ids[P2])
        monkeypatch.setattr(main, "MATCH_HMAC_SECRET", KEY)
        rep = _signed(room, ranked=False)
        change(rep)
        return _verdict(await live._submit(sm, main.submit_match, rep)), await _games(sm)


def test_pg_k2_the_overruled_report_verifies_as_it_was_sent(opened, monkeypatch):
    """RED BEFORE in its last word only: the game is stored casual."""
    live._require_live_pg()
    got, games = live._run(_signature_case(monkeypatch, lambda rep: None))
    assert got == (200, "active") and [g[1] for g in games] == [True], (got, games)


def test_pg_k2_control_a_ranked_value_changed_after_signing_is_refused(opened, monkeypatch):
    """CONTROL: the signature is checked over the client's own value."""
    live._require_live_pg()
    got, games = live._run(_signature_case(
        monkeypatch, lambda rep: setattr(rep, "is_ranked", True)))
    assert got == (403, "Invalid match signature") and games == [], (got, games)


def test_pg_k2_control_a_room_without_a_record_keeps_the_reports_own_kind(opened):
    """CONTROL: a ranked_ room no row names, and one whose row names no
    players: the ranked report is ranked, the casual one casual."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            await _players(sm)
            await _exec(sm, "INSERT INTO issued_room_regions (room_name, region) VALUES ('ranked_00000000000b', 'eu')")
            for room in ("ranked_00000000000a", "ranked_00000000000b"):
                for suffix, ranked in (("_120000_r1", True), ("_120500_r2", False)):
                    res = await _report(sm, room + suffix, ranked=ranked)
                    assert res[1] is None, res
            return [g[1] for g in await _games(sm)]
    assert live._run(_go()) == [True, False, True, False]


def test_pg_k2_a_ranked_room_without_a_record_writes_a_line(opened):
    """RED BEFORE: no line. The line names the room and the kind that stands."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            ids = await _players(sm)
            await _issue(sm, "ranked_0a1b2c3d4e5f", ids[P1], ids[P2])
            return [[ln for ln in (await _report(sm, r, ranked=True))[2] if "no record of a ranked room" in ln]
                    for r in ("ranked_00000000000a_120000_r1", "ranked_0a1b2c3d4e5f_120000_r1",
                              "KQZRWA_120000_r1")]
    none, issued, private = live._run(_go())
    assert len(none) == 1 and "ranked_00000000000a_120000_r1" in none[0] and "ranked=True" in none[0], none
    assert issued == [] and private == [], (issued, private)


def test_pg_k2_control_a_private_room_with_one_setting_off_is_casual(opened):
    """CONTROL: whatever the report says, and no series is made."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            ids = await _players(sm)
            await _ranked_off(sm, ids[P2])
            for suffix, ranked in (("_120000_r1", True), ("_120500_r2", False)):
                res = await _report(sm, "KQZRWA" + suffix, ranked=ranked)
                assert res[1] is None, res
            return await _games(sm), await _rows(sm, "SELECT count(*) FROM ranked_series")
    games, series = live._run(_go())
    assert [(g[1], g[2]) for g in games] == [(False, None)] * 2 and series == [(0,)], (games, series)


# -- K3: the repeat of the game that closed the match ---------------------------

async def _closed_by_play(suffix="_120500_r2", **seat):
    """A timed match played to its end, then its last game delivered again (by
    `seat`, its room string ending in `suffix`) and a further game reported from
    the same room."""
    async with live._case() as (schema, sm):
        ids = await _players(sm)
        tour = await _bracket(sm, "sync", ids[P1], ids[P2])
        first = await _report(sm, tour["room"] + "_120000_r1", ranked=True)
        last = await _report(sm, tour["room"] + "_120500_r2", ranked=True)
        assert (_verdict(first), _verdict(last)) == ((200, "active"), (200, "completed")), (first, last)
        assert (await _match_row(sm, tour))[0] == "completed"
        before = await _tables(schema)
        again = await _report(sm, tour["room"] + suffix, ranked=True, **seat)
        changed = _changed(before, await _tables(schema))
        other = await _report(sm, tour["room"] + "_121000_r3", ranked=True)
        return last[0], again, changed, _verdict(other), _changed(before, await _tables(schema))


def test_pg_k3_a_repeat_of_the_game_that_closed_the_match_is_already_recorded(opened, hook_calls):
    """RED BEFORE: 409 "Tournament match is closed", though the game stands."""
    live._require_live_pg()
    last, again, changed, _other, _c = live._run(_closed_by_play())
    assert _verdict(again) == (200, "duplicate"), again
    assert again[0].message == "already recorded (duplicate)" and again[0].match_id == last.match_id, again
    assert (again[0].winner_steam_id, again[0].series_score) == (P1, "2-0"), again
    assert (again[0].xp_gained, again[0].gold_gained) == (0, 0) and changed == {}, (again, changed)
    assert len(hook_calls) == 2, hook_calls


@pytest.mark.parametrize("suffix, a, b, a_wins", [
    ("_120500_r2", P2, P1, False),   # the players the other way round
    ("_120500_r3", P2, P1, False),   # and another round total
    ("_120500_r3", P1, P2, True),    # the total alone
    ("_120500_r2", P2, P1, True),    # it names the other winner: the stored result stands
])
def test_pg_k3_the_other_seats_report_of_that_game_is_already_recorded(opened, suffix, a, b, a_wins):
    """RED BEFORE: 409 "Tournament match is closed", though the game stands."""
    live._require_live_pg()
    last, again, changed, other, _c = live._run(_closed_by_play(suffix, a=a, b=b, a_wins=a_wins))
    assert _verdict(again) == (200, "duplicate") and again[0].match_id == last.match_id, again
    assert (again[0].winner_steam_id, again[0].series_score) == (P1, "2-0" if a == P1 else "0-2"), again
    assert changed == {} and other == CLOSED, (changed, other)


def test_pg_k3_control_another_game_in_the_closed_room_is_refused(opened):
    """CONTROL."""
    live._require_live_pg()
    _last, _again, _c, other, changed = live._run(_closed_by_play())
    assert other == CLOSED and changed == {}, (other, changed)


# -- K4: an open bracket match of the pair is the consent -----------------------

ROOM = "KQZRWA"


def test_pg_k4_an_open_async_match_makes_its_games_ranked_and_no_more(opened):
    """RED BEFORE: the first two games are stored casual and the match stays
    ready. The third game, after the deciding one, is casual on both trees, and
    the player's setting is not written."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (schema, sm):
            ids = await _players(sm)
            tour = await _bracket(sm, "async", ids[P1], ids[P2])
            await _ranked_off(sm, ids[P2])
            ratings0, _n = await _ratings(schema)
            res = [await _report(sm, ROOM + s) for s in ("_120000_r1", "_120500_r2")]
            ratings, history = await _ratings(schema)
            row = await _match_row(sm, tour)
            third = _verdict(await _report(sm, ROOM + "_121000_r3"))
            setting = await _rows(sm, "SELECT ranked_enabled FROM players WHERE id = :p", p=ids[P2])
            return res, (ratings0, ratings, history), row, third, await _games(sm), setting, tour, ids
    res, (r0, r1, history), row, third, games, setting, tour, ids = live._run(_go())
    assert [_verdict(r) for r in res] == [(200, "active"), (200, "completed")], res
    assert all(any(str(tour["match"]) in ln for ln in r[2]) for r in res), "no line names the match"
    sid = str(tour["series"])
    assert [(g[1], g[2]) for g in games] == [(True, sid), (True, sid), (False, None)], games
    assert r1[P1] > r0[P1] and r1[P2] < r0[P2] and history == 2, (r0, r1, history)
    assert row == ("completed", tour["sig"][ids[P1]]), row
    assert third == (200, "none") and setting == [(False,)], (third, setting)


# P1's Ranked switch: off; on; never set by him (as his row was made); the column's own default
SWITCH = {"off": "FALSE", "on": "TRUE", "never set": None, "the column's default": "DEFAULT"}


@pytest.mark.parametrize("switch", list(SWITCH))
@pytest.mark.parametrize("status", ["scheduled", "noshow_ask"])
def test_pg_k4_a_scheduled_or_an_asked_match_is_open_too(opened, monkeypatch, status, switch):
    """RED BEFORE: stored casual, and the preflight answers not_ranked. A match
    whose players are being asked can still be played, and the result stands:
    a casual report of the pair is its game, whatever the switch says, and the
    switch itself is not written."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            ids = await _players(sm)
            tour = await _bracket(sm, "async", ids[P1], ids[P2], status=status)
            if SWITCH[switch]:
                await _exec(sm, "UPDATE players SET ranked_enabled = %s WHERE id = :p" % SWITCH[switch], p=ids[P1])
            kept = "SELECT id, ranked_enabled FROM players ORDER BY id"
            before = await _rows(sm, kept)
            pre = await _preflight(sm, monkeypatch, ROOM)
            await _report(sm, ROOM + "_120000_r1")
            return pre, await _games(sm), str(tour["series"]), before == await _rows(sm, kept)
    pre, games, sid, same = live._run(_go())
    assert (pre["status"], pre["series_id"]) == ("exists", sid), pre
    assert [(g[1], g[2]) for g in games] == [(True, sid)] and same, (games, same)


def test_pg_k4_the_preflight_answers_with_the_open_matchs_series(opened, monkeypatch):
    """RED BEFORE: not_ranked. No series is made."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            ids = await _players(sm)
            tour = await _bracket(sm, "async", ids[P1], ids[P2])
            await _ranked_off(sm, ids[P2])
            pre = await _preflight(sm, monkeypatch, ROOM)
            return pre, str(tour["series"]), await _rows(sm, "SELECT CAST(id AS text) FROM ranked_series")
    pre, sid, series = live._run(_go())
    assert (pre["status"], pre["series_id"], pre["tournament"]) == ("exists", sid, True), pre
    assert series == [(sid,)], series


def test_pg_k4_a_match_that_closes_during_the_preflight_makes_no_ordinary_series(opened, monkeypatch):
    """The helper is new, so on the tree before it this fails for its absence.
    Another session closes the match right after the preflight found it open:
    the answer is still that match's series, and no series is made for the
    pair, one of whom has ranked switched off."""
    live._require_live_pg()
    real = main._open_bracket_match_id

    async def _go():
        async with live._case() as (_schema, sm):
            ids = await _players(sm)
            tour = await _bracket(sm, "async", ids[P1], ids[P2])
            await _ranked_off(sm, ids[P2])
            found = []

            async def _then_closed(db, series, room_id):
                found.append(await real(db, series, room_id))
                await _exec(sm, "UPDATE tournament_matches SET status = 'forfeit' WHERE id = :m",
                            m=tour["match"])
                return found[-1]
            monkeypatch.setattr(main, "_open_bracket_match_id", _then_closed)
            pre = await _preflight(sm, monkeypatch, ROOM)
            return (found == [tour["match"]], pre, str(tour["series"]),
                    await _rows(sm, "SELECT CAST(id AS text) FROM ranked_series"))
    found, pre, sid, series = live._run(_go())
    assert found and (pre["status"], pre["series_id"]) == ("exists", sid), (found, pre)
    assert series == [(sid,)], series


async def _no_consent(monkeypatch, world, room=ROOM):
    """`world(sm, ids)` with P2's setting off: what the preflight answers and
    how a casual report is stored."""
    async with live._case() as (_schema, sm):
        ids = await _players(sm)
        await _ranked_off(sm, ids[P2])
        await world(sm, ids)
        before = await _rows(sm, "SELECT count(*) FROM ranked_series")
        pre = await _preflight(sm, monkeypatch, room)
        res = await _report(sm, ROOM + "_120000_r1")
        assert res[1] is None, res
        after = await _rows(sm, "SELECT count(*) FROM ranked_series")
        return pre["status"], [(g[1], g[2]) for g in await _games(sm)], before == after


NOTHING = ("not_ranked", [(False, None)], True)


def test_pg_k4_control_without_an_open_match_nothing_changes(opened, monkeypatch):
    """CONTROL: no tournament at all; an open match of P1 with someone else;
    a running ordinary series of the pair."""
    live._require_live_pg()

    async def none(sm, ids):
        return None

    async def other_pair(sm, ids):
        await _bracket(sm, "async", ids[P1], ids[P3])

    async def ordinary(sm, ids):
        await _series(sm, ids[P1], ids[P2])
    got = [live._run(_no_consent(monkeypatch, w)) for w in (none, other_pair, ordinary)]
    assert got == [NOTHING, NOTHING, NOTHING], got


def test_pg_k4_control_a_decided_match_is_no_consent(opened, monkeypatch):
    """CONTROL: a match that ended without play leaves its series active."""
    live._require_live_pg()

    def ended(status):
        async def world(sm, ids):
            await _bracket(sm, "async", ids[P1], ids[P2], status=status)
        return world
    got = [live._run(_no_consent(monkeypatch, ended(s))) for s in ("completed", "forfeit", "double_forfeit")]
    assert got == [NOTHING, NOTHING, NOTHING], got


@pytest.mark.parametrize("status", ["forfeit", "double_forfeit"])
def test_pg_k4_control_weeks_after_a_forfeit_the_pairs_ranked_game_gets_a_series_of_its_own(opened, monkeypatch, status):
    """CONTROL. A forfeit leaves the match's series 'active' for good (tournaments._apply_terminal_transitions). That is
    safe because main._find_current_active_series asks the MATCH's state, not the series' alone. Weeks later the pair
    plays a ranked best of three in a private room: it gets its own series, and the old one and the bracket stay."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            ids = await _players(sm)
            tour = await _bracket(sm, "async", ids[P1], ids[P2], status=status)
            await _exec(sm, "UPDATE ranked_series SET created_at = NOW() - INTERVAL '30 days',"
                            " last_activity_at = NOW() - INTERVAL '30 days' WHERE id = :s", s=tour["series"])
            await _exec(sm, "UPDATE tournament_matches SET winner_signup_id = :w, ended_at = NOW() - INTERVAL '21 days'"
                            " WHERE id = :m", w=tour["sig"][ids[P2]], m=tour["match"])
            whole = "SELECT CAST(to_jsonb(rs) AS text) FROM ranked_series rs WHERE id = :s"
            old, bracket = await _rows(sm, whole, s=tour["series"]), await _match_row(sm, tour)
            pre = await _preflight(sm, monkeypatch, ROOM)
            said = [_verdict(await _report(sm, ROOM + end, ranked=True)) for end in ("_120000_r1", "_120500_r2")]
            assert pre["status"] == "created" and pre["series_id"] != str(tour["series"]), pre
            assert said == [(200, "active"), (200, "completed")], said
            assert [(g[1], g[2]) for g in await _games(sm)] == [(True, pre["series_id"])] * 2
            assert await _rows(sm, "SELECT status, is_tournament FROM ranked_series WHERE id = :s",
                               s=pre["series_id"]) == [("completed", False)]
            assert await _rows(sm, whole, s=tour["series"]) == old and await _match_row(sm, tour) == bracket
    live._run(_go())


def test_pg_k4_control_a_timed_match_counts_in_its_own_room_only(opened, monkeypatch):
    """CONTROL: an open timed match of the pair, a game in a private room; the
    preflight names that room, or none (an older client)."""
    live._require_live_pg()

    async def timed(sm, ids):
        await _bracket(sm, "sync", ids[P1], ids[P2])
    got = [live._run(_no_consent(monkeypatch, timed, room=r)) for r in (ROOM, None)]
    assert got == [NOTHING, NOTHING], got


def test_pg_k4_control_both_settings_on_a_ranked_report_binds_to_the_match(opened, monkeypatch):
    """CONTROL."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            ids = await _players(sm)
            tour = await _bracket(sm, "async", ids[P1], ids[P2])
            pre = await _preflight(sm, monkeypatch, ROOM)
            await _report(sm, ROOM + "_120000_r1", ranked=True)
            return pre, await _games(sm), str(tour["series"])
    pre, games, sid = live._run(_go())
    assert (pre["status"], pre["series_id"]) == ("exists", sid), pre
    assert [(g[1], g[2]) for g in games] == [(True, sid)], games


def test_pg_k4_the_state_is_read_again_after_the_series_was_loaded(opened):
    """The helper is new, so on the tree before it this fails for its absence.
    One session loads the pair's series, another then closes the match,
    completes the series or voids it: the first finds no consent. The control
    is the first answer, before each change."""
    live._require_live_pg()
    changes = ("UPDATE tournament_matches SET status = 'forfeit' WHERE series_id = :s",
               "UPDATE ranked_series SET status = 'completed' WHERE id = :s",
               "UPDATE ranked_series SET invalidated_at = NOW() WHERE id = :s")

    async def _one(change):
        async with live._case() as (_schema, sm):
            ids = await _players(sm)
            tour = await _bracket(sm, "async", ids[P1], ids[P2])
            async with sm() as db:
                series = await main._find_current_active_series(db, ids[P1], ids[P2], room_id=ROOM)
                first = await main._open_bracket_match_id(db, series, ROOM)
                await _exec(sm, change, s=tour["series"])
                return first == tour["match"], await main._open_bracket_match_id(db, series, ROOM)
    got = [live._run(_one(c)) for c in changes]
    assert got == [(True, None)] * 3, got


# -- K5: the room of a 2v2 or 1v2 series, by the series' own row ----------------
# A typed code, so that the name rule of K1 says nothing about it. The id a
# client reports for a game there is "{room}_{six digits}_r{rounds}" (v1.41.0
# plugin/GameStateWatcher.cs 5342-5360).

CODE = "KQZRWA"
GAME = CODE + "_083015_r7"
SEATS = {"2v2": ("team_series", ("t1a_id", "t1b_id", "t2a_id", "t2b_id"), (P1, P3, P2, P4)),
         "1v2": ("ovt_series", ("solo_id", "duo_a_id", "duo_b_id"), (P1, P2, P3))}
FROM_2V2 = (409, "this room belongs to a 2v2 series")
FROM_1V2 = (409, "this room belongs to a 1v2 series")


async def _group_series(sm, ids, mode, room=CODE, roster=None, status="active", ages=None):
    """A series of `mode` whose row carries `room`. `ages`: the row's stamps in
    minutes before now (created_at is 1 unless given)."""
    table, cols, default = SEATS[mode]
    sid = uuid.uuid4()
    async with sm() as db:
        await live._insert(db, table, dict(
            {"id": sid, "status": status, "photon_room_id": room},
            **{c: ids[p] for c, p in zip(cols, roster or default)}))
        for col, mins in dict({"created_at": 1}, **(ages or {})).items():
            await db.execute(text(
                f"UPDATE {table} SET {col} = NOW() - make_interval(mins => CAST(:m AS integer))"
                " WHERE id = :i"), {"m": mins, "i": sid})
        await db.commit()
    return sid


def _k5(mode, ranked=True, room=GAME, a=P1, b=P2, **series):
    """(verdict, tables changed) of one 1v1 report beside one such series."""
    async def _go():
        async with live._case() as (schema, sm):
            ids = await _players(sm)
            await _group_series(sm, ids, mode, **series)
            before = await _tables(schema)
            got = _verdict(await _report(sm, room, a=a, b=b, ranked=ranked))
            return got, _changed(before, await _tables(schema))
    return live._run(_go())


@pytest.mark.parametrize("ranked", (True, False))
@pytest.mark.parametrize("mode,want", (("2v2", FROM_2V2), ("1v2", FROM_1V2)))
def test_pg_k5_a_1v1_report_from_the_room_of_a_group_series_is_refused(opened, mode, want, ranked):
    """RED BEFORE: 200, a 1v1 game of two of the players, the ranked one in a
    fresh ranked series."""
    live._require_live_pg()
    got, changed = _k5(mode, ranked)
    assert got == want and changed == {}, (got, changed)


@pytest.mark.parametrize("mode,status,ages", (
    ("2v2", "active", {"created_at": 240, "last_in_match_at": 1}),
    ("2v2", "active", {"created_at": 240, "room_issued_at": 5}),
    ("2v2", "completed", {"created_at": 240, "completed_at": 50}),
    ("1v2", "active", {"created_at": 240, "last_in_match_at": 1}),
    ("1v2", "completed", {"created_at": 240, "completed_at": 50}),
))
def test_pg_k5_a_long_sitting_or_one_that_just_ended_still_holds_its_room(opened, mode, status, ages):
    """RED BEFORE: 200. Each stamp alone keeps the sitting's room."""
    live._require_live_pg()
    got, changed = _k5(mode, status=status, ages=ages)
    assert got[0] == 409 and changed == {}, (got, changed)


@pytest.mark.parametrize("mode,status,ages", (
    ("2v2", "completed", {"created_at": 240, "room_issued_at": 239, "last_in_match_at": 75, "completed_at": 70}),
    ("2v2", "active", {"created_at": 4000}),
    ("1v2", "completed", {"created_at": 240, "last_in_match_at": 75, "completed_at": 70}),
    ("1v2", "active", {"created_at": 4000}),
))
def test_pg_k5_control_the_same_code_typed_again_later_is_a_1v1_room(opened, mode, status, ages):
    """CONTROL: the sitting is over, by its stamps and not by its status."""
    live._require_live_pg()
    got, _changed_tables = _k5(mode, status=status, ages=ages)
    assert got[0] == 200, got


@pytest.mark.parametrize("mode,series", (
    ("2v2", {"roster": (P1, P3, P4, BETTOR)}),
    ("1v2", {"roster": (P1, P3, P4)}),
    ("1v2", {"roster": (P3, P4, P2)}),
    ("2v2", {"room": "KQZRWAB"}),
    ("1v2", {"room": "KQZRW"}),
))
def test_pg_k5_control_other_players_or_another_room(opened, mode, series):
    """CONTROL: only one of the two is in the series, or its room only begins
    like the one reported."""
    live._require_live_pg()
    got, _changed_tables = _k5(mode, **series)
    assert got[0] == 200, got


@pytest.mark.parametrize("mode,room,detail", (
    ("2v2", "team_0a1b2c3d4e5f", "2v2 matches must use /team/matches endpoint"),
    ("1v2", "ovt_0a1b2c3d4e5f", "1v2 matches must use /ovt/matches endpoint"),
))
def test_pg_k5_control_a_room_the_server_named_is_refused_by_its_name_at_any_age(opened, mode, room, detail):
    """CONTROL: the row is three days old, or carries no room any more (a 2v2
    resume clears it): the name rule answers, so it stays beside the record."""
    live._require_live_pg()
    for stored in (room, None):
        async def _go():
            async with live._case() as (_schema, sm):
                ids = await _players(sm)
                sid = await _group_series(sm, ids, mode, room=room, ages={"created_at": 4000})
                if stored is None:
                    await _exec(sm, f"UPDATE {SEATS[mode][0]} SET photon_room_id = NULL WHERE id = :i", i=sid)
                return _verdict(await _report(sm, room + "_083015_r7", ranked=True))
        assert live._run(_go()) == (400, detail), stored


# -- K3, the row still open: the series is decided, the bracket did not advance --

async def _after_a_failed_advance(monkeypatch, reports):
    """A timed match played to its end while the bracket's advance fails: the
    series is completed, the match row stays ready. Then `reports` =
    [(suffix, ranked)] from the same room, each won by P1. Returns their
    verdicts, the tables they changed, and every recorded game."""
    import tournaments

    async def _fails(_db, _series_id):
        raise RuntimeError("planted: the advance fails")

    async with live._case() as (schema, sm):
        ids = await _players(sm)
        tour = await _bracket(sm, "sync", ids[P1], ids[P2])
        with monkeypatch.context() as mp:
            mp.setattr(tournaments, "advance_tournament_match", _fails)
            played = [_verdict(await _report(sm, tour["room"] + s, ranked=True))
                      for s in ("_120000_r1", "_120500_r2")]
        assert played == [(200, "active"), (200, "completed")], played
        assert await _match_row(sm, tour) == ("ready", None)
        before = await _tables(schema)
        got = [_verdict(await _report(sm, tour["room"] + s, ranked=ranked)) for s, ranked in reports]
        return got, _changed(before, await _tables(schema)), await _games(sm)


async def _decided_while_the_advance_fails(monkeypatch, asks):
    """The two games of a timed match, both won and told by P1, while the bracket's advance fails. `asks`: it has
    asked the database before, as the real one always does, so the route has a transaction to undo. Returns
    the second game's answer, its error, the series' id and the recorded games."""
    import tournaments

    async def _fails(db, series_id):
        if asks:
            await db.execute(text("SELECT status FROM ranked_series WHERE id = :s"), {"s": series_id})
        raise RuntimeError("planted: the advance fails")

    async with live._case() as (_schema, sm):
        ids = await _players(sm)
        tour = await _bracket(sm, "sync", ids[P1], ids[P2])
        with monkeypatch.context() as mp:
            mp.setattr(tournaments, "advance_tournament_match", _fails)
            assert _verdict(await _report(sm, tour["room"] + "_120000_r1", ranked=True)) == (200, "active")
            answer, exc, lines = await _report(sm, tour["room"] + "_120500_r2", ranked=True)
        assert any("advance FAILED" in x for x in lines), ("fixture: the advance did not fail", lines)
        games = await _rows(sm, "SELECT CAST(id AS text), CAST(series_id AS text) FROM matches ORDER BY photon_room_id")
        return answer, exc, str(tour["series"]), games


def test_pg_a_recorded_game_is_answered_when_its_bracket_does_not_advance(opened, monkeypatch):
    """RED BEFORE: an error (500) for a game that is recorded, rated and paid, because undoing the advance expired the
    rows that the answer read. CONTROL: an advance that fails before it asks the database leaves nothing to
    undo. The two answers are the same."""
    live._require_live_pg()
    said = []
    for asks in (False, True):
        answer, exc, series, games = live._run(_decided_while_the_advance_fails(monkeypatch, asks))
        assert exc is None, ("a recorded game is answered with an error", asks, repr(exc))
        assert answer.series_status == "completed", (asks, answer)
        assert [g[1] for g in games] == [series] * 2 and str(answer.match_id) == games[1][0], (asks, games)
        said.append({k: v for k, v in answer.model_dump().items() if k != "match_id"})
    assert said[0] == said[1], said
    assert said[1]["winner_steam_id"] == P1 and said[1]["gold_gained"] > 0, said[1]


def test_pg_k3_another_game_after_the_deciding_one_is_refused_while_the_row_is_open(opened, monkeypatch):
    """RED BEFORE: both are recorded as ranked games of a new ordinary series."""
    live._require_live_pg()
    got, changed, games = live._run(_after_a_failed_advance(
        monkeypatch, [("_121000_r3", False), ("_121500_r4", True)]))
    assert got == [CLOSED, CLOSED] and changed == {} and len(games) == 2, (got, changed, games)


def test_pg_k3_control_the_deciding_game_again_is_already_recorded_while_the_row_is_open(opened, monkeypatch):
    """CONTROL: answered as recorded on both trees, whichever kind it names."""
    live._require_live_pg()
    got, changed, games = live._run(_after_a_failed_advance(
        monkeypatch, [("_120500_r2", True), ("_120500_r2", False)]))
    assert got == [(200, "duplicate")] * 2 and changed == {} and len(games) == 2, (got, changed, games)


@pytest.mark.parametrize("ranked", (False, True))
def test_pg_k3_mutant_the_rows_own_status_alone_records_another_game(opened, monkeypatch, ranked):
    import inspect
    import textwrap
    live._require_live_pg()
    src = textwrap.dedent(inspect.getsource(main._lock_room_bracket_match))
    old = "CASE WHEN rs.status = 'completed' THEN 'completed' ELSE tm.status END"
    assert src.count(old) == 1, src.count(old)
    ns = dict(vars(main))
    exec(compile(src.replace(old, "tm.status"), "<mutant>", "exec"), ns)
    monkeypatch.setattr(main, "_lock_room_bracket_match", ns["_lock_room_bracket_match"])
    got, _changed_tables, games = live._run(_after_a_failed_advance(
        monkeypatch, [("_121000_r3", ranked)]))
    assert got == [(200, "active")] and len(games) == 3 and games[2][1] is True, (got, games)
    assert games[2][2] not in (None, games[0][2]), games


# -- the score in the stream post -------------------------------------------------

@pytest.mark.parametrize("state, alone, beside", [
    ("forfeit", None, "0-1"), ("double_forfeit", None, "0-1"),
    ("completed", None, "0-1"), ("bye_auto", None, "0-1"),
    ("ready", "0-0", "0-0"), ("scheduled", "0-0", "0-0")])
def test_pg_the_stream_posts_score_leaves_out_the_series_of_a_closed_match(opened, state, alone, beside):
    """RED BEFORE for the four closed states: a match that ended without play
    leaves its series active, and the post of a later game of the pair said
    0-0. CONTROL for an open match. `beside` is the score once the pair has an
    older ordinary series too."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            ids = await _players(sm)
            await _bracket(sm, "async", ids[P1], ids[P2], status=state)
            said = []
            for own in (False, True):
                if own:
                    sid = await _series(sm, ids[P2], ids[P1], p1_series_wins=1)
                    await _exec(sm, "UPDATE ranked_series SET created_at = NOW() - INTERVAL '1 hour',"
                                    " last_activity_at = NULL WHERE id = :s", s=sid)
                async with sm() as db:
                    said.append(await main._stream_series_score(
                        db, {"mode": "1v1", "source_ref": None, "roster_sids": [P1, P2]}))
            return said
    assert live._run(_go()) == [alone, beside]


def test_pg_the_stream_posts_score_of_a_closed_match_by_its_reference(opened):
    """CONTROL: the match's own last game is still on the stream when the match
    closes. Its reference names the series, so its score stays."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            ids = await _players(sm)
            tour = await _bracket(sm, "sync", ids[P1], ids[P2], status="completed")
            await _exec(sm, "UPDATE ranked_series SET p1_series_wins = 2, status = 'completed'"
                            " WHERE id = :s", s=tour["series"])
            async with sm() as db:
                return [await main._stream_series_score(
                    db, {"mode": "1v1", "source_ref": str(tour[key]), "roster_sids": [P2, P1]})
                    for key in ("match", "series")]
    assert live._run(_go()) == ["0-2", "0-2"]


# -- the answer after a bracket advance that failed ------------------------------

async def _fails_after_a_write(db, series_id):
    """One statement runs, then the advance raises."""
    await db.execute(text("UPDATE tournament_matches SET status = 'completed'"
                          " WHERE series_id = :s"), {"s": series_id})
    raise RuntimeError("planted: the advance fails after a statement")


async def _fails_in_a_flush(db, _series_id):
    """A flush the server refuses: the session rolls itself back at once, before
    the report route's own handler runs."""
    db.add(main.GoldTransaction(player_id=None, amount=1, reason="planted"))
    await db.flush()


async def _deciding_game(advance):
    """A timed match played to its end, with `advance` in the place of
    tournaments.advance_tournament_match (None: the real one). Returns the
    deciding report's result, its game's stored id, every recorded game, the
    bracket match's row and the bracket."""
    import tournaments
    async with live._case() as (_schema, sm):
        ids = await _players(sm)
        tour = await _bracket(sm, "sync", ids[P1], ids[P2])
        with pytest.MonkeyPatch.context() as mp:
            if advance is not None:
                mp.setattr(tournaments, "advance_tournament_match", advance)
            first = await _report(sm, tour["room"] + "_120000_r1", ranked=True)
            last = await _report(sm, tour["room"] + "_120500_r2", ranked=True)
        assert _verdict(first) == (200, "active"), first
        stored = await _rows(sm, "SELECT CAST(id AS text) FROM matches WHERE photon_room_id = :r",
                             r=tour["room"] + "_120500_r2")
        won = tour["sig"][ids[P1]]
        return last, stored, await _games(sm), await _match_row(sm, tour), tour, won


@pytest.mark.parametrize("advance", (_fails_after_a_write, _fails_in_a_flush))
def test_pg_a_failed_bracket_advance_leaves_the_answer_as_it_is(opened, advance):
    """RED BEFORE: the rollback expired the rows the answer was read from, so a
    recorded game was answered with a 500. The answer equals the one given when
    the advance works; the game stands once; the bracket's row is untouched."""
    live._require_live_pg()
    good, _stored, _g, row, _tour, won = live._run(_deciding_game(None))
    assert _verdict(good) == (200, "completed") and row == ("completed", won), (good, row)
    last, stored, games, row, tour, _won = live._run(_deciding_game(advance))
    assert _verdict(last) == (200, "completed"), last
    assert last[0].model_dump(exclude={"match_id"}) == good[0].model_dump(exclude={"match_id"}), (last, good)
    assert last[0].winner_steam_id == P1 and "Series win" in " ".join(last[0].gold_bonuses), last
    assert stored == [(str(last[0].match_id),)], (stored, last)
    assert games == [(tour["room"] + s, True, str(tour["series"])) for s in ("_120000_r1", "_120500_r2")], games
    assert row == ("ready", None), row
    said = [ln for ln in last[2] if ln.startswith("[TOURNAMENT] advance FAILED for series %s;" % tour["series"])]
    assert len(said) == 1, last[2]

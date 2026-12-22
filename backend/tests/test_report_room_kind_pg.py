"""Which rooms the 1v1 report route accepts, and which games it records as
ranked (REPORT-ROOM-KIND and ASYNC-TOUR-CASUAL), against a real PostgreSQL
built from the migrations.

  K1  a room of another mode (team_, ovt_, ffa_, in any case) is refused with
      400 before the route takes the players' identity keys.
  K2  the server's own record of the room decides the kind: a room the 1v1
      queue issued, or a bracket match's own room, records a ranked game of
      exactly the pair it names, whatever the report says; a report that names
      anyone else is refused with 409. No record: as before.
  K3  a second delivery of the game that closed a bracket match answers
      "already recorded" and writes nothing; another game in that room is
      refused as before.
  K4  an OPEN bracket match of exactly this pair makes that match's games
      ranked in a private room, one player's Ranked setting off or not, in the
      report and in the preflight; nothing else does.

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

async def _closed_by_play():
    """A timed match played to its end, then its last game delivered again and
    a further game reported from the same room."""
    async with live._case() as (schema, sm):
        ids = await _players(sm)
        tour = await _bracket(sm, "sync", ids[P1], ids[P2])
        first = await _report(sm, tour["room"] + "_120000_r1", ranked=True)
        last = await _report(sm, tour["room"] + "_120500_r2", ranked=True)
        assert (_verdict(first), _verdict(last)) == ((200, "active"), (200, "completed")), (first, last)
        assert (await _match_row(sm, tour))[0] == "completed"
        before = await _tables(schema)
        again = await _report(sm, tour["room"] + "_120500_r2", ranked=True)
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


def test_pg_k3_control_another_game_in_the_closed_room_is_refused(opened):
    """CONTROL."""
    live._require_live_pg()
    _last, _again, _c, other, changed = live._run(_closed_by_play())
    assert other == CLOSED and changed == {}, (other, changed)

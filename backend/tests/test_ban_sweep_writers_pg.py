"""Bans part 2a, FIX-2 class I: the writers against the three ban states.

(a) The 1v1 writer (submit_match). A result from a sitting whose series the
ban void ended is refused before any match row or payment (409
series_ended_by_ban), while the ban is active (the gate answers first), after
it has run out and after an unban, for each binding the room can have: a queue
room (the room ledger, issued before the void), a private room (no binding:
no series of the pair created after the void) and a room with a recorded game
of the ended series. Controls (no levelling down): after the ban, a queue room
issued later and a private room whose new series was created later are
admitted and paid.

(b) The admin completion (admin_resolve_team_series action=complete) reads
the roster's bans under their identity keys before it pays: a series a
banned member is on that the void did not end is refused; the same series
with the ban run out or lifted completes.

Each with a mutant that removes the disposition read.
"""
import os
import sys
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.normpath(os.path.join(HERE, "..", "api"))
for _p in (API, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pytest  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from sqlalchemy import text  # noqa: E402

import main  # noqa: E402
from ban_sweep_pg_bounds import bounded_pg  # noqa: E402,F401  (autouse: every session bounded)
import test_ban_sweep_live as L  # noqa: E402
from test_ban_sweep_live import case, soft  # noqa: E402,F401  (fixtures)
lh = L.lh

STATES = ("active", "run_out", "lifted")
ROOMS = ("queue", "private", "recorded")
INTERNAL_KEY = "ban-sweep-internal-key"


async def _set_state(sm, sid, state):
    async with sm() as db:
        if state == "run_out":
            await db.execute(text(
                "UPDATE player_bans SET banned_at = NOW() - INTERVAL '2 hours',"
                " expires_at = NOW() - INTERVAL '1 second'"
                " WHERE steam_id = :s AND unbanned_at IS NULL"), {"s": sid})
        elif state == "lifted":
            await db.execute(text(
                "UPDATE player_bans SET unbanned_at = NOW() WHERE steam_id = :s AND unbanned_at IS NULL"),
                {"s": sid})
        await db.commit()


async def _counts(sm, pa, pb):
    async with sm() as db:
        q = {"a": pa, "b": pb}
        pair = "((player1_id = :a AND player2_id = :b) OR (player1_id = :b AND player2_id = :a))"
        return (
            (await db.execute(text("SELECT count(*) FROM matches WHERE " + pair), q)).scalar(),
            (await db.execute(text("SELECT count(*) FROM ranked_series WHERE " + pair), q)).scalar(),
            (await db.execute(text(
                "SELECT count(*) FROM gold_transactions WHERE player_id IN (:a, :b)"), q)).scalar(),
        )


async def _world(sm, room_kind):
    """A, B in an active ranked series bound to a room of `room_kind`; B is
    banned (the void ends the series). Returns (a, b, pa, pb, room)."""
    a, b = L._sid(), L._sid()
    room = "bs_room_" + uuid.uuid4().hex[:8]
    async with sm() as db:
        pa = await L._player(db, a, ranked_enabled=True)
        pb = await L._player(db, b, ranked_enabled=True)
        rs = uuid.uuid4()
        await lh._insert(db, "ranked_series", {"id": rs, "player1_id": pa, "player2_id": pb,
                                               "status": "active"})
        if room_kind == "queue":
            room = "ranked_" + uuid.uuid4().hex[:10]
            await db.execute(text(
                "INSERT INTO issued_room_regions (room_name, region, issued_at, player1_id, player2_id)"
                " VALUES (:r, 'eu', NOW() - INTERVAL '5 minutes', :a, :b)"), {"r": room, "a": pa, "b": pb})
        elif room_kind == "recorded":
            await lh._insert(db, "matches", {"player1_id": pa, "player2_id": pb, "winner_id": pa,
                                             "p1_rounds_won": 3, "p2_rounds_won": 1, "is_ranked": True,
                                             "photon_room_id": room, "series_id": rs,
                                             "reported_by": pa})
        await db.commit()
    await L._ban(sm, b)
    async with sm() as db:
        why = (await db.execute(text("SELECT invalidation_reason FROM ranked_series WHERE id = :i"),
                                {"i": rs})).scalar()
    assert why in main.BAN_VOID_REASONS, why
    return a, b, pa, pb, room


def _sent(room, token="083015", rounds=4):
    """The id a client reports for one game played in `room`: the room's name,
    six digits and the game's round total (v1.41.0 plugin/GameStateWatcher.cs
    5342-5360, BuildGameReportIdPrefix and BuildReportRoomId). The shape is
    checked against the server's own reading of it."""
    rid = f"{room}_{token}_r{rounds}"
    m = main._ISSUED_ROOM_SUFFIX_RE.match(rid)
    assert m is not None and m.group("room") == room, rid
    return rid


FORMS = ("bare", "sent")


def _form(room, form):
    return _sent(room) if form == "sent" else room


def _submit(a, b, room, ranked=True, stay=None):
    lo, hi = sorted([a, b])
    rep = L._report(lo, hi, a, ranked)
    rep.photon_room_id = room
    rep.session_uuid = stay
    return lambda db: main.submit_match(rep, L._req("/api/v1/matches"), db=db)


async def _attempt(sm, call):
    async with sm() as db:
        try:
            out = await call(db)
            await db.commit()
            return ("admitted", str(out)[:80])
        except HTTPException as e:
            await db.rollback()
            return (e.status_code, str(e.detail))


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("room_kind", ROOMS)
@pytest.mark.parametrize("state", STATES)
def test_i_a_1v1_result_of_a_ban_ended_sitting_is_refused(case, soft, monkeypatch, state, room_kind, form):
    """A report under the very string of a stored game is no further game but that one delivered again (the unique key
    of matches holds one game for it): behind the ban it is answered from the stored row, and nothing is written."""
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")

    async def body(sm):
        a, b, pa, pb, room = await _world(sm, room_kind)
        await _set_state(sm, b, state)
        before = await _counts(sm, pa, pb)
        got = await _attempt(sm, _submit(a, b, _form(room, form)))
        async with sm() as db:
            stored = (await db.execute(text("SELECT id FROM matches WHERE photon_room_id = :r"), {"r": room})).scalar()
        return got, before, await _counts(sm, pa, pb), stored

    got, before, after, stored = L._with_sm(case, body)
    assert after == before, (got, before, after)
    if (room_kind, form) == ("recorded", "bare") and state != "active":
        assert got[0] == "admitted" and "match_id=UUID('%s')" % stored in got[1], (got, stored)
        return
    want = "Banned: participant" if state == "active" else "series_ended_by_ban"
    assert got == (409, want), (got, before, after)


@pytest.mark.parametrize("ranked", (True, False))
@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("room_kind", ("queue", "private"))
def test_i_a_control_a_new_sitting_after_the_ban_is_admitted(case, soft, monkeypatch, room_kind, form, ranked):
    """No levelling down: once the ban is lifted, a queue room issued after the
    void with its series, as the queue makes them, or a private room whose new
    series preflight created after it, is admitted and recorded."""
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")

    async def body(sm):
        a, b, pa, pb, _old = await _world(sm, room_kind)
        await _set_state(sm, b, "lifted")
        room = "bs_room_" + uuid.uuid4().hex[:8]
        if room_kind == "queue":
            room = await _queue_sitting(sm, pa, pb)
        else:
            async with sm() as db:
                await lh._insert(db, "ranked_series", {"id": uuid.uuid4(), "player1_id": pa,
                                                       "player2_id": pb, "status": "active",
                                                       "is_private": True})
                await db.commit()
        got = await _attempt(sm, _submit(a, b, _form(room, form), ranked))
        return got, await _counts(sm, pa, pb)

    got, after = L._with_sm(case, body)
    assert got[0] == "admitted" and after[0] == 1, (got, after)


@pytest.mark.parametrize("ranked", (True, False))
@pytest.mark.parametrize("state", ("run_out", "lifted"))
def test_i_a_an_old_queue_room_stays_ended_beside_a_new_sitting(case, soft, monkeypatch, state, ranked):
    """The room was issued before the void and the pair already has a younger
    series: a game from the old room is refused, ranked or casual, and does not
    count in the new series. RED BEFORE: recorded there, both kinds."""
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")

    async def body(sm):
        a, b, pa, pb, room = await _world(sm, "queue")
        await _set_state(sm, b, state)
        await _newer_series(sm, pa, pb)
        before = await _counts(sm, pa, pb)
        got = await _attempt(sm, _submit(a, b, _sent(room), ranked))
        return got, before, await _counts(sm, pa, pb)

    got, before, after = L._with_sm(case, body)
    assert got == (409, "series_ended_by_ban") and after == before, (got, before, after)


def test_i_a_control_a_pair_no_ban_touched_is_admitted_from_an_old_queue_room(case, soft, monkeypatch):
    """CONTROL: the room is old, but nothing of this pair was ever ended."""
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")

    async def body(sm):
        a, b = L._sid(), L._sid()
        room = "ranked_" + uuid.uuid4().hex[:12]
        async with sm() as db:
            pa = await L._player(db, a, ranked_enabled=True)
            pb = await L._player(db, b, ranked_enabled=True)
            await _issue(db, room, pa, pb)
            await db.commit()
        got = await _attempt(sm, _submit(a, b, _sent(room)))
        return got, await _counts(sm, pa, pb)

    got, after = L._with_sm(case, body)
    assert got[0] == "admitted" and after[0] == 1, (got, after)


async def _queue_sitting(sm, pa, pb):
    """A new sitting as the queue makes it when the pair has no series to resume:
    in ONE transaction the room's record, then the series, then its publication
    (main.queue_ready and queue_poll). Returns the room's name."""
    import types
    room = "ranked_" + uuid.uuid4().hex[:12]
    async with sm() as db:
        assert await main._find_current_active_series(db, pa, pb, room_id=room) is None
        await db.execute(text(
            "INSERT INTO issued_room_regions (room_name, region, issued_at, player1_id, player2_id)"
            " VALUES (:r, 'eu', NOW(), :a, :b)"), {"r": room, "a": pa, "b": pb})
        # the ORM default of created_at is a clock reading of the moment
        made = (await db.execute(text("SELECT clock_timestamp()"))).scalar()
        rs = uuid.uuid4()
        await lh._insert(db, "ranked_series", {"id": rs, "player1_id": pa, "player2_id": pb,
                                               "status": "active", "created_at": made})
        await main._publish_pair_sitting(
            db, types.SimpleNamespace(id=rs, player1_id=pa, player2_id=pb))
        await db.commit()
    return room


async def _issue(db, room, pa, pb):
    """A queue room's record, five minutes old (before the void in a _world)."""
    await db.execute(text(
        "INSERT INTO issued_room_regions (room_name, region, issued_at, player1_id, player2_id)"
        " VALUES (:r, 'eu', NOW() - INTERVAL '5 minutes', :a, :b)"), {"r": room, "a": pa, "b": pb})


async def _other_pair_cell(sm):
    """A, B had a sitting ended and have a new one. Two rooms whose names begin
    the same: the longer, issued before the void to another pair, and the
    shorter, issued to A, B after it. Answers: A, B's game from their own room,
    then their game named from the other pair's."""
    a, b, pa, pb, _old = await _world(sm, "queue")
    await _set_state(sm, b, "lifted")
    await _newer_series(sm, pa, pb)
    own = "ranked_" + uuid.uuid4().hex[:10]
    async with sm() as db:
        pc = await L._player(db, L._sid(), ranked_enabled=True)
        pd = await L._player(db, L._sid(), ranked_enabled=True)
        await _issue(db, own + "ab", pc, pd)
        await db.execute(text(
            "INSERT INTO issued_room_regions (room_name, region, player1_id, player2_id)"
            " VALUES (:r, 'eu', :a, :b)"), {"r": own, "a": pa, "b": pb})
        await db.commit()
    return [await _attempt(sm, _submit(a, b, _sent(own))),
            await _attempt(sm, _submit(a, b, _sent(own + "ab")))]


def test_i_a_control_another_pairs_room_says_nothing_about_this_pair(case, soft, monkeypatch):
    """CONTROL: the own room admits; the other pair's room is refused as theirs,
    not as an ended sitting."""
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")
    got = L._with_sm(case, _other_pair_cell)
    assert got[0][0] == "admitted", got
    assert got[1] == (409, "this room was issued to other players"), got


@pytest.mark.parametrize("state", ("run_out", "lifted"))
def test_i_a_a_game_the_room_record_makes_ranked_is_judged_as_ranked(case, soft, monkeypatch, state):
    """REPORT-ROOM-KIND: a casual report from the queue room of a sitting the
    void ended, under the id a client sends (the room name and its per-game
    suffix). The room's record makes the game ranked, so it is refused as the
    ranked report is. RED BEFORE: recorded as a casual game."""
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")

    async def body(sm):
        a, b, pa, pb, room = await _world(sm, "queue")
        await _set_state(sm, b, state)
        before = await _counts(sm, pa, pb)
        got = [await _attempt(sm, _submit(a, b, room + "_120000_r1", ranked)) for ranked in (False, True)]
        return got, before, await _counts(sm, pa, pb)

    got, before, after = L._with_sm(case, body)
    assert got == [(409, "series_ended_by_ban")] * 2 and after == before, (got, before, after)


def test_i_a_control_a_casual_report_of_a_new_queue_sitting_is_admitted(case, soft, monkeypatch):
    """CONTROL: the ban is lifted, the queue issued a new room and made the new
    sitting's series: the casual report from that room is recorded."""
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")

    async def body(sm):
        a, b, pa, pb, _old = await _world(sm, "queue")
        await _set_state(sm, b, "lifted")
        room = "ranked_" + uuid.uuid4().hex[:12]
        async with sm() as db:
            await db.execute(text(
                "INSERT INTO issued_room_regions (room_name, region, player1_id, player2_id)"
                " VALUES (:r, 'eu', :a, :b)"), {"r": room, "a": pa, "b": pb})
            await db.commit()
        await _newer_series(sm, pa, pb)
        got = await _attempt(sm, _submit(a, b, room + "_120000_r1", False))
        return got, await _counts(sm, pa, pb)

    got, after = L._with_sm(case, body)
    assert got[0] == "admitted" and after[0] == 1, (got, after)


async def _arm_cell(sm, newer):
    """A private room, the ban lifted, both players seen with the mod and
    ranked enabled; the client says casual. `newer`: the new sitting's series
    exists. Returns the answer, the counts, the pair's
    games as (ranked, in a series), the pair's rating history rows and its
    gold rows as (reason, amount)."""
    a, b, pa, pb, room = await _world(sm, "private")
    await _set_state(sm, b, "lifted")
    async with sm() as db:
        await db.execute(text("UPDATE players SET mod_seen_at = NOW() WHERE id IN (:a, :b)"),
                         {"a": pa, "b": pb})
        await db.commit()
    if newer:
        await _newer_series(sm, pa, pb)
    before = await _counts(sm, pa, pb)
    got = await _attempt(sm, _submit(a, b, _sent(room), False))
    q = {"a": pa, "b": pb}
    async with sm() as db:
        games = [tuple(r) for r in (await db.execute(text(
            "SELECT is_ranked, series_id IS NOT NULL FROM matches"
            " WHERE (player1_id = :a AND player2_id = :b) OR (player1_id = :b AND player2_id = :a)"), q)).all()]
        rated = (await db.execute(text(
            "SELECT count(*) FROM rating_history WHERE player_id IN (:a, :b)"), q)).scalar()
        gold = [tuple(r) for r in (await db.execute(text(
            "SELECT reason, amount FROM gold_transactions WHERE player_id IN (:a, :b)"
            " ORDER BY reason, amount"), q)).all()]
    return got, before, await _counts(sm, pa, pb), games, rated, gold


# What any casual 3-1 game writes in gold for two players who start at 0 XP:
# the winner's 375 XP and the loser's 250 XP, one gold for each full 100.
CASUAL_GOLD = [("xp", 2), ("xp", 3)]


def test_i_a_a_casual_report_of_an_ended_private_sitting_stays_casual(case, soft, monkeypatch):
    """The arm for private rooms would make the report ranked (the opponent's
    mod is running), and no series of the pair is younger than the void. The
    game is recorded, casual, in no series and with no rating; no series is
    made; the only gold is a casual game's own. RED BEFORE: recorded ranked, in
    a fresh series."""
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")
    monkeypatch.setattr(main, "_presence_is_online", lambda _s: True)
    got, before, after, games, rated, gold = L._with_sm(case, lambda sm: _arm_cell(sm, False))
    assert got[0] == "admitted" and games == [(False, False)], (got, games)
    assert after[:2] == (before[0] + 1, before[1]) and rated == 0, (before, after, rated)
    assert gold == CASUAL_GOLD, gold


@pytest.mark.parametrize("newer,online,want", ((True, True, (True, True)), (False, False, (False, False))))
def test_i_a_control_the_arm_for_private_rooms_otherwise(case, soft, monkeypatch, newer, online, want):
    """CONTROLS: with the new sitting's series the game is recorded as ranked,
    in that series; where the arm finds no evidence, as casual."""
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")
    monkeypatch.setattr(main, "_presence_is_online", lambda _s: online)
    got, before, after, games, _rated, _gold = L._with_sm(case, lambda sm: _arm_cell(sm, newer))
    assert got[0] == "admitted" and games == [want] and after[1] == before[1], (got, games, before, after)


def test_i_a_mutant_without_the_sitting_read_a_ban_ended_result_is_paid(case, soft, monkeypatch):
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")

    async def none(*a, **k):
        return False
    monkeypatch.setattr(main, "_pair_sitting_ended_by_ban", none)

    async def body(sm):
        a, b, pa, pb, room = await _world(sm, "queue")
        await _set_state(sm, b, "run_out")
        before = await _counts(sm, pa, pb)
        got = await _attempt(sm, _submit(a, b, room))
        return got, before, await _counts(sm, pa, pb)

    got, before, after = L._with_sm(case, body)
    assert got[0] == "admitted" and after[0] == before[0] + 1, (got, before, after)


# ------------------------------------------------------------- (b) admin completion

async def _team_world(sm, ban_state):
    """A live 2v2 series whose member t2b holds a ban the void never saw (a
    row written directly), in `ban_state`."""
    sids = [L._sid() for _ in range(4)]
    async with sm() as db:
        pids = [await L._player(db, s) for s in sids]
        ts = uuid.uuid4()
        await lh._insert(db, "team_series", {"id": ts, "t1a_id": pids[0], "t1b_id": pids[1],
                                             "t2a_id": pids[2], "t2b_id": pids[3], "status": "active"})
        admin = await L._admin(db)
        await db.execute(text(
            "INSERT INTO player_bans (steam_id, reason, banned_by_steam_id, banned_at, expires_at)"
            " VALUES (:s, 'ban-sweep', :a, NOW(), NOW() + INTERVAL '1 hour')"), {"s": sids[3], "a": admin})
        await db.commit()
    await _set_state(sm, sids[3], ban_state)
    return sids, pids, ts


def _resolve(ts):
    return lambda db: L._call(main.admin_resolve_team_series, series_id=str(ts), action="complete",
                              winner_team=1, x_internal_key=INTERNAL_KEY, db=db)


async def _team_paid(sm, ts):
    async with sm() as db:
        return (await db.execute(text("SELECT status FROM team_series WHERE id = :i"), {"i": ts})).scalar()


@pytest.mark.parametrize("state", STATES)
def test_i_b_admin_completion_reads_the_rosters_bans_before_it_pays(case, soft, monkeypatch, state):
    monkeypatch.setenv("API_SECRET_KEY", INTERNAL_KEY)

    async def body(sm):
        sids, pids, ts = await _team_world(sm, state)
        got = await _attempt(sm, _resolve(ts))
        return got, await _team_paid(sm, ts)

    got, status = L._with_sm(case, body)
    if state == "active":
        assert got == (409, "Banned: participant") and status == "active", (got, status)
    else:
        assert got[0] == "admitted" and status == "completed", (got, status)


def test_i_b_mutant_without_the_roster_read_the_banned_roster_is_paid(case, soft, monkeypatch):
    monkeypatch.setenv("API_SECRET_KEY", INTERNAL_KEY)
    orig = main._ban_lock_and_gate

    async def no_read(db, steam_ids, request=None, actor=None, exclusive=()):
        if actor is None and request is None and not exclusive and len(list(steam_ids)) == 4:
            return None
        return await orig(db, steam_ids, request, actor=actor, exclusive=exclusive)
    monkeypatch.setattr(main, "_ban_lock_and_gate", no_read)

    async def body(sm):
        sids, pids, ts = await _team_world(sm, "active")
        got = await _attempt(sm, _resolve(ts))
        return got, await _team_paid(sm, ts)

    got, status = L._with_sm(case, body)
    assert got[0] == "admitted" and status == "completed", (got, status)


# ---------------------------------------------------------------- FIX-3 2 a
# The tournament-room cell, and one mutant per rule of _pair_sitting_ended_by_ban,
# each red in its own cell. In every refusal cell below the pair also has a
# series created after the void (`newer`), so the private-room rule alone would
# admit the report: the refusal is the named rule's own.

async def _tournament_bind(sm, room, series_id):
    async with sm() as db:
        # This file's database serves all its tests, and migration 089's unique
        # index uniq_tournaments_active_per_kind admits one tournament of a kind in
        # a status before completion (voting, locked, running; a new row is
        # 'voting'). So a second call reuses the sync tournament that stands. The
        # reads under test (_TM_ROOM_MATCH_SQL in main) select from
        # tournament_matches alone and never read the tournaments row.
        tid = (await db.execute(text(
            "SELECT id FROM tournaments WHERE kind = 'sync'"
            " AND status IN ('voting', 'locked', 'running') LIMIT 1"))).scalar()
        if tid is None:
            tid = uuid.uuid4()
            await db.execute(text(
                # kind is a column of tournaments (sql/047), not of tournament_matches
                "INSERT INTO tournaments (id, kind, default_start_ts, lock_at)"
                " VALUES (:t, 'sync', NOW(), NOW())"), {"t": tid})
        # The shared tournament's matches take the next free slot: sql/047 keeps
        # (tournament_id, round, bracket_side, slot_idx) unique, and the reads
        # under test never read the slot.
        slot = (await db.execute(text(
            "SELECT COALESCE(MAX(slot_idx) + 1, 0) FROM tournament_matches"
            " WHERE tournament_id = :t AND round = 1 AND bracket_side = 'W'"), {"t": tid})).scalar()
        await db.execute(text(
            # every NOT NULL column named: in this case schema the ORM built the
            # array columns without their migration defaults (sql/049, sql/132)
            "INSERT INTO tournament_matches (id, tournament_id, round, bracket_side, slot_idx, prereq_match_ids,"
            " prereq_roles, early_ok_signup_ids, is_bye, status, series_id, photon_room_name)"
            " VALUES (:i, :t, 1, 'W', :slot, '{}', '{}', '{}', false, 'pending', :s, :r)"),
            {"i": uuid.uuid4(), "t": tid, "slot": slot, "s": series_id, "r": room})
        await db.commit()


async def _newer_series(sm, pa, pb):
    async with sm() as db:
        sid = uuid.uuid4()
        await lh._insert(db, "ranked_series", {"id": sid, "player1_id": pa, "player2_id": pb,
                                               "status": "active"})
        await db.commit()
    return sid


async def _ended_series(sm, pa, pb):
    async with sm() as db:
        return (await db.execute(text(
            "SELECT id FROM ranked_series WHERE invalidation_reason = ANY(CAST(:w AS text[]))"
            " AND ((player1_id = :a AND player2_id = :b) OR (player1_id = :b AND player2_id = :a))"),
            {"w": sorted(main.BAN_VOID_REASONS), "a": pa, "b": pb})).scalar()


async def _recorded_as_sent(sm, room, stay):
    """The _world's recorded game as a client files it: its own per-game id
    and the id of the reporter's stay in the room."""
    async with sm() as db:
        n = (await db.execute(text(
            "UPDATE matches SET photon_room_id = :sent, session_uuid = CAST(:stay AS uuid)"
            " WHERE photon_room_id = :room"),
            {"sent": _sent(room, "081500"), "stay": str(stay), "room": room})).rowcount
        await db.commit()
    assert n == 1


async def _private_after_ban(sm, ranked, same_stay, named=True):
    """A private room with a recorded game of the ended series; the ban is
    lifted and the pair has a new series. The next game under the same room
    code: from the same stay in the room, or from a later one."""
    a, b, pa, pb, room = await _world(sm, "recorded")
    old, later = uuid.uuid4(), uuid.uuid4()
    await _recorded_as_sent(sm, room, old)
    await _set_state(sm, b, "lifted")
    await _newer_series(sm, pa, pb)
    before = await _counts(sm, pa, pb)
    stay = (old if same_stay else later) if named else None
    got = await _attempt(sm, _submit(a, b, _sent(room), ranked, stay))
    return got, before, await _counts(sm, pa, pb)


@pytest.mark.parametrize("ranked", (True, False))
def test_i_a_another_game_of_the_same_stay_is_refused(case, soft, monkeypatch, ranked):
    """RED BEFORE: recorded, the ranked one in the new series."""
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")
    got, before, after = L._with_sm(case, lambda sm: _private_after_ban(sm, ranked, True))
    assert got == (409, "series_ended_by_ban") and after == before, (got, before, after)


@pytest.mark.parametrize("ranked", (True, False))
@pytest.mark.parametrize("named", (True, False))
def test_i_a_control_the_same_code_used_again_is_a_new_room(case, soft, monkeypatch, ranked, named):
    """CONTROL: the pair types the same code after the ban (another stay), or
    the client sends no stay id: recorded, as before."""
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")
    got, before, after = L._with_sm(case, lambda sm: _private_after_ban(sm, ranked, False, named))
    assert got[0] == "admitted" and after[0] == before[0] + 1, (got, before, after)


def test_i_a_mutant_the_recorded_rule_by_room_name_refuses_a_code_used_again(case, soft, monkeypatch):
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")
    monkeypatch.setattr(main, "_pair_sitting_ended_by_ban", _rule_mutant(
        "photon_room_id = :room OR session_uuid = CAST(:stay AS uuid)",
        "split_part(photon_room_id, '_', 3) = split_part(CAST(:room AS text), '_', 3)"
        " OR session_uuid = CAST(:stay AS uuid)"))
    got, before, after = L._with_sm(case, lambda sm: _private_after_ban(sm, True, False))
    assert got == (409, "series_ended_by_ban") and after == before, (got, before, after)


def _rule_cell(cell, form="bare"):
    """cell: tournament_ended, tournament_live, recorded, queue, private."""
    async def body(sm):
        kind = {"tournament_ended": "private", "tournament_live": "private",
                "recorded": "recorded", "queue": "queue", "private": "private"}[cell]
        a, b, pa, pb, room = await _world(sm, kind)
        await _set_state(sm, b, "run_out" if cell != "tournament_live" else "lifted")
        ended = await _ended_series(sm, pa, pb)
        if cell.startswith("tournament"):
            room = "bs_tm_" + uuid.uuid4().hex[:8]
        if cell != "private":
            newer = await _newer_series(sm, pa, pb)
        if cell == "tournament_ended":
            await _tournament_bind(sm, room, ended)
        elif cell == "tournament_live":
            await _tournament_bind(sm, room, newer)
        stay = None
        if cell == "recorded" and form == "sent":
            stay = uuid.uuid4()
            await _recorded_as_sent(sm, room, stay)
        before = await _counts(sm, pa, pb)
        got = await _attempt(sm, _submit(a, b, _form(room, form), True, stay))
        return got, before, await _counts(sm, pa, pb)
    return body


_RULE_MUTANTS = {
    "tournament_ended": ("        if bound:\n            return any(", "        if False:\n            return any("),
    "recorded": ("str(stay)})).first() is not None:\n", "str(stay)})).first() is not None and False:\n"),
    "queue": ("        if issued is not None and stamps and issued <= max(stamps):\n", "        if False:\n"),
    "private": ("    return newer is None\n", "    return False\n"),
}


def _rule_mutant(old, new):
    import inspect
    import textwrap
    src = textwrap.dedent(inspect.getsource(main._pair_sitting_ended_by_ban))
    assert src.count(old) == 1, old
    ns = dict(vars(main))
    exec(compile(src.replace(old, new), "<mutant>", "exec"), ns)
    return ns["_pair_sitting_ended_by_ban"]


# Each cell under the bare room name and, beside it, under the id a client sends. The recorded rule under the sent id
# alone: a report under the stored game's own string is that game again and is answered before any rule is asked.
_RULE_CELLS = [(c, "bare") for c in sorted(_RULE_MUTANTS) if c != "recorded"] + [
    (c, "sent") for c in sorted(_RULE_MUTANTS)]


@pytest.mark.parametrize("cell,form", _RULE_CELLS)
def test_i_a_each_rule_refuses_its_own_cell(case, soft, monkeypatch, cell, form):
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")
    got, before, after = L._with_sm(case, _rule_cell(cell, form))
    assert got == (409, "series_ended_by_ban") and after == before, (got, before, after)


def test_i_a_mutant_the_ledger_read_by_the_sent_id_alone_admits(case, soft, monkeypatch):
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")
    monkeypatch.setattr(main, "_pair_sitting_ended_by_ban", _rule_mutant(
        "\"room_base\": rooms[-1]", "\"room_base\": rooms[0]"))
    got, before, after = L._with_sm(case, _rule_cell("queue", "sent"))
    assert got[0] == "admitted" and after[0] == before[0] + 1, (got, before, after)


def test_i_a_mutant_the_ledger_read_without_the_pair_answers_for_another_pair(case, soft, monkeypatch):
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")
    monkeypatch.setattr(main, "_pair_sitting_ended_by_ban", _rule_mutant(
        "room_name = :room_base) AND \" + _PAIR_SQL",
        "room_name = :room_base) AND (\" + _PAIR_SQL + \" OR TRUE)\""))
    got = L._with_sm(case, _other_pair_cell)
    assert got[1] == (409, "series_ended_by_ban"), got


@pytest.mark.parametrize("cell,form", _RULE_CELLS)
def test_i_a_mutant_per_rule_its_cell_is_admitted(case, soft, monkeypatch, cell, form):
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")
    monkeypatch.setattr(main, "_pair_sitting_ended_by_ban", _rule_mutant(*_RULE_MUTANTS[cell]))
    got, before, after = L._with_sm(case, _rule_cell(cell, form))
    # admitted: the refusal of the fixed rule is gone
    assert got[0] == "admitted", (got, before, after)


def test_i_a_control_a_tournament_room_bound_to_a_live_series_is_admitted(case, soft, monkeypatch):
    """The pair has a series the void ended; the room is bound to the bracket
    match of a series the void did not end: admitted and recorded."""
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")
    got, before, after = L._with_sm(case, _rule_cell("tournament_live"))
    assert got[0] == "admitted" and after[0] == before[0] + 1, (got, before, after)


# --------------------------------------------------------- BAN-VOID-STAMP
# The void of a ban before the tournament part carries the START of the ban's transaction, and those rows are on
# record. What the pair made while that transaction waited for their identity keys was ended by it too, and
# carries a later stamp than the void. The void of today carries its own moment, which is behind both.

async def _as_the_bans_before(sm, sid, began, *later, today=False):
    """A 1v1 series that a ban ends carries the moment of its void now (clock_timestamp, the tournament part). The bans
    before that wrote the start of their own transaction, and their rows are on record: the cells below are theirs, so
    the stamp of `sid` goes back to `began`. `later`: stamps that the void of today is not before."""
    async with sm() as db:
        void = (await db.execute(text("SELECT invalidated_at FROM ranked_series WHERE id = :i"), {"i": sid})).scalar()
        assert void > began and all(void > x for x in later), (began, later, void)
        if not today:
            await db.execute(text("UPDATE ranked_series SET invalidated_at = :v WHERE id = :i"), {"v": began, "i": sid})
            await db.commit()


async def _made_while_the_ban_waited(sm, room_kind, today=False):
    """The ban's transaction begins; the pair's series is made and committed
    (for `queue` with its room, whose record the queue writes first; for
    `later_room` the pair queues once more and its room is issued on that
    series, after it); then the ban ends the series and commits. No lock is
    waited for here: the stamps
    depend only on which transaction began first, and they are asserted.
    Returns (a, b, pa, pb, room)."""
    a, b = L._sid(), L._sid()
    room = ("bs_room_" if room_kind == "private" else "ranked_") + uuid.uuid4().hex[:10]
    rs = uuid.uuid4()
    async with sm() as db:
        pa = await L._player(db, a, ranked_enabled=True)
        pb = await L._player(db, b, ranked_enabled=True)
        await db.commit()
    async with sm() as ban:
        began = (await ban.execute(text("SELECT NOW()"))).scalar()
        async with sm() as db:
            if room_kind == "queue":
                await db.execute(text(
                    "INSERT INTO issued_room_regions (room_name, region, issued_at, player1_id, player2_id)"
                    " VALUES (:r, 'eu', NOW(), :a, :b)"), {"r": room, "a": pa, "b": pb})
            # the ORM default of created_at is a clock reading of the moment
            made = (await db.execute(text("SELECT clock_timestamp()"))).scalar()
            await lh._insert(db, "ranked_series", {"id": rs, "player1_id": pa, "player2_id": pb,
                                                   "status": "active", "created_at": made})
            await db.commit()
        if room_kind == "later_room":
            async with sm() as db:
                found = await main._find_current_active_series(db, pa, pb, room_id=room)
                assert found is not None and found.id == rs, found
                await db.execute(text(
                    "INSERT INTO issued_room_regions (room_name, region, issued_at, player1_id, player2_id)"
                    " VALUES (:r, 'eu', NOW(), :a, :b)"), {"r": room, "a": pa, "b": pb})
                await db.commit()
        admin = await L._admin(ban)
        ans = await main._apply_ban_core(ban, admin_steam_id=admin, target_steam_id=b,
                                         reason="ban-sweep", duration_minutes=60)
        await ban.commit()
    assert ans["status"] == "banned", ans
    await _as_the_bans_before(sm, rs, began, made, today=today)
    async with sm() as db:
        why, void, made = (await db.execute(text(
            "SELECT invalidation_reason, invalidated_at, created_at FROM ranked_series WHERE id = :i"),
            {"i": rs})).one()
        issued = (await db.execute(text(
            "SELECT issued_at FROM issued_room_regions WHERE room_name = :r"), {"r": room})).scalar()
    assert why in main.BAN_VOID_REASONS, why
    if today:
        assert made < void and (issued is None or issued < void), (issued, made, void)
        return a, b, pa, pb, room
    assert void < made, (void, made)
    assert {"queue": lambda: void < issued <= made, "later_room": lambda: made < issued,
            "private": lambda: issued is None}[room_kind](), (void, issued, made)
    return a, b, pa, pb, room


_WAITED = (("queue", True), ("queue", False), ("private", True), ("later_room", True), ("later_room", False))


async def _waited_cell(sm, room_kind, ranked, newer=False, today=False):
    a, b, pa, pb, room = await _made_while_the_ban_waited(sm, room_kind, today)
    await _set_state(sm, b, "lifted")
    if newer:
        await _newer_series(sm, pa, pb)
    before = await _counts(sm, pa, pb)
    got = await _attempt(sm, _submit(a, b, _sent(room), ranked))
    return got, before, await _counts(sm, pa, pb)


@pytest.mark.parametrize("room_kind,ranked", _WAITED)
def test_i_a_a_sitting_made_while_the_ban_waited_is_ended_with_it(case, soft, monkeypatch, room_kind, ranked):
    """RED BEFORE: admitted, a ranked one in a series made for it."""
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")
    got, before, after = L._with_sm(case, lambda sm: _waited_cell(sm, room_kind, ranked))
    assert got == (409, "series_ended_by_ban") and after == before, (got, before, after)


@pytest.mark.parametrize("room_kind,ranked", _WAITED)
def test_i_a_the_stamp_of_today_ends_that_sitting_too(case, soft, monkeypatch, room_kind, ranked):
    """The same sitting under the void as the program writes it now, with nothing put back."""
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")
    got, before, after = L._with_sm(case, lambda sm: _waited_cell(sm, room_kind, ranked, today=True))
    assert got == (409, "series_ended_by_ban") and after == before, (got, before, after)


@pytest.mark.parametrize("room_kind,ranked", _WAITED)
def test_i_a_control_the_sitting_after_that_ban_is_admitted(case, soft, monkeypatch, room_kind, ranked):
    """CONTROL: the same pair with the same stamps, the ban lifted; a queue room
    issued now with its series, or a private room whose series is made now."""
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")

    async def body(sm):
        a, b, pa, pb, _old = await _made_while_the_ban_waited(sm, room_kind)
        await _set_state(sm, b, "lifted")
        if room_kind != "private":
            room = await _queue_sitting(sm, pa, pb)
        else:
            room = "bs_room_" + uuid.uuid4().hex[:10]
            await _newer_series(sm, pa, pb)
        before = await _counts(sm, pa, pb)
        got = await _attempt(sm, _submit(a, b, _sent(room), ranked))
        return got, before, await _counts(sm, pa, pb)

    got, before, after = L._with_sm(case, body)
    assert got[0] == "admitted" and after[0] == before[0] + 1, (got, before, after)


@pytest.mark.parametrize("ranked", (True, False))
def test_i_a_a_waiting_bans_queue_room_stays_ended_beside_a_new_sitting(case, soft, monkeypatch, ranked):
    """The pair has a newer series, so the room's own stamp alone refuses: it is
    after the void and not after the series that the ban ended."""
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")
    got, before, after = L._with_sm(case, lambda sm: _waited_cell(sm, "queue", ranked, newer=True))
    assert got == (409, "series_ended_by_ban") and after == before, (got, before, after)


@pytest.mark.parametrize("room_kind,ranked", _WAITED)
def test_i_a_mutant_the_bound_from_the_voids_stamp_alone_admits(case, soft, monkeypatch, room_kind, ranked):
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")
    monkeypatch.setattr(main, "_pair_sitting_ended_by_ban", _rule_mutant(
        "max(r[1], r[2]) for r in ended", "r[1] for r in ended"))
    got, before, after = L._with_sm(case, lambda sm: _waited_cell(sm, room_kind, ranked))
    assert got[0] == "admitted" and after[0] == before[0] + 1, (got, before, after)


async def _room_of_an_older_series(sm):
    """The plain order: a series of an hour ago, its queue room of five minutes
    ago, then the ban, the lift and a new series. The void's own stamp is the
    only one of the ended series after the room."""
    a, b = L._sid(), L._sid()
    room = "ranked_" + uuid.uuid4().hex[:10]
    async with sm() as db:
        pa = await L._player(db, a, ranked_enabled=True)
        pb = await L._player(db, b, ranked_enabled=True)
        old = (await db.execute(text("SELECT NOW() - INTERVAL '1 hour'"))).scalar()
        await lh._insert(db, "ranked_series", {"id": uuid.uuid4(), "player1_id": pa, "player2_id": pb,
                                               "status": "active", "created_at": old,
                                               "last_activity_at": old})
        await db.execute(text(
            "INSERT INTO issued_room_regions (room_name, region, issued_at, player1_id, player2_id)"
            " VALUES (:r, 'eu', NOW() - INTERVAL '5 minutes', :a, :b)"), {"r": room, "a": pa, "b": pb})
        await db.commit()
    await L._ban(sm, b)
    assert await _ended_series(sm, pa, pb) is not None
    await _set_state(sm, b, "lifted")
    await _newer_series(sm, pa, pb)   # without one the pair's own question refuses
    before = await _counts(sm, pa, pb)
    got = await _attempt(sm, _submit(a, b, _sent(room)))
    return got, before, await _counts(sm, pa, pb)


def test_i_a_control_the_voids_own_stamp_still_ends_an_older_series_room(case, soft, monkeypatch):
    """CONTROL: refused before this change too."""
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")
    got, before, after = L._with_sm(case, _room_of_an_older_series)
    assert got == (409, "series_ended_by_ban") and after == before, (got, before, after)


def test_i_a_mutant_the_bound_without_the_voids_stamp_admits(case, soft, monkeypatch):
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")
    monkeypatch.setattr(main, "_pair_sitting_ended_by_ban", _rule_mutant(
        "max(r[1], r[2]) for r in ended", "r[2] for r in ended"))
    got, before, after = L._with_sm(case, _room_of_an_older_series)
    assert got[0] == "admitted" and after[0] == before[0] + 1, (got, before, after)


# ------------------------------------------------- a room on a resumed series
# Issuance may resume an older series instead of making one. A room issued on it
# while the ban waited is later than every stamp of that series that can be
# trusted: a publication whose transaction began earlier sets last_activity_at
# back. What tells that the pair sat down again is a series made after the void.

async def _room_on_a_resumed_series(sm):
    """The pair has a series of ten minutes ago, which the queue resumes. In this
    order: the ban's transaction begins; a poll's transaction begins; a room is
    issued on that series and commits; the poll publishes the same series and
    commits, which sets last_activity_at back; the ban ends the series and
    commits. The ban is lifted. Returns (a, b, pa, pb, room)."""
    import types
    a, b = L._sid(), L._sid()
    room = "ranked_" + uuid.uuid4().hex[:10]
    rs = uuid.uuid4()
    async with sm() as db:
        pa = await L._player(db, a, ranked_enabled=True)
        pb = await L._player(db, b, ranked_enabled=True)
        old = (await db.execute(text("SELECT NOW() - INTERVAL '10 minutes'"))).scalar()
        await lh._insert(db, "ranked_series", {"id": rs, "player1_id": pa, "player2_id": pb,
                                               "status": "active", "created_at": old,
                                               "last_activity_at": old})
        await db.commit()
    sitting = types.SimpleNamespace(id=rs, player1_id=pa, player2_id=pb)
    async with sm() as ban:
        began = (await ban.execute(text("SELECT NOW()"))).scalar()
        async with sm() as poll:
            await poll.execute(text("SELECT NOW()"))
            async with sm() as db:
                found = await main._find_current_active_series(db, pa, pb, room_id=room)
                assert found is not None and found.id == rs, found
                await db.execute(text(
                    "INSERT INTO issued_room_regions (room_name, region, issued_at, player1_id, player2_id)"
                    " VALUES (:r, 'eu', NOW(), :a, :b)"), {"r": room, "a": pa, "b": pb})
                await main._publish_pair_sitting(db, sitting)
                await db.commit()
            await main._publish_pair_sitting(poll, sitting)
            await poll.commit()
        admin = await L._admin(ban)
        ans = await main._apply_ban_core(ban, admin_steam_id=admin, target_steam_id=b,
                                         reason="ban-sweep", duration_minutes=60)
        await ban.commit()
    assert ans["status"] == "banned", ans
    await _as_the_bans_before(sm, rs, began, old)
    async with sm() as db:
        why, void, made, active = (await db.execute(text(
            "SELECT invalidation_reason, invalidated_at, created_at, last_activity_at"
            " FROM ranked_series WHERE id = :i"), {"i": rs})).one()
        issued = (await db.execute(text(
            "SELECT issued_at FROM issued_room_regions WHERE room_name = :r"), {"r": room})).scalar()
    assert why in main.BAN_VOID_REASONS, why
    assert made < void < active < issued, (made, void, active, issued)
    await _set_state(sm, b, "lifted")
    return a, b, pa, pb, room


async def _resumed_cell(sm, ranked):
    a, b, pa, pb, room = await _room_on_a_resumed_series(sm)
    before = await _counts(sm, pa, pb)
    got = await _attempt(sm, _submit(a, b, _sent(room), ranked))
    return got, before, await _counts(sm, pa, pb)


@pytest.mark.parametrize("ranked", (True, False))
def test_i_a_a_room_issued_on_a_resumed_series_while_the_ban_waited_is_ended(case, soft, monkeypatch, ranked):
    """RED BEFORE: admitted, recorded in a series made for it."""
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")
    got, before, after = L._with_sm(case, lambda sm: _resumed_cell(sm, ranked))
    assert got == (409, "series_ended_by_ban") and after == before, (got, before, after)


@pytest.mark.parametrize("which", ("new_room", "old_room"))
@pytest.mark.parametrize("ranked", (True, False))
def test_i_a_control_the_queue_sitting_after_that_ban_is_admitted(case, soft, monkeypatch, ranked, which):
    """CONTROL: the pair queues again after the lift, and a game from the new
    room is recorded. old_room is what stays: once the new sitting stands, a
    late first report from the old room is admitted, as before this change."""
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")

    async def body(sm):
        a, b, pa, pb, old = await _room_on_a_resumed_series(sm)
        new = await _queue_sitting(sm, pa, pb)
        before = await _counts(sm, pa, pb)
        got = await _attempt(sm, _submit(a, b, _sent(new if which == "new_room" else old), ranked))
        return got, before, await _counts(sm, pa, pb)

    got, before, after = L._with_sm(case, body)
    assert got[0] == "admitted" and after[:2] == (before[0] + 1, before[1]), (got, before, after)


@pytest.mark.parametrize("ranked", (True, False))
def test_i_a_mutant_a_queue_room_without_the_newer_series_question_admits(case, soft, monkeypatch, ranked):
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")
    monkeypatch.setattr(main, "_pair_sitting_ended_by_ban", _rule_mutant(
        "issued <= max(stamps):\n            return True\n",
        "issued <= max(stamps):\n            return True\n        if issued is not None:\n            return False\n"))
    got, before, after = L._with_sm(case, lambda sm: _resumed_cell(sm, ranked))
    assert got[0] == "admitted" and after[0] == before[0] + 1, (got, before, after)


async def _asked(sm, pa, pb, room, ranked):
    """The rule itself, asked with the kind as given. The route asks a game from
    a ledger room a second time as ranked, so an answer of the route cannot tell
    what the rule says to a casual report."""
    async with sm() as db:
        return await main._pair_sitting_ended_by_ban(db, pa, pb, room, ranked)


@pytest.mark.parametrize("mutant", (False, True))
def test_i_a_the_rule_itself_ends_a_casual_game_of_a_ledger_room(case, soft, monkeypatch, mutant):
    """The room's record makes its game ranked, whatever kind the report names.
    A casual game of a room without a record stays with the recorded-game rule.
    MUTANT: without the line that takes the kind from the record, not ended."""
    if mutant:
        monkeypatch.setattr(main, "_pair_sitting_ended_by_ban", _rule_mutant(
            "ranked = ranked or issued is not None\n", "ranked = ranked\n"))

    async def body(sm):
        _a, _b, pa, pb, room = await _room_on_a_resumed_series(sm)
        return (await _asked(sm, pa, pb, _sent(room), False),
                await _asked(sm, pa, pb, _sent(room), True),
                await _asked(sm, pa, pb, _sent("bs_room_" + uuid.uuid4().hex[:8]), False))

    assert L._with_sm(case, body) == (not mutant, True, False)


async def _bracket_row_stamped_before_a_private_sitting(sm):
    """The ban's transaction begins; a bracket activation takes the stamp of its
    series and does not commit yet; preflight makes the pair's private series;
    the ban ends the private series and commits; the bracket row commits. It is
    later than the void and earlier than the series that the ban ended. The row
    is inserted where it commits: only its stamp counts here, and the stamps are
    asserted. The ban is lifted. Returns (a, b, pa, pb, room)."""
    a, b = L._sid(), L._sid()
    ended, bracket = uuid.uuid4(), uuid.uuid4()
    async with sm() as db:
        pa = await L._player(db, a, ranked_enabled=True)
        pb = await L._player(db, b, ranked_enabled=True)
        await db.commit()
    async with sm() as ban:
        began = (await ban.execute(text("SELECT NOW()"))).scalar()
        async with sm() as db:
            stamp = (await db.execute(text("SELECT clock_timestamp()"))).scalar()
        async with sm() as db:
            made = (await db.execute(text("SELECT clock_timestamp()"))).scalar()
            await lh._insert(db, "ranked_series", {"id": ended, "player1_id": pa, "player2_id": pb,
                                                   "status": "active", "is_private": True, "created_at": made})
            await db.commit()
        admin = await L._admin(ban)
        ans = await main._apply_ban_core(ban, admin_steam_id=admin, target_steam_id=b,
                                         reason="ban-sweep", duration_minutes=60)
        await ban.commit()
    assert ans["status"] == "banned", ans
    await _as_the_bans_before(sm, ended, began, stamp, made)
    async with sm() as db:
        await lh._insert(db, "ranked_series", {"id": bracket, "player1_id": pa, "player2_id": pb,
                                               "status": "active", "is_tournament": True, "created_at": stamp})
        await db.commit()
    async with sm() as db:
        why, void, made = (await db.execute(text(
            "SELECT invalidation_reason, invalidated_at, created_at FROM ranked_series WHERE id = :i"),
            {"i": ended})).one()
        other, stamp = (await db.execute(text(
            "SELECT invalidation_reason, created_at FROM ranked_series WHERE id = :i"), {"i": bracket})).one()
    assert why in main.BAN_VOID_REASONS and other is None, (why, other)
    assert void < stamp < made, (void, stamp, made)
    await _set_state(sm, b, "lifted")
    return a, b, pa, pb, "bs_room_" + uuid.uuid4().hex[:10]


def test_i_a_a_bracket_row_stamped_before_the_ended_private_series_is_no_newer_sitting(case, soft, monkeypatch):
    """Refused at a7376262 too: the bound holds the ended series' own stamp."""
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")

    async def body(sm):
        a, b, pa, pb, room = await _bracket_row_stamped_before_a_private_sitting(sm)
        before = await _counts(sm, pa, pb)
        got = await _attempt(sm, _submit(a, b, _sent(room)))
        return got, before, await _counts(sm, pa, pb)

    got, before, after = L._with_sm(case, body)
    assert got == (409, "series_ended_by_ban") and after == before, (got, before, after)


def test_i_a_mutant_the_ended_series_left_out_by_id_lets_that_private_game_through(case, soft, monkeypatch):
    """The void's stamp alone as the bound, with the ended series left out by
    their ids, takes the bracket row for a sitting after the ban."""
    monkeypatch.setattr(main, "_pair_sitting_ended_by_ban", _rule_mutant(
        "\" AND ((tournament_id IS NULL AND created_at > :v)\"\n"
        "        \" OR (tournament_id IS NOT NULL AND EXISTS (SELECT 1 FROM jsonb_each_text(sat_down_rooms) s WHERE s.key = ANY(CAST(:rooms AS text[])) AND CAST(s.value AS timestamptz) > :v))) LIMIT 1\"),\n"
        "        {\"a\": pid_a, \"b\": pid_b, \"v\": max(stamps),",
        "\" AND created_at > :v AND id <> ALL(CAST(:ids AS uuid[])) AND CAST(:rooms AS text[]) IS NOT NULL LIMIT 1\"),\n"
        "        {\"a\": pid_a, \"b\": pid_b, \"ids\": ids, \"v\": max(r[1] for r in ended if r[1] is not None),"))

    async def body(sm):
        _a, _b, pa, pb, room = await _bracket_row_stamped_before_a_private_sitting(sm)
        return await _asked(sm, pa, pb, _sent(room), True)

    assert L._with_sm(case, body) is False


async def _late_game_of_a_series_completed_while_the_ban_waited(sm):
    """The pair has an ordinary series and an open bracket series, both from
    before the ban. The ban's transaction begins; a queue room is issued on the
    ordinary series; that series completes, with one game's report still on its
    way; the ban ends the bracket series alone. The ban is lifted. Returns
    (a, b, pa, pb, room)."""
    a, b = L._sid(), L._sid()
    room = "ranked_" + uuid.uuid4().hex[:10]
    ordinary, bracket = uuid.uuid4(), uuid.uuid4()
    async with sm() as db:
        pa = await L._player(db, a, ranked_enabled=True)
        pb = await L._player(db, b, ranked_enabled=True)
        old = (await db.execute(text("SELECT NOW() - INTERVAL '10 minutes'"))).scalar()
        await lh._insert(db, "ranked_series", {"id": ordinary, "player1_id": pa, "player2_id": pb,
                                               "status": "active", "p1_series_wins": 1, "created_at": old})
        await lh._insert(db, "ranked_series", {"id": bracket, "player1_id": pa, "player2_id": pb,
                                               "status": "active", "is_tournament": True, "created_at": old})
        await db.commit()
    async with sm() as ban:
        began = (await ban.execute(text("SELECT NOW()"))).scalar()
        async with sm() as db:
            await db.execute(text(
                "INSERT INTO issued_room_regions (room_name, region, issued_at, player1_id, player2_id)"
                " VALUES (:r, 'eu', NOW(), :a, :b)"), {"r": room, "a": pa, "b": pb})
            await db.commit()
        async with sm() as db:
            await db.execute(text(
                "UPDATE ranked_series SET status = 'completed', p1_series_wins = 2, winner_id = :a,"
                " completed_at = NOW() WHERE id = :i"), {"a": pa, "i": ordinary})
            await db.commit()
        admin = await L._admin(ban)
        ans = await main._apply_ban_core(ban, admin_steam_id=admin, target_steam_id=b,
                                         reason="ban-sweep", duration_minutes=60)
        await ban.commit()
    assert ans["status"] == "banned", ans
    await _as_the_bans_before(sm, bracket, began, old)
    async with sm() as db:
        why, void = (await db.execute(text(
            "SELECT invalidation_reason, invalidated_at FROM ranked_series WHERE id = :i"), {"i": bracket})).one()
        state, other = (await db.execute(text(
            "SELECT status, invalidation_reason FROM ranked_series WHERE id = :i"), {"i": ordinary})).one()
        issued = (await db.execute(text(
            "SELECT issued_at FROM issued_room_regions WHERE room_name = :r"), {"r": room})).scalar()
    assert why in main.BAN_VOID_REASONS and (state, other) == ("completed", None), (why, state, other)
    assert old < void < issued, (old, void, issued)
    await _set_state(sm, b, "lifted")
    return a, b, pa, pb, room


def test_i_a_a_late_game_of_a_series_completed_while_the_ban_waited_is_refused_as_on_the_live_server(
        case, soft, monkeypatch):
    """KNOWN AND KEPT, not an oversight: this game belongs to a series that the
    ban did not end. No record says on which series a room was issued, so the
    pair's own question answers: no series was made after the ban. The server at
    8b20bd3c refuses the same ranked report: it does not find the room's record
    under the id a client sends, and asks that same question."""
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")

    async def body(sm):
        a, b, pa, pb, room = await _late_game_of_a_series_completed_while_the_ban_waited(sm)
        before = await _counts(sm, pa, pb)
        got = await _attempt(sm, _submit(a, b, _sent(room)))
        return got, before, await _counts(sm, pa, pb)

    got, before, after = L._with_sm(case, body)
    assert got == (409, "series_ended_by_ban") and after == before, (got, before, after)

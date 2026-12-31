"""The ask after a tournament match that neither player played
(TOUR-NOSHOW-ASK, phase 1: the server and the bot).

When a match reaches its deadline unplayed by both players and its tournament's
noshow_policy is 'ask', the match goes to status 'noshow_ask' instead of being
decided at once. Both players are asked in Discord who goes on, an organizer can
choose, and when nobody does, the player who did more for the match goes on.

A match with a start time whose two players are there and which does not begin
(one of them cannot get into the room) is asked about in a short form. That needs
no policy: noshow_policy is not read for it.

THE STATES of an ask (tournament_noshow_asks.state):
  asking      both players are asked; answers are accepted
  organizer   the answers differ or one is missing; an organizer may choose
  decided     advance_asks wrote the match's result
  superseded  the match left 'noshow_ask' another way (it was played)
Two lengths, in ask_minutes: LONG_MINUTES for a tournament without a start time
(24 h asking, then 24 h organizer), SHORT_MINUTES for one with a start time
(10 minutes asking, an organizer may choose during them, no second stage and no
hold: it is never in the state 'organizer', and the bracket goes on at its end).

A BAN COUNTS WHEN A STAGE'S TIME IS OVER (Sid, 22 Dec 2026: "banned when the
deadline goes off"), and at no other moment: a ban that ends before it costs
nothing, one that begins after it neither, and what a person says (the
opponent's concession, an organizer's choice, two equal answers) comes first. A
banned player it sends on is asked again at the deadline of his next match. A
REMOVED account is out at once. Out means what the overdue sweep writes:
disqualified, no no-show. The short form has no deadline of its own: it opened
because the match's deadline had passed with both players allowed to play, so a
ban given during it puts nobody out of the tournament. But no game of the pair is
taken while it runs, so the other one goes on at the next tick, by the sweep's own
rule (tournaments._one_banned_since); who is banned loses this match only.

THE FORFEIT BUTTON during the short form is that player's concession of this
match, as in a ready match (forfeit_match records it): no mark, no miss.

A PLAYED RESULT STANDS. The pair can play while the ask is open (DESIGN 12 Q8,
default): main.py's report path takes this status like 'ready', the advance hook
completes the match, and _step closes the ask as superseded.

ONE WRITER. Only _write_result below writes a result, and only advance_asks
(the tick) reaches it. The routes write evidence, or pull due_at to now.

LOCK ORDER, in every transaction of this file:
  1. the callers' identity keys, shared (main._ban_lock_and_gate); routes only
  2. the match's action key (tournaments._acquire_tournament_match_action_lock);
     routes only
  3. the tournament_matches row, FOR UPDATE (the mode the match report and the
     overdue sweep take, so the advance hook never raises a weaker lock)
  4. the tournament_noshow_asks row, FOR NO KEY UPDATE
  5. advance_asks alone, when it writes a result: the tournament_signups row
     of a seat it marks, the player_tournament_penalty row, the bets of the
     series and the bettors' players rows in id order (main._refund_series_bets),
     a GF_RESET row, tournament_notices rows. This is the order of the overdue
     sweep's single forfeit.
noshow_delivery takes 4 alone. Nothing takes 3 while it holds 4.

This module is imported late by tournaments.py; it reaches main's helpers by
late imports inside its functions, as match_hold.py does.
"""
import json
import time
import uuid
from datetime import datetime, timedelta
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Path
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

import tournaments as _t
from database import get_db
from models import Tournament, TournamentMatch, TournamentNoshowAsk, TournamentSignup
from read_gate import ReadGateRoute


def _refused_body(body: bytes) -> bool:
    """A body was sent and it is no JSON, which the framework does not say at a route
    that declares none; or an object in it gives one key two values, of which the
    framework's reader keeps the last one and says nothing."""
    twice = []

    def pairs(items):
        if len(dict(items)) < len(items):
            twice.append(True)
        return dict(items)
    try:
        json.loads(body, object_pairs_hook=pairs)
    except (ValueError, RecursionError):
        return bool(body)       # b"": none was sent, which the declared fields judge
    return bool(twice)


class BotRoute(ReadGateRoute):
    """A route that only the bot calls. A request that its declared fields refuse, or
    whose body _refused_body refuses, is answered 422 with one sentence: the first
    refused field, and nothing of what was sent. The answer is built without the
    refused value, so that it can be written out whatever the request's body held
    and whatever content type the request named."""

    def get_route_handler(self):
        inner = super().get_route_handler()

        async def handler(request):
            field = "body"
            if not _refused_body(await request.body()):
                try:
                    return await inner(request)
                except RequestValidationError as exc:
                    loc = exc.errors()[0]["loc"]
                    field = loc[-1] if len(loc) > 1 and isinstance(loc[-1], str) else loc[0]
            raise HTTPException(status_code=422, detail=f"{field} is missing or not valid")
        return handler

router = APIRouter(prefix="/api/v1/internal/tournaments/noshow-asks", tags=["Internal"],
                   route_class=BotRoute)

MATCH_STATUS = "noshow_ask"
OPEN_STATES = ("asking", "organizer")
LONG_MINUTES = 1440             # no start time: 24 h asking, then 24 h organizer
SHORT_MINUTES = 10              # a start time: 10 minutes, no second stage
SHORT_WAIT_MINUTES = 10         # ... and it opens this long after ready_deadline_at
FIGHT_FRESH_MINUTES = 5         # a fight in the room seen within this long is running
HOLD_MINUTES = 1440             # held for a casual game: the organizers are asked again once a day
READY_EQUAL_SECONDS = 30 * 60   # two ready-up times closer than this are equal
STAKE_SAID_SECONDS = 3600       # a stake that cannot go back is named to the log once an hour, not every tick
_stake_said: dict = {}          # match id -> when it was named last (time.monotonic), in this process
_CHECKIN_RANK = {"contacted_no_response": 3, "yes_playing": 2, "not_yet": 1}
# The completion notice's cause word: which form, then how it was decided. In the
# short form both players were there, so its word does not call anyone absent. A
# concession has the sweep's own two words (_write_result).
_CAUSE = {"agreed": "agreed", "organizer": "organizer", "effort": "effort", "ban": "ban", "series_lead": "lead"}


def status_for_players(status: str, state: Optional[str], short: Optional[bool]) -> str:
    """The match's status as its own two players read it. While a short ask is
    being answered it is 'ready': client v1.41.0 offers the match's room, and
    connects to it, only for that word. Everyone else, and every decision of
    this server, reads the stored status."""
    return "ready" if status == MATCH_STATUS and state == "asking" and short else status


# ── The entry ─────────────────────────────────────────────────────────────

async def _kind_and_policy(db: AsyncSession, tournament_id):
    """(kind, noshow_policy) in one statement, or None when it cannot be read.
    The caller then leaves the match for the next tick: a failed read is
    neither rule."""
    try:
        async with db.begin_nested():
            row = (await db.execute(text(
                "SELECT kind, noshow_policy FROM tournaments WHERE id = CAST(:tid AS uuid)"),
                {"tid": str(tournament_id)})).first()
        return None if row is None else (row.kind, row.noshow_policy)
    except Exception as ex:
        print(f"[TOURNAMENT] NOSHOW-ASK policy of tournament {tournament_id} unreadable; "
              f"read again next tick: {ex}")
        return None


async def enter_after_deadline(db: AsyncSession, m: TournamentMatch, p1, p2) -> bool:
    """Called by the overdue sweep where a mutual no-show would be decided by
    the tiebreak, under the match's row lock. True: the match is this module's
    (the ask is open, or the match waits for the next tick) and the caller
    writes nothing. False: today's rule decides it. DESIGN 12 Q3: a pair whose
    games were both open at the deadline comes here too. Q6: which tournament
    asks is its own noshow_policy."""
    mid = m.id
    got = await _kind_and_policy(db, m.tournament_id)
    if got is None:
        return True
    if got != ("async", "ask"):
        return False
    return await _open(db, m, p1, p2, LONG_MINUTES, mid)


async def enter_both_ready(db: AsyncSession, m: TournamentMatch, p1, p2, now: datetime) -> None:
    """Called by the overdue sweep for a pair that is ready at a match with a
    start time and does not go on playing (one of them cannot get into the
    room), under the match's row lock. Opens the short form when
    ready_deadline_at is at least SHORT_WAIT_MINUTES ago. A fight that runs in the
    match's room, or a game of the series in the last 45 minutes, never gets here:
    the sweep returns for both. An older one keeps nothing closed: at 1-0 with one
    who cannot get back in, the match would wait for ever too.
    noshow_policy is not read: it is the rule for a match to which nobody came,
    and the bracket of a tournament with a start time waits for this one. The
    kind is read here again: the caller takes an unreadable one for a start
    time."""
    mid = m.id
    if m.ready_deadline_at is None or m.ready_deadline_at + timedelta(minutes=SHORT_WAIT_MINUTES) > now:
        return
    if await _t._match_kind(db, m) != "sync":
        return
    await _open(db, m, p1, p2, SHORT_MINUTES, mid)


async def enter_fallen_silent(db: AsyncSession, m: TournamentMatch, p1, p2) -> bool:
    """Called by the overdue sweep when the game of one seat, or of both, is not
    open now, under the match's row lock. When each of the two was there as
    ready_deadline_at of a match with a start time went off, or came later, who is
    silent can be restarting his game to get into the room, which takes longer than
    READY_STALE_SECONDS: the short form opens at once. The two need not have been
    there at one time: it is a question, and it puts nobody out. "There as the
    deadline went off" is the sweep's own test at that moment (_seat_is_there): a
    last beat no older than READY_STALE_SECONDS then, not one behind the deadline.
    True: the caller writes nothing. False (no start time, one was not there at
    the deadline nor later, or this match was asked before): the sweep decides, as
    before."""
    mid = m.id
    if not all(_t._seat_is_there(p, m.ready_deadline_at) for p in (p1, p2)):
        return False
    kind = await _t._match_kind(db, m)
    if kind != "sync":
        return kind is None         # unreadable is neither: again next tick
    return await _open(db, m, p1, p2, SHORT_MINUTES, mid)


async def _fight_running(db: AsyncSession, m: TournamentMatch) -> bool:
    """The spectator registry shows a fight in this match's room: a row that is
    not ended and was stamped just now by a battle attest that names both seats.
    Two callers: the overdue sweep, once, behind the bans and before anything else
    that ends a ready match, and the short ask's step."""
    room = m.photon_room_name or "sct-" + str(m.id).replace("-", "")[:12]
    return (await db.execute(text(
        "SELECT 1 FROM spectate_games WHERE room_name = CAST(:room AS text) AND ended_at IS NULL"
        "   AND last_battle_at > clock_timestamp() - make_interval(mins => CAST(:mins AS int)) LIMIT 1"),
        {"room": room, "mins": FIGHT_FRESH_MINUTES})).first() is not None


async def _open(db: AsyncSession, m: TournamentMatch, p1, p2, minutes: int, mid) -> bool:
    """Write the ask and set the match to 'noshow_ask'. Nothing else of the
    match changes: no winner, no end, no flag, no penalty. A failure leaves the
    match as it was for the next tick (True); a match whose earlier ask is
    already closed is not asked twice (False: today's rule)."""
    try:
        async with db.begin_nested():
            entered = await _clock(db)
            until = entered + timedelta(minutes=minutes)
            made = (await db.execute(
                pg_insert(TournamentNoshowAsk).values(
                    id=uuid.uuid4(), match_id=m.id, tournament_id=m.tournament_id,
                    p1_signup_id=m.p1_signup_id, p2_signup_id=m.p2_signup_id,
                    state="asking", ask_minutes=minutes,
                    entered_at=entered, ask_until=until, due_at=until,
                    **await _snapshot(db, m, p1, p2, entered))
                .on_conflict_do_nothing(index_elements=[TournamentNoshowAsk.match_id])
                .returning(TournamentNoshowAsk.id))).scalar_one_or_none()
            if made is None:
                state = (await db.execute(select(TournamentNoshowAsk.state).where(
                    TournamentNoshowAsk.match_id == m.id))).scalar_one()
                if state not in OPEN_STATES:
                    print(f"[TOURNAMENT] NOSHOW-ASK match {mid} was asked before ({state}); not asked again")
                    return False
            m.status = MATCH_STATUS
            await db.flush()
        print(f"[TOURNAMENT] NOSHOW-ASK opened match {mid}"
              f"{' policy=ask' if minutes == LONG_MINUTES else ''} minutes={minutes}")
        return True
    except Exception as ex:
        print(f"[TOURNAMENT] NOSHOW-ASK match {mid} could not be opened; again next tick: {ex}")
        return True


async def _clock(db: AsyncSession) -> datetime:
    return (await db.execute(select(func.clock_timestamp()))).scalar_one()


async def _score(db: AsyncSession, m: TournamentMatch, p1) -> tuple:
    """(p1's wins, p2's wins) of the match's series, (0, 0) without a valid one."""
    if m.series_id is None:
        return 0, 0
    row = (await db.execute(text(
        "SELECT player1_id, p1_series_wins, p2_series_wins FROM ranked_series"
        " WHERE id = CAST(:sid AS uuid) AND invalidated_at IS NULL"), {"sid": str(m.series_id)})).first()
    if row is None:
        return 0, 0
    a, b = int(row.p1_series_wins or 0), int(row.p2_series_wins or 0)
    return (a, b) if row.player1_id == p1.player_id else (b, a)


async def _snapshot(db: AsyncSession, m: TournamentMatch, p1, p2, entered: datetime) -> dict:
    """What each seat did for this match, at the moment the ask opens."""
    def ready(p):
        return p.ready_at if (p.ready_at is not None and m.started_at is not None
                              and m.started_at <= p.ready_at <= entered) else None
    pids = {"a": str(p1.player_id), "b": str(p2.player_id)}
    checkins = {str(r.player_id): r for r in (await db.execute(text(
        "SELECT player_id, answer, answered_at FROM tournament_match_checkins"
        " WHERE match_id = CAST(:mid AS uuid) AND player_id IN (CAST(:a AS uuid), CAST(:b AS uuid))"),
        {"mid": str(m.id), **pids})).all()}
    extended = {str(r.player_id): r.extended_at for r in (await db.execute(text(
        "SELECT player_id, extended_at FROM tournament_deadline_extensions"
        " WHERE tournament_id = CAST(:tid AS uuid)"
        "   AND ((player_id = CAST(:a AS uuid) AND opponent_player_id = CAST(:b AS uuid))"
        "     OR (player_id = CAST(:b AS uuid) AND opponent_player_id = CAST(:a AS uuid)))"),
        {"tid": str(m.tournament_id), **pids})).all()}
    games = 0
    if m.series_id is not None:
        games = (await db.execute(text(
            "SELECT count(*) FROM matches WHERE series_id = CAST(:sid AS uuid) AND invalidated_at IS NULL"),
            {"sid": str(m.series_id)})).scalar_one()
    w1, w2 = await _score(db, m, p1)
    out = {"games_played": int(games), "p1_series_wins": w1, "p2_series_wins": w2}
    for seat, p in (("p1", p1), ("p2", p2)):
        c = checkins.get(str(p.player_id))
        out[f"{seat}_last_ready_at"] = ready(p)
        out[f"{seat}_checkin_answer"] = c.answer if c else None
        out[f"{seat}_checkin_at"] = c.answered_at if c else None
        out[f"{seat}_extension_at"] = extended.get(str(p.player_id))
    return out


async def _casual_games(db: AsyncSession, m: TournamentMatch, ask: TournamentNoshowAsk, p1, p2) -> int:
    """Games of this pair recorded as casual inside the match's window: from its
    start to its deadline, or to the opening of the ask where that is later (a
    match with a start time stays open until then). Read each time, not kept in
    the ask: a report can arrive late."""
    if m.started_at is None:
        return 0
    end = max(x for x in (m.deadline_at or m.ready_deadline_at, ask.entered_at) if x is not None)
    return int((await db.execute(text(
        "SELECT count(*) FROM matches g WHERE g.is_ranked IS FALSE AND g.invalidated_at IS NULL"
        "   AND ((g.player1_id = CAST(:a AS uuid) AND g.player2_id = CAST(:b AS uuid))"
        "     OR (g.player1_id = CAST(:b AS uuid) AND g.player2_id = CAST(:a AS uuid)))"
        "   AND g.ended_at >= CAST(:since AS timestamptz) AND g.ended_at <= CAST(:until AS timestamptz)"),
        {"a": str(p1.player_id), "b": str(p2.player_id), "since": m.started_at, "until": end})).scalar_one())


# ── The decision by effort ────────────────────────────────────────────────

def effort_seat(ask, s1, s2) -> tuple:
    """(1 or 2, the key that decided). The first key that tells the two seats
    apart decides; no key reads an id. s1 and s2 are the seats' signups.
    DESIGN 12 Q1 (keys 1 and 2) and Q2 (keys 4a, 4b, 4c), both at their
    defaults."""
    # 1. The later ready-up; two of them less than 30 minutes apart are equal
    #    (a distance between the two times, never a step of the clock).
    a, b = ask.p1_last_ready_at, ask.p2_last_ready_at
    if (a is None) != (b is None):
        return (1 if b is None else 2), "ready_up"
    if a is not None and abs((a - b).total_seconds()) >= READY_EQUAL_SECONDS:
        return (1 if a > b else 2), "ready_up"
    # 2. The kind of the check-in answer, then the later answer.
    ra, rb = _CHECKIN_RANK.get(ask.p1_checkin_answer, 0), _CHECKIN_RANK.get(ask.p2_checkin_answer, 0)
    if ra != rb:
        return (1 if ra > rb else 2), "checkin"
    if ra and ask.p1_checkin_at != ask.p2_checkin_at:
        return (1 if ask.p1_checkin_at > ask.p2_checkin_at else 2), "checkin"
    # 3. A seat that asked for more time.
    if (ask.p1_extension_at is None) != (ask.p2_extension_at is None):
        return (1 if ask.p2_extension_at is None else 2), "extension"
    return answer_seat(ask, s1, s2)


def answer_seat(ask, s1, s2) -> tuple:
    """Keys 4a to 4c of effort_seat, and the short form's whole list: both
    players were there to the last second, so keys 1 to 3 would tell them apart
    by chance."""
    # 4a. A lone answer to the ask stands as given. One that names the opponent
    #     has decided before: _by_record, _given_way.
    if (ask.p1_choice_signup_id is None) != (ask.p2_choice_signup_id is None):
        choice = ask.p1_choice_signup_id or ask.p2_choice_signup_id
        return (1 if choice == ask.p1_signup_id else 2), "lone_answer"
    # 4b. The lower share of missed tournaments at signup.
    if s1.penalty_at_signup != s2.penalty_at_signup:
        return (1 if s1.penalty_at_signup < s2.penalty_at_signup else 2), "missed_share"
    # 4c. The earlier signup; signed up in the same microsecond, the upper seat
    #     of the bracket.
    return (2 if s2.signed_up_at < s1.signed_up_at else 1), "signed_up"


# ── The tick's step ───────────────────────────────────────────────────────

async def advance_asks(db: AsyncSession, tournament_id) -> None:
    """Move every open ask of a running tournament one step; the sole caller of
    _write_result. Every open ask is looked at on each tick, not only one whose
    due_at has come: a concession, a removed account and a played result end an
    ask at once. One match per
    transaction (lesson 204). A step that fails is undone to its savepoint and
    tried again next tick; it does not keep the tournament's tick from going on.
    So it is too when a stake on the match's series cannot go back
    (main.StakeRefundRefused): the ask stays open with every bet, and an operator
    is asked for in the overdue sweep's own words."""
    from main import StakeRefundRefused
    rows = (await db.execute(select(
        TournamentNoshowAsk.id, TournamentNoshowAsk.match_id, TournamentMatch.series_id,
    ).join(TournamentMatch, TournamentMatch.id == TournamentNoshowAsk.match_id).where(and_(
        TournamentNoshowAsk.tournament_id == tournament_id,
        TournamentNoshowAsk.state.in_(OPEN_STATES),
    )).order_by(TournamentNoshowAsk.due_at))).all()
    await db.commit()
    for ask_id, match_id, series_id in rows:
        closed = False
        try:
            async with db.begin_nested():
                await _step(db, ask_id, match_id)
                await db.flush()
                ask = await db.get(TournamentNoshowAsk, ask_id)
            closed = ask is None or ask.state not in OPEN_STATES
        except StakeRefundRefused:
            # Not the exception's own text: it names the account.
            said = _stake_said.get(match_id)
            if said is None or time.monotonic() - said >= STAKE_SAID_SECONDS:
                _stake_said[match_id] = time.monotonic()
                print(f"[TOURNAMENT] match {match_id}: a bet on series {series_id} could not go back, "
                      f"the match stays open; needs an operator")
        except Exception as ex:
            print(f"[TOURNAMENT] NOSHOW-ASK step of match {match_id} failed; again next tick: "
                  f"{type(ex).__name__}: {ex}")
        await db.commit()
        if closed:   # and stored: behind a look that decided nothing the stake can be there still
            _stake_said.pop(match_id, None)


async def _locked(db: AsyncSession, ask_id, match_id):
    """(match, ask), both locked in this file's order and read again."""
    m = (await db.execute(select(TournamentMatch).where(TournamentMatch.id == match_id)
                          .with_for_update().execution_options(populate_existing=True))).scalar_one_or_none()
    return m, await _locked_ask(db, ask_id)


async def _locked_ask(db: AsyncSession, ask_id):
    """The ask's row, FOR NO KEY UPDATE. The caller holds the match's row."""
    return (await db.execute(select(TournamentNoshowAsk).where(TournamentNoshowAsk.id == ask_id)
                             .with_for_update(key_share=True)
                             .execution_options(populate_existing=True))).scalar_one_or_none()


async def _step(db: AsyncSession, ask_id, match_id) -> None:
    m, ask = await _locked(db, ask_id, match_id)
    if m is None or ask is None or ask.state not in OPEN_STATES:
        return
    if m.status != MATCH_STATUS:
        ask.state = "superseded"
        print(f"[TOURNAMENT] NOSHOW-ASK match {match_id} is {m.status}: the ask is closed without a decision")
        return
    if await _t._decided_series_takes_precedence(db, m):
        print(f"[TOURNAMENT] SWEEP SKIP match {match_id}: decided series {m.series_id} present but "
              f"unadvanced (crashed hook?), ask left alone; admin follow-up if it stays")
        return
    # A game that ended just now holds the timers, as in the overdue sweep. The
    # long form waits with everything, two equal answers too; the short form
    # waits only for a running fight (below) and at the end of its own time.
    short = ask.ask_minutes != LONG_MINUTES
    in_play = await _t._game_just_ended(db, m)
    if in_play and not short:
        return
    seats = {s.id: s for s in (await db.execute(select(TournamentSignup).where(
        TournamentSignup.id.in_((ask.p1_signup_id, ask.p2_signup_id)))
        .execution_options(populate_existing=True))).scalars().all()}
    p1, p2 = seats[ask.p1_signup_id], seats[ask.p2_signup_id]
    await _t._assert_tournament_service_policy(db, player_ids=[p1.player_id, p2.player_id])
    # The keys come before the reading: a stage that its moment finds over has every ban
    # that was in force at its end in it. Clock, beats and bans are of that one moment, and
    # it is the end that _write_result writes.
    if await _t._a_ban_is_being_written(db, p1, p2):
        return
    seen = await _t._evidence(db, p1, p2, _t._ban_moment(m) if short else ask.due_at)
    now = seen.at
    over = ask.due_at <= now
    word1, word2 = seen.word(p1), seen.word(p2)
    if short and not (word1 or word2):
        word1, word2 = _t._one_banned_since(seen, p1, p2)
    later = "later" in (word1, word2)
    # The short form: the two may have got into the room after all. While they
    # fight nothing is decided, whoever answered, chose or gave up: their report
    # would be refused. So it is anyway with one of them banned since.
    if short and not later and await _fight_running(db, m):
        return

    said = await _t._match_checkin_answers(db, m, [p1.player_id, p2.player_id])
    if said is None:
        return   # unreadable is not "no concession": again next tick
    gave_up1, gave_up2 = (said.get(p.player_id) == "self_forfeit" for p in (p1, p2))
    choice = ask.organizer_choice_signup_id
    if choice is None and ask.p1_choice_signup_id == ask.p2_choice_signup_id:
        choice = ask.p1_choice_signup_id

    def is_out(word, gave_up, other_gave_up) -> bool:
        """As the overdue sweep has it: a removed account at once; a ban when it was
        in force as the stage's time ran out, unless a person decided: an organizer,
        both players, or the opponent alone by a concession. A ban given since the
        match's deadline ("later", the short form) at once, unless a person decided,
        himself by his own concession too."""
        if word == "later":
            return choice is None and gave_up == other_gave_up
        return word == "removed" or (word == "banned" and over and choice is None
                                     and (gave_up or not other_gave_up))
    out = (is_out(word1, gave_up1, gave_up2), is_out(word2, gave_up2, gave_up1))

    # The first that applies decides: who is out; a concession; the organizer's
    # choice, then two equal answers; then, when the stage's time is over and no
    # game ended just now, the timers' own steps (DESIGN 5.1).
    if any(out):
        seat = (await _by_record(db, m, ask, p1, p2))[0] if all(out) else 2 if out[0] else 1
        return await _write_result(db, m, ask, p1, p2, seat, "ban", seen, both=all(out), later=later)
    if gave_up1 or gave_up2:
        both = gave_up1 and gave_up2
        seat = (await _by_record(db, m, ask, p1, p2))[0] if both else 2 if gave_up1 else 1
        return await _write_result(db, m, ask, p1, p2, seat, "conceded", seen, both=both)
    if choice is not None:
        return await _write_result(db, m, ask, p1, p2, 1 if choice == p1.id else 2,
                                   "organizer" if ask.organizer_choice_signup_id is not None else "agreed", seen)
    if not over or in_play:
        return
    if ask.state == "asking" and not short:
        _to_organizers(ask, now, LONG_MINUTES)
        return
    casual = 0 if short else await _casual_games(db, m, ask, p1, p2)
    if casual:
        _to_organizers(ask, now, HOLD_MINUTES)
        print(f"[TOURNAMENT] NOSHOW-ASK match {match_id} HELD: {casual} casual game(s) of the pair in "
              f"the match's window; nobody goes on until the players agree or an organizer chooses")
        return
    alone = _alone_there(ask, p1, p2, now) if short else None
    seat, how = (alone, "effort") if alone else await _by_record(db, m, ask, p1, p2)
    await _write_result(db, m, ask, p1, p2, seat, how, seen)


def _alone_there(ask, p1, p2, now: datetime) -> Optional[int]:
    """The seat that is there as the ask closes (`now`) while the other is not, by
    the overdue sweep's own test (_seat_is_there): its last ready beat is no older
    than READY_STALE_SECONDS. One beat early in the ask is no effort beside
    waiting to its end, and an answer in Discord is no beat. A player whose game
    has been closed for that long, a crash too, is not there: he loses this match
    to the one who is, without a mark and without a miss. None when both are
    there, or neither, or when the one who is there alone answered, and named the
    other: then _by_record takes him at his word. When each named the other there
    is no such word, and who is there goes on. In the short form this comes before
    the lead and all behind it: who is gone does not go on over who is there."""
    there1, there2 = _t._seat_is_there(p1, now), _t._seat_is_there(p2, now)
    if there1 == there2:
        return None
    if _given_way(ask) == (2 if there1 else 1):
        return None
    return 1 if there1 else 2


def _given_way(ask) -> Optional[int]:
    """The seat that goes on by the other player's own word: exactly one of the
    two answered, and named the opponent. None otherwise, also when each of them
    named the other. A lone "I go through" is no such word: it keeps its place
    behind the lead and the effort (answer_seat, key 4a)."""
    a, b = ask.p1_choice_signup_id, ask.p2_choice_signup_id
    if b is None and a == ask.p2_signup_id:
        return 2
    if a is None and b == ask.p1_signup_id:
        return 1
    return None


async def _by_record(db: AsyncSession, m: TournamentMatch, ask: TournamentNoshowAsk, p1, p2) -> tuple:
    """(seat, how) by what is on record: a lone answer that names the opponent,
    else who leads the series, else the effort. That answer comes first in both
    forms, so no lead and no key behind it sends a player on against his own word."""
    given = _given_way(ask)
    if given is not None:
        print(f"[TOURNAMENT] NOSHOW-ASK match {m.id}: effort key own_word")
        return given, "effort"
    w1, w2 = await _score(db, m, p1)
    if w1 != w2:
        return (1 if w1 > w2 else 2), "series_lead"
    seat, key = (effort_seat if ask.ask_minutes == LONG_MINUTES else answer_seat)(ask, p1, p2)
    print(f"[TOURNAMENT] NOSHOW-ASK match {m.id}: effort key {key}")
    return seat, "effort"


async def short_ask_open(db: AsyncSession, match_id) -> bool:
    """The match's short ask is open: forfeit_match takes a concession then. The
    caller holds the match's row, which every writer of the state takes first."""
    A = TournamentNoshowAsk
    return (await db.execute(select(A.id).where(
        A.match_id == match_id, A.state.in_(OPEN_STATES), A.ask_minutes != LONG_MINUTES))).first() is not None


def _to_organizers(ask: TournamentNoshowAsk, now: datetime, minutes: int) -> None:
    """The organizers' stage, with its own end, and a post about it."""
    ask.state = "organizer"
    ask.organizer_until = ask.due_at = now + timedelta(minutes=minutes)
    ask.org_event_rev = int(ask.org_event_rev) + 1


async def _write_result(db: AsyncSession, m: TournamentMatch, ask: TournamentNoshowAsk,
                        p1, p2, seat: int, how: str, seen, both: bool = False, later: bool = False) -> None:
    """THE ONE TERMINAL WRITER of an ask, in the overdue sweep's own forms. A
    single forfeit. In the long form the seat that does not go on carries the
    no-show mark only when its question was delivered, it is away now, by the
    sweep's own test (_seat_is_there), did not answer the ask, and is not kept
    away by a ban that the ask did not count (_away_by_a_later_ban: it began after
    the stage's end, or a person decided). In the short form both were there. A seat that is not marked
    loses this match only and no miss is counted (ruled 2026-12-22). A concession comes only in the short form. A seat out by a ban
    is disqualified in both forms, which is no no-show; not by one given after the
    match's deadline (`later`): that seat loses this match only. `both`: both
    conceded or both are out, a double forfeit whose winner is the bookkeeping
    carrier. `seen`: the reading that decided (tournaments._evidence); its moment
    is the end, and who is away or banned is asked of it, never of a later clock."""
    if await _t._decided_series_takes_precedence(db, m):
        print(f"[TOURNAMENT] SWEEP SKIP match {m.id}: a decided series arrived during the ask's decision")
        return
    winner, loser = (p1, p2) if seat == 1 else (p2, p1)
    short = ask.ask_minutes != LONG_MINUTES
    answered = getattr(ask, f"p{3 - seat}_choice_signup_id") is not None
    # Who was never asked did not fail to answer. Only 'sent' says that the
    # question arrived (the bot's report, noshow_delivery). 'no_link': no Discord
    # account is linked, nothing was sent. 'dm_closed': Discord refused the
    # message. 'pending': no report came in the whole time of the ask, so the bot
    # was down or its report was lost, and nobody can say which.
    asked = getattr(ask, f"p{3 - seat}_dm_state") == "sent"
    now = seen.at
    # The end first: the miss below is counted by it (_recompute_player_penalty).
    m.status = "double_forfeit" if both else "forfeit"
    m.winner_signup_id = winner.id
    m.ended_at = now
    if how == "ban":
        for sig in () if later else (loser, winner) if both else (loser,):
            _t._disqualify(sig, now)
    elif not (short or not asked or _t._seat_is_there(loser, now) or answered
              or _t._away_by_a_later_ban(seen, loser)):
        loser.forfeited = True
        await _t._recompute_player_penalty(db, loser.player_id)
    ask.state = "decided"
    ask.decided_by = how
    ask.decided_signup_id = winner.id
    ask.decided_at = now
    ask.org_event_rev = int(ask.org_event_rev) + 1
    await db.flush()
    await _t._apply_terminal_transitions(db, m, winner.id)
    if how == "conceded":
        cause = "mutual_concession" if both else "self_forfeit"
    else:   # two banned players: the sweep's double forfeit, without a word
        cause = None if both else ("nostart_" if short else "noshow_") + _CAUSE[how]
    await _t._enqueue_match_completion_notices(db, m, cause=cause)
    print(f"[TOURNAMENT] NOSHOW-ASK match {m.id} decided by {how}: signup {winner.id} goes on")


# ── The evidence writers (the routes' cores) ──────────────────────────────

async def _open_ask_for_write(db: AsyncSession, ask_id):
    """(match, ask, {seat: signup}) locked in this file's order when the ask is
    open and its match waits for it in a running tournament; else None."""
    match_id = (await db.execute(select(TournamentNoshowAsk.match_id).where(
        TournamentNoshowAsk.id == ask_id))).scalar_one_or_none()
    if match_id is None:
        return None
    m = await _t._lock_tournament_match_for_action(db, match_id)
    if m is None or m.status != MATCH_STATUS:
        return None
    ask = await _locked_ask(db, ask_id)
    if ask is None or ask.state not in OPEN_STATES:
        return None
    if (await db.execute(select(Tournament.status).where(
            Tournament.id == m.tournament_id))).scalar_one_or_none() != "running":
        return None
    seats = {s.id: s for s in (await db.execute(select(TournamentSignup).where(
        TournamentSignup.id.in_((ask.p1_signup_id, ask.p2_signup_id))))).scalars().all()}
    return m, ask, {1: seats[ask.p1_signup_id], 2: seats[ask.p2_signup_id]}


async def record_answer(db: AsyncSession, ask_id, player_id, choice: str) -> dict:
    """One player's answer. Writes the seat's own columns, once: the statement
    itself refuses a second one. The caller proved who the player is, holds the
    player's identity key and commits."""
    got = await _open_ask_for_write(db, ask_id)
    if got is None:
        return {"result": "closed"}
    _, ask, seats = got
    seat = next((n for n, s in seats.items() if s.player_id == player_id), None)
    if seat is None:
        return {"result": "not_your_match"}
    if await _t._player_id_banned(db, player_id):
        raise HTTPException(status_code=409, detail="Banned: participant")
    named = seats[seat if choice == "self" else 3 - seat].id
    mine = TournamentNoshowAsk.p1_choice_signup_id if seat == 1 else TournamentNoshowAsk.p2_choice_signup_id
    wrote = (await db.execute(update(TournamentNoshowAsk)
                              .where(TournamentNoshowAsk.id == ask.id, mine.is_(None))
                              .values(**{f"p{seat}_choice_signup_id": named,
                                         f"p{seat}_answered_at": func.clock_timestamp()})
                              .execution_options(synchronize_session=False))).rowcount
    ask = await _locked_ask(db, ask.id)
    until = _epoch(ask.organizer_until or ask.ask_until)
    if not wrote:
        same = getattr(ask, f"p{seat}_choice_signup_id") == named
        return {"result": "already_recorded" if same else "already_answered", "until_ts": until}
    if ask.p1_choice_signup_id is None or ask.p2_choice_signup_id is None:
        return {"result": "recorded", "until_ts": until}
    now = await _clock(db)
    if ask.p1_choice_signup_id == ask.p2_choice_signup_id:
        ask.due_at = now
        return {"result": "agreed", "until_ts": until}
    if ask.state == "asking" and ask.ask_minutes == LONG_MINUTES:
        # A stage that is over is the tick's: it counts a ban at that end, which
        # must not move, and opens the organizers' time itself.
        if ask.due_at <= now:
            return {"result": "to_organizers", "until_ts": None}
        _to_organizers(ask, now, LONG_MINUTES)
    else:   # the organizers' time runs already, or the short form has only one
        ask.org_event_rev = int(ask.org_event_rev) + 1
    return {"result": "to_organizers", "until_ts": _epoch(ask.organizer_until or ask.ask_until)}


async def record_organizer_choice(db: AsyncSession, ask_id, player_id, steam_id: str, advance: int) -> dict:
    """An organizer's choice, once. The caller proved the organizer (DESIGN 12
    Q5, default: the admin roster), holds the identity key and commits. The
    moderator log's record rides the same transaction."""
    got = await _open_ask_for_write(db, ask_id)
    if got is None:
        return {"result": "closed"}
    m, ask, seats = got
    if player_id in (seats[1].player_id, seats[2].player_id):
        return {"result": "refused_own_match"}
    if ask.state != "organizer" and ask.ask_minutes == LONG_MINUTES:
        return {"result": "not_open_to_organizers"}
    named = seats[advance].id
    if ask.organizer_choice_signup_id is not None:
        return {"result": "already_recorded" if ask.organizer_choice_signup_id == named else "already_decided"}
    now = await _clock(db)
    ask.organizer_choice_signup_id = named
    ask.organizer_player_id = player_id
    ask.organizer_decided_at = now
    ask.due_at = now
    await db.flush()
    from main import _modlog_write
    ids = {str(r.id): r.steam_id for r in (await db.execute(text(
        "SELECT id, steam_id FROM players WHERE id IN (CAST(:a AS uuid), CAST(:b AS uuid))"),
        {"a": str(seats[1].player_id), "b": str(seats[2].player_id)})).all()}
    await _modlog_write(db, actor=steam_id, action="noshow_decide",
                        affected=[ids.get(str(seats[1].player_id)), ids.get(str(seats[2].player_id))],
                        target_steam_id=ids.get(str(seats[advance].player_id)), target_series_id=m.series_id,
                        details={"ask_id": str(ask.id), "tournament_match_id": str(m.id), "advance": advance})
    return {"result": "recorded"}


# ── The four internal routes ──────────────────────────────────────────────

class NoshowDeliveryBody(BaseModel):
    channel: Literal["dm_p1", "dm_p2", "org"]
    outcome: Literal["sent", "no_link", "dm_closed"]
    rev: Optional[int] = Field(None, ge=1, le=32767, strict=True)


class NoshowAnswerBody(BaseModel):
    actor_discord_id: str = Field(..., pattern=r"^[0-9]{1,20}$")
    choice: Literal["self", "opponent"]


class NoshowOrganizerBody(BaseModel):
    actor_discord_id: str = Field(..., pattern=r"^[0-9]{1,20}$")
    advance: Literal[1, 2]


_ASK_REF = r"^([0-9a-f]{8}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$"


def _key(x_internal_key) -> None:
    from main import _require_internal_key
    _require_internal_key(x_internal_key)


async def _linked(db: AsyncSession, discord_id: str):
    """The live account linked to a Discord user, read at the press: (id, steam
    id) or None. discord_id is unique."""
    return (await db.execute(text(
        "SELECT id, steam_id FROM players WHERE discord_id = CAST(:d AS text) AND deleted_at IS NULL"),
        {"d": discord_id})).first()


async def _actor(db: AsyncSession, discord_id: str):
    """The linked account of the presser, under its identity key and not banned
    (409 otherwise, in one sentence: the ban's reason is an admin's free text and
    stays out of it); None when there is none. Read again after the wait for the
    key: a deletion or a new link can have committed meanwhile."""
    from main import _ban_lock_and_gate
    before = await _linked(db, discord_id)
    if before is None:
        return None
    try:
        await _ban_lock_and_gate(db, [before.steam_id])
    except HTTPException as refused:
        if refused.status_code == 409:
            refused.detail = "Banned: this account can do this again when its ban is over"
        raise
    after = await _linked(db, discord_id)
    return after if after is not None and tuple(after) == tuple(before) else None


@router.get("/outbox")
async def noshow_outbox(x_internal_key: Optional[str] = Header(None, alias="X-Internal-Key"),
                        db: AsyncSession = Depends(get_db)):
    """What the bot still owes: a question to a player, a post to the
    organizers. A question is owed only while its ask is open and its match
    still waits for it. The questions come first: their time runs, and posts that
    the staff channel does not take stay owed and would fill the page."""
    _key(x_internal_key)
    rows = (await db.execute(select(TournamentNoshowAsk, TournamentMatch, Tournament.kind)
                             .join(TournamentMatch, TournamentMatch.id == TournamentNoshowAsk.match_id)
                             .join(Tournament, Tournament.id == TournamentNoshowAsk.tournament_id)
                             .where(TournamentNoshowAsk.state != "superseded")
                             .where(_owed()).order_by(_question_owed().desc(), TournamentNoshowAsk.entered_at)
                             .limit(20))).all()
    return {"asks": [await _outbox_entry(db, ask, m, kind) for ask, m, kind in rows]}


def _is_open_sql():
    return and_(TournamentNoshowAsk.state.in_(OPEN_STATES), TournamentMatch.status == MATCH_STATUS)


def _question_owed():
    A = TournamentNoshowAsk
    return and_(_is_open_sql(), (A.p1_dm_state == "pending") | (A.p2_dm_state == "pending"))


def _owed():
    A = TournamentNoshowAsk
    post = and_(A.org_posted_rev < A.org_event_rev, (A.state == "decided") | _is_open_sql())
    return _question_owed() | post


def _epoch(v):
    return None if v is None else int(v.timestamp())


def _facts(ask: TournamentNoshowAsk, seat: int) -> dict:
    return {"last_ready_ts": _epoch(getattr(ask, f"p{seat}_last_ready_at")),
            "checkin_answer": getattr(ask, f"p{seat}_checkin_answer"),
            "checkin_ts": _epoch(getattr(ask, f"p{seat}_checkin_at")),
            "extension_ts": _epoch(getattr(ask, f"p{seat}_extension_at")),
            "series_wins": int(getattr(ask, f"p{seat}_series_wins"))}


async def _outbox_entry(db: AsyncSession, ask, m, kind) -> dict:
    is_open = ask.state in OPEN_STATES and m.status == MATCH_STATUS
    people = {str(r.signup_id): r for r in (await db.execute(text(
        "SELECT s.id AS signup_id, s.player_id, p.display_name, p.discord_id"
        "  FROM tournament_signups s JOIN players p ON p.id = s.player_id"
        " WHERE s.id IN (CAST(:a AS uuid), CAST(:b AS uuid))"),
        {"a": str(ask.p1_signup_id), "b": str(ask.p2_signup_id)})).all()}
    p1, p2 = people[str(ask.p1_signup_id)], people[str(ask.p2_signup_id)]
    number = {ask.p1_signup_id: 1, ask.p2_signup_id: 2, None: None}
    seats = []
    for n, p in ((1, p1), (2, p2)):
        dm = getattr(ask, f"p{n}_dm_state")
        seats.append({"seat": n, "name": p.display_name, "dm_state": dm,
                      # the address only while a question is owed to it
                      "discord_id": p.discord_id if is_open and dm == "pending" else None,
                      "choice": number[getattr(ask, f"p{n}_choice_signup_id")],
                      "facts": _facts(ask, n)})
    # Counted now, not read off the ask: the pair can have played since it opened.
    games = 0 if m.series_id is None else (await db.execute(text(
        "SELECT count(*) FROM matches WHERE series_id = CAST(:sid AS uuid) AND invalidated_at IS NULL"),
        {"sid": str(m.series_id)})).scalar_one()
    return {"ask_id": str(ask.id), "code": str(ask.id)[:8], "kind": kind, "open": is_open,
            "side_label": f"{_t._bracket_tag(m.bracket_side)} R{m.round}",
            "state": ask.state, "short": ask.ask_minutes != LONG_MINUTES,
            "ask_until_ts": _epoch(ask.ask_until), "organizer_until_ts": _epoch(ask.organizer_until),
            "seats": seats, "games_played": int(games),
            "casual_games": await _casual_games(db, m, ask, p1, p2),
            "organizer_choice": number[ask.organizer_choice_signup_id],
            "decided_by": ask.decided_by, "decided_seat": number[ask.decided_signup_id],
            "org_event_rev": int(ask.org_event_rev), "org_posted_rev": int(ask.org_posted_rev)}


@router.post("/{ask_id}/delivery")
async def noshow_delivery(ask_id: uuid.UUID, body: NoshowDeliveryBody,
                          x_internal_key: Optional[str] = Header(None, alias="X-Internal-Key"),
                          db: AsyncSession = Depends(get_db)):
    """What became of one message (lesson 105: the ask is its own outbox). A
    question's outcome is written once; the organizers' revision only rises and
    never past the one that exists. Locks the ask's row and no other."""
    _key(x_internal_key)
    A = TournamentNoshowAsk
    if body.channel == "org":
        if body.rev is None or body.outcome != "sent":
            raise HTTPException(status_code=422, detail="org needs a rev and the outcome sent")
        where = (A.org_posted_rev < body.rev, A.org_event_rev >= body.rev)
        values = {"org_posted_rev": body.rev}
    else:
        seat = body.channel[-2:]
        where = (getattr(A, f"{seat}_dm_state") == "pending",)
        values = {f"{seat}_dm_state": body.outcome}
    wrote = (await db.execute(update(A).where(A.id == ask_id, *where).values(**values)
                              .execution_options(synchronize_session=False))).rowcount
    if not wrote:
        stands = (await db.execute(select(A.org_event_rev).where(A.id == ask_id))).scalar_one_or_none()
        if stands is None:
            raise HTTPException(status_code=404, detail="No such ask")
        if body.channel == "org" and body.rev > stands:
            raise HTTPException(status_code=422, detail="The ask has no such rev yet")
    await db.commit()
    return {"result": "recorded" if wrote else "already_recorded"}


@router.post("/{ask_id}/answer")
async def noshow_answer(ask_id: uuid.UUID, body: NoshowAnswerBody,
                        x_internal_key: Optional[str] = Header(None, alias="X-Internal-Key"),
                        db: AsyncSession = Depends(get_db)):
    """A player's button. The bot names the Discord user who pressed; which
    account and which seat that is, is read here (lesson 545)."""
    _key(x_internal_key)
    actor = await _actor(db, body.actor_discord_id)
    if actor is None:
        return {"result": "not_linked"}
    out = await record_answer(db, ask_id, actor.id, body.choice)
    await db.commit()
    return out


@router.post("/{ask_ref}/organizer-decision")
async def noshow_organizer_decision(body: NoshowOrganizerBody,
                                    ask_ref: str = Path(..., pattern=_ASK_REF),
                                    x_internal_key: Optional[str] = Header(None, alias="X-Internal-Key"),
                                    db: AsyncSession = Depends(get_db)):
    """An organizer's button or command. `ask_ref` is the ask's id, or its first
    eight characters (the code in the post) among the open asks."""
    _key(x_internal_key)
    from main import _is_admin
    actor = await _actor(db, body.actor_discord_id)
    if actor is None or not await _is_admin(db, actor.steam_id):
        return {"result": "refused_not_organizer"}
    if len(ask_ref) == 8:
        found = (await db.execute(text(
            "SELECT id FROM tournament_noshow_asks"
            " WHERE state IN ('asking', 'organizer') AND left(CAST(id AS text), 8) = CAST(:c AS text) LIMIT 2"),
            {"c": ask_ref})).scalars().all()
        if len(found) > 1:
            raise HTTPException(status_code=409, detail="More than one open ask has this code")
        if not found:
            return {"result": "closed"}
        ask_id = found[0]
    else:
        ask_id = uuid.UUID(ask_ref)
    out = await record_organizer_choice(db, ask_id, actor.id, actor.steam_id, body.advance)
    await db.commit()
    return out


# ── The player's own ask, in /tournaments/current ─────────────────────────

async def with_organizers(db: AsyncSession, tournament_id) -> set:
    """The ids of this tournament's matches that wait for an organizer."""
    A = TournamentNoshowAsk
    return set((await db.execute(select(A.match_id).join(TournamentMatch, TournamentMatch.id == A.match_id).where(
        A.tournament_id == tournament_id, A.state == "organizer",
        TournamentMatch.status == MATCH_STATUS))).scalars().all())


async def my_ask(db: AsyncSession, tournament_id, signup_id) -> Optional[dict]:
    """The caller's own open ask, or None. It says that the opponent answered,
    never what."""
    A = TournamentNoshowAsk
    ask = (await db.execute(select(A).join(TournamentMatch, TournamentMatch.id == A.match_id).where(
        A.tournament_id == tournament_id, _is_open_sql(),
        (A.p1_signup_id == signup_id) | (A.p2_signup_id == signup_id)).limit(1))).scalars().first()
    if ask is None:
        return None
    me = 1 if ask.p1_signup_id == signup_id else 2
    choice = getattr(ask, f"p{me}_choice_signup_id")
    return {"ask_id": ask.id, "match_id": ask.match_id, "state": ask.state, "short": ask.ask_minutes != LONG_MINUTES,
            "ask_until": ask.ask_until, "organizer_until": ask.organizer_until,
            "my_choice": None if choice is None else ("self" if choice == signup_id else "opponent"),
            "opponent_answered": getattr(ask, f"p{3 - me}_choice_signup_id") is not None,
            "my_facts": _facts(ask, me), "opponent_facts": _facts(ask, 3 - me)}

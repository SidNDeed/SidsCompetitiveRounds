"""A bracket match whose series ended without moving the bracket
(TOURNAMENT-SETTLE 4 and 5).

A deciding game is stored first; moving the winner on is a second transaction
(tournaments.advance_tournament_match). An admin can also void a series, before
that step or after it. The tick runs the step once more for such a match, and a
person of the staff can: always the advance function itself, never a second way
to move a bracket
(tournaments._resolve_overdue_match).

  report_stuck       the tick's look at open matches whose series ended more than
                     two minutes ago: the step once more, then one post for each
                     that stays open into the staff channel.
  advance_stuck_match  the staff's action: that step once more, for one match, by
                     the advance function itself. It answers what is so now.
  what_stays         the facts of the bracket after a series was voided, for the
                     moderator log's record and the admin's answer. Reads only.

This module reaches main's helpers by late imports inside its functions, as
tournament_noshow.py does.
"""
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Path
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

import modlog
import tournaments as _t
from database import get_db
from tournament_noshow import _ASK_REF as _MATCH_REF, BotRoute, _actor, _key

router = APIRouter(prefix="/api/v1/internal/tournaments/stuck", tags=["Internal"], route_class=BotRoute)

OPEN = ("pending", "scheduled", "ready", "noshow_ask")


# ── A match that did not move on ──────────────────────────────────────────

async def report_stuck(db: AsyncSession, tournament_id) -> None:
    """One open match of this tournament whose series was decided, or voided, more
    than two minutes ago. A decided one gets the step of the report hook once
    more (_step_again); when that moved it on, nothing is posted. Else
    one post into the staff channel. The mark on the match and the post are one
    savepoint: a post that fails leaves no mark, and the match comes again at the
    next tick; a mark that stands runs and posts nothing again, also after a
    restart. A match whose row someone holds waits for the next tick.

    ONE match a call: the step then holds what the report hook's holds and no
    second match's row. The caller commits."""
    from main import MAIL_ADMIN_CHANNEL_ID      # #scr-admin: one number, main's
    for r in (await db.execute(text(
            "SELECT tm.id, tm.series_id, tm.bracket_side, tm.round, t.kind, s.completed_at, s.invalidated_at"
            "  FROM tournament_matches tm"
            "  JOIN tournaments t ON t.id = tm.tournament_id"
            "  JOIN ranked_series s ON s.id = tm.series_id"
            " WHERE tm.tournament_id = CAST(:tid AS uuid) AND tm.stuck_posted_at IS NULL"
            "   AND tm.status IN ('scheduled', 'ready', 'noshow_ask')"
            "   AND (s.invalidated_at < clock_timestamp() - INTERVAL '2 minutes'"
            "        OR (s.invalidated_at IS NULL AND s.status = 'completed' AND s.winner_id IS NOT NULL"
            "            AND COALESCE(s.completed_at, s.created_at) < clock_timestamp() - INTERVAL '2 minutes'))"
            " ORDER BY tm.id LIMIT 1 FOR UPDATE OF tm SKIP LOCKED"), {"tid": str(tournament_id)})).all():
        result = None if r.invalidated_at is not None else await _step_again(db, r)
        if result == "moved_on":
            continue
        try:
            async with db.begin_nested():
                await db.execute(text(
                    "UPDATE tournament_matches SET stuck_posted_at = clock_timestamp()"
                    " WHERE id = CAST(:mid AS uuid)"), {"mid": str(r.id)})
                await db.execute(text(
                    "INSERT INTO pending_channel_posts (channel_id, content)"
                    " VALUES (CAST(:ch AS text), CAST(:c AS text))"), {"ch": MAIL_ADMIN_CHANNEL_ID,
                                                                             "c": _stuck_post(r)})
            print(f"[TOURNAMENT] STUCK match {r.id}: posted to the staff channel")
        except Exception as ex:
            print(f"[TOURNAMENT] STUCK match {r.id}: the post failed, again next tick: {ex}")


async def _step_again(db: AsyncSession, r) -> str:
    """The step after a stored result by the server itself, under the match's row
    and in a savepoint of its own: all of it or nothing. Its outcome, in the words
    of the staff's action and in the same record of the moderator log, actor
    "system". A record that fails changes nothing else."""
    failed = False
    try:
        async with db.begin_nested():
            await _t.advance_tournament_match(db, r.series_id)
    except Exception as ex:
        print(f"[TOURNAMENT] STUCK match {r.id}: the step failed again, nothing of it is kept: {ex}")
        failed = True
    now = await _now_of(db, str(r.id))
    result = "moved_on" if now.status not in OPEN else "failed" if failed else _why_not(now)
    print(f"[TOURNAMENT] STUCK match {r.id}: the step once more: {result}")
    from main import _modlog_steam_ids, _modlog_write
    try:
        async with db.begin_nested():
            await _modlog_write(db, actor="system", action="tournament_advance",
                                affected=await _modlog_steam_ids(db, [now.p1, now.p2]), target_series_id=now.series_id,
                                details={"tournament_match_id": str(r.id),
                                         "label": _t._round_label(now.bracket_side, now.round), "result": result})
    except Exception as ex:
        print(f"[TOURNAMENT] STUCK match {r.id}: the record failed: {ex}")
    return result


def _stuck_post(r) -> str:
    """The words. The staff's command stands only where it can help: a voided
    series has no result to move on with."""
    where = f"{_t._kind_label(r.kind)} tournament, {_t._round_label(r.bracket_side, r.round)}, match `{str(r.id)[:8]}`"
    if r.invalidated_at is not None:
        return (f"\N{WARNING SIGN} **A tournament match cannot be played on.** {where}: its series was voided "
                f"{_t._dts(r.invalidated_at)}, before the bracket moved on. Nobody can play it now. It ends only at "
                "its deadline, by who is there then, or by an open question to its players.")
    return (f"\N{WARNING SIGN} **A tournament match is stuck.** {where}: its result was stored "
            f"{_t._dts(r.completed_at)}, but the bracket did not move on, also when the server tried once more. The "
            "next match does not fill and the tournament cannot end. Staff can have the step run again: "
            f"`/tournament-advance {str(r.id)[:8]}`.")


# ── The staff's action ────────────────────────────────────────────────────

class StuckAdvanceBody(BaseModel):
    actor_discord_id: str = Field(..., pattern=r"^[0-9]{1,20}$")


@router.post("/{match_ref}/advance")
async def advance_stuck_match(body: StuckAdvanceBody,
                              match_ref: str = Path(..., pattern=_MATCH_REF),
                              x_internal_key: Optional[str] = Header(None, alias="X-Internal-Key"),
                              db: AsyncSession = Depends(get_db)):
    """The step after a match's stored result, once more. `match_ref` is the
    match's id, or its first eight characters (the code in the post). The bot
    names the Discord user; which account that is, and whether it is on the admin
    roster, is read here. Nobody is chosen: the winner is the series' own, and
    tournaments.advance_tournament_match does all of it or nothing. Every use on a
    match is in the moderator log, also one that changed nothing.

    Locks: the actor's identity key, the match's row FOR UPDATE, then what the
    advance function takes: the order of the match report and of a no-show
    choice."""
    _key(x_internal_key)
    from main import _is_admin, _modlog_steam_ids, _modlog_write
    actor = await _actor(db, body.actor_discord_id)
    if actor is None or not await _is_admin(db, actor.steam_id):
        return {"result": "refused_not_staff"}
    staff = actor.steam_id
    found = (await db.execute(text(
        "SELECT id FROM tournament_matches WHERE CASE WHEN length(CAST(:ref AS text)) = 8"
        " THEN left(CAST(id AS text), 8) = CAST(:ref AS text) ELSE CAST(id AS text) = CAST(:ref AS text) END"
        " LIMIT 2"), {"ref": match_ref})).scalars().all()
    if len(found) > 1:
        raise HTTPException(status_code=409, detail="More than one match has this code: use its whole id")
    if not found:
        return {"result": "no_match"}
    mid = str(found[0])
    before = (await db.execute(text(
        "SELECT status, series_id FROM tournament_matches WHERE id = CAST(:mid AS uuid) FOR UPDATE"),
        {"mid": mid})).one()
    failed = False
    if before.status in OPEN and before.series_id is not None:
        try:
            await _t.advance_tournament_match(db, before.series_id)
            await db.flush()
        except Exception as ex:
            print(f"[TOURNAMENT] the staff's step for match {mid} failed, nothing of it is kept: {ex}")
            await db.rollback()
            failed = True
    now = await _now_of(db, mid)
    result = ("already" if before.status not in OPEN else "moved_on" if now.status not in OPEN
              else "failed" if failed else _why_not(now))
    label = _t._round_label(now.bracket_side, now.round)
    await _modlog_write(db, actor=staff, action="tournament_advance",
                        affected=await _modlog_steam_ids(db, [now.p1, now.p2]), target_series_id=now.series_id,
                        details={"tournament_match_id": mid, "label": label, "result": result})
    await db.commit()
    return {"result": result, "match_id": mid, "label": label, "status": now.status}


async def _now_of(db: AsyncSession, mid: str):
    """The match and its series as the database holds them, not as a session
    remembers them."""
    return (await db.execute(text(
        "SELECT tm.bracket_side, tm.round, tm.status, tm.series_id, a.player_id AS p1, b.player_id AS p2,"
        "       s.status AS series_status, s.winner_id, s.invalidated_at,"
        "       EXISTS (SELECT 1 FROM tournament_signups w WHERE w.tournament_id = tm.tournament_id"
        "                  AND w.player_id = s.winner_id) AS winner_signed_up"
        "  FROM tournament_matches tm"
        "  LEFT JOIN ranked_series s ON s.id = tm.series_id"
        "  LEFT JOIN tournament_signups a ON a.id = tm.p1_signup_id"
        "  LEFT JOIN tournament_signups b ON b.id = tm.p2_signup_id"
        " WHERE tm.id = CAST(:mid AS uuid)"), {"mid": mid})).one()


def _why_not(now) -> str:
    """Why an open match did not move, though the step did not fail."""
    if now.invalidated_at is not None:
        return "series_void"
    if now.series_status != "completed" or now.winner_id is None:
        return "no_result"
    return "not_moved" if now.winner_signed_up else "no_signup"


# ── What a void leaves standing ───────────────────────────────────────────

async def what_stays(db: AsyncSession, series) -> dict:
    """{} for a series of no tournament, else {"bracket": facts}, with the plain
    words of modlog.bracket_text in facts["words"]. Read without a lock: the
    caller holds the series, and the report path takes series before match. A
    read that fails is said in the answer and never stops the caller's void."""
    if not series.is_tournament:
        return {}
    sid, p1, p2, won = str(series.id), str(series.player1_id), str(series.player2_id), series.winner_id
    try:
        async with db.begin_nested():
            facts = await _bracket_facts(db, sid, p1, p2, None if won is None else str(won))
    except Exception as ex:
        print(f"[TOURNAMENT] the bracket of voided series {sid} could not be read: {ex}")
        facts = {"match": "unread"}
    return {"bracket": {**facts, "words": modlog.bracket_text(facts)}}


async def _bracket_facts(db: AsyncSession, sid: str, p1: str, p2: str, won) -> dict:
    m = (await db.execute(text(
        "SELECT id, tournament_id, bracket_side, round, status, winner_signup_id, p1_signup_id, p2_signup_id,"
        "       (SELECT CAST(w.player_id AS text) FROM tournament_signups w"
        "         WHERE w.id = tournament_matches.winner_signup_id) AS won"
        "  FROM tournament_matches WHERE series_id = CAST(:sid AS uuid) LIMIT 1"), {"sid": sid})).first()
    if m is None:
        return {"match": "none"}
    won = won or m.won      # a match that ended by a forfeit has a winner, its series has none
    out = {"match": m.status, "open": m.status in OPEN, "label": _t._round_label(m.bracket_side, m.round),
           "match_id": str(m.id), "next": [], "prizes": []}
    if not out["open"]:
        seat = {"winner": m.winner_signup_id,
                "loser": m.p2_signup_id if m.winner_signup_id == m.p1_signup_id else m.p1_signup_id}
        for n in (await db.execute(text(
                "SELECT bracket_side, round, status, prereq_match_ids, prereq_roles, p1_signup_id, p2_signup_id"
                "  FROM tournament_matches WHERE tournament_id = CAST(:tid AS uuid)"
                "   AND CAST(:mid AS uuid) = ANY(prereq_match_ids) ORDER BY bracket_side, round, slot_idx"),
                {"tid": str(m.tournament_id), "mid": str(m.id)})).all():
            roles = list(n.prereq_roles or [])
            for i, fed_by in enumerate(n.prereq_match_ids):
                if fed_by != m.id:
                    continue
                # a bracket built before the roles has none: its third-place match takes the losers
                role = roles[i] if i < len(roles) else ("L" if n.bracket_side == "TP" else "W")
                who = "loser" if role == "L" else "winner"
                out["next"].append({
                    "who": who, "label": _t._round_label(n.bracket_side, n.round), "status": n.status,
                    "seated": seat[who] is not None and seat[who] in (n.p1_signup_id, n.p2_signup_id)})
    for r in (await db.execute(text(
            "SELECT player_id, reason, amount FROM gold_transactions"
            " WHERE reference_id = CAST(:tid AS text)"
            "   AND reason IN ('tournament_rank_1', 'tournament_rank_2', 'tournament_rank_3')"
            "   AND player_id IN (CAST(:a AS uuid), CAST(:b AS uuid)) ORDER BY reason"),
            {"tid": str(m.tournament_id), "a": p1, "b": p2})).all():
        out["prizes"].append({"who": "winner" if str(r.player_id) == won else "loser",
                              "place": int(r.reason[-1]), "gold": int(r.amount)})
    return out

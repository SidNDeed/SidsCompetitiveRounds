"""Tournament endpoints + lifecycle helpers (Phase 1: sync single-elim BO3).

Router is mounted at /api/v1/tournaments in main.py. Lifecycle transitions
(voting -> locked -> running -> completed) are driven by tournament_tick()
which runs as a background asyncio task from main.py's lifespan.

Tournament match reporting piggybacks on the existing /api/v1/matches
pipeline. When a match becomes ready, the server creates a ranked_series
with (is_tournament=True, tournament_id=...) and stores its id on
tournament_matches.series_id. The client reports the BO3 normally. When
the series completes in main.py's match handler, it calls
advance_tournament_match(series_id) — see the hook instructions at the
bottom of this file for where that wires into main.py.
"""
import json
import math
import os
import random
import uuid
from datetime import datetime, timedelta, timezone
from typing import List, NamedTuple, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header, HTTPException, Request
import discord_text as _dtext   # BOT-TEXT-ESCAPE-1: typed names in composed channel posts
from sqlalchemy import and_, func, or_, select, text, delete
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value
from database import async_session, get_db
from models import (
    GlickoRating,
    Player,
    PlayerTournamentPenalty,
    RankedSeries,
    Tournament,
    TournamentDeadlineExtension,
    TournamentForceVote,
    TournamentMatch,
    TournamentMatchCheckin,
    TournamentSignup,
    TournamentTimeVote,
    player_ban_active_sql,
)
from schemas import (
    TournamentCurrentResponse,
    TournamentForceVoteRequest,
    TournamentMatchEntry,
    TournamentPenaltyResponse,
    TournamentReadyRequest,
    TournamentSignupEntry,
    TournamentSignupRequest,
    TournamentTimeSlotTally,
    TournamentTimeVoteRequest,
)
from tournament_bracket import SignupInput, build_bracket, build_double_elim_bracket, seed_key
from read_gate import ReadGateRoute, internal_key_valid

# Verified reads: every GET route here carries the read gate (read_gate.py).
router = APIRouter(prefix="/api/v1/tournaments", tags=["Tournaments"],
                   route_class=ReadGateRoute)


async def _assert_tournament_service_policy(
    db: AsyncSession,
    player_ids=(),
    steam_ids=(),
) -> None:
    """Late import avoids a module cycle while keeping one policy authority."""
    from main import _assert_no_service_subject
    await _assert_no_service_subject(
        db,
        affected_player_ids=list(player_ids),
        affected_steam_ids=list(steam_ids),
    )


async def _assert_signup_service_policy(db: AsyncSession, signup_ids) -> None:
    ids = [sid for sid in signup_ids if sid is not None]
    if not ids:
        return
    player_ids = (await db.execute(
        select(TournamentSignup.player_id).where(TournamentSignup.id.in_(ids))
    )).scalars().all()
    await _assert_tournament_service_policy(db, player_ids=player_ids)


# ── Constants ─────────────────────────────────────────────────────

# July 20 item 7: 60 → 120. Two missed 20s heartbeats or a ~75s API-redeploy
# gap could mark a PRESENT player stale and forfeit them out of the whole
# bracket (the no-show sweep cascades). No-show detection still resolves
# within deadline + 2 min.
READY_STALE_SECONDS = 120         # ready_at older than this = not ready
MATCH_READY_GRACE_SECONDS = 300   # base ready-up grace unit (x2 = 600s everywhere, July 20 item 7)
# July 17 round 2 (item 2): 7-min breather between a player's sync matches
# (rounds 2+). The match sits in status='scheduled' with the room already
# provisioned; both players pressing Play Now skips the break.
MATCH_BREAK_SECONDS = 420
# July 20 item 7: 30 → 10. A force vote could be 29 min stale when the 8th
# vote landed, and the tournament then started INSTANTLY — the player who
# voted half an hour ago and closed ROUNDS was no-show-forfeited with <5 min
# of effective notice. Paired with the scheduled +10min force-start below.
FORCE_START_WINDOW_MINUTES = 10   # all force votes within this window
# Minimum notice between the lock deciding the winning slot and that slot
# actually arriving (July 17 round 3, Sid item 9): players must be able to
# answer the availability DM after the time is KNOWN. With lock_at =
# default-48h and the slot grid spanning default-24h..+18h, every eligible
# slot is 24-66h after lock.
MIN_SLOT_NOTICE_HOURS = 24
# Prizes scale with confirmed player count (July 17 round 2, item 2): the
# BASE below is the 8-player payout (double the old 16-player full tier),
# growing linearly to 2x base at 16 players. Same for sync and async.
# _prize_amounts(n) is the single source of truth — the client and bot get
# the computed numbers via /current and /internal/watch, never a local copy.
PRIZE_BASE_GOLD = (1000, 600, 120)   # (1st, 2nd, 3rd) at 8 players
PRIZE_BASE_XP = (5000, 3000, 150)
GLICKO2_DEFAULT_RATING = 1500.0


def _prize_amounts(n: Optional[int]) -> tuple:
    """(gold_tuple, xp_tuple) for a tournament with n confirmed players.
    Clamped to the 8..16 player band: below 8 a tournament can't lock, and
    16 is max_players."""
    f = max(8, min(16, int(n or 8))) / 8.0
    gold = tuple(int(round(b * f)) for b in PRIZE_BASE_GOLD)
    xp = tuple(int(round(b * f)) for b in PRIZE_BASE_XP)
    return gold, xp

# Weekly scheduling. Default slot = Saturday 12:00 America/Los_Angeles.
# PT_ZONE handles PST/PDT automatically via zoneinfo so the 12:00 local time
# stays stable across DST. lock_at = default - 48h (July 17 round 3, Sid
# item 9 — was 6h): the lock DECIDES the winning slot, and with the grid
# spanning default-24h..+18h every eligible slot lands 24-66h after lock,
# so players always get >= a day's notice of the final time and can answer
# the availability DM meaningfully.
PT_ZONE = ZoneInfo("America/Los_Angeles")
TOURNAMENT_WEEKDAY = 5   # Saturday (Monday=0, Sunday=6)
TOURNAMENT_HOUR_PT = 12  # 12:00 PT
LOCK_OFFSET_HOURS = 48   # lock_at = default - 48h (>= 24h notice of any slot)
# Voting must have a real window before the (now much earlier) lock: the
# cron only schedules a tournament whose lock is at least this far out.
MIN_VOTING_WINDOW_HOURS = 72

# Async tournament knobs (Phase 2).
ASYNC_SIGNUP_DAYS = 7            # signups open for 7 days before lock
ASYNC_MATCH_DEADLINE_DAYS = 7    # each match has a 7-day deadline
# 16p async double-elim has a 9-match LB path — at 7 days/match that's up to
# 9 weeks worst-case. In practice most brackets finish faster because players
# don't wait the full 7 days. Set cadence to 42 days (6 weeks) so back-to-back
# tournaments typically don't overlap. If the prior one still has stragglers,
# the new signup window starts and people can join both.
ASYNC_CADENCE_DAYS = 42  # legacy — kept for any external reference; superseded by post-completion logic
# Wait this many days after a completed async tournament's ended_at before
# the cron spawns the next one. 2 days = bracket recap window so players
# can review results before the new signup wave starts.
ASYNC_POST_COMPLETION_DAYS = 2

_CHECKIN_ANSWER_MAP = {
    "yes": "yes_playing",
    "nores": "contacted_no_response",
    "notyet": "not_yet",
    # Match-scoped concession (forfeit rebuild, Aug 22 lifecycle pass).
    # DELIBERATELY absent from _CHECKIN_INTENT_ANSWERS below: a concession
    # is never presence intent — the v1.39.1 r2 review's finding 1 showed
    # that letting it reach the mutual-no-show arbitration penalized BOTH
    # players and could advance the conceder via the partial-score branch.
    # The sweep consumes it in its own branch instead.
    "ff": "self_forfeit",
}
_CHECKIN_INTENT_ANSWERS = frozenset({
    "yes_playing",
    "contacted_no_response",
    "not_yet",
})

# ── Discord feed (v1.32) ──────────────────────────────────────────
# Signup / leave / quorum / pushback / vote-moved-start events post to the
# tournament feed channel via the pending_channel_posts bus (the bot polls
# GET /internal/channel-posts/pending and acks after each send — learning
# #105 durable delivery, survives bot restarts). All timestamps rendered as
# Discord-native <t:unix:F> so every reader sees their local time.
TOURNAMENT_FEED_CHANNEL_ID = int(os.getenv("TOURNAMENT_FEED_CHANNEL", "1224180565129822258"))


# ── Photon region selection (Aug 13, region VERDICT) ──────────────
#
# SYNC ONLY. A sync tournament puts a pair in a room at a scheduled instant, so
# both clients must agree on a region or each creates its own room and both
# forfeit (learning #49). ASYNC does not pin a region at all: main.py:744
# rejects a non-"sct-" room for SYNC ONLY, an async match binds by PLAYER PAIR
# from any room, its series row is minted at bracket activation, and its
# forfeit is deadline-driven — so there is nothing for async to converge on.
#
# Regions ROUNDS itself offers. Verified against the shipped assembly:
# NetworkConnectionHandler.REGIONS is exactly these 15. Note "hk" and "uae" DO
# appear in our own match history and are deliberately NOT here — they are
# unreachable through the game's region selector, and RegionToCode() maps a
# region to a char by its INDEX in REGIONS, returning '-' for anything else, so
# an off-list pick is not even encodable in a ROUNDS room code.
ROUNDS_REGIONS = frozenset({
    "us", "usw", "ussc", "eu", "au", "za", "asia", "cae", "in", "jp",
    "sa", "kr", "tr", "ru", "rue",
})
# Charged once per player who has no usable measurement in a candidate region.
# This is the term that stops an UNMEASURED region from scoring perfectly off a
# single player's data — without it, a EU player paired with a USW player picks
# "eu" (29ms, one measurement) over "us" (113ms, BOTH measured). Verified
# against production: with it, that real pair resolves to "us".
REGION_UNKNOWN_PENALTY_MS = 100
# Ping medians are taken over this window. Ping reporting only began
# 2026-07-20 and fills 48% of the last 30 days' match rows, so a short window
# is mostly empty; 120 days is what makes coverage usable for the regulars who
# actually enter tournaments (measured Aug 13: 70 players carry ping samples,
# 3043 samples across 14 regions).
REGION_PING_WINDOW_DAYS = 120
# Below this, a player's median in a region is noise and the player counts as
# UNMEASURED there (and pays the penalty).
REGION_MIN_PING_SAMPLES = 3
# A region is only a candidate if real matches have been played in it recently.
# This is the guard against pinning a region Photon has retired: both clients
# would fail to connect identically and both would forfeit.
REGION_LIVE_WINDOW_DAYS = 45
# Last rung. A sync tournament must never serve an empty region, because an
# empty region has never meant "let Photon choose" on the client: StartNCHConnect
# sets RegionSelector.region only when the string is non-empty and then sets
# m_ForceRegion UNCONDITIONALLY, and NCH.WaitForConnect force-connects to
# whatever RegionSelector.region happens to hold — i.e. each client goes to its
# own dropdown value and the two create same-named rooms in different regions.
# That is learning #49 verbatim. The current client now REFUSES to join an
# "sct-" room with no region rather than guessing (Plugin.cs GateTournamentRegion
# / StartNCHConnect), so on an up-to-date client an empty value costs a delay
# instead of a double forfeit — but older clients still fall through to the
# dropdown, and the refusal is a safety net, not a licence to send nothing.
REGION_FALLBACK = "us"
# The tournament-wide region may be trusted as the mode of reported signups
# only when a meaningful share of the locked field actually reported it. The
# threshold is max(count, share) and the reasoning is at the one place that
# uses these — the region block in lock_tournament.
REGION_MODE_MIN_REPORTERS = 2
REGION_MODE_MIN_SHARE = 0.25


def _kind_label(kind: Optional[str]) -> str:
    return "Async" if kind == "async" else "Sync"   # the game's own words, in every text for players


def _dts(dt: Optional[datetime]) -> str:
    """Discord-native absolute timestamp (<t:unix:F>) for a datetime."""
    return f"<t:{int(dt.timestamp())}:F>" if dt else "TBD"


# ── Region resolver ───────────────────────────────────────────────

def _effective_match_region(match_region: Optional[str],
                            tournament_region: Optional[str],
                            kind: Optional[str]) -> Optional[str]:
    """THE single expression of "which region does this match play in".

    Both read endpoints (/current and /my-active-matches) call this and nothing
    else derives it. That is not tidiness: if the two endpoints ever disagree,
    player A dispatches from the tab and player B from the heartbeat, each ends
    up alone in their own room, and BOTH lose their tournament run to a
    double no-show forfeit. It is the highest-severity failure this feature
    has, and one shared function is the whole mitigation (#152/#329).

    Async always answers None — its lifecycle does not use a region at all, so
    even a legacy row that still carries one (a pre-migration-219 row, or a
    completed tournament whose history we keep truthful) must not reach a
    client.
    """
    if kind == "async":
        return None
    r = (match_region or "").strip()
    if r:
        return r
    r = (tournament_region or "").strip()
    return r or None


async def _region_candidate_volumes(db: AsyncSession) -> dict:
    """{region: matches played there in the last REGION_LIVE_WINDOW_DAYS}.

    Two jobs in one query. (a) LIVENESS: a region nobody has played in recently
    is not offered, because pinning a region Photon has retired makes both
    clients fail to connect identically and both forfeit. (b) The last
    numeric tie-break, standing in for "which region is Photon actually
    serving well".

    The VERDICT specified a 90-day volume for (b); this uses the 45-day
    liveness count instead so both jobs come from one query. Stated precisely
    rather than hand-waved: the two windows do NOT produce the same ordering
    everywhere (measured Aug 13, `au` sits 7th over 120d and 10th over 45d),
    but the top six by volume — ussc, us, eu, usw, ru, cae, i.e. every region
    this community actually plays in — are identically ordered in both, and
    this tie-break is only reached when two regions have the SAME minimax cost
    AND the same total, which needs identical medians. The window cannot
    plausibly decide a pairing on its own.

    Deliberately NOT filtered on invalidated_at: an invalidated match still
    proves Photon served that region.
    """
    rows = (await db.execute(text("""
        SELECT region, COUNT(*) AS n
          FROM matches
         WHERE created_at > NOW() - make_interval(days => :live)
           AND region IS NOT NULL AND region <> ''
         GROUP BY region
    """), {"live": REGION_LIVE_WINDOW_DAYS})).all()
    return {r.region: int(r.n) for r in rows}


async def _region_profiles(db: AsyncSession, player_ids: list) -> dict:
    """{(player_id, region): (games, ping_samples, median_ping_or_None)}.

    percentile_cont ignores NULL inputs, so `samples` (COUNT of non-NULL
    pings) and `games` (COUNT(*)) are genuinely different numbers: `samples`
    decides whether the median is trustworthy, `games` is the habit fallback.
    """
    rows = (await db.execute(text("""
        WITH s AS (
            SELECT player1_id AS pid, region, p1_ping_avg AS ping
              FROM matches
             WHERE invalidated_at IS NULL
               AND created_at > NOW() - make_interval(days => :win)
               AND region IS NOT NULL AND region <> ''
               AND player1_id = ANY(:pids)
            UNION ALL
            SELECT player2_id, region, p2_ping_avg
              FROM matches
             WHERE invalidated_at IS NULL
               AND created_at > NOW() - make_interval(days => :win)
               AND region IS NOT NULL AND region <> ''
               AND player2_id = ANY(:pids)
        )
        SELECT pid, region,
               COUNT(*) AS games,
               COUNT(ping) AS samples,
               percentile_cont(0.5) WITHIN GROUP (ORDER BY ping) AS med
          FROM s
         GROUP BY pid, region
    """), {"win": REGION_PING_WINDOW_DAYS, "pids": list(player_ids)})).all()
    out = {}
    for r in rows:
        med = None if r.med is None else float(r.med)
        out[(r.pid, r.region)] = (int(r.games), int(r.samples), med)
    return out


async def _pick_region_for_players(db: AsyncSession, player_ids: list,
                                   fallback_region: Optional[str],
                                   label: str = "") -> str:
    """Pick the one Photon region that best serves EVERY player in the group.

    MINIMAX, not sum. A region's cost is its WORST player's ping, because
    "serves both" is literally the question. A sum lets a 30ms player subsidise
    a 250ms one, and in single-elim that decides who advances.

    The ladder, in order. Every rung yields a value both clients read from the
    same stored column, so no rung can split the room:

      1/2. argmin over live ROUNDS regions of
              max(known medians) + REGION_UNKNOWN_PENALTY_MS * (unmeasured)
           skipping any region where NOBODY in the group is measured. This is
           ONE argmin, not two rungs with a hard partition: the penalty is
           precisely what lets a both-measured region beat a one-measured one,
           and a strict "both-measured first, else one-measured" partition
           would make the penalty term constant within each rung and therefore
           dead code (#314). Worked example against production: a 29ms-in-eu
           player paired with a 31ms-in-usw player resolves to "us" (113) —
           eu scores 129 and usw 131 once the unmeasured side is charged.
      3.   HABIT — the region this group has actually played in most over the
           ping window. Available for essentially everyone including players
           with zero ping samples, and it is why a brand-new entrant never
           drops the group straight to "us".
      4.   `fallback_region` — the tournament-wide value, itself derived by
           this same function over the whole roster at lock.
      5.   REGION_FALLBACK.

    NEVER returns None and never raises. A region is a quality choice, not a
    precondition: this runs inside the LOCK and ACTIVATION transactions, and a
    failure here must not be able to stall a bracket.

    That is why the reads run on their OWN session rather than the caller's.
    A bare try/except would not do it — under asyncpg a caught SQL error
    poisons the whole transaction, so the bracket would die anyway (#235) — and
    neither would a SAVEPOINT: activation reaches here with unflushed ORM state
    (p1/p2 signup ids, the new series, the room name), autoflush would push
    that INSIDE the savepoint, and rolling the savepoint back would silently
    undo bracket assignments the caller believes it made. A separate read-only
    session has neither failure mode, sees only committed data (`matches`
    history, which the caller's transaction never touches), and follows the
    existing pattern at main.py:350. The caller's transaction is not in this
    function's failure domain at all.
    """
    ids = [p for p in dict.fromkeys(player_ids) if p is not None]
    fb = (fallback_region or "").strip() or REGION_FALLBACK
    if not ids:
        return fb

    volumes: dict = {}
    profiles: dict = {}
    try:
        async with async_session() as rdb:
            volumes = await _region_candidate_volumes(rdb)
            profiles = await _region_profiles(rdb, ids)
    except Exception as e:
        print(f"[TOURNAMENT-REGION] {label} profile query failed ({e}) — "
              f"falling back to {fb}")
        return fb

    candidates = sorted(r for r in volumes if r in ROUNDS_REGIONS)
    if not candidates:
        print(f"[TOURNAMENT-REGION] {label} no live ROUNDS region in the last "
              f"{REGION_LIVE_WINDOW_DAYS}d — falling back to {fb}")
        return fb

    scored = []
    for r in candidates:
        known = []
        unknown = 0
        for pid in ids:
            games, samples, med = profiles.get((pid, r), (0, 0, None))
            if med is not None and samples >= REGION_MIN_PING_SAMPLES:
                known.append(med)
            else:
                unknown += 1
        if not known:
            continue   # nobody in this group has ever measured r
        penalty = REGION_UNKNOWN_PENALTY_MS * unknown
        scored.append((max(known) + penalty,          # minimax cost
                       sum(known) + penalty,          # tie-break 1: total
                       -volumes.get(r, 0),            # tie-break 2: busier region
                       r))                            # tie-break 3: stable
    if scored:
        scored.sort()
        best = scored[0]
        print(f"[TOURNAMENT-REGION] {label} picked {best[3]} "
              f"(cost {best[0]:.0f}ms over {len(ids)} players)")
        return best[3]

    # Rung 3 — habit: where has this group actually played?
    #
    # The VERDICT specified a plain mode (total games per region). This ranks
    # by HOW MANY OF THE GROUP have history there first, and only then by total
    # games. That is a deliberate refinement in the direction of the same
    # minimax principle the rung above uses: a region both players have played
    # in should beat one where a single 900-game regular drags the total up and
    # the other player has never connected. Ties fall through to total games,
    # which is the plain mode, so the common case is unchanged.
    habit: dict = {}
    for (pid, r), (games, _s, _m) in profiles.items():
        if games > 0 and r in ROUNDS_REGIONS and r in volumes:
            seen, total = habit.get(r, (0, 0))
            habit[r] = (seen + 1, total + games)
    if habit:
        best_r = sorted(habit.items(),
                        key=lambda kv: (-kv[1][0], -kv[1][1], kv[0]))[0][0]
        print(f"[TOURNAMENT-REGION] {label} no ping data — habit picked "
              f"{best_r} ({habit[best_r][0]}/{len(ids)} players, "
              f"{habit[best_r][1]} games)")
        return best_r

    print(f"[TOURNAMENT-REGION] {label} no ping or habit data — falling back "
          f"to {fb}")
    return fb


# ── Helpers ───────────────────────────────────────────────────────

# When a bracket series counts as REVERSED, over a ranked_series row aliased
# `rs`: ONE condition for the four reads that hold back a place (the played
# reset final, its last look, the completion filler and the filler's recheck).
# A ban once voided every 'active' series of the player, a tournament's too, and
# a match decided by a forfeit leaves its series 'active' (the bracket row owns
# the outcome): such a void says nothing about the bracket, and reading it as a
# reversal took the winner's place, gold and XP away. No ban writes it on a
# series a match names any more (main._ban_void_apply); the rows stay. BOTH words
# of the ban are asked for: a completed series an admin reversed keeps
# 'completed' whatever reason was typed, and a void with no reason counts as
# reversed (IS NOT TRUE).
_SERIES_BAN_VOIDED_SQL = "(rs.status = 'abandoned' AND rs.invalidation_reason = 'member_banned')"
_SERIES_REVERSED_SQL = "(rs.invalidated_at IS NOT NULL AND " + _SERIES_BAN_VOIDED_SQL + " IS NOT TRUE)"


async def _player_id_banned(db: AsyncSession, player_id) -> str:
    """A non-empty answer means the caller refuses or leaves the player out:
    `banned` (an active ban) or `removed` (the account was deleted); the
    empty string means the player may go on. Round-18 find 2: tournaments
    create RankedSeries rows and sct-* rooms, so they are formation surfaces
    under the no-new-pairing-after-ban invariant.

    ONE statement reads the players row by id: its
    deletion mark (deleted_at) beside the ban word of the steam id that same
    row carries, so the mark and the ban come from one snapshot. A caller
    holds an id read in an earlier statement, and the account deletion
    rewrites the row in place (steam_id `deleted_<hex>`, deleted_at set):
    a ban join on that row alone finds no ban and would read "may go on".
    `removed` is said whenever the mark stands, whatever ban stands
    or stood under the account's former id. `player_id` None, or no row by
    that id: the empty string, as before. Inline query: importing main's
    helper would be circular. "Active" is the one definition,
    models.player_ban_active_sql: a ban past its end reads as lifted."""
    if player_id is None:
        return ""
    row = (await db.execute(text(
        "SELECT p.deleted_at IS NOT NULL AS removed,"
        " EXISTS (SELECT 1 FROM player_bans pb WHERE pb.steam_id = p.steam_id"
        " AND " + player_ban_active_sql("pb") + ") AS banned"
        " FROM players p WHERE p.id = :pid"
    ), {"pid": player_id})).mappings().first()
    if row is None:
        return ""
    if row["removed"]:
        return "removed"
    if row["banned"]:
        return "banned"
    return ""


# ONE eligibility domain for a tournament's quorum (Discord fix round 4, fix
# 3; Codex round 3 LOW 3), and it is the lock's, because the lock is the code
# that acts: an entrant counts when it holds a CONFIRMED signup (is_speculative
# FALSE) and carries no active ban - the roster lock_tournament brackets.
# _ELIGIBLE_ENTRANT_SQL is that predicate over a tournament_signups row aliased
# `ts`, and _eligible_entrant_ids answers "who counts" with it. Every quorum
# surface reads one or the other: the slot tally below (/tournaments/current's
# time_slot_tallies - the in-game tab and every Discord line built from it,
# the FAQ and the bot's availability-DM decision among them), the agreement
# announcement, lock_tournament's signup gate, slot decision and post-kick
# recheck, the push-back sentence, the availability-notice queue and the
# notice feed's recheck (main.py), and the force-start quorum
# (_check_and_trigger_force_start) with the force_vote_count /current shows
# beside it (fence r3 find 4, r4 find 7). Round 3's tally also counted speculative
# entrants' votes while the lock's gate required confirmed ones, so a surface
# could report a quorum the lock then refused. Recorded as the integrator's
# default (2026-09-30): tournament rules are Sid's, and he may change it.
_ELIGIBLE_ENTRANT_SQL = """ts.is_speculative = FALSE
       AND NOT EXISTS (SELECT 1 FROM player_bans pb
                        JOIN players bp ON bp.steam_id = pb.steam_id
                       WHERE bp.id = ts.player_id AND """ + player_ban_active_sql("pb") + """)"""

# A start-time vote counts when its voter is an eligible entrant and its slot
# is far enough out for the lock to pick it (MIN_SLOT_NOTICE_HOURS after the
# decision, less the hour of slack lock_tournament allows).
_ELIGIBLE_SLOT_TALLY_SQL = f"""
    SELECT v.slot_ts, COUNT(*) AS votes
      FROM tournament_time_votes v
      JOIN tournament_signups ts ON ts.tournament_id = v.tournament_id
                                AND ts.player_id = v.player_id
     WHERE v.tournament_id = :tid AND v.slot_ts >= :min_start
       AND {_ELIGIBLE_ENTRANT_SQL}
     GROUP BY v.slot_ts
     ORDER BY v.slot_ts
"""


async def _eligible_entrant_ids(db: AsyncSession, tournament_id) -> set:
    """The players who count toward the tournament's quorum
    (_ELIGIBLE_ENTRANT_SQL): the confirmed, unbanned entrants."""
    rows = (await db.execute(text(
        "SELECT ts.player_id FROM tournament_signups ts"
        f" WHERE ts.tournament_id = :tid AND {_ELIGIBLE_ENTRANT_SQL}"), {"tid": tournament_id})).all()
    return {r[0] for r in rows}


async def _eligible_slot_tallies(db: AsyncSession, tournament_id, now: datetime) -> list:
    """[(slot_ts, votes)] in slot order: every slot's count of eligible votes
    as of `now` (_ELIGIBLE_SLOT_TALLY_SQL)."""
    min_start = now + timedelta(hours=MIN_SLOT_NOTICE_HOURS - 1)
    rows = (await db.execute(text(_ELIGIBLE_SLOT_TALLY_SQL),
                             {"tid": tournament_id, "min_start": min_start})).all()
    return [(r.slot_ts, int(r.votes)) for r in rows]


async def _get_player_by_steam(db: AsyncSession, steam_id: str) -> Player:
    result = await db.execute(select(Player).where(Player.steam_id == steam_id))
    player = result.scalar_one_or_none()
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")
    return player


async def _get_tournament(db: AsyncSession, tournament_id: uuid.UUID) -> Tournament:
    result = await db.execute(select(Tournament).where(Tournament.id == tournament_id))
    t = result.scalar_one_or_none()
    if not t:
        raise HTTPException(status_code=404, detail="Tournament not found")
    return t


def _offered_time_slots(default_start_ts: datetime) -> List[datetime]:
    """8 discrete slots at 6-hour intervals within ±24h of default_start_ts.
    Returns e.g. [default-24h, default-18h, ..., default, ..., default+18h].
    The default_start_ts itself is always one of the 8 options."""
    slots = []
    for offset_h in (-24, -18, -12, -6, 0, 6, 12, 18):
        slots.append(default_start_ts + timedelta(hours=offset_h))
    return slots


async def _replace_time_votes(db: AsyncSession, t: Tournament, player_id, slots) -> None:
    """Validate + replace-set a player's time votes. The ONE write path for
    tournament_time_votes (signup AND /time-vote) so the two can't drift.
    Rules: at least one slot (voting is mandatory — an empty set would get
    the player silently kicked at lock), slots must be offered AND still in
    the future (with lock_at = default-48h all offered slots are post-lock
    during normal voting; the future filter is defense-in-depth for late
    ticks and clock skew). Deduped — a repeated slot in the request would
    violate the PK."""
    now = datetime.now(timezone.utc)
    slots = list(slots or [])
    if not slots:
        # The parenthetical is for pre-update clients (their signup carries
        # no slots at all — they can't see the time picker until they update).
        raise HTTPException(
            status_code=400,
            detail="Pick at least one start time you can make "
                   "(no time picker? update the mod: launch ROUNDS, quit, launch again)")
    offered = {s for s in _offered_time_slots(t.default_start_ts) if s > now}
    bad = [s for s in slots if s not in offered]
    if bad:
        raise HTTPException(status_code=400, detail=f"Invalid or past slot(s): {bad}")
    await db.execute(delete(TournamentTimeVote).where(and_(
        TournamentTimeVote.tournament_id == t.id,
        TournamentTimeVote.player_id == player_id)))
    for slot in set(slots):
        db.add(TournamentTimeVote(
            tournament_id=t.id, player_id=player_id, slot_ts=slot))


async def _recompute_player_penalty(db: AsyncSession, player_id: uuid.UUID) -> float:
    """Rolling 90-day show rate with linear decay.
      raw_penalty = sum(decay(age) for each miss) / sum(decay(age) for each signup)
      decay(d) = max(0, 1 - d/90)
    A seat out by a ban (disqualified_at) is a signup, never a miss; so is a
    seat from the waiting list whose player was not told in time.
    Upserts the cache row, returns the numeric penalty pct (0..1)."""
    # The no-show sweep sets `forfeited` on the signup object and calls this at
    # once. The count below is a text statement, and a session sends its pending
    # changes by itself before an ORM statement only (SQLAlchemy 2.0), so they
    # are sent here: without this the stored rate is one miss behind the no-show
    # it is computed for. No write and no lock is added: the upsert at the end,
    # an ORM statement, sent the same changes, after the count.
    await db.flush()
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=90)
    # A seat that came from the waiting list after the lock (_tell_called_up) is a miss only when
    # its message was sent before the end of the match that marked it: the last one that was open
    # (started_at) and lost by a forfeit. One given up before it left no mark, and the matches of a
    # marked seat end as they open. A refused or given-up message has delivered_at too, with
    # undeliverable beside it. The end is written before the mark, and the flush above sent it, so
    # a later count from the same rows agrees. Without such an end no message was in time: no miss.
    q = text("""
        SELECT ts.signed_up_at,
               (ts.forfeited AND ts.disqualified_at IS NULL AND NOT EXISTS (
                    SELECT 1 FROM tournament_notices tn
                      LEFT JOIN pending_dms d
                        ON d.id = CAST(CAST(tn.payload AS jsonb) ->> 'dm_id' AS bigint)
                     WHERE tn.tournament_id = ts.tournament_id AND tn.player_id = ts.player_id
                       AND tn.notice_type = 'called_up'
                       AND (d.delivered_at IS NULL OR d.undeliverable
                            OR d.delivered_at >= COALESCE((
                               SELECT MAX(tm.ended_at) FROM tournament_matches tm
                                WHERE tm.tournament_id = ts.tournament_id AND tm.started_at IS NOT NULL
                                  AND (tm.p1_signup_id = ts.id OR tm.p2_signup_id = ts.id)
                                  AND (tm.status = 'double_forfeit' OR (tm.status = 'forfeit'
                                       AND tm.winner_signup_id IS DISTINCT FROM ts.id))), '-infinity'))
               )) AS missed
        FROM tournament_signups ts
        WHERE ts.player_id = :pid AND ts.signed_up_at >= :cutoff
    """)
    rows = (await db.execute(q, {"pid": player_id, "cutoff": cutoff})).all()
    total_weight = 0.0
    miss_weight = 0.0
    signups_90d = 0
    missed_90d = 0
    latest_signup_at = None
    no_show_last_at = None
    for signed_up_at, forfeited in rows:
        age_d = (now - signed_up_at).total_seconds() / 86400
        w = max(0.0, 1.0 - age_d / 90.0)
        if w <= 0:
            continue
        total_weight += w
        signups_90d += 1
        if latest_signup_at is None or signed_up_at > latest_signup_at:
            latest_signup_at = signed_up_at
        if forfeited:
            miss_weight += w
            missed_90d += 1
            if no_show_last_at is None or signed_up_at > no_show_last_at:
                no_show_last_at = signed_up_at
    pct = (miss_weight / total_weight) if total_weight > 0 else 0.0

    stmt = pg_insert(PlayerTournamentPenalty).values(
        player_id=player_id,
        cached_penalty_pct=pct,
        signups_90d=signups_90d,
        missed_90d=missed_90d,
        latest_signup_at=latest_signup_at,
        no_show_last_at=no_show_last_at,
        updated_at=now,
    ).on_conflict_do_update(
        index_elements=[PlayerTournamentPenalty.player_id],
        set_={
            "cached_penalty_pct": pct,
            "signups_90d": signups_90d,
            "missed_90d": missed_90d,
            "latest_signup_at": latest_signup_at,
            "no_show_last_at": no_show_last_at,
            "updated_at": now,
        },
    )
    await db.execute(stmt)
    return pct


async def _player_id_out(db: AsyncSession, player_id, at: datetime) -> str:
    """_player_id_banned's two words for a match's deadline `at`: `removed` for a
    deleted account, whenever that was; `banned` when a ban was in force AT that
    moment. The ban's row answers it by its own start, end and lifting, which an
    ended or lifted ban keeps, so a late tick decides as a prompt one would: a
    ban that ended after the deadline counts, one that began after it does not."""
    row = (await db.execute(text(
        "SELECT p.deleted_at IS NOT NULL AS removed,"
        " EXISTS (SELECT 1 FROM player_bans pb WHERE pb.steam_id = p.steam_id"
        " AND " + player_ban_active_sql("pb", "CAST(:at AS timestamptz)") + ") AS banned"
        " FROM players p WHERE p.id = :pid"
    ), {"pid": player_id, "at": at})).mappings().first()
    if row is None:
        return ""
    return "removed" if row["removed"] else "banned" if row["banned"] else ""


def _real_deadline(m: TournamentMatch) -> datetime:
    """When the time of this open match is over. The Forfeit button pulls
    ready_deadline_at to now, so that the sweep comes at once; the deadline
    itself stays on the row. An async match has it in deadline_at (an extension
    moves both). A match with a start time has none there: it was opened at
    started_at for MATCH_READY_GRACE_SECONDS * 2, at both places that open one."""
    kept = m.deadline_at
    if kept is None and m.started_at is not None:
        kept = m.started_at + timedelta(seconds=MATCH_READY_GRACE_SECONDS * 2)
    return m.ready_deadline_at if kept is None else max(kept, m.ready_deadline_at)


def _ban_moment(m: TournamentMatch) -> Optional[datetime]:
    """The moment for which this match asks about a ban, while it is open and when
    it gives a place: its real deadline, or its own end when it ended before that (a
    concession). So a ban that began after that moment does not cost the place the
    match gives. In one case a ban costs the place and not the match: who goes on by
    a concession before the deadline while he is banned keeps the match (no ban
    counts in it yet) and gets no place from it. A match that never had a deadline
    has its end alone; None when it has neither. The long ask of tournament_noshow
    asks at the end of its own stage, which comes after both."""
    due = None if m.ready_deadline_at is None else _real_deadline(m)
    return min((at for at in (due, m.ended_at) if at is not None), default=None)


IN_PLAY_MINUTES = 45   # the time after a game of a match's series in which no timer decides the match


async def _game_just_ended(db: AsyncSession, m: TournamentMatch) -> bool:
    """A game of this match's series ended within IN_PLAY_MINUTES: the pair is
    likely between two games. The one read of it, for the overdue sweep and for
    tournament_noshow. It holds the TIMERS: whatever decides because time ran out
    and somebody is away. It does not hold a concession, a ban or a removed
    account, nor, in the short ask, an organizer's choice or two equal answers:
    those wait for a running fight at most. A voided game holds nothing."""
    if m.series_id is None:
        return False
    return (await db.execute(text(
        "SELECT 1 FROM matches WHERE series_id = CAST(:sid AS uuid) AND invalidated_at IS NULL"
        "   AND ended_at > clock_timestamp() - make_interval(mins => CAST(:mins AS int)) LIMIT 1"),
        {"sid": str(m.series_id), "mins": IN_PLAY_MINUTES})).first() is not None


def _seat_is_there(sig, now: datetime) -> bool:
    """The seat has the game open: its last ready beat is no older than
    READY_STALE_SECONDS. The one test of it for whoever may mark a seat as
    absent: _resolve_overdue_match, and tournament_noshow._write_result. With a
    match's deadline for `now` it says who was there as that went off, or came
    later (tournament_noshow.enter_fallen_silent)."""
    return bool(sig and sig.ready_at and (now - sig.ready_at).total_seconds() <= READY_STALE_SECONDS)


class _Seen(NamedTuple):
    """What the decision of a match rests on, all of it from one statement (_evidence).
    The dict and the two sets go by the signup's id, as text."""
    at: datetime            # the decision's one moment
    over: bool              # the time asked about has come by then
    words: dict             # `removed`; `banned`: a ban was in force AT the time asked about; or ""
    banned: frozenset       # who is banned at `at`
    kept_away: frozenset    # whom a ban keeps, or just now kept, from sending a beat

    def word(self, sig) -> str:
        return "" if sig is None else self.words.get(str(sig.id), "")


async def _evidence(db: AsyncSession, p1, p2, due: Optional[datetime]) -> _Seen:
    """THE ONE READING for whatever decides a match by time, by a ban or by who is
    there: the overdue sweep, both asks (tournament_noshow._step) and a late Yes. Not a
    game's report: a game that both were free to play counts until the match is closed.
    One statement gives the wall clock, the ready beats and the bans, so they belong to
    one moment, and that moment is the end the caller writes. `due` is the time asked
    about: the match's real deadline, or the end of a long ask's stage. The bans answer
    by their rows' own start, end and lifting, so a late tick decides as a prompt one
    would. The caller has the match's row and asked for the accounts' keys just before
    (_a_ban_is_being_written): then every ban dated until this moment is committed. The
    beats go onto the signups themselves, for _seat_is_there."""
    rows = (await db.execute(text(
        "WITH moment AS MATERIALIZED (SELECT c.t, c.t - make_interval(secs => CAST(:beat AS double precision)) AS back"
        " FROM (SELECT clock_timestamp() AS t) c)"
        " SELECT moment.t, s.id, s.ready_at, p.deleted_at IS NOT NULL AS removed,"
        " EXISTS (SELECT 1 FROM player_bans pb WHERE pb.steam_id = p.steam_id"
        " AND " + player_ban_active_sql("pb", "CAST(:due AS timestamptz)") + ") AS banned_due,"
        " EXISTS (SELECT 1 FROM player_bans pb WHERE pb.steam_id = p.steam_id"
        " AND " + player_ban_active_sql("pb", "moment.t") + ") AS banned_now,"
        " EXISTS (SELECT 1 FROM player_bans pb WHERE pb.steam_id = p.steam_id AND pb.banned_at <= moment.t"
        " AND (pb.banned_at > moment.back OR " + player_ban_active_sql("pb", "moment.back") + ")) AS kept_away"
        " FROM moment LEFT JOIN (tournament_signups s JOIN players p ON p.id = s.player_id)"
        " ON s.id = ANY(CAST(:ids AS uuid[]))"
    ), {"beat": float(READY_STALE_SECONDS), "due": due,
        "ids": [str(s.id) for s in (p1, p2) if s is not None]})).mappings().all()
    at = rows[0]["t"]
    over = due is not None and due <= at
    seats = {str(r["id"]): r for r in rows if r["id"] is not None}
    for sig in (p1, p2):
        if isinstance(sig, TournamentSignup) and str(sig.id) in seats:
            set_committed_value(sig, "ready_at", seats[str(sig.id)]["ready_at"])
    return _Seen(at, over,
                 {i: "removed" if r["removed"] else "banned" if over and r["banned_due"] else ""
                  for i, r in seats.items()},
                 frozenset(i for i, r in seats.items() if r["banned_now"] and not r["removed"]),
                 frozenset(i for i, r in seats.items() if r["kept_away"] and not r["removed"]))


def _away_by_a_later_ban(seen: _Seen, sig: TournamentSignup) -> bool:
    """The seat is banned at the moment of the decision, or was for any part of the
    READY_STALE_SECONDS before it, by a ban that this match's deadline did not
    count: whoever it counted against is out before any seat is marked as absent.
    The ban ended the account's sessions, so the game could not send a beat that
    still counts, and being away says nothing. The seat loses this match only: no
    mark, no miss; the deadline of its next match asks about the ban again. A
    removed account is out by its own rule."""
    return str(sig.id) in seen.kept_away


async def _a_ban_is_being_written(db: AsyncSession, *sigs) -> bool:
    """A ban of one of these seats' accounts is on its way: the caller leaves the match
    to the next tick. A ban is dated and committed under the account's identity key,
    held alone. Here the keys are taken shared and without a wait, and kept until this
    transaction ends: with all of them held, every ban dated until now is in the reads
    that follow, and the next one is dated after the decision."""
    held = (await db.execute(text(
        "SELECT pg_try_advisory_xact_lock_shared(hashtext(p.steam_id)) FROM players p"
        " WHERE p.id = ANY(CAST(:ids AS uuid[]))"),
        {"ids": [str(s.player_id) for s in sigs if s is not None]})).scalars().all()
    return not all(held)


def _one_banned_since(seen: _Seen, p1, p2) -> tuple:
    """For a match that is open behind its real deadline and whose deadline found
    neither seat out: ("later", "") or ("", "later") when exactly one of the two is
    banned at the decision's one moment, else ("", ""): two bans that end one
    after the other are never "one of the two". While that ban runs no game of the
    pair is taken, so there is nothing left to wait for: the other one goes on by a
    forfeit at the next tick, wherever he is and before the time after a game
    (_game_just_ended). Who is banned loses this match only (_away_by_a_later_ban).
    With both of them banned the match is decided as if neither were. The one rule
    for the overdue sweep and for the short ask (tournament_noshow._step)."""
    late1, late2 = str(p1.id) in seen.banned, str(p2.id) in seen.banned
    return ("", "") if late1 == late2 else ("later", "") if late1 else ("", "later")


def _disqualify(sig: TournamentSignup, at: datetime) -> None:
    """Out of the tournament: the account was refused as a match's deadline went
    off (Sid, 22 Dec 2026: any ban does, whatever its length). `forfeited` is the
    word every later match, place and board reads, and nothing sets it back;
    disqualified_at says that it was no no-show, so the miss count leaves it out.
    A seat already marked as absent stays a miss."""
    if not sig.forfeited:
        sig.forfeited = True
        sig.disqualified_at = at


async def _recompute_speculation(db: AsyncSession, tournament_id: uuid.UUID) -> None:
    """Re-sort all signups for a tournament by (penalty ASC, signed_up_at ASC)
    and mark rows beyond max_players as speculative. Runs on every signup/unsignup."""
    t = await _get_tournament(db, tournament_id)
    q = select(TournamentSignup).where(TournamentSignup.tournament_id == tournament_id)
    rows = (await db.execute(q)).scalars().all()
    rows_sorted = sorted(rows, key=lambda r: (r.penalty_at_signup, r.signed_up_at))
    for i, r in enumerate(rows_sorted):
        r.is_speculative = i >= t.max_players
    # Session flush on return; caller commits.


async def _get_signup_for(db: AsyncSession, tournament_id: uuid.UUID, player_id: uuid.UUID) -> Optional[TournamentSignup]:
    q = select(TournamentSignup).where(
        and_(TournamentSignup.tournament_id == tournament_id,
             TournamentSignup.player_id == player_id)
    )
    return (await db.execute(q)).scalar_one_or_none()


async def _queue_channel_post(db: AsyncSession, content: str,
                              contain: bool = True) -> None:
    """Queue a Discord post on the pending_channel_posts bus (v1.32). Rides
    the CALLER's session/transaction so the post commits (or rolls back)
    together with the event it announces.

    `contain=True` (the default, and the original behaviour) is for a post that
    decorates an event which stands on its own: a signup is still a signup if
    the feed never hears about it, so a failure here is savepointed and
    swallowed. The feed is a BUS — if inserting on it fails persistently it
    fails for every producer, and no single producer should be the one that
    hard-blocks on it.

    `contain=False` raises instead, so the caller's own unit of work goes back
    with it. Exactly ONE caller needs that, and not because its post is
    important: `_maybe_announce_sync_agreement` holds a ONE-SHOT marker in the
    same breath, so a post that fails while the claim commits does not merely
    lose an announcement, it makes the announcement unrepeatable for ever (r3
    HIGH). It calls this from inside a savepoint of its own, which is what makes
    the all-or-nothing actually hold; there is no `contain=False` caller that
    does not, and adding one without a savepoint would be a rollback that
    reaches further than intended (r4 finding)."""
    if not contain:
        await db.execute(text(
            "INSERT INTO pending_channel_posts (channel_id, content) VALUES (:c, :t)"
        ), {"c": str(TOURNAMENT_FEED_CHANNEL_ID), "t": content[:1900]})
        return
    try:
        async with db.begin_nested():
            await db.execute(text(
                "INSERT INTO pending_channel_posts (channel_id, content) VALUES (:c, :t)"
            ), {"c": str(TOURNAMENT_FEED_CHANNEL_ID), "t": content[:1900]})
    except Exception as e:
        print(f"[TOURNAMENT] channel post queue failed: {e}")


async def _confirmed_count(db: AsyncSession, tournament_id: uuid.UUID) -> int:
    """Count of confirmed (non-speculative) signups. Autoflush makes pending
    in-session signup/speculation mutations visible to this query."""
    # Savepointed (#235): the feed-post callers swallow a failure here, and a
    # swallowed statement error would otherwise abort the caller's whole
    # transaction. The exception still propagates to whatever handler the
    # caller has — only the poisoning is contained.
    async with db.begin_nested():
        return (await db.execute(
            select(func.count()).select_from(TournamentSignup).where(and_(
                TournamentSignup.tournament_id == tournament_id,
                TournamentSignup.is_speculative == False,  # noqa: E712
            ))
        )).scalar() or 0


async def _confirmed_mentions(db: AsyncSession, tournament_id: uuid.UUID) -> str:
    """'<@id> <@id> ...' for every confirmed signup. discord_id is gated at
    signup time so it's effectively always present; missing ones are skipped."""
    # Savepointed (#235) because a caller MAY swallow, not because they all do:
    # a swallowed statement error would otherwise abort the caller's whole
    # transaction. The exception always propagates — only the poisoning is
    # contained — and what happens to it after that is the caller's decision.
    # `_push_back` swallows it (the date moves whether or not the feed hears);
    # `_maybe_announce_sync_agreement` lets it abandon the announcement before
    # any claim is taken. Saying "every caller swallows" was true when it was
    # written and stopped being true in this same batch (r4 finding).
    async with db.begin_nested():
        rows = (await db.execute(
            select(Player.discord_id)
            .join(TournamentSignup, TournamentSignup.player_id == Player.id)
            .where(and_(
                TournamentSignup.tournament_id == tournament_id,
                TournamentSignup.is_speculative == False,  # noqa: E712
            ))
        )).scalars().all()
    # The one place the api writes a user mention into a channel post
    # (BOT-TEXT-ESCAPE-1): only a stored Discord id, and only one that is all
    # ASCII digits, so nothing a person typed can become or add a mention.
    return " ".join(f"<@{d}>" for d in rows if d and str(d).isascii() and str(d).isdigit())


# Row 32's start rule, the server's half (Discord fix round 3, item 6). A
# sync tournament starts only when min_players players agree on ONE offered
# start time - signing up is not agreeing - so every channel line the server
# composes about a sync tournament in voting (the signup-count line and the
# push-back) carries the one sentence below, built by _tsync_rule from the
# lock's own eligible tally (_eligible_slot_tallies). The bot builds the same
# sentence for the lines it composes (discord_bot.py _tsync_rule; the bot
# image carries discord_bot.py alone, so it cannot import this module):
# test_row32_e_the_server_states_the_bots_start_rule_sentence_byte_for_byte
# pins the two byte-equal over every progress shape. ASCII only.
TSYNC_VOTE_HOW = "Vote for every time you can make in F5 -> Tournaments."


def _tsync_times(slots: list) -> str:
    """The tied top slots (unix seconds, in order) as one phrase: '<A>',
    '<A> or <B>', or '<A> or N other times'."""
    shown = [f"<t:{slot}:F>" for slot in slots]
    if len(shown) <= 2:
        return " or ".join(shown)
    return f"{shown[0]} or {len(shown) - 1} other times"


def _tsync_rule(min_players: int, tallies: Optional[list] = None) -> str:
    """The start rule in one sentence and, given the eligible tally
    [(slot_ts, votes)], how far the vote has got."""
    rule = f"It starts when {min_players} players agree on one start time"
    if tallies is None:
        return f"{rule}."
    top = max((votes for _slot, votes in tallies), default=0)
    slots = sorted(int(slot.timestamp()) for slot, votes in tallies if top and votes == top)
    if top <= 0 or not slots:
        progress = f"0 of {min_players} agree on a time so far"
    elif top < min_players:
        progress = f"{top} of {min_players} agree on {_tsync_times(slots)} so far"
    else:
        progress = f"{top} players agree on {_tsync_times(slots)} so far - enough to lock it"
    return f"{rule}: {progress}."


def _signup_count_line(t: Tournament, confirmed: int, tallies: Optional[list] = None) -> str:
    """The shared '( n / max ) players have entered ...' feed line. Async
    tournaments start the moment signups close, so they get the signup-close
    time instead of a start time. A sync tournament still in voting states
    the start rule with its eligible tally (`tallies`, row 32) and how to
    vote; once locked it names the start time the vote decided."""
    line = (f"( {confirmed} / {t.max_players} ) players have entered the "
            f"{_kind_label(t.kind)} tournament. ")
    if t.kind != "async" and t.status == "voting":
        return (line + f"{_tsync_rule(t.min_players, tallies)} {TSYNC_VOTE_HOW} "
                f"Default start: {_dts(t.default_start_ts)}.")
    line += f"{t.min_players} players required to start. "
    if t.kind == "async":
        line += f"Signups close {_dts(t.lock_at)}."
    else:
        # Locked tournaments have a vote-resolved scheduled_start_ts that can
        # differ from the pre-vote default — announce the time players will
        # actually play at (adversarial review fix).
        line += f"Current start time is {_dts(t.scheduled_start_ts or t.default_start_ts)}."
    return line


async def _signup_count_line_now(db: AsyncSession, t: Tournament, confirmed: int) -> str:
    """_signup_count_line with the eligible tally read now when the line
    states the start rule (a sync tournament in voting)."""
    tallies = None
    if t.kind != "async" and t.status == "voting":
        tallies = await _eligible_slot_tallies(db, t.id, datetime.now(timezone.utc))
    return _signup_count_line(t, confirmed, tallies)


def _bracket_tag(side: Optional[str]) -> str:
    return {"W": "WB", "L": "LB", "GF": "GF", "GF_RESET": "GF Reset", "TP": "TP"}.get(side or "", side or "")


def _round_label(side: Optional[str], rnd) -> str:
    """Human bracket-position label ("Winners R2", "Losers R1", "Grand Final").

    Shared composer for every tournament tag surface (preflight response,
    /series/recent feed rows, completion-notice payloads) so the label can
    never drift between the in-game banner and the Discord post (#152/#329).
    ASCII ONLY — the preflight copy renders in-game and Gravity's SDF atlas
    has no em-dash/bullet glyphs (#47)."""
    if side == "GF":
        return "Grand Final"
    if side == "GF_RESET":
        return "Grand Final Reset"
    if side == "TP":
        return "Third-Place Match"
    if side == "L":
        return f"Losers R{rnd}"
    return f"Winners R{rnd}"


def _compute_progress_labels(tournament: Tournament, all_matches: list, with_organizers=frozenset()) -> dict:
    """For each signup_id in the bracket, return a one-word label that describes
    where they are in the tournament. Called in the /current response builder
    so it runs once per request, not per signup row. `with_organizers`: the ids
    of the matches that wait for an organizer (tournament_noshow.py)."""
    # Group matches by signup (each match contributes to p1 and p2).
    by_sig: dict[uuid.UUID, list] = {}
    for m in all_matches:
        for sid in (m.p1_signup_id, m.p2_signup_id):
            if sid is None: continue
            by_sig.setdefault(sid, []).append(m)
    labels: dict[uuid.UUID, str] = {}
    _SIDE_CHRONO = {"GF": 1, "GF_RESET": 2, "TP": 1}
    for sid, matches in by_sig.items():
        # Chronology, not raw round numbers (Aug 17 review F6): the grand
        # final is numbered wb_final+1, which in a 16-player bracket is LOWER
        # than the last LB rounds — a raw round sort made the reverse scan
        # pick "won LB R6" over "lost GF R5" and label the runner-up
        # "advanced". Finals sides always sort after W/L rounds; within one
        # round number a player's L match always postdates their W match
        # (losers DROP into the LB), so the tertiary key pins that order
        # instead of trusting the database's return order (round-2 f15).
        matches.sort(key=lambda m: (_SIDE_CHRONO.get(m.bracket_side, 0),
                                    m.round,
                                    1 if m.bracket_side == "L" else 0))
        # Pending / scheduled / ready / active match the player still has to
        # play ('scheduled' = the between-rounds break — without it here, a
        # player in a break would read "eliminated", and the LB champ would
        # read CHAMPION while the GF bracket-reset sat unplayed).
        next_m = next((m for m in matches
                       if m.status in ("ready", "active", "pending", "scheduled", "noshow_ask")
                       and m.winner_signup_id is None), None)
        if next_m is not None:
            labels[sid] = ("waiting for an organizer" if next_m.id in with_organizers
                           else f"{_bracket_tag(next_m.bracket_side)} R{next_m.round}")
            continue
        # No pending match — either eliminated or finished in top 3. Walk
        # backward through completed matches to find their final outcome.
        last_m = None
        for m in reversed(matches):
            if m.status in ("completed", "forfeit", "double_forfeit", "bye_auto"):
                last_m = m
                break
        if last_m is None:
            labels[sid] = "signed up"
            continue
        won = last_m.winner_signup_id == sid
        if won and last_m.status == "double_forfeit":
            # Phase B b2 find 5: the double-forfeit "winner" is a
            # bookkeeping carrier — mutual no-show or mutual concession —
            # and "won by forfeit"/"advanced" painted them as a victor
            # beside a bare "--" medal. One neutral label.
            labels[sid] = "mutual forfeit"
        elif won:
            # Won their last match but nothing pending → tournament over for them
            # as a winner. In double-elim the GF / GF_RESET winner is CHAMPION —
            # but only a series-DECIDED one here (round-2 f8): "CHAMPION [FF]"
            # beside a bare "--" medal cell was a contradiction on the popup.
            # Since the Aug 22 lifecycle pass, a forfeit-decided final DOES
            # mint its podium at tournament completion — those winners get
            # CHAMPION through the placed_rank==1 override downstream; this
            # label is the pre-completion / provenance-vetoed fallback.
            if last_m.bracket_side in ("GF", "GF_RESET"):
                labels[sid] = ("CHAMPION" if last_m.status == "completed"
                               else "won by forfeit")
            else:
                labels[sid] = "advanced"  # rare: won a match but no next — transient state
        else:
            # Lost their last match. For double-elim, losing the LB final or
            # GF (without bracket-reset) → 2nd/3rd place; losing earlier = eliminated.
            labels[sid] = f"eliminated {_bracket_tag(last_m.bracket_side)} R{last_m.round}"
    return labels


async def _build_current_response(db: AsyncSession, t: Tournament, caller_player: Optional[Player]) -> TournamentCurrentResponse:
    # Signups + display names
    sq = text("""
        SELECT s.id, p.id AS player_id, p.steam_id, p.display_name,
               s.signed_up_at, s.is_speculative,
               s.seed, s.penalty_at_signup, s.ready_at, s.forfeited, s.placed_rank,
               s.cached_elo_at_lock, gr.rating AS live_rating,
               si.name AS title_name, si.preview_color AS title_color,
               si.sku AS title_sku
        FROM tournament_signups s
        JOIN players p ON p.id = s.player_id
        LEFT JOIN glicko_ratings gr ON gr.player_id = p.id
        LEFT JOIN shop_items si ON si.id = p.active_title_id
        WHERE s.tournament_id = :tid
        -- Seed order (Aug 13 item 6). The client renders "#{seed}" beside every
        -- entrant, so returning them in SIGNUP order made the list read as
        -- shuffled. Seeds are only assigned at lock, and only to the confirmed
        -- roster, so NULLS LAST keeps speculatives below the bracket and leaves
        -- the pre-lock ordering byte-for-byte what it was.
        ORDER BY s.seed NULLS LAST,
                 s.is_speculative, s.penalty_at_signup, s.signed_up_at
    """)
    rows = (await db.execute(sq, {"tid": t.id})).all()
    now = datetime.now(timezone.utc)

    # Title/rank resolution shares main.py's helpers (#111 — a raw
    # 'Current Rank' sku must render as the live tier, never the literal
    # shop-item name). Function-local import: main.py imports this router at
    # module load, so a top-level import would be circular; by request time
    # main is fully loaded and this resolves from sys.modules.
    # Podium maps wired too (review F15: without them every equipped podium
    # title resolved to nothing here); their keys are str(player_id).
    import main as _main
    _rank_color_table = await _main._rank_colors(db)
    _pmap, _pmap2, _pmapf = await _main._podium_maps_for(
        db, (r.title_sku for r in rows))

    # Compute per-signup bracket progress labels (only meaningful once the
    # tournament is running/completed — voting/locked phases have no play yet).
    progress_labels: dict = {}
    if t.status in ("running", "completed"):
        allmq = select(TournamentMatch).where(TournamentMatch.tournament_id == t.id)
        import tournament_noshow as _noshow  # late: the module imports this one
        progress_labels = _compute_progress_labels(t, (await db.execute(allmq)).scalars().all(),
                                                   await _noshow.with_organizers(db, t.id))

    signups = []
    for r in rows:
        _title, _tcolor = _main._display_title_sync(
            _rank_color_table, r.title_sku, r.title_name, r.title_color,
            r.live_rating,
            podium_pos=_pmap.get(str(r.player_id)),
            podium_pos_2v2=_pmap2.get(str(r.player_id)),
            podium_pos_ffa=_pmapf.get(str(r.player_id)))
        # Locked elo when seeded (stable beside the seed numbers), live
        # rating during voting. None when the player has never been rated.
        _rating = r.cached_elo_at_lock if r.cached_elo_at_lock is not None else r.live_rating
        signups.append(TournamentSignupEntry(
            signup_id=r.id,
            steam_id=r.steam_id,
            display_name=r.display_name,
            signed_up_at=r.signed_up_at,
            is_speculative=r.is_speculative,
            seed=r.seed,
            penalty_at_signup=r.penalty_at_signup,
            ready=(r.ready_at is not None and (now - r.ready_at).total_seconds() <= READY_STALE_SECONDS),
            forfeited=r.forfeited,
            placed_rank=r.placed_rank,
            progress_label=progress_labels.get(r.id),
            rating=int(round(_rating)) if _rating is not None else None,
            title=_title,
            title_color=_tcolor,
        ))

    # Matches + opponent names
    mq = text("""
        SELECT m.id, m.round, m.bracket_side, m.slot_idx,
               m.p1_signup_id, m.p2_signup_id, m.prereq_match_ids,
               m.is_bye, m.status, m.series_id, m.winner_signup_id,
               m.ready_deadline_at, m.deadline_at, m.started_at, m.ended_at,
               m.photon_room_name, m.photon_region AS m_region,
               p1.display_name AS p1_name, p2.display_name AS p2_name,
               rs.p1_series_wins, rs.p2_series_wins,
               rs.player1_id AS rs_p1_player_id, s1.player_id AS s1_player_id
        FROM tournament_matches m
        LEFT JOIN tournament_signups s1 ON s1.id = m.p1_signup_id
        LEFT JOIN players p1 ON p1.id = s1.player_id
        LEFT JOIN tournament_signups s2 ON s2.id = m.p2_signup_id
        LEFT JOIN players p2 ON p2.id = s2.player_id
        LEFT JOIN ranked_series rs ON rs.id = m.series_id
        WHERE m.tournament_id = :tid
        ORDER BY m.round, m.bracket_side, m.slot_idx
    """)
    mrows = (await db.execute(mq, {"tid": t.id})).all()
    matches = []
    for r in mrows:
        # ranked_series stores p1/p2 by player_id; map back to signup_id ordering.
        p1w, p2w = None, None
        if r.series_id and r.rs_p1_player_id:
            if r.rs_p1_player_id == r.s1_player_id:
                p1w, p2w = r.p1_series_wins, r.p2_series_wins
            else:
                p1w, p2w = r.p2_series_wins, r.p1_series_wins
        matches.append(TournamentMatchEntry(
            match_id=r.id, round=r.round, bracket_side=r.bracket_side, slot_idx=r.slot_idx,
            p1_signup_id=r.p1_signup_id, p2_signup_id=r.p2_signup_id,
            p1_display_name=r.p1_name, p2_display_name=r.p2_name,
            prereq_match_ids=list(r.prereq_match_ids or []),
            is_bye=r.is_bye, status=r.status, series_id=r.series_id,
            winner_signup_id=r.winner_signup_id,
            p1_series_wins=p1w, p2_series_wins=p2w,
            ready_deadline_at=r.ready_deadline_at,
            deadline_at=r.deadline_at,
            started_at=r.started_at, ended_at=r.ended_at,
            photon_room_name=r.photon_room_name,
        ))

    # Caller-specific fields
    my_signup_id = None
    my_votes: List[datetime] = []
    my_force_at = None
    my_ready = False
    my_penalty = 0.0
    my_discord = False
    tallies: List[TournamentTimeSlotTally] = []
    if caller_player:
        my_discord = caller_player.discord_id is not None
        my_sig = await _get_signup_for(db, t.id, caller_player.id)
        if my_sig:
            my_signup_id = my_sig.id
            my_ready = (my_sig.ready_at is not None and
                        (now - my_sig.ready_at).total_seconds() <= READY_STALE_SECONDS)
        pen_row = (await db.execute(
            select(PlayerTournamentPenalty).where(PlayerTournamentPenalty.player_id == caller_player.id)
        )).scalar_one_or_none()
        my_penalty = pen_row.cached_penalty_pct if pen_row else 0.0
        # My time votes
        vq = select(TournamentTimeVote.slot_ts).where(and_(
            TournamentTimeVote.tournament_id == t.id,
            TournamentTimeVote.player_id == caller_player.id,
        ))
        my_votes = [row[0] for row in (await db.execute(vq)).all()]
        fq = select(TournamentForceVote.voted_at).where(and_(
            TournamentForceVote.tournament_id == t.id,
            TournamentForceVote.player_id == caller_player.id,
        ))
        my_force_at = (await db.execute(fq)).scalar_one_or_none()
        # Tallies are public (item 3): voting is mandatory at signup and the
        # lock needs min_players agreeing on ONE slot, so a pre-signup player
        # must see which slot is winning to coordinate. (The old
        # "only after the caller has voted" anti-snoop gate predates
        # mandatory voting and starved exactly the audience that needs the
        # data most.)
        # The lock's own tally (Discord fix round 3, item 3; round 4, fix 3):
        # _eligible_slot_tallies - a slot the lock could pick, the vote of a
        # confirmed entrant with no active ban - so "best time:
        # N/8" here, in the in-game tab (client topTally scans ALL tallies)
        # and in every Discord line built from this answer, is the count the
        # lock will honour.
        tallies = [TournamentTimeSlotTally(slot_ts=slot, votes=votes)
                   for slot, votes in await _eligible_slot_tallies(db, t.id, datetime.now(timezone.utc))]

    # Per-requester region (Aug 13). The top-level photon_region is the field
    # every client reads to decide which Photon region to force before joining
    # its match room, and the region is now PER MATCH — a bracket re-pairs every
    # round, so one tournament-wide value provably cannot serve every pair.
    #
    # Shaping this field to the CALLER's own live match is what makes clients
    # OLDER than this batch correct for free, through a field they already
    # parse, with no version gate. It is safe because /current is already
    # per-requester (it takes steam_id) and nothing caches it: the only layer in
    # front of the API is nginx, and backend/nginx/app.conf has a bare
    # `proxy_pass` with no `proxy_cache` (its one cache directive is
    # ssl_session_cache, which is TLS session resumption and holds no bodies).
    # If a response cache is ever put in front of this API, THIS field leaks
    # one player's region to another and both end up alone in their own room.
    #
    # Callers with no live match (spectators, the whole field pre-start) keep
    # the tournament-wide value — and async keeps nothing, because
    # _effective_match_region answers None for it.
    my_region = _effective_match_region(None, t.photon_region, t.kind)
    if my_signup_id is not None:
        _live = [r for r in mrows
                 if r.status in ("active", "ready", "scheduled", "noshow_ask")
                 and my_signup_id in (r.p1_signup_id, r.p2_signup_id)]
        if _live:
            # A player has at most one live match per bracket; sort anyway so
            # the answer is deterministic rather than result-order dependent.
            _prio = {"active": 0, "ready": 1, "scheduled": 2}
            _live.sort(key=lambda r: (_prio.get(r.status, 9), -(r.round or 0),
                                      r.slot_idx or 0))
            my_region = _effective_match_region(_live[0].m_region,
                                                t.photon_region, t.kind)

    # Force vote count: the TRIGGER's numerator, not raw rows (fence r4
    # find 7 + r5 find 4). A vote counts only when its voter is an eligible
    # entrant (_ELIGIBLE_ENTRANT_SQL, the one domain
    # _check_and_trigger_force_start judges its quorum on). Raw rows painted
    # "8/8" (or "17/16" with a speculative voter) on a button the server
    # refuses; a leave, a demotion or a ban now drops the vote from this
    # count the same way the trigger ignores it.
    fvc = (await db.execute(text(
        "SELECT COUNT(*) FROM tournament_force_votes v"
        "  JOIN tournament_signups ts ON ts.tournament_id = v.tournament_id"
        "                            AND ts.player_id = v.player_id"
        f" WHERE v.tournament_id = :tid AND {_ELIGIBLE_ENTRANT_SQL}"),
        {"tid": t.id})).scalar_one()

    # Prizes scale with player count (item 2): live confirmed count while
    # voting, the locked snapshot afterward. Flat fields — the mod parses
    # this response by hand.
    _n_conf = sum(1 for s in signups if not s.is_speculative)
    _pg, _px = _prize_amounts(t.prize_player_count or _n_conf)

    my_noshow_ask = None
    if my_signup_id is not None:
        import tournament_noshow as _noshow  # late: the module imports this one
        my_noshow_ask = await _noshow.my_ask(db, t.id, my_signup_id)
        if my_noshow_ask is not None:
            # The caller's own match only; /my-active-matches says the same.
            for e in matches:
                if e.match_id == my_noshow_ask["match_id"]:
                    e.status = _noshow.status_for_players(e.status, my_noshow_ask["state"], my_noshow_ask["short"])

    return TournamentCurrentResponse(
        tournament_id=t.id, status=t.status, kind=t.kind,
        default_start_ts=t.default_start_ts,
        scheduled_start_ts=t.scheduled_start_ts,
        lock_at=t.lock_at, voting_closes_at=t.voting_closes_at,
        started_at=t.started_at, ended_at=t.ended_at,
        min_players=t.min_players, max_players=t.max_players,
        prize_players=int(t.prize_player_count or _n_conf),
        prize_gold_1=_pg[0], prize_gold_2=_pg[1], prize_gold_3=_pg[2],
        prize_xp_1=_px[0], prize_xp_2=_px[1], prize_xp_3=_px[2],
        signups=signups, matches=matches,
        my_signup_id=my_signup_id, my_votes=my_votes,
        my_force_vote_at=my_force_at, my_ready=my_ready,
        my_penalty_pct=my_penalty, my_discord_linked=my_discord,
        # Only still-future slots are offered (item 3). With lock_at =
        # default-48h every slot is post-lock during normal voting; the
        # filter stays as defense-in-depth for late ticks / long pushbacks.
        time_slot_options=[s for s in _offered_time_slots(t.default_start_ts)
                           if s > datetime.now(timezone.utc)],
        time_slot_tallies=tallies, force_vote_count=fvc,
        photon_region=my_region,
        my_noshow_ask=my_noshow_ask,
    )


# ── Lifecycle ─────────────────────────────────────────────────────

KICK_NAMES_MAX = 1500   # the lock post's list of removed players, escaped


def _kicked_names_text(names: list) -> str:
    """The removed players' names for the lock post: each passes the shared
    name helper once (64 characters of escaped text), whole names only
    within KICK_NAMES_MAX characters, then how many more, so the post stays
    inside one Discord message (BOT-TEXT-ESCAPE-1)."""
    shown = []
    for i, n in enumerate(names):
        part = _dtext.escape_name(n, 64) if n else "unknown"
        if shown and len(", ".join(shown + [part])) > KICK_NAMES_MAX:
            return ", ".join(shown) + f" and {len(names) - i} more"
        shown.append(part)
    return ", ".join(shown)


async def lock_tournament(db: AsyncSession, t: Tournament, force: bool = False) -> bool:
    """Transition voting -> locked. For sync tournaments the lock requires
    min_players votes agreeing on a SINGLE offered slot (item 3 — voting is
    mandatory at signup); that slot becomes scheduled_start_ts and signups
    that didn't vote for it are removed ("kick people that don't match the
    agreed time"). If signups or slot agreement fall short, push lock_at +
    start back by a week instead of cancelling — gives the community another
    full signup window to rally rather than skipping the cadence outright.
    force=True (force-start path: every signup force-voted "start now")
    skips the agreement gate and the kick pass."""
    now = datetime.now(timezone.utc)

    # Serialize with every writer of the signup set (signup, unsignup and its
    # locked-phase bracket surgery, time-vote, force-vote) and with the other
    # caller of this function (fence r1 find 2: the tick's due-time lock and
    # a request's force lock), then re-read the status this transition
    # assumes: `t` was loaded before the lock was held. Returns True only
    # when THIS call performed the voting->locked flip, which is what lets
    # the force trigger tell its own flip from one it merely observed.
    # (The fence's original due-time re-check is not carried: it guarded a
    # second box running the tick, and only the primary runs it.)
    await _acquire_tournament_lifecycle_lock(db, t.id)
    await db.refresh(t)
    if t.status != "voting":
        return False

    # Confirmed signups only (is_speculative=False).
    q = select(TournamentSignup).where(and_(
        TournamentSignup.tournament_id == t.id,
        TournamentSignup.is_speculative == False,  # noqa: E712
    ))
    signups = (await db.execute(q)).scalars().all()
    await _assert_tournament_service_policy(
        db, player_ids=[s.player_id for s in signups])
    # Round-18 find 2: a ban committed after signup must not reach the
    # bracket — filter here, where the roster is decided. (Bans DURING the
    # locked/running phase are handled at match activation instead.)
    # Round-20 SCOPE NOTE: this is deliberately a point read, NOT
    # serialization with admin_ban. A ban committing inside this exact
    # transaction's window can still bracket its target once; cleanup is
    # the activation-time banned->forfeited check for pending matches plus
    # the no-show sweep's ban override for ready matches (round-21 find 1).
    # Rounds 19-20 tried to close the window with advisory identity locks
    # and each attempt created a new reachable deadlock class in the
    # tick/voting planes (review r20 findings 5-8) — the milliseconds-wide
    # residual on this low-stakes surface is the better trade (#242).
    # Round 4, fix 3: the one eligibility domain (_eligible_entrant_ids) is
    # this gate's, so no surface counts a quorum this gate would refuse.
    _eligible = await _eligible_entrant_ids(db, t.id)
    for _s in signups:
        if _s.player_id not in _eligible:
            print(f"[TOURNAMENT] lock: excluding banned signup {_s.id}")
    signups = [_s for _s in signups if _s.player_id in _eligible]

    pushback_reason = None
    if len(signups) < t.min_players:
        pushback_reason = (f"not enough players ({len(signups)} of "
                           f"{t.min_players} required signed up)")

    # Item 3 (sync): at least min_players must agree on ONE slot. Votes are
    # tallied over the eligible entrants only (round 4, fix 3): a speculative
    # entrant's vote no longer counts toward the quorum - it still keeps the
    # entrant through the kick pass below, which may promote it.
    winning_slot = None
    if t.kind == "sync" and not force and pushback_reason is None:
        # Only slots giving real notice can win (Sid item 9): players must be
        # able to see the decided time and answer the availability DM, so the
        # winning slot must be ~MIN_SLOT_NOTICE_HOURS after the DECISION
        # (now). The -1h slack exists because the earliest grid slot is
        # exactly lock+24h and the tick fires seconds after lock_at — a
        # strict 24h bar would disqualify it every single week. A tick >1h
        # late pushes back instead (notice couldn't be given). A past-slot
        # win would also insta-start + mass-forfeit; this bar covers that
        # a fortiori. That bar, the current-signup rule and the ban exclusion
        # (round-19 find 1: a banned entrant's vote must not push a slot over
        # the threshold the ELIGIBLE roster cannot reach) are the one
        # eligibility predicate every row-32 surface reads (Discord fix
        # round 3, item 3; round 4, fix 3: confirmed entrants only):
        # _eligible_slot_tallies.
        tallies = await _eligible_slot_tallies(db, t.id, now)
        agree_count = 0
        if tallies:
            top_votes = max(votes for _slot, votes in tallies)
            top_slots = [slot for slot, votes in tallies if votes == top_votes]
            agree_count = top_votes
            if top_votes >= t.min_players:
                winning_slot = random.choice(top_slots)
        if winning_slot is None:
            pushback_reason = (f"no upcoming start time reached {t.min_players} "
                               f"votes (the best slot had {agree_count})")

    async def _push_back(reason: str, consensus: Optional[str] = None) -> None:
        # `reason` goes to the log; a sync tournament's channel post names
        # the consensus instead (`consensus`, row 32: "no start time had 8
        # players agreeing on it") and states the start rule with the tally
        # its carried votes hold at the new times. Only the due-time tick
        # reaches this closure: a forced lock that cannot lock returns before
        # it (the force-lock declined branch below), and the post-kick
        # recheck sits on the not-force sync path.
        # Pushback path. Status stays "voting" so the cron re-enters this
        # function next week. (Round-20 find 1: factored into a closure so
        # the post-kick eligible-minimum recheck can push back too.)
        # lock_at, voting_closes_at, default_start_ts all advance by 7 days. For async tournaments default_start_ts
        # equals lock_at (they begin the moment signups close); for sync,
        # default_start_ts is a separate scheduled time we also push.
        push = timedelta(days=7)
        if t.kind == "async":
            t.lock_at = now + push
            t.default_start_ts = t.lock_at
        else:
            # Sync: keep the same time-of-day, slide the date by 7 days, and
            # DERIVE lock_at from the new default (July 17 round 3): the old
            # `now + 7d` only preserved the lock offset when the tick fired
            # exactly on time — a late tick silently eroded the notice
            # guarantee for the whole next cycle.
            t.default_start_ts = t.default_start_ts + push
            t.lock_at = t.default_start_ts - timedelta(hours=LOCK_OFFSET_HOURS)
        t.voting_closes_at = t.lock_at
        # Carry every existing vote forward one week (sync): the offered slot
        # grid is defined relative to default_start_ts, which just moved +7d,
        # so translating votes by the same delta preserves each player's
        # relative availability ("Saturday noon works" -> next Saturday
        # noon). Without this, all existing votes point at slots that no
        # longer exist and the next lock either pushes back forever or KICKS
        # every carried signup for "not matching the agreed time".
        if t.kind == "sync":
            await db.execute(
                text("UPDATE tournament_time_votes "
                     "SET slot_ts = slot_ts + interval '7 days' "
                     "WHERE tournament_id = :tid"),
                {"tid": t.id},
            )
        else:
            # Async has no time voting; drop anything stale defensively.
            await db.execute(
                text("DELETE FROM tournament_time_votes "
                     "WHERE tournament_id = :tid AND slot_ts <= :now"),
                {"tid": t.id, "now": now},
            )
        print(f"[TOURNAMENT] {t.id} pushback ({reason}) — "
              f"pushing lock_at to {t.lock_at.isoformat()} "
              f"(kind={t.kind}). Status stays voting.")
        # Discord feed (v1.32): the pushback keeps status='voting' so the
        # bot's status-diff never sees it, so this post is the only PUSH
        # notification signed-up players get that the date moved.
        #
        # BEST-EFFORT, deliberately, after being strict for one round.
        #
        # r3 made this raise, on the strength of the sentence above calling it
        # "the ONLY signal signed-up players get". That sentence is false: the
        # client's tournament tab renders "Signups close: {lock_at}" straight
        # from the row (NativeUI ~25488), so this post is the only PUSH
        # notification, not the only signal. Holding a date move hostage to it
        # bought nothing and cost a great deal — `pending_channel_posts` is a
        # BUS, a persistent fault on it is isolated from the rest of the
        # schema, and a strict post would then roll back every retry and leave
        # an otherwise healthy tournament stuck in voting for ever (r4 finding).
        #
        # So the diagnosis, not the control flow, was the defect. Swallow the
        # failure, keep the date move, and say loudly that it went unannounced
        # so the gap is visible in the log rather than inferred from silence.
        # The whole announcement, not just the INSERT: _confirmed_mentions can
        # raise too, and "the date moves whether or not the feed hears about it"
        # has to cover every way the announcement can fail, not only the one
        # _queue_channel_post contains for itself.
        try:
            mentions = await _confirmed_mentions(db, t.id)
            if t.kind == "async":
                when_sentence = f"New signup close is {_dts(t.lock_at)}."
            else:
                when_sentence = f"New start time is {_dts(t.default_start_ts)}."
            prefix = f"{mentions} — the" if mentions else "The"
            carried = (" Your time votes carried over to the same times next "
                       "week — update them in the F5 tab if that no longer "
                       "works for you." if t.kind == "sync" else "")
            said = reason
            if t.kind == "sync":
                said = consensus or f"no start time had {t.min_players} players agreeing on it"
                rule = _tsync_rule(t.min_players, await _eligible_slot_tallies(db, t.id, now))
                when_sentence = f"{when_sentence} {rule} {TSYNC_VOTE_HOW}"
            await _queue_channel_post(
                db,
                f"{prefix} {_kind_label(t.kind)} tournament has been pushed "
                f"back: {said}. {when_sentence}{carried}")
        except Exception as _fex:
            print(f"[TOURNAMENT] {t.id} pushback ANNOUNCEMENT FAILED — the date "
                  f"still moved and nobody was pushed a notice; the new "
                  f"'Signups close' is visible in the client's tournament tab: {_fex}")
        # Adversarial review fix: the availability-check notices are deduped by
        # UNIQUE(tournament_id, player_id, notice_type), so a pushed-back
        # tournament re-entering the 24-96h window a week later would never
        # re-ask anyone. The date moved — every prior availability answer is
        # stale — so drop the old notices (sent and unsent alike) and let the
        # tick re-queue fresh ones for the new date.
        # Also not best-effort, and for the same reason as the post above. The
        # UNIQUE(tournament_id, player_id, notice_type) dedupe means a surviving
        # row does not merely delay the re-ask — it CANCELS it permanently, so a
        # contained failure here committed a tournament that can never ask anyone
        # about the new date again (r3 finding). Raising puts the date back where
        # the stale notices still describe it, which is at least consistent, and
        # the next tick retries the pair together.
        await db.execute(
            text("DELETE FROM tournament_notices "
                 "WHERE tournament_id = :tid "
                 "AND notice_type = 'availability_check'"),
            {"tid": t.id},
        )
        return

    if pushback_reason is not None:
        if force:
            # A FORCED lock that cannot lock is a no-op, never a date change.
            #
            # _push_back is a TICK operation: everything it does is safe because
            # the tick re-selects on `status='voting' AND lock_at <= now` and
            # redoes it. `force=True` arrives from force_vote, a REQUEST, whose
            # retry semantics are nothing like that — a rollback there discards
            # the deciding force-vote row, and if lock_at is still in the future
            # the tick does not revisit the tournament at all, so the promised
            # recomputation simply never happens (r4 finding). The force caller
            # judges its quorum on this same eligibility domain
            # (_eligible_entrant_ids, under the lifecycle lock), so what is left
            # to reach here is a ban committing between the trigger's count and
            # the one above — bans do not take the lifecycle lock.
            # Leaving the row untouched lets the tick handle it when due, and
            # the False return tells the trigger it did not perform the flip.
            print(f"[TOURNAMENT] {t.id} force-lock declined ({pushback_reason}) — "
                  f"leaving the tournament untouched for the due-time tick")
            return False
        await _push_back(pushback_reason)
        return False

    # Item 3 (sync, non-force): lock in the agreed slot, then remove every
    # signup — confirmed AND speculative — that didn't vote for it. All
    # winning-slot voters survive (>= min_players by the gate above), and
    # _recompute_speculation promotes speculative voters into freed slots.
    if t.kind == "sync" and not force and winning_slot is not None:
        t.scheduled_start_ts = winning_slot
        voter_ids = set(r[0] for r in (await db.execute(text(
            "SELECT player_id FROM tournament_time_votes "
            "WHERE tournament_id = :tid AND slot_ts = :slot"),
            {"tid": t.id, "slot": winning_slot})).all())
        all_signups = (await db.execute(select(TournamentSignup).where(
            TournamentSignup.tournament_id == t.id))).scalars().all()
        kicked = [s for s in all_signups if s.player_id not in voter_ids]
        if kicked:
            kicked_ids = [s.player_id for s in kicked]
            kicked_rows = (await db.execute(
                select(Player.steam_id, Player.display_name)
                .where(Player.id.in_(kicked_ids))
            )).all()
            kicked_names = [r.display_name for r in kicked_rows]
            await db.execute(delete(TournamentSignup).where(and_(
                TournamentSignup.tournament_id == t.id,
                TournamentSignup.player_id.in_(kicked_ids))))
            await db.execute(delete(TournamentTimeVote).where(and_(
                TournamentTimeVote.tournament_id == t.id,
                TournamentTimeVote.player_id.in_(kicked_ids))))
            await db.execute(delete(TournamentForceVote).where(and_(
                TournamentForceVote.tournament_id == t.id,
                TournamentForceVote.player_id.in_(kicked_ids))))
            await _recompute_speculation(db, t.id)
            await db.flush()
            print(f"[TOURNAMENT] {t.id} removed {len(kicked)} signup(s) not "
                  f"matching the agreed slot {winning_slot.isoformat()}: "
                  f"{kicked_names}")
            # DM each kicked player directly (pending_dms queue) — they're
            # exactly the cohort NOT watching the tab at the agreed time,
            # so a channel post alone would never reach them. None to a deleted
            # account, nor to one whose row is held (main._LETTER_SQL says why).
            try:
                async with db.begin_nested():
                    await db.execute(text(
                        "INSERT INTO pending_dms (steam_id, content) SELECT k.steam_id, CAST(:c AS text) FROM ("
                        "SELECT p.steam_id FROM players p WHERE p.id = ANY(CAST(:pids AS uuid[])) AND p.deleted_at IS NULL "
                        "ORDER BY p.id FOR KEY SHARE OF p SKIP LOCKED) k"), {"pids": kicked_ids, "c": (
                            f"The {_kind_label(t.kind)} tournament locked for "
                            f"{_dts(winning_slot)} — a time you didn't mark as "
                            f"available — so your signup was removed. No "
                            f"penalty. Sign up again next week!")})
            except Exception as e:
                print(f"[TOURNAMENT] kick DMs failed: {e}")
            try:
                await _queue_channel_post(
                    db,
                    f"The {_kind_label(t.kind)} tournament locked for "
                    f"{_dts(winning_slot)} — removed {len(kicked)} signup(s) "
                    f"that couldn't make the agreed time: "
                    # Each typed name through the shared name helper, once
                    # (BOT-TEXT-ESCAPE-1): channel posts go out with user
                    # mentions allowed, and every < and @ is escaped.
                    f"{_kicked_names_text(list(kicked_names))}. "
                    f"No penalty; sign up again next week!")
            except Exception as e:
                print(f"[TOURNAMENT] kick feed post failed: {e}")
        # Reload the confirmed set — kicks + promotions changed it.
        # Re-apply the BAN filter (round-19 find 1: this reload restored a
        # banned entrant the initial filter had excluded).
        _eligible = await _eligible_entrant_ids(db, t.id)
        signups = [s for s in (await db.execute(q)).scalars().all()
                   if s.player_id in _eligible]
        # Round-20 find 1: kicks + speculative promotions + the ban filter
        # can drop the eligible roster below the minimum AFTER the initial
        # gate passed — a below-minimum bracket must push back, not lock.
        # (The allocation itself still counts banned rows when deciding
        # confirmed-vs-speculative — accepted residual: an eligible player
        # can stay speculative while activation forfeits the banned one.)
        if len(signups) < t.min_players:
            await _push_back(
                f"not enough eligible players after lock filtering "
                f"({len(signups)} of {t.min_players} required)",
                f"fewer than {t.min_players} eligible players agreed on the start time")
            return False

    # Prizes scale with the locked player count (item 2). prize_tier is kept
    # populated for legacy readers, but _pay_prizes and every display surface
    # now use _prize_amounts(prize_player_count).
    n = len(signups)
    t.prize_player_count = n
    if n >= 16:
        t.prize_tier = "full"
    elif n >= 12:
        t.prize_tier = "sixty"
    else:
        t.prize_tier = "thirty"

    # ── Tournament-wide Photon region ────────────────────────────
    #
    # ASYNC PINS NOTHING. main.py:744 rejects a non-"sct-" room for SYNC ONLY;
    # an async match binds by PLAYER PAIR from any room, its series row exists
    # from bracket activation, and its forfeit is deadline-driven — so no part
    # of the async lifecycle depends on a region, and there is nothing for the
    # two clients to converge on. Leaving it NULL is the point, not an
    # oversight: the live async tournament had photon_region='ru' and was
    # force-connecting every entrant to Russia.
    #
    # SYNC still needs one, because the server puts a pair in a room at a
    # scheduled instant (#49). This value is now only the FALLBACK rung —
    # each match resolves its own region at activation — but it must still be
    # right, because it is what /current serves a caller with no live match and
    # what every client reads when a per-match value is missing.
    #
    # WHY THE MODE ALONE IS NOT ENOUGH. The mode ignores empties, and until
    # this batch's client change the signup call sent no region at all: of the
    # 25 signups in production on Aug 13, 24 were empty and one said 'ru'. The
    # "nobody reported" fallback never fired because the population was not
    # empty — it had exactly one element, and one legacy row pinned a whole
    # tournament. The client will start reporting, but coverage will stay
    # partial for as long as old clients sign up, so the mode is trusted only
    # when the WINNING region was reported by a meaningful share of the locked
    # field; otherwise we ignore the reports entirely and resolve from
    # match-history pings, which is better data anyway.
    #
    # The threshold is max(2, 25% of the field), not "2 OR 25%". The VERDICT
    # wrote OR; at min_players=8 that makes the share arm non-binding (25% of 8
    # is 2, and it only gets weaker as the field grows), i.e. dead (#314). max()
    # keeps both arms live, matches the owner's wording ("a meaningful share of
    # confirmed signups"), and errs strict — which is the safe direction here,
    # because what we fall through TO is strictly better data, not worse.
    if t.kind == "async":
        t.photon_region = None
    else:
        region_counts: dict[str, int] = {}
        for s in signups:
            r = (s.region_at_signup or "").strip()
            # An off-list report cannot be something a ROUNDS client is
            # actually on, so it must not be able to win the mode.
            if not r or r not in ROUNDS_REGIONS:
                continue
            region_counts[r] = region_counts.get(r, 0) + 1
        needed = max(REGION_MODE_MIN_REPORTERS,
                     math.ceil(len(signups) * REGION_MODE_MIN_SHARE))
        top_region, top_count = None, 0
        if region_counts:
            top_count = max(region_counts.values())
            top_region = sorted(r for r, c in region_counts.items()
                                if c == top_count)[0]
        if top_region is not None and top_count >= needed:
            t.photon_region = top_region
            print(f"[TOURNAMENT-REGION] lock {t.id}: mode '{top_region}' "
                  f"reported by {top_count}/{len(signups)} (needed {needed})")
        else:
            if top_region is not None:
                print(f"[TOURNAMENT-REGION] lock {t.id}: mode '{top_region}' "
                      f"only {top_count}/{len(signups)} (needed {needed}) — "
                      f"resolving from match history instead")
            t.photon_region = await _pick_region_for_players(
                db, [s.player_id for s in signups], REGION_FALLBACK,
                label=f"lock {t.id}")

    # Pick scheduled_start_ts from vote tallies (highest count wins, random
    # tiebreak). The sync non-force path already set it via the agreement
    # gate above; this legacy pick now only covers async and force-start
    # locks (where the winning slot is irrelevant — force overrides to now).
    if winning_slot is None:
        tq = text("""
            SELECT slot_ts, COUNT(*) AS votes
            FROM tournament_time_votes
            WHERE tournament_id = :tid
            GROUP BY slot_ts ORDER BY votes DESC
        """)
        tallies = (await db.execute(tq, {"tid": t.id})).all()
        if tallies:
            top_votes = tallies[0].votes
            top_slots = [r.slot_ts for r in tallies if r.votes == top_votes]
            t.scheduled_start_ts = random.choice(top_slots)
        else:
            t.scheduled_start_ts = t.default_start_ts

    # Discord feed (v1.32): the winning voted slot moved the start away from
    # the default. Sync only — async overwrites scheduled_start_ts to `now`
    # below (it starts the moment signups close), so a vote-moved notice
    # would announce a time that never happens. Force-start also skips it
    # (July 20 item 7): the force flow overwrites scheduled_start_ts to
    # now+10min right after this returns, so the tally-picked time here
    # would be a wrong public announcement.
    if t.kind != "async" and not force and t.scheduled_start_ts != t.default_start_ts:
        try:
            mentions = await _confirmed_mentions(db, t.id)
            prefix = f"{mentions} — the" if mentions else "The"
            await _queue_channel_post(
                db,
                f"{prefix} {_kind_label(t.kind)} tournament start time was "
                f"moved by player vote to {_dts(t.scheduled_start_ts)}.")
        except Exception as e:
            print(f"[TOURNAMENT] vote-moved feed post failed: {e}")

    # Snapshot Elo for EXACTLY the decided roster (fence r5 find 3,
    # tightening round-19 find 1): this used to re-run the ban predicate as a
    # second point read, and a ban or unban committing between the roster
    # decision above and this read could shrink the bracket below the minimum
    # the gate just approved (a 7-player bracket with 8-player prize math) or
    # KeyError on an unbanned extra row. Selecting by the decided ids keeps
    # the bracket inputs inside the roster `signups` holds; every writer of
    # the signup set takes the lifecycle lock this function holds, so the
    # two are equal unless a row is deleted by a path outside that lock.
    eq = text("""
        SELECT ts.id AS signup_id, ts.player_id, ts.penalty_at_signup, ts.signed_up_at,
               COALESCE(gr.rating, :default_rating) AS rating
        FROM tournament_signups ts
        LEFT JOIN glicko_ratings gr ON gr.player_id = ts.player_id
        WHERE ts.id = ANY(CAST(:sids AS uuid[]))
    """)
    erows = (await db.execute(eq, {
        "sids": [s.id for s in signups],
        "default_rating": GLICKO2_DEFAULT_RATING,
    })).all()
    bracket_inputs = [SignupInput(
        signup_id=r.signup_id, player_id=r.player_id, elo=r.rating,
        penalty=r.penalty_at_signup, signed_up_at=r.signed_up_at,
    ) for r in erows]

    # Persist cached_elo_at_lock + seed per signup.
    # The builders sort by the same key, so the stored seed is the seat's own.
    sorted_ins = sorted(bracket_inputs, key=seed_key)
    signup_by_id = {s.id: s for s in signups}
    for seed_idx, bi in enumerate(sorted_ins, start=1):
        sig = signup_by_id[bi.signup_id]
        sig.cached_elo_at_lock = bi.elo
        sig.seed = seed_idx

    # Build bracket rows. Sync and async both default to double-elim now;
    # legacy single-elim tournaments (format=single_elim_bo3) still work.
    if t.format == "double_elim_bo3":
        match_rows = build_double_elim_bracket(bracket_inputs)
    else:
        match_rows = build_bracket(bracket_inputs)

    # Insert matches.
    for mr in match_rows:
        db.add(TournamentMatch(
            id=mr.id,
            tournament_id=t.id,
            round=mr.round,
            bracket_side=mr.bracket_side,
            slot_idx=mr.slot_idx,
            p1_signup_id=mr.p1_signup_id,
            p2_signup_id=mr.p2_signup_id,
            prereq_match_ids=mr.prereq_match_ids,
            prereq_roles=getattr(mr, "prereq_roles", []) or [],
            is_bye=mr.is_bye,
            status="bye_auto" if mr.is_bye else "pending",
            winner_signup_id=mr.winner_signup_id,
        ))

    t.status = "locked"
    t.locked_at = now
    # Async tournaments have no scheduled_start delay — they begin the moment
    # signups lock. Overwrite scheduled_start_ts so the tick's locked->running
    # transition fires on the next iteration instead of waiting for a future
    # start time that doesn't exist for async.
    if t.kind == "async":
        t.scheduled_start_ts = now
    # Speculative signups are KEPT after lock so they can backfill if a
    # confirmed player drops out before the tournament starts running. The
    # bracket was already built from confirmed signups only, so they're an
    # inert pool — see _handle_leaving_signup for the promotion path.
    # Each of them is told so, once per tournament: the notice row is the mark
    # (UNIQUE by tournament, player and type; notified_at at once keeps it out of
    # the bot's notice feed). It names no time, because the force path sets the
    # start after this. A message that fails does not hold the lock. None to a held row (main._LETTER_SQL says why).
    try:
        async with db.begin_nested():
            await db.execute(text("""
                WITH told AS (
                    INSERT INTO tournament_notices
                           (tournament_id, player_id, notice_type, payload, notified_at)
                    SELECT ts.tournament_id, ts.player_id, 'waiting_list', '{}', NOW()
                      FROM tournament_signups ts JOIN players p ON p.id = ts.player_id
                     WHERE ts.tournament_id = CAST(:tid AS uuid) AND ts.is_speculative
                       AND p.deleted_at IS NULL
                       AND NOT EXISTS (SELECT 1 FROM player_bans pb WHERE pb.steam_id = p.steam_id
                                          AND """ + player_ban_active_sql("pb") + """) ORDER BY p.id FOR KEY SHARE OF p SKIP LOCKED
                    ON CONFLICT (tournament_id, player_id, notice_type) DO NOTHING
                    RETURNING player_id
                )
                INSERT INTO pending_dms (steam_id, content)
                SELECT p.steam_id, CAST(:c AS text) FROM told JOIN players p ON p.id = told.player_id
            """), {"tid": t.id, "c": (
                f"The {_kind_label(t.kind)} tournament is full, and you are on the waiting list. "
                f"You have no match now, and there is nothing to do. If a place becomes free before "
                f"the start, you move up and get a message here. If no message comes, the tournament "
                f"goes on without you. That costs no penalty.")})
    except Exception as e:
        print(f"[TOURNAMENT] waiting-list DMs failed: {e}")

    # Auto-clear any ranked blocks between confirmed tournament participants. A
    # player's block prevents the normal ranked queue from pairing them, but the
    # tournament bracket generator doesn't consult player_blocks — so without
    # this sweep, two players who'd blocked each other could still land in the
    # same tournament match with no way for the auto-connect to fail gracefully.
    # Clearing the block row for the duration of the tournament (and beyond —
    # they can re-block manually if they want after the tournament is over) is
    # the least-surprising behavior: if you signed up, you're opting in to
    # playing whoever else signed up.
    confirmed_player_ids = [s.player_id for s in signups]
    if len(confirmed_player_ids) >= 2:
        cleared = await db.execute(text("""
            DELETE FROM player_blocks
             WHERE blocker_id = ANY(:pids) AND blocked_id = ANY(:pids)
         RETURNING blocker_id, blocked_id
        """), {"pids": confirmed_player_ids})
        cleared_rows = cleared.fetchall()
        if cleared_rows:
            print(f"[TOURNAMENT] Auto-cleared {len(cleared_rows)} block(s) for "
                  f"tournament {t.id}: {cleared_rows}")
    return True


async def start_tournament(db: AsyncSession, t: Tournament) -> None:
    """Transition locked -> running. First-round matches (including those with
    pre-filled p1/p2 from bye propagation) become ready."""
    now = datetime.now(timezone.utc)
    # Same serialization and status re-read as lock_tournament: a locked
    # withdrawal in flight must commit its bracket surgery before the start
    # flips matches ready (fence r1 find 2), and a start that finds the row
    # no longer 'locked' does nothing.
    await _acquire_tournament_lifecycle_lock(db, t.id)
    await db.refresh(t)
    if t.status != "locked":
        return
    player_ids = (await db.execute(
        select(TournamentSignup.player_id).where(TournamentSignup.tournament_id == t.id)
    )).scalars().all()
    await _assert_tournament_service_policy(db, player_ids=player_ids)
    t.status = "running"
    t.started_at = now
    await _activate_ready_matches(db, t.id)


async def _enqueue_match_ready_notices(db: AsyncSession, t: "Tournament",
                                       m: "TournamentMatch") -> None:
    """Durable 'your match is ready' DM rows for BOTH seats of a match that
    just flipped to 'ready' (Codex tournament r2 find 4: the bot's legacy
    watcher added the match to an in-memory notified-set BEFORE either DM was
    awaited, so a transient send failure — or a bot restart — silently lost
    the readiness DM that match_won_waiting had just PROMISED, and a player
    who never learns their match went live can run out its deadline and
    forfeit). Same table / poller / (tournament_id, player_id, notice_type)
    re-arm semantics as the completion notices: a later round's readiness
    supersedes (payload match_id differs), a rerun for the same match is a
    no-op, and the bot acks by (id, match_id) revision CAS. Savepointed —
    a notice failure must never poison the activation it announces."""
    try:
        async with db.begin_nested():
            if m.p1_signup_id is None or m.p2_signup_id is None:
                return
            info = {}
            for r in (await db.execute(text(
                "SELECT ts.id::text AS sig_id, ts.player_id, p.steam_id, p.display_name, "
                "       tn.payload::jsonb ->> 'match_id' AS told_match_id "
                "  FROM tournament_signups ts JOIN players p ON p.id = ts.player_id "
                "  LEFT JOIN tournament_notices tn ON tn.tournament_id = ts.tournament_id "
                "       AND tn.player_id = ts.player_id AND tn.notice_type = 'match_ready' "
                " WHERE ts.id = ANY(CAST(:ids AS uuid[]))"),
                {"ids": [str(m.p1_signup_id), str(m.p2_signup_id)]})).mappings().all():
                info[r["sig_id"]] = r
            a = info.get(str(m.p1_signup_id))
            b = info.get(str(m.p2_signup_id))
            if a is None or b is None:
                return
            dl_ts = (int(m.deadline_at.timestamp())
                     if (t.kind == "async" and m.deadline_at) else None)
            for me, opp in ((a, b), (b, a)):
                if me["told_match_id"] == str(m.id):
                    continue  # the notice names this match already; the upsert would only lock its row
                payload = json.dumps({
                    "kind": t.kind,
                    "label": f"{_kind_label(t.kind)} tournament",
                    "tournament_id": str(t.id),
                    "match_id": str(m.id),
                    "match_label": _round_label(m.bracket_side, m.round),
                    "round": int(m.round or 0),
                    "bracket_side": m.bracket_side or "",
                    "opponent_name": (opp["display_name"] or "TBD"),
                    "opponent_steam_id": opp["steam_id"] or "",
                    "next_deadline_ts": dl_ts,
                })
                await db.execute(text(
                    "INSERT INTO tournament_notices (tournament_id, player_id, notice_type, payload) "
                    "VALUES (:tid, :pid, 'match_ready', :payload) "
                    "ON CONFLICT (tournament_id, player_id, notice_type) DO UPDATE "
                    "   SET payload = EXCLUDED.payload, created_at = NOW(), notified_at = NULL "
                    " WHERE COALESCE(tournament_notices.payload::jsonb ->> 'match_id', '') "
                    "       IS DISTINCT FROM COALESCE(EXCLUDED.payload::jsonb ->> 'match_id', '')"
                ), {"tid": t.id, "pid": me["player_id"], "payload": payload})
    except Exception as ex:
        print(f"[TOURNAMENT] match-ready notices for {m.id} failed (non-fatal): {ex}")


class _VisitDeclined(Exception):
    """Raised inside one visit's savepoint (the scheduled flip, the legacy
    bye repair, the activation loop) after the visit has taken its row lock
    and decided not to write. Leaving `db.begin_nested()` by this exception
    rolls the savepoint back, which gives back the row locks taken inside it
    at once; the caller catches it and goes on with the next visit."""


async def _reload_matches(db: AsyncSession, where) -> List["TournamentMatch"]:
    """After a visit's savepoint was rolled back: load the matching match
    rows again with populate_existing, so that no later read of those
    objects needs IO (the rollback can leave the objects the visit changed
    expired, and an attribute read of an expired object in an async session
    raises). The session's own pending writes are sent first. A row that no
    longer exists is not returned."""
    await db.flush()
    return list((await db.execute(
        select(TournamentMatch).where(where)
        .execution_options(populate_existing=True)
    )).scalars().all())


async def _flip_scheduled_matches(db: AsyncSession, tournament_id: uuid.UUID) -> None:
    """Promote 'scheduled' (break) matches to 'ready' once the break elapses
    OR both players pressed Play Now (early_ok_signup_ids). The ready-up
    clock starts here — 10 min for rounds 2+ — and the no-show sweep only
    watches 'ready', so the break itself can never forfeit anyone.

    The read below only chooses candidates. Each candidate is visited in its
    own savepoint: one statement takes its row FOR NO KEY UPDATE SKIP LOCKED
    while the row's latest committed status is still 'scheduled', and
    reloads it; no row back (another transaction holds it, or it is no
    longer scheduled) leaves it alone. The time and the early-press
    condition are computed again from the locked row; a row that is not due
    on it is declined, and the savepoint's rollback gives its lock back."""
    now = datetime.now(timezone.utc)
    rows = (await db.execute(select(TournamentMatch).where(and_(
        TournamentMatch.tournament_id == tournament_id,
        TournamentMatch.status == "scheduled",
    )))).scalars().all()
    t = None

    def _due(match: TournamentMatch) -> bool:
        early = set(match.early_ok_signup_ids or [])
        both_early = (match.p1_signup_id is not None and match.p2_signup_id is not None
                      and match.p1_signup_id in early and match.p2_signup_id in early)
        return both_early or not (match.scheduled_ready_at and match.scheduled_ready_at > now)

    for m in rows:
        if not _due(m):
            continue
        _mid = m.id
        try:
            async with db.begin_nested():
                m = (await db.execute(
                    select(TournamentMatch)
                    .where(and_(TournamentMatch.id == _mid,
                                TournamentMatch.tournament_id == tournament_id,
                                TournamentMatch.status == "scheduled"))
                    .with_for_update(key_share=True, skip_locked=True)
                    .execution_options(populate_existing=True)
                )).scalar_one_or_none()
                if m is None:
                    continue
                if not _due(m):
                    raise _VisitDeclined()
                await _assert_signup_service_policy(
                    db, [m.p1_signup_id, m.p2_signup_id])
                m.status = "ready"
                # started_at = the ready transition (Aug 23): written nowhere before,
                # which left the bot's async pending-match nag structurally dead (its
                # fallback, ready_deadline_at, is a FUTURE time for async matches).
                m.started_at = now
                m.ready_deadline_at = now + timedelta(seconds=MATCH_READY_GRACE_SECONDS * 2)
                # Durable readiness DM (r2 find 4) — the break-end flip is a ready
                # transition like any other.
                if t is None:
                    t = await _get_tournament(db, tournament_id)
                if t is not None:
                    await _enqueue_match_ready_notices(db, t, m)
        except _VisitDeclined:
            await _reload_matches(db, TournamentMatch.id == _mid)


async def _activate_ready_matches(db: AsyncSession, tournament_id: uuid.UUID) -> None:
    """Find pending matches whose prereqs are all resolved, populate p1/p2
    from upstream winners (or losers, for TP/LB), create ranked_series, flip
    status to 'ready' (or 'scheduled' for sync rounds 2+ — the break state).
    For async tournaments, also sets deadline_at."""
    now = datetime.now(timezone.utc)
    t = await _get_tournament(db, tournament_id)
    # Overdue breaks flip in the same transaction that resolves new matches,
    # so a report landing right at break-end promotes without waiting for
    # the 30s tick.
    await _flip_scheduled_matches(db, tournament_id)
    q = select(TournamentMatch).where(and_(
        TournamentMatch.tournament_id == tournament_id,
        TournamentMatch.status == "pending",
    ))
    pending = (await db.execute(q)).scalars().all()
    if not pending:
        return

    # Round-20 SCOPE NOTE: the banned->forfeited check below is a point
    # read, not serialization with admin_ban (see the matching note in
    # lock_tournament — the identity-lock attempts created tick-plane
    # deadlocks and were removed, #242).

    # Pre-fetch all matches for prereq lookup.
    allq = select(TournamentMatch).where(TournamentMatch.tournament_id == tournament_id)
    by_id = {m.id: m for m in (await db.execute(allq)).scalars().all()}

    async def _after_decline(sig_ids=()) -> None:
        # A declined visit's savepoint was rolled back. Every object the
        # visit changed is loaded again (populate_existing), whether or not
        # the rollback expired it: every match of the tournament, with by_id
        # built from that read alone (a later visit reads a declined match as
        # its feeder in the discovery gate, and that attribute read must not
        # need IO; a row that is gone drops out of by_id), and the signup rows
        # whose `forfeited` the visit set. A visit changes no other object.
        fresh = await _reload_matches(db, TournamentMatch.tournament_id == tournament_id)
        by_id.clear()
        by_id.update({x.id: x for x in fresh})
        if sig_ids:
            (await db.execute(
                select(TournamentSignup)
                .where(TournamentSignup.id.in_(list(sig_ids)))
                .execution_options(populate_existing=True)
            )).scalars().all()

    # Legacy-shape self-repair, BEFORE any resolution consumes it (r4
    # find 1; same normalize-at-the-resolver pattern as the GF_RESET fix
    # below): the pre-fence builder emitted a 15-player odd LB feeder as a
    # ONE-prerequisite is_bye row, and lock persistence terminalized it
    # winnerless. The terminal-aware prereq gate would treat that row as an
    # empty terminal feeder and cut the missing WB loser after one loss —
    # and a data-fix migration alone cannot make deploy order safe (this
    # code could run first). Un-terminalizing here is complete: repair
    # precedes every consumption, self-heals rows written by an old builder
    # during a rolling deploy, and matches nothing current — new-builder LB
    # rows and vacancy-propagated byes always carry TWO prerequisites. The
    # repaired row resolves normally on the next pass once its feeder is
    # terminal.
    # ended_at is the ONE-SHOT discriminator (r5 find 2): lock persistence
    # writes builder byes with ended_at NULL, while every runtime vacancy
    # terminalization stamps it — without this term the repair re-opened a
    # repaired row the vacancy branch had LEGITIMATELY terminalized (its
    # feeder resolved with no loser), and with a dependent snapshotted
    # ahead of the feeder the pair flapped forever.
    # The read above only chooses candidates. Each candidate is visited in
    # its own savepoint: its row is locked alone FOR NO KEY UPDATE SKIP
    # LOCKED while its latest committed status is still 'bye_auto', and
    # reloaded; no row back leaves it alone. The whole predicate is checked
    # again on the locked row, and only then is the row written; a row that
    # fails it is declined and its lock given back by the rollback.
    def _legacy_lb_bye(x: TournamentMatch) -> bool:
        return (x.bracket_side == "L" and x.status == "bye_auto"
                and x.winner_signup_id is None
                and x.ended_at is None
                and len(list(x.prereq_match_ids or [])) == 1)

    for _cid in [x.id for x in by_id.values() if _legacy_lb_bye(x)]:
        try:
            async with db.begin_nested():
                _lm = (await db.execute(
                    select(TournamentMatch)
                    .where(and_(TournamentMatch.id == _cid,
                                TournamentMatch.tournament_id == tournament_id,
                                TournamentMatch.status == "bye_auto"))
                    .with_for_update(key_share=True, skip_locked=True)
                    .execution_options(populate_existing=True)
                )).scalar_one_or_none()
                if _lm is None:
                    continue
                if not _legacy_lb_bye(_lm):
                    raise _VisitDeclined()
                _lm.status = "pending"
                _lm.is_bye = False
                print(f"[TOURNAMENT] normalized legacy one-prereq LB bye {_cid} "
                      f"(tournament {tournament_id})")
        except _VisitDeclined:
            await _after_decline()

    def _loser_of(pre: TournamentMatch) -> Optional[uuid.UUID]:
        if pre.winner_signup_id is None:
            return None
        return pre.p1_signup_id if pre.winner_signup_id == pre.p2_signup_id else pre.p2_signup_id

    # Round-24 find 3: normalize a legacy one-prerequisite GF_RESET
    # (prereq_match_ids=[GF], prereq_roles=["W"]) to the two-role
    # encoding before generic resolution. The OLD API could persist
    # that shape in the migration-183-to-deploy window (pre-183 the
    # insert aborted on VARCHAR(4), so prod has none historically);
    # its single "W" role resolves one value and the resolver would
    # stamp p2=None, wedging the reset forever. Rewriting the arrays
    # here lets the standard resolver reconstruct WB-vs-LB on the
    # next pass — self-healing, idempotent.
    def _prereq_shape(match: TournamentMatch):
        normalize = (match.bracket_side == "GF_RESET"
                     and len(list(match.prereq_match_ids or [])) == 1)
        ids = list(match.prereq_match_ids or [])
        rls = list(match.prereq_roles or [])
        if normalize:
            ids = [ids[0], ids[0]]
            rls = ["L", "W"]
        return normalize, ids, rls

    # Wait only on prereqs that can still PRODUCE someone. A terminal
    # prereq without a winner (a fully-vacant propagated bye, below)
    # resolves too — it just contributes nobody to every role. Same
    # done-tuple idiom as the podium walk (a bye can never
    # un-terminal even though the notice path excludes it).
    _done = _MATCH_TERMINAL_STATES + ("bye_auto",)

    def _still_waiting(prereqs) -> bool:
        return any(p.winner_signup_id is None and p.status not in _done
                   for p in prereqs)

    for m in pending:
        _normalize_reset, prereq_ids, roles = _prereq_shape(m)
        # Discovery. `pending` and `by_id` come from unlocked reads (by_id is
        # built again after a declined visit). They only choose which matches
        # to visit: a match whose feeders are not all done here is skipped
        # with no lock and no write. Every decision below the lock is taken
        # from rows read under it.
        if prereq_ids and _still_waiting(
                [by_id[pid] for pid in prereq_ids if pid in by_id]):
            continue
        # LOCK ON VISIT (TOUR-ACTIVATE-RECHECK), ONE SAVEPOINT PER VISIT.
        # Taken only on a match whose feeders the discovery read shows as
        # done: one statement takes the match's row FOR NO KEY UPDATE (the
        # mode the pass's own UPDATE of the row takes) SKIP LOCKED, only
        # while the row's latest committed version is still 'pending' and in
        # this tournament, and reloads it. SKIP LOCKED waits for no row lock;
        # a lock on the table still makes the statement wait. No row back
        # means another transaction holds the row or has moved it out of
        # 'pending'; this pass does not write it, and when a plain read shows
        # it still pending, one line says it is held. Such a match is
        # activated by a later pass once no other transaction holds its row.
        # A visit that declines after its lock (the tournament no longer
        # running, a requested feeder missing from the re-read, a feeder not
        # done on the re-read, a held signup row, a missing seat) raises
        # _VisitDeclined: the savepoint is rolled back, which gives the
        # match's lock back at once and drops what the visit changed, and
        # _after_decline loads the matches again. A visit that writes leaves
        # the block normally (also by `continue`), which releases the
        # savepoint and keeps its lock to the commit. Any other exception
        # (the service-account refusal among them) rolls the savepoint back
        # and goes on up.
        # The explicit flush sends this transaction's own pending writes
        # before the reloads below; it keeps that order (own writes sent, then
        # the reloads) independent of the session's autoflush setting. Each
        # match is locked on its own visit, so a match this pass decides
        # earlier in the loop is read here as this transaction left it.
        _mid = m.id
        _forfeited_now: List[uuid.UUID] = []
        await db.flush()
        try:
            async with db.begin_nested():
                _held = (await db.execute(
                    select(TournamentMatch)
                    .where(and_(TournamentMatch.id == _mid,
                                TournamentMatch.tournament_id == tournament_id,
                                TournamentMatch.status == "pending"))
                    .with_for_update(key_share=True, skip_locked=True)
                    .execution_options(populate_existing=True)
                )).scalar_one_or_none()
                if _held is None:
                    _now_status = (await db.execute(
                        select(TournamentMatch.status).where(TournamentMatch.id == _mid)
                    )).scalar_one_or_none()
                    if _now_status == "pending":
                        print(f"[TOURNAMENT] activation: match {_mid} is held by another "
                              f"transaction; this pass leaves it pending")
                    continue
                m = _held
                # The tournament's status, read again under the match lock.
                _t_status = (await db.execute(
                    select(Tournament.status).where(Tournament.id == tournament_id)
                )).scalar_one_or_none()
                if _t_status != "running":
                    raise _VisitDeclined()
                _normalize_reset, prereq_ids, roles = _prereq_shape(m)
                # The feeders are read again under the lock, with
                # populate_existing. Every decision below uses the rows of this
                # re-read alone, held by position; a requested id it does not
                # return declines the visit.
                prereqs: List[TournamentMatch] = []
                if prereq_ids:
                    _reread = {_f.id: _f for _f in (await db.execute(
                        select(TournamentMatch)
                        .where(TournamentMatch.id.in_(sorted(set(prereq_ids), key=str)))
                        .execution_options(populate_existing=True)
                    )).scalars().all()}
                    _missing = sorted({str(pid) for pid in prereq_ids if pid not in _reread})
                    if _missing:
                        print(f"[TOURNAMENT] activation: match {_mid} declined, "
                              f"prerequisite {', '.join(_missing)} not found")
                        raise _VisitDeclined()
                    by_id.update(_reread)
                    prereqs = [_reread[pid] for pid in prereq_ids]
                resolved_p1 = m.p1_signup_id
                resolved_p2 = m.p2_signup_id
                # Break eligibility (item 2): only matches downstream of a PLAYED
                # match get the breather. A bye-fed W R2 at tournament start (top
                # seed's first real match) must start immediately — nobody just
                # played, and the announced start time is the contract.
                came_from_play = False
                if prereq_ids:
                    if _still_waiting(prereqs):
                        raise _VisitDeclined()
                    came_from_play = any(
                        p.status in ("completed", "forfeit", "double_forfeit") for p in prereqs)
                    # Resolve each prereq's contribution by its role tag, falling back
                    # to the legacy bracket_side defaults when prereq_roles is empty
                    # (sync tournaments built before the column existed).
                    resolved: List[Optional[uuid.UUID]] = []
                    for i, pre in enumerate(prereqs):
                        role = roles[i] if i < len(roles) else None
                        if role == "L":
                            resolved.append(_loser_of(pre))
                        elif role == "W":
                            resolved.append(pre.winner_signup_id)
                        else:
                            # Legacy fallback for single-elim TP / W.
                            if m.bracket_side == "TP":
                                resolved.append(_loser_of(pre))
                            else:
                                resolved.append(pre.winner_signup_id)
                    resolved_p1 = resolved[0] if len(resolved) >= 1 else None
                    resolved_p2 = resolved[1] if len(resolved) >= 2 else None

                # Forfeit detection: if either signup is forfeited, auto-advance the other.
                p1_sig = None
                p2_sig = None
                if resolved_p1:
                    p1_sig = (await db.execute(select(TournamentSignup).where(TournamentSignup.id == resolved_p1))).scalar_one_or_none()
                if resolved_p2:
                    p2_sig = (await db.execute(select(TournamentSignup).where(TournamentSignup.id == resolved_p2))).scalar_one_or_none()
                await _assert_tournament_service_policy(
                    db, player_ids=[s.player_id for s in (p1_sig, p2_sig) if s is not None])
                # Only persist resolved seats/legacy normalization after the full
                # authoritative roster has passed the service-account gate.
                if _normalize_reset:
                    m.prereq_match_ids = prereq_ids
                    m.prereq_roles = roles
                    print(f"[TOURNAMENT] normalized legacy one-prereq GF_RESET {m.id}")
                m.p1_signup_id = resolved_p1
                m.p2_signup_id = resolved_p2
                # Structural-vacancy propagation (fence r2 find 1). With every prereq
                # terminal, a None seat here is not "still waiting" — it is a bye's
                # missing loser (a bye has no loser to send down) or a vacant match's
                # missing winner, and it will never fill. The old defensive
                # `continue` below parked such a match forever: one locked-phase
                # withdrawal with an empty speculative pool wedged its losers-bracket
                # branch and the grand final behind it. The match becomes a bye for
                # the present seat, exactly like a builder pre-fill; with BOTH seats
                # vacant it goes terminal winnerless and the prereq gate above lets
                # dependents resolve it as contributing nobody, cascading the
                # vacancy. Deliberately NO _apply_terminal_transitions and NO
                # completion notices: like builder byes these are silent bookkeeping,
                # and keeping vacancy-decided outcomes out of the placement/reset/
                # betting machinery is the pay-nothing-on-non-played principle
                # (round-34 cut). GF_RESET is excluded — its rows exist only with
                # both seats derivable from a DECIDED grand final, and the
                # provenance machinery (rounds 35-36) owns every path that touches
                # it.
                if prereq_ids and m.bracket_side != "GF_RESET" \
                        and not (resolved_p1 and resolved_p2):
                    survivor = resolved_p1 or resolved_p2
                    m.is_bye = True
                    m.status = "bye_auto"
                    m.winner_signup_id = survivor
                    m.ended_at = now
                    print(f"[TOURNAMENT] vacancy propagation: match {m.id} "
                          f"({m.bracket_side} r{m.round}) -> bye_auto, "
                          f"survivor={survivor}")
                    continue
                # A REMOVED account is out right here, before this match can mint a
                # series/sct-* room: it never comes back, and the forfeit machinery
                # below advances the opponent. A BANNED one is not (Sid, 22 Dec 2026):
                # only a ban that stands when the deadline goes off costs the match, so
                # the match opens as for anybody and _resolve_overdue_match decides.
                # Before it writes the signup row, the visit takes that row FOR
                # NO KEY UPDATE SKIP LOCKED and reads `forfeited` again
                # (populate_existing, the same object as _sig); a row another
                # writer holds declines the visit. Only a FOR UPDATE holder makes the
                # seats' write wait: a delete, and none runs once the tournament runs.
                for _sig in (p1_sig, p2_sig):
                    if _sig is None or _sig.forfeited:
                        continue
                    _left_out = await _player_id_banned(db, _sig.player_id)
                    if _left_out == "removed":
                        _sig_id = _sig.id
                        _locked_sig = (await db.execute(
                            select(TournamentSignup)
                            .where(TournamentSignup.id == _sig_id)
                            .with_for_update(key_share=True, skip_locked=True)
                            .execution_options(populate_existing=True)
                        )).scalar_one_or_none()
                        if _locked_sig is None:
                            print(f"[TOURNAMENT] activation: signup {_sig_id} is held by another "
                                  f"transaction; match {_mid} left pending")
                            raise _VisitDeclined()
                        if not _locked_sig.forfeited:
                            _locked_sig.forfeited = True
                            _forfeited_now.append(_sig_id)
                            print(f"[TOURNAMENT] activation: {_left_out} signup {_sig_id} forfeited")
                now = datetime.now(timezone.utc)   # an end below is this visit's own: a place asks about a ban at it
                p1_ff = p1_sig is not None and p1_sig.forfeited
                p2_ff = p2_sig is not None and p2_sig.forfeited
                if p1_ff and not p2_ff and m.p2_signup_id:
                    m.winner_signup_id = m.p2_signup_id
                    m.status = "forfeit"
                    m.ended_at = now
                    await _apply_terminal_transitions(db, m, m.winner_signup_id)
                    await _enqueue_match_completion_notices(db, m)
                    continue
                if p2_ff and not p1_ff and m.p1_signup_id:
                    m.winner_signup_id = m.p1_signup_id
                    m.status = "forfeit"
                    m.ended_at = now
                    await _apply_terminal_transitions(db, m, m.winner_signup_id)
                    await _enqueue_match_completion_notices(db, m)
                    continue
                if p1_ff and p2_ff:
                    # Both no-showed. Downstream matches need a winner_signup_id to
                    # keep progressing. Award to the LOWER-penalty player (more
                    # reliable historically) as a fair tiebreak; strict-alphabetical
                    # signup_id UUID as last-resort deterministic fallback if both
                    # have equal penalty. (Flag #3 / Review #5)
                    p1_sig = (await db.execute(select(TournamentSignup).where(TournamentSignup.id == m.p1_signup_id))).scalar_one_or_none()
                    p2_sig = (await db.execute(select(TournamentSignup).where(TournamentSignup.id == m.p2_signup_id))).scalar_one_or_none()
                    winner_id = m.p1_signup_id
                    if p1_sig and p2_sig:
                        if p2_sig.penalty_at_signup < p1_sig.penalty_at_signup:
                            winner_id = m.p2_signup_id
                        elif p1_sig.penalty_at_signup == p2_sig.penalty_at_signup and str(m.p2_signup_id) < str(m.p1_signup_id):
                            winner_id = m.p2_signup_id
                    m.status = "double_forfeit"
                    m.winner_signup_id = winner_id
                    m.ended_at = now
                    await _apply_terminal_transitions(db, m, winner_id)
                    await _enqueue_match_completion_notices(db, m)
                    continue

                if not (m.p1_signup_id and m.p2_signup_id):
                    raise _VisitDeclined()  # defensive: a match with a missing seat

                # Create ranked_series with tournament flags.
                player_ids = [
                    (await db.execute(select(TournamentSignup.player_id).where(TournamentSignup.id == m.p1_signup_id))).scalar_one(),
                    (await db.execute(select(TournamentSignup.player_id).where(TournamentSignup.id == m.p2_signup_id))).scalar_one(),
                ]
                series = RankedSeries(
                    id=uuid.uuid4(),
                    player1_id=player_ids[0],
                    player2_id=player_ids[1],
                    p1_series_wins=0, p2_series_wins=0,
                    status="active",
                    tournament_id=tournament_id,
                    is_tournament=True,
                    created_at=now,
                )
                db.add(series)
                m.series_id = series.id
                # The server has just put this pair into this sitting, and it says so
                # here for the same reason the queue, match-report and preflight paths
                # do: the leave-report rule asks which sitting the server last put a
                # pair into, and a series born without that record is one neither arm
                # of the rule will accept a report against. Flushed first so the grant's
                # foreign key has its series row to point at. Deferred import per this
                # file's convention.
                from main import _publish_pair_sitting, ROOM_RULES_DEFAULT  # noqa: PLC0415 — file convention
                # Room rules (migration 306): a tournament room is formed by the
                # bracket, not by a queue or a hosted lobby, so nobody chose a rule
                # for it — it plays the vanilla defaults, and its history says so
                # instead of reading as unknown. Written before the flush below.
                series.rules = dict(ROOM_RULES_DEFAULT)
                await db.flush()
                await _publish_pair_sitting(db, series)
                # Server-issued Photon room name. Both clients pull this from
                # /api/v1/tournaments/current rather than deriving it from match.id
                # locally — kills the dual-derivation race that could land them
                # in different rooms if the string-split logic ever drifted.
                # Format kept compatible with the legacy "sct-<12hex>" convention
                # so older clients that still derive client-side won't see a
                # mismatch (they'll arrive at the same room name).
                m.photon_room_name = "sct-" + str(m.id).replace("-", "")[:12]
                # ASYNC KEEPS ITS ROOM NAME even though nothing uses it any more: a
                # client older than this batch still reads photon_room_name for async
                # matches, and removing it would strand those players mid-tournament
                # with no room to join at all. Async simply stops SHOWING it. What
                # async does NOT get is a region — see the lock-time block for why
                # (it binds by player pair from any room, so there is nothing to
                # converge on and #49 cannot apply to it).
                #
                # SYNC: resolve the region for THIS PAIR, here, in the same statement
                # block as the room name. This is the right grain and the right
                # moment — both signups are final, the bracket has just re-paired for
                # this round, and it is minutes ahead of play and off the critical
                # path. IMMUTABLE from here on: a recompute after one client has
                # already dispatched (the client memoizes per match_id) puts the two
                # in different rooms, which is a DOUBLE no-show forfeit. The
                # `not m.photon_region` guard makes that structural rather than a
                # promise — this loop only visits status='pending' rows and sets the
                # status away from pending, so a second visit should be impossible;
                # the guard is what makes "should be" not matter.
                if t.kind != "async" and not m.photon_region:
                    m.photon_region = await _pick_region_for_players(
                        db, player_ids, t.photon_region, label=f"match {m.id}")
                # Sync matches downstream of a played match: don't go straight to 'ready' — give both
                # players a breather (item 2). The match sits in 'scheduled' with the room provisioned;
                # _flip_scheduled_matches promotes it to 'ready' when the break elapses, or immediately
                # once BOTH players press Play Now (early_ok_signup_ids). Start-wave matches (round 1,
                # bye-fed round 2) have no break — players were just told the start time. Async: 7 days.
                # The clock is read again behind the waits for the players' rows and the pair's key:
                now = datetime.now(timezone.utc)   # the match opens now, and its deadline counts from here
                if t.kind == "async":
                    m.status = "ready"
                    m.started_at = now   # ready transition - feeds the bot's 3-day nag
                    m.deadline_at = now + timedelta(days=ASYNC_MATCH_DEADLINE_DAYS)
                    m.ready_deadline_at = m.deadline_at
                    # Durable readiness DM (Codex tournament r2 find 4). The
                    # 'scheduled' branch below deliberately does NOT enqueue — its
                    # later break-end flip goes through _flip_scheduled_matches,
                    # which enqueues at the actual ready transition.
                    await _enqueue_match_ready_notices(db, t, m)
                elif came_from_play:
                    m.status = "scheduled"
                    m.scheduled_ready_at = now + timedelta(seconds=MATCH_BREAK_SECONDS)
                else:
                    m.status = "ready"
                    m.started_at = now   # ready transition (see the flip site's note)
                    # July 20 item 7: round 1 gets the same 600s as rounds 2+ — the
                    # lock DM promises "5-10 min grace" and a force-started tournament's
                    # only real notice window is exactly this deadline; 300s punished
                    # slow ROUNDS launches.
                    grace = MATCH_READY_GRACE_SECONDS * 2
                    m.ready_deadline_at = now + timedelta(seconds=grace)
                    await _enqueue_match_ready_notices(db, t, m)
        except _VisitDeclined:
            await _after_decline(_forfeited_now)


async def _apply_terminal_transitions(db: AsyncSession, m: TournamentMatch, winner_signup_id):
    """Bracket-progression + (series-decided only) podium transitions for a
    match that just reached a terminal state. Called from every terminal-
    resolution site (series completion via the report hook, activation
    forfeits, no-show sweep forfeits) so the bracket record is coherent.

    ROUND-34 CUT — read before "improving" this: podium fields, placed
    ranks, and therefore prizes/trophy authority are minted ONLY when
    m.status == 'completed' (series-decided, reached solely through the
    report hook's atomic validity-checked advance). Forfeit/double_forfeit
    terminals advance the bracket exactly as HEAD does — status + winner +
    (for an LB-champion GF) the GF_RESET row — and mint NOTHING: rounds
    33-35 proved that paying forfeit-decided or revoked-provenance gates
    turns any ancestor reversal into a candidate-only wrong payout, and
    HEAD's pay-nothing-on-forfeit behavior was its safety. A GF_RESET
    created by a NO-SHOW/BAN forfeit is bracket bookkeeping: those seats
    carry persistent forfeited flags, so activation resolves it by forfeit
    — never played, never minted here (a PLAYED reset's mint revalidates
    its GF provenance, round-35 find 1). A reset created by a MATCH-SCOPED
    self-forfeit (Phase B) is different by design: the conceder keeps NO
    flag, so the reset activates and plays normally — the WB champion who
    conceded GF#1 genuinely gets their second life, and a played reset
    mints through the report hook as usual.

    Aug 22 lifecycle pass: the ROUND-34 CUT above still holds at THIS site —
    forfeit terminals mint nothing HERE. The forfeited-finals podium gap it
    left (r2 find 3: a forfeited GF completed the tournament with a NULL
    podium) is closed at the other end, inside the completion CAS
    transaction — see _mint_forfeit_decided_podium."""
    await _assert_signup_service_policy(
        db, [m.p1_signup_id, m.p2_signup_id])
    # Terminal-series wager settlement (Aug 22 lifecycle pass, tournament
    # r1 find 4 / r2 find 4): a forfeit/double_forfeit row deliberately
    # leaves its RankedSeries 'active' (bracket status owns the outcome),
    # which stranded every unsettled stake — tournament series are exempt
    # from _prune_stale_series' abandon/stall modes and _settle_series_bets
    # fires only on series completion (mode 3 there is the deploy-gap
    # reconciliation for THIS hook, not a general tournament prune). REFUND, never settle (#241): these
    # statuses are only written when _decided_series_takes_precedence found
    # no valid completed result — the wagered SERIES OUTCOME never
    # materialized (the partial BO3 may have progressed past the bet's 0-0
    # admission point, but no series winner exists to settle against);
    # paying a side here would also let a concession mint house gold for a
    # colluding bettor (#283). Runs in the
    # SAME transaction as the terminal write and BEFORE the winner-signup
    # early-return below, and is deliberately NOT savepointed: if the
    # refund fails, the terminal transition rolls back with it and the
    # sweep retries next tick — a visible conservative wedge beats a
    # silent re-strand.
    if m.status in ("forfeit", "double_forfeit") and m.series_id is not None:
        from main import _refund_series_bets
        _n_refunded = await _refund_series_bets(
            db, m.series_id, "refund_tournament_forfeit")
        if _n_refunded:
            print(f"[TOURNAMENT] refunded {_n_refunded} unsettled bet(s) on "
                  f"series {m.series_id} (match {m.id} -> {m.status})")
    winner_sig = (await db.execute(select(TournamentSignup).where(
        TournamentSignup.id == winner_signup_id))).scalar_one_or_none()
    if winner_sig is None:
        print(f"[TOURNAMENT] terminal: winner signup {winner_signup_id} not found "
              f"for match {m.id} — skipping placement transitions")
        return
    loser_signup_id = m.p1_signup_id if winner_sig.id == m.p2_signup_id else m.p2_signup_id
    t = await _get_tournament(db, m.tournament_id)
    total_rounds = _total_rounds_for(t)
    # Round-34 cut: podium fields, placed ranks — and therefore prizes and
    # trophy authority — are minted ONLY for SERIES-decided terminals
    # (status 'completed', which reaches here solely via the report hook's
    # atomic advance, whose series was validity-checked under its locked
    # read). Forfeit/double_forfeit terminals advance the BRACKET exactly
    # as HEAD does (status + winner + GF_RESET creation) and mint nothing:
    # rounds 33-34 proved that monetizing forfeit-decided gates turns
    # every ancestor/partial-series reversal into a candidate-only wrong
    # payout, and the completion-vs-reversal serializability that would
    # license it is the same lock-plane problem rounds 24-31 proved
    # unbuildable here. HEAD's pay-nothing-on-forfeit behavior was its
    # safety; we keep it deliberately.
    _mint_podium = m.status == "completed"
    # Round-36 find 1: when a played GF_RESET mints, the caller must
    # re-validate the authorizing GF series AFTER every award write (the
    # last possible wait point) — this return value carries that series id.
    _recheck_sid = None

    # Placement assignment — differs by FORMAT, not kind. Both sync and async
    # can run double-elim; only the legacy single_elim_bo3 path uses the old
    # W-final + TP placements.
    if t.format == "double_elim_bo3":
        # Double-elim placements: GF winner = 1st, GF loser = 2nd, LB final
        # loser = 3rd. GF_RESET (bracket reset) may fire after GF — handled
        # below; we postpone finalizing 1st/2nd until bracket_reset is skipped
        # or GF_RESET completes.
        if m.bracket_side == "GF_RESET":
            if _mint_podium:
                # Round-35 find 1: revalidate RESET PROVENANCE. This is the
                # one payable path that exists in the candidate but not in
                # HEAD (HEAD could never create a playable reset — width
                # abort pre-183, seat-wipe post-183), so its authority chain
                # cannot be inherited-by-identity: the reset only EXISTS
                # because its GF series said the LB champion won. This read
                # catches every COMMITTED reversal; an IN-FLIGHT reversal is
                # invisible to it (round-36 find 1: participant overlap only
                # ORDERS our later prize writes after the reversal — it does
                # not re-validate), so the id is also returned to the caller
                # for a FINAL recheck after every award write, past the last
                # possible wait point, with rollback on failure.
                _gf_ok = True
                _gf_ids = list(m.prereq_match_ids or [])
                if _gf_ids:
                    _gf_row = (await db.execute(select(TournamentMatch).where(
                        TournamentMatch.id == _gf_ids[0]))).scalar_one_or_none()
                    if _gf_row is not None and _gf_row.series_id is not None:
                        _gf_inv = (await db.execute(text(
                            "SELECT 1 FROM ranked_series rs WHERE rs.id = :sid "
                            "AND " + _SERIES_REVERSED_SQL + " LIMIT 1"),
                            {"sid": str(_gf_row.series_id)})).first()
                        if _gf_inv:
                            _gf_ok = False
                            print(f"[TOURNAMENT] GF_RESET {m.id} completed but its "
                                  f"authorizing GF series {_gf_row.series_id} was "
                                  f"REVERSED — podium NOT minted (bracket status "
                                  f"stands); admin follow-up required")
                        else:
                            _recheck_sid = _gf_row.series_id
                if _gf_ok:
                    t.winner_signup_id = winner_sig.id
                    t.runner_up_signup_id = loser_signup_id
                    winner_sig.placed_rank = 1
                    loser_sig = (await db.execute(select(TournamentSignup).where(TournamentSignup.id == loser_signup_id))).scalar_one_or_none()
                    if loser_sig:
                        loser_sig.placed_rank = 2
        elif m.bracket_side == "GF":
            # GF has two prereqs: WB final (role W) and LB final (role W). If
            # GF winner came from the LB side, they force a bracket reset.
            # Identify sides by prereq_match_ids[0] (WB final) and [1] (LB final).
            prereq_ids = list(m.prereq_match_ids or [])
            wb_champ = None
            lb_champ = None
            if len(prereq_ids) >= 2:
                wb_final = (await db.execute(select(TournamentMatch).where(TournamentMatch.id == prereq_ids[0]))).scalar_one_or_none()
                lb_final = (await db.execute(select(TournamentMatch).where(TournamentMatch.id == prereq_ids[1]))).scalar_one_or_none()
                wb_champ = wb_final.winner_signup_id if wb_final else None
                lb_champ = lb_final.winner_signup_id if lb_final else None
            if lb_champ and winner_sig.id == lb_champ:
                # LB champ won GF: insert GF_RESET as a new pending match.
                # WB champ gets a second life. If GF_RESET ends, the winner is
                # tournament champion; otherwise GF_RESET activates and plays.
                # Async GF_RESET gets the same 7-day deadline as any other
                # async match so the bracket doesn't hang indefinitely if the
                # LB champ goes offline after forcing the reset.
                reset_deadline = None
                if t.kind == "async":
                    reset_deadline = datetime.now(timezone.utc) + timedelta(days=ASYNC_MATCH_DEADLINE_DAYS)
                reset_row = TournamentMatch(
                    id=uuid.uuid4(),
                    tournament_id=t.id,
                    round=m.round + 1,
                    bracket_side="GF_RESET",
                    slot_idx=0,
                    p1_signup_id=wb_champ,   # WB champ (had no prior loss)
                    p2_signup_id=lb_champ,   # LB champ (won the first GF)
                    # Round-23 find 2: BOTH contributions, [GF loser, GF
                    # winner] — activation's generic prereq resolver
                    # OVERWRITES p1/p2 from these, and the old single
                    # ["W"] entry resolved one value, stamping p2 = None
                    # and wedging the reset forever (its two-seat guard
                    # skips seatless matches). L+W reconstructs WB champ
                    # vs LB champ, matching the prefill.
                    prereq_match_ids=[m.id, m.id],
                    prereq_roles=["L", "W"],
                    is_bye=False,
                    status="pending",
                    deadline_at=reset_deadline,
                    ready_deadline_at=reset_deadline,
                )
                db.add(reset_row)
                print(f"[TOURNAMENT] Bracket reset triggered for {t.id}: LB champ {lb_champ} forced GF_RESET")
            elif _mint_podium:
                # WB champ held — tournament over, they're 1st.
                t.winner_signup_id = winner_sig.id
                t.runner_up_signup_id = loser_signup_id
                winner_sig.placed_rank = 1
                loser_sig = (await db.execute(select(TournamentSignup).where(TournamentSignup.id == loser_signup_id))).scalar_one_or_none()
                if loser_sig:
                    loser_sig.placed_rank = 2
        elif m.bracket_side == "L" and len(list(m.prereq_match_ids or [])) >= 1:
            # Determine if this was the LB final (loser → 3rd place) by checking
            # the bracket_side of downstream matches — LB final feeds GF.
            dq = select(TournamentMatch).where(and_(
                TournamentMatch.tournament_id == t.id,
                TournamentMatch.bracket_side == "GF",
            ))
            gf = (await db.execute(dq)).scalar_one_or_none()
            if _mint_podium and gf and m.id in (gf.prereq_match_ids or []):
                # LB final loser = 3rd place
                t.third_place_signup_id = loser_signup_id
                loser_sig = (await db.execute(select(TournamentSignup).where(TournamentSignup.id == loser_signup_id))).scalar_one_or_none()
                if loser_sig:
                    loser_sig.placed_rank = 3
    else:
        # Sync single-elim placement logic (unchanged from Phase 1).
        if not _mint_podium:
            pass
        elif m.bracket_side == "W" and m.round == total_rounds:
            t.winner_signup_id = winner_sig.id
            t.runner_up_signup_id = loser_signup_id
            winner_sig.placed_rank = 1
            loser_sig = (await db.execute(select(TournamentSignup).where(TournamentSignup.id == loser_signup_id))).scalar_one_or_none()
            if loser_sig:
                loser_sig.placed_rank = 2
        elif m.bracket_side == "TP":
            t.third_place_signup_id = winner_sig.id
            winner_sig.placed_rank = 3
            loser_sig = (await db.execute(select(TournamentSignup).where(TournamentSignup.id == loser_signup_id))).scalar_one_or_none()
            if loser_sig:
                loser_sig.placed_rank = 4

    return _recheck_sid


# Terminal bracket-match states. bye_auto is deliberately NOT here for the
# notice path: a bye completes nothing a player just played.
_MATCH_TERMINAL_STATES = ("completed", "forfeit", "double_forfeit")


async def _enqueue_match_completion_notices(db: AsyncSession, m: TournamentMatch,
                                            cause: Optional[str] = None) -> None:
    """Queue match-completion DM notices for BOTH participants of a match that
    just reached a terminal state (Aug 14 contract, kinds: match_won_waiting /
    match_won_next_ready / match_lost_lb / match_lost_out). Same table +
    delivery/ack shape as availability_check (#105/#167); the bot polls
    GET /internal/tournament-notices and acks after the DM lands. Old bot
    builds ack-and-skip unknown notice_type values, so nothing starves.

    NEVER in the failure domain of the bracket advance it announces (#187):
    everything runs inside a SAVEPOINT and any error is logged, not raised —
    asyncpg poisons the whole transaction on a failed statement otherwise
    (#235), which would take the completion itself down with the DM.

    IDEMPOTENCY: the table's UNIQUE is (tournament_id, player_id,
    notice_type) — one row per kind per player per tournament — but a player
    legitimately earns the same match_won_* kind once per ROUND. The
    ON CONFLICT DO UPDATE below re-arms the existing row (fresh payload,
    notified_at = NULL) ONLY when the payload's match_id differs, so:
      - a RERUN of the completion path for the same match is a no-op (the
        contract's per-(match, recipient) idempotency), and
      - a later round's win supersedes the previous round's row instead of
        being silently swallowed by DO NOTHING. A superseded-but-undelivered
        notice is replaced, which is correct — "you won R2" strictly
        outranks a stale "you won R1" that never sent (rounds are minutes
        apart at minimum, so the window is theoretical anyway)."""
    _m_id = m.id
    try:
        async with db.begin_nested():
            # cause threads through to the inner builder's payload (b3 find
            # 1: the parameter landed on this wrapper while the payload
            # read it in the inner scope — a NameError the savepoint then
            # swallowed for EVERY terminal notice).
            await _enqueue_completion_notices_inner(db, m, cause)
    except Exception as ex:
        print(f"[TOURNAMENT] completion notices for match {_m_id} failed (non-fatal): {ex}")


async def _enqueue_completion_notices_inner(db: AsyncSession, m: TournamentMatch,
                                            cause: Optional[str] = None) -> None:
    if m.status not in _MATCH_TERMINAL_STATES or m.winner_signup_id is None:
        return
    if not (m.p1_signup_id and m.p2_signup_id):
        return
    t = await _get_tournament(db, m.tournament_id)
    all_matches = (await db.execute(select(TournamentMatch).where(
        TournamentMatch.tournament_id == m.tournament_id))).scalars().all()
    by_id = {x.id: x for x in all_matches}

    winner_id = m.winner_signup_id
    loser_id = m.p1_signup_id if winner_id == m.p2_signup_id else m.p2_signup_id
    _done_states = _MATCH_TERMINAL_STATES + ("bye_auto",)

    def _role_at(n: TournamentMatch, i: int) -> str:
        roles = list(n.prereq_roles or [])
        r = roles[i] if i < len(roles) else None
        if r in ("W", "L"):
            return r
        # Legacy empty-roles fallback — same rule _activate_ready_matches uses.
        return "L" if n.bracket_side == "TP" else "W"

    def _loser_of_match(p: TournamentMatch):
        if p.winner_signup_id is None:
            return None
        return p.p1_signup_id if p.winner_signup_id == p.p2_signup_id else p.p2_signup_id

    def _consumer_of(mid, want_role: str):
        """The match that consumes mid's winner ("W") or loser ("L")."""
        for n in all_matches:
            if n.id == mid:
                continue
            for i, pid in enumerate(list(n.prereq_match_ids or [])):
                if pid == mid and _role_at(n, i) == want_role:
                    return n
        return None

    def _next_undecided_seated(subject):
        cands = [n for n in all_matches
                 if n.winner_signup_id is None
                 and n.status not in _done_states
                 and subject in (n.p1_signup_id, n.p2_signup_id)]
        cands.sort(key=lambda n: (n.round, str(n.id)))
        return cands[0] if cands else None

    def _opponent_info(n: TournamentMatch, subject):
        """(opponent_signup_id | None, waiting_prereq_match | None) for the
        subject's seat in their next match n. Seats win when populated;
        otherwise the opponent is resolved from n's OTHER prereq's decided
        contribution, so a forfeit-path notice (no activation ran yet) can
        still name a known opponent instead of claiming to wait."""
        opp = None
        if n.p1_signup_id == subject:
            opp = n.p2_signup_id
        elif n.p2_signup_id == subject:
            opp = n.p1_signup_id
        if opp is not None:
            return opp, None
        pids_n = list(n.prereq_match_ids or [])
        if len(pids_n) < 2:
            return None, None
        subj_idx = None
        for i, pid in enumerate(pids_n):
            p = by_id.get(pid)
            if p is None:
                continue
            contrib = p.winner_signup_id if _role_at(n, i) == "W" else _loser_of_match(p)
            if contrib == subject:
                subj_idx = i
                break
        if subj_idx is None:
            return None, None
        j = 1 - subj_idx
        p = by_id.get(pids_n[j]) if 0 <= j < len(pids_n) else None
        if p is None:
            return None, None
        contrib = p.winner_signup_id if _role_at(n, j) == "W" else _loser_of_match(p)
        if contrib is not None and contrib != subject:
            return contrib, None
        return None, p

    def _fate(subject, want_role: str):
        """(next_match | None, opponent_signup | None, waiting_match | None).
        next_match None = no onward match (champion / TP winner / eliminated)."""
        n = _next_undecided_seated(subject)
        if n is None:
            n = _consumer_of(m.id, want_role)
            # An already-resolved consumer (insta-forfeit cascade — e.g. the
            # opponent seat was a banned/forfeited signup): follow the chain
            # while the subject keeps winning; anything else means they are
            # out. Bounded — a bracket is at most ~5 rounds deep either side.
            steps = 0
            while (n is not None and steps < 12
                   and (n.winner_signup_id is not None or n.status in _done_states)):
                if n.winner_signup_id != subject:
                    return None, None, None
                n = _consumer_of(n.id, "W")
                steps += 1
            # Step-cap tail guard: if the walk ran out with n still decided,
            # answer "no onward match" rather than describing a decided one.
            if n is not None and (n.winner_signup_id is not None or n.status in _done_states):
                return None, None, None
        if n is None:
            return None, None, None
        opp, wait = _opponent_info(n, subject)
        return n, opp, wait

    w_next, w_opp, w_wait = _fate(winner_id, "W")
    l_next, l_opp, l_wait = _fate(loser_id, "L")

    # One name/player lookup for everyone the payloads mention.
    need = {winner_id, loser_id, w_opp, l_opp}
    for w in (w_wait, l_wait):
        if w is not None:
            need.add(w.p1_signup_id)
            need.add(w.p2_signup_id)
    ids = [str(x) for x in need if x]
    sig_map = {}
    if ids:
        for r in (await db.execute(text(
            "SELECT ts.id::text AS sig_id, ts.player_id, ts.placed_rank, "
            "       ts.forfeited, ts.disqualified_at, p.deleted_at, "
            "       p.steam_id, p.display_name "
            "  FROM tournament_signups ts JOIN players p ON p.id = ts.player_id "
            " WHERE ts.id = ANY(CAST(:ids AS uuid[]))"), {"ids": ids})).mappings().all():
            sig_map[r["sig_id"]] = r

    def _name(sig_id) -> str:
        r = sig_map.get(str(sig_id)) if sig_id else None
        return (r["display_name"] if r else None) or "TBD"

    def _steam(sig_id) -> str:
        r = sig_map.get(str(sig_id)) if sig_id else None
        return (r["steam_id"] if r else None) or ""

    def _waiting_str(w) -> str:
        if w is None:
            return "TBD"
        a, b = _name(w.p1_signup_id), _name(w.p2_signup_id)
        return "TBD" if (a == "TBD" and b == "TBD") else f"{a} vs {b}"

    def _next_extra(n, opp, wait) -> dict:
        extra = {
            "next_match_label": _round_label(n.bracket_side, n.round),
            "next_round": int(n.round or 0),
            "next_bracket_side": n.bracket_side or "",
            "next_deadline_ts": int(n.deadline_at.timestamp()) if n.deadline_at else None,
            # Codex tournament-batch r1 find 7: "opponent known" is NOT
            # "match ready" — a sync match can sit 'scheduled' through the
            # between-rounds break with both seats filled. The bot renders
            # go-now copy only for 'ready' and holding copy otherwise.
            "next_status": n.status or "",
        }
        if opp is not None:
            extra["opponent_name"] = _name(opp)
            extra["opponent_steam_id"] = _steam(opp)
        else:
            extra["waiting_on"] = _waiting_str(wait)
        return extra

    def _out(sig_id) -> str:
        """Why this seat is out of the whole tournament, or "" while it is in it.
        `forfeited` is the word (_disqualify): the activation gives each later match
        of the seat to the other one. The caller's mark is read here: the ORM reads
        above sent it to the database."""
        r = sig_map.get(str(sig_id)) if sig_id else None
        if r is None or not r["forfeited"]:
            return ""
        return "removed" if r["deleted_at"] else "ban" if r["disqualified_at"] else "absent"

    async def _ins(recipient_sig_id, ntype: str, extra: dict) -> None:
        row = sig_map.get(str(recipient_sig_id))
        if row is None:
            return
        payload = json.dumps({
            "kind": t.kind,
            "label": f"{_kind_label(t.kind)} tournament",
            "tournament_id": str(t.id),
            "match_id": str(m.id),
            "resolution": m.status,   # completed | forfeit | double_forfeit
            # Phase B b2 find 3: how the terminal came about, when the
            # writer knows — 'self_forfeit' | 'mutual_concession'. The bot
            # words a mutual-concession double forfeit honestly instead of
            # blaming a missed deadline; absent key (no-show sweep, old
            # rows) keeps the legacy wording (#152/#329 fallback contract).
            **({"cause": cause} if cause else {}),
            "round": int(m.round or 0),
            "bracket_side": m.bracket_side or "",
            "match_label": _round_label(m.bracket_side, m.round),
            **extra,
        })
        # See the idempotency note in the caller's docstring: DO UPDATE
        # re-arms ONLY when this is a DIFFERENT match's notice. The conflict
        # target can only ever collide with a row of the SAME notice_type, so
        # the stored payload here is always this code's JSON — the ::jsonb
        # cast cannot hit availability_check's rows. A player who was told that
        # he is out ("out") is told it once: his later matches end by themselves.
        await db.execute(text(
            "INSERT INTO tournament_notices (tournament_id, player_id, notice_type, payload) "
            "VALUES (:tid, :pid, :ntype, :payload) "
            "ON CONFLICT (tournament_id, player_id, notice_type) DO UPDATE "
            "   SET payload = EXCLUDED.payload, created_at = NOW(), notified_at = NULL "
            " WHERE COALESCE(tournament_notices.payload::jsonb ->> 'match_id', '') "
            "       IS DISTINCT FROM COALESCE(EXCLUDED.payload::jsonb ->> 'match_id', '')"
            "   AND tournament_notices.payload::jsonb ->> 'out' IS NULL"
        ), {"tid": t.id, "pid": row["player_id"], "ntype": ntype, "payload": payload})

    # A terminal result supersedes THIS match's own undelivered readiness DM
    # (Codex tournament r6 find 2): if Discord was down from activation
    # through completion, the unacked match_ready would otherwise deliver on
    # recovery BEFORE the result, telling players to go play an already-
    # completed match. Scoped strictly to this match_id and to unnotified
    # rows — the recipients' NEXT match_ready (different match_id) and every
    # delivered row are untouched.
    await db.execute(text(
        "UPDATE tournament_notices SET notified_at = NOW() "
        " WHERE tournament_id = :tid AND notice_type = 'match_ready' "
        "   AND notified_at IS NULL "
        "   AND COALESCE(payload::jsonb ->> 'match_id', '') = :mid"
    ), {"tid": t.id, "mid": str(m.id)})

    # WINNER. No onward match = champion / TP winner — a terminal-win DM
    # (Codex tournament-batch r1 find 4: the completion watcher grants roles
    # and posts publicly but never DMs the winner, so "both participants get
    # a completion notice" was false exactly at the podium). placed_rank is
    # answerable here only on the REPORT-HOOK path, where
    # _maybe_complete_tournament runs before this hook. SWEEP/activation
    # forfeit callers enqueue BEFORE completion exists, so a forfeit-decided
    # final/TP writes final_placement None here — the completion filler
    # repairs every still-undelivered row when it later mints (lifecycle r1
    # find 11); an already-delivered generic DM stays generic.
    # The winner of a double forfeit is a bookkeeping carrier and can be marked
    # himself: he does not advance, he is out, and reads that.
    if m.status == "double_forfeit" and _out(winner_id):
        await _ins(winner_id, "match_lost_out", {"eliminated": True, "final_placement": None,
                                                 "out": _out(winner_id)})
    elif w_next is not None:
        if w_opp is not None:
            await _ins(winner_id, "match_won_next_ready", _next_extra(w_next, w_opp, None))
        else:
            await _ins(winner_id, "match_won_waiting", _next_extra(w_next, None, w_wait))
    else:
        wrow = sig_map.get(str(winner_id))
        await _ins(winner_id, "tournament_won", {
            "final_placement": (int(wrow["placed_rank"])
                                if (wrow and wrow["placed_rank"] is not None) else None),
        })

    # LOSER. An onward match (LB drop, TP match, GF bracket reset) = NOT
    # eliminated; no onward match = out, with final placement when the
    # podium minted one. A loser who is out of the tournament has no onward match,
    # though the bracket still seats him in one: this runs before the activation.
    if l_next is not None and not _out(loser_id):
        extra = _next_extra(l_next, l_opp, l_wait)
        extra["eliminated"] = False
        await _ins(loser_id, "match_lost_lb", extra)
    else:
        lrow = sig_map.get(str(loser_id))
        await _ins(loser_id, "match_lost_out", {
            "eliminated": True,
            "final_placement": (int(lrow["placed_rank"])
                                if (lrow and lrow["placed_rank"] is not None) else None),
            **({"out": _out(loser_id)} if _out(loser_id) else {}),
        })


class _FillerProvenanceReversed(Exception):
    """Module-private: raised inside _maybe_complete_tournament's completion
    SAVEPOINT when the post-award whole-bracket recheck finds a series
    reversed mid-completion (lifecycle r1 find 9's lesson: raising OUT of
    _maybe_complete_tournament rolled back the report-hook caller's whole
    advance savepoint, wedging a decided-but-unadvanced sibling match
    forever — the completion gate then never re-fired. Caught INSIDE
    _maybe_complete_tournament instead: only the completion claim, filler
    podium, notice repair, and prizes retract; the caller's own advance
    survives, and the next completer's pre-mint veto sees the committed
    reversal and completes with a null podium)."""


class _ResetProvenanceReversed(Exception):
    """Module-private: raised inside advance's SAVEPOINT when the final
    provenance recheck finds the authorizing GF series reversed. Rolls back
    exactly the tournament-advance work (round-37 find 1: a ROOT session
    rollback expires EVERY persistent identity in the shared session —
    rollback expiration ignores expire_on_commit=False — and the report
    hook's response construction then dies on expired attribute access.
    A savepoint rollback expires only the identities dirtied inside it:
    the match/tournament/signup rows this saga touched, none of which the
    hook reads afterward)."""


async def advance_tournament_match(db: AsyncSession, series_id: uuid.UUID) -> None:
    """Call from main.py after a tournament series completes. Marks the match
    winner, sets placed_rank for eliminated players, activates downstream matches,
    and closes the tournament if the final + TP are both done.

    Idempotent on re-entry: if the match is already marked completed, returns
    without re-assigning placed_rank or triggering prizes a second time. This
    protects against double-invocation from retried /matches POSTs. Its callers:
    the report hook, and tournament_stuck (the tick once, and the staff)."""
    now = datetime.now(timezone.utc)

    # Find the match + series. with_for_update() serializes concurrent
    # advance_tournament_match invocations (retried /matches POSTs racing
    # within the same millisecond, or tournament_stuck's for a match whose hook
    # failed; round 33 deleted the sweep-side recovery). The
    # second caller waits for the first to commit, then sees the status
    # guard below and returns cleanly. (Review #4)
    mq = select(TournamentMatch).where(TournamentMatch.series_id == series_id).with_for_update()
    m = (await db.execute(mq)).scalar_one_or_none()
    if not m:
        return  # not a tournament match

    # Status guard: already advanced, don't re-process.
    if m.status in ("completed", "forfeit", "double_forfeit"):
        return

    # SCOPE NOTE (rounds 24-27, the finalization lock saga): this read is
    # deliberately LOCK-FREE. Every locked variant proved worse: a series
    # lock inverted players-before-series vs reversal (r25 f1); sorted
    # participant prelocks ABBA'd third-place advance vs semifinal
    # reversal through out-of-pair podium writes (r26 f1); splitting the
    # transaction to release those locks made completion non-idempotent
    # (double podium payout, r27 f1) and let a crash-then-reversal
    # permanently contradict the bracket (r27 f2); sorting the prize pass
    # ABBA'd against participant-then-bettor writers (r27 f3 — the #204
    # wide-locker class). The single-transaction, no-early-player-lock
    # shape below is HEAD's, which has none of those edges, PLUS two
    # lock-free improvements: populate_existing (the report-hook session
    # holds this series in its identity map with expire_on_commit=False
    # and would otherwise read a stale pre-reversal invalidated_at) and
    # the invalidated_at guard itself. RESIDUAL, pre-existing-equivalent
    # (r25 review: HEAD "has the same identity-map failure and also
    # advances that winner"): a reversal committing between this fresh
    # read and this transaction's commit still advances the just-reversed
    # winner — same window HEAD's report hook always had.
    sq = (select(RankedSeries).where(RankedSeries.id == series_id)
          .execution_options(populate_existing=True))
    series = (await db.execute(sq)).scalar_one()
    if (series.status != "completed" or not series.winner_id
            or series.invalidated_at is not None):
        return
    await _assert_tournament_service_policy(
        db, player_ids=[series.player1_id, series.player2_id])

    # Map series winner back to signup. Defensive: tolerate missing signup row
    # (e.g. manual cleanup) rather than exploding the whole match handler.
    winner_sig_q = select(TournamentSignup).where(and_(
        TournamentSignup.tournament_id == m.tournament_id,
        TournamentSignup.player_id == series.winner_id,
    ))
    winner_sig = (await db.execute(winner_sig_q)).scalar_one_or_none()
    if not winner_sig:
        print(f"[TOURNAMENT] advance: winner signup not found for series {series_id}, "
              f"match {m.id} — tournament state may be inconsistent")
        return
    # Round-38 find 1: cache the id as a PLAIN SCALAR before the savepoint —
    # the veto rollback expires `m` (dirtied inside the savepoint), and an
    # f-string reading m.id in the handler would raise MissingGreenlet and
    # swallow the actionable log.
    _m_id = m.id
    try:
        # Everything from the first mutation through the final provenance
        # recheck lives in ONE SAVEPOINT (#187/#235 house pattern) so a
        # provenance veto retracts exactly this saga's writes without
        # expiring the caller's earlier-committed identities (see
        # _ResetProvenanceReversed).
        async with db.begin_nested():
            await _advance_terminal_phase(db, m, winner_sig, now)
    except _ResetProvenanceReversed:
        print(f"[TOURNAMENT] advance ROLLED BACK for reset match {_m_id}: "
              f"authorizing GF series was reversed mid-advance — this "
              f"transaction's top-two mint, completion, and prize writes "
              f"are retracted (previously committed placements, e.g. an "
              f"earlier third place, survive); admin follow-up required")
        return


async def _advance_terminal_phase(db: AsyncSession, m: TournamentMatch,
                                  winner_sig, now) -> None:
    """The mutating tail of advance_tournament_match, isolated so the
    caller can run it inside a savepoint (round-37 find 1)."""
    m.winner_signup_id = winner_sig.id
    m.status = "completed"
    m.ended_at = now

    # Placement / prize / bracket-reset transitions — shared with every
    # forfeit-resolution site (round-22 find 2).
    _gf_recheck_sid = await _apply_terminal_transitions(db, m, winner_sig.id)

    # Fire downstream activation + possible tournament completion — ONE
    # transaction with the terminal work above (r27 f1/f2: the split made
    # completion non-idempotent and crash-divisible; single-transaction
    # visibility is what makes "last match terminal" and "completed +
    # prizes" atomic, exactly-once by construction).
    t = await _get_tournament(db, m.tournament_id)
    await _activate_ready_matches(db, m.tournament_id)
    await _maybe_complete_tournament(db, t)

    # Aug 14 contract: completion DM notices for BOTH participants. AFTER
    # activation + possible tournament completion, so "next match ready" and
    # the loser's placed_rank are answerable from current state. Inside the
    # caller's savepoint by construction — a provenance-veto rollback
    # retracts these rows together with the advance they announce.
    await _enqueue_match_completion_notices(db, m)

    # Round-36 find 1: FINAL provenance recheck for a minted reset podium,
    # placed AFTER every award write — i.e. past the last statement that
    # can WAIT on the reversal's held player rows. Outcomes (round-37
    # audit): (a) the GF reversal committed before this statement
    # (including the schedule where our prize UPDATE waited behind its
    # player locks and resumed after its commit) — this fresh READ
    # COMMITTED statement sees invalidated_at and the raise below rolls
    # back the whole savepointed saga; (b) the reversal has not committed
    # — it is blocked on a player row our prize writes hold until OUR
    # commit, so completion wins the serialization and the reversal
    # becomes an ordinary post-completion reversal; (c) opposite partial
    # lock acquisition can deadlock, which Postgres resolves by aborting
    # ONE whole transaction — either way no unauthorized podium commits.
    # Ordering-after-invalidation is thereby converted into
    # validation-after-every-wait.
    if _gf_recheck_sid is not None:
        _gf_inv2 = (await db.execute(text(
            "SELECT 1 FROM ranked_series rs WHERE rs.id = :sid "
            "AND " + _SERIES_REVERSED_SQL + " LIMIT 1"),
            {"sid": str(_gf_recheck_sid)})).first()
        if _gf_inv2:
            raise _ResetProvenanceReversed()


def _total_rounds_for(t: Tournament) -> int:
    # Max round of any non-TP match in the bracket. Computed indirectly from
    # max_players: log2(next_pow2(max_players)). For sync single-elim with
    # max_players=16, that's 4.
    n = t.max_players
    x = 1
    r = 0
    while x < n:
        x *= 2
        r += 1
    return r


async def _mint_forfeit_decided_podium(db: AsyncSession, t: Tournament) -> list:
    """Fill ABSENT podium fields from forfeit-decided finals. Called ONLY by
    _maybe_complete_tournament, inside its completion SAVEPOINT, AFTER the
    CAS and authoritative re-read, in the SAME transaction that pays prizes
    (Aug 22 lifecycle pass, tournament r2 find 3: a forfeited Grand Final —
    reachable today through the no-show sweep — completed the tournament
    with NULL podium fields: no prize, no trophy, no history count for the
    present winner).

    Why minting is safe HERE and nowhere earlier: rounds 33-35 abandoned
    forfeit minting at MATCH-TERMINAL time because an ancestor reversal
    landing between the mint and the completion payment turned the stamped
    podium into a candidate-only wrong payout. At this site the window does
    not exist — exactly one transaction wins the completion CAS, and
    mint -> pay -> commit is one atomic step. A reversal committing AFTER
    completion has exactly HEAD's shape for played finals (admin follow-up),
    not new authority.

    Rules, each deliberate:
      * Fill only ABSENT fields — a played LB final's already-minted third
        place is never touched.
      * Mint only from rows whose status is exactly 'forfeit'. Never from
        'completed' (that authority belongs to the report hook alone — a
        null under a completed reset is the round-35 provenance VETO, and
        filling it here would restore exactly what the veto withheld).
        Never from 'double_forfeit' (its winner_signup_id is a bookkeeping
        carrier, not a present winner).
      * WHOLE-BRACKET provenance veto (lifecycle r1 find 2 + r2 find 4): a
        forfeit winner proved nothing in the deciding match itself — their
        seat authority rests ENTIRELY on upstream results — so ANY
        invalidated series bound to ANY match of this tournament vetoes
        the filler wholesale. The check is a LOCKING read (FOR SHARE on
        every bound series, held to commit), which is what makes it an
        authority and not a snapshot: an in-flight reversal must either
        commit before it (visible -> veto) or wait behind the completion
        (post-completion reversal, HEAD's accepted shape). Deliberately
        coarse: an old repaired round-1 reversal keeps this podium null
        forever (status quo, admin follow-up) — that costs a log line,
        while a per-path check that misses one ancestor pays a broken
        chain.
        A series a BAN voided is no reversal (_SERIES_REVERSED_SQL).
      * An account that was banned at the moment at which the match that gives
        the place asks about a ban (_ban_moment), or that is removed, gets no
        place here, in either seat: its place stays empty and nobody moves up
        into it. A ban that began later takes no place and no gold. Places won
        by play are not asked about.
      * Winner-seat ranks mint, subject to the veto and the refusal above.
        Loser-seat ranks (2nd, LB-final 3rd, TP 4th) mint only while that
        signup is NOT flagged forfeited: the flag marks no-show/ban
        (fail-closed policy — those seats never gain from the sweep),
        while a match-scoped voluntary concession leaves the flag clear
        and keeps the placement a played loss would have earned.

    Returns the list of (player_id, rank) pairs actually minted — the
    caller uses it to repair undelivered terminal notices (r1 find 11) and
    to decide whether the post-award recheck must run. Empty when nothing
    was minted.
    """
    minted: list = []

    _veto_checked = False
    _veto_present = False

    async def _bracket_veto() -> bool:
        # Lifecycle r2 find 4: this is a LOCKING read — FOR SHARE on every
        # series bound to this bracket is the shared serialization
        # authority the plain SELECT lacked. Every live tournament-series
        # invalidated_at writer takes a conflicting row lock (r3 audit):
        # the admin reverse endpoint locks the series FOR UPDATE; the rule
        # about short games never voids a bracket's series (give_back_game);
        # prune's mode-1 abandon is is_tournament =
        # FALSE only. So an in-flight reversal either committed before
        # this statement (visible here -> veto) or waits behind these
        # locks until the completion commits, becoming an ordinary
        # post-completion reversal (HEAD's accepted shape). A reversal
        # that already holds its series row while waiting for a player
        # row our prize writes hold is the round-36 outcome (c): Postgres
        # aborts one transaction and no unauthorized podium commits
        # either way — the completion-side abort is CONTAINED by the
        # caller's broad except (r3 find 2) so the report-hook advance
        # survives it. Locks are transaction-scoped and ordered (ORDER BY
        # rs.id) so two multi-row lockers cannot ABBA.
        nonlocal _veto_checked, _veto_present
        if not _veto_checked:
            _veto_checked = True
            _rows = (await db.execute(text(
                "SELECT " + _SERIES_REVERSED_SQL + " AS rev "
                "FROM ranked_series rs "
                "JOIN tournament_matches tm ON tm.series_id = rs.id "
                "WHERE tm.tournament_id = :tid "
                "ORDER BY rs.id "
                "FOR SHARE OF rs"),
                {"tid": str(t.id)})).all()
            _veto_present = any(r.rev for r in _rows)
            if _veto_present:
                print(f"[TOURNAMENT] completion filler: an invalidated "
                      f"series exists in {t.id}'s bracket — forfeit-decided "
                      f"podium NOT minted (completes with nulls); admin "
                      f"follow-up required")
        return _veto_present

    # Every read below uses populate_existing: the tick unit commits per-match
    # sweep work earlier in this same session, and with expire_on_commit=False
    # a plain re-select would hand back identity-mapped objects with STALE
    # attributes (round-23 find 4's exact trap) — a stale forfeited=False
    # could mint a loser-seat rank the flag policy withholds, and a stale
    # match status could mint from a row another transaction already moved.
    async def _signup_row(signup_id):
        if signup_id is None:
            return None
        return (await db.execute(select(TournamentSignup).where(
            TournamentSignup.id == signup_id)
            .execution_options(populate_existing=True))).scalar_one_or_none()

    def _loser_seat_of(m: TournamentMatch):
        return (m.p1_signup_id if m.winner_signup_id == m.p2_signup_id
                else m.p2_signup_id)

    async def _may_place(sig: TournamentSignup, m: TournamentMatch) -> bool:
        # every writer of a forfeit stamps its end; without any moment, as of now
        word = await _player_id_out(db, sig.player_id, _ban_moment(m) or datetime.now(timezone.utc))
        if word:
            print(f"[TOURNAMENT] completion filler: {word} signup {sig.id} "
                  f"gets no place in {t.id}; it stays empty")
        return not word

    async def _mint_top_two(deciding: TournamentMatch) -> None:
        winner_sig = await _signup_row(deciding.winner_signup_id)
        if winner_sig is None:
            print(f"[TOURNAMENT] completion filler: winner signup "
                  f"{deciding.winner_signup_id} missing for match "
                  f"{deciding.id} — podium stays unminted")
            return
        if await _may_place(winner_sig, deciding):
            t.winner_signup_id = winner_sig.id
            winner_sig.placed_rank = 1
            minted.append((winner_sig.player_id, 1))
        loser_sig = await _signup_row(_loser_seat_of(deciding))
        if (loser_sig is not None and not loser_sig.forfeited
                and await _may_place(loser_sig, deciding)):
            t.runner_up_signup_id = loser_sig.id
            loser_sig.placed_rank = 2
            minted.append((loser_sig.player_id, 2))
        _second = ("minted" if t.runner_up_signup_id is not None
                   else ("withheld (loser seat flagged forfeited or refused)"
                         if loser_sig is not None
                         else "withheld (loser seat missing)"))
        _first = "minted" if t.winner_signup_id is not None else "withheld (refused)"
        print(f"[TOURNAMENT] completion filler: forfeit-decided match "
              f"{deciding.id}: 1st {_first}; 2nd {_second}")

    if t.format == "double_elim_bo3":
        reset_m = (await db.execute(select(TournamentMatch).where(and_(
            TournamentMatch.tournament_id == t.id,
            TournamentMatch.bracket_side == "GF_RESET",
        )).execution_options(populate_existing=True))).scalar_one_or_none()
        gf_m = (await db.execute(select(TournamentMatch).where(and_(
            TournamentMatch.tournament_id == t.id,
            TournamentMatch.bracket_side == "GF",
        )).execution_options(populate_existing=True))).scalar_one_or_none()
        deciding = reset_m if reset_m is not None else gf_m
        if (t.winner_signup_id is None and deciding is not None
                and deciding.status == "forfeit"
                and deciding.winner_signup_id is not None
                and not await _bracket_veto()):
            await _mint_top_two(deciding)
        # Third place: only the LOSER of the LB final earns a rank from that
        # row (its winner advances to the GF and places there), so a
        # forfeit-decided LB final mints third only for an unflagged —
        # i.e. voluntarily conceding — loser.
        if t.third_place_signup_id is None and gf_m is not None:
            _lb_final = None
            _gf_pre = list(gf_m.prereq_match_ids or [])
            if _gf_pre:
                _lb_final = (await db.execute(select(TournamentMatch).where(and_(
                    TournamentMatch.id.in_(_gf_pre),
                    TournamentMatch.bracket_side == "L",
                )).execution_options(populate_existing=True))).scalars().first()
            if (_lb_final is not None and _lb_final.status == "forfeit"
                    and _lb_final.winner_signup_id is not None
                    and not await _bracket_veto()):
                loser_sig = await _signup_row(_loser_seat_of(_lb_final))
                if (loser_sig is not None and not loser_sig.forfeited
                        and await _may_place(loser_sig, _lb_final)):
                    t.third_place_signup_id = loser_sig.id
                    loser_sig.placed_rank = 3
                    minted.append((loser_sig.player_id, 3))
                    print(f"[TOURNAMENT] completion filler: minted 3rd from "
                          f"forfeit-decided LB final {_lb_final.id}")
    else:
        total_rounds = _total_rounds_for(t)
        final_m = (await db.execute(select(TournamentMatch).where(and_(
            TournamentMatch.tournament_id == t.id,
            TournamentMatch.round == total_rounds,
            TournamentMatch.bracket_side == "W",
        )).execution_options(populate_existing=True))).scalar_one_or_none()
        tp_m = (await db.execute(select(TournamentMatch).where(and_(
            TournamentMatch.tournament_id == t.id,
            TournamentMatch.bracket_side == "TP",
        )).execution_options(populate_existing=True))).scalar_one_or_none()
        if (t.winner_signup_id is None and final_m is not None
                and final_m.status == "forfeit"
                and final_m.winner_signup_id is not None
                and not await _bracket_veto()):
            await _mint_top_two(final_m)
        if (t.third_place_signup_id is None and tp_m is not None
                and tp_m.status == "forfeit"
                and tp_m.winner_signup_id is not None
                and not await _bracket_veto()):
            winner_sig = await _signup_row(tp_m.winner_signup_id)
            if winner_sig is not None:
                if await _may_place(winner_sig, tp_m):
                    t.third_place_signup_id = winner_sig.id
                    winner_sig.placed_rank = 3
                    minted.append((winner_sig.player_id, 3))
                loser_sig = await _signup_row(_loser_seat_of(tp_m))
                if (loser_sig is not None and not loser_sig.forfeited
                        and await _may_place(loser_sig, tp_m)):
                    loser_sig.placed_rank = 4
                    minted.append((loser_sig.player_id, 4))
                print(f"[TOURNAMENT] completion filler: places of "
                      f"forfeit-decided TP match {tp_m.id} looked at")
    return minted


async def _grant_tournament_achievements(db: AsyncSession, t: Tournament) -> None:
    """Aug 31 (Sid): the five tournament achievements, granted from inside
    _maybe_complete_tournament's completion transaction — the exactly-once
    site (the CAS claimed 'completed' just above, and a provenance rollback
    retracts these rows with the prizes). Champion/Finalist come from the
    tournament row's podium fields, split by kind (sync|async).

    IRON BRACKET (spec, Sid verbatim): "played through all the way — didn't
    forfeit any matches and wasn't forfeited; matches where the opponent was
    forfeited still count." Encoded per the tournament data model (#recon):
      - disqualified: any 'double_forfeit' the signup sat in, or any
        'forfeit' where the signup was NOT the winner seat (for status
        'forfeit', winner_signup_id IS the non-forfeiting side — this single
        predicate covers no-shows, bans, intent-silence AND voluntary
        concessions, which the signups.forfeited flag deliberately misses).
      - counts as played: 'completed' either way, and 'forfeit' won by the
        signup (the OPPONENT forfeited).
      - byes are neutral (no opponent existed); leavers self-exclude because
        _handle_leaving_signup deletes their signup row.
      - the signups.forfeited belt stays as defense in depth.
    Every grant is idempotent (_grant_achievement_inline), so a tournament
    completed twice through some future path cannot double-pay."""
    from main import _grant_achievement_inline  # noqa: PLC0415 — file convention
    kind = "sync" if (t.kind or "") == "sync" else "async"

    async def _pid_of(signup_id):
        if signup_id is None:
            return None
        return (await db.execute(text(
            "SELECT player_id FROM tournament_signups WHERE id = :sid"),
            {"sid": str(signup_id)})).scalar_one_or_none()

    champ = await _pid_of(t.winner_signup_id)
    second = await _pid_of(t.runner_up_signup_id)
    if champ is not None:
        await _grant_achievement_inline(db, champ, f"tourn_champion_{kind}")
    if second is not None:
        await _grant_achievement_inline(db, second, f"tourn_second_{kind}")

    iron = (await db.execute(text("""
        SELECT s.player_id
          FROM tournament_signups s
         WHERE s.tournament_id = :tid
           AND NOT s.is_speculative
           AND s.player_id IS NOT NULL
           AND NOT s.forfeited
           AND EXISTS (SELECT 1 FROM tournament_matches mp
                        WHERE mp.tournament_id = :tid
                          AND (mp.p1_signup_id = s.id OR mp.p2_signup_id = s.id))
           AND NOT EXISTS (
               SELECT 1 FROM tournament_matches m
                WHERE m.tournament_id = :tid
                  AND (m.p1_signup_id = s.id OR m.p2_signup_id = s.id)
                  AND (m.status = 'double_forfeit'
                       OR (m.status = 'forfeit' AND m.winner_signup_id IS DISTINCT FROM s.id)))
    """), {"tid": str(t.id)})).scalars().all()
    for pid in iron:
        await _grant_achievement_inline(db, pid, "tourn_iron_bracket")
    if champ is not None or second is not None or iron:
        print(f"[TOURNAMENT] {t.id} achievements: champion={champ} second={second} "
              f"iron_bracket={len(iron)} (kind={kind})")


async def _maybe_complete_tournament(db: AsyncSession, t: Tournament) -> None:
    """Complete tournament when the appropriate terminal matches are done.
    Sync (single-elim): final + TP.
    Async (double-elim): GF (if WB held) or GF_RESET (if bracket reset fired) +
        LB final (for 3rd place).
    Idempotent — short-circuits if status == 'completed'. (Review #3)"""
    if t.status == "completed":
        return
    # bye_auto included (fence r2 find 1): a final decided by vacancy
    # propagation (cascaded withdrawals with an empty pool) must complete
    # the tournament rather than park it. Such finals mint like other
    # non-played terminals: null fields pay nothing and are logged below.
    finished_states = _MATCH_TERMINAL_STATES + ("bye_auto",)

    # ONE PICTURE of the bracket, from one statement. The Grand Final's advance
    # commits its result and the GF_RESET row together. Read in two statements,
    # a commit between them said "no reset" and then "final over": the
    # tournament was completed with its reset still to be played, the third
    # place was paid, and the first and the second never. populate_existing
    # reads again what this session read earlier in the tick; what this
    # transaction wrote itself is flushed first and stays.
    bracket = (await db.execute(
        select(TournamentMatch).where(TournamentMatch.tournament_id == t.id)
        .execution_options(populate_existing=True))).scalars().all()

    def the_one(side: str, round_no: Optional[int] = None) -> Optional[TournamentMatch]:
        """The bracket's one match of this side (and round), or None."""
        (only,) = [x for x in bracket if x.bracket_side == side
                   and round_no in (None, x.round)] or [None]
        return only

    if t.format == "double_elim_bo3":
        # If a GF_RESET exists and is not yet finished, wait for it.
        reset_m = the_one("GF_RESET")
        if reset_m is not None:
            if reset_m.status not in finished_states:
                return
        else:
            gf_m = the_one("GF")
            if not gf_m or gf_m.status not in finished_states:
                return
            # GF done but no reset was triggered — WB held, tournament over.
    else:
        # The final, and the match for the third place when the bracket has one.
        final_m = the_one("W", _total_rounds_for(t))
        tp_m = the_one("TP")
        if not final_m or final_m.status not in finished_states:
            return
        if tp_m and tp_m.status not in finished_states:
            return

    # Round-34 NOTE, amended Aug 22: match-terminal minting is still the
    # report hook's alone (see _apply_terminal_transitions), so every
    # series-decided podium and its reversal windows keep exactly HEAD's
    # shape. Forfeit-decided FINALS no longer complete with a null podium,
    # though: after the CAS claim below, _mint_forfeit_decided_podium
    # fills absent fields inside this same pay transaction — the
    # mint-to-pay window that made rounds 33-35 abandon forfeit minting
    # does not exist at this site. Double-forfeit gates, flagged-loser
    # seats, and provenance-vetoed resets still complete null and pay
    # nothing, which is logged below.
    # Round-29 find 1: EXACTLY-ONCE completion claim as a compare-and-set.
    # The tick's _run unit loads its Tournament object BEFORE the per-match
    # sweep's internal commits; with expire_on_commit=False that resident
    # object can still read status='running' after a report hook already
    # completed and paid this tournament — an ORM assignment here would
    # then pay the podium a SECOND time. The CAS re-evaluates its WHERE on
    # the CURRENT row version (waiting on any in-flight completer's row
    # lock first), so exactly one transaction ever claims the flip, with
    # no dependence on ORM freshness and no extra lock edge — HEAD's
    # autoflushed UPDATE took this same row lock at this same point.
    tournament_player_ids = (await db.execute(
        select(TournamentSignup.player_id).where(
            TournamentSignup.tournament_id == t.id)
    )).scalars().all()
    await _assert_tournament_service_policy(
        db, player_ids=tournament_player_ids)
    # Lifecycle r1 find 9: the whole claim -> mint -> pay -> recheck saga
    # runs in its OWN savepoint, and the provenance raise is caught HERE —
    # never propagated to callers. Raising outward rolled back the report
    # hook's entire advance savepoint: the sibling match's SERIES had
    # already committed (submit_match commits before the hook runs), so
    # retracting its bracket completion manufactured a permanent
    # decided-but-unadvanced wedge the sweep then skips forever. With the
    # savepoint local, a mid-completion reversal retracts exactly the
    # completion claim + filler podium + notice repair + prizes; the
    # caller's advance survives, the tournament stays 'running', and the
    # next completer (any later report or tick) re-enters the CAS — its
    # pre-mint whole-bracket veto sees the now-committed reversal and
    # completes with a null podium.
    # Pre-capture the id for the except path: the savepoint rollback expires
    # every identity dirtied inside it, and a synchronous attribute access on
    # an expired AsyncSession object raises (the _ResetProvenanceReversed
    # handler pre-captures _m_id for exactly this reason).
    _t_id = str(t.id)
    try:
        async with db.begin_nested():
            _claim = await db.execute(text(
                "UPDATE tournaments SET status = 'completed', ended_at = NOW() "
                "WHERE id = :tid AND status = 'running'"), {"tid": t.id})
            if (_claim.rowcount or 0) != 1:
                return  # someone else completed it (or state moved) — do NOT pay
            # Round-30 find 1: the claimant must pay from an AUTHORITATIVE
            # post-placement podium view, not the resident object — another
            # transaction (the report hook) may have committed winner/runner
            # while this session's resident Tournament still holds
            # pre-placement NULLs, and _pay_prizes silently skips null signup
            # ids, stranding those awards forever (no later completer can
            # pass the CAS). The safety chain here: autoflush first pushes
            # THIS transaction's own pending placement mutations (e.g. a
            # just-resolved TP's third place) down to the row;
            # stale-but-CLEAN attributes are NOT dirty and never flush, so
            # resident NULLs cannot clobber committed values;
            # populate_existing then overwrites the resident identity with
            # the merged current row — our CAS'd status, our flushed
            # placements, and every other transaction's committed placements
            # together.
            t = (await db.execute(select(Tournament).where(Tournament.id == t.id)
                 .execution_options(populate_existing=True))).scalar_one()
            # Aug 22 lifecycle pass (r2 find 3): fill absent podium fields
            # from forfeit-decided finals INSIDE this pay transaction — see
            # the helper's docstring for the full authority argument.
            _ff_minted = await _mint_forfeit_decided_podium(db, t)
            _absent = [n for n, v in (("1st", t.winner_signup_id),
                                      ("2nd", t.runner_up_signup_id),
                                      ("3rd", t.third_place_signup_id)) if v is None]
            if _absent:
                # Round-35 find 2: name EXACTLY which placements are absent,
                # and claim "no prizes" only when all three are — a valid
                # partial podium (e.g. a played TP under a forfeit-decided
                # final) still pays its non-null ranks below, and an operator
                # told "no prizes paid" could double-award them manually.
                # Round-36 find 2: this log cannot INFER why a placement is
                # null — double-forfeit gates, flagged/missing loser seats,
                # and provenance vetoes all produce nulls, and telling an
                # operator "award manually" after a veto would restore
                # exactly what the veto withheld. Point at the authoritative
                # earlier [TOURNAMENT] lines instead.
                if len(_absent) == 3:
                    print(f"[TOURNAMENT] {t.id} completed WITHOUT a podium — "
                          f"no prizes paid, by design (unminted placements: "
                          f"double-forfeit gates, flagged or missing loser "
                          f"seats, or a provenance veto — check earlier "
                          f"[TOURNAMENT] lines for the cause BEFORE any "
                          f"manual award)")
                else:
                    print(f"[TOURNAMENT] {t.id} completed with a PARTIAL "
                          f"podium — missing: {', '.join(_absent)} (unminted: "
                          f"double-forfeit gate(s), flagged or missing loser "
                          f"seat(s), or a provenance veto — see earlier "
                          f"[TOURNAMENT] lines). Present placements ARE paid "
                          f"normally below — do NOT manually re-award those.")
            await _pay_prizes(db, t)
            # Aug 31 (Sid): tournament achievements — same transaction as the
            # prizes, so a _FillerProvenanceReversed rollback retracts them
            # together with the completion claim (mint-at-completion, #411).
            await _grant_tournament_achievements(db, t)
            if _ff_minted:
                # Lifecycle r1 find 11: terminal notices for a forfeit-decided
                # final/TP were enqueued by the SWEEP with final_placement
                # None — the podium did not exist yet. Repair every still-
                # undelivered one now, in this same transaction; an
                # already-delivered generic DM stays generic (cosmetic,
                # accepted — rewriting delivered messages is not possible).
                for _mint_pid, _mint_rank in _ff_minted:
                    await db.execute(text(
                        "UPDATE tournament_notices "
                        # CAST(:rank AS integer), never :rank::int — asyncpg
                        # cannot parse a bind adjacent to the :: cast
                        # operator (portal r3 find 5's documented lesson;
                        # lifecycle r2 find 2 caught this exact statement
                        # re-introducing it, where the parse error would
                        # have rolled back every filler completion forever).
                        "   SET payload = jsonb_set(payload::jsonb, "
                        "       '{final_placement}', "
                        "       to_jsonb(CAST(:rank AS integer)))::text "
                        " WHERE tournament_id = :tid AND player_id = :pid "
                        "   AND notice_type IN ('tournament_won', 'match_lost_out') "
                        "   AND notified_at IS NULL"),
                        {"rank": int(_mint_rank), "tid": str(t.id),
                         "pid": str(_mint_pid)})
                # Round-36-shape FINAL recheck, whole-bracket. With the
                # pre-mint veto now HOLDING FOR SHARE on every bound series
                # through commit (r2 find 4), no reversal can commit
                # mid-transaction and this recheck cannot fire — it stays
                # as belt-and-suspenders for the validation-after-every-
                # wait doctrine, and as the backstop if a future
                # invalidated_at writer ever appears that does not take
                # the series row lock.
                if (await db.execute(text(
                        "SELECT 1 FROM ranked_series rs "
                        "JOIN tournament_matches tm ON tm.series_id = rs.id "
                        "WHERE tm.tournament_id = :tid "
                        "AND " + _SERIES_REVERSED_SQL + " LIMIT 1"),
                        {"tid": str(t.id)})).first():
                    raise _FillerProvenanceReversed()
    except _FillerProvenanceReversed:
        print(f"[TOURNAMENT] {_t_id} completion ROLLED BACK: a bracket series "
              f"was reversed mid-completion — the completion claim, filler "
              f"podium, notice repair, and prizes are all retracted; the "
              f"tournament stays running and the next completer's pre-mint "
              f"veto completes it with a null podium; admin follow-up "
              f"required")
        return
    except Exception as _ce:
        # Lifecycle r3 find 2: completion must not take down the advance
        # that triggered it. The proven reachable case is a deadlock
        # (SQLSTATE 40P01): the FOR SHARE veto's series->player lock edges
        # can cycle against a player->series writer (the admin reversal,
        # give_back_game), Postgres picks this
        # transaction as victim, and before this catch the error escaped
        # through the report hook's advance savepoint — the deciding
        # series was already durably committed by submit_match, so the
        # rolled-back advance became a PERMANENT decided-but-unadvanced
        # wedge behind an HTTP 200 (the client clears its outbox and never
        # retries). SCOPE, stated honestly (r4 find 2): this containment
        # holds for SAVEPOINT-RECOVERABLE failures — deadlocks and other
        # statement errors, where the savepoint's __aexit__ ROLLBACK TO
        # SAVEPOINT succeeded before this except runs, retracting the
        # claim, mint, notice repair, and prizes while the caller's
        # advance survives and the next tick retries. A DEAD CONNECTION
        # (Postgres restart, TCP drop) is NOT recovered here: the
        # savepoint rollback itself fails, every later statement fails,
        # and the whole root transaction dies — the pre-existing exposure
        # of any mid-transaction connection loss. No partial payout can
        # commit either way, and what the loss costs depends on the
        # CALLER (r5 find 2, wording per r6 find 1): the TICK path loses
        # all work since its last per-match commit — sweep forfeits commit
        # per match, but an activation-driven forfeit of a downstream
        # match runs in the CURRENT root transaction and dies with it —
        # and the next healthy tick reconstructs any lost activation/
        # terminalization and retries completion; the REPORT-HOOK path
        # loses the advance too (its deciding series was committed by
        # submit_match beforehand), and that decided-but-unadvanced match
        # surfaces via the sweep's SKIP log for admin follow-up. Broad on purpose: any savepoint-recoverable
        # error reproduces the wedge shape, and a completion that keeps
        # failing prints on every 30s tick retry while a wedged bracket is
        # silent.
        print(f"[TOURNAMENT] {_t_id} completion caught an error (savepoint "
              f"rolled back if the session allowed): {_ce!r} — on a live "
              f"session the caller's advance is preserved and the next "
              f"tick retries completion; on a dead connection this whole "
              f"transaction is lost (pre-existing exposure): a tick-driven "
              f"completion just retries next tick, a report-hook one also "
              f"loses its advance and the sweep's SKIP log flags that "
              f"match for admin follow-up")
        return


async def _pay_prizes(db: AsyncSession, t: Tournament) -> None:
    """Award gold + XP to 1st/2nd/3rd signups. Discord trophy roles are granted
    by the bot watching for new completed tournament rows (separate task #26).
    Amounts scale with the confirmed player count snapshotted at lock
    (prize_player_count); legacy rows without it fall back to counting the
    surviving signups.

    Grants run in PODIUM order inside the caller's completion transaction —
    deliberately HEAD's shape. Do NOT sort these by player id and do NOT
    split them into their own transactions: both "improvements" were built
    and refuted in review rounds 26-27 (sorted order ABBA'd against
    participant-then-bettor writers; the split made completion
    non-idempotent and crash-divisible). See the SCOPE NOTE in
    advance_tournament_match for the full saga."""
    n = t.prize_player_count
    if not n:
        n = (await db.execute(
            select(func.count()).select_from(TournamentSignup).where(and_(
                TournamentSignup.tournament_id == t.id,
                TournamentSignup.is_speculative == False))  # noqa: E712
        )).scalar_one()
    golds, xps = _prize_amounts(n)
    await _assert_signup_service_policy(
        db, [t.winner_signup_id, t.runner_up_signup_id, t.third_place_signup_id])

    async def do_grant(signup_id: Optional[uuid.UUID], rank_idx: int) -> None:
        if not signup_id:
            return
        sig = (await db.execute(select(TournamentSignup).where(TournamentSignup.id == signup_id))).scalar_one_or_none()
        if not sig:
            return
        g = golds[rank_idx]
        x = xps[rank_idx]
        if g:
            await db.execute(text("""
                UPDATE players SET gold_earned = gold_earned + :g WHERE id = :pid
            """), {"g": g, "pid": sig.player_id})
            await db.execute(text("""
                INSERT INTO gold_transactions (player_id, amount, reason, reference_id, created_at)
                VALUES (:pid, :g, :reason, :ref, NOW())
            """), {"pid": sig.player_id, "g": g,
                   "reason": f"tournament_rank_{rank_idx + 1}", "ref": str(t.id)})
        if x:
            # Prize XP now rides the SAME rails as every other XP grant
            # (Codex wiki-batch finding): it used to land as raw total_xp,
            # silently skipping the 100xp->1g conversion and the level-up
            # gold every match path pays — a level boundary crossed via a
            # prize paid nothing. Atomic delta + RETURNING pre/post (#148).
            # Function-local import on purpose (#135: never lean on another
            # function's local imports).
            from main import level_from_xp, level_reward_for  # noqa: PLC0415
            xp_row = (await db.execute(text("""
                UPDATE players SET total_xp = COALESCE(total_xp, 0) + :x WHERE id = :pid
                RETURNING total_xp AS new_xp, total_xp - :x AS old_xp
            """), {"x": x, "pid": sig.player_id})).mappings().first()
            new_xp = int(xp_row["new_xp"] or 0)
            old_xp = int(xp_row["old_xp"] or 0)
            gold_delta = (new_xp // 100) - (old_xp // 100)
            if gold_delta > 0:
                await db.execute(text("""
                    UPDATE players SET gold_earned = COALESCE(gold_earned, 0) + :g WHERE id = :pid
                """), {"g": gold_delta, "pid": sig.player_id})
                await db.execute(text("""
                    INSERT INTO gold_transactions (player_id, amount, reason, reference_id, created_at)
                    VALUES (:pid, :g, 'xp', :ref, NOW())
                """), {"pid": sig.player_id, "g": gold_delta, "ref": str(t.id)})
            old_lvl, _, _ = level_from_xp(old_xp)
            new_lvl, _, _ = level_from_xp(new_xp)
            if new_lvl > old_lvl:
                lvl_reward = sum(level_reward_for(lv) for lv in range(old_lvl + 1, new_lvl + 1))
                if lvl_reward > 0:
                    await db.execute(text("""
                        UPDATE players SET gold_earned = COALESCE(gold_earned, 0) + :g WHERE id = :pid
                    """), {"g": lvl_reward, "pid": sig.player_id})
                    await db.execute(text("""
                        INSERT INTO gold_transactions (player_id, amount, reason, reference_id, created_at)
                        VALUES (:pid, :g, 'level_reward', :ref, NOW())
                    """), {"pid": sig.player_id, "g": lvl_reward, "ref": str(t.id)})

    await do_grant(t.winner_signup_id, 0)
    await do_grant(t.runner_up_signup_id, 1)
    await do_grant(t.third_place_signup_id, 2)


def _next_default_start(now_utc: datetime) -> datetime:
    """Compute the next Saturday 12:00 America/Los_Angeles strictly after now_utc.
    Minimum lead = LOCK_OFFSET_HOURS + MIN_VOTING_WINDOW_HOURS: lock_at is
    default - LOCK_OFFSET_HOURS, and the voting window before that lock must
    be real — with the old flat 48h lead and a 48h lock offset, a mid-week
    cron firing could have produced a ~0h voting window and a guaranteed
    weekly pushback loop. Sometimes this skips to the Saturday after next;
    that's the intended cost. Returns a UTC-normalized datetime."""
    now_pt = now_utc.astimezone(PT_ZONE)
    min_lead = now_pt + timedelta(hours=LOCK_OFFSET_HOURS + MIN_VOTING_WINDOW_HOURS)
    days_ahead = (TOURNAMENT_WEEKDAY - now_pt.weekday()) % 7
    candidate = now_pt.replace(hour=TOURNAMENT_HOUR_PT, minute=0, second=0, microsecond=0)
    candidate = candidate + timedelta(days=days_ahead)
    while candidate <= min_lead:
        candidate = candidate + timedelta(days=7)
    return candidate.astimezone(timezone.utc)


async def _ensure_next_tournament(db: AsyncSession) -> None:
    """Create the next sync tournament if none is active AND we're not already
    scheduled ahead. Runs every tick — idempotent. Skips creation if any sync
    tournament exists in voting/locked/running state OR if a scheduled one is
    already queued for a future date within the next 14 days.

    Also drives async tournament creation — which follows the BRACKET, not a
    calendar. Two gates, in this order (see the bottom of this function):

      * 24 hours since the previous async tournament's created_at, whatever
        state it ended in. This one always applies.
      * ASYNC_POST_COMPLETION_DAYS since its ended_at — but ONLY when that
        tournament is status 'completed' AND carries an ended_at. A CANCELLED
        bracket, or a completed row whose ended_at was never written, is held
        by the 24-hour net alone, so the next one can open the following day.

    "Opens N days after the previous one ends" is therefore the ordinary path,
    not one rule covering every row. ASYNC_CADENCE_DAYS is legacy and drives
    nothing; this line named it for months after the post-completion rule
    replaced it, which is how the FAQ ended up telling players "every ~6
    weeks" (item 11)."""
    now = datetime.now(timezone.utc)
    # Active already?
    aq = select(Tournament).where(and_(
        Tournament.kind == "sync",
        Tournament.status.in_(["voting", "locked", "running"]),
    ))
    if not (await db.execute(aq)).scalars().first():
        # Upcoming one already created?
        uq = select(Tournament).where(and_(
            Tournament.kind == "sync",
            Tournament.default_start_ts > now,
        ))
        if not (await db.execute(uq)).scalars().first():
            default_start = _next_default_start(now)
            lock_at = default_start - timedelta(hours=LOCK_OFFSET_HOURS)
            t = Tournament(
                kind="sync",
                status="voting",
                format="double_elim_bo3",
                default_start_ts=default_start,
                lock_at=lock_at,
                voting_closes_at=lock_at,
                min_players=8,
                max_players=16,
                created_by="cron",
            )
            db.add(t)
            print(f"[TOURNAMENT-CRON] Created sync tournament, default_start={default_start.isoformat()}, lock_at={lock_at.isoformat()}")

    # Async cadence (v1.26.8): create a new async tournament once the most
    # recent one has been finished for ASYNC_POST_COMPLETION_DAYS days.
    # Cancelled tournaments fall through immediately (subject to the 24h
    # safety net) so we don't get stuck if signups failed to meet quorum.
    # Previously the gate was 42 days from CREATION which left long droughts
    # between brackets — players reported "none of us can sign up for the
    # async tournament" because none existed.
    aaq = select(Tournament).where(and_(
        Tournament.kind == "async",
        Tournament.status.in_(["voting", "locked", "running"]),
    ))
    if (await db.execute(aaq)).scalars().first():
        return
    last_async_q = select(Tournament).where(Tournament.kind == "async").order_by(Tournament.created_at.desc()).limit(1)
    last_async = (await db.execute(last_async_q)).scalars().first()
    if last_async:
        # Safety net: never spawn within 24h of the prior creation, no matter
        # what state it ended in. Stops thrash if signups churn.
        if (now - last_async.created_at) < timedelta(hours=24):
            return
        # For completed tournaments, wait ASYNC_POST_COMPLETION_DAYS after
        # ended_at so the previous bracket has a brief recap window.
        if last_async.status == "completed" and last_async.ended_at:
            if (now - last_async.ended_at) < timedelta(days=ASYNC_POST_COMPLETION_DAYS):
                return
    # Async: 7-day signup window, lock and start immediately at the end. No
    # scheduled_start_ts delay — async tournaments begin as soon as signups close.
    async_lock_at = now + timedelta(days=ASYNC_SIGNUP_DAYS)
    at = Tournament(
        kind="async",
        status="voting",
        format="double_elim_bo3",
        default_start_ts=async_lock_at,
        lock_at=async_lock_at,
        voting_closes_at=async_lock_at,
        # min=8 matches the sync floor. The LB absorption pairing in
        # tournament_bracket.py has clean 1-for-1 math only at 8/16 slots —
        # at 5-7 participants the LB would leave one WB R2 loser with no slot,
        # effectively single-eliminating them.  Require a full 8 to avoid that.
        min_players=8,
        max_players=16,
        created_by="cron",
        # DESIGN 12 Q6 (default): a rule set on one async tournament carries on
        # to the next; the first one starts as 'tiebreak'.
        noshow_policy=(last_async.noshow_policy if last_async else "tiebreak"),
    )
    db.add(at)
    print(f"[TOURNAMENT-CRON] Created async tournament, signups until {async_lock_at.isoformat()}")


async def _queue_availability_notices(db: AsyncSession) -> None:
    """(v1.32) Queue one 'availability_check' DM notice per confirmed signup
    when a voting tournament that already has quorum is 24-96h from LOCK
    (both kinds — July 17 round 3): the lock is the moment that matters now.
    For sync it DECIDES the winning time and kicks non-matching voters, so
    the availability answer must arrive before it; keying off the default
    start (the old behavior) would have sent DMs after lock under the 48h
    offset. Durable ack delivery (learning #105): rows land in
    tournament_notices, the bot polls GET /internal/tournament-notices
    ?unnotified=true and acks after the DM lands. The UNIQUE (tournament_id,
    player_id, notice_type) + ON CONFLICT DO NOTHING makes every 30s re-tick
    a no-op. Guards: never queued under 24h out (too late to be actionable —
    a player who never got one because signups filled late just gets the
    existing lock DM), never for tournaments outside 'voting', never under
    quorum. Round 4, fix 4 (Codex round 3 LOW 5): the quorum and the
    recipients are the eligible entrants (_ELIGIBLE_ENTRANT_SQL: confirmed,
    no active ban), so a banned entrant is never queued, and an entrant who
    becomes eligible later is queued by the next tick (ON CONFLICT keeps
    every row already queued). The notice feed re-checks the same predicate
    at delivery (main.py internal_tournament_notices)."""
    now = datetime.now(timezone.utc)
    ts = (await db.execute(
        select(Tournament).where(Tournament.status == "voting")
    )).scalars().all()
    for t in ts:
        anchor = t.lock_at
        if anchor is None:
            continue
        hours_until = (anchor - now).total_seconds() / 3600.0
        if not (24.0 <= hours_until <= 96.0):
            continue
        if len(await _eligible_entrant_ids(db, t.id)) < t.min_players:
            continue
        payload = json.dumps({
            "kind": t.kind,
            "start_ts": int(t.default_start_ts.timestamp()) if t.default_start_ts else None,
            "lock_ts": int(t.lock_at.timestamp()) if t.lock_at else None,
            # Tournaments carry no name column — a human label rides instead.
            "label": f"{_kind_label(t.kind)} tournament",
            "tournament_id": str(t.id),
        })
        await db.execute(text(
            "INSERT INTO tournament_notices (tournament_id, player_id, notice_type, payload) "
            "SELECT ts.tournament_id, ts.player_id, 'availability_check', :payload "
            "  FROM tournament_signups ts "
            f" WHERE ts.tournament_id = :tid AND {_ELIGIBLE_ENTRANT_SQL} "
            "ON CONFLICT (tournament_id, player_id, notice_type) DO NOTHING"
        ), {"payload": payload, "tid": t.id})


async def _enqueue_deadline_checkin_notices(db: AsyncSession, t: Tournament) -> None:
    """Queue each async seat once per match deadline's final 24-hour window.

    The existing notice replay key only has one ``deadline_checkin`` row per
    player and tournament. A changed match/deadline therefore re-arms that row
    with a fresh UUID; an in-flight ack for its predecessor cannot mark the new
    deadline delivered.
    """
    if t.kind != "async" or t.status != "running":
        return
    try:
        async with db.begin_nested():
            matches = (await db.execute(
                select(TournamentMatch).where(and_(
                    TournamentMatch.tournament_id == t.id,
                    TournamentMatch.status == "ready",
                    TournamentMatch.deadline_at.is_not(None),
                )).with_for_update(of=TournamentMatch, skip_locked=True)
                .execution_options(populate_existing=True)
            )).scalars().all()
            now = (await db.execute(select(func.clock_timestamp()))).scalar_one()
            for m in matches:
                if (m.deadline_at is None or m.deadline_at <= now
                        or m.deadline_at > now + timedelta(hours=24)
                        or m.p1_signup_id is None or m.p2_signup_id is None):
                    continue
                if await _decided_series_takes_precedence(db, m):
                    continue

                rows = (await db.execute(
                    select(
                        TournamentSignup.id.label("signup_id"),
                        TournamentSignup.player_id,
                        Player.steam_id,
                        Player.discord_id,
                        Player.display_name,
                    )
                    .join(Player, Player.id == TournamentSignup.player_id)
                    .where(TournamentSignup.id.in_([m.p1_signup_id, m.p2_signup_id]))
                )).mappings().all()
                by_signup_id = {r["signup_id"]: r for r in rows}
                p1 = by_signup_id.get(m.p1_signup_id)
                p2 = by_signup_id.get(m.p2_signup_id)
                if p1 is None or p2 is None:
                    continue

                deadline_epoch = int(m.deadline_at.timestamp())
                for recipient, opponent in ((p1, p2), (p2, p1)):
                    extension_exists = (await db.execute(
                        select(TournamentDeadlineExtension.id).where(and_(
                            TournamentDeadlineExtension.tournament_id == t.id,
                            TournamentDeadlineExtension.player_id == recipient["player_id"],
                            TournamentDeadlineExtension.opponent_player_id == opponent["player_id"],
                        )).limit(1)
                    )).scalar_one_or_none() is not None
                    payload = json.dumps({
                        "steam_id": recipient["steam_id"],
                        "discord_id": recipient["discord_id"],
                        "match_id": str(m.id),
                        "tournament_id": str(t.id),
                        "opponent_name": opponent["display_name"] or "TBD",
                        "deadline_epoch": deadline_epoch,
                        "extension_available": not extension_exists,
                    })
                    await db.execute(text("""
                        INSERT INTO tournament_notices
                                    (tournament_id, player_id, notice_type, payload)
                             VALUES (:tid, :pid, 'deadline_checkin', :payload)
                        ON CONFLICT (tournament_id, player_id, notice_type) DO UPDATE
                              SET id = gen_random_uuid(),
                                  payload = EXCLUDED.payload,
                                  created_at = clock_timestamp(),
                                  notified_at = NULL
                            WHERE COALESCE(tournament_notices.payload::jsonb ->> 'match_id', '')
                                  IS DISTINCT FROM
                                  COALESCE(EXCLUDED.payload::jsonb ->> 'match_id', '')
                               OR COALESCE(tournament_notices.payload::jsonb ->> 'deadline_epoch', '')
                                  IS DISTINCT FROM
                                  COALESCE(EXCLUDED.payload::jsonb ->> 'deadline_epoch', '')
                    """), {
                        "tid": t.id,
                        "pid": recipient["player_id"],
                        "payload": payload,
                    })
    except Exception as ex:
        print(f"[TOURNAMENT] deadline check-in notices for {t.id} failed (non-fatal): {ex}")


async def tournament_tick() -> None:
    """Background driver. Runs every 30s from main.py lifespan. Handles:
      - Auto-create the next weekly tournament if none is queued
      - voting -> locked when lock_at <= now
      - locked -> running when scheduled_start_ts <= now
      - running: activate newly-ready matches, apply no-show forfeits,
        close out when final+TP are done
      - queue availability-check DM notices for viable voting tournaments

    Per-tournament isolation (Review #2): each tournament's state mutation
    runs inside its own session so one broken row can't discard every
    other tournament's progress on the same tick. Cron-create runs in its
    own session too so a crash in that path doesn't block transitions.
    """
    import asyncio as _aio

    async def _safe(label: str, coro_factory):
        """Run a work unit with its own session + commit. Swallows exceptions
        and logs them so the caller can continue to the next unit."""
        try:
            async with async_session() as db:
                await coro_factory(db)
                await db.commit()
        except Exception as e:
            print(f"[TOURNAMENT-TICK] {label}: {e}")

    while True:
        try:
            await _aio.sleep(30)
            now = datetime.now(timezone.utc)

            # Cron create
            await _safe("ensure-next", _ensure_next_tournament)

            # Availability-check DM notices (v1.32) — own unit so a failure
            # here can't block lifecycle transitions below.
            await _safe("avail-notices", _queue_availability_notices)

            # Voting -> locked (one session per tournament)
            async with async_session() as db:
                vq = select(Tournament.id).where(and_(
                    Tournament.status == "voting", Tournament.lock_at <= now))
                voting_ids = [row[0] for row in (await db.execute(vq)).all()]
            for tid in voting_ids:
                async def _lock(db, _tid=tid):
                    t = (await db.execute(select(Tournament).where(Tournament.id == _tid))).scalar_one_or_none()
                    if t and t.status == "voting":
                        await lock_tournament(db, t)
                await _safe(f"lock:{tid}", _lock)

            # Locked -> running
            async with async_session() as db:
                lq = select(Tournament.id).where(and_(
                    Tournament.status == "locked",
                    Tournament.scheduled_start_ts <= now))
                locked_ids = [row[0] for row in (await db.execute(lq)).all()]
            for tid in locked_ids:
                async def _start(db, _tid=tid):
                    t = (await db.execute(select(Tournament).where(Tournament.id == _tid))).scalar_one_or_none()
                    if t and t.status == "locked":
                        await start_tournament(db, t)
                await _safe(f"start:{tid}", _start)

            # Running: per-tournament activate + forfeit + maybe-complete
            async with async_session() as db:
                rq = select(Tournament.id).where(Tournament.status == "running")
                running_ids = [row[0] for row in (await db.execute(rq)).all()]
            for tid in running_ids:
                async def _run(db, _tid=tid):
                    t = (await db.execute(select(Tournament).where(Tournament.id == _tid))).scalar_one_or_none()
                    if not t or t.status != "running":
                        return
                    await _apply_no_show_forfeits(db, _tid)
                    # The asks after unplayed matches, before the activation: a
                    # match decided here is followed by its next one in this tick.
                    import tournament_noshow as _noshow  # late: the module imports this one
                    await _noshow.advance_asks(db, _tid)
                    await _activate_ready_matches(db, _tid)
                    if t.kind == "async":
                        await _enqueue_deadline_checkin_notices(db, t)
                    # match_ready reconciliation (Codex tournament r3 find 4):
                    # the transition hooks alone cannot cover a match that
                    # went 'ready' under the PREVIOUS API build (deploy gap)
                    # or whose notice insert failed inside its non-fatal
                    # savepoint — with the bot's legacy ready-DM deleted,
                    # such a match would never be revisited and its players
                    # would run out the deadline unnotified. A player whose
                    # notice names the match already (delivered or not) is
                    # left out after one read, with no write and no lock on it,
                    # so sweeping every currently-ready match each tick is
                    # cheap (a bracket holds at most ~31 matches).
                    # FOR UPDATE SKIP LOCKED (r4 find 3): a report completing
                    # match A concurrently holds A's row while it activates B
                    # and enqueues B's notice — an unlocked sweep could read
                    # A as still 'ready' and re-arm the player's notice BACK
                    # to A over the fresher B. Skipping locked rows defers
                    # them to the next 30s pass, by which time their status
                    # is settled.
                    for _rm in (await db.execute(select(TournamentMatch).where(and_(
                            TournamentMatch.tournament_id == _tid,
                            TournamentMatch.status == "ready"))
                            .with_for_update(skip_locked=True))).scalars().all():
                        await _enqueue_match_ready_notices(db, t, _rm)
                    await _maybe_complete_tournament(db, t)
                await _safe(f"run:{tid}", _run)

                # A match whose series ended and whose bracket did not move: the
                # staff channel is told once. A unit of its own, so that it runs
                # also when the unit above fails.
                async def _stuck(db, _tid=tid):
                    import tournament_stuck as _stuck_matches  # late: the module imports this one
                    await _stuck_matches.report_stuck(db, _tid)
                await _safe(f"stuck:{tid}", _stuck)
        except Exception as e:
            print(f"[TOURNAMENT-TICK] Outer error: {e}")


async def _decided_series_takes_precedence(db: AsyncSession, m: TournamentMatch) -> bool:
    """True when the match's RankedSeries is a VALID committed result —
    completed, winner set, NOT administratively invalidated (round-24
    find 2: reversal keeps status='completed' and the winner populated;
    only invalidated_at records it). A True answer means the sweep must
    LEAVE THE MATCH STRICTLY ALONE — never forfeit over the durable
    result (round-23 find 3), and never advance it from the sweep either
    (rounds 29-32: every sweep-side recovery variant opened a new
    authority or deadlock edge; resolution belongs to the advance hook
    or an admin)."""
    if m.series_id is None:
        return False
    row = (await db.execute(text(
        "SELECT 1 FROM ranked_series WHERE id = :sid "
        "AND status = 'completed' AND winner_id IS NOT NULL "
        "AND invalidated_at IS NULL LIMIT 1"),
        {"sid": str(m.series_id)})).first()
    return row is not None


async def give_back_game(db: AsyncSession, series, game, reported_id) -> bool:
    """The rule about short games voided `game` as the game `reported_id` came in
    (main._check_anti_cheat). False: no bracket's series, the caller voids it with
    its game. True: a bracket's series is never voided by the rule. While it is
    open it gives the voided game back, and the next game of the pair counts, so
    nobody has to decide anything for the bracket to go on. A series that was
    decided keeps its score, its winner and all that hangs on them (the bracket,
    ratings, bets, packs): the bracket may have moved on by it, and a decided
    series cannot be played again. So does the series of a match that has ended: a
    forfeit leaves it 'active', and no game counts for it any more.

    One record in the staff's log says which games were voided and what the series
    did; its failure never stops the report.

    The caller holds both players' rows, as every writer of a series' score does;
    the series row is taken by the UPDATE, players before series."""
    if not series.is_tournament:
        return False
    sid, pair, winner = series.id, [series.player1_id, series.player2_id], game.winner_id
    before = f"{series.p1_series_wins}-{series.p2_series_wins}"
    after = (await db.execute(text(
        "UPDATE ranked_series"
        "   SET p1_series_wins = GREATEST(0, p1_series_wins"
        "                        - CASE WHEN player1_id = CAST(:w AS uuid) THEN 1 ELSE 0 END),"
        "       p2_series_wins = GREATEST(0, p2_series_wins"
        "                        - CASE WHEN player2_id = CAST(:w AS uuid) THEN 1 ELSE 0 END)"
        " WHERE id = CAST(:sid AS uuid) AND status = 'active' AND winner_id IS NULL AND invalidated_at IS NULL"
        "   AND NOT EXISTS (SELECT 1 FROM tournament_matches tm"
        "                    WHERE tm.series_id = ranked_series.id AND tm.ended_at IS NOT NULL)"
        " RETURNING p1_series_wins, p2_series_wins"),
        {"sid": str(sid), "w": None if winner is None else str(winner)})).first()
    await db.refresh(series, ["p1_series_wins", "p2_series_wins"])   # two of its games can be voided by one report
    from main import _modlog_steam_ids, _modlog_write  # late: main imports this module
    try:
        async with db.begin_nested():
            await _modlog_write(
                db, actor="system", action="bracket_games_void", affected=await _modlog_steam_ids(db, pair),
                target_match_id=game.id, target_series_id=sid, reason="short_duration_pattern",
                details={"match_ids": [str(game.id), str(reported_id)], "open": after is not None,
                         "score_before": before,
                         "score_after": before if after is None else f"{after[0]}-{after[1]}"})
    except Exception as ex:
        print(f"[TOURNAMENT] the record of a voided game of series {sid} failed: {ex}")
    return True


async def _acquire_tournament_match_action_lock(
    db: AsyncSession,
    match_id: uuid.UUID,
) -> None:
    """Serialize reports and player actions for one bracket match.

    A match report owns the RankedSeries row before it eventually locks the
    TournamentMatch row, so taking those two row locks in the opposite order
    here would create an ABBA deadlock.  This transaction-scoped advisory
    gate is acquired before either row-lock plane by the report path and by
    deadline-check-in actions. Hash collisions only add harmless contention.
    """
    await db.execute(text(
        "SELECT pg_advisory_xact_lock("
        "hashtext('tournament-match:' || CAST(:mid AS text)))"
    ), {"mid": str(match_id)})


async def _acquire_tournament_lifecycle_lock(db: AsyncSession, tournament_id) -> None:
    """Serialize signup-set and bracket surgery with the lifecycle
    transitions of one tournament (Aug 30 fence r1 find 2, widened in r2).
    Scope: the PRE-PLAY planes. Every writer of the signup set and of the
    votes the lock counts (signup, time-vote, force-vote, unsignup and its
    locked-phase surgery) and the voting->locked / locked->running
    transitions (lock_tournament, start_tournament) acquire it; a NEW such
    writer must acquire it too. Deliberately NOT running->completed:
    _maybe_complete_tournament runs under the match/provenance ordering and
    its own CAS claim, and changes neither enrollment nor bracket seats (it
    does stamp podium placed_rank on signup rows, bookkeeping on a roster
    no longer mutable, r5 find 7); pulling it under this lock would add a
    lock edge to the report-hook plane for nothing (r4 find 8).

    What it rules out: an unsignup that read 'voting' deleting its signup
    row AFTER the lock built the bracket from it (the FK's SET NULL empties
    the seat with no backfill), two concurrent locked withdrawals promoting
    the same speculative into two seats, and a locked withdrawal
    interleaving with the locked->running flip.

    Transaction-scoped like the per-match gate above. Ordering contract:
    taken before the per-identity signup advisory, before any per-match
    advisory, and before the players and tournament_matches row locks this
    module takes under it, so it adds no ABBA pair to those planes. The
    one write that may precede it is the session gate's own arming
    backfill on the caller's players row (_check_steam_session, once per
    account). The acquirer re-reads the tournament's status under the lock
    before acting on it."""
    await db.execute(text(
        "SELECT pg_advisory_xact_lock("
        "hashtext('tournament-lifecycle:' || CAST(:tid AS text)))"
    ), {"tid": str(tournament_id)})


async def _lock_tournament_match_for_action(
    db: AsyncSession,
    match_id: uuid.UUID,
    tournament_id: Optional[uuid.UUID] = None,
) -> Optional[TournamentMatch]:
    """Find a match, acquire its cross-path gate, then row-lock and re-read."""
    predicates = [TournamentMatch.id == match_id]
    if tournament_id is not None:
        predicates.append(TournamentMatch.tournament_id == tournament_id)

    found_id = (await db.execute(
        select(TournamentMatch.id).where(and_(*predicates))
    )).scalar_one_or_none()
    if found_id is None:
        return None

    await _acquire_tournament_match_action_lock(db, found_id)
    return (await db.execute(
        select(TournamentMatch)
        .where(and_(*predicates))
        .with_for_update()
        .execution_options(populate_existing=True)
    )).scalar_one_or_none()


async def _record_tournament_match_checkin(
    db: AsyncSession,
    m: TournamentMatch,
    player_id: uuid.UUID,
    stored_answer: str,
) -> bool:
    """Upsert one check-in without poisoning the caller during migration gaps."""
    try:
        async with db.begin_nested():
            checkin_stmt = pg_insert(TournamentMatchCheckin).values(
                match_id=m.id,
                player_id=player_id,
                answer=stored_answer,
                answered_at=func.clock_timestamp(),
            ).on_conflict_do_update(
                index_elements=[
                    TournamentMatchCheckin.match_id,
                    TournamentMatchCheckin.player_id,
                ],
                set_={
                    "answer": stored_answer,
                    "answered_at": func.clock_timestamp(),
                },
                # Stickiness at the WRITE BOUNDARY (Phase B r1 find 2): the
                # database itself refuses to overwrite a stored concession,
                # whatever any read-side guard saw. The handler's tri-state
                # sticky guard normally refuses first; this WHERE is the
                # backstop that holds even if a future caller forgets it.
                # A suppressed update is a no-op, not an error — the ff
                # answer replayed onto its own concession stays idempotent.
                where=(TournamentMatchCheckin.answer != "self_forfeit"),
            )
            await db.execute(checkin_stmt)
        return True
    except Exception as ex:
        print(f"[TOURNAMENT] check-in write for {m.id} failed "
              f"(non-fatal migration gap): {ex}")
        return False

async def handle_tournament_checkin_response(
    db: AsyncSession,
    match_id: uuid.UUID,
    steam_id: str,
    answer: str,
) -> dict:
    """Record one bot deadline-check response and apply its match action."""
    stored_answer = _CHECKIN_ANSWER_MAP.get(answer)
    if stored_answer is None:
        raise HTTPException(status_code=400, detail="Invalid check-in answer")

    m = await _lock_tournament_match_for_action(db, match_id)
    if m is None:
        return {"ok": True, "result": "match_closed", "new_deadline_epoch": None}

    t = (await db.execute(
        select(Tournament)
        .where(Tournament.id == m.tournament_id)
        .execution_options(populate_existing=True)
    )).scalar_one_or_none()
    if (t is None or t.kind != "async" or t.status != "running"
            or m.status != "ready"):
        return {"ok": True, "result": "match_closed", "new_deadline_epoch": None}
    if await _decided_series_takes_precedence(db, m):
        return {"ok": True, "result": "match_closed", "new_deadline_epoch": None}

    signup_ids = [sid for sid in (m.p1_signup_id, m.p2_signup_id) if sid is not None]
    if len(signup_ids) != 2:
        return {"ok": True, "result": "match_closed", "new_deadline_epoch": None}
    signups = (await db.execute(select(TournamentSignup).where(
        TournamentSignup.id.in_(signup_ids)
    ))).scalars().all()
    by_signup_id = {s.id: s for s in signups}
    p1 = by_signup_id.get(m.p1_signup_id)
    p2 = by_signup_id.get(m.p2_signup_id)
    player = (await db.execute(select(Player).where(
        Player.steam_id == steam_id
    ))).scalar_one_or_none()
    if p1 is None or p2 is None or player is None:
        return {"ok": True, "result": "match_closed", "new_deadline_epoch": None}
    if player.id == p1.player_id:
        caller_signup, opponent_signup = p1, p2
    elif player.id == p2.player_id:
        caller_signup, opponent_signup = p2, p1
    else:
        return {"ok": True, "result": "match_closed", "new_deadline_epoch": None}

    await _assert_tournament_service_policy(
        db,
        player_ids=[caller_signup.player_id, opponent_signup.player_id],
        steam_ids=[steam_id],
    )
    if await _player_id_banned(db, caller_signup.player_id):
        return {"ok": True, "result": "match_closed", "new_deadline_epoch": None}
    # STICKY concession, both directions (forfeit rebuild): once this seat
    # conceded, no later DM answer may act — the checkin UPSERT would
    # otherwise let an old Yes click overwrite (revoke) the concession,
    # and a conceder must not consume an extension either. The ff answer
    # itself routes to the shared evidence helper (idempotent on replay)
    # and never reaches the extension block below.
    if answer == "ff":
        # Decided-series precedence was already checked at the top of this
        # handler, under the same action/row locks.
        result = await _record_self_forfeit(db, m, caller_signup)
        return {"ok": True, "result": result, "new_deadline_epoch": None}
    _stored = await _match_checkin_answers(
        db, m, [caller_signup.player_id, opponent_signup.player_id])
    if _stored is None:
        # Tri-state fail-closed (Phase B r1 find 2): an unreadable sticky
        # state must refuse the answer, not fall through to a write that
        # could overwrite a concession or hand a conceder an extension.
        return {"ok": True, "result": "match_closed", "new_deadline_epoch": None}
    if _stored.get(caller_signup.player_id) == "self_forfeit":
        return {"ok": True, "result": "match_closed", "new_deadline_epoch": None}
    if _stored.get(opponent_signup.player_id) == "self_forfeit":
        # b2 find 1: the OPPONENT already conceded and the deadline is
        # pulled — the sweep resolves this match within a tick. A Yes
        # here must not burn the caller's once-per-opponent extension and
        # push both deadlines a day past the pull (stalling the recorded
        # concession); nores/notyet evidence is equally moot on a match
        # about to close. Refuse before any write.
        return {"ok": True, "result": "match_closed", "new_deadline_epoch": None}
    if answer == "yes" and m.deadline_at is None:
        return {"ok": True, "result": "match_closed", "new_deadline_epoch": None}
    if answer == "yes":
        # The deadline is over and one of the two was banned at it, or the opponent is since:
        # that decides the match at the next tick, and a later deadline would ask again.
        # Behind the deadline a ban that is just being written could be such a one: then
        # nothing is written, and the player presses again. The opponent's key is asked for
        # without a wait: this transaction has the match, and a report waits for that.
        busy = await _a_ban_is_being_written(db, caller_signup, opponent_signup)
        seen = await _evidence(db, caller_signup, opponent_signup, m.deadline_at)
        if seen.over and busy:
            raise HTTPException(status_code=503, detail="Something about this match is being saved right now. "
                                                        "Please press the button again in a moment")
        if seen.over and (seen.word(caller_signup) or seen.word(opponent_signup)
                          or str(opponent_signup.id) in seen.banned):
            return {"ok": True, "result": "match_closed", "new_deadline_epoch": None}

    if not await _record_tournament_match_checkin(
            db, m, caller_signup.player_id, stored_answer):
        return {"ok": True, "result": "match_closed", "new_deadline_epoch": None}

    if answer in ("nores", "notyet"):
        return {"ok": True, "result": "recorded", "new_deadline_epoch": None}

    extension_stmt = pg_insert(TournamentDeadlineExtension).values(
        tournament_id=t.id,
        player_id=caller_signup.player_id,
        opponent_player_id=opponent_signup.player_id,
        extended_at=func.clock_timestamp(),
    ).on_conflict_do_nothing(
        index_elements=[
            TournamentDeadlineExtension.tournament_id,
            TournamentDeadlineExtension.player_id,
            TournamentDeadlineExtension.opponent_player_id,
        ]
    ).returning(TournamentDeadlineExtension.id)
    extension_id = (await db.execute(extension_stmt)).scalar_one_or_none()
    if extension_id is None:
        return {"ok": True, "result": "extension_used", "new_deadline_epoch": None}

    new_deadline = m.deadline_at + timedelta(hours=24)
    m.deadline_at = new_deadline
    m.ready_deadline_at = new_deadline
    return {
        "ok": True,
        "result": "extended",
        "new_deadline_epoch": int(new_deadline.timestamp()),
    }


async def _match_checkin_answers(
    db: AsyncSession,
    m: TournamentMatch,
    player_ids: list[uuid.UUID],
):
    """Latest seat answers — TRI-STATE (Phase B r1 finds 1/2): returns the
    dict on a successful read, and None when the read FAILED. Every
    consumer is a CONCESSION consumer now, and a failed read must never
    masquerade as "no concession": the old fail-soft {} let one recoverable
    query error make the sweep concession-blind (penalizing the
    non-conceder / advancing the conceder through the legacy no-show
    branches) and let an old Yes click overwrite a stored concession
    through the sticky guard. Callers fail CLOSED on None — the sweep
    skips the match until the next tick, the check-in handler and the
    forfeit helper answer match_closed. The savepoint still keeps a
    migration-gap error from poisoning the caller's transaction."""
    if not player_ids:
        return {}
    try:
        async with db.begin_nested():
            rows = (await db.execute(select(
                TournamentMatchCheckin.player_id,
                TournamentMatchCheckin.answer,
            ).where(and_(
                TournamentMatchCheckin.match_id == m.id,
                TournamentMatchCheckin.player_id.in_(player_ids),
            )))).all()
        return {row.player_id: row.answer for row in rows}
    except Exception as ex:
        print(f"[TOURNAMENT] check-in lookup for {m.id} FAILED — consumers "
              f"fail closed (skip/refuse), never 'no evidence': {ex}")
        return None


async def _record_self_forfeit(db: AsyncSession, m: TournamentMatch,
                               caller_signup: TournamentSignup) -> str:
    """Record a match-scoped concession as EVIDENCE — never terminal state.
    The overdue sweep is the SOLE terminal writer (the whole architecture
    of the forfeit rebuild): this helper writes the 'self_forfeit' checkin
    row and pulls ready_deadline_at to now so the sweep visits promptly.
    Callers hold the match action lock + row lock and have verified:
    tournament running, caller is a participant on THIS match, caller not
    banned, m.status == 'ready' (or its short ask is open, and then
    tournament_noshow.advance_asks reads the evidence), and no decided series
    takes precedence.

    STICKY/idempotent: an already-stored concession returns
    'forfeit_recorded' again without rewriting (a replayed button or a
    second endpoint call changes nothing), and the check-in handler
    refuses to overwrite a stored concession with any later answer.
    deadline_at is deliberately untouched — DM epochs stay stable, and a
    stale pending deadline notice dies at its own revalidation.

    Returns 'forfeit_recorded', or 'match_closed' when the checkin write
    soft-fails (the r2-verified migration-gap contract)."""
    existing = await _match_checkin_answers(db, m, [caller_signup.player_id])
    if existing is None:
        # Tri-state fail-closed (Phase B r1 finds 1/2): cannot verify the
        # sticky state — refuse rather than write blind.
        return "match_closed"
    if existing.get(caller_signup.player_id) == "self_forfeit":
        # Idempotent replay STILL re-pulls the deadline (b2 find 1's repair
        # half): if anything moved ready_deadline_at after the first press,
        # pressing Forfeit again re-arms the sweep instead of returning
        # inert while the match idles a day.
        _now = datetime.now(timezone.utc)
        if m.ready_deadline_at is None or m.ready_deadline_at > _now:
            m.ready_deadline_at = _now
        return "forfeit_recorded"
    if not await _record_tournament_match_checkin(
            db, m, caller_signup.player_id, "self_forfeit"):
        return "match_closed"
    now = datetime.now(timezone.utc)
    if m.ready_deadline_at is None or m.ready_deadline_at > now:
        m.ready_deadline_at = now
    print(f"[TOURNAMENT] self-forfeit recorded for match {m.id} by signup "
          f"{caller_signup.id} — the sweep resolves it (evidence-only)")
    return "forfeit_recorded"


async def _match_kind(db: AsyncSession, m: TournamentMatch) -> Optional[str]:
    """The kind of this match's tournament, or None when it cannot be read.
    A caller whose next write cannot be taken back leaves the match alone on
    None; _match_is_async keeps its own answer for that case."""
    try:
        async with db.begin_nested():
            return (await db.execute(
                text("SELECT kind FROM tournaments WHERE id = :tid"),
                {"tid": str(m.tournament_id)})).scalar_one_or_none()
    except Exception as ex:
        print(f"[TOURNAMENT] kind lookup failed for match {m.id}: {ex}")
        return None


async def _match_is_async(db: AsyncSession, m: TournamentMatch) -> bool:
    """True when this match belongs to an ASYNC tournament.

    Deliberately a fresh scalar rather than a cached flag: the sweep loads the
    match row alone, and getting this wrong in the FAIL-OPEN direction would
    forfeit a sync pair who ARE both present. On any error we return False —
    i.e. keep the old readiness behaviour — because a stalled async bracket is
    recoverable by an admin, while a wrongly-forfeited sync match is not.
    """
    return await _match_kind(db, m) == "async"


async def _resolve_overdue_match(db: AsyncSession, m: TournamentMatch) -> None:
    """Resolve ONE overdue ready match (decided-series SKIP / ban forfeit /
    no-show forfeit — the sweep never advances a series itself, see the
    detector's docstring). Extracted from the sweep loop so each match
    runs in its own transaction (round-26 find 2, #204): the caller locks
    the row, calls this, and commits — the sweep's forfeit branches take
    no player or series locks at all."""
    # Round-23 find 3, FINAL FORM (rounds 29-32): a COMMITTED deciding
    # series result is authoritative over everything below — the sweep
    # must not FORFEIT over it (that would contradict the durable winner:
    # submit_match commits the series before its advance hook runs, so a
    # ban or a crashed hook can land in that gap while the match still
    # reads 'ready'). But the sweep must not ADVANCE it either: five
    # review rounds proved every sweep-side recovery variant opened a new
    # authority or deadlock edge (reversal races r29/r30/r32, payout
    # deadlock r31, forfeit-reset provenance masking r32 — the recovery
    # transaction kept acquiring things no ordering could cover). The
    # sweep's whole contract here is DETECTION: skip, log loudly, leave
    # resolution to the advance hook (normal path) or an admin (crashed
    # hook — the conservative wedge is rare, visible, and exactly HEAD's
    # behavior for this state; #288: prefer under-application to
    # unilateral recovery, put residual risk in detection).
    if await _decided_series_takes_precedence(db, m):
        print(f"[TOURNAMENT] SWEEP SKIP match {m.id}: decided series "
              f"{m.series_id} present but unadvanced (crashed hook?) — "
              f"leaving it strictly alone; admin follow-up if it stays wedged")
        return
    seats = {s.id: s for s in (await db.execute(select(TournamentSignup).where(
        TournamentSignup.id.in_([m.p1_signup_id, m.p2_signup_id]))
        .execution_options(populate_existing=True))).scalars().all()}
    p1, p2 = seats.get(m.p1_signup_id), seats.get(m.p2_signup_id)
    await _assert_tournament_service_policy(
        db, player_ids=[p.player_id for p in (p1, p2) if p is not None])
    # Round-21 find 1 + round-22 find 1: an active ban is the tournament
    # ban lifecycle's forfeit trigger (post-ban games record casual and
    # never attach to this series, so heartbeats alone would wedge the
    # match forever) — but the ban must never weaken the INNOCENT
    # seat's protections. Exactly-one-banned resolves immediately and
    # independently: the innocent seat wins by forfeit regardless of
    # its transient heartbeat state, and is never flagged. Round 21's
    # version disabled the in-play grace for BOTH seats, letting a 120s
    # heartbeat gap (crash/relaunch — the case the grace exists for)
    # double-forfeit the innocent leader.
    # WHO IS OUT: a removed account, and one that was banned at this match's REAL deadline, once
    # that has come. A match the Forfeit button brought here early has it still ahead, and no ban
    # counts in it yet. WHO LOSES THIS MATCH ONLY: the one of the two who was banned since
    # ("later"). bool() below asks about refused-or-not, whichever word each seat got.
    if await _a_ban_is_being_written(db, p1, p2):
        return
    # The keys come before the reading, as in the ask: when its moment finds the real deadline
    # over, every ban that was in force at it is in it. It is the one moment of the decision: for
    # the bans, for who is there, for the end, and for whether the match is due at all.
    seen = await _evidence(db, p1, p2, _ban_moment(m))
    now = seen.at
    if m.ready_deadline_at is not None and m.ready_deadline_at > now:
        return
    p1_word, p2_word = seen.word(p1), seen.word(p2)
    if seen.over and not (p1_word or p2_word) and p1 is not None and p2 is not None:
        p1_word, p2_word = _one_banned_since(seen, p1, p2)
    later = "later" in (p1_word, p2_word)
    if (p1_word or p2_word) and p1 is not None and p2 is not None:
        # A CONCESSION COMES BEFORE A BAN, also on a late tick: when the opponent
        # of a banned player gave this match up, the match goes the way of any
        # concession; the banned player goes on unmarked and is asked again at
        # the deadline of his next match. A banned player who gave up himself
        # gains nothing by it, and a REMOVED account never comes back: both
        # stay refused.
        _gave_up = await _match_checkin_answers(db, m, [p1.player_id, p2.player_id])
        if _gave_up is None:
            print(f"[TOURNAMENT] SWEEP SKIP match {m.id}: check-in "
                  f"evidence unreadable beside a ban - retrying next tick")
            return
        _p1_gave_up = _gave_up.get(p1.player_id) == "self_forfeit"
        _p2_gave_up = _gave_up.get(p2.player_id) == "self_forfeit"
        if p1_word in ("banned", "later") and _p2_gave_up and not _p1_gave_up:
            p1_word = ""
        elif p2_word in ("banned", "later") and _p1_gave_up and not _p2_gave_up:
            p2_word = ""
    p1_banned, p2_banned = bool(p1_word), bool(p2_word)
    if p1_banned != p2_banned:
        # Round-24 find 1: re-check AFTER observing the ban — ban-visible
        # implies any deciding series committed first (shared identity-
        # lock plane) and is visible to this fresh statement. Action is
        # skip-and-log, never advance (see the top-of-function note).
        if await _decided_series_takes_precedence(db, m):
            print(f"[TOURNAMENT] SWEEP SKIP match {m.id}: decided series "
              f"{m.series_id} present but unadvanced (crashed hook?) — "
              f"leaving it strictly alone; admin follow-up if it stays wedged")
            return
        winner_sid = m.p2_signup_id if p1_banned else m.p1_signup_id
        if winner_sid is not None:
            banned_sig = p1 if p1_banned else p2
            if banned_sig is not None and (p1_word or p2_word) != "later":
                _disqualify(banned_sig, now)
            m.winner_signup_id = winner_sid
            m.status = "forfeit"
            m.ended_at = now
            await _apply_terminal_transitions(db, m, winner_sid)
            await _enqueue_match_completion_notices(db, m, cause={"later": "nostart_ban"}.get(p1_word or p2_word))
            return
        # Defensive: no opposing seat to award — fall through; the
        # banned seat still reads as not-ready below.
    series_started = in_play = False
    checkin_answers: dict[uuid.UUID, str] = {}
    if p1_banned and p2_banned:
        # Both banned: no in-play grace (their games no longer record);
        # straight to the mutual branch's deterministic carrier.
        if m.series_id is not None:
            series_started = (await db.execute(
                text("SELECT 1 FROM matches WHERE series_id = :sid LIMIT 1"),
                {"sid": str(m.series_id)})).first() is not None
        p1_ready = False
        p2_ready = False
    else:
        # Neither seat banned (the one-banned case resolved above): the
        # in-play grace applies. It is read here and obeyed behind the
        # concession, which it does not hold.
        if m.series_id is not None:
            in_play = await _game_just_ended(db, m)
            series_started = (await db.execute(
                text("SELECT 1 FROM matches WHERE series_id = :sid LIMIT 1"),
                {"sid": str(m.series_id)})).first() is not None
        # Both beats and the moment are of ONE statement (_evidence): of two seats
        # that come back together neither is read as there without the other, and a
        # beat that ran out is never counted beside one that came later.
        p1_ready = _seat_is_there(p1, now) and not p1_banned
        p2_ready = _seat_is_there(p2, now) and not p2_banned
        # Check-in evidence is deliberately below the decided-series return
        # above: it cannot erase a result that committed.
        if not p1_banned and not p2_banned and p1 is not None and p2 is not None:
            _answers = await _match_checkin_answers(
                db, m, [p1.player_id, p2.player_id])
            if _answers is None:
                # Tri-state fail-closed (Phase B r1 find 1): a failed
                # evidence read must never masquerade as "no concession" —
                # under the old fail-soft {}, one recoverable query error
                # here sent a conceded match through the legacy no-show
                # branches, penalizing the NON-conceder and advancing the
                # conceder (as heartbeat survivor or partial-score leader).
                # With the evidence unreadable, NOTHING below may write:
                # skip this match entirely; the next 30s tick retries. A
                # persistently failing read wedges the deadline visibly
                # (this line, every tick) — conservative beats a silent
                # wrong resolution (#288). The read beside a ban, above,
                # answers a failure the same way.
                print(f"[TOURNAMENT] SWEEP SKIP match {m.id}: check-in "
                      f"evidence unreadable — no resolution under unknown "
                      f"concession state; retrying next tick")
                return
            checkin_answers = _answers
        # A FIGHT THAT RUNS IN THE MATCH'S ROOM comes before everything below: a
        # concession, who is there, the lead, the ask and the tie. In a long fight
        # no ready beat need come, and the report of it would be refused once the
        # match is decided. It is the room of a match with a start time, the one
        # that _fight_running reads for this match. What
        # bounds the wait: a row of the spectator registry counts for
        # FIGHT_FRESH_MINUTES after its last battle attest, and the attest route
        # takes one only with exactly these two players in the room. So when the
        # fight is over, or one of them left, the match is decided at the first
        # tick behind those five minutes, unless the fight's own report came first.
        # It holds no ban: one that stood at the deadline has decided above, lifted
        # since or not, and with one of them banned since the report would be refused.
        import tournament_noshow as _noshow  # late: the module imports this one
        if not later and await _noshow._fight_running(db, m):
            return
    # ── Match-scoped self-forfeit consumption (forfeit rebuild, Aug 22) ──
    # Placement contract, every clause deliberate:
    #  * AFTER the ban branches, which let a match pass whose banned player's
    #    opponent conceded (see "a concession comes before a ban" above): that
    #    seat stands here as not banned. While any other ban stands, the
    #    evidence dict above is never loaded and this branch is inert;
    #  * AFTER the reading of who is there, and BEFORE the in-play grace: that
    #    holds the timers, and a concession is no timer. Only the fight above
    #    holds it;
    #  * BEFORE the both-ready return (a both-ready sync pair with a
    #    recorded concession would otherwise spin on this expired deadline
    #    forever) and BEFORE every readiness branch (a conceder whose
    #    heartbeat is still alive must never advance through
    #    "ready and opponent not", and the mutual branch's partial-score
    #    arm must never advance a conceding series leader — the v1.39.1
    #    r2 review's finding-1 traps, both closed structurally here:
    #    whenever any self_forfeit exists this branch RETURNS, so the
    #    mutual-no-show arbitration and its partial-score arm are
    #    unreachable, and self_forfeit additionally stays out of
    #    _CHECKIN_INTENT_ANSWERS so it can never read as presence intent).
    # Concession beats intent evidence: a seat that answered "yes playing"
    # wins the match when the other seat concedes, WITHOUT the silent-seat
    # flag the intent branch applies — the conceder told us, so nobody is
    # penalized. Match-scoped promise: NO forfeited flag and NO penalty
    # recompute for a conceder; their next bracket match (a GF reset seats
    # the conceding WB champion again) activates and plays normally.
    _p1_conceded = (p1 is not None
                    and checkin_answers.get(p1.player_id) == "self_forfeit")
    _p2_conceded = (p2 is not None
                    and checkin_answers.get(p2.player_id) == "self_forfeit")
    if _p1_conceded or _p2_conceded:
        # Round-24-find-1 shape: a played result that committed during this
        # iteration's queries still wins over any concession.
        if await _decided_series_takes_precedence(db, m):
            print(f"[TOURNAMENT] SWEEP SKIP match {m.id}: decided series "
                  f"{m.series_id} present but unadvanced (crashed hook?) — "
                  f"leaving it strictly alone; admin follow-up if it stays wedged")
            return
        if _p1_conceded != _p2_conceded:
            winner_id = m.p2_signup_id if _p1_conceded else m.p1_signup_id
            m.winner_signup_id = winner_id
            m.status = "forfeit"
            # The end is the decision's own moment, the one that the deadline and
            # the bans were asked at: no later clock, or the end could stand behind
            # a deadline that was not over when it was asked. The concession was
            # written under the match's row, so it is never younger than this.
            m.ended_at = now
            await _apply_terminal_transitions(db, m, winner_id)
            await _enqueue_match_completion_notices(db, m, cause="self_forfeit")
            print(f"[TOURNAMENT] match {m.id} resolved by self-forfeit: "
                  f"signup {winner_id} advances; the conceding seat keeps "
                  f"no flag and no penalty (match-scoped)")
            return
        # BOTH conceded — mutual concession: double_forfeit with NO flags
        # and no penalties (both told us), carrier chosen exactly like the
        # mutual branch below: a valid uneven partial-series leader first,
        # else the penalty/UUID tiebreak. Someone must advance or the
        # bracket wedges; the carrier is bookkeeping, not a reward, and
        # double_forfeit never mints podium.
        winner_id = None
        if m.series_id is not None:
            srow = (await db.execute(
                text("SELECT player1_id, player2_id, p1_series_wins, p2_series_wins "
                     "FROM ranked_series WHERE id = :sid "
                     "AND invalidated_at IS NULL"),
                {"sid": str(m.series_id)})).first()
            if srow is not None and srow.p1_series_wins != srow.p2_series_wins:
                leader_pid = (srow.player1_id
                              if srow.p1_series_wins > srow.p2_series_wins
                              else srow.player2_id)
                if p1.player_id == leader_pid:
                    winner_id = m.p1_signup_id
                elif p2.player_id == leader_pid:
                    winner_id = m.p2_signup_id
        if winner_id is None:
            winner_id = m.p1_signup_id
            if p2.penalty_at_signup < p1.penalty_at_signup:
                winner_id = m.p2_signup_id
            elif (p1.penalty_at_signup == p2.penalty_at_signup
                  and str(m.p2_signup_id) < str(m.p1_signup_id)):
                winner_id = m.p2_signup_id
        m.status = "double_forfeit"
        m.winner_signup_id = winner_id
        # The decision's moment, as in the single concession above.
        m.ended_at = now
        await _apply_terminal_transitions(db, m, winner_id)
        await _enqueue_match_completion_notices(db, m, cause="mutual_concession")
        print(f"[TOURNAMENT] match {m.id} resolved by MUTUAL self-forfeit: "
              f"double_forfeit, carrier {winner_id}, no flags or penalties "
              f"(both conceded)")
        return
    if in_play:
        return  # BO3 actively in progress — not a no-show
    if p1_ready and p2_ready and not await _match_is_async(db, m):
        # Both ready: the client will start the match. When it has not for ten
        # minutes past the deadline, the two are asked who goes on (one of
        # them cannot get into the room).
        import tournament_noshow as _noshow  # late: the module imports this one
        await _noshow.enter_both_ready(db, m, p1, p2, now)
        return
    # ASYNC IS DEADLINE-ONLY (Codex round 3, HIGH). For a SYNC match "both
    # ready" means the pair is present at the scheduled instant and the clients
    # are about to be put in a room, so returning is right. For ASYNC it is not
    # a signal at all: readiness is a ~20s heartbeat that fires whenever ROUNDS
    # is merely OPEN, so two players who simply leave the game running — and
    # never play each other — refresh both ready_at values forever, this sweep
    # returns forever, the match never forfeits and THE BRACKET CANNOT ADVANCE.
    # The lock DM promises the opposite ("miss the deadline and you forfeit").
    # Hiding the Ready Up button client-side does not fix it: the heartbeat is
    # separate, and an old client keeps sending it regardless. The deadline has
    # to be resolved server-side without consulting readiness.
    # Being there comes FIRST only for a tournament with a start time. An async
    # match had days: a lead in its games, then an answer or being online now,
    # decide it below, so the player who only has the game open does not pass
    # the leader. When exactly one seat is online the kind therefore decides
    # who goes on, and an unreadable kind leaves the match for the next tick.
    presence_first = False
    if p1_ready != p2_ready:
        _kind = await _match_kind(db, m)
        if _kind is None:
            print(f"[TOURNAMENT] SWEEP SKIP match {m.id}: tournament kind "
                  f"unreadable - retrying next tick")
            return
        presence_first = _kind != "async"
    if p1 and p2 and not (p1_banned or p2_banned) and not (p1_ready and p2_ready):
        # Each was there at the deadline of a match with a start time, or after it,
        # not always at one time, and one of them, or both, fell silent since: the
        # two are asked, and no timer puts anybody out.
        import tournament_noshow as _noshow  # late: the module imports this one
        if await _noshow.enter_fallen_silent(db, m, p1, p2):
            return
    # Round-24 find 1 (tail): last-moment authority recheck before the
    # irreversible no-show writes — a deciding result that committed
    # during this iteration's queries must never be forfeited over.
    # Action is skip-and-log (see the top-of-function note). NOTE: this
    # NARROWS (does not close) the pre-existing HEAD race for the no-ban
    # case — a report can still commit between this statement and the
    # writes below.
    if await _decided_series_takes_precedence(db, m):
        print(f"[TOURNAMENT] SWEEP SKIP match {m.id}: decided series "
              f"{m.series_id} present but unadvanced (crashed hook?) — "
              f"leaving it strictly alone; admin follow-up if it stays wedged")
        return
    # WHO GOES ON, in this order; the first that answers decides:
    #   1. a start time and exactly one seat online: that seat;
    #   2. one seat leads the played games of a series that is not voided: the
    #      leader, wherever he is now;
    #   3. exactly one seat has something for itself - one of the three check-in
    #      answers, or being online - and the other has nothing: that seat.
    # He wins with status 'forfeit', never 'double_forfeit' (whose winner is a
    # bookkeeping carrier and gets no first place), and is NEVER marked: the
    # mark forfeits every later match of its holder at activation. The other
    # seat is marked only when it is away, and not when a ban that began after
    # the deadline keeps it away (_away_by_a_later_ban).
    # Two refused seats take none of this: they go to the tie rule below, both
    # marked, a leader among them only as the carrier.
    refused = p1_banned or p2_banned
    winner_id = None
    if presence_first:
        winner_id = m.p1_signup_id if p1_ready else m.p2_signup_id
    if winner_id is None and series_started and p1 and p2:
        # Round-34 find 1 (bracket-only half): an INVALIDATED series'
        # preserved partial score is no authority for who goes on.
        srow = (await db.execute(
            text("SELECT player1_id, player2_id, p1_series_wins, p2_series_wins "
                 "FROM ranked_series WHERE id = :sid "
                 "AND invalidated_at IS NULL"),
            {"sid": str(m.series_id)})).first()
        if srow is not None and srow.p1_series_wins != srow.p2_series_wins:
            leader_pid = srow.player1_id if srow.p1_series_wins > srow.p2_series_wins else srow.player2_id
            if p1.player_id == leader_pid:
                winner_id = m.p1_signup_id
            elif p2.player_id == leader_pid:
                winner_id = m.p2_signup_id
    if winner_id is None and not refused:
        p1_has = p1_ready or (p1 is not None and checkin_answers.get(p1.player_id) in _CHECKIN_INTENT_ANSWERS)
        p2_has = p2_ready or (p2 is not None and checkin_answers.get(p2.player_id) in _CHECKIN_INTENT_ANSWERS)
        if p1_has != p2_has:
            winner_id = m.p1_signup_id if p1_has else m.p2_signup_id
    if winner_id is not None and not refused:
        loser, loser_ready = (p2, p2_ready) if winner_id == m.p1_signup_id else (p1, p1_ready)
        absent = loser is not None and not loser_ready and not _away_by_a_later_ban(seen, loser)
        m.winner_signup_id = winner_id
        m.status = "forfeit"
        # The decision's moment, as in the concession's write above. The end stands
        # BEFORE the miss is counted: the count asks whether a called-up player's
        # message came before it.
        m.ended_at = now
        if absent:
            loser.forfeited = True
            await _recompute_player_penalty(db, loser.player_id)
        await _apply_terminal_transitions(db, m, winner_id)
        await _enqueue_match_completion_notices(db, m)
        return

    # A tournament whose policy is 'ask' asks the two players instead of the tie
    # rule below: each has something for himself, or neither has. Not two
    # refused seats: neither could play on.
    if winner_id is None and not refused and p1 and p2:
        import tournament_noshow as _noshow  # late: the module imports this one
        if await _noshow.enter_after_deadline(db, m, p1, p2):
            return

    # The tie: each seat has something, or neither has anything (or both are
    # refused). Every seat that is away is marked, the carrier too - a refused
    # one as disqualified, not as absent; one that a later ban keeps away is not
    # marked - and the penalty, then the signup id, names the carrier.
    out = []
    for _sig, _there, _refused in ((p1, p1_ready, p1_banned), (p2, p2_ready, p2_banned)):
        if _sig is not None and not _there and (_refused or not _away_by_a_later_ban(seen, _sig)):
            out.append((_sig, _refused))
    if winner_id is None:
        winner_id = m.p1_signup_id
        if p1 and p2:
            if p2.penalty_at_signup < p1.penalty_at_signup:
                winner_id = m.p2_signup_id
            elif p1.penalty_at_signup == p2.penalty_at_signup and str(m.p2_signup_id) < str(m.p1_signup_id):
                winner_id = m.p2_signup_id
    m.status = "double_forfeit"
    m.winner_signup_id = winner_id
    # The decision's moment, and before the misses, as in the forfeit above.
    m.ended_at = now
    for _sig, _refused in out:
        if _refused:
            _disqualify(_sig, now)
        else:
            _sig.forfeited = True
            await _recompute_player_penalty(db, _sig.player_id)
    await _apply_terminal_transitions(db, m, winner_id)
    await _enqueue_match_completion_notices(db, m)


async def _apply_no_show_forfeits(db: AsyncSession, tournament_id: uuid.UUID) -> None:
    """Decide every 'ready' match past ready_deadline_at that nobody finished:
    _resolve_overdue_match says who goes on, and who is marked as absent.

    July 20 item 7: a match whose SERIES has a game reported RECENTLY is IN
    PLAY, not a no-show — matches never leave 'ready' during a live BO3, so
    this sweep used to run against players mid-game forever, and one >60s
    heartbeat gap (a crash + relaunch takes longer) forfeited the player out
    of the ENTIRE bracket via the forfeited-flag cascade. The grace is TIME-
    BOUNDED (_game_just_ended), and it holds no concession: an unconditional skip
    would wedge the bracket forever on an abandoned mid-BO3 (no 1v1 DC
    endpoint completes tournament series server-side, and this sweep is also
    how the async 7-day deadline is enforced). Past the window
    the match is decided: with a start time the one who is there goes on, else
    the leader of the played games does, there or not, and is never marked."""
    now = datetime.now(timezone.utc)
    # Round-26 find 2 (#204): ONE match per transaction. The old shape
    # locked every overdue match up front and retained each advancement's
    # player/series locks until the tick unit's single commit — unordered
    # match iteration then made the AGGREGATE player acquisition sequence
    # unordered, a reachable cross-pair ABBA against sorted reversal.
    # Now: snapshot the ids unlocked, then per match re-lock + re-verify
    # (#208) + resolve + COMMIT, releasing everything between matches.
    mid_rows = (await db.execute(select(TournamentMatch.id).where(and_(
        TournamentMatch.tournament_id == tournament_id,
        TournamentMatch.status == "ready",
        TournamentMatch.ready_deadline_at <= now,
    )))).scalars().all()
    for _mid in mid_rows:
        m = (await db.execute(select(TournamentMatch)
             .where(TournamentMatch.id == _mid)
             .with_for_update()
             .execution_options(populate_existing=True))).scalar_one_or_none()
        now = datetime.now(timezone.utc)   # behind the wait for the row: is it due still
        if (m is None or m.status != "ready"
                or m.ready_deadline_at is None or m.ready_deadline_at > now):
            await db.commit()
            continue
        await _resolve_overdue_match_or_leave(db, m)
        await db.commit()


async def _check_and_trigger_force_start(db: AsyncSession, t: Tournament) -> bool:
    """Called from the force-vote endpoint. Locks the tournament with a start
    time 10 minutes out if:
      - tournament is in 'voting'
      - every current CONFIRMED signup has a force vote (speculatives are an
        inert pool and don't play — July 20 item 7: they used to be counted
        in the denominator while the client displayed confirmed-only, so one
        AFK speculative silently blocked the force start)
      - max(vote_ts) - min(vote_ts) <= FORCE_START_WINDOW_MINUTES
      - signup count >= min_players

    July 20 item 7: was lock + start IN THE SAME TRANSACTION (scheduled = now).
    That skipped every notification the bot keys off status transitions —
    voting→running inside one 30s poll meant no lock DM, no T-15 reminder, no
    started announce; the only signal was the per-match ready DM with <5 min
    left, and anyone whose force vote was ~30 min old and had closed ROUNDS
    got no-show-forfeited out of the whole bracket. Leaving status='locked'
    with a +10min scheduled start lets the normal tick's locked→running
    transition start it, and the whole notification stack (lock DM, reminder
    branch at 0<mins<=15, in-game countdown banner) fires naturally."""
    if t.status != "voting":
        return False
    # Fence r3 find 4: judge the quorum on the SAME roster lock_tournament
    # will bracket, the one eligibility domain (_eligible_entrant_ids:
    # confirmed, no active ban). A banned signup neither counts toward
    # min_players nor is required to vote; counting it let a field of 7
    # eligible plus 1 banned reach force quorum, which the lock then
    # declined as short.
    eligible = await _eligible_entrant_ids(db, t.id)
    if len(eligible) < t.min_players:
        return False
    fq = select(TournamentForceVote.player_id, TournamentForceVote.voted_at).where(
        TournamentForceVote.tournament_id == t.id)
    fv = {r.player_id: r.voted_at for r in (await db.execute(fq)).all()}
    if not all(pid in fv for pid in eligible):
        return False
    votes = [fv[pid] for pid in eligible]
    if (max(votes) - min(votes)).total_seconds() > FORCE_START_WINDOW_MINUTES * 60:
        return False
    # Lock with 10 minutes of notice. force=True: everyone here force-voted
    # "start now", so the slot-agreement gate and kick pass don't apply.
    # Only the call that actually PERFORMED the flip may write the +10min
    # schedule (fence r2 find 4): the old `t.status == "locked"` proxy
    # claimed credit for a tick's concurrent lock too and overwrote the
    # schedule that lock had decided.
    performed = await lock_tournament(db, t, force=True)
    if performed:
        t.scheduled_start_ts = datetime.now(timezone.utc) + timedelta(minutes=10)
    return performed


# ── Endpoints ─────────────────────────────────────────────────────

@router.get("/current", response_model=TournamentCurrentResponse)
async def get_current(
    steam_id: Optional[str] = None,
    kind: str = "sync",
    db: AsyncSession = Depends(get_db),
):
    """Returns the most recent not-yet-completed tournament of the given kind
    (default: sync), or the most recent completed one if none are active.
    `steam_id` is optional — when provided, the response includes my_signup_id,
    my_votes, etc."""
    if kind not in ("sync", "async"):
        raise HTTPException(status_code=400, detail="kind must be 'sync' or 'async'")
    q = select(Tournament).where(and_(
        Tournament.kind == kind,
        Tournament.status.in_(["voting", "locked", "running"]),
    )).order_by(Tournament.default_start_ts.asc())
    t = (await db.execute(q)).scalars().first()
    if not t:
        # Fall through to most recent completed — but only if it actually
        # finished recently. The previous logic returned the most recent
        # tournament regardless of age, so a tournament that ended weeks
        # ago kept showing as "current" in the F5 panel forever (user
        # report: async tournament from 2026-05-13 still listed end of May).
        # Short window (3 days) keeps the "bracket recap" moment but
        # clears stale entries automatically.
        recent_cutoff = datetime.now(timezone.utc) - timedelta(days=3)
        q2 = (
            select(Tournament)
            .where(and_(
                Tournament.kind == kind,
                Tournament.status == "completed",
                or_(
                    Tournament.ended_at >= recent_cutoff,
                    and_(Tournament.ended_at.is_(None), Tournament.created_at >= recent_cutoff),
                ),
            ))
            .order_by(Tournament.created_at.desc())
        )
        t = (await db.execute(q2)).scalars().first()
    if not t:
        # Empty response (no tournament in voting/locked/running + nothing
        # completed in the last 3 days). Still resolve the caller's discord
        # state — otherwise the client's "Link Discord first" prompt fires
        # against linked players whenever there's no tournament to sign up
        # for. The misleading prompt is what users reported as the bug.
        empty_my_discord = False
        if steam_id:
            caller0 = (await db.execute(select(Player).where(Player.steam_id == steam_id))).scalar_one_or_none()
            empty_my_discord = bool(caller0 and caller0.discord_id)
        return TournamentCurrentResponse(
            tournament_id=None, status=None, kind=None,
            default_start_ts=None, scheduled_start_ts=None, lock_at=None,
            voting_closes_at=None, started_at=None, ended_at=None,
            min_players=8, max_players=16,
            signups=[], matches=[],
            my_signup_id=None, my_votes=[], my_force_vote_at=None,
            my_ready=False, my_penalty_pct=0.0, my_discord_linked=empty_my_discord,
            time_slot_options=[], time_slot_tallies=[], force_vote_count=0,
        )
    caller = None
    if steam_id:
        caller = (await db.execute(select(Player).where(Player.steam_id == steam_id))).scalar_one_or_none()
    return await _build_current_response(db, t, caller)


@router.post("/{tournament_id}/signup", response_model=TournamentCurrentResponse)
async def signup(tournament_id: uuid.UUID, req: TournamentSignupRequest,
                 request: Request, db: AsyncSession = Depends(get_db)):
    # Session gate (fence r5 find 1, forfeit_match's shape): the write is
    # made for the steam_id in the body, so the caller's session must belong
    # to that steam_id. Log-only until STEAM_AUTH_ENFORCE or per-account
    # arming applies; the same gate runs on time-vote, force-start-vote,
    # ready and play-now below, and on unsignup for every caller that does
    # not carry the internal key.
    from main import _check_steam_session
    await _check_steam_session(request, req.steam_id, db)
    t = await _get_tournament(db, tournament_id)
    # Lifecycle lock BEFORE the status read and the per-identity advisory
    # below (fence r2 find 2): a 17th signup racing the lock could land its
    # row and speculation recompute AFTER the bracket committed, flipping a
    # BRACKETED incumbent speculative. Ordering is lifecycle -> identity
    # everywhere; the reverse would deadlock against this endpoint itself.
    await _acquire_tournament_lifecycle_lock(db, tournament_id)
    await db.refresh(t)
    if t.status != "voting":
        raise HTTPException(status_code=400, detail=f"Tournament not accepting signups (status={t.status})")
    player = await _get_player_by_steam(db, req.steam_id)
    await _assert_tournament_service_policy(
        db, player_ids=[player.id], steam_ids=[req.steam_id])
    # Round-19 find 2: take the shared per-identity advisory lock so the
    # ban check below is ordered against admin_ban's commit rather than
    # being a READ COMMITTED point read.
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:sid))"),
                     {"sid": req.steam_id})
    # MDPL-GATE-REREAD-1 F2: the player was read above, before this key; read
    # again by id under it, so a deletion that committed meanwhile answers 404.
    import main as _main
    await _main._reread_player_or_404(db, player.id)
    # Round-18 find 2: banned players cannot sign up — the bracket would
    # otherwise pair them into new series/rooms after the ban. A removed
    # account gets the re-read's own answer for a row that is not there.
    _left_out = await _player_id_banned(db, player.id)
    if _left_out == "removed":
        raise HTTPException(status_code=404, detail="Player not found")
    if _left_out:
        raise HTTPException(status_code=409, detail="Banned players cannot sign up")
    # Discord linkage is required so the bot can DM match-ready notifications
    # + role-ping for tournament matches. The earlier hotfix that dropped this
    # gate was reverted in v1.26.8 — the real reported bug was that the
    # client-side "Link Discord first" message fired even when the user HAD
    # linked Discord, caused by an empty TournamentCurrentResponse fallback
    # defaulting my_discord_linked=False. That fallback now reads the caller's
    # discord state, so the client gate clears on its own when linkage is set.
    if not player.discord_id:
        raise HTTPException(status_code=400, detail="Discord account must be linked before signup")
    # Item 3: sync signups must state which offered start times they can make.
    # Voting is part of signing up now — the lock requires min_players votes
    # on a single slot, and signups that can't make the winning time are
    # removed at lock. _replace_time_votes validates (non-empty, offered,
    # still-future) and writes in one place, shared with /time-vote.
    slots = list(req.slot_ts or [])
    existing = await _get_signup_for(db, tournament_id, player.id)
    if existing:
        # Idempotent re-signup — but if the request carries slots, record
        # them (a stale client re-posting signup means "update my times");
        # silently dropping them while returning 200 would strand the
        # player on votes they believe they replaced.
        if t.kind == "sync" and slots:
            await _replace_time_votes(db, t, player.id, slots)
            await db.commit()
        return await _build_current_response(db, t, player)
    # A new entry ends at lock_at itself, not at the tick that locks some time
    # after it. Read under the lifecycle lock: a push-back moved lock_at before
    # this line or waits for this sign-up.
    if t.lock_at is not None and datetime.now(timezone.utc) >= t.lock_at:
        raise HTTPException(
            status_code=400,
            detail=f"Sign-ups for the {_kind_label(t.kind)} tournament closed at "
                   f"{t.lock_at.astimezone(timezone.utc):%H:%M} UTC.")
    if t.kind == "sync":
        await _replace_time_votes(db, t, player.id, slots)
    penalty = await _recompute_player_penalty(db, player.id)
    prev_confirmed = await _confirmed_count(db, tournament_id)
    db.add(TournamentSignup(
        tournament_id=tournament_id,
        player_id=player.id,
        penalty_at_signup=penalty,
        is_speculative=False,  # recompute sets the real value
        region_at_signup=_signup_region(req.region),
    ))
    await db.flush()
    await _recompute_speculation(db, tournament_id)
    await db.flush()
    # Discord feed (v1.32): progress line on every signup; when this signup
    # is the one that reaches quorum, ping every confirmed entrant. Both
    # posts ride the signup's transaction — no orphan announcements.
    try:
        confirmed = await _confirmed_count(db, tournament_id)
        await _queue_channel_post(db, await _signup_count_line_now(db, t, confirmed))
        if t.kind == "async":
            # Async genuinely IS ready at a signup count: it starts when signups
            # close, so there is no time to agree on and lock_at is the truth.
            if prev_confirmed < t.min_players <= confirmed:
                mentions = await _confirmed_mentions(db, tournament_id)
                await _queue_channel_post(
                    db,
                    f"{mentions} — enough players have joined! The "
                    f"{_kind_label(t.kind)} tournament will start "
                    f"{_dts(t.lock_at)}.")
        else:
            # Sync is NOT ready merely because enough people joined — the start
            # time comes from the vote. Announce only once a slot has actually
            # reached min_players, and name that slot.
            await _maybe_announce_sync_agreement(db, t)
    except Exception as e:
        print(f"[TOURNAMENT] signup feed post failed: {e}")
    await db.commit()
    return await _build_current_response(db, t, player)


async def _sync_agreement_reached(db: AsyncSession, t: Tournament) -> bool:
    """Has SOME slot reached min_players votes? Nothing more than that.

    It answers EXISTENCE, not identity, and the distinction is the whole point.
    An earlier version returned "the agreed slot" and the announcement named it.
    That was wrong twice over (Codex Aug-7b, two HIGHs, both CONFIRMED):

      1. It returned the EARLIEST slot at or above the bar, while the lock path
         picks the HIGHEST-VOTE slot and breaks top ties at RANDOM. With a
         minimum of 8, an earlier slot on 8 votes and a later one on 10, the
         feed promised the earlier and the lock scheduled the later — then
         REMOVED everyone who had only voted for the promised one. The old
         docstring claimed to "mirror the lock-time tally" while the sentence
         below it admitted picking the earliest; the two contradicted each
         other and the code followed the wrong one.

      2. Votes are mutable. Even a correctly-chosen slot can stop winning when
         one entrant edits their availability, and the lock can also push the
         whole tournament back — but the announcement had already promised a
         time and the once-only marker prevented any correction.

    Both collapse if the message never names a time, which is what it now does.
    So this function only has to be RIGHT ABOUT EXISTENCE, and existence is
    stable in the useful direction: the feed says "a time has been agreed", the
    lock decides which, and the lock's own DM tells everyone the answer.

    The eligibility rules are the lock's tally itself, because a claim of
    agreement that the lock would not honour is still a lie: the one
    predicate, _eligible_slot_tallies (lockable slots, confirmed entrants
    with no active ban - round 4, fix 3).
    """
    # Savepointed (#235): the only caller swallows a failure here, and a
    # swallowed statement error would otherwise abort the whole request's
    # transaction instead of degrading to "no agreement announced".
    async with db.begin_nested():
        tallies = await _eligible_slot_tallies(db, t.id, datetime.now(timezone.utc))
    return any(votes >= int(t.min_players) for _slot, votes in tallies)


async def _maybe_announce_sync_agreement(db: AsyncSession, t: Tournament) -> None:
    """Post the sync 'ready' line ONCE, when a start time is actually agreed.

    This replaced a signup-count trigger that announced `default_start_ts` — the
    pre-vote placeholder — as soon as min_players had JOINED. Two separate
    falsehoods: agreeing to play is not agreeing to a time, and the time printed
    was not the time played (Sid, 2026-08-07).

    Called from BOTH signup and time-vote. The vote path is the important one:
    once signups are already past min_players, agreement is reached by someone
    VOTING, and the old code had no hook there at all — so the announcement
    could never fire for the case it exists to cover.

    Best-effort and non-fatal: a feed post must never be able to fail a signup
    or a vote (#187 — an optional notification does not belong in the failure
    domain of the action it announces).
    """
    if t.kind != "sync" or t.status != "voting" or t.agreement_announced_at is not None:
        return
    try:
        if not await _sync_agreement_reached(db, t):
            return
        # Read FIRST. _confirmed_mentions needs no claim, and doing it before
        # the claim is what lets the claim and the post be ONE unit of work
        # below instead of two joined by a compensating write.
        mentions = await _confirmed_mentions(db, t.id)
        # DELIBERATELY NAMES NO TIME. The winning slot is not decided until the
        # lock runs, votes can still change until then, and this message cannot
        # be corrected once sent. Announcing the milestone without a promise is
        # the only version that stays true — the lock's own DM delivers the
        # actual start time to every entrant.
        body = (
            f"{mentions} — enough entrants have agreed on a start time! The "
            f"exact slot is locked in {_dts(t.lock_at)}; the bot DMs everyone "
            f"the final time then. Votes are still open until lock, and "
            f"entrants who did not vote for the winning slot are removed, so "
            f"make sure your availability covers every time you could play.")
        # ONE SAVEPOINT FOR THE CLAIM AND THE POST.
        #
        # The claim is ATOMIC on its own: the in-Python `is not None` check
        # above is only a cheap early-out, and two concurrent voters can both
        # read a NULL marker (Codex Aug-7b). A conditional UPDATE ... WHERE
        # agreement_announced_at IS NULL RETURNING lets exactly one transaction
        # win; the loser gets no row and returns.
        #
        # What changed: the claim and the post used to be separate units held
        # together by a `finally` that wrote the marker back to NULL. That
        # compensating write was itself savepointed — which is precisely what
        # made it unsafe. The savepoint exists so a failure does NOT doom the
        # transaction, so a release that failed for a contained reason (a lock
        # or statement timeout) was absorbed, the caller's signup or vote
        # committed normally, and the claim committed with nothing ever posted;
        # the guard at the top then refuses every retry, permanently (r3 HIGH).
        #
        # Sharing one savepoint deletes the whole problem rather than guarding
        # it: if the INSERT fails, the SAVEPOINT rollback takes the UPDATE with
        # it, so there is no claim left to give back and nothing to compensate.
        # `contain=False` is what makes that true — the contained form would
        # swallow the INSERT failure and let the claim commit alone.
        async with db.begin_nested():
            claimed = (await db.execute(text(
                "UPDATE tournaments SET agreement_announced_at = NOW()"
                " WHERE id = :tid AND agreement_announced_at IS NULL"
                " RETURNING id"), {"tid": t.id})).first()
            if claimed is None:
                return          # matched no row: nothing written, savepoint released
            await _queue_channel_post(db, body, contain=False)
        # Only now, with both writes committed to the enclosing transaction, does
        # the ORM object get the value. Setting it before the block would leave a
        # Python-side claim that a SAVEPOINT rollback cannot undo, and the next
        # autoflush would write it straight back out.
        t.agreement_announced_at = datetime.now(timezone.utc)
    except Exception as e:
        print(f"[TOURNAMENT] agreement announce failed: {e}")




@router.post("/{tournament_id}/unsignup", response_model=TournamentCurrentResponse)
async def unsignup(tournament_id: uuid.UUID, req: TournamentSignupRequest,
                   request: Request, db: AsyncSession = Depends(get_db)):
    # Two kinds of caller. The bot authenticates with the internal key
    # (read_gate.internal_key_valid: constant-time, fails closed when
    # API_SECRET_KEY is unset) and carries no player session, so the session
    # gate would refuse its availability-check "No" as soon as enforcement
    # arms for that player (fence r2 find 5). Every other caller takes the
    # session gate, forfeit_match's shape: the session must belong to the
    # claimed steam_id once STEAM_AUTH_ENFORCE or per-account arming applies.
    _is_internal = internal_key_valid(request.headers.get("X-Internal-Key"))
    if not _is_internal:
        from main import _check_steam_session
        await _check_steam_session(request, req.steam_id, db)
    t = await _get_tournament(db, tournament_id)
    # Serialize with voting->locked / locked->running and with concurrent
    # withdrawals (fence r1 find 2), THEN re-read the status the checks
    # below judge: the fetch above ran before the lock was held.
    await _acquire_tournament_lifecycle_lock(db, tournament_id)
    await db.refresh(t)
    if t.status not in ("voting", "locked"):
        raise HTTPException(
            status_code=400,
            detail=f"Cannot leave once the tournament starts playing (status={t.status}). "
                   f"Not showing up will forfeit and count toward your penalty %.")
    if t.status == "locked":
        # A locked withdrawal is bracket surgery that cannot be undone
        # (speculative promotion, or bye_auto for the opponents when the pool
        # is empty, learning #57) and re-signup after lock is refused, so the
        # server requires it to be stated: confirm_locked_leave. The game
        # client offers Leave only during voting and never sends the flag;
        # its unconfirmed leaves reached this branch from a panel still
        # showing 'voting' (a stale poll, or the sub-tab switch window), and
        # they are refused here with 409.
        if not req.confirm_locked_leave:
            raise HTTPException(
                status_code=409,
                detail="Signups are locked and the bracket is set - leaving "
                       "now would forfeit your bracket spot. Withdrawals "
                       "after lock go through the bot's availability-check DM.")
        # The flag states intent; it is not a credential. The one surface
        # that offers a locked withdrawal is the bot's availability-check
        # "No", so a confirmed locked withdrawal also requires the internal
        # key, and any other caller is refused with 403 (fence r1 find 1).
        if not _is_internal:
            raise HTTPException(
                status_code=403,
                detail="Locked withdrawal is only available through the "
                       "bot's availability-check DM.")
    player = await _get_player_by_steam(db, req.steam_id)
    if _is_internal and (t.status == "locked" or req.discord_id):
        # The withdrawal is bound to the player's CURRENT Discord link, read
        # under the players row lock (fence r2 find 8, r3 find 5). The bot
        # verifies the clicker in a separate request before this one; every
        # link writer updates this players row, and the FOR UPDATE read
        # orders this check after any relink in flight, so the discord_id
        # the bot sends must match the link as it stands when the surgery
        # below runs. Scope (fence r5 find 6): REQUIRED for a locked
        # withdrawal; for a voting-phase internal withdrawal it is checked
        # whenever the bot supplies it (this bot always does), and an absent
        # one is accepted so a bot one release behind keeps its voting "No"
        # working while the two deploy.
        _live_did = (await db.execute(text(
            "SELECT discord_id FROM players WHERE id = :pid FOR UPDATE"),
            {"pid": str(player.id)})).scalar()
        if not req.discord_id or str(_live_did or "") != str(req.discord_id):
            raise HTTPException(
                status_code=409,
                detail="This withdrawal prompt no longer matches the "
                       "account's Discord link.")
    existing = await _get_signup_for(db, tournament_id, player.id)
    if not existing:
        return await _build_current_response(db, t, player)

    if t.status == "voting":
        # Pre-lock: delete the signup, no penalty, no bracket surgery.
        await db.delete(existing)
        await db.flush()
        await _recompute_speculation(db, tournament_id)
        await db.execute(delete(TournamentTimeVote).where(and_(
            TournamentTimeVote.tournament_id == tournament_id,
            TournamentTimeVote.player_id == player.id)))
        await db.execute(delete(TournamentForceVote).where(and_(
            TournamentForceVote.tournament_id == tournament_id,
            TournamentForceVote.player_id == player.id)))
    else:
        # Locked (bracket built, not yet started): backfill a speculative
        # signup into their slot OR collapse their matches into byes for
        # their opponents so the bracket still resolves.
        await _handle_leaving_signup(db, tournament_id, existing.id)
    # The availability check queued for this entrant and not yet sent dies
    # with the signup (Discord fix round 3, item 4; Codex round 2 LOW 2): a
    # sync check can sit held for days until a start time reaches
    # min_players, and a former entrant must not be asked. The notice feed
    # re-checks the live signup as well (main.py internal_tournament_notices),
    # for a notice that outlives its signup by any other road. A later
    # re-signup queues a fresh one (_queue_availability_notices).
    await db.execute(text(
        "DELETE FROM tournament_notices WHERE tournament_id = :tid AND player_id = :pid"
        " AND notice_type = 'availability_check' AND notified_at IS NULL"),
        {"tid": tournament_id, "pid": player.id})
    await db.flush()
    # Discord feed (v1.32): departure + updated progress line. In the locked
    # branch the count can stay flat (a speculative got promoted) — the line
    # is accurate either way.
    try:
        confirmed = await _confirmed_count(db, tournament_id)
        await _queue_channel_post(
            db,
            f"A player left the {_kind_label(t.kind)} tournament — "
            + await _signup_count_line_now(db, t, confirmed))
    except Exception as e:
        print(f"[TOURNAMENT] unsignup feed post failed: {e}")
    await db.commit()
    return await _build_current_response(db, t, player)


def _called_up_text(t: Tournament) -> str:
    """The message to a player who moves up from the waiting list after the lock. `then` names the order of _resolve_overdue_match."""
    if t.kind == "async":
        when = "It starts now, and there is no set time to be online: you get a message with your opponent and the deadline of each match."
        then = (f"A match is open for {ASYNC_MATCH_DEADLINE_DAYS} days from the moment it is ready. If it is not finished then: the player who leads the series goes on; else the one who "
                "answered the check-in or has the game open, if the other did neither; else you can both be asked who goes on, or the one who missed the smaller share of tournaments does.")
    else:
        import tournament_noshow as _noshow  # late: the module imports this one
        when = f"It starts {_dts(t.scheduled_start_ts or t.default_start_ts)}. Have ROUNDS open at the main menu by then; the mod connects you to your matches."
        then = (f"A match waits {MATCH_READY_GRACE_SECONDS * 2 // 60} minutes from the moment it is ready. If it is not finished then and no fight runs: you are both asked who goes on, if you "
                f"were both there: {_noshow.SHORT_WAIT_MINUTES} minutes later, or as soon as one of you is gone. Else the one who has the game open goes on, else the player who leads the series, else the one who missed the smaller share of tournaments.")
    more = "; after the first loss you still have one in the losers' bracket" if t.format == "double_elim_bo3" else ""  # one press of Forfeit gives up one match (forfeit_match)
    return (f"You are in: a place in the {_kind_label(t.kind)} tournament became free, and you move up from the waiting list. {when}\n"
            f"{then} For {IN_PLAY_MINUTES} minutes after a game of the match the time decides nothing.\n"
            f"If you cannot play: press Forfeit in the game (F5, Tournaments) for each of your matches when it is ready{more}. That costs no penalty. If you neither play a match "
            f"nor press Forfeit for it, you can lose it. If your game is also closed when the time for it is over, you can be out of the whole tournament, and that counts as a no-show.")


async def _tell_called_up(db: AsyncSession, t: Tournament, player_id: uuid.UUID) -> None:
    """Queue that message, and keep which one it was: _recompute_player_penalty
    asks whether it was sent. Both rows stand or fall with the promotion itself.
    The notice is only that link; notified_at is set at once, so the bot's
    notice feed never hands it out. A deleted account gets neither row (main._LETTER_SQL)."""
    await db.execute(text("""
        WITH dm AS (
            INSERT INTO pending_dms (steam_id, content)
            SELECT p.steam_id, CAST(:c AS text) FROM players p WHERE p.id = CAST(:pid AS uuid) AND p.deleted_at IS NULL FOR KEY SHARE OF p
            RETURNING id
        )
        INSERT INTO tournament_notices (tournament_id, player_id, notice_type, payload, notified_at)
        SELECT CAST(:tid AS uuid), CAST(:pid AS uuid), 'called_up',
               CAST(jsonb_build_object('dm_id', dm.id) AS text), NOW() FROM dm
        ON CONFLICT (tournament_id, player_id, notice_type)
            DO UPDATE SET payload = EXCLUDED.payload, notified_at = EXCLUDED.notified_at
    """), {"c": _called_up_text(t), "pid": player_id, "tid": t.id})


async def _handle_leaving_signup(db: AsyncSession, tournament_id: uuid.UUID, leaving_signup_id: uuid.UUID) -> None:
    """Leave-during-locked handler. A leaver holding NO bracket seat
    (demoted or lock-excluded rows) is simply deleted. Otherwise: promote
    the best non-banned speculative into the seat, or collapse the leaver's
    matches into byes for their opponents — the activation resolver's
    vacancy propagation carries those byes through the losers bracket so
    the whole bracket still resolves. Deletes the leaving signup row at the
    end — the player is fully out."""
    leaving = (await db.execute(select(TournamentSignup).where(
        TournamentSignup.id == leaving_signup_id))).scalar_one_or_none()
    if leaving is None:
        return

    matches_q = select(TournamentMatch).where(and_(
        TournamentMatch.tournament_id == tournament_id,
        or_(TournamentMatch.p1_signup_id == leaving_signup_id,
            TournamentMatch.p2_signup_id == leaving_signup_id),
    ))
    matches = (await db.execute(matches_q)).scalars().all()

    if not matches:
        # No bracket seat references this signup: a demoted (speculative)
        # row answering an old availability DM, or a confirmed row the lock
        # excluded (ban filter) and left seatless. There is nothing to
        # repair and no seat to promote INTO, so leaving is just deletion.
        # Decided by ACTUAL matches, not is_speculative (r1 find 4 / r2
        # findings 2+6): the flag can lie in both directions — a post-lock
        # recompute could mark a SEATED row speculative, and a lock-excluded
        # row stays confirmed while holding no seat — and promotion against
        # a seatless leaver copies seed=None, rewrites zero matches, and
        # strands the promoted row as an unattached confirmed entry.
        await db.delete(leaving)
        print(f"[TOURNAMENT] seatless leave: deleted signup "
              f"{leaving_signup_id} (tournament {tournament_id}) with no "
              f"bracket surgery")
        return

    # Lowest-penalty ELIGIBLE speculative takes the seat. Eligible means:
    # not banned (the pool-side twin of lock_tournament's round-18 roster
    # filter — promoting a banned player re-brackets them into new
    # series/rooms), not the leaver itself, and holding NO seat already
    # (r3 find 3: is_speculative can lie on corrupt rows — a flagged-but-
    # seated candidate would be "promoted" into a SECOND seat, and the
    # leaver-as-own-replacement degenerate deletes the row it just
    # promoted, nulling the match FKs).
    seated_ids = set()
    for _p1, _p2 in (await db.execute(select(
            TournamentMatch.p1_signup_id, TournamentMatch.p2_signup_id
        ).where(TournamentMatch.tournament_id == tournament_id))).all():
        if _p1:
            seated_ids.add(_p1)
        if _p2:
            seated_ids.add(_p2)
    spec_q = select(TournamentSignup).where(and_(
        TournamentSignup.tournament_id == tournament_id,
        TournamentSignup.is_speculative == True,  # noqa: E712
    )).order_by(TournamentSignup.penalty_at_signup.asc(),
                TournamentSignup.signed_up_at.asc())
    spec = None
    for _cand in (await db.execute(spec_q)).scalars().all():
        if _cand.id == leaving_signup_id or _cand.id in seated_ids:
            continue
        if not await _player_id_banned(db, _cand.player_id):
            spec = _cand
            break

    if spec is not None:
        # Promote: inherit the SEED (bracket position), flip speculative off —
        # but stamp the promoted player's OWN rating as the elo snapshot
        # (Aug 17 review F7: copying the departed player's snapshot displayed
        # a 1900 beside a 1200-rated replacement in bracket cells and
        # permanently in history-detail).
        spec.is_speculative = False
        spec.seed = leaving.seed
        _own_elo = (await db.execute(text("""
            SELECT gr.rating FROM glicko_ratings gr WHERE gr.player_id = :pid
        """), {"pid": str(spec.player_id)})).scalar()
        # 1500 default matches lock-time seeding's COALESCE (round-2 f10) —
        # a NULL here rendered "unknown elo" beside a seeded entrant forever.
        spec.cached_elo_at_lock = float(_own_elo) if _own_elo is not None else 1500.0
        for m in matches:
            if m.p1_signup_id == leaving_signup_id:
                m.p1_signup_id = spec.id
                if m.winner_signup_id == leaving_signup_id:
                    m.winner_signup_id = spec.id
            if m.p2_signup_id == leaving_signup_id:
                m.p2_signup_id = spec.id
                if m.winner_signup_id == leaving_signup_id:
                    m.winner_signup_id = spec.id
        await _tell_called_up(db, await _get_tournament(db, tournament_id), spec.player_id)
        print(f"[TOURNAMENT] Promoted speculative {spec.id} into slot of {leaving_signup_id} "
              f"(tournament {tournament_id})")
    else:
        # No backfill available — the remaining opponent gets a bye.
        for m in matches:
            if m.p1_signup_id == leaving_signup_id and m.p2_signup_id:
                m.is_bye = True
                m.winner_signup_id = m.p2_signup_id
                m.p1_signup_id = None
                m.status = "bye_auto"
            elif m.p2_signup_id == leaving_signup_id and m.p1_signup_id:
                m.is_bye = True
                m.winner_signup_id = m.p1_signup_id
                m.p2_signup_id = None
                m.status = "bye_auto"
        print(f"[TOURNAMENT] No speculative backfill for {leaving_signup_id}; "
              f"collapsed {len(matches)} match(es) into byes")

    await db.delete(leaving)


@router.post("/{tournament_id}/time-vote", response_model=TournamentCurrentResponse)
async def time_vote(tournament_id: uuid.UUID, req: TournamentTimeVoteRequest,
                    request: Request, db: AsyncSession = Depends(get_db)):
    # Session gate: see signup (fence r5 find 1).
    from main import _check_steam_session
    await _check_steam_session(request, req.steam_id, db)
    t = await _get_tournament(db, tournament_id)
    # Same lifecycle-before-status ordering as signup (fence r2 find 2): a
    # vote replacing the set mid-lock either lands before the lock counts
    # votes or is refused, never interleaved.
    await _acquire_tournament_lifecycle_lock(db, tournament_id)
    await db.refresh(t)
    if t.status != "voting":
        raise HTTPException(status_code=400, detail="Voting closed")
    player = await _get_player_by_steam(db, req.steam_id)
    await _assert_tournament_service_policy(
        db, player_ids=[player.id], steam_ids=[req.steam_id])
    if not await _get_signup_for(db, tournament_id, player.id):
        raise HTTPException(status_code=400, detail="Must sign up to vote")
    # Shared validate+replace path (item 3): non-empty, offered, still-future.
    # An empty replace-set is rejected — clearing every vote would get the
    # player silently kicked at lock.
    await _replace_time_votes(db, t, player.id, req.slot_ts)
    await db.flush()
    # A vote is what normally tips a sync tournament into agreement once signups
    # are already past min_players, so this is the hook that actually matters.
    await _maybe_announce_sync_agreement(db, t)
    await db.commit()
    return await _build_current_response(db, t, player)


@router.post("/{tournament_id}/force-start-vote", response_model=TournamentCurrentResponse)
async def force_vote(tournament_id: uuid.UUID, req: TournamentForceVoteRequest,
                     request: Request, db: AsyncSession = Depends(get_db)):
    # Session gate: see signup (fence r5 find 1). A force vote can lock the
    # tournament, so the vote must come from the session of the entrant it
    # is recorded for once enforcement applies.
    from main import _check_steam_session
    await _check_steam_session(request, req.steam_id, db)
    t = await _get_tournament(db, tournament_id)
    # Lifecycle lock BEFORE the force-vote row upsert (fence r2 find 4):
    # unsignup holds the lifecycle lock and then deletes force-vote rows, so
    # taking the vote row first here would pair the two into a deadlock; and
    # the quorum _check_and_trigger_force_start counts is judged on a roster
    # no other signup-set writer can change until this commits.
    await _acquire_tournament_lifecycle_lock(db, tournament_id)
    await db.refresh(t)
    if t.status != "voting":
        raise HTTPException(status_code=400, detail="Force-start only during voting")
    player = await _get_player_by_steam(db, req.steam_id)
    await _assert_tournament_service_policy(
        db, player_ids=[player.id], steam_ids=[req.steam_id])
    if not await _get_signup_for(db, tournament_id, player.id):
        raise HTTPException(status_code=400, detail="Must sign up to vote")
    # Fence r3 find 4 sibling: a banned entrant is outside the quorum the
    # trigger counts (_eligible_entrant_ids), so its force vote is refused
    # rather than stored as a row nothing reads. A removed account gets
    # _get_player_by_steam's own answer for a row that is not there.
    _left_out = await _player_id_banned(db, player.id)
    if _left_out == "removed":
        raise HTTPException(status_code=404, detail="Player not found")
    if _left_out:
        raise HTTPException(status_code=409, detail="Banned players cannot vote")
    stmt = pg_insert(TournamentForceVote).values(
        tournament_id=tournament_id, player_id=player.id,
        voted_at=datetime.now(timezone.utc),
    ).on_conflict_do_update(
        index_elements=[TournamentForceVote.tournament_id, TournamentForceVote.player_id],
        set_={"voted_at": datetime.now(timezone.utc)},
    )
    await db.execute(stmt)
    await db.flush()
    triggered = await _check_and_trigger_force_start(db, t)
    await db.commit()
    return await _build_current_response(db, t, player)


@router.post("/{tournament_id}/ready", response_model=TournamentCurrentResponse)
async def ready(tournament_id: uuid.UUID, req: TournamentReadyRequest,
                request: Request, db: AsyncSession = Depends(get_db)):
    # Session gate: see signup (fence r5 find 1).
    from main import _check_steam_session
    await _check_steam_session(request, req.steam_id, db)
    t = await _get_tournament(db, tournament_id)
    player = await _get_player_by_steam(db, req.steam_id)
    await _assert_tournament_service_policy(
        db, player_ids=[player.id], steam_ids=[req.steam_id])
    sig = await _get_signup_for(db, tournament_id, player.id)
    if not sig:
        raise HTTPException(status_code=404, detail="Not signed up")
    sig.ready_at = datetime.now(timezone.utc)
    await db.commit()
    return await _build_current_response(db, t, player)


@router.post("/{tournament_id}/matches/{match_id}/play-now", response_model=TournamentCurrentResponse)
async def play_now(
    tournament_id: uuid.UUID,
    match_id: uuid.UUID,
    req: TournamentReadyRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Skip the between-rounds break (item 2): a participant presses Play Now;
    once BOTH participants have, _flip_scheduled_matches promotes the match to
    'ready' immediately. Idempotent — pressing again or after the flip is a
    no-op. Row-locked: two simultaneous presses must not lose an append
    (learning #78 family)."""
    # Session gate: see signup (fence r5 find 1).
    from main import _check_steam_session
    await _check_steam_session(request, req.steam_id, db)
    t = await _get_tournament(db, tournament_id)
    player = await _get_player_by_steam(db, req.steam_id)
    await _assert_tournament_service_policy(
        db, player_ids=[player.id], steam_ids=[req.steam_id])
    sig = await _get_signup_for(db, tournament_id, player.id)
    if not sig:
        raise HTTPException(status_code=404, detail="Not signed up")
    m = (await db.execute(
        select(TournamentMatch).where(and_(
            TournamentMatch.id == match_id,
            TournamentMatch.tournament_id == tournament_id,
        )).with_for_update()
    )).scalar_one_or_none()
    if m is None:
        raise HTTPException(status_code=404, detail="Match not found")
    if sig.id not in (m.p1_signup_id, m.p2_signup_id):
        raise HTTPException(status_code=403, detail="Not your match")
    if m.status == "scheduled":
        early = list(m.early_ok_signup_ids or [])
        if sig.id not in early:
            early.append(sig.id)
            m.early_ok_signup_ids = early
        # Pressing Play Now proves presence — counts as a ready heartbeat too.
        sig.ready_at = datetime.now(timezone.utc)
        await _flip_scheduled_matches(db, tournament_id)
    await db.commit()
    return await _build_current_response(db, t, player)


@router.post("/{tournament_id}/matches/{match_id}/forfeit")
async def forfeit_match(
    tournament_id: uuid.UUID,
    match_id: uuid.UUID,
    req: TournamentReadyRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Match-scoped self-forfeit — records EVIDENCE only (forfeit rebuild,
    Aug 22 lifecycle pass). This endpoint NEVER writes terminal bracket
    state: it stores the 'self_forfeit' checkin answer and pulls
    ready_deadline_at to now; the overdue sweep — the sole terminal
    writer — consumes the evidence in its dedicated concession branch
    (opponent wins a normal single forfeit; the conceder keeps NO
    forfeited flag and NO penalty). Works for both kinds: sync and async
    players concede from the F5 button; async additionally has the
    deadline DM's ff wire through the same evidence helper. While the short
    ask after a match that did not begin is open, the two players read the match
    as 'ready' and the button is shown: a press is the same concession of this
    match, and tournament_noshow.advance_asks consumes it.

    Result contract (the client renders these honestly — recorded, not
    resolved): 200 {ok, result: forfeit_recorded | match_closed}; 409
    'Tournament match is closed' for every not-concedable state (not
    running, not ready, banned caller, decided series — the played result
    wins); 403 for a non-participant."""
    from main import _check_steam_session
    await _check_steam_session(request, req.steam_id, db)
    t = await _get_tournament(db, tournament_id)
    player = await _get_player_by_steam(db, req.steam_id)
    await _assert_tournament_service_policy(
        db, player_ids=[player.id], steam_ids=[req.steam_id])
    if t is None or t.status != "running":
        raise HTTPException(status_code=409, detail="Tournament match is closed")
    # Cross-path gate + row lock, the check-in handler's exact protocol:
    # serialized against reports, DM answers, and the sweep's row locks.
    m = await _lock_tournament_match_for_action(db, match_id, tournament_id)
    if m is None:
        raise HTTPException(status_code=404, detail="Match not found")
    sig = await _get_signup_for(db, tournament_id, player.id)
    if sig is None or sig.id not in (m.p1_signup_id, m.p2_signup_id):
        raise HTTPException(status_code=403, detail="Not your match")
    short_ask = False
    if m.status == "noshow_ask":
        import tournament_noshow as _noshow  # late: the module imports this one
        short_ask = await _noshow.short_ask_open(db, m.id)
    if m.status != "ready" and not short_ask:
        # Ready, or its short ask, and nothing else, deliberately: a
        # 'scheduled' break flips within one tick and pending/terminal rows
        # have nothing to concede. The bracket row stays 'ready' during a live
        # BO3, so the server — not any client gate — arbitrates
        # concession-vs-report races
        # (decided-series precedence below and in the sweep).
        raise HTTPException(status_code=409, detail="Tournament match is closed")
    if await _player_id_banned(db, player.id):
        raise HTTPException(status_code=409, detail="Tournament match is closed")
    if await _decided_series_takes_precedence(db, m):
        raise HTTPException(status_code=409, detail="Tournament match is closed")
    result = await _record_self_forfeit(db, m, sig)
    await db.commit()
    return {"ok": True, "result": result}


@router.get("/history")
async def history(limit: int = 25, offset: int = 0, db: AsyncSession = Depends(get_db)):
    """Site-wide completed-tournament history — the Tournaments tab's "Recent
    Tournaments" section.

    Aug 13 item 7. Runner-up, third place, entrant count, kind and date were
    ALREADY served here; the client simply never parsed past winner/kind/
    count/date, so this endpoint needed almost nothing. The additions are the
    three podium steam_ids (so a row can be clicked through to a player, the
    way every other name surface in the tab is) and started_at (a tournament's
    duration is the one obviously-useful fact the payload was missing, and
    async brackets run for weeks). Everything already present is preserved
    byte-for-byte — an older client parses this response unchanged.
    """
    q = text("""
        SELECT t.id AS tournament_id, t.kind, t.format, t.started_at, t.ended_at,
               t.prize_tier,
               w.display_name AS winner_name,   w.steam_id AS winner_steam,
               r.display_name AS runner_up_name, r.steam_id AS runner_up_steam,
               tp.display_name AS third_place_name, tp.steam_id AS third_place_steam,
               (SELECT COUNT(*) FROM tournament_signups s WHERE s.tournament_id = t.id AND NOT s.is_speculative) AS signup_count
        FROM tournaments t
        LEFT JOIN tournament_signups ws ON ws.id = t.winner_signup_id
        LEFT JOIN players w ON w.id = ws.player_id
        LEFT JOIN tournament_signups rs ON rs.id = t.runner_up_signup_id
        LEFT JOIN players r ON r.id = rs.player_id
        LEFT JOIN tournament_signups tps ON tps.id = t.third_place_signup_id
        LEFT JOIN players tp ON tp.id = tps.player_id
        WHERE t.status = 'completed'
        ORDER BY t.ended_at DESC
        LIMIT :limit OFFSET :offset
    """)
    rows = (await db.execute(q, {"limit": limit, "offset": offset})).all()
    return [{
        "tournament_id": r.tournament_id, "kind": r.kind, "format": r.format,
        "started_at": r.started_at,
        "ended_at": r.ended_at, "prize_tier": r.prize_tier,
        "winner_display_name": r.winner_name,
        "winner_steam_id": r.winner_steam,
        "runner_up_display_name": r.runner_up_name,
        "runner_up_steam_id": r.runner_up_steam,
        "third_place_display_name": r.third_place_name,
        "third_place_steam_id": r.third_place_steam,
        "signup_count": r.signup_count,
    } for r in rows]


@router.get("/history-detail")
async def history_detail(limit: int = 8, offset: int = 0,
                         kind: str | None = None,
                         db: AsyncSession = Depends(get_db)):
    """Rich completed-tournament history for the Recent Tournaments POPUP
    (Aug 17): every confirmed participant with locked elo, seed, bracket
    W-L, final result label, plus the tournament's start->end duration and
    prize snapshot. /history stays untouched for old clients; this is a
    separate read so the compact inline list and the popup can never fight
    over one shape."""
    limit = max(1, min(int(limit or 8), 12))
    offset = max(0, int(offset or 0))
    tq = text("""
        SELECT t.id, t.kind, t.format, t.started_at, t.ended_at,
               t.prize_player_count, t.winner_signup_id,
               t.runner_up_signup_id, t.third_place_signup_id,
               (SELECT COUNT(*) FROM tournament_signups s
                 WHERE s.tournament_id = t.id AND NOT s.is_speculative) AS signup_count
        FROM tournaments t
        WHERE t.status = 'completed'
          AND (CAST(:kind AS VARCHAR) IS NULL OR t.kind = :kind)
        ORDER BY t.ended_at DESC
        LIMIT :limit OFFSET :offset
    """)
    # Kind-scoped popups (Aug 22): without this filter the newest-8 window
    # is global, so a kind whose entries are older than 8 opposite-kind
    # rows renders an empty popup. Validated against a closed set, never
    # interpolated (#188); an unknown value is a 400, not a silent
    # all-kinds.
    if kind is not None and kind not in ("sync", "async"):
        raise HTTPException(status_code=400, detail="kind must be sync or async")
    trows = (await db.execute(tq, {"limit": limit, "offset": offset,
                                   "kind": kind})).all()
    if not trows:
        return {"tournaments": []}
    tids = [r.id for r in trows]

    pq = text("""
        SELECT s.tournament_id, s.id AS signup_id, p.steam_id, p.display_name,
               s.seed, s.cached_elo_at_lock, s.placed_rank, s.forfeited
        FROM tournament_signups s
        JOIN players p ON p.id = s.player_id
        WHERE s.tournament_id = ANY(:tids) AND NOT s.is_speculative
    """)
    prows = (await db.execute(pq, {"tids": tids})).all()

    mq = text("""
        SELECT m.tournament_id, m.round, m.bracket_side, m.status,
               m.p1_signup_id, m.p2_signup_id, m.winner_signup_id, m.is_bye
        FROM tournament_matches m
        WHERE m.tournament_id = ANY(:tids)
    """)
    mrows = (await db.execute(mq, {"tids": tids})).all()

    by_t_matches: dict = {}
    for m in mrows:
        by_t_matches.setdefault(m.tournament_id, []).append(m)

    # Bracket W-L per signup: any terminal match with a winner and both seats
    # present counts (forfeit wins advance the bracket, so excluding them
    # would make a finalist's line disagree with the bracket the player just
    # looked at). Byes never count.
    wins: dict = {}
    losses: dict = {}
    for m in mrows:
        # double_forfeit deliberately EXCLUDED (Phase B b2 find 4): its
        # winner_signup_id is a bookkeeping carrier chosen so the bracket
        # can close — mutual no-show or mutual concession — and counting
        # it fabricated a 1-0/0-1 between two players neither of whom won.
        if m.is_bye or m.status not in ("completed", "forfeit"):
            continue
        if m.winner_signup_id is None or m.p1_signup_id is None or m.p2_signup_id is None:
            continue
        loser = m.p2_signup_id if m.winner_signup_id == m.p1_signup_id else m.p1_signup_id
        wins[m.winner_signup_id] = wins.get(m.winner_signup_id, 0) + 1
        losses[loser] = losses.get(loser, 0) + 1

    out = []
    for t in trows:
        # _compute_progress_labels ignores its tournament arg; for a completed
        # tournament it yields CHAMPION / "eliminated <side> RN" per signup.
        labels = _compute_progress_labels(None, by_t_matches.get(t.id, []))
        parts = []
        for p in (x for x in prows if x.tournament_id == t.id):
            # MINTED placements are authoritative over the computed label
            # (round-2 f9: legacy single-elim winners have placed_rank 1/3
            # but their bracket sides never hit the CHAMPION branch, so the
            # popup read "#1 ... advanced").
            _label = labels.get(p.signup_id)
            if p.placed_rank == 1:
                _label = "CHAMPION"
            elif p.placed_rank == 3 and _label == "advanced":
                _label = "3rd place"
            parts.append({
                "steam_id": p.steam_id,
                "display_name": p.display_name,
                "seed": p.seed,
                "elo": int(round(p.cached_elo_at_lock)) if p.cached_elo_at_lock is not None else None,
                "placed_rank": p.placed_rank,
                "forfeited": p.forfeited,
                "wins": wins.get(p.signup_id, 0),
                "losses": losses.get(p.signup_id, 0),
                "result_label": _label,
            })
        # Podium first, then seed order — the popup renders rows verbatim.
        parts.sort(key=lambda x: (x["placed_rank"] if x["placed_rank"] is not None else 99,
                                  x["seed"] if x["seed"] is not None else 99))
        dur = None
        if t.started_at is not None and t.ended_at is not None:
            dur = int((t.ended_at - t.started_at).total_seconds())
        # Only a REAL locked snapshot may be presented as the historical
        # payout (review F17: recomputing from signup_count with today's
        # tiers fabricated prize history for pre-migration-132 tournaments)
        # — and PER RANK only where that podium spot was actually MINTED
        # (round-2 f8 / round-3 f6: _pay_prizes grants ranks independently,
        # so a played final + forfeited third-place pays 1st/2nd but not
        # 3rd, and vice versa — all-or-nothing misreported both shapes).
        if t.prize_player_count:
            _pg_full, _px_full = _prize_amounts(t.prize_player_count)
            _minted = (t.winner_signup_id, t.runner_up_signup_id, t.third_place_signup_id)
            _pg = tuple(v if _minted[i] is not None else 0 for i, v in enumerate(_pg_full))
            _px = tuple(v if _minted[i] is not None else 0 for i, v in enumerate(_px_full))
        else:
            _pg, _px = (0, 0, 0), (0, 0, 0)
        out.append({
            "tournament_id": t.id, "kind": t.kind, "format": t.format,
            "started_at": t.started_at, "ended_at": t.ended_at,
            "duration_seconds": dur,
            "signup_count": t.signup_count,
            "prize_gold_1": _pg[0], "prize_gold_2": _pg[1], "prize_gold_3": _pg[2],
            "prize_xp_1": _px[0], "prize_xp_2": _px[1], "prize_xp_3": _px[2],
            "participants": parts,
        })
    return {"tournaments": out}


@router.get("/{tournament_id}/bracket-detail")
async def bracket_detail(tournament_id: uuid.UUID,
                         db: AsyncSession = Depends(get_db)):
    """Per-bracket-match, per-game detail feeding the bracket HOVER tooltips
    (Aug 17). One fetch per tournament render — hover cannot wait on a
    request, so the client caches this keyed on (tournament, terminal-match
    count). Games are oriented to SIGNUP order (p1 = the match row's
    p1_signup_id) exactly like the /current series-wins mapping, so the
    tooltip and the cell can never disagree about which side is which.
    Public read: everything here is already served by the match-history
    surfaces; this is a re-grouping, not a new disclosure."""
    lq = text("""
        SELECT m.id AS match_id, m.series_id,
               s1.player_id AS s1_pid, s2.player_id AS s2_pid
        FROM tournament_matches m
        LEFT JOIN tournament_signups s1 ON s1.id = m.p1_signup_id
        LEFT JOIN tournament_signups s2 ON s2.id = m.p2_signup_id
        WHERE m.tournament_id = :tid AND m.series_id IS NOT NULL
    """)
    links = (await db.execute(lq, {"tid": tournament_id})).all()
    if not links:
        return {"matches": []}
    sids = [r.series_id for r in links]

    gq = text("""
        SELECT mt.series_id, mt.id AS game_id, mt.player1_id, mt.player2_id,
               mt.p1_rounds_won, mt.p2_rounds_won,
               mt.p1_points_total, mt.p2_points_total,
               COALESCE(mt.duration_seconds, mt.match_duration) AS dur,
               mt.p1_fps_avg, mt.p2_fps_avg, mt.p1_ping_avg, mt.p2_ping_avg,
               mt.p1_bullets_fired, mt.p1_bullets_hit,
               mt.p2_bullets_fired, mt.p2_bullets_hit,
               mt.p1_blocks_activated, mt.p1_blocks_successful,
               mt.p2_blocks_activated, mt.p2_blocks_successful,
               mt.ended_at
        FROM matches mt
        WHERE mt.series_id = ANY(:sids) AND mt.invalidated_at IS NULL
        ORDER BY mt.series_id, mt.ended_at
    """)
    grows = (await db.execute(gq, {"sids": sids})).all()
    games_by_series: dict = {}
    for g in grows:
        games_by_series.setdefault(g.series_id, []).append(g)

    gids = [g.game_id for g in grows]
    cards_by_game_player: dict = {}
    if gids:
        cq = text("""
            SELECT mc.match_id, mc.player_id, mc.card_name
            FROM match_cards mc
            WHERE mc.match_id = ANY(:gids)
            ORDER BY mc.match_id, mc.pick_order
        """)
        for c in (await db.execute(cq, {"gids": gids})).all():
            cards_by_game_player.setdefault((c.match_id, c.player_id), []).append(c.card_name)

    def _pct(hit, total):
        return int(round(100.0 * hit / total)) if (total or 0) > 0 and hit is not None else None

    out = []
    for lk in links:
        games = []
        for i, g in enumerate(games_by_series.get(lk.series_id, []), start=1):
            # Orient to signup order. A backfill-promoted signup can leave a
            # game whose players match neither seat; serve it un-swapped
            # rather than dropping the game (names in the tooltip still
            # identify the sides).
            swap = (lk.s1_pid is not None and lk.s1_pid == g.player2_id)
            def _side(p1v, p2v):
                return (p2v, p1v) if swap else (p1v, p2v)
            r1, r2 = _side(g.p1_rounds_won, g.p2_rounds_won)
            pt1, pt2 = _side(g.p1_points_total, g.p2_points_total)
            f1, f2 = _side(g.p1_fps_avg, g.p2_fps_avg)
            pi1, pi2 = _side(g.p1_ping_avg, g.p2_ping_avg)
            bf1, bf2 = _side(g.p1_bullets_fired, g.p2_bullets_fired)
            bh1, bh2 = _side(g.p1_bullets_hit, g.p2_bullets_hit)
            ba1, ba2 = _side(g.p1_blocks_activated, g.p2_blocks_activated)
            bs1, bs2 = _side(g.p1_blocks_successful, g.p2_blocks_successful)
            pid1 = g.player2_id if swap else g.player1_id
            pid2 = g.player1_id if swap else g.player2_id
            games.append({
                "n": i,
                "p1_rounds": r1, "p2_rounds": r2,
                "p1_points": pt1, "p2_points": pt2,
                "dur": g.dur,
                "p1_fps": f1, "p2_fps": f2,
                "p1_ping": pi1, "p2_ping": pi2,
                "p1_hit_pct": _pct(bh1, bf1), "p2_hit_pct": _pct(bh2, bf2),
                "p1_blk_pct": _pct(bs1, ba1), "p2_blk_pct": _pct(bs2, ba2),
                "p1_cards": "|".join(c.replace("|", "/") for c in cards_by_game_player.get((g.game_id, pid1), [])),
                "p2_cards": "|".join(c.replace("|", "/") for c in cards_by_game_player.get((g.game_id, pid2), [])),
            })
        if games:
            out.append({"match_id": lk.match_id, "games": games})
    return {"matches": out}


@router.get("/internal/watch")
async def internal_watch(
    x_internal_key: Optional[str] = Header(None, alias="X-Internal-Key"),
    db: AsyncSession = Depends(get_db),
):
    """Internal endpoint for the Discord bot. Returns every tournament in
    voting/locked/running/completed (within last 24h) state with enough
    context for the bot to: (a) detect state transitions and DM players,
    (b) resolve opponents for /dm-opponent, (c) grant trophy roles after
    completion."""
    expected = os.getenv("API_SECRET_KEY", "")
    if not expected or x_internal_key != expected:
        raise HTTPException(status_code=403, detail="Invalid internal key")
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=24)
    tq = text("""
        SELECT id, kind, status, default_start_ts, scheduled_start_ts,
               lock_at, started_at, ended_at, prize_tier, prize_player_count,
               winner_signup_id, runner_up_signup_id, third_place_signup_id,
               noshow_policy
        FROM tournaments
        WHERE status IN ('voting', 'locked', 'running')
           OR (status = 'completed' AND ended_at >= :cutoff)
        ORDER BY default_start_ts ASC
    """)
    trows = (await db.execute(tq, {"cutoff": cutoff})).all()
    result = []
    for t in trows:
        sq = text("""
            SELECT s.id AS signup_id, s.is_speculative, s.forfeited, s.placed_rank,
                   p.id AS player_id, p.steam_id, p.display_name, p.discord_id, p.discord_username,
                   p.mod_version, p.ranked_enabled
            FROM tournament_signups s
            JOIN players p ON p.id = s.player_id
            WHERE s.tournament_id = :tid
            ORDER BY s.is_speculative, s.penalty_at_signup, s.signed_up_at
        """)
        signups = [dict(r._mapping) for r in (await db.execute(sq, {"tid": t.id})).all()]
        mq = text("""
            SELECT m.id AS match_id, m.round, m.bracket_side, m.slot_idx, m.status,
                   m.p1_signup_id, m.p2_signup_id, m.winner_signup_id,
                   m.ready_deadline_at, m.deadline_at, m.started_at, m.ended_at,
                   m.scheduled_ready_at,
                   na.state AS noshow_state, na.due_at AS noshow_due_at,
                   p1.display_name AS p1_name, p1.discord_id AS p1_discord_id,
                   p2.display_name AS p2_name, p2.discord_id AS p2_discord_id
            FROM tournament_matches m
            LEFT JOIN tournament_noshow_asks na ON na.match_id = m.id
            LEFT JOIN tournament_signups s1 ON s1.id = m.p1_signup_id
            LEFT JOIN players p1 ON p1.id = s1.player_id
            LEFT JOIN tournament_signups s2 ON s2.id = m.p2_signup_id
            LEFT JOIN players p2 ON p2.id = s2.player_id
            WHERE m.tournament_id = :tid
            ORDER BY m.round, m.bracket_side, m.slot_idx
        """)
        matches = [dict(r._mapping) for r in (await db.execute(mq, {"tid": t.id})).all()]
        # Prize numbers (item 2): computed here, single source of truth —
        # the bot never carries its own copy of the formula. Pre-lock the
        # basis is the live confirmed count; post-lock it's the snapshot.
        _n_confirmed = sum(1 for s in signups if not s["is_speculative"])
        _pg, _px = _prize_amounts(t.prize_player_count or _n_confirmed)
        result.append({
            "tournament_id": str(t.id),
            "kind": t.kind, "status": t.status, "noshow_policy": t.noshow_policy,
            "default_start_ts": t.default_start_ts.isoformat() if t.default_start_ts else None,
            "scheduled_start_ts": t.scheduled_start_ts.isoformat() if t.scheduled_start_ts else None,
            "lock_at": t.lock_at.isoformat() if t.lock_at else None,
            "started_at": t.started_at.isoformat() if t.started_at else None,
            "ended_at": t.ended_at.isoformat() if t.ended_at else None,
            "prize_tier": t.prize_tier,
            "prize_players": int(t.prize_player_count or _n_confirmed),
            "prize_gold": list(_pg),
            "prize_xp": list(_px),
            "winner_signup_id": str(t.winner_signup_id) if t.winner_signup_id else None,
            "runner_up_signup_id": str(t.runner_up_signup_id) if t.runner_up_signup_id else None,
            "third_place_signup_id": str(t.third_place_signup_id) if t.third_place_signup_id else None,
            "signups": [{
                "signup_id": str(s["signup_id"]),
                "is_speculative": s["is_speculative"],
                "forfeited": s["forfeited"],
                "placed_rank": s["placed_rank"],
                "player_id": str(s["player_id"]),
                "steam_id": s["steam_id"],
                "display_name": s["display_name"],
                "discord_id": s["discord_id"],
                "discord_username": s["discord_username"],
                # Last-seen mod version + ranked flag (item 3 hardening): the
                # bot's lock DM warns signups whose client is outdated — an
                # outdated client can't heartbeat (426-gated) and would silently
                # auto-forfeit at start.
                "mod_version": s["mod_version"],
                "ranked_enabled": bool(s["ranked_enabled"]),
            } for s in signups],
            "matches": [{
                "match_id": str(m["match_id"]),
                "round": m["round"], "bracket_side": m["bracket_side"],
                "slot_idx": m["slot_idx"], "status": m["status"],
                "p1_signup_id": str(m["p1_signup_id"]) if m["p1_signup_id"] else None,
                "p2_signup_id": str(m["p2_signup_id"]) if m["p2_signup_id"] else None,
                "winner_signup_id": str(m["winner_signup_id"]) if m["winner_signup_id"] else None,
                "p1_name": m["p1_name"], "p2_name": m["p2_name"],
                "p1_discord_id": m["p1_discord_id"], "p2_discord_id": m["p2_discord_id"],
                "ready_deadline_at": m["ready_deadline_at"].isoformat() if m["ready_deadline_at"] else None,
                "deadline_at": m["deadline_at"].isoformat() if m["deadline_at"] else None,
                "scheduled_ready_at": m["scheduled_ready_at"].isoformat() if m["scheduled_ready_at"] else None,
                "started_at": m["started_at"].isoformat() if m["started_at"] else None,
                "ended_at": m["ended_at"].isoformat() if m["ended_at"] else None,
                "noshow_state": m["noshow_state"],
                "noshow_due_at": m["noshow_due_at"].isoformat() if m["noshow_due_at"] else None,
            } for m in matches],
        })
    # Latest recommended client version — the bot pairs this with each
    # signup's mod_version for the outdated-client warning DM.
    try:
        from main import LATEST_MOD_VERSION as _latest
    except Exception:
        _latest = None
    return {"tournaments": result, "latest_mod_version": _latest}


@router.get("/my-active-matches")
async def my_active_matches(steam_id: str, db: AsyncSession = Depends(get_db)):
    """Cheap lookup used by the client to show the TOURNAMENT GAME indicator
    in the top RankedRow when the local player is in a ROUNDS game with a
    tournament opponent. Returns every match currently in ready/active status
    involving the given player, across both sync and async tournaments.
    Spans tournament kinds — if the player is signed up for one sync + one
    async and has a ready match in each, both show up."""
    player = (await db.execute(select(Player).where(Player.steam_id == steam_id))).scalar_one_or_none()
    if not player:
        return {"matches": []}
    q = text("""
        SELECT m.id AS match_id, m.status, m.bracket_side, m.round,
               m.photon_room_name, m.ready_deadline_at,
               m.scheduled_ready_at, m.early_ok_signup_ids,
               m.p1_signup_id, m.p2_signup_id, m.photon_region AS m_region,
               t.id AS tournament_id, t.kind, t.photon_region,
               p1.steam_id AS p1_steam_id, p1.display_name AS p1_name,
               p2.steam_id AS p2_steam_id, p2.display_name AS p2_name,
               s1.ready_at AS p1_ready_at, s2.ready_at AS p2_ready_at,
               na.state AS ask_state, na.ask_minutes
        FROM tournament_matches m
        JOIN tournaments t ON t.id = m.tournament_id
        LEFT JOIN tournament_noshow_asks na ON na.match_id = m.id
        LEFT JOIN tournament_signups s1 ON s1.id = m.p1_signup_id
        LEFT JOIN players p1 ON p1.id = s1.player_id
        LEFT JOIN tournament_signups s2 ON s2.id = m.p2_signup_id
        LEFT JOIN players p2 ON p2.id = s2.player_id
        WHERE t.status = 'running'
          -- a match in the ask can still be played, and the client turns
          -- Ranked on for a match it finds here
          AND m.status IN ('ready', 'active', 'scheduled', 'noshow_ask')
          AND (p1.id = :pid OR p2.id = :pid)
        ORDER BY m.round
    """)
    rows = (await db.execute(q, {"pid": player.id})).all()
    # Ready iff the heartbeat is recent (within 60s) — mirrors the
    # forfeit-deadline logic in _apply_no_show_forfeits.
    now = datetime.now(timezone.utc)
    ready_cutoff = now - timedelta(seconds=READY_STALE_SECONDS)
    result = []
    import tournament_noshow as _noshow  # late: the module imports this one
    for r in rows:
        is_p1 = r.p1_steam_id == steam_id
        my_ready = (r.p1_ready_at if is_p1 else r.p2_ready_at)
        opp_ready = (r.p2_ready_at if is_p1 else r.p1_ready_at)
        # Seconds until the no-show forfeit fires — drives the client's big
        # "TOURNAMENT MATCH WAITING (M:SS)" banner (item 3). Negative once the
        # deadline passed (heartbeating players are spared, so a match can
        # legitimately sit past its deadline while both are present).
        secs_left = -1
        if r.kind == "sync" and r.ready_deadline_at is not None:
            secs_left = int((r.ready_deadline_at - now).total_seconds())
        # Break state (item 2): countdown to auto-ready + who has already
        # pressed Play Now.
        sched_left = -1
        if r.status == "scheduled" and r.scheduled_ready_at is not None:
            sched_left = max(0, int((r.scheduled_ready_at - now).total_seconds()))
        early = set(r.early_ok_signup_ids or [])
        my_sig = r.p1_signup_id if is_p1 else r.p2_signup_id
        opp_sig = r.p2_signup_id if is_p1 else r.p1_signup_id
        result.append({
            "tournament_id": str(r.tournament_id),
            "kind": r.kind,
            "match_id": str(r.match_id),
            "status": _noshow.status_for_players(r.status, r.ask_state,
                                                 r.ask_minutes != _noshow.LONG_MINUTES),
            "bracket_side": r.bracket_side,
            "round": r.round,
            "opponent_steam_id": (r.p2_steam_id if is_p1 else r.p1_steam_id),
            "opponent_display_name": (r.p2_name if is_p1 else r.p1_name),
            "photon_room_name": r.photon_room_name,
            # Per-match region, through the SAME helper /current uses. If these
            # two endpoints ever disagree, one player dispatches from the tab
            # and the other from the heartbeat, each lands alone in their own
            # room, and BOTH lose their run to a double no-show forfeit —
            # so the fallback is expressed in exactly one place (#152/#329).
            # Async answers None: it does not use a region at all.
            "photon_region": _effective_match_region(r.m_region,
                                                     r.photon_region, r.kind),
            "my_ready": my_ready is not None and my_ready >= ready_cutoff,
            "opp_ready": opp_ready is not None and opp_ready >= ready_cutoff,
            "ready_seconds_left": secs_left,
            "scheduled_seconds_left": sched_left,
            "my_early_ok": my_sig is not None and my_sig in early,
            "opp_early_ok": opp_sig is not None and opp_sig in early,
        })
    return {"matches": result}


@router.get("/players/{steam_id}/tournaments")
async def player_tournaments(steam_id: str, limit: int = 10, db: AsyncSession = Depends(get_db)):
    """Tournament placement history for a player. Used by the Tournaments tab
    (My History section) and the leaderboard click-a-player detail."""
    player = await _get_player_by_steam(db, steam_id)
    summary_q = text("""
        SELECT
          COUNT(*) FILTER (WHERE placed_rank = 1) AS wins,
          COUNT(*) FILTER (WHERE placed_rank = 2) AS runner_ups,
          COUNT(*) FILTER (WHERE placed_rank = 3) AS thirds,
          COUNT(*) FILTER (WHERE NOT is_speculative
                            AND placed_rank IS NOT NULL) AS placed_count,
          COUNT(*) FILTER (WHERE NOT is_speculative) AS participant_count
        FROM tournament_signups s
        JOIN tournaments t ON t.id = s.tournament_id
        WHERE s.player_id = :pid AND t.status = 'completed'
    """)
    srow = (await db.execute(summary_q, {"pid": player.id})).one()
    recent_q = text("""
        SELECT t.id AS tournament_id, t.ended_at, s.placed_rank, t.kind,
               (SELECT COUNT(*) FROM tournament_signups s2
                WHERE s2.tournament_id = t.id AND NOT s2.is_speculative) AS signup_count,
               wp.display_name AS winner_display_name
        FROM tournament_signups s
        JOIN tournaments t ON t.id = s.tournament_id
        LEFT JOIN tournament_signups ws ON ws.id = t.winner_signup_id
        LEFT JOIN players wp ON wp.id = ws.player_id
        WHERE s.player_id = :pid AND t.status = 'completed' AND NOT s.is_speculative
        ORDER BY t.ended_at DESC NULLS LAST
        LIMIT :limit
    """)
    rrows = (await db.execute(recent_q, {"pid": player.id, "limit": limit})).all()
    return {
        "steam_id": steam_id,
        "winner_count": srow.wins or 0,
        "runner_up_count": srow.runner_ups or 0,
        "third_place_count": srow.thirds or 0,
        "participant_count": srow.participant_count or 0,
        "recent": [{
            "tournament_id": str(r.tournament_id),
            "ended_at": r.ended_at.isoformat() if r.ended_at else None,
            "placed_rank": r.placed_rank,
            "kind": r.kind,
            "signup_count": r.signup_count or 0,
            "winner_display_name": r.winner_display_name,
        } for r in rrows],
    }


@router.get("/players/{steam_id}/penalty", response_model=TournamentPenaltyResponse)
async def player_penalty(steam_id: str, request: Request, x_internal_key: Optional[str] = Header(None, alias="X-Internal-Key"), db: AsyncSession = Depends(get_db)):
    # This GET writes (it recomputes and commits the account's cached penalty)
    # and no client calls it: internal key, then the ban gate of its class.
    import main as _main
    _main._require_internal_key(x_internal_key)
    await _main._ban_lock_and_gate(db, [steam_id], request)
    player = await _get_player_by_steam(db, steam_id)
    await _recompute_player_penalty(db, player.id)
    await db.commit()
    pen = (await db.execute(
        select(PlayerTournamentPenalty).where(PlayerTournamentPenalty.player_id == player.id)
    )).scalar_one_or_none()
    if not pen:
        return TournamentPenaltyResponse(
            steam_id=steam_id, cached_penalty_pct=0.0,
            signups_90d=0, missed_90d=0, no_show_last_at=None)
    return TournamentPenaltyResponse(
        steam_id=steam_id,
        cached_penalty_pct=pen.cached_penalty_pct,
        signups_90d=pen.signups_90d, missed_90d=pen.missed_90d,
        no_show_last_at=pen.no_show_last_at,
    )


# ── Hook point for main.py ────────────────────────────────────────
#
# In main.py, after the existing POST /api/v1/matches handler marks a series
# 'completed', add:
#
#     from tournaments import advance_tournament_match
#     if series.is_tournament:
#         await advance_tournament_match(db, series.id)
#
# And in main.py lifespan(), alongside queue_cleanup_loop():
#
#     from tournaments import tournament_tick
#     task_t = asyncio.create_task(tournament_tick())
#     ...
#     task_t.cancel()
#
# And register the router:
#
#     from tournaments import router as tournaments_router
#     app.include_router(tournaments_router)


# ── the sign-up's region as stored (BAN-RECORD-1 FIX) ────────────────────────
# At the end of the module, so no line above it moves.
def _signup_region(region):
    """region_at_signup as the sign-up stores it (RULING-BAN-RECORD-R1 N3.2,
    RULING-BAN-RECORD-FX3). No refusal: ROUNDS_REGIONS is a filter in every
    place that reads it, so a code outside it is stored and skipped there as
    before. The characters the store refuses, NUL and a lone surrogate, are
    taken out by main's one helper; a region empty after that is None, and so
    is one longer than the column (String(16), migration 048), never cut."""
    from main import _ban_nul_and_lone_surrogates_out  # noqa: PLC0415 — file convention
    v = _ban_nul_and_lone_surrogates_out(region) if isinstance(region, str) else None
    if not v or len(v) > TournamentSignup.__table__.c.region_at_signup.type.length:
        return None
    return v


# ── the deadline sweep: a match whose stake cannot go back ───────────────────
# At the end of the module, so no line above it moves.
async def _resolve_overdue_match_or_leave(db: AsyncSession, m: TournamentMatch) -> None:
    """_resolve_overdue_match for the sweep's loop, which goes on with the next
    match when this one's stakes are refused (StakeRefundRefused: a bettor's
    balance does not cover the stake). Everything this match wrote is taken
    back by the savepoint, so it stays 'ready' with every bet open, and one
    line asks for an operator; the next tick tries again. Only that refusal
    ends here, every other error goes to the caller. The match's row lock was
    taken before the savepoint and stays until the caller's commit."""
    from main import StakeRefundRefused  # noqa: PLC0415 — file convention
    match_id, series_id = m.id, m.series_id
    try:
        async with db.begin_nested():
            await _resolve_overdue_match(db, m)
    except StakeRefundRefused:
        # Not the exception's own text: it names the account.
        print(f"[TOURNAMENT] match {match_id}: a bet on series {series_id} could not go back, "
              f"the match stays open; needs an operator")

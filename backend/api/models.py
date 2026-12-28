"""
SQLAlchemy ORM models for Competitive ROUNDS.
These map directly to the tables created by 001_schema.sql.
"""

import re
import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger, Boolean, CheckConstraint, Column, Date, DateTime, Double, FetchedValue, Float, ForeignKey, Index, Integer,
    SmallInteger, String, Text, UniqueConstraint, text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, deferred, relationship
# Its own statement: the shared import above is in the fingerprint of every
# route that reaches a model (learning #537), and only MailSendReceipt and
# InviteReceipt use it.
from sqlalchemy import LargeBinary


class Base(DeclarativeBase):
    pass


# Player also owns presence_seen_at TIMESTAMPTZ in SQL (migration 296), NOT
# declared below on purpose: /presence/ping writes it with a raw UPDATE and the
# leaderboards read it with raw SELECTs, nothing else -- so an api deployed
# ahead of the migration loses the online dots and nothing else. Never assign
# it through the ORM (an undeclared column is a silent no-op, learning #346);
# stamp it in SQL or not at all. (Kept outside the class body so the route
# manifest's Player fingerprint does not move for a comment.)
# Player also owns pc_trades_open BOOLEAN and pc_trades_generation INTEGER in
# SQL (migration 353, card trading), mapped below as a read surface only
# (build brief B3). Raw SQL stays their only writer and reader -- every trade
# statement and the settings route ask the trading schema probe first -- so
# never assign either through the ORM (learning #346) and never read either
# as a Player attribute (a test in test_pc_trades.py refuses both forms).
# The mapping is shaped so an api deployed ahead of 353 still answers as the
# build before it, as 353's header states: both columns are deferred, so
# select(Player), Session.get and Session.refresh leave them out; their
# defaults are 353's own (true, 0), held server-side, so an ORM insert of a
# player never names them; and Player's eager_defaults is off, so that
# insert never RETURNs them either (learning #674: a mapped column the ORM
# names fails its statement on a schema that lacks it). The deploy order is
# unchanged: 353 first, then the api on both boxes, two SHAs (learning
# #477). (Outside the class body, as the note above, so the route
# manifest's Player fingerprint does not move for a comment.)
class Player(Base):
    __tablename__ = "players"
    __mapper_args__ = {"eager_defaults": False}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    steam_id = Column(String(20), nullable=False, unique=True, index=True)
    display_name = Column(String(64), nullable=False)
    ranked_enabled = Column(Boolean, nullable=False, default=False)
    total_xp = Column(Integer, nullable=False, default=0)
    ranked_dc_count = Column(Integer, nullable=False, default=0)
    discord_id = Column(String(20), nullable=True, unique=True, index=True)
    # The unique @handle (user.name). Pre-migration-144 rows held DISPLAY
    # names here; the bot re-resolves and overwrites on startup.
    discord_username = Column(String(64), nullable=True)
    # July 22 (migration 144): the global/server display name, shown on the
    # leaderboard player detail, Search-Ranked beacon, and /mystats when
    # show_discord is true. v1.34.1 (migration 146): flipped to OPT-OUT —
    # default TRUE; a player hides via the Settings toggle.
    discord_display_name = Column(String(64), nullable=True)
    show_discord = Column(Boolean, nullable=False, default=True)
    # Migration 306: Same Cards preference for queue-matched rooms (1v1, and
    # the auto-queue 2v2 / 1v2 rooms, which have no host). A room gets the rule
    # only when EVERY member has this on; read at issuance, so a change while
    # queued applies to the next room. Written by the pref-same-cards endpoint
    # (verified session required).
    pref_same_cards = Column(Boolean, nullable=False, default=False)
    # Spectator opt-out (migration 194). TRUE = this player's live games may
    # be listed/spectated. Grant + heartbeat both recheck it (design §6.7).
    allow_spectators = Column(Boolean, nullable=False, default=True)
    deleted_at = Column(DateTime(timezone=True), nullable=True)
    gold_earned = Column(Integer, nullable=False, default=0)
    team_gold_earned = Column(Integer, nullable=False, default=0)
    team_xp_earned = Column(Integer, nullable=False, default=0)
    gold_spent = Column(Integer, nullable=False, default=0)
    # Hide-gold utility (migration 098): when true, the leaderboard masks this
    # player's gold from everyone. Unlocked by purchasing sku 'util_hide_gold',
    # toggled via /hide-gold. The player still sees their own real balance.
    hide_gold = Column(Boolean, nullable=False, default=False)
    # Player Cards (migration 308). Opt-OUT model: a player is in the card
    # pool unless pc_opted_out_at is set. The two flags gate the Discord
    # surfaces; pc_settings_revision is the compare-and-set counter every
    # settings write carries; pc_shards is the closed discard currency.
    pc_opted_out_at = Column(DateTime(timezone=True), nullable=True)
    pc_collection_public = Column(Boolean, nullable=False, default=True)
    pc_announce = Column(Boolean, nullable=False, default=True)
    pc_settings_revision = Column(Integer, nullable=False, default=0)
    pc_shards = Column(Integer, nullable=False, default=0)
    pc_trades_open = deferred(Column(Boolean, nullable=False, server_default=text("true")))
    pc_trades_generation = deferred(Column(Integer, nullable=False, server_default=text("0")))
    # Appear-offline privacy toggle (migration 126): when true, the player is
    # excluded from the Home tab's online / recently-online lists. The
    # anonymous online COUNT still includes them (it carries no identity).
    appear_offline = Column(Boolean, nullable=False, default=False)
    # Who may mail this player (migration 297, Sept 6 item b): 'everyone'
    # (default), 'played' (the pair shares a recorded participant set -- B-13)
    # or 'nobody'. Read by the mail fan-out's delivery CASE in SQL, written by
    # PUT /api/v1/mail/settings in SQL; declared so the ORM and the schema
    # agree (an undeclared column is a silent no-op on assignment, #346).
    mail_from = Column(Text, nullable=False, default="everyone")
    # Whether a delivered mail is also DMed on Discord (migration 330,
    # item 5). Read by the relay fan-out in SQL and written by
    # PUT /api/v1/mail/settings and the bot's /mail relay; declared so an
    # ORM assignment is not a silent no-op (#346), as mail_from is above.
    #
    # `server_default` is LOAD-BEARING and is not the same thing as "no
    # default". An unset column that declares neither a Python default nor a
    # server_default is not omitted from the INSERT -- SQLAlchemy sends it
    # explicitly as NULL, so PostgreSQL never applies its own DEFAULT and the
    # NOT NULL constraint refuses the row. `get_or_create_player()` does not
    # set this field, so every first contact from a new Steam ID would fail at
    # `db.flush()`. `server_default=FetchedValue()` is what tells the ORM the
    # database supplies the value: the column is then left out of the INSERT
    # and read back afterwards.
    #
    # The earlier comment here cited `ranked_enabled` as the pattern. That was
    # wrong in a way worth naming: `ranked_enabled` carries `default=False`, a
    # PYTHON default, so it was never an example of leaving the value to SQL.
    # The hard rule it was reaching for -- the SQL default is the one that
    # wins -- is real, and `FetchedValue` is how you actually get it.
    mail_discord_relay = Column(Boolean, nullable=False,
                                server_default=FetchedValue())
    # Lifetime gun accuracy + block success counters (migration 038).
    # Accumulated from each accepted 1v1 report, both seats (the reporter alone before 479).
    bullets_fired = Column(BigInteger, nullable=False, default=0)
    bullets_hit = Column(BigInteger, nullable=False, default=0)
    blocks_activated = Column(BigInteger, nullable=False, default=0)
    blocks_successful = Column(BigInteger, nullable=False, default=0)
    # Lifetime input-rate counters (migration 102, v1.29 Compare tab).
    # Accumulated from the reporter's per-match local_keys_pressed /
    # local_active_seconds: the reporter's seat only.
    keys_pressed_total = Column(BigInteger, nullable=False, default=0)
    active_seconds_total = Column(Double, nullable=False, default=0)
    # Win-streak achievement counters (migration 112, v1.30 item 2). Updated on
    # every valid match submit; both start counting from the 112 deploy.
    consecutive_sweeps = Column(Integer, nullable=False, default=0)
    casual_win_streak = Column(Integer, nullable=False, default=0)
    # Aug 6 item 1 (migration 191) — career records for the mini-leaderboards.
    # Updated for BOTH seats at 1v1 submit via GREATEST(); the single-hit and
    # health records only advance when the seat's build QUALIFIED that match
    # (<= 5 cards, no growth-damage card) so the boards stay meaningful.
    # NULL = never recorded (#257), not zero.
    record_max_single_hit = Column(Integer, nullable=True)
    record_max_health = Column(Integer, nullable=True)
    record_bounce_kill = Column(Integer, nullable=True)
    # Casual rage-quit tracking (Aug 6 item 1): mid-game leaves in CASUAL
    # matches, reported by the surviving client. Denominator = casual matches
    # played (counted from the matches table at query time).
    casual_dc_count = Column(Integer, nullable=False, default=0)
    active_title_id = Column(BigInteger, ForeignKey("shop_items.id", ondelete="SET NULL"), nullable=True)
    active_trail_id = Column(BigInteger, ForeignKey("shop_items.id", ondelete="SET NULL"), nullable=True)
    active_color_id = Column(BigInteger, ForeignKey("shop_items.id", ondelete="SET NULL"), nullable=True)
    # Player BODY color (kind=player_color), overrides the default team-based
    # orange/blue. Single-equip; sync via Photon cr_pbody_color custom prop.
    active_player_color_id = Column(BigInteger, ForeignKey("shop_items.id", ondelete="SET NULL"), nullable=True)
    # Cursor color (kind=cursor_color, migration 098): recolors the in-menu mouse
    # cursor. Single-equip, local-only render. preview_color drives the tint.
    active_cursor_color_id = Column(BigInteger, ForeignKey("shop_items.id", ondelete="SET NULL"), nullable=True)
    # Player effect (kind=player_effect, migration 098): in-match particle aura on
    # the body. Single-equip; cross-visible via Photon cr_effect_sku.
    active_player_effect_id = Column(BigInteger, ForeignKey("shop_items.id", ondelete="SET NULL"), nullable=True)
    # kind='color' items are multi-equip (v1.23+): player cycles between equipped colors
    # with Left Shift in-game. active_color_id above is the single-value legacy column,
    # kept for backward compat — reflects active_color_ids[0] when populated.
    active_color_ids = Column(ARRAY(BigInteger), nullable=False, default=list)
    # kind='nametag' items are stackable, unlike the single-active cosmetics above.
    nametag_style_ids = Column(ARRAY(BigInteger), nullable=False, default=list)
    first_seen = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    last_seen = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    # Set by _mark_mod_seen on the first call from a mod-only endpoint.
    # NULL = passive opponent record (auto-created via get_or_create_player
    # when their match was reported by someone else).
    mod_seen_at = Column(DateTime(timezone=True), nullable=True)
    # Most recently observed mod version (X-Mod-Version request header,
    # stamped by _mark_mod_seen on mod-only endpoints). Used by the
    # leaderboard player-detail view so testers can tell at a glance
    # whether a player is running a build that has a given fix.
    mod_version = Column(String(16), nullable=True)
    # Monotonic steam-auth arming (security A4): stamped once at the account's
    # first VERIFIED steam session mint, never cleared. While set, session
    # enforcement cannot be bypassed by claiming an old X-Mod-Version.
    # steam_sessions rows are pruned ~1 day after expiry, so this column is
    # the durable record. Migration 151.
    steam_auth_seen_at = Column(DateTime(timezone=True), nullable=True)

    glicko = relationship("GlickoRating", back_populates="player", uselist=False)
    rating_history = relationship("RatingHistory", back_populates="player")


class GlickoRating(Base):
    __tablename__ = "glicko_ratings"

    player_id = Column(UUID(as_uuid=True), ForeignKey("players.id", ondelete="CASCADE"), primary_key=True)
    rating = Column(Double, nullable=False, default=1500.0)
    rating_deviation = Column(Double, nullable=False, default=350.0)
    volatility = Column(Double, nullable=False, default=0.06)
    peak_rating = Column(Double, nullable=True)
    games_in_period = Column(Integer, nullable=False, default=0)
    last_calculated = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    player = relationship("Player", back_populates="glicko")


class RatingHistory(Base):
    __tablename__ = "rating_history"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    player_id = Column(UUID(as_uuid=True), ForeignKey("players.id", ondelete="CASCADE"), nullable=False)
    rating = Column(Double, nullable=False)
    rating_deviation = Column(Double, nullable=False)
    volatility = Column(Double, nullable=False)
    period_end = Column(DateTime(timezone=True), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    # NOT DECLARED HERE ON PURPOSE: rating_history.series_id (migration 299,
    # Sept 6 item c). It exists in the DB and is written ONLY by the raw,
    # savepointed UPDATE in the series-completion path (_RATING_HISTORY_LINK_SQL)
    # and read ONLY by the session report's identity join (_REPORT_RATING_SQL).
    # Declaring it would put the column on every INSERT this model emits, and
    # the pinned-SHA deploy cannot run a migration before the api it ships with
    # (#477): a rating_history INSERT failing on a missing column would take
    # the whole Glicko commit down with it. Left unmapped, a pre-299 box skips
    # the link and keeps the rating update. The same trap note as
    # RankedSeries.last_activity_at applies: `row.series_id = x` on an
    # instance is a silent no-op (#346) — never assign it through the ORM.
    # rating_history.reversed_at (migration 493, REVERSALS 6) is left out for
    # the same reason: the 1v1 reversal writes it, the graph's window reads it.

    player = relationship("Player", back_populates="rating_history")

    __table_args__ = (
        Index("idx_rating_history_player", "player_id", period_end.desc()),
    )


class Match(Base):
    __tablename__ = "matches"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    player1_id = Column(UUID(as_uuid=True), ForeignKey("players.id"), nullable=False)
    player2_id = Column(UUID(as_uuid=True), ForeignKey("players.id"), nullable=False)
    p1_rounds_won = Column(SmallInteger, nullable=False)
    p2_rounds_won = Column(SmallInteger, nullable=False)
    p1_points_total = Column(SmallInteger, nullable=False, default=0)
    p2_points_total = Column(SmallInteger, nullable=False, default=0)
    p1_game_points = Column(SmallInteger, nullable=True)
    p2_game_points = Column(SmallInteger, nullable=True)
    winner_id = Column(UUID(as_uuid=True), ForeignKey("players.id"), nullable=True)
    match_duration = Column(Integer, nullable=True)
    photon_room_id = Column(String(64), nullable=True)
    game_version = Column(String(32), nullable=True)
    region = Column(String(8), nullable=True)
    hmac_signature = Column(String(128), nullable=True)
    reported_by = Column(UUID(as_uuid=True), ForeignKey("players.id"), nullable=True)
    is_ranked = Column(Boolean, nullable=False, default=False)
    series_id = Column(UUID(as_uuid=True), ForeignKey("ranked_series.id"), nullable=True)
    # Sept 6 batch (Group 4 item c, migration 298): reporter-minted opaque
    # room-occupancy id — one UUID v4 per room the reporting seat sat in, the
    # same value on every game of that sitting. Groups a casual sitting into
    # one session report with NO room identifier leaving the server (#463).
    # NULL on every pre-298 row and on rows filed by clients that predate the
    # field; such games are served as one-game reports (#257). Outside the
    # frozen 7-field HMAC canonical. DECLARED here because the report path
    # assigns it on the ORM insert (#346: an undeclared column is a no-op).
    session_uuid = Column(UUID(as_uuid=True), nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=True)

    # XP earned per player
    p1_xp_gained = Column(Integer, default=0)
    p2_xp_gained = Column(Integer, default=0)
    ended_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    # Anti-cheat (v1.21.0). duration_seconds replaces match_duration as the canonical name in
    # new code; the older column is preserved so historical rows aren't disturbed.
    duration_seconds = Column(Integer, nullable=True)
    local_bullets_fired = Column(Integer, nullable=True)
    local_blocks_raised = Column(Integer, nullable=True)
    # Reporter's per-match input-rate metrics (migration 102, v1.29).
    local_keys_pressed = Column(Integer, nullable=True)
    local_active_seconds = Column(Double, nullable=True)
    # #50 macro detector (migration 106): 1s windows with superhuman key rates.
    local_macro_suspect_seconds = Column(Integer, nullable=True)
    # Per-second evidence behind the aggregate macro flag (migration 148).
    # These remain reporter-side advisory telemetry, like the existing count.
    local_macro_peak_kps = Column(SmallInteger, nullable=True)
    local_macro_peak_cps = Column(SmallInteger, nullable=True)
    local_macro_peak_eps = Column(SmallInteger, nullable=True)
    local_macro_timeline = Column(String(1024), nullable=True)
    invalidated_at = Column(DateTime(timezone=True), nullable=True)
    invalidation_reason = Column(String(64), nullable=True)
    p1_fps_avg = Column(SmallInteger, nullable=True)
    p2_fps_avg = Column(SmallInteger, nullable=True)
    # Per-game combat stats, BOTH sides (migration 111, v1.30 item 4). Reporter
    # side comes from their own counters; the other side from the opponent's
    # cr_gstats Photon prop snapshot. Mapped to p1/p2 at submit (FPS pattern).
    p1_bullets_fired = Column(Integer, nullable=True)
    p1_bullets_hit = Column(Integer, nullable=True)
    p1_blocks_activated = Column(Integer, nullable=True)
    p1_blocks_successful = Column(Integer, nullable=True)
    p1_keys_pressed = Column(Integer, nullable=True)
    p1_active_seconds = Column(Double, nullable=True)
    p2_bullets_fired = Column(Integer, nullable=True)
    p2_bullets_hit = Column(Integer, nullable=True)
    p2_blocks_activated = Column(Integer, nullable=True)
    p2_blocks_successful = Column(Integer, nullable=True)
    p2_keys_pressed = Column(Integer, nullable=True)
    p2_active_seconds = Column(Double, nullable=True)
    # What the OTHER player's game counted about this side's player (migration
    # 449, seen_play.py). Only the side that did not report has values; NULL =
    # nobody counted, never 0. `about` = the block count can hold blocks the
    # player did not press. Read by the session report and by nothing else.
    p1_seen_bullets_fired = Column(Integer, nullable=True)
    p1_seen_bullets_hit = Column(Integer, nullable=True)
    p1_seen_blocks_activated = Column(Integer, nullable=True)
    p1_seen_blocks_successful = Column(Integer, nullable=True)
    p1_seen_blocks_about = Column(Boolean, nullable=True)
    p2_seen_bullets_fired = Column(Integer, nullable=True)
    p2_seen_bullets_hit = Column(Integer, nullable=True)
    p2_seen_blocks_activated = Column(Integer, nullable=True)
    p2_seen_blocks_successful = Column(Integer, nullable=True)
    p2_seen_blocks_about = Column(Boolean, nullable=True)
    # Successful blocks counted by the client's stricter rule (migration
    # 520, strict_blocks.py), beside p1_/p2_blocks_successful and never in
    # their place. NULL = nobody counted this way, never 0. No reader yet.
    p1_blocks_strict = Column(Integer, nullable=True)
    p2_blocks_strict = Column(Integer, nullable=True)
    # The presses that count is counted against (same migration), another count
    # than p1_/p2_blocks_activated. The side that did not report is NULL unless
    # that player's game published its number.
    p1_blocks_strict_presses = Column(Integer, nullable=True)
    p2_blocks_strict_presses = Column(Integer, nullable=True)
    # Cumulative scoring timeline "p1Total:p2Total,..." (total = rounds*2+points)
    # in match-row p1/p2 orientation — drives the history score-hover graph.
    point_timeline = Column(String(512), nullable=True)
    # Analysis-era filter (migration 136): the reporter client's X-Mod-Version
    # at submit time. Cannot be backfilled — required to slice per-match
    # hit/block stats by counting-semantics era after the July 21 fix.
    reporter_mod_version = Column(String(16), nullable=True)
    # FPS/lag telemetry (migration 136, advisory anti-cheat). Reporter side
    # from their own counters; opponent side from the extended cr_gstats
    # Photon prop. Asymmetries: ping + freeze_total_sec exist only for the
    # reporter side; hb_gap is the OTHER seat's observation of this side's
    # heartbeat. All NULL on old-client reports and pre-migration rows.
    p1_fps_timeline = Column(String(512), nullable=True)
    p2_fps_timeline = Column(String(512), nullable=True)
    p1_freeze_count = Column(SmallInteger, nullable=True)
    p2_freeze_count = Column(SmallInteger, nullable=True)
    p1_freeze_focused_count = Column(SmallInteger, nullable=True)
    p2_freeze_focused_count = Column(SmallInteger, nullable=True)
    p1_freeze_total_sec = Column(Float, nullable=True)
    p2_freeze_total_sec = Column(Float, nullable=True)
    p1_recv_gap_count = Column(SmallInteger, nullable=True)
    p2_recv_gap_count = Column(SmallInteger, nullable=True)
    # Longest single socket-silence gap in ms (reporter side only — cr_gstats
    # carries no opponent max). Integer, NOT SmallInteger: a 45s NIC cut is
    # 45000 ms, over SMALLINT's 32767 max.
    p1_recv_gap_max_ms = Column(Integer, nullable=True)
    p2_recv_gap_max_ms = Column(Integer, nullable=True)
    # July 22 item 3 — per-side latency timelines (comma ints, 3s cadence).
    p1_ping_timeline = Column(String(512), nullable=True)
    p2_ping_timeline = Column(String(512), nullable=True)
    p1_hb_gap_count = Column(SmallInteger, nullable=True)
    p2_hb_gap_count = Column(SmallInteger, nullable=True)
    p1_ping_avg = Column(SmallInteger, nullable=True)
    p2_ping_avg = Column(SmallInteger, nullable=True)
    p1_ping_max = Column(SmallInteger, nullable=True)
    p2_ping_max = Column(SmallInteger, nullable=True)
    # July 22 (migration 141) — cumulative hit/block timelines, 3s cadence:
    # hit = "fired:hit,...", block = "dmgTaken:blocksSucc,...". point_times =
    # seconds-since-start per point_timeline entry (no p1/p2 orientation).
    p1_hit_timeline = Column(String(1024), nullable=True)
    p2_hit_timeline = Column(String(1024), nullable=True)
    p1_block_timeline = Column(String(1024), nullable=True)
    p2_block_timeline = Column(String(1024), nullable=True)
    point_times = Column(String(512), nullable=True)
    # Aug 6 items 1+4 (migration 191) — expanded combat telemetry. NULLable by
    # design (#257): pre-telemetry matches must read as "not recorded", never
    # as zero, and every average divides by rows that CARRY the column.
    # Orientation follows the p1/p2 convention of the surrounding columns
    # (reporter's local_* mapped by seat at submit).
    p1_damage_dealt = Column(Integer, nullable=True)
    p2_damage_dealt = Column(Integer, nullable=True)
    p1_max_single_hit = Column(Integer, nullable=True)
    p2_max_single_hit = Column(Integer, nullable=True)
    p1_max_health = Column(Integer, nullable=True)
    p2_max_health = Column(Integer, nullable=True)
    p1_best_bounce_kill = Column(Integer, nullable=True)
    p2_best_bounce_kill = Column(Integer, nullable=True)
    p1_damage_timeline = Column(String(1024), nullable=True)
    p2_damage_timeline = Column(String(1024), nullable=True)
    p1_deaths = Column(SmallInteger, nullable=True)
    p2_deaths = Column(SmallInteger, nullable=True)
    p1_deaths_boundary = Column(SmallInteger, nullable=True)
    p2_deaths_boundary = Column(SmallInteger, nullable=True)
    p1_deaths_own_bullet = Column(SmallInteger, nullable=True)
    p2_deaths_own_bullet = Column(SmallInteger, nullable=True)
    # Aug 12 item 1 (migration 216) — each side's END-OF-GAME BUILD: the 21
    # hold-Tab stats as one validated numeric string (format documented at
    # schemas.PlayerMatchData.end_stats). NULL = not recorded, never a build of
    # zeroes (#257). Same p1/p2 orientation as every column above.
    #
    # DEPLOY ORDER: declaring these here puts them in SQLAlchemy's INSERT for
    # every 1v1 match, so migration 216 MUST be applied before this code is
    # live or every match report fails. Declaring them is nonetheless the
    # correct call — an ORM assignment to an UNDECLARED column is a silent
    # no-op that emits no SQL and raises nothing (#346).
    p1_end_stats = Column(Text, nullable=True)
    p2_end_stats = Column(Text, nullable=True)

    # Release A W1: reporter-only network telemetry. Each report populates
    # exactly the authenticated reporter's p1/p2 seat; the other seat remains
    # NULL because this request contains no authenticated peer evidence. All
    # columns are nullable with no defaults so old reports remain
    # distinguishable from observed zeroes. Nothing here is public response
    # data or part of a match HMAC canonical.
    p1_net_writes = Column(Integer, nullable=True)
    p1_net_unchanged = Column(Integer, nullable=True)
    p1_net_move_raise_attempted = Column(Integer, nullable=True)
    p1_net_move_raise_accepted = Column(Integer, nullable=True)
    p1_net_resent_reliable = Column(Integer, nullable=True)
    p1_net_discarded = Column(Integer, nullable=True)
    p1_net_crc_loss = Column(Integer, nullable=True)
    p1_net_queued_out_max = Column(Integer, nullable=True)
    p1_net_queued_in_max = Column(Integer, nullable=True)
    p1_net_fragment_cmds = Column(Integer, nullable=True)
    p1_net_view_update_faults = Column(Integer, nullable=True)
    p1_net_hitch50 = Column(Integer, nullable=True)
    p1_net_hitch200 = Column(Integer, nullable=True)
    p1_net_worst_frame_ms = Column(Integer, nullable=True)
    p1_obs_gap300 = Column(Integer, nullable=True)
    p1_obs_gap750 = Column(Integer, nullable=True)
    p1_obs_gap1500 = Column(Integer, nullable=True)
    p1_obs_max_gap_ms = Column(Integer, nullable=True)
    p1_obs_excess150 = Column(Integer, nullable=True)
    p1_obs_max_excess_ms = Column(Integer, nullable=True)
    p1_obs_payload_equal_gaps = Column(Integer, nullable=True)
    p1_obs_receiver_frame_gaps = Column(Integer, nullable=True)
    p1_obs_phoenix_intervals = Column(Integer, nullable=True)
    p1_obs_batches = Column(Integer, nullable=True)
    p1_net_worst_frame_tags = Column(String(48), nullable=True)
    p2_net_writes = Column(Integer, nullable=True)
    p2_net_unchanged = Column(Integer, nullable=True)
    p2_net_move_raise_attempted = Column(Integer, nullable=True)
    p2_net_move_raise_accepted = Column(Integer, nullable=True)
    p2_net_resent_reliable = Column(Integer, nullable=True)
    p2_net_discarded = Column(Integer, nullable=True)
    p2_net_crc_loss = Column(Integer, nullable=True)
    p2_net_queued_out_max = Column(Integer, nullable=True)
    p2_net_queued_in_max = Column(Integer, nullable=True)
    p2_net_fragment_cmds = Column(Integer, nullable=True)
    p2_net_view_update_faults = Column(Integer, nullable=True)
    p2_net_hitch50 = Column(Integer, nullable=True)
    p2_net_hitch200 = Column(Integer, nullable=True)
    p2_net_worst_frame_ms = Column(Integer, nullable=True)
    p2_obs_gap300 = Column(Integer, nullable=True)
    p2_obs_gap750 = Column(Integer, nullable=True)
    p2_obs_gap1500 = Column(Integer, nullable=True)
    p2_obs_max_gap_ms = Column(Integer, nullable=True)
    p2_obs_excess150 = Column(Integer, nullable=True)
    p2_obs_max_excess_ms = Column(Integer, nullable=True)
    p2_obs_payload_equal_gaps = Column(Integer, nullable=True)
    p2_obs_receiver_frame_gaps = Column(Integer, nullable=True)
    p2_obs_phoenix_intervals = Column(Integer, nullable=True)
    p2_obs_batches = Column(Integer, nullable=True)
    p2_net_worst_frame_tags = Column(String(48), nullable=True)

    player1 = relationship("Player", foreign_keys=[player1_id])
    player2 = relationship("Player", foreign_keys=[player2_id])
    winner = relationship("Player", foreign_keys=[winner_id])
    cards = relationship("MatchCard", back_populates="match", cascade="all, delete-orphan")
    series = relationship("RankedSeries", back_populates="matches")

    __table_args__ = (
        UniqueConstraint("photon_room_id", "player1_id", "player2_id", name="unique_match"),
        Index("idx_matches_player1", "player1_id", ended_at.desc()),
        Index("idx_matches_player2", "player2_id", ended_at.desc()),
        Index("idx_matches_ended", ended_at.desc()),
        # Admin evidence report order indexes (migration 377): each ends in
        # the `id` its ordering breaks ties on, so a report read is an
        # index-ordered scan under its LIMIT with no sort in between.
        Index("idx_matches_pair", "player1_id", "player2_id",
              ended_at.desc(), id.desc()),
        Index("idx_matches_p1_order", "player1_id", ended_at.desc(), id.desc()),
        Index("idx_matches_p2_order", "player2_id", ended_at.desc(), id.desc()),
        Index("idx_matches_series", "series_id", "ended_at", "id",
              postgresql_where=series_id.isnot(None)),
        # The ranked games that carry no series (migration 489): it answers
        # "is there any such game?" for the 1v1 board's statements.
        Index("idx_matches_ranked_no_series", "id",
              postgresql_where=text("is_ranked AND series_id IS NULL")),
        # Migration 377 also creates the statistics object stx_matches_pair
        # (kind mcv, on player1_id and player2_id). SQLAlchemy has no
        # construct for a statistics object, so it is named here only.
    )


class RankedSeries(Base):
    __tablename__ = "ranked_series"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    player1_id = Column(UUID(as_uuid=True), ForeignKey("players.id"), nullable=False)
    player2_id = Column(UUID(as_uuid=True), ForeignKey("players.id"), nullable=False)
    p1_series_wins = Column(SmallInteger, nullable=False, default=0)
    p2_series_wins = Column(SmallInteger, nullable=False, default=0)
    status = Column(String(16), nullable=False, default="active")
    winner_id = Column(UUID(as_uuid=True), ForeignKey("players.id"), nullable=True)
    p1_rating_change = Column(Double, nullable=True)
    p2_rating_change = Column(Double, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    completed_at = Column(DateTime(timezone=True), nullable=True)
    invalidated_at = Column(DateTime(timezone=True), nullable=True)
    invalidation_reason = Column(String(64), nullable=True)
    # v1.22 — live point counts for game 1 of the series (zeros after first match completes,
    # since this only matters for the bet-cutoff window). Bets reject when sum >= 2.
    live_p1_points = Column(Integer, nullable=False, default=0)
    live_p2_points = Column(Integer, nullable=False, default=0)
    # Tournament linkage. Set when start_tournament creates the series row
    # for a bracket match. The DB schema has had these columns since the
    # tournament feature shipped, but the model was never updated to
    # declare them — every start_tournament call errored with "'tournament_id'
    # is an invalid keyword argument for RankedSeries", silently stranding
    # tournaments in status='locked' (caught by Sid's testing 2026-04-30).
    tournament_id = Column(UUID(as_uuid=True), ForeignKey("tournaments.id", ondelete="SET NULL"), nullable=True)
    is_tournament = Column(Boolean, nullable=False, default=False)
    # Private rooms (set by /series/preflight when room name doesn't start
    # with "ranked_") — bets are locked, not surfaced on Live Ranked Games.
    is_private = Column(Boolean, nullable=False, default=False)
    # Migration 306: the frozen room rules {"ff": bool, "sc": bool} this series
    # was issued with (NULL = issued before the release; "unknown"). Declared so
    # the issuance mint sites can assign it through the ORM — an assignment to
    # an undeclared column is a silent no-op (#346).
    rules = Column(JSONB, nullable=True)
    # NOT DECLARED HERE ON PURPOSE: ranked_series.last_activity_at (migration
    # 215, bug 199). It exists in the DB and is read by the liveness predicates
    # in GET /series/active and POST /bets, but it is written ONLY through raw
    # `UPDATE ranked_series SET last_activity_at = NOW()` statements.
    #
    # Two reasons. (1) Declaring it would add the column to every
    # `select(RankedSeries)` column list, so an API deployed ahead of migration
    # 215 would ALSO 500 on match report, report-dc and admin reversal. Note
    # what this does NOT buy: the column is already read AND written in raw SQL
    # at six sites, so a pre-migration API 500s on /series/active, /bets,
    # live-points, /series/preflight (resume branch) and BOTH queue both_ready
    # branches regardless — and because the queue stamps sit before their
    # commits, room issuance rolls back with them, i.e. no ranked match can be
    # formed at all. Leaving it unmapped narrows the blast radius; it does not
    # make the deploy order optional. See the DEPLOY ORDER note in
    # backend/sql/215_series_last_activity.sql. (2) Nothing else needs it in
    # Python.
    #
    # THE TRAP THIS NOTE EXISTS TO CLOSE: because Base is a plain
    # DeclarativeBase with no __slots__, `series.last_activity_at = x` on an
    # instance is NOT an error — it lands in __dict__, emits no UPDATE, and
    # raises nothing. The first version of the bug-199 fix did exactly that at
    # three sites and was silently inert; only cold review caught it. If you
    # need to stamp it, use raw SQL. (Compare the tournament_id note above:
    # that one at least failed loudly, as a constructor kwarg.)
    #
    # Not declared either: sat_down_rooms (487), raw SQL in
    # _publish_pair_sitting and _pair_sitting_ended_by_ban.

    player1 = relationship("Player", foreign_keys=[player1_id])
    player2 = relationship("Player", foreign_keys=[player2_id])
    series_winner = relationship("Player", foreign_keys=[winner_id])
    matches = relationship("Match", back_populates="series", order_by="Match.ended_at")


class MatchCard(Base):
    __tablename__ = "match_cards"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    match_id = Column(UUID(as_uuid=True), ForeignKey("matches.id", ondelete="CASCADE"), nullable=False)
    player_id = Column(UUID(as_uuid=True), ForeignKey("players.id"), nullable=False)
    card_name = Column(String(64), nullable=False)
    card_rarity = Column(String(16), nullable=True)
    pick_order = Column(SmallInteger, nullable=False)
    round_number = Column(SmallInteger, nullable=False)

    match = relationship("Match", back_populates="cards")


class CardOffer(Base):
    __tablename__ = "card_offers"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    match_id = Column(UUID(as_uuid=True), ForeignKey("matches.id", ondelete="CASCADE"), nullable=False)
    player_id = Column(UUID(as_uuid=True), ForeignKey("players.id", ondelete="CASCADE"), nullable=False)
    round_number = Column(Integer, nullable=False)
    card_name = Column(String(64), nullable=False)
    was_picked = Column(Boolean, nullable=False, default=False)


class GoldTransaction(Base):
    __tablename__ = "gold_transactions"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    player_id = Column(UUID(as_uuid=True), ForeignKey("players.id", ondelete="CASCADE"), nullable=False)
    amount = Column(Integer, nullable=False)
    reason = Column(String(64), nullable=False)
    reference_id = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class ShopItem(Base):
    __tablename__ = "shop_items"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    sku = Column(String(64), unique=True, nullable=False)
    kind = Column(String(16), nullable=False)
    name = Column(String(128), nullable=False)
    description = Column(String(256), nullable=True)
    price = Column(Integer, nullable=False)
    rarity = Column(String(16), nullable=False, default="common")
    rotation_pool = Column(String(32), nullable=True)
    preview_color = Column(String(16), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    # Artist controls (v1.30, migration 109): community-made cosmetics carry
    # their creator's steam id; the artist can then set price/stock, gift
    # copies, and block buyers via the /artist endpoints. NULL = house item.
    artist_steam_id = Column(String(20), nullable=True)
    # Max copies in circulation (purchases + gifts). NULL = unlimited.
    stock_limit = Column(Integer, nullable=True)
    # When the item actually became buyable (stamped on the first stock open
    # from the born-out-of-stock -1 state; migration 131). NULL = never
    # gated — readers COALESCE to created_at.
    released_at = Column(DateTime(timezone=True), nullable=True)
    # Community art stays unavailable until its PNG and append-only client
    # catalog entry have shipped. House/existing items default ready.
    catalog_ready = Column(Boolean, nullable=False, default=True)
    # Migration 397: the first client version that can equip or render this
    # item; NULL = any admitted client. Honoured by /shop/items, /shop/newest,
    # /shop/purchase and /artist/gift through main._client_meets_item_floor.
    min_client_version = Column(String(16), nullable=True)


class PlayerItem(Base):
    __tablename__ = "player_items"

    player_id = Column(UUID(as_uuid=True), ForeignKey("players.id", ondelete="CASCADE"), primary_key=True)
    item_id = Column(BigInteger, ForeignKey("shop_items.id", ondelete="CASCADE"), primary_key=True)
    purchased_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    purchase_price = Column(Integer, nullable=False)

    # How many copies of an item are sold: the key begins with the player (migration 497).
    __table_args__ = (Index("idx_player_items_item", "item_id"),)


class Bet(Base):
    __tablename__ = "bets"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    player_id = Column(UUID(as_uuid=True), ForeignKey("players.id", ondelete="CASCADE"), nullable=False)
    series_id = Column(UUID(as_uuid=True), ForeignKey("ranked_series.id", ondelete="CASCADE"), nullable=False)
    bet_on_player_id = Column(UUID(as_uuid=True), ForeignKey("players.id"), nullable=False)
    amount = Column(Integer, nullable=False)
    odds_multiplier = Column(Double, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    settled_at = Column(DateTime(timezone=True), nullable=True)
    payout = Column(Integer, nullable=True)
    # 'won' | 'lost' | 'refunded' — stamped by the settling code path
    # (migration 180). The settlement's cause; the ledger prefers it over any
    # payout arithmetic (Codex v1.36 find 16). It changes once at most: when the
    # series is taken back, 'won' and 'lost' become 'refunded' as the stake goes
    # back (main._return_settled_stakes, REVERSALS 1).
    settlement_kind = Column(String(10), nullable=True)

    __table_args__ = (UniqueConstraint("player_id", "series_id", name="uq_bet_player_series"),)


class RankRoleColor(Base):
    """Discord rank-role colors, synced by the bot (migration 102, v1.29).
    Keyed by the CLEAN tier name ("Master V", not "Master V 2270-2329").
    Drives rank display colors in the leaderboard + the 'Current Rank' title;
    hardcoded fallback palette applies while a name is missing here."""
    __tablename__ = "rank_role_colors"

    name = Column(String(48), primary_key=True)
    color_hex = Column(String(16), nullable=False)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class BoosterGrant(Base):
    """Monthly Discord-booster gold grants (migration 102, v1.29). One row per
    booster per calendar month — the unique constraint is the idempotency key,
    so the bot's daily sweep can re-post the same grant without double-paying."""
    __tablename__ = "booster_grants"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    discord_id = Column(String(20), nullable=False)
    player_id = Column(UUID(as_uuid=True), ForeignKey("players.id", ondelete="CASCADE"), nullable=False)
    month = Column(String(7), nullable=False)  # "2026-07"
    amount = Column(Integer, nullable=False)
    granted_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    __table_args__ = (UniqueConstraint("discord_id", "month", name="uq_booster_grant_month"),)


class RankedQueue(Base):
    __tablename__ = "ranked_queue"

    player_id = Column(UUID(as_uuid=True), ForeignKey("players.id", ondelete="CASCADE"), primary_key=True)
    steam_id = Column(String(20), nullable=False)
    display_name = Column(String(64), nullable=False)
    rating = Column(Double, nullable=False, default=1500)
    rating_deviation = Column(Double, nullable=False, default=350)
    region = Column(String(8), nullable=True)
    # Aug 15 item 5: Photon best-region cache ("home") from 1.38.7+ clients;
    # NULL from older ones. DEPLOY ORDER: migration 222 must apply BEFORE the
    # API deploy that ships this line — the queue-join pg_insert and the
    # poll/ready SELECTs reference the column, so an unmigrated DB 500s every
    # /queue/join (#346's writer-enumeration rule: writers = queue_join
    # upsert; readers = queue poll + ready region picks).
    home_region = Column(String(8), nullable=True)
    ranked_only = Column(Boolean, nullable=False, default=False)
    status = Column(String(16), nullable=False, default="searching")
    matched_with = Column(UUID(as_uuid=True), ForeignKey("players.id"), nullable=True)
    room_name = Column(String(64), nullable=True)
    room_region = Column(String(8), nullable=True)
    ready = Column(Boolean, nullable=False, default=False)
    joined_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    matched_at = Column(DateTime(timezone=True), nullable=True)
    last_polled = Column(DateTime(timezone=True), nullable=True, default=lambda: datetime.now(timezone.utc))
    # Migration 306 (room rules): the version THIS seat's own last authenticated
    # poll advertised, and the frozen {ff, sc} record stamped at issuance next
    # to room_name. Writers: queue_poll / queue_ready (mod_version),
    # _queue_stamp_room_reciprocal (rules). Readers: the same two endpoints.
    mod_version = Column(String(16), nullable=True)
    rules = Column(JSONB, nullable=True)


class QueueBlock(Base):
    __tablename__ = "queue_blocks"

    blocker_id = Column(UUID(as_uuid=True), ForeignKey("players.id", ondelete="CASCADE"), primary_key=True)
    blocked_id = Column(UUID(as_uuid=True), ForeignKey("players.id", ondelete="CASCADE"), primary_key=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)


class PlayerBlock(Base):
    __tablename__ = "player_blocks"

    blocker_id = Column(UUID(as_uuid=True), ForeignKey("players.id", ondelete="CASCADE"), primary_key=True)
    blocked_id = Column(UUID(as_uuid=True), ForeignKey("players.id", ondelete="CASCADE"), primary_key=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class LinkCode(Base):
    __tablename__ = "link_codes"

    player_id = Column(UUID(as_uuid=True), ForeignKey("players.id", ondelete="CASCADE"), primary_key=True)
    code = Column(String(6), nullable=False, unique=True, index=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class SteamSession(Base):
    """Opaque session tokens issued by POST /api/v1/auth/steam after Steam
    Web-API ticket verification (migration 137). DB-backed so sessions
    survive `docker compose up -d --build` redeploys — an in-memory store
    would 401-storm every client after each deploy once enforcement is on.
    Only sha256(token) is stored, never the raw token."""
    __tablename__ = "steam_sessions"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    steam_id = Column(String(20), nullable=False)
    token_hash = Column(String(64), nullable=False, unique=True)
    verified = Column(Boolean, nullable=False, default=False)
    issued_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    expires_at = Column(DateTime(timezone=True), nullable=False)


class PlayerAchievement(Base):
    __tablename__ = "player_achievements"

    id = Column(Integer, primary_key=True, autoincrement=True)
    player_id = Column(UUID(as_uuid=True), ForeignKey("players.id", ondelete="CASCADE"), nullable=False)
    achievement_key = Column(String(64), nullable=False)
    unlocked_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    match_id = Column(UUID(as_uuid=True), ForeignKey("matches.id", ondelete="SET NULL"), nullable=True)

    __table_args__ = (
        UniqueConstraint("player_id", "achievement_key", name="uq_player_achievement"),
        Index("idx_pa_player", "player_id"),
        Index("idx_pa_key", "achievement_key"),
    )


class BugReport(Base):
    """In-game bug reports submitted from the F5 menu (v1.26.7)."""
    __tablename__ = "bug_reports"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # Auto-assigned by DB sequence (migration 086); FetchedValue tells the
    # ORM not to send the column in the INSERT (so the DEFAULT fires) and to
    # re-read it after the insert so report.bug_number is populated.
    bug_number = Column(BigInteger, nullable=False, unique=True,
                        server_default=FetchedValue(), server_onupdate=FetchedValue())
    player_id = Column(UUID(as_uuid=True), ForeignKey("players.id", ondelete="SET NULL"), nullable=True)
    steam_id = Column(String(32), nullable=True)
    display_name = Column(String(64), nullable=True)
    mod_version = Column(String(32), nullable=True)
    game_version = Column(String(32), nullable=True)
    severity = Column(String(16), nullable=False, default="medium")
    category = Column(String(16), nullable=False, default="other")
    description = Column(Text, nullable=False)
    repro_steps = Column(Text, nullable=True)
    log_filename = Column(String(96), nullable=True)
    log_bytes = Column(Integer, nullable=True)
    status = Column(String(16), nullable=False, default="open")
    triage_notes = Column(Text, nullable=True)
    # DELIBERATELY UNMAPPED: `kind` (migration 336, 'report' | 'auto').
    # Not mapped because an ORM assignment to an undeclared column is a SILENT
    # no-op, invisible at the call site (#346). The one writer of a
    # non-default value is the automatic post-match log upload,
    # backend/api/auto_logs.py, and it uses raw SQL; every row the rest of
    # this tree inserts is a player-filed 'report' and takes the column
    # default.
    #
    # MIGRATION 336 MUST BE APPLIED BEFORE THIS CODE REACHES A BOX. Leaving the
    # column unmapped does NOT make the reverse order safe, which is what an
    # earlier version of this comment claimed. Being absent from the ORM keeps
    # `kind` out of submit_bug_report's INSERT, but raw-SQL sites READ it
    # and they decide the ordering:
    #   * the 10-per-24h rate-limit COUNT inside submit_bug_report itself,
    #     `WHERE steam_id = :sid AND kind = 'report' AND created_at >= :cutoff`
    #   * the bug_report_events feed both arms
    #   * the channel-post feed both arms
    #   * the admin list and the admin detail pane, which carry it out
    #   * the reporter's own comment route, which refuses a row that is not
    #     a 'report'
    # On a box running this code without 336, that first one raises
    # UndefinedColumn before any INSERT is attempted, so NO player can file a
    # bug report at all -- the precise outcome the old comment promised the
    # unmapping prevented. Migration 336's own header states the requirement
    # correctly; this comment now agrees with it. The count is DERIVED rather
    # than remembered: test_migration_headers.py walks this api for functions
    # whose own source runs SQL over bug_reports naming `kind`, and floors the
    # result, so a reader added later moves that test rather than sitting
    # outside it.
    # channel_posted_at (migration 102) is also unmapped and is read and
    # written by raw SQL in main.py; no reason was ever recorded for that one.
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class BugReportEvent(Base):
    """Activity log entry for a bug report — status change or comment."""
    __tablename__ = "bug_report_events"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    bug_report_id = Column(UUID(as_uuid=True), ForeignKey("bug_reports.id", ondelete="CASCADE"), nullable=False)
    actor_steam_id = Column(String(32), nullable=True)
    actor_name = Column(String(96), nullable=False)
    event_type = Column(String(24), nullable=False)  # comment | status_change | created
    old_status = Column(String(16), nullable=True)
    new_status = Column(String(16), nullable=True)
    comment = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


# ── Anti-cheat & admin (v1.21.0) ──────────────────────────────

class FlaggedMatch(Base):
    """Append-only audit log of suspicious matches. Multiple flags may attach to one match.

    Migration 472: a flag names ONE game, a 1v1 match (match_id), a 2v2 match
    (team_match_id) or an FFA match (ffa_match_id)."""
    __tablename__ = "flagged_matches"
    __table_args__ = (
        CheckConstraint("num_nonnulls(match_id, team_match_id, ffa_match_id) = 1",
                        name="flagged_matches_one_game"),
        Index("ix_flagged_matches_team_match", "team_match_id",
              postgresql_where=text("team_match_id IS NOT NULL")),
        Index("ix_flagged_matches_ffa_match", "ffa_match_id",
              postgresql_where=text("ffa_match_id IS NOT NULL")),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    match_id = Column(UUID(as_uuid=True), ForeignKey("matches.id", ondelete="CASCADE"), nullable=True)
    team_match_id = Column(UUID(as_uuid=True), ForeignKey("team_matches.id", ondelete="CASCADE"),
                           nullable=True)
    # ffa_matches has no class here, so its foreign key (472's
    # flagged_matches_ffa_match_id_fkey) is the migration's alone.
    ffa_match_id = Column(UUID(as_uuid=True), nullable=True)
    series_id = Column(UUID(as_uuid=True), ForeignKey("ranked_series.id", ondelete="SET NULL"), nullable=True)
    player_steam_ids = Column(ARRAY(String), nullable=False)
    flag_reason = Column(String(64), nullable=False)
    flag_details = Column(JSONB, nullable=True)
    auto_invalidated = Column(Boolean, nullable=False, default=False)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)
    reviewed_by_steam_id = Column(String(20), nullable=True)
    review_action = Column(String(32), nullable=True)
    restoration_required = Column(Boolean, nullable=False, default=False)
    discord_posted_at = Column(DateTime(timezone=True), nullable=True)
    discord_evidence_revision = Column(Integer, nullable=False, default=1)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class AdminUser(Base):
    """Whitelist of Steam IDs allowed to call /admin/* endpoints."""
    __tablename__ = "admin_users"

    steam_id = Column(String(20), primary_key=True)
    granted_by_steam_id = Column(String(20), nullable=True)
    granted_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    notes = Column(String(256), nullable=True)


class PlayerBan(Base):
    """Append-only ban log. A row is an ACTIVE ban while player_ban_active_sql
    holds for it: not lifted (unbanned_at IS NULL) and its end time still
    ahead (expires_at, migration 417). Every ban ends at most BAN_MAX_HOURS
    after its start (banned_at): the api writes an end on every row
    (main._ban_end_sql) and migration 418's CHECK player_bans_max_one_year
    holds the same bound in the table. A NULL end is a row written before
    418 was applied; 418 sets it to banned_at plus the maximum. The api never
    constructs this class to write a ban (main._apply_ban_core inserts by
    SQL, so the start and the end are read from one clock).

    The applied steam_id column is TEXT (028); String(20) here is a declaration
    SQLAlchemy does not enforce on insert. Once migration 319 is applied the
    table enforces its CHECK: a row with unbanned_at NULL (an active ban, or a
    timed one that has ended and is not yet closed) has a steam_id of one to
    twenty ASCII digits (main._MOD_TARGET_PATTERN); a closed row keeps the key
    it was written with. Migration 417 adds a unique index on steam_id over the
    rows with unbanned_at NULL: one open row per key, so the ban writer closes
    an ended row (unbanned_at = expires_at, unbanned_by_steam_id =
    main.BAN_CLOSED_BY_EXPIRY) in the transaction that inserts the next ban.

    What a ban remembers (BAN-RECORD-1, migration 429): display_name_at_ban,
    the name the account's live players row carried when the ban was written
    (after the display-name rule; NULL when there was no usable one), or the
    name an admin gave it later (POST /api/v1/admin/ban/details); details,
    the moderators' own text (at most 2000 characters, CHECK
    ck_player_bans_details_len), and details_at, when that text last
    changed. Only the ban writer (main._apply_ban_core, the name) and the
    details route write them; account deletion sets all three NULL on every
    ban row of the account, in its own transaction."""
    __tablename__ = "player_bans"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    steam_id = Column(String(20), nullable=False)
    reason = Column(String(256), nullable=False)
    banned_by_steam_id = Column(String(20), nullable=False)  # deliberately NO ForeignKey to admin_users, as AdminAction.admin_steam_id: migration 436 dropped it (ROSTER-OWNER-1), since a ban's author is a record of who acted, not the CURRENT roster; with it, removing an admin who wrote a ban is blocked by their own history, and an account deletion's tombstone, written here, is no admin_users row. Do not re-add it.
    banned_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    unbanned_at = Column(DateTime(timezone=True), nullable=True)
    unbanned_by_steam_id = Column(String(20), nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=True)
    display_name_at_ban = Column(Text, nullable=True)
    details = Column(Text, nullable=True)
    details_at = Column(DateTime(timezone=True), nullable=True)


# The longest text of player_bans.details, in characters (code points, as
# PostgreSQL's char_length counts them): migration 429's CHECK
# ck_player_bans_details_len holds the same bound in the table, and the details
# route refuses a longer text with 422 (main._ban_details_text).
BAN_DETAILS_MAX = 2000
# The longest name kept with a ban, in characters: the display-name rule's
# bound (the registration route's display_name, max_length 64).
BAN_NAME_MAX = 64


# The longest a ban can last, measured from its row's start (banned_at): 8760
# hours, 365 days of 24 hours (the owner's ruling of 16 Nov 2026: every ban
# has a maximum length of one year). Written as HOURS in SQL and in Python,
# never as days, months or a year: a day or month interval added to a
# timestamptz depends on the session's time zone, and the table's CHECK
# (migration 418, player_bans_max_one_year) must not. Every api writer of
# player_bans.expires_at, every message naming the maximum and 418's literal
# come from this constant (test_ban_cap_pg.py pins 418's literal to it).
BAN_MAX_HOURS = 8760
BAN_MAX_MINUTES = BAN_MAX_HOURS * 60
BAN_MAX_DAYS = BAN_MAX_HOURS // 24


def ban_cap_sql(start: str) -> str:
    """The latest end a ban whose start is the SQL value `start` may have:
    `start` plus BAN_MAX_HOURS, as an hours interval. `start` is a column
    reference or a SQL value the caller builds, never request text."""
    return f"({start} + INTERVAL '{int(BAN_MAX_HOURS)} hours')"


# The ONE definition of an ACTIVE ban, as SQL over a player_bans row aliased
# `alias` (the table's own name when the statement gives it no alias): the row
# is not lifted and its end time is still ahead. A NULL end (a row written
# before migration 418 set every end) reads as no end; the branch stays until
# 418 has run everywhere, so the api is correct on both sides of it. The end is
# compared with the database's clock (NOW(), the transaction's start), never
# the api process's, and a timed ban ends by this comparison at read time: no
# job, sweep or timer closes it. Every SQL reader of player_bans in backend/api
# splices this into its predicate; test_ban_active_definition.py walks the AST
# of every api module and of the bot and fails a statement that names the
# table without it, unless the statement is on that test's short allow-list.
#
# With `at`, the same definition evaluated at an earlier instant instead of
# now (the pool snapshot's "was this account banned when the snapshot was
# taken", fix 1 F3): the row existed by then, and neither its lift nor its
# expiry had come by then -- a ban ends at the EARLIER of the two. `at` is a cast bind,
# `CAST(:name AS timestamptz)`, or a column of `moment`, tournaments._evidence's clock; else it raises.
_PLAYER_BAN_ALIAS = frozenset("abcdefghijklmnopqrstuvwxyz_0123456789")
_PLAYER_BAN_AT = re.compile(r"(?:CAST\(:[a-z_][a-z_0-9]* AS timestamptz\)|moment\.[a-z_]+)\Z")


def player_ban_active_sql(alias: str, at: str | None = None) -> str:
    if not alias or alias[0].isdigit() or not set(alias) <= _PLAYER_BAN_ALIAS:
        raise ValueError(f"not a SQL alias: {alias!r}")
    if at is None:
        return (f"({alias}.unbanned_at IS NULL"
                f" AND ({alias}.expires_at IS NULL OR {alias}.expires_at > NOW()))")
    if not isinstance(at, str) or not _PLAYER_BAN_AT.match(at):
        raise ValueError(f"not a timestamptz bind cast, nor the statement's moment: {at!r}")
    return (f"({alias}.banned_at <= {at}"
            f" AND ({alias}.unbanned_at IS NULL OR {alias}.unbanned_at > {at})"
            f" AND ({alias}.expires_at IS NULL OR {alias}.expires_at > {at}))")


# A player's 1v1 disconnects as every page shows them, over a players row
# aliased `p`: RANKED_DCS_SQL with RANKED_DCS_BACK_JOIN in the FROM behind it.
# players.ranked_dc_count is the sum of all that were ever taken and is never
# lowered. This is that sum less the player's dc_events rows whose series is
# voided for another reason than 'no_match_reported'.
RANKED_DCS_SQL = "GREATEST(COALESCE(p.ranked_dc_count, 0) - COALESCE(dcb.n, 0), 0)"
RANKED_DCS_BACK_JOIN = (
    " LEFT JOIN (SELECT de.disconnected_player_id AS pid, COUNT(*) AS n"
    " FROM dc_events de JOIN ranked_series dv ON dv.id = de.series_id"
    " WHERE dv.invalidated_at IS NOT NULL"
    " AND COALESCE(dv.invalidation_reason, '') <> 'no_match_reported'"
    " GROUP BY de.disconnected_player_id) dcb ON dcb.pid = p.id")
RANKED_DCS_OF_ONE_SQL = (
    "SELECT " + RANKED_DCS_SQL + " FROM players p" + RANKED_DCS_BACK_JOIN + " WHERE p.id = :pid")


class AdminAction(Base):
    """Audit log for everything privileged actors do — bans, achievement grants,
    series reversals, and (Aug 6 item 5) T-chat moderation.

    admin_steam_id deliberately carries NO ForeignKey to admin_users. Migration
    192 dropped that constraint for two reasons: scoped chat moderators
    (language_grants scope='chat_moderate') are not admins yet must be
    auditable here, and an audit log must not be constrained by the CURRENT
    roster — otherwise removing a retired admin is blocked by their own
    history. Do not re-add it.

    The applied admin_steam_id and target_steam_id columns are TEXT (028): the
    String lengths below are declarations SQLAlchemy does not enforce. The
    one writer in main.py (_modlog_write, the moderator log, MODLOG-1) binds
    the actor whole -- a Discord moderator is recorded as "discord:<id>",
    longer than twenty characters.

    Migration 420 adds affected_steam_ids (every player the action acts on,
    by Steam id, at most 16; '{}' when it names none; GIN-indexed as
    ix_admin_actions_affected) and reason (the reason the actor gave, at
    most 256 characters by ck_admin_actions_reason_len). Both are declared
    here so the model and the table agree (learning #346); the writer binds
    them with typed casts."""
    __tablename__ = "admin_actions"
    __table_args__ = (
        CheckConstraint("reason IS NULL OR char_length(reason) <= 256",
                        name="ck_admin_actions_reason_len"),
        Index("ix_admin_actions_affected", "affected_steam_ids", postgresql_using="gin"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    admin_steam_id = Column(String(20), nullable=False)
    action = Column(String(32), nullable=False)
    target_steam_id = Column(String(20), nullable=True)
    target_match_id = Column(UUID(as_uuid=True), nullable=True)
    target_series_id = Column(UUID(as_uuid=True), nullable=True)
    details = Column(JSONB, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    affected_steam_ids = Column(ARRAY(Text), nullable=False, default=list,
                                server_default=text("'{}'::text[]"))
    reason = Column(Text, nullable=True)


# ── Tournaments (migration 047) ──────────────────────────────────────────

class Tournament(Base):
    __tablename__ = "tournaments"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    kind = Column(String(8), nullable=False, default="sync")
    status = Column(String(16), nullable=False, default="voting")
    format = Column(String(24), nullable=False, default="single_elim_bo3")
    default_start_ts = Column(DateTime(timezone=True), nullable=False)
    scheduled_start_ts = Column(DateTime(timezone=True), nullable=True)
    # Set once, the first time a sync tournament's time vote reaches
    # min_players on a single slot. Guards the Discord feed announcement
    # against re-firing when votes change (migration 200).
    agreement_announced_at = Column(DateTime(timezone=True), nullable=True)
    voting_closes_at = Column(DateTime(timezone=True), nullable=True)
    lock_at = Column(DateTime(timezone=True), nullable=False)
    locked_at = Column(DateTime(timezone=True), nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=True)
    ended_at = Column(DateTime(timezone=True), nullable=True)
    min_players = Column(SmallInteger, nullable=False, default=8)
    max_players = Column(SmallInteger, nullable=False, default=16)
    prize_tier = Column(String(8), nullable=True)
    # Confirmed player count snapshotted at lock (migration 132): prizes now
    # scale with this via _prize_amounts; prize_tier kept for legacy readers.
    prize_player_count = Column(SmallInteger, nullable=True)
    winner_signup_id = Column(UUID(as_uuid=True), nullable=True)
    runner_up_signup_id = Column(UUID(as_uuid=True), nullable=True)
    third_place_signup_id = Column(UUID(as_uuid=True), nullable=True)
    photon_region = Column(String(16), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    created_by = Column(String(16), nullable=False, default="cron")
    # Migration 483: 'tiebreak' (every tournament's rule until someone sets
    # it) or 'ask' (tournament_noshow.py).
    noshow_policy = Column(String(8), nullable=False, default="tiebreak")

    __table_args__ = (
        CheckConstraint("noshow_policy IN ('tiebreak', 'ask')", name="ck_tournaments_noshow_policy"),
    )


class TournamentSignup(Base):
    __tablename__ = "tournament_signups"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tournament_id = Column(UUID(as_uuid=True), ForeignKey("tournaments.id", ondelete="CASCADE"), nullable=False)
    player_id = Column(UUID(as_uuid=True), ForeignKey("players.id", ondelete="CASCADE"), nullable=False)
    signed_up_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    is_speculative = Column(Boolean, nullable=False, default=False)
    penalty_at_signup = Column(Double, nullable=False, default=0)
    seed = Column(SmallInteger, nullable=True)
    cached_elo_at_lock = Column(Double, nullable=True)
    ready_at = Column(DateTime(timezone=True), nullable=True)
    forfeited = Column(Boolean, nullable=False, default=False)
    # Set with `forfeited` when the account was refused (banned) as a match's
    # deadline went off: out of the tournament, but no no-show (migration 487).
    disqualified_at = Column(DateTime(timezone=True), nullable=True)
    placed_rank = Column(SmallInteger, nullable=True)
    region_at_signup = Column(String(16), nullable=True)

    __table_args__ = (UniqueConstraint("tournament_id", "player_id"),)


class TournamentMatch(Base):
    __tablename__ = "tournament_matches"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tournament_id = Column(UUID(as_uuid=True), ForeignKey("tournaments.id", ondelete="CASCADE"), nullable=False)
    round = Column(SmallInteger, nullable=False)
    # String(16), not (4): 'GF_RESET' is 8 chars — migration 183 widened the
    # column (the VARCHAR(4) made every bracket-reset insert abort).
    bracket_side = Column(String(16), nullable=False, default="W")
    slot_idx = Column(SmallInteger, nullable=False)
    p1_signup_id = Column(UUID(as_uuid=True), ForeignKey("tournament_signups.id", ondelete="SET NULL"), nullable=True)
    p2_signup_id = Column(UUID(as_uuid=True), ForeignKey("tournament_signups.id", ondelete="SET NULL"), nullable=True)
    prereq_match_ids = Column(ARRAY(UUID(as_uuid=True)), nullable=False, default=list)
    prereq_roles = Column(ARRAY(String), nullable=False, default=list)
    is_bye = Column(Boolean, nullable=False, default=False)
    status = Column(String(16), nullable=False, default="pending")
    deadline_at = Column(DateTime(timezone=True), nullable=True)
    series_id = Column(UUID(as_uuid=True), ForeignKey("ranked_series.id", ondelete="SET NULL"), nullable=True)
    winner_signup_id = Column(UUID(as_uuid=True), ForeignKey("tournament_signups.id", ondelete="SET NULL"), nullable=True)
    ready_deadline_at = Column(DateTime(timezone=True), nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=True)
    ended_at = Column(DateTime(timezone=True), nullable=True)
    # Between-rounds break (migration 132): sync rounds 2+ sit in
    # status='scheduled' until this time, then flip to 'ready'. Both players
    # in early_ok_signup_ids = skip the break immediately.
    scheduled_ready_at = Column(DateTime(timezone=True), nullable=True)
    early_ok_signup_ids = Column(ARRAY(UUID(as_uuid=True)), nullable=False, default=list)
    # Server-issued Photon room name (e.g., "sct-a1b2c3d4e5f6"). Set when
    # the match transitions to 'ready' so both clients receive the same
    # canonical name from the API rather than deriving it locally.
    # Migration 072 added the column; older rows pre-existing the
    # migration may have NULL (server falls back to deriving from id
    # at activation time for those, kept for compat).
    photon_room_name = Column(String(64), nullable=True)
    # Aug 13 (migration 219) — PER-MATCH Photon region for SYNC tournaments.
    # A bracket re-pairs every round, so one tournament-wide region provably
    # cannot serve every pair (a EU/EU final under a us-locked tournament is a
    # permanent ~110ms tax). Resolved once, at activation, in the same
    # statement block that assigns photon_room_name, and IMMUTABLE from then
    # on: a recompute after one client has already dispatched puts the two
    # clients in different rooms, which is a DOUBLE no-show forfeit.
    # NULL means "no per-match answer" and readers fall back to
    # tournaments.photon_region — which is also exactly what async writes,
    # because async no longer pins a region at all (it binds by player pair
    # from any room, main.py:744).
    #
    # DEPLOY ORDER: declaring this here puts it in SQLAlchemy's INSERT for
    # every bracket row, so migration 219 MUST be applied before this code is
    # live or bracket construction fails. Declaring it is nonetheless the
    # correct call — an ORM assignment to an UNDECLARED column is a silent
    # no-op that emits no SQL and raises nothing (#346).
    photon_region = Column(String(16), nullable=True)
    # When the staff channel was told that this match's series has ended and the
    # bracket did not move (tournament_stuck.report_stuck; migration 496).
    stuck_posted_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (UniqueConstraint("tournament_id", "round", "bracket_side", "slot_idx"),)


class TournamentMatchCheckin(Base):
    __tablename__ = "tournament_match_checkins"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    match_id = Column(UUID(as_uuid=True), ForeignKey("tournament_matches.id", ondelete="CASCADE"), nullable=False)
    player_id = Column(UUID(as_uuid=True), ForeignKey("players.id", ondelete="CASCADE"), nullable=False)
    answer = Column(String(32), nullable=False)
    answered_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        UniqueConstraint("match_id", "player_id", name="uq_tournament_match_checkins_match_player"),
        CheckConstraint(
            # Matches migration 238's DB CHECK exactly: self_forfeit was
            # permitted there all along (retained through the v1.39.1 cut
            # as a harmless never-written value) and is written again by
            # the forfeit rebuild's evidence helper.
            "answer IN ('yes_playing', 'contacted_no_response', 'not_yet', "
            "'self_forfeit')",
            name="ck_tournament_match_checkins_answer",
        ),
    )


class TournamentDeadlineExtension(Base):
    __tablename__ = "tournament_deadline_extensions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tournament_id = Column(UUID(as_uuid=True), ForeignKey("tournaments.id", ondelete="CASCADE"), nullable=False)
    player_id = Column(UUID(as_uuid=True), ForeignKey("players.id", ondelete="CASCADE"), nullable=False)
    opponent_player_id = Column(UUID(as_uuid=True), ForeignKey("players.id", ondelete="CASCADE"), nullable=False)
    extended_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        UniqueConstraint(
            "tournament_id", "player_id", "opponent_player_id",
            name="uq_tournament_deadline_extensions_pair",
        ),
        CheckConstraint(
            "player_id <> opponent_player_id",
            name="ck_tournament_deadline_extensions_distinct_players",
        ),
    )


class TournamentNoshowAsk(Base):
    """The ask after a match neither player played (migration 483), one row per
    match. tournament_noshow.py says what the states mean, who writes them and
    in which order the locks are taken. The table's other CHECKs stand in the
    migration alone."""
    __tablename__ = "tournament_noshow_asks"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    match_id = Column(UUID(as_uuid=True), ForeignKey("tournament_matches.id", ondelete="CASCADE"), nullable=False)
    tournament_id = Column(UUID(as_uuid=True), ForeignKey("tournaments.id", ondelete="CASCADE"), nullable=False)
    p1_signup_id = Column(UUID(as_uuid=True), ForeignKey("tournament_signups.id"), nullable=False)
    p2_signup_id = Column(UUID(as_uuid=True), ForeignKey("tournament_signups.id"), nullable=False)
    state = Column(String(16), nullable=False, default="asking")
    ask_minutes = Column(SmallInteger, nullable=False, default=1440)
    entered_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    ask_until = Column(DateTime(timezone=True), nullable=False)
    organizer_until = Column(DateTime(timezone=True), nullable=True)
    due_at = Column(DateTime(timezone=True), nullable=False)
    p1_choice_signup_id = Column(UUID(as_uuid=True), nullable=True)
    p2_choice_signup_id = Column(UUID(as_uuid=True), nullable=True)
    p1_answered_at = Column(DateTime(timezone=True), nullable=True)
    p2_answered_at = Column(DateTime(timezone=True), nullable=True)
    organizer_choice_signup_id = Column(UUID(as_uuid=True), nullable=True)
    organizer_player_id = Column(UUID(as_uuid=True), ForeignKey("players.id"), nullable=True)
    organizer_decided_at = Column(DateTime(timezone=True), nullable=True)
    decided_by = Column(String(12), nullable=True)
    decided_signup_id = Column(UUID(as_uuid=True), nullable=True)
    decided_at = Column(DateTime(timezone=True), nullable=True)
    p1_last_ready_at = Column(DateTime(timezone=True), nullable=True)
    p2_last_ready_at = Column(DateTime(timezone=True), nullable=True)
    p1_checkin_answer = Column(String(32), nullable=True)
    p2_checkin_answer = Column(String(32), nullable=True)
    p1_checkin_at = Column(DateTime(timezone=True), nullable=True)
    p2_checkin_at = Column(DateTime(timezone=True), nullable=True)
    p1_extension_at = Column(DateTime(timezone=True), nullable=True)
    p2_extension_at = Column(DateTime(timezone=True), nullable=True)
    games_played = Column(SmallInteger, nullable=False, default=0)
    p1_series_wins = Column(SmallInteger, nullable=False, default=0)
    p2_series_wins = Column(SmallInteger, nullable=False, default=0)
    p1_dm_state = Column(String(12), nullable=False, default="pending")
    p2_dm_state = Column(String(12), nullable=False, default="pending")
    org_event_rev = Column(SmallInteger, nullable=False, default=1)
    org_posted_rev = Column(SmallInteger, nullable=False, default=0)

    __table_args__ = (UniqueConstraint("match_id", name="uq_tournament_noshow_asks_match"),)


class TournamentTimeVote(Base):
    __tablename__ = "tournament_time_votes"

    tournament_id = Column(UUID(as_uuid=True), ForeignKey("tournaments.id", ondelete="CASCADE"), primary_key=True)
    player_id = Column(UUID(as_uuid=True), ForeignKey("players.id", ondelete="CASCADE"), primary_key=True)
    slot_ts = Column(DateTime(timezone=True), primary_key=True)
    voted_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class TournamentForceVote(Base):
    __tablename__ = "tournament_force_votes"

    tournament_id = Column(UUID(as_uuid=True), ForeignKey("tournaments.id", ondelete="CASCADE"), primary_key=True)
    player_id = Column(UUID(as_uuid=True), ForeignKey("players.id", ondelete="CASCADE"), primary_key=True)
    voted_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class PlayerTournamentPenalty(Base):
    __tablename__ = "player_tournament_penalty"

    player_id = Column(UUID(as_uuid=True), ForeignKey("players.id", ondelete="CASCADE"), primary_key=True)
    cached_penalty_pct = Column(Double, nullable=False, default=0)
    signups_90d = Column(SmallInteger, nullable=False, default=0)
    missed_90d = Column(SmallInteger, nullable=False, default=0)
    no_show_last_at = Column(DateTime(timezone=True), nullable=True)
    latest_signup_at = Column(DateTime(timezone=True), nullable=True)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


# ── 2v2 ranked (separate path from 1v1; see migration 053) ────────────

class GlickoRating2v2(Base):
    __tablename__ = "glicko_ratings_2v2"

    player_id = Column(UUID(as_uuid=True), ForeignKey("players.id", ondelete="CASCADE"), primary_key=True)
    rating = Column(Double, nullable=False, default=1500.0)
    rating_deviation = Column(Double, nullable=False, default=350.0)
    volatility = Column(Double, nullable=False, default=0.06)
    peak_rating = Column(Double, nullable=True)
    games_in_period = Column(Integer, nullable=False, default=0)
    completed_series = Column(Integer, nullable=False, default=0)
    last_calculated = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class TeamQueue(Base):
    __tablename__ = "team_queue"

    player_id = Column(UUID(as_uuid=True), ForeignKey("players.id", ondelete="CASCADE"), primary_key=True)
    steam_id = Column(String(20), nullable=False)
    display_name = Column(String(64), nullable=False)
    rating = Column(Double, nullable=False, default=1500.0)
    rating_deviation = Column(Double, nullable=False, default=350.0)
    completed_series = Column(Integer, nullable=False, default=0)
    fallback_rating = Column(Double, nullable=False, default=1500.0)
    region = Column(String(8), nullable=True)
    status = Column(String(16), nullable=False, default="searching")
    series_id = Column(UUID(as_uuid=True), nullable=True)
    team_assigned = Column(SmallInteger, nullable=True)
    room_name = Column(String(64), nullable=True)
    room_region = Column(String(8), nullable=True)
    ready = Column(Boolean, nullable=False, default=False)
    joined_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    matched_at = Column(DateTime(timezone=True), nullable=True)
    last_polled = Column(DateTime(timezone=True), nullable=True, default=lambda: datetime.now(timezone.utc))
    queue_type = Column(String(8), nullable=False, default="auto")
    # Migration 306 (room rules). mod_version = this seat's own last poll;
    # seen_settings_version = the lobby settings generation this member last
    # RENDERED (Start waits for every member's echo); rules = the frozen
    # {ff, sc} record (copied from the lobby row at Start, or computed from
    # the four members' preferences at a queue match) that issuance copies
    # onto team_series.
    mod_version = Column(String(16), nullable=True)
    seen_settings_version = Column(Integer, nullable=False, default=0)
    rules = Column(JSONB, nullable=True)
    # Migration 383 (Stage 2 readmission): the capability list the join or
    # lobby body advertised ("rjs1" = every Stage 2 patch attached). Declared
    # exactly as 383 adds it (#346: an undeclared ORM column is a no-op).
    caps = Column(String(64), nullable=False, default="", server_default=text("''"))


class TeamSeries(Base):
    __tablename__ = "team_series"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    t1a_id = Column(UUID(as_uuid=True), ForeignKey("players.id"), nullable=False)
    t1b_id = Column(UUID(as_uuid=True), ForeignKey("players.id"), nullable=False)
    t2a_id = Column(UUID(as_uuid=True), ForeignKey("players.id"), nullable=False)
    t2b_id = Column(UUID(as_uuid=True), ForeignKey("players.id"), nullable=False)
    t1_series_wins = Column(SmallInteger, nullable=False, default=0)
    t2_series_wins = Column(SmallInteger, nullable=False, default=0)
    status = Column(String(16), nullable=False, default="active")
    winner_team = Column(SmallInteger, nullable=True)
    t1a_rating_change = Column(Double, nullable=True)
    t1b_rating_change = Column(Double, nullable=True)
    t2a_rating_change = Column(Double, nullable=True)
    t2b_rating_change = Column(Double, nullable=True)
    photon_room_id = Column(String(64), nullable=True)
    region = Column(String(8), nullable=True)
    rebalance_count = Column(SmallInteger, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    completed_at = Column(DateTime(timezone=True), nullable=True)
    invalidated_at = Column(DateTime(timezone=True), nullable=True)
    invalidation_reason = Column(String(64), nullable=True)
    spawn_confirmations = Column(SmallInteger, nullable=False, default=0)
    spawn_confirmed_by = Column(JSONB, nullable=False, default=list)
    # Migration 306: frozen room rules {"ff", "sc"} copied from the four
    # team_queue rows at room issuance (NULL = pre-release series).
    rules = Column(JSONB, nullable=True)
    # Migration 383 (Stage 2 readmission, V3 S1 step 2): the hold flag,
    # latched once per room issue for hold_room; declared exactly as 383 adds
    # them (BOOLEAN NOT NULL DEFAULT FALSE: a schema default wins, #346).
    hold_v2 = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    hold_room = Column(String(64), nullable=True)


class TeamMatch(Base):
    __tablename__ = "team_matches"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    series_id = Column(UUID(as_uuid=True), ForeignKey("team_series.id"), nullable=True)
    t1a_id = Column(UUID(as_uuid=True), ForeignKey("players.id"), nullable=False)
    t1b_id = Column(UUID(as_uuid=True), ForeignKey("players.id"), nullable=False)
    t2a_id = Column(UUID(as_uuid=True), ForeignKey("players.id"), nullable=False)
    t2b_id = Column(UUID(as_uuid=True), ForeignKey("players.id"), nullable=False)
    t1_rounds_won = Column(SmallInteger, nullable=False)
    t2_rounds_won = Column(SmallInteger, nullable=False)
    t1_points_total = Column(SmallInteger, nullable=False, default=0)
    t2_points_total = Column(SmallInteger, nullable=False, default=0)
    t1_game_points = Column(SmallInteger, nullable=True)
    t2_game_points = Column(SmallInteger, nullable=True)
    winner_team = Column(SmallInteger, nullable=False)
    t1a_fps_avg = Column(SmallInteger, nullable=True)
    t1b_fps_avg = Column(SmallInteger, nullable=True)
    t2a_fps_avg = Column(SmallInteger, nullable=True)
    t2b_fps_avg = Column(SmallInteger, nullable=True)
    duration_seconds = Column(Integer, nullable=True)
    photon_room_id = Column(String(64), nullable=True)
    game_version = Column(String(32), nullable=True)
    region = Column(String(8), nullable=True)
    hmac_signature = Column(String(128), nullable=True)
    reported_by = Column(UUID(as_uuid=True), ForeignKey("players.id"), nullable=True)
    is_ranked = Column(Boolean, nullable=False, default=True)
    started_at = Column(DateTime(timezone=True), nullable=True)
    ended_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    invalidated_at = Column(DateTime(timezone=True), nullable=True)
    invalidation_reason = Column(String(64), nullable=True)
    # Aug 12 item 1 (migration 216) — per-slot END-OF-GAME BUILD, format
    # documented at schemas.PlayerMatchData.end_stats. NULL = not recorded
    # (#257). Same deploy-order constraint as Match.p*_end_stats: migration
    # before deploy, or every 2v2 report fails on the missing columns.
    t1a_end_stats = Column(Text, nullable=True)
    t1b_end_stats = Column(Text, nullable=True)
    t2a_end_stats = Column(Text, nullable=True)
    t2b_end_stats = Column(Text, nullable=True)
    # Migration 383 (Stage 2 readmission, V3 S5): the server class of the
    # report that settled this game; NULL for a report outside a flagged room.
    fallback_cls = Column(String(1), nullable=True)
    # Ask 9 (migration 403): the game's point events, the 1v1 pair's shape
    # (Match.point_timeline / point_times); NULL from clients that predate it.
    point_timeline = Column(String(512), nullable=True)
    point_times = Column(String(512), nullable=True)

    __table_args__ = (
        UniqueConstraint("photon_room_id", "t1a_id", "t1b_id", "t2a_id", "t2b_id", name="uq_team_match"),
        CheckConstraint("fallback_cls IS NULL OR fallback_cls IN ('c', 'r', 'u')",
                        name="ck_team_matches_fallback_cls"),
    )


class TeamMatchCard(Base):
    __tablename__ = "team_match_cards"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    match_id = Column(UUID(as_uuid=True), ForeignKey("team_matches.id", ondelete="CASCADE"), nullable=False)
    player_id = Column(UUID(as_uuid=True), ForeignKey("players.id"), nullable=False)
    card_name = Column(String(64), nullable=False)
    card_rarity = Column(String(16), nullable=True)
    pick_order = Column(SmallInteger, nullable=False)
    round_number = Column(SmallInteger, nullable=False)


class TeamMatchTelemetry(Base):
    """Per-player 2v2 telemetry (migration 142) — one row per (match, player),
    written by submit_team_match from the reporter's harvest of everyone's
    cr_gstats props. Rows exist only for players whose data reached the
    reporter; old-client peers have no row."""
    __tablename__ = "team_match_telemetry"

    match_id = Column(UUID(as_uuid=True), ForeignKey("team_matches.id", ondelete="CASCADE"), primary_key=True)
    player_id = Column(UUID(as_uuid=True), ForeignKey("players.id"), primary_key=True)
    fps_timeline = Column(String(512), nullable=True)
    ping_timeline = Column(String(512), nullable=True)
    ping_avg = Column(SmallInteger, nullable=True)
    hit_timeline = Column(String(1024), nullable=True)
    block_timeline = Column(String(1024), nullable=True)
    # Aug-7b item 3 (migration 201): cumulative damage dealt on fps_timeline's
    # own 3s grid, so the DPS derivative shares its x-axis. NULL = not recorded
    # (pre-migration game or old client) — never zero-filled, because a 0 would
    # read as "dealt no damage" rather than "we have no data" (#257).
    # VARCHAR(1024), not Text — matches every sibling timeline column and the
    # 1v1 p1/p2_damage_timeline pair exactly (migration 201). Client-supplied
    # string, so the width is a real backstop, not decoration.
    damage_dealt_timeline = Column(String(1024), nullable=True)
    bullets_fired = Column(Integer, nullable=True)
    bullets_hit = Column(Integer, nullable=True)
    blocks_activated = Column(Integer, nullable=True)
    blocks_successful = Column(Integer, nullable=True)
    keys_pressed = Column(Integer, nullable=True)
    active_seconds = Column(Double, nullable=True)
    # The stricter count of successful blocks and the presses it is counted
    # against (migration 520), each as it was sent; NULL = not counted this
    # way. No reader yet.
    blocks_strict = Column(Integer, nullable=True)
    blocks_strict_presses = Column(Integer, nullable=True)
    # Ask 9 (migration 403): combat facts per slot; NULL = not recorded (#257).
    damage_dealt = Column(Integer, nullable=True)
    kills = Column(SmallInteger, nullable=True)
    deaths = Column(SmallInteger, nullable=True)
    kill_timeline = Column(String(512), nullable=True)
    death_times = Column(String(512), nullable=True)


class ArtistUser(Base):
    """Community artists (v1.30, migration 109). Mirrors admin_users: presence
    of a row grants the /artist endpoints + the in-game Artist tab. Artists
    control only items whose shop_items.artist_steam_id matches their row."""
    __tablename__ = "artist_users"

    steam_id = Column(Text, primary_key=True)
    display_name = Column(Text, nullable=True)
    granted_by_steam_id = Column(Text, nullable=True)
    granted_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    notes = Column(Text, nullable=True)


class ArtistItemBlock(Base):
    """Per-artist purchase blocklist (v1.30). A blocked player cannot BUY any
    of the artist's items; explicit gifts from the artist still work."""
    __tablename__ = "artist_item_blocks"

    artist_steam_id = Column(Text, ForeignKey("artist_users.steam_id", ondelete="CASCADE"), primary_key=True)
    blocked_steam_id = Column(String(20), primary_key=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class ArtistAction(Base):
    """Audit log for artist mutations (set-price / set-stock / gift / block),
    mirroring admin_actions."""
    __tablename__ = "artist_actions"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    artist_steam_id = Column(Text, nullable=False)
    action = Column(Text, nullable=False)
    target = Column(Text, nullable=True)
    detail = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class PendingChannelPost(Base):
    """Bot announce queue (v1.30). Rows are inserted by migrations (or future
    admin tooling); the Discord bot polls /internal/channel-posts/pending and
    acks posted_at after each successful send (learning #105 ack pattern)."""
    __tablename__ = "pending_channel_posts"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    channel_id = Column(Text, nullable=False)
    content = Column(Text, nullable=False)
    sort_order = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    posted_at = Column(DateTime(timezone=True), nullable=True)


class TournamentNotice(Base):
    """Durable tournament DM queue (v1.32, migration 124). One row per
    (tournament, player, notice_type) — e.g. the 'availability_check' DM
    queued by tournament_tick 24-96h before a viable tournament starts.
    The bot polls GET /internal/tournament-notices?unnotified=true and acks
    notified_at after the DM lands (learning #105 ack pattern)."""
    __tablename__ = "tournament_notices"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tournament_id = Column(UUID(as_uuid=True), ForeignKey("tournaments.id", ondelete="CASCADE"), nullable=False)
    player_id = Column(UUID(as_uuid=True), ForeignKey("players.id", ondelete="CASCADE"), nullable=False)
    notice_type = Column(String(32), nullable=False)
    payload = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    notified_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (UniqueConstraint("tournament_id", "player_id", "notice_type"),)


class SpectateGame(Base):
    """Spectator registry (migration 194, design §6.2): one LIVE row per
    attested competitive room. room_name/room_region are JOIN CREDENTIALS —
    they leave the server only inside a grant response, never in lists,
    logs, or Discord output."""
    __tablename__ = "spectate_games"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    mode = Column(String(8), nullable=False)
    source_ref = Column(String(64), nullable=False, default="")
    room_name = Column(String(64), nullable=False)
    room_region = Column(String(16), nullable=False, default="")
    roster = Column(Text, nullable=False, default="")
    fighter_target = Column(Integer, nullable=False)
    room_capacity = Column(Integer, nullable=False, default=0)
    spectator_cap = Column(Integer, nullable=False, default=5)  # matches migration 225 (#2: SQL default is authoritative; ORM must agree)
    protocol_min = Column(Integer, nullable=False, default=1)
    phase = Column(String(16), nullable=False, default="")
    started_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    last_attest_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    # Stamped only by phase='battle' attests — the grant/listing gate.
    last_battle_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    ended_at = Column(DateTime(timezone=True), nullable=True)


class SpectateAttestation(Base):
    """One row per (game, fighter). A game is spectatable only while every
    roster member holds a FRESH attestation whose tuple byte-matches the
    game row (design §6.3)."""
    __tablename__ = "spectate_attestations"

    game_id = Column(UUID(as_uuid=True), ForeignKey("spectate_games.id", ondelete="CASCADE"), primary_key=True)
    steam_id = Column(String(32), primary_key=True)
    actor_number = Column(Integer, nullable=False, default=-1)
    region = Column(String(16), nullable=False, default="")
    fighter_target = Column(Integer, nullable=False)
    room_capacity = Column(Integer, nullable=False, default=0)
    protocol = Column(Integer, nullable=False, default=1)
    roster = Column(Text, nullable=False, default="")
    phase = Column(String(16), nullable=False, default="")
    attested_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class SpectateLease(Base):
    """An issued spectator seat. token_hash only (sha256) — the raw token is
    returned once in the grant response and never stored (design §6.5).
    One ACTIVE (revoked_at IS NULL) lease per spectator account."""
    __tablename__ = "spectate_leases"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    token_hash = Column(String(64), nullable=False)
    game_id = Column(UUID(as_uuid=True), ForeignKey("spectate_games.id", ondelete="CASCADE"), nullable=False)
    spectator_steam_id = Column(String(32), nullable=False)
    issued_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    join_expires_at = Column(DateTime(timezone=True), nullable=False)
    heartbeat_expires_at = Column(DateTime(timezone=True), nullable=False)
    # Photon ActorNumber bound at first master validation (one lease = one actor).
    bound_actor = Column(Integer, nullable=True)
    # Spectate protocol the lease was minted under (migration 210). The
    # running API refuses a lease below max(game.protocol_min,
    # SPECTATE_PROTOCOL) at heartbeat/validate.
    protocol = Column(Integer, nullable=False, default=1)
    revoked_at = Column(DateTime(timezone=True), nullable=True)


# ── In-game mail (migration 297, Sept 6 item b) ─────────────────────────────
# The routes write these tables with text() SQL; every column is still
# declared here so the ORM and the schema agree (learning #346). Shape
# decisions are recorded on the migration and in group4-design-v2.md §b.

class MailMessage(Base):
    """One sent message. thread_id is the ROOT message's own id (a new thread
    points at itself), in_reply_to the parent's id; neither has a foreign
    key (migration 415 dropped 297's SET NULL self-reference on
    in_reply_to), so both keep their value after the janitor purges the
    message they name. A retried send finds its original through its send
    receipt (MailSendReceipt, migration 415); UNIQUE (sender_id,
    idempotency_key) stays from 297 for the build before that change, and
    the janitor moves a kept message to a reserved key (main._mail_parse_key)
    when it deletes the key's receipt. kind 'system_broadcast' is admin-only,
    audited, and bypasses preferences and blocks (B-12); kind 'invite' is an
    invite's mail row (LobbyInvite, migration 416), written by the invite
    routes under a reserved key and never read by its sender's mail routes;
    kind 'ban_appeal' is a banned account's appeal (migration 430), its own
    thread; everything else is 'direct'. appeal_of (migration 430) is the
    players id of the account whose appeal opened the thread: the appeal
    writes its sender's id, a reply copies its parent's, every other row
    holds NULL; no foreign key, so it outlives the purge of any message
    of the thread."""
    __tablename__ = "mail_messages"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    sender_id = Column(UUID(as_uuid=True), ForeignKey("players.id"), nullable=False)
    kind = Column(Text, nullable=False, default="direct")
    thread_id = Column(UUID(as_uuid=True), nullable=False)
    in_reply_to = Column(UUID(as_uuid=True), nullable=True)
    subject = Column(String(120), nullable=False)
    body = Column(String(2000), nullable=False)
    idempotency_key = Column(UUID(as_uuid=True), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    deleted_by_sender_at = Column(DateTime(timezone=True), nullable=True)
    # A broadcast's delivered-envelope count, persisted in the sending
    # transaction and replayed verbatim by a same-key retry (migration 300,
    # review r2). NULL on direct messages.
    recipient_count = Column(Integer, nullable=True)
    # Where this message was composed: 'game' or 'discord' (migration 330,
    # item 5). Written by the send core from the route that called it and
    # shown in the in-game reader; CHECK-constrained in SQL, whose
    # DEFAULT 'game' is the only default -- see mail_discord_relay above, and
    # note that letting SQL supply a value is what `server_default` DECLARES,
    # not what omitting a default does. Nothing constructs a MailMessage
    # through the ORM today -- both writers are raw INSERTs in main.py:
    # _mail_finish_send sets `via` explicitly, and admin_mail_broadcast omits
    # it so the broadcast takes 'game' -- so this is latent rather than live. The
    # mapping exists precisely so that the day something does construct one,
    # the column is not sent as an explicit NULL against its own NOT NULL.
    via = Column(Text, nullable=False, server_default=FetchedValue())
    # The comment is migration 430's mark on the column, the literal 430
    # writes when it adds it: a database built from these models holds the
    # column marked, so 430 run on it finds the column its own and goes on
    # (430's CREATE OR REFUSE). test_ban_mail_migration_pg requires the two
    # literals equal.
    appeal_of = Column(UUID(as_uuid=True), nullable=True, comment="ban mail appeal mark, migration 430")
    # When the queueing of this mail's Discord copies first failed; NULL when
    # none is owed (migration 497; mail_discord.relay_owed_sweep).
    relay_owed_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint("kind IN ('direct', 'system_broadcast', 'invite', 'ban_appeal')", name="ck_mail_messages_kind"),
        UniqueConstraint("sender_id", "idempotency_key", name="uq_mail_messages_sender_idem"),
    )


class MailSendReceipt(Base):
    """One row per committed mail send, reply or broadcast, keyed by the
    (sender_id, idempotency_key) it committed under (migration 415; a send
    whose key a later message took keeps its row under a reserved key, its
    trigger): the message id it answered
    with, its kind, the number of envelopes the send wrote (`recipients`: a
    broadcast's count, and a direct message's on the api's own rows), the
    SHA-256 digest of the request (`request_fp`; NULL on rows backfilled by
    the migration or written by its trigger for a writer that stores none),
    the SHA-256 digest of the message's stored text (`message_fp`,
    main._mail_message_fp; on every row, compared when `request_fp` is NULL),
    and a direct message's same-body key (`body_key`, main._mail_body_key;
    NULL where `request_fp` is). A repeated key is answered from this row
    alone (main._mail_prior_send), and the spam check counts these rows
    (main._mail_spam_check), so neither depends on whether the janitor has
    purged the message. No foreign
    keys: message_id outlives that purge, and the janitor and account
    deletion remove rows by value."""
    __tablename__ = "mail_send_receipts"

    sender_id = Column(UUID(as_uuid=True), primary_key=True)
    idempotency_key = Column(UUID(as_uuid=True), primary_key=True)
    kind = Column(Text, nullable=False)
    request_fp = Column(LargeBinary, nullable=True)
    message_fp = Column(LargeBinary, nullable=False)
    message_id = Column(UUID(as_uuid=True), nullable=False)
    recipients = Column(Integer, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    body_key = Column(LargeBinary, nullable=True)

    __table_args__ = (
        CheckConstraint("kind IN ('direct', 'system_broadcast')", name="ck_mail_send_receipts_kind"),
        CheckConstraint("request_fp IS NULL OR octet_length(request_fp) = 32", name="ck_mail_send_receipts_fp"),
        CheckConstraint("octet_length(message_fp) = 32", name="ck_mail_send_receipts_message_fp"),
        CheckConstraint("recipients IS NULL OR recipients >= 0", name="ck_mail_send_receipts_recipients"),
        CheckConstraint("body_key IS NULL OR octet_length(body_key) = 32",
                        name="ck_mail_send_receipts_body_key"),
        Index("ix_mail_send_receipts_created", "created_at"),
    )


class MailRecipient(Base):
    """The immutable ADDRESS ENVELOPE (B-7/B-9): who was addressed, as to or
    cc, and whether their copy was delivered or silently SUPPRESSED (the
    recipient blocks the sender, mail_from = 'nobody', or 'played' with no
    shared participant set). Every read path filters delivery = 'delivered';
    suppression is never exposed to the sender. Replies derive their
    recipients from this envelope, so it is never edited after the send."""
    __tablename__ = "mail_recipients"

    message_id = Column(UUID(as_uuid=True), ForeignKey("mail_messages.id", ondelete="CASCADE"), primary_key=True)
    recipient_id = Column(UUID(as_uuid=True), ForeignKey("players.id"), primary_key=True)
    kind = Column(Text, nullable=False)
    delivery = Column(Text, nullable=False)
    read_at = Column(DateTime(timezone=True), nullable=True)
    deleted_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint("kind IN ('to', 'cc')", name="ck_mail_recipients_kind"),
        CheckConstraint("delivery IN ('delivered', 'suppressed', 'ban_page')", name="ck_mail_recipients_delivery"),
    )


class MailBlock(Base):
    """Mail-only block list (B-1). player_blocks is MATCHMAKING state (team
    formation deletes its rows) and is never read or written by mail. The
    CASCADE is decorative under anonymise-in-place (#437): delete_player_data
    removes both directions by name."""
    __tablename__ = "mail_blocks"

    blocker_id = Column(UUID(as_uuid=True), ForeignKey("players.id", ondelete="CASCADE"), primary_key=True)
    blocked_id = Column(UUID(as_uuid=True), ForeignKey("players.id", ondelete="CASCADE"), primary_key=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class ModerationCase(Base):
    """One lifecycle for mail reports and automatic spam buckets (B-10).
    UNIQUE (kind, bucket_key): a repeated report is a no-op and a spam burst
    is ONE row per sender per UTC day (evidence bumped). evidence is a JSONB
    SNAPSHOT so a later delete cannot empty the record. resolved_by is the
    acting moderator's steam id (the admin_actions.admin_steam_id convention,
    no FK -- an audit row must not be constrained by the current roster).
    Discord delivery rides pending_channel_posts; the bot stamps notified_at
    after its post lands. FlaggedMatch, AdminAction, BugReport unchanged."""
    __tablename__ = "moderation_cases"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    kind = Column(Text, nullable=False)
    subject_player_id = Column(UUID(as_uuid=True), ForeignKey("players.id"), nullable=False)
    reporter_id = Column(UUID(as_uuid=True), ForeignKey("players.id"), nullable=True)
    message_id = Column(UUID(as_uuid=True), ForeignKey("mail_messages.id", ondelete="SET NULL"), nullable=True)
    evidence = Column(JSONB, nullable=False)
    bucket_key = Column(Text, nullable=False)
    status = Column(Text, nullable=False, default="open")
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    resolved_at = Column(DateTime(timezone=True), nullable=True)
    resolved_by = Column(String(32), nullable=True)
    resolution = Column(Text, nullable=True)
    notified_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("kind", "bucket_key", name="uq_moderation_cases_kind_bucket"),
        CheckConstraint("status IN ('open', 'resolved', 'dismissed')", name="ck_moderation_cases_status"),
    )


class MailBulkGrant(Base):
    """Organiser grant raising the per-message recipient cap without admin
    status (B-14). Admin-managed; expires_at is checked at send time; the
    grant is live authority and dies with the account on deletion."""
    __tablename__ = "mail_bulk_grants"

    steam_id = Column(String(20), primary_key=True)
    max_recipients = Column(Integer, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    granted_by = Column(String(20), nullable=True)
    granted_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class MailCensorHit(Base):
    """One row per censor refusal on the mail send path -- the ledger behind
    B-14's third spam trigger (>= 3 hits in a day). Pruned after two days by
    the janitor's mail retention arm."""
    __tablename__ = "mail_censor_hits"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    sender_id = Column(UUID(as_uuid=True), ForeignKey("players.id"), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    # The key of the send that was refused; NULL on a hit from before migration 497.
    idempotency_key = Column(UUID(as_uuid=True), nullable=True)


class MailInboxRev(Base):
    """One row per recipient: the inbox delivery counter behind
    /mail/status's `revision` (B-6; migration 300). `rev` is advanced by a
    DB delta in the sending transaction — by migration 300's AFTER INSERT
    trigger on mail_recipients for every writer, and by the api's own bump —
    so it moves in commit order and never on a read or a delete. It is a
    change signal, not a count. Personal state: delete-account removes the
    row by name (the FK cascade is decorative under anonymise-in-place)."""
    __tablename__ = "mail_inbox_rev"

    recipient_id = Column(UUID(as_uuid=True), ForeignKey("players.id", ondelete="CASCADE"), primary_key=True)
    rev = Column(BigInteger, nullable=False, default=0)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class LobbyInvite(Base):
    """One invite or challenge into one lobby (migration 416). `mode`
    names the lobby table `lobby_id` is in ('team' team_lobbies, 'ovt'
    ovt_lobbies, 'ffa' ffa_lobbies), so lobby_id has no foreign key and
    every read names both. `state` leaves 'pending' once: 'accepted',
    'declined', 'cancelled', 'expired', or 'void' with its `end_reason`.
    `expires_at` is fixed at send; `ended_at` is set when the row leaves
    'pending'. `mail_message_id` is the invitee's mail row (kind 'invite'),
    SET NULL when the mail janitor purges it: the invite does not live or
    die with its mail. The janitor deletes a row, and its receipts by the
    cascade, 7 days after `expires_at`."""
    __tablename__ = "lobby_invites"

    id = Column(UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    mode = Column(Text, nullable=False)
    lobby_id = Column(UUID(as_uuid=True), nullable=False)
    sender_player_id = Column(UUID(as_uuid=True), ForeignKey("players.id", name="fk_lobby_invites_sender"),
                              nullable=False)
    invitee_player_id = Column(UUID(as_uuid=True), ForeignKey("players.id", name="fk_lobby_invites_invitee"),
                               nullable=False)
    kind = Column(Text, nullable=False)
    state = Column(Text, nullable=False, server_default=text("'pending'"))
    end_reason = Column(Text, nullable=True)
    mail_message_id = Column(UUID(as_uuid=True),
                             ForeignKey("mail_messages.id", ondelete="SET NULL", name="fk_lobby_invites_mail"),
                             nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    expires_at = Column(DateTime(timezone=True), nullable=False)
    ended_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint("mode IN ('team', 'ovt', 'ffa')", name="ck_lobby_invites_mode"),
        CheckConstraint("kind IN ('invite', 'challenge')", name="ck_lobby_invites_kind"),
        CheckConstraint("state IN ('pending', 'accepted', 'declined', 'cancelled', 'expired', 'void')",
                        name="ck_lobby_invites_state"),
        CheckConstraint("end_reason IN ('lobby_closed', 'lobby_started', 'sender_left', 'invitee_kicked')",
                        name="ck_lobby_invites_end_reason"),
        CheckConstraint("(state = 'void') = (end_reason IS NOT NULL)", name="ck_lobby_invites_void_reason"),
        CheckConstraint("(state = 'pending') = (ended_at IS NULL)", name="ck_lobby_invites_ended"),
        CheckConstraint("sender_player_id <> invitee_player_id", name="ck_lobby_invites_not_self"),
        CheckConstraint("expires_at > created_at", name="ck_lobby_invites_expiry"),
        Index("uq_lobby_invites_pending", "mode", "lobby_id", "invitee_player_id", unique=True,
              postgresql_where=text("state = 'pending'")),
        Index("ix_lobby_invites_invitee_pending", "invitee_player_id", postgresql_where=text("state = 'pending'")),
        Index("ix_lobby_invites_lobby", "mode", "lobby_id"),
        Index("ix_lobby_invites_sender_created", "sender_player_id", "created_at"),
        Index("ix_lobby_invites_expires", "expires_at"),
    )


class InviteReceipt(Base):
    """One row per keyed invite request that committed a change (see
    migration 416): send (a challenge too), accept, decline or cancel, keyed
    by the caller and the request's idempotency key, one key scope per caller
    across every invite route. `request_fp` is the SHA-256 of the request's
    canonical form (the route, the path's invite id, the caller, and the body
    as its model validated it, key left out). A repeated key is answered from
    this row before any route, path or state check: the same fingerprint gets
    the repeat answer, another gets 409 idempotency_key_reused. It lives as
    long as its invite (ON DELETE CASCADE)."""
    __tablename__ = "invite_receipts"

    caller_player_id = Column(UUID(as_uuid=True), primary_key=True)
    idempotency_key = Column(UUID(as_uuid=True), primary_key=True)
    route = Column(Text, nullable=False)
    invite_id = Column(UUID(as_uuid=True),
                       ForeignKey("lobby_invites.id", ondelete="CASCADE", name="fk_invite_receipts_invite"),
                       nullable=False)
    request_fp = Column(LargeBinary, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))

    __table_args__ = (
        CheckConstraint("route IN ('send', 'accept', 'decline', 'cancel')", name="ck_invite_receipts_route"),
        CheckConstraint("octet_length(request_fp) = 32", name="ck_invite_receipts_request_fp"),
        Index("ix_invite_receipts_invite", "invite_id"),
    )


# -- Seat evidence and the review worker (migration 368) ---------------------
# Declared to match 368_seat_evidence.sql column for column, constraints
# included, so an ORM-created table (a test harness's create_all) holds the
# same rules the migration writes. The api reads and writes these tables with
# SQL text in seat_evidence.py; every column that SQL assigns is declared here.

class SeatEvidence(Base):
    __tablename__ = "seat_evidence"
    __table_args__ = (
        UniqueConstraint("stable_game_key", "seat_player_id", name="seat_evidence_one_per_seat"),
        CheckConstraint("seat_player_id <> other_player_id", name="seat_evidence_two_seats"),
        Index("ix_seat_evidence_attach", "attach_key"),
        Index("ix_seat_evidence_seat_time", "seat_player_id", "received_at"),
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    stable_game_key = Column(String(60), nullable=False)
    attach_key = Column(String(64), nullable=False)
    seat_player_id = Column(UUID(as_uuid=True), ForeignKey("players.id", ondelete="CASCADE"), nullable=False)
    other_player_id = Column(UUID(as_uuid=True), ForeignKey("players.id", ondelete="CASCADE"), nullable=False)
    header_mod_version = Column(String(16), nullable=True)
    build_version = Column(String(16), nullable=True)
    build_variant = Column(String(16), nullable=True)
    build_commit = Column(String(12), nullable=True)
    dll_sha256 = Column(String(64), nullable=True)
    dll_hash_state = Column(String(12), nullable=False, default="absent", server_default="absent")
    compat_outcome = Column(String(8), nullable=False, default="absent", server_default="absent")
    payload = Column(JSONB, nullable=False)
    payload_sha256 = Column(String(64), nullable=False)
    payload_bytes = Column(Integer, nullable=False, default=0, server_default="0")
    conflict_at = Column(DateTime(timezone=True), nullable=True)
    conflict_kind = Column(String(16), nullable=True)
    lists_purged_at = Column(DateTime(timezone=True), nullable=True)
    received_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))


class SeatEvidenceGame(Base):
    __tablename__ = "seat_evidence_games"
    __table_args__ = (
        CheckConstraint("pair_lo < pair_hi", name="seat_evidence_games_order"),
    )

    stable_game_key = Column(String(60), primary_key=True)
    pair_lo = Column(UUID(as_uuid=True), primary_key=True)
    pair_hi = Column(UUID(as_uuid=True), primary_key=True)
    match_id = Column(UUID(as_uuid=True), nullable=True)
    signature = Column(String(200), nullable=True)
    first_seen_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    processed_at = Column(DateTime(timezone=True), nullable=True)
    finalized_at = Column(DateTime(timezone=True), nullable=True)
    evaluated_rev = Column(String(16), nullable=True)


class SeatEvidenceFinding(Base):
    __tablename__ = "seat_evidence_findings"
    __table_args__ = (
        UniqueConstraint("scope", "dedup_key", "rule_id", name="seat_evidence_findings_once"),
        CheckConstraint("scope IN ('game', 'sitting')", name="seat_evidence_findings_scope"),
        # 370, 390, 472
        CheckConstraint("domain IN ('seat', 'card', 'combat', 'mode')", name="seat_evidence_findings_domain"),
        # 472: a 1v1 row names no game_id; a row of a mode names its game there and has no match_id
        CheckConstraint("(mode = '1v1' AND game_id IS NULL AND domain <> 'mode') "
                        "OR (mode IN ('2v2', 'ffa') AND game_id IS NOT NULL AND match_id IS NULL "
                        "AND domain = 'mode' AND ((scope = 'sitting' AND dedup_key LIKE 'mode %') "
                        "OR (scope = 'game' AND dedup_key LIKE 'pair %')))", name="seat_evidence_findings_mode"),
        Index("ux_seat_evidence_findings_domain", "domain", "scope", "dedup_key", "rule_id", unique=True),
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    scope = Column(String(8), nullable=False, default="game", server_default="game")
    domain = Column(String(8), nullable=False, default="seat", server_default="seat")
    mode = Column(String(8), nullable=False, default="1v1", server_default="1v1")
    game_id = Column(UUID(as_uuid=True), nullable=True)
    dedup_key = Column(String(160), nullable=False)
    rule_id = Column(String(16), nullable=False)
    rules_rev = Column(String(16), nullable=False)
    match_id = Column(UUID(as_uuid=True), nullable=True)
    details = Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    # Migration 476: when the row was first written. The database's default writes it; no statement of the api
    # names it in an INSERT or an UPDATE, so no later pass moves it. computed_at is the last pass that produced
    # the finding, changed_at the last one whose details differed.
    first_found_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    computed_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    changed_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    flag_id = Column(UUID(as_uuid=True), nullable=True)
    # Migration 478, written for a row with a flag only (seat_evidence.settle_unfound, sitting_pass; mode_evidence):
    # when it was last judged again and not found, and the rule set of that judging, where it answered for this
    # check. Behind that name, or alone, can stand ~, ~lo or ~hi: whom the rule set that wrote the row has judged
    # since and not found (seat_evidence, UNFOUND_OWN). seat_evidence.unfound_under reads the name alone.
    unfound_rev = Column(String(16), nullable=True)
    unfound_at = Column(DateTime(timezone=True), nullable=True)


class ModReleaseDigest(Base):
    __tablename__ = "mod_release_digests"

    version = Column(String(16), primary_key=True)
    variant = Column(String(16), primary_key=True, default="STANDALONE", server_default="STANDALONE")
    commit_sha = Column(String(12), primary_key=True, default="", server_default="")
    dll_sha256 = Column(String(64), primary_key=True)
    source = Column(String(16), nullable=False, default="release", server_default="release")
    # Migration 523: the module id the compiler wrote into the file, and the file's length in bytes. Both null for a
    # release registered without them.
    module_id = Column(String(36), nullable=True)
    file_length = Column(Integer, nullable=True)
    registered_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))


class ClientCompatEvent(Base):
    __tablename__ = "client_compat_events"
    __table_args__ = (
        UniqueConstraint("player_id", "hour_bucket", name="client_compat_events_hourly"),
        CheckConstraint("outcome IN ('finding', 'not_run')", name="client_compat_events_outcome"),
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    player_id = Column(UUID(as_uuid=True), ForeignKey("players.id", ondelete="CASCADE"), nullable=False)
    outcome = Column(String(8), nullable=False, default="not_run", server_default="not_run")
    other_plugin_count = Column(SmallInteger, nullable=False, default=0, server_default="0")
    other_plugins = Column(Text, nullable=True)
    mod_version = Column(String(16), nullable=True)
    hour_bucket = Column(DateTime(timezone=True), nullable=False)
    received_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))


class ReviewSittingDirty(Base):
    __tablename__ = "review_sitting_dirty"
    __table_args__ = (
        Index("ix_review_sitting_dirty_marked", "marked_at"),
    )

    pair_lo = Column(UUID(as_uuid=True), primary_key=True)
    pair_hi = Column(UUID(as_uuid=True), primary_key=True)
    day = Column(Date, primary_key=True)
    marked_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))


class ReviewSeen(Base):
    __tablename__ = "review_seen"
    __table_args__ = (
        Index("ix_review_seen_created", "created_at"),
    )

    match_id = Column(UUID(as_uuid=True), primary_key=True)
    created_at = Column(DateTime(timezone=True), nullable=False)
    seen_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))


class ReviewCursor(Base):
    __tablename__ = "review_cursor"

    name = Column(String(16), primary_key=True)
    rules_rev = Column(String(16), nullable=True)
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))


class SeatEvidenceSeededKey(Base):
    __tablename__ = "seat_evidence_seeded_keys"

    key = Column(String(64), primary_key=True)
    seeded_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))


# -- Alternate-account signals (migration 427) --------------------------------
# Declared to match 427_alt_signals.sql column for column, constraints and
# indexes included, as 416's tables are (test_alt_signals_migration_pg.py
# holds the columns equal). The api reads and writes these tables with SQL
# text only. Rows are keyed by the account's Steam id as text, with no
# foreign key: a first sign-in can come before the players row, and account
# deletion keeps the players row with its id replaced.

class SteamSigninFacts(Base):
    """One row per account: first and last recorded sign-in, the copy state
    Steam last reported ('own', 'shared' or 'unknown') with the first and last
    sign-in that read 'shared', the VAC and publisher ban flags with the first
    and last sign-in that read each one true, and the count of days on which a
    storage limit refused a row, with the last such day."""
    __tablename__ = "steam_signin_facts"

    steam_id = Column(Text, primary_key=True)
    first_seen_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    last_seen_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    copy_state = Column(String(8), nullable=False, server_default=text("'unknown'"))
    shared_first_at = Column(DateTime(timezone=True), nullable=True)
    shared_last_at = Column(DateTime(timezone=True), nullable=True)
    vac_banned = Column(Boolean, nullable=True)
    vac_banned_first_at = Column(DateTime(timezone=True), nullable=True)
    vac_banned_last_at = Column(DateTime(timezone=True), nullable=True)
    publisher_banned = Column(Boolean, nullable=True)
    publisher_banned_first_at = Column(DateTime(timezone=True), nullable=True)
    publisher_banned_last_at = Column(DateTime(timezone=True), nullable=True)
    over_limit_days = Column(Integer, nullable=False, server_default=text("0"))
    over_limit_day = Column(Date, nullable=True)

    __table_args__ = (
        CheckConstraint("steam_id ~ '^[0-9]{1,20}$'", name="ck_steam_signin_facts_steam_id"),
        CheckConstraint("copy_state IN ('own', 'shared', 'unknown')", name="ck_steam_signin_facts_copy_state"),
        CheckConstraint("last_seen_at >= first_seen_at", name="ck_steam_signin_facts_seen"),
        CheckConstraint("(shared_first_at IS NULL) = (shared_last_at IS NULL) AND shared_last_at >= shared_first_at",
                        name="ck_steam_signin_facts_shared"),
        CheckConstraint("(vac_banned_first_at IS NULL) = (vac_banned_last_at IS NULL)"
                        " AND vac_banned_last_at >= vac_banned_first_at", name="ck_steam_signin_facts_vac"),
        CheckConstraint("(publisher_banned_first_at IS NULL) = (publisher_banned_last_at IS NULL)"
                        " AND publisher_banned_last_at >= publisher_banned_first_at",
                        name="ck_steam_signin_facts_publisher"),
        CheckConstraint("over_limit_days >= 0 AND (over_limit_days = 0) = (over_limit_day IS NULL)",
                        name="ck_steam_signin_facts_over_limit"),
        Index("ix_steam_signin_facts_last_seen", "last_seen_at"),
    )


class SteamFamilyShare(Base):
    """One row per account, key id and owner mark: a keyed code of the
    account that lent a borrowed copy (never its id), with the first and last
    sign-in that read it."""
    __tablename__ = "steam_family_shares"

    steam_id = Column(Text, primary_key=True)
    key_id = Column(Text, primary_key=True)
    owner_mark = Column(LargeBinary, primary_key=True)
    first_seen_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    last_seen_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))

    __table_args__ = (
        CheckConstraint("steam_id ~ '^[0-9]{1,20}$'", name="ck_steam_family_shares_steam_id"),
        CheckConstraint("key_id ~ '^[0-9a-f]{12}$'", name="ck_steam_family_shares_key_id"),
        CheckConstraint("octet_length(owner_mark) = 32", name="ck_steam_family_shares_owner_mark"),
        CheckConstraint("last_seen_at >= first_seen_at", name="ck_steam_family_shares_seen"),
        Index("ix_steam_family_shares_owner", "key_id", "owner_mark"),
        Index("ix_steam_family_shares_last_seen", "last_seen_at"),
    )


class ConnMarker(Base):
    """One row per account, UTC day, key id and address code: keyed codes of
    the address and of its network block (never the address), the family (4
    or 6), the connection class word, and the first and last sign-in of that
    day from it."""
    __tablename__ = "conn_markers"

    steam_id = Column(Text, primary_key=True)
    day = Column(Date, primary_key=True, server_default=text("CAST((now() AT TIME ZONE 'UTC') AS date)"))
    key_id = Column(Text, primary_key=True)
    addr_mark = Column(LargeBinary, primary_key=True)
    block_mark = Column(LargeBinary, nullable=False)
    family = Column(SmallInteger, nullable=False)
    conn_class = Column(String(8), nullable=False, server_default=text("'unknown'"))
    first_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    last_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))

    __table_args__ = (
        CheckConstraint("steam_id ~ '^[0-9]{1,20}$'", name="ck_conn_markers_steam_id"),
        CheckConstraint("key_id ~ '^[0-9a-f]{12}$'", name="ck_conn_markers_key_id"),
        CheckConstraint("octet_length(addr_mark) = 32", name="ck_conn_markers_addr_mark"),
        CheckConstraint("octet_length(block_mark) = 32", name="ck_conn_markers_block_mark"),
        CheckConstraint("family IN (4, 6)", name="ck_conn_markers_family"),
        CheckConstraint("conn_class IN ('none', 'hosting', 'vpn', 'relay', 'tor', 'unknown')",
                        name="ck_conn_markers_conn_class"),
        CheckConstraint("last_at >= first_at", name="ck_conn_markers_seen"),
        Index("ix_conn_markers_addr", "key_id", "addr_mark", "day", "steam_id"),
        Index("ix_conn_markers_block", "key_id", "block_mark", "day", "steam_id"),
        Index("ix_conn_markers_last_at", "last_at"),
    )


# -- Records kept for an account under an active ban (migration 431) ---------
# Declared to match 431_ban_links.sql column for column, constraints and
# indexes included (test_alt_ban_migration_pg.py holds the columns equal).
# The api reads and writes these tables with SQL text only; no foreign key,
# for 427's reasons.

class BanRegion(Base):
    """One row per account, region and connection class: the region of a
    verified connection in plain words (a country, or a country and its
    first subdivision; never a city, a postcode or a coordinate), the class
    word, and the first and last sign-in that read it. Written only for an
    account under an active ban."""
    __tablename__ = "ban_regions"

    steam_id = Column(Text, primary_key=True)
    region = Column(Text, primary_key=True)
    conn_class = Column(String(8), primary_key=True, server_default=text("'unknown'"))
    first_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    last_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))

    __table_args__ = (
        CheckConstraint("steam_id ~ '^[0-9]{1,20}$'", name="ck_ban_regions_steam_id"),
        CheckConstraint("char_length(region) BETWEEN 1 AND 130 AND region !~ '[\\x01-\\x1f\\x7f-\\x9f]'",
                        name="ck_ban_regions_region"),
        CheckConstraint("conn_class IN ('none', 'hosting', 'vpn', 'relay', 'tor', 'unknown')",
                        name="ck_ban_regions_conn_class"),
        CheckConstraint("last_at >= first_at", name="ck_ban_regions_seen"),
        Index("ix_ban_regions_last_at", "last_at"),
    )


class BanLinkNotice(Base):
    """One row per pair of a banned account and another account that
    recorded the same address code: when the pair was found, and when its
    admin notice was posted (NULL until then). No connection fact."""
    __tablename__ = "ban_link_notices"

    banned_steam_id = Column(Text, primary_key=True)
    other_steam_id = Column(Text, primary_key=True)
    noticed_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    posted_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint("banned_steam_id ~ '^[0-9]{1,20}$'", name="ck_ban_link_notices_banned_steam_id"),
        CheckConstraint("other_steam_id ~ '^[0-9]{1,20}$'", name="ck_ban_link_notices_other_steam_id"),
        CheckConstraint("banned_steam_id <> other_steam_id", name="ck_ban_link_notices_two"),
        Index("ix_ban_link_notices_other", "other_steam_id"),
        Index("ix_ban_link_notices_unposted", "noticed_at", postgresql_where=text("posted_at IS NULL")),
    )


class BanNoticeDay(Base):
    """One row per UTC day: how many admin notices of linked accounts
    committed on that day (at most 20). It names no account; account
    deletion and the retention pass do not name it, and the notice pass
    removes its days older than two. A post takes its slot by one statement
    that adds one only while the count is under 20
    (main._BAN_NOTICE_SLOT_SQL), in the post's own transaction, so a post
    that does not commit takes none."""
    __tablename__ = "ban_notice_days"

    day = Column(Date, primary_key=True)
    posts = Column(Integer, nullable=False)

    __table_args__ = (
        CheckConstraint("posts BETWEEN 1 AND 20", name="ck_ban_notice_days_posts"),
    )


class BanSession(Base):
    """BAN-MAIL-1 (migration 430, BAN-R1): the ban session of an account
    under an active ban, minted by POST /api/v1/auth/steam/banned after Steam
    verified the ticket, and read by exactly three routes (GET /api/v1/ban/me,
    POST and GET /api/v1/ban/appeal) through main._ban_caller, from the
    X-Ban-Token header. At most one row per account (the mint replaces it);
    only sha256(token) is stored. A row opens the three routes only while its
    ban_id names the account's active ban and expires_at is ahead; no other
    route reads this table. The account deletion removes the account's row."""
    __tablename__ = "ban_sessions"

    steam_id = Column(String(20), primary_key=True)
    token_hash = Column(String(64), nullable=False)
    ban_id = Column(UUID(as_uuid=True), ForeignKey("player_bans.id", ondelete="CASCADE", name="fk_ban_sessions_ban"),
                    nullable=False)
    issued_at = Column(DateTime(timezone=True), nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_ban_sessions_token_hash"),
        Index("ix_ban_sessions_ban", "ban_id"),
    )

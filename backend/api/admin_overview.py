"""The admin pages' reads (ADMIN-OVERVIEW-1): the statements, the grouping of
the moderator words and the assembly. main.py holds the three handlers and
nothing else of them:

  GET /api/v1/admin/overview     build(), kept 20 s in the process (shared_overview())
  GET /api/v1/admin/bans/ended   ended_bans()
  GET /api/v1/admin/player-file  player_file()

and the loop that writes activity_hourly (migration 432), activity_loop().

One block of keys is one statement, so the numbers of a block are of one
moment. Every time bucket is UTC. Every statement is bounded by an index, a
limit, a window or a small table, the usual share's read of the ranked rows of
matches apart (SQL_USUAL), and runs under the caller's transaction-local
statement_timeout. What a small table was is the day's count: on the primary
on 25 Nov 2026 the largest table that a statement other than SQL_USUAL read
whole was players, 7086 rows (SQL_DAYS, for new_players). A null is one of
two things: not measured by this server
(`online` on the standby, which holds no presence map), or measured and none
(an active ban's end, an hour without a reading). A bucket with nothing in it
is 0, a measured zero. No answer of this module holds a network address.

Where the numbers come from: the tables, but `online` and the online half of
`presence`, which are the presence map of the process that answers (the
primary's; null on the standby, which holds none), and `maintenance`, that
process's switch. This module imports nothing of main; what it needs of it is
handed in by the handlers.

new_players counts the live accounts by the UTC day of their sign-in stamp
(players.steam_auth_seen_at). The server writes the stamp once, at a verified
sign-in that finds the account's row. An account whose row is made after its
sign-in has no stamp, and is in no day's count, until its next verified
sign-in; for a request that proves no session the session check may write it
earlier (main._check_steam_session says when).
"""
from __future__ import annotations

import asyncio
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

import modlog
from models import RANKED_DCS_BACK_JOIN, RANKED_DCS_SQL, player_ban_active_sql

BUILD = 1
KEEP_S = 20.0            # how long one overview answer is kept and shared
WAIT_S = 6.0             # how long a request waits for the one builder
DAYS, HOURS, MONTHS = 30, 168, 12
VERSION_WORDS, VERSION_LEN = 8, 16
LOG_ROWS = 10
FILE_ROWS = 20
USUAL_KEEP_S = 600.0     # the middle disconnect share moves slowly
USUAL_MIN_GAMES = 20
REPORT_TEXT = 200        # the length a player report's text is cut at

# ── The moderator words, each in exactly one group ───────────────────────────
# A day's moderator actions by group. Every word of modlog.ACTIONS stands in
# exactly one group and the reads (modlog.READ_ACTIONS) in none; a test walks
# the list. A stored word outside modlog.ACTIONS counts as m_other.
ACTION_GROUPS: dict[str, frozenset] = {
    "m_bans": frozenset({"ban", "ban_length", "ban_repeat"}),
    "m_mutes": frozenset({"chat_mute", "chat_automute", "chat_mute_msg"}),
    "m_deleted": frozenset({"chat_delete", "chat_purge_user", "chat_purge_channel"}),
    "m_results": frozenset({"resolve_team_series", "flag_review", "flag_restoration_completed",
                            "record_exclude", "quarantine_accept", "quarantine_discard",
                            "quarantine_credit", "pc_trade_review_mark", "noshow_decide",
                            "bracket_games_void", "tournament_advance"}),
    "m_reversed": frozenset({"reverse_series", "reverse_match", "reverse_team_series",
                             "pc_trade_reverse"}),
    "m_other": frozenset({"ban_rate_blocked", "unban", "chat_unmute", "chat_unmute_bridge",
                          "chat_lockdown", "chat_spam_pattern", "modcase_act", "player_reports_close", "mail_broadcast",
                          "mail_bulk_grant", "mail_bulk_grant_revoke", "grant_achievement",
                          "team_glicko_rebuild", "pc_portrait_clear", "pc_snapshot", "ffa_g3_seat",
                          "artist-set", "item-artist", "cosmetic-approve", "cosmetic-deny",
                          "cosmetic-placement-approve", "cosmetic-placement-deny", "i18n_grant",
                          "alert_create", "alert_revoke", "operator_key_issue",
                          "operator_key_revoke", "read_gate_mode", "own_test_build", "ban_details",
                          "pc_trade_gold_pause",
                          "pc_trade_review_params", "admin_add", "admin_remove"}),
}
_GROUP_OF = {w: g for g, words in ACTION_GROUPS.items() for w in words}
GAME_KEYS = ("g_ranked", "g_2v2", "g_1v2", "g_ffa", "g_casual")


def group_of(word: str):
    """The group a stored action word is counted in; None for a read."""
    if word in modlog.READ_ACTIONS:
        return None
    return _GROUP_OF.get(word, "m_other")


# ── The statements ───────────────────────────────────────────────────────────

# The players waiting in each queue, fresh by the rule of that queue's own page:
# 30 s for 1v1 (/queue/count), 90 s for 2v2 (/team/queue/count), 75 s for 1v2
# (its list). FFA has no queue: those who sit in an open lobby (/ffa/lobbies).
_QUEUE_SQL = {
    "queue_1v1": "(SELECT COUNT(*) FROM ranked_queue WHERE status = 'searching'"
                 " AND last_polled > NOW() - INTERVAL '30 seconds')",
    "queue_2v2": "(SELECT COUNT(*) FROM team_queue WHERE status = 'searching'"
                 " AND last_polled > NOW() - INTERVAL '90 seconds')",
    "queue_1v2": "(SELECT COUNT(*) FROM ovt_queue WHERE status = 'searching'"
                 " AND last_polled > NOW() - INTERVAL '75 seconds')",
    "queue_ffa": "(SELECT COUNT(*) FROM ffa_queue q JOIN ffa_lobbies l ON l.id = q.series_id WHERE q.status = 'lobby'"
                 " AND l.status = 'open' AND q.last_polled > NOW() - INTERVAL '75 seconds')",
}

# A game whose live state the server holds: a spectate_games row not ended
# whose last attest is fresh (the rule of /spectate/games).
_LIVE_GAME_SQL = ("ended_at IS NULL AND last_attest_at >"
                  " NOW() - make_interval(secs => CAST(:fresh AS double precision))")

SQL_NOW = (
    "SELECT " + ", ".join(f"{sql} AS {key}" for key, sql in _QUEUE_SQL.items()) + ","
    " (SELECT COUNT(*) FROM spectate_games WHERE " + _LIVE_GAME_SQL + ") AS live_games,"
    " (SELECT COUNT(*) FROM player_bans pb WHERE " + player_ban_active_sql("pb") + ") AS active_bans,"
    " (SELECT COUNT(*) FROM player_bans pb WHERE " + player_ban_active_sql("pb") +
    "    AND pb.expires_at <= NOW() + INTERVAL '168 hours') AS bans_ending_7d,"
    " (SELECT COUNT(*) FROM chat_mutes m WHERE m.revoked_at IS NULL"
    "    AND (m.expires_at IS NULL OR m.expires_at > NOW())) AS chat_mutes,"
    " (SELECT COUNT(*) FROM bridge_mutes b WHERE b.revoked_at IS NULL"
    "    AND (b.expires_at IS NULL OR b.expires_at > NOW())) AS bridge_mutes,"
    " (SELECT s.value FROM runtime_settings s WHERE s.key = 'chat_lockdown') AS lockdown,"
    " (SELECT a.message FROM admin_alerts a WHERE a.revoked_at IS NULL"
    "    AND (a.expires_at IS NULL OR a.expires_at > NOW())"
    "  ORDER BY a.created_at DESC, a.id DESC LIMIT 1) AS alert"
)

# What waits for a moderator, and since when the oldest one waits. Each
# predicate is its own list's (the flag list shows 1v1 games: a flag on a 2v2
# or FFA game names no match and is not counted here). Player reports: the open ones, the open_total of
# the signed report list (player_reports.COUNTS_SQL), read by migration 407's
# index ix_player_reports_status_time.
SQL_WAITING = (
    "SELECT rep.n AS wait_player_reports, rep.at AS wait_player_reports_at,"
    "       bug.n AS wait_bug_reports, bug.at AS wait_bug_reports_at,"
    "       held.n AS wait_held, held.at AS wait_held_at,"
    "       flag.n AS wait_flagged, flag.at AS wait_flagged_at,"
    "       mail.n AS wait_mail_reports, mail.at AS wait_mail_reports_at,"
    "       cos.n AS wait_cosmetics, cos.at AS wait_cosmetics_at"
    "  FROM (SELECT COUNT(*) AS n, MIN(created_at) AS at FROM player_reports"
    "         WHERE status = 'open') rep,"
    "       (SELECT COUNT(*) AS n, MIN(created_at) AS at FROM bug_reports"
    "         WHERE status = 'open' AND kind = 'report') bug,"
    "       (SELECT COUNT(*) AS n, MIN(created_at) AS at FROM match_report_quarantine"
    "         WHERE status = 'pending') held,"
    "       (SELECT COUNT(*) AS n, MIN(fm.created_at) AS at FROM flagged_matches fm"
    "         WHERE (fm.reviewed_at IS NULL OR fm.restoration_required) AND fm.match_id IS NOT NULL) flag,"
    "       (SELECT COUNT(*) AS n, MIN(created_at) AS at FROM moderation_cases"
    "         WHERE status = 'open') mail,"
    "       (SELECT COUNT(*) AS n, MIN(COALESCE(cs.placement_submitted_at, cs.created_at)) AS at"
    "          FROM cosmetic_submissions cs"
    "         WHERE (cs.status = 'pending'"
    "            OR (cs.status = 'approved' AND cs.placement_status = 'pending'))) cos"
)
_WAIT_KEYS = ("player_reports", "bug_reports", "held", "flagged", "mail_reports", "cosmetics")

# The thirty days, one row per (key, day) with something in it. A game is
# counted on the UTC day of its ended_at; a voided game (invalidated_at) is
# none. A 1v1 row whose room is also in a team, 1v2 or FFA table is counted in
# that mode's table, not here, so a game in two tables is counted once.
# new_players counts the live accounts by the UTC day of their sign-in stamp
# (players.steam_auth_seen_at). The server writes the stamp once, at a
# verified sign-in that finds the account's row. An account whose row is made
# after its sign-in has no stamp, and is in no day's count, until its next
# verified sign-in; for a request that proves no session the session check may
# write it earlier (main._check_steam_session says when).
# Disconnects: the rows that record one (dc_events, casual_dc_events, and the
# 2v2 and 1v2 games that hold a disconnect); a leave from an FFA game has no
# row of its own with a time. Moderator actions: an action recorded in parts
# counts once, on its first part.
_RANGE = " >= CAST(:d0 AS timestamptz) AND {c} < CAST(:d1 AS timestamptz)"
_DAY = "CAST({c} AT TIME ZONE 'UTC' AS date)"


def _arm(key_sql: str, table: str, col: str, where: str = "TRUE") -> str:
    return (f"SELECT {key_sql} AS k, {_DAY.format(c=col)} AS d FROM {table}"
            f" WHERE {col}{_RANGE.format(c=col)} AND {where}")


SQL_DAYS = (
    "SELECT u.k, u.d, COUNT(*) AS n FROM ("
    + " UNION ALL ".join((
        _arm("CASE WHEN m.is_ranked THEN 'g_ranked' ELSE 'g_casual' END", "matches m", "m.ended_at",
             "m.invalidated_at IS NULL"
             " AND NOT EXISTS (SELECT 1 FROM team_matches t WHERE t.photon_room_id = m.photon_room_id)"
             " AND NOT EXISTS (SELECT 1 FROM ovt_matches o WHERE o.photon_room_id = m.photon_room_id)"
             " AND NOT EXISTS (SELECT 1 FROM ffa_matches f WHERE f.photon_room_id = m.photon_room_id)"),
        _arm("'g_2v2'", "team_matches tm", "tm.ended_at", "tm.invalidated_at IS NULL"),
        _arm("'g_1v2'", "ovt_matches om", "om.ended_at", "om.invalidated_at IS NULL"),
        _arm("'g_ffa'", "ffa_matches ff", "ff.ended_at", "ff.invalidated_at IS NULL"),
        _arm("'new_players'", "players p", "p.steam_auth_seen_at", "p.deleted_at IS NULL"),
        _arm("'dcs'", "dc_events de", "de.created_at"),
        _arm("'dcs'", "casual_dc_events ce", "ce.created_at"),
        _arm("'dcs'", "team_matches td", "td.dc_at", "td.dc_player_id IS NOT NULL"),
        _arm("'dcs'", "ovt_matches od", "od.dc_at", "od.dc_player_id IS NOT NULL"),
        _arm("'a/' || aa.action", "admin_actions aa", "aa.created_at",
             "COALESCE(aa.details->>'batch_part', '1') = '1'"),
    ))
    + ") u GROUP BY u.k, u.d"
)

SQL_HOURS = ("SELECT ah.hour, ah.online, ah.queue FROM activity_hourly ah"
             " WHERE ah.hour >= CAST(:h0 AS timestamptz) AND ah.hour <= CAST(:h1 AS timestamptz)")

# Bans written in a month: the rows, by their start. A length change updates
# its row and writes none.
SQL_MONTHS = ("SELECT to_char(pb.banned_at AT TIME ZONE 'UTC', 'YYYY-MM') AS m, COUNT(*) AS n"
              "  FROM player_bans pb WHERE pb.banned_at >= CAST(:m0 AS timestamptz)"
              " GROUP BY 1")

# The version on the account's row (the one its client last sent with a proven
# identity), for the live accounts that hold a sign-in of the last seven days
# in the server's session table (steam_sessions); a ban removes an account's
# sessions, so an account banned in those days is not counted until its next
# sign-in.
SQL_VERSIONS = (
    "SELECT p.mod_version AS v, COUNT(*) AS n FROM players p"
    " WHERE p.deleted_at IS NULL AND p.mod_version IS NOT NULL AND p.mod_version <> ''"
    "   AND EXISTS (SELECT 1 FROM steam_sessions s WHERE s.steam_id = p.steam_id"
    "                AND s.issued_at >= CAST(:w0 AS timestamptz))"
    " GROUP BY p.mod_version"
)

# The bans that are not active by the one definition, newest end first, and
# how many they are, in one statement. A ban ends at the earlier of its lift
# and its expiry. It ran out when no lift stands before its expiry: "replaced"
# when the writer of the next ban closed the row (:closer), else "ended". Any
# other end is an admin's lift of an active ban. Reads player_bans whole (one
# row on the primary on 24 Nov 2026, 0.3 ms).
_ENDED_AT_SQL = "LEAST({a}.unbanned_at, {a}.expires_at)"
_ENDED_HOW_SQL = (
    "CASE WHEN {a}.expires_at IS NOT NULL AND ({a}.unbanned_at IS NULL OR {a}.unbanned_at >= {a}.expires_at)"
    " THEN CASE WHEN {a}.unbanned_by_steam_id = CAST(:closer AS text) THEN 'replaced' ELSE 'ended' END"
    " ELSE 'lifted' END")


def sql_ended(search: bool) -> str:
    """The ended-bans page; `search` adds the filter of the live name, the
    name kept with the ban (player_bans.display_name_at_ban, migration 429)
    and the id (bound, its wildcards escaped by the caller), as the active
    list's; a ban's details are neither answered nor searched here. The name
    answered is the active list's: the live row's where a live row stands,
    else the kept one, else null."""
    like = ("   AND (p.display_name ILIKE CAST(:q AS text) ESCAPE '\\'"
            "    OR pb.display_name_at_ban ILIKE CAST(:q AS text) ESCAPE '\\'"
            "    OR pb.steam_id ILIKE CAST(:q AS text) ESCAPE '\\')") if search else ""
    return (
        "WITH e AS (SELECT pb.id, pb.steam_id,"
        "                  CASE WHEN p.id IS NOT NULL THEN p.display_name ELSE pb.display_name_at_ban END"
        "                  AS display_name, pb.reason, pb.banned_at, pb.expires_at,"
        "                  " + _ENDED_AT_SQL.format(a="pb") + " AS ended_at,"
        "                  " + _ENDED_HOW_SQL.format(a="pb") + " AS how,"
        "                  pb.banned_by_steam_id, pb.unbanned_by_steam_id"
        "             FROM player_bans pb"
        "             LEFT JOIN players p ON p.steam_id = pb.steam_id AND p.deleted_at IS NULL"
        "            WHERE NOT " + player_ban_active_sql("pb") + like + ")"
        " SELECT (SELECT COUNT(*) FROM e) AS total, pg.*, b.display_name AS banned_by_name,"
        "        x.display_name AS ended_by_name"
        "   FROM (SELECT 1) one"
        "   LEFT JOIN (SELECT * FROM e ORDER BY e.ended_at DESC, e.id DESC"
        "               LIMIT CAST(:lim AS integer) OFFSET CAST(:off AS integer)) pg ON TRUE"
        "   LEFT JOIN players b ON b.steam_id = pg.banned_by_steam_id"
        "   LEFT JOIN players x ON x.steam_id = pg.unbanned_by_steam_id"
        "  ORDER BY pg.ended_at DESC, pg.id DESC")


# last_seen: the later of the player's own last contact and the end of their
# newest 1v1 game. A player without the mod never calls this server, and a
# report of another player does not move players.last_seen.
SQL_FILE_PLAYER = (
    "SELECT p.id, p.display_name, p.deleted_at, p.first_seen, p.mod_version, p.total_xp,"
    "       GREATEST(p.last_seen, (SELECT MAX(g.ended_at) FROM matches g WHERE g.player1_id = p.id),"
    "                (SELECT MAX(g.ended_at) FROM matches g WHERE g.player2_id = p.id)) AS last_seen,"
    "       " + RANKED_DCS_SQL + " AS dcs, gr.rating,"
    "       EXISTS (SELECT 1 FROM player_bans pb WHERE pb.steam_id = CAST(:sid AS text)) AS has_ban,"
    "       EXISTS (SELECT 1 FROM spectate_games WHERE " + _LIVE_GAME_SQL +
    "                 AND CAST(:sid AS text) = ANY(string_to_array(roster, ','))) AS in_game"
    "  FROM (SELECT 1) one"
    "  LEFT JOIN players p ON p.steam_id = CAST(:sid AS text)" + RANKED_DCS_BACK_JOIN +
    "  LEFT JOIN glicko_ratings gr ON gr.player_id = p.id"
)

# The player's 1v1 games (the matches rows the stats page counts), the decided
# ranked series and legacy ranked games its win and loss numbers are made of
# (neither a voided game nor a voided series: REVERSALS 5),
# the held reports that name them, the series of theirs that a moderator
# reversed (the moderator log's records of it), and the different players who
# reported them in the last 30 days, the signed report list's reporters_30d
# (30 times 24 hours, player_report_rules.REPORTED_COUNT_DAYS; by migration
# 407's index ix_player_reports_reported_time). By the player's indexes of
# matches; ranked_series is read whole. On the primary on 24 Nov 2026, the
# busiest player by disconnects, 1416 of his games: 15 to 30 ms with its pages
# in memory, 555 ms on the first run of the day's connection.
SQL_FILE_NUMBERS = (
    "SELECT g.ranked, g.casual, g.legacy, s.decided, h.held, r.reversed, w.reporters"
    "  FROM (SELECT COUNT(*) FILTER (WHERE m.is_ranked) AS ranked,"
    "               COUNT(*) FILTER (WHERE NOT m.is_ranked) AS casual,"
    "               COUNT(*) FILTER (WHERE m.is_ranked AND m.series_id IS NULL"
    "                                  AND m.winner_id IS NOT NULL) AS legacy"
    "          FROM matches m"
    "         WHERE (m.player1_id = CAST(:pid AS uuid) OR m.player2_id = CAST(:pid AS uuid))"
    "           AND m.invalidated_at IS NULL) g,"
    "       (SELECT COUNT(*) AS decided FROM ranked_series rs"
    "         WHERE rs.status = 'completed' AND rs.winner_id IS NOT NULL AND rs.invalidated_at IS NULL"
    "           AND (rs.player1_id = CAST(:pid AS uuid) OR rs.player2_id = CAST(:pid AS uuid))) s,"
    "       (SELECT COUNT(*) AS held FROM match_report_quarantine q"
    "         WHERE q.status = 'pending' AND q.player_ids @> ARRAY[CAST(:pid AS uuid)]) h,"
    "       (SELECT COUNT(DISTINCT COALESCE(CAST(aa.target_series_id AS text), CAST(aa.id AS text)))"
    "               AS reversed FROM admin_actions aa"
    "         WHERE aa.affected_steam_ids @> ARRAY[CAST(:sid AS text)]"
    "           AND aa.action IN ('reverse_series', 'reverse_team_series')) r,"
    "       (SELECT COUNT(DISTINCT pr.reporter_id) AS reporters FROM player_reports pr"
    "         WHERE pr.reported_id = CAST(:pid AS uuid)"
    "           AND pr.created_at > NOW() - (30 * INTERVAL '24 hours')) w"
)

# The middle disconnect share of every live player with at least
# USUAL_MIN_GAMES ranked 1v1 games: the share of SQL_FILE_NUMBERS, for all.
# Because the number is one of all players, it reads matches whole for its
# ranked rows (23794 rows read, 6159 of them ranked, on the primary on 25 Nov
# 2026) and ranked_series whole (3103 rows that day), each twice in its one
# statement, 23.7 to 23.8 ms by EXPLAIN in two runs; the answer is kept
# USUAL_KEEP_S.
SQL_USUAL = (
    "SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY x.share) AS usual FROM ("
    " SELECT CAST(" + RANKED_DCS_SQL + " AS double precision)"
    "        / NULLIF(COALESCE(s.n, 0) + g.legacy + " + RANKED_DCS_SQL + ", 0) AS share"
    "   FROM (SELECT u.pid, COUNT(*) FILTER (WHERE u.series_id IS NULL AND u.winner_id IS NOT NULL) AS legacy"
    "           FROM (SELECT m.player1_id AS pid, m.series_id, m.winner_id FROM matches m"
    "                  WHERE m.is_ranked AND m.invalidated_at IS NULL"
    "                 UNION ALL"
    "                 SELECT m.player2_id, m.series_id, m.winner_id FROM matches m"
    "                  WHERE m.is_ranked AND m.invalidated_at IS NULL) u"
    "          GROUP BY u.pid HAVING COUNT(*) >= CAST(:min_games AS integer)) g"
    "   JOIN players p ON p.id = g.pid AND p.deleted_at IS NULL" + RANKED_DCS_BACK_JOIN +
    "   LEFT JOIN (SELECT v.pid, COUNT(*) AS n"
    "                FROM (SELECT rs.player1_id AS pid FROM ranked_series rs"
    "                       WHERE rs.status = 'completed' AND rs.winner_id IS NOT NULL AND rs.invalidated_at IS NULL"
    "                      UNION ALL"
    "                      SELECT rs.player2_id FROM ranked_series rs"
    "                       WHERE rs.status = 'completed' AND rs.winner_id IS NOT NULL AND rs.invalidated_at IS NULL) v"
    "               GROUP BY v.pid) s ON s.pid = p.id) x"
)

# The player's bans (every one; an active one's how is "active" and its end
# null), chat mutes and the player reports that name them, of every status as in
# the signed report list, newest first, at most FILE_ROWS of each; `total` counts
# all there are of the kind. A report's row holds its time, its reason (in `how`)
# and its text, never its reporter.
SQL_FILE_RECORD = (
    "SELECT r.*, n.display_name AS by_name FROM ("
    "(SELECT 'ban' AS kind, pb.id::text AS rid, pb.banned_at AS at, pb.expires_at AS until,"
    "        CASE WHEN " + player_ban_active_sql("pb") + " THEN NULL"
    "             ELSE " + _ENDED_AT_SQL.format(a="pb") + " END AS ended_at,"
    "        CASE WHEN " + player_ban_active_sql("pb") + " THEN 'active'"
    "             ELSE " + _ENDED_HOW_SQL.format(a="pb") + " END AS how,"
    "        pb.reason AS reason, pb.banned_by_steam_id AS by_id, COUNT(*) OVER () AS total"
    "   FROM player_bans pb WHERE pb.steam_id = CAST(:sid AS text)"
    "  ORDER BY pb.banned_at DESC, pb.id DESC LIMIT CAST(:lim AS integer))"
    " UNION ALL "
    "(SELECT 'mute', m.id::text, m.created_at, m.expires_at, m.revoked_at, NULL, m.reason, m.muted_by_steam_id,"
    "        COUNT(*) OVER ()"
    "   FROM chat_mutes m WHERE m.steam_id = CAST(:sid AS text)"
    "  ORDER BY m.created_at DESC, m.id DESC LIMIT CAST(:lim AS integer))"
    " UNION ALL "
    "(SELECT 'report', pr.id::text, pr.created_at, NULL, NULL, pr.reason, pr.details, NULL, COUNT(*) OVER ()"
    "   FROM player_reports pr"
    "  WHERE pr.reported_id = (SELECT rd.id FROM players rd WHERE rd.steam_id = CAST(:sid AS text))"
    "  ORDER BY pr.created_at DESC, pr.id DESC LIMIT CAST(:lim AS integer))) r"
    "  LEFT JOIN players n ON n.steam_id = r.by_id"
    " ORDER BY r.kind, r.at DESC, r.rid DESC"
)

# The loop's one statement: the running hour keeps its largest readings.
SQL_READING = (
    "INSERT INTO activity_hourly (hour, online, queue)"
    " SELECT date_trunc('hour', NOW() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC',"
    "        CAST(:online AS integer), CAST(" + " + ".join(_QUEUE_SQL.values()) + " AS integer)"
    " ON CONFLICT (hour) DO UPDATE SET online = GREATEST(activity_hourly.online, EXCLUDED.online),"
    " queue = GREATEST(activity_hourly.queue, EXCLUDED.queue), updated_at = NOW()"
)
KEEP_DAYS = 400
PRUNE_ROWS = 500
# 9600 hours: 400 days of 24 hours, whatever the session's time zone.
SQL_PRUNE = (
    "DELETE FROM activity_hourly WHERE hour IN ("
    "SELECT ah.hour FROM activity_hourly ah WHERE ah.hour < NOW() - INTERVAL '9600 hours'"
    " ORDER BY ah.hour LIMIT CAST(:rows AS integer))"
)
assert KEEP_DAYS * 24 == 9600


# ── Small shapes ─────────────────────────────────────────────────────────────

def iso(value) -> str | None:
    """A time as UTC ISO 8601 with a trailing Z, or None."""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def day_axis(now: datetime) -> list:
    """The thirty UTC dates, oldest first, today the last."""
    today = now.astimezone(timezone.utc).date()
    return [today - timedelta(days=i) for i in range(DAYS - 1, -1, -1)]


def hour_axis(now: datetime) -> list:
    """The 168 whole UTC hours, oldest first, the running hour the last."""
    last = now.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)
    return [last - timedelta(hours=i) for i in range(HOURS - 1, -1, -1)]


def month_axis(now: datetime) -> list:
    """The twelve UTC months as 'YYYY-MM', oldest first, the running one last."""
    n = now.astimezone(timezone.utc)
    first = n.year * 12 + n.month - 1
    return [f"{i // 12:04d}-{i % 12 + 1:02d}" for i in range(first - MONTHS + 1, first + 1)]


def _midnight(day) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=timezone.utc)


def average7(series: list) -> float:
    """The mean of the seven full days before today, one decimal."""
    return round(sum(series[-8:-1]) / 7, 1)


def version_words(rows) -> tuple[list, list]:
    """(words, players) from (version, count) rows: the most used first, a
    word over VERSION_LEN characters counted as "other", at most
    VERSION_WORDS words, "other" last when anything stands under it."""
    named, other = {}, 0
    for v, n in rows:
        if len(v) > VERSION_LEN or v == "other":
            other += int(n)
        else:
            named[v] = named.get(v, 0) + int(n)
    ordered = sorted(named.items(), key=lambda kv: (-kv[1], kv[0]))
    room = VERSION_WORDS - (1 if other or len(ordered) > VERSION_WORDS else 0)
    other += sum(n for _, n in ordered[room:])
    ordered = ordered[:room]
    if other:
        ordered.append(("other", other))
    return [v for v, _ in ordered], [n for _, n in ordered]


def _log_filter(limit: int, player=None) -> dict:
    """The moderator log's own filter: newest first, the reads left out."""
    return {"player": player, "actions": [], "actor": None, "q": None, "since": None, "until": None,
            "sort": "time", "dir": "desc", "limit": limit, "after": None, "include_reads": False}


def _share(dcs: int, decided: int):
    """Disconnects over (decided ranked results + disconnects), the player
    page's leave share, as a fraction of four decimals; None with neither."""
    whole = dcs + decided
    return round(dcs / whole, 4) if whole else None


# ── The overview ─────────────────────────────────────────────────────────────

async def build(db, *, online, maintenance: bool, log, fresh_s: int, now: datetime | None = None) -> dict:
    """The overview's answer (the contract's keys). `online` is the count the
    players see, or None where no presence map is held; `log` is the
    moderator log's own read; `fresh_s` its age limit of a live game."""
    now = now or datetime.now(timezone.utc)
    days, hours, months = day_axis(now), hour_axis(now), month_axis(now)
    out = {"now": iso(now), "build": BUILD, "online": online}

    r = (await db.execute(text(SQL_NOW), {"fresh": fresh_s})).mappings().one()
    for key in _QUEUE_SQL:
        out[key] = int(r[key])
    out["live_games"] = int(r["live_games"])
    out["active_bans"] = int(r["active_bans"])
    out["bans_ending_7d"] = int(r["bans_ending_7d"])
    out["active_mutes"] = int(r["chat_mutes"]) + int(r["bridge_mutes"])

    series = {k: [0] * DAYS for k in (*GAME_KEYS, "new_players", "dcs", *ACTION_GROUPS)}
    at = {d: i for i, d in enumerate(days)}
    for row in (await db.execute(text(SQL_DAYS), {
            "d0": _midnight(days[0]), "d1": _midnight(days[-1]) + timedelta(days=1)})).mappings().all():
        key = group_of(row["k"][2:]) if row["k"].startswith("a/") else row["k"]
        if key is not None and row["d"] in at:
            series[key][at[row["d"]]] += int(row["n"])
    games = [sum(series[k][i] for k in GAME_KEYS) for i in range(DAYS)]
    out["games_today"], out["games_avg7"] = games[-1], average7(games)
    out["dc_today"], out["dc_avg7"] = series["dcs"][-1], average7(series["dcs"])
    out["lockdown"] = 1 if str(r["lockdown"] or "").strip() == "1" else 0
    out["alert"] = r["alert"] or ""
    out["maintenance"] = 1 if maintenance else 0

    w = (await db.execute(text(SQL_WAITING))).mappings().one()
    for key in _WAIT_KEYS:
        out["wait_" + key] = int(w["wait_" + key])
        out[f"wait_{key}_at"] = iso(w[f"wait_{key}_at"])

    out["days"] = [d.isoformat() for d in days]
    out.update(series)

    got = {row["hour"].astimezone(timezone.utc): row for row in (await db.execute(text(SQL_HOURS), {
        "h0": hours[0], "h1": hours[-1]})).mappings().all()}
    out["hours"] = [iso(h) for h in hours]
    out["h_online"] = [int(got[h]["online"]) if h in got else None for h in hours]
    out["h_queue"] = [int(got[h]["queue"]) if h in got else None for h in hours]

    y, m = (int(x) for x in months[0].split("-"))
    by_month = {row["m"]: int(row["n"]) for row in (await db.execute(text(SQL_MONTHS), {
        "m0": datetime(y, m, 1, tzinfo=timezone.utc)})).mappings().all()}
    out["months"] = months
    out["b_month"] = [by_month.get(x, 0) for x in months]

    out["versions"], out["version_players"] = version_words([
        (row["v"], row["n"]) for row in (await db.execute(text(SQL_VERSIONS), {
            "w0": now - timedelta(days=7)})).mappings().all()])

    # `last` is the log's own read (main._modlog_answer) with no player and no
    # time. Its one statement counts every row of admin_actions that is no read
    # beside its page of LOG_ROWS, so it reads admin_actions whole (151 rows on
    # the primary on 25 Nov 2026, 0.7 ms by EXPLAIN with this filter); the page
    # is taken by ix_admin_actions_created. The overview uses the page alone.
    answer = await log(db, _log_filter(LOG_ROWS))
    out["last"] = [{"at": x["at"], "actor": x["actor_name"] or "", "action": x["action_label"],
                    "who": ", ".join(p["name"] for p in x["players"] if p["name"]),
                    "why": x["reason"] or ""} for x in answer["rows"]]
    return out


class Unavailable(Exception):
    """The one builder did not finish inside a waiter's bound."""


_kept: dict = {"at": None, "body": None}
_builder: dict = {"loop": None, "lock": None}


def _builder_lock() -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    if _builder["loop"] is not loop:
        _builder["loop"], _builder["lock"] = loop, asyncio.Lock()
    return _builder["lock"]


def _fresh(clock) -> bool:
    return _kept["at"] is not None and clock() - _kept["at"] < KEEP_S


async def shared_overview(make, *, wait_s: float = WAIT_S, clock=time.monotonic) -> dict:
    """The kept answer while it is younger than KEEP_S, else the answer of
    `make()`, built by one caller at a time; the others wait for it at most
    `wait_s` (Unavailable past it). A build that fails clears the kept
    answer and its time, so nothing is kept after it and the next call
    builds."""
    if _fresh(clock):
        return _kept["body"]
    lock = _builder_lock()
    try:
        await asyncio.wait_for(lock.acquire(), wait_s)
    except asyncio.TimeoutError:
        raise Unavailable("builder busy")
    try:
        if _fresh(clock):
            return _kept["body"]
        started = clock()
        try:
            body = await make()
        except BaseException:
            _kept["at"], _kept["body"] = None, None
            raise
        _kept["at"], _kept["body"] = started, body
        return body
    finally:
        lock.release()


# ── The ended bans ───────────────────────────────────────────────────────────

async def ended_bans(db, *, limit: int, offset: int, search: str, closer: str, actor_name) -> dict:
    """The bans that are not active, newest end first. `how`: ended, it ran
    out and nothing closed its row; replaced, it ran out and the writer of the
    next ban closed its row (`closer`, its system word); lifted, an admin
    ended it while it was active, and ended_by_name is that admin (null for
    the two others). ended_at is the earlier of the lift and the expiry.
    display_name is the live account's where a live account stands, else the
    name kept with the ban (migration 429), else null; the search finds a row
    by either name or by the id, never by the ban's details."""
    params = {"lim": limit, "off": offset, "closer": closer}
    if search:
        params["q"] = "%" + search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    rows = (await db.execute(text(sql_ended(bool(search))), params)).mappings().all()

    def by(sid, name):
        return actor_name(sid, {sid: name}, {}) if sid else None

    return {"bans": [{
        "ban_id": str(r["id"]), "steam_id": r["steam_id"], "display_name": r["display_name"],
        "reason": r["reason"], "banned_at": iso(r["banned_at"]),
        "banned_by_name": by(r["banned_by_steam_id"], r["banned_by_name"]),
        "expires_at": iso(r["expires_at"]), "ended_at": iso(r["ended_at"]), "how": r["how"],
        "ended_by_name": by(r["unbanned_by_steam_id"], r["ended_by_name"]) if r["how"] == "lifted" else None,
    } for r in rows if r["id"] is not None], "total": int(rows[0]["total"])}


# ── One player ───────────────────────────────────────────────────────────────

_usual: dict = {"at": None, "value": None}
_usual_guard: dict = {"loop": None, "lock": None}


def _usual_lock() -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    if _usual_guard["loop"] is not loop:
        _usual_guard["loop"], _usual_guard["lock"] = loop, asyncio.Lock()
    return _usual_guard["lock"]


def _usual_fresh(clock) -> bool:
    return _usual["at"] is not None and clock() - _usual["at"] < USUAL_KEEP_S


async def dc_share_usual(db, clock=time.monotonic):
    """The middle disconnect share (SQL_USUAL), kept USUAL_KEEP_S in the
    process; None when no player has enough ranked games. One caller at a
    time refreshes it: a caller that finds it stale takes the lock and asks
    the freshness again once it holds the lock, so a caller that waited gets
    the value the refresh before it read and sends no statement."""
    if _usual_fresh(clock):
        return _usual["value"]
    async with _usual_lock():
        if _usual_fresh(clock):
            return _usual["value"]
        started = clock()
        v = (await db.execute(text(SQL_USUAL), {"min_games": USUAL_MIN_GAMES})).scalar()
        _usual["at"], _usual["value"] = started, None if v is None else round(float(v), 4)
        return _usual["value"]


async def player_file(db, sid: str, *, online, rank_info, level_from_xp, default_rating: float, purged,
                      log, actor_name, closer: str, fresh_s: int) -> dict | None:
    """One player's file (the contract's keys), or None for an id that no
    live account and no ban row holds. The rating, the rank, the level and
    the disconnect share of a live account are the ones the player's own page
    shows; games_ranked, games_casual, held, reversed and dc_share_usual are
    this file's own counts. The keys of a live account are null for one that
    is deleted or never was. `online` is whether the presence map of the
    process that answers holds the id, None where it holds none. Writes
    nothing. bans_total, mutes_total, reports_total and log_total count all
    there are of the four lists, of which the newest FILE_ROWS are given.

    For a live account the route sends 9 statements on a warm process: its
    timeout, the gate's roster and ban reads, SQL_FILE_PLAYER,
    SQL_FILE_NUMBERS, SQL_FILE_RECORD and the log's read (its timeout, its
    page, the names). From cold caches it sends 13: the base function
    main._rank_info adds the rank colours' read (a savepoint, its SELECT, and
    the savepoint's release, or its rollback when that SELECT fails; the file
    still answers) and dc_share_usual adds SQL_USUAL. The file of a
    deleted account whose row stands sends 8 on a warm process and 9 from
    cold caches (no numbers and no rank: dc_share_usual is called for every
    answer, rank_info for a live account alone), and the file of an id with a
    ban row and no account row 9 and 10 (main._is_steam_id_purged's read
    after SQL_FILE_PLAYER, sent when MATCH_HMAC_SECRET is set). The log's
    read adds one more when its page holds a start record of a run."""
    p = (await db.execute(text(SQL_FILE_PLAYER), {"sid": sid, "fresh": fresh_s})).mappings().one()
    live = p["id"] is not None and p["deleted_at"] is None
    if not live and not p["has_ban"]:
        return None
    account = "live" if live else (
        "deleted" if p["id"] is not None or await purged(db, sid) else "none")
    presence = None if online is None else (
        "in_game" if p["in_game"] else "online" if online else "offline")
    out = {"steam_id": sid, "display_name": p["display_name"] if live else None, "account": account,
           "presence": presence, "last_seen": iso(p["last_seen"]) if live else None,
           "first_seen": iso(p["first_seen"]) if live else None,
           "mod_version": p["mod_version"] if live else None}
    numbers = dict.fromkeys(("rating", "rank", "level", "games_ranked", "games_casual", "dc_share"))
    held = reversed_ = reporters = None
    if live:
        n = (await db.execute(text(SQL_FILE_NUMBERS), {"pid": p["id"], "sid": sid})).mappings().one()
        numbers.update({
            "rating": round(p["rating"], 1) if p["rating"] is not None else default_rating,
            "rank": (await rank_info(db, p["rating"]))[0],
            "level": level_from_xp(p["total_xp"] or 0)[0],
            "games_ranked": int(n["ranked"]), "games_casual": int(n["casual"]),
            "dc_share": _share(int(p["dcs"]), int(n["decided"]) + int(n["legacy"]))})
        reporters = int(n["reporters"])
        held, reversed_ = int(n["held"]), int(n["reversed"])
    out.update(numbers)
    out["dc_share_usual"] = await dc_share_usual(db)
    out["reports_by_players"] = reporters
    out["held"], out["reversed"] = held, reversed_
    rows = (await db.execute(text(SQL_FILE_RECORD), {
        "sid": sid, "lim": FILE_ROWS, "closer": closer})).mappings().all()

    def by(r):
        return actor_name(r["by_id"], {r["by_id"]: r["by_name"]}, {}) if r["by_id"] else None

    out["bans"] = [{"banned_at": iso(r["at"]), "ended_at": iso(r["ended_at"]), "expires_at": iso(r["until"]),
                    "how": r["how"], "reason": r["reason"], "banned_by_name": by(r)}
                   for r in rows if r["kind"] == "ban"]
    out["mutes"] = [{"at": iso(r["at"]), "until": iso(r["until"]), "revoked_at": iso(r["ended_at"]),
                     "reason": r["reason"], "by_name": by(r)} for r in rows if r["kind"] == "mute"]
    out["reports"] = [{"at": iso(r["at"]), "kind": r["how"], "text": (r["reason"] or "")[:REPORT_TEXT]}
                      for r in rows if r["kind"] == "report"]
    answer = await log(db, _log_filter(FILE_ROWS, sid))
    out["log"] = [{"at": x["at"], "actor": x["actor_name"] or "", "action": x["action_label"],
                   "why": x["reason"] or ""} for x in answer["rows"]]
    for kind in ("ban", "mute", "report"):
        out[kind + "s_total"] = next((int(r["total"]) for r in rows if r["kind"] == kind), 0)
    out["log_total"] = answer["total"]
    return out


# ── activity_hourly ──────────────────────────────────────────────────────────

LOOP_S = 60.0
PRUNE_EVERY_S = 86400.0
FAIL_LOG_S = 3600.0


async def take_reading(db, count_online) -> None:
    """One reading of the running hour (SQL_READING) with the number count_online(db) answers, committed."""
    await db.execute(text("SET LOCAL statement_timeout = '5s'"))
    online = await count_online(db)
    await db.execute(text(SQL_READING), {"online": online})
    await db.commit()


async def prune(db) -> int:
    """Remove at most PRUNE_ROWS rows older than KEEP_DAYS days, committed."""
    await db.execute(text("SET LOCAL statement_timeout = '5s'"))
    n = (await db.execute(text(SQL_PRUNE), {"rows": PRUNE_ROWS})).rowcount
    await db.commit()
    return n


async def activity_loop(count_online, *, session=None, sleep=asyncio.sleep, clock=time.monotonic) -> None:
    """The one writer of activity_hourly, started by main's lifespan on the
    PRIMARY alone (the else of its `if IS_REPLICA:`). It begins when the
    database answers, takes a reading every LOOP_S seconds with the number
    count_online(db) answers, and prunes once a day. A failure is swallowed and
    stops nothing; it is logged by its type, each kind (the first database
    answer, a reading, the prune) at most once an hour."""
    if session is None:
        from database import async_session as session
    failed_at: dict = {}

    def failed(what: str, ex: Exception) -> None:
        now = clock()
        if what not in failed_at or now - failed_at[what] >= FAIL_LOG_S:
            failed_at[what] = now
            print(f"[ACTIVITY] {what} failed: {type(ex).__name__} (this kind at most once an hour)")

    while True:
        try:
            async with session() as db:
                await db.execute(text("SELECT 1"))
            break
        except Exception as ex:
            failed("first database answer", ex)
            await sleep(LOOP_S)
    print("[ACTIVITY] hourly readings armed")
    pruned_at = None
    while True:
        try:
            async with session() as db:
                await take_reading(db, count_online)
        except Exception as ex:
            failed("reading", ex)
        if pruned_at is None or clock() - pruned_at >= PRUNE_EVERY_S:
            try:
                async with session() as db:
                    await prune(db)
                pruned_at = clock()
            except Exception as ex:
                failed("prune", ex)
        await sleep(LOOP_S)

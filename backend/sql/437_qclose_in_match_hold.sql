-- 437_qclose_in_match_hold.sql
--
-- WHAT. The store of the in-match hold (QCLOSE-1, design D8): four nullable
-- timestamp columns, no default, no index.
--   * ffa_lobbies.last_in_match_at, team_series.last_in_match_at and
--     ovt_series.last_in_match_at: the server's clock at the last in-match
--     presence ping that passed the ping's checks for that group (written by
--     presence_ping only, at most once per group per 60 s plus once per new
--     anchor).
--   * ranked_series.live_points_at: the server's clock at the last accepted
--     1v1 live-points post (written inside that post's own UPDATE).
-- Every group closer named by the design reads them: a group whose stored
-- time is later than its anchor (its last recorded game, else its creation)
-- and younger than its window W is not closed while it is younger than its
-- ceiling C.
--
-- SCHEMA ONLY. ADD COLUMN IF NOT EXISTS, nullable and without a default, so
-- each ALTER changes the catalog only and rewrites no table; a NULL reads as
-- "no ping stored", which holds nothing. A second application changes
-- nothing.
--
-- DEPLOY ORDER (learning #477): THIS FILE FIRST, alone, before the api that
-- names the columns; the api of the same lane reads and writes them, and no
-- earlier api names them, so the live api runs unchanged on this schema.
-- Rollback: rollback_437_qclose_in_match_hold.sql, run only after the api
-- that names the columns is gone from both boxes.
--
-- LOCKS. Each ALTER takes its table's ACCESS EXCLUSIVE lock for the catalog
-- change: ffa_lobbies, team_series, ovt_series, ranked_series, in that order.
-- A wait for any of them ends at lock_timeout and rolls the whole file back.
--
-- FORM (learning #1072): BEGIN, the four SET LOCAL lines, ONE DO block,
-- COMMIT. The hold bound before COMMIT is statement 25 s + idle 5 s = 30 s:
-- each lock wait ends at lock_timeout (5 s), the DO block at
-- statement_timeout (25 s), and a pause between two statements at
-- idle_in_transaction_session_timeout (5 s). PostgreSQL disables the statement
-- timer before it commits, so the COMMIT's own wait is outside those
-- settings; synchronous_commit = local keeps that COMMIT local, so it never
-- waits for a standby's confirmation. A setting that expires rolls the whole
-- file back.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $qclose437$
BEGIN
    ALTER TABLE ffa_lobbies ADD COLUMN IF NOT EXISTS last_in_match_at TIMESTAMPTZ NULL;
    ALTER TABLE team_series ADD COLUMN IF NOT EXISTS last_in_match_at TIMESTAMPTZ NULL;
    ALTER TABLE ovt_series ADD COLUMN IF NOT EXISTS last_in_match_at TIMESTAMPTZ NULL;
    ALTER TABLE ranked_series ADD COLUMN IF NOT EXISTS live_points_at TIMESTAMPTZ NULL;
END $qclose437$;

COMMIT;

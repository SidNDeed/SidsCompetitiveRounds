-- 518_deleted_account_open_series.sql
--
-- WHAT. A data migration, one statement over ranked_series: every 1v1 series
-- that stands 'active' and has a player whose account is deleted becomes
-- 'abandoned'. Such a series can never go on. No rating, gold, score or bet
-- moves, also where the player who stays leads. EVERY series of an account
-- deleted BEFORE the patch is abandoned by this statement, also a fresh one;
-- the rule of play below begins with the patch (ruled 23 Dec 2026).
--
-- THE CHECK BLOCK. The block counts the rows, changes them, and stops with
-- nothing changed when
--   - the number changed is not the number counted just before;
--   - a changed row belongs to a tournament (its flag, its tournament, or a
--     bracket match that names it), holds a rating change, or holds a bet
--     that is not settled.
-- It prints the number. The landing sheet compares it with that morning's
-- read (count-active.sql, line 01, the same condition).
--
-- A row that was invalidated before keeps its time and its reason.
--
-- DEPLOY ORDER: THIS FILE FIRST, then the api. The api ends a series that a
-- deletion leaves open by the rule of play (main._end_series_of_deleted): the
-- one who stays and leads wins, if the last game was at most 7 days before
-- the deletion and the deletion is not before 2026-12-29 00:00 UTC
-- (main.DELETED_SERIES_WIN_FROM). An api deployed first therefore abandons
-- these old series too, one by one, with the reason 'member_deleted'; this
-- file then finds none of them.
-- Rollback: rollback_518_deleted_account_open_series.sql, the api first.
--
-- FORM: BEGIN, the four SET LOCAL lines, one DO block, COMMIT. A second run
-- finds no row and changes nothing.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $m518$
DECLARE
  n_before bigint;
  n_done   bigint;
  n_bad    bigint;
  done_ids uuid[];
BEGIN
  SELECT count(*) INTO n_before
    FROM ranked_series s
    JOIN players p1 ON p1.id = s.player1_id
    JOIN players p2 ON p2.id = s.player2_id
   WHERE s.status = 'active' AND (p1.deleted_at IS NOT NULL OR p2.deleted_at IS NOT NULL);

  WITH done AS (
    UPDATE ranked_series s
       SET status = 'abandoned',
           invalidated_at = COALESCE(s.invalidated_at, now()),
           invalidation_reason = COALESCE(s.invalidation_reason, 'member_deleted_before_518')
      FROM players p1, players p2
     WHERE p1.id = s.player1_id AND p2.id = s.player2_id
       AND s.status = 'active' AND (p1.deleted_at IS NOT NULL OR p2.deleted_at IS NOT NULL)
    RETURNING s.id)
  SELECT count(*), array_agg(id) INTO n_done, done_ids FROM done;

  IF n_done <> n_before THEN
    RAISE EXCEPTION '518: % rows changed, % counted before; nothing applied', n_done, n_before;
  END IF;

  SELECT count(*) INTO n_bad
    FROM ranked_series s
   WHERE s.id = ANY(done_ids)
     AND (s.is_tournament OR s.tournament_id IS NOT NULL
          OR EXISTS (SELECT 1 FROM tournament_matches tm WHERE tm.series_id = s.id)
          OR s.p1_rating_change IS NOT NULL OR s.p2_rating_change IS NOT NULL
          OR EXISTS (SELECT 1 FROM bets b WHERE b.series_id = s.id AND b.settled_at IS NULL));
  IF n_bad <> 0 THEN
    RAISE EXCEPTION '518: % of the % rows hold an open bet, a rating change or a tournament; nothing applied',
      n_bad, n_done;
  END IF;

  RAISE NOTICE '518: % open 1v1 series of deleted accounts abandoned', n_done;
END $m518$;

COMMIT;

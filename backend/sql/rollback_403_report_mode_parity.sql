-- rollback_403_report_mode_parity.sql
-- Roll back the report-mode-parity migration (403 when written; the
-- integrator assigns the final number, and nothing below depends on it) only
-- after the api that reads and writes these columns has been rolled back.
-- NOT a release-train migration. Explicit transaction (learning #340).
-- DEPLOY ORDER: THE API FIRST (roll back the readers and writers), then this
-- file. An api from the lane fails every 2v2, 1v2 and FFA report and submit
-- once the columns are gone.
--
-- ONLY WHAT 403 MADE. 403 comments each column and the index it makes 'Made
-- by migration 403.' and ovt_match_telemetry with the longer text of
-- mark_table below, and leaves an object it met with its own comment. This
-- file compares the WHOLE comment with the text 403 writes, never a part of
-- it: a table that stood before 403 stays, with its rows, even when its
-- comment holds or ends with the same sentence. It drops ovt_match_telemetry
-- only when it carries the mark (else idx_omt_match alone, when that index
-- carries it), and each of the 11 columns only when that column carries it.
--
-- DATA. Dropping the marked table and columns DISCARDS, with no copy: every
-- point event, damage total, kill, death and death time recorded since the
-- migration in every mode, AND the whole 1v2 telemetry table, whose fps,
-- ping, hit, block and damage streams and bullets/blocks/keys/active-seconds
-- counters only exist since this migration. What stays: the match rows, the
-- 2v2 telemetry rows' pre-existing columns and the FFA player rows'
-- pre-existing columns. A deliberate, documented loss.
--
-- SEARCH PATH. As in 403: the five tables are resolved once on the
-- session's search_path (permanent tables of one schema, or the file stops),
-- and search_path is set, for this transaction only, to that schema with the
-- temporary schema last (set_config('search_path', s || ', pg_temp', true)),
-- so a bare name reaches a temporary table of the session only when the
-- schema has none. Every mark is read by the full name; the locks and the
-- drops use bare names, each only on a table, column or index whose whole
-- mark was read in the schema in the same attempt. What is dropped is of a
-- table locked since then.
--
-- LOCKS, each ACCESS EXCLUSIVE and held until COMMIT, which follows at once
-- (milliseconds on an idle box), and each only when this run drops something
-- of that table: team_matches, team_match_telemetry, ovt_matches (its columns,
-- or ovt_match_telemetry's foreign key), ovt_match_telemetry, ffa_match_players,
-- and players last (ovt_match_telemetry's foreign key's triggers). The first
-- block takes all of them, in the api's read order, before it drops anything,
-- each with NOWAIT: when one is not free the attempt ends at once, gives back
-- every lock it took (a subtransaction) and starts again 0.2 s later, at most
-- 25 times (about 5 s); then the file stops with SQLSTATE 55P03 and nothing
-- changed: run the whole file again. So no request queues behind it and it
-- never holds players while it waits for another lock. A rerun after success
-- finds no mark, drops nothing and takes no table lock. The other bounds are
-- the forward file's: statement_timeout per statement,
-- idle_in_transaction_session_timeout for a stopped runner,
-- synchronous_commit = local for the COMMIT (391 explains each).

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $r403$
DECLARE
  needed CONSTANT text[] := ARRAY['team_matches', 'team_match_telemetry', 'ovt_matches',
                                  'ffa_match_players', 'players'];
  mark   CONSTANT text := 'Made by migration 403.';
  -- 403's own text, whole; the pair rollback holds the same.
  mark_table CONSTANT text :=
    'Per-seat 1v2 telemetry (migration 403), the team_match_telemetry shape plus '
    'damage_dealt, kills, deaths, kill_timeline and death_times. Rows exist only '
    'for seats whose blob reached the reporter; NULL = not recorded (#257). '
    'Made by migration 403.';
  s      text;
  n      int;
  ns     int;
  tries  int := 0;
  drop_table boolean;
  drop_index boolean;
  cols   text[];
  tabs   text[];
  item   text;
BEGIN
  SELECT count(c.oid), count(DISTINCT c.relnamespace), min(c.relnamespace::regnamespace::text)
    INTO n, ns, s
    FROM unnest(needed) AS t(name)
    LEFT JOIN pg_class c ON c.oid = to_regclass(t.name)
                        AND c.relkind IN ('r', 'p') AND c.relpersistence = 'p';
  IF n <> cardinality(needed) OR ns <> 1 THEN
    RAISE EXCEPTION '403 rollback: % must be permanent tables of one schema on search_path % (found % of %, in % schema(s))',
      needed, current_setting('search_path'), n, cardinality(needed), ns;
  END IF;
  -- The temporary schema last: a bare name below reaches it only when the schema has none (SEARCH PATH).
  PERFORM set_config('search_path', s || ', pg_temp', true);
  LOOP
    BEGIN
      drop_table := coalesce(obj_description(to_regclass(s || '.ovt_match_telemetry'), 'pg_class') = mark_table, false);
      drop_index := NOT drop_table
                    AND coalesce(obj_description(to_regclass(s || '.idx_omt_match'), 'pg_class') = mark, false);
      SELECT coalesce(array_agg(u.t || '.' || u.c ORDER BY u.o), '{}'),
             coalesce(array_agg(DISTINCT u.t), '{}')
        INTO cols, tabs
        FROM unnest(ARRAY['team_matches', 'team_matches', 'team_match_telemetry',
                          'team_match_telemetry', 'team_match_telemetry', 'team_match_telemetry',
                          'team_match_telemetry', 'ovt_matches', 'ovt_matches',
                          'ffa_match_players', 'ffa_match_players'],
                    ARRAY['point_timeline', 'point_times', 'damage_dealt', 'kills', 'deaths',
                          'kill_timeline', 'death_times', 'point_timeline', 'point_times',
                          'deaths', 'death_times']) WITH ORDINALITY AS u(t, c, o)
        JOIN pg_attribute a ON a.attrelid = to_regclass(s || '.' || u.t) AND a.attname = u.c
                           AND a.attnum > 0 AND NOT a.attisdropped
       WHERE col_description(a.attrelid, a.attnum) = mark;
      IF 'team_matches' = ANY (tabs) THEN
        LOCK TABLE team_matches IN ACCESS EXCLUSIVE MODE NOWAIT;
      END IF;
      IF 'team_match_telemetry' = ANY (tabs) THEN
        LOCK TABLE team_match_telemetry IN ACCESS EXCLUSIVE MODE NOWAIT;
      END IF;
      IF drop_table OR 'ovt_matches' = ANY (tabs) THEN
        LOCK TABLE ovt_matches IN ACCESS EXCLUSIVE MODE NOWAIT;
      END IF;
      IF drop_table OR drop_index THEN
        LOCK TABLE ovt_match_telemetry IN ACCESS EXCLUSIVE MODE NOWAIT;
      END IF;
      IF 'ffa_match_players' = ANY (tabs) THEN
        LOCK TABLE ffa_match_players IN ACCESS EXCLUSIVE MODE NOWAIT;
      END IF;
      IF drop_table THEN
        LOCK TABLE players IN ACCESS EXCLUSIVE MODE NOWAIT;
      END IF;
      EXIT;
    EXCEPTION WHEN lock_not_available THEN
      tries := tries + 1;
      IF tries >= 25 THEN
        RAISE EXCEPTION USING ERRCODE = 'lock_not_available',
          MESSAGE = format('403 rollback: a table this file locks was not free in %s attempts 0.2 s apart; '
                           'nothing changed, run the whole file again', tries);
      END IF;
      PERFORM pg_sleep(0.2);
    END;
  END LOOP;
  IF drop_table THEN
    DROP TABLE ovt_match_telemetry;
  ELSIF drop_index THEN
    DROP INDEX idx_omt_match;
  END IF;
  FOREACH item IN ARRAY cols LOOP
    EXECUTE format('ALTER TABLE %I DROP COLUMN %I', split_part(item, '.', 1), split_part(item, '.', 2));
  END LOOP;
  RAISE NOTICE 'report mode parity rollback: dropped %, % of the 11 column(s); kept what 403 met; locks taken at attempt %',
    CASE WHEN drop_table THEN 'ovt_match_telemetry' WHEN drop_index THEN 'idx_omt_match' ELSE 'no table' END,
    cardinality(cols), tries + 1;
END $r403$;

COMMIT;

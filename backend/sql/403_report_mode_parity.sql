-- 403_report_mode_parity.sql
-- Session report, one data model for every mode (ask 9 of the 2026-11-04
-- batch). The number is provisional: the integrator assigns the final one at
-- landing, and nothing in this file depends on it.
--
-- The report envelope (main.get_set_report) emits one slot shape, but 2v2,
-- 1v2 and FFA could only part-fill it because their uploads never stored the
-- facts 1v1 stores: a 2v2 or 1v2 game had no point events (so no score race
-- and no death marks), no per-player damage total, kills or deaths; a 1v2
-- game had no telemetry beyond an fps average and three damage CSVs; an FFA
-- player had kills but no deaths. This file adds the storage; the api's
-- submit routes write it from the fields the client sends (schemas
-- TeamPlayerTelemetry, TeamMatchReport, OvtMatchReport), and the report
-- loaders read it. Every column is NULLable with no default: NULL is "not
-- recorded" (an old client, or a game before this file), never zero (#257).
--
--   team_match_telemetry  + damage_dealt INTEGER, kills SMALLINT, deaths SMALLINT,
--                           kill_timeline VARCHAR(512), death_times VARCHAR(512)
--   team_matches          + point_timeline VARCHAR(512), point_times VARCHAR(512)
--                           (the pair matches.point_timeline / point_times has
--                           carried for 1v1 since 111/136; team 1 is the left side)
--   ovt_matches           + point_timeline VARCHAR(512), point_times VARCHAR(512)
--                           (solo is the left side)
--   ffa_match_players     + deaths SMALLINT, death_times VARCHAR(512)
--   ovt_match_telemetry   NEW: the team_match_telemetry shape (142 + 201) plus
--                           the five combat columns above, one row per seat
--                           whose blob reached the reporter; PRIMARY KEY
--                           (match_id, player_id), ON DELETE CASCADE from the
--                           match, index on match_id (idx_omt_match)
--
-- death_times is the seconds since match start of each death, comma
-- separated ("12.4,47.0"), the grammar point_times uses; kill_timeline is
-- cumulative on the fps grid like damage_dealt_timeline (201).
--
-- NO BACKFILL. Nothing stored before this file can say who killed whom or
-- when a 2v2 point fell; those games keep reading as they do today (no score
-- race, no marks, counters only).
--
-- DEPLOY ORDER: THIS FILE FIRST, then the api. The api's report statements
-- SELECT these columns and its submit routes INSERT into them, so an api
-- built from this lane fails every 2v2, 1v2 and FFA report and submit until
-- the columns exist; an api without the lane ignores them. Apply on the
-- primary; the standby receives it by streaming replication; read the
-- post-check's NOTICE on both before the code deploys (the two-SHA order,
-- #477).
--
-- ONE TRANSACTION. Everything below runs between the one BEGIN and the one
-- COMMIT; the lock attempts are subtransactions inside it. Nothing of this
-- file is visible to another session, or on the standby, before that COMMIT:
-- ovt_match_telemetry appears there with it.
--
-- LOCKS. ADD COLUMN of a nullable column with no default changes the catalog
-- only (no table rewrite), but each ALTER needs ACCESS EXCLUSIVE on its table
-- until COMMIT. The first block takes every lock the file needs before any
-- other statement, in the order the api reads these tables (a match table
-- before its telemetry table, as main.py's report reads them): team_matches,
-- team_match_telemetry and ovt_matches ACCESS EXCLUSIVE; ovt_match_telemetry
-- SHARE ROW EXCLUSIVE when it already stands (for its index and its
-- comment); ffa_match_players ACCESS EXCLUSIVE; players SHARE ROW EXCLUSIVE
-- last, and only when ovt_match_telemetry is to be created (its foreign key
-- adds triggers to players: reads of players go on, writes wait until
-- COMMIT). Each lock is taken with NOWAIT. When one is not free the attempt
-- ends at once and gives back every lock it took (it is a subtransaction),
-- and the block starts the attempt again 0.2 s later, at most 25 times
-- (about 5 s, lock_timeout's bound). So no request of the api queues behind
-- this file, a request in flight ends normally, and the file never holds a
-- lock (on players or on any table) while it waits for another. When the
-- 25th attempt fails the file stops with SQLSTATE 55P03 (lock_not_available)
-- and nothing changed: run the whole file again. lock_timeout stays as the
-- bound of any lock a later statement would still need (none, by the list
-- above); idle_in_transaction_session_timeout bounds a runner that stops
-- before COMMIT; statement_timeout bounds each statement; synchronous_commit
-- = local keeps the COMMIT from waiting on a standby (as 391 and 401
-- explain).
--
-- SEARCH PATH. The first block resolves the five tables it names once, on
-- the session's search_path: each must be a permanent table and all five
-- must stand in one schema, or the file stops. It then sets search_path, for
-- this transaction only (set_config, local), to that schema followed by
-- pg_temp, so every later name of the file (the DDL, the marks, the
-- post-check) resolves in that one schema and ovt_match_telemetry is created
-- beside the tables it extends. The rollback files resolve the same way.
--
-- SHAPE. Every ADD COLUMN and the CREATE TABLE are LITERAL top-level
-- statements with IF NOT EXISTS, the shape of the earlier column additions on
-- these tables (142, 201, the end stats, the room rules), because the test
-- suite rebuilds the 1v2 tables FROM THE MIGRATION TEXT: test_ovt_abandoned_
-- horizon._schema_sql reads every top-level `ALTER TABLE ovt_... ADD COLUMN IF
-- NOT EXISTS ...;` in backend/sql and replays it on the throwaway database. A
-- column added through a DO block's EXECUTE is invisible to that replay, so
-- the live 1v2 tests ran against a table without point_timeline and every
-- settle failed (seat-4, 7 Nov). The three DO blocks name no such statement,
-- so the suite's DDL replay leaves them out.
--
-- MARKS. The first block records what is absent before any statement of the
-- file runs (each of the 11 columns, ovt_match_telemetry, idx_omt_match). The
-- marks block then comments each of those that now stands with the sentence
-- 'Made by migration 403.' (ovt_match_telemetry's comment ends with it). An
-- object that stood before keeps its own comment: the file met it.
-- rollback_403 removes only what carries the mark.
--
-- POST-CHECK. Before the COMMIT one block compares every object the file
-- needs with this file's form, whether the file made it or met it: the 11
-- columns and the 19 columns of ovt_match_telemetry (type, NOT NULL, no
-- default), its primary key (match_id, player_id), its two foreign keys, and
-- idx_omt_match as the btree index on ovt_match_telemetry (match_id). Any
-- difference aborts the file and names every difference found. A met table
-- with more columns than these passes; one without them does not.
--
-- Rollback: rollback_403_report_mode_parity.sql (drops what this file made;
-- discards what it recorded). With 407: rollback_403_407_pair.sql.

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

-- Every lock first, after one resolution of the schema (LOCKS, SEARCH PATH).
DO $l403$
DECLARE
  needed CONSTANT text[] := ARRAY['team_matches', 'team_match_telemetry', 'ovt_matches',
                                  'ffa_match_players', 'players'];
  s      text;
  n      int;
  ns     int;
  tries  int := 0;
  fresh  boolean;
BEGIN
  SELECT count(c.oid), count(DISTINCT c.relnamespace), min(c.relnamespace::regnamespace::text)
    INTO n, ns, s
    FROM unnest(needed) AS t(name)
    LEFT JOIN pg_class c ON c.oid = to_regclass(t.name)
                        AND c.relkind IN ('r', 'p') AND c.relpersistence = 'p';
  IF n <> cardinality(needed) OR ns <> 1 THEN
    RAISE EXCEPTION '403: % must be permanent tables of one schema on search_path % (found % of %, in % schema(s))',
      needed, current_setting('search_path'), n, cardinality(needed), ns;
  END IF;
  PERFORM set_config('search_path', s || ', pg_temp', true);
  LOOP
    BEGIN
      LOCK TABLE team_matches IN ACCESS EXCLUSIVE MODE NOWAIT;
      LOCK TABLE team_match_telemetry IN ACCESS EXCLUSIVE MODE NOWAIT;
      LOCK TABLE ovt_matches IN ACCESS EXCLUSIVE MODE NOWAIT;
      fresh := to_regclass('ovt_match_telemetry') IS NULL;
      IF NOT fresh THEN
        LOCK TABLE ovt_match_telemetry IN SHARE ROW EXCLUSIVE MODE NOWAIT;
      END IF;
      LOCK TABLE ffa_match_players IN ACCESS EXCLUSIVE MODE NOWAIT;
      IF fresh THEN
        LOCK TABLE players IN SHARE ROW EXCLUSIVE MODE NOWAIT;
      END IF;
      EXIT;
    EXCEPTION WHEN lock_not_available THEN
      tries := tries + 1;
      IF tries >= 25 THEN
        RAISE EXCEPTION USING ERRCODE = 'lock_not_available',
          MESSAGE = format('403: a table this file locks was not free in %s attempts 0.2 s apart; '
                           'nothing changed, run the whole file again', tries);
      END IF;
      PERFORM pg_sleep(0.2);
    END;
  END LOOP;
  PERFORM set_config('m403.attempts', (tries + 1)::text, true);
  PERFORM set_config('m403.absent', coalesce((
    SELECT string_agg(x.item, ',')
      FROM (SELECT u.t || '.' || u.c AS item
              FROM unnest(ARRAY['team_matches', 'team_matches', 'team_match_telemetry',
                                'team_match_telemetry', 'team_match_telemetry', 'team_match_telemetry',
                                'team_match_telemetry', 'ovt_matches', 'ovt_matches',
                                'ffa_match_players', 'ffa_match_players'],
                          ARRAY['point_timeline', 'point_times', 'damage_dealt', 'kills', 'deaths',
                                'kill_timeline', 'death_times', 'point_timeline', 'point_times',
                                'deaths', 'death_times']) AS u(t, c)
             WHERE NOT EXISTS (SELECT 1 FROM pg_attribute a
                                WHERE a.attrelid = to_regclass(u.t) AND a.attname = u.c
                                  AND a.attnum > 0 AND NOT a.attisdropped)
            UNION ALL
            SELECT 'ovt_match_telemetry' WHERE fresh
            UNION ALL
            SELECT 'idx_omt_match' WHERE to_regclass('idx_omt_match') IS NULL) x), ''), true);
END $l403$;

-- The 2v2 game's point events (team 1 is the left side).
ALTER TABLE team_matches ADD COLUMN IF NOT EXISTS point_timeline VARCHAR(512);
ALTER TABLE team_matches ADD COLUMN IF NOT EXISTS point_times VARCHAR(512);

-- The 2v2 seat's combat facts.
ALTER TABLE team_match_telemetry ADD COLUMN IF NOT EXISTS damage_dealt INTEGER;
ALTER TABLE team_match_telemetry ADD COLUMN IF NOT EXISTS kills SMALLINT;
ALTER TABLE team_match_telemetry ADD COLUMN IF NOT EXISTS deaths SMALLINT;
ALTER TABLE team_match_telemetry ADD COLUMN IF NOT EXISTS kill_timeline VARCHAR(512);
ALTER TABLE team_match_telemetry ADD COLUMN IF NOT EXISTS death_times VARCHAR(512);

-- The 1v2 game's point events (the solo is the left side).
ALTER TABLE ovt_matches ADD COLUMN IF NOT EXISTS point_timeline VARCHAR(512);
ALTER TABLE ovt_matches ADD COLUMN IF NOT EXISTS point_times VARCHAR(512);

-- The per-seat 1v2 telemetry table (the team_match_telemetry shape, 142 + 201,
-- plus the five combat columns).
CREATE TABLE IF NOT EXISTS ovt_match_telemetry (
    match_id  UUID NOT NULL REFERENCES ovt_matches(id) ON DELETE CASCADE,
    player_id UUID NOT NULL REFERENCES players(id),
    fps_timeline           VARCHAR(512),
    ping_timeline          VARCHAR(512),
    ping_avg               SMALLINT,
    hit_timeline           VARCHAR(1024),
    block_timeline         VARCHAR(1024),
    damage_dealt_timeline  VARCHAR(1024),
    bullets_fired          INTEGER,
    bullets_hit            INTEGER,
    blocks_activated       INTEGER,
    blocks_successful      INTEGER,
    keys_pressed           INTEGER,
    active_seconds         DOUBLE PRECISION,
    damage_dealt           INTEGER,
    kills                  SMALLINT,
    deaths                 SMALLINT,
    kill_timeline          VARCHAR(512),
    death_times            VARCHAR(512),
    PRIMARY KEY (match_id, player_id)
);
CREATE INDEX IF NOT EXISTS idx_omt_match ON ovt_match_telemetry (match_id);

-- The FFA player's deaths and death marks.
ALTER TABLE ffa_match_players ADD COLUMN IF NOT EXISTS deaths SMALLINT;
ALTER TABLE ffa_match_players ADD COLUMN IF NOT EXISTS death_times VARCHAR(512);

-- MARKS: what the first block found absent and now stands carries 403's mark.
DO $k403$
DECLARE
  item text;
BEGIN
  FOREACH item IN ARRAY string_to_array(coalesce(current_setting('m403.absent', true), ''), ',') LOOP
    IF item = 'ovt_match_telemetry' THEN
      COMMENT ON TABLE ovt_match_telemetry IS
        'Per-seat 1v2 telemetry (migration 403), the team_match_telemetry shape plus '
        'damage_dealt, kills, deaths, kill_timeline and death_times. Rows exist only '
        'for seats whose blob reached the reporter; NULL = not recorded (#257). '
        'Made by migration 403.';
    ELSIF item = 'idx_omt_match' THEN
      COMMENT ON INDEX idx_omt_match IS 'Made by migration 403.';
    ELSE
      EXECUTE format('COMMENT ON COLUMN %I.%I IS %L',
                     split_part(item, '.', 1), split_part(item, '.', 2), 'Made by migration 403.');
    END IF;
  END LOOP;
END $k403$;

-- POST-CHECK: every object the file needs, made or met, in this file's form.
DO $p403$
DECLARE
  bad text[] := '{}';
  r   record;
BEGIN
  FOR r IN
    SELECT u.t, u.c, u.want, u.nn,
           format_type(a.atttypid, a.atttypmod) AS got, a.attnotnull AS got_nn,
           pg_get_expr(d.adbin, d.adrelid) AS got_def
      FROM unnest(
             ARRAY['team_matches', 'team_matches', 'team_match_telemetry', 'team_match_telemetry',
                   'team_match_telemetry', 'team_match_telemetry', 'team_match_telemetry',
                   'ovt_matches', 'ovt_matches', 'ffa_match_players', 'ffa_match_players',
                   'ovt_match_telemetry', 'ovt_match_telemetry', 'ovt_match_telemetry',
                   'ovt_match_telemetry', 'ovt_match_telemetry', 'ovt_match_telemetry',
                   'ovt_match_telemetry', 'ovt_match_telemetry', 'ovt_match_telemetry',
                   'ovt_match_telemetry', 'ovt_match_telemetry', 'ovt_match_telemetry',
                   'ovt_match_telemetry', 'ovt_match_telemetry', 'ovt_match_telemetry',
                   'ovt_match_telemetry', 'ovt_match_telemetry', 'ovt_match_telemetry',
                   'ovt_match_telemetry'],
             ARRAY['point_timeline', 'point_times', 'damage_dealt', 'kills', 'deaths',
                   'kill_timeline', 'death_times', 'point_timeline', 'point_times',
                   'deaths', 'death_times',
                   'match_id', 'player_id', 'fps_timeline', 'ping_timeline', 'ping_avg',
                   'hit_timeline', 'block_timeline', 'damage_dealt_timeline', 'bullets_fired',
                   'bullets_hit', 'blocks_activated', 'blocks_successful', 'keys_pressed',
                   'active_seconds', 'damage_dealt', 'kills', 'deaths', 'kill_timeline',
                   'death_times'],
             ARRAY['character varying(512)', 'character varying(512)', 'integer', 'smallint',
                   'smallint', 'character varying(512)', 'character varying(512)',
                   'character varying(512)', 'character varying(512)', 'smallint',
                   'character varying(512)',
                   'uuid', 'uuid', 'character varying(512)', 'character varying(512)', 'smallint',
                   'character varying(1024)', 'character varying(1024)', 'character varying(1024)',
                   'integer', 'integer', 'integer', 'integer', 'integer', 'double precision',
                   'integer', 'smallint', 'smallint', 'character varying(512)',
                   'character varying(512)'],
             ARRAY[false, false, false, false, false, false, false, false, false, false, false,
                   true, true, false, false, false, false, false, false, false, false, false,
                   false, false, false, false, false, false, false, false]) AS u(t, c, want, nn)
      LEFT JOIN pg_attribute a ON a.attrelid = to_regclass(u.t) AND a.attname = u.c
                              AND a.attnum > 0 AND NOT a.attisdropped
      LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
  LOOP
    IF r.got IS DISTINCT FROM r.want OR r.got_nn IS DISTINCT FROM r.nn OR r.got_def IS NOT NULL THEN
      bad := bad || format('%s.%s is %s, not %s%s', r.t, r.c,
                           CASE WHEN r.got IS NULL THEN 'missing'
                                ELSE r.got || CASE WHEN r.got_nn THEN ' NOT NULL' ELSE '' END
                                     || coalesce(' DEFAULT ' || r.got_def, '') END,
                           r.want, CASE WHEN r.nn THEN ' NOT NULL' ELSE '' END);
    END IF;
  END LOOP;
  FOR r IN
    SELECT u.kind, u.want
      FROM unnest(ARRAY['p', 'f', 'f'],
                  ARRAY['PRIMARY KEY (match_id, player_id)',
                        'FOREIGN KEY (match_id) REFERENCES ovt_matches(id) ON DELETE CASCADE',
                        'FOREIGN KEY (player_id) REFERENCES players(id)']) AS u(kind, want)
     WHERE NOT EXISTS (SELECT 1 FROM pg_constraint pc
                        WHERE pc.conrelid = to_regclass('ovt_match_telemetry')
                          AND pc.contype::text = u.kind AND pg_get_constraintdef(pc.oid) = u.want)
  LOOP
    bad := bad || format('ovt_match_telemetry has no %s', r.want);
  END LOOP;
  IF NOT EXISTS (SELECT 1 FROM pg_index x
                  WHERE x.indexrelid = to_regclass('idx_omt_match')
                    AND x.indrelid = to_regclass('ovt_match_telemetry')
                    AND NOT x.indisunique AND x.indisvalid AND x.indpred IS NULL
                    AND regexp_replace(pg_get_indexdef(x.indexrelid), '^.* USING ', '') = 'btree (match_id)') THEN
    bad := bad || 'idx_omt_match is not the btree index on ovt_match_telemetry (match_id)'::text;
  END IF;
  IF cardinality(bad) > 0 THEN
    RAISE EXCEPTION '403: % object(s) not in this file''s form: %', cardinality(bad), array_to_string(bad, '; ');
  END IF;
  RAISE NOTICE '403: the 11 columns, ovt_match_telemetry (19 columns, its keys) and idx_omt_match stand in this file''s form; locks taken at attempt %',
    coalesce(nullif(current_setting('m403.attempts', true), ''), '(not recorded)');
END $p403$;

COMMIT;

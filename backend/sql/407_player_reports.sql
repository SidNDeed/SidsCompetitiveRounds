-- 407_player_reports.sql
--
-- Ask 14 (the player report form): the store of one player's report about
-- another player of one of the reporter's own recent games, and of the log the
-- reporter chose to attach. The ask 14 design note states each rule (its
-- sections 4 to 6, with the integrator's conditions C1 to C5).
--
--   player_reports       One row per report. reporter_id is the account of the
--                        request's verified session; the request body carries
--                        no reporter. game_kind and game_id name a row of
--                        matches ('1v1'), team_matches ('2v2'), ovt_matches
--                        ('1v2') or ffa_matches ('ffa') that the reporter took
--                        part in, and reported_id is another player of that
--                        game: POST /api/v1/player-reports verifies both before
--                        it writes. There is no foreign key on game_id because
--                        it names one of four tables; game_ended_at is copied
--                        so a list row needs no join to them.
--                        The row holds player ids only. No Steam id and no
--                        display name is copied into it, so an account that is
--                        anonymised in place reads as anonymised here too
--                        (lesson 437); the readers join players.
--   player_report_logs   The attached log, gzipped, at most one row per report,
--                        deleted with its report (ON DELETE CASCADE). It is in
--                        the database, not on the log volume, so it replicates
--                        with its report and the account deletion path reaches
--                        it through the report.
--   player_report_filings
--                        One row per accepted report: the reporter and the
--                        time, nothing else. It is what the submit route counts
--                        for its limit of five accepted reports per reporter
--                        in a rolling 24 hours. This file makes the table and
--                        its index; it writes no row there and deletes none.
--                        It names no reported player, no
--                        game and no report, and no foreign key leads from it
--                        to player_reports: deleting a report (the account
--                        deletion deletes every report that names the deleted
--                        account) leaves the filing, so the count holds;
--                        ON DELETE CASCADE from player_reports would remove
--                        it, and NO ACTION or RESTRICT would refuse that
--                        deletion.
--   runtime_settings     One row, key player_reports_accept, written '1': the
--                        two player routes are ON. With '0', or with no row,
--                        they answer 503 player_reports_off; the admin routes
--                        do not read it. An operator turns the form off with
--                        UPDATE runtime_settings SET value = '0', updated_at =
--                        now() WHERE key = 'player_reports_accept'.
--
-- THE CLOSED LISTS ARE CHECKS. game_kind, reason and status each accept exactly
-- the values backend/api/player_report_rules.py names (GAME_KINDS, REASONS,
-- REPORT_STATUSES); test_player_report_rules.py compares the two.
--
-- ONE REPORT PER REPORTER, GAME AND PLAYER: the UNIQUE constraint
-- player_reports_once. The route reads for an earlier row under the reporter's
-- identity lock and answers 409 already_reported; the constraint is what holds
-- if two requests ever pass that read together. Its index (reporter_id first)
-- also serves the reporter side of the account deletion. The route's count of
-- a reporter's reports in the last 24 hours reads player_report_filings
-- through ix_player_report_filings_reporter_time.
--
-- WHO READS THESE ROWS: the three admin routes under
-- /api/v1/admin/player-reports, each requiring an admin account and an admin
-- signature. No route returns a report to a player, and nothing here is read
-- by the bot.
--
-- ACCOUNT DELETION: delete_player_data deletes every report in which the
-- account is the reporter or the reported player and every filing the account
-- made, and clears closed_by where the account closed a report. The ON DELETE
-- clauses below cover a hard delete of a players row only; an account is
-- anonymised in place, so they are not the deletion path.
--
-- LOG RETENTION is a rule of the readers (player_report_rules.log_readable): a
-- log is served until 30 days after its report was closed, or until 90 days
-- after filing while it is open. The rows past that bound are deleted by one
-- statement inside the submit and the close transactions. No GET writes.
--
-- ONE TRANSACTION. Everything below runs between the one BEGIN and the one
-- COMMIT; the lock attempts are subtransactions inside it. Nothing of this
-- file is visible to another session, or on the standby, before that COMMIT:
-- player_report_filings appears there with it.
--
-- RE-RUNS. The creation block reads the catalog first and creates each table
-- and each index only when its name is missing, and the settings row is
-- written ON CONFLICT DO NOTHING. So a second run creates nothing, locks
-- neither players nor any of the three tables beyond what LOCKS names, and an
-- operator's own value for the key is kept. Nothing existing is altered,
-- except gz's storage on a met player_report_logs that keeps gz in line.
--
-- LOCKS on existing tables, each held until COMMIT. The first block takes
-- every lock the file needs before any other statement, each with NOWAIT.
-- When one is not free the attempt ends at once, gives back every lock it
-- took (it is a subtransaction) and starts again 0.2 s later, at most 25
-- times (about 5 s); then the file stops with SQLSTATE 55P03
-- (lock_not_available) and nothing changed: run the whole file again. So no
-- request queues behind the file, a request in flight ends normally, and the
-- file never holds a lock while it waits for another. In the block's order:
-- - runtime_settings: ROW EXCLUSIVE for the one INSERT, which conflicts with
--   no other writer of other keys.
-- (Then, only when they already stand: player_reports SHARE UPDATE EXCLUSIVE,
-- for the settings row's mark, or SHARE ROW EXCLUSIVE when one of its indexes
-- or player_report_logs is still to be made; player_report_logs ACCESS
-- EXCLUSIVE when its gz column still keeps compressed data in line;
-- player_report_filings SHARE when its index is still to be made. A second
-- run on a whole schema takes only the first of these.)
-- - players: SHARE ROW EXCLUSIVE, last, and only when player_reports or
--   player_report_filings is to be created: the three foreign keys of
--   player_reports' CREATE TABLE (reporter_id, reported_id, closed_by) and
--   the one of player_report_filings' (reporter_id) add their triggers to
--   players. Reads of players go on; every write to players (a login, a
--   rating or gold change, a new account) waits until COMMIT.
-- - player_report_filings: ACCESS EXCLUSIVE, which its CREATE TABLE holds on
--   the table it makes until COMMIT; no other session sees the table before.
-- The limits are 403's: lock_timeout bounds the wait of any lock a later
-- statement would still need (none, by the list above);
-- idle_in_transaction_session_timeout ends a session left open inside the
-- transaction; statement_timeout bounds each statement; synchronous_commit =
-- local keeps the COMMIT from waiting on the standby (391 and 401 explain
-- each).
--
-- SEARCH PATH. The first block resolves players and runtime_settings once, on
-- the session's search_path: both must be permanent tables of one schema, or
-- the file stops. It then sets search_path, for this transaction only
-- (set_config, local), to that schema followed by pg_temp, so the three
-- tables are created beside players and every later name of the file
-- resolves in that one schema. The rollback files resolve the same way.
--
-- MARKS. The creation block comments each table and index it makes 'Made by
-- migration 407.'; a table or index it meets keeps its own comment. When the
-- INSERT writes the settings row, player_reports' mark says so ('Made by
-- migration 407, with the player_reports_accept row.', or on a met
-- player_reports without a comment 'Met by migration 407, which made the
-- player_reports_accept row.'). rollback_407 removes only what is marked.
-- The test suite's DDL replay runs the creation block as it stands (it holds
-- the CREATE TABLE statements), so a replayed schema carries the marks a run
-- of this file writes. The other three blocks name no CREATE, ALTER or ADD
-- COLUMN, so the replay leaves them out.
--
-- POST-CHECK. Before the COMMIT one block compares every object the file
-- needs with this file's form, whether the file made it or met it: the
-- columns of the three tables (type, NOT NULL, default), every named
-- constraint of player_reports and player_report_logs with its definition
-- (player_reports_once among them), player_report_filings' primary key and
-- its foreign key to players ON DELETE CASCADE, the absence of any foreign
-- key from player_report_filings to player_reports, the three indexes, and
-- gz stored EXTERNAL. Any difference aborts the file and names every
-- difference found. A met table without these is a refusal. The settings row
-- is not read back (the INSERT either wrote it or met it), so the file takes
-- no lock on runtime_settings beyond ROW EXCLUSIVE.
--
-- Rollback: rollback_407_player_reports.sql. With 403: rollback_403_407_pair.sql.

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

-- Every lock first, after one resolution of the schema (LOCKS, SEARCH PATH).
DO $l407$
DECLARE
  needed  CONSTANT text[] := ARRAY['runtime_settings', 'players'];
  s       text;
  n       int;
  ns      int;
  tries   int := 0;
  reports regclass;
  logs    regclass;
  filings regclass;
BEGIN
  SELECT count(c.oid), count(DISTINCT c.relnamespace), min(c.relnamespace::regnamespace::text)
    INTO n, ns, s
    FROM unnest(needed) AS t(name)
    LEFT JOIN pg_class c ON c.oid = to_regclass(t.name)
                        AND c.relkind IN ('r', 'p') AND c.relpersistence = 'p';
  IF n <> cardinality(needed) OR ns <> 1 THEN
    RAISE EXCEPTION '407 % must be permanent tables of one schema on search_path % (found % of %, in % schema(s))',
      needed, current_setting('search_path'), n, cardinality(needed), ns;
  END IF;
  PERFORM set_config('search_path', s || ', pg_temp', true);
  LOOP
    BEGIN
      reports := to_regclass('player_reports');
      logs := to_regclass('player_report_logs');
      filings := to_regclass('player_report_filings');
      LOCK TABLE runtime_settings IN ROW EXCLUSIVE MODE NOWAIT;
      IF reports IS NOT NULL THEN
        IF logs IS NULL OR to_regclass('ix_player_reports_status_time') IS NULL
           OR to_regclass('ix_player_reports_reported_time') IS NULL THEN
          LOCK TABLE player_reports IN SHARE ROW EXCLUSIVE MODE NOWAIT;
        ELSE
          LOCK TABLE player_reports IN SHARE UPDATE EXCLUSIVE MODE NOWAIT;
        END IF;
      END IF;
      IF logs IS NOT NULL AND (SELECT a.attstorage FROM pg_attribute a
                                WHERE a.attrelid = logs AND a.attname = 'gz') IS DISTINCT FROM 'e' THEN
        LOCK TABLE player_report_logs IN ACCESS EXCLUSIVE MODE NOWAIT;
      END IF;
      IF filings IS NOT NULL AND to_regclass('ix_player_report_filings_reporter_time') IS NULL THEN
        LOCK TABLE player_report_filings IN SHARE MODE NOWAIT;
      END IF;
      IF reports IS NULL OR filings IS NULL THEN
        LOCK TABLE players IN SHARE ROW EXCLUSIVE MODE NOWAIT;
      END IF;
      EXIT;
    EXCEPTION WHEN lock_not_available THEN
      tries := tries + 1;
      IF tries >= 25 THEN
        RAISE EXCEPTION USING ERRCODE = 'lock_not_available',
          MESSAGE = format('407 a table this file locks was not free in %s attempts 0.2 s apart; '
                           'nothing changed, run the whole file again', tries);
      END IF;
      PERFORM pg_sleep(0.2);
    END;
  END LOOP;
  PERFORM set_config('m407.attempts', (tries + 1)::text, true);
END $l407$;

-- The three tables and their indexes: made and marked, or met (MARKS).
DO $c407$
BEGIN
  IF to_regclass('player_reports') IS NULL THEN
CREATE TABLE IF NOT EXISTS player_reports (
    id             UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at     TIMESTAMPTZ  NOT NULL DEFAULT now(),
    reporter_id    UUID         NOT NULL REFERENCES players(id) ON DELETE CASCADE,
    reported_id    UUID         NOT NULL REFERENCES players(id) ON DELETE CASCADE,
    game_kind      VARCHAR(4)   NOT NULL,
    game_id        UUID         NOT NULL,
    game_ended_at  TIMESTAMPTZ  NOT NULL,
    reason         VARCHAR(16)  NOT NULL,
    details        TEXT         NOT NULL DEFAULT '',
    status         VARCHAR(12)  NOT NULL DEFAULT 'open',
    closed_by      UUID         NULL REFERENCES players(id) ON DELETE SET NULL,
    closed_at      TIMESTAMPTZ  NULL,
    close_note     TEXT         NOT NULL DEFAULT '',
    CONSTRAINT player_reports_two_players CHECK (reporter_id <> reported_id),
    CONSTRAINT player_reports_kind CHECK (game_kind IN ('1v1', '2v2', '1v2', 'ffa')),
    CONSTRAINT player_reports_reason CHECK (reason IN
        ('cheating', 'harassment', 'griefing', 'leaving', 'name', 'other')),
    CONSTRAINT player_reports_details_len CHECK (char_length(details) <= 1000),
    CONSTRAINT player_reports_status CHECK (status IN ('open', 'dismissed', 'actioned')),
    CONSTRAINT player_reports_closed CHECK ((status = 'open') = (closed_at IS NULL)),
    CONSTRAINT player_reports_note_len CHECK (char_length(close_note) <= 500),
    CONSTRAINT player_reports_once UNIQUE (reporter_id, game_kind, game_id, reported_id)
);
    COMMENT ON TABLE player_reports IS 'Made by migration 407.';
  END IF;
  -- The admin list: open first, newest first, optionally one status.
  IF to_regclass('ix_player_reports_status_time') IS NULL THEN
CREATE INDEX IF NOT EXISTS ix_player_reports_status_time
    ON player_reports (status, created_at DESC);
    COMMENT ON INDEX ix_player_reports_status_time IS 'Made by migration 407.';
  END IF;
  -- The list's count of distinct reporters who named a player in 30 days, and
  -- the reported side of the account deletion.
  IF to_regclass('ix_player_reports_reported_time') IS NULL THEN
CREATE INDEX IF NOT EXISTS ix_player_reports_reported_time
    ON player_reports (reported_id, created_at);
    COMMENT ON INDEX ix_player_reports_reported_time IS 'Made by migration 407.';
  END IF;

  IF to_regclass('player_report_logs') IS NULL THEN
CREATE TABLE IF NOT EXISTS player_report_logs (
    report_id  UUID         PRIMARY KEY REFERENCES player_reports(id) ON DELETE CASCADE,
    gz         BYTEA        NOT NULL,
    raw_chars  INTEGER      NOT NULL,
    stored_at  TIMESTAMPTZ  NOT NULL DEFAULT now(),
    CONSTRAINT player_report_logs_size CHECK (octet_length(gz) <= 4000000 AND raw_chars >= 0)
);
    COMMENT ON TABLE player_report_logs IS 'Made by migration 407.';
  END IF;
  -- gz is already compressed: keep it out of line with no second compression pass.
  IF (SELECT a.attstorage FROM pg_attribute a
       WHERE a.attrelid = to_regclass('player_report_logs') AND a.attname = 'gz') IS DISTINCT FROM 'e' THEN
ALTER TABLE player_report_logs ALTER COLUMN gz SET STORAGE EXTERNAL;
  END IF;

  -- The submit route's count (five accepted reports per reporter in a rolling
  -- 24 hours): one row per accepted report, the reporter and the time only.
  IF to_regclass('player_report_filings') IS NULL THEN
CREATE TABLE IF NOT EXISTS player_report_filings (
    id           UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    reporter_id  UUID         NOT NULL REFERENCES players(id) ON DELETE CASCADE,
    filed_at     TIMESTAMPTZ  NOT NULL DEFAULT now()
);
    COMMENT ON TABLE player_report_filings IS 'Made by migration 407.';
  END IF;
  -- The count by reporter and time, and the deletion by reporter.
  IF to_regclass('ix_player_report_filings_reporter_time') IS NULL THEN
CREATE INDEX IF NOT EXISTS ix_player_report_filings_reporter_time
    ON player_report_filings (reporter_id, filed_at);
    COMMENT ON INDEX ix_player_report_filings_reporter_time IS 'Made by migration 407.';
  END IF;
END
$c407$;

-- C1: the switch's row, with its value spelled out. ON. A row that stands
-- keeps its value; a row this file writes is named in player_reports' mark.
DO $s407$
DECLARE
  made int;
  mark text;
BEGIN
INSERT INTO runtime_settings (key, value) VALUES ('player_reports_accept', '1')
ON CONFLICT (key) DO NOTHING;
  GET DIAGNOSTICS made = ROW_COUNT;
  IF made = 1 THEN
    mark := obj_description(to_regclass('player_reports'), 'pg_class');
    IF mark = 'Made by migration 407.' THEN
      COMMENT ON TABLE player_reports IS 'Made by migration 407, with the player_reports_accept row.';
    ELSIF mark IS NULL THEN
      COMMENT ON TABLE player_reports IS 'Met by migration 407, which made the player_reports_accept row.';
    END IF;
  END IF;
END
$s407$;

-- POST-CHECK: every object the file needs, made or met, in this file's form.
DO $p407$
DECLARE
  bad text[] := '{}';
  r   record;
BEGIN
  FOR r IN
    SELECT u.t, u.c, u.want, u.nn, u.def,
           format_type(a.atttypid, a.atttypmod) AS got, a.attnotnull AS got_nn,
           pg_get_expr(d.adbin, 0) AS got_def   -- 0: no column in a default; opens no table
      FROM unnest(
             ARRAY['player_reports', 'player_reports', 'player_reports', 'player_reports',
                   'player_reports', 'player_reports', 'player_reports', 'player_reports',
                   'player_reports', 'player_reports', 'player_reports', 'player_reports',
                   'player_reports',
                   'player_report_logs', 'player_report_logs', 'player_report_logs',
                   'player_report_logs',
                   'player_report_filings', 'player_report_filings', 'player_report_filings'],
             ARRAY['id', 'created_at', 'reporter_id', 'reported_id', 'game_kind', 'game_id',
                   'game_ended_at', 'reason', 'details', 'status', 'closed_by', 'closed_at',
                   'close_note',
                   'report_id', 'gz', 'raw_chars', 'stored_at',
                   'id', 'reporter_id', 'filed_at'],
             ARRAY['uuid', 'timestamp with time zone', 'uuid', 'uuid', 'character varying(4)', 'uuid',
                   'timestamp with time zone', 'character varying(16)', 'text',
                   'character varying(12)', 'uuid', 'timestamp with time zone', 'text',
                   'uuid', 'bytea', 'integer', 'timestamp with time zone',
                   'uuid', 'uuid', 'timestamp with time zone'],
             ARRAY[true, true, true, true, true, true, true, true, true, true, false, false, true,
                   true, true, true, true,
                   true, true, true],
             ARRAY['gen_random_uuid()', 'now()', NULL, NULL, NULL, NULL, NULL, NULL, '''''::text',
                   '''open''::character varying', NULL, NULL, '''''::text',
                   NULL, NULL, NULL, 'now()',
                   'gen_random_uuid()', NULL, 'now()']) AS u(t, c, want, nn, def)
      LEFT JOIN pg_attribute a ON a.attrelid = to_regclass(u.t) AND a.attname = u.c
                              AND a.attnum > 0 AND NOT a.attisdropped
      LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
  LOOP
    IF r.got IS DISTINCT FROM r.want OR r.got_nn IS DISTINCT FROM r.nn OR r.got_def IS DISTINCT FROM r.def THEN
      bad := bad || format('%s.%s is %s', r.t, r.c,
                           CASE WHEN r.got IS NULL THEN 'missing'
                                ELSE r.got || CASE WHEN r.got_nn THEN ' NOT NULL' ELSE '' END
                                     || coalesce(' DEFAULT ' || r.got_def, '') END);
    END IF;
  END LOOP;
  FOR r IN
    SELECT u.t, u.k, u.want, pg_get_constraintdef(pc.oid) AS got
      FROM unnest(
             ARRAY['player_reports', 'player_reports', 'player_reports', 'player_reports',
                   'player_reports', 'player_reports', 'player_reports', 'player_reports',
                   'player_reports', 'player_reports', 'player_reports', 'player_reports',
                   'player_report_logs', 'player_report_logs', 'player_report_logs'],
             ARRAY['player_reports_pkey', 'player_reports_reporter_id_fkey',
                   'player_reports_reported_id_fkey', 'player_reports_closed_by_fkey',
                   'player_reports_two_players', 'player_reports_kind', 'player_reports_reason',
                   'player_reports_details_len', 'player_reports_status', 'player_reports_closed',
                   'player_reports_note_len', 'player_reports_once',
                   'player_report_logs_pkey', 'player_report_logs_report_id_fkey',
                   'player_report_logs_size'],
             ARRAY['PRIMARY KEY (id)',
                   'FOREIGN KEY (reporter_id) REFERENCES players(id) ON DELETE CASCADE',
                   'FOREIGN KEY (reported_id) REFERENCES players(id) ON DELETE CASCADE',
                   'FOREIGN KEY (closed_by) REFERENCES players(id) ON DELETE SET NULL',
                   'CHECK ((reporter_id <> reported_id))',
                   'CHECK (((game_kind)::text = ANY ((ARRAY[''1v1''::character varying, '
                   '''2v2''::character varying, ''1v2''::character varying, '
                   '''ffa''::character varying])::text[])))',
                   'CHECK (((reason)::text = ANY ((ARRAY[''cheating''::character varying, '
                   '''harassment''::character varying, ''griefing''::character varying, '
                   '''leaving''::character varying, ''name''::character varying, '
                   '''other''::character varying])::text[])))',
                   'CHECK ((char_length(details) <= 1000))',
                   'CHECK (((status)::text = ANY ((ARRAY[''open''::character varying, '
                   '''dismissed''::character varying, ''actioned''::character varying])::text[])))',
                   'CHECK ((((status)::text = ''open''::text) = (closed_at IS NULL)))',
                   'CHECK ((char_length(close_note) <= 500))',
                   'UNIQUE (reporter_id, game_kind, game_id, reported_id)',
                   'PRIMARY KEY (report_id)',
                   'FOREIGN KEY (report_id) REFERENCES player_reports(id) ON DELETE CASCADE',
                   'CHECK (((octet_length(gz) <= 4000000) AND (raw_chars >= 0)))']) AS u(t, k, want)
      LEFT JOIN pg_constraint pc ON pc.conrelid = to_regclass(u.t) AND pc.conname = u.k
  LOOP
    IF r.got IS DISTINCT FROM r.want THEN
      bad := bad || format('%s constraint %s is %s', r.t, r.k, coalesce(r.got, 'missing'));
    END IF;
  END LOOP;
  FOR r IN
    SELECT u.kind, u.want
      FROM unnest(ARRAY['p', 'f'],
                  ARRAY['PRIMARY KEY (id)',
                        'FOREIGN KEY (reporter_id) REFERENCES players(id) ON DELETE CASCADE']) AS u(kind, want)
     WHERE NOT EXISTS (SELECT 1 FROM pg_constraint pc
                        WHERE pc.conrelid = to_regclass('player_report_filings')
                          AND pc.contype::text = u.kind AND pg_get_constraintdef(pc.oid) = u.want)
  LOOP
    bad := bad || format('player_report_filings has no %s', r.want);
  END LOOP;
  IF EXISTS (SELECT 1 FROM pg_constraint pc
              WHERE pc.conrelid = to_regclass('player_report_filings') AND pc.contype = 'f'
                AND pc.confrelid = to_regclass('player_reports')) THEN
    bad := bad || 'player_report_filings has a foreign key to player_reports'::text;
  END IF;
  FOR r IN
    SELECT u.i, u.t, u.want, regexp_replace(pg_get_indexdef(x.indexrelid), '^.* USING ', '') AS got
      FROM unnest(ARRAY['ix_player_reports_status_time', 'ix_player_reports_reported_time',
                        'ix_player_report_filings_reporter_time'],
                  ARRAY['player_reports', 'player_reports', 'player_report_filings'],
                  ARRAY['btree (status, created_at DESC)', 'btree (reported_id, created_at)',
                        'btree (reporter_id, filed_at)']) AS u(i, t, want)
      LEFT JOIN pg_index x ON x.indexrelid = to_regclass(u.i) AND x.indrelid = to_regclass(u.t)
                          AND NOT x.indisunique AND x.indisvalid AND x.indpred IS NULL
  LOOP
    IF r.got IS DISTINCT FROM r.want THEN
      bad := bad || format('index %s on %s is %s', r.i, r.t, coalesce(r.got, 'missing'));
    END IF;
  END LOOP;
  IF (SELECT a.attstorage FROM pg_attribute a
       WHERE a.attrelid = to_regclass('player_report_logs') AND a.attname = 'gz') IS DISTINCT FROM 'e' THEN
    bad := bad || 'player_report_logs.gz is not stored EXTERNAL'::text;
  END IF;
  IF cardinality(bad) > 0 THEN
    RAISE EXCEPTION '407 % object(s) not in this file''s form, %', cardinality(bad), array_to_string(bad, '; ');
  END IF;
  RAISE NOTICE '407 the three tables, their keys, checks and indexes stand in this file''s form; locks taken at attempt %',
    coalesce(nullif(current_setting('m407.attempts', true), ''), '(not recorded)');
END $p407$;

COMMIT;

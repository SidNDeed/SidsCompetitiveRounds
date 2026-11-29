-- 430_ban_sessions.sql
--
-- BAN-MAIL-1: the banned player's own session and the mail to the admins.
--
--   ban_sessions                 NEW table, at most one row per account: the
--                                sha256 of the ban token the mint
--                                (POST /api/v1/auth/steam/banned) issued, the
--                                ban it was issued under (ban_id, ON DELETE
--                                CASCADE), issued_at and expires_at. The raw
--                                token is never stored.
--   ck_mail_messages_kind        widened: 'ban_appeal' joins 'direct',
--                                'system_broadcast' and 'invite' (416's three).
--   ck_mail_recipients_delivery  widened: 'ban_page' joins 'delivered' and
--                                'suppressed' (297's two, declared inline, so
--                                the old check carries the server's name and
--                                is found by its definition). A 'ban_page'
--                                copy is shown by GET /api/v1/ban/appeal only.
--   mail_messages.appeal_of      NEW column, uuid, NULL, no default, no
--                                foreign key: the players id of the account
--                                whose appeal opened the message's thread.
--                                The appeal writes its sender's id, a reply
--                                copies its parent's, every other row holds
--                                NULL. It decides which copy is a 'ban_page'
--                                copy and what the ban page lists, so neither
--                                reads a thread root the retention may purge.
--                                No foreign key: the account deletion
--                                anonymises a players row and never removes
--                                it, so a key would have nothing to do, and it
--                                would take a lock on the named row at every
--                                insert. Nothing is backfilled: no appeal can
--                                stand before this file, since the word
--                                'ban_appeal' and the routes come with it, so
--                                every older row rightly holds NULL. The
--                                column carries this file's mark (CREATE OR
--                                REFUSE below).
--
-- DEPLOY ORDER: THIS FILE FIRST, THE API SECOND. The api of this build writes
-- ban_sessions rows, kind 'ban_appeal', delivery 'ban_page', and names
-- mail_messages.appeal_of at exactly two INSERT sites: _mail_write_message
-- (its INSERT and the fan-out it runs; the mail send, the mail reply and the
-- invite send write through it) and ban_appeal_send; the reply's read of its
-- parent and the ban page's reads name it too. Against the old schema those
-- writes, those reads and the ban routes fail. admin_mail_broadcast's INSERT
-- does not name the column and writes on either schema. The previous api
-- runs on the migrated schema unchanged: it never names ban_sessions or
-- appeal_of (its rows take NULL) and writes only words both checks still
-- admit.
--
-- TWO TRANSACTIONS. The first creates the table and adds the column, each
-- with its mark, and swaps each check in ONE ALTER TABLE (drop the old, add the new NOT VALID): ACCESS
-- EXCLUSIVE on mail_messages and on mail_recipients for a catalog change only,
-- no scan; rows written from then on are checked at once. `lock_timeout`
-- (5 s) bounds the wait to start behind a transaction already in flight (an
-- open read holds ACCESS SHARE, which conflicts); when it expires the first
-- transaction rolls back with nothing changed and the file is applied again.
-- The second transaction VALIDATEs both checks under SHARE UPDATE EXCLUSIVE:
-- reads and writes of both tables go on while the old rows are scanned. A run
-- stopped between the two leaves both new checks NOT VALID; a second run
-- issues nothing in its first transaction and validates in its second.
--
-- CREATE OR REFUSE, BY THE FILE'S MARK. The file never builds on an object
-- of its own name that it did not make. Each new object carries the file's
-- mark, or the file refuses:
--   - ban_sessions. No relation of that name stands in the schema: the file
--     creates the table and its index and writes its mark, a table comment
--     holding the SHA-256 of the statements between the DDL START and DDL
--     END lines (comment and blank lines dropped, each line trimmed; 427's
--     method). A name those statements create that already stands (a key's
--     index, the index, the table's row type) refuses the run before any of
--     them. ban_sessions stands as an ordinary table carrying exactly that
--     mark: the step is done and nothing is written. Anything else refuses:
--     a ban_sessions without the mark, whatever its shape (an identical one
--     too), with another mark, or not an ordinary table.
--   - mail_messages.appeal_of. Absent: the file adds it and writes its mark
--     on the column (COMMENT ON COLUMN, in the block that adds it and nowhere
--     else). Standing with exactly that mark: done, nothing written.
--     Standing without it, whatever its shape (an identical one too): the
--     file refuses.
-- The two are judged each on its own. A test database built from this
-- code's models holds appeal_of with the mark (models.py declares the same
-- text as the column's comment) and no ban_sessions (the builds leave the
-- file's table out), and the file runs to its end on it.
-- WHAT A MARK SHOWS. A marked ban_sessions was made by this file. A marked
-- appeal_of was made by this file, or by this code's own models in a test
-- build. Nothing else is claimed: the file does not compare the shape of an
-- object that carries its mark, and what is done to an object after it was
-- made is not the file's to know. The owner and the privileges follow the
-- role that applies the file; the file grants and revokes nothing.
-- A refusal is a RAISE inside the first transaction, so the transaction ends
-- with nothing of it changed.
-- The two widened checks are objects of main: each standing definition is
-- 416's (or 297's) old one, which the file swaps, or this file's, and then
-- nothing is written; any third definition is refused.
--
-- RE-RUNS. A check is swapped only when the schema holds no check of its
-- name with this file's definition; VALIDATE is issued only for a check that
-- is NOT VALID; the table and the column are found marked and nothing is
-- issued for them. A second run issues no DDL and writes no comment.
-- Re-running 416 after this file stops at its ADD CONSTRAINT (the name
-- ck_mail_messages_kind stands with four kinds) and changes nothing.
--
-- POST-CHECK. The second transaction's last block reads back the two
-- checks (exactly one names kind and exactly one names delivery, each this
-- file's, validated) and the two marks; anything else aborts it, naming what
-- it found.
--
-- SEARCH PATH. Each transaction's first block sets the path for that
-- transaction to the session's current schema and then pg_temp, last, and
-- quote_all_identifiers off (the deparsed check texts compared below read it), or
-- the file refuses when the session names pg_temp. A setting made with
-- `true` ends at its transaction's COMMIT, so the second transaction sets it
-- again: a temporary table of the same name as a table of this file is never
-- the one a statement names, in either transaction.
--
-- HOLDING BOUND. lock_timeout (5 s) bounds how long each step waits to start
-- behind a transaction already in flight. How long the file holds what it
-- took is bounded per statement and per pause: every statement by its own
-- statement_timeout (25 s), every pause between two statements by
-- idle_in_transaction_session_timeout (5 s). PostgreSQL 16 has no limit for
-- a whole transaction, and none is claimed. The first transaction counts four
-- DO blocks and five pauses from its last SET line to COMMIT (4 x 25 s +
-- 5 x 5 s = 125 s), the second three DO blocks and four pauses (3 x 25 s +
-- 4 x 5 s = 95 s), each plus its COMMIT's own flush, which no timeout covers;
-- synchronous_commit = local keeps that flush on this server. If a setting
-- expires, that transaction rolls back with nothing of it changed, and the
-- file is applied again. The only statements outside a guard are BEGIN, the
-- four SET LOCAL lines of each transaction, the DO blocks themselves and
-- COMMIT.
--
-- ROLLBACK: rollback_430_ban_sessions.sql (the api first).

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $m430path$
DECLARE
  new_path text;
  quoting text;
BEGIN
  IF pg_catalog.current_schema() IS NULL THEN
    RAISE EXCEPTION '430: search_path names no schema to create in (found: %)',
      pg_catalog.current_setting('search_path');
  END IF;
  IF pg_catalog.strpos(pg_catalog.lower(pg_catalog.current_setting('search_path')), 'pg_temp') > 0 THEN
    RAISE EXCEPTION '430: search_path names pg_temp (found: %)', pg_catalog.current_setting('search_path');
  END IF;
  new_path := pg_catalog.set_config('search_path',
                pg_catalog.format('%I, pg_temp', pg_catalog.current_schema()), true);
  quoting := pg_catalog.set_config('quote_all_identifiers', 'off', true);
END $m430path$;

-- ban_sessions: created and marked, or found marked, or refused (CREATE OR
-- REFUSE above).
DO $m430table$
DECLARE
  mark CONSTANT text := 'ban sessions, DDL sha256 3a18517e9eec153562ed7fdadcc26affc4f067478dbd75572da0f0471dcf2f35';
  taken text;
  found text;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                  WHERE n.nspname = current_schema() AND c.relname = 'ban_sessions') THEN
    SELECT string_agg(x.name, ', ' ORDER BY x.name) INTO taken
      FROM (SELECT c.relname::text AS name
              FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
             WHERE n.nspname = current_schema()
               AND c.relname IN ('pk_ban_sessions', 'uq_ban_sessions_token_hash', 'ix_ban_sessions_ban')
            UNION ALL
            SELECT t.typname::text
              FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace
             WHERE n.nspname = current_schema() AND t.typname = 'ban_sessions') x;
    IF taken IS NOT NULL THEN
      RAISE EXCEPTION '430: a name this file creates already stands in schema % (found: %)',
        current_schema(), taken;
    END IF;
    -- DDL START
    CREATE TABLE ban_sessions (
      steam_id    VARCHAR(20) NOT NULL,
      token_hash  VARCHAR(64) NOT NULL,
      ban_id      UUID        NOT NULL,
      issued_at   TIMESTAMPTZ NOT NULL,
      expires_at  TIMESTAMPTZ NOT NULL,
      CONSTRAINT pk_ban_sessions PRIMARY KEY (steam_id),
      CONSTRAINT uq_ban_sessions_token_hash UNIQUE (token_hash),
      CONSTRAINT fk_ban_sessions_ban FOREIGN KEY (ban_id) REFERENCES player_bans (id) ON DELETE CASCADE
    );
    CREATE INDEX ix_ban_sessions_ban ON ban_sessions (ban_id);
    -- DDL END
    EXECUTE format('COMMENT ON TABLE ban_sessions IS %L', mark);
  ELSE
    SELECT CASE WHEN c.relkind <> 'r' THEN 'not a table'
                WHEN obj_description(c.oid, 'pg_class') = mark THEN 'marked'
                ELSE 'unmarked' END
      INTO found
      FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
     WHERE n.nspname = current_schema() AND c.relname = 'ban_sessions';
    IF found IS DISTINCT FROM 'marked' THEN
      RAISE EXCEPTION '430: ban_sessions stands and is not marked by this file (found: %)', found;
    END IF;
  END IF;
END $m430table$;

-- mail_messages.kind admits 'ban_appeal'; mail_recipients.delivery admits
-- 'ban_page'. Each old check is found by its definition (416's, 297's) and
-- dropped in the same ALTER TABLE that adds the new one NOT VALID. Any other
-- check naming the column is left for the post-check to refuse.
DO $m430checks$
DECLARE
  old_check name;
  rel oid;
BEGIN
  SELECT c.oid INTO rel FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
   WHERE n.nspname = current_schema() AND c.relname = 'mail_messages';
  IF NOT EXISTS (
       SELECT 1 FROM pg_constraint c
        WHERE c.conrelid = rel AND c.contype = 'c' AND c.conname = 'ck_mail_messages_kind'
          AND regexp_replace(pg_get_constraintdef(c.oid), ' NOT VALID$', '')
              = 'CHECK ((kind = ANY (ARRAY[''direct''::text, ''system_broadcast''::text, ''invite''::text, ''ban_appeal''::text])))') THEN
    SELECT c.conname INTO old_check FROM pg_constraint c
     WHERE c.conrelid = rel AND c.contype = 'c'
       AND pg_get_constraintdef(c.oid)
           = 'CHECK ((kind = ANY (ARRAY[''direct''::text, ''system_broadcast''::text, ''invite''::text])))';
    IF old_check IS NULL THEN
      RAISE EXCEPTION '430: mail_messages holds no kind check of 416''s definition';
    END IF;
    EXECUTE format('ALTER TABLE mail_messages DROP CONSTRAINT %I, ADD CONSTRAINT ck_mail_messages_kind'
                   ' CHECK (kind IN (''direct'', ''system_broadcast'', ''invite'', ''ban_appeal'')) NOT VALID',
                   old_check);
  END IF;
  old_check := NULL;
  SELECT c.oid INTO rel FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
   WHERE n.nspname = current_schema() AND c.relname = 'mail_recipients';
  IF NOT EXISTS (
       SELECT 1 FROM pg_constraint c
        WHERE c.conrelid = rel AND c.contype = 'c' AND c.conname = 'ck_mail_recipients_delivery'
          AND regexp_replace(pg_get_constraintdef(c.oid), ' NOT VALID$', '')
              = 'CHECK ((delivery = ANY (ARRAY[''delivered''::text, ''suppressed''::text, ''ban_page''::text])))') THEN
    SELECT c.conname INTO old_check FROM pg_constraint c
     WHERE c.conrelid = rel AND c.contype = 'c'
       AND pg_get_constraintdef(c.oid) = 'CHECK ((delivery = ANY (ARRAY[''delivered''::text, ''suppressed''::text])))';
    IF old_check IS NULL THEN
      RAISE EXCEPTION '430: mail_recipients holds no delivery check of 297''s definition';
    END IF;
    EXECUTE format('ALTER TABLE mail_recipients DROP CONSTRAINT %I, ADD CONSTRAINT ck_mail_recipients_delivery'
                   ' CHECK (delivery IN (''delivered'', ''suppressed'', ''ban_page'')) NOT VALID',
                   old_check);
  END IF;
END $m430checks$;

-- mail_messages.appeal_of: added and marked (a catalog change under the
-- ALTER's ACCESS EXCLUSIVE, no scan: no default), or found marked, or
-- refused (CREATE OR REFUSE above).
DO $m430column$
DECLARE
  mark CONSTANT text := 'ban mail appeal mark, migration 430';
  rel oid;
  found text;
BEGIN
  SELECT c.oid INTO rel FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
   WHERE n.nspname = current_schema() AND c.relname = 'mail_messages' AND c.relkind = 'r';
  IF rel IS NULL THEN
    RAISE EXCEPTION '430: mail_messages is not a table of schema %', current_schema();
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = rel AND a.attname = 'appeal_of'
                    AND a.attnum > 0 AND NOT a.attisdropped) THEN
    ALTER TABLE mail_messages ADD COLUMN appeal_of UUID;
    EXECUTE format('COMMENT ON COLUMN mail_messages.appeal_of IS %L', mark);
  ELSE
    SELECT CASE WHEN col_description(rel, a.attnum) = mark THEN 'marked' ELSE 'unmarked' END
      INTO found
      FROM pg_attribute a
     WHERE a.attrelid = rel AND a.attname = 'appeal_of' AND a.attnum > 0 AND NOT a.attisdropped;
    IF found IS DISTINCT FROM 'marked' THEN
      RAISE EXCEPTION '430: mail_messages.appeal_of stands and is not marked by this file (found: %)', found;
    END IF;
  END IF;
END $m430column$;

COMMIT;

-- TRANSACTION 2: the path again, validate both checks (SHARE UPDATE EXCLUSIVE), then the post-check of
-- the checks and the marks.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $m430path2$
DECLARE
  new_path text;
  quoting text;
BEGIN
  IF pg_catalog.current_schema() IS NULL THEN
    RAISE EXCEPTION '430: search_path names no schema (found: %)', pg_catalog.current_setting('search_path');
  END IF;
  IF pg_catalog.strpos(pg_catalog.lower(pg_catalog.current_setting('search_path')), 'pg_temp') > 0 THEN
    RAISE EXCEPTION '430: search_path names pg_temp (found: %)', pg_catalog.current_setting('search_path');
  END IF;
  new_path := pg_catalog.set_config('search_path',
                pg_catalog.format('%I, pg_temp', pg_catalog.current_schema()), true);
  quoting := pg_catalog.set_config('quote_all_identifiers', 'off', true);
END $m430path2$;

DO $m430validate$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_constraint c JOIN pg_class r ON r.oid = c.conrelid
              JOIN pg_namespace n ON n.oid = r.relnamespace
             WHERE n.nspname = current_schema() AND r.relname = 'mail_messages'
               AND c.conname = 'ck_mail_messages_kind' AND NOT c.convalidated) THEN
    ALTER TABLE mail_messages VALIDATE CONSTRAINT ck_mail_messages_kind;
  END IF;
  IF EXISTS (SELECT 1 FROM pg_constraint c JOIN pg_class r ON r.oid = c.conrelid
              JOIN pg_namespace n ON n.oid = r.relnamespace
             WHERE n.nspname = current_schema() AND r.relname = 'mail_recipients'
               AND c.conname = 'ck_mail_recipients_delivery' AND NOT c.convalidated) THEN
    ALTER TABLE mail_recipients VALIDATE CONSTRAINT ck_mail_recipients_delivery;
  END IF;
END $m430validate$;

-- POST-CHECK: exactly one check names kind and exactly one names delivery,
-- each this file's, validated; ban_sessions and mail_messages.appeal_of each
-- carry this file's mark.
DO $m430check$
DECLARE
  table_mark CONSTANT text := 'ban sessions, DDL sha256 3a18517e9eec153562ed7fdadcc26affc4f067478dbd75572da0f0471dcf2f35';
  column_mark CONSTANT text := 'ban mail appeal mark, migration 430';
  found text;
  marks text;
BEGIN
  SELECT format('ban_sessions %s, appeal_of %s',
                COALESCE((SELECT CASE WHEN c.relkind = 'r' AND obj_description(c.oid, 'pg_class') = table_mark
                                      THEN 'marked' ELSE 'unmarked' END
                            FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                           WHERE n.nspname = current_schema() AND c.relname = 'ban_sessions'), 'absent'),
                COALESCE((SELECT CASE WHEN col_description(a.attrelid, a.attnum) = column_mark
                                      THEN 'marked' ELSE 'unmarked' END
                            FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid
                            JOIN pg_namespace n ON n.oid = c.relnamespace
                           WHERE n.nspname = current_schema() AND c.relname = 'mail_messages'
                             AND a.attname = 'appeal_of' AND a.attnum > 0 AND NOT a.attisdropped), 'absent'))
    INTO marks;
  IF marks IS DISTINCT FROM 'ban_sessions marked, appeal_of marked' THEN
    RAISE EXCEPTION '430: post-check: the table and the column are not both marked by this file (found: %)', marks;
  END IF;
  SELECT string_agg(format('%s %s %s', r.relname, c.conname, pg_get_constraintdef(c.oid)), '; '
                    ORDER BY r.relname, c.conname)
    INTO found
    FROM pg_constraint c JOIN pg_class r ON r.oid = c.conrelid JOIN pg_namespace n ON n.oid = r.relnamespace
   WHERE n.nspname = current_schema() AND c.contype = 'c'
     AND ((r.relname = 'mail_messages' AND pg_get_constraintdef(c.oid) ~ '\mkind\M')
          OR (r.relname = 'mail_recipients' AND pg_get_constraintdef(c.oid) ~ '\mdelivery\M'));
  IF found IS DISTINCT FROM
       'mail_messages ck_mail_messages_kind CHECK ((kind = ANY (ARRAY[''direct''::text, ''system_broadcast''::text, '
       '''invite''::text, ''ban_appeal''::text]))); mail_recipients ck_mail_recipients_delivery CHECK ((delivery = '
       'ANY (ARRAY[''delivered''::text, ''suppressed''::text, ''ban_page''::text])))' THEN
    RAISE EXCEPTION '430: the kind and delivery checks differ from this file (found: %)', found;
  END IF;
END $m430check$;

COMMIT;

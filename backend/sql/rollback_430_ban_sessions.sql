-- rollback_430_ban_sessions.sql
--
-- Reverses migration 430: drops ban_sessions and mail_messages.appeal_of, and
-- puts back the kind check of 416 (three kinds) and the delivery check of 297
-- (two words, under the name the server gave 297's inline check).
--
-- ORDER: the api goes first. Deploy the previous api, which never names
-- ban_sessions or appeal_of and writes neither new word, and then apply this
-- file.
--
-- What it changes in rows, before the old checks return (they would refuse
-- them):
--   - every mail_recipients copy with delivery 'ban_page' becomes
--     'suppressed': such a copy was shown only by GET /api/v1/ban/appeal,
--     which the previous api does not have, so no reader of the previous api
--     ever showed it, and none shows it after this file;
--   - every mail_messages row of kind 'ban_appeal' becomes kind 'direct'.
--     Its text is the player's own, so it is kept; its key stays in the
--     reserved space (version digit 0) no request can name, and its admins'
--     copies stay delivered, as any direct mail's.
-- What it loses: every ban_sessions row (each ban token stops opening the
-- ban routes, which the previous api does not have) and every appeal mark
-- (appeal_of; the previous api reads none).
--
-- MARKS. The file drops ban_sessions only when it carries 430's table mark
-- (the comment 430 writes when it creates the table) and appeal_of only when
-- it carries 430's column mark (the comment 430 writes when it adds the
-- column, which models.py declares as the column's comment). An unmarked
-- ban_sessions (or one that is not an ordinary table) or an unmarked
-- appeal_of refuses the file in its first block, before any row or check is
-- touched; the refusal is a RAISE, so the first transaction ends with
-- nothing changed. An absent one is not an error: a second run finds both
-- gone.
--
-- Two transactions, as 430: the table and the column dropped, then the rows
-- and the checks swapped NOT VALID, in the first; VALIDATE in the second. Each transaction's
-- first block sets its own path (the session's current schema, then pg_temp
-- last) and quote_all_identifiers off, as 430's do, so a temporary table of a
-- name this file uses is never the one a statement names. A run stopped
-- between them is taken up by a second run. A second run issues nothing.
--
-- HOLDING BOUND. As 430, per statement (statement_timeout 25 s) and per
-- pause (idle_in_transaction_session_timeout 5 s): the first transaction
-- counts three DO blocks and four pauses (3 x 25 s + 4 x 5 s = 95 s), the
-- second three DO blocks and four pauses (95 s), each plus its COMMIT's own
-- flush; synchronous_commit = local keeps that flush on this server.

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $r430path$
DECLARE
  new_path text;
  quoting text;
BEGIN
  IF pg_catalog.current_schema() IS NULL THEN
    RAISE EXCEPTION 'rollback 430: search_path names no schema (found: %)', pg_catalog.current_setting('search_path');
  END IF;
  IF pg_catalog.strpos(pg_catalog.lower(pg_catalog.current_setting('search_path')), 'pg_temp') > 0 THEN
    RAISE EXCEPTION 'rollback 430: search_path names pg_temp (found: %)', pg_catalog.current_setting('search_path');
  END IF;
  new_path := pg_catalog.set_config('search_path',
                pg_catalog.format('%I, pg_temp', pg_catalog.current_schema()), true);
  quoting := pg_catalog.set_config('quote_all_identifiers', 'off', true);
END $r430path$;

-- ban_sessions and mail_messages.appeal_of: each is dropped only when it
-- carries 430's mark; an unmarked one of either refuses the file before any
-- row or check is touched (MARKS above).
DO $r430marks$
DECLARE
  table_mark CONSTANT text := 'ban sessions, DDL sha256 3a18517e9eec153562ed7fdadcc26affc4f067478dbd75572da0f0471dcf2f35';
  column_mark CONSTANT text := 'ban mail appeal mark, migration 430';
  rel oid;
  tbl text;
  col text;
BEGIN
  SELECT CASE WHEN c.relkind <> 'r' THEN 'not a table'
              WHEN obj_description(c.oid, 'pg_class') = table_mark THEN 'marked'
              ELSE 'unmarked' END
    INTO tbl
    FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
   WHERE n.nspname = current_schema() AND c.relname = 'ban_sessions';
  SELECT c.oid INTO rel FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
   WHERE n.nspname = current_schema() AND c.relname = 'mail_messages' AND c.relkind = 'r';
  SELECT CASE WHEN col_description(rel, a.attnum) = column_mark THEN 'marked' ELSE 'unmarked' END
    INTO col
    FROM pg_attribute a
   WHERE a.attrelid = rel AND a.attname = 'appeal_of' AND a.attnum > 0 AND NOT a.attisdropped;
  IF (tbl IS NOT NULL AND tbl <> 'marked') OR (col IS NOT NULL AND col <> 'marked') THEN
    RAISE EXCEPTION 'rollback 430: ban_sessions or mail_messages.appeal_of stands without 430''s mark (found: ban_sessions %, appeal_of %)',
      COALESCE(tbl, 'absent'), COALESCE(col, 'absent');
  END IF;
  IF tbl = 'marked' THEN
    DROP TABLE ban_sessions;
  END IF;
  IF col = 'marked' THEN
    ALTER TABLE mail_messages DROP COLUMN appeal_of;
  END IF;
END $r430marks$;

DO $r430undo$
DECLARE
  rel oid;
BEGIN
  SELECT c.oid INTO rel FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
   WHERE n.nspname = current_schema() AND c.relname = 'mail_recipients';
  IF EXISTS (SELECT 1 FROM pg_constraint c WHERE c.conrelid = rel AND c.contype = 'c'
                AND c.conname = 'ck_mail_recipients_delivery') THEN
    UPDATE mail_recipients SET delivery = 'suppressed' WHERE delivery = 'ban_page';
    ALTER TABLE mail_recipients DROP CONSTRAINT ck_mail_recipients_delivery,
      ADD CONSTRAINT mail_recipients_delivery_check CHECK (delivery IN ('delivered', 'suppressed')) NOT VALID;
  END IF;
  SELECT c.oid INTO rel FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
   WHERE n.nspname = current_schema() AND c.relname = 'mail_messages';
  IF EXISTS (SELECT 1 FROM pg_constraint c WHERE c.conrelid = rel AND c.contype = 'c'
                AND c.conname = 'ck_mail_messages_kind'
                AND regexp_replace(pg_get_constraintdef(c.oid), ' NOT VALID$', '')
                    <> 'CHECK ((kind = ANY (ARRAY[''direct''::text, ''system_broadcast''::text, ''invite''::text])))') THEN
    UPDATE mail_messages SET kind = 'direct' WHERE kind = 'ban_appeal';
    ALTER TABLE mail_messages DROP CONSTRAINT ck_mail_messages_kind,
      ADD CONSTRAINT ck_mail_messages_kind CHECK (kind IN ('direct', 'system_broadcast', 'invite')) NOT VALID;
  END IF;
END $r430undo$;

COMMIT;

-- TRANSACTION 2: the path again, validate both checks, then the post-check.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $r430path2$
DECLARE
  new_path text;
  quoting text;
BEGIN
  IF pg_catalog.current_schema() IS NULL THEN
    RAISE EXCEPTION 'rollback 430: search_path names no schema (found: %)', pg_catalog.current_setting('search_path');
  END IF;
  IF pg_catalog.strpos(pg_catalog.lower(pg_catalog.current_setting('search_path')), 'pg_temp') > 0 THEN
    RAISE EXCEPTION 'rollback 430: search_path names pg_temp (found: %)', pg_catalog.current_setting('search_path');
  END IF;
  new_path := pg_catalog.set_config('search_path',
                pg_catalog.format('%I, pg_temp', pg_catalog.current_schema()), true);
  quoting := pg_catalog.set_config('quote_all_identifiers', 'off', true);
END $r430path2$;

DO $r430validate$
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
               AND c.conname = 'mail_recipients_delivery_check' AND NOT c.convalidated) THEN
    ALTER TABLE mail_recipients VALIDATE CONSTRAINT mail_recipients_delivery_check;
  END IF;
END $r430validate$;

-- POST-CHECK: 416's and 297's checks, validated; no ban_sessions and no
-- appeal_of in the schema.
DO $r430check$
DECLARE
  found text;
BEGIN
  SELECT string_agg(format('%s %s %s', r.relname, c.conname, pg_get_constraintdef(c.oid)), '; '
                    ORDER BY r.relname, c.conname)
    INTO found
    FROM pg_constraint c JOIN pg_class r ON r.oid = c.conrelid JOIN pg_namespace n ON n.oid = r.relnamespace
   WHERE n.nspname = current_schema() AND c.contype = 'c'
     AND ((r.relname = 'mail_messages' AND pg_get_constraintdef(c.oid) ~ '\mkind\M')
          OR (r.relname = 'mail_recipients' AND pg_get_constraintdef(c.oid) ~ '\mdelivery\M'));
  IF found IS DISTINCT FROM
       'mail_messages ck_mail_messages_kind CHECK ((kind = ANY (ARRAY[''direct''::text, ''system_broadcast''::text, '
       '''invite''::text]))); mail_recipients mail_recipients_delivery_check CHECK ((delivery = '
       'ANY (ARRAY[''delivered''::text, ''suppressed''::text])))'
     OR EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                 WHERE n.nspname = current_schema() AND c.relname = 'ban_sessions')
     OR EXISTS (SELECT 1 FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid
                  JOIN pg_namespace n ON n.oid = c.relnamespace
                 WHERE n.nspname = current_schema() AND c.relname = 'mail_messages'
                   AND a.attname = 'appeal_of' AND a.attnum > 0 AND NOT a.attisdropped) THEN
    RAISE EXCEPTION 'rollback 430: the schema differs from 416''s and 297''s (found: %)', found;
  END IF;
END $r430check$;

COMMIT;

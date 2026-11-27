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
--                                every older row rightly holds NULL.
--
-- DEPLOY ORDER: THIS FILE FIRST, THE API SECOND. The api of this build writes
-- ban_sessions rows, kind 'ban_appeal', delivery 'ban_page', and names
-- mail_messages.appeal_of in every mail write and in the fan-out; against the
-- old schema its mail writes and its ban routes fail. The previous api runs
-- on the migrated schema unchanged: it never names ban_sessions or appeal_of
-- (its rows take NULL) and writes only words both checks still admit.
--
-- TWO TRANSACTIONS. The first creates the table, adds the column and swaps
-- each check in ONE ALTER TABLE (drop the old, add the new NOT VALID): ACCESS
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
-- CREATE OR REFUSE. ban_sessions is created when no relation of that name
-- stands in the schema. When one stands, it must be exactly this file's, or
-- the file raises with nothing changed: each column's name, place, type with
-- its modifier, not null, default expression, generated and identity kind and
-- collation; every constraint by name and definition; every index by name and
-- whole definition (unique, method, columns in order, predicate) and its
-- validity; a permanent, ordinary table with row security off, no trigger of
-- its own, no rule, no inheritance either way, and no constraint of another
-- table that references it. The same holds for mail_messages.appeal_of: added
-- when absent, and when it stands every attribute above must be this file's.
-- The owner and the privileges are not compared: they follow the role that
-- applies the file, not the file.
--
-- RE-RUNS. A check is swapped only when the schema holds no check of its
-- name with this file's definition; VALIDATE is issued only for a check that
-- is NOT VALID; the column is added only when absent. A second run issues no
-- DDL. Re-running 416 after this file stops at its ADD CONSTRAINT (the name
-- ck_mail_messages_kind stands with four kinds) and changes nothing.
--
-- SEARCH PATH. Each transaction's first block sets the path for that
-- transaction to the session's current schema and then pg_temp, last, and
-- quote_all_identifiers off (the deparsed texts compared below read it), or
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
-- a whole transaction, and none is claimed. The first transaction counts five
-- DO blocks and six pauses from its last SET line to COMMIT (5 x 25 s +
-- 6 x 5 s = 155 s), the second three DO blocks and four pauses (3 x 25 s +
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

DO $m430table$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                  WHERE n.nspname = current_schema() AND c.relname = 'ban_sessions') THEN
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
  END IF;
END $m430table$;

-- The shape of ban_sessions, exactly (CREATE OR REFUSE). Read only.
DO $m430shape$
DECLARE
  t oid;
  tbl text;
  cols text;
  cons text;
  idx text;
BEGIN
  SELECT c.oid INTO t FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
   WHERE n.nspname = current_schema() AND c.relname = 'ban_sessions' AND c.relkind = 'r';
  SELECT format('persistence %s, row security %s/%s, own triggers %s, rules %s, inheritance %s, referenced by %s',
                c.relpersistence, c.relrowsecurity::text, c.relforcerowsecurity::text,
                (SELECT count(*) FROM pg_trigger g WHERE g.tgrelid = t AND NOT g.tgisinternal),
                (SELECT count(*) FROM pg_rewrite w WHERE w.ev_class = t),
                (SELECT count(*) FROM pg_inherits h WHERE h.inhrelid = t OR h.inhparent = t),
                (SELECT count(*) FROM pg_constraint f WHERE f.confrelid = t AND f.conrelid <> t))
    INTO tbl FROM pg_class c WHERE c.oid = t;
  SELECT string_agg(format('%s %s %s default %s generated %s identity %s collation %s',
                           a.attname, format_type(a.atttypid, a.atttypmod),
                           CASE WHEN a.attnotnull THEN 'not null' ELSE 'null' END,
                           COALESCE(pg_get_expr(d.adbin, d.adrelid), '-'),
                           CASE WHEN a.attgenerated = '' THEN '-' ELSE a.attgenerated::text END,
                           CASE WHEN a.attidentity = '' THEN '-' ELSE a.attidentity::text END,
                           COALESCE(co.collname::text, '-')), ', ' ORDER BY a.attnum)
    INTO cols
    FROM pg_attribute a
    LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
    LEFT JOIN pg_collation co ON co.oid = a.attcollation
   WHERE a.attrelid = t AND a.attnum > 0 AND NOT a.attisdropped;
  SELECT string_agg(format('%s %s', x.conname, pg_get_constraintdef(x.oid)), '; ' ORDER BY x.conname)
    INTO cons FROM pg_constraint x WHERE x.conrelid = t;
  SELECT string_agg(format('%s valid %s', regexp_replace(pg_get_indexdef(i.indexrelid), ' ON \S+ USING ', ' USING '),
                           (i.indisvalid AND i.indisready AND i.indislive)::text), '; ' ORDER BY ic.relname)
    INTO idx FROM pg_index i JOIN pg_class ic ON ic.oid = i.indexrelid WHERE i.indrelid = t;
  IF t IS NULL
     OR tbl IS DISTINCT FROM 'persistence p, row security false/false, own triggers 0, rules 0, inheritance 0, referenced by 0'
     OR cols IS DISTINCT FROM
          'steam_id character varying(20) not null default - generated - identity - collation default, '
          'token_hash character varying(64) not null default - generated - identity - collation default, '
          'ban_id uuid not null default - generated - identity - collation -, '
          'issued_at timestamp with time zone not null default - generated - identity - collation -, '
          'expires_at timestamp with time zone not null default - generated - identity - collation -'
     OR cons IS DISTINCT FROM 'fk_ban_sessions_ban FOREIGN KEY (ban_id) REFERENCES player_bans(id) ON DELETE CASCADE; '
                              'pk_ban_sessions PRIMARY KEY (steam_id); uq_ban_sessions_token_hash UNIQUE (token_hash)'
     OR idx IS DISTINCT FROM 'CREATE INDEX ix_ban_sessions_ban USING btree (ban_id) valid true; '
                             'CREATE UNIQUE INDEX pk_ban_sessions USING btree (steam_id) valid true; '
                             'CREATE UNIQUE INDEX uq_ban_sessions_token_hash USING btree (token_hash) valid true' THEN
    RAISE EXCEPTION '430: ban_sessions has another shape (table: %; columns: %; constraints: %; indexes: %)',
      tbl, cols, cons, idx;
  END IF;
END $m430shape$;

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

-- mail_messages.appeal_of: added when absent (a catalog change under the
-- ALTER's ACCESS EXCLUSIVE, no scan: no default), then every attribute of the
-- column standing is this file's, or the file refuses.
DO $m430column$
DECLARE
  rel oid;
  col text;
BEGIN
  SELECT c.oid INTO rel FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
   WHERE n.nspname = current_schema() AND c.relname = 'mail_messages' AND c.relkind = 'r';
  IF NOT EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = rel AND a.attname = 'appeal_of'
                    AND a.attnum > 0 AND NOT a.attisdropped) THEN
    ALTER TABLE mail_messages ADD COLUMN appeal_of UUID;
  END IF;
  SELECT format('%s %s %s default %s generated %s identity %s collation %s',
                a.attname, format_type(a.atttypid, a.atttypmod),
                CASE WHEN a.attnotnull THEN 'not null' ELSE 'null' END,
                COALESCE(pg_get_expr(d.adbin, d.adrelid), '-'),
                CASE WHEN a.attgenerated = '' THEN '-' ELSE a.attgenerated::text END,
                CASE WHEN a.attidentity = '' THEN '-' ELSE a.attidentity::text END,
                COALESCE(co.collname::text, '-'))
    INTO col
    FROM pg_attribute a
    LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
    LEFT JOIN pg_collation co ON co.oid = a.attcollation
   WHERE a.attrelid = rel AND a.attname = 'appeal_of' AND a.attnum > 0 AND NOT a.attisdropped;
  IF col IS DISTINCT FROM 'appeal_of uuid null default - generated - identity - collation -' THEN
    RAISE EXCEPTION '430: mail_messages.appeal_of has another shape (found: %)', col;
  END IF;
END $m430column$;

COMMIT;

-- TRANSACTION 2: the path again, validate both checks (SHARE UPDATE EXCLUSIVE), then the post-check.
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
-- each this file's, validated.
DO $m430check$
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
       '''invite''::text, ''ban_appeal''::text]))); mail_recipients ck_mail_recipients_delivery CHECK ((delivery = '
       'ANY (ARRAY[''delivered''::text, ''suppressed''::text, ''ban_page''::text])))' THEN
    RAISE EXCEPTION '430: the kind and delivery checks differ from this file (found: %)', found;
  END IF;
END $m430check$;

COMMIT;

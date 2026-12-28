-- 497: four nullable columns and three indexes that this batch's api reads and writes.
--
--   mail_messages.relay_owed_at           when the queueing of a mail's Discord copies first failed; NULL when none is owed.
--       Set by mail_discord.queue_mail_relay in the mail's own transaction, cleared by relay_owed_sweep.
--   ix_mail_messages_relay_owed           that sweep's probe, every minute.
--   mail_censor_hits.idempotency_key      the key of the send that the censor refused, so that the same send again is one hit.
--       NULL on the hits of the previous api.
--   deleted_steam_ids.held_walked_to      how far the walk of the held reports has come for this deletion, every row up to it
--       done; NULL: from the beginning. The same value on every deletion of one walk.
--   match_report_quarantine.scrub_seen    a sha256 of the row's own values and of the number of the walk's rules, as the walk
--       last left the row unchanged; NULL: not yet. It names nobody and is compared with nothing but itself.
--   ix_bug_reports_log_filename           the log sweep asks which files a row names; bug_reports had no index on the name.
--   idx_player_items_item                 how many copies of an item are sold: the shop's page, a purchase, a gift, an artist's
--       own list. The table's key begins with the player, so each of them read the whole table.
--
-- Nothing is rewritten: every column is added without a default. The api that does not know them goes on working on the changed
-- schema (it names its own columns in every INSERT and UPDATE, and none of the new ones is NOT NULL), so the api can be rolled
-- back without this file.
--
-- WHO READS bug_reports.kind, beside the lists in the headers of 336 and 373: with this batch `submit_bug_report` asks for the
-- day's number of reports in a function of its own, `_quota_or_raise` (kind = 'report'). 336 is long applied: no new order.
--
-- DEPLOY ORDER: THIS FILE FIRST, then the api.
-- Rollback: rollback_497_mail_log_and_held_marks.sql, after the api is rolled back.
--
-- FORM: run it statement by statement (psql -f, or psql reading it on stdin; not --single-transaction): one statement stands
-- outside of a transaction, the index of player_items, built CONCURRENTLY. Purchases, gifts and grants are written on while it
-- builds. It waits for the transactions that were open when it began, so do not run this file while a dump is being taken.
-- THE BUILD ENDS ITSELF: a statement_timeout of 3 minutes stands in front of it and is taken away behind it. A transaction that
-- stays open for longer, one that only reads too, ends the file with "canceling statement due to statement timeout". It is SET,
-- not SET LOCAL, which does nothing outside of a transaction.
-- The rest: seven transactions, each with the four SET LOCAL lines right after its BEGIN. One table to a transaction, so none holds the
-- locks of two tables against the running api. A lock is held for 30 s at most (25 s for the statement, 5 s idle), on mail_messages,
-- which has two statements, for 60 s, and in each for the COMMIT's own local flush. The last one reads and changes nothing.
-- STOPPED HALF WAY (a lock not given in 5 s, a build not done in 3 minutes): what was committed stays and does no harm. RUN THE
-- WHOLE FILE AGAIN: every step is IF NOT EXISTS, and a second run of a finished file changes nothing. Only a build of
-- player_items' index that was stopped leaves an index that is not valid. PostgreSQL reads nothing through it, and IF NOT EXISTS
-- passes over it, so the step in front of the build takes it away: only an index of exactly that name, on exactly that table, that
-- is not valid; never one that is. For the DROP it needs the table for itself, for a moment. It asks first whether a build on that
-- table still runs (a run whose client was cut goes on in the server) and then ends the file at once; else it waits for the table
-- for 1 s at most, for whoever reads player_items behind it waits as long. Ended by either: nothing is changed, run the file later.
-- The last step still refuses an index that is not valid, or a column of another type: that column's way out is the rollback file.

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

ALTER TABLE mail_messages
    ADD COLUMN IF NOT EXISTS relay_owed_at timestamptz DEFAULT NULL;

CREATE INDEX IF NOT EXISTS ix_mail_messages_relay_owed
    ON mail_messages (relay_owed_at)
    WHERE relay_owed_at IS NOT NULL;

COMMIT;

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

ALTER TABLE mail_censor_hits
    ADD COLUMN IF NOT EXISTS idempotency_key uuid DEFAULT NULL;

COMMIT;

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

ALTER TABLE deleted_steam_ids
    ADD COLUMN IF NOT EXISTS held_walked_to uuid DEFAULT NULL;

COMMIT;

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

ALTER TABLE match_report_quarantine
    ADD COLUMN IF NOT EXISTS scrub_seen text DEFAULT NULL;

COMMIT;

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

CREATE INDEX IF NOT EXISTS ix_bug_reports_log_filename
    ON bug_reports (log_filename);

COMMIT;

-- What a stopped build left. Nothing in the api waits for this step, so it gives way: a lock not given in 1 s ends the file.
BEGIN;
SET LOCAL lock_timeout = '1s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $m497a$
DECLARE
  table_ oid := to_regclass(quote_ident(current_schema()) || '.player_items');
  index_ oid;
BEGIN
  SELECT i.indexrelid INTO index_
    FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid
   WHERE i.indrelid = table_ AND c.relname = 'idx_player_items_item' AND NOT i.indisvalid;
  IF index_ IS NULL THEN
    RETURN;
  END IF;
  -- A build that runs holds the table against the DROP until it ends, and every read behind the DROP's request would wait too.
  -- This question sees another role's build only when the role that runs the file may read all statistics, and a build that it does
  -- not see is met by the lock's 1 s, where the file ends the same way.
  IF EXISTS (SELECT 1 FROM pg_stat_progress_create_index p JOIN pg_database d ON d.oid = p.datid
              WHERE d.datname = current_database() AND p.relid = table_) THEN
    RAISE EXCEPTION '497: an index of player_items is being built at this moment: this run ends here and leaves it alone'
      USING HINT = 'Wait until that build has ended, then run this file again.';
  END IF;
  LOCK TABLE player_items IN ACCESS EXCLUSIVE MODE;
  IF EXISTS (SELECT 1 FROM pg_index WHERE indexrelid = index_ AND NOT indisvalid) THEN
    DROP INDEX idx_player_items_item;
    RAISE NOTICE '497: idx_player_items_item was not valid (a stopped build left it): taken away, built anew by the next step';
  END IF;
END
$m497a$;

COMMIT;

SET statement_timeout = '3min';
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_player_items_item
    ON player_items (item_id);
RESET statement_timeout;

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $m497$
DECLARE
  cols_ text;
  idx_ text;
BEGIN
  SELECT string_agg(w.t || '.' || w.c || ' is ' || COALESCE(i.data_type, 'missing') || ', not ' || w.d, '; ' ORDER BY w.t)
    INTO cols_
    FROM (VALUES ('mail_messages', 'relay_owed_at', 'timestamp with time zone'),
                 ('mail_censor_hits', 'idempotency_key', 'uuid'),
                 ('deleted_steam_ids', 'held_walked_to', 'uuid'),
                 ('match_report_quarantine', 'scrub_seen', 'text')) AS w(t, c, d)
    LEFT JOIN information_schema.columns i
      ON i.table_schema = current_schema() AND i.table_name = w.t AND i.column_name = w.c
   WHERE i.data_type IS DISTINCT FROM w.d;
  SELECT string_agg(w.n, ', ' ORDER BY w.n) INTO idx_
    FROM (VALUES ('ix_mail_messages_relay_owed'), ('ix_bug_reports_log_filename'), ('idx_player_items_item')) AS w(n)
   WHERE NOT EXISTS (SELECT 1 FROM pg_class c JOIN pg_index i ON i.indexrelid = c.oid
                      WHERE c.relnamespace = (SELECT oid FROM pg_namespace WHERE nspname = current_schema())
                        AND c.relname = w.n AND i.indisvalid);
  IF cols_ IS NOT NULL OR idx_ IS NOT NULL THEN
    RAISE EXCEPTION '497: post-check FAILED: columns: %; indexes missing or not valid: %',
      COALESCE(cols_, 'all four good'), COALESCE(idx_, 'none')
      USING HINT = 'Missing, or an index that is not valid: run this file again. Another type: run '
                   'rollback_497_mail_log_and_held_marks.sql, then this file again. Do not deploy the api before it passes.';
  END IF;
  RAISE NOTICE '497: post-check OK: four columns and three indexes ready';
END
$m497$;

COMMIT;

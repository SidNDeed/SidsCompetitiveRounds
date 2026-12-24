-- 502_indexes_once.sql
-- Three indexes go that no statement of the api needs and that neither box has read since it counts (4 October 2026).
-- No row and no column is touched.
--   idx_card_offers_card, ix_ffa_card_offers_card     the api reads the offers of a player or all of them, never those of a card
--   idx_ranked_series_last_activity    conditions and orders ask the column only inside COALESCE, GREATEST or one arm of an OR; a statement
--                                     about active series could walk the whole index, and none did
-- The last one also keeps PostgreSQL from the cheap form of an update (HOT) at every stamp of ranked_series.last_activity_at.
--
-- No code names these indexes, and no answer depends on them. models.py does not declare them.
--
-- DEPLOY ORDER: THIS FILE FIRST; there is no api that belongs to it, and every api runs with and without it.
-- Rollback: rollback_502_indexes_once.sql, at any time.
--
-- WHAT IT ASKS FIRST: the transaction below reads the catalog and changes nothing. When one of the three names stands on
-- something other than the index described here (another table or schema, other columns or condition, a unique index, the
-- index of a partitioned table or one attached to it, or an index that a constraint holds), it stops the file, by name, and
-- nothing is dropped. A missing name is passed over; an index that is NOT VALID (a stopped build) is dropped with the rest.
--
-- FORM: run it statement by statement and stopping at the first error (psql with ON_ERROR_STOP, -f or on stdin; not
-- --single-transaction). Each index is dropped CONCURRENTLY, in a statement of its own outside of a transaction: it waits for
-- the transactions that use its table and holds up no reader and no writer on the primary. On a standby its last step waits
-- for the reads that hold the index open, 30 seconds at most by today's setting.
-- It is run once, by one operator, in the landing's own hour, with no other index work meanwhile: the look at the names and
-- the drops are separate statements.
-- STOPPED HALF WAY: an index whose drop was stopped may be left not valid. Run the file again whole when the transaction
-- that it waited for has ended: that run drops it. A second run of a finished file changes nothing.

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $m502$
DECLARE
  other_ text;
BEGIN
  -- pg_get_indexdef writes a varchar column in a condition as (status)::text; both spellings are read as status.
  SELECT string_agg(w.n, ', ' ORDER BY w.n) INTO other_
    FROM (VALUES
            ('idx_card_offers_card', 'card_offers', 'btree (card_name)'),
            ('ix_ffa_card_offers_card', 'ffa_card_offers', 'btree (card_name)'),
            ('idx_ranked_series_last_activity', 'ranked_series',
             'btree (last_activity_at DESC) WHERE (status = ''active''::text)')
         ) AS w(n, t, d)
   WHERE to_regclass(w.n) IS NOT NULL
     AND NOT EXISTS (
         SELECT 1
           FROM pg_index i
           JOIN pg_class c ON c.oid = i.indexrelid
           JOIN pg_class t ON t.oid = i.indrelid
          WHERE i.indexrelid = to_regclass(w.n)
            AND c.relnamespace = (SELECT oid FROM pg_namespace WHERE nspname = current_schema())
            AND t.relnamespace = c.relnamespace
            AND t.relname = w.t
            AND c.relkind = 'i' AND NOT c.relispartition
            AND NOT i.indisunique
            AND NOT EXISTS (SELECT 1 FROM pg_constraint k WHERE k.conindid = i.indexrelid)
            AND replace(substr(pg_get_indexdef(i.indexrelid),
                               strpos(pg_get_indexdef(i.indexrelid), ' USING ') + 7),
                        '(status)::text', 'status') = w.d);
  IF other_ IS NOT NULL THEN
    RAISE EXCEPTION '502: nothing is dropped: not the index this file drops: %', other_
      USING HINT = 'Look at each one named, rename or drop it by hand, then run this file again.';
  END IF;
  RAISE NOTICE '502: check OK';
END
$m502$;

COMMIT;

-- A drop waits 10 seconds at most for any one of those transactions; then it fails and the file ends there, with that index
-- perhaps not valid (STOPPED HALF WAY, above).
SET lock_timeout = '10s';

DROP INDEX CONCURRENTLY IF EXISTS idx_ranked_series_last_activity;
DROP INDEX CONCURRENTLY IF EXISTS idx_card_offers_card;
DROP INDEX CONCURRENTLY IF EXISTS ix_ffa_card_offers_card;

SET lock_timeout = DEFAULT;

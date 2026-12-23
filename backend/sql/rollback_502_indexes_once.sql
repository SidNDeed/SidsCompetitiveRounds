-- rollback_502_indexes_once.sql
-- Reverses migration 502: builds its three indexes again, with the definitions they had. No row and no column is touched.
--
-- ORDER: none. Every api runs with and without the three.
--
-- FORM: run it statement by statement and stopping at the first error (psql with ON_ERROR_STOP, -f or on stdin; not
-- --single-transaction). Each index is built CONCURRENTLY, in a statement of its own outside of a transaction: the table is
-- written on while it builds. A build waits for the transactions that were open when it began, 10 seconds at most for any one
-- of them, so do not run this file while a dump is being taken.
-- The one transaction at the end reads the catalog and changes nothing. It asks for EACH of the three that it stands on the
-- right table with the right columns and condition, that it is valid, and that no constraint holds it.
-- STOPPED HALF WAY: a build that was stopped leaves an index that is not valid, and IF NOT EXISTS passes over it, as it passes
-- over an index of that name with another definition. The last step refuses both and names them. NOT VALID: run 502, which
-- drops it with the others, then this file again. DEFINED OTHERWISE: that index is not this file's and 502 refuses it too; look
-- at it, rename or drop it by hand, then run this file again. A second run of a finished file changes nothing.

SET lock_timeout = '10s';

CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_card_offers_card
    ON card_offers USING btree (card_name);
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_ffa_card_offers_card
    ON ffa_card_offers USING btree (card_name);
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_ranked_series_last_activity
    ON ranked_series USING btree (last_activity_at DESC) WHERE ((status)::text = 'active'::text);

SET lock_timeout = DEFAULT;

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $r502$
DECLARE
  wrong_ text;
BEGIN
  -- pg_get_indexdef writes a varchar column in a condition as (status)::text; both spellings are read as status.
  SELECT string_agg(w.n, ', ' ORDER BY w.n) INTO wrong_
    FROM (VALUES
            ('idx_card_offers_card', 'card_offers', 'btree (card_name)'),
            ('ix_ffa_card_offers_card', 'ffa_card_offers', 'btree (card_name)'),
            ('idx_ranked_series_last_activity', 'ranked_series',
             'btree (last_activity_at DESC) WHERE (status = ''active''::text)')
         ) AS w(n, t, d)
   WHERE NOT EXISTS (
         SELECT 1
           FROM pg_index i
           JOIN pg_class c ON c.oid = i.indexrelid
           JOIN pg_class t ON t.oid = i.indrelid
          WHERE c.relnamespace = (SELECT oid FROM pg_namespace WHERE nspname = current_schema())
            AND c.relname = w.n
            AND c.relkind = 'i' AND NOT c.relispartition
            AND t.relname = w.t
            AND NOT i.indisunique
            AND i.indisvalid
            AND NOT EXISTS (SELECT 1 FROM pg_constraint k WHERE k.conindid = i.indexrelid)
            AND replace(substr(pg_get_indexdef(i.indexrelid),
                               strpos(pg_get_indexdef(i.indexrelid), ' USING ') + 7),
                        '(status)::text', 'status') = w.d);
  IF wrong_ IS NOT NULL THEN
    RAISE EXCEPTION 'rollback_502: post-check FAILED: missing, not valid or defined otherwise: %', wrong_
      USING HINT = 'Missing: run this file again. Not valid: run 502_indexes_once.sql, then this file again. '
                   'Defined otherwise: 502 refuses it too; look at it, rename or drop it by hand, then run this file again.';
  END IF;
  RAISE NOTICE 'rollback_502: post-check OK: three indexes ready';
END
$r502$;

COMMIT;

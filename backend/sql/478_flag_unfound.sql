-- 478_flag_unfound.sql
--
-- WHAT. Two nullable columns on seat_evidence_findings and one index:
--
--   unfound_rev  the rule set under which this flagged finding was judged
--                again and not found
--   unfound_at   when that judging ran
--
-- A finding that raised a flag is never removed. When its game or sitting is
-- judged again and the check no longer finds it, nothing stored said so. The
-- two columns hold three facts:
--
--   both null                no later judging failed to find it
--   unfound_rev and _at set  judged under that rule set, and not found
--   unfound_at alone         judged again and not found, but the judging does
--                            not answer for this check (a check of the game
--                            failed, or a card window read part of its days)
--
-- Only rows with a flag are ever marked. A finding that is produced again is
-- cleared. No default and no fill: a row that stands today has no such fact
-- stored, and null says exactly that.
--
-- INDEX. ix_seat_evidence_findings_flag (flag_id) WHERE flag_id IS NOT NULL:
-- the cheat page and the admin's flag list read findings by their flag, and no
-- index of the table begins with that column.
--
-- Requires 368 (the table). Reads and writes no row.
--
-- DEPLOY ORDER: THIS FILE FIRST, then the api. The older api never names the
-- columns: its inserts leave them null and its updates leave them alone. The
-- newer api on a table without them marks nothing and says nothing about any
-- flag.
--
-- RE-RUNS. Each step stands under its own guard on the catalog: a second run
-- issues no ALTER and no CREATE, and moves no stored fact.
--
-- LOCKS. ADD COLUMN takes ACCESS EXCLUSIVE and CREATE INDEX takes SHARE on
-- seat_evidence_findings, both held to COMMIT; neither column has a default,
-- so no row is rewritten. lock_timeout bounds the wait (5 s), statement_timeout
-- the one DO block and idle_in_transaction_session_timeout a runner stopped
-- before COMMIT (25 s + 5 s). synchronous_commit = local: the COMMIT waits for
-- no standby. The table holds one row per finding.
--
-- FORM: BEGIN, the four SET LOCAL lines, one DO block, COMMIT.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $unfound$
DECLARE
  tab regclass := to_regclass(format('%I.seat_evidence_findings', current_schema()));
  got text;
BEGIN
  IF tab IS NULL THEN
    RAISE EXCEPTION 'flag_unfound: seat_evidence_findings is missing in schema %', current_schema();
  END IF;

  IF NOT EXISTS (SELECT 1 FROM pg_attribute a
                  WHERE a.attrelid = tab AND a.attname = 'unfound_rev' AND NOT a.attisdropped) THEN
    ALTER TABLE seat_evidence_findings ADD COLUMN unfound_rev VARCHAR(16);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_attribute a
                  WHERE a.attrelid = tab AND a.attname = 'unfound_at' AND NOT a.attisdropped) THEN
    ALTER TABLE seat_evidence_findings ADD COLUMN unfound_at TIMESTAMPTZ;
  END IF;
  IF to_regclass(format('%I.ix_seat_evidence_findings_flag', current_schema())) IS NULL THEN
    CREATE INDEX ix_seat_evidence_findings_flag ON seat_evidence_findings (flag_id)
      WHERE flag_id IS NOT NULL;
  END IF;

  -- The post-check: the guards above only ask whether a name exists.
  SELECT string_agg(a.attname || ' ' || format_type(a.atttypid, a.atttypmod)
                    || CASE WHEN a.attnotnull THEN ' not null' ELSE '' END
                    || CASE WHEN a.atthasdef THEN ' default' ELSE '' END, ', ' ORDER BY a.attname)
    INTO got
    FROM pg_attribute a
   WHERE a.attrelid = tab AND a.attname IN ('unfound_at', 'unfound_rev') AND NOT a.attisdropped;
  IF got IS DISTINCT FROM 'unfound_at timestamp with time zone, unfound_rev character varying(16)' THEN
    RAISE EXCEPTION 'flag_unfound: the columns are "%", not the two nullable ones of this file',
      coalesce(got, 'missing');
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_index i
                  WHERE i.indexrelid = to_regclass(format('%I.ix_seat_evidence_findings_flag', current_schema()))
                    AND i.indrelid = tab AND i.indisvalid AND i.indnatts = 1 AND NOT i.indisunique
                    AND pg_get_indexdef(i.indexrelid, 1, true) = 'flag_id'
                    AND pg_get_expr(i.indpred, i.indrelid) = '(flag_id IS NOT NULL)') THEN
    RAISE EXCEPTION 'flag_unfound: ix_seat_evidence_findings_flag is not the index of this file';
  END IF;
END
$unfound$;

COMMIT;

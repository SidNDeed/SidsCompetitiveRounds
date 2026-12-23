-- 476_finding_first_found.sql
--
-- WHAT. seat_evidence_findings.first_found_at: when the stored row of a
-- finding was first written. The table's two other times say other things:
--
--   computed_at  the last pass that produced the finding. A sitting pass
--                judges its whole window each time, so every stored finding it
--                still produces gets a new computed_at on every pass.
--   changed_at   the last pass whose details differed from the stored ones.
--
-- THE DEFAULT, stated here and in models.py: NOT NULL DEFAULT now(). The
-- INSERT that makes a row leaves the column out and takes the default; no
-- UPDATE and no ON CONFLICT clause of the api names it. So a later pass and a
-- later rule set leave it alone, and a finding that was removed and is
-- produced again is a new row with a new time.
--
-- THE FILL, stated here: a row that stands when the column is added gets
-- LEAST(computed_at, changed_at), the earliest time it still holds. The api
-- writes changed_at only together with computed_at, so changed_at is normally
-- the smaller; both are now(), a transaction's START, so two transactions that
-- overlapped can have left them the other way round. The true first time of
-- such a row may be earlier and is not stored anywhere. Every domain of the
-- table is filled alike.
--
-- DEPLOY ORDER: THIS FILE FIRST, then the api that reads the column. The older
-- api runs on the new table: its inserts take the default.
--
-- RE-RUNS. The ADD and the fill stand under one guard on the catalog, so a
-- second run issues neither, writes no row and takes no lock on the table: a
-- fill outside the guard would write changed_at over a first time. After the
-- rollback file, this file adds and fills the column anew from the two times
-- the rows hold then.
--
-- LOCKS. ADD COLUMN takes ACCESS EXCLUSIVE on seat_evidence_findings and holds
-- it, with the fill, until COMMIT. lock_timeout bounds the wait for it (5 s);
-- statement_timeout the one DO block and idle_in_transaction_session_timeout a
-- runner stopped before COMMIT (25 s + 5 s). synchronous_commit = local: the
-- COMMIT waits for no standby. The table holds one row per finding.
--
-- FORM: BEGIN, the four SET LOCAL lines, one DO block, COMMIT.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $firstfound$
DECLARE
  tab regclass := to_regclass(format('%I.seat_evidence_findings', current_schema()));
  got text;
BEGIN
  IF tab IS NULL THEN
    RAISE EXCEPTION 'first_found_at: seat_evidence_findings is missing in schema %', current_schema();
  END IF;

  IF NOT EXISTS (SELECT 1 FROM pg_attribute a
                  WHERE a.attrelid = tab AND a.attname = 'first_found_at' AND NOT a.attisdropped) THEN
    ALTER TABLE seat_evidence_findings
      ADD COLUMN first_found_at TIMESTAMPTZ NOT NULL DEFAULT now();
    UPDATE seat_evidence_findings SET first_found_at = LEAST(computed_at, changed_at);
  END IF;

  -- The post-check: the guard above only asks whether the name exists.
  SELECT format_type(a.atttypid, a.atttypmod) || CASE WHEN a.attnotnull THEN ' not null' ELSE '' END
         || coalesce(' default ' || pg_get_expr(d.adbin, d.adrelid), '')
    INTO got
    FROM pg_attribute a LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
   WHERE a.attrelid = tab AND a.attname = 'first_found_at' AND NOT a.attisdropped;
  IF got IS DISTINCT FROM 'timestamp with time zone not null default now()' THEN
    RAISE EXCEPTION 'first_found_at: the column is "%", not timestamp with time zone not null default now()',
      coalesce(got, 'missing');
  END IF;
END
$firstfound$;

COMMIT;

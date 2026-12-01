-- rollback_434_pc_trade_gold.sql
-- Reverses migration 434: drops pc_trade_review_params, pc_trade_review_marks
-- (with its index pc_trade_review_marks_one_open) and pc_trade_gold_pauses;
-- drops the CHECKs pc_trades_gold_range, pc_trades_gold_one_side,
-- pc_trades_gold_for_cards, pc_trades_two_sides_gold and pc_trades_gold_marks
-- and the columns a_gold, b_gold, gold_moved_at and gold_returned_at of
-- pc_trades; puts back 353's CHECK pc_trades_two_sides
-- and 353's body of pc_trades_guard.
--
-- ORDER: the api of the gold lane goes first (deploy the previous api, or
-- every trade route fails on the missing columns).
--
-- REFUSES, with nothing changed, while a gold column of pc_trades or a table
-- of the three names stands without 434's mark (a column or table 434 did
-- not make is not this file's to drop; the mark is the one 434 writes, the
-- same literal, which a test holds equal).
--
-- REFUSES, with nothing changed, while any pc_trades row holds gold or has
-- an empty side: 353's CHECK cannot stand over such a row, and dropping the
-- gold columns would erase what an executed trade paid. Such rows are a
-- person's decision (which trades to keep), never this file's. The table is
-- locked ACCESS EXCLUSIVE before the rows are read, so none appears between
-- the read and the drops.
--
-- What this loses: the review parameters (set them again by the admin route
-- after a re-apply of 434), the review marks and the gold pauses. The gold
-- ledger rows (gold_transactions) and the moderator log stay.
--
-- RERUN: every step is guarded on the catalog; after a complete rollback a
-- second run finds nothing to drop, takes no lock on pc_trades beyond its
-- catalog reads, and changes nothing.
--
-- Same form and bound as 434 (learning #1072): wait 5 s for a lock, hold at
-- most 25 s + 5 s before COMMIT, plus the COMMIT's local completion
-- (synchronous_commit = local: no standby wait), which no setting bounds.

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $r434$
DECLARE
  sch pg_catalog.name := pg_catalog.current_schema();
  tbl pg_catalog.oid := pg_catalog.to_regclass(pg_catalog.format('%I.pc_trades', sch))::pg_catalog.oid;
  mark CONSTANT pg_catalog.text := 'trade gold 434, DDL sha256 d104806c981c64390decb81b1000c7a4858e4cc513264d6bec1e622f18053f9a';
  unmarked pg_catalog.text;
  has_gold boolean;
  n_bad int8;
  guard_src text;
  guard_body text := $g353$
DECLARE
    i integer;
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.status IS DISTINCT FROM 'proposed' THEN
            RAISE EXCEPTION 'pc_trades: a trade is inserted as proposed, not %', NEW.status;
        END IF;
        IF NEW.closed_at IS NOT NULL OR NEW.closed_by IS NOT NULL OR NEW.close_nonce IS NOT NULL
           OR NEW.void_reason IS NOT NULL OR NEW.executed_at IS NOT NULL
           OR NEW.reversed_at IS NOT NULL OR NEW.reversed_by IS NOT NULL THEN
            RAISE EXCEPTION 'pc_trades: a new trade carries no closing stamp';
        END IF;
        IF array_ndims(NEW.a_prints) IS DISTINCT FROM 1 OR array_ndims(NEW.b_prints) IS DISTINCT FROM 1 THEN
            RAISE EXCEPTION 'pc_trades: each side is a one-dimensional list of print ids';
        END IF;
        FOR i IN array_lower(NEW.a_prints, 1) .. array_upper(NEW.a_prints, 1) LOOP
            IF NEW.a_prints[i] IS NULL
               OR (i > array_lower(NEW.a_prints, 1) AND NEW.a_prints[i - 1] >= NEW.a_prints[i]) THEN
                RAISE EXCEPTION 'pc_trades: a_prints must be strictly ascending, with no NULL or duplicate';
            END IF;
        END LOOP;
        FOR i IN array_lower(NEW.b_prints, 1) .. array_upper(NEW.b_prints, 1) LOOP
            IF NEW.b_prints[i] IS NULL
               OR (i > array_lower(NEW.b_prints, 1) AND NEW.b_prints[i - 1] >= NEW.b_prints[i]) THEN
                RAISE EXCEPTION 'pc_trades: b_prints must be strictly ascending, with no NULL or duplicate';
            END IF;
        END LOOP;
        RETURN NEW;
    END IF;
    IF NEW.id IS DISTINCT FROM OLD.id
       OR NEW.pair_lo IS DISTINCT FROM OLD.pair_lo
       OR NEW.pair_hi IS DISTINCT FROM OLD.pair_hi
       OR NEW.proposer IS DISTINCT FROM OLD.proposer
       OR NEW.a_prints IS DISTINCT FROM OLD.a_prints
       OR NEW.b_prints IS DISTINCT FROM OLD.b_prints
       OR NEW.digest IS DISTINCT FROM OLD.digest
       OR NEW.propose_nonce IS DISTINCT FROM OLD.propose_nonce
       OR NEW.proposer_generation IS DISTINCT FROM OLD.proposer_generation
       OR NEW.counterparty_generation IS DISTINCT FROM OLD.counterparty_generation
       OR NEW.created_at IS DISTINCT FROM OLD.created_at
       OR NEW.expires_at IS DISTINCT FROM OLD.expires_at THEN
        RAISE EXCEPTION 'pc_trades: the terms of a trade never change after the proposal';
    END IF;
    IF NOT ((OLD.status || '->' || NEW.status) = ANY (ARRAY[
            'proposed->executing', 'proposed->declined', 'proposed->cancelled', 'proposed->expired',
            'proposed->void', 'executing->executed', 'executed->reversed'])) THEN
        RAISE EXCEPTION 'pc_trades: % -> % is not a status transition', OLD.status, NEW.status;
    END IF;
    RETURN NEW;
END
$g353$;
BEGIN
  IF tbl IS NULL THEN
    RAISE NOTICE 'rollback 434: no pc_trades in the current schema %; nothing to do', sch;
    RETURN;
  END IF;
  PERFORM pg_catalog.set_config('search_path', pg_catalog.format('pg_catalog, %I, pg_temp', sch), true);
  IF pg_catalog.to_regclass('pc_trades')::pg_catalog.oid IS DISTINCT FROM tbl THEN
    RAISE EXCEPTION 'rollback 434: pc_trades under the pinned search path is not %; nothing changed', tbl::pg_catalog.regclass;
  END IF;
  has_gold := (SELECT count(*) FROM pg_attribute a WHERE a.attrelid = tbl AND a.attname IN ('a_gold', 'b_gold')
                  AND a.attnum > 0 AND NOT a.attisdropped) = 2;

  -- 0. the refusal: a gold column or a table of 434's names standing
  --    without 434's mark (it was not made by 434)
  unmarked := (SELECT pg_catalog.string_agg(x.name, ', ' ORDER BY x.name) FROM (
                 SELECT a.attname::pg_catalog.text AS name FROM pg_catalog.pg_attribute a
                  WHERE a.attrelid OPERATOR(pg_catalog.=) tbl AND a.attnum > 0 AND NOT a.attisdropped
                    AND a.attname OPERATOR(pg_catalog.=) ANY (ARRAY['a_gold', 'b_gold', 'gold_moved_at',
                                                                    'gold_returned_at']::pg_catalog.name[])
                    AND pg_catalog.col_description(tbl, a.attnum) IS DISTINCT FROM mark
                 UNION ALL
                 SELECT c.relname::pg_catalog.text FROM pg_catalog.pg_class c
                  WHERE c.relnamespace OPERATOR(pg_catalog.=) (SELECT t.relnamespace FROM pg_catalog.pg_class t
                                                                WHERE t.oid OPERATOR(pg_catalog.=) tbl)
                    AND c.relname OPERATOR(pg_catalog.=) ANY (ARRAY['pc_trade_gold_pauses', 'pc_trade_review_marks',
                                                                    'pc_trade_review_params']::pg_catalog.name[])
                    AND (c.relkind OPERATOR(pg_catalog.<>) 'r'::pg_catalog."char"
                         OR pg_catalog.obj_description(c.oid, 'pg_class') IS DISTINCT FROM mark)) x);
  IF unmarked IS NOT NULL THEN
    RAISE EXCEPTION 'rollback 434: % stand(s) without 434''s mark; nothing changed', unmarked;
  END IF;

  -- 1. the refusal: a row with gold or an empty side
  IF has_gold OR NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = tbl AND conname = 'pc_trades_two_sides') THEN
    EXECUTE pg_catalog.format('LOCK TABLE %I.pc_trades IN ACCESS EXCLUSIVE MODE', sch);
    IF has_gold THEN
      EXECUTE pg_catalog.format('SELECT count(*) FROM %I.pc_trades WHERE a_gold <> 0 OR b_gold <> 0'
                                ' OR cardinality(a_prints) = 0 OR cardinality(b_prints) = 0', sch) INTO n_bad;
    ELSE
      EXECUTE pg_catalog.format('SELECT count(*) FROM %I.pc_trades'
                                ' WHERE cardinality(a_prints) = 0 OR cardinality(b_prints) = 0', sch) INTO n_bad;
    END IF;
    IF n_bad > 0 THEN
      RAISE EXCEPTION 'rollback 434: % trade row(s) hold gold or have an empty side; nothing changed. A person decides which trades to keep', n_bad;
    END IF;
  END IF;

  -- 2. 353's CHECK back, then the gold CHECKs and columns out
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = tbl AND conname = 'pc_trades_two_sides') THEN
    EXECUTE pg_catalog.format('ALTER TABLE %I.pc_trades ADD CONSTRAINT pc_trades_two_sides'
      ' CHECK (cardinality(a_prints) >= 1 AND cardinality(b_prints) >= 1 AND NOT (a_prints && b_prints))', sch);
  END IF;
  IF EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = tbl AND conname IN (
        'pc_trades_gold_range', 'pc_trades_gold_one_side', 'pc_trades_gold_for_cards', 'pc_trades_two_sides_gold',
        'pc_trades_gold_marks'))
     OR EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = tbl AND a.attnum > 0 AND NOT a.attisdropped
                   AND a.attname IN ('a_gold', 'b_gold', 'gold_moved_at', 'gold_returned_at')) THEN
    EXECUTE pg_catalog.format('ALTER TABLE %I.pc_trades'
      ' DROP CONSTRAINT IF EXISTS pc_trades_gold_range,'
      ' DROP CONSTRAINT IF EXISTS pc_trades_gold_one_side,'
      ' DROP CONSTRAINT IF EXISTS pc_trades_gold_for_cards,'
      ' DROP CONSTRAINT IF EXISTS pc_trades_two_sides_gold,'
      ' DROP CONSTRAINT IF EXISTS pc_trades_gold_marks,'
      ' DROP COLUMN IF EXISTS a_gold,'
      ' DROP COLUMN IF EXISTS b_gold,'
      ' DROP COLUMN IF EXISTS gold_moved_at,'
      ' DROP COLUMN IF EXISTS gold_returned_at', sch);
  END IF;

  -- 3. 353's guard body back, while the body differs
  SELECT p.prosrc INTO guard_src FROM pg_proc p
   WHERE p.proname = 'pc_trades_guard' AND p.pronargs = 0
     AND p.pronamespace = (SELECT n.oid FROM pg_namespace n WHERE n.nspname = sch);
  IF guard_src IS NOT NULL AND guard_src IS DISTINCT FROM guard_body THEN
    EXECUTE pg_catalog.format('CREATE OR REPLACE FUNCTION %I.pc_trades_guard() RETURNS trigger LANGUAGE plpgsql AS %L',
                              sch, guard_body);
  END IF;

  -- 4. the three tables
  IF pg_catalog.to_regclass(pg_catalog.format('%I.pc_trade_review_params', sch)) IS NOT NULL THEN
    EXECUTE pg_catalog.format('DROP TABLE %I.pc_trade_review_params', sch);
  END IF;
  IF pg_catalog.to_regclass(pg_catalog.format('%I.pc_trade_review_marks', sch)) IS NOT NULL THEN
    EXECUTE pg_catalog.format('DROP TABLE %I.pc_trade_review_marks', sch);
  END IF;
  IF pg_catalog.to_regclass(pg_catalog.format('%I.pc_trade_gold_pauses', sch)) IS NOT NULL THEN
    EXECUTE pg_catalog.format('DROP TABLE %I.pc_trade_gold_pauses', sch);
  END IF;
  RAISE NOTICE 'rollback 434: trade gold schema removed from schema %', sch;
END
$r434$;

COMMIT;

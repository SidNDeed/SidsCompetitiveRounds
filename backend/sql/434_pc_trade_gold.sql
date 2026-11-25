-- 434_pc_trade_gold.sql
-- Player Cards trading with gold (TRADE-GOLD-1): a trade may hold gold on at
-- most ONE side, 1 to 2000, and only paid for cards. Cards for cards stays as
-- it was; gold for gold and gold for nothing cannot be stored.
--
--   pc_trades.a_gold, pc_trades.b_gold  gold pair_lo gives, gold pair_hi
--                    gives (the convention of a_prints and b_prints); INTEGER
--                    NOT NULL DEFAULT 0, so every existing row reads 0.
--   pc_trades.gold_moved_at, pc_trades.gold_returned_at  TIMESTAMPTZ NULL:
--                    the mark the accept writes right after its money
--                    statements, and the mark the reversal writes right after
--                    its own. The guard refuses a row holding gold reaching
--                    'executed' without the first or 'reversed' without the
--                    second, so "the cards moved and the gold did not" is a
--                    state the table cannot hold, whichever build serves. Each
--                    is written once (the first only while 'executing', the
--                    second only while 'executed') and never changes after.
--   CHECK pc_trades_gold_marks       neither mark on a row without gold.
--   CHECK pc_trades_gold_range       each 0 to 2000.
--   CHECK pc_trades_gold_one_side    a_gold = 0 OR b_gold = 0.
--   CHECK pc_trades_gold_for_cards   the side that RECEIVES gold gives at
--                    least one print.
--   CHECK pc_trades_two_sides_gold   each side gives a print or gold, and no
--                    print is on both sides. It REPLACES 353's
--                    pc_trades_two_sides (each side at least one print), which
--                    this file drops once the new one stands.
--   FUNCTION pc_trades_guard         353's trigger function, replaced: a side
--                    may be empty (the gold payer's), and a_gold and b_gold
--                    join the terms that never change after the proposal.
--   pc_trade_gold_pauses             one row per account whose gold trades
--                    are paused until an admin clears it.
--   pc_trade_review_marks            the pattern check's marks; at most one
--                    open (uncleared) mark per account (a unique partial
--                    index).
--   pc_trade_review_params           ONE row (id = 1) holding the pattern
--                    check's parameters. No file of the repository writes it:
--                    an admin route does. With no row, gold is off.
--
-- player_id in the three new tables names players.id with no foreign key, so
-- this file takes no lock on players. The api writes those rows under the
-- player's own row lock.
--
-- FORM (learning #1072): BEGIN, four SET LOCAL lines, ONE DO block, COMMIT.
-- lock_timeout bounds each lock wait at 5 s. The hold before COMMIT is
-- bounded by statement_timeout plus idle_in_transaction_session_timeout,
-- 25 s + 5 s = 30 s (PostgreSQL 16 has no transaction_timeout; the two
-- budgets are separate). The COMMIT's own local completion (the WAL flush and
-- the transaction-status write) is outside every setting; synchronous_commit
-- = local keeps it from waiting on any standby.
--
-- RERUN. Every step inside the DO block is guarded on the catalog: a column,
-- CHECK, table or index that stands is left alone (no lock beyond the DO
-- block's catalog reads), the old CHECK is dropped only while it stands, and
-- the function is replaced only when its body differs from this file's. A
-- second run therefore changes nothing. A same-named column of another type,
-- or a missing pc_trades, refuses the whole file with nothing applied.
-- Re-applying 353 after this file puts 353's guard body back (353 replaces
-- its functions unconditionally); apply this file again after it.
--
-- DEPLOY ORDER: THIS FILE FIRST, then the api (primary first, then the
-- standby). The api of this lane reads a_gold and b_gold in every trade
-- statement and its schema probe answers trading_unavailable until they
-- exist. The api before this file stays safe after it: it never names the new
-- columns or tables, its inserts take the defaults (0), and every trade it can
-- propose has a print on each side.

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $m434$
DECLARE
  sch pg_catalog.name := pg_catalog.current_schema();
  tbl pg_catalog.oid := pg_catalog.to_regclass(pg_catalog.format('%I.pc_trades', sch))::pg_catalog.oid;
  int_oid pg_catalog.oid := 'pg_catalog.int4'::pg_catalog.regtype::pg_catalog.oid;
  tstz_oid pg_catalog.oid := 'pg_catalog.timestamptz'::pg_catalog.regtype::pg_catalog.oid;
  ty pg_catalog.oid;
  col text;
  guard_src text;
  guard_body text := $g434$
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
        IF NEW.gold_moved_at IS NOT NULL OR NEW.gold_returned_at IS NOT NULL THEN
            RAISE EXCEPTION 'pc_trades: a new trade carries no gold mark';
        END IF;
        IF (cardinality(NEW.a_prints) > 0 AND array_ndims(NEW.a_prints) IS DISTINCT FROM 1)
           OR (cardinality(NEW.b_prints) > 0 AND array_ndims(NEW.b_prints) IS DISTINCT FROM 1) THEN
            RAISE EXCEPTION 'pc_trades: each side is a one-dimensional list of print ids';
        END IF;
        IF cardinality(NEW.a_prints) > 0 THEN
            FOR i IN array_lower(NEW.a_prints, 1) .. array_upper(NEW.a_prints, 1) LOOP
                IF NEW.a_prints[i] IS NULL
                   OR (i > array_lower(NEW.a_prints, 1) AND NEW.a_prints[i - 1] >= NEW.a_prints[i]) THEN
                    RAISE EXCEPTION 'pc_trades: a_prints must be strictly ascending, with no NULL or duplicate';
                END IF;
            END LOOP;
        END IF;
        IF cardinality(NEW.b_prints) > 0 THEN
            FOR i IN array_lower(NEW.b_prints, 1) .. array_upper(NEW.b_prints, 1) LOOP
                IF NEW.b_prints[i] IS NULL
                   OR (i > array_lower(NEW.b_prints, 1) AND NEW.b_prints[i - 1] >= NEW.b_prints[i]) THEN
                    RAISE EXCEPTION 'pc_trades: b_prints must be strictly ascending, with no NULL or duplicate';
                END IF;
            END LOOP;
        END IF;
        RETURN NEW;
    END IF;
    IF NEW.id IS DISTINCT FROM OLD.id
       OR NEW.pair_lo IS DISTINCT FROM OLD.pair_lo
       OR NEW.pair_hi IS DISTINCT FROM OLD.pair_hi
       OR NEW.proposer IS DISTINCT FROM OLD.proposer
       OR NEW.a_prints IS DISTINCT FROM OLD.a_prints
       OR NEW.b_prints IS DISTINCT FROM OLD.b_prints
       OR NEW.a_gold IS DISTINCT FROM OLD.a_gold
       OR NEW.b_gold IS DISTINCT FROM OLD.b_gold
       OR NEW.digest IS DISTINCT FROM OLD.digest
       OR NEW.propose_nonce IS DISTINCT FROM OLD.propose_nonce
       OR NEW.proposer_generation IS DISTINCT FROM OLD.proposer_generation
       OR NEW.counterparty_generation IS DISTINCT FROM OLD.counterparty_generation
       OR NEW.created_at IS DISTINCT FROM OLD.created_at
       OR NEW.expires_at IS DISTINCT FROM OLD.expires_at THEN
        RAISE EXCEPTION 'pc_trades: the terms of a trade never change after the proposal';
    END IF;
    IF (OLD.gold_moved_at IS NOT NULL AND NEW.gold_moved_at IS DISTINCT FROM OLD.gold_moved_at)
       OR (OLD.gold_returned_at IS NOT NULL AND NEW.gold_returned_at IS DISTINCT FROM OLD.gold_returned_at) THEN
        RAISE EXCEPTION 'pc_trades: a gold mark never changes once written';
    END IF;
    IF OLD.gold_moved_at IS NULL AND NEW.gold_moved_at IS NOT NULL AND OLD.status IS DISTINCT FROM 'executing' THEN
        RAISE EXCEPTION 'pc_trades: gold_moved_at is written only while the trade is executing';
    END IF;
    IF OLD.gold_returned_at IS NULL AND NEW.gold_returned_at IS NOT NULL AND OLD.status IS DISTINCT FROM 'executed' THEN
        RAISE EXCEPTION 'pc_trades: gold_returned_at is written only while the trade is executed';
    END IF;
    IF OLD.status = NEW.status
       AND (NEW.gold_moved_at IS DISTINCT FROM OLD.gold_moved_at OR NEW.gold_returned_at IS DISTINCT FROM OLD.gold_returned_at)
       AND ROW(NEW.closed_at, NEW.closed_by, NEW.close_nonce, NEW.void_reason, NEW.executed_at, NEW.reversed_at, NEW.reversed_by)
           IS NOT DISTINCT FROM ROW(OLD.closed_at, OLD.closed_by, OLD.close_nonce, OLD.void_reason, OLD.executed_at, OLD.reversed_at, OLD.reversed_by) THEN
        RETURN NEW;                              -- a gold mark alone, written in its own status (checked above)
    END IF;
    IF NOT ((OLD.status || '->' || NEW.status) = ANY (ARRAY[
            'proposed->executing', 'proposed->declined', 'proposed->cancelled', 'proposed->expired',
            'proposed->void', 'executing->executed', 'executed->reversed'])) THEN
        RAISE EXCEPTION 'pc_trades: % -> % is not a status transition', OLD.status, NEW.status;
    END IF;
    IF (NEW.a_gold > 0 OR NEW.b_gold > 0) AND NEW.status = 'executed' AND OLD.status IS DISTINCT FROM 'executed'
       AND NEW.gold_moved_at IS NULL THEN
        RAISE EXCEPTION 'pc_trades: trade % holds gold and cannot execute before its gold moved', NEW.id;
    END IF;
    IF (NEW.a_gold > 0 OR NEW.b_gold > 0) AND NEW.status = 'reversed' AND OLD.status IS DISTINCT FROM 'reversed'
       AND NEW.gold_returned_at IS NULL THEN
        RAISE EXCEPTION 'pc_trades: trade % holds gold and cannot be reversed before its gold returned', NEW.id;
    END IF;
    RETURN NEW;
END
$g434$;
BEGIN
  IF tbl IS NULL THEN
    RAISE EXCEPTION '434: no pc_trades in the current schema %; apply 353 first. Nothing applied', sch;
  END IF;
  PERFORM pg_catalog.set_config('search_path', pg_catalog.format('pg_catalog, %I, pg_temp', sch), true);
  IF pg_catalog.to_regclass('pc_trades')::pg_catalog.oid IS DISTINCT FROM tbl THEN
    RAISE EXCEPTION '434: pc_trades under the pinned search path is not %; nothing applied', tbl::pg_catalog.regclass;
  END IF;

  -- 1. the four columns
  FOREACH col IN ARRAY ARRAY['a_gold', 'b_gold'] LOOP
    ty := NULL;
    SELECT a.atttypid INTO ty FROM pg_attribute a
     WHERE a.attrelid = tbl AND a.attname = col AND a.attnum > 0 AND NOT a.attisdropped;
    IF ty IS NULL THEN
      EXECUTE pg_catalog.format('ALTER TABLE %I.pc_trades ADD COLUMN %I INTEGER NOT NULL DEFAULT 0', sch, col);
    ELSIF ty IS DISTINCT FROM int_oid THEN
      RAISE EXCEPTION '434: pc_trades.% is %, not integer; nothing applied', col, pg_catalog.format_type(ty, NULL);
    END IF;
  END LOOP;
  FOREACH col IN ARRAY ARRAY['gold_moved_at', 'gold_returned_at'] LOOP
    ty := NULL;
    SELECT a.atttypid INTO ty FROM pg_attribute a
     WHERE a.attrelid = tbl AND a.attname = col AND a.attnum > 0 AND NOT a.attisdropped;
    IF ty IS NULL THEN
      EXECUTE pg_catalog.format('ALTER TABLE %I.pc_trades ADD COLUMN %I TIMESTAMPTZ NULL', sch, col);
    ELSIF ty IS DISTINCT FROM tstz_oid THEN
      RAISE EXCEPTION '434: pc_trades.% is %, not timestamptz; nothing applied', col, pg_catalog.format_type(ty, NULL);
    END IF;
  END LOOP;

  -- 2. the five CHECKs, each added while absent
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = tbl AND conname = 'pc_trades_gold_marks') THEN
    EXECUTE pg_catalog.format('ALTER TABLE %I.pc_trades ADD CONSTRAINT pc_trades_gold_marks'
      ' CHECK (a_gold > 0 OR b_gold > 0 OR (gold_moved_at IS NULL AND gold_returned_at IS NULL))', sch);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = tbl AND conname = 'pc_trades_gold_range') THEN
    EXECUTE pg_catalog.format('ALTER TABLE %I.pc_trades ADD CONSTRAINT pc_trades_gold_range'
      ' CHECK (a_gold BETWEEN 0 AND 2000 AND b_gold BETWEEN 0 AND 2000)', sch);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = tbl AND conname = 'pc_trades_gold_one_side') THEN
    EXECUTE pg_catalog.format('ALTER TABLE %I.pc_trades ADD CONSTRAINT pc_trades_gold_one_side'
      ' CHECK (a_gold = 0 OR b_gold = 0)', sch);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = tbl AND conname = 'pc_trades_gold_for_cards') THEN
    EXECUTE pg_catalog.format('ALTER TABLE %I.pc_trades ADD CONSTRAINT pc_trades_gold_for_cards'
      ' CHECK ((a_gold = 0 OR cardinality(b_prints) >= 1) AND (b_gold = 0 OR cardinality(a_prints) >= 1))', sch);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = tbl AND conname = 'pc_trades_two_sides_gold') THEN
    EXECUTE pg_catalog.format('ALTER TABLE %I.pc_trades ADD CONSTRAINT pc_trades_two_sides_gold'
      ' CHECK ((cardinality(a_prints) >= 1 OR a_gold > 0) AND (cardinality(b_prints) >= 1 OR b_gold > 0)'
      ' AND NOT (a_prints && b_prints))', sch);
  END IF;
  -- 353's CHECK goes only once its replacement stands
  IF EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = tbl AND conname = 'pc_trades_two_sides') THEN
    EXECUTE pg_catalog.format('ALTER TABLE %I.pc_trades DROP CONSTRAINT pc_trades_two_sides', sch);
  END IF;

  -- 3. the guard function, replaced while its body differs
  SELECT p.prosrc INTO guard_src FROM pg_proc p
   WHERE p.proname = 'pc_trades_guard' AND p.pronargs = 0
     AND p.pronamespace = (SELECT n.oid FROM pg_namespace n WHERE n.nspname = sch);
  IF guard_src IS NULL THEN
    RAISE EXCEPTION '434: no pc_trades_guard() in schema %; apply 353 first. Nothing applied', sch;
  END IF;
  IF guard_src IS DISTINCT FROM guard_body THEN
    EXECUTE pg_catalog.format('CREATE OR REPLACE FUNCTION %I.pc_trades_guard() RETURNS trigger LANGUAGE plpgsql AS %L',
                              sch, guard_body);
  END IF;

  -- 4. the three tables and the one index
  IF pg_catalog.to_regclass(pg_catalog.format('%I.pc_trade_gold_pauses', sch)) IS NULL THEN
    EXECUTE pg_catalog.format('CREATE TABLE %I.pc_trade_gold_pauses ('
      ' player_id UUID PRIMARY KEY,'
      ' paused_at TIMESTAMPTZ NOT NULL DEFAULT now(),'
      ' paused_by TEXT NOT NULL,'
      ' mark_id BIGINT NULL)', sch);
  END IF;
  IF pg_catalog.to_regclass(pg_catalog.format('%I.pc_trade_review_marks', sch)) IS NULL THEN
    EXECUTE pg_catalog.format('CREATE TABLE %I.pc_trade_review_marks ('
      ' id BIGSERIAL PRIMARY KEY,'
      ' player_id UUID NOT NULL,'
      ' trade_id UUID NULL,'
      ' params_digest TEXT NOT NULL,'
      ' measures JSONB NOT NULL,'
      ' created_at TIMESTAMPTZ NOT NULL DEFAULT now(),'
      ' cleared_at TIMESTAMPTZ NULL,'
      ' cleared_by TEXT NULL,'
      ' CONSTRAINT pc_trade_review_marks_cleared CHECK ((cleared_at IS NULL) = (cleared_by IS NULL)))', sch);
  END IF;
  IF pg_catalog.to_regclass(pg_catalog.format('%I.pc_trade_review_marks_one_open', sch)) IS NULL THEN
    EXECUTE pg_catalog.format('CREATE UNIQUE INDEX pc_trade_review_marks_one_open'
      ' ON %I.pc_trade_review_marks (player_id) WHERE cleared_at IS NULL', sch);
  END IF;
  IF pg_catalog.to_regclass(pg_catalog.format('%I.pc_trade_review_params', sch)) IS NULL THEN
    EXECUTE pg_catalog.format('CREATE TABLE %I.pc_trade_review_params ('
      ' id SMALLINT PRIMARY KEY CHECK (id = 1),'
      ' doc JSONB NOT NULL,'
      ' digest TEXT NOT NULL,'
      ' set_by TEXT NOT NULL,'
      ' set_at TIMESTAMPTZ NOT NULL DEFAULT now())', sch);
  END IF;

  -- 5. the positive signal: every object stands and 353's CHECK is gone
  IF (SELECT count(*) FROM pg_constraint WHERE conrelid = tbl AND conname IN (
        'pc_trades_gold_range', 'pc_trades_gold_one_side', 'pc_trades_gold_for_cards',
        'pc_trades_two_sides_gold', 'pc_trades_gold_marks')) <> 5
     OR EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = tbl AND conname = 'pc_trades_two_sides')
     OR pg_catalog.to_regclass(pg_catalog.format('%I.pc_trade_gold_pauses', sch)) IS NULL
     OR pg_catalog.to_regclass(pg_catalog.format('%I.pc_trade_review_marks', sch)) IS NULL
     OR pg_catalog.to_regclass(pg_catalog.format('%I.pc_trade_review_marks_one_open', sch)) IS NULL
     OR pg_catalog.to_regclass(pg_catalog.format('%I.pc_trade_review_params', sch)) IS NULL THEN
    RAISE EXCEPTION '434: an object is missing after the steps; nothing applied';
  END IF;
  RAISE NOTICE '434: trade gold schema in place in schema %', sch;
END
$m434$;

COMMIT;

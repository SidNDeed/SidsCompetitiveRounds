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
--                    second. That is what the table enforces: the MARK. It
--                    reads no balance and no ledger row, so that the balances
--                    and the ledger moved beside the mark is the api's
--                    statements' work, held by the api's tests. Each mark is
--                    written once (the first only while 'executing', the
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
-- player_id in pc_trade_gold_pauses and in pc_trade_review_marks names
-- players.id with no foreign key, so this file takes no lock on players; the
-- api writes those rows under the player's own row lock.
-- pc_trade_review_params names no player.
--
-- FORM (learning #1072): BEGIN, four SET LOCAL lines, ONE DO block, COMMIT.
-- BOUNDED: each lock wait, by lock_timeout (5 s); the DO block, by
-- statement_timeout (25 s); each pause between two statements, by
-- idle_in_transaction_session_timeout (5 s). PostgreSQL 16 has no limit for
-- a whole transaction, and none is claimed. NOT BOUNDED: the COMMIT's own
-- local completion (the WAL flush and the transaction-status write), which no
-- setting covers; synchronous_commit = local keeps it from waiting on any
-- standby. A setting that expires rolls the whole file back.
--
-- CREATE OR REFUSE. Every object this file would otherwise leave alone is
-- compared with the shape this file creates, and the first difference raises
-- inside the DO block, so the whole transaction rolls back and nothing of this
-- file stands: the four columns (name, type with its modifier, not null,
-- default expression, generated and identity kind, collation); the five
-- CHECKs, each by name and definition, validated; the function
-- pc_trades_guard (exactly one of that name in the schema: no arguments,
-- returns trigger, plpgsql, a function, security invoker, volatile, not
-- strict, no settings of its own) and, after the step below, its body; the
-- trigger pc_trades_guard on pc_trades (the one trigger calling it, its whole
-- definition, enabled); each of the three tables (a permanent ordinary table,
-- row security off, no trigger or rule of its own, no inheritance either way,
-- no other table's constraint referencing it; every column as above; every
-- constraint by name and definition; every index by name and whole
-- definition, valid). The owner and the privileges are not compared: they
-- follow the role that applies the file. A missing pc_trades or
-- pc_trades_guard() refuses the same way.
--
-- RERUN. A column, CHECK, table or index is created only while absent; 353's
-- CHECK is dropped only while it stands and once its replacement compared
-- equal; the function is replaced only while its body differs from this
-- file's. A second run therefore issues no DDL and writes no row. Re-applying
-- 353 after this file puts 353's guard body back (353 replaces its functions
-- unconditionally); apply this file again after it.
--
-- SEARCH PATH. The DO block sets the path for its transaction to
-- pg_catalog, the table's schema, pg_temp (the temporary schema last), and
-- quote_all_identifiers off (the deparsed texts compared below read it); every
-- function it calls is written with its schema.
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
  nsp pg_catalog.oid;
  rel pg_catalog.oid;
  guard_oid pg_catalog.oid;
  k pg_catalog.int4;
  col pg_catalog.text;
  found pg_catalog.text;
  want pg_catalog.text;
  guard_src pg_catalog.text;
  shape_head pg_catalog.text := 'persistence p, row security false/false, own triggers 0, rules 0, inheritance 0, referenced by 0 | ';
  shape_names pg_catalog.text[] := ARRAY['pc_trade_gold_pauses', 'pc_trade_review_marks', 'pc_trade_review_params'];
  shape_wants pg_catalog.text[] := ARRAY[
    'player_id uuid not null default - generated [] identity [] collation -, '
    'paused_at timestamp with time zone not null default now() generated [] identity [] collation -, '
    'paused_by text not null default - generated [] identity [] collation default, '
    'mark_id bigint null default - generated [] identity [] collation -'
    ' | pc_trade_gold_pauses_pkey PRIMARY KEY (player_id)'
    ' | CREATE UNIQUE INDEX pc_trade_gold_pauses_pkey USING btree (player_id) valid true',
    'id bigint not null default nextval(''pc_trade_review_marks_id_seq''::regclass) generated [] identity [] collation -, '
    'player_id uuid not null default - generated [] identity [] collation -, '
    'trade_id uuid null default - generated [] identity [] collation -, '
    'params_digest text not null default - generated [] identity [] collation default, '
    'measures jsonb not null default - generated [] identity [] collation -, '
    'created_at timestamp with time zone not null default now() generated [] identity [] collation -, '
    'cleared_at timestamp with time zone null default - generated [] identity [] collation -, '
    'cleared_by text null default - generated [] identity [] collation default'
    ' | pc_trade_review_marks_cleared CHECK (((cleared_at IS NULL) = (cleared_by IS NULL)));'
    ' pc_trade_review_marks_pkey PRIMARY KEY (id)'
    ' | CREATE UNIQUE INDEX pc_trade_review_marks_one_open USING btree (player_id) WHERE (cleared_at IS NULL) valid true;'
    ' CREATE UNIQUE INDEX pc_trade_review_marks_pkey USING btree (id) valid true',
    'id smallint not null default - generated [] identity [] collation -, '
    'doc jsonb not null default - generated [] identity [] collation -, '
    'digest text not null default - generated [] identity [] collation default, '
    'set_by text not null default - generated [] identity [] collation default, '
    'set_at timestamp with time zone not null default now() generated [] identity [] collation -'
    ' | pc_trade_review_params_id_check CHECK ((id = 1)); pc_trade_review_params_pkey PRIMARY KEY (id)'
    ' | CREATE UNIQUE INDEX pc_trade_review_params_pkey USING btree (id) valid true'];
  guard_body pg_catalog.text := $g434$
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
  guard_353 pg_catalog.text := $g353$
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
    RAISE EXCEPTION '434: no pc_trades in the current schema %; apply 353 first. Nothing applied', sch;
  END IF;
  PERFORM pg_catalog.set_config('search_path', pg_catalog.format('pg_catalog, %I, pg_temp', sch), true);
  PERFORM pg_catalog.set_config('quote_all_identifiers', 'off', true);
  IF pg_catalog.to_regclass('pc_trades')::pg_catalog.oid IS DISTINCT FROM tbl THEN
    RAISE EXCEPTION '434: pc_trades under the pinned search path is not %; nothing applied', tbl::pg_catalog.regclass;
  END IF;
  nsp := (SELECT c.relnamespace FROM pg_catalog.pg_class c WHERE c.oid OPERATOR(pg_catalog.=) tbl);

  -- 1. the four columns, each added while absent; then all four compared
  FOREACH col IN ARRAY ARRAY['a_gold', 'b_gold']::pg_catalog.text[] LOOP
    IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_attribute a
                    WHERE a.attrelid OPERATOR(pg_catalog.=) tbl AND a.attname OPERATOR(pg_catalog.=) col::pg_catalog.name
                      AND a.attnum > 0 AND NOT a.attisdropped) THEN
      EXECUTE pg_catalog.format('ALTER TABLE %I.pc_trades ADD COLUMN %I INTEGER NOT NULL DEFAULT 0', sch, col);
    END IF;
  END LOOP;
  FOREACH col IN ARRAY ARRAY['gold_moved_at', 'gold_returned_at']::pg_catalog.text[] LOOP
    IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_attribute a
                    WHERE a.attrelid OPERATOR(pg_catalog.=) tbl AND a.attname OPERATOR(pg_catalog.=) col::pg_catalog.name
                      AND a.attnum > 0 AND NOT a.attisdropped) THEN
      EXECUTE pg_catalog.format('ALTER TABLE %I.pc_trades ADD COLUMN %I TIMESTAMPTZ NULL', sch, col);
    END IF;
  END LOOP;
  found := (SELECT pg_catalog.string_agg(pg_catalog.format(
                     '%s %s %s default %s generated [%s] identity [%s] collation %s',
                     a.attname, pg_catalog.format_type(a.atttypid, a.atttypmod),
                     CASE WHEN a.attnotnull THEN 'not null' ELSE 'null' END,
                     COALESCE(pg_catalog.pg_get_expr(d.adbin, d.adrelid), '-'),
                     a.attgenerated::pg_catalog.text, a.attidentity::pg_catalog.text,
                     COALESCE(co.collname::pg_catalog.text, '-')), ', ' ORDER BY a.attname)
              FROM pg_catalog.pg_attribute a
              LEFT JOIN pg_catalog.pg_attrdef d
                     ON d.adrelid OPERATOR(pg_catalog.=) a.attrelid AND d.adnum OPERATOR(pg_catalog.=) a.attnum
              LEFT JOIN pg_catalog.pg_collation co ON co.oid OPERATOR(pg_catalog.=) a.attcollation
             WHERE a.attrelid OPERATOR(pg_catalog.=) tbl AND a.attnum > 0 AND NOT a.attisdropped
               AND a.attname OPERATOR(pg_catalog.=) ANY (ARRAY['a_gold', 'b_gold', 'gold_moved_at',
                                                               'gold_returned_at']::pg_catalog.name[]));
  want := 'a_gold integer not null default 0 generated [] identity [] collation -, '
          'b_gold integer not null default 0 generated [] identity [] collation -, '
          'gold_moved_at timestamp with time zone null default - generated [] identity [] collation -, '
          'gold_returned_at timestamp with time zone null default - generated [] identity [] collation -';
  IF found IS DISTINCT FROM want THEN
    RAISE EXCEPTION '434: the gold columns of pc_trades have another shape (found: %); nothing applied', found;
  END IF;

  -- 2. the five CHECKs, each added while absent; then all five compared
  IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_constraint WHERE conrelid OPERATOR(pg_catalog.=) tbl
                    AND conname OPERATOR(pg_catalog.=) 'pc_trades_gold_marks'::pg_catalog.name) THEN
    EXECUTE pg_catalog.format('ALTER TABLE %I.pc_trades ADD CONSTRAINT pc_trades_gold_marks'
      ' CHECK (a_gold > 0 OR b_gold > 0 OR (gold_moved_at IS NULL AND gold_returned_at IS NULL))', sch);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_constraint WHERE conrelid OPERATOR(pg_catalog.=) tbl
                    AND conname OPERATOR(pg_catalog.=) 'pc_trades_gold_range'::pg_catalog.name) THEN
    EXECUTE pg_catalog.format('ALTER TABLE %I.pc_trades ADD CONSTRAINT pc_trades_gold_range'
      ' CHECK (a_gold BETWEEN 0 AND 2000 AND b_gold BETWEEN 0 AND 2000)', sch);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_constraint WHERE conrelid OPERATOR(pg_catalog.=) tbl
                    AND conname OPERATOR(pg_catalog.=) 'pc_trades_gold_one_side'::pg_catalog.name) THEN
    EXECUTE pg_catalog.format('ALTER TABLE %I.pc_trades ADD CONSTRAINT pc_trades_gold_one_side'
      ' CHECK (a_gold = 0 OR b_gold = 0)', sch);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_constraint WHERE conrelid OPERATOR(pg_catalog.=) tbl
                    AND conname OPERATOR(pg_catalog.=) 'pc_trades_gold_for_cards'::pg_catalog.name) THEN
    EXECUTE pg_catalog.format('ALTER TABLE %I.pc_trades ADD CONSTRAINT pc_trades_gold_for_cards'
      ' CHECK ((a_gold = 0 OR cardinality(b_prints) >= 1) AND (b_gold = 0 OR cardinality(a_prints) >= 1))', sch);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_constraint WHERE conrelid OPERATOR(pg_catalog.=) tbl
                    AND conname OPERATOR(pg_catalog.=) 'pc_trades_two_sides_gold'::pg_catalog.name) THEN
    EXECUTE pg_catalog.format('ALTER TABLE %I.pc_trades ADD CONSTRAINT pc_trades_two_sides_gold'
      ' CHECK ((cardinality(a_prints) >= 1 OR a_gold > 0) AND (cardinality(b_prints) >= 1 OR b_gold > 0)'
      ' AND NOT (a_prints && b_prints))', sch);
  END IF;
  found := (SELECT pg_catalog.string_agg(pg_catalog.format('%s %s', c.conname, pg_catalog.pg_get_constraintdef(c.oid)),
                                         '; ' ORDER BY c.conname)
              FROM pg_catalog.pg_constraint c
             WHERE c.conrelid OPERATOR(pg_catalog.=) tbl
               AND c.conname OPERATOR(pg_catalog.=) ANY (ARRAY['pc_trades_gold_marks', 'pc_trades_gold_range',
                     'pc_trades_gold_one_side', 'pc_trades_gold_for_cards', 'pc_trades_two_sides_gold']::pg_catalog.name[]));
  want := 'pc_trades_gold_for_cards CHECK ((((a_gold = 0) OR (cardinality(b_prints) >= 1)) AND ((b_gold = 0) OR (cardinality(a_prints) >= 1)))); '
          'pc_trades_gold_marks CHECK (((a_gold > 0) OR (b_gold > 0) OR ((gold_moved_at IS NULL) AND (gold_returned_at IS NULL)))); '
          'pc_trades_gold_one_side CHECK (((a_gold = 0) OR (b_gold = 0))); '
          'pc_trades_gold_range CHECK ((((a_gold >= 0) AND (a_gold <= 2000)) AND ((b_gold >= 0) AND (b_gold <= 2000)))); '
          'pc_trades_two_sides_gold CHECK ((((cardinality(a_prints) >= 1) OR (a_gold > 0)) AND ((cardinality(b_prints) >= 1) OR (b_gold > 0)) AND (NOT (a_prints && b_prints))))';
  IF found IS DISTINCT FROM want THEN
    RAISE EXCEPTION '434: the gold CHECKs of pc_trades have another definition (found: %); nothing applied', found;
  END IF;
  -- 353's CHECK goes only once its replacement stands and compared equal
  IF EXISTS (SELECT 1 FROM pg_catalog.pg_constraint WHERE conrelid OPERATOR(pg_catalog.=) tbl
                AND conname OPERATOR(pg_catalog.=) 'pc_trades_two_sides'::pg_catalog.name) THEN
    EXECUTE pg_catalog.format('ALTER TABLE %I.pc_trades DROP CONSTRAINT pc_trades_two_sides', sch);
  END IF;

  -- 3. the guard function: its signature compared; its body replaced while it
  --    is 353's, left while it is this file's, refused otherwise; then the
  --    body compared again; and the one trigger that calls it
  found := (SELECT pg_catalog.string_agg(pg_catalog.format(
                     'args %s returns %s language %s kind %s secdef %s volatile %s strict %s config %s',
                     p.pronargs, pg_catalog.format_type(p.prorettype, NULL), l.lanname, p.prokind, p.prosecdef::pg_catalog.text,
                     p.provolatile, p.proisstrict::pg_catalog.text, COALESCE(pg_catalog.array_to_string(p.proconfig, ','), '-')),
                   '; ' ORDER BY p.oid)
              FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_language l ON l.oid OPERATOR(pg_catalog.=) p.prolang
             WHERE p.pronamespace OPERATOR(pg_catalog.=) nsp
               AND p.proname OPERATOR(pg_catalog.=) 'pc_trades_guard'::pg_catalog.name);
  IF found IS NULL THEN
    RAISE EXCEPTION '434: no pc_trades_guard() in schema %; apply 353 first. Nothing applied', sch;
  END IF;
  IF found IS DISTINCT FROM 'args 0 returns trigger language plpgsql kind f secdef false volatile v strict false config -' THEN
    RAISE EXCEPTION '434: pc_trades_guard has another signature (found: %); nothing applied', found;
  END IF;
  SELECT p.oid, p.prosrc INTO guard_oid, guard_src FROM pg_catalog.pg_proc p
   WHERE p.pronamespace OPERATOR(pg_catalog.=) nsp AND p.proname OPERATOR(pg_catalog.=) 'pc_trades_guard'::pg_catalog.name;
  IF guard_src IS NOT DISTINCT FROM guard_353 THEN
    EXECUTE pg_catalog.format('CREATE OR REPLACE FUNCTION %I.pc_trades_guard() RETURNS trigger LANGUAGE plpgsql AS %L',
                              sch, guard_body);
  ELSIF guard_src IS DISTINCT FROM guard_body THEN
    RAISE EXCEPTION '434: pc_trades_guard has a body that is neither 353''s nor this file''s; nothing applied';
  END IF;
  -- 3b. the body as it stands after the step
  IF (SELECT p.prosrc FROM pg_catalog.pg_proc p WHERE p.oid OPERATOR(pg_catalog.=) guard_oid) IS DISTINCT FROM guard_body THEN
    RAISE EXCEPTION '434: pc_trades_guard''s body differs from this file''s after the step; nothing applied';
  END IF;
  -- pg_get_triggerdef names the table with its schema; that one prefix is
  -- dropped, so a trigger of another table still reads differently
  found := (SELECT pg_catalog.string_agg(pg_catalog.format('%s %s enabled %s', g.tgname,
                                                           pg_catalog.replace(pg_catalog.pg_get_triggerdef(g.oid),
                                                                              pg_catalog.format(' ON %I.pc_trades ', sch),
                                                                              ' ON pc_trades '),
                                                           g.tgenabled),
                                         '; ' ORDER BY g.tgname)
              FROM pg_catalog.pg_trigger g
             WHERE g.tgfoid OPERATOR(pg_catalog.=) guard_oid AND NOT g.tgisinternal);
  IF found IS DISTINCT FROM 'pc_trades_guard CREATE TRIGGER pc_trades_guard BEFORE INSERT OR UPDATE ON pc_trades'
                            ' FOR EACH ROW EXECUTE FUNCTION pc_trades_guard() enabled O' THEN
    RAISE EXCEPTION '434: the triggers calling pc_trades_guard differ (found: %); nothing applied', found;
  END IF;

  -- 4. the three tables and the one index, each created while absent; then
  --    each table compared whole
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
  FOR k IN 1 .. 3 LOOP
    rel := NULL;
    SELECT c.oid INTO rel FROM pg_catalog.pg_class c
     WHERE c.relnamespace OPERATOR(pg_catalog.=) nsp AND c.relname OPERATOR(pg_catalog.=) shape_names[k]::pg_catalog.name
       AND c.relkind OPERATOR(pg_catalog.=) 'r'::pg_catalog."char";
    found := (SELECT pg_catalog.format('persistence %s, row security %s/%s, own triggers %s, rules %s, inheritance %s, referenced by %s',
                       c.relpersistence, c.relrowsecurity::pg_catalog.text, c.relforcerowsecurity::pg_catalog.text,
                       (SELECT pg_catalog.count(*) FROM pg_catalog.pg_trigger g
                         WHERE g.tgrelid OPERATOR(pg_catalog.=) rel AND NOT g.tgisinternal),
                       (SELECT pg_catalog.count(*) FROM pg_catalog.pg_rewrite w WHERE w.ev_class OPERATOR(pg_catalog.=) rel),
                       (SELECT pg_catalog.count(*) FROM pg_catalog.pg_inherits h
                         WHERE h.inhrelid OPERATOR(pg_catalog.=) rel OR h.inhparent OPERATOR(pg_catalog.=) rel),
                       (SELECT pg_catalog.count(*) FROM pg_catalog.pg_constraint f
                         WHERE f.confrelid OPERATOR(pg_catalog.=) rel AND f.conrelid OPERATOR(pg_catalog.<>) rel))
                FROM pg_catalog.pg_class c WHERE c.oid OPERATOR(pg_catalog.=) rel)
             || ' | ' || COALESCE((SELECT pg_catalog.string_agg(pg_catalog.format(
                       '%s %s %s default %s generated [%s] identity [%s] collation %s',
                       a.attname, pg_catalog.format_type(a.atttypid, a.atttypmod),
                       CASE WHEN a.attnotnull THEN 'not null' ELSE 'null' END,
                       COALESCE(pg_catalog.pg_get_expr(d.adbin, d.adrelid), '-'),
                       a.attgenerated::pg_catalog.text, a.attidentity::pg_catalog.text,
                       COALESCE(co.collname::pg_catalog.text, '-')), ', ' ORDER BY a.attnum)
                FROM pg_catalog.pg_attribute a
                LEFT JOIN pg_catalog.pg_attrdef d
                       ON d.adrelid OPERATOR(pg_catalog.=) a.attrelid AND d.adnum OPERATOR(pg_catalog.=) a.attnum
                LEFT JOIN pg_catalog.pg_collation co ON co.oid OPERATOR(pg_catalog.=) a.attcollation
               WHERE a.attrelid OPERATOR(pg_catalog.=) rel AND a.attnum > 0 AND NOT a.attisdropped), '-')
             || ' | ' || COALESCE((SELECT pg_catalog.string_agg(pg_catalog.format('%s %s', x.conname,
                                                                pg_catalog.pg_get_constraintdef(x.oid)), '; ' ORDER BY x.conname)
                FROM pg_catalog.pg_constraint x WHERE x.conrelid OPERATOR(pg_catalog.=) rel), '-')
             || ' | ' || COALESCE((SELECT pg_catalog.string_agg(pg_catalog.format('%s valid %s',
                       pg_catalog.regexp_replace(pg_catalog.pg_get_indexdef(i.indexrelid), ' ON \S+ USING ', ' USING '),
                       (i.indisvalid AND i.indisready AND i.indislive)::pg_catalog.text), '; ' ORDER BY ic.relname)
                FROM pg_catalog.pg_index i JOIN pg_catalog.pg_class ic ON ic.oid OPERATOR(pg_catalog.=) i.indexrelid
               WHERE i.indrelid OPERATOR(pg_catalog.=) rel), '-');
    IF rel IS NULL OR found IS DISTINCT FROM shape_head || shape_wants[k] THEN
      RAISE EXCEPTION '434: % has another shape (found: %); nothing applied', shape_names[k], found;
    END IF;
  END LOOP;
  RAISE NOTICE '434: trade gold schema in place in schema %', sch;
END
$m434$;

COMMIT;

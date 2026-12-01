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
--                    this file drops in the same statement.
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
-- CREATE OR REFUSE, BY THIS FILE'S MARK. The four columns and the three
-- tables are new and this file alone makes them, so it either makes them or
-- finds them carrying its mark, and refuses every other state:
--   - none of the four columns and none of the three tables stands: the file
--     adds the columns with the five CHECKs (dropping 353's CHECK in the same
--     statement), creates the three tables with their keys and index, and
--     writes its mark on each column (COMMENT ON COLUMN) and each table
--     (COMMENT ON TABLE). The mark holds the SHA-256 of the statements
--     between the DDL START and DDL END lines (comment and blank lines
--     dropped, each line trimmed), so those statements cannot change without
--     the mark; a test recomputes it from this text. Before that it requires
--     353's CHECK pc_trades_two_sides standing with 353's definition, whole,
--     and refuses when a name the statements create already stands (one of
--     the five CHECKs on pc_trades, a key, the index, the sequence, a table's
--     row type);
--   - all four columns and all three tables stand, ordinary tables, each
--     carrying exactly this mark: the file's own committed work, and nothing
--     is issued for them. 353's CHECK must then be absent and
--     pc_trades_two_sides_gold must stand with this file's definition, whole;
--   - anything else raises, so nothing of the file stands: some without the
--     others, any one without the mark or marked otherwise (an object of
--     exactly this file's shape without the mark too), a relation of a
--     table's name that is not an ordinary table.
-- A marked column or table shows one thing: it was made by this file. (No
-- model of models.py declares pc_trades or the three tables, so a database
-- built from the models makes none of them.) The file does not compare the
-- shape of an object that carries its mark: what is done to an object after
-- it was made is not this file's to know. The owner and the privileges
-- follow the role that applies the file; it grants and revokes nothing.
--
-- THE GUARD FUNCTION, a changed object of 353: exactly one pc_trades_guard
-- in the schema, its whole definition (pg_get_functiondef) compared. Equal to
-- 353's: replaced by this file's body. Equal to this file's: nothing issued.
-- Any third definition raises. After the step the definition is this file's.
--
-- RERUN. A second run finds every object marked and the function's
-- definition this file's: it issues no DDL, writes no row and changes no
-- catalog row. Re-applying 353 after this file puts 353's guard body back
-- (353 replaces its functions unconditionally); apply this file again after
-- it.
--
-- SEARCH PATH. The DO block sets the path for its transaction to
-- pg_catalog, the table's schema, pg_temp (the temporary schema last), and
-- quote_all_identifiers off (the deparsed definitions compared above read
-- it); every function it calls is written with its schema.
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
  mark CONSTANT pg_catalog.text := 'trade gold 434, DDL sha256 d104806c981c64390decb81b1000c7a4858e4cc513264d6bec1e622f18053f9a';
  def_353 CONSTANT pg_catalog.text := 'CHECK (((cardinality(a_prints) >= 1) AND (cardinality(b_prints) >= 1) AND (NOT (a_prints && b_prints))))';
  def_gold CONSTANT pg_catalog.text := 'CHECK ((((cardinality(a_prints) >= 1) OR (a_gold > 0)) AND ((cardinality(b_prints) >= 1) OR (b_gold > 0)) AND (NOT (a_prints && b_prints))))';
  all_marked CONSTANT pg_catalog.text := 'a_gold marked, b_gold marked, gold_moved_at marked, gold_returned_at marked'
                                         ' | pc_trade_gold_pauses marked, pc_trade_review_marks marked, pc_trade_review_params marked';
  all_absent CONSTANT pg_catalog.text := 'a_gold absent, b_gold absent, gold_moved_at absent, gold_returned_at absent'
                                         ' | pc_trade_gold_pauses absent, pc_trade_review_marks absent, pc_trade_review_params absent';
  found pg_catalog.text;
  taken pg_catalog.text;
  guard_oid pg_catalog.oid;
  guard_def pg_catalog.text;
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
  def_head pg_catalog.text;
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

  -- 1. the four columns and the three tables: each absent, marked or unmarked
  found := (SELECT pg_catalog.string_agg(pg_catalog.format('%s %s', w.name, COALESCE((
                     SELECT CASE WHEN pg_catalog.col_description(tbl, a.attnum) OPERATOR(pg_catalog.=) mark
                                 THEN 'marked' ELSE 'unmarked' END
                       FROM pg_catalog.pg_attribute a
                      WHERE a.attrelid OPERATOR(pg_catalog.=) tbl AND a.attnum > 0 AND NOT a.attisdropped
                        AND a.attname OPERATOR(pg_catalog.=) w.name::pg_catalog.name), 'absent')),
                   ', ' ORDER BY w.name)
              FROM (VALUES ('a_gold'), ('b_gold'), ('gold_moved_at'), ('gold_returned_at')) AS w(name))
           || ' | '
           || (SELECT pg_catalog.string_agg(pg_catalog.format('%s %s', w.name, COALESCE((
                     SELECT CASE WHEN c.relkind OPERATOR(pg_catalog.<>) 'r'::pg_catalog."char" THEN 'not a table'
                                 WHEN pg_catalog.obj_description(c.oid, 'pg_class') OPERATOR(pg_catalog.=) mark
                                 THEN 'marked' ELSE 'unmarked' END
                       FROM pg_catalog.pg_class c
                      WHERE c.relnamespace OPERATOR(pg_catalog.=) nsp
                        AND c.relname OPERATOR(pg_catalog.=) w.name::pg_catalog.name), 'absent')),
                   ', ' ORDER BY w.name)
              FROM (VALUES ('pc_trade_gold_pauses'), ('pc_trade_review_marks'), ('pc_trade_review_params')) AS w(name));

  IF found OPERATOR(pg_catalog.=) all_absent THEN
    -- the create path: no name the statements below create may stand
    taken := (SELECT pg_catalog.string_agg(x.name, ', ' ORDER BY x.name) FROM (
                SELECT c.relname::pg_catalog.text AS name FROM pg_catalog.pg_class c
                 WHERE c.relnamespace OPERATOR(pg_catalog.=) nsp
                   AND c.relname OPERATOR(pg_catalog.=) ANY (ARRAY['pc_trade_gold_pauses_pkey',
                         'pc_trade_review_marks_pkey', 'pc_trade_review_marks_id_seq', 'pc_trade_review_marks_one_open',
                         'pc_trade_review_params_pkey']::pg_catalog.name[])
                UNION ALL
                SELECT t.typname::pg_catalog.text FROM pg_catalog.pg_type t
                 WHERE t.typnamespace OPERATOR(pg_catalog.=) nsp
                   AND t.typname OPERATOR(pg_catalog.=) ANY (ARRAY['pc_trade_gold_pauses', 'pc_trade_review_marks',
                         'pc_trade_review_params', 'pc_trade_review_marks_id_seq']::pg_catalog.name[])
                UNION ALL
                SELECT x.conname::pg_catalog.text FROM pg_catalog.pg_constraint x
                 WHERE x.conrelid OPERATOR(pg_catalog.=) tbl
                   AND x.conname OPERATOR(pg_catalog.=) ANY (ARRAY['pc_trades_gold_marks', 'pc_trades_gold_range',
                         'pc_trades_gold_one_side', 'pc_trades_gold_for_cards',
                         'pc_trades_two_sides_gold']::pg_catalog.name[])) x);
    IF taken IS NOT NULL THEN
      RAISE EXCEPTION '434: a name this file creates already stands in schema % (found: %); nothing applied', sch, taken;
    END IF;
    found := (SELECT pg_catalog.pg_get_constraintdef(x.oid) FROM pg_catalog.pg_constraint x
               WHERE x.conrelid OPERATOR(pg_catalog.=) tbl
                 AND x.conname OPERATOR(pg_catalog.=) 'pc_trades_two_sides'::pg_catalog.name);
    IF found IS DISTINCT FROM def_353 THEN
      RAISE EXCEPTION '434: 353''s CHECK pc_trades_two_sides does not stand with 353''s definition (found: %); nothing applied', found;
    END IF;
    -- DDL START
    EXECUTE pg_catalog.format('ALTER TABLE %I.pc_trades'
      ' ADD COLUMN a_gold INTEGER NOT NULL DEFAULT 0,'
      ' ADD COLUMN b_gold INTEGER NOT NULL DEFAULT 0,'
      ' ADD COLUMN gold_moved_at TIMESTAMPTZ NULL,'
      ' ADD COLUMN gold_returned_at TIMESTAMPTZ NULL,'
      ' ADD CONSTRAINT pc_trades_gold_marks'
      ' CHECK (a_gold > 0 OR b_gold > 0 OR (gold_moved_at IS NULL AND gold_returned_at IS NULL)),'
      ' ADD CONSTRAINT pc_trades_gold_range CHECK (a_gold BETWEEN 0 AND 2000 AND b_gold BETWEEN 0 AND 2000),'
      ' ADD CONSTRAINT pc_trades_gold_one_side CHECK (a_gold = 0 OR b_gold = 0),'
      ' ADD CONSTRAINT pc_trades_gold_for_cards'
      ' CHECK ((a_gold = 0 OR cardinality(b_prints) >= 1) AND (b_gold = 0 OR cardinality(a_prints) >= 1)),'
      ' ADD CONSTRAINT pc_trades_two_sides_gold'
      ' CHECK ((cardinality(a_prints) >= 1 OR a_gold > 0) AND (cardinality(b_prints) >= 1 OR b_gold > 0)'
      ' AND NOT (a_prints && b_prints)),'
      ' DROP CONSTRAINT pc_trades_two_sides', sch);
    EXECUTE pg_catalog.format('CREATE TABLE %I.pc_trade_gold_pauses ('
      ' player_id UUID PRIMARY KEY,'
      ' paused_at TIMESTAMPTZ NOT NULL DEFAULT now(),'
      ' paused_by TEXT NOT NULL,'
      ' mark_id BIGINT NULL)', sch);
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
    EXECUTE pg_catalog.format('CREATE UNIQUE INDEX pc_trade_review_marks_one_open'
      ' ON %I.pc_trade_review_marks (player_id) WHERE cleared_at IS NULL', sch);
    EXECUTE pg_catalog.format('CREATE TABLE %I.pc_trade_review_params ('
      ' id SMALLINT PRIMARY KEY CHECK (id = 1),'
      ' doc JSONB NOT NULL,'
      ' digest TEXT NOT NULL,'
      ' set_by TEXT NOT NULL,'
      ' set_at TIMESTAMPTZ NOT NULL DEFAULT now())', sch);
    -- DDL END
    EXECUTE pg_catalog.format('COMMENT ON COLUMN %I.pc_trades.a_gold IS %L', sch, mark);
    EXECUTE pg_catalog.format('COMMENT ON COLUMN %I.pc_trades.b_gold IS %L', sch, mark);
    EXECUTE pg_catalog.format('COMMENT ON COLUMN %I.pc_trades.gold_moved_at IS %L', sch, mark);
    EXECUTE pg_catalog.format('COMMENT ON COLUMN %I.pc_trades.gold_returned_at IS %L', sch, mark);
    EXECUTE pg_catalog.format('COMMENT ON TABLE %I.pc_trade_gold_pauses IS %L', sch, mark);
    EXECUTE pg_catalog.format('COMMENT ON TABLE %I.pc_trade_review_marks IS %L', sch, mark);
    EXECUTE pg_catalog.format('COMMENT ON TABLE %I.pc_trade_review_params IS %L', sch, mark);
  ELSIF found OPERATOR(pg_catalog.=) all_marked THEN
    -- the objects are this file's own work: nothing issued; the CHECK pair
    -- as this file leaves it
    found := (SELECT pg_catalog.string_agg(pg_catalog.format('%s %s', x.conname, pg_catalog.pg_get_constraintdef(x.oid)),
                                           '; ' ORDER BY x.conname)
                FROM pg_catalog.pg_constraint x
               WHERE x.conrelid OPERATOR(pg_catalog.=) tbl
                 AND x.conname OPERATOR(pg_catalog.=) ANY (ARRAY['pc_trades_two_sides',
                       'pc_trades_two_sides_gold']::pg_catalog.name[]));
    IF found IS DISTINCT FROM ('pc_trades_two_sides_gold ' || def_gold) THEN
      RAISE EXCEPTION '434: the two-sides CHECKs of pc_trades are not as this file leaves them (found: %); nothing applied', found;
    END IF;
  ELSE
    RAISE EXCEPTION '434: the gold columns of pc_trades and the three tables are neither all absent nor all marked by this file (found: %); nothing applied', found;
  END IF;

  -- 2. the guard function: 353's definition replaced, this file's left, any
  --    other refused; the whole definition compared
  IF (SELECT pg_catalog.count(*) FROM pg_catalog.pg_proc p
       WHERE p.pronamespace OPERATOR(pg_catalog.=) nsp
         AND p.proname OPERATOR(pg_catalog.=) 'pc_trades_guard'::pg_catalog.name) OPERATOR(pg_catalog.<>) 1 THEN
    RAISE EXCEPTION '434: schema % does not hold exactly one pc_trades_guard; apply 353 first. Nothing applied', sch;
  END IF;
  guard_oid := (SELECT p.oid FROM pg_catalog.pg_proc p
                 WHERE p.pronamespace OPERATOR(pg_catalog.=) nsp
                   AND p.proname OPERATOR(pg_catalog.=) 'pc_trades_guard'::pg_catalog.name);
  def_head := pg_catalog.format('CREATE OR REPLACE FUNCTION %s.pc_trades_guard()' || pg_catalog.chr(10)
                                || ' RETURNS trigger' || pg_catalog.chr(10)
                                || ' LANGUAGE plpgsql' || pg_catalog.chr(10)
                                || 'AS $function$', pg_catalog.quote_ident(sch));
  guard_def := pg_catalog.pg_get_functiondef(guard_oid);
  IF guard_def OPERATOR(pg_catalog.=) (def_head || guard_353 || '$function$' || pg_catalog.chr(10)) THEN
    EXECUTE pg_catalog.format('CREATE OR REPLACE FUNCTION %I.pc_trades_guard() RETURNS trigger LANGUAGE plpgsql AS %L',
                              sch, guard_body);
  ELSIF guard_def IS DISTINCT FROM (def_head || guard_body || '$function$' || pg_catalog.chr(10)) THEN
    RAISE EXCEPTION '434: pc_trades_guard''s definition is neither 353''s nor this file''s (it begins: %); nothing applied',
      pg_catalog.left(guard_def, 160);
  END IF;
  -- 3. the post-check: the definition is this file's, every object marked,
  --    353's CHECK gone
  IF pg_catalog.pg_get_functiondef(guard_oid) IS DISTINCT FROM (def_head || guard_body || '$function$' || pg_catalog.chr(10)) THEN
    RAISE EXCEPTION '434: post-check: pc_trades_guard''s definition is not this file''s; nothing applied';
  END IF;
  found := (SELECT pg_catalog.count(*) FROM pg_catalog.pg_attribute a
             WHERE a.attrelid OPERATOR(pg_catalog.=) tbl AND a.attnum > 0 AND NOT a.attisdropped
               AND a.attname OPERATOR(pg_catalog.=) ANY (ARRAY['a_gold', 'b_gold', 'gold_moved_at',
                                                               'gold_returned_at']::pg_catalog.name[])
               AND pg_catalog.col_description(tbl, a.attnum) OPERATOR(pg_catalog.=) mark)::pg_catalog.text
           || ' ' || (SELECT pg_catalog.count(*) FROM pg_catalog.pg_class c
             WHERE c.relnamespace OPERATOR(pg_catalog.=) nsp AND c.relkind OPERATOR(pg_catalog.=) 'r'::pg_catalog."char"
               AND c.relname OPERATOR(pg_catalog.=) ANY (ARRAY['pc_trade_gold_pauses', 'pc_trade_review_marks',
                                                               'pc_trade_review_params']::pg_catalog.name[])
               AND pg_catalog.obj_description(c.oid, 'pg_class') OPERATOR(pg_catalog.=) mark)::pg_catalog.text
           || ' ' || (SELECT pg_catalog.count(*) FROM pg_catalog.pg_constraint x
             WHERE x.conrelid OPERATOR(pg_catalog.=) tbl
               AND x.conname OPERATOR(pg_catalog.=) 'pc_trades_two_sides'::pg_catalog.name)::pg_catalog.text;
  IF found IS DISTINCT FROM '4 3 0' THEN
    RAISE EXCEPTION '434: post-check: marked columns, marked tables, 353''s CHECK: % (want 4 3 0); nothing applied', found;
  END IF;
  RAISE NOTICE '434: trade gold schema in place in schema %', sch;
END
$m434$;

COMMIT;

-- Rollback of the Purgatory shop-row migration (402 when written; the integrator
-- assigns the final number, and nothing below depends on it): remove the row
-- 406 made, but only while nobody owns it. A player_items row for the sku means gold has moved; deleting the item
-- would cascade that purchase away (player_items.item_id ON DELETE CASCADE,
-- 021), so the file RAISES instead and leaves every row in place. Refunds are
-- a person's decision, made before this file is run again. A rerun after a
-- successful rollback finds no record and changes nothing.
--
-- ONLY THE ROW 406 MADE. 406 records a row it inserted in shop_items' table
-- comment ('Made by migration 406, the mapcolor_purgatory row.'). This file
-- deletes the row and clears that comment only when the comment stands; a row
-- that stood before 406 ran carries no such record and stays, and then the
-- file changes nothing and takes no lock.
--
-- Lock first, then judge, inside one transaction (#340, #1072): the ownership
-- check and the delete see the same rows.
--
-- LOCKS, held until COMMIT, which follows at once, and taken only when the
-- record stands: shop_items, SHARE UPDATE EXCLUSIVE (the comment's removal; it
-- waits for a VACUUM or an ANALYZE of shop_items, never for a reader or a
-- writer of a row), ROW SHARE (the FOR UPDATE of the one row) and ROW
-- EXCLUSIVE (its DELETE), with that row's own lock; player_items, ACCESS SHARE
-- for the ownership count. The first block takes them all before the count,
-- each with NOWAIT, the row's FOR UPDATE too: when one is not free the attempt
-- gives back what it took (it is a subtransaction) and starts again 0.2 s
-- later, at most 25 times (about 5 s); then the file stops with SQLSTATE 55P03
-- (lock_not_available) and nothing changed: run the whole file again. The row
-- lock is FOR UPDATE, not FOR NO KEY UPDATE, because the row is deleted: it
-- conflicts with the KEY SHARE lock a purchase's foreign key check takes on
-- the row, so no player can come to own the item between the count and the
-- DELETE. The four limits are 403's.
--
-- SEARCH PATH. shop_items and player_items are resolved once on the session's
-- search_path (permanent tables of one schema, or the file stops), and
-- search_path is set, for this transaction only, to that schema followed by
-- pg_temp.
--
-- DEPLOY ORDER: THIS FILE FIRST and alone; the api needs no change either way.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $r406$
DECLARE
    mark   CONSTANT text := 'Made by migration 406, the mapcolor_purgatory row.';
    needed CONSTANT text[] := ARRAY['shop_items', 'player_items'];
    s      text;
    n      int;
    ns     int;
    tries  int := 0;
    owners INTEGER;
BEGIN
    SELECT count(c.oid), count(DISTINCT c.relnamespace), min(c.relnamespace::regnamespace::text)
      INTO n, ns, s
      FROM unnest(needed) AS t(name)
      LEFT JOIN pg_class c ON c.oid = to_regclass(t.name)
                          AND c.relkind IN ('r', 'p') AND c.relpersistence = 'p';
    IF n <> cardinality(needed) OR ns <> 1 THEN
        RAISE EXCEPTION 'purgatory rollback: % must be permanent tables of one schema on search_path % (found % of %, in % schema(s))',
            needed, current_setting('search_path'), n, cardinality(needed), ns;
    END IF;
    PERFORM set_config('search_path', s || ', pg_temp', true);
    IF obj_description(to_regclass('shop_items'), 'pg_class') IS DISTINCT FROM mark THEN
        RAISE NOTICE 'purgatory rollback: shop_items carries no record that 406 made mapcolor_purgatory; nothing removed';
        RETURN;
    END IF;
    LOOP
        BEGIN
            LOCK TABLE shop_items IN SHARE UPDATE EXCLUSIVE MODE NOWAIT;
            LOCK TABLE player_items IN ACCESS SHARE MODE NOWAIT;
            PERFORM 1 FROM shop_items WHERE sku = 'mapcolor_purgatory' FOR UPDATE NOWAIT;
            EXIT;
        EXCEPTION WHEN lock_not_available THEN
            tries := tries + 1;
            IF tries >= 25 THEN
                RAISE EXCEPTION USING ERRCODE = 'lock_not_available',
                    MESSAGE = format('purgatory rollback: a lock this file needs was not free in %s attempts 0.2 s apart; '
                                     'nothing changed, run the whole file again', tries);
            END IF;
            PERFORM pg_sleep(0.2);
        END;
    END LOOP;
    SELECT COUNT(*) INTO owners
      FROM player_items pi
      JOIN shop_items si ON si.id = pi.item_id
     WHERE si.sku = 'mapcolor_purgatory';
    IF owners > 0 THEN
        RAISE EXCEPTION 'purgatory rollback: mapcolor_purgatory is owned by % player(s); refund by hand before removing the item', owners;
    END IF;
    DELETE FROM shop_items WHERE sku = 'mapcolor_purgatory';
    COMMENT ON TABLE shop_items IS NULL;
    RAISE NOTICE 'purgatory rollback: mapcolor_purgatory removed; locks taken at attempt %', tries + 1;
END $r406$;

COMMIT;

-- 406_purgatory_map_skin.sql
-- The Purgatory map skin: one shop_items row (ask 4 of the 2026-11-04 batch).
-- The number is provisional (the integrator assigns the final one at landing);
-- nothing in this file depends on it.
--
-- Purgatory is Underworld's load-order state, held: for the first seconds
-- after an art switch the client's deferred tint pass has not run, so an
-- Underworld map shows its Soviet base art at the art's own colours (a
-- plum-violet haze, indigo at the edges, rust wall glow) over Underworld's
-- painted canvas, grading, lighting and embers. The client preset
-- mapcolor_purgatory (plugin/CustomMapColors.cs, KeepBaseArtColors) renders
-- that frame on purpose; this row sells it.
--
-- Pricing follows precedent and is a balance knob (#331): a skin that
-- carries an ambient particle effect (embers) is 150g rare, migration 246's
-- tier. rotation_pool is deliberately omitted (NULL): list_shop_items hides
-- any row with a pool. catalog_ready keeps its TRUE default (non-face kinds
-- need no bundled art). preview_color is the whole-frame colour measured on
-- screenshots of the map captured in game.
--
-- min_client_version (397): a client without the preset has no renderer for
-- the sku (CustomMapColors.IsCustomSku false) and would buy a skin it shows
-- as vanilla, so the row is hidden from, and refused to, clients below the
-- release that carries the preset. THE VALUE BELOW IS A PLACEHOLDER: the
-- integrator sets it to the carrying client release before applying.
--
-- Idempotent via ON CONFLICT (sku) DO NOTHING; explicit transaction because
-- psql -f does not add one (#340). A re-run inserts nothing. The INSERT runs
-- unconditionally on a FIRST application by design: there is no catalog
-- guard because the conflict target is the row itself.
--
-- THE RECORD. When the INSERT makes the row and shop_items has no table
-- comment, the file records it there: 'Made by migration 406, the
-- mapcolor_purgatory row.' (397 comments a column of shop_items, not the
-- table). rollback_406 removes the row only when that record stands, so a
-- row that stood before this file ran, or a row this file could not record,
-- is never removed by it.
--
-- LOCKS: shop_items, ROW EXCLUSIVE for the INSERT and, only when the row is
-- still to be made and recorded, SHARE UPDATE EXCLUSIVE for the comment
-- (it waits for a VACUUM or an ANALYZE of shop_items, never for a reader or a
-- writer of a row); held until COMMIT, which follows at once. The first block
-- takes them before the INSERT, each with NOWAIT: when one is not free the
-- attempt gives back what it took (it is a subtransaction) and starts again
-- 0.2 s later, at most 25 times (about 5 s); then the file stops with
-- SQLSTATE 55P03 (lock_not_available) and nothing changed: run the whole file
-- again. No other existing table is locked. The four limits are 403's.
--
-- SEARCH PATH. The first block resolves shop_items once on the session's
-- search_path (a permanent table, or the file stops) and sets search_path,
-- for this transaction only, to its schema followed by pg_temp.
--
-- The shop_item_release_provenance table (397 section 2) records what a
-- RELEASE migration publishes for bundled faces (placement revision,
-- description before and after); a colour skin has no placement and no prior
-- description, so this file writes no provenance row, like 246.
--
-- Rollback: rollback_406_purgatory_map_skin.sql (removes the row only when
-- this file recorded it, and refuses while any player owns the item).
--
-- DEPLOY ORDER: THIS FILE FIRST, any time after 397 (the column it writes);
-- the api needs no change, and min_client_version keeps the row invisible to
-- every client below the carrying release until that release ships.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $i406$
DECLARE
  s         text;
  tries     int := 0;
  want_mark boolean;
  made      int;
BEGIN
  SELECT c.relnamespace::regnamespace::text INTO s
    FROM pg_class c
   WHERE c.oid = to_regclass('shop_items') AND c.relkind IN ('r', 'p') AND c.relpersistence = 'p';
  IF s IS NULL THEN
    RAISE EXCEPTION '406: shop_items must be a permanent table on search_path %', current_setting('search_path');
  END IF;
  PERFORM set_config('search_path', s || ', pg_temp', true);
  LOOP
    BEGIN
      LOCK TABLE shop_items IN ROW EXCLUSIVE MODE NOWAIT;
      want_mark := NOT EXISTS (SELECT 1 FROM shop_items WHERE sku = 'mapcolor_purgatory')
                   AND obj_description(to_regclass('shop_items'), 'pg_class') IS NULL;
      IF want_mark THEN
        LOCK TABLE shop_items IN SHARE UPDATE EXCLUSIVE MODE NOWAIT;
      END IF;
      EXIT;
    EXCEPTION WHEN lock_not_available THEN
      tries := tries + 1;
      IF tries >= 25 THEN
        RAISE EXCEPTION USING ERRCODE = 'lock_not_available',
          MESSAGE = format('406: shop_items was not free in %s attempts 0.2 s apart; '
                           'nothing changed, run the whole file again', tries);
      END IF;
      PERFORM pg_sleep(0.2);
    END;
  END LOOP;
INSERT INTO shop_items (sku, kind, name, description, price, rarity, preview_color, min_client_version) VALUES
('mapcolor_purgatory', 'color', 'Purgatory',
 'Plum-violet haze over a blood-dark sky, indigo at the edges, the walls glowing rust, red embers rising.',
 150, 'rare', '#4C1648', '1.42.0')
ON CONFLICT (sku) DO NOTHING;
  GET DIAGNOSTICS made = ROW_COUNT;
  IF made = 1 AND want_mark THEN
    COMMENT ON TABLE shop_items IS 'Made by migration 406, the mapcolor_purgatory row.';
  END IF;
  RAISE NOTICE '406: mapcolor_purgatory %; locks taken at attempt %',
    CASE WHEN made = 1 AND want_mark THEN 'made and recorded'
         WHEN made = 1 THEN 'made, not recorded (shop_items already has a comment)'
         ELSE 'met and kept as it stands' END,
    tries + 1;
END
$i406$;

COMMIT;

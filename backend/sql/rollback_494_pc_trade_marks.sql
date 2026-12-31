-- rollback_494_pc_trade_marks.sql
--
-- WHAT. Reverses migration 494: pc_prints_immutable gets 353's body back and
-- pc_trades.marked_prints goes.
--
-- ORDER: the api goes first. Deploy an api that never names the column, then
-- apply this file: 494's api names it in every accept and every reversal.
--
-- NOT NEEDED TO GO BACK. The older api runs with 494 in place, so taking the
-- api back is enough; this file only tidies.
--
-- What it loses: the lists of trades still inside their reversal window. Were
-- 494 applied again, a reversal of such a trade clears no mark, as for any
-- trade from before the column. No print changes here.
--
-- FORM: BEGIN, SET LOCAL lines, one function, one IF EXISTS statement, COMMIT.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';

CREATE OR REPLACE FUNCTION pc_prints_immutable() RETURNS trigger AS $$
BEGIN
    IF NEW.id IS DISTINCT FROM OLD.id
       OR NEW.card_id IS DISTINCT FROM OLD.card_id
       OR NEW.minted_at IS DISTINCT FROM OLD.minted_at
       OR NEW.snapshot_id IS DISTINCT FROM OLD.snapshot_id
       OR NEW.rarity IS DISTINCT FROM OLD.rarity
       OR NEW.foil IS DISTINCT FROM OLD.foil
       OR NEW.signed IS DISTINCT FROM OLD.signed
       OR NEW.pool_rank IS DISTINCT FROM OLD.pool_rank
       OR NEW.rating IS DISTINCT FROM OLD.rating
       OR NEW.peak_rating IS DISTINCT FROM OLD.peak_rating
       OR NEW.board_rank IS DISTINCT FROM OLD.board_rank
       OR NEW.series_wins IS DISTINCT FROM OLD.series_wins
       OR NEW.series_losses IS DISTINCT FROM OLD.series_losses
       OR NEW.top_card IS DISTINCT FROM OLD.top_card
       OR NEW.title IS DISTINCT FROM OLD.title
       OR NEW.source IS DISTINCT FROM OLD.source
       OR NEW.pack_id IS DISTINCT FROM OLD.pack_id
       OR NEW.slot IS DISTINCT FROM OLD.slot THEN
        RAISE EXCEPTION 'pc_prints is immutable except owner_player_id, discarded_at and discard_shards';
    END IF;
    IF OLD.discarded_at IS NOT NULL
       AND (NEW.discarded_at IS DISTINCT FROM OLD.discarded_at
            OR NEW.discard_shards IS DISTINCT FROM OLD.discard_shards
            OR NEW.owner_player_id IS DISTINCT FROM OLD.owner_player_id) THEN
        RAISE EXCEPTION 'a discarded print cannot change';
    END IF;
    IF NEW.acquired_by_trade IS DISTINCT FROM OLD.acquired_by_trade
       AND NOT (OLD.acquired_by_trade IS FALSE AND NEW.acquired_by_trade IS TRUE
                AND NEW.owner_player_id IS DISTINCT FROM OLD.owner_player_id
                AND NEW.discarded_at IS NOT DISTINCT FROM OLD.discarded_at
                AND NEW.discard_shards IS NOT DISTINCT FROM OLD.discard_shards) THEN
        RAISE EXCEPTION 'acquired_by_trade is set by a trade''s move and by nothing else, and is never cleared';
    END IF;
    RETURN NEW;
END
$$ LANGUAGE plpgsql;

ALTER TABLE pc_trades DROP COLUMN IF EXISTS marked_prints;

COMMIT;

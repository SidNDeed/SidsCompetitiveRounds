-- 494: REVERSALS 10, a print that comes back by a reversed trade.
--
-- A trade's move marks every print it moves (pc_prints.acquired_by_trade, 353)
-- and a marked print discards for nothing. A reversal puts the prints back,
-- so a mark that this very trade put on goes with it; a mark an earlier,
-- standing trade put on stays.
--
-- pc_trades.marked_prints: the prints this trade's move marked first (they
-- carried no mark when it executed). Written by the accept, in the statement
-- that ends it. Nullable, no default: a catalogue-only change.
--   NULL: executed before this column, or not executed. Its reversal clears
--         nothing, and the api prints a line.
--
-- pc_prints_immutable: 353's body, plus one way from true to false: in the
-- transaction that reverses the trade, for a print of its list, while it goes
-- back to the one who gave it. pc_trades_guard is not touched.
--
-- DEPLOY ORDER: THIS FILE FIRST, THE API SECOND.
-- The new api names the column in the accept and in the reversal, so without
-- it both fail (nothing moves). The api before it never names the column and
-- never clears a mark: it runs on the migrated tables unchanged.
-- Back: rollback_494_pc_trade_marks.sql (the api first).
-- Safe to run twice: the column is added once, the function is replaced by itself.

BEGIN;

SET LOCAL lock_timeout = '5s';

ALTER TABLE pc_trades ADD COLUMN IF NOT EXISTS marked_prints UUID[];

COMMENT ON COLUMN pc_trades.marked_prints IS
    'The prints this trade marked as acquired by trade first (REVERSALS 10); its reversal clears exactly these. NULL: executed before this column, or not executed.';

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
                AND NEW.discard_shards IS NOT DISTINCT FROM OLD.discard_shards)
       AND NOT (OLD.acquired_by_trade IS TRUE AND NEW.acquired_by_trade IS FALSE
                AND NEW.discarded_at IS NOT DISTINCT FROM OLD.discarded_at
                AND NEW.discard_shards IS NOT DISTINCT FROM OLD.discard_shards
                AND EXISTS (SELECT 1 FROM pc_trades t
                             WHERE t.status = 'reversed' AND t.reversed_at >= now()
                               AND OLD.id = ANY (t.marked_prints)
                               AND ((OLD.id = ANY (t.a_prints) AND OLD.owner_player_id = t.pair_hi
                                     AND NEW.owner_player_id = t.pair_lo)
                                 OR (OLD.id = ANY (t.b_prints) AND OLD.owner_player_id = t.pair_lo
                                     AND NEW.owner_player_id = t.pair_hi)))) THEN
        RAISE EXCEPTION 'acquired_by_trade follows a trade''s move and the reversal of that trade, and nothing else';
    END IF;
    RETURN NEW;
END
$$ LANGUAGE plpgsql;

COMMIT;

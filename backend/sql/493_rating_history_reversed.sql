-- 493: REVERSALS 6, the point of a reversed series.
--
-- rating_history.reversed_at: when an admin took the series of this point back.
-- The point stays in the table and leaves the graph; the player's peak, when it
-- was this very point, goes down to the highest one that counts.
-- Nullable with no default: a catalogue-only change, no rewrite of the table.
-- Nothing is filled in: series that were reversed before this column keep their
-- points (there is no automatic correction).
-- Not declared on the RatingHistory model, as series_id (299) is not: only the
-- reversal writes it and only the graph and the peak read it, in raw SQL.
-- A point without a series (299's note) is never marked.
--
-- DEPLOY ORDER: THIS FILE FIRST, THE API SECOND.
-- The new api reads the column in every player's graph, so without it a
-- player's page fails. The api before it never names the column.
-- Back: rollback_493_rating_history_reversed.sql (the api first).
-- Safe to run twice.

BEGIN;

SET LOCAL lock_timeout = '5s';

ALTER TABLE rating_history ADD COLUMN IF NOT EXISTS reversed_at TIMESTAMPTZ;

COMMENT ON COLUMN rating_history.reversed_at IS
    'When the series of this point was taken back by an admin (REVERSALS 6). NULL: the point counts.';

COMMIT;

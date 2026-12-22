-- 479_lifetime_other_seat_from.sql
--
-- WHAT. One row in stats_epoch_resets, 'lifetime_other_seat_from': the moment
-- before which no 1v1 report added the OTHER player's hit and block counters to
-- that player's lifetime totals (players.bullets_fired, bullets_hit,
-- blocks_activated, blocks_successful). The api that comes with this file adds
-- both seats. A refill of the older games takes only games that ended before
-- this moment, so it can take none that the api has counted.
--
-- No total, match, rating or balance is changed. No code reads the row; the
-- refill does, if it is ever run.
--
-- DEPLOY ORDER: THIS FILE FIRST, then the api. The row is right only while no api has
-- counted the other seat yet. A game reported between this file and the api
-- stays as today: counted for its reporter alone. It is never counted twice.
--
-- RE-RUNS. The first moment stands: a later run, also after an api rollback,
-- writes nothing (ON CONFLICT DO NOTHING). A later moment would let the refill
-- take games the api has counted.
--
-- The table is 259's. It is made here in the same words, for a database on
-- which 259 was held; 259 looks at its own key and runs the same after this.
--
-- FORM: BEGIN, the four SET LOCAL lines, two statements, the check, COMMIT.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

CREATE TABLE IF NOT EXISTS stats_epoch_resets (
    epoch_key   TEXT PRIMARY KEY,
    applied_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    rows_reset  INTEGER      NOT NULL
);

INSERT INTO stats_epoch_resets (epoch_key, rows_reset)
VALUES ('lifetime_other_seat_from', 0)
ON CONFLICT (epoch_key) DO NOTHING;

DO $m479$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM stats_epoch_resets
                  WHERE epoch_key = 'lifetime_other_seat_from' AND applied_at <= now()) THEN
    RAISE EXCEPTION '479: the row lifetime_other_seat_from is missing or lies in the future';
  END IF;
END $m479$;

COMMIT;

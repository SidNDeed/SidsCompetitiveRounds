-- 487_tournament_signups_disqualified_at.sql
--
-- WHAT. Two nullable columns, no default, no index, no data:
--   tournament_signups.disqualified_at: when a seat was put out of its
--   tournament because its account was refused (banned) as a match's deadline
--   went off. The api sets it together with `forfeited`, which every later
--   match and place reads; the no-show count leaves such a row out. NULL on
--   every row there is: old marks stay counted as they are.
--   ranked_series.sat_down_rooms: the newest 500 rooms in which the pair of a
--   tournament's series sat down to it, each with the moment of the last time
--   (room name to timestamp, by the wall clock). A ban ends the pair's ordinary series and
--   leaves the bracket's; this column tells a game of the one from a late
--   report of the other, also when the pair has gone to another room since.
--   NULL: they did not sit down since this file ran.
--
-- WHO WRITES EACH COLUMN, AND WHO READS IT.
--   disqualified_at: written by tournaments._disqualify and by nothing else (the
--   deadline sweep and the ask call it); read by the no-show count
--   (tournaments._recompute_player_penalty) and by nothing else.
--   sat_down_rooms: written on a tournament's series by its
--   preflight (main.series_preflight), and by the 1v1 queue when it issues a
--   room on it (main._publish_pair_sitting); read by _pair_sitting_ended_by_ban
--   and by nothing else, which the 1v1 match report asks about its pair.
--
-- DEPLOY ORDER: THIS FILE FIRST (learning #477), alone, before the api that
-- names the columns; the ORM of that api reads disqualified_at with every
-- signup, and its preflight writes the other one. An earlier api never names
-- either of them and runs unchanged on this schema. Rollback:
-- rollback_487_tournament_signups_disqualified_at.sql, only after that api is
-- gone from both boxes.
--
-- LOCKS. Each ALTER takes its table's ACCESS EXCLUSIVE lock for a catalog
-- change that rewrites no row, in a transaction of its own, so neither table is
-- held while the other is waited for. A wait ends at lock_timeout (5 s) and
-- rolls that transaction back; the file is run again then.
--
-- FORM (learning #1072): twice BEGIN, the four SET LOCAL lines, one statement,
-- COMMIT. IF NOT EXISTS: a second run changes nothing. synchronous_commit =
-- local: the COMMIT waits for no standby.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

ALTER TABLE tournament_signups ADD COLUMN IF NOT EXISTS disqualified_at TIMESTAMPTZ NULL;

COMMIT;

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

ALTER TABLE ranked_series ADD COLUMN IF NOT EXISTS sat_down_rooms JSONB NULL;

COMMIT;

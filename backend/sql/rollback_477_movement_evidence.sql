-- rollback_477_movement_evidence.sql
--
-- WHAT. Reverses migration 477: drops movement_evidence (its keys and indexes
-- go with it).
--
-- ORDER: the api goes first. Deploy the previous api, which never names the
-- table, and then apply this file.
--
-- What this loses: every stored 1v1 movement record. The switch row
-- movement_evidence_accept in runtime_settings, if one was written, stays:
-- the previous api does not read it. Set it to '0' before 477 is applied again
-- when the route must start off.
--
-- FORM (lesson 1072): BEGIN, the four SET LOCAL lines of 477, the one DROP
-- (IF EXISTS), COMMIT. A second run drops nothing.
--
-- LOCKS. Dropping the table also drops its keys to players, which takes a lock
-- on players. The wait for it is bounded by lock_timeout, 5 s. The HOLD runs
-- from the DROP to the end of COMMIT; before COMMIT it is bounded by the two
-- separate budgets, statement 25 s + idle 5 s = 30 s (PostgreSQL 16 has no
-- transaction_timeout).
-- PostgreSQL disables the statement timer before it commits, so the COMMIT
-- is outside both budgets; synchronous_commit = local keeps it to the
-- primary's own WAL flush, and it never waits for a standby's confirmation.
-- Bound: 30 s plus that local flush, which no setting bounds.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DROP TABLE IF EXISTS movement_evidence;

COMMIT;

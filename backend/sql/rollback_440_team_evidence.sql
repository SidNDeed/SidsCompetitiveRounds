-- rollback_440_team_evidence.sql
--
-- WHAT. Reverses migration 440: drops team_evidence_others and team_evidence
-- in one statement (their keys and indexes go with them).
--
-- ORDER: the api goes first. Deploy the previous api, which never names the
-- tables, and then apply this file.
--
-- What this loses: every stored team record. The runtime_settings row
-- team_evidence_accept stays, with its value: the previous api never reads it,
-- but 440 keeps a standing row, so set it to '0' before 440 is applied again
-- if the lane must land off.
--
-- FORM (lesson 1072): BEGIN, the four SET LOCAL lines of 440, the one DROP
-- (IF EXISTS), COMMIT. A second run drops nothing.
--
-- LOCKS. Dropping the two tables also drops their keys to players, which
-- takes a lock on players. The wait for it is bounded by lock_timeout, 5 s.
-- The HOLD runs from the DROP to the end of COMMIT; before COMMIT it is
-- bounded by the two separate budgets, statement 25 s + idle 5 s = 30 s
-- (PostgreSQL 16 has no transaction_timeout).
-- PostgreSQL disables the statement timer before it commits, so the COMMIT
-- is outside both budgets; synchronous_commit = local keeps it to the
-- primary's own WAL flush, and it never waits for a standby's confirmation.
-- Bound: 30 s plus that local flush, which no setting bounds.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DROP TABLE IF EXISTS team_evidence_others, team_evidence;

COMMIT;

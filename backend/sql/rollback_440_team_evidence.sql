-- rollback_440_team_evidence.sql
--
-- WHAT. Reverses migration 440: drops team_evidence_others, then
-- team_evidence (their keys and indexes go with them).
--
-- ORDER: the api goes first. Deploy the previous api, which never names the
-- tables, and then apply this file.
--
-- What this loses: every stored team record.
--
-- FORM: BEGIN, the four SET LOCAL lines of 440, two IF EXISTS statements,
-- COMMIT. A second run drops nothing.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DROP TABLE IF EXISTS team_evidence_others;
DROP TABLE IF EXISTS team_evidence;

COMMIT;

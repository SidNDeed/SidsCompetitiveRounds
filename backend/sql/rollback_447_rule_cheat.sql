-- rollback_447_rule_cheat.sql
--
-- WHAT. Reverses migration 447: drops the table rule_cheat (its key goes with
-- it).
--
-- ORDER: the api goes first. Deploy an api that never names rule_cheat, then
-- apply this file. The api of 447's build reads the table on every cheat page
-- load and is never run on a schema without it.
--
-- What this loses: every imported filing. The private mapping files stay
-- beside their rule sets; importing them again restores the rows exactly.
--
-- It LEAVES seat_evidence_findings.retired_reason: an older api never names
-- the column, and a 447 applied again finds every retirement as it was.
--
-- FORM: BEGIN, the four SET LOCAL lines of 447, one IF EXISTS statement,
-- COMMIT. A second run drops nothing.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DROP TABLE IF EXISTS rule_cheat;

COMMIT;

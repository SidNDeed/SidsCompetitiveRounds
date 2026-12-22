-- rollback_485_own_test_builds.sql
--
-- WHAT. Reverses migration 485: drops the table own_test_builds (its key goes
-- with it).
--
-- ORDER: either side may go first. An api of 485's build answers every read
-- without the table (each finding of the check on unreleased builds is then
-- counted) and answers 503 own_builds_unavailable to the action that fills it.
--
-- What this loses: the list of our own test builds, with its notes. It is
-- stored nowhere else; each build is marked again on a finding in the tab. The
-- moderator log keeps its rows.
--
-- FORM: BEGIN, the four SET LOCAL lines of 485, one IF EXISTS statement,
-- COMMIT. A second run drops nothing.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DROP TABLE IF EXISTS own_test_builds;

COMMIT;

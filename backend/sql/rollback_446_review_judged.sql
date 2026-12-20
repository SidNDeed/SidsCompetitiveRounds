-- rollback_446_review_judged.sql
--
-- WHAT. Reverses migration 446: drops the tables review_judged and
-- review_rev_order (their keys and index go with them).
--
-- ORDER: the api goes first. Deploy the previous api, which never names
-- either table, and then apply this file. An api of 446's build is never run
-- on a schema without them: its sitting pass and the cheat page's counts name
-- them.
--
-- What this loses: every receipt, and the record of which revisions held the
-- sitting cursor; the previous api counts the sitting checks' judged games
-- from review_seen again.
--
-- FORM: BEGIN, the four SET LOCAL lines of 446, two IF EXISTS statements,
-- COMMIT. A second run drops nothing.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DROP TABLE IF EXISTS review_rev_order;
DROP TABLE IF EXISTS review_judged;

COMMIT;

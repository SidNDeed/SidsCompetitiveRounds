-- 485_own_test_builds.sql
--
-- WHAT. own_test_builds: the builds of the mod that an admin has marked as our
-- own test builds. One row per build: the SHA-256 of its dll (the value a
-- record of seat_evidence states as dll_sha256), a note, the admin who marked
-- it and when. The cheat page leaves a finding of the check on unreleased
-- builds out of its counts when a build of the game is in this table, on
-- whichever account, and every other build of the game is a registered one
-- (own_builds.py). No finding, record, match or rating is read or changed by
-- this file.
--
-- STARTS EMPTY. Rows come and go only by the signed admin action of the mod's
-- Cheats tab (POST /api/v1/admin/cheat-tab/own-build), which writes one row in
-- the moderator log for each change. The table's content is private: no answer
-- of the api carries it.
--
-- DEPLOY ORDER: THIS FILE FIRST, then the api that reads it. An api deployed
-- first answers every read, counts every finding as before, and answers 503
-- own_builds_unavailable to the action; an older api never names the table.
--
-- FORM: BEGIN, the four SET LOCAL lines, one IF NOT EXISTS statement, COMMIT.
-- A second run changes nothing.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

CREATE TABLE IF NOT EXISTS own_test_builds (
    dll_sha256        VARCHAR(64)  NOT NULL,
    note              VARCHAR(120) NULL,
    added_by_steam_id VARCHAR(20)  NOT NULL,
    added_at          TIMESTAMPTZ  NOT NULL DEFAULT now(),
    CONSTRAINT own_test_builds_pk PRIMARY KEY (dll_sha256)
);

COMMIT;

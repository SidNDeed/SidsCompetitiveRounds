-- 447_rule_cheat.sql
--
-- WHAT. rule_cheat: the cheat each rule of a review rule set revision files
-- under, as the rule's author declared it (rx P1(b)). One row per (revision,
-- rule). The cheat page files a finding under the row of its (rules_rev,
-- rule_id); a finding whose pair has no row files under "unlabelled". Nothing
-- is inferred from a rule's conditions or measures.
--
-- The rows come from a private mapping file kept beside the rule set (never in
-- this repository), one per revision, through rule_cheat.import_rule_cheat:
-- the file is checked against that exact revision's rule ids and the cheat
-- page's cheat keys (with "other"), all rows of one revision are written in
-- one transaction, an identical import is a no-op and an import that differs
-- from the stored rows is refused. Rows are never updated: a revision's
-- filing never moves after it is published, so yesterday's findings never
-- change cheat without a new revision.
--
-- No foreign key: a revision is a directory of the private rule store, not a
-- row. The rule id and revision widths are those of seat_evidence_findings.
--
-- ORDER: apply this file, then deploy the api that reads it. An older api
-- never names the table.
--
-- FORM: BEGIN, the four SET LOCAL lines, one IF NOT EXISTS statement,
-- COMMIT. A second run changes nothing.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

CREATE TABLE IF NOT EXISTS rule_cheat (
    rules_rev   VARCHAR(16) NOT NULL,
    rule_id     VARCHAR(16) NOT NULL,
    cheat       VARCHAR(32) NOT NULL,
    imported_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT rule_cheat_pk PRIMARY KEY (rules_rev, rule_id)
);

COMMIT;

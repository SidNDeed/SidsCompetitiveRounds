-- 483_tournament_noshow_ask.sql
--
-- WHAT. The ask after a tournament match that neither player played.
--   1. tournaments.noshow_policy: the rule of one tournament for such a match.
--      'tiebreak' is the rule every tournament has today; 'ask' asks the two
--      players who goes on. Every existing row and every new row starts as
--      'tiebreak': this file changes the rule of no tournament.
--   2. tournament_noshow_asks: one row per asked match. It holds the ask's
--      state, its timers, what each player did for the match at the moment the
--      ask opened, the answers, the outcome, and which Discord messages are
--      still owed.
-- The match itself carries the new status 'noshow_ask' (10 characters;
-- tournament_matches.status is VARCHAR(16) and has no CHECK, so no statement
-- is needed for it).
--
-- DEPLOY ORDER: THIS FILE FIRST, then the api, then the bot. An older api
-- never names the table and leaves the column at its default. The api of this
-- build reads the column on every read of a tournament and is never run on a
-- schema without it.
--
-- LOCKS: ALTER TABLE takes ACCESS EXCLUSIVE on tournaments for a moment (a
-- constant default rewrites nothing); its CHECK reads the few rows there are.
-- The references take SHARE ROW EXCLUSIVE on tournament_matches, tournaments,
-- tournament_signups and players for a moment. lock_timeout bounds each wait
-- at 5 s; a timeout writes nothing and the file can be applied again.
--
-- FORM: BEGIN, the four SET LOCAL lines, IF NOT EXISTS statements, COMMIT.
-- A second run changes nothing. The policy's CHECK stands inside ADD COLUMN,
-- so it is made with the column and skipped with it.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

ALTER TABLE tournaments
    ADD COLUMN IF NOT EXISTS noshow_policy VARCHAR(8) NOT NULL DEFAULT 'tiebreak'
    CONSTRAINT ck_tournaments_noshow_policy CHECK (noshow_policy IN ('tiebreak', 'ask'));

CREATE TABLE IF NOT EXISTS tournament_noshow_asks (
    id                         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    match_id                   UUID NOT NULL REFERENCES tournament_matches(id) ON DELETE CASCADE,
    tournament_id              UUID NOT NULL REFERENCES tournaments(id) ON DELETE CASCADE,
    p1_signup_id               UUID NOT NULL REFERENCES tournament_signups(id),
    p2_signup_id               UUID NOT NULL REFERENCES tournament_signups(id),

    state                      VARCHAR(16) NOT NULL DEFAULT 'asking',
    -- The length of the ask in minutes: 1440 for a tournament without a start
    -- time, 10 (the short form) for one with a start time.
    ask_minutes                SMALLINT NOT NULL DEFAULT 1440,
    entered_at                 TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    ask_until                  TIMESTAMPTZ NOT NULL,
    organizer_until            TIMESTAMPTZ NULL,
    due_at                     TIMESTAMPTZ NOT NULL,

    p1_choice_signup_id        UUID NULL,
    p2_choice_signup_id        UUID NULL,
    p1_answered_at             TIMESTAMPTZ NULL,
    p2_answered_at             TIMESTAMPTZ NULL,
    organizer_choice_signup_id UUID NULL,
    organizer_player_id        UUID NULL REFERENCES players(id),
    organizer_decided_at       TIMESTAMPTZ NULL,

    decided_by                 VARCHAR(12) NULL,
    decided_signup_id          UUID NULL,
    decided_at                 TIMESTAMPTZ NULL,

    p1_last_ready_at           TIMESTAMPTZ NULL,
    p2_last_ready_at           TIMESTAMPTZ NULL,
    p1_checkin_answer          VARCHAR(32) NULL,
    p2_checkin_answer          VARCHAR(32) NULL,
    p1_checkin_at              TIMESTAMPTZ NULL,
    p2_checkin_at              TIMESTAMPTZ NULL,
    p1_extension_at            TIMESTAMPTZ NULL,
    p2_extension_at            TIMESTAMPTZ NULL,
    games_played               SMALLINT NOT NULL DEFAULT 0,
    p1_series_wins             SMALLINT NOT NULL DEFAULT 0,
    p2_series_wins             SMALLINT NOT NULL DEFAULT 0,

    p1_dm_state                VARCHAR(12) NOT NULL DEFAULT 'pending',
    p2_dm_state                VARCHAR(12) NOT NULL DEFAULT 'pending',
    org_event_rev              SMALLINT NOT NULL DEFAULT 1,
    org_posted_rev             SMALLINT NOT NULL DEFAULT 0,

    CONSTRAINT uq_tournament_noshow_asks_match UNIQUE (match_id),
    CONSTRAINT ck_tournament_noshow_asks_state
        CHECK (state IN ('asking', 'organizer', 'decided', 'superseded')),
    CONSTRAINT ck_tournament_noshow_asks_minutes CHECK (ask_minutes >= 1),
    CONSTRAINT ck_tournament_noshow_asks_seats CHECK (p1_signup_id <> p2_signup_id),
    CONSTRAINT ck_tournament_noshow_asks_choices CHECK (
        (p1_choice_signup_id IS NULL OR p1_choice_signup_id IN (p1_signup_id, p2_signup_id))
        AND (p2_choice_signup_id IS NULL OR p2_choice_signup_id IN (p1_signup_id, p2_signup_id))
        AND (organizer_choice_signup_id IS NULL
             OR organizer_choice_signup_id IN (p1_signup_id, p2_signup_id))),
    CONSTRAINT ck_tournament_noshow_asks_organizer CHECK (
        (state <> 'organizer' OR organizer_until IS NOT NULL)
        AND (decided_by IS DISTINCT FROM 'organizer' OR organizer_choice_signup_id IS NOT NULL)),
    CONSTRAINT ck_tournament_noshow_asks_decided_by
        CHECK (decided_by IS NULL
               OR decided_by IN ('agreed', 'organizer', 'effort', 'ban', 'series_lead', 'conceded')),
    CONSTRAINT ck_tournament_noshow_asks_outcome CHECK (
        (state = 'decided' AND decided_by IS NOT NULL AND decided_at IS NOT NULL
         AND decided_signup_id IS NOT NULL AND decided_signup_id IN (p1_signup_id, p2_signup_id))
        OR (state <> 'decided' AND decided_by IS NULL AND decided_at IS NULL
            AND decided_signup_id IS NULL)),
    CONSTRAINT ck_tournament_noshow_asks_dm CHECK (
        p1_dm_state IN ('pending', 'sent', 'no_link', 'dm_closed')
        AND p2_dm_state IN ('pending', 'sent', 'no_link', 'dm_closed'))
);

CREATE INDEX IF NOT EXISTS idx_tournament_noshow_asks_due
    ON tournament_noshow_asks (due_at) WHERE state IN ('asking', 'organizer');
CREATE INDEX IF NOT EXISTS idx_tournament_noshow_asks_tournament
    ON tournament_noshow_asks (tournament_id, state);

COMMIT;

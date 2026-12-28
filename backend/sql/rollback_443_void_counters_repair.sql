-- rollback_443_void_counters_repair.sql
--
-- WHAT. Puts back values that migration 443 overwrote. As it stands here the
-- file holds no value and changes NO ROW: 443 keeps no old value, and the
-- values name players, so they are never in the repository.
--
-- TO USE IT. The values are read twice into a private file, in the minute
-- before 443 and right after it. In a PRIVATE COPY of this file, put one row
-- of vc_back for each value that differs between the two reads, at the line
-- marked below:
--   (player's id, column, key, the value before 443, the value after it)
-- key: '' for a players column, the line for games and streak, the claim's
-- reference_id for delta. A ladder's games and its claims' delta go back
-- together or not at all: one without the other counts the game twice.
--
-- ALL OR NOTHING. A value is put back only while the one 443 wrote still
-- stands. When one has moved since (the player has played), the file stops
-- and nothing is written. streak_at and updated_at are not put back.
--
-- ORDER: before the api goes back or after it, either way; 442's column must
-- still be there. A later void by the new api counts these games out again.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';

CREATE TEMP TABLE vc_back (
    player_id UUID NOT NULL,
    col TEXT NOT NULL CHECK (col IN ('consecutive_sweeps', 'casual_win_streak', 'record_max_single_hit',
                                     'record_max_health', 'record_bounce_kill', 'games', 'streak', 'delta')),
    key TEXT NOT NULL,
    was INTEGER,
    is_now INTEGER,
    PRIMARY KEY (player_id, col, key)
) ON COMMIT DROP;
CREATE TEMP TABLE vc_n (step TEXT PRIMARY KEY, n BIGINT NOT NULL) ON COMMIT DROP;
-- PRIVATE COPY: INSERT INTO vc_back VALUES (...), (...);

-- The players rows first, in the server's order, as 443.
DO $vc_lock$
DECLARE x RECORD;
BEGIN
    FOR x IN SELECT DISTINCT player_id::TEXT AS pid FROM vc_back ORDER BY 1 LOOP
        PERFORM 1 FROM players WHERE id = x.pid::UUID FOR NO KEY UPDATE;
    END LOOP;
END
$vc_lock$;

WITH u AS (
    UPDATE players t SET consecutive_sweeps = b.was FROM vc_back b
     WHERE b.col = 'consecutive_sweeps' AND b.player_id = t.id
       AND t.consecutive_sweeps IS NOT DISTINCT FROM b.is_now
    RETURNING 1
)
INSERT INTO vc_n SELECT 'p1', COUNT(*) FROM u;

WITH u AS (
    UPDATE players t SET casual_win_streak = b.was FROM vc_back b
     WHERE b.col = 'casual_win_streak' AND b.player_id = t.id
       AND t.casual_win_streak IS NOT DISTINCT FROM b.is_now
    RETURNING 1
)
INSERT INTO vc_n SELECT 'p2', COUNT(*) FROM u;

WITH u AS (
    UPDATE players t SET record_max_single_hit = b.was FROM vc_back b
     WHERE b.col = 'record_max_single_hit' AND b.player_id = t.id
       AND t.record_max_single_hit IS NOT DISTINCT FROM b.is_now
    RETURNING 1
)
INSERT INTO vc_n SELECT 'p3', COUNT(*) FROM u;

WITH u AS (
    UPDATE players t SET record_max_health = b.was FROM vc_back b
     WHERE b.col = 'record_max_health' AND b.player_id = t.id
       AND t.record_max_health IS NOT DISTINCT FROM b.is_now
    RETURNING 1
)
INSERT INTO vc_n SELECT 'p4', COUNT(*) FROM u;

WITH u AS (
    UPDATE players t SET record_bounce_kill = b.was FROM vc_back b
     WHERE b.col = 'record_bounce_kill' AND b.player_id = t.id
       AND t.record_bounce_kill IS NOT DISTINCT FROM b.is_now
    RETURNING 1
)
INSERT INTO vc_n SELECT 'p5', COUNT(*) FROM u;

WITH u AS (
    UPDATE title_ladder_progress t SET games = b.was, updated_at = NOW() FROM vc_back b
     WHERE b.col = 'games' AND b.player_id = t.player_id AND b.key = t.line
       AND t.games IS NOT DISTINCT FROM b.is_now
    RETURNING 1
)
INSERT INTO vc_n SELECT 'p6', COUNT(*) FROM u;

WITH u AS (
    UPDATE title_ladder_progress t SET streak = b.was, updated_at = NOW() FROM vc_back b
     WHERE b.col = 'streak' AND b.player_id = t.player_id AND b.key = t.line
       AND t.streak IS NOT DISTINCT FROM b.is_now
    RETURNING 1
)
INSERT INTO vc_n SELECT 'p7', COUNT(*) FROM u;

WITH u AS (
    UPDATE title_ladder_credits t SET delta = b.was FROM vc_back b
     WHERE b.col = 'delta' AND b.player_id = t.player_id AND b.key = t.reference_id
       AND t.delta IS NOT DISTINCT FROM b.is_now
    RETURNING 1
)
INSERT INTO vc_n SELECT 'p8', COUNT(*) FROM u;

DO $vc_all$
DECLARE given BIGINT; put BIGINT;
BEGIN
    SELECT COUNT(*) INTO given FROM vc_back;
    SELECT SUM(n) INTO put FROM vc_n;
    IF put <> given THEN
        RAISE EXCEPTION 'rollback 443: % of % values still stand as 443 wrote them; nothing written', put, given;
    END IF;
END
$vc_all$;

SELECT 'VC rollback 443 rows put back: ' || SUM(n) AS vc_443 FROM vc_n;

COMMIT;

-- 443: VOID-COUNTERS-1, HALF 2,
-- the one-time repair of the past. Data only; it needs 442's column.
--
-- DEPLOY ORDER: 442, THEN THE API FIRST ON EVERY BOX, THIS FILE LAST. An api
-- without the recount leaves the counters of a game voided after this file.
--
-- WHAT IT PRINTS. Two lines. Before the first step (D0),
--   VC 443 credits left: N (no stored amount)
-- and as the last statement before COMMIT
--   VC 443 rows changed: N (d1 a, d2 b, d3 c, d4 d, d5 e, d6 f)
-- with the rows each step's UPDATE wrote. The steps are below; a player whose
-- sweeps, casual streak and record all change counts three times.
-- Back: rollback_443_void_counters_repair.sql.
--
-- SCOPE, BY FACT: every game whose
-- invalidated_at is set, in matches and in team_matches, whatever its reason,
-- and the players of those games. Each step writes only where the stored value
-- differs from the walk over VALID games, so a game voided at its report
-- changes no row, and a second run changes nothing (idempotent).
--
-- A 1v1 game told after an account was deleted is stored against the one row
-- that stands for all of them (steam_id 'deleted_nameless'), and its report
-- wrote no counter and no credit: it is in no walk of D1, D2 and D6. A game
-- played before the deletion keeps its own anonymised row (deleted_<8 hex>);
-- it was counted, and is.
--
-- The walks are the runtime's (main._void_recount, title_ladders
-- .void_recount_ladders):
--   D0  prints how many touched count-ladder credits it leaves: their past amount
--       cannot be worked out in SQL (kind gold, or a 1v1-only kind on a 1v1
--       game, with no stored delta). It goes on: D4 and D5 pass over them, they
--       keep their count and their empty amount, as the runtime's recount
--       leaves them (its `unknown`). A second run prints the same number;
--   D1  players.consecutive_sweeps: run of 5-0 wins over valid 1v1 games since
--       2026-07-12 in report order (created_at DESC, id DESC);
--   D2  players.casual_win_streak: run of wins over valid casual games, same order;
--   D3  the Apex streak: the walk over the player's claimed ranked 1v1 games in
--       claim order (credited_at DESC, reference_id DESC), valid games only; the
--       best run (games) and the tier are never written;
--   D4  count ladders: games = GREATEST(0, games - the claim's amount); the tier
--       is never written;
--   D5  the credits with a known amount get delta = 0 (what makes D4 run once); a late
--       play gold supplement ("<game>#late-<source>") counts as its game's credit;
--   D6  the three career records give way to the best valid value ONLY where a
--       voided game of the player holds exactly the stored value and no valid game
--       THAT COULD SET IT holds it or more (hit and health: a build that qualifies).
-- Nothing here grants, takes a held thing away, or moves a rating, a result or gold.
--
-- Explicit BEGIN and COMMIT (lesson 340). The temp tables drop at COMMIT.
-- D0's kinds are title_ladders.LINES at the build, pinned by
-- backend/tests/test_void_counters_migration.py.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';

-- What each step's UPDATE wrote, for the last line.
CREATE TEMP TABLE vc_n (step TEXT PRIMARY KEY, n BIGINT NOT NULL) ON COMMIT DROP;

CREATE TEMP TABLE vc_kind (line TEXT PRIMARY KEY, kind TEXT NOT NULL) ON COMMIT DROP;
INSERT INTO vc_kind (line, kind) VALUES
    ('rat', 'games'), ('cat', 'games'), ('dog', 'games'), ('turtle', 'games'),
    ('rabbit', 'games'), ('bear', 'games'), ('eagle', 'games'), ('shark', 'games'),
    ('tracker', 'card'), ('poisoner', 'card'), ('windup', 'card'), ('reloader', 'card'),
    ('colossus', 'card'), ('hasty', 'card'), ('bounce', 'card'), ('healer', 'card'),
    ('echo', 'card'),
    ('sniper', 'sniper'), ('berserker', 'berserker'), ('blitz', 'blitz'),
    ('phoenix', 'phoenix'), ('specter', 'specter'), ('apex', 'streak'),
    ('clown', 'games'), ('idiot', 'losses'), ('grandma', 'games'), ('decent', 'wins'),
    ('gold_rush', 'gold'), ('grinder', 'games'),
    ('pronoun_he', 'games'), ('pronoun_she', 'games'), ('pronoun_they', 'games');

-- The touched games, one row per (game, player), with the player's result.
CREATE TEMP TABLE vc_v ON COMMIT DROP AS
    SELECT '1v1'::TEXT AS mode, m.id AS game_id, x.pid,
           COALESCE(m.winner_id = x.pid, false) AS won,
           COALESCE(m.winner_id IS NOT NULL AND m.winner_id <> x.pid, false) AS lost
      FROM matches m
     CROSS JOIN LATERAL (VALUES (m.player1_id), (m.player2_id)) AS x(pid)
     WHERE m.invalidated_at IS NOT NULL
    UNION ALL
    SELECT '2v2'::TEXT, tm.id, x.pid,
           COALESCE(tm.winner_team = x.team, false),
           COALESCE(tm.winner_team <> x.team, false)
      FROM team_matches tm
     CROSS JOIN LATERAL (VALUES (tm.t1a_id, 1), (tm.t1b_id, 1), (tm.t2a_id, 2), (tm.t2b_id, 2)) AS x(pid, team)
     WHERE tm.invalidated_at IS NOT NULL;

CREATE TEMP TABLE vc_p ON COMMIT DROP AS
    SELECT DISTINCT pid FROM vc_v WHERE pid IS NOT NULL;

-- The players rows first, one by one in the server's order (sorted by the
-- id's text, FOR NO KEY UPDATE). Each later statement reads its own snapshot
-- (READ COMMITTED), so it sees every report that committed before the locks
-- and no report of these players can commit between a walk and its write.
DO $vc_lock$
DECLARE x RECORD;
BEGIN
    FOR x IN SELECT pid FROM vc_p ORDER BY pid::TEXT LOOP
        PERFORM 1 FROM players WHERE id = x.pid FOR NO KEY UPDATE;
    END LOOP;
END
$vc_lock$;

-- The one row for every deleted account (main.NAMELESS_STEAM_ID), none when no
-- such game was told. Read behind the locks: a report that made it is in by now.
CREATE TEMP TABLE vc_nobody ON COMMIT DROP AS
    SELECT id FROM players WHERE steam_id = 'deleted_nameless';

-- D0, how many credits stay as they are.
SELECT 'VC 443 credits left: ' || COUNT(*) || ' (no stored amount)' AS vc_443_left
  FROM title_ladder_credits c
  JOIN vc_v v ON v.game_id::TEXT = split_part(c.reference_id, '#', 1) AND v.pid = c.player_id
  LEFT JOIN vc_kind k ON k.line = c.line
 WHERE c.line IS NOT NULL
   AND c.delta IS NULL
   AND (k.line IS NULL
        OR k.kind = 'gold'
        OR (k.kind IN ('card', 'sniper', 'berserker', 'blitz', 'phoenix', 'specter')
            AND v.mode = '1v1'));

-- D1, sweeps.
WITH g AS (
    SELECT vp.pid, m.created_at, m.id,
           COALESCE(m.winner_id = vp.pid
                    AND CASE WHEN m.player1_id = vp.pid THEN m.p1_rounds_won ELSE m.p2_rounds_won END >= 5
                    AND CASE WHEN m.player1_id = vp.pid THEN m.p2_rounds_won ELSE m.p1_rounds_won END = 0,
                    false) AS sweep
      FROM vc_p vp
      JOIN matches m ON (m.player1_id = vp.pid OR m.player2_id = vp.pid)
     WHERE m.invalidated_at IS NULL
       AND m.created_at >= TIMESTAMPTZ '2026-07-12 00:00:00+00'
       AND NOT EXISTS (SELECT 1 FROM vc_nobody o WHERE o.id IN (m.player1_id, m.player2_id))
),
s AS (SELECT pid, sweep, ROW_NUMBER() OVER (PARTITION BY pid ORDER BY created_at DESC, id DESC) AS rn FROM g),
w AS (
    SELECT vp.pid,
           COALESCE((SELECT MIN(rn) FROM s WHERE s.pid = vp.pid AND NOT s.sweep) - 1,
                    (SELECT COUNT(*) FROM s WHERE s.pid = vp.pid)) AS run
      FROM vc_p vp
),
u AS (
    UPDATE players p SET consecutive_sweeps = w.run
      FROM w
     WHERE p.id = w.pid AND p.consecutive_sweeps IS DISTINCT FROM w.run
    RETURNING 1
)
INSERT INTO vc_n SELECT 'd1', COUNT(*) FROM u;

-- D2, the casual streak.
WITH g AS (
    SELECT vp.pid, m.created_at, m.id, COALESCE(m.winner_id = vp.pid, false) AS won
      FROM vc_p vp
      JOIN matches m ON (m.player1_id = vp.pid OR m.player2_id = vp.pid)
     WHERE m.invalidated_at IS NULL
       AND NOT m.is_ranked
       AND m.created_at >= TIMESTAMPTZ '2026-07-12 00:00:00+00'
       AND NOT EXISTS (SELECT 1 FROM vc_nobody o WHERE o.id IN (m.player1_id, m.player2_id))
),
s AS (SELECT pid, won, ROW_NUMBER() OVER (PARTITION BY pid ORDER BY created_at DESC, id DESC) AS rn FROM g),
w AS (
    SELECT vp.pid,
           COALESCE((SELECT MIN(rn) FROM s WHERE s.pid = vp.pid AND NOT s.won) - 1,
                    (SELECT COUNT(*) FROM s WHERE s.pid = vp.pid)) AS run
      FROM vc_p vp
),
u AS (
    UPDATE players p SET casual_win_streak = w.run
      FROM w
     WHERE p.id = w.pid AND p.casual_win_streak IS DISTINCT FROM w.run
    RETURNING 1
)
INSERT INTO vc_n SELECT 'd2', COUNT(*) FROM u;

-- D3, the Apex streak (best run and tier untouched).
WITH c AS (
    SELECT cr.player_id AS pid,
           COALESCE(cr.line = 'apex' AND m.winner_id = cr.player_id, false) AS ext,
           ROW_NUMBER() OVER (PARTITION BY cr.player_id
                              ORDER BY cr.credited_at DESC, cr.reference_id DESC) AS rn
      FROM title_ladder_credits cr
      JOIN vc_p vp ON vp.pid = cr.player_id
      JOIN matches m ON m.id::TEXT = cr.reference_id
     WHERE cr.mode = '1v1'
       AND m.invalidated_at IS NULL
),
w AS (
    SELECT vp.pid,
           COALESCE((SELECT MIN(rn) FROM c WHERE c.pid = vp.pid AND NOT c.ext) - 1,
                    (SELECT COUNT(*) FROM c WHERE c.pid = vp.pid)) AS run
      FROM vc_p vp
),
u AS (
    UPDATE title_ladder_progress p
       SET streak = w.run, streak_at = NOW(), updated_at = NOW()
      FROM w
     WHERE p.player_id = w.pid AND p.line = 'apex' AND p.streak IS DISTINCT FROM w.run
    RETURNING 1
)
INSERT INTO vc_n SELECT 'd3', COUNT(*) FROM u;

-- D4 and D5, the count ladders through the claim's amount.
CREATE TEMP TABLE vc_d ON COMMIT DROP AS
    SELECT c.player_id AS pid, c.reference_id, c.line,
           COALESCE(c.delta,
                    CASE WHEN k.kind IN ('card', 'sniper', 'berserker', 'blitz', 'phoenix', 'specter')
                              AND v.mode <> '1v1' THEN 0
                         WHEN k.kind = 'games'  THEN 1
                         WHEN k.kind = 'wins'   THEN v.won::INTEGER
                         WHEN k.kind = 'losses' THEN v.lost::INTEGER
                    END) AS d
      FROM title_ladder_credits c
      JOIN vc_v v ON v.game_id::TEXT = split_part(c.reference_id, '#', 1) AND v.pid = c.player_id
      JOIN vc_kind k ON k.line = c.line
     WHERE k.kind <> 'streak'
       AND c.delta IS DISTINCT FROM 0;

WITH u AS (
    UPDATE title_ladder_progress p
       SET games = GREATEST(0, p.games - s.d), updated_at = NOW()
      FROM (SELECT pid, line, SUM(d)::INTEGER AS d FROM vc_d WHERE d > 0 GROUP BY pid, line) s
     WHERE p.player_id = s.pid AND p.line = s.line
    RETURNING 1
)
INSERT INTO vc_n SELECT 'd4', COUNT(*) FROM u;

WITH u AS (
    UPDATE title_ladder_credits c
       SET delta = 0
      FROM vc_d
     WHERE c.player_id = vc_d.pid AND c.reference_id = vc_d.reference_id
       AND vc_d.d IS NOT NULL
    RETURNING 1
)
INSERT INTO vc_n SELECT 'd5', COUNT(*) FROM u;

-- D6, the career records.
WITH r AS (
    SELECT vp.pid, (m.invalidated_at IS NULL) AS valid,
           CASE WHEN m.player1_id = vp.pid THEN m.p1_max_single_hit ELSE m.p2_max_single_hit END AS hit,
           CASE WHEN m.player1_id = vp.pid THEN m.p1_max_health ELSE m.p2_max_health END AS hp,
           CASE WHEN m.player1_id = vp.pid THEN m.p1_best_bounce_kill ELSE m.p2_best_bounce_kill END AS bounce,
           (SELECT COUNT(*) <= 5
                   AND NOT COALESCE(bool_or(lower(replace(mc.card_name, ' ', '')) = 'grow'), false)
              FROM match_cards mc
             WHERE mc.match_id = m.id AND mc.player_id = vp.pid) AS qual
      FROM vc_p vp
      JOIN matches m ON (m.player1_id = vp.pid OR m.player2_id = vp.pid)
     WHERE NOT EXISTS (SELECT 1 FROM vc_nobody o WHERE o.id IN (m.player1_id, m.player2_id))
),
g AS (
    SELECT r.pid,
           bool_or(valid AND qual AND hit >= p.record_max_single_hit) AS v_hit,
           MAX(hit)    FILTER (WHERE valid AND qual AND hit > 0)  AS q_hit,
           bool_or(NOT valid AND hit = p.record_max_single_hit) AS x_hit,
           bool_or(valid AND qual AND hp >= p.record_max_health) AS v_hp,
           MAX(hp)     FILTER (WHERE valid AND qual AND hp > 0)   AS q_hp,
           bool_or(NOT valid AND hp = p.record_max_health) AS x_hp,
           bool_or(valid AND bounce >= p.record_bounce_kill) AS v_bounce,
           MAX(bounce) FILTER (WHERE valid AND bounce > 0)        AS q_bounce,
           bool_or(NOT valid AND bounce = p.record_bounce_kill) AS x_bounce
      FROM r JOIN players p ON p.id = r.pid GROUP BY r.pid
),
n AS (
    SELECT p.id AS pid,
           CASE WHEN g.x_hit AND NOT COALESCE(g.v_hit, false)
                THEN g.q_hit ELSE p.record_max_single_hit END AS hit,
           CASE WHEN g.x_hp AND NOT COALESCE(g.v_hp, false)
                THEN g.q_hp ELSE p.record_max_health END AS hp,
           CASE WHEN g.x_bounce AND NOT COALESCE(g.v_bounce, false)
                THEN g.q_bounce ELSE p.record_bounce_kill END AS bounce
      FROM players p
      JOIN g ON g.pid = p.id
),
u AS (
    UPDATE players p
       SET record_max_single_hit = n.hit, record_max_health = n.hp, record_bounce_kill = n.bounce
      FROM n
     WHERE p.id = n.pid
       AND (p.record_max_single_hit IS DISTINCT FROM n.hit
            OR p.record_max_health IS DISTINCT FROM n.hp
            OR p.record_bounce_kill IS DISTINCT FROM n.bounce)
    RETURNING 1
)
INSERT INTO vc_n SELECT 'd6', COUNT(*) FROM u;

-- The last line: how many rows this run wrote.
SELECT 'VC 443 rows changed: ' || SUM(n) || ' (' || string_agg(step || ' ' || n, ', ' ORDER BY step) || ')' AS vc_443
  FROM vc_n;

COMMIT;

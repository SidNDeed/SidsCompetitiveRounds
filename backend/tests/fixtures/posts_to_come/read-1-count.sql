WITH p AS (SELECT CAST('<T3>' AS varchar) AS t, string_to_array('<POSTING>', ',') AS rules, CAST('-infinity' AS timestamptz) AS since),
f AS MATERIALIZED (SELECT x.id, x.rule_id, x.flag_id, x.computed_at, x.dedup_key, m.ended_at, x.rule_id = ANY(p.rules) AS posts,
  CASE WHEN x.dedup_key LIKE 'card win %' THEN 'card-window' WHEN x.dedup_key LIKE 'card %' THEN 'card-game' WHEN x.dedup_key LIKE 'combat %' THEN 'combat' WHEN x.dedup_key LIKE 'identity %' THEN 'identity' WHEN x.scope = 'sitting' THEN 'seat-day' ELSE 'seat-game' END AS lane
  FROM seat_evidence_findings x CROSS JOIN p JOIN matches m ON m.id = x.match_id JOIN players a ON a.id = m.player1_id JOIN players b ON b.id = m.player2_id
  WHERE x.domain <> 'mode' AND x.rules_rev = p.t),
s AS MATERIALIZED (SELECT f.id, f.lane, LEAST(f.computed_at, g.discord_posted_at) AS held, g.discord_posted_at AS posted,
  CASE WHEN f.lane = 'seat-day' THEN CAST(split_part(f.dedup_key, '|', 1) AS uuid) WHEN f.lane = 'card-window' THEN CAST(split_part(substr(f.dedup_key, 10), '|', 1) AS uuid) END AS one,
  CASE WHEN f.lane = 'seat-day' THEN CAST(split_part(f.dedup_key, '|', 2) AS uuid) END AS two,
  CASE WHEN f.lane = 'seat-day' THEN CAST(split_part(f.dedup_key, '|', 3) AS date) WHEN f.lane = 'card-window' THEN CAST(split_part(f.dedup_key, '|', 5) AS date) END AS day
  FROM f CROSS JOIN p JOIN flagged_matches g ON g.id = f.flag_id
  WHERE f.posts AND f.ended_at >= p.since AND g.reviewed_at IS NULL AND g.discord_posted_at IS NOT NULL),
r AS (SELECT s.id, s.lane FROM s WHERE s.lane = 'seat-day' AND EXISTS (SELECT 1 FROM matches m LEFT JOIN ranked_series z ON z.id = m.series_id
    WHERE ((m.player1_id = s.one AND m.player2_id = s.two) OR (m.player1_id = s.two AND m.player2_id = s.one)) AND CAST(m.ended_at AT TIME ZONE 'UTC' AS date) = s.day
      AND m.is_ranked IS TRUE AND m.invalidated_at IS NULL AND (m.ended_at + interval '120 seconds' > s.held OR z.completed_at > s.held))
  UNION ALL SELECT s.id, s.lane FROM s CROSS JOIN p WHERE s.lane = 'card-window' AND EXISTS (SELECT 1 FROM card_contrib c
    WHERE c.subject_player_id = s.one AND c.rules_rev = p.t AND c.utc_day <= s.day AND c.computed_at > s.posted)),
q AS (SELECT 'seat' AS lane, count(*) AS n FROM seat_evidence_games g CROSS JOIN p WHERE g.match_id IS NOT NULL AND g.evaluated_rev IS DISTINCT FROM p.t AND EXISTS (SELECT 1 FROM seat_evidence e WHERE e.stable_game_key = g.stable_game_key AND LEAST(e.seat_player_id, e.other_player_id) = g.pair_lo AND GREATEST(e.seat_player_id, e.other_player_id) = g.pair_hi AND e.lists_purged_at IS NULL)
  UNION ALL SELECT 'card', count(*) FROM card_games g CROSS JOIN p WHERE g.match_id IS NOT NULL AND g.evaluated_rev IS DISTINCT FROM p.t AND EXISTS (SELECT 1 FROM card_evidence e WHERE e.stable_game_key = g.stable_game_key AND LEAST(e.seat_player_id, e.other_player_id) = g.pair_lo AND GREATEST(e.seat_player_id, e.other_player_id) = g.pair_hi AND e.lists_purged_at IS NULL)
  UNION ALL SELECT 'identity', count(*) FROM identity_clock_games g CROSS JOIN p WHERE g.match_id IS NOT NULL AND g.evaluated_rev IS DISTINCT FROM p.t AND EXISTS (SELECT 1 FROM identity_clock_evidence e WHERE e.stable_game_key = g.stable_game_key AND LEAST(e.seat_player_id, e.other_player_id) = g.pair_lo AND GREATEST(e.seat_player_id, e.other_player_id) = g.pair_hi AND e.lists_purged_at IS NULL)
  UNION ALL SELECT 'combat', count(*) FROM combat_games g CROSS JOIN p WHERE g.match_id IS NOT NULL AND g.evaluated_rev IS DISTINCT FROM p.t AND EXISTS (SELECT 1 FROM combat_evidence e WHERE e.stable_game_key = g.stable_game_key AND LEAST(e.seat_player_id, e.other_player_id) = g.pair_lo AND GREATEST(e.seat_player_id, e.other_player_id) = g.pair_hi AND e.lists_purged_at IS NULL))
SELECT 'still-to-judge ' || q.lane || ' ' || q.n AS line FROM q
UNION ALL SELECT 'new ' || f.lane || ' ' || count(*) FROM f CROSS JOIN p WHERE f.posts AND f.flag_id IS NULL AND f.ended_at >= p.since GROUP BY f.lane
UNION ALL SELECT 'new-all ' || count(*) FROM f CROSS JOIN p WHERE f.posts AND f.flag_id IS NULL AND f.ended_at >= p.since
UNION ALL SELECT 'again ' || r.lane || ' ' || count(*) FROM r GROUP BY r.lane
UNION ALL SELECT 'again-all ' || count(*) FROM r
UNION ALL SELECT 'waiting-now ' || count(*) FROM flagged_matches g WHERE g.discord_posted_at IS NULL
UNION ALL SELECT 'control findings-of-the-twin ' || count(*) || ' of-rules-that-post ' || count(*) FILTER (WHERE f.posts) || ' of-other-rules ' || count(*) FILTER (WHERE NOT f.posts) FROM f
UNION ALL SELECT 'end posting-rules-named ' || cardinality(p.rules) || ' twin-letters ' || length(p.t) FROM p;

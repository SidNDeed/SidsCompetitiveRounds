WITH p AS (SELECT CAST('<T3>' AS varchar) AS t, string_to_array('<POSTING>', ',') AS rules, CAST('-infinity' AS timestamptz) AS since),
f AS (SELECT x.id, x.rule_id, x.match_id, x.scope, x.dedup_key, m.ended_at, x.details,
  CASE WHEN x.dedup_key LIKE 'card win %' THEN 'card-window' WHEN x.dedup_key LIKE 'card %' THEN 'card-game' WHEN x.dedup_key LIKE 'combat %' THEN 'combat' WHEN x.dedup_key LIKE 'identity %' THEN 'identity' WHEN x.scope = 'sitting' THEN 'seat-day' ELSE 'seat-game' END AS lane
  FROM seat_evidence_findings x CROSS JOIN p JOIN matches m ON m.id = x.match_id
  WHERE x.domain <> 'mode' AND x.rules_rev = p.t AND x.rule_id = ANY(p.rules) AND x.flag_id IS NULL AND m.ended_at >= p.since),
n AS (SELECT f.*, row_number() OVER (PARTITION BY f.lane ORDER BY md5(CAST(f.id AS text))) AS k FROM f)
SELECT n.lane, n.id, n.rule_id, n.match_id, n.ended_at, n.details FROM n ORDER BY n.k, n.lane LIMIT 10;

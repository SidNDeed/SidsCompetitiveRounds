-- 501_region_detail_without_pings.sql
--
-- WHAT. Takes the ping numbers out of ffa_lobbies.region_detail. The room
-- region of an FFA lobby is picked from the members' ping maps, which are
-- deleted an hour after they arrive, and the pick's explanation was stored on
-- the lobby row with numbers read or computed from those maps: per seat its
-- ping to the baseline and to the picked region (cost_b, cost_pick), per
-- candidate region the sum, the worst and the largest difference (sum, worst,
-- max_regret), and the same for the pick (sum_b, sum_pick, worst_b,
-- worst_pick, max_regret). These keys go. What stays is what the api writes
-- since this change (main._region_projection, "v": 2): the baseline, how a
-- tie was settled, the number of seats, how many of them gain, each seat's
-- slot and map state, each candidate's region, gain and admission. region_why
-- is not touched.
--
-- DATA ONLY, in 491's form: one statement that writes and one check block
-- that writes nothing. No table, column, index or function changes.
--
-- DEPLOY ORDER: THE API FIRST. An api from before this change stores a row
-- with the numbers at every FFA Start, and such a row written after this file
-- stands until the file runs again. So this file runs when the api that
-- writes "v": 2 is verified on the primary. After 355, whose column it
-- changes. No code reads the column, so nothing depends on this file.
--
-- NO ROLLBACK FILE. The numbers are kept nowhere else, and taking them away
-- is the purpose.
--
-- WHAT IT DOES ON EACH STATE, in one transaction:
--   * A row in the form the api wrote before ("v": 1 with exactly its twelve
--     keys, and exactly their keys in every seat and every candidate): it
--     holds the "v": 2 form afterwards.
--   * The error form of either version, a "v": 2 row, NULL: not written.
--     Neither error form holds a number of milliseconds.
--   * Any other content: not written, and a NOTICE says how many there are.
--   * A second application finds no row in the "v": 1 form and writes nothing.
--   * A "v": 2 row that holds one of the removed keys: the check block raises,
--     the transaction fails and nothing is written.
--   * A row of the old form that another transaction holds: the file fails at
--     once (SQLSTATE 55P03) with nothing written, and it can be run again.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

-- old_form names the rows to write and locks each before it is written, in the
-- order of their ids. NOWAIT: this file never waits for a lobby's row while it
-- keeps others. Each WHEN is reached only when the ones before it were false,
-- so no function below is called on a value of the wrong JSON type.
WITH old_form AS MATERIALIZED (
SELECT l.id
  FROM ffa_lobbies AS l
 WHERE CASE
         WHEN l.region_detail IS NULL OR jsonb_typeof(l.region_detail) <> 'object' THEN FALSE
         WHEN (l.region_detail -> 'v') IS DISTINCT FROM '1'::jsonb THEN FALSE
         WHEN NOT (l.region_detail ?& ARRAY['v', 'baseline', 'tie', 'n', 'sum_b', 'sum_pick', 'worst_b',
                                            'worst_pick', 'gain', 'max_regret', 'seats', 'candidates'])
           OR (l.region_detail - ARRAY['v', 'baseline', 'tie', 'n', 'sum_b', 'sum_pick', 'worst_b',
                                       'worst_pick', 'gain', 'max_regret', 'seats', 'candidates']) <> '{}'::jsonb
           THEN FALSE
         WHEN jsonb_typeof(l.region_detail -> 'seats') <> 'array'
           OR jsonb_typeof(l.region_detail -> 'candidates') <> 'array' THEN FALSE
         WHEN EXISTS (
                SELECT 1 FROM jsonb_array_elements(l.region_detail -> 'seats') AS s(item)
                 WHERE CASE WHEN jsonb_typeof(s.item) <> 'object' THEN TRUE
                            ELSE NOT (s.item ?& ARRAY['slot', 'state', 'cost_b', 'cost_pick'])
                              OR (s.item - ARRAY['slot', 'state', 'cost_b', 'cost_pick']) <> '{}'::jsonb END)
           THEN FALSE
         WHEN EXISTS (
                SELECT 1 FROM jsonb_array_elements(l.region_detail -> 'candidates') AS c(item)
                 WHERE CASE WHEN jsonb_typeof(c.item) <> 'object' THEN TRUE
                            ELSE NOT (c.item ?& ARRAY['region', 'sum', 'worst', 'gain', 'max_regret', 'admitted_by'])
                              OR (c.item - ARRAY['region', 'sum', 'worst', 'gain', 'max_regret', 'admitted_by'])
                                 <> '{}'::jsonb END)
           THEN FALSE
         ELSE TRUE
       END
 ORDER BY l.id
   FOR NO KEY UPDATE OF l NOWAIT)
UPDATE ffa_lobbies AS l
   SET region_detail =
       (l.region_detail - ARRAY['sum_b', 'sum_pick', 'worst_b', 'worst_pick', 'max_regret'])
       || jsonb_build_object(
            'v', 2,
            'seats', COALESCE((
                SELECT jsonb_agg(s.item - ARRAY['cost_b', 'cost_pick'] ORDER BY s.pos)
                  FROM jsonb_array_elements(l.region_detail -> 'seats') WITH ORDINALITY AS s(item, pos)),
                '[]'::jsonb),
            'candidates', COALESCE((
                SELECT jsonb_agg(c.item - ARRAY['sum', 'worst', 'max_regret'] ORDER BY c.pos)
                  FROM jsonb_array_elements(l.region_detail -> 'candidates') WITH ORDINALITY AS c(item, pos)),
                '[]'::jsonb))
  FROM old_form AS o
 WHERE l.id = o.id;

DO $$
DECLARE
    v_new integer;
    v_error integer;
    v_other integer;
    v_kept integer;
BEGIN
    SELECT count(*) FILTER (WHERE region_detail @> '{"v": 2}' AND NOT region_detail ? 'error'),
           count(*) FILTER (WHERE region_detail IN ('{"v": 1, "error": true}', '{"v": 2, "error": true}')),
           count(*) FILTER (WHERE NOT region_detail @> '{"v": 2}'
                              AND region_detail <> '{"v": 1, "error": true}'),
           count(*) FILTER (WHERE region_detail @> '{"v": 2}'
                              AND region_detail::text ~ '"(sum|sum_b|sum_pick|worst|worst_b|worst_pick|max_regret|cost_b|cost_pick)":')
      INTO v_new, v_error, v_other, v_kept
      FROM ffa_lobbies
     WHERE region_detail IS NOT NULL;
    IF v_kept <> 0 THEN
        RAISE EXCEPTION '501: % rows of the new form hold a removed key', v_kept;
    END IF;
    RAISE NOTICE '501: % rows in the new form, % in the error form, % of another shape left as they were', v_new, v_error, v_other;
END
$$;

COMMIT;

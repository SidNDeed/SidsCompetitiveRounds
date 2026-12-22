-- 444_async_lb_concede_repair.sql
-- Per request (2026-12-19): in the running async tournament
-- (478d1476-6ba5-4cd1-ba40-497ef75acf2e), LB R2 slot 1
-- (da1de25e-c4ef-489f-93cd-003ccdc0d55f) reached its deadline unplayed.
-- The overdue sweep's mutual no-show branch double-forfeited both signups
-- and its penalty-then-UUID tiebreak named p2 (24bc322c-...) as the carrier.
-- The p2 player concedes the match to p1 (bd732f5c-...).
--
-- Repair: the match becomes a normal single forfeit won by p1, and p1's
-- signup is un-forfeited. p2's signup keeps forfeited = TRUE. ended_at,
-- series_id and every other column stay as the sweep left them; the old
-- 0-0 series stays as the normal forfeit path leaves it. Nothing here
-- writes series, notices, bets or penalties.
--
-- Downstream: LB R3 slot 0 (7571949f-ccfc-4ee5-a26a-55d0c42bf465) must
-- still be 'pending' with NULL seats, winner and series, with prereqs
-- exactly (dd80ecbf, da1de25e) and prereq roles exactly (W, W). This file
-- does not touch it. It is filled from the prereq winners by the server's
-- activation pass, which two callers run: the report of its other prereq
-- (LB R2 slot 0, dd80ecbf-59f5-485e-a4ce-233eafcbaeb8) once that match is
-- decided, and the tournament tick. This file makes no claim on how many
-- times that pass seats 7571949f.
--
-- Locks: dd80ecbf's row is locked FOR NO KEY UPDATE before any other row
-- is read, then da1de25e, 7571949f and the two signups, in that order.
-- While another transaction holds one of these row locks, this file waits
-- for that transaction's end and then reads the row as it was left.
-- lock_timeout bounds every lock wait at 5 s; a timeout ends the
-- transaction with nothing written, and the file can be applied again.
--
-- Order of the tests, after the five row locks: first the columns both
-- states share, then the end state (a replay returns there with a NOTICE,
-- asking neither dd80ecbf's state nor p1's eligibility), and only then the
-- state read before the repair. That read state requires:
--   * da1de25e double_forfeit won by p2, and p1's signup forfeited;
--   * dd80ecbf's status exactly 'ready' and its winner NULL;
--   * p1's player eligible by the server's own rule: not removed
--     (players.deleted_at IS NULL) and with no active ban (player_bans by
--     steam_id, unbanned_at IS NULL AND (expires_at IS NULL OR
--     expires_at > NOW())). A point read, without a lock.
--
-- Outcomes, decided inside ONE DO block under row locks:
--   * a database whose tournaments table holds no tournament 478d1476
--     (test and fresh-schema builds): NOTICE, nothing written, and no read
--     of players or player_bans;
--   * the end state already holds exactly: NOTICE, nothing written;
--   * the state read before the repair holds exactly: two UPDATEs, each
--     required to change exactly one row;
--   * anything else: EXCEPTION, nothing written. It names the first row
--     found missing, or else every difference its read-state tests find.
-- The closing SELECT runs in its own transaction, lock waits 5 s as well.

BEGIN;
SET LOCAL lock_timeout = '5s';

DO $repair444$
DECLARE
    v_tour  CONSTANT uuid := '478d1476-6ba5-4cd1-ba40-497ef75acf2e';
    v_match CONSTANT uuid := 'da1de25e-c4ef-489f-93cd-003ccdc0d55f';
    v_next  CONSTANT uuid := '7571949f-ccfc-4ee5-a26a-55d0c42bf465';
    v_feed  CONSTANT uuid := 'dd80ecbf-59f5-485e-a4ce-233eafcbaeb8';
    v_p1    CONSTANT uuid := 'bd732f5c-143b-4b2f-954a-964a50c77194';
    v_p2    CONSTANT uuid := '24bc322c-9e56-4135-8dc7-96bf3d6cd4a1';
    f       record;
    m       record;
    nx      record;
    s1      record;
    s2      record;
    e       record;
    v_rows  integer;
    v_read  text := '';
    v_done  text := '';
BEGIN
    -- 7571949f's other prereq is locked first, before any other row is read.
    SELECT * INTO f FROM tournament_matches
     WHERE id = v_feed AND tournament_id = v_tour FOR NO KEY UPDATE;
    IF NOT FOUND THEN
        IF NOT EXISTS (SELECT 1 FROM tournaments WHERE id = v_tour) THEN
            RAISE NOTICE '444: tournament % is not in this database; nothing written', v_tour;
            RETURN;
        END IF;
        RAISE EXCEPTION '444: match % is missing from tournament %; nothing written', v_feed, v_tour;
    END IF;

    -- Then the two matches, then the two signups.
    SELECT * INTO m FROM tournament_matches
     WHERE id = v_match AND tournament_id = v_tour FOR NO KEY UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION '444: match % is missing from tournament %; nothing written', v_match, v_tour;
    END IF;
    SELECT * INTO nx FROM tournament_matches
     WHERE id = v_next AND tournament_id = v_tour FOR NO KEY UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION '444: match % is missing from tournament %; nothing written', v_next, v_tour;
    END IF;
    SELECT * INTO s1 FROM tournament_signups
     WHERE id = v_p1 AND tournament_id = v_tour FOR NO KEY UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION '444: signup % is missing from tournament %; nothing written', v_p1, v_tour;
    END IF;
    SELECT * INTO s2 FROM tournament_signups
     WHERE id = v_p2 AND tournament_id = v_tour FOR NO KEY UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION '444: signup % is missing from tournament %; nothing written', v_p2, v_tour;
    END IF;

    -- Columns both states share: the seats of da1de25e, p2's flag,
    -- 7571949f's prereqs exactly (dd80ecbf, da1de25e) in that order, its
    -- prereq roles exactly (W, W), and 7571949f untouched.
    IF m.p1_signup_id IS DISTINCT FROM v_p1 THEN
        v_read := v_read || format(' da1de25e.p1=%s;', m.p1_signup_id);
    END IF;
    IF m.p2_signup_id IS DISTINCT FROM v_p2 THEN
        v_read := v_read || format(' da1de25e.p2=%s;', m.p2_signup_id);
    END IF;
    IF s2.forfeited IS DISTINCT FROM TRUE THEN
        v_read := v_read || format(' 24bc322c.forfeited=%s;', s2.forfeited);
    END IF;
    IF nx.prereq_match_ids IS DISTINCT FROM ARRAY[v_feed, v_match] THEN
        v_read := v_read || format(' 7571949f.prereq_match_ids=%s;', nx.prereq_match_ids);
    END IF;
    IF nx.prereq_roles::text[] IS DISTINCT FROM ARRAY['W', 'W']::text[] THEN
        v_read := v_read || format(' 7571949f.prereq_roles=%s;', nx.prereq_roles);
    END IF;
    IF nx.status IS DISTINCT FROM 'pending' THEN
        v_read := v_read || format(' 7571949f.status=%s;', nx.status);
    END IF;
    IF nx.p1_signup_id IS NOT NULL THEN
        v_read := v_read || format(' 7571949f.p1=%s;', nx.p1_signup_id);
    END IF;
    IF nx.p2_signup_id IS NOT NULL THEN
        v_read := v_read || format(' 7571949f.p2=%s;', nx.p2_signup_id);
    END IF;
    IF nx.winner_signup_id IS NOT NULL THEN
        v_read := v_read || format(' 7571949f.winner=%s;', nx.winner_signup_id);
    END IF;
    IF nx.series_id IS NOT NULL THEN
        v_read := v_read || format(' 7571949f.series=%s;', nx.series_id);
    END IF;
    v_done := v_read;

    -- The end state. A replay returns here, before any test of dd80ecbf's
    -- state or of p1's eligibility.
    IF m.status IS DISTINCT FROM 'forfeit' THEN
        v_done := v_done || format(' da1de25e.status=%s;', m.status);
    END IF;
    IF m.winner_signup_id IS DISTINCT FROM v_p1 THEN
        v_done := v_done || format(' da1de25e.winner=%s;', m.winner_signup_id);
    END IF;
    IF s1.forfeited IS DISTINCT FROM FALSE THEN
        v_done := v_done || format(' bd732f5c.forfeited=%s;', s1.forfeited);
    END IF;
    IF v_done = '' THEN
        RAISE NOTICE '444: already applied; nothing written';
        RETURN;
    END IF;

    -- The state read before the repair.
    IF m.status IS DISTINCT FROM 'double_forfeit' THEN
        v_read := v_read || format(' da1de25e.status=%s;', m.status);
    END IF;
    IF m.winner_signup_id IS DISTINCT FROM v_p2 THEN
        v_read := v_read || format(' da1de25e.winner=%s;', m.winner_signup_id);
    END IF;
    IF s1.forfeited IS DISTINCT FROM TRUE THEN
        v_read := v_read || format(' bd732f5c.forfeited=%s;', s1.forfeited);
    END IF;
    -- dd80ecbf: status exactly 'ready', winner NULL. Any other status is a
    -- difference: a 'pending' prereq can be decided inside the activation
    -- loop itself, a 'ready' one never is.
    IF f.status IS DISTINCT FROM 'ready' THEN
        v_read := v_read || format(' dd80ecbf.status=%s;', f.status);
    END IF;
    IF f.winner_signup_id IS NOT NULL THEN
        v_read := v_read || format(' dd80ecbf.winner=%s;', f.winner_signup_id);
    END IF;
    -- p1's player eligible. The predicate is the text of the server's rule
    -- at 0e82564b (tournaments.py lines 491-496, the active-ban predicate of
    -- models.py lines 961-962), written out here: removed when deleted_at
    -- stands, banned when a player_bans row by its steam_id is active.
    SELECT p.deleted_at IS NOT NULL AS removed,
           EXISTS (SELECT 1 FROM player_bans pb
                    WHERE pb.steam_id = p.steam_id
                      AND (pb.unbanned_at IS NULL
                           AND (pb.expires_at IS NULL OR pb.expires_at > NOW()))) AS banned
      INTO e
      FROM players p
     WHERE p.id = s1.player_id;
    IF NOT FOUND THEN
        v_read := v_read || format(' bd732f5c.player=%s missing;', s1.player_id);
    ELSIF e.removed THEN
        v_read := v_read || ' bd732f5c.player=removed;';
    ELSIF e.banned THEN
        v_read := v_read || ' bd732f5c.player=banned;';
    END IF;

    IF v_read <> '' THEN
        RAISE EXCEPTION '444: neither the state read before the repair nor the end state holds; nothing written. Differs from the read state:%', v_read;
    END IF;

    UPDATE tournament_signups
       SET forfeited = FALSE
     WHERE id = v_p1 AND tournament_id = v_tour AND forfeited;
    GET DIAGNOSTICS v_rows = ROW_COUNT;
    IF v_rows <> 1 THEN
        RAISE EXCEPTION '444: the signup update changed % rows, expected 1; nothing written', v_rows;
    END IF;

    UPDATE tournament_matches
       SET status = 'forfeit',
           winner_signup_id = v_p1
     WHERE id = v_match AND tournament_id = v_tour
       AND status = 'double_forfeit'
       AND winner_signup_id = v_p2;
    GET DIAGNOSTICS v_rows = ROW_COUNT;
    IF v_rows <> 1 THEN
        RAISE EXCEPTION '444: the match update changed % rows, expected 1; nothing written', v_rows;
    END IF;

    RAISE NOTICE '444: applied; da1de25e is a forfeit won by p1, p1 signup un-forfeited';
END
$repair444$;

COMMIT;

-- Verification, in a transaction of its own: expect
-- (forfeit | bd732f5c-... | f | t) on one row.
BEGIN;
SET LOCAL lock_timeout = '5s';
SELECT m.status           AS lb_r2_status,
       m.winner_signup_id AS lb_r2_winner,
       s1.forfeited       AS p1_forfeited,
       s2.forfeited       AS p2_forfeited
  FROM tournament_matches m,
       tournament_signups s1,
       tournament_signups s2
 WHERE m.id  = 'da1de25e-c4ef-489f-93cd-003ccdc0d55f'
   AND s1.id = 'bd732f5c-143b-4b2f-954a-964a50c77194'
   AND s2.id = '24bc322c-9e56-4135-8dc7-96bf3d6cd4a1';
COMMIT;

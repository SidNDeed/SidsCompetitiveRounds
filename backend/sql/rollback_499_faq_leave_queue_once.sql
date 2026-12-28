-- rollback_499_faq_leave_queue_once.sql
--
-- Reverses migration 499: puts FAQ message 4 back to the text 338 wrote,
-- moving its revision by one so the bot edits the posted message again.
--
-- ORDER: any time; no code reads the sentence. docs/FAQ.md's message 4 goes
-- back in the same change, or test_faq_surfaces.py fails.
--
-- What this loses: nothing but the sentence.
--
-- HOLDING BOUND. As 499, per statement and per pause: each statement's own
-- statement_timeout (25 s) and each pause's
-- idle_in_transaction_session_timeout (5 s); PostgreSQL 16 has no limit for
-- a whole transaction, and none is claimed. Over this file's counted
-- statements (two DO blocks, three pauses from the last SET line to
-- COMMIT) the sum enforced is 2 x 25 s + 3 x 5 s = 65 s, plus the
-- COMMIT's own flush, which no timeout covers; synchronous_commit = local
-- keeps that flush on this server.
--
-- REFUSALS. FAQ message 4 must be exactly one row holding 499's text (it is
-- set back) or exactly one row holding 338's text (nothing to do); anything
-- else raises, so a later revision of message 4 is never overwritten. The
-- file is therefore valid while 499 is the newest file carrying message 4.
--
-- RE-RUNS. A second run finds message 4 at 338's text and writes nothing.

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $r499path$
DECLARE
  new_path text;
BEGIN
  IF current_schema() IS NULL THEN
    RAISE EXCEPTION 'rollback 499: search_path names no schema (found: %)',
      current_setting('search_path');
  END IF;
  IF position('pg_temp' IN lower(current_setting('search_path'))) > 0 THEN
    RAISE EXCEPTION 'rollback 499: search_path names pg_temp (found: %)', current_setting('search_path');
  END IF;
  new_path := set_config('search_path', current_setting('search_path') || ', pg_temp', true);
END $r499path$;

DO $r499faq$
DECLARE
  was CONSTANT text := $faq4was$**FINDING GAMES**

- **1v1 ranked queue:** F5 → Ranked tab → Search Ranked. When a match is found, both players have 90 seconds to click Ready — then the mod auto-connects you into a private room. Don't press Escape while it's loading; that cancels the connection (the mod recovers, but it costs time).
- **2v2:** F5 → 2v2 tab. Two queues: **Search Random** (auto-balanced teams by rating) and **Find Custom Lobby** (you pick your team — grab 3 friends). 2v2 has its own rating and leaderboard.
- **1v2:** F5 → 1v2 tab. One solo against a duo — separate Solo and Duo leaderboards, and the solo can take an extra starting pick if the lobby enables it.
- **FFA:** F5 → FFA tab. 3-10 players, everyone for themselves — last one standing scores, first to **5** points wins by default (the host can set that target anywhere from 3 to 10), everyone picks cards at the same time. Own rating and leaderboard.
- Queue searches cap at **30 minutes** in every mode — you'll get an in-game notice if you hit it; just rejoin if you're still around.
- **Tournaments:** F5 → Tournaments. A sync (same-time) tournament runs weekly — sign up, vote a time, the bracket auto-connects your matches. An async tournament follows the bracket, not a calendar: the next one opens **2 days after the previous one finishes**, and if that one was cancelled (or never recorded a finish) only **24 hours** after it was created, so a bracket that failed to fill doesn't cost everyone a wait. Each round has a **7-day** deadline; coordinate with your opponent on Discord.
- **Playing a friend directly?** Private-room games between two modded, ranked-enabled players count as ranked automatically.$faq4was$;
  now_text CONSTANT text := $faq4now$**FINDING GAMES**

- **1v1 ranked queue:** F5 → Ranked tab → Search Ranked. When a match is found, both players have 90 seconds to click Ready — then the mod auto-connects you into a private room. Don't press Escape while it's loading; that cancels the connection (the mod recovers, but it costs time). If a ranked match could not be joined and the queue finds nobody, press **Leave Queue** once and join again.
- **2v2:** F5 → 2v2 tab. Two queues: **Search Random** (auto-balanced teams by rating) and **Find Custom Lobby** (you pick your team — grab 3 friends). 2v2 has its own rating and leaderboard.
- **1v2:** F5 → 1v2 tab. One solo against a duo — separate Solo and Duo leaderboards, and the solo can take an extra starting pick if the lobby enables it.
- **FFA:** F5 → FFA tab. 3-10 players, everyone for themselves — last one standing scores, first to **5** points wins by default (the host can set that target anywhere from 3 to 10), everyone picks cards at the same time. Own rating and leaderboard.
- Queue searches cap at **30 minutes** in every mode — you'll get an in-game notice if you hit it; just rejoin if you're still around.
- **Tournaments:** F5 → Tournaments. A sync (same-time) tournament runs weekly — sign up, vote a time, the bracket auto-connects your matches. An async tournament follows the bracket, not a calendar: the next one opens **2 days after the previous one finishes**, and if that one was cancelled (or never recorded a finish) only **24 hours** after it was created, so a bracket that failed to fill doesn't cost everyone a wait. Each round has a **7-day** deadline; coordinate with your opponent on Discord.
- **Playing a friend directly?** Private-room games between two modded, ranked-enabled players count as ranked automatically.$faq4now$;
  rows_all integer;
  rows_was integer;
  rows_now integer;
  rows_set integer;
  final_text text;
BEGIN
  -- The row is locked before it is read (as rollback 431). A writer that
  -- holds it makes this wait, for at most the lock_timeout set above (5 s):
  -- when the writer ends within it, this reads what the writer committed;
  -- past it, this statement fails, the transaction aborts and nothing
  -- changes.
  PERFORM 1 FROM pending_channel_posts p
   WHERE p.channel_id = '1159243585309384805' AND p.sort_order = 4
     FOR NO KEY UPDATE;
  SELECT count(*), count(*) FILTER (WHERE p.content = now_text), count(*) FILTER (WHERE p.content = was)
    INTO rows_all, rows_now, rows_was
    FROM pending_channel_posts p
   WHERE p.channel_id = '1159243585309384805' AND p.sort_order = 4;
  IF rows_all = 1 AND rows_now = 1 THEN
    UPDATE pending_channel_posts p
       SET content = was,
           revision = p.revision + 1
     WHERE p.channel_id = '1159243585309384805' AND p.sort_order = 4 AND p.content = now_text;
    GET DIAGNOSTICS rows_set = ROW_COUNT;
    IF rows_set <> 1 THEN
      RAISE EXCEPTION 'rollback 499: FAQ message 4: % rows changed, not one', rows_set;
    END IF;
  ELSIF NOT (rows_all = 1 AND rows_was = 1) THEN
    RAISE EXCEPTION 'rollback 499: FAQ message 4 is not exactly one row holding 499''s text or 338''s text (rows %, holding 499''s text %, holding 338''s text %)',
      rows_all, rows_now, rows_was;
  END IF;
  -- The final text, read back in the same transaction.
  SELECT min(p.content), count(*) INTO final_text, rows_all
    FROM pending_channel_posts p
   WHERE p.channel_id = '1159243585309384805' AND p.sort_order = 4;
  IF rows_all <> 1 OR final_text IS DISTINCT FROM was THEN
    RAISE EXCEPTION 'rollback 499: post-check: FAQ message 4 rows %, holding 338''s text %',
      rows_all, (final_text IS NOT DISTINCT FROM was);
  END IF;
END $r499faq$;

COMMIT;

-- 499_faq_leave_queue_once.sql
--
-- WHAT THIS CHANGES
--   pending_channel_posts          FAQ message 4 (the FAQ channel's row with
--                                  sort_order 4): one sentence more, at the
--                                  end of its 1v1 ranked queue line, on what
--                                  to do when a ranked match could not be
--                                  joined and the queue then finds nobody.
-- No table, column or index changes. The sentence has the words of the bot's
-- own answer (FAQ_ENTRIES, play_ranked). docs/FAQ.md's message 4 carries the
-- same text, and test_faq_surfaces.py compares the two.
--
-- DEPLOY ORDER: THIS FILE FIRST, THE BOT SECOND. No code reads the sentence,
-- so the other order does no harm. The bot edits the posted message: this
-- file moves the row's revision by one, and a row whose posted_revision
-- differs from its revision is handed to the bot again (338).
--
-- LOCKS. The FAQ step updates one row of pending_channel_posts: the bot's
-- claim and acknowledgement of that row wait from that statement until
-- COMMIT, and reads do not.
--
-- HOLDING BOUND. As 431, per statement and per pause: every statement by its
-- own statement_timeout (25 s) and every pause between two statements by
-- idle_in_transaction_session_timeout (5 s). PostgreSQL 16 has no limit for a
-- whole transaction, and none is claimed. Over this file's counted statements
-- (the two DO blocks after the SET lines, and the three pauses from the last
-- SET line to COMMIT) the sum enforced is 2 x 25 s + 3 x 5 s = 65 s, plus the
-- COMMIT's own flush, which no timeout covers; synchronous_commit = local
-- keeps that flush on this server, waiting for no standby. If a setting
-- expires the whole file rolls back with nothing changed and is re-applied.
--
-- SEARCH PATH. As 431: the first block appends pg_temp to search_path for
-- this transaction (set_config, local to it), which puts the temporary
-- schema last, and before it changes anything it refuses a search_path that
-- names no existing schema or that already names pg_temp.
--
-- THE FAQ ROW. This file requires the row it means:
--   - exactly one FAQ message 4 row, holding the text 338 wrote (carried here
--     as the earlier text): the file sets the new text and moves the
--     revision by one;
--   - exactly one FAQ message 4 row, already holding the new text: a re-run,
--     and the file writes nothing;
--   - anything else, an absent row included: the file raises, so nothing it
--     did commits.
--
-- RE-RUNS. A second run finds the row already revised: it writes no row and
-- takes no row lock; its read of the FAQ table takes the ordinary read lock
-- (ACCESS SHARE) that every SELECT takes.
--
-- POST-CHECK. The FAQ block reads the row back after its step: exactly one
-- message 4 row holding the new text. Anything else aborts the file, naming
-- what it found.

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

-- The session's temporary schema goes last in search_path for this
-- transaction, or the file refuses (SEARCH PATH above).
DO $m499path$
DECLARE
  new_path text;
BEGIN
  IF current_schema() IS NULL THEN
    RAISE EXCEPTION '499: search_path names no schema (found: %)',
      current_setting('search_path');
  END IF;
  IF position('pg_temp' IN lower(current_setting('search_path'))) > 0 THEN
    RAISE EXCEPTION '499: search_path names pg_temp (found: %)', current_setting('search_path');
  END IF;
  new_path := set_config('search_path', current_setting('search_path') || ', pg_temp', true);
END $m499path$;

-- FAQ message 4: revised once, found revised, or refused (THE FAQ ROW above).
DO $m499faq$
DECLARE
  was CONSTANT text := $faq4was$**FINDING GAMES**

- **1v1 ranked queue:** F5 → Ranked tab → Search Ranked. When a match is found, both players have 90 seconds to click Ready — then the mod auto-connects you into a private room. Don't press Escape while it's loading; that cancels the connection (the mod recovers, but it costs time).
- **2v2:** F5 → 2v2 tab. Two queues: **Search Random** (auto-balanced teams by rating) and **Find Custom Lobby** (you pick your team — grab 3 friends). 2v2 has its own rating and leaderboard.
- **1v2:** F5 → 1v2 tab. One solo against a duo — separate Solo and Duo leaderboards, and the solo can take an extra starting pick if the lobby enables it.
- **FFA:** F5 → FFA tab. 3-10 players, everyone for themselves — last one standing scores, first to **5** points wins by default (the host can set that target anywhere from 3 to 10), everyone picks cards at the same time. Own rating and leaderboard.
- Queue searches cap at **30 minutes** in every mode — you'll get an in-game notice if you hit it; just rejoin if you're still around.
- **Tournaments:** F5 → Tournaments. A sync (same-time) tournament runs weekly — sign up, vote a time, the bracket auto-connects your matches. An async tournament follows the bracket, not a calendar: the next one opens **2 days after the previous one finishes**, and if that one was cancelled (or never recorded a finish) only **24 hours** after it was created, so a bracket that failed to fill doesn't cost everyone a wait. Each round has a **7-day** deadline; coordinate with your opponent on Discord.
- **Playing a friend directly?** Private-room games between two modded, ranked-enabled players count as ranked automatically.$faq4was$;
  want CONSTANT text := $faq4$**FINDING GAMES**

- **1v1 ranked queue:** F5 → Ranked tab → Search Ranked. When a match is found, both players have 90 seconds to click Ready — then the mod auto-connects you into a private room. Don't press Escape while it's loading; that cancels the connection (the mod recovers, but it costs time). If a ranked match could not be joined and the queue finds nobody, press **Leave Queue** once and join again.
- **2v2:** F5 → 2v2 tab. Two queues: **Search Random** (auto-balanced teams by rating) and **Find Custom Lobby** (you pick your team — grab 3 friends). 2v2 has its own rating and leaderboard.
- **1v2:** F5 → 1v2 tab. One solo against a duo — separate Solo and Duo leaderboards, and the solo can take an extra starting pick if the lobby enables it.
- **FFA:** F5 → FFA tab. 3-10 players, everyone for themselves — last one standing scores, first to **5** points wins by default (the host can set that target anywhere from 3 to 10), everyone picks cards at the same time. Own rating and leaderboard.
- Queue searches cap at **30 minutes** in every mode — you'll get an in-game notice if you hit it; just rejoin if you're still around.
- **Tournaments:** F5 → Tournaments. A sync (same-time) tournament runs weekly — sign up, vote a time, the bracket auto-connects your matches. An async tournament follows the bracket, not a calendar: the next one opens **2 days after the previous one finishes**, and if that one was cancelled (or never recorded a finish) only **24 hours** after it was created, so a bracket that failed to fill doesn't cost everyone a wait. Each round has a **7-day** deadline; coordinate with your opponent on Discord.
- **Playing a friend directly?** Private-room games between two modded, ranked-enabled players count as ranked automatically.$faq4$;
  rows_all integer;
  rows_was integer;
  rows_want integer;
  rows_set integer;
BEGIN
  SELECT count(*), count(*) FILTER (WHERE p.content = was), count(*) FILTER (WHERE p.content = want)
    INTO rows_all, rows_was, rows_want
    FROM pending_channel_posts p
   WHERE p.channel_id = '1159243585309384805' AND p.sort_order = 4;
  IF rows_all = 1 AND rows_was = 1 THEN
    -- The write path only (a rerun takes no row lock): lock the row, read
    -- it again under the lock, write it, require exactly one row changed.
    PERFORM 1 FROM pending_channel_posts p
     WHERE p.channel_id = '1159243585309384805' AND p.sort_order = 4
       FOR NO KEY UPDATE;
    SELECT count(*), count(*) FILTER (WHERE p.content = was)
      INTO rows_all, rows_was
      FROM pending_channel_posts p
     WHERE p.channel_id = '1159243585309384805' AND p.sort_order = 4;
    IF rows_all <> 1 OR rows_was <> 1 THEN
      RAISE EXCEPTION '499: FAQ message 4 changed before it was locked (rows %, holding 338''s text %)',
        rows_all, rows_was;
    END IF;
    UPDATE pending_channel_posts p
       SET content = want,
           revision = p.revision + 1
     WHERE p.channel_id = '1159243585309384805' AND p.sort_order = 4 AND p.content = was;
    GET DIAGNOSTICS rows_set = ROW_COUNT;
    IF rows_set <> 1 THEN
      RAISE EXCEPTION '499: FAQ message 4: % rows changed, not one', rows_set;
    END IF;
  ELSIF NOT (rows_all = 1 AND rows_want = 1) THEN
    RAISE EXCEPTION '499: FAQ message 4 is not exactly one row holding the text 338 wrote or the text this file writes (rows %, holding 338''s text %, holding this file''s text %)',
      rows_all, rows_was, rows_want;
  END IF;
  -- Post-check of the row (POST-CHECK above).
  SELECT count(*), count(*) FILTER (WHERE p.content = want)
    INTO rows_all, rows_want
    FROM pending_channel_posts p
   WHERE p.channel_id = '1159243585309384805' AND p.sort_order = 4;
  IF rows_all <> 1 OR rows_want <> 1 THEN
    RAISE EXCEPTION '499: post-check: FAQ message 4 rows %, holding this file''s text %', rows_all, rows_want;
  END IF;
END $m499faq$;

COMMIT;

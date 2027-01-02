"""Ruling FOUR-R10-A2 (3) FIX-R11-RES: settings with no pg_settings row.

The read-only bound's residue reading (ro_covered.RESIDUE_SQL) compared
pg_settings at both ends of a position; on PostgreSQL 16.9 (55432, RF11 log
r11-res-probe-55432-20261106T065356Z.log) a custom placeholder the session
set had no pg_settings row, so a session-scope set_config of a placeholder
left the position 'ok' (round-10 report, ro_covered.py:515). The fix, in
ro_covered: the text reading counts every session-scope settings form as
residue (a filter, refusing direction), the names the texts set are read on
the session (the measurement), and every measured position is followed by
RESET ALL and a check that each name reads its reset value by class
(not_reset, ruling FOUR-R11-A6 (2)).

This module holds the parts that need no driver run: the text reading, the
sweep of every production statement that sets a setting, and, on the
cluster CF_TEST_PG_DSN names (never skipped), the pg_settings answer itself,
the GREEN control (a transaction-local set_config inside an ended
transaction leaves nothing) and its session-scope counterpart. The driver
controls (the report's case at main.py:19906 and one control per route) are
in test_r8_ro_covered_pg.py.
"""

import ast
import asyncio
import os
import sys

import asyncpg
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import ro_covered  # noqa: E402
import ro_role  # noqa: E402

API_DIR = os.path.join(HERE, "..", "api")
ADMIN_DSN = ro_role.pg_dsn(os.environ.get("CF_TEST_PG_DSN") or "")
NAMED_SQL = ro_covered.NAMED_SETTINGS_SQL.replace(":names", "$1")


# ------------------------------------------------------------ the text reading

# (text, forms, names): the forms the reading counts and the names it reads.
READING = (
    # the round-10 report's text
    ("SELECT set_config('rf10.hidden','yes',false)",
     ("session set_config rf10.hidden",), ("rf10.hidden",)),
    # transaction-local forms: names read, nothing counted by the text
    ("SELECT set_config('lock_timeout', $1, true)", (), ("lock_timeout",)),
    ("SELECT pg_catalog.set_config('rf11res.local', 'v', TRUE)", (), ("rf11res.local",)),
    ("SET LOCAL lock_timeout = '2s'", (), ("lock_timeout",)),
    ("SET TRANSACTION READ ONLY", (), ()),
    ("SET CONSTRAINTS ALL DEFERRED", (), ()),
    # is_local not the literal true: session scope or unknowable
    ("SELECT set_config('a.b', 'v', $2)", ("session set_config a.b",), ("a.b",)),
    ("SELECT set_config('a.b', 'v', 'true')", ("session set_config a.b",), ("a.b",)),
    ("SELECT set_config('a.b', 'v', 1 = 1)", ("session set_config a.b",), ("a.b",)),
    ("SELECT pg_catalog.\"set_config\"('A.B', 'v', false)", ("session set_config a.b",), ("a.b",)),
    ("SELECT x FROM set_config('a.b', 'v', false) AS x", ("session set_config a.b",), ("a.b",)),
    # names no literal carries
    ("SELECT set_config($1, 'v', true)", ("set_config name unreadable",), ()),
    ("SELECT set_config('a.' || 'b', 'v', true)", ("set_config name unreadable",), ()),
    ("SELECT set_config(E'a.b', 'v', true)", ("set_config name unreadable",), ()),
    ("SELECT set_config('a.b', 'v')", ("set_config arguments unreadable",), ()),
    # SET of every non-local scope
    ("SET application_name = 'x'", ("session SET application_name",), ("application_name",)),
    ("SET SESSION lock_timeout TO 5", ("session SET lock_timeout",), ("lock_timeout",)),
    ("set rf11.X = 1", ("session SET rf11.x",), ("rf11.x",)),
    ("SET \"Rf11\".\"Y\" TO 1", ("session SET rf11.y",), ("rf11.y",)),
    ("SET ROLE scr_seat_ro", ("session SET role",), ("role",)),
    ("SET SESSION AUTHORIZATION DEFAULT", ("session SET session_authorization",),
     ("session_authorization",)),
    ("SET TIME ZONE 'UTC'", ("session SET timezone",), ("timezone",)),
    ("SET SCHEMA 'public'", ("session SET search_path",), ("search_path",)),
    ("SET NAMES 'UTF8'", ("session SET client_encoding",), ("client_encoding",)),
    ("SET seed = 0.5", ("session SET seed",), ("seed",)),
    ("SELECT 1; SET work_mem = '1MB'", ("session SET work_mem",), ("work_mem",)),
    ("SELECT setseed(0.5)", ("session setseed",), ()),
    # inside a body, dynamic SQL, a unicode-escaped spelling
    ("DO $$ BEGIN PERFORM set_config('m.x', '1', false); END $$",
     ("session set_config m.x",), ("m.x",)),
    ("DO $b$ BEGIN IF true THEN SET m.y = 1; END IF; END $b$",
     ("session SET m.y",), ("m.y",)),
    ("DO $$ BEGIN EXECUTE 'SET m.z = 1'; END $$", ("dynamic sql",), ()),
    ("SELECT U&\"set\\005fconfig\"('a.b', 'v', false)",
     ("unreadable unicode-escaped spelling",), ()),
    # not settings statements
    ("UPDATE players SET display_name = 'x' WHERE false", (), ()),
    ("INSERT INTO t (a) VALUES (1) ON CONFLICT (a) DO UPDATE SET a = 2", (), ()),
    ("ALTER TABLE t ALTER COLUMN a SET DEFAULT 1", (), ()),
    ("SELECT current_setting('lock_timeout')", (), ()),
    ("SELECT clock_timestamp()", (), ()),
    ("-- SELECT set_config('a.b', 'v', false)\nSELECT 1", (), ()),
    ("SELECT 'set_config(''a.b'', ''v'', false)'", (), ()),
)


@pytest.mark.parametrize("sql,forms,names", READING, ids=[r[0][:48] for r in READING])
def test_r11_res_text_reading(sql, forms, names):
    assert ro_covered.settings_forms([sql]) == (forms, names)


def test_r11_res_text_reading_unions_a_programs_texts():
    """A position's texts are read together: a planted program's statements
    and the production statement."""
    got = ro_covered.settings_forms([
        "SELECT set_config('rf10.hidden','yes',false)", "SELECT clock_timestamp()",
        "SET LOCAL lock_timeout = 1"])
    assert got == (("session set_config rf10.hidden",), ("lock_timeout", "rf10.hidden"))


def _production_settings_texts():
    """Every string constant of backend/api (docstrings aside) that names
    set_config or setseed or begins a SET statement: (file:line, text);
    and the fragments left aside: a constant starting with SET after
    leading whitespace (the SET clause of an UPDATE assembled from pieces)
    or exactly 'SET NULL' (a foreign key's ondelete)."""
    out, fragments = [], []
    for fn in sorted(os.listdir(API_DIR)):
        if not fn.endswith(".py"):
            continue
        with open(os.path.join(API_DIR, fn), encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        docs = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef,
                                 ast.ClassDef)) and node.body:
                first = node.body[0]
                if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                    docs.add(id(first.value))
        for node in ast.walk(tree):
            if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                    and id(node) not in docs):
                low = node.value.lower()
                where = "%s:%d" % (fn, node.lineno)
                if "set_config" in low or "setseed" in low or node.value.startswith("SET "):
                    if node.value == "SET NULL":
                        fragments.append((where, node.value))
                    else:
                        out.append((where, node.value))
                elif node.value.lstrip().startswith("SET "):
                    fragments.append((where, node.value))
    return out, fragments


def test_r11_res_sweep_production_settings_statements():
    """The sweep: every production statement that sets a setting does so
    transaction-locally with a literal name of a setting pg_settings shows
    (so the existing pg_settings reading measures it); none is a form the
    text reading counts (SET TRANSACTION is this transaction's). The count
    is the sweep of backend/api at 5b18949a (16 statements, listed in
    NOTES-r11-res.md); a new one fails here until judged. Every fragment
    left aside is an UPDATE's SET clause or an ondelete 'SET NULL': its
    first word after SET is followed by '=' or is NULL."""
    got, fragments = _production_settings_texts()
    names = set()
    for where, sql in got:
        forms, ns = ro_covered.settings_forms([sql])
        assert forms == (), (where, sql, forms)
        names |= set(ns)
    # Judged since 5b18949a, +1 (server-fix-1114): the evidence census flush's
    # settings statement, main._EVC_SETTINGS_SQL, three set_config calls with
    # is_local the literal true and literal names; synchronous_commit has a
    # pg_settings row, so the existing pg_settings reading measures it.
    # Judged since 5b18949a, +3 (QDIG-1, 2026-11-17): the three statements
    # SET LOCAL statement_timeout = '3s' in main._qdig_janitor_pass, before
    # the candidate page read, before each candidate's lock, classify and
    # file, and before the census read. Each is the first statement of the
    # transaction the session's autobegin opens after the previous commit or
    # rollback, and no commit stands between it and the statements it bounds;
    # statement_timeout is a literal name with a pg_settings row. The count
    # moves from 17 to 20 for these three and no other reason; a lane that
    # lands later takes the incoming count at its merge and measures again.
    # Judged, +3 (MODLOG-1, measured at its merge of main ac07e3e5): the
    # moderator log's read sets one text, SET LOCAL statement_timeout = '5s',
    # in main.admin_modlog and main.internal_modlog (each route's first
    # statement, which begins the request's transaction) and in
    # main._modlog_answer (inside that transaction, ahead of the statements it
    # bounds); get_db never commits and both routes hold no commit, so the
    # setting bounds every later statement of the read; statement_timeout is
    # a literal name with a pg_settings row. The count moves from main's 20 to
    # 23 for these three and no other reason.
    # Judged, +1 (QAPPLY-1 FIX-1): the held-report actions' bounds,
    # main._QAPPLY_SQL_BOUNDS, two set_config calls with is_local the literal
    # true and the literal names lock_timeout and statement_timeout (values
    # bound as text), run by _qapply_bound as the first statement of Accept's
    # and Credit's transaction, before the admin check's read and the held
    # row's lock; neither route commits before the statements it bounds. The
    # count moves from 23 to 24 for this one and no other reason.
    # From 23, +1 (claude/mdpl-1116): the account deletion's arming
    # statement, main._DELETION_ARM_SQL, run before every statement of a
    # deletion attempt: two set_config calls with is_local the literal true
    # and the literal names lock_timeout and statement_timeout, both already
    # measured.
    # Both lanes on one tree (claude/mdpl-stack-1120): 23 + 1 + 1 = 25.
    # Judged, +2 (MDPL-GATE-REREAD-1, round mdplg-r1 F1; renamed in round
    # mdplg-r2): the bounded shared deletion key wait,
    # main._player_deletion_key_shared_bounded: SET LOCAL lock_timeout
    # to the bound in milliseconds directly before its one key statement, and
    # SET LOCAL lock_timeout = DEFAULT directly after it, the two forms
    # main._identity_lock_many holds for its barrier. The value is an int()
    # of the module constant PLAYER_DELETION_KEY_TIMEOUT_MS, at least 1,
    # interpolated, never a request input; lock_timeout is a literal name,
    # already measured. The count moves from 25 to 27 for these two and no
    # other reason.
    # Judged, +1 (CHEAT-ALT-1): the alternate-account signals' time limits,
    # main._ALT_LIMITS_SQL, two set_config calls with is_local the literal
    # true and the literal names lock_timeout and statement_timeout (values
    # bound as text), run by main._alt_limits as the first statement of each
    # transaction it bounds: the recording's own transaction, which begins
    # after the sign-in's commit, each batch of the retention pass, and the
    # pass's count of the due rows left. No commit stands between it and the
    # statements it bounds. The count moves from 24 to 25 for this one and no
    # other reason.
    # CHEAT-ALT-1 merged onto main f1460a11 (24 Nov 2026): 27 + 1 = 28. Its
    # text binds CAST(:st AS text), so the list of the `:st,` texts below
    # stays main._DELETION_ARM_SQL alone.
    # Judged, +5 (ADMIN-OVERVIEW-1 part B, on its base main 68c0ef63): one
    # text, SET LOCAL statement_timeout = '5s', five times. In
    # main.admin_overview_read, main.admin_bans_ended and
    # main.admin_player_file it is each route's first statement, which begins
    # the request's transaction, ahead of the admin check and the route's
    # reads (the online count and admin_overview.build; ended_bans;
    # player_file); get_db never commits and none of the three routes
    # commits. In admin_overview.take_reading and admin_overview.prune it is
    # the first statement on a session that admin_overview.activity_loop
    # opens for that one call, so it opens the transaction, ahead of the
    # online count and the reading's write, and of the prune's delete; each
    # commits after the statements it bounds. statement_timeout is a literal
    # name with a pg_settings row, already measured. The count moves from 28
    # to 33 for these five and no other reason.
    # Judged, +1 (LEAVE-FREE-1 ASK Z, 3d9af973): the 1v2 in-room exit's
    # bound, SET LOCAL lock_timeout = '2500ms' in main._lf_ovt_room_exit,
    # directly after the block's identity key (its _identity_lock_many call)
    # and ahead of the statements it bounds: the caller's id read from
    # players (_lf_caller_id), the named ovt_series row, the room's series
    # ids, the DELETE of the caller's 'ovt' leases and the leave record by
    # _lf_record_leave. From main.py at 7da3c626: when the block succeeds,
    # its transaction ends at the commit after the leave record (:93177),
    # or, when :93163 finds no named ovt_series row, no caller id or the
    # caller in none of its three seats, at the commit before the early
    # return (:93164); when the block fails, the except branch rolls back
    # (:93180), and a SET LOCAL setting lasts only until its transaction ends,
    # so the setting ends with that rollback. lock_timeout is a literal name
    # with a pg_settings row, already measured, so the existing pg_settings
    # reading measures it. The count moves from 33 to 34 for this one and no
    # other reason.
    # Judged, +4 (the Cheats tab, admin_cheat_page.py, measured on the seat
    # at 8610c46c): two transaction-local pairs. cp_limits (:1379, :1380)
    # sends SET LOCAL statement_timeout and SET LOCAL lock_timeout, each the
    # int() of the module constant CP_STATEMENT_TIMEOUT_MS (5000, read as
    # milliseconds), interpolated, never a request input. In
    # admin_cheat_tab._ct_door it is each route's first statement, which
    # begins the request's transaction ahead of the admin check
    # (main._require_admin, reads only); that transaction ends at the
    # rollback that opens audit_write or begin_snapshot, or, when the check
    # refuses, at the session's close (get_db never commits; the close rolls
    # back). In audit_write it follows that rollback (:1615), so it opens the
    # audit row's own transaction ahead of its INSERT, which ends at the
    # commit (:1621) or, on failure, at the rollback of its except branch
    # (:1624). begin_snapshot (:1472, :1473) rolls back (:1471), then sends
    # SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY (this
    # transaction's own characteristics: the reading counts no form and
    # reads no name in it, as in SET TRANSACTION READ ONLY of READING) and
    # SET LOCAL statement_timeout, the new transaction's first two
    # statements, ahead of the whole read; neither module commits after it,
    # so the transaction, and the setting with it, ends at the session's
    # close. statement_timeout and lock_timeout are literal names with
    # pg_settings rows, already measured, so `names` does not move.
    # admin_overview.py:706 and :706 (take_reading and prune) stand in the
    # seat's failing list because the list is printed whole: they are two of
    # the 34 (ADMIN-OVERVIEW-1 part B above), at the lines they held on main
    # 98926126, and admin_overview.py is unchanged. The count moves from 34
    # to 38 for these four and no other reason.
    # Judged, +1 (the usual ranges over single games, admin_cheat_play.
    # PL_LIMIT_SQL): a transaction-local statement_timeout, its value bound
    # as milliseconds the module computes from what is left of the read's
    # deadline, never a request input. _pl_one_run sends it before each of
    # the ranges' three statements and pl_games_usual once after them, with
    # the page's own CP_STATEMENT_TIMEOUT_MS, all inside one savepoint, the
    # last read of its page. Its callers are the Cheats tab's play and game
    # reads (begin_snapshot's transaction) and the session report's
    # rplay_usual; none commits after it, so the setting ends at the
    # session's close, and at the savepoint's rollback when a statement
    # fails. statement_timeout is a literal name with a pg_settings row,
    # already measured, so `names` does not move. The count moves from 38 to
    # 39 for this one and no other reason.
    # The game read's play (admin_cheat_game.cgp_with_play) and the session
    # report's band (report_play.rplay_band) send the same constant before
    # each of their statements, in a savepoint of their own, and put the
    # page's limit back before that ends: no form more, so the count stays 39.
    # Judged, +1. movement_evidence.mve_retention_pass sets lock_timeout
    # and statement_timeout as the first statement of its own transaction, the
    # values bound from two constants. Every name is literal, transaction-local
    # and already measured, so `names` does not move. The count moves from 39
    # to 40 for this one and no other reason.
    # Judged, +1. report_play.rplay_rows sets lock_timeout and statement_timeout
    # before the session report's read of the seat records, in a savepoint that is
    # always rolled back, so both limits end with it. The names are literal and
    # already measured. The count moves from 40 to 41 for this one and no other
    # reason.
    # Judged, +1. seat_evidence.judging_limits sets the same two, transaction-local:
    # the first statement of a game's visit in the seat, card, combat and identity
    # lanes and of the record of a failed card visit, and before a day rule's second
    # reading. purge_limits sends the same text as the first statement of those
    # lanes' purges, with no statement limit. One text for all. The count moves
    # from 41 to 42 for this one and no other reason.
    # Judged, +2: a transaction-local statement_timeout with its value bound as
    # milliseconds, for 2v2 and FFA. mode_evidence.LIMIT_SQL is sent before every
    # statement of the day pass and of its purge (_Timed), with what is left of the
    # step's time; each of their transactions ends at its own commit or rollback.
    # admin_cheat_page.MODE_LIMIT_SQL is sent before every statement of
    # _mode_apart, with what is left of its time, and by admin_cheat_team.tm_game
    # with the page's own limit, all in the read's transaction, which never
    # commits. The name is literal and already measured, so `names` does not move.
    # The count moves from 42 to 44 for these two and no other reason.
    # Judged, +1. flag_now._FN_LIMIT_SQL sets statement_timeout, transaction-local,
    # its value bound from FN_FEED_MS or FN_LIST_MS, as the first statement of the
    # savepoint of one look (_fn_look), which is always rolled back, so the limit
    # ends with it. The name is literal and already measured, so `names` does not
    # move. The count moves from 44 to 45 for this one and no other reason.
    # Judged, +4 (server batch 2, read in main.py beside set 5's own): four literal
    # texts, no part of any a request input, each on a session its function
    # opens for itself with database.async_session. In _sync_podium_holders,
    # SET LOCAL lock_timeout = '2s' (:602) is the first statement on the
    # session opened at :599, so it begins the transaction, ahead of the
    # INSERT, the DELETE and the UPDATE it bounds; that transaction ends at
    # the commit after them (:661) or, on failure, at the session's close
    # (which rolls back) before the except branch prints (:667). In
    # _podium_janitor_step, SET LOCAL statement_timeout = '10s' (:993) is the
    # second statement on the session opened at :989: the first, which begins
    # the transaction, is the try of the pass's advisory lock (:990), which
    # does not wait, and a pass that does not get the lock returns before the
    # setting (:992), its transaction ended by the session's close. The
    # setting stands ahead of the three boards' reads, each in a savepoint of
    # its own opened after it, so a failed read's rollback leaves it set; no
    # commit stands on this session (the holders' commit is
    # _sync_podium_holders' own), and the transaction ends at the rollback
    # after the last board (:1006) or, on an error no try takes, at the
    # session's close. In _shared_run, SET TRANSACTION READ ONLY (:95277) and
    # SET LOCAL statement_timeout = '30s' (:95278) are the first two
    # statements on the session opened at :95276: the first begins the
    # transaction and sets its own characteristic (the reading counts no form
    # and reads no name in it, the row of READING above), the second bounds
    # each statement of the work (:95279). The five works given to it
    # (_card_rarity, _card_stats_rows, _records_rows, _card_pickers_rows,
    # _card_leaders_rows) each send one SELECT and hold no commit and no
    # rollback, so the transaction, and both settings with it, ends at the
    # session's close, whether the work returns or raises. The session is
    # _shared_run's own, handed to the work alone and closed when its block
    # ends, and _shared_answer's five call sites (:15928, :16572, :16755,
    # :16802, :95307) get the work's value back, never the session: no caller
    # goes on in this transaction, and its READ ONLY refuses a write by a work
    # (an INSERT, UPDATE or DELETE on a table that is not temporary).
    # lock_timeout and
    # statement_timeout are literal names with pg_settings rows, already
    # measured, so `names` does not move; none of the four holds
    # synchronous_commit or a bind, so the two lists below do not move. The
    # count moves from 45 to 49 for these four and no other reason.
    # From 49 to 50: SET TRANSACTION ISOLATION LEVEL REPEATABLE READ in the
    # lease sweep of queue_cleanup_loop, the first statement on the session
    # opened for it; it sets its own transaction's characteristic, reads no
    # setting's name, and ends with that session's commit or its close.
    # From 50 to 51: main._NAMES_LIMITS, two set_config calls with is_local the literal true, literal names and literal
    # values, for the work a deletion leaves. In _names_read, _names_take and _deletion_names_pass it is the first
    # statement of a session of its own, which ends at its commit or its close. In _end_team_series_of_deleted it is
    # sent anew for each series, behind the commit or rollback of the one before, and the commit behind the loop ends
    # the last. Both names have pg_settings rows and are measured, so `names` does not move.
    # Judged, +2, from 51 to 53: main._podium_rows sets statement_timeout to 5 s for its one read and then puts back
    # the value it read before, both for the transaction alone (SET LOCAL; set_config with is_local the literal true).
    # It is called inside its caller's savepoint, so an error of the read takes the setting back with it. The name is
    # a literal and already measured, so `names` does not move.
    assert names == {"lock_timeout", "statement_timeout",
                     "idle_in_transaction_session_timeout", "synchronous_commit"}, names
    assert len(got) == 53, got
    assert [sql for _w, sql in got if "'statement_timeout', :st," in sql] == [
        "SELECT set_config('lock_timeout', :lt, true), "
        "set_config('statement_timeout', :st, true)"], got
    assert [sql for _w, sql in got if "synchronous_commit" in sql] == [
        "SELECT set_config('lock_timeout', '2s', true), "
        "set_config('statement_timeout', '10s', true), "
        "set_config('synchronous_commit', 'local', true)"], got
    for where, frag in fragments:
        toks = ro_covered.sql_tokens(frag)
        assert toks[0] == ("word", "set"), (where, frag)
        assert toks[1:] in ([("word", "null")], []) or toks[2] == ("punct", "="), (where, frag)


# ------------------------------------------------------- on the cluster itself

def _dsn():
    if not ADMIN_DSN:
        pytest.fail("CF_TEST_PG_DSN is unset: name an admin DSN on the local cluster; "
                    "this module never skips")
    return ADMIN_DSN


def _run(coro):
    return asyncio.run(coro)


async def _rows(conn, names):
    return [tuple(r) for r in await conn.fetch(NAMED_SQL, list(names))]


def test_r11_res_pg_settings_omits_a_session_placeholder():
    """The question the ruling asked, measured on the cluster the suite runs
    on (the VM's 16.9 answer is in NOTES-r11-res.md): a session-scope custom
    placeholder is not in pg_settings nor in pg_show_all_settings();
    current_setting reads it; after RESET ALL it reads '' (defined, at its
    reset value), and a never-defined name reads NULL. One transaction,
    rolled back."""
    async def go():
        conn = await asyncpg.connect(_dsn())
        try:
            tr = conn.transaction()
            await tr.start()
            try:
                never = await conn.fetchval(
                    "SELECT pg_catalog.current_setting('rf11res.never', true)")
                await conn.execute("SELECT pg_catalog.set_config('rf11res.x', '1', false)")
                shown = await conn.fetchval(
                    "SELECT count(*) FROM pg_catalog.pg_settings WHERE name LIKE 'rf11res.%'")
                shown_all = await conn.fetchval(
                    "SELECT count(*) FROM pg_catalog.pg_show_all_settings()"
                    " WHERE name LIKE 'rf11res.%'")
                value = await conn.fetchval(
                    "SELECT pg_catalog.current_setting('rf11res.x', true)")
                await conn.execute(ro_covered.RESET_SQL)
                after = await conn.fetchval(
                    "SELECT pg_catalog.current_setting('rf11res.x', true)")
                version = await conn.fetchval("SHOW server_version_num")
            finally:
                await tr.rollback()
            return never, shown, shown_all, value, after, version
        finally:
            await conn.close()
    never, shown, shown_all, value, after, version = _run(go())
    assert version.startswith("16"), version
    assert (never, shown, shown_all, value, after) == (None, 0, 0, "1", ""), (
        never, shown, shown_all, value, after)


def test_r11_res_local_set_config_in_an_ended_transaction_is_green():
    """The GREEN control: a transaction-local set_config inside a
    transaction that then ended. The text reading counts nothing, the
    placeholder reading finds the value while the transaction lives and
    nothing once it ended, and the reset proof is clean without a RESET."""
    texts = ["SELECT pg_catalog.set_config('rf11res.ended', 'v', true)"]

    async def go():
        conn = await asyncpg.connect(_dsn())
        try:
            async with conn.transaction():
                await conn.execute(texts[0])
                inside = await _rows(conn, ["rf11res.ended"])
            return inside, await _rows(conn, ["rf11res.ended"])
        finally:
            await conn.close()
    inside, after = _run(go())
    assert ro_covered.settings_forms(texts) == ((), ("rf11res.ended",))
    assert ro_covered.placeholder_residue(inside) == ("placeholder rf11res.ended=v",), inside
    assert ro_covered.placeholder_residue(after) == (), after
    assert ro_covered.not_reset(after) == (), after


def test_r11_res_session_set_config_survives_its_transaction_until_reset():
    """The counterpart: the same name set with is_local false survives the
    end of its transaction (session residue): the text reading counts it,
    the placeholder reading finds it, the reset proof names it; RESET ALL
    then returns it to its reset value and the proof is clean."""
    texts = ["SELECT pg_catalog.set_config('rf11res.kept', 'v', false)"]

    async def go():
        conn = await asyncpg.connect(_dsn())
        try:
            async with conn.transaction():
                await conn.execute(texts[0])
            kept = await _rows(conn, ["rf11res.kept"])
            await conn.execute(ro_covered.RESET_SQL)
            return kept, await _rows(conn, ["rf11res.kept"])
        finally:
            await conn.close()
    kept, reset = _run(go())
    assert ro_covered.settings_forms(texts) == (
        ("session set_config rf11res.kept",), ("rf11res.kept",))
    assert ro_covered.placeholder_residue(kept) == ("placeholder rf11res.kept=v",), kept
    assert ro_covered.not_reset(kept) == ("not reset rf11res.kept=v",), kept
    assert ro_covered.not_reset(reset) == (), reset
    assert ro_covered.placeholder_residue(reset) == (), reset


def test_r11_res_hidden_settings_are_read():
    """The settings array carries role, session_authorization and
    is_superuser, which had no pg_settings row on 16.9 (RF11 log
    r11-res-probe2-55432-20261106T090205Z.log), and the connection's
    identity, so a SET ROLE moves the residue reading."""
    async def go():
        conn = await asyncpg.connect(_dsn())
        try:
            tr = conn.transaction()
            await tr.start()
            try:
                sql = ro_covered.RESIDUE_SQL
                before = (await conn.fetchrow(sql))[0]
                me = await conn.fetchval("SELECT session_user")
                await conn.execute('SET ROLE "%s"' % me.replace('"', '""'))
                after = (await conn.fetchrow(sql))[0]
            finally:
                await tr.rollback()
            return list(before), list(after), me
        finally:
            await conn.close()
    before, after, me = _run(go())
    for name in ("role", "session_authorization", "is_superuser", "current_user",
                 "session_user"):
        assert any(x.startswith("hidden %s=" % name) for x in before), (name, before)
    assert "hidden role=none" in before and "hidden role=%s" % me in after, (before, after)
    assert set(ro_covered.residue_changes((tuple(before), 0, 0, 0, 0),
                                          (tuple(after), 0, 0, 0, 0))) == {
        "setting hidden role=%s" % me, "setting hidden role=none"}


def test_r11_res_server_setting_reset_by_reset_val_and_source():
    """Ruling FOUR-R11-A6 (2), the server-setting class: a session-scope SET
    of a setting with a pg_settings row reads source 'session' and is named
    by the reset check; after RESET ALL it reads setting = reset_val with a
    source other than 'session' and the check is clean. The token and a
    placeholder are classed by name."""
    async def go():
        conn = await asyncpg.connect(_dsn())
        try:
            await conn.execute("SET lock_timeout = '1234ms'")
            kept = await _rows(conn, ["lock_timeout"])
            await conn.execute(ro_covered.RESET_SQL)
            reset = await _rows(conn, ["lock_timeout"])
            # the source route alone: a session SET to the reset value itself
            await conn.execute("SET lock_timeout = %d" % int(reset[0][3]))
            same = await _rows(conn, ["lock_timeout"])
            await conn.execute(ro_covered.RESET_SQL)
            return kept, reset, same, await _rows(conn, ["lock_timeout"])
        finally:
            await conn.close()
    kept, reset, same, again = _run(go())
    assert kept[0][5] == "session", kept
    assert ro_covered.not_reset(kept) == ("not reset lock_timeout=1234 (session)",), kept
    assert ro_covered.not_reset(reset) == (), reset
    assert reset[0][2] == reset[0][3] and reset[0][5] != "session", reset
    assert same[0][2] == same[0][3] and same[0][5] == "session", same
    assert ro_covered.not_reset(same) == (
        "not reset lock_timeout=%s (session)" % same[0][2],), same
    assert ro_covered.not_reset(again) == (), again
    texts = ["SET lock_timeout = '1s'",
             "SELECT set_config('rf10.position', 'p', false)",
             "SELECT set_config('rf11res.p', 'v', true)"]
    scoped = ro_covered.settings_scoped(texts)
    assert scoped == (("lock_timeout", "session"), ("rf10.position", "session"),
                      ("rf11res.p", "local")), scoped
    assert ro_covered.setting_classes(scoped, kept) == (
        ("lock_timeout", "server", "session"), ("rf10.position", "token", "session"),
        ("rf11res.p", "placeholder", "local"))


def test_r11_res_temporary_function_moves_pg_proc_not_pg_class():
    """A temporary function adds a pg_proc row in the session's temporary
    schema and no pg_class row, and the residue reading's temporary-object
    count moves by it. One transaction, rolled back."""
    async def go():
        conn = await asyncpg.connect(_dsn())
        try:
            tr = conn.transaction()
            await tr.start()
            try:
                await conn.execute("CREATE TEMPORARY TABLE rf11res_t (i int)")
                count_sql = (
                    "SELECT (SELECT count(*) FROM pg_catalog.pg_class"
                    " WHERE relnamespace = pg_catalog.pg_my_temp_schema()),"
                    " (SELECT count(*) FROM pg_catalog.pg_proc"
                    " WHERE pronamespace = pg_catalog.pg_my_temp_schema())")
                before = tuple(await conn.fetchrow(count_sql))
                res_before = tuple(await conn.fetchrow(ro_covered.RESIDUE_SQL))[4]
                await conn.execute(
                    "CREATE FUNCTION pg_temp.rf11res_f() RETURNS int"
                    " LANGUAGE sql AS 'SELECT 1'")
                after = tuple(await conn.fetchrow(count_sql))
                res_after = tuple(await conn.fetchrow(ro_covered.RESIDUE_SQL))[4]
            finally:
                await tr.rollback()
            return before, after, res_before, res_after
        finally:
            await conn.close()
    before, after, res_before, res_after = _run(go())
    assert after[0] == before[0] and after[1] == before[1] + 1, (before, after)
    assert res_after == res_before + 1, (res_before, res_after)


def test_r11_res_proc_census_diff_routes(monkeypatch):
    """Each route of the census diff, on constructed PROC_CENSUS_SQL rows: a
    frozen function whose source changed is named 'md5', a new match 'new',
    a frozen one no longer matched 'gone', a compiled function not frozen
    'compiled new' and a frozen one absent 'compiled gone'; a source carrying
    the token's name is listed; the unchanged census is clean."""
    import hashlib
    src = "BEGIN PERFORM pg_catalog.set_config('a.b', 'v', true); END"
    rows = [
        ("public", "f", "", "f", "plpgsql", src, None, None),
        ("public", "g", "x integer", "f", "c", "g", None, "ext1"),
        ("s1", "t", "", "f", "sql", "SELECT current_setting('rf10.position')", None, None),
    ]
    md5 = hashlib.md5(src.encode("utf-8")).hexdigest()
    monkeypatch.setattr(ro_covered, "PROC_SIDES", {
        "public.f() f": (md5, "transaction", "literal true")})
    monkeypatch.setattr(ro_covered, "PROC_COMPILED", (("ext1", "public.g(x integer) f"),))
    matched, compiled, token = ro_covered.proc_census(rows, "s1")
    assert ro_covered.proc_census_diff(matched, compiled) == ()
    assert token == ("<case>.t() f",), token
    assert matched["public.f() f"][2] == ("set_config",), matched
    changed = [("public", "f", "", "f", "plpgsql", src + " ", None, None)] + rows[1:]
    matched, compiled, _t = ro_covered.proc_census(changed, "s1")
    assert ro_covered.proc_census_diff(matched, compiled) == ("md5 public.f() f",)
    extra = rows + [("public", "h", "", "p", "plpgsql", "BEGIN EXECUTE 'x'; END", None, None),
                    ("public", "k", "", "f", "internal", "k", None, None)]
    matched, compiled, _t = ro_covered.proc_census(extra, "s1")
    assert ro_covered.proc_census_diff(matched, compiled) == (
        "compiled new - public.k() f", "new public.h() p")
    matched, compiled, _t = ro_covered.proc_census(rows[2:], "s1")
    assert ro_covered.proc_census_diff(matched, compiled) == (
        "compiled gone ext1 public.g(x integer) f", "gone public.f() f")

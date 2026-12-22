"""Ask 14 (the player report form), landing 2's cold round on the server part:
the claims over the sources that its report-route rows required, with no
database.

Each claim runs the three ways of test_player_report_rules.py (whose helpers
it uses): against the tree (must pass), against an in-memory MUTATION of the
tree (must turn red on the claim's own assertion) and against an in-memory
CONTROL edit (must stay green).

  R9   rule 9's count, the filing's write and its clean-up read the filings
       table by reporter, against a time they are given and a fixed interval;
       the submit makes both writes after the reporter's identity lock and
       its second count, before its commit; account deletion deletes the
       deleted account's own filings by its own statement, under its lock.
  M2   that time is the database's clock, read by a statement of its own: in
       the submit once for the reading without locks, and once as the first
       statement under the reporter's identity lock, whose value goes to the
       count, the filing's stamp and the clean-up; in the games route once
       for its count.
  M7   the routes module's text names the writes of the submit and of the
       close in the order in which the code makes them.
  R13  the rules module's text names, for each check of the submit, the step
       in which the submit makes it: before the body is read, while it is
       read, after it is read, or in the write transaction.
  R14  every account id a log line of the routes module writes goes through
       _plr_log_id, which answers as the bot's _discord_tail (the form of
       record, fence round 1 M1) on every case of a fixed list.

What the routes DO on a database is test_player_report_l2fix_pg.py's.
"""

import ast
import re

from test_player_report_rules import (FILES, _check, _code, _control, _fn_node, _main_fn, _order, _replace,
                                      _statements)


# -- R13: the step in which each check refuses ----------------------------------------

STEP_NAMES = ("before the body is read", "while the body is read", "after the body is read",
              "in the write transaction")
_STEP_LINE = re.compile(r"^  (%s)  +(\S.*)$" % "|".join(re.escape(n) for n in STEP_NAMES))
# Each check of the submit: the words the rules module's docstring names it by,
# and the call the submit's own statements make for it. Eight checks.
STEP_CHECKS = (
    ("the standby", r"\b503 read_replica\b", "main.IS_REPLICA"),
    ("rules 1 and 2, rule 3 over the declared length", r"\bpre_body_refusal\b", "await _player_gate("),
    ("rule 3 over the bytes read", r"\bsize_refusal\b", "await _read_body(request)"),
    ("rule 4", r"\bparse_submit\b", "_plr.parse_submit("),
    ("rules 5 to 9", r"\bdecide_submit\b", "_plr.decide_submit("),
    ("the identity locks", r"\bthe identity locks\b", "main._identity_lock_many("),
    ("rule 1 again", r"\brule 1 again\b", "main._strict_steam_session_ok("),
    ("rule 8's constraint", r"\b409 already_reported\b", "_plr.ALREADY_REPORTED"),
)


def _text_steps(rules_text):
    """The docstring's WHEN EACH CHECK REFUSES block: [(step name, its text)], in order."""
    lines = ast.get_docstring(ast.parse(rules_text), clean=False).split("\n")
    at = [i for i, line in enumerate(lines) if line.startswith("WHEN EACH CHECK REFUSES.")]
    assert len(at) == 1, "the docstring does not say in which step each check refuses"
    steps = []
    for line in lines[at[0] + 1:]:
        m = _STEP_LINE.match(line)
        if m:
            steps.append([m.group(1), m.group(2)])
        elif steps and line.strip() and line.startswith(" " * 20):
            steps[-1][1] += " " + line.strip()
        elif steps:
            break
    return [(name, " ".join(text.split())) for name, text in steps]


def _code_steps(routes_text):
    """{check: the steps in which the submit's statements make it}. The steps are
    cut where the code itself cuts them: the body's read, then the log's
    preparation. Rule 3 over the bytes is decided inside _read_body's loop over
    the stream, so the read's own call is step 1."""
    sub = _code(routes_text, "submit_player_report")
    read, prep = sub.find("await _read_body(request)"), sub.find("await _prepared_log(")
    assert -1 < read < prep, "the submit does not read the body before it prepares the log"
    body = _code(routes_text, "_read_body")
    loop = body.find("async for chunk in request.stream():")
    assert -1 < loop < body.find("_plr.size_refusal("), "rule 3 over the bytes is not decided while they are read"
    assert "_plr.pre_body_refusal(" in _code(routes_text, "_player_gate"), "the gate does not decide rules 1 to 3"

    def step(i):
        return 1 if i == read else (0 if i < read else (2 if i < prep else 3))
    out = {}
    for name, _, call in STEP_CHECKS:
        found, i = set(), sub.find(call)
        while i != -1:
            found.add(step(i))
            i = sub.find(call, i + 1)
        out[name] = found
    return out


def _r13_steps(src):
    """The text names each check in exactly the steps in which the code makes it."""
    text = _text_steps(src["RULES"])
    assert [name for name, _ in text] == list(STEP_NAMES), [name for name, _ in text]
    done = _code_steps(src["ROUTES"])
    assert len(done) == 8
    for name, words, _ in STEP_CHECKS:
        said = {i for i, (_, t) in enumerate(text) if re.search(words, t)}
        assert done[name], "the submit no longer makes the check: %s" % name
        assert said == done[name], "%s: the text says step %s, the code makes it in step %s" % (
            name, sorted(said), sorted(done[name]))
    # The two readings of rules 5 to 9, one on each side of the compression.
    assert done["rules 5 to 9"] == {2, 3}, done["rules 5 to 9"]


def test_r13_the_text_names_the_step_in_which_each_check_refuses_as_the_submit_runs_it():
    _check(_r13_steps,
           lambda s: _replace(s, "RULES", "(pre_body_refusal)", "(pre_body_refusal, size_refusal)"),
           _control("RULES", "def pre_body_refusal("))


def test_r13_a_check_the_text_names_and_the_submit_no_longer_makes_is_red():
    _check(_r13_steps,
           lambda s: _replace(s, "ROUTES", "    await main._identity_lock_many(db, [steam_id, sub.reported_steam_id])\n", ""),
           _control("ROUTES", "async def _read_body("))


# -- R14: an account id in a log line of the routes ------------------------------------

# The cases, and the answers written out: none, empty, a falsy number, ids
# shorter than, as long as and longer than four digits, a Steam id (the
# synthetic block of discord_collection_harness, steam_of(4321)) and a
# Discord id (test_discord_tavail_log_privacy.py's), as text and as numbers.
TAIL_CASES = (None, "", 0, "7", "123", "1234", "12345", "76561193400004321", 76561193400004321,
              "912345678901234567", 912345678901234567, "1234567890123456789")
TAIL_WANT = ("?", "?", "?", "...7", "...123", "...1234", "...2345", "...4321", "...4321",
             "...4567", "...4567", "...6789")
# A formatted value of a log line that names an account.
_ACCOUNT_WORDS = re.compile(r"steam|reporter|reported|admin|player|pid|closer|actor|subject", re.I)
_BOT = {}


def _api_tail(src):
    """player_reports._plr_log_id as `src` has it, lifted alone from the module's text."""
    ns = {}
    exec(compile(ast.Module(body=[_fn_node(src["ROUTES"], "_plr_log_id")], type_ignores=[]),
                 FILES["ROUTES"], "exec"), ns)
    return ns["_plr_log_id"]


def _bot_tail():
    """The bot's _discord_tail (backend/discord_bot.py, fence round 1 M1), the
    form of record, lifted as test_discord_tavail_log_privacy.py lifts it."""
    if not _BOT:
        import discord_collection_harness as H
        _BOT["tail"] = H.BotRig(None, funcs={"_discord_tail"}, assigns=()).ns["_discord_tail"]
    return _BOT["tail"]


def _logged_values(routes_text):
    """Every value a print() of the routes module formats into its line, as code."""
    out = []
    for call in ast.walk(ast.parse(routes_text)):
        if isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == "print":
            out += [ast.unparse(v.value) for v in ast.walk(call) if isinstance(v, ast.FormattedValue)]
    return out


def _r14_tail(src):
    """R14: the helper answers as the bot's on every case, and the one log
    line of the routes that writes an account id (the admin's, on the log
    download) writes it through the helper."""
    mine, bot = _api_tail(src), _bot_tail()
    assert len(TAIL_CASES) == len(TAIL_WANT) == 12
    assert tuple(bot(v) for v in TAIL_CASES) == TAIL_WANT, "the bot's form of record moved"
    got = tuple(mine(v) for v in TAIL_CASES)
    assert got == TAIL_WANT, got
    named = [v for v in _logged_values(src["ROUTES"]) if _ACCOUNT_WORDS.search(v)]
    assert named == ["_plr_log_id(admin_steam_id)"], named


def test_r14_the_log_download_line_writes_the_admins_id_through_the_helper():
    _check(_r14_tail,
           lambda s: _replace(s, "ROUTES", "downloaded by {_plr_log_id(admin_steam_id)}", "downloaded by {admin_steam_id}"),
           _control("ROUTES", "def _report_id("))


def test_r14_a_helper_that_leaves_the_bots_form_is_red():
    _check(_r14_tail,
           lambda s: _replace(s, "ROUTES", '    return ("..." + s[-4:]) if s else "?"\n',
                              '    return ("..." + s[-6:]) if s else "?"\n'),
           _control("ROUTES", "def _report_id("))


# -- R9: the day's count is kept by reporter and time -----------------------------------

R9_STATEMENTS = {
    "RECENT_SQL": "SELECT COUNT(*) FROM player_report_filings WHERE reporter_id = :rp"
                  " AND filed_at > CAST(:at AS timestamptz) - INTERVAL '24 hours'",
    "INSERT_FILING_SQL": "INSERT INTO player_report_filings (reporter_id, filed_at)"
                         " VALUES (:rp, CAST(:at AS timestamptz))",
    "PRUNE_FILINGS_SQL": "DELETE FROM player_report_filings WHERE reporter_id = :rp"
                         " AND filed_at < CAST(:at AS timestamptz) - INTERVAL '48 hours'",
}
DELETE_FILINGS = 'await db.execute(text("DELETE FROM player_report_filings WHERE reporter_id = :pid"), {"pid": pid})'


def _r9_count(src):
    stmts = _statements(src)
    for name, want in sorted(R9_STATEMENTS.items()):
        assert " ".join(stmts[name].split()) == want, (name, stmts[name])
    _order(_code(src["ROUTES"], "submit_player_report"),
           "main._identity_lock_many(", "_facts(", "_plr.decide_submit(", "_plr_sql(INSERT_SQL)",
           "_plr_sql(INSERT_FILING_SQL)", "_plr_sql(PRUNE_FILINGS_SQL)", "db.commit()")
    _order(_main_fn(src["MAIN"], "delete_player_data"), "pg_advisory_xact_lock(hashtext(:sid))", DELETE_FILINGS)


def test_r9_the_count_and_the_clean_up_read_the_time_they_are_given_against_a_fixed_interval():
    _check(_r9_count,
           lambda s: _replace(s, "ROUTES", "filed_at < CAST(:at AS timestamptz) - INTERVAL '48 hours'",
                              "filed_at < CAST(:at AS timestamptz) - CAST(:span AS interval)"),
           _control("ROUTES", "def _report_id("))


def test_r9_a_filing_written_before_the_reporters_lock_is_red():
    filing = '    await db.execute(_plr_sql(INSERT_FILING_SQL), {"rp": reporter_id, "at": at})\n'
    lock = "    await main._identity_lock_many(db, [steam_id, sub.reported_steam_id])\n"
    _check(_r9_count,
           lambda s: _replace(_replace(s, "ROUTES", filing, ""), "ROUTES", lock, filing + lock),
           _control("ROUTES", "def _report_id("))


def test_r9_an_account_deletion_without_its_filings_statement_is_red():
    _check(_r9_count,
           lambda s: _replace(s, "MAIN", "    " + DELETE_FILINGS + "\n", ""),
           _control("MAIN", "import match_hold as _match_hold"))


# -- M2: one reading of the clock for the count, the stamp and the clean-up ---------------

CLOCK_READ = "at = await _plr_clock(db)"


def _m2_clock(src):
    """The submit reads the clock twice, and the reading its filing is judged
    by is the first statement under the reporter's identity lock: the count,
    the filing's stamp and the clean-up are given that one value."""
    stmts = _statements(src)
    assert stmts.get("CLOCK_SQL") == "SELECT clock_timestamp()", stmts.get("CLOCK_SQL")
    assert _code(src["ROUTES"], "_plr_clock") == "return (await db.execute(_plr_sql(CLOCK_SQL))).scalar()"
    # No statement of the filings reads a clock of its own.
    for name, sql in sorted(stmts.items()):
        if "player_report_filings" in sql:
            assert not re.search(r"\b(?:now|\w+_timestamp)\s*\(|\bCURRENT_|\bLOCALTIME", sql, re.I), (name, sql)
    sub = _code(src["ROUTES"], "submit_player_report").split("\n")
    [lock] = [i for i, line in enumerate(sub) if line.startswith("await main._identity_lock_many(")]
    reads = [i for i, line in enumerate(sub) if "_plr_clock(" in line]
    assert len(reads) == 2 and reads[0] < lock and reads[1] == lock + 1, (reads, lock)
    assert [sub[i] for i in reads] == [CLOCK_READ] * 2
    assert not [line for line in sub[lock + 2:] if re.match(r"at\b", line)], "the time is set again after the lock"
    _order("\n".join(sub[:lock]), CLOCK_READ, "await _facts(db, steam_id, sub, at)")
    _order("\n".join(sub[lock:]), CLOCK_READ, "await _facts(db, steam_id, sub, at)",
           "_plr_sql(INSERT_FILING_SQL), {'rp': reporter_id, 'at': at}",
           "_plr_sql(PRUNE_FILINGS_SQL), {'rp': reporter_id, 'at': at}", "db.commit()")
    assert "_plr_sql(RECENT_SQL), {'rp': reporter_id, 'at': at}" in _code(src["ROUTES"], "_facts")
    assert "_plr_sql(RECENT_SQL), {'rp': reporter_id, 'at': await _plr_clock(db)}" in _code(
        src["ROUTES"], "my_reportable_games")


def test_m2_the_count_the_stamp_and_the_clean_up_take_one_reading_made_under_the_lock():
    read = "    at = await _plr_clock(db)"
    lock = "    await main._identity_lock_many(db, [steam_id, sub.reported_steam_id])\n"

    def before_the_lock(s):
        head, tail = s["ROUTES"].split(lock)
        line = next(x for x in tail.split("\n") if x.startswith(read))
        return dict(s, ROUTES=head + line + "\n" + lock + tail.replace(line + "\n", "", 1))
    _check(_m2_clock, before_the_lock, _control("ROUTES", "def _report_id("))


def test_m2_a_statement_of_the_filings_with_a_clock_of_its_own_is_red():
    _check(_m2_clock,
           lambda s: _replace(s, "ROUTES", "VALUES (:rp, CAST(:at AS timestamptz))", "VALUES (:rp, now())"),
           _control("ROUTES", "def _report_id("))


# -- M7: the order in which the text gives the writes -------------------------------------

# Each write of the two POST routes: the words the routes module's docstring
# names it by, and the statement or call that makes it.
SUBMIT_WRITES = (
    (r"\b(?:the|one) report(?: row)?\b", "_plr_sql(INSERT_SQL)"),
    (r"\bits filing\b", "_plr_sql(INSERT_FILING_SQL)"),
    (r"\bthe clean-up\b", "_plr_sql(PRUNE_FILINGS_SQL)"),
    (r"\b(?:its log|one log row)\b", "_plr_sql(INSERT_LOG_SQL)"),
    (r"\bthe retention DELETE\b", "_plr_sql(RETENTION_SQL)"),
)
CLOSE_WRITES = (
    (r"\bone UPDATE\b", "_plr_sql(CLOSE_SQL)"),
    (r"\bone moderator-log record\b", "_plr_modlog_close("),
    (r"\bthe retention DELETE\b", "_plr_sql(RETENTION_SQL)"),
)
# Each passage of that docstring that lists writes: where it starts and ends,
# the route it is about and that route's writes.
WRITE_PASSAGES = (
    ("the submit (", ")", "submit_player_report", SUBMIT_WRITES),
    ("the close (", ")", "admin_close_player_report", CLOSE_WRITES),
    ("Then, in one transaction:", ".", "submit_player_report", SUBMIT_WRITES),
)


def _m7_order(src):
    """Each passage names each write of its route once, in the order of the code."""
    doc = " ".join(ast.get_docstring(ast.parse(src["ROUTES"]), clean=False).split())
    for start, end, route, table in WRITE_PASSAGES:
        assert doc.count(start) == 1, (start, doc.count(start))
        at = doc.index(start) + len(start)
        passage, code = doc[at:doc.index(end, at)], _code(src["ROUTES"], route)
        said, made = {}, {}
        for words, call in table:
            found = [m.start() for m in re.finditer(words, passage)]
            assert len(found) == 1 and code.count(call) == 1, (words, found, call, code.count(call))
            said[call], made[call] = found[0], code.index(call)
        assert sorted(said, key=said.get) == sorted(made, key=made.get), "%r: the text gives %s, the code makes %s" % (
            start, sorted(said, key=said.get), sorted(made, key=made.get))


def test_m7_the_text_gives_the_writes_in_the_order_the_code_makes_them():
    _check(_m7_order,
           lambda s: _replace(s, "ROUTES", "its filing, the\nclean-up of its reporter's old filings, at most one log row,",
                              "its filing, at most one\nlog row, the clean-up of its reporter's old filings,"),
           _control("ROUTES", "def _report_id("))


def test_m7_a_write_the_code_moves_away_from_the_text_is_red():
    prune = '    await db.execute(_plr_sql(PRUNE_FILINGS_SQL), {"rp": reporter_id, "at": at})\n'
    retention = "    await db.execute(_plr_sql(RETENTION_SQL))\n    await db.commit()\n    return {\"ok\": True, \"log_stored\""
    _check(_m7_order,
           lambda s: _replace(_replace(s, "ROUTES", prune, ""), "ROUTES", retention, prune + retention),
           _control("ROUTES", "def _report_id("))

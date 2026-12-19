"""Ask 14 (the player report form), landing 2's cold round on the server part:
the claims over the sources that its report-route rows required, with no
database.

Each claim runs the three ways of test_player_report_rules.py (whose helpers
it uses): against the tree (must pass), against an in-memory MUTATION of the
tree (must turn red on the claim's own assertion) and against an in-memory
CONTROL edit (must stay green).

  R9   rule 9's count, the filing's write and its clean-up read the filings
       table by reporter, against the database's clock and a fixed interval;
       the submit makes both writes after the reporter's identity lock and
       its second count, before its commit; account deletion deletes the
       deleted account's own filings by its own statement, under its lock.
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
                  " AND filed_at > now() - INTERVAL '24 hours'",
    "INSERT_FILING_SQL": "INSERT INTO player_report_filings (reporter_id, filed_at) VALUES (:rp, now())",
    "PRUNE_FILINGS_SQL": "DELETE FROM player_report_filings WHERE reporter_id = :rp"
                         " AND filed_at < now() - INTERVAL '48 hours'",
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


def test_r9_the_count_and_the_clean_up_read_the_database_clock_against_a_fixed_interval():
    _check(_r9_count,
           lambda s: _replace(s, "ROUTES", "now() - INTERVAL '48 hours'", "now() - CAST(:span AS interval)"),
           _control("ROUTES", "def _report_id("))


def test_r9_a_filing_written_before_the_reporters_lock_is_red():
    filing = '    await db.execute(_plr_sql(INSERT_FILING_SQL), {"rp": reporter_id})\n'
    lock = "    await main._identity_lock_many(db, [steam_id, sub.reported_steam_id])\n"
    _check(_r9_count,
           lambda s: _replace(_replace(s, "ROUTES", filing, ""), "ROUTES", lock, filing + lock),
           _control("ROUTES", "def _report_id("))


def test_r9_an_account_deletion_without_its_filings_statement_is_red():
    _check(_r9_count,
           lambda s: _replace(s, "MAIN", "    " + DELETE_FILINGS + "\n", ""),
           _control("MAIN", "import match_hold as _match_hold"))

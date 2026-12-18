"""Ask 14 (the player report form), landing 2's cold round on the server part:
the claims over the sources that its report-route rows required, with no
database.

Each claim runs the three ways of test_player_report_rules.py (whose helpers
it uses): against the tree (must pass), against an in-memory MUTATION of the
tree (must turn red on the claim's own assertion) and against an in-memory
CONTROL edit (must stay green).

  R13  the rules module's text names, for each check of the submit, the step
       in which the submit makes it: before the body is read, while it is
       read, after it is read, or in the write transaction.

What the routes DO on a database is test_player_report_l2fix_pg.py's.
"""

import ast
import re

from test_player_report_rules import _check, _code, _control, _replace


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

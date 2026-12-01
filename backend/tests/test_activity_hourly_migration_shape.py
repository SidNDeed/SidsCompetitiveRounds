"""The shape of the activity_hourly migration and of its rollback (learning #1072; the integrator's ruling of
2026-11-25T00:07:48Z, RULES-S2E Q4 (b)).

Each file is BEGIN; then the four SET LOCAL lines right after it (lock_timeout 5 s, idle_in_transaction_session_timeout
5 s, statement_timeout 25 s, synchronous_commit = local); then ONE statement (in the migration one DO block, in the
rollback the one DROP); then COMMIT. Each file's comment states the sum of the statement and idle budgets, the hold
bound before COMMIT (25 s + 5 s = 30 s, read from the file's own lines), and the COMMIT sentence: PostgreSQL disables
the statement timer before it commits, and synchronous_commit = local keeps the COMMIT from waiting for a standby.

Both files are found by the table's NAME, not by their number, so a renumbering at a merge keeps them held. Every line
of the shape has a mutant below, and each mutant turns the check red.
"""
import os
import re

import pytest

SQL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sql")
TABLE = "activity_hourly"
BOUNDS = ("SET LOCAL lock_timeout = '5s';",
          "SET LOCAL idle_in_transaction_session_timeout = '5s';",
          "SET LOCAL statement_timeout = '25s';",
          "SET LOCAL synchronous_commit = local;")
HOLD_S = 30
COMMIT_SENTENCE = ("PostgreSQL disables the statement timer before it commits",
                   "never waits for a standby's confirmation")
SETTINGS = re.compile(r"(?i)\b(lock_timeout|idle_in_transaction_session_timeout|statement_timeout|synchronous_commit)\b")


def _found():
    names = sorted(os.listdir(SQL))
    forward = [n for n in names if re.fullmatch(r"(\d+)_%s\.sql" % TABLE, n)]
    rollback = [n for n in names if re.fullmatch(r"rollback_(\d+)_%s\.sql" % TABLE, n)]
    return forward, rollback


def _read(name):
    with open(os.path.join(SQL, name), encoding="utf-8") as fh:
        return fh.read()


def _files():
    forward, rollback = _found()
    return [(n, "migration") for n in forward] + [(n, "rollback") for n in rollback]


def _problems(text, kind):
    """Every way TEXT misses the shape, [] when it holds. kind: "migration" (one DO block) or "rollback" (the one
    DROP)."""
    out = []
    lines = text.splitlines()
    body = [ln.strip() for ln in lines if ln.strip() and not ln.lstrip().startswith("--")]
    comment = " ".join(ln.lstrip()[2:].strip() for ln in lines if ln.lstrip().startswith("--"))
    if not body:
        return ["no statement at all"]
    if body[0] != "BEGIN;":
        out.append("the first statement is %r, not BEGIN;" % body[0][:60])
    if body[-1] != "COMMIT;":
        out.append("the last statement is %r, not COMMIT;" % body[-1][:60])
    if body.count("BEGIN;") != 1 or body.count("COMMIT;") != 1:
        out.append("BEGIN; %d times and COMMIT; %d times" % (body.count("BEGIN;"), body.count("COMMIT;")))
    n = 1 + len(BOUNDS)
    if tuple(body[1:n]) != BOUNDS:
        out.append("the lines right after BEGIN are %r" % (body[1:n],))
    secs = {}
    for ln in body[1:n]:
        m = re.match(r"SET LOCAL (\w+) = '(\d+)s';$", ln)
        if m:
            secs[m.group(1)] = int(m.group(2))
    st, idle = secs.get("statement_timeout"), secs.get("idle_in_transaction_session_timeout")
    if st is None or idle is None or st + idle != HOLD_S:
        out.append("statement %s s + idle %s s is not the %d s hold bound" % (st, idle, HOLD_S))
    elif "statement %d s + idle %d s = %d s" % (st, idle, st + idle) not in comment:
        out.append("the comment does not state the sum, statement %d s + idle %d s = %d s" % (st, idle, st + idle))
    if body.count("SET LOCAL synchronous_commit = local;") != 1:
        out.append("synchronous_commit = local is not set exactly once")
    later = [ln for ln in body[n:] if SETTINGS.search(ln)]
    if later:
        out.append("a line after the four names a bound: %r" % (later[:2],))
    inside = body[n:-1]
    if kind == "migration":
        tag = re.match(r"DO (\$\w*\$)$", inside[0]) if inside else None
        if not tag:
            out.append("the one statement is not a DO block: %r" % (inside[:1],))
        else:
            if inside[-1] != "END %s;" % tag.group(1):
                out.append("the DO block is not the whole work: the last line is %r" % inside[-1][:60])
            if "\n".join(inside).count(tag.group(1)) != 2:
                out.append("the DO block's tag appears inside its body")
            if len([ln for ln in inside if ln.startswith("DO $")]) != 1:
                out.append("more than one DO block")
    elif inside != ["DROP TABLE IF EXISTS %s;" % TABLE]:
        out.append("the work is not the one DROP: %r" % (inside[:3],))
    for s in COMMIT_SENTENCE:
        if s not in comment:
            out.append("the comment lacks the COMMIT sentence's %r" % s)
    return out


def _drop_line(text, pred):
    lines = text.splitlines(keepends=True)
    for i, ln in enumerate(lines):
        if pred(ln.strip()):
            return "".join(lines[:i] + lines[i + 1:])
    raise AssertionError("no line to take out")


def _swap_lines(text, a, b):
    lines = text.splitlines(keepends=True)
    i = next(k for k, ln in enumerate(lines) if ln.strip() == a)
    j = next(k for k, ln in enumerate(lines) if ln.strip() == b)
    lines[i], lines[j] = lines[j], lines[i]
    return "".join(lines)


def _sub(text, old, new):
    assert old in text, old
    return text.replace(old, new, 1)


def _mutants(text, kind):
    """(name, text) for every line of the shape: each line taken out, each bound's value changed, two bounds swapped,
    a second statement, and the sum and the COMMIT sentence taken out of the comment."""
    out = [("no BEGIN", _drop_line(text, lambda s: s == "BEGIN;")),
           ("no COMMIT", _drop_line(text, lambda s: s == "COMMIT;"))]
    for b in BOUNDS:
        out.append(("no line " + b, _drop_line(text, lambda s, b=b: s == b)))
    out += [
        ("lock_timeout 6s", _sub(text, "lock_timeout = '5s';", "lock_timeout = '6s';")),
        ("idle 6s", _sub(text, "idle_in_transaction_session_timeout = '5s';",
                         "idle_in_transaction_session_timeout = '6s';")),
        ("statement_timeout 26s", _sub(text, "statement_timeout = '25s';", "statement_timeout = '26s';")),
        ("synchronous_commit on", _sub(text, "synchronous_commit = local;", "synchronous_commit = on;")),
        ("lock and idle swapped", _swap_lines(text, BOUNDS[0], BOUNDS[1])),
        ("a second statement", _sub(text, "\nCOMMIT;", "\nSELECT 1;\nCOMMIT;")),
        ("a bound set again later", _sub(text, "\nCOMMIT;", "\nSET LOCAL statement_timeout = '25s';\nCOMMIT;")),
        ("no sum in the comment", _sub(text, "statement 25 s + idle 5 s = 30 s", "statement 25 s + idle 5 s")),
        ("no timer sentence", _sub(text, COMMIT_SENTENCE[0], "PostgreSQL commits")),
        ("no standby sentence", _sub(text, "standby's confirmation", "standby")),
    ]
    if kind == "migration":
        out += [("no DO line", _drop_line(text, lambda s: s.startswith("DO $"))),
                ("no END line", _drop_line(text, lambda s: s.startswith("END $")))]
    else:
        out.append(("no DROP", _drop_line(text, lambda s: s.startswith("DROP TABLE"))))
    return out


def test_the_migration_and_its_rollback_are_found_by_the_table_name():
    forward, rollback = _found()
    assert len(forward) == 1 and len(rollback) == 1, (forward, rollback)
    assert forward[0].split("_", 1)[0] == rollback[0].split("_", 2)[1], (forward, rollback)


@pytest.mark.parametrize("name,kind", _files())
def test_the_file_holds_the_lesson_1072_shape(name, kind):
    assert _problems(_read(name), kind) == []


@pytest.mark.parametrize("name,kind,mutant", [
    (n, k, m) for n, k in _files() for m, _t in _mutants(_read(n), k)])
def test_a_mutant_of_each_line_turns_the_check_red(name, kind, mutant):
    text = dict(_mutants(_read(name), kind))[mutant]
    problems = _problems(text, kind)
    print("RED", name, mutant, problems)
    assert problems

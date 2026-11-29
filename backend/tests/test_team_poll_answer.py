"""TEAM-POLL-ANSWER-1: the 2v2 queue poll builds its matched answer inside
the matching's transaction.

team_queue_poll forms a 2v2 match in one transaction: the series row, the
four queue rows set to matched, the four leases, then `await db.commit()`.
Its matched answer names the caller's team and the three other members. The
required behaviour: on the path that forms a match, the answer is built from
rows read INSIDE that transaction, and no statement runs on the session
between the commit and the return. Reads made after the commit see what
another transaction left: when the caller's queue row is removed in that
span the route answers 500 although the match is stored, and the members it
names are another transaction's rows, not the ones this transaction wrote.

Read from main.py's syntax tree; nothing is imported from the application.
The path is the function's top-level statements after its lease gate (the
`if (await _lease_acquire_many(...)) is False:` that raises 503) to its last
statement, the `return TeamQueuePollResponse(status="matched", ...)`:

  (a) a BOUND: the await-like nodes on the path (await, async for, async
      with, an async comprehension), at any depth, are exactly three, in
      source order: the `await db.execute(text(... FROM team_queue ...))`
      that is the value of a top-level assignment, a second one of the same
      form, and the top-level `await db.commit()`. Any other await-like node
      on the path is refused wherever it stands: a transaction end inside an
      `if`, a `try` or a `with`, a rollback, an awaited helper, anything
      after the commit.
  (b) keeps its own sentence (it is implied by (a) and kept as the narrower
      message): the statements on the path that read team_queue through
      db.execute are exactly two, and both stand before the one top-level
      `await db.commit()`.

A shape the check does not read is refused, never skipped. TPA_MAIN_SRC, when
set, names the file to read instead of backend/api/main.py: the control and
the mutant run this file against copies.
"""
import ast
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
MAIN = os.environ.get("TPA_MAIN_SRC") or os.path.join(HERE, "..", "api", "main.py")
FUNCTION = "team_queue_poll"
_FROM_TEAM_QUEUE = re.compile(r"\bFROM\s+team_queue\b")
_WANT = ["read", "read", "commit"]


def _is_db_call(node, attr):
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == attr and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "db")


def _is_commit(stmt):
    return (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Await)
            and _is_db_call(stmt.value.value, "commit")
            and not stmt.value.value.args and not stmt.value.value.keywords)


def _is_lease_gate(stmt):
    if not isinstance(stmt, ast.If):
        return False
    calls = [n for n in ast.walk(stmt.test) if isinstance(n, ast.Call)
             and isinstance(n.func, ast.Name) and n.func.id == "_lease_acquire_many"]
    raises = [n for n in stmt.body if isinstance(n, ast.Raise)]
    return bool(calls) and bool(raises)


def _is_team_queue_execute(node):
    """True for db.execute(text("... FROM team_queue ..."), ...)."""
    if not (_is_db_call(node, "execute") and node.args):
        return False
    sql = node.args[0]
    return (isinstance(sql, ast.Call) and isinstance(sql.func, ast.Name)
            and sql.func.id == "text" and bool(sql.args)
            and isinstance(sql.args[0], ast.Constant)
            and isinstance(sql.args[0].value, str)
            and bool(_FROM_TEAM_QUEUE.search(sql.args[0].value)))


def _reads_team_queue(stmt):
    return any(_is_team_queue_execute(n) for n in ast.walk(stmt))


def _await_like(stmt):
    """(line, col, node) of every await-like node under `stmt`."""
    out = []
    for n in ast.walk(stmt):
        if isinstance(n, (ast.Await, ast.AsyncFor, ast.AsyncWith)):
            out.append((n.lineno, n.col_offset, n))
        elif isinstance(n, ast.comprehension) and n.is_async:
            out.append((getattr(n.iter, "lineno", 0), getattr(n.iter, "col_offset", 0), n))
    return out


def _kind(node, stmt):
    """'read' / 'commit' for the two admitted forms, else 'other'."""
    if (isinstance(node, ast.Await) and isinstance(stmt, ast.Assign)
            and stmt.value is node and _is_team_queue_execute(node.value)):
        return "read"
    if isinstance(node, ast.Await) and _is_commit(stmt) and stmt.value is node:
        return "commit"
    return "other"


def _is_matched_return(stmt):
    if not (isinstance(stmt, ast.Return) and isinstance(stmt.value, ast.Call)
            and isinstance(stmt.value.func, ast.Name)
            and stmt.value.func.id == "TeamQueuePollResponse"):
        return False
    return any(k.arg == "status" and isinstance(k.value, ast.Constant)
               and k.value.value == "matched" for k in stmt.value.keywords)


def violations(src, name=FUNCTION):
    """{'shape': [...], 'a': [...], 'b': [...]} for the matched path of `name`
    in the module text `src`; every list empty when the path holds."""
    out = {"shape": [], "a": [], "b": []}
    fns = [n for n in ast.parse(src).body
           if isinstance(n, ast.AsyncFunctionDef) and n.name == name]
    if len(fns) != 1:
        out["shape"].append(f"{len(fns)} top-level async defs named {name}")
        return out
    body = fns[0].body
    if not _is_matched_return(body[-1]):
        out["shape"].append(f"the last statement (line {body[-1].lineno}) is not "
                            "return TeamQueuePollResponse(status='matched', ...)")
        return out
    gates = [i for i, st in enumerate(body) if _is_lease_gate(st)]
    if len(gates) != 1:
        out["shape"].append(f"{len(gates)} top-level lease gates "
                            "(if ... _lease_acquire_many ...: raise)")
        return out
    path = list(range(gates[0] + 1, len(body)))

    # (a) the bound over every await-like node on the path
    seen = sorted(((ln, col, _kind(n, body[i]))
                   for i in path for ln, col, n in _await_like(body[i])),
                  key=lambda t: (t[0], t[1]))
    kinds = [k for _ln, _col, k in seen]
    if kinds != _WANT:
        out["a"].append(f"the await-like nodes after the lease gate (line "
                        f"{body[gates[0]].lineno}) are {[(k, ln) for ln, _c, k in seen]}; "
                        "wanted exactly: read, read, commit")
        for ln, _col, k in seen:
            if k == "other":
                out["a"].append(f"an await-like node at line {ln} that is neither an "
                                "answer read nor the matching's commit")

    # (b) the two reads stand before the one top-level commit
    commits = [i for i in path if _is_commit(body[i])]
    reads = [i for i in path if _reads_team_queue(body[i])]
    if len(reads) != 2:
        out["b"].append(f"{len(reads)} statements read team_queue between the lease gate "
                        f"and the matched return (lines {[body[i].lineno for i in reads]}); "
                        "the answer's two reads are wanted there")
    if len(commits) != 1:
        out["b"].append(f"{len(commits)} top-level `await db.commit()` statements on the "
                        "path; the reads are judged against exactly one")
    else:
        for i in reads:
            if i > commits[0]:
                out["b"].append(f"the team_queue read at line {body[i].lineno} stands after "
                                f"the commit at line {body[commits[0]].lineno}")
    return out


def _main_violations():
    with open(MAIN, encoding="utf-8") as fh:
        return violations(fh.read())


def test_a_the_path_awaits_exactly_the_two_reads_then_the_commit():
    v = _main_violations()
    assert v["shape"] == [], v["shape"]
    assert v["a"] == [], ("(a) the matched path of team_queue_poll awaits something "
                          "other than its two answer reads then its commit", MAIN, v["a"])


def test_b_the_two_answer_reads_stand_after_the_lease_gate_and_before_the_commit():
    v = _main_violations()
    assert v["shape"] == [], v["shape"]
    assert v["b"] == [], ("(b) the matched answer of team_queue_poll reads team_queue "
                          "outside the matching's transaction", MAIN, v["b"])


# -- planted controls: the check refuses each defect shape on its own text --

_HEAD = [
    "async def team_queue_poll(db):",
    "    await db.execute(text('UPDATE team_queue SET status = 1'))",
    "    if (await _lease_acquire_many(db, ids, 'team', sid, 900)) is False:",
    "        await db.rollback()",
    "        raise HTTPException(status_code=503, detail='admission_contended')",
]
_READ_ME = ["    me_re = await db.execute(text('SELECT team_assigned FROM team_queue WHERE player_id = :pid'), {})",
            "    my_team = me_re.mappings().first()['team_assigned']"]
_READ_PEERS = ["    peers_q = await db.execute(text('SELECT steam_id FROM team_queue WHERE series_id = :sid'), {})",
               "    peers = list(peers_q.mappings().all())"]
_COMMIT = ["    await db.commit()"]
_RETURN = ["    return TeamQueuePollResponse(status='matched', team_assigned=my_team, teammates=peers)"]


def _plant(*parts):
    return "\n".join(ln for part in parts for ln in part) + "\n"


def _refused_on_a(parts, b_clean):
    v = violations(_plant(*parts))
    assert v["shape"] == [] and v["a"], v
    assert (v["b"] == []) == b_clean, v
    return v


def test_control_the_repaired_order_is_clean():
    v = violations(_plant(_HEAD, _READ_ME, _READ_PEERS, _COMMIT, _RETURN))
    assert v == {"shape": [], "a": [], "b": []}, v


def test_control_both_reads_after_the_commit_are_refused_on_a_and_b():
    v = _refused_on_a((_HEAD, _COMMIT, _READ_ME, _READ_PEERS, _RETURN), b_clean=False)
    assert len(v["b"]) == 2, v


def test_control_one_read_after_the_commit_is_refused_on_a_and_b():
    for parts in ((_HEAD, _READ_ME, _COMMIT, _READ_PEERS, _RETURN),
                  (_HEAD, _READ_PEERS, _COMMIT, _READ_ME, _RETURN)):
        v = _refused_on_a(parts, b_clean=False)
        assert len(v["b"]) == 1, v


def test_control_a_read_above_the_lease_gate_is_refused_on_a_and_b():
    head = _HEAD[:2] + _READ_ME + _HEAD[2:]
    _refused_on_a((head, _READ_PEERS, _COMMIT, _RETURN), b_clean=False)


def test_control_a_missing_or_second_commit_is_refused_on_a_and_b():
    for parts in ((_HEAD, _READ_ME, _READ_PEERS, _RETURN),
                  (_HEAD, _READ_ME, _COMMIT, _READ_PEERS, _COMMIT, _RETURN)):
        _refused_on_a(parts, b_clean=False)


def test_control_an_await_inside_the_return_is_refused_on_a():
    ret = ["    return TeamQueuePollResponse(status='matched', team_assigned=await later(db))"]
    _refused_on_a((_HEAD, _READ_ME, _READ_PEERS, _COMMIT, ret), b_clean=True)


def test_control_a_commit_inside_an_if_before_the_reads_is_refused_on_a():
    nested = ["    if flag:", "        await db.commit()"]
    v = _refused_on_a((_HEAD, nested, _READ_ME, _READ_PEERS, _COMMIT, _RETURN), b_clean=True)
    assert any("line 7 " in m for m in v["a"]), v


def test_control_an_awaited_helper_before_the_first_read_is_refused_on_a():
    helper = ["    await _end_the_transaction(db)"]
    _refused_on_a((_HEAD, helper, _READ_ME, _READ_PEERS, _COMMIT, _RETURN), b_clean=True)


def test_control_an_await_between_the_two_reads_is_refused_on_a():
    between = ["    extra = await db.execute(text('SELECT 1'))"]
    _refused_on_a((_HEAD, _READ_ME, between, _READ_PEERS, _COMMIT, _RETURN), b_clean=True)


def test_control_a_rollback_after_the_reads_is_refused_on_a():
    rollback = ["    await db.rollback()"]
    _refused_on_a((_HEAD, _READ_ME, _READ_PEERS, rollback, _COMMIT, _RETURN), b_clean=True)


def test_control_a_transaction_end_inside_a_try_or_a_with_is_refused_on_a():
    in_try = ["    try:", "        await db.commit()", "    except Exception:", "        pass"]
    in_with = ["    async with db.begin_nested():", "        pass"]
    for extra in (in_try, in_with):
        _refused_on_a((_HEAD, extra, _READ_ME, _READ_PEERS, _COMMIT, _RETURN), b_clean=True)


def test_control_an_unread_shape_is_refused_not_skipped():
    no_gate = _plant(_HEAD[:2], _READ_ME, _READ_PEERS, _COMMIT, _RETURN)
    other_return = _plant(_HEAD, _READ_ME, _READ_PEERS, _COMMIT,
                          ["    return TeamQueuePollResponse(status='searching')"])
    for src in (no_gate, other_return, "async def other(db):\n    return None\n"):
        assert violations(src)["shape"], src

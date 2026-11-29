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
The path is the function's top-level statements from its lease gate (the
`if (await _lease_acquire_many(...)) is False:` that raises 503) to its last
statement, the `return TeamQueuePollResponse(status="matched", ...)`:

  (a) exactly one `await db.commit()` stands on that path, and between it and
      the return there is no await of any kind (await, async for, async with,
      an async comprehension);
  (b) the statements on that path that read team_queue through db.execute are
      exactly two, and both stand before that commit.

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


def _reads_team_queue(stmt):
    """True when the statement holds a db.execute(text("... FROM team_queue ..."))."""
    for n in ast.walk(stmt):
        if not (_is_db_call(n, "execute") and n.args):
            continue
        sql = n.args[0]
        if (isinstance(sql, ast.Call) and isinstance(sql.func, ast.Name)
                and sql.func.id == "text" and sql.args
                and isinstance(sql.args[0], ast.Constant)
                and isinstance(sql.args[0].value, str)
                and _FROM_TEAM_QUEUE.search(sql.args[0].value)):
            return True
    return False


def _awaits(node):
    """Line numbers of every await-like node under `node`."""
    out = []
    for n in ast.walk(node):
        if isinstance(n, (ast.Await, ast.AsyncFor, ast.AsyncWith)):
            out.append(n.lineno)
        elif isinstance(n, ast.comprehension) and n.is_async:
            out.append(getattr(n.iter, "lineno", 0))
    return out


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
    commits = [i for i in path if _is_commit(body[i])]
    if len(commits) != 1:
        out["a"].append(f"{len(commits)} `await db.commit()` statements between the "
                        f"lease gate (line {body[gates[0]].lineno}) and the matched return")
        return out
    c = commits[0]
    for i in range(c + 1, len(body)):
        for ln in _awaits(body[i]):
            out["a"].append(f"an await at line {ln}, after the commit at line "
                            f"{body[c].lineno}")
    reads = [i for i in path if _reads_team_queue(body[i])]
    if len(reads) != 2:
        out["b"].append(f"{len(reads)} statements read team_queue between the lease gate "
                        f"and the matched return (lines {[body[i].lineno for i in reads]}); "
                        "the answer's two reads are wanted there")
    for i in reads:
        if i > c:
            out["b"].append(f"the team_queue read at line {body[i].lineno} stands after "
                            f"the commit at line {body[c].lineno}")
    return out


def _main_violations():
    with open(MAIN, encoding="utf-8") as fh:
        return violations(fh.read())


def test_a_nothing_awaits_between_the_matching_commit_and_the_matched_return():
    v = _main_violations()
    assert v["shape"] == [], v["shape"]
    assert v["a"] == [], ("(a) the matched answer of team_queue_poll runs statements "
                          "after the matching's commit", MAIN, v["a"])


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
_READ_PEERS = ["    peers = list((await db.execute(text('SELECT steam_id FROM team_queue WHERE series_id = :sid'), {})).mappings().all())"]
_COMMIT = ["    await db.commit()"]
_RETURN = ["    return TeamQueuePollResponse(status='matched', team_assigned=my_team, teammates=peers)"]


def _plant(*parts):
    return "\n".join(ln for part in parts for ln in part) + "\n"


def test_control_the_repaired_order_is_clean():
    v = violations(_plant(_HEAD, _READ_ME, _READ_PEERS, _COMMIT, _RETURN))
    assert v == {"shape": [], "a": [], "b": []}, v


def test_control_both_reads_after_the_commit_are_refused_on_a_and_b():
    v = violations(_plant(_HEAD, _COMMIT, _READ_ME, _READ_PEERS, _RETURN))
    assert v["shape"] == [], v
    assert len(v["a"]) == 2 and len(v["b"]) == 2, v


def test_control_one_read_after_the_commit_is_refused_on_a():
    for parts in ((_HEAD, _READ_ME, _COMMIT, _READ_PEERS, _RETURN),
                  (_HEAD, _READ_PEERS, _COMMIT, _READ_ME, _RETURN)):
        v = violations(_plant(*parts))
        assert v["shape"] == [] and len(v["a"]) == 1 and len(v["b"]) == 1, v


def test_control_a_read_above_the_lease_gate_is_refused_on_b():
    head = _HEAD[:2] + _READ_ME + _HEAD[2:]
    v = violations(_plant(head, _READ_PEERS, _COMMIT, _RETURN))
    assert v["shape"] == [] and v["a"] == [] and len(v["b"]) == 1, v


def test_control_a_missing_or_second_commit_is_refused_on_a():
    for parts in ((_HEAD, _READ_ME, _READ_PEERS, _RETURN),
                  (_HEAD, _READ_ME, _COMMIT, _READ_PEERS, _COMMIT, _RETURN)):
        v = violations(_plant(*parts))
        assert v["shape"] == [] and len(v["a"]) == 1, v


def test_control_an_await_inside_the_return_is_refused_on_a():
    ret = ["    return TeamQueuePollResponse(status='matched', team_assigned=await later(db))"]
    v = violations(_plant(_HEAD, _READ_ME, _READ_PEERS, _COMMIT, ret))
    assert v["shape"] == [] and len(v["a"]) == 1, v


def test_control_an_unread_shape_is_refused_not_skipped():
    no_gate = _plant(_HEAD[:2], _READ_ME, _READ_PEERS, _COMMIT, _RETURN)
    other_return = _plant(_HEAD, _READ_ME, _READ_PEERS, _COMMIT,
                          ["    return TeamQueuePollResponse(status='searching')"])
    for src in (no_gate, other_return, "async def other(db):\n    return None\n"):
        assert violations(src)["shape"], src

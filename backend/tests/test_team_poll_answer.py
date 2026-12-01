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

THE SPAN is the function's top-level statements from the fresh formation's
retry loop (the top-level `while` whose body takes `_lock_snapshot_rows`) to
its last statement, the `return TeamQueuePollResponse(status="matched", ...)`.
No statement of it is left unread:

  (span) THE FROZEN LIST. Every await-like node of the span (await, async
      for, async with, an async comprehension), at any depth, in source
      order, as (kind, name, ending): kind is execute, commit or rollback
      for `db.<that>(...)`, commit or rollback for any other receiver's
      `.commit()` / `.rollback()`, call for any other awaited call (name: the
      callee as spelled), and async with / async for. Lines, comments and
      local names are not part of an entry. Any other list is refused with
      the first place that differs. ending is None except for a commit or
      a rollback: it is how that transaction end's own statement list ends
      after it, and a transaction end whose list goes on is refused whatever
      the frozen list says. A list ends in `continue`, `return` or `raise`,
      or in `break` when the same list empties the roster first
      (`others = []`) and the statement right after the loop is the
      no-match answer (`if len(others) < 3:` ending in a return): that break
      cannot reach the formation writes. A list goes on when anything
      await-like follows the end in it, when nothing follows it, or when it
      ends any other way. The span holds no `try`, so no raise is caught
      inside it, and no `with` or `async with` outside _WITH_FROZEN (empty:
      the span holds none), so no context manager can stop one (R7).
  (helpers) Every function awaited by name in the span is free of commit and
      rollback over the closure of calls by name in main.py (module-level
      defs; `.commit(` / `.rollback(` on any receiver), except two lists,
      each reason checked on the code. _RAISE_ONLY: functions whose every
      transaction end stands in a statement list that ends in a raise on
      every path; any helper reaching only these passes by that listing.
      _LISTED: helpers reaching another end, each with its reason. A listed
      reason that no longer holds is refused. An awaited call by attribute
      in the span is refused (the closure cannot follow it).
      Nothing between a listed end and the end of the request may stop the
      exception that follows the end, or take the control back after it. At
      each listed end (_ends_exit, through _holder_problems), refused: a try
      that holds the end in its body, at any depth, with a handler that does
      not leave by a raise (R1, R2); a try whose finally holds a return,
      break or continue (R3); a with or async with whose context is not in
      _WITH_FROZEN (R4); a nested def, lambda or class (R5); a decorator on
      the function. What holds each listed end is a frozen table,
      _END_HOLDERS, compared on the code. On the way, in every function of
      the helper's closure other than the ender, and at the relock's call
      (_way_problems), a call that reaches the ender is refused unless its
      parent node is an await of it (R8: handed to another call, such as
      asyncio.gather or ensure_future, its raise can be kept as a value),
      inside any try, inside a with not in _WITH_FROZEN (R6), or inside a
      nested def, lambda or class, as is a decorator on its function; the
      name of a function that reaches the ender, read there otherwise than
      as the callee of a call, is refused too (R8: handed on by name). In
      the span the same holds by its frozen list of awaits and its frozen
      table of calls, and the end itself must be an awaited statement of its
      own.
  (a) a BOUND after the lease gate (the `if (await _lease_acquire_many(...))
      is False:` that raises 503): the await-like nodes of the top-level
      statements after it are exactly three, in source order: the
      `await db.execute(text(... FROM team_queue ...))` that is the value of
      a top-level assignment, a second one of the same form, and the
      top-level `await db.commit()`. Nothing is awaited after the commit.
  (b) keeps its own sentence (it is implied by (a) and kept as the narrower
      message): the statements after the gate that read team_queue through
      db.execute are exactly two, and both stand before the one top-level
      `await db.commit()`.
  (check) the statement right before that commit is the peer count check,
      in its exact shape: `if len(peers) != 3:` whose one statement is
      `raise RuntimeError(f"...{len(peers)}...")`, right after
      `peers = list(peers_q.mappings().all())`, which follows the peer read.
      Any other count ends the request before the commit, and the api log
      names the count.

Five more rules (ORDER ADD 2 and ADD 3), each with its measure frozen below:

  (1 session-name) every Name `db` of the span is the receiver of a directly
      awaited method call (`await db.<m>(...)`) or a direct positional
      argument of a directly awaited call by name; any other appearance is
      refused with its line.
  (2 session-methods) over every function of the closure of the helpers
      awaited in the span, the methods called on a session are a frozen set
      (commit and rollback apart: their rules stand). A session there is a
      parameter, of the function or of a def or lambda inside it, named `db`
      or annotated AsyncSession. Where rule 1 or rule 3 accepts a session
      passed to a call by name, the callee is a module-level def of main.py
      and the parameter that receives it is itself a session by this
      definition; a starred argument before it, the callee's *args or
      **kwargs receiving it, or a keyword the callee does not name is
      refused as a shape the check does not read.
  (3 session-reach) in those functions, a session name that appears
      otherwise than as the receiver of a called method of that set (or of
      commit / rollback) or as an argument of a call by name to a
      module-level def of main.py is refused, except the frozen list of
      today's appearances, each with its reason.
  (4 txn-text) no string constant of the span or of those functions starts
      (leading white space skipped, any case) with COMMIT, ROLLBACK, END,
      ABORT, BEGIN, START TRANSACTION, SAVEPOINT, RELEASE or PREPARE
      TRANSACTION, except the frozen list of today's hits.
  (5 span-calls) every Call node of the span, awaited or not and on any
      receiver, is counted by the text of what it calls (ast.unparse of its
      func); the counts are a frozen table, and a new name, a gone name or a
      changed count is refused. A called text holds the local names inside
      it, unlike an entry of the frozen list: renaming a local that stands
      in a called text is refused by this rule alone (control c2), as is any
      call added to the span, awaited or not (control c3).

What a reader of syntax cannot see: the calls and the awaits of the span are
frozen, the awaited helpers' closure is read, every try, with, nested def
and decorator between a listed end and the span is read, and every call on
the way must be awaited where it stands, so what is not
read is a transaction end reached from inside a function the span already
calls with no use of a session's name, and what runs above the route
function itself once the poll has raised.

A shape the check does not read is refused, never skipped. TPA_MAIN_SRC, when
set, names the file to read instead of backend/api/main.py: the control and
the mutant run this file against copies. The mutants below change main.py's
text in memory only.
"""
import ast
import functools
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
MAIN = os.environ.get("TPA_MAIN_SRC") or os.path.join(HERE, "..", "api", "main.py")
FUNCTION = "team_queue_poll"
_FROM_TEAM_QUEUE = re.compile(r"\bFROM\s+team_queue\b")
_WANT = ["read", "read", "commit"]
_ENDS = ("commit", "rollback")

# (kind, name, ending) of every await-like node of the span, in source order
# (main.py at d4c5e3b4: the retry loop at 55332, the matched return at 55640).
_SPAN_FROZEN = [
    ("execute", "db.execute", None),                  # 55337 discovery
    ("call", "_identity_lock_many", None),            # 55345 identity barrier
    ("call", "_lock_snapshot_rows", None),            # 55348 snapshot locks
    ("execute", "db.execute", None),                  # 55380 the caller's row
    ("execute", "db.execute", None),                  # 55385 the three again
    ("rollback", "db.rollback", "break"),             # 55392 predicate drift
    ("rollback", "db.rollback", "continue"),          # 55396 roster drift
    ("call", "_formation_lease_conflict", None),      # 55407 lease gate
    ("rollback", "db.rollback", "continue"),          # 55414 seat committed
    ("rollback", "db.rollback", "raise"),             # 55426 budget spent
    ("execute", "db.execute", None),                  # 55435 searching count
    ("rollback", "db.rollback", "return"),            # 55446 no match
    ("call", "_team_resolve_live_family", None),      # 55517 family resolve
    ("commit", "db.commit", "return"),                # 55523 'defer'
    ("call", "_assert_no_service_subject", None),     # 55529
    ("call", "_rules_for_members", None),             # 55535
    ("execute", "db.execute", None),                  # 55538 INSERT team_series
    ("call", "_stamp_team_series_colors", None),      # 55556
    ("execute", "db.execute", None),                  # 55571 DELETE player_blocks
    ("execute", "db.execute", None),                  # 55582 UPDATE team_queue
    ("call", "_lease_acquire_many", None),            # 55607 the lease gate
    ("rollback", "db.rollback", "raise"),             # 55610 admission_contended
    ("execute", "db.execute", None),                  # 55613 the caller's team
    ("execute", "db.execute", None),                  # 55621 the three peers
    ("commit", "db.commit", "return"),                # 55627 the matching's commit
]

# Functions of the helpers' closure whose every transaction end is followed,
# await-free, by a raise that ends its statement list, with nothing holding
# the end that can stop that raise (_ends_exit checks both): reached with
# nothing on the way that can stop it (_way_problems checks it), the raise
# ends the poll.
_RAISE_ONLY = {
    "_identity_lock_many": (
        "rolls back (main.py 19252) only in its `except` arm, whose statement "
        "list ends in raise HTTPException(503, 'queue_contended') (19258)"),
    "_lease_admission_gate": (
        "rolls back (main.py 18748) only in its `except DBAPIError` arm, whose "
        "statement list ends in a raise (18750, 18751)"),
}

# Helpers awaited in the span that reach an end outside _RAISE_ONLY, each with
# the reason the poll is not answered after that end, and those enders;
# _listed_problems checks it. A helper whose every reached end is in
# _RAISE_ONLY (_identity_lock_many itself; _lease_acquire_many and
# _lease_acquire through _lease_admission_gate) passes by that listing, with
# no reason of its own.
_LISTED = {
    "_team_resolve_live_family": (
        "ends the transaction only through _team_relock_existing_series "
        "(rollback 57424 then raise; commit 57467 then return), which it calls "
        "once (57367) and whose answer it returns at once as ('relocked', resp) "
        "(57370); the poll returns that answer at once on 'relocked' "
        "(55520-55521); besides it, only _lease_admission_gate's raise-only "
        "rollback, reached with nothing on the way that can stop its raise",
        {"_team_relock_existing_series"}),
}

# What holds each listed end, measured at 431d2b33 by reading main.py: per
# ender, its ends in source order as (kind, holders), holders innermost first
# as (construct, where the end stands in it), each row with its reason;
# _end_holder_problems compares it on the code.
_END_HOLDERS = {
    "_identity_lock_many": (
        [("rollback", (("try", "handler"),))],
        "its one rollback (main.py 19252) stands in the handler of the "
        "top-level try at 19235: what a handler raises is not caught by its "
        "own try's handlers, and that try has no finally"),
    "_lease_admission_gate": (
        [("rollback", (("try", "handler"),))],
        "its one rollback (18748) stands in the `except DBAPIError` handler "
        "of the top-level try at 18723, which has no finally"),
    "_team_relock_existing_series": (
        [("rollback", ()), ("commit", ())],
        "its rollback (57424) stands in a top-level `if`, its commit (57467) "
        "at the top level; its savepoint try at 57456 holds only an execute"),
}

# (function, context expression as written) of every with or async with that
# may hold a listed end, a call on a way to one, or stand in the span, each
# with its reason. Measured at 431d2b33: there is none, so every such with
# is refused.
_WITH_FROZEN = {}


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


def _the_function(src, name=FUNCTION):
    fns = [n for n in _tree(src).body
           if isinstance(n, ast.AsyncFunctionDef) and n.name == name]
    return fns[0] if len(fns) == 1 else None


def violations(src, name=FUNCTION):
    """{'shape': [...], 'a': [...], 'b': [...]} for the matched path of `name`
    in the module text `src`; every list empty when the path holds."""
    out = {"shape": [], "a": [], "b": []}
    fns = [n for n in _tree(src).body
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


# -- the span: the frozen list, the transaction ends, the helpers ------------

def _dotted(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        inner = _dotted(node.value)
        return None if inner is None else inner + "." + node.attr
    return None


def _entry(node):
    """(kind, name) of one await-like node."""
    if isinstance(node, ast.Await):
        call = node.value
        if not isinstance(call, ast.Call):
            return ("await", "?")
        name = _dotted(call.func) or "?"
        if isinstance(call.func, ast.Attribute) and call.func.attr in _ENDS:
            return (call.func.attr, name)
        if name == "db.execute":
            return ("execute", name)
        return ("call", name)
    if isinstance(node, ast.AsyncWith):
        ctx = node.items[0].context_expr if node.items else None
        return ("async with", _dotted(ctx.func if isinstance(ctx, ast.Call) else ctx) or "?")
    if isinstance(node, ast.AsyncFor):
        it = node.iter
        return ("async for", _dotted(it.func if isinstance(it, ast.Call) else it) or "?")
    it = node.iter
    return ("async for", _dotted(it.func if isinstance(it, ast.Call) else it) or "?")


def _parents(root):
    par = {}
    for p in ast.walk(root):
        for c in ast.iter_child_nodes(p):
            par[c] = p
    return par


def _holding_list(stmt, par):
    """(list, index) of the statement list that holds `stmt`, or None."""
    owner = par.get(stmt)
    if owner is None:
        return None
    for field in ("body", "orelse", "finalbody"):
        lst = getattr(owner, field, None)
        if isinstance(lst, list):
            for i, s in enumerate(lst):
                if s is stmt:
                    return lst, i
    return None


def _empties_roster(stmts):
    want = ast.dump(ast.parse("others = []").body[0])
    return any(ast.dump(s) == want for s in stmts)


def _nearest_loop(node, par):
    p = par.get(node)
    while p is not None and not isinstance(p, (ast.While, ast.For, ast.AsyncFor,
                                               ast.FunctionDef, ast.AsyncFunctionDef)):
        p = par.get(p)
    return p


def _break_ok(brk, par, loop, guard_ok):
    held = _holding_list(brk, par)
    return (held is not None and _empties_roster(held[0][:held[1]])
            and _nearest_loop(brk, par) is loop and guard_ok)


def _ending(await_node, par, loop, guard_ok):
    """How the statement list of a transaction end goes on after it: one of
    'continue', 'return', 'raise', 'break', or a sentence that it goes on."""
    stmt = par.get(await_node)
    if not (isinstance(stmt, ast.Expr) and stmt.value is await_node):
        return "goes on: the end is not a statement of its own"
    held = _holding_list(stmt, par)
    if held is None:
        return "goes on: no statement list holds it"
    lst, i = held
    rest = lst[i + 1:]
    if not rest:
        return "goes on: nothing follows it in its list"
    if any(_await_like(s) for s in rest):
        return "goes on: its list awaits after it"
    for s in rest:
        for n in ast.walk(s):
            if isinstance(n, ast.Break) and not _break_ok(n, par, loop, guard_ok):
                return "goes on: a break after it keeps a roster"
    last = rest[-1]
    if isinstance(last, ast.Continue):
        return "continue"
    if isinstance(last, ast.Return):
        return "return"
    if isinstance(last, ast.Raise):
        return "raise"
    if isinstance(last, ast.Break):
        return "break"
    return f"goes on: its list ends in {type(last).__name__}"


def span_entries(src, name=FUNCTION):
    """(entries, problems): entries [(kind, name, ending, line)] of the span
    in source order; problems the shape sentences (empty when it is read)."""
    fn = _the_function(src, name)
    if fn is None:
        return [], [f"no single top-level async def named {name}"]
    body = fn.body
    if not _is_matched_return(body[-1]):
        return [], [f"the last statement (line {body[-1].lineno}) is not the matched return"]
    loops = [i for i, st in enumerate(body) if isinstance(st, ast.While) and any(
        isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
        and n.func.id == "_lock_snapshot_rows" for n in ast.walk(st))]
    if len(loops) != 1:
        return [], [f"{len(loops)} top-level while loops take _lock_snapshot_rows"]
    k = loops[0]
    loop = body[k]
    guard = body[k + 1] if k + 1 < len(body) else None
    guard_ok = (isinstance(guard, ast.If)
                and ast.dump(guard.test) == ast.dump(ast.parse("len(others) < 3", mode="eval").body)
                and bool(guard.body) and isinstance(guard.body[-1], ast.Return))
    span = body[k:]
    problems = [f"a try at line {n.lineno} in the span" for st in span for n in ast.walk(st)
                if isinstance(n, ast.Try) or type(n).__name__ == "TryStar"]
    problems += [f"a with at line {n.lineno} in the span whose context "
                 f"{ast.unparse(it.context_expr)} is not in the frozen list"
                 for st in span for n in ast.walk(st) if isinstance(n, (ast.With, ast.AsyncWith))
                 for it in n.items if (name, ast.unparse(it.context_expr)) not in _WITH_FROZEN]
    par = _parents(fn)
    found = sorted(((ln, col, n) for st in span for ln, col, n in _await_like(st)),
                   key=lambda t: (t[0], t[1]))
    entries = []
    for ln, _col, n in found:
        kind, nm = _entry(n)
        end = _ending(n, par, loop, guard_ok) if kind in _ENDS else None
        entries.append((kind, nm, end, ln))
    return entries, problems


def span_violations(src, name=FUNCTION):
    """{'span': [...], 'helpers': [...]}; both empty when the span holds."""
    out = {"span": [], "helpers": []}
    entries, problems = span_entries(src, name)
    out["span"].extend("span: " + p for p in problems)
    if problems and not entries:
        return out
    got = [(k, n, e) for k, n, e, _ln in entries]
    if got != _SPAN_FROZEN:
        at = next((i for i, (g, f) in enumerate(zip(got, _SPAN_FROZEN)) if g != f),
                  min(len(got), len(_SPAN_FROZEN)))
        found = entries[at] if at < len(entries) else "nothing"
        frozen = _SPAN_FROZEN[at] if at < len(_SPAN_FROZEN) else "nothing"
        out["span"].append(f"span: the await-like nodes from the retry loop to the matched "
                           f"return differ from the frozen list at entry {at}: found {found}, "
                           f"frozen {frozen} ({len(got)} found, {len(_SPAN_FROZEN)} frozen)")
    for k, n, e, ln in entries:
        if k in _ENDS and e not in ("continue", "return", "raise", "break"):
            out["span"].append(f"span: the transaction end at line {ln} ({n}) {e}")
    out["helpers"].extend(helper_violations(src, entries))
    return out


@functools.lru_cache(maxsize=16)
def _tree(src):
    """The module's syntax tree, parsed once per text (read only)."""
    return ast.parse(src)


_MEMO = {}


def _memo(kind, node, make):
    """make(node), once per node; the node is kept so its id is not reused."""
    key = (kind, id(node))
    hit = _MEMO.get(key)
    if hit is None or hit[0] is not node:
        hit = (node, make(node))
        _MEMO[key] = hit
    return hit[1]


def _module_defs(tree):
    return _memo("defs", tree, lambda t: {
        n.name: n for n in t.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))})


def _direct_ends(fn):
    return _memo("ends", fn, lambda d: [
        n for n in ast.walk(d) if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Attribute) and n.func.attr in _ENDS])


def _called_names(fn):
    return _memo("calls", fn, lambda d: {
        n.func.id for n in ast.walk(d) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)})


def _closure(name, defs):
    seen, todo = set(), [name]
    while todo:
        f = todo.pop()
        if f in seen or f not in defs:
            continue
        seen.add(f)
        todo.extend(c for c in _called_names(defs[f]) if c in defs)
    return seen


_TRYS = tuple(t for t in (ast.Try, getattr(ast, "TryStar", None)) if t is not None)
_NESTED = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)


def _construct(h):
    return {ast.With: "with", ast.AsyncWith: "async with", ast.FunctionDef: "def",
            ast.AsyncFunctionDef: "def", ast.Lambda: "lambda",
            ast.ClassDef: "class"}.get(type(h), "try")


def _holders(node, fn, par):
    """[(construct, where)] of every try, with, nested def, lambda or class
    between `node` and its function `fn`, innermost first. where is body,
    handler, else or finally for a try; items or body for a with; body for
    the others."""
    out, child, p = [], node, par.get(node)
    while p is not None and p is not fn:
        if isinstance(p, _TRYS):
            out.append((p, "handler" if any(child is x for x in p.handlers) else
                        "else" if any(child is x for x in p.orelse) else
                        "finally" if any(child is x for x in p.finalbody) else "body"))
        elif isinstance(p, (ast.With, ast.AsyncWith)):
            out.append((p, "items" if any(child is x for x in p.items) else "body"))
        elif isinstance(p, _NESTED):
            out.append((p, "body"))
        child, p = p, par.get(p)
    return out


def _leaves_by_raise(stmts):
    """True when a handler's statement list ends in a raise and holds no
    return, break or continue anywhere."""
    return (bool(stmts) and isinstance(stmts[-1], ast.Raise)
            and not any(isinstance(n, (ast.Return, ast.Break, ast.Continue))
                        for s in stmts for n in ast.walk(s)))


def _holder_problems(fn, node, what):
    """Sentences for each construct between a listed end `node` and its
    function `fn` that can stop the exception following the end or take the
    control back after it: a try holding the end in its body, at any depth,
    with a handler that does not leave by a raise (R1, R2); a try whose
    finally holds a return, break or continue (R3); a with or async with
    whose context is not in _WITH_FROZEN (R4); a nested def, lambda or class
    (R5); and a decorator on `fn`."""
    par = _memo("par", fn, _parents)
    at = f"{fn.name}: {what} at line {node.lineno}"
    bad = []
    for h, where in _holders(node, fn, par):
        if isinstance(h, _TRYS):
            if where == "body":
                bad.extend(f"{at} stands in the body of a try (line {h.lineno}) whose handler "
                           f"at line {hd.lineno} does not leave by a raise"
                           for hd in h.handlers if not _leaves_by_raise(hd.body))
            bad.extend(f"{at} stands in a try (line {h.lineno}) whose finally holds a "
                       f"{type(n).__name__.lower()} (line {n.lineno})"
                       for s in h.finalbody for n in ast.walk(s)
                       if isinstance(n, (ast.Return, ast.Break, ast.Continue)))
        elif isinstance(h, (ast.With, ast.AsyncWith)):
            bad.extend(f"{at} stands in a {_construct(h)} (line {h.lineno}) whose context "
                       f"{ast.unparse(it.context_expr)} is not in the frozen list"
                       for it in h.items
                       if (fn.name, ast.unparse(it.context_expr)) not in _WITH_FROZEN)
        else:
            bad.append(f"{at} stands inside a nested {_construct(h)} (line {h.lineno})")
    if fn.decorator_list:
        bad.append(f"{fn.name}: it carries a decorator (line {fn.decorator_list[0].lineno}), "
                   "which can stop what it raises")
    return bad


def _end_holders_found(fn):
    """[(kind, ((construct, where), ...))] of `fn`'s ends in source order."""
    par = _memo("par", fn, _parents)
    ends = sorted(_direct_ends(fn), key=lambda c: (c.lineno, c.col_offset))
    return [(c.func.attr, tuple((_construct(h), w) for h, w in _holders(c, fn, par)))
            for c in ends]


def _end_holder_problems(fn):
    """The frozen table _END_HOLDERS for `fn`, compared on the code."""
    if fn.name not in _END_HOLDERS:
        return [f"{fn.name}: it ends the transaction and has no row in the frozen table "
                "of what holds its ends"]
    found, frozen = _end_holders_found(fn), _END_HOLDERS[fn.name][0]
    if found != frozen:
        return [f"{fn.name}: its ends and what holds them are {found}, frozen {frozen}"]
    return []


def _way_problems(h, g, defs):
    """Sentences for every call, in a function of h's closure other than g,
    of a name that is g or reaches g, that is not awaited where it stands
    (its parent node is not an await of it: handed to another call such as
    asyncio.gather or ensure_future, its raise can be kept as a value; R8),
    that stands inside a try, inside a with or async with whose context is
    not in _WITH_FROZEN (R6), or inside a nested def, lambda or class; for
    such a name read otherwise than as the callee of a call (handed on by
    name; R8); and for a decorator on a function that holds such a call."""
    bad = []
    for f in sorted(_closure(h, defs)):
        if f == g:
            continue
        fn = defs[f]
        par = _memo("par", fn, _parents)
        holds = False
        for n in ast.walk(fn):
            if not (isinstance(n, ast.Name) and n.id in defs
                    and (n.id == g or g in _closure(n.id, defs))):
                continue
            p = par.get(n)
            if not (isinstance(p, ast.Call) and p.func is n):
                bad.append(f"{f}: {n.id} at line {n.lineno}, which reaches {g}, is handed on "
                           "by name, not called where it stands")
        for c in ast.walk(fn):
            if not (isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id in defs
                    and (c.func.id == g or g in _closure(c.func.id, defs))):
                continue
            holds = True
            at = f"{f}: the call of {c.func.id} at line {c.lineno}, which reaches {g},"
            aw = par.get(c)
            if not (isinstance(aw, ast.Await) and aw.value is c):
                bad.append(f"{at} is not awaited where it stands")
            for hh, _where in _holders(c, fn, par):
                if isinstance(hh, _TRYS):
                    bad.append(f"{at} stands inside a try (line {hh.lineno})")
                elif isinstance(hh, (ast.With, ast.AsyncWith)):
                    bad.extend(f"{at} stands in a {_construct(hh)} (line {hh.lineno}) whose "
                               f"context {ast.unparse(it.context_expr)} is not in the frozen list"
                               for it in hh.items
                               if (f, ast.unparse(it.context_expr)) not in _WITH_FROZEN)
                else:
                    bad.append(f"{at} stands inside a nested {_construct(hh)} (line {hh.lineno})")
        if holds and fn.decorator_list:
            bad.append(f"{f}: it carries a decorator (line {fn.decorator_list[0].lineno}) and "
                       f"holds a call that reaches {g}")
    return bad


def _enders(name, defs):
    return {f for f in _closure(name, defs) if _direct_ends(defs[f])}


def _ends_exit(fn, allow_return):
    """Sentences for each transaction end in `fn` that is not a statement of
    its own followed, await-free, by a raise (or a return when allowed) that
    ends its list with no continue or break (nor a return, unless allowed)
    after the end in it; for
    each construct holding an end that _holder_problems refuses; and for a
    difference from the frozen table _END_HOLDERS."""
    par = _parents(fn)
    bad = []
    for call in _direct_ends(fn):
        bad.extend(_holder_problems(fn, call, "the end"))
        aw = par.get(call)
        stmt = par.get(aw)
        held = _holding_list(stmt, par) if isinstance(stmt, ast.Expr) else None
        if not isinstance(aw, ast.Await) or held is None:
            bad.append(f"{fn.name}: the end at line {call.lineno} is not a statement of its own")
            continue
        lst, i = held
        rest = lst[i + 1:]
        exits = (ast.Raise, ast.Return) if allow_return else (ast.Raise,)
        # every path: with no return, continue or break anywhere after the end
        # (unless a return is allowed), the list's last statement is the exit.
        leaves = [n for s in rest for n in ast.walk(s)
                  if isinstance(n, (ast.Continue, ast.Break))
                  or (isinstance(n, ast.Return) and not allow_return)]
        if (not rest or leaves or any(_await_like(s) for s in rest)
                or not isinstance(rest[-1], exits)):
            bad.append(f"{fn.name}: the end at line {call.lineno} is not followed, "
                       f"await-free, by its list's {'return or ' if allow_return else ''}raise")
    return bad + _end_holder_problems(fn)


def _listed_problems(name, defs, src_fn):
    """The reason _LISTED gives for `name`, checked on the code."""
    bad = []
    if name not in _LISTED:
        return [f"{name}: listed with no check"]
    enders = _enders(name, defs)
    raise_only = set(_RAISE_ONLY)
    if enders - raise_only != _LISTED[name][1]:
        bad.append(f"{name}: the ends it reaches beside _RAISE_ONLY's are "
                   f"{sorted(enders - raise_only)}, not {sorted(_LISTED[name][1])}")
    if name == "_team_resolve_live_family":
        relock = "_team_relock_existing_series"
        res = defs[name]
        if _direct_ends(res):
            bad.append(f"{name}: it ends the transaction itself")
        if relock not in defs:
            return bad + [f"{relock} is not defined in main.py"]
        if _enders(relock, defs) - raise_only != {relock}:
            bad.append(f"{relock}: it reaches other ends")
        bad.extend(_ends_exit(defs[relock], allow_return=True))
        bad.extend(_way_problems(name, relock, defs))
        par = _parents(res)
        calls = [n for n in ast.walk(res) if isinstance(n, ast.Call)
                 and isinstance(n.func, ast.Name) and n.func.id == relock]
        ok = False
        if len(calls) == 1:
            aw, st = par.get(calls[0]), par.get(par.get(calls[0]))
            held = _holding_list(st, par) if isinstance(st, ast.Assign) else None
            if (isinstance(aw, ast.Await) and held and len(st.targets) == 1
                    and isinstance(st.targets[0], ast.Name)
                    and held[1] + 1 < len(held[0])):
                nxt = held[0][held[1] + 1]
                want = ast.dump(ast.parse(f"return ('relocked', {st.targets[0].id})").body[0])
                p, in_try = par.get(st), False
                while p is not None:
                    in_try = in_try or isinstance(p, ast.Try)
                    p = par.get(p)
                ok = ast.dump(nxt) == want and not in_try
        if not ok:
            bad.append(f"{name}: {relock} is not called once, as `x = await ...` followed "
                       "at once by `return ('relocked', x)`, outside any try")
        fpar = _parents(src_fn)
        sites = [n for n in ast.walk(src_fn) if isinstance(n, ast.Call)
                 and isinstance(n.func, ast.Name) and n.func.id == name
                 and n.lineno >= _span_start(src_fn)]
        ok = False
        if len(sites) == 1:
            st = fpar.get(fpar.get(sites[0]))
            held = _holding_list(st, fpar) if isinstance(st, ast.Assign) else None
            if (held and len(st.targets) == 1 and isinstance(st.targets[0], ast.Tuple)
                    and len(st.targets[0].elts) == 2
                    and all(isinstance(e, ast.Name) for e in st.targets[0].elts)
                    and held[1] + 1 < len(held[0])):
                o, r = (e.id for e in st.targets[0].elts)
                want = ast.dump(ast.parse(f"if {o} == 'relocked':\n    return {r}").body[0])
                ok = ast.dump(held[0][held[1] + 1]) == want
        if not ok:
            bad.append(f"{FUNCTION}: the span's {name} call is not followed at once by "
                       "`if <outcome> == 'relocked': return <answer>`")
    return bad


def _span_start(fn):
    for st in fn.body:
        if isinstance(st, ast.While) and any(
                isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                and n.func.id == "_lock_snapshot_rows" for n in ast.walk(st)):
            return st.lineno
    return 0


def helper_violations(src, entries):
    tree = _tree(src)
    defs = _module_defs(tree)
    fn = _the_function(src)
    out = []
    for k, n, _e, ln in entries:
        if k != "call":
            continue
        if "." in n or n == "?":
            out.append(f"helpers: the awaited call {n} at line {ln} is by attribute; "
                       "the closure cannot follow it")
            continue
        if n not in defs:
            out.append(f"helpers: {n} (awaited at line {ln}) is not a module-level def of main.py")
            continue
        enders = _enders(n, defs)
        for g in sorted(enders & set(_RAISE_ONLY)):
            out.extend(f"helpers: {n} (awaited at line {ln}) reaches {g}, whose listed reason "
                       f"no longer holds: " + p
                       for p in _ends_exit(defs[g], allow_return=False) + _way_problems(n, g, defs))
        other = enders - set(_RAISE_ONLY)
        if not other:
            continue
        if n not in _LISTED:
            out.append(f"helpers: {n} (awaited at line {ln}) can end the transaction through "
                       f"{sorted(other)}; it is not a listed helper")
            continue
        out.extend("helpers: the listed helper's reason no longer holds: " + p
                   for p in _listed_problems(n, defs, fn))
    return out


# -- ORDER ADD 2: the session's name, methods and reach; transaction text -----

# A session, in a function of the closure: a parameter (of the function or of
# a def or lambda inside it) named `db`, or annotated AsyncSession.
_SESSION_NAME_MEASURE = (17, 8)  # (receivers, arguments) of `db` in the span, measured at 6bd762c3
_SESSION_METHODS = frozenset({"add", "begin_nested", "execute", "expire", "flush"})  # measured at 6bd762c3
# (function, form, reason) of every appearance of a session the closure does
# not follow, measured at 6bd762c3: one.
_REACH_EXCEPTIONS = (
    ("_team_lock_family_pick", "argument of _mrw_mod().series_holds",
     "main.py 57294 passes its session to match_report_window.series_holds "
     "(loaded by _mrw_mod, 59729), a module outside main.py: that function "
     "is one awaited SELECT of match_seat_holds (match_report_window.py "
     "85-89), with no commit, rollback or transaction text"),
)
_TXN_TEXT = re.compile(r"\s*(COMMIT|ROLLBACK|END|ABORT|BEGIN|START\s+TRANSACTION|SAVEPOINT"
                       r"|RELEASE|PREPARE\s+TRANSACTION)\b", re.IGNORECASE)
_TXN_TEXT_EXCEPTIONS = ()  # no hit at 6bd762c3
# (text of what is called: count) of every Call node of the span, measured at 6bd762c3
_SPAN_CALLS = {"(_mine['queue_type'] or 'auto').lower": 1, '(await db.execute(text(_cand_sql), dict(_cand_binds, only=None))).mappings': 1, '(await db.execute(text(_cand_sql), dict(_cand_binds, only=None))).mappings().all': 1, '(await db.execute(text(_cand_sql), dict(_cand_binds, only=_ids))).mappings': 1, '(await db.execute(text(_cand_sql), dict(_cand_binds, only=_ids))).mappings().all': 1, "(await db.execute(text(f'\\n            SELECT {_TEAM_CALLER_ROW_COLS}\\n              FROM team_queue tq\\n             WHERE tq.player_id = :pid\\n        '), {'pid': my_pid})).mappings": 1, "(await db.execute(text(f'\\n            SELECT {_TEAM_CALLER_ROW_COLS}\\n              FROM team_queue tq\\n             WHERE tq.player_id = :pid\\n        '), {'pid': my_pid})).mappings().first": 1, 'HTTPException': 2, 'RuntimeError': 1, 'TeamQueueMember': 2, 'TeamQueuePollResponse': 3, '_assert_no_service_subject': 1, '_balance_teams': 1, '_formation_lease_conflict': 1, '_identity_lock_many': 1, '_lease_acquire_many': 1, '_lock_snapshot_rows': 1, '_rules_for_members': 1, '_rules_json': 2, '_stamp_team_series_colors': 1, '_team_balance_rating': 2, '_team_resolve_live_family': 1, 'all_pairs.extend': 1, 'bool': 2, 'cnt_q.scalar': 1, 'datetime.now': 1, 'db.commit': 2, 'db.execute': 9, 'db.rollback': 6, 'dict': 2, 'float': 2, 'int': 2, 'len': 10, 'list': 5, 'me.get': 2, 'me_re.mappings': 1, 'me_re.mappings().first': 1, 'o.get': 2, 'peers_q.mappings': 1, 'peers_q.mappings().all': 1, 'pool.append': 1, 'print': 6, 'round': 2, 'sorted': 2, 'str': 1, 'team1_ids.append': 2, 'team2_ids.append': 2, 'text': 9, 'unassigned.append': 1, 'uuid_mod.uuid4': 1}


def _span_and_closure(src, name=FUNCTION):
    """(fn, span statements, defs, the closure's functions by name) or None."""
    fn = _the_function(src, name)
    if fn is None:
        return None
    k = [i for i, st in enumerate(fn.body) if isinstance(st, ast.While) and any(
        isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
        and n.func.id == "_lock_snapshot_rows" for n in ast.walk(st))]
    if len(k) != 1:
        return None
    span = fn.body[k[0]:]
    defs = _module_defs(_tree(src))
    helpers = {n.value.func.id for st in span for n in ast.walk(st)
               if isinstance(n, ast.Await) and isinstance(n.value, ast.Call)
               and isinstance(n.value.func, ast.Name) and n.value.func.id in defs}
    closure = set()
    for h in helpers:
        closure |= _closure(h, defs)
    return fn, span, defs, {f: defs[f] for f in sorted(closure)}


def session_name_measure(src):
    """(receivers, arguments, refused sentences) over every Name `db` of the
    span: the receiver of a directly awaited method call, or a direct
    positional argument of a directly awaited call by name."""
    got = _span_and_closure(src)
    if got is None:
        return 0, 0, ["session-name: the span is not read"]
    fn, span, defs, _cl = got
    par = _parents(fn)
    rec = arg = 0
    bad = []
    for st in span:
        for n in ast.walk(st):
            if not (isinstance(n, ast.Name) and n.id == "db"):
                continue
            p = par.get(n)
            call = par.get(p) if isinstance(p, ast.Attribute) else p
            aw = par.get(call)
            awaited = isinstance(call, ast.Call) and isinstance(aw, ast.Await) and aw.value is call
            if isinstance(p, ast.Attribute) and p.value is n and awaited and call.func is p:
                rec += 1
            elif (isinstance(p, ast.Call) and awaited and isinstance(p.func, ast.Name)
                  and any(a is n for a in p.args)):
                why = _binding_problem(fn.name, p, n, defs)
                if why is None:
                    arg += 1
                else:
                    bad.append(f"session-name: `db` at line {n.lineno}: {why}")
            else:
                bad.append(f"session-name: `db` at line {n.lineno} is neither the receiver of a "
                           "directly awaited method call nor a direct argument of a directly "
                           "awaited call by name")
    return rec, arg, bad


def _is_session_param(p):
    ann = p.annotation
    spelled = (ann.id if isinstance(ann, ast.Name) else
               ann.attr if isinstance(ann, ast.Attribute) else None)
    return p.arg == "db" or spelled == "AsyncSession"


def _session_names(fn):
    names = set()
    for n in ast.walk(fn):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            a = n.args
            for p in a.posonlyargs + a.args + a.kwonlyargs:
                if _is_session_param(p):
                    names.add(p.arg)
    return names


def _binding_problem(caller, call, n, defs):
    """None when the session `n`, a direct argument of `call` (a call by name),
    binds to a parameter of a module-level def of main.py that is itself a
    session by the definition; else the sentence naming caller, callee and
    what receives it."""
    callee = call.func.id
    if callee not in defs:
        return f"{caller} passes its session to {callee}, not a module-level def of main.py"
    a = defs[callee].args
    pos = a.posonlyargs + a.args
    p = None
    for i, x in enumerate(call.args):
        if x is n:
            if any(isinstance(y, ast.Starred) for y in call.args[:i]):
                return f"{caller} passes its session to {callee} after a starred argument"
            if i >= len(pos):
                return (f"{caller} passes its session to {callee}, whose "
                        + ("*args receives it" if a.vararg else "parameters end before it"))
            p = pos[i]
    if p is None:
        kw = [k for k in call.keywords if k.value is n]
        if len(kw) != 1 or kw[0].arg is None:
            return f"{caller} passes its session to {callee} in a shape the check does not read"
        named = {q.arg: q for q in a.args + a.kwonlyargs}
        if kw[0].arg not in named:
            return (f"{caller} passes its session to {callee} by keyword {kw[0].arg}, "
                    + ("which its **kwargs receives" if a.kwarg else "which it does not name"))
        p = named[kw[0].arg]
    if not _is_session_param(p):
        ann = ast.unparse(p.annotation) if p.annotation is not None else "none"
        return (f"{caller} passes its session to {callee}, whose parameter `{p.arg}` "
                f"(annotation: {ann}) is not a session by the definition")
    return None


def session_methods_found(src):
    """{(function, method)} of every method called on a session in the
    closure's functions, commit and rollback apart (their rules stand)."""
    got = _span_and_closure(src)
    if got is None:
        return None
    out = set()
    for f, d in got[3].items():
        names = _session_names(d)
        for n in ast.walk(d):
            if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                    and isinstance(n.func.value, ast.Name) and n.func.value.id in names
                    and n.func.attr not in _ENDS):
                out.add((f, n.func.attr))
    return out


def session_reach_found(src):
    """[(function, form, line)] of every appearance of a session name in the
    closure's functions other than the receiver of a called method of the
    frozen set (or commit / rollback) or an argument of a call by name to a
    module-level def of main.py."""
    got = _span_and_closure(src)
    if got is None:
        return None
    defs, out = got[2], []
    for f, d in got[3].items():
        names, par = _session_names(d), _parents(d)
        for n in ast.walk(d):
            if not (isinstance(n, ast.Name) and n.id in names):
                continue
            p = par.get(n)
            if (isinstance(p, ast.Attribute) and p.value is n and isinstance(par.get(p), ast.Call)
                    and par.get(p).func is p and p.attr in (_SESSION_METHODS | set(_ENDS))):
                continue
            if isinstance(p, ast.keyword):
                p = par.get(p)
            if (isinstance(p, ast.Call) and isinstance(p.func, ast.Name) and p.func.id in defs
                    and n is not p.func):
                why = _binding_problem(f, p, n, defs)
                if why is None:
                    continue
                out.append((f, f"argument where {why}", n.lineno))
                continue
            if isinstance(p, ast.Attribute) and p.value is n:
                form = f"receiver of .{p.attr}"
            elif isinstance(p, ast.Call) and n is not p.func:
                form = f"argument of {_dotted(p.func) or ast.unparse(p.func)}"
            else:
                form = f"{type(n.ctx).__name__} in {type(p).__name__}"
            out.append((f, form, n.lineno))
    return out


def txn_text_found(src):
    """[(function, text's first 40 characters, line)] of every string
    constant of the span or the closure's functions that starts with a
    transaction statement."""
    got = _span_and_closure(src)
    if got is None:
        return None
    fn, span, _defs, cl = got
    places = [(fn.name, st) for st in span] + [(f, d) for f, d in cl.items()]
    out = []
    for f, node in places:
        for n in ast.walk(node):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and _TXN_TEXT.match(n.value):
                out.append((f, n.value.strip()[:40], n.lineno))
    return out


def span_calls_found(src):
    """{the text of what a Call calls (ast.unparse of its func): count} over
    every Call node of the span, awaited or not, on any receiver."""
    got = _span_and_closure(src)
    if got is None:
        return None
    counts = {}
    for st in got[1]:
        for n in ast.walk(st):
            if isinstance(n, ast.Call):
                k = ast.unparse(n.func)
                counts[k] = counts.get(k, 0) + 1
    return counts


def add2_violations(src):
    """{'session-name', 'session-methods', 'session-reach', 'txn-text',
    'span-calls'}: sentences, every list empty when the five rules hold."""
    out = {"session-name": [], "session-methods": [], "session-reach": [], "txn-text": [],
           "span-calls": []}
    out["session-name"] = session_name_measure(src)[2]
    calls = span_calls_found(src)
    if calls is not None:
        for k in sorted(set(calls) | set(_SPAN_CALLS)):
            if k not in _SPAN_CALLS:
                out["span-calls"].append(f"span-calls: a new name is called in the span: {k} "
                                         f"({calls[k]} times)")
            elif k not in calls:
                out["span-calls"].append(f"span-calls: a frozen name is gone from the span: {k}")
            elif calls[k] != _SPAN_CALLS[k]:
                out["span-calls"].append(f"span-calls: {k} is called {calls[k]} times in the span, "
                                         f"frozen {_SPAN_CALLS[k]}")
    methods = session_methods_found(src)
    if methods is None:
        return {k: [f"{k}: the span is not read"] for k in out}
    for f, m in sorted(methods):
        if m not in _SESSION_METHODS:
            out["session-methods"].append(f"session-methods: {f} calls .{m} on its session, "
                                          "outside the frozen set")
    left = [(f, form) for f, form, _r in _REACH_EXCEPTIONS]
    for f, form, ln in session_reach_found(src):
        if (f, form) in left:
            left.remove((f, form))
        else:
            out["session-reach"].append(f"session-reach: {f} line {ln}: its session as {form}, "
                                        "which the closure does not follow")
    known = [(f, t) for f, t, _r in _TXN_TEXT_EXCEPTIONS]
    for f, t, ln in txn_text_found(src):
        if (f, t) in known:
            known.remove((f, t))
        else:
            out["txn-text"].append(f"txn-text: {f} line {ln}: a string starts with a "
                                   f"transaction statement: {t!r}")
    return out


# -- the peer count check before the matching's commit ------------------------

def check_violations(src, name=FUNCTION):
    """Sentences, empty when the check stands right before the matching's
    commit in its exact shape, right after the peer rows' list."""
    fn = _the_function(src, name)
    if fn is None:
        return [f"check: no single top-level async def named {name}"]
    body = fn.body
    gates = [i for i, st in enumerate(body) if _is_lease_gate(st)]
    commits = [i for i, st in enumerate(body) if _is_commit(st) and gates and i > gates[0]]
    if len(gates) != 1 or len(commits) != 1 or commits[0] < 3:
        return [f"check: {len(gates)} lease gates and {len(commits)} top-level commits after it"]
    c = commits[0]
    chk, lst, read = body[c - 1], body[c - 2], body[c - 3]
    out = []
    if not (isinstance(read, ast.Assign) and _reads_team_queue(read) and len(read.targets) == 1
            and isinstance(read.targets[0], ast.Name) and read.targets[0].id == "peers_q"):
        out.append(f"check: line {read.lineno} is not the peer read `peers_q = await db.execute(...)`")
    if ast.dump(lst) != ast.dump(ast.parse("peers = list(peers_q.mappings().all())").body[0]):
        out.append(f"check: line {lst.lineno} is not `peers = list(peers_q.mappings().all())`")
    if not isinstance(chk, ast.If):
        return out + [f"check: the statement before the commit (line {chk.lineno}) is not "
                      "the peer count check `if len(peers) != 3: raise ...`"]
    if ast.dump(chk.test) != ast.dump(ast.parse("len(peers) != 3", mode="eval").body):
        out.append(f"check: line {chk.lineno} does not test `len(peers) != 3`")
    if chk.orelse or len(chk.body) != 1 or not isinstance(chk.body[0], ast.Raise):
        return out + [f"check: the check at line {chk.lineno} is not exactly one raise"]
    exc = chk.body[0].exc
    count = ast.dump(ast.parse("len(peers)", mode="eval").body)
    if not (isinstance(exc, ast.Call) and isinstance(exc.func, ast.Name)
            and exc.func.id == "RuntimeError" and not exc.keywords and len(exc.args) == 1
            and isinstance(exc.args[0], ast.JoinedStr) and chk.body[0].cause is None
            and any(isinstance(v, ast.FormattedValue) and ast.dump(v.value) == count
                    for v in exc.args[0].values)):
        out.append(f"check: the raise at line {chk.body[0].lineno} is not "
                   "RuntimeError(f\"...{len(peers)}...\")")
    return out


def _main_src():
    with open(MAIN, encoding="utf-8") as fh:
        return fh.read()


def _main_violations():
    return violations(_main_src())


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


def test_span_the_whole_span_is_the_frozen_list_and_every_end_exits():
    v = span_violations(_main_src())
    assert v["span"] == [], ("(span) team_queue_poll from its retry loop to the matched "
                             "return", MAIN, v["span"])


def test_helpers_no_awaited_helper_of_the_span_ends_the_transaction_unlisted():
    v = span_violations(_main_src())
    assert v["helpers"] == [], ("(helpers) a helper awaited in the span can end the "
                                "transaction", MAIN, v["helpers"])


def test_check_the_peer_count_check_stands_before_the_commit():
    bad = check_violations(_main_src())
    assert bad == [], ("(check) not exactly three peer rows must end the request before "
                       "the matching's commit", MAIN, bad)


# -- mutants of main.py's text, in memory only --------------------------------

def _fn_span(src, name):
    tree = _tree(src)
    fn = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
          and n.name == name]
    assert len(fn) == 1, (name, len(fn))
    lines = src.split("\n")
    return lines, fn[0]


def _mutate(src, name, old, new):
    """`src` with `old` replaced by `new` once inside def `name`."""
    lines, fn = _fn_span(src, name)
    head = "\n".join(lines[:fn.lineno - 1])
    seg = "\n".join(lines[fn.lineno - 1:fn.end_lineno])
    tail = "\n".join(lines[fn.end_lineno:])
    assert seg.count(old) == 1, (name, old, seg.count(old))
    return head + "\n" + seg.replace(old, new) + "\n" + tail


_GATE_RAISE = ('        raise HTTPException(status_code=503, detail="admission_contended")\n'
               "    # Our own queue row's team")
_IDS_LINE = '        _ids = [c["player_id"] for c in cands]\n'
_LEASE_COMMENT = "    # Lease all four in the same transaction as the lock (migration 174).\n"


def _span_msgs(src):
    v = span_violations(src)
    return v["span"], v["helpers"]


def test_m1_a_commit_in_an_else_of_the_lease_gate_is_refused_by_the_span():
    src = _mutate(_main_src(), FUNCTION, _GATE_RAISE, _GATE_RAISE.replace(
        "\n    # Our own", "\n    else:\n        await db.commit()\n    # Our own"))
    span, _h = _span_msgs(src)
    assert any("differ from the frozen list" in m for m in span), span
    assert any("goes on: nothing follows it in its list" in m and "db.commit" in m
               for m in span), span


def test_m2_a_commit_at_top_level_before_the_gate_is_refused_by_the_span():
    src = _mutate(_main_src(), FUNCTION, _LEASE_COMMENT, "    await db.commit()\n" + _LEASE_COMMENT)
    span, _h = _span_msgs(src)
    assert any("differ from the frozen list" in m for m in span), span
    assert any("goes on: its list awaits after it" in m and "db.commit" in m for m in span), span


def test_m3_a_rollback_in_the_loop_whose_list_goes_on_is_refused_by_the_span():
    src = _mutate(_main_src(), FUNCTION, _IDS_LINE, _IDS_LINE + "        await db.rollback()\n")
    span, _h = _span_msgs(src)
    assert any("differ from the frozen list" in m for m in span), span
    assert any("goes on: its list awaits after it" in m and "db.rollback" in m
               for m in span), span


def _plant_in_lease_helper(line):
    """main.py's text with `line` planted before _lease_acquire_many's last statement."""
    lines, fn = _fn_span(_main_src(), "_lease_acquire_many")
    last = fn.body[-1]
    lines.insert(last.lineno - 1, " " * last.col_offset + line)
    return "\n".join(lines)


def test_m4_a_commit_in_the_lease_helper_is_refused_by_the_helpers_rule():
    span, helpers = _span_msgs(_plant_in_lease_helper("await db.commit()"))
    assert span == [], span
    assert any("_lease_acquire_many" in m and "it is not a listed helper" in m
               for m in helpers), helpers


_GATE_TAIL = 'from None\n        raise\n    if missing_player:\n'


def _gate_refused(src):
    span, helpers = _span_msgs(src)
    assert span == [], span
    assert any("reaches _lease_admission_gate, whose listed reason no longer holds" in m
               and "_lease_admission_gate: the end at line" in m for m in helpers), helpers


def test_g1_the_lease_gate_handler_returning_instead_of_raising_is_refused():
    _gate_refused(_mutate(_main_src(), "_lease_admission_gate", _GATE_TAIL,
                          'from None\n        return False, None\n    if missing_player:\n'))


def test_g2_a_rollback_before_the_lease_gate_missing_player_return_is_refused():
    _gate_refused(_mutate(_main_src(), "_lease_admission_gate", "    if missing_player:\n",
                          "    if missing_player:\n        await db.rollback()\n"))


_CLEAN4 = {"session-name": [], "session-methods": [], "session-reach": [], "txn-text": [],
           "span-calls": []}


def _all_clean(src, span_calls=()):
    # span-calls freezes every Call node of the span by the text of what it
    # calls, so a control that adds a call or renames a name inside a called
    # text is refused by it on purpose: such a control names the exact
    # refusals it must cause, and every other rule must stay clean.
    assert span_violations(src) == {"span": [], "helpers": []}
    assert violations(src) == {"shape": [], "a": [], "b": []}
    assert add2_violations(src) == dict(_CLEAN4, **{"span-calls": list(span_calls)})


def test_c1_a_comment_and_a_blank_line_in_the_span_stay_clean():
    _all_clean(_mutate(_main_src(), FUNCTION, _IDS_LINE,
                       _IDS_LINE + "        # a planted comment\n\n"))


def test_c2_a_local_name_in_a_called_text_renamed_is_refused_by_span_calls_alone():
    lines, fn = _fn_span(_main_src(), FUNCTION)
    seg = "\n".join(lines[fn.lineno - 1:fn.end_lineno])
    assert len(re.findall(r"\b_mine\b", seg)) >= 2, "the planted rename needs `_mine`"
    seg = re.sub(r"\b_mine\b", "_mine_planted", seg)
    _all_clean("\n".join(lines[:fn.lineno - 1] + [seg] + lines[fn.end_lineno:]),
               span_calls=[
                   "span-calls: a frozen name is gone from the span: "
                   "(_mine['queue_type'] or 'auto').lower",
                   "span-calls: a new name is called in the span: "
                   "(_mine_planted['queue_type'] or 'auto').lower (1 times)"])


def test_c3_a_row_passed_to_a_call_that_is_not_awaited_is_refused_by_span_calls_alone():
    _all_clean(_mutate(_main_src(), FUNCTION, _IDS_LINE,
                       _IDS_LINE + "        _planted = list(cands)\n"),
               span_calls=["span-calls: list is called 6 times in the span, frozen 5"])


# -- ORDER ADD 2: the four rules on main.py, and their mutants -----------------

def test_session_name_every_db_of_the_span_is_an_awaited_receiver_or_argument():
    rec, arg, bad = session_name_measure(_main_src())
    assert bad == [], ("session-name", MAIN, bad)
    assert (rec, arg) == _SESSION_NAME_MEASURE, (rec, arg)


def test_session_methods_the_closure_calls_only_the_frozen_methods_on_a_session():
    v = add2_violations(_main_src())
    assert v["session-methods"] == [], v["session-methods"]


def test_session_reach_a_session_goes_only_where_the_closure_follows():
    v = add2_violations(_main_src())
    assert v["session-reach"] == [], v["session-reach"]


def test_txn_text_no_string_of_the_span_or_closure_starts_a_transaction_statement():
    v = add2_violations(_main_src())
    assert v["txn-text"] == [], v["txn-text"]


_ANSWER_READ = "    # Our own queue row's team"
_FIRST_READ_SQL = '"""SELECT team_assigned, matched_at FROM team_queue WHERE player_id = :pid"""'


def _frozen_list_kept(src):
    span, _h = _span_msgs(src)
    assert not any("differ from the frozen list" in m for m in span), span


def test_m5_a_commit_started_without_an_await_is_refused_by_session_name():
    src = _mutate(_main_src(), FUNCTION, _ANSWER_READ,
                  "    asyncio.ensure_future(db.commit())\n" + _ANSWER_READ)
    _frozen_list_kept(src)
    v = add2_violations(src)
    assert any("session-name: `db` at line" in m for m in v["session-name"]), v
    assert any("new name is called in the span: asyncio.ensure_future" in m
               for m in v["span-calls"]), v


_LOOP_HEAD = "    _form_left = max(_form_left, 1)\n"


def test_m9_a_second_name_for_the_session_bound_before_the_span_is_refused_by_span_calls():
    src = _mutate(_main_src(), FUNCTION, _LOOP_HEAD, "    d2 = db\n" + _LOOP_HEAD)
    src = _mutate(src, FUNCTION, _ANSWER_READ,
                  "    asyncio.ensure_future(d2.commit())\n" + _ANSWER_READ)
    _frozen_list_kept(src)
    v = add2_violations(src)
    assert v["session-name"] == [], v["session-name"]
    assert any("new name is called in the span: d2.commit" in m for m in v["span-calls"]), v
    assert any("new name is called in the span: asyncio.ensure_future" in m
               for m in v["span-calls"]), v


def test_span_calls_every_call_of_the_span_is_the_frozen_table():
    v = add2_violations(_main_src())
    assert v["span-calls"] == [], v["span-calls"]


def test_m6_a_close_on_the_session_in_the_lease_helper_is_refused_by_session_methods():
    bad = add2_violations(_plant_in_lease_helper("await db.close()"))["session-methods"]
    assert any("_lease_acquire_many calls .close" in m for m in bad), bad


def test_m7_the_session_passed_by_attribute_in_the_lease_helper_is_refused_by_session_reach():
    bad = add2_violations(_plant_in_lease_helper("await _x.helper(db)"))["session-reach"]
    assert any("_lease_acquire_many" in m and "argument of _x.helper" in m for m in bad), bad


def test_m8_commit_as_the_first_answer_read_text_is_refused_by_txn_text():
    src = _mutate(_main_src(), FUNCTION, _FIRST_READ_SQL, '"COMMIT"')
    _frozen_list_kept(src)
    bad = add2_violations(src)["txn-text"]
    assert any("txn-text: team_queue_poll" in m and "'COMMIT'" in m for m in bad), bad


_CHECK_IF = "    if len(peers) != 3:\n"


def _check_base():
    src = _main_src()
    assert check_violations(src) == [], "the check mutants need the check in main.py"
    return src


def test_check_mutant_the_check_removed_is_refused():
    src = _check_base()
    lines, fn = _fn_span(src, FUNCTION)
    seg = "\n".join(lines[fn.lineno - 1:fn.end_lineno])
    at = seg.index(_CHECK_IF)
    end = seg.index("\n", seg.index("raise RuntimeError(", at)) + 1
    mutant = "\n".join(lines[:fn.lineno - 1] + [seg[:at] + seg[end:]] + lines[fn.end_lineno:])
    bad = check_violations(mutant)
    assert any("is not the peer count check" in m for m in bad), bad


def test_check_mutant_three_made_two_is_refused():
    src = _mutate(_check_base(), FUNCTION, _CHECK_IF, "    if len(peers) != 2:\n")
    bad = check_violations(src)
    assert any("does not test `len(peers) != 3`" in m for m in bad), bad


def test_check_mutant_the_raise_made_a_print_is_refused():
    src = _mutate(_check_base(), FUNCTION, "        raise RuntimeError(", "        print(")
    bad = check_violations(src)
    assert any("is not exactly one raise" in m for m in bad), bad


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
    for src in (other_return, "async def team_queue_poll(db):\n    return None\n"):
        assert span_violations(src)["span"], src


# -- the binding: a session passed by name lands on a session parameter --------

def _rename_session_param(src, name, new):
    """`src` with def `name`'s parameter `db: AsyncSession` renamed `new`, with
    no annotation, in its def line and body."""
    lines, fn = _fn_span(src, name)
    head = "\n".join(lines[:fn.lineno - 1])
    seg = "\n".join(lines[fn.lineno - 1:fn.end_lineno])
    tail = "\n".join(lines[fn.end_lineno:])
    nodes = sum(1 for n in ast.walk(fn) if (isinstance(n, ast.Name) and n.id == "db")
                or (isinstance(n, ast.arg) and n.arg == "db"))
    assert len(re.findall(r"\bdb\b", seg)) == nodes, (name, "a `db` outside the syntax")
    assert seg.count("db: AsyncSession") == 1, name
    seg = re.sub(r"\bdb\b", new, seg.replace("db: AsyncSession", new, 1))
    return head + "\n" + seg + "\n" + tail


def test_m10_a_closure_helper_session_parameter_renamed_is_refused_by_session_reach():
    v = add2_violations(_rename_session_param(_main_src(), "_lock_queue_rows_ordered", "sess"))
    assert any("_lock_snapshot_rows passes its session to _lock_queue_rows_ordered, whose "
               "parameter `sess` (annotation: none) is not a session" in m
               for m in v["session-reach"]), v


def test_m11_a_span_helper_session_parameter_renamed_is_refused_by_session_name():
    v = add2_violations(_rename_session_param(_main_src(), "_lock_snapshot_rows", "sess"))
    assert any("team_queue_poll passes its session to _lock_snapshot_rows, whose "
               "parameter `sess` (annotation: none) is not a session" in m
               for m in v["session-name"]), v
    assert v["span-calls"] == [], v["span-calls"]


def test_m12_a_session_after_a_starred_argument_in_a_closure_call_is_refused():
    v = add2_violations(_mutate(_main_src(), "_lease_acquire_many",
                                "await _lease_acquire(db, pid,", "await _lease_acquire(*(), db, pid,"))
    assert any("_lease_acquire_many passes its session to _lease_acquire after a starred "
               "argument" in m for m in v["session-reach"]), v


def test_m13_a_session_after_a_starred_argument_in_a_span_call_is_refused():
    v = add2_violations(_mutate(_main_src(), FUNCTION,
                                "            db, team1_ids + team2_ids,",
                                "            *(), db, team1_ids + team2_ids,"))
    assert any("team_queue_poll passes its session to _lease_acquire_many after a starred "
               "argument" in m for m in v["session-name"]), v
    assert v["span-calls"] == [], v["span-calls"]


def test_c4_today_every_session_passed_by_name_binds_to_a_session_and_all_rules_are_clean():
    _all_clean(_main_src())


# -- ORDER ADD 4: nothing between a listed end and the request's end stops the raise --

_GATE_LAST = "    return (all(str(hold_id) in allowed_holds for hold_id in holds), ctx_now)"
_GATE_ENDER = "_lease_admission_gate"
_WAY_CALL = "        await _lease_acquire(db, pid, mode, group_id, ttl_seconds,"
_RELOCK_CALL = "    resp = await _team_relock_existing_series("


def _line_of(src, name, text):
    """The line number of the one line of def `name` that reads `text`."""
    lines, fn = _fn_span(src, name)
    seg = lines[fn.lineno - 1:fn.end_lineno]
    assert sum(1 for x in seg if x == text) == 1, (name, text)
    return fn.lineno + seg.index(text)


def _before_gate_return(planted):
    """main.py's text with `planted` standing just before the gate's last return."""
    return _mutate(_main_src(), _GATE_ENDER, _GATE_LAST, planted + _GATE_LAST)


def _gate_says(src, *parts):
    _span, helpers = _span_msgs(src)
    assert any(f"reaches {_GATE_ENDER}, whose listed reason no longer holds" in m
               and all(p in m for p in parts) for m in helpers), helpers
    return helpers


def test_r1_the_reviewer_try_that_swallows_the_raise_after_a_commit_is_refused():
    at = _line_of(_main_src(), _GATE_ENDER, _GATE_LAST)
    src = _before_gate_return("    try:\n        await db.commit()\n"
                              "        raise RuntimeError(\"planted\")\n"
                              "    except RuntimeError:\n        pass\n")
    _gate_says(src, f"{_GATE_ENDER}: the end at line {at + 1} stands in the body of a try "
                    f"(line {at}) whose handler at line {at + 3} does not leave by a raise")


def test_r2_a_try_further_up_that_swallows_the_raise_is_refused():
    at = _line_of(_main_src(), _GATE_ENDER, _GATE_LAST)
    src = _before_gate_return("    try:\n        try:\n            await db.commit()\n"
                              "            raise RuntimeError(\"planted\")\n"
                              "        except KeyError:\n            raise\n"
                              "    except RuntimeError:\n        pass\n")
    helpers = _gate_says(src, f"stands in the body of a try (line {at}) whose handler at line "
                              f"{at + 6} does not leave by a raise")
    assert not any(f"a try (line {at + 1})" in m for m in helpers), helpers


def test_r3_a_finally_that_returns_after_the_end_is_refused():
    at = _line_of(_main_src(), _GATE_ENDER, _GATE_LAST)
    src = _before_gate_return("    try:\n        await db.commit()\n"
                              "        raise RuntimeError(\"planted\")\n"
                              "    finally:\n        return False, ctx_now\n")
    _gate_says(src, f"stands in a try (line {at}) whose finally holds a return (line {at + 4})")


def test_r4_a_with_that_holds_the_end_is_refused():
    at = _line_of(_main_src(), _GATE_ENDER, _GATE_LAST)
    src = _before_gate_return("    with contextlib.suppress(RuntimeError):\n"
                              "        await db.commit()\n"
                              "        raise RuntimeError(\"planted\")\n")
    _gate_says(src, f"stands in a with (line {at}) whose context "
                    "contextlib.suppress(RuntimeError) is not in the frozen list")


def test_r5_the_end_in_a_nested_def_is_refused():
    at = _line_of(_main_src(), _GATE_ENDER, _GATE_LAST)
    src = _before_gate_return("    async def _planted():\n        await db.commit()\n"
                              "        raise RuntimeError(\"planted\")\n")
    _gate_says(src, f"the end at line {at + 1} stands inside a nested def (line {at})")


def test_r5b_a_decorator_on_the_ender_is_refused():
    src = _mutate(_main_src(), _GATE_ENDER, "async def _lease_admission_gate(",
                  "@_planted_retry\nasync def _lease_admission_gate(")
    _gate_says(src, f"{_GATE_ENDER}: it carries a decorator")


def test_r6_a_with_on_the_way_to_the_ender_is_refused():
    at = _line_of(_main_src(), "_lease_acquire_many", _WAY_CALL)
    src = _mutate(_main_src(), "_lease_acquire_many", _WAY_CALL,
                  "        with contextlib.suppress(HTTPException):\n    " + _WAY_CALL)
    _gate_says(src, f"_lease_acquire_many: the call of _lease_acquire at line {at + 1}, which "
                    f"reaches {_GATE_ENDER}, stands in a with (line {at}) whose context "
                    "contextlib.suppress(HTTPException) is not in the frozen list")


def test_r6b_a_with_around_the_relock_call_is_refused():
    at = _line_of(_main_src(), "_team_resolve_live_family", _RELOCK_CALL)
    src = _mutate(_main_src(), "_team_resolve_live_family", _RELOCK_CALL,
                  "    with contextlib.suppress(HTTPException):\n    " + _RELOCK_CALL)
    _span, helpers = _span_msgs(src)
    assert any("the listed helper's reason no longer holds: _team_resolve_live_family: the "
               f"call of _team_relock_existing_series at line {at + 1}, which reaches "
               f"_team_relock_existing_series, stands in a with (line {at}) whose context "
               "contextlib.suppress(HTTPException) is not in the frozen list" in m
               for m in helpers), helpers


def test_r7_a_with_in_the_span_is_refused():
    at = _line_of(_main_src(), FUNCTION, _LEASE_COMMENT.rstrip("\n"))
    src = _mutate(_main_src(), FUNCTION, _LEASE_COMMENT,
                  "    with contextlib.suppress(Exception):\n        pass\n" + _LEASE_COMMENT)
    span, _helpers = _span_msgs(src)
    assert (f"span: a with at line {at} in the span whose context "
            "contextlib.suppress(Exception) is not in the frozen list") in span, span


def test_r8_a_call_on_the_way_handed_to_gather_instead_of_awaited_is_refused():
    src = _main_src()
    at = _line_of(src, "_lease_acquire_many", _WAY_CALL)
    lines, _fn = _fn_span(src, "_lease_acquire_many")
    nxt = lines[at]
    assert nxt.rstrip().endswith("_gate_held=True)"), nxt
    planted = ("        await asyncio.gather(" + _WAY_CALL.strip()[len("await "):] + "\n"
               + nxt + ", return_exceptions=True)")
    src = _mutate(src, "_lease_acquire_many", _WAY_CALL + "\n" + nxt, planted)
    _gate_says(src, f"_lease_acquire_many: the call of _lease_acquire at line {at}, which "
                    f"reaches {_GATE_ENDER}, is not awaited where it stands")


def test_r8b_a_function_on_the_way_handed_on_by_name_is_refused():
    at = _line_of(_main_src(), "_lease_acquire_many", _WAY_CALL)
    src = _mutate(_main_src(), "_lease_acquire_many", _WAY_CALL,
                  "        _planted = _lease_acquire\n" + _WAY_CALL)
    _gate_says(src, f"_lease_acquire_many: _lease_acquire at line {at}, which reaches "
                    f"{_GATE_ENDER}, is handed on by name, not called where it stands")

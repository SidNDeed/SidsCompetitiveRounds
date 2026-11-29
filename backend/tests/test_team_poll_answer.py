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
      inside it.
  (helpers) Every function awaited by name in the span is free of commit and
      rollback over the closure of calls by name in main.py (module-level
      defs; `.commit(` / `.rollback(` on any receiver), except the helpers
      _LISTED names, each with its reason, and each reason is checked on the
      code: a listed helper whose reason no longer holds is refused. An
      awaited call by attribute in the span is refused (the closure cannot
      follow it).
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

A shape the check does not read is refused, never skipped. TPA_MAIN_SRC, when
set, names the file to read instead of backend/api/main.py: the control and
the mutant run this file against copies. The mutants below change main.py's
text in memory only.
"""
import ast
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

# Helpers awaited in the span that can end the transaction, each with the
# reason the poll is not answered after that end; _listed_problems checks it.
_LISTED = {
    "_identity_lock_many": (
        "rolls back (main.py 19252) only in its `except` arm, whose statement "
        "list ends in raise HTTPException(503, 'queue_contended') (19258): the "
        "poll ends there, and nothing else it reaches by name ends the "
        "transaction"),
    "_team_resolve_live_family": (
        "ends the transaction only through _team_relock_existing_series "
        "(rollback 57424 then raise; commit 57467 then return), which it calls "
        "once (57367) and whose answer it returns at once as ('relocked', resp) "
        "(57370); the poll returns that answer at once on 'relocked' "
        "(55520-55521)"),
}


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
    fns = [n for n in ast.parse(src).body
           if isinstance(n, ast.AsyncFunctionDef) and n.name == name]
    return fns[0] if len(fns) == 1 else None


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


def _module_defs(tree):
    return {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}


def _direct_ends(fn):
    return [n for n in ast.walk(fn) if isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute) and n.func.attr in _ENDS]


def _closure(name, defs):
    seen, todo = set(), [name]
    while todo:
        f = todo.pop()
        if f in seen or f not in defs:
            continue
        seen.add(f)
        todo.extend(n.func.id for n in ast.walk(defs[f]) if isinstance(n, ast.Call)
                    and isinstance(n.func, ast.Name) and n.func.id in defs)
    return seen


def _enders(name, defs):
    return {f for f in _closure(name, defs) if _direct_ends(defs[f])}


def _ends_exit(fn, allow_return):
    """Sentences for each transaction end in `fn` that is not a statement of
    its own followed, await-free, by a raise (or a return when allowed) that
    ends its list, or that stands inside a try."""
    par = _parents(fn)
    bad = []
    for call in _direct_ends(fn):
        aw = par.get(call)
        stmt = par.get(aw)
        held = _holding_list(stmt, par) if isinstance(stmt, ast.Expr) else None
        if not isinstance(aw, ast.Await) or held is None:
            bad.append(f"{fn.name}: the end at line {call.lineno} is not a statement of its own")
            continue
        lst, i = held
        rest = lst[i + 1:]
        exits = (ast.Raise, ast.Return) if allow_return else (ast.Raise,)
        if not rest or any(_await_like(s) for s in rest) or not isinstance(rest[-1], exits):
            bad.append(f"{fn.name}: the end at line {call.lineno} is not followed, "
                       f"await-free, by its list's {'return or ' if allow_return else ''}raise")
    return bad


def _listed_problems(name, defs, src_fn):
    """The reason _LISTED gives for `name`, checked on the code."""
    bad = []
    if name == "_identity_lock_many":
        if _enders(name, defs) != {name}:
            bad.append(f"{name}: it reaches other ends {sorted(_enders(name, defs) - {name})}")
        bad.extend(_ends_exit(defs[name], allow_return=False))
        return bad
    if name == "_team_resolve_live_family":
        relock = "_team_relock_existing_series"
        res = defs[name]
        if _direct_ends(res):
            bad.append(f"{name}: it ends the transaction itself")
        if _enders(name, defs) != {relock}:
            bad.append(f"{name}: the ends it reaches are {sorted(_enders(name, defs))}, "
                       f"not {relock} alone")
        if relock not in defs:
            return bad + [f"{relock} is not defined in main.py"]
        if _enders(relock, defs) != {relock}:
            bad.append(f"{relock}: it reaches other ends")
        bad.extend(_ends_exit(defs[relock], allow_return=True))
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
    return [f"{name}: listed with no check"]


def _span_start(fn):
    for st in fn.body:
        if isinstance(st, ast.While) and any(
                isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                and n.func.id == "_lock_snapshot_rows" for n in ast.walk(st)):
            return st.lineno
    return 0


def helper_violations(src, entries):
    tree = ast.parse(src)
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
        if not enders:
            continue
        if n not in _LISTED:
            out.append(f"helpers: {n} (awaited at line {ln}) can end the transaction through "
                       f"{sorted(enders)}; it is not a listed helper")
            continue
        out.extend("helpers: the listed helper's reason no longer holds: " + p
                   for p in _listed_problems(n, defs, fn))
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
    tree = ast.parse(src)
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


def test_m4_a_commit_in_the_lease_helper_is_refused_by_the_helpers_rule():
    src = _main_src()
    lines, fn = _fn_span(src, "_lease_acquire_many")
    last = fn.body[-1]
    lines.insert(last.lineno - 1, " " * last.col_offset + "await db.commit()")
    span, helpers = _span_msgs("\n".join(lines))
    assert span == [], span
    assert any("_lease_acquire_many" in m and "it is not a listed helper" in m
               for m in helpers), helpers


def test_c1_a_comment_and_a_blank_line_in_the_span_stay_clean():
    src = _mutate(_main_src(), FUNCTION, _IDS_LINE, _IDS_LINE + "        # a planted comment\n\n")
    assert span_violations(src) == {"span": [], "helpers": []}
    assert violations(src) == {"shape": [], "a": [], "b": []}


def test_c2_a_local_name_of_the_span_renamed_stays_clean():
    lines, fn = _fn_span(_main_src(), FUNCTION)
    seg = "\n".join(lines[fn.lineno - 1:fn.end_lineno])
    assert len(re.findall(r"\b_mine\b", seg)) >= 2, "the planted rename needs `_mine`"
    seg = re.sub(r"\b_mine\b", "_mine_planted", seg)
    src = "\n".join(lines[:fn.lineno - 1] + [seg] + lines[fn.end_lineno:])
    assert span_violations(src) == {"span": [], "helpers": []}
    assert violations(src) == {"shape": [], "a": [], "b": []}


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

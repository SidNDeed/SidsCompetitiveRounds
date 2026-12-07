"""HELD-REPORTS-2: the held report's recommendation (the held-report advice table, as ruled
2026-12-07). Static: reads main.py's text and calls the pure
functions; no database.

T1 THE CENSUS. Every (can_accept, can_credit, blocked_key) the held-report list can answer, found from the
verdict's own text (_qapply_verdict, its nested no() and blocked(), and the helpers it calls for a key) and from
the two fallbacks (the list's and D1's). Every answer meets EXACTLY ONE row of _QAPPLY_RECOMMEND, no two rows
overlap, and every key a row names is answered. Row 10 (_QAPPLY_RECOMMEND_OTHER) is left for combinations the
census shows cannot occur. Three mutants, each red for its named reason: a key taken out of its row, a new
no("...") literal added to the verdict with no row, and two rows made to overlap. Three more on the census's
own reading: a key dropped from its own helper only, a verdict return it cannot read refused, and D1's fallback
read field by field. THE ONE RULE (round 2): a reader that meets a shape it does not read refuses and names the
site; it never skips and never assumes. A skip stands only with its proof (a call site's `is not None`, a
helper's own condition read, a language rule), and five planted edits are each refused by name.
T2 The key helpers beside the text helpers: the key's sentence is the text helper's sentence over every case.
T3 Every recommend_why is at most 140 characters (the digest cuts at QDIG_BLOCKED_MAX), with no number, brace,
bracket or double quote. Mutant: one sentence made longer.
T4 The list row's three new keys repeat no existing key name, and their values are strings.
"""

import ast
import os

import pytest

import main

HERE = os.path.dirname(os.path.abspath(__file__))
MAIN_SRC = os.path.join(HERE, "..", "api", "main.py")
UNCHECKED = "unchecked"
EXPECTED_ANSWERS = 34
OLD_ROW_KEYS = ("id", "mode", "reason", "score", "http_status", "created_at", "player_names", "room", "status",
                "can_accept", "accept_blocked_reason", "can_credit")
NEW_ROW_KEYS = ("blocked_key", "recommend", "recommend_why")
FOUR_FIELDS = ("can_accept", "accept_blocked_reason", "can_credit", "blocked_key")


def _src():
    with open(MAIN_SRC, encoding="utf-8") as fh:
        return fh.read()


class Unresolved(Exception):
    pass


def _own_returns(fn):
    """Returns of fn itself, not of functions nested in it."""
    out, stack = [], list(fn.body)
    while stack:
        n = stack.pop()
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        if isinstance(n, ast.Return):
            out.append(n)
        stack.extend(ast.iter_child_nodes(n))
    return out


def _binds(scope, name, param=False):
    """Every binding of name in scope's OWN body, as [(statement, value)]: `name = value`, and `a, name = x, value`
    read pairwise. A function nested in scope is its own scope (blocked()'s `key` is not the verdict's `key`), and
    a comprehension's variable is its own; a nested `nonlocal` or `global` of name is refused. Any other form that
    binds name (a parameter, `+=`, an annotation, `:=`, a loop or `with` or `except` target, an import, a `del`,
    a tuple bound from no tuple) is refused, so a value is never missed without a sign (HELD-REPORTS-2 round 2).
    With param, name is the parameter being read and only its rebinding counts."""
    a = scope.args
    if not param and name in [x.arg for x in a.posonlyargs + a.args + a.kwonlyargs] + [x.arg for x in (a.vararg, a.kwarg) if x]:
        raise Unresolved("name %s is a parameter of %s (line %d)" % (name, scope.name, scope.lineno))
    out, stack = [], list(scope.body)
    while stack:
        n = stack.pop()
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            for m in ast.walk(n):
                if isinstance(m, (ast.Nonlocal, ast.Global)) and name in m.names:
                    raise Unresolved("name %s is rebound from a nested function at line %d" % (name, m.lineno))
            continue
        if isinstance(n, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            for m in ast.walk(n):
                if isinstance(m, ast.NamedExpr) and m.target.id == name:
                    raise Unresolved("name %s is bound by := at line %d" % (name, m.lineno))
            continue
        if isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name) and t.id == name:
                    out.append((n, n.value))
                elif isinstance(t, (ast.Tuple, ast.List)) and any(isinstance(e, ast.Name) and e.id == name
                                                                  for e in ast.walk(t)):
                    if not (isinstance(n.value, (ast.Tuple, ast.List)) and len(n.value.elts) == len(t.elts)
                            and all(isinstance(e, ast.Name) for e in t.elts)):
                        raise Unresolved("name %s is bound from no matching tuple at line %d" % (name, n.lineno))
                    out.extend((n, v) for e, v in zip(t.elts, n.value.elts) if e.id == name)
        elif isinstance(n, (ast.AugAssign, ast.AnnAssign, ast.NamedExpr)) and isinstance(n.target, ast.Name) \
                and n.target.id == name:
            raise Unresolved("name %s is bound by %s at line %d" % (name, type(n).__name__, n.lineno))
        elif isinstance(n, (ast.For, ast.AsyncFor, ast.withitem, ast.Delete)) and any(
                isinstance(e, ast.Name) and e.id == name
                for t in ([n.target] if isinstance(n, (ast.For, ast.AsyncFor)) else
                          [n.optional_vars] if isinstance(n, ast.withitem) else n.targets) if t is not None
                for e in ast.walk(t)):
            raise Unresolved("name %s is bound by a %s at line %d" % (name, type(n).__name__,
                                                                     getattr(n, "lineno", scope.lineno)))
        elif isinstance(n, ast.ExceptHandler) and n.name == name:
            raise Unresolved("name %s is bound by an except clause at line %d" % (name, n.lineno))
        elif isinstance(n, (ast.Import, ast.ImportFrom)) and name in [(x.asname or x.name) for x in n.names]:
            raise Unresolved("name %s is bound by an import at line %d" % (name, n.lineno))
        stack.extend(ast.iter_child_nodes(n))
    return out


class _Resolver:
    """The values an expression can yield: string constants and None, conditionals, `or`, awaits, names bound
    in the scope (_binds), and calls of module functions (their returns, a bare return being None). None is KEPT
    as a value: only a call site that proves it away removes it. Any other form is Unresolved."""

    def __init__(self, funcs):
        self.funcs, self.memo = funcs, {}

    def assigns(self, scope, name):
        return [v for _s, v in _binds(scope, name)]

    def returns(self, fname):
        if fname not in self.memo:
            self.memo[fname] = None   # in progress: a recursive call is refused, never read as empty
            got = set()
            for r in _own_returns(self.funcs[fname]):
                got |= {None} if r.value is None else self.values(r.value, self.funcs[fname])
            self.memo[fname] = got
        if self.memo[fname] is None:
            raise Unresolved("%s is reached again while its returns are read" % fname)
        return self.memo[fname]

    def values(self, node, scope):
        if isinstance(node, ast.Constant):
            if node.value is None or isinstance(node.value, str):
                return {node.value}
            raise Unresolved("constant %r at line %d" % (node.value, node.lineno))
        if isinstance(node, ast.IfExp):
            return self.values(node.body, scope) | self.values(node.orelse, scope)
        if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or):
            # `a or b` yields a only when a is true: a None or "" from an operand before the last is passed over.
            out = set()
            for i, x in enumerate(node.values):
                got = self.values(x, scope)
                out |= got if i == len(node.values) - 1 else {s for s in got if s}
            return out
        if isinstance(node, ast.Await):
            return self.values(node.value, scope)
        if isinstance(node, ast.Name):
            vals = self.assigns(scope, node.id)
            if not vals:
                raise Unresolved("name %s at line %d has no assignment in %s" % (node.id, node.lineno, scope.name))
            return set().union(*[self.values(v, scope) for v in vals])
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in self.funcs:
            return self.returns(node.func.id)
        raise Unresolved("form %s at line %d" % (ast.dump(node)[:80], getattr(node, "lineno", 0)))


def _guarded(v, call, name):
    """True when call is the one statement `return <call>` of an `if <name> is not None:` with no else, in v: the
    call site's proof that a None in name's values never reaches the call."""
    return any(isinstance(n, ast.If) and ast.unparse(n.test) == "%s is not None" % name and not n.orelse
               and len(n.body) == 1 and isinstance(n.body[0], ast.Return) and n.body[0].value is call
               for n in ast.walk(v))


def _key_only_when(fn, key, test, res):
    """The proof behind a claim's dropped key: fn yields key only from `if <test>: return '<key>'`, a statement of
    its own body, with the test's name fn's first parameter, never rebound. Any other form is refused."""
    first = fn.args.args[0].arg if fn.args.args else None
    if first is None or _binds(fn, first, param=True):
        raise Unresolved("%s's first parameter is missing or rebound (line %d)" % (fn.name, fn.lineno))
    allowed = [s.body[0] for s in fn.body if isinstance(s, ast.If) and ast.unparse(s.test) == test % first
               and not s.orelse and len(s.body) == 1 and isinstance(s.body[0], ast.Return)
               and isinstance(s.body[0].value, ast.Constant) and s.body[0].value.value == key]
    yields = [r for r in _own_returns(fn) if key in ({None} if r.value is None else res.values(r.value, fn))]
    if not allowed or any(r not in allowed for r in yields):
        raise Unresolved("%s yields %r under a condition the census does not read (line %d)"
                         % (fn.name, key, next((r.lineno for r in yields if r not in allowed), fn.lineno)))


def _nested(fn, name):
    hits = [n for n in ast.walk(fn) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name]
    if len(hits) != 1:
        raise Unresolved("%s: %d nested functions named %s" % (fn.name, len(hits), name))
    return hits[0]


def census(src):
    """{(can_accept, can_credit, blocked_key): [lines]} and the claims [(text, held)], from main.py's text."""
    tree = ast.parse(src)
    funcs = {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    # The two tables the census reads, each bound once at the top level to a dict of string constants and never
    # written into anywhere (a subscript store or del, a mutating method, a `global` rebinding): else refused.
    dicts = {}
    for name in ("_QAPPLY_TEXTS", "_QAPPLY_CHECK_TEXT"):
        tops = [n for n in tree.body if isinstance(n, (ast.Assign, ast.AnnAssign, ast.AugAssign))
                and any(isinstance(e, ast.Name) and e.id == name
                        for t in (n.targets if isinstance(n, ast.Assign) else [n.target]) for e in ast.walk(t))]
        if not (len(tops) == 1 and isinstance(tops[0], ast.Assign) and len(tops[0].targets) == 1
                and isinstance(tops[0].targets[0], ast.Name) and isinstance(tops[0].value, ast.Dict)
                and all(isinstance(x, ast.Constant) and isinstance(x.value, str)
                        for x in tops[0].value.keys + tops[0].value.values)):
            raise Unresolved("%s is not one top-level dict of string constants" % name)
        for n in ast.walk(tree):
            if (isinstance(n, ast.Subscript) and isinstance(n.ctx, (ast.Store, ast.Del))
                    and ast.unparse(n.value) == name) or (
                    isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and ast.unparse(n.func.value) == name
                    and n.func.attr in ("update", "setdefault", "pop", "popitem", "clear", "__setitem__")) or (
                    isinstance(n, ast.Global) and name in n.names):
                raise Unresolved("%s is written into at line %d" % (name, n.lineno))
        dicts[name] = tops[0].value
    keys = {k.value for k in dicts["_QAPPLY_TEXTS"].keys}
    check_map = {k.value: v.value for k, v in zip(dicts["_QAPPLY_CHECK_TEXT"].keys, dicts["_QAPPLY_CHECK_TEXT"].values)}
    res = _Resolver(funcs)
    v = funcs["_qapply_verdict"]
    no, blocked = _nested(v, "no"), _nested(v, "blocked")
    # no and blocked are read through their calls: a use of either name that is not the callee of a call (an
    # alias, an argument) is refused.
    callees = {id(n.func) for n in ast.walk(v) if isinstance(n, ast.Call)}
    for n in ast.walk(v):
        if isinstance(n, ast.Name) and n.id in ("no", "blocked") and id(n) not in callees:
            raise Unresolved("%s is used at line %d other than as a call" % (n.id, n.lineno))
    answers, claims = {}, []

    def add(ca, cc, key, line):
        if key is None:
            raise Unresolved("a None reaches blocked_key at line %d, with no call-site proof that removes it" % line)
        if key not in ("", UNCHECKED) and key not in keys:
            raise Unresolved("key %r at line %d is not a _QAPPLY_TEXTS key" % (key, line))
        answers.setdefault((ca, cc, key), []).append(line)

    def field(d, name):
        """The value node of d's constant key name (d's keys all constant strings, read first)."""
        return next(val for k, val in zip(d.keys, d.values) if k.value == name)

    def const_keys(d, what):
        """d's keys, each a string constant; an unpacking or a computed key is refused."""
        if not all(isinstance(k, ast.Constant) and isinstance(k.value, str) for k in d.keys):
            raise Unresolved("%s at line %d has a key the census does not read (an unpacking or a computed key)"
                             % (what, d.lineno))
        return [k.value for k in d.keys]

    # no(key, credit=False, **kw), read by structure: its one statement returns a four-field dict whose can_accept
    # is False, can_credit the parameter credit and blocked_key the parameter key, as written. Any other form,
    # a computed field among them, is refused.
    na = no.args
    if not ([x.arg for x in na.args] == ["key", "credit"] and not na.posonlyargs and not na.vararg
            and not na.kwonlyargs and na.kwarg is not None and len(na.defaults) == 1
            and isinstance(na.defaults[0], ast.Constant) and na.defaults[0].value is False
            and len(no.body) == 1 and isinstance(no.body[0], ast.Return)
            and isinstance(no.body[0].value, ast.Dict)):
        raise Unresolved("no() is not the form the census reads (line %d):\n%s" % (no.lineno, ast.unparse(no)))
    nd = no.body[0].value
    if sorted(const_keys(nd, "no()'s dict")) != sorted(FOUR_FIELDS):
        raise Unresolved("no()'s dict is of another shape at line %d" % nd.lineno)
    if not (ast.unparse(field(nd, "can_accept")) == "False" and ast.unparse(field(nd, "can_credit")) == "credit"
            and ast.unparse(field(nd, "blocked_key")) == "key"):
        raise Unresolved("no()'s dict computes a field the census reads at line %d: %s" % (nd.lineno, ast.unparse(nd)))
    words = None
    for call in [n for n in ast.walk(v) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                 and n.func.id == "no"]:
        if len(call.args) != 1 or isinstance(call.args[0], ast.Starred):
            raise Unresolved("no() with %d positional arguments at line %d" % (len(call.args), call.lineno))
        credit = False
        for kw in call.keywords:
            if kw.arg is None or kw.arg == "key":
                raise Unresolved("no() with an argument the census does not read at line %d: %s"
                                 % (call.lineno, ast.unparse(call)))
            if kw.arg == "credit":
                if not (isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, bool)):
                    raise Unresolved("no(credit=<expression>) at line %d" % call.lineno)
                credit = kw.value.value
            # any other keyword goes to **kw, which no()'s dict passes to the reason's text alone (read above)
        a = call.args[0]
        if isinstance(a, ast.Subscript) and isinstance(a.value, ast.Name) and a.value.id == "_QAPPLY_CHECK_TEXT":
            # no(_QAPPLY_CHECK_TEXT[word]): word is bound once, from _ffa_report_verify, and the call stands under
            # `if word is not None:`; every other word must map.
            sl = a.slice
            wb = _binds(v, sl.id) if isinstance(sl, ast.Name) else []
            if not (len(wb) == 1 and isinstance(wb[0][1], ast.Call) and isinstance(wb[0][1].func, ast.Name)
                    and wb[0][1].func.id == "_ffa_report_verify" and _guarded(v, call, sl.id)):
                raise Unresolved("no(_QAPPLY_CHECK_TEXT[...]) at line %d is not the form the census reads"
                                 % call.lineno)
            words = res.returns("_ffa_report_verify") - {None}
            unmapped = sorted(words - set(check_map), key=str)
            if unmapped:
                raise Unresolved("words of _ffa_report_verify with no _QAPPLY_CHECK_TEXT key: %s" % unmapped)
            ks = {check_map[w] for w in words}
        else:
            ks = res.values(a, v)
            if None in ks and isinstance(a, ast.Name) and _guarded(v, call, a.id):
                ks = ks - {None}
        for k in ks:
            add(False, credit, k, call.lineno)
    claims.append(("every word of _ffa_report_verify maps in _QAPPLY_CHECK_TEXT", words is not None))

    # The verdict's own returns: each is a no() call, a blocked() call, a constant four-field dict (the allowed
    # Accept), or a conditional of those. Any other form (a helper's call, a name, a computed dict) is refused,
    # so a verdict the census cannot read never passes without a sign.
    def own_return(e, line):
        if isinstance(e, ast.IfExp):
            own_return(e.body, line)
            own_return(e.orelse, line)
        elif isinstance(e, ast.Call) and isinstance(e.func, ast.Name) and e.func.id in ("no", "blocked"):
            pass   # every no() and blocked() call of the verdict is read by its own walk (above and below)
        elif isinstance(e, ast.Dict):
            if sorted(const_keys(e, "a verdict dict")) != sorted(FOUR_FIELDS):
                raise Unresolved("a verdict dict of another shape at line %d" % e.lineno)
            if not all(isinstance(x, ast.Constant) for x in e.values):
                raise Unresolved("a verdict dict with a computed field at line %d" % e.lineno)
            add(field(e, "can_accept").value, field(e, "can_credit").value, field(e, "blocked_key").value, e.lineno)
        else:
            raise Unresolved("a verdict return the census cannot read at line %d: %s" % (line, ast.unparse(e)))
    for r in _own_returns(v):
        if r.value is None:
            raise Unresolved("a bare return in the verdict at line %d" % r.lineno)
        own_return(r.value, r.lineno)

    # blocked(key, reason), read by structure: (0) can_credit = named is not None and ..., (1) if not can_credit:
    # key = <the false keys>; reason = _QAPPLY_TEXTS[key], elif credited: key = 'sibling_credited'; reason = ...,
    # with no else, (2) the four-field return. Any other form is refused.
    ba, bb = blocked.args, blocked.body
    ok = ([x.arg for x in ba.args] == ["key", "reason"] and not ba.posonlyargs and not ba.vararg
          and not ba.kwonlyargs and not ba.kwarg and not ba.defaults and len(bb) == 3)
    if ok:
        s0, iff, s2 = bb
        ok = (
            isinstance(s0, ast.Assign) and len(s0.targets) == 1 and isinstance(s0.targets[0], ast.Name)
            and s0.targets[0].id == "can_credit" and isinstance(s0.value, ast.BoolOp)
            and isinstance(s0.value.op, ast.And) and ast.unparse(s0.value.values[0]) == "named is not None"
            and isinstance(iff, ast.If) and ast.unparse(iff.test) == "not can_credit" and len(iff.body) == 2
            and isinstance(iff.body[0], ast.Assign) and ast.unparse(iff.body[0].targets[0]) == "key"
            and len(iff.body[0].targets) == 1 and ast.unparse(iff.body[1]) == "reason = _QAPPLY_TEXTS[key]"
            and len(iff.orelse) == 1 and isinstance(iff.orelse[0], ast.If)
            and ast.unparse(iff.orelse[0].test) == "credited" and not iff.orelse[0].orelse
            and len(iff.orelse[0].body) == 2 and ast.unparse(iff.orelse[0].body[0]) == "key = 'sibling_credited'"
            and isinstance(iff.orelse[0].body[1], ast.Assign) and len(iff.orelse[0].body[1].targets) == 1
            and ast.unparse(iff.orelse[0].body[1].targets[0]) == "reason"
            and ast.unparse(s2) == ("return {'can_accept': False, 'accept_blocked_reason': reason, "
                                    "'can_credit': can_credit, 'blocked_key': key}"))
    if not ok:
        raise Unresolved("blocked() is not the form the census reads (line %d):\n%s"
                         % (blocked.lineno, ast.unparse(blocked)))
    false_keys = res.values(iff.body[0].value, blocked)
    cred_key = iff.orelse[0].body[0].value.value
    passed = []   # (the helper call as written, its line, the keys it returns): each call kept apart
    bcalls = [n for n in ast.walk(v) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
              and n.func.id == "blocked"]
    for c in bcalls:
        h = c.args[0] if len(c.args) == 2 and not c.keywords else None
        if not (isinstance(h, ast.Call) and isinstance(h.func, ast.Name) and h.func.id in funcs):
            raise Unresolved("blocked() whose key is no helper call, line %d" % c.lineno)
        passed.append((ast.unparse(h), c.lineno, set(res.returns(h.func.id))))

    top = [ast.unparse(s) for s in v.body]
    # (a) the gate's key in blocked() is never "clock": no("clock") returns first, gate is bound once and never
    # written into, and _qapply_gate_key yields "clock" only under `if not g['clock_ok']:` (read, else refused).
    i_clock = next((i for i, s in enumerate(top) if s == "if not gate['clock_ok']:\n    return no('clock')"), None)
    i_gate = next((i for i, s in enumerate(top) if s == "if not gate['ok']:\n    "
                   "return blocked(_qapply_gate_key(gate), _qapply_gate_text(gate))"), None)
    gate_written = any(isinstance(n, (ast.Subscript, ast.Attribute)) and isinstance(n.ctx, (ast.Store, ast.Del))
                       and ast.unparse(n.value) == "gate" for n in ast.walk(v))
    ref_a = (i_clock is not None and i_gate is not None and i_clock < i_gate and len(res.assigns(v, "gate")) == 1
             and not gate_written)
    claims.append(("(a) blocked(_qapply_gate_key(gate), ...) never carries clock", ref_a))
    # (b) with can_credit true, named is not None, so tail is not None, so the number key is never no_number:
    # tail and named are each bound once from the one room; _ffa_named_game_number is, by structure, `tail =
    # _ffa_room_game_no(room_id)`, `if tail is None or ...: return None`, `return int(tail)`; and
    # _qapply_number_key yields "no_number" only under `if tail is None:` (read, else refused).
    nb = [s for s in funcs["_ffa_named_game_number"].body
          if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant) and isinstance(s.value.value, str))]
    named_ok = (len(nb) == 3 and ast.unparse(nb[0]) == "tail = _ffa_room_game_no(room_id)"
                and isinstance(nb[1], ast.If) and isinstance(nb[1].test, ast.BoolOp)
                and isinstance(nb[1].test.op, ast.Or) and ast.unparse(nb[1].test.values[0]) == "tail is None"
                and not nb[1].orelse and [ast.unparse(s) for s in nb[1].body] == ["return None"]
                and ast.unparse(nb[2]) == "return int(tail)")
    ref_b = ("tail = _ffa_room_game_no(room)" in top and "named = _ffa_named_game_number(room)" in top
             and len(res.assigns(v, "tail")) == 1 and len(res.assigns(v, "named")) == 1
             and len(res.assigns(v, "room")) == 1 and named_ok)
    claims.append(("(b) with can_credit true the number key is never no_number", ref_b))
    claims.append(("blocked() replaces the passed key whenever can_credit is false", True))
    # Each claim drops its one key from its one call only, and only with its helper's condition read: (a) "clock"
    # from the gate call the clock check stands before, (b) "no_number" from the number helper called on tail.
    # Another helper's keys are kept whole.
    gate_lines = ({n.lineno for n in ast.walk(v.body[i_gate]) if n in bcalls} if ref_a else set())
    true_keys = {}
    for call, line, ks in passed:
        drop = set()
        if call == "_qapply_gate_key(gate)" and line in gate_lines:
            _key_only_when(funcs["_qapply_gate_key"], "clock", "not %s['clock_ok']", res)
            drop.add("clock")
        if call == "_qapply_number_key(tail, expected)" and ref_b:
            _key_only_when(funcs["_qapply_number_key"], "no_number", "%s is None", res)
            drop.add("no_number")
        for k in ks - drop:
            true_keys.setdefault(k, []).append(line)
    true_keys.setdefault(cred_key, []).extend(c.lineno for c in bcalls)
    for k in false_keys:
        for c in bcalls:
            add(False, False, k, c.lineno)
    for k, lines in true_keys.items():
        for line in lines:
            add(False, True, k, line)
    claims.append(("(False, False, 'ahead') is not an answer", (False, False, "ahead") not in answers))

    # The list's fallback for a verdict that failed or did not start.
    # Every dict of the list route is read: one that names no verdict field gives none (no verdict field is
    # written into the route by a subscript either, read below); the four fields exactly is the fallback, its
    # three fields constants and its reason QDIG_ELIGIBILITY_FAILED; the four among others is the row, each
    # field a read of verdict[<the same field>]. An unpacking, a computed key or any other shape is refused.
    lst = funcs["admin_list_quarantine"]
    fallbacks = 0

    def reads_verdict(val, name):
        inner = val.args[0] if (isinstance(val, ast.Call) and ast.unparse(val.func) == "bool"
                                and len(val.args) == 1 and not val.keywords) else (
            val.values[0] if isinstance(val, ast.BoolOp) and isinstance(val.op, ast.Or) and len(val.values) == 2
            and ast.unparse(val.values[1]) == "''" else val)
        return ast.unparse(inner) == "verdict[%r]" % name

    for n in ast.walk(lst):
        if isinstance(n, ast.Subscript) and isinstance(n.ctx, (ast.Store, ast.Del)) \
                and isinstance(n.slice, ast.Constant) and n.slice.value in FOUR_FIELDS:
            raise Unresolved("the list route writes a verdict field by subscript at line %d" % n.lineno)
    for d in [x for x in ast.walk(lst) if isinstance(x, ast.Dict)]:
        ck = const_keys(d, "a dict in the list route")
        named = set(ck) & set(FOUR_FIELDS)
        if not named:
            continue
        if sorted(ck) == sorted(FOUR_FIELDS):
            if not (isinstance(field(d, "accept_blocked_reason"), ast.Name)
                    and field(d, "accept_blocked_reason").id == "QDIG_ELIGIBILITY_FAILED"):
                raise Unresolved("a verdict dict in the list route at line %d" % d.lineno)
            if not all(isinstance(field(d, f), ast.Constant) for f in ("can_accept", "can_credit", "blocked_key")):
                raise Unresolved("the list's fallback computes a field at line %d" % d.lineno)
            add(field(d, "can_accept").value, field(d, "can_credit").value, field(d, "blocked_key").value, d.lineno)
            fallbacks += 1
        elif named == set(FOUR_FIELDS) and all(reads_verdict(field(d, f), f) for f in FOUR_FIELDS):
            pass   # the row: it passes the verdict's own fields through (bool() and `or ""` as written)
        else:
            raise Unresolved("a dict in the list route names a verdict field in a shape the census does not read "
                             "at line %d" % d.lineno)
    claims.append(("the list route has exactly one fallback verdict", fallbacks == 1))
    # D1's fallback: the one `if gate is None:` of _qdig_feed_keys; its body sets the three fields to constants
    # (can_accept None is read as false by _qapply_recommend) and the reason to the list's QDIG_ELIGIBILITY_FAILED;
    # its else passes the verdict's own fields through; and the four names are bound nowhere else in the function.
    feed = funcs["_qdig_feed_keys"]
    ifs = [s for s in ast.walk(feed) if isinstance(s, ast.If) and ast.unparse(s.test) == "gate is None"]
    if len(ifs) != 1:
        raise Unresolved("_qdig_feed_keys has %d `if gate is None:` branches, not one" % len(ifs))
    feed_if = ifs[0]
    names = ("can_accept", "can_credit", "blocked_key", "blocked")
    got, other = {}, {}
    for block, into in ((feed_if.body, got), (feed_if.orelse, other)):
        for s in block:
            if not isinstance(s, ast.Assign) or len(s.targets) != 1:
                raise Unresolved("D1's branch holds a statement the census cannot read at line %d" % s.lineno)
            t = s.targets[0]
            pairs = (list(zip(t.elts, s.value.elts)) if isinstance(t, ast.Tuple) and isinstance(s.value, ast.Tuple)
                     and len(t.elts) == len(s.value.elts) else [(t, s.value)])
            for nm, val in pairs:
                if not isinstance(nm, ast.Name):
                    raise Unresolved("D1's branch assigns a target that is no name at line %d" % s.lineno)
                into[nm.id] = val
    for nm in names:
        if nm not in got or nm not in other:
            raise Unresolved("D1's `if gate is None:` does not bind %s in both branches" % nm)
        inside = {id(s) for s in feed_if.body + feed_if.orelse}
        if any(id(s) not in inside for s, _v in _binds(feed, nm)):
            raise Unresolved("_qdig_feed_keys binds %s outside its `if gate is None:`" % nm)
    passes = all(ast.unparse(other[f]) in ("gate[%r]" % f, "bool(gate[%r])" % f)
                 for f in ("can_accept", "can_credit", "blocked_key")) \
        and ast.unparse(other["blocked"]) == "gate['accept_blocked_reason']"
    if not passes:
        raise Unresolved("D1's else does not pass the verdict's fields through (line %d)" % feed_if.lineno)
    fields = ("can_accept", "can_credit", "blocked_key")
    d1 = all(isinstance(got[f], ast.Constant) for f in fields)
    claims.append(("D1's fallback sets can_accept, can_credit and blocked_key to constants", d1))
    claims.append(("D1's fallback shows QDIG_ELIGIBILITY_FAILED", isinstance(got["blocked"], ast.Name)
                   and got["blocked"].id == "QDIG_ELIGIBILITY_FAILED"))
    if d1:
        ca = got["can_accept"].value
        add(False if ca is None else ca, got["can_credit"].value, got["blocked_key"].value,
            funcs["_qdig_feed_keys"].lineno)
    return answers, claims


def table_failures(answers, table, other):
    """Every answer meets exactly one row; no two rows overlap; every row key is answered; row 10 stands apart."""
    out = []
    for t in sorted(answers, key=str):
        hits = [r[0] for r in table if t[0] in r[1] and t[1] in r[2] and t[2] in r[3]]
        if len(hits) != 1:
            out.append("answer %r meets %s" % (t, "no row" if not hits else "rows %s" % hits))
    for i, a in enumerate(table):
        for b in table[i + 1:]:
            both = {(x, y, k) for x in a[1] if x in b[1] for y in a[2] if y in b[2] for k in a[3] if k in b[3]}
            if both:
                out.append("rows %s and %s overlap on %s" % (a[0], b[0], sorted(both, key=str)))
    answered = {(ca, cc, k) for ca, cc, k in answers}
    for r in table:
        for k in r[3]:
            if not any((x, y, k) in answered for x in r[1] for y in r[2]):
                out.append("row %s names %r, which no answer carries" % (r[0], k))
        why = r[5]
        if not isinstance(why, str) and set(why) != set(r[3]):
            out.append("row %s: its sentences are not one per key" % r[0])
    if other[0] != "10" or other[1] != "decide":
        out.append("row 10 is not decide")
    return out


def test_hr2_t1_census_every_answer_meets_exactly_one_row():
    answers, claims = census(_src())
    assert [c for c, held in claims if not held] == [], claims
    assert len(answers) == EXPECTED_ANSWERS, sorted(answers, key=str)
    assert sum(1 for t in answers if t[0]) == 1 and sum(1 for t in answers if t[1]) == 5, sorted(answers, key=str)
    assert table_failures(answers, main._QAPPLY_RECOMMEND, main._QAPPLY_RECOMMEND_OTHER) == []
    for ca, cc, k in answers:
        rec, why = main._qapply_recommend(ca, cc, k)
        assert (rec, why) != main._QAPPLY_RECOMMEND_OTHER[1:], ("an answer falls to row 10", ca, cc, k)


def test_hr2_t1_mutants_each_red_for_its_reason():
    src = _src()
    answers, _claims = census(src)
    table = list(main._QAPPLY_RECOMMEND)
    # (m1) a key taken out of its row: banned leaves P3.
    m1 = [r if r[0] != "P3" else r[:3] + ((),) + r[4:] for r in table]
    assert "answer (False, False, 'banned') meets no row" in table_failures(answers, m1, main._QAPPLY_RECOMMEND_OTHER)
    # (m2) a new no("...") literal in the verdict with no row: a table key no row holds.
    anchor = '    if lobby is None: return no("no_lobby")  # noqa: E701\n'
    assert src.count(anchor) == 1
    planted = src.replace(anchor, anchor + '    if lobby is False: return no("insert_race")  # noqa: E701\n')
    m2_answers, _c = census(planted)
    assert "answer (False, False, 'insert_race') meets no row" in table_failures(
        m2_answers, table, main._QAPPLY_RECOMMEND_OTHER)
    # (m3) two rows made to overlap: banned added to row 8.
    m3 = [r if r[0] != "8" else r[:3] + (r[3] + ("banned",),) + r[4:] for r in table]
    fails = table_failures(answers, m3, main._QAPPLY_RECOMMEND_OTHER)
    assert "answer (False, False, 'banned') meets rows ['8', 'P3']" in fails, fails
    assert any(f.startswith("rows 8 and P3 overlap") for f in fails), fails


def _planted(src, old, new):
    assert src.count(old) == 1, ("the planted text is not found exactly once", old)
    return src.replace(old, new)


def test_hr2_t1_census_mutants_of_its_own_reading():
    """The census's reading, each part with a mutant that turns it red.
    (m4) Each claim drops its key from its own helper only: a "clock" planted in _qapply_number_key is an answer
    (False, True, 'clock'), which no row holds; it is not dropped because the gate's claim (a) drops "clock".
    (m5) A verdict return the census cannot read is refused: a helper's call, and a name.
    (m6) D1's fallback is read field by field: its can_accept made True is the answer (True, False, 'unchecked'),
    which no row holds."""
    src = _src()
    other = main._QAPPLY_RECOMMEND_OTHER
    # The green base of all three: the real text reads whole, and none of the planted answers is in it.
    base, _c = census(src)
    assert not {(False, True, "clock"), (True, False, UNCHECKED)} & set(base), sorted(base, key=str)
    m4 = _planted(src, '        return "no_number"\n',
                  '        return "no_number"\n    if int(tail) < 0:\n        return "clock"\n')
    m4_answers, m4_claims = census(m4)
    assert [c for c, held in m4_claims if not held] == [], m4_claims
    assert (False, True, "clock") in m4_answers, sorted(m4_answers, key=str)
    assert "answer (False, True, 'clock') meets no row" in table_failures(m4_answers, main._QAPPLY_RECOMMEND, other)
    anchor = '    if lobby is None: return no("no_lobby")  # noqa: E701\n'
    for planted_return in ("_hr_planted(lobby)", "planted_verdict"):
        m5 = _planted(src, anchor, anchor + "    if lobby is False: return %s  # noqa: E701\n" % planted_return)
        with pytest.raises(Unresolved, match="a verdict return the census cannot read"):
            census(m5)
    m6 = _planted(src, "can_accept, blocked = None, QDIG_ELIGIBILITY_FAILED",
                  "can_accept, blocked = True, QDIG_ELIGIBILITY_FAILED")
    m6_answers, _c = census(m6)
    assert (True, False, UNCHECKED) in m6_answers, sorted(m6_answers, key=str)
    assert "answer (True, False, 'unchecked') meets no row" in table_failures(
        m6_answers, main._QAPPLY_RECOMMEND, other)


REFUSALS = [
    # The confirming round's five production edits, one per route; each is refused and the refusal names its site.
    # (1) the number helper's no_number condition widened: the dropped key's condition is read, else refused.
    ("m7", '    if tail is None:\n        return "no_number"\n',
     '    if tail is None or int(tail) == 4:\n        return "no_number"\n',
     r"_qapply_number_key yields 'no_number' under a condition the census does not read \(line \d+\)"),
    # (2) a None from an unguarded blocked-key helper: a None is kept, and only a call site's proof removes it.
    ("m8", '        return "no_number"\n', '        return "no_number"\n    if tail == 4:\n        return None\n',
     r"a None reaches blocked_key at line \d+, with no call-site proof that removes it"),
    # (3) no() read by structure: a computed blocked_key, and expanded arguments.
    ("m9", '"can_credit": credit, "blocked_key": key}',
     '"can_credit": credit, "blocked_key": key if key != "ledger" else "insert_race"}',
     r"no\(\)'s dict computes a field the census reads at line \d+"),
    ("m10", '    if lobby is None: return no("no_lobby")  # noqa: E701\n',
     '    if lobby is None: return no("no_lobby", **{"credit": True})  # noqa: E701\n',
     r"no\(\) with an argument the census does not read at line \d+"),
    # (4) the list's fallback with a dict unpacking.
    ("m11", '"blocked_key": "unchecked"}', '"blocked_key": "unchecked", **{"can_accept": True}}',
     r"a dict in the list route at line \d+ has a key the census does not read"),
]


@pytest.mark.parametrize("mid,old,new,refusal", REFUSALS, ids=[r[0] for r in REFUSALS])
def test_hr2_t1_census_refuses_a_shape_it_does_not_read(mid, old, new, refusal):
    """THE ONE RULE (HELD-REPORTS-2 round 2): a reader that meets a shape it does not read refuses, naming the
    site; it never skips and never assumes. Each of the round's five edits, planted in main.py's text, is refused
    by its own reader. The green base is test_hr2_t1_census_every_answer_meets_exactly_one_row on the real text."""
    with pytest.raises(Unresolved, match=refusal):
        census(_planted(_src(), old, new))


BEFORE =os.path.join(HERE, "held_reports_2_verdict_before.txt")
BEFORE_SHA256 = "dab59c05e1c3fc5b66565ffdac164451fb9cdd4d40e72df3e19199e711843e70"


class _DropBlockedKey(ast.NodeTransformer):
    """The verdict with HELD-REPORTS-2's fourth field taken out: the "blocked_key" dict items, blocked()'s key
    parameter and argument, and its two key assignments (`key = E` then `reason = _QAPPLY_TEXTS[key]` becomes
    `reason = _QAPPLY_TEXTS[E]`; `key = 'sibling_credited'` goes)."""

    def visit_Dict(self, node):
        self.generic_visit(node)
        pairs = [(k, v) for k, v in zip(node.keys, node.values)
                 if not (isinstance(k, ast.Constant) and k.value == "blocked_key")]
        node.keys, node.values = [k for k, _ in pairs], [v for _, v in pairs]
        return node

    def visit_FunctionDef(self, node):
        self.generic_visit(node)
        if node.name == "blocked" and node.args.args and node.args.args[0].arg == "key":
            node.args.args = node.args.args[1:]
        return node

    def visit_Call(self, node):
        self.generic_visit(node)
        if isinstance(node.func, ast.Name) and node.func.id == "blocked" and len(node.args) == 2:
            node.args = node.args[1:]
        return node

    def visit_If(self, node):
        self.generic_visit(node)
        for block in ("body", "orelse"):
            stmts, out, i = getattr(node, block), [], 0
            while i < len(stmts):
                s = stmts[i]
                is_key = (isinstance(s, ast.Assign) and len(s.targets) == 1 and isinstance(s.targets[0], ast.Name)
                          and s.targets[0].id == "key")
                nxt = stmts[i + 1] if i + 1 < len(stmts) else None
                if is_key and isinstance(nxt, ast.Assign) and isinstance(nxt.value, ast.Subscript) \
                        and isinstance(nxt.value.slice, ast.Name) and nxt.value.slice.id == "key":
                    nxt.value.slice = s.value
                    out.append(nxt)
                    i += 2
                    continue
                if is_key and isinstance(s.value, ast.Constant):
                    i += 1
                    continue
                out.append(s)
                i += 1
            setattr(node, block, out)
        return node


def _verdict_body(fn):
    """The function without its docstring, unparsed."""
    if fn.body and isinstance(fn.body[0], ast.Expr) and isinstance(fn.body[0].value, ast.Constant):
        fn.body = fn.body[1:]
    return ast.unparse(fn)


def test_hr2_t0_the_three_fields_are_todays_for_every_answer():
    """R1: the verdict's three fields are what main c1a6ba97's verdict gave, for EVERY answer of the census at
    once. The function is compared WHOLE with the frozen c1a6ba97 text (its hash pinned), the new field and its
    two key assignments taken out; nothing else may differ. A mutant (one sentence key changed) turns it red."""
    with open(BEFORE, "rb") as fh:
        raw = fh.read().replace(b"\r\n", b"\n")   # the hash is of the LF form, whatever the checkout's line ends
    import hashlib
    assert hashlib.sha256(raw).hexdigest() == BEFORE_SHA256, "the frozen c1a6ba97 verdict changed"
    before = ast.parse(raw.decode("utf-8")).body[0]
    tree = ast.parse(_src())
    now = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "_qapply_verdict")
    assert _verdict_body(_DropBlockedKey().visit(now)) == _verdict_body(before)
    planted = _src().replace('return no("ban_ended")', 'return no("banned")', 1)
    tree = ast.parse(planted)
    now = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "_qapply_verdict")
    assert _verdict_body(_DropBlockedKey().visit(now)) != _verdict_body(before), "MUTANT not red"


def test_hr2_t2_the_key_helpers_give_the_text_helpers_sentences():
    T = main._QAPPLY_TEXTS
    for later, players, drift in ((True, 3, 0), (False, 0, 2), (True, 0, 0), (False, 0, 0)):
        g = {"clock_ok": True, "later": later, "later_players": players, "drift": drift, "ok": False}
        k = main._qapply_gate_key(g)
        assert T[k].format(n=max(1, players if later else drift)) == main._qapply_gate_text(g), (g, k)
    g = {"clock_ok": False, "later": True, "later_players": 1, "drift": 0, "ok": False}
    assert main._qapply_gate_key(g) == "clock" and main._qapply_gate_text(g) == T["clock"]
    for tail, expected in ((None, 2), (3, 2), (1, 2), (0, 2), (1000, 2)):
        k = main._qapply_number_key(tail, expected)
        fmt = {} if tail is None else {"tail": int(tail), "next": int(expected)}
        assert T[k].format(**fmt) == main._qapply_number_text(tail, expected), (tail, expected, k)


def _why_failures(table, other):
    out = []
    whys = [(r[0], w) for r in table for w in ([r[5]] if isinstance(r[5], str) else list(r[5].values()))]
    for row, w in whys + [(other[0], other[2])]:
        if len(w) > 140:
            out.append("row %s: %d characters" % (row, len(w)))
        if any(ch in w for ch in '{}[]"') or any(ch.isdigit() for ch in w):
            out.append("row %s: a number, brace, bracket or double quote" % row)
    return out


def test_hr2_t3_every_reason_is_at_most_140_characters_and_plain():
    assert _why_failures(main._QAPPLY_RECOMMEND, main._QAPPLY_RECOMMEND_OTHER) == []
    # MUTANT: one sentence made longer.
    long_ = [r if r[0] != "6" else r[:5] + (r[5] + " " + "x" * 90,) for r in main._QAPPLY_RECOMMEND]
    assert [f for f in _why_failures(long_, main._QAPPLY_RECOMMEND_OTHER) if f.startswith("row 6:")], \
        "MUTANT not red: a sentence over 140 characters"


def test_hr2_t4_the_list_rows_new_keys_are_new_names_and_strings():
    assert not set(NEW_ROW_KEYS) & set(OLD_ROW_KEYS)
    for ca, cc, k in census(_src())[0]:
        rec, why = main._qapply_recommend(ca, cc, k)
        assert isinstance(rec, str) and isinstance(why, str) and isinstance(k, str)
        assert rec in ("accept", "credit", "wait", "decide", "discard")
    # The list route builds exactly these keys into each row.
    tree = ast.parse(_src())
    lst = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "admin_list_quarantine")
    rows = [d for d in ast.walk(lst) if isinstance(d, ast.Dict)
            and {getattr(k, "value", None) for k in d.keys} >= {"id", "can_credit"}]
    assert len(rows) == 1
    assert [k.value for k in rows[0].keys] == list(OLD_ROW_KEYS + NEW_ROW_KEYS)

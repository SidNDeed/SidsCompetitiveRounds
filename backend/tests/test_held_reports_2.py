"""HELD-REPORTS-2: the held report's recommendation (design 6.3 of ai-collab/admin-clarity-1122, as ruled
2026-12-07 in ai-collab/held-reports-2/RULING-H0-HR.md). Static: reads main.py's text and calls the pure
functions; no database.

T1 THE CENSUS. Every (can_accept, can_credit, blocked_key) the held-report list can answer, found from the
verdict's own text (_qapply_verdict, its nested no() and blocked(), and the helpers it calls for a key) and from
the two fallbacks (the list's and D1's). Every answer meets EXACTLY ONE row of _QAPPLY_RECOMMEND, no two rows
overlap, and every key a row names is answered. Row 10 (_QAPPLY_RECOMMEND_OTHER) is left for combinations the
census shows cannot occur. Three mutants, each red for its named reason: a key taken out of its row, a new
no("...") literal added to the verdict with no row, and two rows made to overlap.
T2 The key helpers beside the text helpers: the key's sentence is the text helper's sentence over every case.
T3 Every recommend_why is at most 140 characters (the digest cuts at QDIG_BLOCKED_MAX), with no number, brace,
bracket or double quote. Mutant: one sentence made longer.
T4 The list row's three new keys repeat no existing key name, and their values are strings.
"""

import ast
import os

import main

HERE = os.path.dirname(os.path.abspath(__file__))
MAIN_SRC = os.path.join(HERE, "..", "api", "main.py")
UNCHECKED = "unchecked"
EXPECTED_ANSWERS = 34
OLD_ROW_KEYS = ("id", "mode", "reason", "score", "http_status", "created_at", "player_names", "room", "status",
                "can_accept", "accept_blocked_reason", "can_credit")
NEW_ROW_KEYS = ("blocked_key", "recommend", "recommend_why")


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


class _Resolver:
    """The string values an expression can yield: constants, conditionals, `or`, awaits, names assigned in the
    scope, and calls of module functions (their returns). None is dropped; any other form is Unresolved."""

    def __init__(self, funcs):
        self.funcs, self.memo = funcs, {}

    def assigns(self, scope, name):
        """Assignments to name in scope's OWN body: a function nested in it is its own scope (blocked()'s `key`
        is not the verdict's `key`)."""
        out, stack = [], list(scope.body)
        while stack:
            n = stack.pop()
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                continue
            if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in n.targets):
                out.append(n.value)
            stack.extend(ast.iter_child_nodes(n))
        return out

    def returns(self, fname):
        if fname not in self.memo:
            self.memo[fname] = set()
            got = set()
            for r in _own_returns(self.funcs[fname]):
                if r.value is not None:
                    got |= self.values(r.value, self.funcs[fname])
            self.memo[fname] = got
        return self.memo[fname]

    def values(self, node, scope):
        if isinstance(node, ast.Constant):
            if node.value is None:
                return set()
            if isinstance(node.value, str):
                return {node.value}
            raise Unresolved("constant %r at line %d" % (node.value, node.lineno))
        if isinstance(node, ast.IfExp):
            return self.values(node.body, scope) | self.values(node.orelse, scope)
        if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or):
            return set().union(*[self.values(v, scope) for v in node.values])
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


def _nested(fn, name):
    hits = [n for n in ast.walk(fn) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name]
    if len(hits) != 1:
        raise Unresolved("%s: %d nested functions named %s" % (fn.name, len(hits), name))
    return hits[0]


def census(src):
    """{(can_accept, can_credit, blocked_key): [lines]} and the claims [(text, held)], from main.py's text."""
    tree = ast.parse(src)
    funcs = {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    dicts = {}
    for n in tree.body:
        if isinstance(n, ast.Assign) and isinstance(n.value, ast.Dict):
            for t in n.targets:
                if isinstance(t, ast.Name):
                    dicts[t.id] = n.value
    keys = {k.value for k in dicts["_QAPPLY_TEXTS"].keys}
    check_map = {k.value: v.value for k, v in zip(dicts["_QAPPLY_CHECK_TEXT"].keys, dicts["_QAPPLY_CHECK_TEXT"].values)}
    res = _Resolver(funcs)
    v = funcs["_qapply_verdict"]
    no, blocked = _nested(v, "no"), _nested(v, "blocked")
    answers, claims = {}, []

    def add(ca, cc, key, line):
        if key not in ("", UNCHECKED) and key not in keys:
            raise Unresolved("key %r at line %d is not a _QAPPLY_TEXTS key" % (key, line))
        answers.setdefault((ca, cc, key), []).append(line)

    # no(key, credit=False): can_accept False, can_credit = credit, blocked_key = key.
    no_src = ast.unparse(no)
    if not ("def no(key, credit=False, **kw):" in no_src and "'can_accept': False" in no_src
            and "'can_credit': credit" in no_src and "'blocked_key': key" in no_src):
        raise Unresolved("no() is not the form the census reads:\n" + no_src)
    words = res.returns("_ffa_report_verify")
    claims.append(("every word of _ffa_report_verify maps in _QAPPLY_CHECK_TEXT", words <= set(check_map)))
    for call in [n for n in ast.walk(v) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                 and n.func.id == "no"]:
        if len(call.args) != 1:
            raise Unresolved("no() with %d positional arguments at line %d" % (len(call.args), call.lineno))
        credit = False
        for kw in call.keywords:
            if kw.arg == "credit":
                if not isinstance(kw.value, ast.Constant):
                    raise Unresolved("no(credit=<expression>) at line %d" % call.lineno)
                credit = bool(kw.value.value)
        a = call.args[0]
        if isinstance(a, ast.Subscript) and isinstance(a.value, ast.Name) and a.value.id == "_QAPPLY_CHECK_TEXT":
            ks = {check_map[w] for w in words if w in check_map}
        else:
            ks = res.values(a, v)
        for k in ks:
            add(False, credit, k, call.lineno)

    # The verdict's own dict returns (the allowed Accept).
    for r in _own_returns(v):
        for d in [x for x in ast.walk(r) if isinstance(x, ast.Dict)]:
            kv = {k.value: val for k, val in zip(d.keys, d.values) if isinstance(k, ast.Constant)}
            if set(kv) != {"can_accept", "accept_blocked_reason", "can_credit", "blocked_key"}:
                raise Unresolved("a verdict dict of another shape at line %d" % d.lineno)
            if not all(isinstance(x, ast.Constant) for x in kv.values()):
                raise Unresolved("a verdict dict with a computed field at line %d" % d.lineno)
            add(kv["can_accept"].value, kv["can_credit"].value, kv["blocked_key"].value, d.lineno)

    # blocked(key, reason): read its body as written.
    bsrc = [ast.unparse(s) for s in blocked.body]
    if not (len(bsrc) == 3 and bsrc[0].startswith("can_credit = named is not None and ")
            and bsrc[1].startswith("if not can_credit:\n    key = ")
            and ("\n    reason = _QAPPLY_TEXTS[key]\nelif credited:\n    key = 'sibling_credited'\n"
                 "    reason = _QAPPLY_TEXTS['sibling_credited'].format(") in bsrc[1]
            and bsrc[2] == ("return {'can_accept': False, 'accept_blocked_reason': reason, 'can_credit': can_credit,"
                            " 'blocked_key': key}")):
        raise Unresolved("blocked() is not the form the census reads:\n" + "\n".join(bsrc))
    iff = blocked.body[1]
    false_keys = res.values(iff.body[0].value, blocked)
    cred_key = iff.orelse[0].body[0].value.value
    passed = {}
    bcalls = [n for n in ast.walk(v) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
              and n.func.id == "blocked"]
    for c in bcalls:
        h = c.args[0]
        if not (isinstance(h, ast.Call) and isinstance(h.func, ast.Name) and h.func.id in funcs):
            raise Unresolved("blocked() whose key is no helper call, line %d" % c.lineno)
        for k in res.returns(h.func.id):
            passed.setdefault(k, []).append(c.lineno)

    top = [ast.unparse(s) for s in v.body]
    # (a) the gate's key in blocked() is never "clock": no("clock") returns first, and gate is assigned once.
    i_clock = next((i for i, s in enumerate(top) if s == "if not gate['clock_ok']:\n    return no('clock')"), None)
    i_gate = next((i for i, s in enumerate(top) if s == "if not gate['ok']:\n    "
                   "return blocked(_qapply_gate_key(gate), _qapply_gate_text(gate))"), None)
    ref_a = i_clock is not None and i_gate is not None and i_clock < i_gate and len(res.assigns(v, "gate")) == 1
    claims.append(("(a) blocked(_qapply_gate_key(gate), ...) never carries clock", ref_a))
    # (b) with can_credit true, named is not None, so tail is not None, so the number key is never no_number.
    named_src = [ast.unparse(s) for s in funcs["_ffa_named_game_number"].body]
    ref_b = ("tail = _ffa_room_game_no(room)" in top and "named = _ffa_named_game_number(room)" in top
             and len(res.assigns(v, "tail")) == 1 and len(res.assigns(v, "named")) == 1
             and "tail = _ffa_room_game_no(room_id)" in named_src
             and any(s.startswith("if tail is None or ") and s.endswith("return None") for s in named_src))
    claims.append(("(b) with can_credit true the number key is never no_number", ref_b))
    claims.append(("blocked() replaces the passed key whenever can_credit is false",
                   len(iff.body) == 2 and all(isinstance(s, ast.Assign) for s in iff.body)))
    true_keys = set(passed) - ({"clock"} if ref_a else set()) - ({"no_number"} if ref_b else set())
    true_keys.add(cred_key)
    for k in false_keys:
        for c in bcalls:
            add(False, False, k, c.lineno)
    for k in true_keys:
        for line in passed.get(k) or [c.lineno for c in bcalls]:
            add(False, True, k, line)
    claims.append(("(False, False, 'ahead') is not an answer", (False, False, "ahead") not in answers))

    # The list's fallback for a verdict that failed or did not start.
    lst = funcs["admin_list_quarantine"]
    fallbacks = 0
    for d in [x for x in ast.walk(lst) if isinstance(x, ast.Dict)]:
        kv = {k.value: val for k, val in zip(d.keys, d.values) if isinstance(k, ast.Constant)}
        if "accept_blocked_reason" in kv and set(kv) == {"can_accept", "accept_blocked_reason", "can_credit",
                                                          "blocked_key"}:
            if not (isinstance(kv["accept_blocked_reason"], ast.Name)
                    and kv["accept_blocked_reason"].id == "QDIG_ELIGIBILITY_FAILED"):
                raise Unresolved("a verdict dict in the list route at line %d" % d.lineno)
            add(kv["can_accept"].value, kv["can_credit"].value, kv["blocked_key"].value, d.lineno)
            fallbacks += 1
    claims.append(("the list route has exactly one fallback verdict", fallbacks == 1))
    # D1's fallback (can_accept None, read as false by _qapply_recommend).
    feed_if = next((s for s in ast.walk(funcs["_qdig_feed_keys"]) if isinstance(s, ast.If)
                    and ast.unparse(s.test) == "gate is None"), None)
    body = [ast.unparse(s) for s in feed_if.body] if feed_if is not None else []
    d1 = "can_credit = False" in body and "blocked_key = 'unchecked'" in body
    claims.append(("D1's fallback is (None, False, 'unchecked')", d1))
    if d1:
        add(False, False, UNCHECKED, funcs["_qdig_feed_keys"].lineno)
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


BEFORE = os.path.join(HERE, "held_reports_2_verdict_before.txt")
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

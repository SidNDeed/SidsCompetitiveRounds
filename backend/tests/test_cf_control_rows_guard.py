"""The control-row guard (QCLOSE-1 CF-TABLE, the integrator's rulings of
2026-12-02T02:15:29Z and 02:44:34Z): two static checks of the control
registries the mutation harnesses run.

test_every_control_row_node_has_a_def: every row of cf_controls_rows.py,
cf_controls_client.py, rdm_controls.py and srv_stage_controls.py names nodes
that have a def in the test file the harness runs, backend/tests/<the node's
part before '::'> (cf_controls.run_pytest, rdm_controls.run_pytest). The
nodes read are the ones that run: a cf_controls row's nodes after row()'s
prefix and each member's nodes= override, which cf_controls.cmd_run takes
over the row's (m.get("nodes") or r["nodes"]); an rdm_controls or
srv_stage_controls row's node.

test_the_typed_class_tuple_copies_equal_mains: each typed copy of one of
main's class tuples in cf_controls_rows.py, named in COPIES, equals main's
own tuple, read by ast from main.py's text.

Static: no environment variable, no database, no process. The test files and
main.py are read as text and parsed by ast, never imported. The rows file
ends with `import cf_controls_client`, and the client file imports the test
module test_ffa_assembly_client_structure for its import-time check of its
NODE table, so neither file is imported: the rows file's body less that last
statement (it holds no other import) is compiled from its ast and run, and
the client file is read by ast, each node expression evaluated by the file's
own N over its own NODE and ST. rdm_controls imports only the standard
library and srv_stage_controls only that and rdm_controls; the guard reads
their imports by ast before it imports them.
"""

import ast
import importlib
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.normpath(os.path.join(HERE, "..", "api"))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

ROWS_PY = os.path.join(HERE, "cf_controls_rows.py")
CLIENT_PY = os.path.join(HERE, "cf_controls_client.py")
MAIN_PY = os.path.join(API, "main.py")

# The control-row modules the guard imports, once their imports are read.
IMPORTED = ("rdm_controls", "srv_stage_controls")

# The typed copies of main's class tuples in cf_controls_rows.py, by name, each
# with the class of main's _ASM_REFORM_CLASSES it copies: S26's two tuples.
CLASSES = "_ASM_REFORM_CLASSES"
COPIES = (("_COPY", "COPY"), ("_COPY_AND", "COPY_AND"))

_DEFS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _tree(path):
    with open(path, encoding="utf-8-sig") as fh:
        return ast.parse(fh.read(), path)


def _binds(body, name):
    """The statements of body that bind name, and name alone."""
    out = []
    for st in body:
        if isinstance(st, ast.Assign) and len(st.targets) == 1:
            target = st.targets[0]
        elif isinstance(st, ast.AnnAssign) and st.value is not None:
            target = st.target
        else:
            continue
        if isinstance(target, ast.Name) and target.id == name:
            out.append(st)
    return out


def _label(expr):
    return expr.value if isinstance(expr, ast.Constant) else ast.unparse(expr)


def _rows_namespace():
    """cf_controls_rows.py run without its last statement, the import of
    cf_controls_client: ROWS holds the server rows as the harness builds
    them, and row is the function each client row goes through."""
    tree = _tree(ROWS_PY)
    last = tree.body[-1]
    imports = [n for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))]
    assert imports == [last] and isinstance(last, ast.Import) \
        and [a.name for a in last.names] == ["cf_controls_client"], \
        ("rows file imports", [(n.lineno, ast.unparse(n)) for n in imports])
    tree.body.pop()
    ns = {"__name__": "cf_controls_rows_read_by_the_guard"}
    exec(compile(tree, ROWS_PY, "exec"), ns)
    return ns


def _client_refs(ns):
    """The nodes of cf_controls_client.py's rows and of its members' nodes=
    overrides, read by ast: (refs, unread). A node expression is evaluated by
    the file's own N over its own NODE and ST; a row's nodes then pass
    through the rows file's row(), as the client's import registers them,
    and an override is taken as written, as cf_controls.cmd_run takes it."""
    tree = _tree(CLIENT_PY)
    env, bound = {}, []
    for st in tree.body:
        if isinstance(st, ast.FunctionDef) and st.name == "N":
            exec(compile(ast.Module(body=[st], type_ignores=[]), CLIENT_PY, "exec"), env)
            bound.append("N")
        for name in ("NODE", "ST"):
            for b in _binds([st], name):
                env[name] = ast.literal_eval(b.value)
                bound.append(name)
    assert sorted(bound) == ["N", "NODE", "ST"], ("client file binds N, NODE, ST", sorted(bound))

    def read(expr):
        if isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name) \
                and expr.func.id == "N" and not expr.keywords \
                and all(isinstance(a, ast.Constant) and isinstance(a.value, str)
                        and a.value in env["NODE"] for a in expr.args):
            return env["N"](*[a.value for a in expr.args])
        return None

    calls = [c for c in ast.walk(tree) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)]
    refs, unread, owner = [], [], {}
    for call in calls:
        if call.func.id != "row":
            continue
        rid = _label(call.args[0])
        expr = call.args[1] if len(call.args) > 1 else \
            next((k.value for k in call.keywords if k.arg == "nodes"), None)
        nodes = read(expr)
        if nodes is None:
            unread.append("cf_controls_client.py:%d row %s: nodes %s not read"
                          % (call.lineno, rid, "missing" if expr is None else ast.unparse(expr)))
        else:
            ns["row"](rid, nodes, [], None)
            refs += [("cf_controls_client.py", rid, "row", n) for n in ns["ROWS"][-1]["nodes"]]
        for sub in ast.walk(call):
            owner[id(sub)] = rid
    for call in calls:
        expr = next((k.value for k in call.keywords if k.arg == "nodes"), None)
        if call.func.id not in ("M", "T", "C") or expr is None \
                or (isinstance(expr, ast.Constant) and expr.value is None):
            continue
        where = "%s %s (line %d)" % (call.func.id, _label(call.args[0]) if call.args else "?",
                                     call.lineno)
        nodes = read(expr)
        if nodes is None:
            unread.append("cf_controls_client.py:%d %s: nodes= %s not read"
                          % (call.lineno, where, ast.unparse(expr)))
        else:
            rid = owner.get(id(call), "outside a row()")
            refs += [("cf_controls_client.py", rid, where, n) for n in nodes]
    return refs, unread


def _pulled_in(name, seen):
    """What importing control module name would pull in that the guard may
    not import, read by ast: main, a test_ module, a relative import, or a
    module of backend/tests or backend/api other than a control module in
    IMPORTED, whose own imports are read the same way."""
    seen.add(name)
    out = []
    for n in ast.walk(_tree(os.path.join(HERE, name + ".py"))):
        if isinstance(n, ast.Import):
            mods = [a.name.split(".")[0] for a in n.names]
        elif isinstance(n, ast.ImportFrom):
            mods = ["." * n.level + (n.module or "")] if n.level else [n.module.split(".")[0]]
        else:
            continue
        for m in mods:
            if m in IMPORTED:
                if m not in seen:
                    out += _pulled_in(m, seen)
            elif m == "main" or m.startswith(("test_", ".")) \
                    or any(os.path.isfile(os.path.join(d, m + ".py")) for d in (HERE, API)):
                out.append("%s.py:%d imports %s" % (name, n.lineno, m))
    return out


def _no_def(node, files):
    """Why node has no def in the test file the harness runs, or None. The
    harnesses run backend/tests/<node>: the file is the part before '::' and
    the def the part after it (Class::method for a method), less any '[...]'
    parameters."""
    fname, sep, rest = node.partition("::")
    if not sep:
        return "the node names no file part before '::'"
    if fname not in files:
        path = os.path.join(HERE, fname)
        files[fname] = None
        if os.path.isfile(path):
            body = _tree(path).body
            files[fname] = (
                {st.name for st in body if isinstance(st, _DEFS)},
                {st.name: {s.name for s in st.body if isinstance(s, _DEFS)}
                 for st in body if isinstance(st, ast.ClassDef)})
    if files[fname] is None:
        return "backend/tests/%s is no file" % fname
    funcs, classes = files[fname]
    names = [p.split("[", 1)[0] for p in rest.split("::")]
    if (len(names) == 1 and names[0] in funcs) or \
            (len(names) == 2 and names[1] in classes.get(names[0], ())):
        return None
    return "%s has no def %s" % (fname, "::".join(names))


def test_every_control_row_node_has_a_def():
    ns = _rows_namespace()
    refs = []
    for r in list(ns["ROWS"]):
        refs += [("cf_controls_rows.py", r["row"], "row", n) for n in r["nodes"]]
        members = ([("mutant", m) for m in r["mutants"]]
                   + ([("twin", r["twin"])] if r["twin"] else [])
                   + [("class", m) for m in r["classes"]])
        for kind, m in members:
            refs += [("cf_controls_rows.py", r["row"], "%s %s" % (kind, m["id"]), n)
                     for n in m.get("nodes") or ()]
    client, bad = _client_refs(ns)
    refs += client
    seen, pulled = set(), []
    for name in IMPORTED:
        if name not in seen:
            pulled += _pulled_in(name, seen)
    assert not pulled, ("a control module the guard imports pulls in", pulled)
    for name in IMPORTED:
        refs += [(name + ".py", r["row"], "row", r["node"])
                 for r in importlib.import_module(name).ROWS]
    files = {}
    for path, rid, where, node in refs:
        why = _no_def(node, files)
        if why:
            bad.append("%s %s %s: %s: %s" % (path, rid, where, node, why))
    assert not bad, ("control row nodes without a def", bad)


def test_the_typed_class_tuple_copies_equal_mains():
    found = _binds(_tree(MAIN_PY).body, CLASSES)
    assert len(found) == 1 and isinstance(found[0].value, ast.Dict), \
        ("main.py binds %s" % CLASSES, [st.lineno for st in found])
    mains = {ast.literal_eval(k): (ast.literal_eval(v), v.lineno)
             for k, v in zip(found[0].value.keys, found[0].value.values)}
    body = _tree(ROWS_PY).body
    bad = []
    for name, cls in COPIES:
        binds = _binds(body, name)
        if len(binds) != 1:
            bad.append("cf_controls_rows.py binds %s %d times" % (name, len(binds)))
            continue
        try:
            copy = ast.literal_eval(binds[0].value)
        except ValueError:
            copy = ast.unparse(binds[0].value)
        want, line = mains.get(cls, (None, None))
        if copy != want:
            bad.append("cf_controls_rows.py:%d %s = %r; main.py:%s %s[%r] = %r"
                       % (binds[0].lineno, name, copy, line, CLASSES, cls, want))
    assert not bad, ("class tuple copies out of date", bad)

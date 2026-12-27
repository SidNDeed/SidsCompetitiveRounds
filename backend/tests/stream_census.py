"""SR-CEIL5: a NAME-keyed lint over the readers of a stored telemetry stream.

IT IS A LINT, NOT A PROOF. It reads source text and catches the forms listed
below; a reader written in another form passes unseen, so a green run says
only that none of the listed forms is outside the rule. Forms it is known
not to see: a name built in a variable first (`key = f"{p}_fps_timeline"`,
then `row[key]`); a C# local split more than 80 lines after it is bound; an
entry that calls the rule on its argument and ignores the answer. What a
stream's reader does with a bad value is proved by the behaviour tests
(test_report_sample_ceiling.py), not here.

Scope: every tracked backend Python file outside backend/tests (the api, the
Discord bot, the title ladders, the tools) and every plugin/*.cs file.

The lint is keyed by NAME. NAME_RE and FFA_NAMES hold the stream column and
field names; the SQL aliases a query gives one of them are added from the
query text itself. The forms it catches: a literal or f-string key in a
subscript, .get, .pop or getattr; an attribute; a dict value; any other
literal naming a stream. Each must sit inside the one rule (a RULE_ENTRIES call, as its first argument), or be a
write, or carry a reasoned allow-list entry keyed by file, enclosing scope,
name and context. A variable bound to a stream name (a `for` over a tuple of
names, as in the 1v2 recent map's `m[dmg_key]`) makes every subscript, .get
and getattr through that variable a site of its own.

Every RULE_ENTRIES function is itself checked: its body must call the core
rule (sample_rule) on its first parameter. That catches an entry that parses
by itself; it does not check what the entry returns.

The client half catches: a Split (any overload) on a plugin/*.cs line that
names a stream, on a local bound to one within the next 80 lines, and in the
body of a method a stream is passed into on one line, unless that method is
the parser or carries an allow-list reason;
every chart reader's own body must call the parser.
"""
import ast
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.normpath(os.path.join(HERE, ".."))
REPO = os.path.normpath(os.path.join(BACKEND, ".."))
PLUGIN = os.path.join(REPO, "plugin")

# ── the name table ──────────────────────────────────────────────────────────
NAME_RE = re.compile(r"^(?:\w+_)?(?:fps|ping|hit|block|damage|damage_dealt|kill|macro)_timeline$"
                     r"|^point_times$|^point_timeline$|^(?:pl|op)_(?:fps|ping|hit|block|dmg)_tl$")
# The FFA scoring timeline is the bare column "timeline" (ffa_matches.timeline).
FFA_NAMES = frozenset({"timeline"})

# The core rule (sample_rule.py) and THE entries every reader may call. An
# entry other than a core function is checked to call the core rule itself.
CORE_RULE = frozenset({"sample_rows", "sample_values", "sample_tokens", "sample_arity", "block_is_v2",
                       "ffa_score_events", "sample_stream_over_ceiling"})
RULE_ENTRIES = {
    # name: (module file that defines it, or None for a core function / alias)
    "sample_rows": None, "sample_values": None, "block_is_v2": None, "ffa_score_events": None,
    "sample_stream_over_ceiling": None, "sample_tokens": None, "sample_arity": None,
    "_sample_rows": None, "_block_is_v2": None, "_report_ffa_events": None, "_sample_arity": None,
    "_report_sample_tokens": None,
    "sample_stream_out": "api/schemas.py", "_sample_out": None,
    "ffa_timeline_out": "api/schemas.py", "_ffa_timeline_out": None,
    "streams_out": "api/schemas.py", "_streams_out": None,
    "_report_block_era": "api/main.py",
    "_report_stream_unread": "api/main.py",
    "_viewer_timeline": "api/main.py",
    "parse_timeline": "api/title_ladders.py",
    "_csv_ints": "discord_bot.py", "_pair_series": "discord_bot.py", "_pair_is_v2": "discord_bot.py",
    "_ffa_point_series": "discord_bot.py",
    "_timeline_display": "api/admin_evidence.py",
    "_point_progress": "api/flag_evidence.py", "_macro_windows": "api/flag_evidence.py",
}
# Aliases: the imported name -> the defined name its body check is run on.
ENTRY_ALIASES = {"_sample_out": "sample_stream_out", "_ffa_timeline_out": "ffa_timeline_out",
                 "_streams_out": "streams_out"}
# Request-model instances: the field validators applied the rule at intake.
VALIDATED_BASES = frozenset({"report", "tele", "tel", "rep", "body", "entry", "p", "pl"})
VALIDATED_ONLY_IN = ("api/main.py",)

_SQL_ALIAS = re.compile(r"\b(?:\w+\.)?(\w+)\)?\s+AS\s+(\w+)", re.I)


def arity_of(name):
    if "macro" in name:
        return 3
    if re.search(r"(hit|block)_(timeline|tl)$", name) or name == "point_timeline":
        return 2
    return 1


# Only the test tree is outside the census (backend/sql included, SR-CEIL6).
EXCLUDED_TOP = ("tests",)


def census_scope(paths):
    """The census files among backend-relative paths: every .py outside
    EXCLUDED_TOP."""
    return sorted(p for p in paths if p.endswith(".py") and p.split("/")[0] not in EXCLUDED_TOP)


def backend_files():
    """The tracked backend Python files in scope (git ls-files: tracked files
    only, no tree walk)."""
    import subprocess
    r = subprocess.run(["git", "-C", REPO, "ls-files", "--", "backend"], capture_output=True, text=True, check=True)
    rels = [line[len("backend/"):] for line in r.stdout.splitlines() if line.startswith("backend/")]
    return census_scope(rels)


def _is_name(s, aliases):
    return isinstance(s, str) and (bool(NAME_RE.match(s)) or s in FFA_NAMES or s in aliases)


def sql_aliases(tree):
    """alias -> column for every `<stream column> AS <alias>` in query text."""
    out = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and " " in node.value:
            for m in _SQL_ALIAS.finditer(node.value):
                col, alias = m.group(1), m.group(2)
                if NAME_RE.match(col) and not NAME_RE.match(alias):
                    out[alias] = col
    return out


def _parents(tree):
    par = {}
    for node in ast.walk(tree):
        for ch in ast.iter_child_nodes(node):
            par[ch] = node
    return par


def _scope(node, par):
    names = []
    n = node
    while n in par:
        n = par[n]
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.append(n.name)
    return ".".join(reversed(names)) or "<module>"


def _call_name(call):
    f = call.func
    if isinstance(f, ast.Name):
        return f.id
    if isinstance(f, ast.Attribute):
        return f.attr
    return None


def _wrapped(expr, par, name, aliases):
    """(ok, why) for a read expression: ok when it is the first argument of a
    rule entry (with the name's part count where the entry takes one)."""
    p = par.get(expr)
    if isinstance(p, ast.Call) and p.args and p.args[0] is expr:
        cn = _call_name(p)
        if cn in RULE_ENTRIES:
            col = aliases.get(name, name)
            if cn in ("_sample_out", "sample_stream_out", "sample_values", "_sample_values") and col not in FFA_NAMES:
                want = arity_of(col)
                a1 = p.args[1] if len(p.args) > 1 else None
                got = a1.value if isinstance(a1, ast.Constant) else None
                if isinstance(a1, ast.Call) and _call_name(a1) == "sample_field_arity":
                    got = want   # the field's own part count, by the rule's table
                if got != want:
                    return False, f"{cn}(<read>, {got}) but {col} has {want} part(s)"
            return True, cn
    return False, "not inside a rule entry"


def _bindings(tree, par, aliases):
    """{(for-node, var): [names]} for loops whose target binds stream names."""
    consts = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) \
                and isinstance(node.value, (ast.Tuple, ast.List)):
            vals = [e.value for e in node.value.elts if isinstance(e, ast.Constant)]
            if vals and any(_is_name(v, aliases) for v in vals):
                consts[node.targets[0].id] = node.value
    out = []
    for node in ast.walk(tree):
        gens = []
        if isinstance(node, (ast.For, ast.AsyncFor)):
            gens.append((node.target, node.iter, node))
        elif isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            for g in node.generators:
                gens.append((g.target, g.iter, node))
        for target, it, owner in gens:
            seq = it
            if isinstance(seq, ast.Name) and seq.id in consts:
                seq = consts[seq.id]
            if not isinstance(seq, (ast.Tuple, ast.List)):
                continue
            for elt in seq.elts:
                if isinstance(target, ast.Name) and isinstance(elt, ast.Constant) and _is_name(elt.value, aliases):
                    out.append((owner, target.id, elt.value, elt))
                elif isinstance(target, ast.Tuple) and isinstance(elt, ast.Tuple):
                    for t, e in zip(target.elts, elt.elts):
                        if isinstance(t, ast.Name) and isinstance(e, ast.Constant) and _is_name(e.value, aliases):
                            out.append((owner, t.id, e.value, e))
    return out, consts


def census_py(rel, src, allow=None):
    """(sites, violations) for one Python file. A site is (line, scope, name,
    context); a violation adds the reason. `allow` maps (rel, scope, name,
    context) -> reason; used entries are recorded in `used`."""
    tree = ast.parse(src)
    par = _parents(tree)
    aliases = sql_aliases(tree)
    sites, bad, used = [], [], set()
    binds, consts = _bindings(tree, par, aliases)
    bound_elts = {id(e) for _o, _v, _n, e in binds}
    const_elts = {id(e) for t in consts.values() for e in t.elts}

    def judge(node, name, ctx, expr):
        scope = _scope(node, par)
        site = (getattr(node, "lineno", 0), scope, name, ctx)
        sites.append(site)
        if expr is not None:
            ok, why = _wrapped(expr, par, name, aliases)
            if ok:
                return
        else:
            why = ctx
        key = (rel, scope, name, ctx)
        if allow is not None and key in allow:
            used.add(key)
            return
        bad.append(site + (why,))

    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            # SR-CEIL6: an f-string key (row[f"{o}_fps_timeline"]) names a stream too.
            tmpl = "".join(v.value if isinstance(v, ast.Constant) else "x" for v in node.values)
            if not NAME_RE.match(tmpl):
                continue
            p = par.get(node)
            if isinstance(p, ast.Subscript) and p.slice is node:
                if not isinstance(p.ctx, (ast.Store, ast.Del)):
                    judge(node, tmpl, "f-subscript", p)
            elif isinstance(p, ast.Call) and p.args and p.args[0] is node and isinstance(p.func, ast.Attribute) \
                    and p.func.attr in ("get", "pop"):
                judge(node, tmpl, "f-get", p)
            elif isinstance(p, ast.Call) and len(p.args) >= 2 and p.args[1] is node and isinstance(p.func, ast.Name) \
                    and p.func.id == "getattr":
                judge(node, tmpl, "f-getattr", p)
            continue
        if isinstance(node, ast.Constant) and _is_name(node.value, aliases):
            name = node.value
            p = par.get(node)
            if isinstance(p, ast.Subscript) and p.slice is node:
                if isinstance(p.ctx, (ast.Store, ast.Del)):
                    continue   # a write
                if name in FFA_NAMES or name in aliases or NAME_RE.match(name):
                    judge(node, name, "subscript", p)
                continue
            if isinstance(p, ast.Call) and p.args and p.args[0] is node and isinstance(p.func, ast.Attribute) \
                    and p.func.attr in ("get", "pop"):
                judge(node, name, "get", p)
                continue
            if isinstance(p, ast.Call) and len(p.args) >= 2 and p.args[1] is node and isinstance(p.func, ast.Name) \
                    and p.func.id in ("getattr", "setattr", "hasattr"):
                if p.func.id == "setattr":
                    continue
                judge(node, name, p.func.id, p if p.func.id == "getattr" else None)
                continue
            if isinstance(p, ast.Dict) and node in p.keys:
                v = p.values[p.keys.index(node)]
                if isinstance(v, ast.Constant) and v.value is None:
                    continue
                head = v.values[0] if isinstance(v, ast.BoolOp) else v.body if isinstance(v, ast.IfExp) else v
                if isinstance(head, ast.Call) and _call_name(head) in RULE_ENTRIES:
                    continue
                if isinstance(head, ast.Attribute) and isinstance(head.value, ast.Name) \
                        and head.value.id in VALIDATED_BASES and rel in VALIDATED_ONLY_IN:
                    continue   # a request model field: the validator applied the rule
                judge(node, name, "dict-value", None)
                continue
            if id(node) in bound_elts or id(node) in const_elts:
                continue   # judged through the variable it binds
            if name in FFA_NAMES and not isinstance(p, (ast.Compare, ast.Call, ast.Tuple, ast.List, ast.Set)):
                continue
            judge(node, name, type(p).__name__.lower(), None)
        elif isinstance(node, ast.Attribute) and _is_name(node.attr, aliases) and node.attr not in FFA_NAMES:
            if isinstance(node.ctx, (ast.Store, ast.Del)):
                continue
            if isinstance(node.value, ast.Name) and node.value.id in VALIDATED_BASES and rel in VALIDATED_ONLY_IN:
                continue   # a request model instance: the validator applied the rule
            judge(node, node.attr, "attribute", node)
        elif isinstance(node, ast.Attribute) and node.attr in FFA_NAMES and isinstance(node.ctx, ast.Load) \
                and isinstance(node.value, ast.Name) and node.value.id not in VALIDATED_BASES:
            judge(node, node.attr, "attribute", node)

    # Variables bound to a stream name: every key use through them is a site.
    for owner, var, name, _elt in binds:
        for n in ast.walk(owner):
            expr = None
            if isinstance(n, ast.Subscript) and isinstance(n.slice, ast.Name) and n.slice.id == var:
                if isinstance(n.ctx, (ast.Store, ast.Del)):
                    continue
                expr = n
            elif isinstance(n, ast.Call) and n.args and isinstance(n.args[0], ast.Name) and n.args[0].id == var \
                    and isinstance(n.func, ast.Attribute) and n.func.attr in ("get", "pop"):
                expr = n
            elif isinstance(n, ast.Call) and len(n.args) >= 2 and isinstance(n.args[1], ast.Name) \
                    and n.args[1].id == var and isinstance(n.func, ast.Name) and n.func.id == "getattr":
                expr = n
            if expr is not None:
                judge(n, name, f"via:{var}", expr)
    return sites, bad, used


def entry_calls_core(src, fname):
    """True when function `fname` in `src` calls a core rule function (or a
    checked entry) with its first parameter, or a value derived from it. The
    call is all it looks for: an entry that ignores the answer passes."""
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == fname:
            if not node.args.args:
                return False
            # SR-CEIL6: the rule must be called on the entry's OWN argument
            # (or a value derived from it), not on a constant.
            derived = {node.args.args[0].arg}
            changed = True
            while changed:
                changed = False
                for n in ast.walk(node):
                    targets, value = [], None
                    if isinstance(n, ast.Assign):
                        targets, value = n.targets, n.value
                    elif isinstance(n, (ast.AugAssign, ast.AnnAssign)) and n.value is not None:
                        targets, value = [n.target], n.value
                    elif isinstance(n, (ast.For, ast.comprehension)):
                        targets, value = [n.target], n.iter
                    if value is None or not any(isinstance(x, ast.Name) and x.id in derived for x in ast.walk(value)):
                        continue
                    for t in targets:
                        for x in ast.walk(t):
                            if isinstance(x, ast.Name) and x.id not in derived:
                                derived.add(x.id)
                                changed = True
            for n in ast.walk(node):
                if isinstance(n, ast.Call):
                    cn = _call_name(n)
                    if cn in CORE_RULE or (cn in RULE_ENTRIES and cn != fname):
                        if any(isinstance(x, ast.Name) and x.id in derived
                               for a in list(n.args) + [k.value for k in n.keywords] for x in ast.walk(a)):
                            return True
            return False
    return False


# ── the allow-list: (file, scope, name, context) -> reason ─────────────────
_FIELD_TABLE = "names a field in the rule's own table of stream fields; it reads no stored value"
ALLOW_PY = {}
for _n in ("point_timeline", ):
    ALLOW_PY[("api/sample_rule.py", "sample_field_arity", _n, "compare")] = _FIELD_TABLE
for _n in ("hit_timeline", "block_timeline"):
    ALLOW_PY[("api/sample_rule.py", "sample_field_arity", _n, "tuple")] = _FIELD_TABLE
ALLOW_PY[("api/schemas.py", "sample_ceiling_applied", "timeline", "compare")] = (
    "selects the FFA timeline key so the FFA token rule is applied to its value")
for _n in ("point_timeline", "point_times", "player_fps_timeline", "opp_fps_timeline", "player_ping_timeline",
           "opp_ping_timeline", "player_hit_timeline", "opp_hit_timeline", "player_block_timeline",
           "opp_block_timeline", "player_damage_timeline", "opp_damage_timeline"):
    ALLOW_PY[("api/schemas.py", "MatchHistoryEntry", _n, "call")] = (
        "names the response fields the rule's output validator (_stream_out_rule) is attached to")
ALLOW_PY[("api/schemas.py", "FfaMatchReport", "timeline", "call")] = (
    "names the request field the FFA token rule validator (_ffa_timeline_rule) is attached to")
ALLOW_PY[("api/admin_evidence.py", "<module>", "local_macro_timeline", "call")] = (
    "the evidence registry's column name; the value is read through _display_value and _timeline_display, which apply the rule")
for _n in ("fps_timeline", "ping_timeline", "hit_timeline", "block_timeline", "damage_dealt_timeline"):
    ALLOW_PY[("api/main.py", "<module>", _n, "set")] = (
        "the quarantine scrub's field classes: names payload paths to classify, reads no stored stream")
    ALLOW_PY[("api/main.py", "get_match_by_code._side2v2", _n, "via:k")] = (
        "t is a telemetry row already returned by _streams_out (the rule applied to every stream) two lines up")
for _n in ("kill_timeline", "point_timeline", "point_times"):
    ALLOW_PY[("api/main.py", "<module>", _n, "set")] = (
        "the quarantine scrub's field classes: names payload paths to classify, reads no stored stream")
for _n in ("timeline", "kill_timeline", "damage_dealt_timeline"):
    ALLOW_PY[("api/main.py", "<module>", _n, "tuple")] = (
        "the quarantine scrub's field classes: names payload paths to classify, reads no stored stream")
ALLOW_PY[("api/main.py", "_triage_group_view", "timeline", "dict-value")] = (
    "rep is an FfaMatchReport the request model built from the stored payload; its timeline passed the FFA token rule")


# ── the client half ─────────────────────────────────────────────────────────
CS_NAME = re.compile(r"\b(?:\w*_)?(?:fps|ping|hit|block|damage|damage_dealt|kill|macro)_timeline\b"
                     r"|\bpoint_times\b|\bpoint_timeline\b"
                     r"|\b\w*(?:Fps|Ping|Hit|Block|Damage|DamageDealt|Kill|Macro)(?:Timeline|Tl)\b"
                     r"|\bpointTimes\b|\bpointTimeline\b|\bpairHit\b|\bpairBlock\b|\bmySeries\b|\boppSeries\b"
                     r"|\bpairSeries\b|\bdamage_timeline_by_steam\b|\.timeline\b")
CS_SPLIT = re.compile(r"\.Split\s*\(")
CS_PARSER = re.compile(r"SessionReportRules\.(?:SampleRows|SampleInts|SamplePairs|FfaScoreEvents|BlockIsV2|SteamStringMap)\s*\(")
# Each chart reader: its OWN body must call the parser and may not split.
# (file, stripped line) -> reason: a Split on a line that names a stream.
ALLOW_CS_SPLIT = {}
# (file, method) -> reason: a method a stream is passed into that splits text.
ALLOW_CS_FLOW = {
    ("SessionReportRules.cs", "FfaScoreEvents"): "THE parser of the FFA scoring timeline (the server's ffa_score_events)",
    ("ApiClient.cs", "ClampTimeline"): (
        "the outgoing report writer: decimates the mod's own stream to the field's length before sending, "
        "and puts the marker back; it reads no stored stream"),
}
# (file, stripped line) -> reason: a "v2|" StartsWith/Substring outside the parser.
ALLOW_CS_MARKER = {
    ("ApiClient.cs", 'if (t.StartsWith("v2|", StringComparison.Ordinal)) { prefix = "v2|"; t = t.Substring(3); }'): (
        "the outgoing writer's clamp keeps the mod's own marker aside while it decimates, then restores it"),
}
CS_READERS = {
    "CompetitiveUI.cs": ("ParseFpsSeries", "ParsePairSeries", "ParseIntSeriesKeepZeros", "DrawPointMarkers",
                         "PaintScoreGraph"),
    "NativeUI.cs": ("ParseFfaTimeline", "CumulativeToDps"),
}


def cs_bodies(src, method):
    """The brace-matched bodies of EVERY definition (each overload) of `method`."""
    out = []
    for m in re.finditer(r"\b(?:static|private|public|internal|protected)\b[^;{}()=]*\b" + re.escape(method)
                         + r"\s*\(", src):
        i = src.find("{", m.end())
        semi = src.find(";", m.end())
        if i < 0 or 0 <= semi < i:
            continue
        depth = 0
        for j in range(i, len(src)):
            c = src[j]
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    out.append(src[i:j + 1])
                    break
    return out


def cs_body(src, method):
    """All of `method`'s overload bodies joined, or None when it is not defined."""
    bodies = cs_bodies(src, method)
    return "\n".join(bodies) if bodies else None


def _cs_strip_comments(line):
    k = line.find("//")
    if k >= 0 and line[:k].count('"') % 2 == 0:
        return line[:k]
    return line


_CS_BIND = re.compile(r"(?:\b(?:var|string)\s+|^\s*)(\w+)\s*=(?!=)\s*([^;]*)")
_CS_CALL = re.compile(r"\b([A-Z]\w*)\s*\(([^()]*(?:\([^()]*\)[^()]*)*)\)")


def census_cs(files, allow_split=None, allow_flow=None):
    """(sites, violations). files: {name: src}. A site is a line naming a
    stream; a violation is a split on such a line, a split inside a method a
    stream is passed into (unless allowed), or a reader whose own body does
    not call the parser."""
    allow_split = allow_split or {}
    allow_flow = allow_flow or {}
    sites, bad, used = [], [], set()
    callees = {}
    for name, src in files.items():
        for n, raw in enumerate(src.splitlines(), 1):
            line = _cs_strip_comments(raw)
            if not CS_NAME.search(line):
                continue
            sites.append((name, n))
            if CS_SPLIT.search(line):
                key = (name, line.strip())
                if key in allow_split:
                    used.add(("split",) + key)
                else:
                    bad.append((name, n, raw.strip(), "a Split on a line naming a stream"))
            for m in _CS_CALL.finditer(line):
                if CS_NAME.search(m.group(2)):
                    callees.setdefault(m.group(1), set()).add((name, n))
            # SR-CEIL6: a local bound to a stream and split on a later line.
            for m in _CS_BIND.finditer(line):
                if not CS_NAME.search(m.group(2)):
                    continue
                var = m.group(1)
                lines = src.splitlines()
                for k in range(n, min(len(lines), n + 80)):
                    later = _cs_strip_comments(lines[k])
                    if re.search(r"\b" + re.escape(var) + r"\s*(?:\?\.|\.)\s*Split\s*\(", later):
                        key = (name, var)
                        if key in allow_split:
                            used.add(("split",) + key)
                        else:
                            bad.append((name, k + 1, later.strip(), f"{var} is bound to a stream on line {n} and split"))
                        break
    for meth, where in sorted(callees.items()):
        for fname, src in files.items():
            body = cs_body(src, meth)
            if body is None:
                continue
            if CS_SPLIT.search(body):
                key = (fname, meth)
                if key in allow_flow:
                    used.add(("flow",) + key)
                else:
                    bad.append((fname, meth, sorted(where)[:3], "a method a stream is passed into splits text"))
    for fname, readers in CS_READERS.items():
        src = files.get(fname)
        if src is None:
            continue
        for meth in readers:
            body = cs_body(src, meth)
            if body is None:
                bad.append((fname, meth, "reader not found"))
            elif not CS_PARSER.search(body):
                bad.append((fname, meth, "reader body does not call the parser"))
            elif CS_SPLIT.search(body):
                bad.append((fname, meth, "reader body splits text"))
    return sites, bad, used

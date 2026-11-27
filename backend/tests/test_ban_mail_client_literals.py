"""BAN-MAIL-1 (RULING-BAN-MAIL-T0 section 5 M6): the client's literals are read from the fold's C#, not typed again.

The fold (887617f3) is not an ancestor of this branch, so its files stand in data/ban_mail_fold/ (RULING-BAN-MAIL-T1
Q5 and Q7): BanRules.cs, BanUI.cs and BanState.cs byte for byte, and of ApiClient.cs one excerpt of three ranges:
StampVersionHeader whole (it sets X-Ban-Token, and the condition it sets it under) and the four ban request
methods. Before any literal is read, each whole copy's git blob id (sha1 over "blob <length>", a zero byte and the
bytes) is recomputed against manifest.json, and the excerpt's sha256 likewise; a difference refuses.

What is read, and what each must match on the server:
- the header the client sends the ban token in, set once and only when BanRules.CarriesBanToken(req.url) holds, is
  the header _ban_caller reads;
- the four requests of the excerpt (method and path) are routes of main.app, and the paths BanRules names are too;
- the JSON keys the excerpt sends are fields of the request models (SteamAuthRequest, _BanAppealReq), the thread's
  query words are parameters of its handler, and its page size is within MAIL_PAGE_MAX;
- AppealSubjectMax, AppealBodyMax and MintSpacingSeconds equal MAIL_SUBJECT_MAX, MAIL_BODY_MAX and
  BAN_MINT_SPACING_S;
- every snake-case word BanRules and BanState quote is a word the server's ban routes write (the string constants
  of their functions), or one of OTHER below, each with the surface it belongs to.
- answer by answer (FIX1 F5, below): every branch of the server function that builds an answer the client parses
  carries every key its parser reads, and the sender words, the (status, code) pairs, the waits, the page size
  against the handler's own bound and the refusal text's limits are compared with what the server emits;
Each check has a mutant (a changed copy, a renamed key, a moved limit) that turns it red; the copies as they stand
are the control. Follow-up (filed): once the fold's files reach main, this test reads them from plugin/, and the
copies and the manifest go, in one commit.
"""
import ast
import hashlib
import inspect
import json
import os
import re
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))
sys.path.insert(0, HERE)

import main  # noqa: E402
from fastapi.routing import APIRoute  # noqa: E402

DATA = os.path.join(HERE, "data", "ban_mail_fold")
MANIFEST = json.load(open(os.path.join(DATA, "manifest.json"), encoding="utf-8"))
FOLD = "887617f3677b16f94f4a32f2d8edebe2cc80cc98"

# The server functions whose string constants are the words the ban routes write.
SERVER_FUNCS = ("_ban_facts", "_ban_mint_spaced", "_ban_mint", "steam_auth_banned", "_ban_caller", "ban_me",
                "_ban_appeal_rate_or_raise", "ban_appeal_send", "ban_appeal_thread")
# Quoted words of BanRules/BanState that belong to another surface, and where that surface is checked.
OTHER = {
    "custom": "the admin ban form's length picker id (BAN-CAP), not a ban route's word",
    "ban_reason": "GET /mod/check/{own}, the fallback; checked against check_player_registered below",
    "seconds_left": "GET /mod/check/{own}, the fallback; checked against check_player_registered below",
    "expires_at": "GET /mod/check/{own}, the fallback; checked against check_player_registered below",
    "self": "a from word the client also takes as the player's own; the server writes only you or admin",
    "player": "a from word the client also takes as the player's own; the server writes only you or admin",
    "true": "a JSON word", "false": "a JSON word", "null": "a JSON word",
    "detail": "FastAPI's error envelope, which carries the ban routes' codes",
}
FALLBACK = ("ban_reason", "seconds_left", "expires_at")


def blob_id(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def load():
    """The copies' bytes, each checked against the manifest first."""
    out = {}
    assert MANIFEST["fold_commit"] == FOLD
    for name, row in MANIFEST["files"].items():
        data = open(os.path.join(DATA, name), "rb").read()
        if blob_id(data) != row["blob"]:
            raise AssertionError("%s is not the fold's %s (blob %s)" % (name, row["source"], row["blob"]))
        out[name] = data.decode("utf-8")
    ex = MANIFEST["excerpt"]
    data = open(os.path.join(DATA, ex["file"]), "rb").read()
    if hashlib.sha256(data).hexdigest() != ex["sha256"]:
        raise AssertionError("the excerpt is not the one the manifest names")
    out["excerpt"] = data.decode("utf-8")
    return out


def _consts(fn):
    tree = ast.parse(inspect.getsource(fn).lstrip())
    doc = None
    body = tree.body[0].body
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
        doc = id(body[0].value)
    return {n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) != doc}


def server_words():
    words = set()
    for name in SERVER_FUNCS:
        words |= _consts(getattr(main, name))
    return words


def _routes():
    return {(m, r.path) for r in main.app.routes if isinstance(r, APIRoute) for m in r.methods}


def _methods(excerpt):
    """{method name: its source} for each `internal static void` of the excerpt."""
    parts = re.split(r"(?=internal static void )", excerpt)
    return {re.match(r"internal static void (\w+)\(", p).group(1): p for p in parts[1:]}


def failures(texts, consts=None):
    consts = consts or {"subject": main.MAIL_SUBJECT_MAX, "body": main.MAIL_BODY_MAX,
                        "spacing": main.BAN_MINT_SPACING_S, "page": main.MAIL_PAGE_MAX}
    bad = []
    rules, state, excerpt = texts["BanRules.cs"], texts["BanState.cs"], texts["excerpt"]
    routes = _routes()
    methods = _methods(excerpt)
    if sorted(methods) != ["BanAppealSend", "BanAppealThread", "BanMe", "PostSteamBanned"]:
        bad.append("the excerpt's methods are %s" % sorted(methods))
        return bad
    # requests: method and path
    asked = set()
    for name, src in methods.items():
        for verb, path in re.findall(r'(Post|Get)Request\(\s*\$"\{baseUrl\}(/api/v1/[^"?{]+)', src):
            asked.add((verb.upper(), path))
        for path in re.findall(r'string url = \$"\{baseUrl\}(/api/v1/[^"?{]+)', src):
            if "GetRequest(url" in src:
                asked.add(("GET", path))
    want = {("POST", "/api/v1/auth/steam/banned"), ("GET", "/api/v1/ban/me"), ("POST", "/api/v1/ban/appeal"),
            ("GET", "/api/v1/ban/appeal")}
    if asked != want:
        bad.append("the client asks %s" % sorted(asked))
    for call in sorted(asked - routes):
        bad.append("no route %s %s" % call)
    for path in sorted(set(re.findall(r'"(/api/v1/ban/[^"?{]*)"', rules))):
        if not any(p == path for _m, p in routes):
            bad.append("BanRules names %s, no route" % path)
    # the header: StampVersionHeader, the excerpt's text before its first request method
    stamp = re.split(r"(?=internal static void )", excerpt)[0]
    sets = re.findall(r'if \(([^\n]*)\)\s*\n\s*req\.SetRequestHeader\("([A-Za-z-]+)", banTok\);', stamp)
    if "private static void StampVersionHeader(" not in stamp or len(sets) != 1 \
            or "BanRules.CarriesBanToken(req.url)" not in sets[0][0]:
        bad.append("the ban token's header is set %s" % sets)
    elif sets[0][1] not in _consts(main._ban_caller):
        bad.append("the client sends the ban token as %r, which _ban_caller does not read" % sets[0][1])
    # request keys
    sent = {name: set(re.findall(r'\\"([a-z_]+)\\":', src)) for name, src in methods.items()}
    if not sent["PostSteamBanned"] or sent["PostSteamBanned"] - set(main.SteamAuthRequest.model_fields):
        bad.append("the mint sends %s" % sorted(sent["PostSteamBanned"]))
    if sent["BanAppealSend"] != set(main._BanAppealReq.model_fields):
        bad.append("the appeal sends %s" % sorted(sent["BanAppealSend"]))
    thread = methods["BanAppealThread"]
    page = re.findall(r"[?&]limit=(\d+)", thread)
    if len(page) != 1 or not 1 <= int(page[0]) <= consts["page"]:
        bad.append("the thread asks limit %s" % page)
    params = set(inspect.signature(main.ban_appeal_thread).parameters)
    for word in re.findall(r"[?&]([a-z_]+)=", thread):
        if word not in params:
            bad.append("the thread sends %s, no parameter" % word)
    # limits
    for const, key in (("AppealSubjectMax", "subject"), ("AppealBodyMax", "body"), ("MintSpacingSeconds", "spacing")):
        m = re.findall(r"internal const (?:int|double) %s = ([0-9.]+);" % const, rules)
        if len(m) != 1 or float(m[0]) != float(consts[key]):
            bad.append("%s is %s, the server's %s" % (const, m, consts[key]))
    # words
    # every string literal of the two copies that is one token starting with a lower-case letter (digits, capitals
    # after the first, hyphens and one letter included). Not seen here: a literal that starts otherwise or holds
    # a space (display text). The keys the parsers read are judged in every form by _cs_keys (answer_failures),
    # which fails on a read it does not know; this sweep adds every other quoted word of that form.
    words = server_words()
    token = r'"([a-z][A-Za-z0-9_\-]*)"'
    quoted = set(re.findall(token, rules)) | set(re.findall(token, state))
    for w in sorted(quoted - words - set(OTHER)):
        bad.append("the client quotes %r, which no ban route writes" % w)
    fallback = _consts(main.check_player_registered)
    for w in FALLBACK:
        if w in quoted and w not in fallback:
            bad.append("the fallback key %r is not check_player_registered's" % w)
    return bad


def test_the_copies_are_the_folds_and_every_literal_matches_the_server():
    texts = load()
    assert failures(texts) == []
    # the words checked are many, and the ban routes' own codes are among them
    quoted = set(re.findall(r'"([a-z][a-z_]{1,40})"', texts["BanRules.cs"]))
    assert {"ban_token", "appeal_rev", "not_banned", "ban_session_required", "appeal_rate_limited"} <= quoted


@pytest.mark.parametrize("which", ["copy", "excerpt"])
def test_a_changed_copy_is_refused(monkeypatch, which):
    load()                                                   # control
    real = open

    def flipped(path, mode="r", *a, **k):
        f = real(path, mode, *a, **k)
        name = os.path.basename(str(path))
        if "b" in mode and name == ("BanRules.cs" if which == "copy" else MANIFEST["excerpt"]["file"]):
            data = f.read()
            f.close()
            import io
            return io.BytesIO(data[:-2] + bytes([data[-2] ^ 1]) + data[-1:])
        return f
    monkeypatch.setattr("builtins.open", flipped)
    with pytest.raises(AssertionError):
        load()


@pytest.mark.parametrize("mutant", ["renamed_response_key", "renamed_request_key", "moved_limit", "moved_path",
                                    "unknown_page_size", "renamed_header", "header_without_its_condition"])
def test_each_mutant_turns_the_literal_check_red(mutant):
    texts = load()
    assert failures(texts) == []                             # control
    t = dict(texts)
    if mutant == "renamed_response_key":
        assert t["BanRules.cs"].count('"appeal_rev"') >= 1
        t["BanRules.cs"] = t["BanRules.cs"].replace('"appeal_rev"', '"appeal_revision"')
    elif mutant == "renamed_request_key":
        t["excerpt"] = t["excerpt"].replace('\\"idempotency_key\\"', '\\"idem_key\\"')
    elif mutant == "moved_limit":
        t["BanRules.cs"] = t["BanRules.cs"].replace("AppealBodyMax = 2000;", "AppealBodyMax = 2001;")
    elif mutant == "moved_path":
        t["excerpt"] = t["excerpt"].replace("/api/v1/ban/me", "/api/v1/ban/mine")
    elif mutant == "renamed_header":
        assert t["excerpt"].count('"X-Ban-Token"') == 1
        t["excerpt"] = t["excerpt"].replace('"X-Ban-Token"', '"X-Ban-Tokn"')
    elif mutant == "header_without_its_condition":
        t["excerpt"] = t["excerpt"].replace("BanRules.CarriesBanToken(req.url) && ", "")
    else:
        t["excerpt"] = t["excerpt"].replace("?limit=50", "?limit=51")
    assert t != texts
    assert failures(t), mutant


# -- FIX1 F5: each answer the client reads, the keys it parses against the keys THAT answer emits ---------------
#
# The check above takes the union of every string the ban routes hold, so a key renamed in one answer stays green
# while the same word stands in another (a lookup, another answer). Here each client parser is paired with the
# server function that builds the answer it reads, and EVERY branch that answers (each returned dict, `**` of a
# helper or of a local dict expanded) must carry every key the parser reads. The server side is read from the
# functions' own source (inspect), so a mutant is that source with one key renamed.

EMITTERS = ("_ban_facts", "_ban_mint", "_ban_mint_spaced", "ban_me", "ban_appeal_thread", "_ban_appeal_rate_or_raise",
            "_ban_caller", "ban_appeal_send", "check_player_registered", "_ban_gate_detail")
# client parser -> (the server function that builds the 200 answer it reads, the answer)
PARSERS = {
    "ParseBanSession": ("_ban_mint", "POST /api/v1/auth/steam/banned 200 (steam_auth_banned answers _ban_mint's)"),
    "ParseBanMe": ("ban_me", "GET /api/v1/ban/me 200"),
    "ParseAppealPage": ("ban_appeal_thread", "GET /api/v1/ban/appeal 200"),
    "ParseModCheck": ("check_player_registered", "GET /api/v1/mod/check/{steam_id} 200, the fallback"),
}
# client method that compares (status, code) pairs -> the server functions whose refusals it reads
CODE_READERS = {
    "ClassifyMint": ("_ban_mint",),
    "ClassifyBanMe": ("ban_me", "_ban_caller"),
    "AppealRefusalText": ("ban_appeal_send", "ban_appeal_thread", "_ban_caller", "_ban_appeal_rate_or_raise"),
}
# a client pair no branch of its server functions emits, and why that is right
UNEMITTED = {("ClassifyBanMe", 409, "not_banned"):
             "GET /ban/me answers 200 banned false after the ban's end; the client's 409 arm is a tolerance"}
# the refusals the client takes as 'unavailable' by status alone, by the server function that emits them
UNAVAILABLE = {"ClassifyMint": {"_ban_mint": ("ban_session_unavailable", "account_deleted")},
               "AppealRefusalText": {"ban_appeal_send": ("appeal_no_admin",)}}
NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "ten": 10}


def emitter_sources():
    import textwrap
    return {name: textwrap.dedent(inspect.getsource(getattr(main, name))) for name in EMITTERS}


def _fn(srcs, name):
    return ast.parse(srcs[name]).body[0]


def _unknown(name, what, node):
    """The reader refuses a form it does not know, naming the function and the form (FIX2 section 4)."""
    raise AssertionError("_returned: %s %s a form this reader does not know: %s"
                         % (name, what, ast.unparse(node)[:160]))


def _literal_status(name, call, kw, default):
    st = kw.get("status_code", default)
    if st is None:
        _unknown(name, "builds", call)
    if isinstance(st, ast.AST):
        if not (isinstance(st, ast.Constant) and type(st.value) is int):
            _unknown(name, "builds", call)
        st = st.value
    return st


def _answer(srcs, name, node, seen):
    """[(status, dict node or None, the function the dict stands in)] of one returned value of `name`. Known
    forms: a dict (200); JSONResponse(a dict, or content=a dict; status_code a literal int, or absent: 200);
    HTTPException(status_code=a literal int) (that status, no dict: a refusal, which _refusals reads); a tuple,
    by its first element (_ban_mint answers (answer, params)); a call of another function of `srcs`, by that
    function's own answers (each read the same way). Any other form fails, naming it."""
    if isinstance(node, ast.Tuple) and node.elts:
        return _answer(srcs, name, node.elts[0], seen)
    if isinstance(node, ast.Dict):
        return [(200, node, name)]
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        callee = node.func.id
        kw = {k.arg: k.value for k in node.keywords}
        if callee == "HTTPException":
            return [(_literal_status(name, node, kw, None), None, name)]
        if callee == "JSONResponse":
            body = node.args[0] if node.args else kw.get("content")
            if not isinstance(body, ast.Dict) or None in kw:
                _unknown(name, "builds", node)
            return [(_literal_status(name, node, kw, 200), body, name)]
        if callee in srcs and callee not in seen:
            return _branches(srcs, callee, seen)
    _unknown(name, "returns", node)


def _own_nodes(name, fn):
    """The nodes of `fn`'s own body; a nested function, lambda or class fails (its returns are not fn's)."""
    stack = list(fn.body)
    while stack:
        n = stack.pop()
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            _unknown(name, "holds", n)
        yield n
        stack.extend(ast.iter_child_nodes(n))


def _branches(srcs, name, seen=()):
    """Every answer `name` gives, each return statement's value and each raised answer, as _answer's triples.
    A raise is HTTPException(status_code=a literal int) (a refusal) or a bare `raise` (it re-raises what the
    body raised, each judged where it is raised); a bare `return`, or a raise or a return of any other form,
    fails naming it."""
    fn = _fn(srcs, name)
    seen = tuple(seen) + (name,)
    out = []
    for n in _own_nodes(name, fn):
        if isinstance(n, ast.Return):
            if n.value is None:
                _unknown(name, "returns", n)
            out.extend(_answer(srcs, name, n.value, seen))
        elif isinstance(n, ast.Raise) and n.exc is not None:
            exc = n.exc
            if not (isinstance(exc, ast.Call) and getattr(exc.func, "id", None) == "HTTPException"):
                _unknown(name, "raises", n)
            out.append((_literal_status(name, exc, {k.arg: k.value for k in exc.keywords}, None), None, name))
    return out


def _keys(d, fn, srcs):
    keys = set()
    for k, v in zip(d.keys, d.values):
        if isinstance(k, ast.Constant):
            keys.add(k.value)
        elif k is None and isinstance(v, ast.Call) and getattr(v.func, "id", None) in srcs:
            branches = _returned(srcs, v.func.id)
            assert len(branches) == 1, v.func.id
            keys |= branches[0]
        elif k is None and isinstance(v, ast.Name):
            local = [n.value for n in ast.walk(fn) if isinstance(n, ast.Assign) and isinstance(n.value, ast.Dict)
                     and any(isinstance(t, ast.Name) and t.id == v.id for t in n.targets)]
            assert len(local) == 1, v.id
            keys |= _keys(local[0], fn, srcs)
        else:
            keys.add("<a key this reader cannot name>")
    return frozenset(keys)


def _returned(srcs, name, status=200):
    """The key set of every branch of `name` that answers `status`. Every return statement and every raised
    answer is read (_branches); a form the reader does not know fails, naming it, and so does an answer of
    `status` that carries no dict."""
    out = []
    for st, d, where in _branches(srcs, name):
        if st != status:
            continue
        if d is None:
            raise AssertionError("_returned: %s answers %s with no body this reader can read" % (where, st))
        out.append(_keys(d, _fn(srcs, where), srcs))
    return out


def _items(srcs):
    """The key sets of the thread's item dicts (each `items` built by a comprehension)."""
    fn = _fn(srcs, "ban_appeal_thread")
    return [frozenset(k.value for k in c.elt.keys if isinstance(k, ast.Constant))
            for c in ast.walk(fn) if isinstance(c, ast.ListComp) and isinstance(c.elt, ast.Dict)]


def _refusals(srcs, name):
    """(status, code, keys, header names, kind) of every HTTPException(...) in `name` and every JSONResponse(...)
    that names a status_code: the code is a string detail, detail's 'error', or the content's 'error'; keys the
    body's literal keys; header names the literal names it sets. A JSONResponse without status_code is a 200
    answer (_returned reads it). A status that is not a literal int, a body that is neither a string literal
    nor a dict, or headers that are not a dict literal fail, naming the form (FIX2 section 4)."""
    out = []
    for c in ast.walk(_fn(srcs, name)):
        if not isinstance(c, ast.Call) or getattr(c.func, "id", None) not in ("HTTPException", "JSONResponse"):
            continue
        kw = {k.arg: k.value for k in c.keywords}
        if c.func.id == "JSONResponse" and "status_code" not in kw:
            continue
        st = kw.get("status_code")
        if not (isinstance(st, ast.Constant) and type(st.value) is int):
            _unknown(name, "builds", c)
        body = kw.get("detail") if c.func.id == "HTTPException" else kw.get("content")
        if body is None and c.func.id == "JSONResponse" and c.args:
            body = c.args[0]
        code, keys = None, frozenset()
        if isinstance(body, ast.Constant) and isinstance(body.value, str):
            code = body.value
        elif isinstance(body, ast.Dict):
            pairs = {k.value: v for k, v in zip(body.keys, body.values) if isinstance(k, ast.Constant)}
            keys = frozenset(pairs)
            code = pairs["error"].value if isinstance(pairs.get("error"), ast.Constant) else None
        else:
            _unknown(name, "builds", c)
        heads = kw.get("headers")
        if heads is not None and not isinstance(heads, ast.Dict):
            _unknown(name, "builds", c)
        names = frozenset(k.value for k in heads.keys if isinstance(k, ast.Constant)) if heads is not None \
            else frozenset()
        out.append((kw["status_code"].value, code, keys, names, c.func.id))
    return out


def _cs_method(text, name):
    m = re.findall(r"internal static [\w<>?]+ %s\([^)]*\)\s*\{(.*?)\n        \}\n" % name, text, re.S)
    assert len(m) == 1, name
    return m[0]


_CS_READERS = ("Str", "Long", "Raw", "Bool")
_CS_METHODS = ("ContainsKey", "TryGetValue")


def _cs_keys(body, var):
    """The keys a C# body reads off the dictionary `var`: Str|Long|Raw|Bool(var, "k"), var.ContainsKey("k"),
    var.TryGetValue("k", ...) and var["k"], any key text. Any other read of `var` -- another accessor taking
    it first, a key that is not a literal, another method, an indexer by a non-literal -- fails, naming the
    form (FIX2 section 4); `out var` and `var == null` are no read of a key."""
    v = re.escape(var)
    keys = set(re.findall(r'\b(?:%s)\(%s, "([^"]+)"' % ("|".join(_CS_READERS), v), body))
    keys |= set(re.findall(r'\b%s\.(?:%s)\("([^"]+)"' % (v, "|".join(_CS_METHODS)), body))
    keys |= set(re.findall(r'\b%s\["([^"]+)"\]' % v, body))
    unknown = [m.group(0) for m in re.finditer(r'\b(\w+)\(%s,\s*(?!["\s])' % v, body)]
    unknown += [m.group(0) for m in re.finditer(r'\b(\w+)\(%s, "' % v, body) if m.group(1) not in _CS_READERS]
    unknown += [m.group(0) for m in re.finditer(r'(?<![\w.])%s\.(\w+)' % v, body) if m.group(1) not in _CS_METHODS]
    unknown += [m.group(0) for m in re.finditer(r'\b%s\[(?!")' % v, body)]
    assert not unknown, ("_cs_keys: %s is read in a form this reader does not know" % var, unknown)
    return keys


def _route_query_bound(path, name):
    for r in main.app.routes:
        if isinstance(r, APIRoute) and r.path == path and "GET" in r.methods:
            for q in r.dependant.query_params:
                if q.name == name:
                    got = {}
                    for meta in q.field_info.metadata:
                        for attr in ("ge", "le"):
                            if getattr(meta, attr, None) is not None:
                                got[attr] = getattr(meta, attr)
                    return got
    return None


def _signature_bound(srcs, name, param):
    """ge and le of `param`'s Query(...) default in the function's own source, names resolved on main."""
    fn = _fn(srcs, name)
    args = fn.args.args[len(fn.args.args) - len(fn.args.defaults):]
    for a, d in zip(args, fn.args.defaults):
        if a.arg == param and isinstance(d, ast.Call):
            out = {}
            for k in d.keywords:
                if k.arg in ("ge", "le"):
                    out[k.arg] = k.value.value if isinstance(k.value, ast.Constant) else getattr(main, k.value.id)
            return out
    return None


def answer_failures(texts, srcs):
    bad = []
    rules = texts["BanRules.cs"]
    # 1. each parser's keys in every 200 branch of the answer it reads
    for parser, (fname, answer) in PARSERS.items():
        want = _cs_keys(_cs_method(rules, parser), "m")
        branches = _returned(srcs, fname)
        if not want or not branches:
            bad.append("%s: no keys (%s) or no answering branch (%s)" % (parser, want, branches))
        for b in branches:
            if want - b:
                bad.append("%s: %s parses %s, a branch emits %s" % (answer, parser, sorted(want - b), sorted(b)))
    # the items: the five keys both ways
    item_keys = _cs_keys(_cs_method(rules, "ParseAppealPage"), "im")
    items = _items(srcs)
    if len(items) != 1 or items[0] != item_keys:
        bad.append("the page's items emit %s, the client parses %s" % (items, sorted(item_keys)))
    # 2. the sender word: the caller's own is a word the client takes as its own, every other is not
    own = set(re.findall(r'string\.Equals\(From, "([a-z]+)"', rules))
    # every IfExp with a string arm counts (a nested or one-sided choice of the word is then refused, not passed)
    words = [n for n in ast.walk(_fn(srcs, "ban_appeal_thread")) if isinstance(n, ast.IfExp)
             and any(isinstance(a, ast.Constant) and isinstance(a.value, str) for a in (n.body, n.orelse))]
    if len(words) != 1 or not all(isinstance(a, ast.Constant) for a in (words[0].body, words[0].orelse)) \
            or words[0].body.value not in own or words[0].orelse.value in own:
        bad.append("the page's from words %s, the client's own words %s"
                   % ([ast.unparse(w) for w in words], sorted(own)))
    # 3. the (status, code) pairs the client compares: every emission of that status is that code
    for method, funcs in CODE_READERS.items():
        body = _cs_method(rules, method)
        pairs = {(int(s), c) for s, c in re.findall(r'st == (\d+) && CodeOf\(resp\) == "([a-z_]+)"', body)}
        pairs |= {(int(s), c) for s, c in re.findall(r'st == (\d+) \|\| code == "([a-z_]+)"', body)}
        pairs |= {(int(s), c) for c, s in re.findall(r'code == "([a-z_]+)" \|\| st == (\d+)', body)}
        if not pairs:
            bad.append("%s compares no code" % method)
        emitted = [x for f in funcs for x in _refusals(srcs, f)]
        for st, code in sorted(pairs):
            at = [c for s, c, _k, _h, _f in emitted if s == st]
            if any(c != code for c in at):
                bad.append("%s reads %s as %s; the server emits %s" % (method, st, code, at))
            if not at and (method, st, code) not in UNEMITTED:
                bad.append("%s reads %s %s; no branch emits it" % (method, st, code))
            wrong = [s for s, c, _k, _h, _f in emitted if c == code and s != st]
            if wrong:
                bad.append("%s reads %s under %s; the server emits it under %s" % (method, code, st, wrong))
        # unavailable by status
        m = re.findall(r"if \(((?:st == \d+(?: \|\| )?)+)\) return Outcome\.Unavailable;", body) or \
            re.findall(r"if \(((?:st == \d+(?: \|\| )?)+)\) return I18n\.Tr\(\"Mail to the admins is unavailable", body)
        statuses = {int(s) for s in re.findall(r"\d+", m[0])} if m else set()
        for f, codes in UNAVAILABLE.get(method, {}).items():
            for s, c, _k, _h, _x in _refusals(srcs, f):
                if c in codes and s not in statuses:
                    bad.append("%s answers %s %s, which %s does not take as unavailable %s"
                               % (f, s, c, method, sorted(statuses)))
    # 4. the waits: every 429 of the two routes carries retry_after where RetryAfter reads it, and the header
    ra = _cs_method(rules, "RetryAfter")
    head = re.findall(r'LastIndexOf\("\\n([A-Za-z-]+):"', ra)
    top, inner = "retry_after" in _cs_keys(ra, "m"), "retry_after" in _cs_keys(ra, "d") and "detail" in _cs_keys(ra, "m")
    waits = [x for f in ("_ban_mint_spaced", "_ban_appeal_rate_or_raise") for x in _refusals(srcs, f) if x[0] == 429]
    if len(set(head)) != 1 or len(waits) != 2:
        bad.append("the wait's header %s, the 429s %s" % (head, waits))
    for st, code, keys, heads, kind in waits:
        read = (kind == "JSONResponse" and top) or (kind == "HTTPException" and inner)
        if "retry_after" not in keys or not read or heads != {head[0] if head else None}:
            bad.append("a 429 (%s) carries %s and headers %s" % (code, sorted(keys), sorted(heads)))
    # 5. the page size the client asks is inside the handler's own bound, as served
    asked = re.findall(r"[?&]limit=(\d+)", _methods(texts["excerpt"])["BanAppealThread"])
    bound = _signature_bound(srcs, "ban_appeal_thread", "limit")
    if bound != _route_query_bound("/api/v1/ban/appeal", "limit") and srcs == emitter_sources():
        bad.append("the source's bound %s is not the served route's" % bound)
    if len(asked) != 1 or not bound or not bound.get("ge", 1) <= int(asked[0]) <= bound.get("le", 0):
        bad.append("the client asks limit %s, the handler bounds %s" % (asked, bound))
    # 6. the limits the page's refusal text names
    said = re.findall(r"one message every (\d+) minutes and ([a-z]+) a day", rules)
    if len(said) != 1 or int(said[0][0]) != main.BAN_APPEAL_SPACING_MIN \
            or NUMBER_WORDS.get(said[0][1]) != main.BAN_APPEAL_DAY_MAX:
        bad.append("the client says %s, the server spaces %s min and allows %s a day"
                   % (said, main.BAN_APPEAL_SPACING_MIN, main.BAN_APPEAL_DAY_MAX))
    # 7. the sign-in refusal: the detail's fixed start is the prefix IsBannedSignInRefusal reads
    prefix = re.findall(r'r\.Detail\.StartsWith\("([A-Za-z]+)"', _cs_method(rules, "IsBannedSignInRefusal"))
    gate = [n for n in ast.walk(_fn(srcs, "_ban_gate_detail")) if isinstance(n, ast.JoinedStr)]
    if len(prefix) != 1 or len(gate) != 1 or not isinstance(gate[0].values[0], ast.Constant) \
            or not gate[0].values[0].value.startswith(prefix[0]):
        bad.append("the sign-in refusal starts %s, the client reads %s" % (gate and ast.unparse(gate[0]), prefix))
    return bad


def test_each_answer_carries_every_key_its_parser_reads():
    texts = load()
    srcs = emitter_sources()
    assert answer_failures(texts, srcs) == []
    # not compared, and why: Cache-Control no-store is a directive to caches between server and client, and no
    # client copy reads a header but the wait's line (asserted, so a copy that starts reading one is noticed)
    assert not any("Cache-Control" in t or "no-store" in t for t in texts.values())


# (function, old, new): one renamed emitted key, one branch, per row of the round's table marked Green, plus
# created_at and each row marked "not checked" or "not compared" that this test now compares
EMITTED_MUTANTS = {
    "created_at": ("ban_appeal_thread", '"created_at": _mail_iso', '"created_on": _mail_iso'),
    "reason": ("_ban_facts", '{"reason": ban["reason"]', '{"why": ban["reason"]'),
    "banned_at": ("_ban_facts", '"banned_at": _ban_end_iso', '"banned_on": _ban_end_iso'),
    "id": ("ban_appeal_thread", '{"id": str(r["id"])', '{"mid": str(r["id"])'),
    "subject": ("ban_appeal_thread", '"subject": r["subject"]', '"title": r["subject"]'),
    "body": ("ban_appeal_thread", '"body": r["body"]', '"text": r["body"]'),
    "banned (one branch)": ("ban_me", 'return {"banned": True,', 'return {"is_banned": True,'),
    "ban_expires_at (one branch)": ("ban_me", '"ban_expires_at": None,', '"ban_expires": None,'),
    "ban_seconds_left (one branch)": ("ban_me", '"ban_seconds_left": None,', '"seconds_left": None,'),
    "appeal_rev (one branch)": ("ban_me", '"ban_seconds_left": None, "appeal_rev": rev}',
                                '"ban_seconds_left": None, "appeal_revision": rev}'),
    "items (one branch)": ("ban_appeal_thread", 'return {"items": [], "next_cursor": None}',
                           'return {"entries": [], "next_cursor": None}'),
    "next_cursor (one branch)": ("ban_appeal_thread", '"next_cursor": nxt}', '"cursor": nxt}'),
    "retry_after (one branch)": ("_ban_mint_spaced", '"retry_after": int(wait)', '"retry_in": int(wait)'),
    "not_banned (one branch)": ("_ban_mint", 'detail="not_banned"), None', 'detail="ban_over"), None'),
    "ban_session_required (one branch)": ("ban_appeal_thread", 'status_code=401, detail="ban_session_required"',
                                          'status_code=401, detail="session_required"'),
    "fallback ban_reason": ("check_player_registered", '"ban_reason": (ban["reason"]', '"reason": (ban["reason"]'),
    "Retry-After header (one branch)": ("_ban_appeal_rate_or_raise", 'headers={"Retry-After": str(wait)}',
                                        'headers={"Retry-In": str(wait)}'),
    "the handler's query-limit bound": ("ban_appeal_thread", "le=MAIL_PAGE_MAX", "le=49"),
    "the sender word admin": ("ban_appeal_thread", 'else "admin"', 'else "self"'),
    "the sender word you": ("ban_appeal_thread", '"you" if r["mine"]', '"me" if r["mine"]'),
    "a 409 status": ("ban_appeal_send", 'raise HTTPException(status_code=409, detail="not_banned")\n        key',
                     'raise HTTPException(status_code=410, detail="not_banned")\n        key'),
    "an unavailable status": ("_ban_mint", 'status_code=410, detail="account_deleted"',
                              'status_code=400, detail="account_deleted"'),
    "the sign-in refusal's start": ("_ban_gate_detail", 'f"Banned: ', 'f"Ban: '),
}
CLIENT_MUTANTS = {
    "the page's ten-minute text": ("one message every 10 minutes", "one message every 15 minutes"),
    "the page's five-a-day text": ("minutes and five a day", "minutes and four a day"),
}


@pytest.mark.parametrize("mutant", sorted(EMITTED_MUTANTS) + sorted(CLIENT_MUTANTS))
def test_each_renamed_emitted_key_turns_the_answer_check_red(mutant):
    texts = load()
    srcs = emitter_sources()
    assert answer_failures(texts, srcs) == []                # control
    if mutant in EMITTED_MUTANTS:
        name, old, new = EMITTED_MUTANTS[mutant]
        assert srcs[name].count(old) == 1, (name, old)
        srcs = dict(srcs, **{name: srcs[name].replace(old, new)})
    else:
        old, new = CLIENT_MUTANTS[mutant]
        assert texts["BanRules.cs"].count(old) == 1, old
        texts = dict(texts, **{"BanRules.cs": texts["BanRules.cs"].replace(old, new)})
    assert answer_failures(texts, srcs), mutant


# FIX2 section 4: the answer readers refuse a form they do not know, naming it, rather than pass over it.
UNKNOWN_FORMS = {
    "an early dict(...) return in ban_me": (
        "ban_me", '        ban = caller["ban"]\n',
        '        ban = caller["ban"]\n        return dict(banned=True, appeal_rev=rev)\n',
        "dict(banned=True, appeal_rev=rev)"),
    "a JSONResponse with a status read from a name": (
        "_ban_mint_spaced", "status_code=429", "status_code=_ban_status", "status_code=_ban_status"),
    "a bare return in the page": (
        "ban_appeal_thread", '        caller = await _ban_caller(request, db)\n',
        '        caller = await _ban_caller(request, db)\n        return\n', "return"),
}


@pytest.mark.parametrize("plant", [None] + sorted(UNKNOWN_FORMS))
def test_an_answer_form_the_readers_do_not_know_fails_naming_it(plant):
    """Control (None): the real sources read clean. Each plant is a form _branches and _refusals do not know;
    the check fails with an AssertionError that names the planted form (before FIX2 the first was skipped)."""
    texts = load()
    srcs = emitter_sources()
    if plant is None:
        assert answer_failures(texts, srcs) == []
        return
    name, old, new, named = UNKNOWN_FORMS[plant]
    assert srcs[name].count(old) == 1, (name, old)
    srcs = dict(srcs, **{name: srcs[name].replace(old, new)})
    with pytest.raises(AssertionError) as e:
        answer_failures(texts, srcs)
    assert "a form this reader does not know" in str(e.value) and named in str(e.value), str(e.value)


@pytest.mark.parametrize("plant", [("Str(m, \"reason\")", "Int(m, \"reason\")"),
                                   ("Str(m, \"reason\")", "Str(m, key)"),
                                   ("m.ContainsKey(\"detail\")", "m.Has(\"detail\")")],
                         ids=["another accessor", "a key that is no literal", "another method"])
def test_a_client_read_the_key_reader_does_not_know_fails_naming_it(plant):
    """FIX2 section 4: _cs_keys fails on a read of the answer it does not know (the first of each in BanRules)."""
    texts = load()
    old, new = plant
    assert old in texts["BanRules.cs"], old
    texts = dict(texts, **{"BanRules.cs": texts["BanRules.cs"].replace(old, new, 1)})
    with pytest.raises(AssertionError, match="a form this reader does not know"):
        answer_failures(texts, emitter_sources())

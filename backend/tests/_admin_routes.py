"""CLIENT-FOLD-4-FIX2 H2: the routes the server answers only for an admin or a chat
moderator, read from the server's own route table, and the client's request calls
of those routes, read from plugin/. Shared by test_client_fold_fix2.py's censuses.

SERVER. Every route decorator in backend/api/*.py (`@app.get("...")`, `@router.post`,
any `@<name>.<verb>(` whose first argument is a string), its router's prefix where the
file declares one (`<name> = APIRouter(prefix="...")`), and the handler's body up to
the next decorator or top-level definition. A route is ADMIN when that body calls one
of the server's authority checks (AUTHORITY below): the admin signature check, the
admin check or the chat moderator check. A check the body hands to a call by value
(`await h.run(_require_admin, ...)`, the read handle's runner that the quarantine list
and its triage reads use) counts as a call of it (PASSED below), and so does a helper
whose body calls one or hands one on.

CLIENT. Every request call (REQUEST below) inside a static method of a plugin file,
with the route its method body names: a literal "/api/v1/..." (its interpolations
read as one path segment) or a path constant of AdminModel or BanListRules. A client
route that no server route matches is UNMATCHED: the census names it."""
import io
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.abspath(os.path.join(HERE, "..", "api"))

AUTHORITY = re.compile(r"\b(?:_require_admin|_verify_admin_hmac|_require_chat_moderator)\s*\(")
DECOR = re.compile(r"^@(\w+)\.(get|post|put|delete|patch)\(\s*[rf]?\"([^\"]+)\"", re.M)
PREFIX = re.compile(r"^(\w+)\s*=\s*\w*Router\(([^)]*)\)", re.M)
TOP = re.compile(r"^(?:@|def |async def |class |[A-Za-z_]\w*\s*=)", re.M)

REQUEST = re.compile(r"\b(GetRequest|PostRequest|PostRequestWithRetry|PostRequestWithRetryAnswered|PostRequestRaw|SendRequest|FetchAdminRead)\(")
LITERAL = re.compile(r"/api/v1/[^\"?\s]*")
CONST = re.compile(r"\b(AdminModel|BanListRules|BanRules)\.(\w*Path\w*)\b")
CONST_DECL = re.compile(r"\b(\w*Path\w*)\s*=\s*\"(/api/v1/[^\"]*)\"")

_SERVER = {}


DEF = re.compile(r"^(?:async )?def (\w+)", re.M)
CALLNAME = re.compile(r"\b(_\w+)\s*\(")
# A name handed to a call by value with a further argument after it: `h.run(_require_admin, ...)`.
# The comma is required, so prose in a docstring such as "(_verify_admin_hmac)." is not read as one.
PASSED = re.compile(r"[(,]\s*(_\w+)\s*,")


def _named(body):
    """The underscore names a body calls or hands to a call by value."""
    return CALLNAME.findall(body) + PASSED.findall(body)


def _texts():
    out = []
    for name in sorted(os.listdir(API)):
        if name.endswith(".py"):
            with io.open(os.path.join(API, name), encoding="utf-8") as fh:
                out.append((name, fh.read()))
    return out


def _until_top(text, at):
    nxt = TOP.search(text, at)
    return text[at:nxt.start() if nxt else len(text)]


def authority_helpers(texts):
    """The server functions that refuse a caller without the admin or moderator flag:
    the three checks, and every top-level function whose body calls one (to a fixpoint)."""
    bodies = {}
    for _, text in texts:
        for mo in DEF.finditer(text):
            bodies.setdefault(mo.group(1), []).append(_until_top(text, mo.end()))
    auth = {"_require_admin", "_verify_admin_hmac", "_require_chat_moderator"}
    grew = True
    while grew:
        grew = False
        for name, bs in bodies.items():
            if name not in auth and any(c in auth for b in bs for c in _named(b)):
                auth.add(name)
                grew = True
    return auth


def server_routes():
    """[(verb, path, admin)] of the server's route table."""
    if _SERVER:
        return _SERVER["routes"]
    _SERVER["routes"] = routes_of(_texts())
    return _SERVER["routes"]


def routes_of(texts):
    """[(verb, path, admin)] of the routes the given [(file name, text)] declare."""
    routes = []
    auth = authority_helpers(texts)
    for name, text in texts:
        prefixes = {}
        for mo in PREFIX.finditer(text):
            p = re.search(r"prefix\s*=\s*\"([^\"]*)\"", mo.group(2))
            prefixes[mo.group(1)] = p.group(1) if p else ""
        for mo in DECOR.finditer(text):
            obj, verb, path = mo.group(1), mo.group(2), mo.group(3)
            if obj != "app" and "router" not in obj.lower():
                continue
            full = (prefixes.get(obj, "") + path) if obj != "app" else path
            # the handler: the def after this decorator (and any stacked ones), to the next top-level line
            d = re.compile(r"^(?:async )?def \w+", re.M).search(text, mo.end())
            if not d:
                continue
            body = _until_top(text, d.end())
            routes.append((verb.upper(), full, any(c in auth for c in _named(body))))
    return routes


_PAT = {}


def _pattern(path):
    if path not in _PAT:
        _PAT[path] = _pattern_raw(path)
    return _PAT[path]


def _pattern_raw(path):
    return re.compile("^" + re.sub(r"\\\{[^}]*\\\}", "[^/]+", re.escape(path.rstrip("/"))) + "/?$")


# Routes the client calls that this tree's server table does not hold (they are served
# by another lane's server change), each with its class as its contract states it:
# CONTRACT-ADMIN-1124 (the overview and the moderator log: "admins alone"), the bans
# lane's admin routes (details and links: admin-signed), and the bans lane's player
# routes (the appeal, the own ban state, the banned-at-sign-in note: any player).
ELSEWHERE = {
    ("GET", "/api/v1/admin/overview"): "admin",
    ("GET", "/api/v1/admin/modlog"): "admin",
    ("GET", "/api/v1/admin/bans/links"): "admin",
    ("POST", "/api/v1/admin/ban/details"): "admin",
    ("GET", "/api/v1/ban/appeal"): "open",
    ("POST", "/api/v1/ban/appeal"): "open",
    ("GET", "/api/v1/ban/me"): "open",
    ("POST", "/api/v1/auth/steam/banned"): "open",
}


def normal(path):
    """A client path with each interpolation read as one segment; an interpolation glued
    to the end of the last segment (a query built in code, `current{q}`) is dropped, and
    a literal cut inside an interpolation ends the path there."""
    path = re.sub(r"(?<=[\w-])\{[^}]*\}$", "", path)
    path = re.sub(r"\{[^}]*\}", "X", path)
    path = re.sub(r"\{.*$", "X", path)
    return path.rstrip("/")


_CLS = {}


def classify(verb, path):
    if (verb, path) not in _CLS:
        _CLS[(verb, path)] = _classify_raw(verb, path)
    return _CLS[(verb, path)]


def _classify_raw(verb, path):
    """'admin', 'open' or 'unmatched' for a client request (its verb and path). A path
    whose literal ends inside the route (a '/' followed by code, or an interpolation cut
    by a quote) is read as a prefix: every server route of the verb that begins so."""
    cut = path.endswith("/") or path.count("{") > path.count("}")
    if cut:
        pre = re.sub(r"\{[^}]*\}", "X", re.sub(r"\{[^}]*$", "", path))
        hits = [a for v, p, a in server_routes() if v == verb and re.sub(r"\{[^}]*\}", "X", p).startswith(pre)]
        if hits:
            return "admin" if any(hits) else "open"
    path = normal(path)
    hits = [a for v, p, a in server_routes() if v == verb and _pattern(p).match(path)]
    if hits:
        return "admin" if any(hits) else "open"
    return ELSEWHERE.get((verb, path), "unmatched")


def constants(src):
    """The path constants of AdminModel and BanListRules, by name."""
    out = {}
    for f in ("AdminModel.cs", "BanListRules.cs", "BanRules.cs"):
        for mo in CONST_DECL.finditer(src.get(f, "")):
            out[mo.group(1)] = mo.group(2)
    return out


def method_routes(body, consts):
    """The client paths a method body names."""
    paths = [m.group(0) for m in LITERAL.finditer(body)]
    paths += [consts[m.group(2)] for m in CONST.finditer(body) if m.group(2) in consts]
    return paths


# the argument that carries the completion, by request helper (0-based)
CALLBACK_ARG = {"GetRequest": 1, "PostRequest": 2, "PostRequestWithRetry": 2, "PostRequestWithRetryAnswered": 2,
                "PostRequestRaw": 2, "SendRequest": 3, "FetchAdminRead": 4}


def _args(masked, open_at):
    """[(start, end)] of the top-level arguments of the call whose '(' stands at open_at."""
    d, j, start, out = 0, open_at, open_at + 1, []
    while j < len(masked):
        ch = masked[j]
        if ch in "([{":
            d += 1
        elif ch in ")]}":
            d -= 1
            if d == 0:
                out.append((start, j))
                return out
        elif ch == "," and d == 1:
            out.append((start, j))
            start = j + 1
        j += 1
    return out


def verb_of(kind, masked, args):
    if kind in ("GetRequest", "FetchAdminRead"):
        return "GET"
    if kind == "SendRequest":
        m = re.search(r"\"(\w+)\"", masked[args[0][0]:args[0][1]]) if args else None
        return m.group(1).upper() if m else "?"
    return "POST"


def request_sites(src, methods):
    """Every request call in a static method of a plugin file: a dict with file, method,
    kind, verb, the method's paths with their classes, the completion's text and its
    offsets in the method's body. `methods(text)` is the test's method finder."""
    consts = constants(src)
    out = []
    for f, t in sorted(src.items()):
        if not f.endswith(".cs") or "/" in f or not REQUEST.search(t):
            continue
        for name, bodies in methods(t).items():
            for orig, masked in bodies:
                calls = list(REQUEST.finditer(masked))
                if not calls:
                    continue
                paths = method_routes(orig, consts)
                for mo in calls:
                    kind = mo.group(1)
                    args = _args(masked, mo.end() - 1)
                    verb = verb_of(kind, orig, args)
                    k = CALLBACK_ARG[kind]
                    cb = (args[k][0], args[k][1]) if len(args) > k else None
                    out.append({"file": f, "method": name, "kind": kind, "verb": verb, "body": orig, "masked": masked,
                                "classes": {p: classify(verb, p) for p in paths}, "callback": cb,
                                "callback_text": orig[cb[0]:cb[1]].strip() if cb else ""})
    return out

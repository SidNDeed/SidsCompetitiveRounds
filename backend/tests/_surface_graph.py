"""CLIENT-FOLD-4-FIX2: the call graph of plugin/'s static methods and the surfaces the
admin and ban code makes (H1, M2, M4), shared by test_client_fold_fix2.py.

OPERATION (H1). A surface is MADE when a method assigns a static field a new
GameObject, an Instantiate or an editor's Open(...), or sets true an IMGUI popup state
(a static bool that a Draw method of its class opens with `if (!state) return;`). The
census reads every such site in a method REACHED from the admin and ban code: every
method of NativeUI.Admin.cs and BanAdminUI.cs, every method that sends a request to an
admin or moderator route or hands one a completion, and the Draw method of every popup
state the reach opens. A callee whose body leaves the page (it calls ClosePageWindows or
TeardownOverlaySurfaces) is not entered: what it opens belongs to the next page.
ApiClient (requests), I18n (text) and UIFactory (children of the parent it is handed)
make no surface of their own and are not entered."""
import re

from test_client_fold_fix1 import HEAD, _assigned, _close, _masked_of, _plugin, _statics

NU = "NativeUI.cs"
SKIP = {"ApiClient", "I18n", "UIFactory"}
VALUE_TYPES = re.compile(r"^(?:bool|int|uint|float|double|long|byte|short|char|Vector2|Vector3|Color|Rect|GUIStyle|Texture2D|Font|KeyCode|DateTime|TimeSpan)\??$")
CLASS_DECL = re.compile(r"\b(?:class|struct)\s+(\w+)")
CALLX = re.compile(r"(?<![\w.])(?:(\w+)\.)?(\w+)\s*\(")
KW = {"if", "for", "foreach", "while", "switch", "catch", "using", "lock", "return", "new", "typeof", "nameof",
      "sizeof", "default", "base", "this"}
GATE = re.compile(r"\{\s*if\s*\(\s*!\s*(\w+)\s*\)\s*return\s*;")
SITE = re.compile(r"(?<![\w.])(\w+)\s*=\s*(new GameObject\(|(?:UnityEngine\.)?(?:Object\.)?Instantiate\(|[\w.]+\.Open\(|true\b)")
REGISTRY = re.compile(r"PageSurfaces\s*=\s*new SurfaceSet\(\)((?:\s*\.Add\(\"[^\"]*\",\s*[\w.]+\))+)\s*;")
LEAVES = re.compile(r"(?<![\w.])(?:ClosePageWindows|TeardownOverlaySurfaces)\s*\(")
# CLIENT-FOLD-6 FIX 1 M4: an expression-bodied static method (`static void X(..) => Y(..);`,
# the info popup's bridge NativeUI.ShowInfoPopupRaw is one); its body runs from the `=>` to
# the `;` that ends it at depth 0
EXPR_HEAD = re.compile(r"^[ \t]+(?:(?:public|internal|private|protected)\s+)?static\s+(?!class\b)[\w.<>\[\], ]+?\s(\w+)\s*\([^;{]*?\)\s*=>", re.M)
_FM = {}


def _expr_end(m, i):
    """The `;` that ends the expression starting at i, outside every bracket."""
    depth = 0
    for j in range(i, len(m)):
        ch = m[j]
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif ch == ";" and depth == 0:
            return j
    return len(m)


def file_methods(f, t):
    """[(class, name, body start, end)] of a file's static methods, by the innermost class:
    a block body from its brace, an expression body (FIX 1 M4) from its `=>`."""
    if t in _FM:
        return _FM[t]
    m = _masked_of(t)
    spans = []
    for mo in CLASS_DECL.finditer(m):
        ob = m.find("{", mo.end())
        if ob != -1:
            spans.append((ob, _close(m, ob), mo.group(1)))
    out = []
    for mo in HEAD.finditer(m):
        if mo.group(1) in KW:
            continue
        ob = mo.end() - 1
        inner = [s for s in spans if s[0] < mo.start() < s[1]]
        cls = "NativeUI" if f.startswith("NativeUI") else (min(inner, key=lambda s: s[1] - s[0])[2] if inner else f)
        out.append((cls, mo.group(1), ob, _close(m, ob)))
    for mo in EXPR_HEAD.finditer(m):
        if mo.group(1) in KW:
            continue
        a = mo.end()
        inner = [s for s in spans if s[0] < mo.start() < s[1]]
        cls = "NativeUI" if f.startswith("NativeUI") else (min(inner, key=lambda s: s[1] - s[0])[2] if inner else f)
        out.append((cls, mo.group(1), a, _expr_end(m, a)))
    if len(_FM) > 80:
        _FM.clear()
    _FM[t] = out
    return out


def class_files(src):
    """class name -> the files that declare it (by the raw text)."""
    out = {}
    for f, t in _plugin(src):
        for mo in re.finditer(r"^\s*(?:(?:public|internal|private|protected|static|sealed|partial|abstract)\s+)*class\s+(\w+)", t, re.M):
            out.setdefault(mo.group(1), set()).add(f)
    out["NativeUI"] = {f for f, _ in _plugin(src) if f.startswith("NativeUI")}
    return out


def registry(src):
    """The closers of NativeUI.PageSurfaces, in order, as graph keys."""
    m = REGISTRY.search(src[NU])
    assert m, "NativeUI.PageSurfaces, the one list of the surfaces over a page, is gone"
    out = []
    for c in re.findall(r"\.Add\(\"[^\"]*\",\s*([\w.]+)\)", m.group(1)):
        out.append(tuple(c.split(".", 1)) if "." in c else ("NativeUI", c))
    return out


class Graph(object):
    def __init__(self, src):
        self.src = src
        self.cf = class_files(src)
        self.idx = {}
        self.parsed = set()

    def methods_of(self, cls):
        for f in sorted(self.cf.get(cls, ())):
            if f not in self.parsed:
                self.parsed.add(f)
                for c, n, a, b in file_methods(f, self.src[f]):
                    self.idx.setdefault((c, n), []).append((f, a, b))
        return [k for k in self.idx if k[0] == cls]

    def bodies(self, key):
        self.methods_of(key[0])
        return [(f, _masked_of(self.src[f])[a:b], a) for f, a, b in self.idx.get(key, [])]

    def callees(self, key):
        out = set()
        for f, body, _ in self.bodies(key):
            for mo in CALLX.finditer(body):
                q, n = mo.group(1), mo.group(2)
                if n in KW:
                    continue
                c = key[0] if q is None else q
                if c not in self.cf:
                    continue
                self.methods_of(c)
                if (c, n) in self.idx and (c, n) != key:
                    out.add((c, n))
        if key == ("NativeUI", "ClosePageWindows") and REGISTRY.search(self.src[NU]):
            # the list's closers are its callees; a tree without the list (the base) has none,
            # and the H1 rule test (registry) is the one red for the list's absence
            out |= set(registry(self.src))
        return out

    def leaves_page(self, key):
        return key != ("NativeUI", "ClosePageWindows") and any(LEAVES.search(b) for _, b, _ in self.bodies(key))

    def reach(self, roots, stop=True):
        seen, todo = set(roots), list(roots)
        while todo:
            k = todo.pop()
            for c in self.callees(k):
                if c in seen or c[0] in SKIP or (stop and self.leaves_page(c)):
                    continue
                seen.add(c)
                todo.append(c)
        return seen

    def popup_states(self, cls):
        out = set()
        for k in self.methods_of(cls):
            if k[1].startswith("Draw"):
                for _, body, _ in self.bodies(k):
                    mo = GATE.match(body)
                    if mo:
                        out.add(mo.group(1))
        return out

    def resets(self, keys, cls, name):
        return any(_assigned(body, {name}) for k in keys if k[0] == cls for _, body, _ in self.bodies(k))


def static_types(t):
    """static field name -> its declared type, for a file."""
    out = {}
    for mo in re.finditer(r"\bstatic\s+(?:(?:readonly|volatile)\s+)*([\w.]+(?:<[^;(){}=]*?>)?(?:\[\])*\??)\s+(\w+)\s*(?==|;|,)", _masked_of(t)):
        out[mo.group(2)] = mo.group(1)
    return out


def roots(src, admin_methods):
    out = set()
    for f in ("NativeUI.Admin.cs", "BanAdminUI.cs"):
        for c, n, a, b in file_methods(f, src[f]):
            out.add((c, n))
    call = re.compile(r"\bApiClient\.(\w+)\(")
    for f, t in _plugin(src):
        if f == "ApiClient.cs" or "ApiClient." not in t:
            continue
        m = _masked_of(t)
        for c, n, a, b in file_methods(f, t):
            if any(mo.group(1) in admin_methods for mo in call.finditer(m, a, b)):
                out.add((c, n))
    return out


def surfaces(src, admin_methods):
    """(graph, reached keys, [(class, field, kind, opener key, file, line)])."""
    g = Graph(src)
    reached = g.reach(roots(src, admin_methods))
    while True:   # the Draw method of every popup the reach opens is a handler too
        opened = {}
        for k in reached:
            for _, body, _ in g.bodies(k):
                for mo in re.finditer(r"(?<![\w.])(\w+)\s*=\s*true\b", body):
                    opened.setdefault(k[0], set()).add(mo.group(1))
        more = set()
        for cls, names in opened.items():
            for k in g.methods_of(cls):
                if k[1].startswith("Draw") and k not in reached:
                    for _, body, _ in g.bodies(k):
                        mo = GATE.match(body)
                        if mo and mo.group(1) in names:
                            more.add(k)
        if not more:
            break
        reached |= g.reach(more)
    tabs = set(TAB_BUILDER.findall(src[NU]))
    sites = []
    for key in sorted(reached):
        if key[0] == "NativeUI" and key[1] in tabs:
            continue   # a tab builder makes the page itself: destroyed with the page and made anew by its rebuild
        states = g.popup_states(key[0])
        for f, body, a in g.bodies(key):
            statics = _statics(g.src[f])
            for mo in SITE.finditer(body):
                name, kind = mo.group(1), ("flag" if mo.group(2) == "true" else "object")
                if (kind == "flag" and name not in states) or (kind == "object" and name not in statics):
                    continue
                if kind == "object" and re.match(r"\{\s*if\s*\(\s*" + name + r"\s*!=\s*null\s*\)\s*return\s*;", body):
                    continue   # a host made once when absent (a shared canvas): it shows nothing of its own
                sites.append((key[0], name, kind, key, f, g.src[f].count("\n", 0, a + mo.start()) + 1))
    return g, reached, sites


# the page build's tab builders: `tabPanels[i]=BuildXTab(`
TAB_BUILDER = re.compile(r"tabPanels\[\d+\]\s*=\s*(\w+)\(")

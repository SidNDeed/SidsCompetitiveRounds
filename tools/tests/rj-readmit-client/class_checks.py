"""Two static checks by class for a client harness (HARNESS-REDS-1, 2026-11-28).

The same text stands in each harness folder that uses it, because each folder
is standalone: tools/tests/seat-evidence-hooks, tools/tests/rj-readmit-client
and tools/tests/net-stall-detect.

1. MUTANT EDITS BY MEMBER, the form of tools/tests/dance-cards-client/
   run_tests.py (its header, and member_span). A mutant edit is
   (member, old, new): the member's declaration text occurs exactly once in
   the file, and old occurs EXACTLY ONCE inside that member, from its
   declaration to its closing brace (or its semicolon when it has no body),
   never file-wide. apply_edits() is the one way a harness plants an edit;
   check_mutants() applies every edit of every mutant to copies before any
   build and gives a named line for each miss or double.

2. STAND-IN COVERAGE. A harness compiles product text (whole plugin files, or
   members cut out of a plugin class into a class of the harness) against
   stand-ins it declares. coverage() reads that product text and names:
   - a member of a harness-declared type that the product reaches as
     Type.Member and the type does not declare, for example
     "stand-in GameStateWatcher lacks CleanPlayerName, called at
     plugin/FfaMode.cs:4848";
   - a member of the plugin class that a cut-out member comes from, reached
     by its bare name, that the class it is compiled in does not declare
     (with that class's bases and outer classes);
   - a plugin type that the product text names and the harness neither
     compiles nor stands in.
   It reads declarations from the text, with no compiler. It does not type a
   receiver, so instance access (value.Member) and framework types are
   outside it; the compiler stays the judge there.

Both checks run on text in memory: they write nothing and start no process.
"""
import bisect
import re

KEYWORDS = frozenset("""
abstract as base bool break byte case catch char checked class const continue decimal default delegate do double
else enum event explicit extern false finally fixed float for foreach goto if implicit in int interface internal
is lock long namespace new null object operator out override params private protected public readonly ref return
sbyte sealed short sizeof stackalloc static string struct switch this throw true try typeof uint ulong unchecked
unsafe ushort using virtual void volatile while var dynamic nameof when where yield async await get set add remove
value partial global init and or not with from select let join on equals into orderby ascending descending group by
""".split())
TYPE_KEYWORDS = frozenset("bool byte char decimal double float int long object sbyte short string uint ulong ushort "
                          "var dynamic void".split())
OBJECT_MEMBERS = frozenset(["Equals", "ReferenceEquals", "GetHashCode", "ToString", "GetType", "MemberwiseClone"])

_TOP = re.compile(r'//|/\*|\$@"|@\$"|\$"|@"|"|\'|(?m:^[ \t]*#)')
_HOLE = re.compile(r'//|/\*|\$@"|@\$"|\$"|@"|"|\'|[()\[\]{}:]')
_TOKEN = re.compile(r"@?[A-Za-z_]\w*|\d[\w.]*|=>|==|!=|<=|>=|&&|\|\||\?\?=?|\?\.|::|\+\+|--|[^\s\w]")
_SCOPE = re.compile(r"\bnamespace\s+(@?[A-Za-z_][\w.]*)\s*([{;])|\b(class|struct|interface|enum)\s+(@?[A-Za-z_]\w*)|[{}]")
_TYPE_IN_HEADER = re.compile(r"\b(class|struct|interface|enum)\s+(@?[A-Za-z_]\w*)")
_BRACES = re.compile(r"[{}]")
_BODY = re.compile(r"=>|[()\[\]{};]")


class EditError(Exception):
    pass


def short(s, n=70):
    s = s.replace("\r\n", "\n").replace("\n", "\\n")
    return s if len(s) <= n else s[:n - 3] + "..."


# -- lexing ----------------------------------------------------------------------------------------------------------

_BLANK_CACHE = {}


def blank(text):
    """text with comments, preprocessor lines and the text of string and
    character literals turned into spaces (newlines and offsets kept); the code
    inside an interpolation hole stays."""
    hit = _BLANK_CACHE.get(text)
    if hit is not None:
        return hit
    out = list(text)
    n = len(text)

    def wipe(a, b):
        for k in range(a, min(b, n)):
            if out[k] != "\n" and out[k] != "\r":
                out[k] = " "

    def string_end(i, prefix_len):
        prefix = text[i:i + prefix_len]
        q = i + prefix_len
        if text.startswith('"""', q):
            e = q
            while e < n and text[e] == '"':
                e += 1
            run = e - q
            close = text.find('"' * run, e)
            close = n if close < 0 else close + run
            wipe(i, close)
            return close
        verbatim, interp = "@" in prefix, "$" in prefix
        k, seg = q + 1, i
        while k < n:
            c = text[k]
            if c == '"':
                if verbatim and text.startswith('""', k):
                    k += 2
                    continue
                wipe(seg, k + 1)
                return k + 1
            if c == "\\" and not verbatim:
                k += 2
                continue
            if c == "\n" and not verbatim:
                break
            if interp and c == "{":
                if text.startswith("{{", k):
                    k += 2
                    continue
                wipe(seg, k + 1)
                close = code(k + 1, True)
                seg, k = close, close + 1
                continue
            if interp and c == "}" and text.startswith("}}", k):
                k += 2
                continue
            k += 1
        wipe(seg, k)
        return k

    def char_end(i):
        k = i + 1
        while k < n and text[k] != "'" and text[k] != "\n":
            k += 2 if text[k] == "\\" else 1
        k = min(k + 1, n)
        wipe(i, k)
        return k

    def code(k, hole):
        depth = 0
        pattern = _HOLE if hole else _TOP
        while True:
            m = pattern.search(text, k)
            if m is None:
                return n
            s, tok = m.start(), m.group()
            if tok == "//":
                e = text.find("\n", s)
                e = n if e < 0 else e
                wipe(s, e)
                k = e
            elif tok == "/*":
                e = text.find("*/", s + 2)
                e = n if e < 0 else e + 2
                wipe(s, e)
                k = e
            elif tok.endswith('"'):
                k = string_end(s, len(tok) - 1)
            elif tok == "'":
                k = char_end(s)
            elif tok.lstrip(" \t").startswith("#"):
                e = text.find("\n", s)
                e = n if e < 0 else e
                wipe(s, e)
                k = e
            elif tok in "([{":
                depth += 1
                k = s + 1
            elif tok in ")]":
                depth -= 1
                k = s + 1
            elif tok == "}":
                if depth == 0:
                    return s
                depth -= 1
                k = s + 1
            elif tok == ":" and depth == 0:
                e = text.find("}", s)
                e = n if e < 0 else e
                wipe(s, e)
                return e
            else:
                k = s + 1

    code(0, False)
    result = "".join(out)
    if len(_BLANK_CACHE) > 24:
        _BLANK_CACHE.clear()
    _BLANK_CACHE[text] = result
    return result


def ident(t):
    return bool(t) and (t[0].isalpha() or t[0] in "_@")


def tokens(blanked, start=0, end=None):
    end = len(blanked) if end is None else end
    return [(m.group(), m.start()) for m in _TOKEN.finditer(blanked, start, end)]


def generic_close(toks, i):
    """toks[i] is '<' after an identifier: the index of its matching '>' when
    the run reads as a type argument list, else -1."""
    depth = 0
    for j in range(i, min(len(toks), i + 80)):
        t = toks[j][0] if isinstance(toks[j], tuple) else toks[j]
        if t == "<":
            depth += 1
        elif t == ">":
            depth -= 1
            if depth == 0:
                return j
        elif not (ident(t) or t in (",", ".", "?", "[", "]", "::")):
            return -1
    return -1


def match_brace(blanked, k):
    """Index of the '}' that closes the '{' at k."""
    depth = 0
    for m in _BRACES.finditer(blanked, k):
        if m.group() == "{":
            depth += 1
        else:
            depth -= 1
            if depth == 0:
                return m.start()
    return len(blanked) - 1


# -- 1. mutant edits by member ---------------------------------------------------------------------------------------

def member_span(text, member):
    """(start, end) of the member whose declaration begins with `member`: from
    that text to its closing brace, or to its semicolon when it has no body.
    Braces in comments and literals do not count. `member` must occur exactly
    once in the file. When the member stands on lines of its own, the span is
    those whole lines: from the start of its first line (its indentation) to
    the end of its last line (its newline)."""
    count = text.count(member)
    if count != 1:
        raise EditError("member %r occurs %d times in the file" % (short(member), count))
    b = blank(text)
    start = text.index(member)
    paren, arrow, end = 0, False, None
    for m in _BODY.finditer(b, start):
        t = m.group()
        if t in "([":
            paren += 1
        elif t in ")]":
            paren -= 1
        elif paren:
            continue
        elif t == "=>":
            arrow = True
        elif t == "{":
            close = match_brace(b, m.start())
            if not arrow:
                end = close + 1
                break
        elif t == ";":
            end = m.end()
            break
    if end is None:
        raise EditError("member %r has no end" % short(member))
    line_start = text.rfind("\n", 0, start) + 1
    if not text[line_start:start].strip():
        start = line_start
    line_end = text.find("\n", end)
    line_end = len(text) if line_end < 0 else line_end + 1
    if not text[end:line_end].strip():
        end = line_end
    return start, end


def _nl_form(s, nl):
    s = s.replace("\r\n", "\n")
    return s.replace("\n", nl) if nl != "\n" else s


def apply_edits(text, edits):
    """text with each (member, old, new) applied in order. old must occur
    EXACTLY ONCE inside member, never file-wide; a miss or a double raises
    EditError naming the edit. Newlines follow the text's own form."""
    nl = "\r\n" if "\r\n" in text else "\n"
    for k, edit in enumerate(edits, 1):
        if len(edit) != 3 or not edit[0]:
            raise EditError("edit %d names no member" % k)
        member, old, new = (_nl_form(s, nl) for s in edit)
        a, b = member_span(text, member)
        count = text.count(old, a, b)
        if count != 1:
            raise EditError("edit %d: %r occurs %d times inside member %r" % (k, short(old), count, short(member)))
        at = text.index(old, a, b)
        text = text[:at] + new + text[at + len(old):]
    return text


def check_mutants(rows):
    """rows: (mutant name, file label, text, edits), one row per file a mutant
    edits. Every row is applied to a copy. Returns (ok, lines): one BAD line per
    row whose edit misses or doubles, then the count line."""
    lines, bad, n_edits = [], set(), 0
    for name, label, text, edits in rows:
        n_edits += len(edits)
        try:
            apply_edits(text, edits)
        except EditError as exc:
            bad.add(name)
            lines.append("BAD mutant %s (%s): %s" % (name, label, exc))
    names = set(r[0] for r in rows)
    lines.append("mutant edits (static, before any build): %d mutants, %d edits in %d file texts; each edit EXACTLY "
                 "ONCE inside its named member: %s" % (len(names), n_edits, len(rows),
                                                       "all" if not bad else "FAIL for %d mutants" % len(bad)))
    return not bad, lines


def mutant_check_controls(name, label, text, edits):
    """Planted positives for check_mutants, on one mutant: (1) its first edit's
    old text written twice inside its member must give that mutant's BAD line;
    (2) a copy of the old text outside the member (appended to the file) must
    not be counted, since the count is the member's, not the file's."""
    nl = "\r\n" if "\r\n" in text else "\n"
    member, old = _nl_form(edits[0][0], nl), _nl_form(edits[0][1], nl)
    a, b = member_span(text, member)
    at = text.index(old, a, b)
    ok1, lines1 = check_mutants([(name, label, text[:at] + old + text[at:], edits)])
    outside = text + nl + old + nl
    ok2, _ = check_mutants([(name, label, outside, edits)])
    named = (not ok1) and any(l.startswith("BAD mutant %s " % name) and "occurs 2 times" in l for l in lines1)
    out = ["mutant check control 1 (a planted double of %s's anchor inside %r): named=%s: %s"
           % (name, short(member, 50), named, lines1[0] if not ok1 else "(no line)"),
           "mutant check control 2 (a copy of the same anchor outside the member; file-wide count %d): not counted=%s"
           % (outside.count(old), ok2)]
    return named and ok2, out


# -- 2. stand-in coverage --------------------------------------------------------------------------------------------

class TypeInfo(object):
    __slots__ = ("name", "local", "qualified", "kind", "label", "line", "open", "close", "outer", "bases",
                 "harness", "members", "text")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))


def _split_bases(s):
    out, depth, cur = [], 0, ""
    for c in s:
        if c == "<":
            depth += 1
        elif c == ">":
            depth -= 1
        if c == "," and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += c
    out.append(cur)
    names = []
    for piece in out:
        piece = re.sub(r"<.*", "", piece).strip()
        if piece.startswith("where "):
            break
        if piece:
            names.append(piece.split(".")[-1].lstrip("@"))
    return names


_SCAN_CACHE = {}


def scan_types(label, text, harness):
    """Every type declared in text, with its namespace, outer type, bases and
    body span. Members are read lazily (type_members)."""
    key = (label, harness, text)
    if key in _SCAN_CACHE:
        return _SCAN_CACHE[key]
    if len(_SCAN_CACHE) > 512:
        _SCAN_CACHE.clear()
    _SCAN_CACHE[key] = types = _scan_types(label, text, harness)
    return types


def _scan_types(label, text, harness):
    b = blank(text)
    starts = [0] + [m.end() for m in re.finditer("\n", b)]
    scopes, types, pending, file_ns = [], [], None, ""
    for m in _SCOPE.finditer(b):
        if m.group(1):
            name = re.sub(r"\s+", "", m.group(1)).replace("@", "")
            if m.group(2) == ";":
                file_ns = name
            else:
                scopes.append(("ns", name))
            continue
        if m.group(3):
            name = m.group(4).lstrip("@")
            if name in KEYWORDS:
                continue
            pending = (m.group(3), name, m.start(), m.end())
            continue
        if m.group() == "{":
            if pending is not None:
                kind, name, at, end = pending
                header = b[end:m.start()]
                bases = _split_bases(header.split(":", 1)[1]) if ":" in header else []
                outer = next((s[1] for s in reversed(scopes) if s[0] == "type"), None)
                ns = ".".join(([file_ns] if file_ns else []) + [s[1] for s in scopes if s[0] == "ns"])
                local = (outer.local + "." if outer else "") + name
                info = TypeInfo(name=name, local=local, qualified=(ns + "." if ns else "") + local, kind=kind,
                                label=label, line=bisect.bisect_right(starts, at), open=m.start(),
                                close=match_brace(b, m.start()), outer=outer, bases=bases, harness=harness,
                                members=None, text=text)
                types.append(info)
                scopes.append(("type", info))
                pending = None
            else:
                scopes.append(("block", None))
        else:
            if scopes:
                scopes.pop()
    return types


def _strip_attributes(h):
    s = h.lstrip()
    while s.startswith("["):
        depth, k = 0, 0
        for k, c in enumerate(s):
            if c == "[":
                depth += 1
            elif c == "]":
                depth -= 1
                if depth == 0:
                    break
        s = s[k + 1:].lstrip()
    return s


def _last_name(toks):
    j = len(toks) - 1
    while j >= 0:
        t = toks[j]
        if t in ("]", ">"):
            opener = "[" if t == "]" else "<"
            depth = 0
            while j >= 0:
                if toks[j] == t:
                    depth += 1
                elif toks[j] == opener:
                    depth -= 1
                    if depth == 0:
                        break
                j -= 1
            j -= 1
            continue
        if ident(t) and not (j and toks[j - 1] == "operator") and t != "operator":
            return t.lstrip("@")
        return None
    return None


def _declarators(toks):
    pieces, cur, depth, i = [], [], 0, 0
    while i < len(toks):
        t = toks[i]
        if t == "<" and i and ident(toks[i - 1]):
            j = generic_close(toks, i)
            if j > 0:
                cur.extend(toks[i:j + 1])
                i = j + 1
                continue
        if t in ("(", "[", "{"):
            depth += 1
        elif t in (")", "]", "}"):
            depth -= 1
        if t == "," and depth == 0:
            pieces.append(cur)
            cur = []
        else:
            cur.append(t)
        i += 1
    pieces.append(cur)
    names = []
    for k, piece in enumerate(pieces):
        lhs = piece[:piece.index("=")] if "=" in piece else piece
        name = _last_name(lhs) if k == 0 else next((t.lstrip("@") for t in lhs if ident(t)), None)
        if name and name not in KEYWORDS:
            names.append(name)
    return names


def _header_names(header):
    h = _strip_attributes(header)
    if not h.strip():
        return []
    m = _TYPE_IN_HEADER.search(h)
    if m and m.group(2) not in KEYWORDS:
        return [m.group(2).lstrip("@")]
    toks = [t for t, _ in tokens(h)]
    for i, t in enumerate(toks):
        if t in ("(", "=>"):
            name = _last_name(toks[:i])
            return [name] if name and name not in KEYWORDS else []
        if t == "=":
            break
    return _declarators(toks)


_SEG = re.compile(r"[()\[\]{};]")


def type_members(info):
    """Names declared directly in the type's body: fields, constants, events,
    properties, methods, constructors, nested types; an enum's values."""
    if info.members is not None:
        return info.members
    b = blank(info.text)
    names = set()
    if info.kind == "enum":
        body, depth, cur = b[info.open + 1:info.close], 0, ""
        for c in body + ",":
            if c in "([{":
                depth += 1
            elif c in ")]}":
                depth -= 1
            if c == "," and depth == 0:
                mm = re.match(r"\s*(@?[A-Za-z_]\w*)", _strip_attributes(cur))
                if mm:
                    names.add(mm.group(1).lstrip("@"))
                cur = ""
            else:
                cur += c
        info.members = names
        return names
    seg, paren, k = info.open + 1, 0, info.open + 1
    while k < info.close:
        m = _SEG.search(b, k, info.close)
        if m is None:
            break
        t, k = m.group(), m.start()
        if t in "([":
            paren += 1
        elif t in ")]":
            paren -= 1
        elif t == "{" and paren == 0:
            names.update(_header_names(b[seg:k]))
            k = match_brace(b, k)
            seg = k + 1
        elif t == ";" and paren == 0:
            names.update(_header_names(b[seg:k]))
            seg = k + 1
        k += 1
    info.members = names
    return names


class Index(object):
    """Types the build compiles: harness texts (stand-ins, drivers, generated
    wrappers) and whole plugin files."""

    def __init__(self, declared, compiled):
        self.types = []
        for label, text in sorted(declared.items()):
            self.types.extend(scan_types(label, text, True))
        for label, text in sorted(compiled.items()):
            self.types.extend(scan_types(label, text, False))
        self.qualified, self.local, self.top = {}, {}, {}
        for t in self.types:
            self.qualified.setdefault(t.qualified, []).append(t)
            self.local.setdefault(t.local, []).append(t)
            if t.outer is None:
                self.top.setdefault(t.name, []).append(t)

    def members(self, group, seen=None):
        """Members of a type (all its partial parts) and of its bases that the
        build declares."""
        seen = set() if seen is None else seen
        out = set()
        for t in group:
            if id(t) in seen:
                continue
            seen.add(id(t))
            out |= type_members(t)
            for base in t.bases:
                hits = self.visible(base, t)
                if hits:
                    out |= self.members(hits, seen)
        return out

    def nested(self, group, name):
        hits = []
        for t in group:
            hits.extend(self.local.get(t.local + "." + name, []))
        return hits

    def visible(self, name, context):
        """The type a simple name means inside context (a TypeInfo or None):
        a nested type of the context, of its bases or of its outer types, else
        a top-level type."""
        seen = set()
        t = context
        while t is not None:
            group = self.local.get(t.local, [t])
            for g in self.chain(group, seen):
                hit = self.local.get(g.local + "." + name)
                if hit:
                    return hit
            t = t.outer
        return self.top.get(name, [])

    def chain(self, group, seen):
        """The group and its bases, depth first."""
        out = []
        for t in group:
            if id(t) in seen:
                continue
            seen.add(id(t))
            out.append(t)
            for base in t.bases:
                hits = self.top.get(base, []) + ([] if t.outer is None else self.local.get(t.outer.local + "." + base, []))
                out.extend(self.chain(hits, seen))
        return out


def plugin_types(plugin):
    """Top-level types the plugin declares: name -> 'plugin/File.cs:line'."""
    out = {}
    for label, text in sorted(plugin.items()):
        for t in scan_types(label, text, False):
            if t.outer is None and t.name not in out:
                out[t.name] = "%s:%d" % (label, t.line)
    return out


def class_members(plugin, name):
    """Members of a plugin class, over all its partial parts."""
    out = set()
    for label, text in sorted(plugin.items()):
        if not re.search(r"\b(class|struct)\s+" + re.escape(name) + r"\b", text):
            continue
        for t in scan_types(label, text, False):
            if t.local == name:
                out |= type_members(t)
    return out


_DECL_NEXT = frozenset(["=", ";", ",", ")", ":", "in", "&&", "||", "when"])


def _locals(toks, generic_gt):
    """Names the span declares: parameters, locals, pattern and loop
    variables, lambda parameters."""
    names = set()
    n = len(toks)
    for i in range(1, n):
        t, _ = toks[i]
        if not ident(t) or t in KEYWORDS:
            continue
        prev = toks[i - 1][0]
        nxt = toks[i + 1][0] if i + 1 < n else ""
        typeish = ((ident(prev) and (prev not in KEYWORDS or prev in TYPE_KEYWORDS))
                   or (prev == ">" and (i - 1) in generic_gt)
                   or (prev == "]" and i >= 2 and toks[i - 2][0] in ("[", ","))
                   or (prev == "?" and i >= 2 and toks[i - 2][1] + len(toks[i - 2][0]) == toks[i - 1][1]
                       and (ident(toks[i - 2][0]) or toks[i - 2][0] == ">")))
        if typeish and nxt in _DECL_NEXT:
            names.add(t.lstrip("@"))
            if nxt in ("=", ","):
                depth, j = 0, i + 1
                while j < n:
                    u = toks[j][0]
                    if u in ("(", "[", "{"):
                        depth += 1
                    elif u in (")", "]", "}"):
                        depth -= 1
                        if depth < 0:
                            break
                    elif u == ";" and depth == 0:
                        break
                    elif u == "," and depth == 0 and j + 1 < n and ident(toks[j + 1][0]) \
                            and j + 2 < n and toks[j + 2][0] in ("=", ",", ";", ")"):
                        names.add(toks[j + 1][0].lstrip("@"))
                    j += 1
        if nxt == "=>":
            names.add(t.lstrip("@"))
    for i in range(n):
        if toks[i][0] == "=>" and i and toks[i - 1][0] == ")":
            depth, j = 0, i - 1
            while j >= 0:
                u = toks[j][0]
                if u == ")":
                    depth += 1
                elif u == "(":
                    depth -= 1
                    if depth == 0:
                        break
                elif depth == 1 and ident(u) and toks[j + 1][0] in (",", ")"):
                    names.add(u.lstrip("@"))
                j -= 1
    return names


def _initializer_braces(toks, generic_gt):
    """Indexes of '{' tokens that open an object, collection or array
    initializer."""
    out = set()
    for i, (t, _) in enumerate(toks):
        if t != "{" or not i:
            continue
        j = i - 1
        prev = toks[j][0]
        if prev in ("=",):
            out.add(i)
            continue
        if prev == ")":
            depth = 0
            while j >= 0:
                u = toks[j][0]
                if u == ")":
                    depth += 1
                elif u == "(":
                    depth -= 1
                    if depth == 0:
                        break
                j -= 1
            j -= 1
        # walk back over a type expression
        while j >= 0:
            u = toks[j][0]
            if u == ">" and j in generic_gt:
                depth = 0
                while j >= 0:
                    if toks[j][0] == ">":
                        depth += 1
                    elif toks[j][0] == "<":
                        depth -= 1
                        if depth == 0:
                            break
                    j -= 1
                j -= 1
                continue
            if u in ("]", "["):
                j -= 1
                continue
            if (ident(u) and u != "new") or u in (".", "?", "::"):
                j -= 1
                continue
            break
        if j >= 0 and toks[j][0] == "new":
            out.add(i)
    return out


def coverage(declared, pieces, plugin, compiled=None, report=None):
    """declared: {label: text}, the harness's own C# texts the build compiles
    (stand-ins, drivers, generated wrappers that hold cut-out members).
    pieces: product text the build compiles, each a dict with label, text,
    start, end and, for a cut-out member, home (the harness class it is
    compiled in, by qualified or local name), origin (the plugin class it is
    cut from), origin_members (that class's member names) and scope (names
    the wrapper declares around it).
    plugin: {label: text}, every plugin source file.
    compiled: {label: text}, plugin files the build compiles whole.
    Returns (gap lines, count line)."""
    compiled = compiled or {}
    index = Index(declared, compiled)
    ptypes = plugin_types(plugin)
    gaps, seen_gap = [], {}
    reached_a, reached_b, named_c = set(), set(), set()
    lines_read = 0

    def gap(key, line):
        if key in seen_gap:
            seen_gap[key][1] += 1
            return
        seen_gap[key] = [len(gaps), 1]
        gaps.append(line)

    for p in pieces:
        text, start, end, label = p["text"], p["start"], p["end"], p["label"]
        b = blank(text)
        starts = [0] + [m.end() for m in re.finditer("\n", text)]
        lines_read += text.count("\n", start, end) + 1
        toks = tokens(b, start, end)
        generic_gt = set()
        for i, (t, _) in enumerate(toks):
            if t == "<" and i and ident(toks[i - 1][0]):
                j = generic_close(toks, i)
                if j > 0:
                    generic_gt.add(j)
        local = _locals(toks, generic_gt)
        init = _initializer_braces(toks, generic_gt)
        brace_stack, enclosing = [], []
        for i, (t, _) in enumerate(toks):
            enclosing.append(brace_stack[-1] if brace_stack else -1)
            if t == "{":
                brace_stack.append(i)
            elif t == "}" and brace_stack:
                brace_stack.pop()
        home = None
        if p.get("home"):
            home = index.qualified.get(p["home"]) or index.local.get(p["home"])
            if not home:
                gap(("home", p["home"]), "STAND-IN GAP: the class %s that holds %s's cut-out members is not declared"
                    % (p["home"], p.get("origin")))
                continue
        origin_members = set(p.get("origin_members") or ())
        own = set()
        if home is None:
            for t in scan_types(label, text, False):
                if start <= t.open < end:
                    own |= type_members(t) | {t.name}
        shadow = local | origin_members | own
        available = None
        if home is not None:
            available = index.members(home) | set(index.top) | OBJECT_MEMBERS | set(p.get("scope") or ())
            for h in home:
                o = h.outer
                while o is not None:
                    available |= index.members(index.local.get(o.local, [o]))
                    o = o.outer

        def where(pos):
            return "%s:%d" % (label, bisect.bisect_right(starts, pos))

        n = len(toks)
        for i, (t, pos) in enumerate(toks):
            if not ident(t) or t in KEYWORDS:
                continue
            prev = toks[i - 1][0] if i else ""
            if prev in (".", "?.", "::"):
                continue
            nxt = toks[i + 1][0] if i + 1 < n else ""
            if nxt == "::":
                continue
            name = t.lstrip("@")
            # a chain Type.Member[.Member...]
            parts, j = [name], i + 1
            while j + 1 < n and toks[j][0] == "." and ident(toks[j + 1][0]):
                parts.append(toks[j + 1][0].lstrip("@"))
                j += 2
            if parts[0] == "CompetitiveRounds" and len(parts) > 1:
                parts = parts[1:]
            if home is not None and name in origin_members and name not in local:
                # 2b: a bare member of the plugin class the cut-out member comes from
                named_arg = nxt == ":" and prev in ("(", ",")
                init_member = (nxt == "=" and prev in ("{", ",") and enclosing[i] in init)
                if not named_arg and not init_member:
                    reached_b.add((p["home"], name))
                    if name not in available:
                        gap(("b", p["home"], name), "STAND-IN GAP: stand-in %s lacks %s, a member of plugin class %s "
                            "reached at %s" % (p["home"], name, p.get("origin"), where(pos)))
                continue
            if parts[0] in shadow:
                continue
            group = index.visible(parts[0], home[0] if home else None)
            k = 1
            if not group:
                # a namespace-qualified type: the longest qualified prefix
                for kk in range(len(parts), 1, -1):
                    hit = index.qualified.get(".".join(parts[:kk]))
                    if hit:
                        group, k = hit, kk
                        break
            if not group:
                if parts[0] in ptypes and nxt != "(":
                    named_c.add(parts[0])
                    gap(("c", parts[0]), "STAND-IN GAP: plugin type %s (declared at %s) is named at %s, and the "
                        "harness neither compiles it nor stands it in" % (parts[0], ptypes[parts[0]], where(pos)))
                continue
            if parts[0] in ptypes:
                named_c.add(parts[0])
            # 2a: Type.Member on a type the harness declares
            while k < len(parts):
                if not any(g.harness for g in group):
                    break
                member = parts[k]
                tname = group[0].local
                reached_a.add((tname, member))
                if member not in index.members(group) and member not in OBJECT_MEMBERS:
                    gap(("a", tname, member), "STAND-IN GAP: stand-in %s lacks %s, called at %s"
                        % (tname, member, where(toks[i + 2 * k][1])))
                    break
                inner = index.nested(group, member)
                if not inner:
                    break
                group, k = inner, k + 1
    for key, (at, count) in seen_gap.items():
        if count > 1:
            gaps[at] += " (and %d more sites)" % (count - 1)
    if report is not None:
        report.update(type_member=sorted(reached_a), bare_member=sorted(reached_b), plugin_types=sorted(named_c))
    count_line = ("stand-in coverage (static, before any build): %d product spans, %d lines read; %d members of "
                  "harness-declared types reached as Type.Member; %d members of plugin classes reached by bare name "
                  "inside a harness class; %d plugin types named; %s" % (
                      len(pieces), lines_read, len(reached_a), len(reached_b), len(named_c),
                      "every one declared, compiled or stood in" if not gaps else "FAIL, %d gaps" % len(gaps)))
    return gaps, count_line


def coverage_control(declared, pieces, plugin, compiled, label, old, new, expect, what):
    """A planted positive for coverage(): declared[label] with old replaced by
    new (one stand-in member removed) must give a gap line containing expect."""
    nl = "\r\n" if "\r\n" in declared[label] else "\n"
    old, new = _nl_form(old, nl), _nl_form(new, nl)
    count = declared[label].count(old)
    if count != 1:
        return False, ["stand-in coverage control (%s): the planted edit's text occurs %d times in %s" % (what, count, label)]
    planted = dict(declared)
    planted[label] = declared[label].replace(old, new)
    gaps, _ = coverage(planted, pieces, plugin, compiled)
    hit = [g for g in gaps if expect in g]
    return bool(hit), ["stand-in coverage control (%s): named=%s: %s" % (what, bool(hit), hit[0] if hit else
                                                                          "(no line; gaps: %r)" % gaps[:3])]

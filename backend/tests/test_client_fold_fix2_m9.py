"""CLIENT-FOLD-4-FIX2 M9: every sentence the admin and ban pages show is one
numbered template, the forms built in helpers and from parameters included; no
code-owned punctuation joins a translated part.

The census is generated from the OPERATION, not from a list of lines: every
join (binary +, +=, string.Concat, string.Format, string.Join, an interpolated
string's holes and a StringBuilder's Append chain) in every function of the
admin and ban page files whose operands include a translated value. A value is
translated when it is an I18n.Tr/TrF/TrC/TrCF call, a call of a function of
the scope that returns a translated value (derived to a fixed point, so a
helper of a helper counts), a local or a struct field the function filled from
a translated value, or a parameter that some call in the scope passes a
translated value in. The census runs three ways by _source_claims.py's
machinery (tree green, mutation red, control green), each mutation named
(M-M9-<k>) for the fold's mutant runner.

What a join is, by the kinds of its operands (T translated; S a translated
chain that opens with a sentence gap or a line break; F a translated part inside
its own markup; P code text: a literal with a letter or punctuation, or one
space; W two spaces or more, a field gap; M markup only; B a line break, ". "
between whole sentences, or ""; O any other value):
  - a P directly against a T, S or F;
  - a T directly against an O or a T (word order in code), an S against a T or O;
  - two T with only a field gap between them;
  - string.Format with a translated argument (the template stands in code);
  - an interpolated string with a translated hole;
  - string.Join with a P separator over translated parts.
Not a join: markup around one part (each field in its own colour), whole
sentences or lines one after another, a field gap between a value and a
translated part, string.Join over fields with a field gap, and a translated
word in a template's place (I18n.TrF's arguments).
"""
import re

from _source_claims import CsParseError, _check, _code, _replace, _span, _tree  # noqa: F401  (_tree: the mutant runner)
from test_client_fold_fix1 import BA, NA, NU, _comment_in, _m

AP, BL, BR, BU = "AdminPageRules.cs", "BanListRules.cs", "BanRules.cs", "BanUI.cs"
SCOPE = (AP, BL, BR, BA, NA, BU)
NU_BODIES = ("private static void RefreshBannedTab()", "private static void FillAdminBanRow(GameObject row, ApiClient.BannedUserEntry e)")

TR_CALLS = ("Tr", "TrF", "TrC", "TrCF")
MODIFIERS = {"public", "internal", "private", "protected", "static", "override", "sealed", "virtual", "abstract", "readonly", "const", "extern", "unsafe", "partial", "new", "async"}
NONTEXT = {"Length", "Count", "HasValue", "Known", "State", "Int"}
TEXT_METHODS = {"Trim", "TrimEnd", "TrimStart", "ToUpper", "ToLower", "ToUpperInvariant", "ToLowerInvariant", "ToString", "ToArray", "Replace", "Substring", "PadLeft", "PadRight"}
FILLERS = {"Add", "Append", "AppendLine", "Insert", "AddRange"}
OPS = ("??=", "<<=", ">>=", "?.", "??", "=>", "==", "!=", "<=", ">=", "&&", "||", "++", "--", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "::")
# F: a translated part inside its own markup ("<b>" + name + "</b>"), a field of a row.
RANK = {"T": 8, "S": 7, "F": 6, "P": 5, "W": 4, "O": 3, "M": 2, "B": 1, "E": 0}
TRK = ("T", "S", "F")
CLASS_DECL = re.compile(r"\b(?:class|struct)\s+(\w+)")


# -- the lexer ------------------------------------------------------------------

def _str_end(text, i, verbatim):
    """The index after the closing quote of a plain or verbatim literal opening at i."""
    j = i + 1
    while j < len(text):
        c = text[j]
        if verbatim:
            if c == '"':
                if j + 1 < len(text) and text[j + 1] == '"':
                    j += 2
                    continue
                return j + 1
        else:
            if c == "\\":
                j += 2
                continue
            if c == '"' or c == "\n":
                return j + 1
        j += 1
    return j


def _decode(raw, verbatim):
    if verbatim:
        return raw.replace('""', '"')
    out, j = [], 0
    while j < len(raw):
        c = raw[j]
        if c == "\\" and j + 1 < len(raw):
            e = raw[j + 1]
            if e == "u" and j + 5 < len(raw):
                try:
                    out.append(chr(int(raw[j + 2:j + 6], 16)))
                    j += 6
                    continue
                except ValueError:
                    pass
            out.append({"n": "\n", "t": "\t", "r": "\r", "0": "\0"}.get(e, e))
            j += 2
            continue
        out.append(c)
        j += 1
    return "".join(out)


def _interp(text, i, verbatim):
    """An interpolated literal opening at the quote i: (end, text parts, hole sources)."""
    j, parts, holes = i + 1, [], []
    while j < len(text):
        c = text[j]
        if c == "{":
            if j + 1 < len(text) and text[j + 1] == "{":
                parts.append("{")
                j += 2
                continue
            depth, k, start, fmt = 0, j + 1, j + 1, None
            while k < len(text):
                d = text[k]
                if d == '"':
                    k = _str_end(text, k, False)
                    continue
                if d in "([{":
                    depth += 1
                elif d in ")]":
                    depth -= 1
                elif d == "}":
                    if depth == 0:
                        break
                    depth -= 1
                elif d in ":," and depth == 0 and fmt is None:
                    fmt = k
                k += 1
            holes.append(text[start:fmt if fmt is not None else k])
            j = k + 1
            continue
        if c == "}" and j + 1 < len(text) and text[j + 1] == "}":
            parts.append("}")
            j += 2
            continue
        if c == '"':
            if verbatim and j + 1 < len(text) and text[j + 1] == '"':
                parts.append('"')
                j += 2
                continue
            return j + 1, "".join(parts), holes
        if not verbatim and c == "\\":
            parts.append(_decode(text[j:j + 2], False))
            j += 2
            continue
        parts.append(c)
        j += 1
    return j, "".join(parts), holes


def _lex(text, base=0):
    """Tokens (kind, value, offset): s literal, i interpolated, c char, id, n number, o operator."""
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c.isspace():
            i += 1
            continue
        if c in "$@" and i + 1 < n and (text[i + 1] == '"' or (text[i + 1] in "$@" and i + 2 < n and text[i + 2] == '"')):
            pre = text[i:i + 2] if text[i + 1] != '"' else c
            q = i + len(pre)
            if "$" in pre:
                end, body, holes = _interp(text, q, "@" in pre)
                out.append(("i", (body, [_lex(h) for h in holes]), base + i))
            else:
                end = _str_end(text, q, True)
                out.append(("s", _decode(text[q + 1:end - 1], True), base + i))
            i = end
            continue
        if c == '"':
            end = _str_end(text, i, False)
            out.append(("s", _decode(text[i + 1:end - 1], False), base + i))
            i = end
            continue
        if c == "'":
            j = i + 1
            while j < n and text[j] != "'":
                j += 2 if text[j] == "\\" else 1
            out.append(("c", _decode(text[i + 1:j], False), base + i))
            i = j + 1
            continue
        if c.isalpha() or c == "_" or (c == "@" and i + 1 < n and (text[i + 1].isalpha() or text[i + 1] == "_")):
            j = i + 1
            while j < n and (text[j].isalnum() or text[j] == "_"):
                j += 1
            out.append(("id", text[i:j].lstrip("@"), base + i))
            i = j
            continue
        if c.isdigit():
            j = i + 1
            while j < n and (text[j].isalnum() or text[j] == "_" or (text[j] == "." and j + 1 < n and text[j + 1].isdigit())):
                j += 1
            out.append(("n", text[i:j], base + i))
            i = j
            continue
        for op in OPS:
            if text.startswith(op, i):
                out.append(("o", op, base + i))
                i += len(op)
                break
        else:
            out.append(("o", c, base + i))
            i += 1
    return out


# -- token helpers --------------------------------------------------------------

def _is(t, v):
    return t[0] in ("o", "id") and t[1] == v


def _match(toks, i):
    """The index of the close that matches the open at i (tolerant: the last index)."""
    pair = {"(": ")", "[": "]", "{": "}"}
    o, c, d = toks[i][1], pair[toks[i][1]], 0
    for j in range(i, len(toks)):
        if toks[j][0] == "o":
            if toks[j][1] == o:
                d += 1
            elif toks[j][1] == c:
                d -= 1
                if d == 0:
                    return j
    return len(toks) - 1


def _split(toks, seps):
    """Split at depth 0 on operator tokens in seps: (segments, separators)."""
    segs, cut, cur, d = [], [], [], 0
    for t in toks:
        if t[0] == "o" and t[1] in "([{" and len(t[1]) == 1:
            d += 1
        elif t[0] == "o" and t[1] in ")]}" and len(t[1]) == 1:
            d -= 1
        if d == 0 and t[1] in seps and (t[0] == "o" or (t[0] == "id" and t[1] in ("is", "as", "in"))):
            segs.append(cur)
            cut.append(t[1])
            cur = []
            continue
        cur.append(t)
    segs.append(cur)
    return segs, cut


VALUE_END = ("id", "n", "s", "i", "c")


def _binary_at(toks, op):
    """Split at depth-0 BINARY occurrences of op (+ or -)."""
    segs, cur, d = [], [], 0
    for k, t in enumerate(toks):
        if t[0] == "o" and t[1] in ("(", "[", "{"):
            d += 1
        elif t[0] == "o" and t[1] in (")", "]", "}"):
            d -= 1
        if d == 0 and t[0] == "o" and t[1] == op and cur:
            p = cur[-1]
            if p[0] in VALUE_END and not (p[0] == "id" and p[1] in ("return", "case", "throw")) or (p[0] == "o" and p[1] in (")", "]", "++", "--")):
                segs.append(cur)
                cur = []
                continue
        cur.append(t)
    segs.append(cur)
    return segs


def _lit_kind(v):
    if v == "":
        return "E"
    if v == ". " or (v.strip() == "" and "\n" in v):
        return "B"
    if v == " ":
        return "P"    # one space is a word gap: word order in code
    if v.strip() == "":
        return "W"    # a field gap
    if re.fullmatch(r"(?:\s*<[^<>\n]+>\s*)+", v):
        return "M"
    return "P"


def _worst(kinds):
    kinds = [k for k in kinds if k]
    return max(kinds, key=lambda k: RANK[k]) if kinds else "E"


def _tr(kinds):
    return "T" in kinds or "F" in kinds or "S" in kinds


def _field(kinds):
    """A chain that holds a translated part and opens and closes with markup."""
    ks = [k for k in kinds if k not in ("E", "W")]
    return len(ks) >= 3 and ks[0] == "M" and ks[-1] == "M" and _tr(ks)


def _is_join(kinds):
    """S: a translated chain that opens with a sentence gap or a line break (". " + X)."""
    ks = [k for k in kinds if k != "E"]
    if not _tr(ks):
        return False
    for a, b in zip(ks, ks[1:]):
        # code text against a translated part; a value or a translated part against a
        # translated part with nothing between (a part that opens with its own gap excepted)
        if (a == "P" and b in ("T", "F", "S")) or (b == "P" and a in ("T", "F", "S")):
            return True
        if (a, b) in (("T", "O"), ("O", "T"), ("T", "T"), ("S", "T"), ("S", "O")):
            return True
    # two translated parts with only a field gap between them
    last = None
    for k in ks:
        if k in ("T", "S"):
            if last is not None and k == "T":
                return True
            last = k
        elif k == "W":
            continue
        else:
            last = None
    return False


# -- the scanner ----------------------------------------------------------------

class _Scan:
    def __init__(self):
        self.T, self.TP, self.funcs, self.held = set(), {}, set(), {}
        self.cls, self.classes = "", set()
        self.record = False
        self.sites, self.hits = [], []

    # where a site stands
    def _where(self, toks, label):
        if not toks:
            return "%s ?" % self.file
        at = toks[0][2]
        line = self.text.count("\n", 0, at) + 1 + self.line0
        end = toks[-1][2]
        nl = self.text.find("\n", end)
        snippet = " ".join(self.text[at:nl if nl != -1 else len(self.text)].split())[:140]
        return "%s:%d [%s] %s" % (self.file, line, label, snippet)

    def _site(self, toks, label, kinds, hit):
        if not _tr(kinds) and not hit:
            return
        if not self.record:
            return
        w = self._where(toks, label)
        self.sites.append(w)
        if hit:
            self.hits.append(w)

    # expressions
    def expr(self, t):
        if not t:
            return "E"
        segs, cut = _split(t, ("=>",))
        if len(segs) > 1:
            for s in segs[1:]:
                self.expr(s)
            return "O"
        segs, cut = _split(t, (",",))
        if len(segs) > 1:
            return _worst([self.expr(s) for s in segs])
        segs, cut = _split(t, ("?", ":", "??"))
        if len(segs) > 1:
            kinds = []
            for k, s in enumerate(segs):
                v = self.logic(s)
                if k < len(cut) and cut[k] == "?":
                    continue
                kinds.append(v)
            return _worst(kinds)
        return self.logic(t)

    def logic(self, t):
        segs, cut = _split(t, ("&&", "||", "==", "!=", "<", ">", "<=", ">=", "is", "as", "|", "&", "^", "<<", ">>"))
        if len(segs) > 1:
            for s in segs:
                self.chain(s)
            return "O"
        return self.chain(t)

    def chain(self, t):
        ops = _binary_at(t, "+")
        if len(ops) == 1:
            return self.arith(t)
        kinds = [self.arith(o) for o in ops]
        hit = _is_join(kinds)
        self._site(t, "+", kinds, hit)
        if _tr(kinds):
            if hit:
                return "T"
            if _field(kinds):
                return "F"
            first = next((k for k in kinds if k != "E"), "E")
            return "S" if first == "B" else "T"
        return _worst(kinds)

    def arith(self, t):
        parts = [p for p in _binary_at(t, "-")]
        if len(parts) > 1:
            for p in parts:
                self.operand(p)
            return "O"
        segs, _ = _split(t, ("*", "/", "%"))
        if len(segs) > 1:
            for s in segs:
                self.operand(s)
            return "O"
        return self.operand(t)

    def args(self, inner):
        if not inner:
            return []
        segs, _ = _split(inner, (",",))
        out = []
        for s in segs:
            # a named argument (name: value) keeps its value
            if len(s) > 2 and s[0][0] == "id" and _is(s[1], ":"):
                s = s[2:]
            while s and s[0][0] == "id" and s[0][1] in ("ref", "out", "in", "params"):
                s = s[1:]
            out.append(self.expr(s))
        return out

    def operand(self, t):
        while t and ((t[0][0] == "o" and t[0][1] in ("!", "-", "~", "++", "--", "+")) or (t[0][0] == "id" and t[0][1] in ("await", "ref", "out", "checked", "unchecked"))):
            t = t[1:]
        if not t:
            return "E"
        k0, v0 = t[0][0], t[0][1]
        if k0 == "s" or k0 == "c":
            return _lit_kind(v0) if len(t) == 1 else "O"
        if k0 == "i":
            body, holes = v0
            kinds = [self.expr(h) for h in holes]
            if _tr(kinds):
                self._site(t, "$", kinds, True)
                return "T"
            return "O" if holes else _lit_kind(body)
        if k0 == "n":
            return "O"
        if k0 == "o" and v0 == "(":
            e = _match(t, 0)
            inner, rest = t[1:e], t[e + 1:]
            if rest and not (rest[0][0] == "o" and rest[0][1] in (".", "?.", "[")):
                self.expr(inner)
                return self.operand(rest)   # a cast
            k = self.expr(inner)
            if rest:
                self.postfix(rest, k)
                if len(rest) > 1 and rest[1][0] == "id" and rest[1][1] in NONTEXT:
                    return "O"
            return k
        if k0 == "o" and v0 == "{":
            self.block(t[1:_match(t, 0)])
            return "O"
        if k0 == "o" and v0 == "[":
            self.expr(t[1:_match(t, 0)])
            return "O"
        if k0 == "id" and v0 == "new":
            # an array or a list made of translated values is translated (its items are)
            j, out = 1, "O"
            while j < len(t):
                if t[j][0] == "o" and t[j][1] in ("(", "{", "["):
                    e = _match(t, j)
                    if t[j][1] == "{":
                        inner = t[j + 1:e]
                        if any(_is(x, "=") for x in inner):
                            self.block(inner)
                        elif _tr(self.args(inner)):
                            out = "T"
                    else:
                        self.args(t[j + 1:e])
                    j = e + 1
                else:
                    j += 1
            return out
        if k0 == "id" and v0 in ("typeof", "nameof", "default", "sizeof", "null", "true", "false", "this", "base"):
            if len(t) > 1 and _is(t[1], "("):
                return "O"
            if v0 in ("this", "base") and len(t) > 2 and _is(t[1], "."):
                return self.operand(t[2:])
            return "O"
        if k0 == "id":
            return self.primary(t)
        return "O"

    def postfix(self, rest, k):
        j = 0
        while j < len(rest):
            if rest[j][0] == "o" and rest[j][1] in ("(", "["):
                e = _match(rest, j)
                self.args(rest[j + 1:e])
                j = e + 1
            else:
                j += 1

    def primary(self, t):
        root = t[0][1]
        # I18n.Tr, TrF, TrC, TrCF
        if root == "I18n" and len(t) > 3 and _is(t[1], ".") and t[2][1] in TR_CALLS and _is(t[3], "("):
            e = _match(t, 3)
            self.args(t[4:e])
            self.postfix(t[e + 1:], "T")
            return "T"
        if root in ("string", "String") and len(t) > 3 and _is(t[1], ".") and t[2][1] in ("Format", "Concat", "Join") and _is(t[3], "("):
            e = _match(t, 3)
            segs, _ = _split(t[4:e], (",",))
            kinds = [self.expr(s) for s in segs]
            name = t[2][1]
            if name == "Format":
                f = next((k for k, s in enumerate(segs) if len(s) == 1 and s[0][0] == "s"), 0)
                rest = kinds[f + 1:]
                self._site(t, "Format", rest, _tr(rest))
                out = "T" if _tr(rest) else "O"
            elif name == "Concat":
                self._site(t, "Concat", kinds, _is_join(kinds))
                out = "T" if _tr(kinds) else _worst(kinds)
            else:
                sep, parts = (kinds[0] if kinds else "E"), kinds[1:]
                self._site(t, "Join", parts, _tr(parts) and sep == "P")
                out = "T" if _tr(parts) else "O"
            self.postfix(t[e + 1:], out)
            return out
        members, calls, j, first_call_t = [], 0, 0, False
        fill_root = root
        while j < len(t):
            tok = t[j]
            if tok[0] == "id":
                members.append(tok[1])
                j += 1
            elif tok[0] == "o" and tok[1] in (".", "?.", "!"):
                j += 1
            elif tok[0] == "o" and tok[1] == "(":
                e = _match(t, j)
                name = members[-1] if members else ""
                kinds = self.args(t[j + 1:e])
                # a call resolves to a function of the scope when it is unqualified
                # (the current class) or qualified by a class of the scope
                key = None
                if calls == 0 and len(members) == 1:
                    key = (self.cls, name)
                elif calls == 0 and len(members) == 2 and members[0] in self.classes:
                    key = (members[0], name)
                if key in self.T:
                    first_call_t = True
                if key in self.funcs:
                    for idx, k in enumerate(kinds):
                        if k in TRK:
                            self.TP.setdefault(key, set()).add(idx)
                if name in FILLERS and len(members) >= 2:
                    if _tr(kinds):
                        self.local_held.add(fill_root)
                    if name.startswith("Append"):
                        self.appends.setdefault(fill_root, []).append((t, kinds))
                calls += 1
                j = e + 1
            elif tok[0] == "o" and tok[1] == "[":
                e = _match(t, j)
                self.expr(t[j + 1:e])
                j = e + 1
            else:
                self.expr(t[j:])
                break
        if first_call_t:
            return "T"
        rooted = root in self.local_held or root in self.params_t
        if rooted:
            if calls == 0:
                return "O" if members and members[-1] in NONTEXT else "T"
            # a text method on a translated value keeps it translated
            return "T" if members and members[-1] in TEXT_METHODS else "O"
        return "O"

    def block(self, inner):
        for s in self._statements(inner):
            self.stmt(s)

    # statements
    @staticmethod
    def _statements(toks):
        out, cur, d = [], [], 0
        for t in toks:
            if t[0] == "o" and t[1] in ("(", "["):
                d += 1
            elif t[0] == "o" and t[1] in (")", "]"):
                d -= 1
            if t[0] == "o" and t[1] in ("{", "}") and d > 0:
                d += 1 if t[1] == "{" else -1
                cur.append(t)
                continue
            if d <= 0 and t[0] == "o" and t[1] in (";", "{", "}"):
                d = 0
                if cur:
                    out.append(cur)
                cur = []
                continue
            cur.append(t)
        if cur:
            out.append(cur)
        return out

    def stmt(self, t):
        if not t:
            return
        k0, v0 = t[0][0], t[0][1]
        if k0 == "id" and v0 == "case" or (k0 == "id" and v0 == "default" and len(t) > 1 and _is(t[1], ":")):
            segs, _ = _split(t, (":",))
            if len(segs) > 1:
                rest = t[sum(len(s) + 1 for s in segs[:1]):]
                return self.stmt(rest)
            return
        if k0 == "id" and v0 in ("if", "while", "for", "foreach", "switch", "using", "lock", "catch", "fixed") and len(t) > 1 and _is(t[1], "("):
            e = _match(t, 1)
            inner = t[2:e]
            if v0 == "for":
                for part in _split(inner, (";",))[0]:
                    self.stmt(part)
            elif v0 == "foreach":
                segs, _ = _split(inner, ("in",))
                if len(segs) == 2:
                    if self.expr(segs[1]) in TRK and segs[0]:
                        self.local_held.add(segs[0][-1][1])
            else:
                self.expr(inner)
            return self.stmt(t[e + 1:])
        if k0 == "id" and v0 in ("else", "do", "try", "finally", "unchecked", "checked"):
            return self.stmt(t[1:])
        if k0 == "id" and v0 == "yield":
            t = t[1:]
            k0, v0 = (t[0][0], t[0][1]) if t else ("", "")
        if k0 == "id" and v0 in ("return", "throw"):
            k = self.expr(t[1:])
            if v0 == "return" and k in TRK:
                self.T.add(self.fn)
            return
        # an assignment
        d, at = 0, None
        for idx, tok in enumerate(t):
            if tok[0] == "o" and tok[1] in ("(", "[", "{"):
                d += 1
            elif tok[0] == "o" and tok[1] in (")", "]", "}"):
                d -= 1
            elif d == 0 and tok[0] == "o" and tok[1] in ("=", "+=", "??="):
                at = idx
                break
        if at is not None and at > 0:
            lhs, op, rhs = t[:at], t[at][1], t[at + 1:]
            ids = [x[1] for x in lhs if x[0] == "id" and x[1] != "this"]
            dotted = any(_is(x, ".") for x in lhs)
            name = (ids[0] if dotted else ids[-1]) if ids else None
            if op == "+=":
                k = self.chain(lhs + [("o", "+", t[at][2])] + rhs)
            else:
                k = self.expr(rhs)
            if k in TRK and name:
                self.local_held.add(name)
            return
        self.expr(t)

    # functions
    @staticmethod
    def _head(t):
        """(name, params) when the statement is a member's head, else None."""
        if not t or t[0][0] != "id" or t[0][1] not in MODIFIERS:
            if not (t and _is(t[0], "[")):
                return None
            while t and _is(t[0], "["):
                t = t[_match(t, 0) + 1:]
            if not t or t[0][0] != "id" or t[0][1] not in MODIFIERS:
                return None
        arrow = next((k for k, x in enumerate(t) if _is(x, "=>")), None)
        eq = next((k for k, x in enumerate(t) if _is(x, "=")), None)
        op = next((k for k, x in enumerate(t) if _is(x, "(")), None)
        if arrow is not None and (op is None or arrow < op) and (eq is None or eq > arrow) and t[arrow - 1][0] == "id":
            return (t[arrow - 1][1], [], t[arrow + 1:])
        if op is None or (eq is not None and eq < op) or (arrow is not None and arrow < op) or t[op - 1][0] != "id":
            if eq is None and arrow is None:
                ids = [x[1] for x in t if x[0] == "id"]
                return (ids[-1] if ids else "?", [], None)
            return None
        e = _match(t, op)
        params = []
        inner = t[op + 1:e]
        if inner:
            cur, d = [], 0
            for x in inner:
                if x[0] == "o" and x[1] in ("<", "(", "["):
                    d += 1
                elif x[0] == "o" and x[1] in (">", ")", "]"):
                    d -= 1
                if d == 0 and _is(x, ","):
                    params.append(cur)
                    cur = []
                    continue
                cur.append(x)
            params.append(cur)
        names = []
        for p in params:
            cut = next((k for k, x in enumerate(p) if _is(x, "=")), len(p))
            ids = [x[1] for x in p[:cut] if x[0] == "id"]
            names.append(ids[-1] if ids else "")
        body = t[arrow + 1:] if arrow is not None and arrow > e else None
        return (t[op - 1][1], names, body)

    def _enter(self, key, name, params):
        self._leave()
        self.fn = (self.cls, name)
        self.local_held = self.held.setdefault(key, set())
        tp = self.TP.get(self.fn, set())
        self.params_t = {p for i, p in enumerate(params) if i in tp and p}
        self.appends = {}

    def _leave(self):
        for root, calls in getattr(self, "appends", {}).items():
            kinds = [k for _, ks in calls for k in ks]
            self._site(calls[0][0], "Append", kinds, _is_join(kinds))
        self.appends = {}

    def run(self, units):
        self.classes = {u[1] for u in units}
        for file, cls, text, line0, toks in units:
            self.file, self.cls, self.text, self.line0 = file, cls, text, line0
            self._enter((file, line0, -1), "<%s>" % file, [])
            for s in self._statements(toks):
                h = self._head(s)
                if h is not None:
                    name, params, body = h
                    self.funcs.add((cls, name))
                    self._enter((file, line0, s[0][2]), name, params)
                    if body is not None:
                        if self.expr(body) in TRK:
                            self.T.add(self.fn)
                    continue
                self.stmt(s)
            self._leave()


def _units(src):
    """(file, its class, code, first line, tokens): each file of the scope whole, and
    the Bans rows of NativeUI.cs."""
    out = []
    for f in SCOPE:
        code = _code(src[f])
        m = CLASS_DECL.search(code)
        assert m, "%s declares no class" % f
        out.append((f, m.group(1), code, 0, _lex(code)))
    for sig in NU_BODIES:
        a, b = _span(src[NU], sig)
        code = _code(src[NU][a:b])
        out.append((NU, "NativeUI", code, src[NU].count("\n", 0, a), _lex(code)))
    return out


def _census(src):
    """(sites, joins): every join with a translated operand, and those that join words in code."""
    units = _units(src)
    sc, state = _Scan(), None
    for _ in range(12):
        sc.run(units)
        now = (frozenset(sc.T), tuple(sorted((k, frozenset(v)) for k, v in sc.TP.items())),
               tuple(sorted((k, frozenset(v)) for k, v in sc.held.items())))
        if now == state:
            break
        state = now
    else:
        raise CsParseError("the translated set did not settle")
    sc.record = True
    sc.sites, sc.hits = [], []
    sc.run(units)
    return sc.sites, sc.hits


def _joins(src):
    sites, hits = _census(src)
    assert not hits, "translated parts joined in code (%d of %d sites):\n  %s" % (len(hits), len(sites), "\n  ".join(hits))
    assert len(sites) >= MIN_SITES, "the census saw %d sites, fewer than %d: it reads less than it did" % (len(sites), MIN_SITES)


# The tree's census has 14 sites at M9's fix; a scanner that loses its routes reads fewer.
MIN_SITES = 10


def _r(fname, old, new):
    return lambda s: _replace(s, fname, old, new)


TILE = "        internal static string TileNote(int i, AdminModel.Overview o, DateTime now)"
WAITL = "        internal static string WaitLine(AdminModel.Overview o)"
REGION = "        internal static string RegionRowText(BanRegion g, Func<string, string> flat, Func<string, string> date)"


# -- the plant: one join added, the census goes red -------------------------------

def test_m9_the_census_finds_no_join_and_its_plant_goes_red():
    _check(_joins, _m("M-M9-plant a colon joins a translated label and a number",
                      _r(AP, 'I18n.TrF("End within 7 days: {0}", Num(o.BansEnding))', 'I18n.Tr("End within 7 days") + ": " + Num(o.BansEnding)')),
           _comment_in(AP, TILE))


# -- each fixed site, its join put back ----------------------------------------------

def test_m9_each_fixed_site_joined_again_is_red():
    ctl = _comment_in(AP, WAITL)
    _check(_joins, _m("M-M9-f1 the four queues joined in code again",
                      _r(AP, 'I18n.TrF("1v1 {0}, 2v2 {1}, 1v2 {2}, FFA {3}", Num(o.Queue1v1), Num(o.Queue2v2), Num(o.Queue1v2), Num(o.QueueFfa))',
                         '"1v1 " + Num(o.Queue1v1) + ", 2v2 " + Num(o.Queue2v2) + ", 1v2 " + Num(o.Queue1v2) + ", FFA " + Num(o.QueueFfa)')), ctl)
    _check(_joins, _m("M-M9-f2 the UTC day and today against the mean joined by a colon",
                      _r(AP, 'I18n.TrF("UTC day: {0}", Against(o.GamesToday, o.GamesAvg7))', 'I18n.Tr("UTC day") + ": " + Against(o.GamesToday, o.GamesAvg7)')), ctl)
    _check(_joins, _m("M-M9-f3 the oldest's age and what is not counted joined by a semicolon",
                      _r(AP, 'I18n.TrF("the oldest from {0}; {1}", age, left)', 'I18n.TrF("the oldest from {0}", age) + "; " + left')), ctl)
    _check(_joins, _m("M-M9-f4 the words not counted joined in a StringBuilder",
                      _r(AP, "            for (int i = 1; i < l.Count; i++) words = WordList(words, WaitWord(l[i]));\n",
                         "            var sb = new StringBuilder(words);\n            for (int i = 1; i < l.Count; i++) sb.Append(\", \").Append(WaitWord(l[i]));\n            words = sb.ToString();\n")), ctl)
    _check(_joins, _m("M-M9-f5 the waiting line joined to what is not counted",
                      _r(AP, 'I18n.TrF("Waiting: {0}; {1}", N(sum.Value), left)', 'I18n.TrF("Waiting: {0}", N(sum.Value)) + "; " + left')), ctl)
    _check(_joins, _m("M-M9-f6 the Reviews line's sum joined to what is not counted",
                      _r(AP, 'I18n.TrF("For review: {0}; {1}", n, left)', 'I18n.TrF("For review: {0}", n + "; " + left)')), ctl)
    _check(_joins, _m("M-M9-f7 a list's name and its count joined in code",
                      _r(AP, 'I18n.TrCF("admin list caption", "{0} ({1})", name, N(count))', 'name + " (" + N(count) + ")"')), ctl)
    _check(_joins, _m("M-M9-f8 a stale list's name and its read joined in code",
                      _r(AP, 'I18n.TrF("{0} (as read at {1}; the last read failed)", name, when)', 'name + " (" + I18n.TrF("as read at {0}; the last read failed", when) + ")"')), ctl)
    _check(_joins, _m("M-M9-f9 a chart column's word and number joined in code",
                      _r(AP, 'I18n.TrCF("admin chart column item", "{0} {1}", words[s], v.HasValue ? N(v.Value) : I18n.Tr("no reading"))',
                         'words[s] + " " + (v.HasValue ? N(v.Value) : I18n.Tr("no reading"))')), ctl)
    _check(_joins, _m("M-M9-f10 a record's label and its colon appended in code",
                      _r(AP, 'Line(sb, when, I18n.TrF("Time: {0}", when));', 'sb.Append(I18n.Tr("Time")).Append(": ").Append(when);')), ctl)
    _check(_joins, _m("M-M9-f11 a known region with no day joined in code",
                      _r(BL, 'default: return I18n.TrCF("ban region row", "{0} - {1}", region, conn);', 'default: return region + " - " + conn;')),
           _comment_in(BL, REGION))


# -- each route of the operation ------------------------------------------------------

def test_m9_each_route_of_the_census_reads_its_join():
    ctl = _comment_in(AP, WAITL)
    _check(_joins, _m("M-M9-r1 a parameter a caller passes translated, joined",
                      _r(AP, 'if (!sum.HasValue) return I18n.TrF("For review: {0}", none);', 'if (!sum.HasValue) return none + "...";')), ctl)
    _check(_joins, _m("M-M9-r2 a local that holds a translated part, joined",
                      _r(AP, 'if (left.Length > 0) return I18n.TrF("Waiting: {0}; {1}", N(sum.Value), left);', 'if (left.Length > 0) return left + ".";')), ctl)
    _check(_joins, _m("M-M9-r3 string.Format holds the template",
                      _r(AP, 'return I18n.TrCF("admin chart column", "{0}: {1}", when, v.HasValue ? N(v.Value) : I18n.Tr("no reading"));',
                         'return string.Format("{0}: {1}", when, v.HasValue ? N(v.Value) : I18n.Tr("no reading"));')), ctl)
    _check(_joins, _m("M-M9-r4 string.Concat joins two translated words",
                      _r(AP, 'case 0: return I18n.Tr("Player reports");', 'case 0: return string.Concat(I18n.Tr("Player"), " ", I18n.Tr("reports"));')), ctl)
    _check(_joins, _m("M-M9-r5 an interpolated string with a translated hole",
                      _r(AP, 'case 1: return I18n.Tr("Bug reports");', 'case 1: return $"{I18n.Tr("Bug")} reports";')), ctl)
    _check(_joins, _m("M-M9-r6 a += onto a translated list",
                      _r(AP, "list = s == 0 ? item : WordList(list, item);", 'list += (s == 0 ? "" : ", ") + item;')), ctl)
    _check(_joins, _m("M-M9-r7 string.Join with a comma over translated parts",
                      _r(AP, "            for (int i = 1; i < l.Count; i++) words = WordList(words, WaitWord(l[i]));\n",
                         "            var parts = new List<string>();\n            for (int i = 0; i < l.Count; i++) parts.Add(WaitWord(l[i]));\n            words = string.Join(\", \", parts.ToArray());\n")), ctl)
    _check(_joins, _m("M-M9-r8 a struct's translated fields joined by a comma (a helper's struct, a list, string.Join)",
                      _r(BL, 'return string.Join("   ", parts.ToArray());', 'return string.Join(", ", parts.ToArray());')), _comment_in(BL, REGION))
    _check(_joins, _m("M-M9-r9 two translated parts with a word gap",
                      _r(AP, 'I18n.TrF("UTC day: {0}", Against(o.GamesToday, o.GamesAvg7))', 'I18n.Tr("UTC day") + " " + Against(o.GamesToday, o.GamesAvg7)')), ctl)
    _check(_joins, _m("M-M9-r10 a call qualified by another class of the scope, joined",
                      _r(BL, "            return AdminPageRules.ListHead(I18n.Tr(\"Banned Players\"), AdminPageRules.Says(read, failed, underWay, count),\n"
                                 "                                           count, I18n.Tr(\"none\"), when);",
                         "            return AdminPageRules.NothingWaits() + \"!\";")), _comment_in(BL, REGION))


# -- what is not a join stays green ---------------------------------------------------

def test_m9_fields_sentences_and_lines_are_not_joins():
    """Negative controls: each edit adds a form the rule must leave alone; every one
    is the CONTROL of a mutant that is red, so the claim is not green by blindness."""
    anchor = 'internal static string NothingWaits() { return I18n.Tr("nothing waits"); }'
    for k, (name, new) in enumerate((
            ("a translated part inside its own markup", 'internal static string NothingWaits() { return "<b>" + I18n.Tr("nothing waits") + "</b>"; }'),
            ("whole sentences one after another", 'internal static string NothingWaits() { return I18n.Tr("nothing waits") + ". " + I18n.Tr("Refresh tries again."); }'),
            ("lines one after another", 'internal static string NothingWaits() { return I18n.Tr("nothing waits") + "\\n" + I18n.Tr("Refresh tries again."); }'),
            ("a field gap between a value and a translated part", 'internal static string NothingWaits() { return N(3) + "   " + I18n.Tr("nothing waits"); }'),
            ("a template with translated words in its places", 'internal static string NothingWaits() { return I18n.TrF("not counted: {0}", I18n.Tr("nothing waits")); }')), 1):
        plant = _m("M-M9-n%d the plant, its control %s" % (k, name),
                   _r(AP, 'I18n.TrF("End within 7 days: {0}", Num(o.BansEnding))', 'I18n.Tr("End within 7 days") + ": " + Num(o.BansEnding)'))
        _check(_joins, plant, _r(AP, anchor, new))

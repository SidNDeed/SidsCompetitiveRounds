"""Verified reads, bar BV-A: the per-call request list of the released clients
that the live server still answers, v1.41.1 and v1.41.0 (its version floor is
1.41.0), derived from the client's own source, with the headers each call
carries. read_gate_1403_requests is the same for v1.40.3 and stays as it is.

The source read is v1.41.0's: that commit stands on main, so every clone holds
it. v1.41.1 was released from a branch and asks one thing otherwise
(SINCE_1410); where a clone holds its commit (RELEASED_1411),
test_1411_list_against_its_own_source derives the list from that source and
holds the two equal.

How a URL is found. A call site hands an expression to a function that sends
(SENDERS) or to a UnityWebRequest constructor. The expression is worked out as
C# would: joined pieces, interpolated strings, the locals and the constants it
names, StringBuilder appends, and the functions that build a URL, each with the
arguments of this call. A conditional gives both of its values; of the URLs
that share one path the one with the longest query is asked. What is left are
values of the running game (a player's id, a series' id): these get a synthetic
one by the name they carry (_value).

What cannot go wrong quietly:
  (1) a call site whose URL does not work out is in residue["unresolved"];
  (2) a string that contains "/api/v1", outside comments, that no request used
      is in residue["orphans"], unless NON_REQUEST names it;
  (3) a synthetic value that does not stand alone between separators would
      change a path that the client knows: residue["glued"];
  (4) a synthetic value in the PATH must carry a name of PATH_NAMES, else
      residue["path_values"]: a word there (a mode, an action) is not a value.
"""
from __future__ import annotations

import itertools
import re
import subprocess

from release_commits import COMMITS

SOURCE = COMMITS["v1.41.0"]
RELEASED_1411 = "417d14e02de268eaa533b80c4144556eb315f17b"      # the tag v1.41.1; not on main
VERSIONS = ("1.41.1", "1.41.0")
# What v1.41.1 asks otherwise than v1.41.0: path: (v1.41.0's words, v1.41.1's).
SINCE_1410 = {"/api/v1/team/series/{UUID}/report-dc": ("&is_fallback=true&", "&is_fallback=true&seats_left=1&")}

# The functions that send: name: (file, method or None = argument 0, URL
# argument, JSON argument or None, headers). A sender's own call of another on
# its own URL parameter is the same request and is passed over.
SENDERS = {
    "GetRequest": ("ApiClient", "GET", 0, None, "transport"),
    "SessionGet": ("ApiClient", "GET", 0, None, "transport"),
    "PostRequest": ("ApiClient", "POST", 0, 1, "transport"),
    "PostRequestRaw": ("ApiClient", "POST", 0, 1, "transport"),
    "PostRequestWithRetry": ("ApiClient", "POST", 0, 1, "transport"),
    "PostRequestWithRetryAnswered": ("ApiClient", "POST", 0, 1, "transport"),
    "PostMatchReportWithRetry": ("ApiClient", "POST", 0, 1, "transport"),
    "SendTeamSeriesDcReport": ("ApiClient", "POST", 0, None, "transport"),
    "SessionPost": ("ApiClient", "POST", 0, 1, "transport"),
    "AsmPost": ("ApiClient", "POST", 0, 1, "transport"),
    "EnqueueFailedReport": ("ApiClient", "POST", 0, 1, "transport"),
    "SendLivePoints": ("ApiClient", "POST", 1, None, "transport"),
    "SendRequest": ("ApiClient", None, 1, 2, "transport"),
    "SessionSend": ("ApiClient", None, 1, 2, "transport"),
    "DoDelete": ("ApiClient", "DELETE", 0, None, "transport"),
    "FetchCompareBoard": ("ApiClient", "GET", 1, None, "transport"),
    "FetchBytes": ("ApiClient", "GET", 0, None, "transport"),
    "GetBytes": ("ApiClient", "GET", 0, None, "transport"),
    "FetchMotionAtlas": ("ApiClient", "GET", 0, None, "transport"),
    "GetMotionAtlas": ("ApiClient", "GET", 0, None, "transport"),
    "SendAtlas": ("PlayerCardMotion", "GET", 0, None, "transport"),
    "PostBytes": ("ApiClient", "POST", 0, 1, "transport"),
    "SeatEvidencePost": ("ApiClient", "POST", 0, 1, "evidence"),
    "SeatEvidencePostRaw": ("ApiClient", "POST", 0, 1, "evidence"),
    "ProbeSecureRoute": ("ApiClient", "GET", 0, None, "transport"),
    "Call": ("TeamHoldNet", None, 1, 2, "transport"),
}
_CTOR = re.compile(r"UnityWebRequest\.(Get|Delete|Post|Put|Head)\s*\(|new\s+UnityWebRequest\s*\(")
# Constructors that name an API URL themselves: enclosing function: headers.
DIRECT = {"DoCheckModVersion": "none", "ReadGateModePoll": "transport", "DoFetchReleaseNotesOverlay": "version-only"}
# Call sites that send no request of their own: (file, enclosing function, callee): why.
NOT_A_REQUEST: dict[tuple, str] = {
    ("ApiClient", "SeatEvidencePost", "SeatEvidencePostRaw"): "its own POST of its path parameter",
    ("ApiClient", "SendLivePointsOnce", "PostRequest"): "posts the URL that SendLivePoints stored",
    ("ApiClient", "OutboxPass", "PostRequest"): "sends again what EnqueueFailedReport stored",
    ("ApiClient", "Get", "ProbeSecureRoute"): "the transport that SecureRouteRules calls (transport.Get)",
    ("ApiClient", "BindTeamHold", "GetRequest"): "the transport that TeamHoldNet.Call uses",
    ("ApiClient", "BindTeamHold", "PostRequest"): "the transport that TeamHoldNet.Call uses",
    ("ApiClient", "RunHeartbeatAbortSentinel", "PostRequestRaw"): "the program's own check, at a closed local port",
    ("ApiClient", "DoAutoUpdate", "ctor"): "GitHub's release data and the update's download",
    ("ApiClient", "DoFetchReleaseNotes", "ctor"): "GitHub's release list",
}
# A URL that a call site takes from a field: (file, enclosing function, callee): the function that builds it.
FIELD_URLS: dict[tuple, str] = {("PlayerCardFaces", "Start", "FetchBytes"): "PcFaceUrl"}
# Strings with "/api/v1" that name no request: (file, the string as written): why.
NON_REQUEST: dict[tuple, str] = {
    ("ApiClient", '"/api/v1/matches/macro-evidence"'): "a test of a URL",
    ("ApiClient", '"/api/v1/report-disconnect?"'): "a test of a URL",
    ("ApiClient", '"/api/v1/mod-version"'): "a test of a URL",
    ("ApiClient", '"/api/v1/mail"'): "a test of a URL",
    ("ApiClient", '"/api/v1/pc-face/"'): "a test of a URL",
    ("ApiClient", '$"{baseUrl}/api/v1/ffa/lobbies/{Escape(lobbyId)}/live-points"'):
        "the same POST as SendLivePoints' own of the FFA score, with the game number that a refusal named",
    ("ApiClient", '$"{baseUrl}/api/v1/ffa/matches"'): "the address noted in a file beside a refused report",
    ("ReadGateRules", '"/api/v1/"'): "a test of a path",
    ("ReadGateRules", '"/api/v1/mod-version"'): "a test of a path",
    ("MailClient", '"http://x/api/v1/mail"'): "the program's own check of IsMailRoute",
    ("MailClient", '"https://x/api/v1/mail/abc/report"'): "the program's own check of IsMailRoute",
    ("MailClient", '"http://x/api/v1/mail/inbox?limit=25"'): "the program's own check of IsMailRoute",
    ("MailClient", '"http://x/api/v1/mail/status"'): "the program's own check of IsMailRoute",
    ("MailClient", '"http://x/api/v1/mailbox"'): "the program's own check of IsMailRoute",
    ("MailClient", '"http://x/api/v1/leaderboard"'): "the program's own check of IsMailRoute",
}
SOCKET = ("ChatClient", "/api/v1/ws/chat")

_BASES = {"baseUrl", "BaseUrl", "portalBase", "Base", "probeBase"}
_PASS = {"Escape", "EscapeURL", "EscapeDataString", "EscapeUriString", "Esc"}
# Functions without "/api/v1" of their own that give a piece of a query.
_PIECES = {"PollQuery", "QueryPair", "QueryToken", "InactiveQuery", "Word"}
# Names that stand for one of a few words: each word is its own request.
WORDS = {"mode": ("team", "ovt"), "which": ("inbox", "sent"), "action": ("accept", "decline", "cancel")}
_VALUES = [
    (r"^achievementkey$", "untouchable"),      # one that exists: any other key is a 404 before the first read
    (r"series|lobby|parsed|room|hold|trade|print|^ids$|^g$|^t$|give|^get$", "{UUID}"),
    (r"bettorsteam|reportersteam|reporter_steam|leaversteam|mysteam|participant", "{ME}"),
    (r"target|opp|betonsteam|disconnected|artiststeam|other|subject|tosteam", "{ME2}"),
    (r"steam|^sid$|admin|joinedkey|^me$|viewer", "{ME}"),
    (r"sig|signature|hmac|sha|digest", "00"),
    (r"locale|^loc$|want", "en"),
    (r"board", "elo"),
    (r"sortby", "times_picked"),
    (r"selector", "series_id"),
    (r"filter", "all"),
    (r"^size$", "tile"),
    (r"query|value|cardname|sku|reason|note|text", "x"),
    (r"team$|betonteam", "1"),
]
PATH_NAMES = re.compile(r"steam|sid\b|id$|ids$|key$|lobby|series|rev$|^loc$|locale|size$|room|opp|target|hold|^g$", re.I)
_OPEN, _CLOSE = "\x02", "\x03"          # around a synthetic value, until the URL is whole


def _value(name: str) -> str:
    for pattern, value in _VALUES:
        if re.search(pattern, name.lower()):
            return value
    return "1"


# -- the source, with strings and comments blanked in a copy of equal length --

def _skip(t: str, i: int) -> int:
    """The end of the string, character or comment that begins at i, else i."""
    n = len(t)
    if t.startswith("//", i):
        j = t.find("\n", i)
        return n if j < 0 else j
    if t.startswith("/*", i):
        return t.index("*/", i) + 2
    if t[i] == "'":
        j = i + 1
        while t[j] != "'":
            j += 2 if t[j] == "\\" else 1
        return j + 1
    m = re.compile(r'(\$@|@\$|\$|@)?"').match(t, i)
    if not m:
        return i
    holes, verbatim, j = "$" in m.group(0), "@" in m.group(0), m.end()
    while True:
        if verbatim and t.startswith('""', j) or holes and (t.startswith("{{", j) or t.startswith("}}", j)) \
                or not verbatim and t[j] == "\\":
            j += 2
        elif t[j] == '"':
            return j + 1
        elif holes and t[j] == "{":
            j = _match(t, j)
        else:
            j += 1


# What begins a stretch that is no code; a preprocessor line is one whole.
_TOKEN = re.compile(r"""//|/\*|'|(?:\$@|@\$|\$|@)?"|^[ \t]*#[^\n]*""", re.M)


def _match(t: str, i: int) -> int:
    """The end of the bracket that opens at i."""
    depth = 0
    while True:
        j = _skip(t, i)
        if j > i:
            i = j
            continue
        depth += (t[i] in "([{") - (t[i] in ")]}")
        i += 1
        if depth == 0:
            return i


class _File:
    def __init__(self, stem: str, text: str):
        self.stem, self.text = stem, text
        out, i = [], 0
        while (m := _TOKEN.search(text, i)):
            a, line = m.start(), m.group(0).lstrip().startswith("#")
            j = m.end() if line else _skip(text, a)
            out += [text[i:a], re.sub(r"[^\n]", " " if line or text[a] == "/" else "\x01", text[a:j])]
            i = j
        self.code = "".join(out) + text[i:]
        self.functions = []
        head = re.compile(r"\b(?:private|public|internal|protected)\s+(?:(?:static|async|override|virtual|new)\s+)*"
                          r"([\w<>\[\],.? ]+?)\s+(\w+)\s*\(")
        for m in head.finditer(self.code):
            end = self.match(m.end() - 1)
            names = [re.sub(r"\s*=.*", "", self.code[a:b], flags=re.S).split()[-1:] or [""]
                     for a, b in self.split(m.end(), end - 1, ",")]
            rest = re.compile(r"\s*(=>|\{)").match(self.code, end)
            if rest:
                a = rest.end()
                b = self.code.index(";", a) if rest.group(1) == "=>" else self.match(a - 1) - 1
                self.functions.append({"file": self, "type": m.group(1).strip(), "name": m.group(2), "at": m.start(2),
                                       "params": [n[0] for n in names], "body": (a, b), "arrow": rest.group(1) == "=>"})
        self.constants = {m.group(1): (m.end(), self.code.index(";", m.end()))
                          for m in re.finditer(r"\bconst\s+string\s+(\w+)\s*=", self.code)}

    def match(self, i: int) -> int:
        depth = 0
        while True:
            depth += (self.code[i] in "([{") - (self.code[i] in ")]}")
            i += 1
            if depth == 0:
                return i

    def top(self, a: int, b: int):
        """The positions in a..b that stand in no bracket."""
        depth = 0
        for i in range(a, b):
            c = self.code[i]
            depth -= c in ")]}"
            if depth == 0:
                yield i
            depth += c in "([{"

    def split(self, a: int, b: int, sep: str):
        cuts = [i for i in self.top(a, b) if self.code[i] == sep]
        return [(x, y) for x, y in zip([a] + [c + 1 for c in cuts], cuts + [b])]

    def trim(self, a: int, b: int):
        while a < b and self.code[a].isspace():
            a += 1
        while b > a and self.code[b - 1].isspace():
            b -= 1
        return a, b

    def line(self, i: int) -> int:
        return self.text.count("\n", 0, i) + 1

    def enclosing(self, i: int):
        inside = [f for f in self.functions if f["body"][0] <= i < f["body"][1]]
        return max(inside, key=lambda f: f["body"][0]) if inside else None


def _pruned(urls):
    """Of the strings that share a path, the one with the longest query."""
    best = {}
    for u in urls:
        path = u.partition("?")[0]
        if len(u) > len(best.get(path, "")) or path not in best:
            best[path] = u
    return list(best.values())


class Harvest:
    def __init__(self, sources: dict[str, str]):
        self.files = {stem: _File(stem, text) for stem, text in sorted(sources.items())}
        self.by_name = {}
        for f in self.files.values():
            for fn in f.functions:
                self.by_name.setdefault(fn["name"], []).append(fn)
        self.used, self.calls, self.path_names = set(), [], set()
        self.residue = {"unresolved": [], "orphans": [], "glued": [], "path_values": [], "constructors": 0,
                        "unused_rows": []}
        self._rows = set()
        self._sites()
        self._orphans()
        rows = set(NOT_A_REQUEST) | set(FIELD_URLS) | set(NON_REQUEST) | {("DIRECT", d) for d in DIRECT}
        self.residue["unused_rows"] = sorted(map(str, rows - self._rows))

    # -- an expression's values ----------------------------------------------

    def values(self, f, a, b, env, fn, depth=0):
        a, b = f.trim(a, b)
        code = f.code
        if a >= b or depth > 14:
            return [""]
        if code[a] == "(" and f.match(a) == b:
            return self.values(f, a + 1, b - 1, env, fn, depth + 1)
        top = list(f.top(a, b))
        marks = [i for i in top if code[i] == "?" and code[i + 1] not in "?.[" and code[i - 1] != "?"]
        if marks:
            level, q = 0, marks[0]
            for i in top:
                if i > q and i in marks:
                    level += 1
                elif i > q and code[i] == ":":
                    if level == 0:
                        return (self.values(f, q + 1, i, env, fn, depth + 1)
                                + self.values(f, i + 1, b, env, fn, depth + 1))
                    level -= 1
        for i in top:
            if code.startswith("??", i):
                return self.values(f, a, i, env, fn, depth + 1)
        cuts = [i for i in top if code[i] == "+" and code[i + 1] not in "+=" and code[i - 1] != "+"]
        if cuts:
            parts = zip([a] + [c + 1 for c in cuts], cuts + [b])
            return self._joined([self.values(f, x, y, env, fn, depth + 1) for x, y in parts])
        return self._atom(f, a, b, env, fn, depth)

    @staticmethod
    def _joined(parts):
        out = [""]
        for part in parts:
            out = _pruned(x + y for x, y in itertools.product(out, part))
        return out

    def _atom(self, f, a, b, env, fn, depth):
        text = f.text[a:b]
        if f.code[a] == "\x01":
            return self._string(f, a, b, env, fn, depth)
        m = re.match(r"([\w.?]+)\s*\(", text)
        if m and f.match(a + m.end() - 1) == b:
            name, args = m.group(1).replace("?", ""), f.split(a + m.end(), b - 1, ",")
            last = name.split(".")[-1]
            if last in _PASS:
                return self.values(f, *args[0], env, fn, depth + 1)
            if last == "ToString" and "." in name:
                return self._name(f, name[:-len(".ToString")], a, env, fn, depth)
            for g in self.by_name.get(last, []):
                home = name.split(".")[-2] if "." in name else f.stem
                if g["file"].stem == home and (last in _PIECES or self._builds(g)):
                    given = {p: self.values(f, *s, env, fn, depth + 1) for p, s in zip(g["params"], args)}
                    return self._returns(g, given, depth + 1)
            words = re.findall(r"[A-Za-z_]\w*", f.code[a + m.end():b])
            return self._by_name(words[-1] if words else last)
        if re.fullmatch(r"[A-Za-z_][\w.?]*", text):
            return self._name(f, text.replace("?", ""), a, env, fn, depth)
        if re.fullmatch(r"[\d.]+f?", text):
            return [text]
        words = re.findall(r"[A-Za-z_]\w*", f.code[a:b])
        return self._by_name(words[-1] if words else "")

    def _string(self, f, a, b, env, fn, depth):
        if not hasattr(f, "host"):
            self.used.add((f.stem, a))
        t = f.text
        i = t.index('"', a) + 1
        holes, parts, cur = "$" in t[a:i], [], ""
        while i < b - 1:
            if holes and t[i] == "{" and t[i + 1] != "{":
                parts.append([cur])
                cur, end = "", _match(t, i)
                parts.append(self._hole(t[i + 1:end - 1], f, i + 1, end - 1, env, fn, depth))
                i = end
            else:
                i += t[i] == "\\" or holes and t[i] in "{}"
                cur += t[i]
                i += 1
        return self._joined(parts + [[cur]])

    def _hole(self, text, f, a, b, env, fn, depth):
        # The blanked copy covers the whole string, so a hole is read as a file
        # of its own that stands for the same function.
        hole = _File(f.stem, text)
        for i in hole.top(0, len(text)):
            if hole.code[i] == ":" and "?" not in hole.code[:i]:
                hole.code, hole.text = hole.code[:i], text[:i]
                break
        hole.host, hole.at = f, a
        return self.values(hole, 0, len(hole.code), env, fn, depth + 1)

    def _name(self, f, name, at, env, fn, depth):
        while hasattr(f, "host"):
            f, at = f.host, f.at
        last = name.split(".")[-1]
        if last in _BASES:
            return [""]
        if "." not in name and name in env:
            return env[name]
        home = self.files.get(name.split(".")[-2]) if "." in name else f
        if home is not None and last in home.constants:
            return self.values(home, *home.constants[last], {}, None, depth + 1)
        if fn is not None and "." not in name and name not in fn["params"]:
            found = self._local(f, name, at, env, fn, depth)
            if found:
                return found
        return self._by_name(last)

    def _local(self, f, name, at, env, fn, depth):
        """The values a local was given before `at`, where the text of one of
        them is written out or built; else nothing, and its name decides."""
        a = fn["body"][0]
        out, more = [], []
        for m in re.finditer(r"(?<![\w.])" + re.escape(name) + r"\s*(\+?=)(?![=>])", f.code[a:at]):
            x = a + m.end()
            y = next(i for i in f.top(x, len(f.code)) if f.code[i] == ";")
            if f.code[x:y].lstrip().startswith("new StringBuilder"):
                return self._appended(f, name, x, y, at, env, fn, depth)
            written = "\x01" in f.code[x:y] or any(
                self._builds(g) for w in re.findall(r"(\w+)\s*\(", f.code[x:y]) for g in self.by_name.get(w, []))
            if m.group(1) == "+=":
                more.append((x, y))
            elif written and not re.match(r"\s*Compute\w*\(", f.code[x:y]):
                out += self.values(f, x, y, env, fn, depth + 1)
        for x, y in more if out else []:
            tails = [t for t in self.values(f, x, y, env, fn, depth + 1) if t[:1] in ("?", "&")]
            out = self._joined([out, tails]) if tails else out
        return _pruned(out)

    def _appended(self, f, name, x, y, at, env, fn, depth):
        a, b = f.trim(x, y)
        args = f.split(f.code.index("(", a) + 1, f.match(f.code.index("(", a)) - 1, ",")
        parts = [self.values(f, *args[0], env, fn, depth + 1)] if "\x01" in f.code[slice(*args[0])] else []
        for m in re.finditer(r"(?<![\w.])" + re.escape(name) + r"(?=\s*\.Append\()", f.code[y:at]):
            i = y + m.end()
            while (n := re.compile(r"\s*\.Append\(").match(f.code, i)):
                i = f.match(n.end() - 1)
                parts.append(self.values(f, n.end(), i - 1, env, fn, depth + 1))
        return self._joined(parts)

    def _by_name(self, name):
        self.path_names.add(name)
        return [_OPEN + name + ":" + v + _CLOSE for v in WORDS.get(name, (_value(name),))]

    def _builds(self, g):
        """Whether g gives back a string that it makes from an API path."""
        if "builds" not in g:
            g["builds"] = False
            a, b = g["body"]
            f = g["file"]
            constants = [c for c, s in f.constants.items() if "/api/v1" in f.text[slice(*s)]]
            g["builds"] = g["type"] == "string" and (
                any("/api/v1" in f.text[i:_skip(f.text, i)] for i in self._strings(f, a, b))
                or any(re.search(r"\b" + c + r"\b", f.code[a:b]) for c in constants))
        return g["builds"]

    def _returns(self, g, given, depth):
        f, (a, b) = g["file"], g["body"]
        if g["arrow"]:
            return self.values(f, a, b, given, g, depth)
        out = []
        for m in re.finditer(r"\breturn\b", f.code[a:b]):
            x = a + m.end()
            out += self.values(f, x, next(i for i in f.top(x, b + 1) if f.code[i] == ";"), given, g, depth)
        return _pruned(out)

    # -- the call sites and the two closures ---------------------------------

    @staticmethod
    def _strings(f, a, b):
        return [m.start() + a for m in re.finditer(r"(?<!\x01)\x01", f.code[a:b])]

    def _sites(self):
        names = re.compile(r"(?<!\w)(?:(\w+)\.)?(" + "|".join(sorted(SENDERS, key=len, reverse=True)) + r")\s*\(")
        for f in self.files.values():
            hits = [(m.start(2), m.end(), m.group(2)) for m in names.finditer(f.code)
                    if (m.group(1) or f.stem) == SENDERS[m.group(2)][0]]
            hits += [(m.start(), m.end(), "ctor") for m in _CTOR.finditer(f.code)]
            if f.stem == "SecureRouteRules":
                hits += [(m.start(), m.end(), "transport.Get") for m in re.finditer(r"\btransport\.Get\s*\(", f.code)]
            for at, end, callee in sorted(hits):
                if callee != "ctor" and any(g["at"] == at for g in f.functions):
                    continue
                self._site(f, at, end, callee)

    def _site(self, f, at, end, callee):
        fn = f.enclosing(at)
        args = f.split(end, f.match(end - 1) - 1, ",")
        home, method, iu, ij, headers = SENDERS.get(callee, (None, "GET", 0, None, "transport"))
        inner = fn is not None and SENDERS.get(fn["name"], ("",))[0] == f.stem
        key = (f.stem, fn["name"] if fn else None, callee)
        word = f.text[slice(*f.trim(*args[iu]))]
        if callee == "ctor":
            self.residue["constructors"] += 1
            method = "DELETE" if "Delete" in f.code[at:end] else "GET"
            headers = DIRECT.get(key[1], "?")
        if inner and word in fn["params"]:
            return
        if method is None:
            method = f.text[slice(*f.trim(*args[0]))].strip('"')
        if key in FIELD_URLS:
            self._rows.add(key)
            urls = self._returns(self.by_name[FIELD_URLS[key]][0], {}, 0)
        else:
            urls = self.values(f, *args[iu], {}, fn)
        urls = [u for u in urls if "/api/v1" in u]
        if not urls and key in NOT_A_REQUEST:
            self._rows.add(key)
            return
        where = f"{f.stem}.cs:{f.line(at)}"
        if not urls or headers == "?" or method not in ("GET", "POST", "PUT", "DELETE"):
            self.residue["unresolved"].append((where, key[1], callee, word[:120]))
            return
        if callee == "ctor":
            self._rows.add(("DIRECT", key[1]))
        whole = f.text[end:f.match(end - 1)]
        for u in urls:
            for m in re.finditer(_OPEN + r"([^:]*):([^" + _CLOSE + "]*)" + _CLOSE, u):
                before, after = u[m.start() - 1:m.start()], u[m.end():m.end() + 1]
                if before not in tuple("/=,?&") or after not in ("", "/", "?", "&", ",", ".", "="):
                    self.residue["glued"].append((where, u))
                if "?" not in u[:m.start()] and m.group(1) not in WORDS and not PATH_NAMES.search(m.group(1)):
                    self.residue["path_values"].append((where, m.group(1), u))
        body = f.text[slice(*f.trim(*args[ij]))] if ij is not None and len(args) > ij else ""
        self.calls.append({"site": where, "fn": callee, "method": method, "headers": headers,
                           "urls": [re.sub(_OPEN + r"[^:]*:([^" + _CLOSE + "]*)" + _CLOSE, r"\1", u) for u in urls],
                           "body": body not in ('""', "null", ""),
                           "pings": '"X-Region-Pings"' in whole, "gen": '"X-Region-Pings-Gen"' in whole})

    def _orphans(self):
        for f in self.files.values():
            for i in self._strings(f, 0, len(f.code)):
                written = f.text[i:_skip(f.text, i)]
                if "/api/v1" not in written or (f.stem, i) in self.used:
                    continue
                row = (f.stem, written)
                if row in NON_REQUEST or f.stem == SOCKET[0] and SOCKET[1] in written:
                    self._rows.add(row)
                    continue
                self.residue["orphans"].append((f"{f.stem}.cs:{f.line(i)}", written[:200]))


def sources(repo: str, commit: str = SOURCE) -> dict[str, str]:
    """The client's source files by name without ending, read by one git process."""
    names = subprocess.run(["git", "-C", repo, "ls-tree", "-r", "--name-only", commit, "plugin"],
                           capture_output=True, text=True, check=True).stdout.split()
    names = [n for n in names if n.endswith(".cs")]
    ask = "".join(f"{commit}:{n}\n" for n in names).encode()
    blob = subprocess.run(["git", "-C", repo, "cat-file", "--batch"], input=ask, capture_output=True, check=True).stdout
    out, i = {}, 0
    for n in names:
        end = blob.index(b"\n", i)
        size = int(blob[i:end].split()[2])
        out[n.rsplit("/", 1)[1][:-len(".cs")]] = blob[end + 1:end + 1 + size].decode("utf-8-sig").replace("\r\n", "\n")
        i = end + 1 + size + 1
    assert len(out) == len(names), "two source files of one name"
    return out


def request_list(harvest: Harvest, version: str, me: str, me2: str, uuid_: str, session: str) -> list[dict]:
    """Every call, each URL it can send, once without a session and once with
    one where the call can carry it, then the chat socket's connect."""
    agent = {"User-Agent": "UnityPlayer/2019.4.40f1 (UnityWebRequest/1.0, libcurl/7.80.0-DEV)"}
    out = []
    for c in harvest.calls:
        tokens = {"transport": (None, session), "evidence": (session,)}.get(c["headers"], (None,))
        for url, token in itertools.product(c["urls"], tokens):
            if version == "1.41.1" and url.split("?")[0] in SINCE_1410:
                url = url.replace(*SINCE_1410[url.split("?")[0]])
            h = dict(agent)
            if c["headers"] != "none":
                h["X-Mod-Version"] = version
            if c["headers"] == "transport":
                h["X-Locale"] = "en"
            if token:
                h["X-Session-Token"] = token
            if c["method"] == "POST" or c["body"]:
                h["Content-Type"] = "application/json"
            if c["pings"]:
                h["X-Region-Pings"] = "{}"
            if c["gen"]:
                h["X-Region-Pings-Gen"] = "1"
            for mark, value in (("{ME}", me), ("{ME2}", me2), ("{UUID}", uuid_)):
                url = url.replace(mark, value)
            out.append({"site": c["site"], "method": c["method"], "url": url, "headers": h,
                        "body": "{}" if c["body"] else None, "session": token is not None})
    out.append({"site": SOCKET[0] + ".cs", "method": "WS", "url": SOCKET[1],
                "headers": {"X-Mod-Version": version}, "body": None, "session": False})
    return out

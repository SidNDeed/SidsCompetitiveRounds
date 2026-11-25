"""The ban lock's construction census (ask 2026-11-13: B6; the fold fix's B3
and D2; client half).

While an account is banned the client sends nothing but BanRules.AllowList.
The shared send paths decide that in ONE place, ApiClient.BuildRequest: it
runs LocalRefusal (consent first, then BanState.Refusal) at the moment it
builds a request, and on a refusal it builds nothing. The chat socket has its
own check before each socket (ChatClient.RunLoop), and the menu its own at its
entry.

This test derives from the source every construction of a network request in
the plugin and the method it stands in (comments, string literals and
inactive `#if` branches are blanked first, and the census is taken for both
builds), and holds each one to:

  gated   - the whole body of its method is BUILD_SHAPE (the refusal decides,
            and a refusal returns before anything is built), or the statement
            just before it is CHAT_GATE (the check ends the loop), or its method
            begins with DELETE_GATE (the ban's half of the check alone);
  allowed - its method is on ALLOWED below, with the reason.

GATED and ALLOWED must EQUAL what is derived (lesson 1035). A construction
counts in each of these forms: a factory call, a factory method group
(`UnityWebRequest.Get` with or without the call), `new` of a request type under
any qualifier, `WebRequest.Create`, the socket and client types. And the census
refuses what a construction could hide behind:

  - any other mention of a request type in code that is not a declaration, a
    generic argument, a cast, an `is`/`as` test or one of UnityWebRequest's
    statics that build nothing (EscapeURL, Result, ...): an alias directive
    (`using X = ...UnityWebRequest;`, `using static ...`), `typeof(...)` (the
    reflective form), a base class;
  - a target-typed `new(...)`: the census cannot read its type;
  - a request type named inside a string or an interpolation (the other
    reflective form, or a construction in an interpolation hole);
  - a helper that sends through BuildRequest without calling it at every
    attempt: the call must stand in the same loop as the send, with no wait
    between the two, after the read gate's hold where the helper has one, and
    its result must be checked for null at once (BUILD_CALLERS).

The one check, its ban half, the chat connect and the menu entry are each held
to the shape in which their refusal takes effect. What no source reading can
see: a type name assembled from pieces at run time.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from _cs_structure import CsParseError, code_of, guard_chain, mask_code, strip_comments_only

PLUGIN = Path(__file__).resolve().parents[2] / "plugin"

# Any qualifier in front of a type name: `System.Net.`, `global::UnityEngine.`.
_QUAL = r"(?:global\s*::\s*)?(?:[A-Za-z_]\w*\s*\.\s*)*"

_FACTORY = (r"\bUnityWebRequest(?:Texture|Multimedia|AssetBundle)?\s*\.\s*"
            r"(?:Get|Post|Put|Delete|Head|PostWwwForm|GetTexture|GetAudioClip|GetMovieTexture|GetAssetBundle)\b")

CONSTRUCTION = re.compile(
    _FACTORY
    + r"|\bnew\s+" + _QUAL
    + r"(?:UnityWebRequest|ClientWebSocket|WebClient|HttpClient|Socket|TcpClient|UdpClient|WWW)\s*\("
    + r"|\b(?:Http|Ftp|File)?WebRequest\s*\.\s*Create(?:Http|Default)?\b"
    + r"|\bWWW\s*\.\s*LoadFromCacheOrDownload\b"
    + r"|\bSteamHTTP\s*\.\s*CreateHTTPRequest\b"
)

TYPE_TOKEN = re.compile(
    r"\b(?:UnityWebRequest(?:Texture|Multimedia|AssetBundle)?|ClientWebSocket|WebClient|HttpClient"
    r"|(?:Http|Ftp|File)?WebRequest|Socket|TcpClient|UdpClient|WWW|SteamHTTP)\b")

# UnityWebRequest's statics that build nothing.
STATIC_OK = re.compile(
    r"\s*\.\s*(?:Result|kHttpVerb\w+|EscapeURL|UnEscapeURL|ClearCookieCache"
    r"|SerializeSimpleForm|SerializeFormSections|GenerateBoundary)\b")


def _norm(text: str) -> str:
    """Whitespace collapsed, and dropped next to punctuation."""
    text = re.sub(r"\s+", " ", text).strip()
    return re.sub(r" ?([^\w ]) ?", r"\1", text)


# The one function the shared send paths build through (B3): the refusal
# decides, a refusal returns before anything is built, and the request is
# built for the url the refusal read.
BUILD_SHAPE = re.compile(
    r"\{(\w+)=LocalRefusal\((\w+)\);if\(\1!=null\)return null;"
    r"return (\w+)==null\?UnityWebRequest\.Get\(\2\):new UnityWebRequest\(\2,\3\);\}")

# The chat socket's check, as the statement just before the `try` that builds
# the socket: it ends the loop.
CHAT_GATE = re.compile(r"if\(BanState\.Locked\)\{[^{}]*;(?:break|return);\}try\{\w+=$")

# Delete my data (ask 2026-11-24, C5): the method's first statements. The ban's
# half of the check alone - a player who revoked consent may still delete - and
# a refusal answers and ends the method before anything is built.
DELETE_GATE = re.compile(
    r"\{string (\w+)=BanState\.Refusal\(url\);if\(\1!=null\)\{callback\(false,\1\);yield break;\}using\(var request=$")

# Every method that builds a request, gated as above.
GATED = {
    ("ApiClient.cs", "BuildRequest"),
    ("ApiClient.cs", "DoDelete"),
    ("ChatClient.cs", "RunLoop"),
}

# The helpers that send through BuildRequest (B3).
BUILD_CALLERS = {
    "SeatEvidencePostRaw", "GetMotionAtlas", "GetBytes", "PostBytes",
    "GetRequest", "PostRequestRaw", "SendRequest", "PostRequestWithRetryAnswered",
}

# Every method that builds a request WITHOUT the ban check, and why it may.
# The note's section 2: the version and health probes, the release notes, and
# transports that never reach this server.
ALLOWED = {
    ("ApiClient.cs", "ProbeSecureRoute"):
        "GET /api/v1/mod-version (SecureRouteRules.ProbePath): the transport probe, on BanRules.AllowList",
    ("ApiClient.cs", "DoCheckModVersion"):
        "GET /api/v1/mod-version: the update check, on BanRules.AllowList",
    ("ApiClient.cs", "ReadGateModePoll"):
        "GET /api/v1/mod-version: the read gate's mode, on BanRules.AllowList",
    ("ApiClient.cs", "DoAutoUpdate"):
        "GitHub's release API and the release asset: the auto-updater, never this server",
    ("ApiClient.cs", "DoFetchReleaseNotes"):
        "GitHub's release API: the release notes, never this server",
    ("ApiClient.cs", "DoFetchReleaseNotesOverlay"):
        "GET /api/v1/release-notes/{locale}: on BanRules.AllowList",
    ("CustomCosmetics.cs", "ArtDownloadWorker"):
        "GitHub: the community cosmetics archive, never this server",
    ("EmojiSprites.cs", "DownloadOnce"):
        "GitHub: the emoji atlas, never this server",
    ("MusicEngine.cs", "EnsureClipLoading"):
        "file://: a local audio file already on disk",
    ("MusicStreamProbe.cs", "BeginOpen"):
        "file://: a local audio file already on disk",
    ("RegionPingSweep.cs", "StartPing"):
        "UDP to Photon's region servers: the region ping, never this server",
}

# A string that names a request type for a reason other than building one:
# (file, the literal's text) -> why. None today.
LITERAL_OK: dict = {}

METHOD_HEADER = re.compile(
    r"^(?:\[[^\]]*\]\s*)*"
    r"(?:(?:public|private|internal|protected|static|async|override|virtual|sealed|extern|unsafe|partial)\s+)*"
    r"[\w\.<>\[\],\?\s]+?\s+(?P<name>\w+)\s*(?:<[^<>]*>)?\s*\([^{};]*\)\s*(?:where\s[^{;]*)?$",
    re.S,
)
NOT_A_NAME = {"if", "for", "foreach", "while", "switch", "using", "lock", "catch", "fixed",
              "return", "typeof", "nameof", "sizeof", "default", "checked", "unchecked", "when"}
LOOP_WORDS = {"for", "foreach", "while", "do"}


def _pairs(masked: str):
    """Every brace pair (open, close) in `masked`."""
    out = []
    stack = []
    for i, ch in enumerate(masked):
        if ch == "{":
            stack.append(i)
        elif ch == "}":
            if not stack:
                raise AssertionError("unbalanced braces at offset {}".format(i))
            out.append((stack.pop(), i))
    if stack:
        raise AssertionError("unbalanced braces: {} unclosed".format(len(stack)))
    return out


def _methods(masked: str, pairs):
    """(open, close, name) for every brace block whose header is a method."""
    out = []
    for o, i in pairs:
        start = max(masked.rfind(";", 0, o), masked.rfind("{", 0, o), masked.rfind("}", 0, o)) + 1
        header = masked[start:o].strip()
        if not header or "=>" in header or re.search(r"\bnew\b", header.split("(")[0]):
            continue
        # A field initialiser or an assignment has '=' outside the parens.
        depth = 0
        assigns = False
        for c in header:
            if c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
            elif c == "=" and depth == 0:
                assigns = True
                break
        if assigns:
            continue
        m = METHOD_HEADER.match(header)
        if m and m.group("name") not in NOT_A_NAME:
            out.append((o, i, m.group("name")))
    return out


def _block_word(masked: str, open_brace: int):
    """The keyword a brace block belongs to: `while`, `for`, `do`, `if`, ..."""
    j = open_brace - 1
    while j >= 0 and masked[j].isspace():
        j -= 1
    if j >= 1 and masked[j - 1:j + 1] == "do" and (j < 2 or not (masked[j - 2].isalnum() or masked[j - 2] == "_")):
        return "do"
    if j < 0 or masked[j] != ")":
        return None
    depth = 0
    while j >= 0:
        if masked[j] == ")":
            depth += 1
        elif masked[j] == "(":
            depth -= 1
            if depth == 0:
                break
        j -= 1
    m = re.search(r"(\w+)\s*$", masked[max(0, j - 40):j])
    return m.group(1) if m else None


_CACHE = {}


def _read(src: str, defined: frozenset):
    """(masked, literal view, pairs, methods, loops), once per (text, symbols).
    The literal view holds only what a string or an interpolation holds, at
    its own offsets, and blanks everything else."""
    key = (hash(src), len(src), defined)
    got = _CACHE.get(key)
    if got is None or got[0] != src:
        masked = mask_code(src, defined)
        kept = strip_comments_only(src, defined)
        # Line breaks stay, so a line number read in this view is the file's.
        lits = "".join(k if k != m or k == "\n" else " " for k, m in zip(kept, masked))
        pairs = _pairs(masked)
        loops = [(o, c) for (o, c) in pairs if _block_word(masked, o) in LOOP_WORDS]
        got = (src, (masked, lits, pairs, _methods(masked, pairs), loops))
        _CACHE[key] = got
    return got[1]


def _innermost(spans, at):
    inner = [(o, c) for (o, c) in spans if o < at < c]
    return max(inner, key=lambda t: t[0]) if inner else None


def _line(text: str, at: int) -> int:
    return text.count("\n", 0, at) + 1


def _gated(masked: str, o: int, c: int, at: int) -> bool:
    if BUILD_SHAPE.fullmatch(_norm(masked[o:c + 1])):
        return True
    return (CHAT_GATE.search(_norm(masked[o:at])) is not None
            or DELETE_GATE.fullmatch(_norm(masked[o:at])) is not None)


def census(sources: dict, defined: frozenset = frozenset()):
    """For every construction found: (file, method) -> 'gated' when `_gated`
    holds for it (BUILD_SHAPE, CHAT_GATE or DELETE_GATE; see the docstring), else
    'ungated'; a method with two constructions is gated only when both are.
    Also the count of constructions found."""
    found = {}
    count = 0
    for name, src in sorted(sources.items()):
        masked, _, _, methods, _ = _read(src, defined)
        for m in CONSTRUCTION.finditer(masked):
            count += 1
            at = m.start()
            inner = [(o, c, n) for (o, c, n) in methods if o < at < c]
            if not inner:
                raise AssertionError("{}:{}: a construction outside any method".format(name, _line(masked, at)))
            o, c, meth = max(inner, key=lambda t: t[0])
            key = (name, meth)
            state = "gated" if _gated(masked, o, c, at) else "ungated"
            found[key] = "ungated" if found.get(key) == "ungated" else state
    return found, count


def problems(found: dict, exact: bool = True):
    gated = {k for k, v in found.items() if v == "gated"}
    ungated = {k for k, v in found.items() if v == "ungated"}
    out = []
    for k in sorted(ungated - set(ALLOWED)):
        out.append("UNGATED, not on ALLOWED: {}.{}".format(*k))
    for k in sorted(gated & set(ALLOWED)):
        out.append("on ALLOWED but gated (move it to GATED): {}.{}".format(*k))
    for k in sorted(gated - GATED):
        out.append("gated, not on GATED: {}.{}".format(*k))
    if exact:
        for k in sorted(set(ALLOWED) - ungated):
            out.append("on ALLOWED, no ungated construction there now: {}.{}".format(*k))
        for k in sorted(GATED - gated):
            out.append("on GATED, no gated construction there now: {}.{}".format(*k))
    return out


_DECL_AFTER = re.compile(
    r"(?:\s*\?|\s*\[\s*(?:,\s*)*\])*\s+(?!(?:is|as|in|and|or|not|when|where|with)\b)[A-Za-z_]\w*")
_GENERIC_AFTER = re.compile(r"(?:\s*\?|\s*\[\s*\])*\s*[,>]")
_QUAL_TAIL = re.compile(r"(?:global\s*::\s*)?(?:[A-Za-z_]\w*\s*\.\s*)*$")


def _mention_ok(text: str, m) -> bool:
    """A mention of a request type that builds nothing and names nothing."""
    tok = m.group(0)
    after = text[m.end():m.end() + 160]
    head = text[max(0, m.start() - 200):m.start()]
    pre = head[:_QUAL_TAIL.search(head).start()].rstrip()
    if tok == "UnityWebRequest" and STATIC_OK.match(after):
        return True
    if _DECL_AFTER.match(after):
        return True                                  # a declaration
    if pre.endswith(("<", ",")) and _GENERIC_AFTER.match(after):
        return True                                  # a generic argument
    if re.search(r"\b(?:is|as)$", pre):
        return True                                  # a type test
    if pre.endswith("(") and re.match(r"\s*\)", after):
        k = pre[:-1].rstrip()
        return not k or not (k[-1].isalnum() or k[-1] == "_")   # a cast, never typeof(...)
    return False


def _match_paren(text: str, open_paren: int) -> int:
    depth = 0
    for i in range(open_paren, len(text)):
        if text[i] == "(":
            depth += 1
        elif text[i] == ")":
            depth -= 1
            if depth == 0:
                return i
    raise AssertionError("unbalanced parentheses at offset {}".format(open_paren))


def hiding_places(sources: dict, defined: frozenset = frozenset()):
    """Every form a construction could hide behind (the module's docstring),
    as 'file:line: what'; and how many mentions were read (a scan that read
    nothing proves nothing)."""
    out = []
    read = 0
    for name, src in sorted(sources.items()):
        masked, lits, _, _, _ = _read(src, defined)
        spans = [(m.start(), m.end()) for m in CONSTRUCTION.finditer(masked)]
        for m in TYPE_TOKEN.finditer(masked):
            read += 1
            if any(s <= m.start() < e for (s, e) in spans):
                continue
            if not _mention_ok(masked, m):
                out.append("{}:{}: a mention of {} that is not a declaration, a generic argument, a cast, a type test "
                           "or a static that builds nothing".format(name, _line(masked, m.start()), m.group(0)))
        for m in re.finditer(r"\bnew\s*\(", masked):
            close = _match_paren(masked, m.end() - 1)
            if masked[close + 1:close + 40].lstrip()[:1] == "[":
                continue                                 # `new (A, B)[] { ... }`: an array of tuples
            out.append("{}:{}: a target-typed new(...), whose type the census cannot read".format(name, _line(masked, m.start())))
        for m in CONSTRUCTION.finditer(lits):
            out.append("{}:{}: a construction inside a string or an interpolation".format(name, _line(lits, m.start())))
        for m in TYPE_TOKEN.finditer(lits):
            read += 1
            if m.group(0) == "UnityWebRequest" and STATIC_OK.match(lits, m.end()):
                continue
            line = src.splitlines()[_line(lits, m.start()) - 1].strip()
            if (name, line) in LITERAL_OK:
                continue
            out.append("{}:{}: a string or an interpolation names {}".format(name, _line(lits, m.start()), m.group(0)))
    return out, read


_BUILD_USE = re.compile(
    r"\bvar\s+(?P<b>\w+)\s*=\s*BuildRequest\s*\([^;]*\)\s*;\s*"
    r"if\s*\(\s*(?P=b)\s*==\s*null\s*\)\s*\{[^{}]*?\b(?:yield\s+break|return\b[^;{}]*|continue|break)\s*;\s*\}")
_SEND = re.compile(r"\.\s*SendWebRequest\s*\(")
_OTHER_SEND = re.compile(r"\byield\s+return\s+\w+\s*\.\s*SendWebRequest\s*\(\s*\)\s*;")


def attempt_problems(src: str, defined: frozenset = frozenset()):
    """B3, for every method of ApiClient.cs that calls BuildRequest: each call
    is `var b = BuildRequest(...);` with `if (b == null) {... leave ...}` at
    once, and `using (var x = b)` after; each send has a call before it in
    the same innermost loop, with no wait between the two; and where the
    method holds for the read gate, the hold comes first in that loop.
    Returns (problems, the callers found)."""
    masked, _, _, methods, loops = _read(src, defined)
    out = []
    callers = set()
    calls = [m.start() for m in re.finditer(r"\bBuildRequest\s*\(", masked)]
    for (o, c, name) in methods:
        if name == "BuildRequest":
            continue
        mine = [p for p in calls if o < p < c and _innermost_method(methods, p) == (o, c, name)]
        if not mine:
            continue
        callers.add(name)
        uses = [m for m in _BUILD_USE.finditer(masked, o, c)]
        if len(uses) != len(mine):
            out.append("{}: {} BuildRequest calls, {} of them checked for null at once".format(name, len(mine), len(uses)))
        for u in uses:
            if not re.search(r"\busing\s*\(\s*var\s+\w+\s*=\s*" + u.group("b") + r"\s*\)", masked[u.end():c]):
                out.append("{}: the request built as {} is not what it sends".format(name, u.group("b")))
        holds = [o + m.start() for m in re.finditer(r"\bReadGateHold\s*\(", masked[o:c])]
        for s in [o + m.start() for m in _SEND.finditer(masked[o:c])]:
            prior = [p for p in mine if p < s]
            if not prior:
                out.append("{}:{}: a send with no BuildRequest before it".format(name, _line(masked, s)))
                continue
            p = prior[-1]
            loop = _innermost(loops, p)
            if loop != _innermost(loops, s):
                out.append("{}:{}: the send and its BuildRequest are not in the same loop".format(name, _line(masked, s)))
            # From the call (past its null check) to the send: no wait (a
            # `yield return` or an `await`). The send's own `yield return x`
            # and a send of the same request in another branch are not waits
            # before this send; a `yield break` leaves without sending.
            use = next((u for u in uses if u.start() < p < u.end()), None)
            between = _OTHER_SEND.sub(" ", masked[use.end() if use else p:s])
            between = re.sub(r"\byield\s+return\s+\w+\s*$", " ", between)
            if re.search(r"\byield\s+return\b|\bawait\b", between):
                out.append("{}:{}: a wait between BuildRequest and the send".format(name, _line(masked, s)))
            if holds and not any(h < p and _innermost(loops, h) == loop for h in holds):
                out.append("{}:{}: BuildRequest does not follow the read gate's hold in its loop".format(name, _line(masked, s)))
    return out, callers


def _innermost_method(methods, at):
    inner = [(o, c, n) for (o, c, n) in methods if o < at < c]
    return max(inner, key=lambda t: t[0]) if inner else None


def _plugin_sources():
    return {p.name: p.read_text(encoding="utf-8") for p in sorted(PLUGIN.glob("*.cs"))}


def test_release_census_equals_the_hand_lists():
    srcs = _plugin_sources()
    found, count = census(srcs)
    assert count >= len(GATED) + len(ALLOWED), count
    assert problems(found) == []


def test_thunderstore_census_stays_within_the_hand_lists():
    # The Thunderstore build drops the downloaders; whatever it keeps is held
    # to the same lists, and the gated methods are all still there.
    found, _ = census(_plugin_sources(), frozenset({"THUNDERSTORE"}))
    assert problems(found, exact=False) == []
    assert {k for k, v in found.items() if v == "gated"} == GATED


@pytest.mark.parametrize("defined", [frozenset(), frozenset({"THUNDERSTORE"})], ids=["release", "thunderstore"])
def test_no_construction_hides(defined):
    out, read = hiding_places(_plugin_sources(), defined)
    assert out == []
    # The scan read the request types where they are (the declarations, the
    # statics, the escapes in interpolations): it is not reading nothing.
    assert read >= 50, read


def test_every_send_through_build_request_decides_at_each_attempt():
    out, callers = attempt_problems(_plugin_sources()["ApiClient.cs"])
    assert out == []
    assert callers == BUILD_CALLERS


def test_every_allowed_entry_has_a_reason():
    for k, why in ALLOWED.items():
        assert why and len(why) > 20, k


def _chain(src: str, sig: str, needle: str):
    """The `if` conditions that dominate `needle` in `sig` (guard_chain), or
    None when it does not stand there once in the code."""
    try:
        return guard_chain(src, sig, needle)
    except CsParseError:
        return None


def _one_check_problems(api: str) -> list:
    body = _norm(code_of(api, "private static string LocalRefusal(string url)"))
    if body != '{if(ConsentBlocksRequest(url))return"no-consent";return BanState.Refusal(url);}':
        return ["LocalRefusal is not consent, then the ban half"]
    return []


def test_the_one_check_runs_consent_then_the_ban_lock():
    api = (PLUGIN / "ApiClient.cs").read_text(encoding="utf-8")
    assert _one_check_problems(api) == []
    # FIX-2 D7's plant: the ban half's call commented out.
    dropped = _replace_once(api, "return BanState.Refusal(url);", "return null; // return BanState.Refusal(url);")
    assert _one_check_problems(dropped) == ["LocalRefusal is not consent, then the ban half"]


REFUSAL = "internal static string Refusal(string url)"
ALLOW_RETURN = "if (BanRules.AllowReason(url, own) != null) return null;"


def _ban_half_problems(src: str) -> list:
    out = []
    n = _norm(code_of(src, REFUSAL))
    if not n.startswith("{if(!_locked)return null;"):
        out.append("the refusal does not stop at once while not locked")
    if n.count("return null;") != 2 or "if(BanRules.AllowReason(url,own)!=null)return null;" not in n:
        out.append("the allow list does not let its entries through")
    if not n.endswith('return"banned";}'):
        out.append("the refusal does not end refused")
    chain = _chain(src, REFUSAL, ALLOW_RETURN)
    if chain != []:
        out.append(f"the allow list's return runs under {chain}, want []")
    return out


def test_the_ban_half_refuses_while_locked_and_lets_the_list_through():
    src = (PLUGIN / "BanState.cs").read_text(encoding="utf-8")
    assert _ban_half_problems(src) == []
    # FIX-2 D7's plant: the allow list's return under `if (false)`.
    planted = _replace_once(src, ALLOW_RETURN, "if (false) " + ALLOW_RETURN)
    assert _ban_half_problems(planted) == ["the allow list's return runs under ['false'], want []"]
    negated = _replace_once(src, "if (!_locked) return null;", "if (_locked) return null;")
    assert _ban_half_problems(negated) == ["the refusal does not stop at once while not locked"]


CONNECT = "public static void Connect()"
MENU_OPEN = "public static void Open()"
CONNECT_GATE = 'if(BanState.Locked){BanState.NoteRefused("/api/v1/ws/chat");return;}'
MENU_ENTRY = "if(BanState.Locked){try{EnsureOverlayCanvas();}catch{}BanUI.ShowPage();return;}"


def _entry_gate_problems(chat_src: str, ui_src: str) -> list:
    out = []
    chat = _norm(code_of(chat_src, CONNECT))
    if chat.count(CONNECT_GATE) != 1 or chat.index(CONNECT_GATE) > chat.find("running=true"):
        out.append("the chat does not refuse before it connects")
    menu = _norm(code_of(ui_src, MENU_OPEN))
    if menu.count(MENU_ENTRY) != 1 or menu.index(MENU_ENTRY) > menu.find("BuildPage("):
        out.append("the menu entry does not open the ban page before it builds")
    for what, src, sig, needle, want in (
            ("the chat gate", chat_src, CONNECT, "if (BanState.Locked)", []),
            ("the chat gate", chat_src, CONNECT, "BanState.NoteRefused(", ["BanState.Locked"]),
            ("the menu entry", ui_src, MENU_OPEN, "if(BanState.Locked)", []),
            ("the menu entry", ui_src, MENU_OPEN, "BanUI.ShowPage();", ["BanState.Locked"])):
        chain = _chain(src, sig, needle)
        if chain != want:
            out.append(f"{what}: {needle} runs under {chain}, want {want}")
    return out


def test_chat_connect_and_the_menu_entry_refuse_while_locked():
    assert _entry_gate_problems((PLUGIN / "ChatClient.cs").read_text(encoding="utf-8"),
                                (PLUGIN / "NativeUI.cs").read_text(encoding="utf-8")) == []


def test_control_the_chat_gate_and_the_menu_entry_under_a_false_if_fail():
    # FIX-2 D7's plant: each gate under `if (false)`.
    chat_src = (PLUGIN / "ChatClient.cs").read_text(encoding="utf-8")
    ui_src = (PLUGIN / "NativeUI.cs").read_text(encoding="utf-8")
    chat_off = _replace_once(chat_src, 'if (BanState.Locked) { BanState.NoteRefused("/api/v1/ws/chat"); return; }',
                             'if (false) if (BanState.Locked) { BanState.NoteRefused("/api/v1/ws/chat"); return; }')
    assert _entry_gate_problems(chat_off, ui_src) == ["the chat gate: if (BanState.Locked) runs under ['false'], want []"]
    menu_off = _replace_once(ui_src, "if(BanState.Locked){try{EnsureOverlayCanvas();}",
                             "if(false)if(BanState.Locked){try{EnsureOverlayCanvas();}")
    assert _entry_gate_problems(chat_src, menu_off) == ["the menu entry: if(BanState.Locked) runs under ['false'], want []"]


# ── controls: the census must be able to fail ──────────────────────────────

def _replace_once(src: str, old: str, new: str) -> str:
    assert src.count(old) == 1, "the anchor is not there exactly once: " + old
    return src.replace(old, new)


_ANCHOR = "        private static string LocalRefusal(string url)"


def _planted(method: str, top: str = "") -> dict:
    """ApiClient.cs with `method` added before LocalRefusal, and `top` as
    its first line."""
    srcs = _plugin_sources()
    srcs["ApiClient.cs"] = top + _replace_once(srcs["ApiClient.cs"], _ANCHOR, method + _ANCHOR)
    return srcs


def _all_problems(srcs: dict):
    found, _ = census(srcs)
    return problems(found) + hiding_places(srcs)[0] + attempt_problems(srcs["ApiClient.cs"])[0]


def test_control_the_tree_as_it_stands_has_no_problem():
    assert _all_problems(_plugin_sources()) == []


def test_control_a_planted_ungated_construction_fails():
    srcs = _planted("""
        private static IEnumerator PlantedUngated(string url)
        {
            using (var r = UnityWebRequest.Get(url)) { yield return r.SendWebRequest(); }
        }
""")
    assert _all_problems(srcs) == ["UNGATED, not on ALLOWED: ApiClient.cs.PlantedUngated"]


def test_control_a_planted_construction_in_a_new_file_fails():
    srcs = _plugin_sources()
    srcs["Planted.cs"] = ("namespace CompetitiveRounds { internal static class Planted {\n"
                          "    internal static void Go() { var s = new System.Net.WebSockets.ClientWebSocket(); }\n"
                          "} }\n")
    found, _ = census(srcs)
    assert problems(found) == ["UNGATED, not on ALLOWED: Planted.cs.Go"]


def test_control_an_alias_of_the_type_fails():
    srcs = _planted("""
        private static IEnumerator PlantedAlias(string url)
        {
            using (var r = new UWR(url, "GET")) { yield return r.SendWebRequest(); }
        }
""", top="using UWR = UnityEngine.Networking.UnityWebRequest;\n")
    out = _all_problems(srcs)
    assert len(out) == 1 and out[0].startswith("ApiClient.cs:1: a mention of UnityWebRequest"), out


def test_control_a_static_import_of_the_type_fails():
    srcs = _planted("""
        private static IEnumerator PlantedStatic(string url)
        {
            using (var r = Get(url)) { yield return r.SendWebRequest(); }
        }
""", top="using static UnityEngine.Networking.UnityWebRequest;\n")
    out = _all_problems(srcs)
    assert len(out) == 1 and out[0].startswith("ApiClient.cs:1: a mention of UnityWebRequest"), out


def test_control_a_factory_method_group_fails():
    srcs = _planted("""
        private static IEnumerator PlantedGroup(string url)
        {
            Func<string, UnityWebRequest> make = UnityWebRequest.Get;
            using (var r = make(url)) { yield return r.SendWebRequest(); }
        }
""")
    assert _all_problems(srcs) == ["UNGATED, not on ALLOWED: ApiClient.cs.PlantedGroup"]


def test_control_a_target_typed_new_fails():
    srcs = _planted("""
        private static IEnumerator PlantedTargetTyped(string url)
        {
            UnityWebRequest r = new(url, "GET");
            yield return r.SendWebRequest();
        }
""")
    out = _all_problems(srcs)
    assert len(out) == 1 and "a target-typed new(...)" in out[0], out


def test_control_a_construction_by_reflection_on_the_type_fails():
    srcs = _planted("""
        private static IEnumerator PlantedReflection(string url)
        {
            var r = (UnityWebRequest)Activator.CreateInstance(typeof(UnityWebRequest), url, "GET");
            yield return r.SendWebRequest();
        }
""")
    out = _all_problems(srcs)
    assert len(out) == 1 and "a mention of UnityWebRequest" in out[0], out


def test_control_a_construction_by_reflection_on_a_name_fails():
    srcs = _planted("""
        private static IEnumerator PlantedByName(string url)
        {
            var t = Type.GetType("UnityEngine.Networking.UnityWebRequest, UnityEngine.UnityWebRequestModule");
            dynamic r = Activator.CreateInstance(t, url, "GET");
            yield return r.SendWebRequest();
        }
""")
    out = _all_problems(srcs)
    assert len(out) == 1 and "a string or an interpolation names UnityWebRequest" in out[0], out


def test_control_a_construction_in_an_interpolation_fails():
    srcs = _planted("""
        private static string PlantedHole(string url)
        {
            return $"{UnityWebRequest.Get(url).SendWebRequest()}";
        }
""")
    out = _all_problems(srcs)
    assert "a construction inside a string or an interpolation" in " ".join(out), out


def _with_build_request(old: str, new: str) -> dict:
    srcs = _plugin_sources()
    srcs["ApiClient.cs"] = _replace_once(srcs["ApiClient.cs"], old, new)
    return srcs


_BUILD_CHECK = "            if (refusal != null) return null;\n"


def test_control_a_removed_refusal_fails():
    srcs = _with_build_request("refusal = LocalRefusal(url);", "refusal = ConsentOnly(url);")
    out = _all_problems(srcs)
    assert "UNGATED, not on ALLOWED: ApiClient.cs.BuildRequest" in out, out


def test_control_a_refusal_under_a_constant_false_condition_fails():
    srcs = _with_build_request(_BUILD_CHECK, "            if (false && refusal != null) return null;\n")
    out = _all_problems(srcs)
    assert "UNGATED, not on ALLOWED: ApiClient.cs.BuildRequest" in out, out


def test_control_a_refusal_whose_result_is_ignored_fails():
    srcs = _with_build_request(_BUILD_CHECK, "")
    out = _all_problems(srcs)
    assert "UNGATED, not on ALLOWED: ApiClient.cs.BuildRequest" in out, out


def test_control_the_thunderstore_census_catches_a_refusal_under_a_constant_false_condition():
    # FIX-2 D7's plant for the Thunderstore census: the same refusal under a
    # constant false condition, read with THUNDERSTORE defined.
    srcs = _with_build_request(_BUILD_CHECK, "            if (false && refusal != null) return null;\n")
    found, _ = census(srcs, frozenset({"THUNDERSTORE"}))
    out = problems(found, exact=False)
    assert "UNGATED, not on ALLOWED: ApiClient.cs.BuildRequest" in out, out


def _get_request_loop(src: str):
    start = src.index("private static IEnumerator GetRequest(")
    use = src.index("                string refusalNow;\n                var built = BuildRequest(url, null, out refusalNow);", start)
    return start, use


def test_control_a_helper_that_ignores_the_refusal_fails():
    srcs = _plugin_sources()
    src = srcs["ApiClient.cs"]
    start, _ = _get_request_loop(src)
    old = ("                if (built == null)\n                {\n                    if (onResponseCode != null) onResponseCode(0);\n"
           "                    callback(false, refusalNow); yield break;\n                }\n")
    assert src.count(old, start) >= 1
    i = src.index(old, start)
    srcs["ApiClient.cs"] = src[:i] + src[i + len(old):]
    out = attempt_problems(srcs["ApiClient.cs"])[0]
    assert out == ["GetRequest: 1 BuildRequest calls, 0 of them checked for null at once"], out


def test_control_a_helper_that_builds_once_for_every_attempt_fails():
    srcs = _plugin_sources()
    src = srcs["ApiClient.cs"]
    start, use = _get_request_loop(src)
    block = ("                string refusalNow;\n                var built = BuildRequest(url, null, out refusalNow);\n"
             "                if (built == null)\n                {\n                    if (onResponseCode != null) onResponseCode(0);\n"
             "                    callback(false, refusalNow); yield break;\n                }\n")
    assert src[use:use + len(block)] == block
    loop = src.index("            while (true)\n", start)
    assert loop < use
    src = src[:use] + src[use + len(block):]
    srcs["ApiClient.cs"] = src[:loop] + block + src[loop:]
    out = attempt_problems(srcs["ApiClient.cs"])[0]
    assert any(p.startswith("GetRequest:") and "not in the same loop" in p for p in out), out


_GET_REQUEST_BUILT = ("                    callback(false, refusalNow); yield break;\n                }\n"
                      "                NoteAttempt();\n")


def _get_request_after_build(insert: str) -> str:
    src = _plugin_sources()["ApiClient.cs"]
    start, use = _get_request_loop(src)
    i = src.index(_GET_REQUEST_BUILT, use)
    assert src.count(_GET_REQUEST_BUILT, start) >= 1
    at = i + len(_GET_REQUEST_BUILT) - len("                NoteAttempt();\n")
    return src[:at] + insert + src[at:]


def test_control_a_wait_between_the_build_and_the_send_fails():
    out = attempt_problems(_get_request_after_build("                yield return null;\n"))[0]
    assert any(p.startswith("GetRequest:") and p.endswith("a wait between BuildRequest and the send") for p in out), out


def test_control_an_exit_between_the_build_and_the_send_is_not_a_wait():
    # The tree's own shape (SeatEvidencePostRaw: `if (!go) { ...; yield break; }`
    # after the build): leaving without a send is not a wait before it.
    out = attempt_problems(_get_request_after_build("                if (url == null) yield break;\n"))[0]
    assert out == [], out


def test_control_a_construction_in_a_comment_is_not_counted():
    # Prose is not code: the census counts neither. The string is still
    # reported, as a string that names a request type.
    srcs = {"Doc.cs": "namespace X { class Y { void Z() {\n"
                      "    // var r = UnityWebRequest.Get(url);\n"
                      "    string s = \"new ClientWebSocket()\";\n"
                      "} } }\n"}
    found, count = census(srcs)
    assert count == 0 and found == {}
    out, read = hiding_places(srcs)
    assert out == ["Doc.cs:3: a construction inside a string or an interpolation",
                   "Doc.cs:3: a string or an interpolation names ClientWebSocket"], out
    assert read == 1


def _chat_gate(old: str, new: str) -> list:
    srcs = _plugin_sources()
    src = srcs["ChatClient.cs"]
    start = src.index("private static async Task RunLoop(")
    end = src.index("new ClientWebSocket()", start)
    cut = src[start:end]
    assert cut.count(old) == 1
    srcs["ChatClient.cs"] = src[:start] + cut.replace(old, new) + src[end:]
    found, _ = census(srcs)
    return problems(found)


def test_control_the_chat_gate_removed_fails():
    assert "UNGATED, not on ALLOWED: ChatClient.cs.RunLoop" in _chat_gate("if (BanState.Locked)", "if (false)")


def test_control_the_chat_gate_under_a_constant_false_condition_fails():
    assert "UNGATED, not on ALLOWED: ChatClient.cs.RunLoop" in _chat_gate("if (BanState.Locked)", "if (false && BanState.Locked)")


def test_control_the_chat_gate_that_does_not_end_the_loop_fails():
    assert "UNGATED, not on ALLOWED: ChatClient.cs.RunLoop" in _chat_gate(" running = false; break; }", " running = false; }")


# ── V5 (ask 2026-11-24): while banned nothing asks for a deletion ──────────

def _delete_gate(old: str, new: str) -> list:
    src = _plugin_sources()["ApiClient.cs"]
    assert src.count(old) == 1, old
    found, _ = census({"ApiClient.cs": src.replace(old, new)})
    return problems(found)


@pytest.mark.parametrize("old, new", [
    ("string refused = BanState.Refusal(url);", "string refused = null;"),
    ("if (refused != null) { callback(false, refused); yield break; }", "if (refused != null) { callback(false, refused); }"),
    ("if (refused != null) { callback(false, refused); yield break; }", ""),
    ("if (refused != null) { callback(false, refused); yield break; }",
     "if (false && refused != null) { callback(false, refused); yield break; }"),
])
def test_control_the_delete_gate_changed_fails(old, new):
    assert "UNGATED, not on ALLOWED: ApiClient.cs.DoDelete" in _delete_gate(old, new)


DELETE_CALL = re.compile(r"\bDeletePlayerData\s*\(")
SETTINGS_GUARD = "if(BanState.Locked){dirty=true;return;}"


def _deletion_problems(srcs: dict) -> list:
    """The one caller of the deletion request is the Settings row's confirm,
    behind the ban check; the ban page says when deletion opens and offers
    none. The Settings row paints nothing for the locked state: its page is
    never open then (the census of the page's objects below)."""
    out = []
    callers = {}
    for name, src in srcs.items():
        if not DELETE_CALL.search(src):
            continue   # no text of it at all, code or not
        n = len(DELETE_CALL.findall(mask_code(src, frozenset())))
        if name == "ApiClient.cs":
            n -= 1   # the declaration
        if n:
            callers[name] = n
    if callers != {"NativeUI.cs": 1}:
        out.append("the deletion request is called from {}".format(sorted(callers.items())))
    ui = srcs["NativeUI.cs"]
    masked = mask_code(ui, frozenset())
    at = DELETE_CALL.search(masked)
    before = _norm(masked[max(0, (at.start() if at else 0) - 1500):at.start() if at else 0])
    i = before.rfind(SETTINGS_GUARD)
    if i < 0 or "deleteArmed=true;" in before[i:] or "()=>" in before[i:]:
        out.append("the confirm does not refuse while banned")
    page = code_of(srcs["BanUI.cs"], "internal static void DrawPage()")
    if "BanRules.DeletionLine()" not in page:
        out.append("the ban page does not say when deletion opens")
    # the wordings of the Settings row's two buttons, in any case; the callers'
    # count above is the net for the request itself
    if re.search(r"Delete My Data|really delete", srcs["BanUI.cs"], re.I):
        out.append("the ban page offers a deletion")
    return out


def test_v5_no_control_of_any_screen_asks_for_a_deletion_while_banned():
    assert _deletion_problems(_plugin_sources()) == []


@pytest.mark.parametrize("name, old, new, want", [
    ("NativeUI.cs", "if (BanState.Locked) { dirty = true; return; }", "", "the confirm does not refuse while banned"),
    ("BanUI.cs", "internal static void ClosePage()", "static void D() { ApiClient.DeletePlayerData(\"\", (o, m) => { }); }\n        internal static void ClosePage()",
     "the deletion request is called from [('BanUI.cs', 1), ('NativeUI.cs', 1)]"),
    # one change a check (T2 of the turn 1 ruling): each makes its own line appear
    ("BanUI.cs", "string deletion = BanRules.DeletionLine();", "string deletion = \"\";", "the ban page does not say when deletion opens"),
    ("BanUI.cs", "internal static void ClosePage()", "static string D2 = \"delete my data\";\n        internal static void ClosePage()",
     "the ban page offers a deletion"),
])
def test_control_v5_a_screen_that_asks_while_banned_fails(name, old, new, want):
    srcs = _plugin_sources()
    assert srcs[name].count(old) == 1, old
    srcs[name] = srcs[name].replace(old, new)
    assert want in _deletion_problems(srcs)


# ── PART A (b) of the ruling of 2026-11-24T23:00:01Z: the Settings page has no
# object for the locked state ─────────────────────────────────────────────────
# The page is never open on a locked account: Open shows the ban page and
# returns (MENU_ENTRY above), and Tick closes a page the lock reaches
# (TICK_GATE below). So no object of the page is built, and no branch painted,
# for the locked state. The census reads the page's objects from its builders
# (BuildSettingsTab and every method it calls whose name has Build in it,
# transitively): an assignment from a call whose first or second argument is
# the object's name, and a holder of such an object or of its gameObject. It
# reads every show condition the builders' classes write for them
# (`X.SetActive(c)` and `SettingsSetActive(X, c)`, also through a local that
# holds X), with the method's own locals read through, and holds that none
# reads the lock (BanState): a condition that is the lock alone is an object
# built for the locked state, one with the lock in it a branch painted for it.
# What this reading cannot see: a condition that reaches the lock through a
# call.

SETTINGS_ROOT = "BuildSettingsTab"
_BUILD_CALL = re.compile(r"\b(?:(\w+)\s*\.\s*)?(\w*Build\w*)\s*\(")
_NAMED = re.compile(r'(\bvar\s+)?\b([A-Za-z_]\w*)\s*=\s*(?:new\s+)?[A-Za-z_][\w.]*\s*\(\s*(?:[^,;()"]+,\s*)?"([A-Za-z]\w*)"')
_ALIAS = re.compile(r"(\bvar\s+)?\b([A-Za-z_]\w*)\s*=\s*\(*\s*(?:\(\s*Component\s*\)\s*)?([A-Za-z_]\w*)"
                    r"(?:\s+as\s+Component)?\s*\)*\s*(?:\??\s*\.\s*gameObject)?\s*;")
_SHOW = re.compile(r"\.\s*SetActive\s*\(|\bSettingsSetActive\s*\(")
_LOCK = re.compile(r"\bBanState\s*\.\s*\w+")
_WORD = re.compile(r"[A-Za-z_]\w*")
_KEEP = {"true", "false", "null"}
_NOT_HOLDER = {"as", "is", "new", "null", "this", "Component", "GameObject", "Transform"}


def _group(name: str) -> str:
    """The class a file's members belong to: NativeUI's partial files are one."""
    return "NativeUI" if name.startswith("NativeUI") else name


def _first_word(expr: str):
    return next((w for w in _WORD.findall(expr) if w not in _NOT_HOLDER), None)


def _local(code: str, word: str):
    """The initializer of `word`'s declaration in `code` (one method), or None."""
    m = re.search(r"\b(?:var|bool|GameObject|Transform|Component)\s+" + re.escape(word) + r"\s*=\s*(?!=)([^;]+);", code)
    return m.group(1) if m else None


def _resolve(cond: str, code: str) -> str:
    """`cond` with the method's locals replaced by their initializers."""
    for _ in range(4):
        before = cond
        cond = re.sub(r"(?<![\w.])[A-Za-z_]\w*",
                      lambda m: m.group(0) if m.group(0) in _KEEP or _local(code, m.group(0)) is None
                      else "(" + _local(code, m.group(0)) + ")", cond)
        if cond == before:
            break
    return cond


def _open_of(masked: str, close: int) -> int:
    pair = {")": "(", "]": "["}[masked[close]]
    depth = 0
    for k in range(close, -1, -1):
        if masked[k] == masked[close]:
            depth += 1
        elif masked[k] == pair:
            depth -= 1
            if depth == 0:
                return k
    raise AssertionError("unbalanced brackets at offset {}".format(close))


def _receiver(masked: str, kept: str, dot: int) -> str:
    """The expression a `.SetActive` stands on: names, calls, indexes and
    parenthesised groups joined by `.` or `?.`."""
    j = dot
    while True:
        k = j
        while k > 0 and masked[k - 1].isspace():
            k -= 1
        while k > 0 and masked[k - 1] in ")]":
            k = _open_of(masked, k - 1)
        s = k
        while s > 0 and (masked[s - 1].isalnum() or masked[s - 1] == "_"):
            s -= 1
        if s == k and masked[k] != "(":
            break
        j = s
        t = j
        while t > 0 and masked[t - 1].isspace():
            t -= 1
        if t > 0 and masked[t - 1] == ".":
            j = t - 1 - (1 if t > 1 and masked[t - 2] == "?" else 0)
            continue
        break
    return kept[j:dot]


def _top_args(masked: str, a: int, b: int):
    """The (start, end) of each top-level argument in masked[a:b]."""
    out, depth, start = [], 0, a
    for i in range(a, b):
        ch = masked[i]
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif ch == "," and depth == 0:
            out.append((start, i))
            start = i + 1
    out.append((start, b))
    return out


def settings_objects_census(srcs: dict):
    """(objects read, show conditions read for them, problems)."""
    kept_of = {}

    def kept(name):
        if name not in kept_of:
            kept_of[name] = strip_comments_only(srcs[name], frozenset())
        return kept_of[name]

    def methods_of(grp):
        return [(name, o, c, m) for name in sorted(srcs) if _group(name) == grp
                for (o, c, m) in _read(srcs[name], frozenset())[3]]

    builders, todo, seen = [], [("NativeUI", SETTINGS_ROOT)], set()
    while todo:
        grp, want = todo.pop()
        if (grp, want) in seen:
            continue
        seen.add((grp, want))
        for (name, o, c, m) in methods_of(grp):
            if m != want:
                continue
            builders.append((name, o, c))
            for call in _BUILD_CALL.finditer(_read(srcs[name], frozenset())[0], o, c):
                todo.append((_group(call.group(1) + ".cs") if call.group(1) else grp, call.group(2)))

    objects = {}   # (group, field) or (file, method's open brace, local) -> the object's name
    for _pass in range(2):
        for (name, o, c) in builders:
            code = kept(name)[o:c]
            for hit in _NAMED.finditer(code):
                objects.setdefault((name, o, hit.group(2)) if hit.group(1) else (_group(name), hit.group(2)), hit.group(3))
            for hit in _ALIAS.finditer(code):
                got = objects.get((name, o, hit.group(3))) or objects.get((_group(name), hit.group(3)))
                if got:
                    objects.setdefault((name, o, hit.group(2)) if hit.group(1) else (_group(name), hit.group(2)), got)

    shown, out = 0, []
    groups = {_group(b[0]) for b in builders}
    for name in sorted(srcs):
        if _group(name) not in groups:
            continue
        masked, _, _, meths, _ = _read(srcs[name], frozenset())
        text = kept(name)
        for hit in _SHOW.finditer(masked):
            meth = _innermost_method(meths, hit.start())
            if meth is None:
                continue
            o, c, _m = meth
            code = text[o:c]
            paren = hit.end() - 1
            close = _match_paren(masked, paren)
            if hit.group(0).startswith("."):
                dot = hit.start() - (1 if masked[hit.start() - 1] == "?" else 0)
                recv, cond = _receiver(masked, text, dot), text[paren + 1:close]
            else:
                args = _top_args(masked, paren + 1, close)
                if len(args) != 2:
                    continue
                recv, cond = text[args[0][0]:args[0][1]], text[args[1][0]:args[1][1]]
            word = _first_word(recv)
            for _ in range(5):
                if word is None or (name, o, word) in objects:
                    break
                init = _local(code, word)
                if init is None:
                    break
                word = _first_word(init)
            key = (name, o, word) if (name, o, word) in objects else (_group(name), word)
            if word is None or key not in objects:
                continue
            shown += 1
            full = _resolve(cond, code)
            if _LOCK.search(full):
                rest = set(_WORD.findall(_LOCK.sub(" ", full))) - _KEEP
                what = "a branch painted for the lock" if rest else "shown on the lock alone"
                out.append("{} ({}): {}: {}".format(objects[key], word, what, _norm(cond)))
    return len(objects), shown, out


def test_settings_page_has_no_object_for_the_locked_state():
    objects, shown, out = settings_objects_census(_plugin_sources())
    print("settings census: %d objects, %d show conditions" % (objects, shown))
    assert out == []
    # It read the page (a census that read nothing proves nothing): 132
    # objects and 70 show conditions at the commit that wrote it.
    assert objects >= 120 and shown >= 60, (objects, shown)


SDBAN_BUILT = ('            txtDeleteBanned = UIFactory.CreateText("SDBan", sdrCell.transform, "", 13, C_LABEL,\n'
               '                UIFactory.AlignMidLeft, sizeDelta: new Vector2(598, 26));\n')
SDBAN_PAINTED = ("            bool banned = BanState.Locked;\n"
                 "            if (txtDeleteBanned != null)\n"
                 "            {\n"
                 "                var go = (txtDeleteBanned as Component)?.gameObject;\n"
                 "                if (go != null) go.SetActive(banned);\n"
                 "                if (banned) UIFactory.SetTextRaw(txtDeleteBanned, BanRules.DeletionLine());\n"
                 "            }\n")


@pytest.mark.parametrize("pairs, want", [
    # SDBan back, as 03d9a24e built and painted it
    ([("NativeUI.cs", "            cancelDelBtn.SetActive(false);\n", "            cancelDelBtn.SetActive(false);\n" + SDBAN_BUILT),
      ("NativeUI.cs", "        private static void PaintDeleteRow()\n        {\n",
       "        private static void PaintDeleteRow()\n        {\n" + SDBAN_PAINTED)],
     "SDBan (txtDeleteBanned): shown on the lock alone: banned"),
    # a branch painted for the lock, on a button of the same row
    ([("NativeUI.cs", "deleteBtn.SetActive(!deleteArmed);", "deleteBtn.SetActive(!deleteArmed && !BanState.Locked);")],
     "SDBtn (deleteBtn): a branch painted for the lock"),
    # the other form of a show condition, on the page's detail pane
    ([("NativeUI.Settings.cs", "SettingsSetActive(setResetConfirmBtn, settingsResetArmed);",
       "SettingsSetActive(setResetConfirmBtn, BanState.Locked);")],
     "SResetTabC (setResetConfirmBtn): shown on the lock alone"),
], ids=["sdban-back", "branch-for-the-lock", "settings-set-active"])
def test_control_the_settings_census_names_an_object_shown_on_the_lock(pairs, want):
    srcs = _plugin_sources()
    for name, old, new in pairs:
        srcs[name] = _replace_once(srcs[name], old, new)
    _objects, _shown, out = settings_objects_census(srcs)
    assert out and all(p.startswith(want) for p in out), out


# ── an armed delete row never survives a lock ─────────────────────────────
# Tick runs with the page open or not. While the lock stands it disarms the
# row, before anything in it can return, and closes a page the lock reaches;
# Open refuses the page while locked (MENU_ENTRY). So a row armed before the
# lock came is disarmed when the page next opens.

TICK = "public static void Tick()"
TICK_GATE = "if(BanState.Locked){deleteArmed=false;if(isOpen){Close();return;}}"


def _disarm_problems(ui: str) -> list:
    out = []
    tick = _norm(code_of(ui, TICK))
    at = tick.find(TICK_GATE)
    if tick.count(TICK_GATE) != 1 or "return" in tick[:at] or at > tick.find("if(!isOpen||!pageBuilt)return;"):
        out.append("Tick does not disarm the row and close the page first while locked")
    chain = _chain(ui, TICK, "deleteArmed=false;")
    if chain != ["BanState.Locked"]:
        out.append("Tick: deleteArmed=false; runs under {}, want ['BanState.Locked']".format(chain))
    return out


def test_v5_an_armed_row_never_survives_a_lock():
    assert _disarm_problems((PLUGIN / "NativeUI.cs").read_text(encoding="utf-8")) == []


@pytest.mark.parametrize("old, new, want", [
    # the disarm only while the page is open
    (TICK_GATE, "if(isOpen&&BanState.Locked){deleteArmed=false;Close();return;}",
     "Tick: deleteArmed=false; runs under ['isOpen&&BanState.Locked'], want ['BanState.Locked']"),
    # no disarm
    ("if(BanState.Locked){deleteArmed=false;if(isOpen)", "if(BanState.Locked){if(isOpen)",
     "Tick: deleteArmed=false; runs under None, want ['BanState.Locked']"),
    # a return before the gate
    ("            SettingsDriveTick();\n", "            SettingsDriveTick();\n            if(!isOpen)return;\n",
     "Tick does not disarm the row and close the page first while locked"),
])
def test_control_the_disarm_moved_or_gone_fails(old, new, want):
    ui = _replace_once((PLUGIN / "NativeUI.cs").read_text(encoding="utf-8"), old, new)
    assert want in _disarm_problems(ui)


# ── a 409 of the delete gives the sentence in the status text ─────────────
# DoDelete reads the server's refusal while a ban lasts (a 409 "Banned: ...",
# BanRules.IsBannedSignInRefusal, whose cases the ban suite holds: signin) as
# the lock's own word, before the plain answer; the word is the lock's
# (BanState.Refusal answers "banned"); and the Settings confirm writes
# BanRules.DeletionLine() into the row's status text for that word, in the
# colour of that press's other failure, "Deletion failed: {0}" (the look of
# 2026-11-24, L4: it was drawn plain).

DELETE_SIG = "private static IEnumerator DoDelete(string url, Action<bool, string> callback)"
ANSWER_409 = _norm('if (!success && BanRules.IsBannedSignInRefusal("HTTP " + request.responseCode + ": " + '
                   '(request.downloadHandler?.text ?? ""), out why)) { callback(false, DeleteRefusedBanned); yield break; }')
STATUS_409 = _norm("else { if (txtDeleteStatus != null) UIFactory.SetTextRaw(txtDeleteStatus, "
                   "msg == ApiClient.DeleteRefusedBanned ?")
# The two lines of the press's failure, read right after STATUS_409: the
# refusal's sentence (wrapped in a colour, or plain) and the failure's line.
LINES_409 = re.compile(r'(?:"<color=(#[0-9A-Fa-f]{6})>"\+BanRules\.DeletionLine\(\)\+"</color>"|BanRules\.DeletionLine\(\)):'
                       r'I18n\.TrF\("<color=(#[0-9A-Fa-f]{6})>Deletion failed:\{0\}</color>",msg\)\);')


def _refusal_problems(srcs: dict) -> list:
    out = []
    body = _norm(code_of(srcs["ApiClient.cs"], DELETE_SIG))
    if body.count(ANSWER_409) != 1 or body.find(ANSWER_409) > body.find("callback(success,"):
        out.append("a 409 of the delete does not answer with the lock's word")
    if 'internal const string DeleteRefusedBanned="banned";' not in _norm(code_of(srcs["ApiClient.cs"])) \
            or not _norm(code_of(srcs["BanState.cs"], REFUSAL)).endswith('return"banned";}'):
        out.append("the server's 409 and the lock do not answer the same word")
    page = _norm(code_of(srcs["NativeUI.cs"], "private static GameObject BuildSettingsTab(Transform parent)"))
    cb = page.find("ApiClient.DeletePlayerData(id,(ok,msg)=>{")
    st = page.find(STATUS_409)
    lines = LINES_409.match(page, st + len(STATUS_409)) if st >= 0 else None
    if page.count(STATUS_409) != 1 or cb < 0 or st < cb or "if(ok){" not in page[cb:st] or lines is None:
        out.append("the status text does not say when deletion opens after a 409")
    elif lines.group(1) is None or lines.group(1).upper() != lines.group(2).upper():
        out.append("the refusal of a deletion is not drawn in the colour of its press's other failure")
    return out


def test_v5_a_409_of_the_delete_gives_the_sentence_in_the_status_text():
    assert _refusal_problems(_plugin_sources()) == []


@pytest.mark.parametrize("name, old, new, want", [
    ("ApiClient.cs", "{ callback(false, DeleteRefusedBanned); yield break; }", "{ callback(false, request.error); yield break; }",
     "a 409 of the delete does not answer with the lock's word"),
    ("ApiClient.cs", 'internal const string DeleteRefusedBanned = "banned";', 'internal const string DeleteRefusedBanned = "refused";',
     "the server's 409 and the lock do not answer the same word"),
    ("NativeUI.cs", '? "<color=#FF6666>" + BanRules.DeletionLine() + "</color>"', "? msg",
     "the status text does not say when deletion opens after a 409"),
    # L4: drawn plain (as the look saw it), in another colour, and the other
    # failure's colour moved alone: each is red on the colour's own line
    ("NativeUI.cs", '? "<color=#FF6666>" + BanRules.DeletionLine() + "</color>"', "? BanRules.DeletionLine()",
     "the refusal of a deletion is not drawn in the colour of its press's other failure"),
    ("NativeUI.cs", '"<color=#FF6666>" + BanRules.DeletionLine()', '"<color=#FFAA44>" + BanRules.DeletionLine()',
     "the refusal of a deletion is not drawn in the colour of its press's other failure"),
    ("NativeUI.cs", 'I18n.TrF("<color=#FF6666>Deletion failed: {0}</color>", msg)', 'I18n.TrF("<color=#FF4444>Deletion failed: {0}</color>", msg)',
     "the refusal of a deletion is not drawn in the colour of its press's other failure"),
])
def test_control_the_409_path_broken_fails(name, old, new, want):
    srcs = _plugin_sources()
    srcs[name] = _replace_once(srcs[name], old, new)
    assert want in _refusal_problems(srcs)

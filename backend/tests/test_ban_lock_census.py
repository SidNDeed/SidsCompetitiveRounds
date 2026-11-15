"""The ban lock's construction census (ask 2026-11-13, B6, client half).

While an account is banned the client sends nothing but a named list of
requests. The lock lives in ONE local check that every request path already
runs (ApiClient.LocalRefusal: consent first, then BanState.Refusal), in the
chat connect, and in the menu's one entry. This test holds the whole plugin to
that: it DERIVES every construction of a network request from the source
(UnityWebRequest and its Texture/Multimedia/AssetBundle factories,
`new UnityWebRequest(`, ClientWebSocket, WebClient, WebRequest.Create,
HttpClient, raw sockets), finds the method each one is built in, and
classifies it:

  gated   - the method runs the ban check before the construction
            (`LocalRefusal(`, or `if (BanState.Locked)` for the chat socket);
  allowed - the method is on ALLOWED below, each entry with its reason.

The hand lists GATED and ALLOWED must EQUAL what is derived (lesson 1035: a
hand list that is only checked one way drifts silently). A construction added
anywhere without the check and without an ALLOWED entry fails the census; the
controls at the bottom plant one and remove a gate to prove the census can
fail. Comments, string literals and inactive `#if` branches are blanked first
(_cs_structure.mask_code), so a construction in prose is not counted and the
census is taken for both builds (Release, and THUNDERSTORE).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from _cs_structure import code_of, mask_code

PLUGIN = Path(__file__).resolve().parents[2] / "plugin"

CONSTRUCTION = re.compile(
    r"(?:\bUnityWebRequest(?:Texture|Multimedia|AssetBundle)?\s*\.\s*"
    r"(?:Get|Post|Put|Delete|Head|GetTexture|GetAudioClip|GetAssetBundle)\w*\s*\("
    r"|\bnew\s+(?:UnityEngine\.Networking\.)?UnityWebRequest\s*\("
    r"|\bnew\s+(?:System\.Net\.WebSockets\.)?ClientWebSocket\s*\("
    r"|\bnew\s+(?:System\.Net\.)?WebClient\s*\("
    r"|\b(?:System\.Net\.)?(?:Http)?WebRequest\s*\.\s*Create(?:Http)?\s*\("
    r"|\bnew\s+(?:System\.Net\.Http\.)?HttpClient\s*\("
    r"|\bnew\s+(?:System\.Net\.Sockets\.)?(?:Socket|TcpClient|UdpClient)\s*\()"
)

GATE = re.compile(r"\bLocalRefusal\s*\(|\bif\s*\(\s*BanState\.Locked\s*\)")

# Every method that builds a request after the ban check.
GATED = {
    ("ApiClient.cs", "SeatEvidencePostRaw"),
    ("ApiClient.cs", "GetMotionAtlas"),
    ("ApiClient.cs", "GetBytes"),
    ("ApiClient.cs", "PostBytes"),
    ("ApiClient.cs", "GetRequest"),
    ("ApiClient.cs", "PostRequestRaw"),
    ("ApiClient.cs", "SendRequest"),
    ("ApiClient.cs", "PostRequestWithRetryAnswered"),
    ("ChatClient.cs", "RunLoop"),
}

# Every method that builds a request WITHOUT the ban check, and why it may.
# The note's section 2: the version and health probes, the release notes,
# Delete my data (BAN-R11), and transports that never reach this server.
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
    ("ApiClient.cs", "DoDelete"):
        "DELETE /api/v1/players/{id}/data: Delete my data keeps working while banned (BAN-R11)",
    ("CustomCosmetics.cs", "ArtDownloadWorker"):
        "GitHub: the community cosmetics archive, never this server",
    ("EmojiSprites.cs", "DownloadOnce"):
        "GitHub: the emoji atlas, never this server",
    ("MusicAssets.cs", "DownloadWithCap"):
        "GitHub: the music asset files, never this server",
    ("MusicEngine.cs", "EnsureClipLoading"):
        "file://: a local audio file already on disk",
    ("MusicStreamProbe.cs", "BeginOpen"):
        "file://: a local audio file already on disk",
    ("RegionPingSweep.cs", "StartPing"):
        "UDP to Photon's region servers: the region ping, never this server",
}

METHOD_HEADER = re.compile(
    r"^(?:\[[^\]]*\]\s*)*"
    r"(?:(?:public|private|internal|protected|static|async|override|virtual|sealed|extern|unsafe|partial)\s+)*"
    r"[\w\.<>\[\],\?\s]+?\s+(?P<name>\w+)\s*(?:<[^<>]*>)?\s*\([^{};]*\)\s*(?:where\s[^{;]*)?$",
    re.S,
)
NOT_A_NAME = {"if", "for", "foreach", "while", "switch", "using", "lock", "catch", "fixed",
              "return", "typeof", "nameof", "sizeof", "default", "checked", "unchecked", "when"}


def _methods(masked: str):
    """(open, close, name) for every brace block whose header is a method."""
    out = []
    stack = []
    for i, ch in enumerate(masked):
        if ch == "{":
            stack.append(i)
        elif ch == "}":
            if not stack:
                raise AssertionError("unbalanced braces at offset {}".format(i))
            o = stack.pop()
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
    if stack:
        raise AssertionError("unbalanced braces: {} unclosed".format(len(stack)))
    return out


_MASKED = {}


def _masked(src: str, defined: frozenset):
    """mask_code, once per (text, symbols): the controls change one file
    and re-read the rest."""
    key = (hash(src), len(src), defined)
    got = _MASKED.get(key)
    if got is None or got[0] != src:
        m = mask_code(src, defined)
        got = (src, m, _methods(m))
        _MASKED[key] = got
    return got[1], got[2]


def census(sources: dict, defined: frozenset = frozenset()):
    """{(file, method): 'gated'|'ungated'} for every construction, plus the
    count of constructions found. `sources` maps a file name to its text."""
    found = {}
    count = 0
    for name, src in sorted(sources.items()):
        masked, methods = _masked(src, defined)
        for m in CONSTRUCTION.finditer(masked):
            count += 1
            at = m.start()
            inner = [(o, c, n) for (o, c, n) in methods if o < at < c]
            if not inner:
                raise AssertionError("{}: a construction outside any method at offset {}".format(name, at))
            o, c, meth = max(inner, key=lambda t: t[0])
            gated = GATE.search(masked, o, at) is not None
            key = (name, meth)
            # A method with two constructions is gated only when both are.
            prev = found.get(key)
            state = "gated" if gated else "ungated"
            found[key] = "ungated" if prev == "ungated" else state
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


def _plugin_sources():
    return {p.name: p.read_text(encoding="utf-8") for p in sorted(PLUGIN.glob("*.cs"))}


def test_release_census_equals_the_hand_lists():
    found, count = census(_plugin_sources())
    assert count >= len(GATED) + len(ALLOWED), count
    assert problems(found) == []


def test_thunderstore_census_stays_within_the_hand_lists():
    # The Thunderstore build drops the downloaders; whatever it keeps is held
    # to the same lists, and the gated helpers are all still there.
    found, _ = census(_plugin_sources(), frozenset({"THUNDERSTORE"}))
    assert problems(found, exact=False) == []
    assert {k for k, v in found.items() if v == "gated"} == GATED


def test_every_allowed_entry_has_a_reason():
    for k, why in ALLOWED.items():
        assert why and len(why) > 20, k


def test_the_one_check_runs_consent_then_the_ban_lock():
    body = code_of(PLUGIN / "ApiClient.cs", "private static string LocalRefusal(string url)")
    assert body.count("ConsentBlocksRequest(url)") == 1
    assert body.count("BanState.Refusal(url)") == 1
    assert body.index("ConsentBlocksRequest(url)") < body.index("BanState.Refusal(url)")


def test_chat_connect_and_the_menu_entry_refuse_while_locked():
    chat = code_of(PLUGIN / "ChatClient.cs", "public static void Connect()")
    assert "if (BanState.Locked)" in chat
    assert chat.index("if (BanState.Locked)") < chat.index("running = true")
    menu = code_of(PLUGIN / "NativeUI.cs", "public static void Open()")
    assert "if(BanState.Locked)" in menu
    assert menu.index("if(BanState.Locked)") < menu.index("BuildPage(")


# ── controls: the census must be able to fail ──────────────────────────────

PLANT = """
        private static IEnumerator PlantedUngated(string url)
        {
            using (var r = UnityWebRequest.Get(url)) { yield return r.SendWebRequest(); }
        }
"""


def _with_planted(src: str) -> str:
    anchor = "        private static string LocalRefusal(string url)"
    assert src.count(anchor) == 1
    return src.replace(anchor, PLANT + anchor)


def test_control_a_planted_ungated_construction_fails():
    srcs = _plugin_sources()
    srcs["ApiClient.cs"] = _with_planted(srcs["ApiClient.cs"])
    found, _ = census(srcs)
    assert problems(found) == ["UNGATED, not on ALLOWED: ApiClient.cs.PlantedUngated"]


def test_control_a_planted_construction_in_a_new_file_fails():
    srcs = _plugin_sources()
    srcs["Planted.cs"] = ("namespace CompetitiveRounds { internal static class Planted {\n"
                          "    internal static void Go() { var s = new System.Net.WebSockets.ClientWebSocket(); }\n"
                          "} }\n")
    found, _ = census(srcs)
    assert problems(found) == ["UNGATED, not on ALLOWED: Planted.cs.Go"]


def test_control_a_removed_gate_fails():
    srcs = _plugin_sources()
    src = srcs["ApiClient.cs"]
    start = src.index("private static IEnumerator GetRequest(")
    end = src.index("UnityWebRequest.Get(url)", start)
    cut = src[start:end]
    assert cut.count("LocalRefusal(url)") == 1
    srcs["ApiClient.cs"] = src[:start] + cut.replace("LocalRefusal(url)", "ConsentOnly(url)") + src[end:]
    found, _ = census(srcs)
    assert "UNGATED, not on ALLOWED: ApiClient.cs.GetRequest" in problems(found)


def test_control_a_construction_in_a_comment_is_not_counted():
    srcs = {"Doc.cs": "namespace X { class Y { void Z() {\n"
                      "    // var r = UnityWebRequest.Get(url);\n"
                      "    string s = \"new ClientWebSocket()\";\n"
                      "} } }\n"}
    found, count = census(srcs)
    assert count == 0 and found == {}


def test_control_the_chat_gate_removed_fails():
    srcs = _plugin_sources()
    src = srcs["ChatClient.cs"]
    start = src.index("private static async Task RunLoop(")
    end = src.index("new ClientWebSocket()", start)
    cut = src[start:end]
    assert cut.count("if (BanState.Locked)") == 1
    srcs["ChatClient.cs"] = src[:start] + cut.replace("if (BanState.Locked)", "if (false)") + src[end:]
    found, _ = census(srcs)
    assert "UNGATED, not on ALLOWED: ChatClient.cs.RunLoop" in problems(found)

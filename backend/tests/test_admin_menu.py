"""Ask 15 (the admin menu reorganised) and ADMIN-UI-1 (one row of seven sub-tabs):
the claims over the plugin's C# sources, each pinned to the code term it names,
plus the i18n and harness obligations of the ask 15 design note's section 7. The
pages' own claims (reads, drawings, the contract's literals) are in
test_admin_ui_client.py.

Same family as _source_claims.py (ask 5). Every claim is a function
over the sources that raises AssertionError when the claim is false, and runs
three ways: against the tree (must pass), against an in-memory MUTATION of the
tree (must red) and against an in-memory negative CONTROL edit (must stay
green), so a claim that cannot fail, or that fails on any edit at all, is caught
here rather than trusted. Every scope is a brace-balanced span, never the whole
file, unless the claim is a census over a file.

What the layout RULE decides (a button's width from its translated label, how a
group packs into rows, pages, scope, colour slots) is executed, not read: the
client rules harness suite "adminmenu", pinned case by case in
test_client_rules_harness.py. This file pins that NativeUI DRAWS the rule's
answer and nothing else: every admin button's handler is main's (a digest of its
onClick argument, comments stripped, whitespace folded, pinned from the base
commit), widths and colours reach the buttons only through the rule, the scope
set is the table's, the labels are the design's, and the fenced tab-framework
lines are untouched.
"""
import ast
import hashlib
import io
import json
import os
import re
from pathlib import Path

import pytest

from _cs_structure import CsParseError, mask_code, strip_comments_only

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
PLUGIN = Path(REPO) / "plugin"

NU = "NativeUI.cs"
ADM = "NativeUI.Admin.cs"
RL = "AdminMenuRules.cs"
PR = "AdminPageRules.cs"
CAT = "I18nCatalogues.cs"
GEN = "I18nSourceKeys.g.cs"
# Files outside plugin/, keyed by their repo-relative path.
EXTRACT = "tools/i18n_extract.py"
SOURCE_JSON = "tools/i18n_source.json"
MAIN = "tools/client-rules-harness/Main.cs"
CSPROJ = "tools/client-rules-harness/client-rules-harness.csproj"
SELFTEST = "tools/client-rules-harness/AdminMenuRulesSelfTest.cs"
EXTRA = (EXTRACT, SOURCE_JSON, MAIN, CSPROJ, SELFTEST)

_CACHE = {}


def _tree():
    if not _CACHE:
        for p in sorted(PLUGIN.glob("*.cs")):
            with io.open(str(p), encoding="utf-8") as fh:
                _CACHE[p.name] = fh.read()
        for rel in EXTRA:
            with io.open(os.path.join(REPO, rel), encoding="utf-8") as fh:
                _CACHE[rel] = fh.read()
    return dict(_CACHE)


# -- span helpers ---------------------------------------------------------

_MASK = {}
_STRIP = {}


def _memo(cache, fn, text):
    """Memoise only the tree's own file texts (identity, not equality):
    mutated copies and spans are computed fresh and never retained."""
    if not any(text is t for t in _CACHE.values()):
        return fn(text)
    k = id(text)
    if k not in cache:
        cache[k] = fn(text)
    return cache[k]


def _masked(text):
    return _memo(_MASK, mask_code, text)


def _one(text, sig, base=0, raw=False):
    """The single brace-balanced block after `sig`, over the masked text. With
    `raw` the signature is sought in the raw text (for one whose identity is a
    string literal, which the mask blanks); the braces are balanced masked."""
    masked = _masked(text)
    hay = text if raw else masked
    spans, search = [], 0
    while True:
        start = hay.find(sig, search)
        if start == -1:
            break
        ob = masked.find("{", start + len(sig))
        if ob == -1:
            raise CsParseError("no block opens after %r" % sig)
        depth, end = 0, None
        for i in range(ob, len(masked)):
            if masked[i] == "{":
                depth += 1
            elif masked[i] == "}":
                depth -= 1
                if depth == 0:
                    end = i + 1
                    break
        if end is None:
            raise CsParseError("unbalanced braces after %r" % sig)
        spans.append((ob, end))
        search = end
    assert len(spans) == 1, "%d blocks match %r" % (len(spans), sig)
    a, b = spans[0]
    return base + a, base + b


def _span(text, sig, within=None, raw=False):
    if within is None:
        return _one(text, sig, raw=raw)
    a, b = _one(text, within)
    return _one(text[a:b], sig, base=a, raw=raw)


def _raw(text, sig, within=None):
    a, b = _span(text, sig, within)
    return text[a:b]


def _body(text, sig, within=None):
    return _code(_raw(text, sig, within))


def _code(text):
    return _memo(_STRIP, strip_comments_only, text)


def _fold(text):
    return re.sub(r"\s+", " ", text).strip()


def _digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _call_args(text, open_idx):
    """The top-level arguments of the call whose '(' is at open_idx, raw text
    kept; strings, chars and comments are opaque, brackets track depth."""
    assert text[open_idx] == "(", text[open_idx:open_idx + 20]
    i, depth, args, cur, n = open_idx + 1, 1, [], [], len(text)
    while i < n:
        c = text[i]
        if c == '"':
            j = i + 1
            while j < n and text[j] != '"':
                if text[j] == "\\":
                    j += 1
                j += 1
            cur.append(text[i:j + 1])
            i = j + 1
            continue
        if c == "'":
            j = i + 1
            if j < n and text[j] == "\\":
                j += 1
            j += 1
            cur.append(text[i:j + 1])
            i = j + 1
            continue
        if text.startswith("//", i):
            j = text.find("\n", i)
            j = n if j == -1 else j
            cur.append(text[i:j])
            i = j
            continue
        if text.startswith("/*", i):
            j = text.find("*/", i) + 2
            cur.append(text[i:j])
            i = j
            continue
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth == 0:
                args.append("".join(cur))
                return args
        if c == "," and depth == 1:
            args.append("".join(cur))
            cur = []
            i += 1
            continue
        cur.append(c)
        i += 1
    raise CsParseError("unterminated call at %d" % open_idx)


def _calls(text, name):
    """Every call `name(...)` in `text` (raw), as argument lists."""
    out, search = [], 0
    while True:
        at = text.find(name + "(", search)
        if at == -1:
            return out
        out.append(_call_args(text, at + len(name)))
        search = at + len(name)


def _button_handler(text, go):
    """The onClick argument of the one button `go`: a CreateButton call (7th
    argument) or an AdminLauncher call (3rd), comments stripped, whitespace
    folded. Exactly one site may draw a given button."""
    create = 'UIFactory.CreateButton(%s"%s"' % ("$" if "{idx}" in go else "", go)
    launch = 'AdminLauncher(slots, "%s",' % go
    sites = text.count(create) + text.count(launch)
    assert sites == 1, "button %s has %d sites" % (go, sites)
    if text.count(create):
        args = _call_args(text, text.index(create) + len("UIFactory.CreateButton"))
        arg = args[6]
    else:
        args = _call_args(text, text.index(launch) + len("AdminLauncher"))
        arg = args[2]
    return _fold(strip_comments_only(arg))


# -- edit helpers (mutations and controls) ---------------------------------

def _replace(src, fname, old, new):
    s = dict(src)
    t = s[fname]
    assert t.count(old) == 1, "edit anchor %r occurs %d times in %s" % (old, t.count(old), fname)
    s[fname] = t.replace(old, new, 1)
    assert s[fname] != t
    return s


def _replace_within(src, fname, sig, old, new, within=None):
    """`_replace`, but the anchor is sought only inside the block after `sig`."""
    s = dict(src)
    t = s[fname]
    a, b = _span(t, sig, within)
    block = t[a:b]
    assert block.count(old) == 1, "edit anchor %r occurs %d times inside %r in %s" % (old, block.count(old), sig, fname)
    s[fname] = t[:a] + block.replace(old, new, 1) + t[b:]
    assert s[fname] != t
    return s


def _resub(src, fname, pattern, repl):
    """A regex edit that must hit exactly once."""
    s = dict(src)
    t = s[fname]
    new, n = re.subn(pattern, repl, t)
    assert n == 1, "pattern %r hit %d times in %s" % (pattern, n, fname)
    assert new != t
    s[fname] = new
    return s


def _insert_after_open(src, fname, sig, text, within=None, raw=False):
    """Insert `text` right after the opening brace of the block after `sig`."""
    s = dict(src)
    t = s[fname]
    a, _ = _span(t, sig, within, raw=raw)
    s[fname] = t[:a + 1] + "\n" + text + "\n" + t[a + 1:]
    return s


def _check(claim, mutation, control):
    """The three-way run. A parse failure never counts as the mutation's red."""
    src = _tree()
    claim(src)
    m = mutation(src)
    assert m != src, "the mutation changed nothing"
    try:
        claim(m)
    except CsParseError as e:
        raise AssertionError("the mutation broke parsing instead of the claim: %s" % e)
    except AssertionError:
        pass
    else:
        raise AssertionError("the mutation STAYED GREEN")
    c = control(src)
    assert c != src, "the control changed nothing"
    claim(c)


def _control_comment(fname, sig, within=None, indent="            "):
    return lambda s: _insert_after_open(s, fname, sig, indent + "// control", within)


# -- the spans the claims scope on -----------------------------------------

BUILD = "private static GameObject BuildAdminTab(Transform parent)"
APPLY = "private static bool ApplyAdminPanelScope()"   # F6 (CLIENT-FOLD-4-FIX1): true when it built a page
PAINT = "private static void PaintAdminPageBar(int page)"
BUILD_PAGE = "private static GameObject BuildAdminPage(AdminMenuRules.Page page, bool full)"
P_PLAYERS = "private static void BuildAdminPlayers(Transform body)"
P_CHAT = "private static void BuildAdminChat(Transform body, bool full)"
P_CHATB = "private static void BuildAdminChatButtons(Transform body, bool full)"
P_REVIEWS = "private static void BuildAdminReviews(Transform body)"
P_LOG = "private static void BuildAdminLog(Transform body)"
P_SERVER = "private static void BuildAdminServer(Transform body)"
P_TRANSL = "private static void BuildAdminTranslators(Dictionary<string, Transform> slots)"
MUTE_ROW = "private static AdminMuteRow NewAdminMuteRow(int i)"
ALERT_ROW = "private static AdminAlertRow NewAdminAlertRow(int i)"
ADMIN_CAPTION = "private static object AdminCaption(string name, Transform parent, float pt)"
BANNED = "private static GameObject BuildBannedTab(Transform parent)"
REFRESH_BANNED = "private static void RefreshBannedTab()"
Q_ROW = "private static GameObject BuildAdminQuarantineRow(Transform parent, int idx)"
Q_FILL = "private static void FillAdminQuarantineRow(GameObject row, ApiClient.QuarantineReportEntry e)"
F_ROW = "private static GameObject BuildAdminFlagRow(Transform parent, int idx)"
B_ROW = "private static GameObject BuildAdminBanRow(Transform parent, int idx)"
S_ROW = "private static GameObject BuildAdminSeriesRow(Transform parent, int idx)"
S_FILL = "private static void FillAdminSeriesRow(GameObject row, ApiClient.AdminSeriesEntry e)"
TONE = "private static Color AdminToneColour(AdminMenuRules.Tone tone)"
VCOL = "private static Color AdminVerdictColour(string label, bool enabled)"
LSIZE = "private static Vector2 AdminLauncherSize(string label)"
GROUPROWS = ("private static Dictionary<string, Transform> AdminButtonRows(Transform parent, AdminMenuRules.Page page, "
             "bool full)")
LAUNCHER = ("private static GameObject AdminLauncher(Dictionary<string, Transform> slots, string id, "
            "UnityEngine.Events.UnityAction onClick)")
# Every span that draws an admin button, with its file.
ADM_SPANS = (BUILD, LAUNCHER, P_PLAYERS, P_CHAT, P_CHATB, P_REVIEWS, P_LOG, P_SERVER, P_TRANSL, MUTE_ROW, ALERT_ROW)
NU_SPANS = (BANNED, Q_ROW, F_ROW, B_ROW, S_ROW)
BUTTON_SPANS = tuple((ADM, x) for x in ADM_SPANS) + tuple((NU, x) for x in NU_SPANS)
# The builder of each page that has launcher buttons (the Server page's calls
# the translators' builder last).
PAGE_BUILDERS = {"Players": P_PLAYERS, "Chat": P_CHATB, "Reviews": P_REVIEWS, "Server": (P_SERVER, P_TRANSL)}
RULES = "internal static partial class AdminMenuRules"
LAUNCHERS_TABLE = "internal static readonly Launcher[] Launchers = new[]"
VERDICTS_TABLE = "internal static readonly Verdict[] Verdicts = new[]"
HEADER_TABLE = "internal static readonly string[] HeaderLaunchers ="
PAGES_TABLE = "internal static readonly string[] PageLabels ="
TONE_FOR = "internal static Tone ToneFor(Kind kind, bool enabled)"
CLAMP = "internal static Page ClampPage(int page, bool isAdmin)"
DECL = "private static readonly Dictionary<string, string> %s = new Dictionary<string, string>"
LOCALES = ("ES", "RU", "UK", "SV")
_STR = re.compile(r'"((?:[^"\\]|\\.)*)"')
_LAUNCHER = re.compile(r'new Launcher\(\s*"([^"]+)",\s*"([^"]+)",\s*Group\.(\w+),\s*(true|false),\s*Page\.(\w+)'
                       r'(?:,\s*Form\.(\w+))?(?:,\s*destructive:\s*(true))?\s*\)')
_VERDICT = re.compile(r'new Verdict\(\s*"([^"]+)",\s*Kind\.(\w+)\s*\)')

# The onClick argument of every admin button at the base commit (57062e8e),
# comments stripped and whitespace folded: (length, sha256[:16]). A lane that
# changes what a click does changes a digest; one that only moves, resizes,
# recolours or relabels the button does not. A rebase onto a main that itself
# changed one of these handlers re-pins the row after reading the change.
# ADMIN-UI-1 took five of them away with their buttons: the header's Refresh
# (the bottom bar's does it), Admin Roster, End Alert, Action Log and Full Log,
# whose work the Server page's lists and the Log page do (_h3). Turn 2 (F4) re-pinned three
# after reading the change: AArtG, AArtR and ATrR read their words through the catalogue
# (I18n.Tr and I18n.TrF); what each click does is unchanged. CLIENT-FOLD-4-FIX2 re-pinned three
# after reading the change: AArtR and ATrR take M4's surface ticket before their read and
# their answer opens its picker only while it is due; ATrG's grant refetch is H2's follow-up
# (ApiClient.FollowUp). What each click asks and opens is unchanged. CLIENT-FOLD-7-FIX1 (P2-F1)
# re-pinned five after reading the change: AArtG, AArtR, ATrG, ATrR and AAlertNew hand their answer
# to TicketedArtist(title, words), which names the result only while the page ticket taken at the
# send is due. What each click asks and opens is unchanged.
BASE_HANDLERS = {
    "ABan": (25, "62dc01d8587143cb"),
    "AGrant": (44, "8cbd42c130000f13"),
    "ARev": (29, "b18258cce4b7bef6"),
    "ABugRpt": (46, "07ea5ed76e56e34a"),
    "AArtG": (323, "4b81a0801e430dbf"),
    "AArtR": (811, "ce958ce5efe787f7"),
    "ACosR": (40, "d9bfa1181201f900"),
    "ATrG": (639, "32ef9075865ed8c2"),
    "ATrR": (1302, "b02cea95e6b48a54"),
    "ACosQ": (46, "e7139e9cf2e1f734"),
    "AAlertNew": (741, "fad9a2f51fbe4ccc"),
    "AMutes": (26, "916bfabbecf60a54"),
    "AMuteNew": (25, "1fd44952888f0741"),
    "AChatDel": (28, "2327a0e1bada0a6c"),
    "AMuteMsg": (37, "5d3683b687d9de7d"),
    "ALockdown": (29, "6468f4e0b6ba7f87"),
    "ABSearch": (19, "2cda00e7badf1efd"),
    "AQA{idx}": (40, "e869e6f5b56821a0"),
    "AQD{idx}": (41, "bd4754a50f246aee"),
    "AFDT{idx}": (9, "d7c45694086281b3"),
    "ABU{idx}": (9, "d7c45694086281b3"),
    "ASB1{idx}": (9, "d7c45694086281b3"),
    "ASB2{idx}": (9, "d7c45694086281b3"),
    "ASB3{idx}": (9, "d7c45694086281b3"),
}

# The tab-framework lines the grant fences (TAB_NAMES, NUM_TABS, TAB_BANNED,
# GROUP_LABELS, GROUP_MEMBERS, GROUP_ADMIN, TabVisible), pinned as the digest of
# the one code line holding each marker, comments stripped, whitespace folded.
# ADMIN-UI-1 (A1) re-pinned two on purpose: GROUP_MEMBERS' Admin group is the one
# tab of seven sub-tabs, and TabVisible lost the Banned tab's clause.
FENCED = {
    'string[] TAB_NAMES=>': '0d57a3b986837465',
    'const int NUM_TABS=': '26e559320103d318',
    'const int TAB_BANNED=': '9d77bc9fe2307dae',
    'string[] GROUP_LABELS=>': '07bc0f3ac9424fce',
    'int[][] GROUP_MEMBERS=': 'a0dc9640844d51e0',
    'const int GROUP_ADMIN=': 'a41420622d165a19',
    'static bool TabVisible(': 'ecef1d8b6e2be78f',
}

NEW_KEYS = ("Chat", "Server", "Unmute Player...", "Admin Roster...",
            "Find and Unban...", "Banned Players", "Win T1", "Win T2",
            "Void Series", "Reverse", "Overview", "Reviews", "Log", "Bans", "Unmute", "Find Player...")
OLD_LABELS = ("Chat Mutes...", "Admins...", "Search...", "Full log...", "Banned Users")
MODERATOR_IDS = ("AMuteNew", "AMuteMsg", "AMutes", "AChatDel")
VERDICT_KINDS = {"Accept": "Positive", "Discard": "Negative", "Details": "Launcher", "Unban": "Positive",
                 "Win T1": "Positive", "Win T2": "Positive", "Void Series": "Negative", "Reverse": "Negative",
                 "Unmute": "Positive", "End alert": "Negative"}


# -- the table, as the rules file states it ----------------------------------

def _launchers(src):
    rows = _LAUNCHER.findall(_body(src[RL], LAUNCHERS_TABLE))
    assert rows, "no launcher rows parsed"
    return rows  # (id, label, group, moderatorVisible, page, form or "", "true" when destructive)


def _verdicts(src):
    rows = _VERDICT.findall(_body(src[RL], VERDICTS_TABLE))
    assert rows, "no verdict rows parsed"
    return rows


def _strings(src, sig):
    return _STR.findall(_body(src[RL], sig))


def _table_labels(src):
    labels = [r[1] for r in _launchers(src)] + [r[0] for r in _verdicts(src)]
    for sig in (HEADER_TABLE, PAGES_TABLE):
        labels += _strings(src, sig)
    assert len(labels) == 19 + 10 + 6 + 7, labels
    return labels


def _launcher_sites(src, sig):
    """The ids of the AdminLauncher calls of one page's builder, in source order."""
    return [a[1].strip().strip('"') for s in (sig if isinstance(sig, tuple) else (sig,))
            for a in _calls(_body(src[ADM], s), "AdminLauncher")]


# -- H1 every button keeps main's handler -------------------------------------

def _h1(src):
    nu = src[NU] + src[ADM]
    bad = []
    for go, (n, d) in BASE_HANDLERS.items():
        h = _button_handler(nu, go)
        if _digest(h) != d:
            bad.append((go, len(h), _digest(h), h[:60]))
    assert not bad, "handlers that differ from main's: %r" % bad


def test_h1_every_admin_button_keeps_the_handler_main_gave_it():
    _check(_h1,
           lambda s: _replace_within(s, ADM, P_PLAYERS, "StartAdminBanFlow()", "StartAdminBanFlow(true)"),
           lambda s: _replace_within(s, ADM, P_PLAYERS, 'AdminLauncher(slots, "ABan", () =>',
                                     'AdminLauncher(slots, "ABan", () => /* control */'))


# -- H2 the launchers are drawn in the table's order, each exactly once --------

def _h2(src):
    rows = _launchers(src)
    for page, sig in PAGE_BUILDERS.items():
        table = [r[0] for r in rows if r[4] == page and (r[5] in ("", "Button") or r[3] == "true")]
        sites = _launcher_sites(src, sig)
        assert sites == table, "the %s page's AdminLauncher sites %r are not the table's order %r" % (page, sites, table)


def test_h2_launchers_are_created_in_the_tables_order():
    def swap(s):
        s = _replace(s, RL, 'new Launcher("AMuteMsg",', 'new Launcher("SWAP",')
        s = _replace(s, RL, 'new Launcher("AMuteNew",', 'new Launcher("AMuteMsg",')
        return _replace(s, RL, 'new Launcher("SWAP",', 'new Launcher("AMuteNew",')
    _check(_h2, swap, _control_comment(ADM, P_CHATB))


# What does the work of a launcher that is no button of an admin's page: a list's
# row, or the page itself. (file, the span, the code that does it). The base's
# header Refresh and the Action Log's Full Log were buttons with no row of the table
# (BASE_ONLY): each is pinned by the call site of what does its work now. The bottom
# bar's Refresh asks the open page's reads on this tab (RefreshAdminData, whose body
# _c4 of test_admin_ui_client.py holds), and the Log page's Older reads the next page
# of the whole log by its `next` key.
STANDS_IN = {
    "AMutes": (ADM, "private static void FillAdminMuteRow(AdminMuteRow r, string key)",
               "WireButton(r.Unmute, key, () => ConfirmChatUnmute(key));"),
    "AAlertEnd": (ADM, "private static void FillAdminAlertRow(AdminAlertRow r, ApiClient.AlertEntry a)",
                  "WireButton(r.End, id, () => ConfirmAdminAlertEnd(id, shown));"),
    "AAdmins": (ADM, "private static void FillAdminServer()",
                "WireButton(adminRosterRows[i], steamId, () => ShowAdminRosterEntry(steamId));"),
    "AActions": (ADM, "private static void AskAdminLog()", "ApiClient.FetchModlog(sid, q, (ok, code, body) =>"),
    "ARefresh": (NU, "private static void RefreshData(bool press=false)", "if(currentTab==6)RefreshAdminData(press);"),
    "AALFull": (ADM, P_LOG, '"ALogOld", head.transform, "Older", 13f, C_WHITE, tone, () => PageAdminLog(true)'),
}
BASE_ONLY = ("ARefresh", "AALFull")
ALERT_END ="private static void ConfirmAdminAlertEnd(int id, string shown)"


def _h3(src):
    rows = _launchers(src)
    table = [r[0] for r in rows]
    assert len(set(table)) == len(table) == 19, table
    sites = [x for sig in PAGE_BUILDERS.values() for x in _launcher_sites(src, sig)]
    assert len(set(sites)) == len(sites), sites
    buttons = [r[0] for r in rows if r[5] in ("", "Button")]
    assert sorted(sites) == sorted(buttons + ["AMutes"]), "sites %r vs table %r" % (sorted(sites), sorted(buttons))
    nu = src[NU] + src[ADM]
    strays = [i for i in table if ('UIFactory.CreateButton("%s"' % i) in nu]
    assert not strays, "table launchers still drawn by a hand-placed CreateButton: %r" % strays
    for i in sites:
        assert nu.count('AdminLauncher(slots, "%s",' % i) == 1, i
    others = [r[0] for r in rows if r[5] not in ("", "Button")]
    assert not set(BASE_ONLY) & set(table) and not set(BASE_ONLY) & set(BASE_HANDLERS), BASE_ONLY
    assert sorted(others + list(BASE_ONLY)) == sorted(STANDS_IN), others
    assert not [i for i in BASE_ONLY if ('"%s"' % i) in nu], "a button of the base that has no row is drawn again"
    for i, (fname, sig, code) in STANDS_IN.items():
        assert code in _body(src[fname], sig), (i, code)
    end = _body(src[ADM], ALERT_END)
    # CLIENT-FOLD-7-FIX1 (P2-F1): the end's answer goes through TicketedArtist, which names the result only
    # while the page ticket taken at the send is due; the confirm and the request are as before
    assert "CompetitiveUI.OpenConfirm(" in end and \
        '() => ApiClient.AdminRevokeAlert(id, TicketedArtist(I18n.Tr("End alert"), (ok, resp) =>' in end


def test_h3_every_table_launcher_has_one_site_and_no_hand_placed_twin():
    _check(_h3,
           lambda s: _replace_within(s, ADM, P_REVIEWS, 'AdminLauncher(slots, "ACosQ",', 'AdminLauncherX(slots, "ACosQ",'),
           _control_comment(ADM, P_REVIEWS))


def test_h3_a_list_row_without_its_act_reds():
    _check(_h3,
           lambda s: _replace_within(s, ADM, STANDS_IN["AMutes"][1], "ConfirmChatUnmute(key)", "OpenChatMutePicker()"),
           _control_comment(ADM, STANDS_IN["AMutes"][1]))


def test_h3_a_base_button_without_its_stand_in_reds():
    _check(_h3,
           lambda s: _replace_within(s, ADM, P_LOG, "() => PageAdminLog(true)", "() => PageAdminLog(false)"),
           _control_comment(ADM, P_LOG))


# -- H4 colour reaches a button only through the rule -------------------------

_BG_OK = re.compile(r"^(tone|AdminToneColour\(.*\)|AdminVerdictColour\(.*\))$")


def _h4(src):
    nu, adm = src[NU], src[ADM]
    for fname, sig in BUTTON_SPANS:
        raw = _raw(src[fname], sig)
        for args in _calls(raw, "UIFactory.CreateButton"):
            assert len(args) == 8, (sig, args[0])
            bg = _fold(strip_comments_only(args[5]))
            assert _BG_OK.match(bg), "button %s in %s takes colour %r, not the rule's" % (args[0].strip(), sig[:40], bg)
            assert bg != "tone" or sig == P_LOG, sig[:40]
    assert "var tone = AdminToneColour(AdminMenuRules.Tone.Launcher);" in _body(adm, P_LOG)
    for fname, sig in ((ADM, PAINT), (NU, Q_FILL)):
        for args in _calls(_raw(src[fname], sig), "UIFactory.SetImageColor"):
            c = _fold(strip_comments_only(args[1]))
            assert c.startswith(("AdminToneColour(", "AdminVerdictColour(")), (sig[:40], c)
    fill = _body(nu, S_FILL)
    # Client fold 2: setBtn takes six arguments since the settings-row lane (ask item 10) added the operation key.
    shown = [a for a in _calls(fill, "setBtn") if len(a) == 6 and a[1].strip() == "true"]
    assert len(shown) == 4, "series verdicts shown: %d" % len(shown)
    for a in shown:
        assert _fold(a[3]).startswith("AdminVerdictColour("), a[3]
    chat = _body(adm, P_CHAT)
    assert chat.count("new Color(") == 1 and "new Color(1f, 0.7f, 0.3f)" in chat, \
        "the Chat page draws a colour literal beyond the moderator's title"
    for sig in ADM_SPANS + (TONE, VCOL, LSIZE, PAINT, GROUPROWS):
        assert sig == P_CHAT or "new Color(" not in _body(adm, sig), sig[:50]
    for sig in (BANNED, REFRESH_BANNED):
        assert "new Color(" not in _body(nu, sig), sig[:50]


def test_h4_every_admin_button_colour_comes_through_the_rule():
    _check(_h4,
           lambda s: _replace_within(s, NU, B_ROW, 'AdminVerdictColour("Unban", true)', "new Color(0.2f, 0.45f, 0.2f, 0.9f)"),
           _control_comment(NU, B_ROW))


# -- H5 widths reach a button only through the rule, from translated labels ---

_SIZE_OK = re.compile(r"^sizeDelta: (AdminLauncherSize\(|new Vector2\((verdictW|w, 24\)|AdminMenuRules\.))")
# The Log's three filter buttons show a name or a kind, so they have a place of
# their own and their words are fitted to it: (the button, its width, its text's).
LOG_FITTED = {"ALogP": ("adminLogBtnPlayer", 230, 222), "ALogK": ("adminLogBtnKind", 270, 262), "ALogA": ("adminLogBtnActor", 230, 222)}
LOG_BUTTON = "private static void AdminLogButton(GameObject btn, string words, float width)"
LOG_FILL = "private static void FillAdminLog()"


def _h5(src):
    for fname, sig in BUTTON_SPANS:
        for args in _calls(_raw(src[fname], sig), "UIFactory.CreateButton"):
            size = _fold(strip_comments_only(args[7]))
            name = args[0].strip().strip('"')
            if name in LOG_FITTED:
                assert size == "sizeDelta: new Vector2(%d, 26)" % LOG_FITTED[name][1], size
                continue
            assert _SIZE_OK.match(size), "button %s in %s is sized %r, not by the rule" % (args[0].strip(), sig[:40], size)
    adm = src[ADM]
    assert "new Vector2(AdminMenuRules.LauncherWidth(I18n.Tr(label)), 26)" in _body(adm, LSIZE)
    assert "UIFactory.SetTextRaw(t, UIFactory.FitToWidth(t, words, width));" in _body(adm, LOG_BUTTON)
    fill = _fold(_body(adm, LOG_FILL))
    for var, _, width in LOG_FITTED.values():
        assert re.search(r"AdminLogButton\(%s, [^;]*, %df\);" % (var, width), fill), var


def test_h5_every_admin_button_width_comes_through_the_rule():
    _check(_h5,
           lambda s: _replace_within(s, ADM, P_LOG, 'sizeDelta: AdminLauncherSize("Newer")', "sizeDelta: new Vector2(90, 26)"),
           _control_comment(ADM, P_LOG))


def _h5b(src):
    rows = _body(src[ADM], GROUPROWS)
    assert "widths[i] = AdminMenuRules.LauncherWidth(I18n.Tr(ls[i].Label));" in rows
    assert "AdminMenuRules.PackRows(widths, AdminMenuRules.RowSpacing, AdminMenuRules.ContentWidth)" in rows
    region = "".join(_body(src[f], sig) for f, sig in BUTTON_SPANS + ((ADM, LSIZE),))
    # Client fold fix 1 (M6): each call's whole argument, read by balanced parentheses (a literal's
    # own parentheses and quotes do not end it), and the sites pinned both ways: a site added,
    # removed or measured on anything but its translated label reds here.
    shared = _whole_args_of(region, "SharedVerdictWidth")
    for inner in shared:
        assert re.fullmatch(r'new\[\] \{ I18n\.Tr\("[^"]+"\)(, I18n\.Tr\("[^"]+"\))* \}', inner), inner
    assert len(shared) == H5B_SHARED_SITES, shared
    verdict = _whole_args_of(region, "VerdictWidth")
    for inner in verdict:
        assert re.fullmatch(r'I18n\.Tr\("[^"]+"\)', inner), "VerdictWidth(%s) measures no translated label" % inner
    assert sorted(verdict) == sorted(H5B_VERDICT_SITES), verdict
    launcher = _whole_args_of(region, "LauncherWidth")
    for inner in launcher:
        assert re.fullmatch(r"I18n\.Tr\([^()]+\)|AdminPageRules\.SpanWord\(i\)", inner), "LauncherWidth(%s) measures no translated label" % inner
    # In the region's order: the Log page's span words (BuildAdminLog), then AdminLauncherSize.
    assert launcher == list(H5B_LAUNCHER_SITES), launcher
    span = _body(src[PR], "internal static string SpanWord(int i)")
    hours = re.search(r"internal static readonly int\[\] SpanHours = \{([^}]*)\};", src[PR])
    assert hours and len(hours.group(1).split(",")) == 4, "SpanHours holds four spans"
    # One translated word per span, none bare.
    assert span.count("I18n.Tr(") == 4 and not re.search(r'return "', span), span


# the flag row's Accept/Discard, the series row's four verdicts, and the ban
# row's Copy with the word it answers (Copied)
H5B_SHARED_SITES = 3
# the flag row's Details and the ban row's Details, Time left, Links and Unban
# (BAN-CLIENT-1), a mute's Unmute and an alert's End alert (ADMIN-UI-1):
# compared sorted, so each label's count is held and their order is not
H5B_VERDICT_SITES = ('I18n.Tr("Details")', 'I18n.Tr("Details")', 'I18n.Tr("Time left")', 'I18n.Tr("Links")', 'I18n.Tr("Unban")',
                     'I18n.Tr("Unmute")', 'I18n.Tr("End alert")')
H5B_LAUNCHER_SITES = ("AdminPageRules.SpanWord(i)", "I18n.Tr(label)")


def _whole_args_of(text, name):
    """The whole argument of every call of `name` (not of a longer name ending in it), read to its
    balanced closing parenthesis; a string literal's characters never open or close one. Its own name:
    a second module-level `_call_args` would take the place of the one above for every caller."""
    out = []
    for m in re.finditer(r"(?<![\w])" + name + r"\(", text):
        i, depth, quote = m.end(), 1, None
        while i < len(text):
            c = text[i]
            if quote:
                if c == "\\":
                    i += 1
                elif c == quote:
                    quote = None
            elif c in "\"'":
                quote = c
            elif c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
                if depth == 0:
                    break
            i += 1
        assert depth == 0, "unbalanced call of %s at %d" % (name, m.start())
        out.append(text[m.end():i])
    return out


def test_h5b_every_width_is_measured_on_the_translated_label():
    _check(_h5b,
           lambda s: _replace_within(s, ADM, GROUPROWS, "LauncherWidth(I18n.Tr(ls[i].Label))", "LauncherWidth(ls[i].Label)"),
           _control_comment(ADM, GROUPROWS))


def test_h5b_a_verdict_width_measured_on_a_literal_reds():
    _check(_h5b,
           lambda s: _replace(s, NU, 'AdminMenuRules.VerdictWidth(I18n.Tr("Unban"))', 'AdminMenuRules.VerdictWidth("Unban")'),
           _control_comment(ADM, GROUPROWS))


def test_h5b_a_verdict_width_site_added_reds():
    _check(_h5b,
           lambda s: _replace(s, NU, 'sizeDelta: new Vector2(AdminMenuRules.VerdictWidth(I18n.Tr("Details")), 26)',
                              'sizeDelta: new Vector2(AdminMenuRules.VerdictWidth(I18n.Tr("Details")) '
                              '+ AdminMenuRules.VerdictWidth(I18n.Tr("Details")), 26)'),
           _control_comment(ADM, GROUPROWS))


# -- H6 the scope set is the table's --------------------------------------------

def _h6(src):
    adm = src[ADM]
    chat = _fold(_body(adm, P_CHAT))
    assert re.search(r"if \(!full\) \{ UIFactory\.CreateText\(\"AT\", body, [^;]*; BuildAdminChatButtons\(body, false\); return; \}", chat), chat[:200]
    buttons = _fold(_body(adm, P_CHATB))
    assert 'if (!full) AdminLauncher(slots, "AMutes", () =>' in buttons
    assert 'if (full) AdminLauncher(slots, "ALockdown", () =>' in buttons
    assert "return Visible(l, isAdmin) && (l.Form == Form.Button || !isAdmin);" in _body(src[RL], "internal static bool HasButton(Launcher l, bool isAdmin)")
    assert "return isAdmin || l.ModeratorVisible;" in _body(src[RL], "internal static bool Visible(Launcher l, bool isAdmin)")
    assert "return isAdmin || p == Page.Chat;" in _body(src[RL], "internal static bool PageVisible(Page p, bool isAdmin)")
    rows = _launchers(src)
    visible = [r[0] for r in rows if r[3] == "true"]
    assert visible == list(MODERATOR_IDS), visible
    assert all(r[2] == "Chat" and r[4] == "Chat" for r in rows if r[3] == "true")
    assert [r[0] for r in rows if r[2] == "Chat" and r[3] == "false"] == ["ALockdown"]


def test_h6_a_moderator_sees_the_tables_four_chat_buttons_and_nothing_else():
    _check(_h6,
           lambda s: _resub(s, RL, r'("ALockdown",\s*"Chat Lockdown\.\.\.",\s*Group\.Chat,\s*)false', r"\1true"),
           _control_comment(RL, RULES, indent="        "))


# -- H7 the page a role may stand on ---------------------------------------------

def _h7(src):
    apply = _body(src[ADM], APPLY)
    assert "bool full = ApiClient.IsAdmin;" in apply
    assert "if (adminBuiltFull != full) { ClearAdminPages(); adminBuiltFull = full; }" in apply
    assert "int page = (int)AdminMenuRules.ClampPage(adminPage, full);" in apply
    assert "adminPages[page] = BuildAdminPage((AdminMenuRules.Page)page, full);" in apply
    assert "if (adminPageBar != null) adminPageBar.SetActive(AdminMenuRules.PageBarShown(full));" in apply
    clamp = _body(src[RL], CLAMP)
    assert "if (!isAdmin) return Page.Chat;" in clamp
    assert "return page >= 0 && page < PageCount ? (Page)page : Page.Overview;" in clamp


def test_h7_apply_scope_clamps_the_page_to_the_role():
    _check(_h7,
           lambda s: _replace_within(s, ADM, APPLY, "(int)AdminMenuRules.ClampPage(adminPage, full)", "adminPage"),
           _control_comment(ADM, APPLY))


# -- H8 the labels are the design's -----------------------------------------------

def _h8(src):
    nu = src[NU]
    labels = dict((r[0], r[1]) for r in _launchers(src))
    assert labels["AMutes"] == "Unmute Player..."
    assert labels["AAdmins"] == "Admin Roster..."
    assert labels["AActions"] == "Action Log..."
    banned = _raw(nu, BANNED)
    search = [a for a in _calls(banned, "UIFactory.CreateButton") if a[0].strip() == '"ABSearch"']
    assert len(search) == 1 and search[0][2].strip() == '"Find and Unban..."', search
    region = _code(src[ADM]) + _body(nu, BANNED) + _body(nu, REFRESH_BANNED) + _code(src[RL])
    for old in OLD_LABELS:
        assert '"%s' % old not in region, "old label %r still drawn" % old


def test_h8_the_relabels_hold_and_the_old_labels_are_gone():
    _check(_h8,
           lambda s: _replace(s, RL, '"Unmute Player..."', '"Chat Mutes..."'),
           _control_comment(RL, RULES, indent="        "))


def _h9(src):
    body = _body(src[NU], REFRESH_BANNED)
    # CLIENT-FOLD-4-FIX1 F7: the heading is BanRules.BansHead's, the caption
    # every admin list carries (AdminPageRules.ListHead over a translated name).
    assert "UIFactory.SetTextRaw(txtAdminBansHdr, BanRules.BansHead(read, failed, busy, bans.Count, when));" in body
    assert 'AdminPageRules.ListHead(I18n.Tr("Banned Players"), AdminPageRules.Says(read, failed, underWay, count),' in _code(src["BanListRules.cs"])
    assert "Banned Users" not in body


def test_h9_the_banned_count_header_is_translated():
    _check(_h9,
           lambda s: _replace_within(s, NU, REFRESH_BANNED, "BanRules.BansHead(read, failed, busy, bans.Count, when)", '$"Banned Users ({bans.Count})"'),
           _control_comment(NU, REFRESH_BANNED))


# -- H10 the series and quarantine verdicts ------------------------------------------

def _h10(src):
    nu = src[NU]
    fill = _body(nu, S_FILL)
    # Client fold 2: each button also names its operation (the settings-row lane's AdminOpKey, ask item 10).
    for label, op, call in (("Win T1", '"complete", 1', 'ConfirmResolveTeam(e, "complete", 1)'),
                            ("Win T2", '"complete", 2', 'ConfirmResolveTeam(e, "complete", 2)'),
                            ("Void Series", '"void", 0', 'ConfirmResolveTeam(e, "void", 0)'),
                            ("Reverse", '"reverse", 0', "ConfirmReverseSeries(e)")):
        want = 'true, I18n.Tr("%s"), AdminVerdictColour("%s", true), AdminOpKey(e.series_id, %s), () => %s);' % (label, label, op, call)
        assert want in fill, want
    row = _body(nu, S_ROW)
    assert 'AdminMenuRules.SharedVerdictWidth(new[] { I18n.Tr("Win T1"), I18n.Tr("Win T2"), I18n.Tr("Void Series"), I18n.Tr("Reverse") })' in row
    assert row.count("sizeDelta: new Vector2(verdictW, 24)") == 3


def test_h10_series_verdicts_are_translated_and_share_one_width():
    _check(_h10,
           lambda s: _replace_within(s, NU, S_FILL, 'I18n.Tr("Void Series"), AdminVerdictColour("Void Series", true)',
                                     '"Void", AdminVerdictColour("Void Series", true)'),
           _control_comment(NU, S_FILL))


def _h11(src):
    nu = src[NU]
    row = _body(nu, Q_ROW)
    assert 'int verdictW = AdminMenuRules.SharedVerdictWidth(new[] { I18n.Tr("Accept"), I18n.Tr("Discard") });' in row
    assert "prefW: verdictW + AdminMenuRules.VerdictColumnPad" in row
    assert row.count("sizeDelta: new Vector2(verdictW, 27)") == 2
    fill = _body(nu, Q_FILL)
    assert "SetButtonInteractable(accept, e.can_accept);" in fill
    assert 'UIFactory.SetImageColor(accept, AdminVerdictColour("Accept", e.can_accept));' in fill


def test_h11_quarantine_verdicts_share_one_width_and_grey_out_by_the_rule():
    _check(_h11,
           lambda s: _replace_within(s, NU, Q_FILL, 'AdminVerdictColour("Accept", e.can_accept)', 'AdminVerdictColour("Accept", true)'),
           _control_comment(NU, Q_FILL))


# -- H12 tones map to the four button colours and the bar's two -----------------------

def _h12(src):
    nu = src[ADM]
    tone = _body(nu, TONE)
    for case, const in (("NavActive", "C_TABACT"), ("Nav", "C_TAB"), ("Positive", "C_ADMIN_POS"),
                        ("Negative", "C_ADMIN_NEG"), ("Disabled", "C_ADMIN_OFF")):
        assert "case AdminMenuRules.Tone.%s: return %s;" % (case, const) in tone, case
    assert "default: return C_BTN;" in tone
    assert "AdminToneColour(AdminMenuRules.ToneFor(AdminMenuRules.KindOfVerdict(label), enabled))" in _body(nu, VCOL)
    code = _code(nu)
    assert "C_ADMIN_POS = new Color(0.2f, 0.45f, 0.2f, 0.9f);" in code
    assert "C_ADMIN_NEG = new Color(0.5f, 0.25f, 0.16f, 0.9f);" in code
    assert "C_ADMIN_OFF = new Color(0.18f, 0.18f, 0.18f, 0.75f);" in code
    kinds = dict(_verdicts(src))
    assert kinds == VERDICT_KINDS, kinds
    assert "if (!enabled) return Tone.Disabled;" in _body(src[RL], TONE_FOR)


def test_h12_each_tone_maps_to_one_colour_and_each_verdict_to_one_tone():
    _check(_h12,
           lambda s: _replace_within(s, ADM, TONE, "case AdminMenuRules.Tone.Positive: return C_ADMIN_POS;",
                                     "case AdminMenuRules.Tone.Positive: return C_ADMIN_NEG;"),
           _control_comment(ADM, TONE))


# -- H13 headers wear C_SUB, bold ---------------------------------------------------------

def _h13(src):
    adm = src[ADM]
    cap = _body(adm, ADMIN_CAPTION)
    assert 'UIFactory.CreateText(name, parent, "", pt, C_SUB,' in cap and "UIFactory.SetBold(t, true);" in cap
    for sig, name, var in ((P_REVIEWS, "ASH", "txtAdminSeriesHdr"), (P_REVIEWS, "AQH", "txtAdminQuarantineHdr"), (P_REVIEWS, "AFH", "txtAdminFlagsHdr"),
                           (P_CHAT, "AMuteT", "txtAdminMutes"), (P_SERVER, "AAlertT", "txtAdminAlerts"), (P_SERVER, "AAdminsT", "txtAdminRoster")):
        assert '%s = AdminCaption("%s", ' % (var, name) in _body(adm, sig), name
    banned = _body(src[NU], BANNED)
    assert '"Banned Players", 17f, C_SUB' in banned
    assert "UIFactory.SetBold(txtAdminBansHdr, true);" in banned


def test_h13_every_section_header_is_c_sub_and_bold():
    _check(_h13,
           lambda s: _replace_within(s, ADM, ADMIN_CAPTION, "pt, C_SUB,", "pt, C_GOLD,"),
           _control_comment(ADM, ADMIN_CAPTION))


# -- H14 what sits where ------------------------------------------------------------------

# Page -> what builds its body (AdminMenuRules.Page's order).
PAGE_BODIES = (("Overview", "BuildAdminOverview(body.transform)"), ("Players", "BuildAdminPlayers(body.transform)"),
               ("Bans", "BuildBannedTab(body.transform)"), ("Chat", "BuildAdminChat(body.transform, full)"),
               ("Reviews", "BuildAdminReviews(body.transform)"), ("Log", "BuildAdminLog(body.transform)"),
               ("Server", "BuildAdminServer(body.transform)"))


def _h14(src):
    adm, nu = src[ADM], src[NU]
    page = _body(adm, BUILD_PAGE)
    for name, call in PAGE_BODIES:
        assert "case AdminMenuRules.Page.%s: %s; break;" % (name, call) in page, name
        fname = call[:call.index("(")]
        assert len(re.findall(r"(?<!GameObject )(?<!void )\b%s\(" % fname, _code(adm) + _code(nu))) == 1, fname
    assert _strings(src, PAGES_TABLE) == [n for n, _ in PAGE_BODIES]
    reviews = _body(adm, P_REVIEWS)
    assert 'UIFactory.CreateButton("ARev", seriesHdrRow.transform,' in reviews
    order = [reviews.index(k) for k in ('NewAdminRow("AWaitRow"', "AdminButtonRows(body,", "AdminLauncher(slots,", 'NewAdminRow("ASHRow"',
                                        'AdminReviewList(0, "ASSV"', 'NewAdminRow("AQHRow"', 'AdminReviewList(1, "AQSV"', 'NewAdminRow("AFHRow"', 'AdminReviewList(2, "AFSV"')]
    assert order == sorted(order), "the Reviews page's build order changed"
    build = _body(adm, BUILD)
    assert build.index('new GameObject("APages")') < build.index('NewAdminBlock("APagesRoot"')
    assert 'UIFactory.CreateButton("ABSearch", bansHdrRow.transform,' in _body(nu, BANNED)
    # The outer Admin/Banned bar, the page bar of two and the header line are gone.
    assert "MakeSubTabAnchor" not in _body(nu, BANNED) and "ARefresh" not in adm + nu and "AHdr" not in adm


def test_h14_each_page_has_one_body_and_header_launchers_sit_on_their_header_rows():
    _check(_h14,
           lambda s: _replace_within(s, ADM, P_REVIEWS, 'CreateButton("ARev", seriesHdrRow.transform,', 'CreateButton("ARev", flagHdrRow.transform,'),
           _control_comment(ADM, P_REVIEWS))


# -- H15 the page bar ------------------------------------------------------------------------

def _h15(src):
    build = _body(src[ADM], BUILD)
    assert "for (int p = 0; p < AdminMenuRules.PageLabels.Length; p++)" in build
    assert ('UIFactory.CreateButton("APage" + p, adminPageBar.transform, AdminMenuRules.PageLabels[p], '
            "AdminMenuRules.PageTabPt, C_LABEL,") in build
    assert "() => OpenAdminPage(pi), sizeDelta: new Vector2(AdminMenuRules.PageTabWidth, 26)" in build
    assert "adminPageTexts[p] = UIFactory.GetButtonText(pb);" in build
    page = _body(src[ADM], PAINT)
    assert "UIFactory.SetImageColor(adminPageBtns[i], AdminToneColour(AdminMenuRules.NavTone(active)));" in page
    assert "UIFactory.SetColor(adminPageTexts[i], active ? C_WHITE : C_LABEL);" in page
    assert "UIFactory.SetBold(adminPageTexts[i], active);" in page
    assert "AdminMenuRules.TabLabel(I18n.Tr(AdminMenuRules.PageLabels[i]), AdminPageWaiting((AdminMenuRules.Page)i))" in page


def test_h15_the_page_bar_is_the_shops_pattern_painted_by_the_rule():
    _check(_h15,
           lambda s: _replace_within(s, ADM, PAINT, "                UIFactory.SetBold(adminPageTexts[i], active);\n", ""),
           _control_comment(ADM, PAINT))


# -- H16 captions and rows --------------------------------------------------------------------

def _h16(src):
    rows = _body(src[ADM], GROUPROWS)
    # The one row call of AdminButtonRows takes the default spacing, pinned at the definition below.
    assert 'row = NewAdminRow("AGR" + page + cur, parent, 30f);' in rows
    assert "private static GameObject NewAdminRow(string name, Transform parent, float height, int spacing = AdminMenuRules.RowSpacing)" in src[ADM]
    assert "slots[ls[i].Id] = row.transform;" in rows
    assert "var ls = AdminMenuRules.PageButtons(page, full);" in rows
    assert "1812" not in rows and "ContentWidth" in rows


def test_h16_a_pages_button_rows_pack_by_the_rules_budget():
    _check(_h16,
           lambda s: _replace_within(s, ADM, GROUPROWS, "AdminMenuRules.RowSpacing, AdminMenuRules.ContentWidth)", "AdminMenuRules.RowSpacing, 1812)"),
           _control_comment(ADM, GROUPROWS))


def _h17(src):
    nu = src[NU]
    for sig, name in ((Q_ROW, "AQ"), (F_ROW, "AF"), (B_ROW, "AB"), (S_ROW, "AS")):
        assert 'UIFactory.CreatePanel($"%s{idx}", parent, C_PANEL);' % name in _body(nu, sig), sig[:50]


def test_h17_every_admin_row_is_a_c_panel():
    _check(_h17,
           lambda s: _replace_within(s, NU, Q_ROW, 'CreatePanel($"AQ{idx}", parent, C_PANEL)', 'CreatePanel($"AQ{idx}", parent, C_BG)'),
           _control_comment(NU, Q_ROW))


# -- H18 the fenced tab-framework lines are untouched -------------------------------------------

def _h18(src):
    lines = _code(src[NU]).splitlines()
    for marker, want in FENCED.items():
        hits = [l for l in lines if marker in l]
        assert len(hits) == 1, "%d lines hold %r" % (len(hits), marker)
        got = _digest(_fold(hits[0]))
        assert got == want, "fenced line %r changed (digest %s)" % (marker, got)


def test_h18_the_fenced_tab_framework_lines_are_untouched():
    _check(_h18,
           lambda s: _replace(s, NU, "TAB_BANNED=14;", "TAB_BANNED=15;"),
           _control_comment(NU, BANNED))


# -- I1 every key the admin menu draws is in all four catalogues ----------------------------------

def _i1(src):
    cat = src[CAT]
    keys = list(NEW_KEYS) + _table_labels(src)
    missing = []
    for loc in LOCALES:
        block = _body(cat, DECL % loc)
        for k in keys:
            if '["%s"]' % k not in block:
                missing.append((loc, k))
    assert not missing, "catalogue entries missing: %r" % missing


def test_i1_every_admin_key_is_translated_in_es_ru_uk_and_sv():
    _check(_i1,
           lambda s: _replace(s, CAT, '            ["Void Series"] = "Anular serie",\n', ""),
           lambda s: _insert_after_open(s, CAT, DECL % "ES", "            // control"))


def _i2(src):
    ex = src[EXTRACT]
    for f in ("AdminMenuRules.cs", "AdminPageRules.cs", "NativeUI.Admin.cs"):
        assert '"%s",' % f in ex, "%s is not in the extractor's FILES" % f
    block = ex[ex.index('if fn == "AdminMenuRules.cs":'):]
    block = block[:block.index("\ndef extract():")]
    for needle in ("new Launcher", "new Verdict", '"HeaderLaunchers"', '"PageLabels"', "note_table("):
        assert needle in block, needle
    strings = json.loads(src[SOURCE_JSON])["strings"]
    have = set(x if isinstance(x, str) else x.get("s", x.get("key", "")) for x in strings)
    want = set(NEW_KEYS) | set(_table_labels(src))
    assert want <= have, "source strings missing: %r" % sorted(want - have)
    gen = src[GEN]
    gone = [k for k in want if '"%s",' % k.replace('"', '\\"') not in gen]
    assert not gone, "I18nSourceKeys.g.cs lacks %r" % gone
    for old in ("Chat Mutes...", "Admins...", "Search...", "Full log..."):
        assert old not in have, "retired source string %r still harvested" % old


def test_i2_the_extractor_harvests_the_rules_tables_and_the_registry_carries_the_keys():
    _check(_i2,
           lambda s: _replace(s, EXTRACT, '    "AdminMenuRules.cs",\n', ""),
           lambda s: _replace(s, EXTRACT, "# Ask 15 (AdminMenuRules.cs):", "# Ask 15 (AdminMenuRules.cs), control:"))


# -- I3 the harness suite is registered and compiled ---------------------------------------------

def _i3(src):
    a, b = _span(src[MAIN], 'RunSuite("adminmenu"', raw=True)
    main = _code(src[MAIN][a:b])
    assert "var r = AdminMenuRules.SelfTest();" in main
    assert "return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());" in main
    csproj = src[CSPROJ]
    assert '<Compile Include="../../plugin/AdminMenuRules.cs" />' in csproj
    assert '<Compile Include="AdminMenuRulesSelfTest.cs" />' in csproj
    st = _code(src[SELFTEST])
    assert "internal static SelfTestResult SelfTest()" in st
    assert "I18nCatalogues.Install();" in st
    assert '{ "en", "es", "ru", "uk", "sv" }' in st
    assert 'Check(r, "' in st


def test_i3_the_adminmenu_suite_is_registered_and_its_files_compiled():
    _check(_i3,
           lambda s: _replace(s, CSPROJ, '    <Compile Include="AdminMenuRulesSelfTest.cs" />\n', ""),
           lambda s: _insert_after_open(s, MAIN, 'RunSuite("adminmenu"', "                              // control", raw=True))


# -- H19 the rule measures a label at the size the text factory draws ---------------------

CREATE_TEXT = "public static object CreateText(string name,Transform parent,string text,float fontSize,Color color,"
VERDICT_SITE = re.compile(r'UIFactory\.CreateButton\(\$"A(QA|QD|FDT|BU|SB1|SB2|SB3)\{idx\}", \w+\.transform, "[^"]*", (\d+)f, C_WHITE,')
HEADER_SITE = re.compile(r'UIFactory\.CreateButton\("(ARev|ABSearch|ABRefresh|AFind|ALogX|ALogNew|ALogOld|ALogP|ALogK|ALogA)", \w+\.transform, "[^"]*", (\d+)f, C_WHITE,')
ROW_SITE = re.compile(r'UIFactory\.CreateButton\("(AMU|AAEE)" \+ i, r\.Row\.transform, "[^"]*", (\d+)f, C_WHITE,')


def _h19(src):
    nu, adm, rl = src[NU], src[ADM], src[RL]
    floors = re.findall(r"fontSize=Mathf\.Max\(fontSize,(\d+)f\);", _body(nu, CREATE_TEXT))
    assert len(floors) == 1, floors
    floor = int(floors[0])
    pts = {k: int(v) for k, v in re.findall(r"internal const int (LauncherPt|VerdictPt|PageTabPt) = (\d+);", _code(rl))}
    assert sorted(pts) == ["LauncherPt", "PageTabPt", "VerdictPt"], pts
    verdicts = {}
    for sig in (Q_ROW, F_ROW, B_ROW, S_ROW):
        for m in VERDICT_SITE.finditer(_body(nu, sig)):
            verdicts[m.group(1)] = int(m.group(2))
    for sig in (MUTE_ROW, ALERT_ROW):
        for m in ROW_SITE.finditer(_body(adm, sig)):
            verdicts[m.group(1)] = int(m.group(2))
    assert sorted(verdicts) == ["AAEE", "AMU", "BU", "FDT", "QA", "QD", "SB1", "SB2", "SB3"], verdicts
    for name, asked in sorted(verdicts.items()):
        assert max(asked, floor) == pts["VerdictPt"], (name, asked, floor, pts["VerdictPt"])
    headers = {}
    for f, sig in ((NU, BANNED), (ADM, P_PLAYERS), (ADM, P_REVIEWS), (ADM, P_LOG)):
        for m in HEADER_SITE.finditer(_body(src[f], sig)):
            headers[m.group(1)] = int(m.group(2))
    assert sorted(headers) == ["ABRefresh", "ABSearch", "AFind", "ALogA", "ALogK", "ALogNew", "ALogOld", "ALogP", "ALogX", "ARev"], headers
    packed = re.findall(r"UIFactory\.CreateButton\(id, row, l\.Label, (\d+)f, C_WHITE,", _body(adm, LAUNCHER))
    assert len(packed) == 1, packed
    for name, asked in sorted(headers.items()) + [("packed", int(packed[0]))]:
        assert max(asked, floor) == pts["LauncherPt"], (name, asked, floor, pts["LauncherPt"])
    assert "AdminMenuRules.PageLabels[p], AdminMenuRules.PageTabPt, C_LABEL," in _body(adm, BUILD)
    assert pts["PageTabPt"] >= floor, (pts["PageTabPt"], floor)


def test_h19_the_rule_measures_each_label_at_the_size_the_text_factory_draws():
    _check(_h19,
           lambda s: _replace(s, RL, "internal const int VerdictPt = 12;", "internal const int VerdictPt = 11;"),
           _control_comment(RL, RULES, indent="        "))


# -- H20 a sub-tab's words and a caption are one-line cells -----------------------------

FIT_ONE_LINE = "public static void FitOneLine(object t)"


def _h20(src):
    assert "UIFactory.FitOneLine(adminPageTexts[p]);" in _body(src[ADM], BUILD)
    assert "UIFactory.FitOneLine(t);" in _body(src[ADM], ADMIN_CAPTION)
    fit = _body(src[NU], FIT_ONE_LINE)
    assert fit == "{SetOverflowMode(t,0);SetWordWrap(t,false);}", fit


def test_h20_a_sub_tab_and_a_caption_are_drawn_as_one_line_cells():
    _check(_h20,
           lambda s: _replace_within(s, ADM, ADMIN_CAPTION, "            UIFactory.FitOneLine(t);\n", ""),
           _control_comment(ADM, ADMIN_CAPTION))


# -- the census: every claim above ran three ways ---------------------------------------------------

CLAIMS = [k for k in sorted(globals()) if re.match(r"^_(h\d+b?|i\d+)$", k)]


def test_every_claim_has_its_test():
    tests = [k for k in globals() if k.startswith("test_") and k not in SELF_TESTS]
    assert len(CLAIMS) == 24, CLAIMS
    # Each test belongs to the claim its name begins with (test_h5b_... to _h5b); every claim has
    # its tests, and the count per claim is pinned: one each, _h5b three and _h3 three (their own mutant tests).
    owner = {t: "_" + t.split("_")[1] for t in tests}
    assert set(owner.values()) <= set(CLAIMS), sorted(t for t, c in owner.items() if c not in CLAIMS)
    per = {c: sum(1 for o in owner.values() if o == c) for c in CLAIMS}
    assert per == {c: TESTS_PER_CLAIM.get(c, 1) for c in CLAIMS}, per


SELF_TESTS = ("test_every_claim_has_its_test", "test_no_module_name_is_defined_twice")
TESTS_PER_CLAIM = {"_h5b": 3, "_h3": 3}


def test_no_module_name_is_defined_twice():
    # A second module-level def of a helper's name takes its place for every caller in the file.
    with open(__file__, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    names = [n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
    twice = sorted({n for n in names if names.count(n) > 1})
    assert not twice, twice

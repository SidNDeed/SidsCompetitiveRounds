"""Ask item 10 (4 Nov batch): the settings rows lose the "?" button and the
whole line becomes the click target, the control staying on the right;
SETTINGS-R1's findings fixed by class (H1 the gesture, H2 ownership, H3 the
Slider rows, M1 no shared key, M2 this checker's rigour).

A source-level check in the style of test_settings_controls_keyset.py,
against plugin/*.cs. Every gate is anchored to the span it names - the body
of one method or class, found by brace matching from its declaration, never
file-wide - and reads MASKED source: comments are blanked, and string and
char literal contents are blanked for every structural gate, so text that
survives in a comment or a literal cannot satisfy a gate. The gates:

* G1 no "_q" cell is built anywhere (literals are read for this gate,
  comments still blanked), and nothing reaches the retired help button;
* G2 SettingsNewRow and the delete row's decoration (SettingsDecorateRow)
  each wire their record's row click exactly once;
* G3 SettingsWireRowClick's one AddClick passes the yield flag as
  `rec.Kind != SettingsKind.Slider` (true for every kind but Slider), it is
  the only AddClick on a settings row in the plugin, and SettingsSlider
  wires no click of its own;
* G4 SettingsRowClicked selects before its switch and acts for exactly
  Switch, Dropdown, Action and Disclosure (no Slider case, no other);
* G5 ClickHandler.Update records the press on the down edge and releases on
  the up edge; the class's one onClick.Invoke is in GestureRelease, gated on
  an undragged press and eligibility; GesturePress never invokes;
  GestureTrack applies the drag threshold; DragThreshold reads
  pixelDragThreshold with a 10 px fallback;
* G6 Eligible applies OwnsPoint under the yield flag, and OwnsPoint walks
  from the topmost raycast graphic to the nearest ClickHandler or Selectable
  (UIFactory.tButton.BaseType), with its fixed return sequence;
* G7 no `ClickKey` and no `guardKey` anywhere in plugin/ (raw text);
* G8 every control constructor claims its own GameObject's key: no extra
  key argument on any of its CreateButton or AddClick calls, CreateButton
  claims `go` on both paths, and AddClick has one overload claiming `go`.
* G9 ClickHandler.DriveGesture (the settings drive's seam) is reached from
  NativeUI.SettingsDrive.cs only, never from a player-input path.

SETTINGS-R2 (the one fix sitting under PROCESS-1106):

* G5-update now reads ClickHandler.Poll: Update only calls Poll, and Poll
  resolves real input once per frame (polledFrame) whichever source asks;
* G10 (H1) the uGUI Button half invokes nothing: ButtonListener only makes
  the handler Poll, and CreateButton, AddClick and WireButton each register
  exactly that listener on the Button;
* G11 (H1) DriveGesture resolves the release through Poll with the uGUI
  callback before the pollers when uguiFirst, and witness G7 drives the
  row's Button listener first (uGUI's release-before-drag order);
* G12 (M1) the delete row's arm, confirm and cancel claim no shared
  (parameterless) ClickGuard bucket; the arm records sdrArmFrame and the
  two revealed buttons refuse that frame;
* G14 (SETTINGS-R3 H1: a left release never Submits) every factory
  Button's listener (FromButton) runs Poll and returns in any frame with a
  left release, so only Poll's recorded, undragged press inside the
  control can act on it; only a call in a frame with no left release
  reaches SubmitActivate (one call site), which keeps the enabled and modal
  gates and invokes onClick; a DriveGesture in flight counts as a release;
  G14-seam: DriveButtonFrame's mouseUp reaches that decision unchanged;
  witnesses G11 (a Submit alone: once), G12 (a bystander released inside
  with no press history, and a Submit beside that release: no activation)
  and G13 (pressed while disabled, enabled while held, released inside:
  no activation) drive it through DriveButtonFrame, which only the
  settings drive reaches;
* G13 (H2) the press records the nearest PoolBinding and its identity,
  SameTarget compares them at the release, and every pooled row's fill
  function (POOLED: 26 row types, 30 fill sites) binds its row's identity.

Each mutation (#391) is asserted by its EXACT diagnostic set (the set of
gate codes equals the expected set), and a comment-only control stays green.
"""
from __future__ import annotations

import io
import os
import re
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]


def read_tree(root):
    plugin = os.path.join(str(root), "plugin")
    out = {}
    for n in sorted(os.listdir(plugin)):
        if n.endswith(".cs"):
            out[n] = io.open(os.path.join(plugin, n), encoding="utf-8", newline="").read().replace("\r\n", "\n")
    return out


# ---------------------------------------------------------------- masking

_PREFIX = re.compile(r'(\$@|@\$|\$|@)?"')


def _blank(arr, a, b):
    for k in range(a, b):
        if arr[k] != "\n":
            arr[k] = " "


def _string_end(src, q, interp, verbatim):
    """Index just past the literal whose opening quote is at q."""
    n, j = len(src), q + 1
    while j < n:
        c = src[j]
        if verbatim and c == '"':
            if j + 1 < n and src[j + 1] == '"':
                j += 2
                continue
            return j + 1
        if not verbatim and c == "\\":
            j += 2
            continue
        if not verbatim and c == '"':
            return j + 1
        if interp and c == "{":
            if j + 1 < n and src[j + 1] == "{":
                j += 2
                continue
            j = _hole_end(src, j + 1)
            continue
        j += 1
    return n


def _hole_end(src, j):
    """Index just past the '}' closing an interpolation hole opened before j."""
    n, depth = len(src), 1
    while j < n:
        m = _PREFIX.match(src, j) if src[j] in '$@"' else None
        if m:
            p = m.group(1) or ""
            j = _string_end(src, j + len(p), "$" in p, "@" in p)
            continue
        c = src[j]
        if c == "'":
            j = _char_end(src, j)
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    return n


def _char_end(src, j):
    n, k = len(src), j + 1
    while k < n and src[k] != "'":
        k += 2 if src[k] == "\\" else 1
    return k + 1


_NEXT = re.compile(r"//|/\*|[\"'$@]")
_MASKED = {}


def mask(src):
    """(code, lits), both the length of src with comments blanked; `code`
    also blanks the contents of every string and char literal (quotes stay).
    Memoised on the text: a mutant changes one file."""
    hit = _MASKED.get(src)
    if hit is None:
        hit = _MASKED[src] = _mask(src)
    return hit


def _mask(src):
    n = len(src)
    code, lits = list(src), list(src)
    i = 0
    while i < n:
        m = _NEXT.search(src, i)
        if m is None:
            break
        i = m.start()
        if src.startswith("//", i):
            j = src.find("\n", i)
            j = n if j < 0 else j
            _blank(code, i, j)
            _blank(lits, i, j)
            i = j
            continue
        if src.startswith("/*", i):
            j = src.find("*/", i + 2)
            j = n if j < 0 else j + 2
            _blank(code, i, j)
            _blank(lits, i, j)
            i = j
            continue
        c = src[i]
        if c in '$@"':
            m = _PREFIX.match(src, i)
            if m:
                p = m.group(1) or ""
                q = i + len(p)
                j = _string_end(src, q, "$" in p, "@" in p)
                _blank(code, q + 1, j - 1)
                i = j
                continue
        if c == "'":
            j = _char_end(src, i)
            _blank(code, i + 1, j - 1)
            i = j
            continue
        i += 1
    return "".join(code), "".join(lits)


def span_at(code, signature, start=0, end=None):
    """(a, b): the offsets of the text between the braces of the ONE
    declaration matching `signature` inside code[start:end]; None when absent
    or ambiguous. `code` is masked, so every brace counted is a code brace."""
    end = len(code) if end is None else end
    hits = list(re.compile(signature).finditer(code, start, end))
    if len(hits) != 1:
        return None
    i = code.find("{", hits[0].end(), end)
    if i < 0:
        return None
    depth = 0
    for j in range(i, end):
        if code[j] == "{":
            depth += 1
        elif code[j] == "}":
            depth -= 1
            if depth == 0:
                return (i + 1, j)
    return None


def span(code, signature, start=0, end=None):
    ab = span_at(code, signature, start, end)
    return None if ab is None else code[ab[0]:ab[1]]


def calls(text, name):
    """Each call `name(` in text with its full argument text."""
    out = []
    for m in re.finditer(r"(?<![\w.])%s\s*\(" % re.escape(name), text):
        depth, j = 0, m.end() - 1
        while j < len(text):
            if text[j] == "(":
                depth += 1
            elif text[j] == ")":
                depth -= 1
                if depth == 0:
                    out.append(text[m.end():j])
                    break
            j += 1
    return out


def args_of(a):
    depth, cur, parts = 0, "", []
    for ch in a:
        if ch in "({[":
            depth += 1
        elif ch in ")}]":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    return [re.sub(r"\s+", " ", x).strip() for x in parts]


def norm(s):
    return re.sub(r"\s+", " ", s or "").strip()


# ---------------------------------------------------------------- the gates

SIG = {
    "NewRow": r"private static SettingsRowRec SettingsNewRow\(Transform parent, string key, SettingsKind kind, string desc\)",
    "Decorate": r"private static object SettingsDecorateRow\(GameObject row, string key\)",
    "Wire": r"private static void SettingsWireRowClick\(SettingsRowRec rec\)",
    "RowClicked": r"private static void SettingsRowClicked\(SettingsRowRec rec\)",
    "Slider": r"internal static GameObject SettingsSlider\(",
    "ClickHandler": r"public class ClickHandler : MonoBehaviour",
    "Update": r"private void Update\(\)",
    "Press": r"private void GesturePress\(Vector3 mp\)",
    "Track": r"private void GestureTrack\(Vector3 mp\)",
    "Release": r"private void GestureRelease\(Vector3 mp\)",
    "Eligible": r"private bool Eligible\(Vector3 mp\)",
    "Owns": r"private bool OwnsPoint\(Vector3 point\)",
    "Drag": r"internal static float DragThreshold\(\)",
    "CreateButton": r"public static GameObject CreateButton\(",
    "AddClick": r"public static void AddClick\(",
    "Poll": r"private void Poll\(\)",
    "Listener": r"internal static UnityEngine\.Events\.UnityAction ButtonListener\(GameObject go\)",
    "SameTarget": r"private bool SameTarget\(\)",
    "Drive": r"internal static IEnumerator DriveGesture\(",
    "G7": r"private static IEnumerator DriveG7\(\)",
    "WireButton": r"private static void WireButton\(GameObject btn, Action onClick\)",
    "FromButton": r"internal void FromButton\(\)",
    "Submit": r"private void SubmitActivate\(\)",
    "G11": r"private static IEnumerator DriveG11\(\)",
    "G12": r"private static IEnumerator DriveG12\(\)",
    "G13": r"private static IEnumerator DriveG13\(\)",
    "Seam": r"internal static bool DriveButtonFrame\(bool mouseUp, System\.Func<bool> invokeButton\)",
}

# SETTINGS-R2 H2: every pooled row type's fill (file, method, the binds it
# must hold, each exactly once in the method's span; masked code, so a
# literal's contents read as blanks).
_B = r"PoolBinding\.Bind\("
POOLED = (
    ("NativeUI.cs", r"private static void FillRow\(HistoryRow row,ApiClient\.MatchHistoryEntry m,bool indent\)", [_B + r"row\.root,m\.match_id\);"]),
    ("NativeUI.cs", r"private static void RefreshLeaderboard\(\)", [_B + r"row\.root,e\.steam_id\);"]),
    ("NativeUI.cs", r"private static void RefreshCardStats\(\)", [_B + r"row\.root,c\.card_name\);"]),
    ("NativeUI.cs", r"private static void RefreshAchievements\(\)", [_B + r"row\.root,key\);"]),
    ("NativeUI.cs", r"private static void RenderFfaLobbySection\(\)", [_B + r"row\.root,l\.lobby_id\);"]),
    ("NativeUI.cs", r"private static void RenderHostLobbySection\(", [_B + r"row\.root,l\.lobby_id\);"]),
    ("NativeUI.cs", r"private static int FillLobbyMemberRows<T>\(", [_B + r"row\.root,sid\);"]),
    ("NativeUI.cs", r"private static void BuildFfaRecentRowText\(", [_B + r"row\.root,match\.match_id\);"]),
    ("NativeUI.cs", r"private static void RenderFfaBettingSection\(\)", [_B + r"ui\.root,lobby\.lobby_id\);",
                                                                       _B + r"playerUi\.root,lobby\.lobby_id\+[^;]*\+player\.steam_id\);"]),
    ("NativeUI.cs", r"private static void RefreshArtistTab\(\)", [_B + r"row\.root, it\.sku\);", _B + r"row\.root, b\.steam_id\);"]),
    ("NativeUI.cs", r"private static void ApplyShopRow\(", [_B + r"r\.root, it\.sku\);"]),
    ("NativeUI.cs", r"private static void RefreshShopMusicExpansion\(\)", [_B + r"tr\.root, alb\.Sku \+[^;]*\+ i\);"]),
    ("NativeUI.cs", r"private static void RefreshMusicTab\(\)", [_B + r"h\.root, MusicCatalog\.VANILLA_SKU\);", _B + r"h\.root, alb\.Sku\);"]),
    ("NativeUI.cs", r"private static void FillMusicTrackRow\(", [_B + r"t\.root, albumSku \+[^;]*\+ trackIdx\);"]),
    ("NativeUI.cs", r"private static void RefreshTeamTab\(\)", [_B + r"row\.root, g\.game_id\);", _B + r"hdr\.root, [^;]*s\.series_id\);",
                                                               _B + r"row\.root, [^;]*m\.match_id\);"]),
    ("NativeUI.cs", r"private static void RenderOvtLiveGames\(\)", [_B + r"row\.root, g\.game_id\);"]),
    ("NativeUI.cs", r"private static void FillAdminFlagRow\(", [_B + r"row, e\.id\);"]),
    ("NativeUI.cs", r"private static void FillAdminBanRow\(", [_B + r"row, e\.steam_id\);"]),
    ("NativeUI.cs", r"private static void FillAdminSeriesRow\(", [_B + r"row, e\.series_id\);"]),
    ("PlayerCardsUI.cs", r"private static void FillTile\(Tile t, ApiClient\.PcPrint p, int dupes\)", [_B + r"t\.root, p != null \? p\.print_id : null\);"]),
    ("PlayerCardsUI.cs", r"private static void FillMiniTile\(Tile t, ApiClient\.PcPrint p, bool picked\)", [_B + r"t\.root, p != null \? p\.print_id : null\);"]),
    ("PlayerCardsUI.cs", r"private static void RefreshOpen\(ApiClient\.PcMe me\)", [_B + r"row\.root, u\.pack_id\);"]),
    ("PlayerCardsUI.cs", r"private static void FillTradeRow\(", [_B + r"r\.root, t != null \? t\.trade_id : null\);"]),
    ("TitleLaddersUI.cs", r"internal static int PaintShopEntries\(", [_B + r"e\.root, ln\.line\);"]),
    ("TitleLaddersUI.cs", r"private static void PaintDrop\(", [_B + r"row\.root, r != null \? r\.sku : null\);"]),
)
POOLED_BINDS = 30

CONTROLS = (
    # (file, constructor signature, factory, calls expected, max arguments)
    ("NativeUI.Settings.cs", r"internal static GameObject SettingsSwitch\(", "UIFactory.AddClick", 1, 2),
    ("NativeUI.Settings.cs", r"internal static GameObject SettingsSegmented\(", "UIFactory.CreateButton", 1, 8),
    ("NativeUI.Settings.cs", r"internal static GameObject SettingsDropdown\(", "UIFactory.CreateButton", 1, 8),
    ("NativeUI.Settings.cs", r"internal static GameObject SettingsAction\(", "UIFactory.CreateButton", 1, 8),
    ("NativeUI.Settings.cs", r"internal static GameObject SettingsDisclosure\(", "UIFactory.CreateButton", 1, 8),
    ("NativeUI.Settings.cs", r"internal static GameObject SettingsDestructive\(", "UIFactory.CreateButton", 1, 8),
    ("NativeUI.Keybinds.cs", r"private static GameObject SettingsKeybind\(Transform parent, int row\)", "UIFactory.CreateButton", 3, 8),
)

PRIMARY = {"Switch": r"rec\.Toggle\(\)", "Dropdown": r"SettingsOpenDropdown\(rec\)",
           "Action": r"rec\.Act\(\)", "Disclosure": r"rec\.Toggle\(\)"}

OWNS_RETURNS = ["return true", "return true", "return false", "return true"]


def check(texts):
    """[(gate code, message)]; an empty list is green."""
    p = []

    def bad(code, msg):
        p.append((code, msg))

    masked = {n: mask(s) for n, s in texts.items()}
    st = masked.get("NativeUI.Settings.cs", ("", ""))[0]
    nui, nui_lits = masked.get("NativeUI.cs", ("", ""))

    # G1 the "?" button is gone
    for name in sorted(masked):
        code, lits = masked[name]
        if re.search(r'"_q"', lits):
            bad("G1-q", "%s builds or names a _q cell" % name)
        if re.search(r"\bSettingsHelpClicked\b", code):
            bad("G1-help", "%s still has SettingsHelpClicked" % name)
        if name.startswith("NativeUI.Settings") and re.search(r"\.Help\b|\bHelp\s*=", code):
            bad("G1-help", "%s still reaches SettingsRowRec.Help" % name)

    # G2 the row wiring
    nb = span(st, SIG["NewRow"])
    if nb is None or len(re.findall(r"\bSettingsWireRowClick\s*\(\s*rec\s*\)\s*;", nb)) != 1:
        bad("G2-newrow", "SettingsNewRow does not call SettingsWireRowClick(rec) exactly once")
    db = span(st, SIG["Decorate"])
    if db is None or len(re.findall(r"\bSettingsWireRowClick\s*\(\s*grp\s*\)\s*;", db)) != 1:
        bad("G2-sdr", "SettingsDecorateRow does not call SettingsWireRowClick(grp) exactly once")

    # G3 the yield flag: true for every kind but Slider
    wb = span(st, SIG["Wire"])
    adds = calls(wb or "", "UIFactory.AddClick")
    if len(adds) != 1 or args_of(adds[0]) != ["rec.Row", "() => SettingsRowClicked(rec)",
                                              "yieldToChildControls: rec.Kind != SettingsKind.Slider"]:
        bad("G3-yield", "SettingsWireRowClick's AddClick is not (rec.Row, () => SettingsRowClicked(rec), "
                        "yieldToChildControls: rec.Kind != SettingsKind.Slider): %s" % [norm(a) for a in adds])
    rows = sum(len(re.findall(r"\bAddClick\s*\(\s*(?:rec|grp|r)\.Row\b", c)) for c, _ in masked.values())
    if rows != 1:
        bad("G3-rows", "%d AddClick calls on a settings row across the plugin, want exactly 1" % rows)
    sb = span(st, SIG["Slider"])
    if sb is None or re.search(r"\bAddClick\b|yieldToChildControls", sb):
        bad("G3-slider", "SettingsSlider is missing or wires its own click")

    # G4 the row click: select first, act for exactly the four kinds
    rb = span(st, SIG["RowClicked"])
    if rb is None:
        bad("G4-select", "SettingsRowClicked not found")
    else:
        sel = rb.find("SettingsSelectRec(rec);")
        sw = rb.find("switch (rec.Kind)")
        if sel < 0 or sw < 0 or sel > sw:
            bad("G4-select", "SettingsRowClicked does not call SettingsSelectRec(rec) before its switch")
        kinds = re.findall(r"\bcase\s+SettingsKind\.(\w+)\s*:", rb)
        if sorted(kinds) != sorted(PRIMARY):
            bad("G4-kinds", "SettingsRowClicked acts for %s, want exactly %s" % (sorted(kinds), sorted(PRIMARY)))
        for kind, act in PRIMARY.items():
            if not re.search(r"case SettingsKind\.%s:[^\n]*%s" % (kind, act), rb):
                bad("G4-act", "SettingsRowClicked: %s does not perform its primary action" % kind)

    # G5 / G6: inside the ClickHandler class
    cab = span_at(nui, SIG["ClickHandler"])
    if cab is None:
        bad("G5-class", "class ClickHandler not found")
        cab = (0, 0)
    a, b = cab
    ch = nui[a:b]

    def inner(key):
        return span(nui, SIG[key], a, b)

    ub = inner("Update")
    plb = inner("Poll")
    if ub is None or norm(ub) != "Poll();" or plb is None \
            or "if(polledFrame==Time.frameCount)return;polledFrame=Time.frameCount;" not in plb \
            or "down=Input.GetMouseButtonDown(0);up=Input.GetMouseButtonUp(0);" not in plb \
            or "if(down)GesturePress(mp);" not in plb or "if(up)GestureRelease(mp);" not in plb \
            or "GestureTrack(mp);" not in plb or re.search(r"\bonClick\s*(?:\.\s*Invoke\s*)?\(", plb):
        bad("G5-update", "ClickHandler.Update/Poll does not resolve the press on the down edge and the release "
                         "on the up edge once per frame")
    pb = inner("Press")
    if pb is None or re.search(r"\bonClick\b", pb) or "pressed = true; pressPos = mp;" not in pb \
            or "if (!Eligible(mp)) return;" not in pb:
        bad("G5-press", "GesturePress invokes, or does not record an eligible press")
    relb = inner("Release")
    if relb is None or "bool click = pressed && !dragged && SameTarget();" not in relb \
            or "if (click && Eligible(mp)) onClick.Invoke();" not in relb:
        bad("G5-release", "GestureRelease does not invoke once for an undragged, eligible press")
    sab = span_at(nui, SIG["Submit"], a, b)
    inv = [m.start() for m in re.finditer(r"\bonClick\s*\.\s*Invoke\s*\(", nui[a:b])]
    rab = span_at(nui, SIG["Release"], a, b)
    sites = sorted([x for x in inv if rab and rab[0] <= a + x < rab[1]] + [x for x in inv if sab and sab[0] <= a + x < sab[1]])
    if len(inv) != 2 or sites != sorted(inv) or len(sites) != 2 or re.search(r"\bonClick\s*\(\s*\)", ch):
        bad("G5-once", "the ClickHandler class invokes onClick outside its two sites (the release, the Submit)")
    tb = inner("Track")
    if tb is None or "float th = DragThreshold();" not in tb \
            or "if ((mp - pressPos).sqrMagnitude >= th * th) dragged = true;" not in tb:
        bad("G5-drag", "GestureTrack does not turn a press past the drag threshold into a drag")
    gab = span_at(nui, SIG["Drag"], a, b)
    gl = nui_lits[gab[0]:gab[1]] if gab else ""
    if not gab or '"pixelDragThreshold"' not in gl or "return 10f;" not in nui[gab[0]:gab[1]]:
        bad("G5-threshold", "DragThreshold does not read pixelDragThreshold with a 10 px fallback")

    eb = inner("Eligible")
    if eb is None or "&& (!yieldToChildControls || OwnsPoint(mp));" not in eb:
        bad("G6-yield", "Eligible does not apply OwnsPoint under yieldToChildControls")
    ob = inner("Owns")
    need = ("Type sel = UIFactory.tButton != null ? UIFactory.tButton.BaseType : null;",
            "if (IsRaycastGraphic(t) && ContainsScreenPoint(t, point)) top = t;",
            "if (top == null) return true;",
            "for (Transform c = top; c != null; c = c.parent)",
            "if (c == transform) return true;",
            "if (c.GetComponent<ClickHandler>() != null || (sel != null && c.GetComponent(sel) != null)) return false;")
    missing = [x for x in need if x not in (ob or "")]
    rets = re.findall(r"return (?:true|false)", ob or "")
    if ob is None or missing or rets != OWNS_RETURNS:
        bad("G6-owner", "OwnsPoint does not walk the topmost graphic to its nearest ClickHandler/Selectable "
                        "(missing %s, returns %s)" % (missing, rets))

    # G7 no shared key anywhere
    for name, src in sorted(texts.items()):
        if re.search(r"\bClickKey\b", src):
            bad("G7-clickkey", "%s names ClickKey" % name)
        if re.search(r"\bguardKey\b", src):
            bad("G7-guardkey", "%s names guardKey" % name)

    # G8 every control claims its own key
    for fname, sig, factory, count, maxargs in CONTROLS:
        cb = span(masked.get(fname, ("", ""))[0], sig)
        cs = calls(cb or "", factory)
        wide = [norm(c) for c in cs if len(args_of(c)) > maxargs]
        if len(cs) != count or wide:
            bad("G8-control", "%s %s: %d %s calls (want %d); with an extra key argument: %s"
                % (fname, sig, len(cs), factory, count, wide))
    fb = span(nui, SIG["CreateButton"])
    if fb is None or fb.count("ClickGuard.Claim(go)") != 1 or re.search(r"ClickGuard\.Claim\((?!go\))", fb):
        bad("G8-factory", "CreateButton does not claim its own GameObject's key, once, in onClick")
    if len(re.findall(SIG["AddClick"], nui)) != 1:
        bad("G8-factory", "AddClick has more than one overload")
    else:
        ab = span(nui, SIG["AddClick"])
        if ab is None or "var gk=go;" not in ab or ab.count("ClickGuard.Claim(gk)") != 1 \
                or "ch.yieldToChildControls=yieldToChildControls;" not in ab:
            bad("G8-factory", "AddClick does not claim go's own key on both paths and hand the yield flag on")

    # G9 the drive seam is reached from the settings drive only
    for name in sorted(masked):
        if name in ("NativeUI.cs", "NativeUI.SettingsDrive.cs"):
            continue
        if re.search(r"\bDriveGesture\b", masked[name][0]):
            bad("G9-seam", "%s reaches ClickHandler.DriveGesture" % name)
    outside = re.sub(r"internal (?:static )?IEnumerator DriveGesture\(", "", nui)
    if re.search(r"\bDriveGesture\b", outside):
        bad("G9-seam", "NativeUI.cs reaches ClickHandler.DriveGesture outside its declaration")

    # G10 (R2 H1) the uGUI half resolves the poller's gesture and invokes nothing
    lb = inner("Listener")
    if lb is None or "if (h != null) h.FromButton();" not in lb or re.search(r"\bonClick\b|ClickGuard", lb):
        bad("G10-listener", "ButtonListener does not hand the Button's click to FromButton")
    for key, reg, want in (("CreateButton", "mOnClickAdd.Invoke", "ClickHandler.ButtonListener(go)"),
                           ("AddClick", "mOnClickAdd.Invoke", "ClickHandler.ButtonListener(gk)"),
                           ("WireButton", "add.Invoke", "ClickHandler.ButtonListener(btn)")):
        fb2 = span(nui, SIG[key])
        regs = calls(fb2 or "", reg)
        if len(regs) != 1 or want not in regs[0] or re.search(r"\bonClick\b|ClickGuard", regs[0]):
            bad("G10-listener", "%s does not register exactly %s on its Button: %s" % (key, want, [norm(r) for r in regs]))

    # G11 (R2 H1) the drive's release: Poll, the uGUI callback first when asked; G7 asks
    dvb = inner("Drive")
    order = ["if (uguiFirst && released != null) released();",
             "foreach (var h in hs) if (h != null) h.Poll();",
             "if (!uguiFirst && released != null) released();"]
    pos = [(dvb or "").find(x) for x in order]
    if dvb is None or min(pos) < 0 or pos != sorted(pos) or re.search(r"\bGestureRelease\s*\(", dvb):
        bad("G11-drive", "DriveGesture does not resolve the release through Poll with the uGUI callback first when uguiFirst")
    g7 = span(masked.get("NativeUI.SettingsDrive.cs", ("", ""))[0], SIG["G7"])
    if g7 is None or "() => DrvUgui(r.Row), uguiFirst: true);" not in g7:
        bad("G11-g7", "witness G7 does not drive the row's Button listener before the pollers")

    # G14 (R3 H1) a left release never Submits; only a frame without one reaches SubmitActivate
    fbb = inner("FromButton")
    sub = inner("Submit")
    want14 = ["bool up;", "else if (Time.unscaledTime < drivenUntil) up = true;",
              "else up = Input.GetMouseButtonUp(0);", "Poll();", "if (up) return; SubmitActivate();"]
    fn = norm(fbb)
    pos14 = [fn.find(x) for x in want14]
    if fbb is None or min(pos14) < 0 or pos14 != sorted(pos14) or re.search(r"\bonClick\b", fbb) \
            or len(re.findall(r"\breturn\b", fbb)) != 1 \
            or len(re.findall(r"(?<![\w.])SubmitActivate\s*\(\s*\)\s*;", ch)) != 1 \
            or re.search(r"\b(?:pointerDownInside|downInside)\b", ch) \
            or sub is None or "if (rt == null || onClick == null || !isActiveAndEnabled) return;" not in sub \
            or "if (ModalBlockInput && (!bypassModalBlock || BypassSuspended)) return;" not in sub \
            or "onClick.Invoke();" not in sub \
            or "if (rt == null || onClick == null || !isActiveAndEnabled) return false;" not in (eb or ""):
        bad("G14-submit", "FromButton does not refuse every left-release frame to Submit, or SubmitActivate / "
                          "Eligible lost a gate")
    seam = inner("Seam")
    if "if (drvBtnSet) { drvBtnSet = false; up = drvBtnUp; }" not in fn or seam is None \
            or "drvBtnSet = true; drvBtnUp = mouseUp;" not in norm(seam):
        bad("G14-seam", "DriveButtonFrame's mouseUp does not reach FromButton's release decision unchanged")
    drv = masked.get("NativeUI.SettingsDrive.cs", ("", ""))[0]
    g11, g12, g13 = span(drv, SIG["G11"]), span(drv, SIG["G12"]), span(drv, SIG["G13"])
    if g11 is None or "ClickHandler.DriveButtonFrame(false, () => DrvUgui(r.Row))" not in g11 \
            or g12 is None or "ClickHandler.DriveButtonFrame(true, () => DrvUgui(r.Row))" not in g12 \
            or "ClickHandler.DriveGesture(o.Row.transform, away, inside," not in g12 \
            or "ranO = DrvUgui(o.Row);" not in g12 or "if (ranO && ranR && a1 == a0 && b1 == b0)" not in g12 \
            or g13 is None or "SetButtonInteractable(row, false);" not in g13 \
            or "() => SetButtonInteractable(row, true)," not in g13 \
            or "ClickHandler.DriveButtonFrame(true, () => DrvUgui(row))" not in g13 or "if (ran && v1 == v0)" not in g13:
        bad("G14-witness", "witnesses G11, G12 and G13 do not drive a Submit alone (once), a no-history release "
                           "inside plus a Submit beside it (nothing), and a press made while disabled (nothing)")
    for name in sorted(masked):
        if name not in ("NativeUI.cs", "NativeUI.SettingsDrive.cs") and re.search(r"\bDriveButtonFrame\b", masked[name][0]):
            bad("G9-seam", "%s reaches ClickHandler.DriveButtonFrame" % name)
    if re.search(r"\bDriveButtonFrame\b", re.sub(r"internal static bool DriveButtonFrame\(", "", nui)):
        bad("G9-seam", "NativeUI.cs reaches ClickHandler.DriveButtonFrame outside its declaration")

    # G12 (R2 M1) the delete row: per-control claims, the arming frame refused
    sdr = {}
    for nm in ("deleteBtn", "confirmDeleteBtn", "cancelDelBtn"):
        m = re.search(r"(?<![\w.])%s = SettingsDestructive\(" % nm, nui)
        cs = calls(nui[m.start():], "SettingsDestructive") if m else []
        sdr[nm] = cs[0] if cs else ""
    if not all(sdr.values()) or any(re.search(r"ClickGuard\.Claim\(\s*\)", v) for v in sdr.values()):
        bad("G12-sdr-shared", "a delete-row callback is missing or claims the shared parameterless ClickGuard bucket")
    if "sdrArmFrame = Time.frameCount;" not in sdr["deleteBtn"] \
            or any("if (Time.frameCount == sdrArmFrame) return;" not in sdr[k] for k in ("confirmDeleteBtn", "cancelDelBtn")):
        bad("G12-sdr-frame", "the arm does not record sdrArmFrame, or a revealed button does not refuse the arming frame")

    # G13 (R2 H2) the release acts on the identity the press saw
    stb = inner("SameTarget")
    if stb is None or norm(stb) != "var now = GetComponentInParent<PoolBinding>(); if (now != pressBinding) return false; " \
                                   "return now == null || Equals(now.Identity, pressIdentity);" \
            or "pressBinding = GetComponentInParent<PoolBinding>(); pressIdentity = pressBinding != null ? pressBinding.Identity : null;" \
            not in (pb or ""):
        bad("G13-target", "the press does not record the PoolBinding identity, or SameTarget does not compare it")
    nbinds = 0
    for fname, sig, binds in POOLED:
        mb = span(masked.get(fname, ("", ""))[0], sig)
        for rx in binds:
            k = len(re.findall(rx, mb or ""))
            if k != 1:
                bad("G13-bind", "%s %s: %d binds matching %s, want 1" % (fname, sig, k, rx))
        nbinds += len(binds)
    if nbinds != POOLED_BINDS:
        bad("G13-bind", "the POOLED table names %d binds, want %d" % (nbinds, POOLED_BINDS))
    return p


def codes(problems):
    return sorted(set(c for c, _ in problems))


TEXTS = read_tree(REPO)


def _sub(texts, name, old, new):
    t = dict(texts)
    assert t[name].count(old) == 1, (name, old[:70], t[name].count(old))
    t[name] = t[name].replace(old, new)
    return t


def _subs(texts, pairs):
    for name, old, new in pairs:
        texts = _sub(texts, name, old, new)
    return texts


S, N = "NativeUI.Settings.cs", "NativeUI.cs"

MUTANTS = (
    ("M1-select-commented-out",
     lambda t: _sub(t, S, "            SettingsSelectRec(rec);\n            SettingsRenderPane();\n            switch (rec.Kind)",
                    "            // SettingsSelectRec(rec);\n            SettingsRenderPane();\n            switch (rec.Kind)"),
     ["G4-select"]),
    ("M2-yield-condition-removed-text-left-in-a-comment",
     lambda t: _subs(t, [
         (N, "            return ContainsScreenPoint(rt, mp) && IsInsideAncestorMasks(mp) && (!yieldToChildControls || OwnsPoint(mp));",
             "            return ContainsScreenPoint(rt, mp) && IsInsideAncestorMasks(mp);"),
         (N, "        private void OnDisable() {",
             "        // && (!yieldToChildControls || OwnsPoint(mp));\n        private void OnDisable() {")]),
     ["G6-yield"]),
    ("M3-owner-not-mine-for-every-hit",
     lambda t: _sub(t, N, "                if (c == transform) return true;", "                if (c == transform) return false;"),
     ["G6-owner"]),
    ("M4-release-firing-back-to-the-press",
     lambda t: _subs(t, [
         (N, "            pressed = true; pressPos = mp;\n", "            pressed = true; pressPos = mp;\n            onClick.Invoke();\n"),
         (N, "            if (click && Eligible(mp)) onClick.Invoke();", "            if (click && Eligible(mp)) { }")]),
     ["G5-press", "G5-release", "G5-once"]),   # G5-once since the Submit gate: an invoke in the press is outside both sites
    ("M5-drag-threshold-removed",
     lambda t: _sub(t, N, "            if ((mp - pressPos).sqrMagnitude >= th * th) dragged = true;\n", ""),
     ["G5-drag"]),
    ("M6-slider-row-wired-with-yield-true",
     lambda t: _sub(t, S, "yieldToChildControls: rec.Kind != SettingsKind.Slider);", "yieldToChildControls: true);"),
     ["G3-yield"]),
    ("M7-slider-case-in-the-row-click",
     lambda t: _sub(t, S, "                case SettingsKind.Dropdown: SettingsOpenDropdown(rec); break;\n",
                    "                case SettingsKind.Dropdown: SettingsOpenDropdown(rec); break;\n"
                    "                case SettingsKind.Slider: break;\n"),
     ["G4-kinds"]),
    ("M8-shared-key-on-one-constructor",
     lambda t: _sub(t, S, "() => { SettingsSelectRec(rec); SettingsPickValue(rec, id); }, new Vector2(150, 24));",
                    "() => { SettingsSelectRec(rec); SettingsPickValue(rec, id); }, new Vector2(150, 24), rec.Row);"),
     ["G8-control"]),
    ("M9-q-cell-restored",
     lambda t: _sub(t, S, "        private static object SettingsDecorateRow(GameObject row, string key)\n        {\n",
                    "        private static object SettingsDecorateRow(GameObject row, string key)\n        {\n"
                    "            var q = UIFactory.CreateButton(key + \"_q\", row.transform, \"\", 14f, C_WHITE, C_BTN,\n"
                    "                () => SettingsSelectRec(settingsByKey[key]), new Vector2(26, 26));\n"),
     ["G1-q"]),
    ("M10-listener-invokes-without-the-gesture",
     lambda t: _sub(t, N, "if (h != null) h.FromButton(); };", "if (h != null && h.onClick != null) h.onClick(); };"),
     ["G10-listener", "G5-once"]),
    ("M11-createbutton-guarded-listener-restored",
     lambda t: _sub(t, N, "new object[]{ClickHandler.ButtonListener(go)}",
                    "new object[]{new UnityEngine.Events.UnityAction(()=>{if(ClickGuard.Claim(go))onClick();})}"),
     ["G10-listener", "G8-factory"]),
    ("M12-wirebutton-guarded-listener-restored",
     lambda t: _sub(t, N, "add.Invoke(ev, new object[] { ClickHandler.ButtonListener(btn) });",
                    "add.Invoke(ev, new object[] { (UnityEngine.Events.UnityAction)(() => onClick()) });"),
     ["G10-listener"]),
    ("M13-g7-ugui-after-the-pollers",
     lambda t: _sub(t, "NativeUI.SettingsDrive.cs", "() => DrvUgui(r.Row), uguiFirst: true);", "() => DrvUgui(r.Row));"),
     ["G11-g7"]),
    ("M14-drive-ignores-ugui-first",
     lambda t: _sub(t, N, "                if (uguiFirst && released != null) released();\n", ""),
     ["G11-drive"]),
    ("M15-sdr-cancel-shared-claim",
     lambda t: _sub(t, N, "                    if (Time.frameCount == sdrArmFrame) return;   // the arming gesture's own frame (M1)\n"
                          "                    deleteArmed = false;\n                    dirty = true;",
                    "                    if (Time.frameCount == sdrArmFrame) return;   // the arming gesture's own frame (M1)\n"
                    "                    if (!ClickGuard.Claim()) return;\n"
                    "                    deleteArmed = false;\n                    dirty = true;"),
     ["G12-sdr-shared"]),
    ("M16-sdr-confirm-takes-the-arming-frame",
     lambda t: _sub(t, N, "                    if (Time.frameCount == sdrArmFrame) return;   // the arming gesture's own frame (M1)\n"
                          "                    var id = MatchTracker.LocalSteamId;",
                    "                    var id = MatchTracker.LocalSteamId;"),
     ["G12-sdr-frame"]),
    ("M17-release-ignores-the-identity",
     lambda t: _sub(t, N, "bool click = pressed && !dragged && SameTarget();", "bool click = pressed && !dragged;"),
     ["G5-release"]),
    ("M18-same-target-always-true",
     lambda t: _sub(t, N, "            return now == null || Equals(now.Identity, pressIdentity);", "            return true;"),
     ["G13-target"]),
    ("M19-press-records-no-identity",
     lambda t: _sub(t, N, "            pressBinding = GetComponentInParent<PoolBinding>(); pressIdentity = pressBinding != null ? pressBinding.Identity : null;\n", ""),
     ["G13-target"]),
    ("M20-the-r2-listener-submit-ignored",
     lambda t: _sub(t, N, "if (h != null) h.FromButton(); };", "if (h != null) h.Poll(); };"),
     ["G10-listener"]),
    ("M21-submit-path-removed",
     lambda t: _sub(t, N, "            if (up) return;                                // a left release: the pointer path, decided by Poll alone\n"
                          "            SubmitActivate();\n",
                    "            if (up) return;                                // a left release: the pointer path, decided by Poll alone\n"),
     ["G14-submit"]),
    ("M22-the-r3-h1-condition-restored",
     lambda t: _sub(t, N, "if (up) return;", "if (up && pointerDownInside) return;"),
     ["G14-submit"]),
    ("M23-submit-skips-the-modal-gate",
     lambda t: _sub(t, N, "            if (ModalBlockInput && (!bypassModalBlock || BypassSuspended)) return;\n            onClick.Invoke();\n",
                    "            onClick.Invoke();\n"),
     ["G14-submit"]),
    ("M24-the-seam-passes-mouse-up-without-refusing",
     lambda t: _sub(t, N, "if (drvBtnSet) { drvBtnSet = false; up = drvBtnUp; }", "if (drvBtnSet) { drvBtnSet = false; up = false; }"),
     ["G14-seam"]),
    ("M25-g12-witness-without-the-mouse-up",
     lambda t: _sub(t, "NativeUI.SettingsDrive.cs", "ClickHandler.DriveButtonFrame(true, () => DrvUgui(r.Row))",
                    "ClickHandler.DriveButtonFrame(false, () => DrvUgui(r.Row))"),
     ["G14-witness"]),
    ("M26-g12-bystander-released-off-the-row-again",
     lambda t: _sub(t, "NativeUI.SettingsDrive.cs", "ClickHandler.DriveGesture(o.Row.transform, away, inside,",
                    "ClickHandler.DriveGesture(o.Row.transform, away, away,"),
     ["G14-witness"]),
    ("M27-submit-from-a-disabled-handler",
     lambda t: _sub(t, N, "            if (rt == null || onClick == null || !isActiveAndEnabled) return;\n",
                    "            if (rt == null || onClick == null || !gameObject.activeInHierarchy) return;\n"),
     ["G14-submit"]),
    ("C0-comment-only-control",
     lambda t: _sub(t, S, "        private static void SettingsRowClicked(SettingsRowRec rec)\n",
                    "        // comment only: case SettingsKind.Slider: break; key + \"_q\"; SettingsSelectRec(rec);\n"
                    "        /* if (c == transform) return false; */\n"
                    "        private static void SettingsRowClicked(SettingsRowRec rec)\n"),
     []),
)


def test_ask10_the_row_click_contract_holds_on_this_tree():
    assert check(TEXTS) == []


def test_masking_blanks_comments_and_literals():
    code, lits = mask('a(); // b()\n/* c() */ d("e()", \'{\', $"x{f("}")}y", @"g""}");\n')
    assert "b()" not in code and "c()" not in code and "e()" not in code
    assert "b()" not in lits and "c()" not in lits and '"e()"' in lits
    assert code.count("(") == code.count(")") and "{" not in code and "}" not in code
    assert len(code) == len(lits)


def _bind_mutants():
    """One mutant per pooled fill route (SETTINGS-R2 H2): each PoolBinding.Bind
    call in the plugin, removed alone, turns exactly G13-bind red."""
    out = []
    for name in ("NativeUI.cs", "PlayerCardsUI.cs", "TitleLaddersUI.cs"):
        src = TEXTS[name]
        for k, m in enumerate(re.finditer(r" ?PoolBinding\.Bind\([^;]*\);", src)):
            a, b = m.span()
            out.append(("B%02d-unbound-%s-%d" % (len(out) + 1, name, k),
                        (lambda nm, a, b: lambda t: dict(t, **{nm: t[nm][:a] + t[nm][b:]}))(name, a, b),
                        ["G13-bind"]))
    return tuple(out)


BIND_MUTANTS = _bind_mutants()


def test_every_pooled_bind_has_its_route_mutant():
    assert len(BIND_MUTANTS) == POOLED_BINDS


@pytest.mark.parametrize("case", MUTANTS + BIND_MUTANTS, ids=[m[0] for m in MUTANTS + BIND_MUTANTS])
def test_ask10_each_mutation_gives_its_exact_diagnostic_set(case):
    cid, mutate, expected = case
    mutated = mutate(TEXTS)
    assert mutated != TEXTS, cid
    assert codes(check(mutated)) == sorted(expected), (cid, check(mutated))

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
  the up edge; the class invokes onClick at two sites: GestureRelease, gated
  on an undragged press and eligibility, and SubmitActivate, reached only
  from a frame with no left release (G14); GesturePress never invokes;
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
* G10 (H1) the uGUI Button half acts only through its handler:
  ButtonListener calls the handler's FromButton, which runs Poll and, only
  in a frame with no left release, SubmitActivate (G14); CreateButton,
  AddClick and WireButton each register exactly that listener on the Button;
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
* G13 (H2, SETTINGS-R3 M3) the press records the nearest PoolBinding and
  its identity, SameTarget compares them at the release, and the DERIVED
  census (its rules are stated at the census code below; it names no plugin
  method, row type or field) resolves every Button listener registration
  (G10-census), every click callback site and every pooled read it makes
  (G13-census), proves a PoolBinding.Bind on every writer path of each
  pooled read (G13-bind), and equals an independent token count of the
  callback sites (G13-count); anything the census cannot resolve - an
  alias, a receiver, a write, an overload - is REJECTED, never dropped
  (R4 H2; on this tree 0 rejected, test_census_resolves_everything);
* G18-target (R4 H1) every pooled control's binding identity carries the
  complete target its release acts on - each datum the callback reads,
  bound after its write in the same writer - or the callback refuses a
  target that moved since the paint;
* G7-guardkey (R3 M1) no parameterless ClickGuard.Claim call and no such
  overload: every claim names the control's own GameObject;
* G15-life (R3 M2) a disable keeps the press; an enable voids it unless
  the button is held and the disable was in the same frame; CarryPress
  moves a press to the handler a swap shows (witnesses g13b, g14, g15);
* G16 (R3 M2) RefreshLiveSeries defers its rebuild while a press is held
  under it (G16-live); the player-card tile's face/text swap carries the
  press (G16-tile, witness g16); every loop that hides a whole row list
  is re-shown ON THE SAME RECEIVER in the same synchronous body (no yield,
  async, coroutine start or Invoke between, not inside a lambda), deferred
  under a held press and then so re-shown, or retired with its block
  (G16-sameframe, R4 H3); R5 H3: only a re-show that EXECUTES counts
  (no lambda of either form, no constant-false or exclusive arm, through
  every callee), and each of the ten families carries its disposition by
  name (test_same_frame_families_each_have_their_disposition);
* G18-target, R5 H1: a reusable control executes its bound operation
  snapshot or refuses - each cache read an operating callee makes is a
  lookup keyed by a bound value, every other bound value is refused on
  against the derived result, derived targets are selected by bound
  values only, and WireButton binds its control to its whole operation
  before it replaces the callback;
* G20-flush (R4 M1) a release is decided before any repaint:
  FlushRelease polls every active pressed handler over a snapshot, Tick
  and RefreshLiveSeries and the tile swaps call it first, and the
  live-press set is kept at exactly its maintenance points (witness g20,
  in-game only);
* G17-registry (R3 M4) every settings-drive dispatch arm is an accepted
  scenario id (SettingsDriveScenarios or SettingsDriveNamed) and back.

Each mutation (#391) is asserted by its EXACT diagnostic set (the set of
gate codes equals the expected set), and a comment-only control stays green.
"""
from __future__ import annotations

import bisect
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
    "WireButton": r"private static void WireButton\(GameObject btn, object op, Action onClick\)",
    "FromButton": r"internal void FromButton\(\)",
    "Submit": r"private void SubmitActivate\(\)",
    "G11": r"private static IEnumerator DriveG11\(\)",
    "G12": r"private static IEnumerator DriveG12\(\)",
    "G13": r"private static IEnumerator DriveG13\(\)",
    "Seam": r"internal static bool DriveButtonFrame\(bool mouseUp, System\.Func<bool> invokeButton\)",
    "OnDisable": r"private void OnDisable\(\)",
    "OnEnable": r"private void OnEnable\(\)",
    "Carry": r"internal static void CarryPress\(GameObject from, GameObject to, System\.Action swap\)",
    "SameDisplay": r"private bool SameDisplay\(\)",
    "Motion": r"internal static GameObject CreateMotionOverlay\(GameObject face\)",
    "Held": r"internal static bool PressHeldUnder\(Transform root\)",
    "Flush": r"internal static void FlushRelease\(\)",
    "OnDestroy": r"private void OnDestroy\(\)",
    "Clear": r"private void ClearPress\(\)",
    "Tick": r"public static void Tick\(\)",
    "Live": r"private static void RefreshLiveSeries\(\)",
    "ShowFace": r"private static void ShowTileFace\(Tile t, Sprite spr\)",
    "ShowText": r"private static void ShowTileText\(Tile t\)",
    "FillTile": r"private static void FillTile\(Tile t, ApiClient\.PcPrint p, int dupes, string\[\] dupeIds\)",
}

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
    if relb is None or "bool click = pressed && !dragged && SameTarget() && SameDisplay();" not in relb \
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
    # G13 (R2 H2, R3 M3) the derived census: every registration and every
    # callback site resolved, every pooled read bound on each writer path
    tree = tree_of(texts)
    regs, rrej, _rtok = registrations(tree)
    for code_, msg in rrej:
        bad(code_, msg)
    res = pooled(tree, skip_site=CENSUS_SKIP[0])
    for code_, msg in res["rej"]:
        bad(code_, msg)
    if res["sites"] != res["tokens"]:
        bad("G13-count", "the callback census lists %d sites, the independent token count is %d"
            % (res["sites"], res["tokens"]))
    # G18-target (R4 H1) each pooled control bound by its complete target
    for code_, msg in target_problems(tree, res):
        bad(code_, msg)

    # G7-guardkey (R3 M1) no parameterless ClickGuard claim anywhere
    for name in sorted(masked):
        mc = masked[name][0]
        for m in re.finditer(r"\bClickGuard\s*\.\s*Claim\s*\(\s*(?:null\s*)?\)", mc):
            bad("G7-guardkey", "%s:%d a parameterless ClickGuard.Claim" % (name, mc.count("\n", 0, m.start()) + 1))
    if re.search(r"\bstatic\s+bool\s+Claim\s*\(\s*\)", nui):
        bad("G7-guardkey", "ClickGuard declares a parameterless Claim overload")

    # G15-life (R3 M2) the press outlives a disable; an enable voids it
    # unless the button is held and the disable was in the same frame
    # (R4 M1) and keeps it at a same-frame enable in the frame of its release
    if norm(inner("OnDisable")) != "disabledFrame = Time.frameCount; drvRelease = false;" \
            or "bool driven = Time.unscaledTime < drivenUntil; bool held = driven || Input.GetMouseButton(0); " \
               "bool releasedNow = !driven && Input.GetMouseButtonUp(0); " \
               "if (disabledFrame != Time.frameCount || (!held && !releasedNow)) { ClearPress(); return; }" \
               not in norm(inner("OnEnable")) \
            or "b.drivenUntil = a.drivenUntil; b.disabledFrame = Time.frameCount;" not in norm(inner("Carry")) \
            or not norm(inner("Carry") or "").endswith("a.ClearPress();"):
        bad("G15-life", "OnDisable clears the press, OnEnable keeps a press across a release it missed or a "
                        "later-frame enable, or CarryPress does not move the press")

    # G16 (R3 M2) the renderers
    lvb = span(nui, SIG["Live"]) or ""
    dfr = "if (liveBetsContainer != null && ClickHandler.PressHeldUnder(liveBetsContainer.transform)) return;"
    hide = "foreach (var g in liveBetRowPool) g.SetActive(false);"
    if dfr not in lvb or hide not in lvb or lvb.find(dfr) > lvb.find(hide) \
            or "if (h.isActiveAndEnabled && h.pressed && (Time.unscaledTime < h.drivenUntil || Input.GetMouseButton(0) " \
               "|| Input.GetMouseButtonUp(0))) return true;" not in norm(inner("Held")):
        bad("G16-live", "RefreshLiveSeries does not defer its rebuild while a handler under the list holds a press")
    pcu = masked.get("PlayerCardsUI.cs", ("", ""))[0]
    sf, stx = norm(span(pcu, SIG["ShowFace"])), norm(span(pcu, SIG["ShowText"]))
    if "ClickHandler.FlushRelease(); ClickHandler.CarryPress(t.textBlock, t.face, () => { t.face.SetActive(true); " \
            "if (t.textBlock != null) t.textBlock.SetActive(false); PlaceTopCard(t); });" not in sf \
            or not stx.startswith("ClickHandler.FlushRelease(); ClickHandler.CarryPress(t.face, t.textBlock, () => { if (t.face != null)") \
            or not stx.endswith("PlaceTopCard(t); });"):
        bad("G16-tile", "a tile face/text swap does not carry the press to the shown handler before its SetActive calls")
    hides, problems = same_frame_problems(tree)
    for problem in problems:
        bad("G16-sameframe", problem)

    # G20-flush (R4 M1) the release frame: FlushRelease polls every active
    # handler holding a press in a frame with a release (a snapshot, the
    # destroyed and inactive skipped and removed); Tick calls it first and
    # RefreshLiveSeries before its deferral; the set is kept at exactly its
    # maintenance points (add: press, CarryPress, a press-keeping enable;
    # remove: release, clear, OnDestroy and the flush's own pruning)
    flb = norm(inner("Flush") or "")
    chb = span(nui, SIG["ClickHandler"]) or ""
    tkb = norm(span(nui, SIG["Tick"]) or "")
    if "foreach (var h in new List<ClickHandler>(livePresses))" not in flb \
            or "if (h == null || !h.isActiveAndEnabled || !h.pressed) { livePresses.Remove(h); continue; }" not in flb \
            or "bool driven = Time.unscaledTime < h.drivenUntil; if (driven ? h.drvRelease : realUp) h.Poll();" not in flb \
            or "bool realUp = Input.GetMouseButtonUp(0);" not in flb:
        bad("G20-flush", "FlushRelease does not poll every active pressed handler in a release frame over a snapshot")
    if not tkb.startswith("ClickHandler.FlushRelease(); SettingsDriveTick();"):
        bad("G20-flush", "NativeUI.Tick does not call ClickHandler.FlushRelease before anything else")
    lvn = norm(lvb)
    lvf, lvh = lvn.find("ClickHandler.FlushRelease();"), lvn.find("ClickHandler.PressHeldUnder(")
    if lvf < 0 or (lvh >= 0 and lvh < lvf):
        bad("G20-flush", "RefreshLiveSeries does not flush the release before its deferral")
    adds = re.findall(r"\blivePresses\s*\.\s*Add\s*\(\s*(\w+)\s*\)", chb)
    rems = re.findall(r"\blivePresses\s*\.\s*Remove\s*\(\s*(\w+)\s*\)", chb)
    if "livePresses.Add(this);" not in norm(inner("Press") or "") or "livePresses.Add(b);" not in norm(inner("Carry") or "") \
            or "livePresses.Add(this);" not in norm(inner("OnEnable") or "") \
            or "livePresses.Remove(this);" not in norm(inner("Release") or "") \
            or "livePresses.Remove(this);" not in norm(inner("Clear") or "") \
            or norm(inner("OnDestroy") or "") != "livePresses.Remove(this);" \
            or sorted(adds) != ["b", "this", "this"] or sorted(rems) != ["h", "this", "this", "this"]:
        bad("G20-flush", "the live-press set is not kept at exactly its maintenance points: adds %s, removes %s"
            % (adds, rems))

    # G21-digest (SETTINGS-R6, ruling ASK10-R6-A1): the release compares what
    # the row renders with what it rendered at the press. A pin of the four
    # load-bearing statements and of the seam's single writer; it checks
    # these texts and nothing else - the guarantee is the runtime
    # comparison, witnessed in the drive (d0-d9, h4a-h4d, dneg).
    sdb = norm(inner("SameDisplay") or "")
    cyb = norm(inner("Carry") or "")
    if "pressRoot = RowDigest.RootOf(this); pressDigest = RowDigest.Timed(pressRoot, out pressDigestN, out pressMicros);" \
            not in norm(pb or "") \
            or "var root = RowDigest.RootOf(this);" not in sdb \
            or "bool same = DriveSkipDisplay || (root == pressRoot && d == pressDigest && n == pressDigestN);" not in sdb \
            or not re.search(r"LastRefusal = same \? null : \"\s*\"; return same;$", sdb):
        bad("G21-digest", "the press does not record the row digest, or SameDisplay does not compare it at the release")
    if "bool click = pressed && !dragged && SameTarget() && SameDisplay();" not in norm(relb or ""):
        bad("G21-digest", "the release does not compare the display (SameDisplay) beside the identity")
    c1, c2, c3 = cyb.find("if (carry && !a.SameDisplay()) { a.ClearPress(); carry = false; }"), \
        cyb.find("if (swap != null) swap(); if (!carry) return;"), \
        cyb.find("b.pressRoot = RowDigest.RootOf(b); b.pressDigest = RowDigest.Timed(b.pressRoot, out b.pressDigestN, out b.pressMicros);")
    if not (0 <= c1 < c2 < c3):
        bad("G21-digest", "CarryPress does not compare the display before the swap and read the carried baseline after it")
    if "internal static bool DriveSkipDisplay { get; private set; }" not in norm(ch) \
            or "internal static void DriveSetSkipDisplay(bool on) { DriveSkipDisplay = on; }" not in norm(ch):
        bad("G21-digest", "DriveSkipDisplay is not a get-only property with its one setter method")
    for name in sorted(masked):
        mc = masked[name][0]
        for m in re.finditer(r"\bDriveSetSkipDisplay\s*\(", mc):
            if name == "NativeUI.cs" and cab[0] <= m.start() < cab[1] and \
                    mc[max(0, m.start() - 40):m.start()].rstrip().endswith("internal static void"):
                continue
            if name != "NativeUI.SettingsDrive.cs":
                bad("G21-digest", "%s:%d writes DriveSkipDisplay outside the settings drive"
                    % (name, mc.count("\n", 0, m.start()) + 1))
    sdm = masked.get("NativeUI.SettingsDrive.cs", ("", ""))[0]
    if "finally { ClickHandler.DriveSetSkipDisplay(false); }" not in norm(sdm) \
            or "ClickHandler.DriveSetSkipDisplay(false);" not in norm(span(sdm, r"private static void SettingsDriveFinish\(\)") or ""):
        bad("G21-digest", "the drive does not reset DriveSkipDisplay in a finally and at its end")
    # G21-volatile (SETTINGS-R6, ruling ASK10-R6-A1, condition E3): every
    # renderer the digest skips, by its marking statement, with what covers
    # the datum it would have shown (VOLATILE_SITES). A marking site not in
    # the table, or a table row with no site, is red.
    got = []
    for name in sorted(masked):
        mc = masked[name][0]
        for m in re.finditer(r"\bRowDigest\s*\.\s*Volatile\s*\(", mc):
            e = tree_of(texts).enclosing(name, m.start())
            got.append((name, e[1] if e else None, norm(mc[m.start():mc.find(";", m.start()) + 1])))
    want = sorted((f, meth, stmt) for (f, meth, stmt, _cover) in VOLATILE_SITES)
    if sorted(got) != want:
        bad("G21-volatile", "the digest's volatile marks are not exactly VOLATILE_SITES: %s"
            % sorted(set(got) ^ set(want)))

    # G17-registry (R3 M4) every drive dispatch arm is an accepted input and back
    arms, accepted = drive_registry(masked.get("NativeUI.SettingsDrive.cs", ("", ""))[1])
    if not arms:
        bad("G17-registry", "no settings-drive dispatch arm found")
    for x in sorted(arms ^ accepted):
        bad("G17-registry", "drive scenario %r is %s" % (x, "dispatched but not accepted" if x in arms
                                                          else "accepted but not dispatched"))
    return p


# SETTINGS-R6 condition E3: each renderer RowDigest skips, the statement
# marking it, and the binding or witness that covers the datum it would have
# shown. A renderer showing an operation's datum is never listed.
VOLATILE_SITES = (
    ("PlayerCardsUI.cs", "CreateTile", "RowDigest.Volatile(t.topBack);",
     "the top-card backing arrives asynchronously; the tile's binding is the print (PoolBinding t.root = print_id)"),
    ("PlayerCardsUI.cs", "CreateTile", "RowDigest.Volatile(t.topArt);",
     "the top-card art arrives asynchronously; the tile's binding is the print (PoolBinding t.root = print_id)"),
    ("PlayerCardsUI.cs", "CreateMotionOverlay", "RowDigest.Volatile(go);",
     "the motion overlay animates every tick; the tile's binding is the print; witness d9"),
    ("NativeUI.SettingsDrive.cs", "DrvCounterRow", "RowDigest.Volatile(DrvGo(cnt));",
     "witness d8 only (d8b: the same renderer unmarked is refused)"),
)


def codes(problems):
    return sorted(set(c for c, _ in problems))



# ---------------------------------------------------------------- the derived census (SETTINGS-R3 M3)
#
# Nothing below names a row type, a fill or a pooled field: every
# registration, alias, callback site, pooled read and writer is found in the
# masked plugin source, and a route the census cannot resolve is REJECTED (a
# problem code), never skipped. It names the three factories
# (CreateButton, AddClick, WireButton), ClickHandler.ButtonListener and two
# teardown idioms (the page rebuild, KillChildren). Operational definitions:
#
# * ADDER: `X = <expr>.GetMethod("AddListener"...)`; an ALIAS `Y = X;`
#   (transitive). Any use of an adder name other than its declaration, a
#   null test, an alias source or `X.Invoke(` is REJECTED, as is any direct
#   `.AddListener(` call. Each `X.Invoke(evt, new object[]{ARG})` is a
#   REGISTRATION resolved as F (ARG is `ClickHandler.ButtonListener(v)` and
#   the same method installs `.onClick = () => { if (ClickGuard.Claim(v))`),
#   V (ARG resolves to a method of a file with no ClickHandler: a vanilla
#   menu clone with one source) or E (a typed UnityAction<T> lookup: a value
#   event, not a click); anything else is REJECTED.
# * CALLBACK SITE: the callback argument of every CreateButton, AddClick and
#   WireButton call and the right side of every `.onClick =` assignment on a
#   ClickHandler, resolved as a lambda, a method group (captures nothing), a
#   local delegate (its initializer), or a parameter of a wrapper method
#   (resolved at each call of the wrapper, three levels); anything else is
#   REJECTED.
# * CAPTURED: a local or parameter of the registering method declared before
#   the site; a local's values are traced (`var row = F[e]` makes row an
#   indexed read of F).
# * PROVENANCE (SETTINGS-R5 H2, by data flow, never by the text of one
#   declaration): a local's provenance is the JOIN of every value it takes
#   in the block that declares it - its initializer and every later
#   `x = expr`, inside lambdas and loops included - and an `out x` argument
#   (an element of the receiver of TryGetValue; a TryParse is a number; any
#   other out is REJECTED). A local with no value the census can read is
#   REJECTED. A static PROPERTY is its backing store (`P => F`, `get =>
#   F`, `get { return F; }`, transitively); any other getter is REJECTED
#   wherever the property is read as a collection, and a member property is
#   the fields its getter names (an unreadable getter is REJECTED). A
#   collection-typed PARAMETER is what every caller passes in its place
#   (three levels of callers); an element-typed parameter is an object
#   reference fixed at the call, its fields read through MEM below. A
#   plugin CALL RESULT is the join of every return path of every overload
#   (two levels of callees). A lazy LINQ view over a static collection is
#   REJECTED. Anything past those depth limits is UNRESOLVED and therefore
#   REJECTED - never N.
# * POOLED READ, in the callback body and one level into each plugin method
#   it calls with a captured argument: IDX `F[e]` with F a static field and
#   e mentioning a captured name; MEM `v.m` with v captured and m a field of
#   v's class. A datum is POOLED when some method writes it: for F an
#   element write, a reassignment or a mutating call (Clear, Add, AddRange,
#   Insert, Remove, RemoveAt, RemoveAll, Sort, Reverse); a call on F of a
#   listed read-only method (_READS) is a read; any other method call on F
#   is REJECTED; for v's class C a write
#   `x.m =` with x of class C (or of unknown class when m is C's alone) in a
#   method other than the registering one. Writes inside the callback's own
#   body do not count (a control changing its own slot keeps its identity).
#   Not writers: a write that constructs the control's own data (a member
#   write or append in the registering method, or a member write on an
#   object created by `new` there or by a factory method returning `new`
#   on EVERY return path - SETTINGS-R5 H2: a GetOrCreate that can hand back
#   a pooled element is a refill, whatever else its body builds),
#   and writes in NativeUI.SettingsDrive.cs (the test seam G9 confines),
#   listed as drive writers. A member write on a receiver of unknown class
#   is REJECTED when the field belongs to a pooled read's class (engine
#   members such as name, enabled, transform are not plugin fields).
# * COVERED: a writer is covered when it binds the receiver it writes (a
#   PoolBinding.Bind whose arguments name the receiver: `t.print =` and
#   `Bind(t.root, ..)`; for an element or collection write of a static
#   list, any Bind in that writer itself, since its fill binds the row
#   controls it refills, never one in a caller), when it passes the
#   receiver to a method that binds the parameter it receives, when it is
#   a page build (every caller deactivates and destroys pageGO, then resets
#   pageBuilt, before calling it), or when every caller is covered for what
#   it passes in the receiver's place (six levels). A member write of null
#   whose receiver is deactivated before its block closes retires the row
#   (a hidden control takes no input; G15 voids its press). A pooled read
#   with an uncovered writer is REJECTED as G13-bind.
# * C (constructed per paint): a site whose method calls KillChildren(X)
#   before it and builds under X after, whose callback reads pooled data
#   only through captured locals (no IDX by name, no read of a view class,
#   one with a GameObject, Transform or RectTransform field): the control is
#   never refilled, its captured objects are fixed for its life, and a field
#   write on one changes that object's state, not which object it acts on.
# * RE-REGISTRATION: a WireButton call or raw `.onClick =` on a control the
#   method did not build (a parameter, or a local found on an existing
#   object), whose callback captures a local or parameter other than the
#   control, makes the method a writer of that control: it must be covered
#   for it, else G13-bind. A local's coverage may come from what its
#   initializer reads (`var b = row.transform.Find(..)` is covered by a
#   Bind naming row).

_MODS = r"(?:public|private|internal|protected|static|override|virtual|async|unsafe|extern|new|sealed|abstract|readonly|partial)"
_METHOD = re.compile(r"(?:\b%s\s+)+([\w<>\[\],.?]+(?:\s*<[^;{}()]*>)?)\s+(\w+)\s*(?:<[^;{}()]*>)?\s*\(([^;{}]*?)\)\s*(?:where\s[^{;]*)?\{" % _MODS)
_EXPR_METHOD = re.compile(r"(?:\b%s\s+)+([\w<>\[\],.?]+(?:\s*<[^;{}()]*>)?)\s+(\w+)\s*(?:<[^;{}()]*>)?\s*\(([^;{}]*?)\)\s*=>" % _MODS)
_LOCAL_FN = re.compile(r"(?<=[;{}])\s*(?:static\s+)?(void|bool|int|string|float|[A-Z][\w.]*(?:<[^<>;{}()]*>)?)\s+(\w+)\s*\(([^;{}()]*(?:\([^;{}()]*\)[^;{}()]*)*)\)\s*\{")
_CLASS = re.compile(r"\b(?:class|struct)\s+(\w+)[^{;]*\{")
_PROP = re.compile(r"(?:\b%s\s+)+([\w<>\[\],.?]+(?:\s*<[^;{}()=]*>)?)\s+(\w+)\s*(?:=>\s*()([^;]+);|\{\s*get\s*(?:=>\s*([^;]+);|\{\s*return\s+([^;]+);\s*\}|(?=\{)))" % _MODS)
_MUTATORS = ("Clear", "Add", "AddRange", "Insert", "Remove", "RemoveAt", "RemoveAll", "Sort", "Reverse")
_READS = ("Contains", "IndexOf", "ContainsKey", "TryGetValue", "ToArray", "GetRange", "Find", "Exists", "CopyTo",
          "GetEnumerator", "Equals", "GetHashCode", "ToString")
_KEYWORDS = set("if for foreach while switch catch using lock return new typeof sizeof nameof default when else do try "
                "var int string bool float long double object void null true false this base in out ref is as".split())


_BRACES = {}


def _brace_map(code):
    """{index of '{': index of its matching '}'} for masked code, one pass."""
    hit = _BRACES.get(id(code))
    if hit is not None and hit[0] is code:
        return hit[1]
    out, stack = {}, []
    for m in re.finditer(r"[{}]", code):
        if m.group() == "{":
            stack.append(m.start())
        elif stack:
            out[stack.pop()] = m.start()
    if len(_BRACES) > 64:
        _BRACES.clear()
    _BRACES[id(code)] = (code, out)
    return out


def _brace_end(code, i):
    """Index of the '}' matching the '{' at i (masked code)."""
    return _brace_map(code).get(i, len(code))


_NL = {}


def _line(code, pos):
    """1-based line of pos in code, from a cached newline index."""
    hit = _NL.get(id(code))
    if hit is None or hit[0] is not code:
        if len(_NL) > 64:
            _NL.clear()
        hit = _NL[id(code)] = (code, [m.start() for m in re.finditer("\n", code)])
    return bisect.bisect_left(hit[1], pos) + 1


_INDEX = {}
_FILE_IDX = {}
_FLD = re.compile(r"[{};]")


class Tree(object):
    """Per-text index of a plugin tree: methods, classes, fields."""

    def __init__(self, texts):
        self.texts = texts
        self.code = {n: mask(s)[0] for n, s in texts.items()}
        self.lits = {n: mask(s)[1] for n, s in texts.items()}
        self.methods = []        # (file, name, ret, params, a, b): body is code[a:b]
        self.classes = {}        # class name -> {field: type}
        self.static_fields = {}  # name -> type
        self.props = {}          # SETTINGS-R5 H2: property name -> [(file, class, static, getter expression or None)]
        for n, code in sorted(self.code.items()):
            key = (n, code)
            hit = _FILE_IDX.get(key)
            if hit is None:
                hit = _FILE_IDX[key] = self._index_file(n, code)
            methods, classes, statics, props = hit
            self.methods.extend(methods)
            for cname, flds in classes:
                self.classes.setdefault(cname, {}).update(flds)
            self.static_fields.update(statics)
            for pn, pv in props:
                self.props.setdefault(pn, []).append(pv)
        self.by_name = {}
        for t in self.methods:
            self.by_name.setdefault(t[1], []).append(t)
        self.ranges = {}
        for t in self.methods:
            self.ranges.setdefault(t[0], []).append(t)
        for v in self.ranges.values():
            v.sort(key=lambda t: t[4])
        self.starts = {n: [t[4] for t in v] for n, v in self.ranges.items()}
        self.owners = {}
        for k, fs in self.classes.items():
            for f in fs:
                self.owners.setdefault(f, []).append(k)
        self._callers = {}
        self.class_spans = {}
        for n, code in self.code.items():
            sp = []
            for m in _CLASS.finditer(code):
                sp.append((m.end(), _brace_end(code, m.end() - 1), m.group(1)))
            self.class_spans[n] = sp

    def class_at(self, fname, pos):
        """The innermost class whose body holds pos, or None."""
        best = None
        for a, b, c in self.class_spans.get(fname, ()):
            if a <= pos < b and (best is None or a > best[0]):
                best = (a, c)
        return best[1] if best else None

    def _index_file(self, n, code):
        """(methods, [(class, fields)], static fields) of one masked file;
        memoised on its text, so a mutant re-indexes only the file it edits."""
        methods, classes, statics = [], [], {}
        for m in _EXPR_METHOD.finditer(code):
            name = m.group(2)
            if name in _KEYWORDS:
                continue
            a, depth, j = m.end(), 0, m.end()
            while j < len(code):
                c = code[j]
                if c in "([{":
                    depth += 1
                elif c in ")]}":
                    depth -= 1
                elif c == ";" and depth <= 0:
                    break
                j += 1
            methods.append((n, name, m.group(1), m.group(3), a, j, m.start()))
        for m in _LOCAL_FN.finditer(code):
            name = m.group(2)
            if name in _KEYWORDS or m.group(1) in _KEYWORDS - {"void", "bool", "int", "string", "float"}:
                continue
            a = m.end()
            b = _brace_end(code, a - 1)
            methods.append((n, name, m.group(1), m.group(3), a, b, m.start()))
        for m in _METHOD.finditer(code):
            name = m.group(2)
            if name in _KEYWORDS:
                continue
            a = m.end()
            b = _brace_end(code, a - 1)
            methods.append((n, name, m.group(1), m.group(3), a, b, m.start()))
        for m in _CLASS.finditer(code):
            a = m.end()
            b = _brace_end(code, a - 1)
            classes.append((m.group(1), self._fields(code, a, b, m.group(1), statics)))
        # SETTINGS-R5 H2: computed properties (a getter that evaluates an
        # expression; an auto-property `{ get; set; }` is a store, not one):
        # `T P => expr;`, `T P { get => expr; ...}`, `T P { get { return expr; } ...}`;
        # any other getter body is recorded with no expression (unresolvable)
        props = []
        for m in _PROP.finditer(code):
            if any(t[4] <= m.start() < t[5] for t in methods):
                continue
            expr = m.group(4) or m.group(5) or m.group(6)   # None: a getter body the census cannot read
            cname = None
            for a_, b_, c_ in [(k.end(), _brace_end(code, k.end() - 1), k.group(1)) for k in _CLASS.finditer(code)]:
                if a_ <= m.start() < b_:
                    cname = c_
            props.append((m.group(2), (n, cname, re.search(r"\bstatic\b", m.group(0)) is not None,
                                       expr.strip() if expr else None)))
        if len(_FILE_IDX) > 400:
            _FILE_IDX.clear()
        return methods, classes, statics, props

    def _fields(self, code, a, b, cname, statics):
        out, depth, start = {}, 0, a
        for m in _FLD.finditer(code, a, b):
            j, c = m.start(), m.group()
            if c == "{":
                if depth == 0:
                    if start is not None:
                        head = code[start:j].strip()
                        if head and "(" not in head and "=" not in head and not re.search(r"\b(?:class|struct|interface|enum|namespace)\b", head):
                            self._decl(head, out, statics)
                    start = None
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    start = j + 1
            elif depth == 0:
                if start is not None:
                    self._decl(code[start:j], out, statics)
                start = j + 1
        return out

    def _decl(self, stmt, out, statics):
        s = stmt.strip()
        if not s or "(" in s.split("=")[0] or re.search(r"\b(?:using|return|namespace|delegate|event)\b", s.split("=")[0]):
            return
        head = s.split("=")[0].strip()
        head = re.sub(r"^\[[^\]]*\]\s*", "", head)
        static = re.search(r"\bstatic\b|\bconst\b", head) is not None
        head = re.sub(r"\b%s\s+" % _MODS, "", head)
        head = re.sub(r"\bconst\s+", "", head)
        m = re.match(r"^(.+?)\s+(\w+(?:\s*,\s*\w+)*)$", head)
        if not m:
            return
        typ = re.sub(r"\s+", "", m.group(1))
        names = re.split(r"\s*,\s*", m.group(2))
        if "=" in s:
            # SETTINGS-R4 H2: the later declarators of `T a = x, b = y;`
            # (top-level commas after the first initializer)
            depth, start, rest = 0, 0, s[s.index("=") + 1:]
            parts = []
            for j, ch in enumerate(rest):
                if ch in "([{":
                    depth += 1
                elif ch in ")]}":
                    depth -= 1
                elif ch == "," and depth == 0:
                    parts.append(rest[start:j])
                    start = j + 1
            parts.append(rest[start:])
            for part in parts[1:]:
                pm = re.match(r"^\s*(\w+)\s*(?:=(?!=)|$)", part)
                if pm:
                    names.append(pm.group(1))
        for nm in names:
            out[nm] = typ
            if static:
                statics[nm] = typ

    def enclosing(self, fname, pos):
        """The innermost method whose body holds pos (None at class level)."""
        v = self.ranges.get(fname, ())
        i = bisect.bisect_right(self.starts.get(fname, ()), pos) - 1
        while i >= 0:
            t = v[i]
            if t[4] <= pos < t[5]:
                return t
            i -= 1
        return None

    def callers(self, name):
        """[(file, enclosing method, offset, '')] for each call of name(...)
        (a plain or member-qualified call), declarations excluded."""
        hit = self._callers.get(name)
        if hit is not None:
            return hit
        out = []
        rx = re.compile(r"%s\s*\(" % re.escape(name))
        decl = [(t[0], t[6], t[4]) for t in self.by_name.get(name, ())]
        for n, code in sorted(self.code.items()):
            for m in rx.finditer(code):
                if m.start() > 0 and (code[m.start() - 1].isalnum() or code[m.start() - 1] == "_"):
                    continue
                if any(f == n and h <= m.start() < a for f, h, a in decl):
                    continue
                if re.search(r"\bnew\s+$", code[max(0, m.start() - 8):m.start()]):
                    continue
                out.append((n, self.enclosing(n, m.start()), m.start(), ""))
        self._callers[name] = out
        return out


def tree_of(texts):
    key = tuple(sorted((n, id(s), len(s)) for n, s in texts.items()))
    t = _INDEX.get(key)
    if t is None:
        if len(_INDEX) > 8:
            _INDEX.clear()
        t = _INDEX[key] = Tree(texts)
    return t


def _elem(typ):
    m = re.match(r"^(?:List|IList|HashSet|Queue|Stack|IEnumerable|IReadOnlyList)<(\w+)>$", typ or "")
    if m:
        return m.group(1)
    m = re.match(r"^(\w+)\[\]$", typ or "")
    if m:
        return m.group(1)
    m = re.match(r"^Dictionary<[^,]+,(\w+)>$", typ or "")
    return m.group(1) if m else None


def _params(ptext):
    out = []
    for p in args_of(ptext) if ptext.strip() else []:
        p = re.sub(r"=.*$", "", p).strip()
        p = re.sub(r"^(?:this|ref|out|in|params)\s+", "", p)
        m = re.match(r"^(.+?)\s+(\w+)$", p)
        if m:
            out.append((re.sub(r"\s+", "", m.group(1)), m.group(2)))
    return out


_LOCAL = re.compile(r"(?:\b(var|[A-Z][\w.]*(?:<[^<>;=()]*(?:<[^<>;=()]*>)?[^<>;=()]*>)?(?:\[\])?|int|string|bool|float|long|double|object)\s+(\w+)\s*(=(?!=)|;|\bin\b))")


_DECLS = {}


def _decls(tree, encl):
    """[(offset, name, type or None, initializer or None)] for every local
    declared in the method body, computed once per method."""
    fname, _, _, ptext, a, b = encl[:6]
    code = tree.code[fname]
    key = (id(code), a)
    hit = _DECLS.get(key)
    if hit is not None and hit[0] is code:
        return hit[1]
    out = []

    def _init_end(j):
        depth = 0
        while j < b:
            c = code[j]
            if c in "([{":
                depth += 1
            elif c in ")]}":
                if depth == 0:
                    break
                depth -= 1
            elif c in ",;" and depth == 0:
                break
            j += 1
        return j

    for m in _LOCAL.finditer(code, a, b):
        typ, nm, how = m.group(1), m.group(2), m.group(3)
        if nm in _KEYWORDS or typ in ("return", "new", "else"):
            continue
        init = None
        t_ = None if typ == "var" else re.sub(r"\s+", "", typ)
        if how.startswith("="):
            j = _init_end(m.end())
            init = code[m.end():j].strip()
            out.append((m.start(), nm, t_, init))
            while j < b and code[j] == "," and t_ is not None:
                nx = re.compile(r"\s*(\w+)\s*=(?![=>])").match(code, j + 1)
                if not nx:
                    break
                k = _init_end(nx.end())
                out.append((nx.start(1), nx.group(1), t_, code[nx.end():k].strip()))
                j = k
            continue
        elif how == "in":
            j = code.find(")", m.end())
            init = "foreach:" + code[m.end():j].strip()
        out.append((m.start(), nm, t_, init))
    if len(_DECLS) > 20000:
        _DECLS.clear()
    _DECLS[key] = (code, out)
    return out


class _Locs(dict):
    """A locals map that knows its method and position (SETTINGS-R5 H2)."""
    encl = None
    upto = None


def _locals(tree, encl, upto):
    """{name: (type or None, initializer or None)} for the method's
    parameters and the locals declared before `upto` (the latest wins)."""
    out = _Locs()
    out.encl, out.upto = encl, upto
    for typ, nm in _params(encl[3]):
        out[nm] = (typ, None)
    for pos, nm, typ, init in _decls(tree, encl):
        if pos >= upto:
            break
        out[nm] = (typ, init)
    return out


def _ret_type(tree, init):
    """The declared return type of the last call in an initializer like
    `Name(...)` or `x.y.Name(...)`, when the plugin declares Name."""
    m = re.match(r"^(?:[\w.]+\.)?(\w+)\s*(?:<[^<>()]*>)?\s*\(", init)
    if m and tree.by_name.get(m.group(1)):
        return re.sub(r"\s+", "", tree.by_name[m.group(1)][0][2])
    return None


def _type_of(tree, name, locs, depth=0):
    """The declared or inferred type of a local, parameter or static field
    (a collection keeps its collection type)."""
    if depth > 4:
        return None
    if name not in locs:
        return tree.static_fields.get(name)
    typ, init = locs[name]
    if typ:
        return typ
    if not init:
        return None
    if init.startswith("foreach:"):
        coll = init[8:].strip()
        return _elem(_type_of_expr(tree, coll, locs, depth + 1) or "")
    t = _type_of_expr(tree, init, locs, depth + 1, calls_ok=False)
    if t:
        return t
    m = re.match(r"^new\s+([\w.]+(?:<[^<>()]*>)?(?:\[\])?)\s*[({\[]", init)
    if m:
        return m.group(1).split(".")[-1]
    m = re.match(r"^(\w+)\s*\[[^\[\]]*\]$", init)
    if m:
        return _elem(_type_of(tree, m.group(1), locs, depth + 1) or "")
    m = re.match(r"^\(\s*([A-Z][\w.]*)\s*\)\s*\w", init) or re.match(r"^[\w.]+\s+as\s+([A-Z]\w*)$", init)
    if m:
        return m.group(1).split(".")[-1]
    r = _ret_type(tree, init)
    if r:
        return r
    m = re.match(r"^(\w+)$", init)
    if m:
        return _type_of(tree, m.group(1), locs, depth + 1)
    return None


def _type_of_expr(tree, expr, locs, depth=0, calls_ok=True):
    """The type of a simple expression: a name, `a.b`, `a.b[i]`, `a[i]`,
    `Class.Member` (a static field or property)."""
    if depth > 5:
        return None
    expr = expr.strip()
    m = re.match(r"^(\w+)$", expr)
    if m:
        return _type_of(tree, m.group(1), locs, depth + 1)
    m = re.match(r"^(.+?)\s*\[[^\[\]]*\]$", expr)
    if m:
        return _elem(_type_of_expr(tree, m.group(1), locs, depth + 1) or "")
    m = re.match(r"^(\w+(?:\.\w+)*)\.(\w+)$", expr)
    if m:
        head, fld = m.group(1), m.group(2)
        owner = None
        if "." not in head and (head in locs or head in tree.static_fields):
            owner = _type_of(tree, head, locs, depth + 1)
        elif head.split(".")[-1] in tree.classes:
            owner = head.split(".")[-1]
        else:
            owner = _type_of_expr(tree, head, locs, depth + 1)
        if owner:
            return tree.classes.get(owner.split(".")[-1], {}).get(fld)
    return None


def _class_of(tree, name, locs, depth=0):
    """The class of an object-valued local: its type, generics stripped
    for nothing (a List stays a List, so its members are no plugin fields)."""
    if not name:
        return None
    t = _type_of(tree, name, locs, depth)
    if t is None:
        return None
    return t.split(".")[-1]


def _stmt_lhs(code, pos):
    s = max(code.rfind(";", 0, pos), code.rfind("{", 0, pos), code.rfind("}", 0, pos), code.rfind(")", 0, pos)) + 1
    return code[s:pos]


def registrations(tree):
    """(regs, rejected, token_counts): regs = [(file, line, class, detail)]."""
    regs, rej = [], []
    adders = {}   # name -> (file or None for a field, method tuple or None, typed)
    for n in sorted(tree.code):
        code, lits = tree.code[n], tree.lits[n]
        for m in re.finditer(r'"AddListener"', lits):
            s = max(code.rfind(";", 0, m.start()), code.rfind("{", 0, m.start()), code.rfind("}", 0, m.start())) + 1
            e = code.find(";", m.end())
            stmt = lits[s:e]
            mm = re.search(r"(\w+)\s*=(?![=>])\s*[\w.?()\s]*?GetMethod\(\s*\"AddListener\"", stmt)
            line = _line(code, m.start())
            if not mm:
                rej.append(("G10-census", "%s:%d an AddListener lookup the census cannot resolve" % (n, line)))
                continue
            typed = "UnityAction<" in stmt
            encl = tree.enclosing(n, m.start())
            local = re.search(r"\bvar\s+%s\b" % mm.group(1), stmt) is not None
            adders[(mm.group(1), n if local else None, encl[6] if (local and encl) else None)] = (n if local else None, encl if local else None, typed, n, line)
        for m in re.finditer(r"\.\s*AddListener\s*\(", code):
            rej.append(("G10-census", "%s:%d a direct AddListener call" % (n, _line(code, m.start()))))
    # aliases, transitively
    changed = True
    while changed:
        changed = False
        for key in list(adders):
            name, fn, _ = key
            encl = adders[key][1]
            for n in ([fn] if fn else sorted(tree.code)):
                code = tree.code[n]
                lo, hi = (encl[4], encl[5]) if encl else (0, len(code))
                # SETTINGS-R4 H2: an alias may name the adder qualified
                # (`UIFactory.mOnClickAdd`) and may be a local, a field or an
                # expression-bodied property; only a declared local of the
                # method stays scoped to it, every other alias is global
                for m in re.finditer(r"(?<![\w.])(?:\bvar\s+)?(\w+)\s*(?:=(?![=>])|=>)\s*(?:\w+\s*\.\s*)*%s\s*;"
                                     % re.escape(name), code[lo:hi]):
                    pos = lo + m.start(1)
                    e2 = tree.enclosing(n, pos)
                    is_local = e2 is not None and m.group(1) in _locals(tree, e2, pos + 1) \
                        and not re.search(r"=>\s*(?:\w+\s*\.\s*)*%s\s*;$" % re.escape(name), m.group(0))
                    k2 = (m.group(1), n if is_local else None, e2[6] if is_local else None)
                    if k2 not in adders:
                        adders[k2] = (n if is_local else None, e2 if is_local else None, adders[key][2], n,
                                      _line(code, pos))
                        changed = True
    invokes = 0
    for (name, _f, _h), (fn, encl, typed, dfile, dline) in sorted(adders.items(), key=lambda kv: (kv[0][0], kv[0][1] or '', kv[0][2] or 0)):
        files = [fn] if fn else sorted(tree.code)
        for n in files:
            code = tree.code[n]
            lo, hi = (encl[4], encl[5]) if encl else (0, len(code))
            # SETTINGS-R4 H2: every reference, qualified (`X.adder`) or not,
            # is a site; the qualifier is read off before the context tests
            for m in re.finditer(r"(?<!\w)%s\b" % re.escape(name), code[lo:hi]):
                p = lo + m.start()
                after = code[p + len(name):p + len(name) + 40]
                before = re.sub(r"(?:\w+\s*\.\s*)+$", "", code[max(0, p - 80):p])[-40:]
                line = _line(code, p)
                if re.match(r"\s*=(?![=>])", after) or re.match(r"\s*[!=]=\s*null", after) \
                        or re.search(r"null\s*[!=]=\s*$", before) or re.search(r"\bMethodInfo\s+(?:\w+\s*,\s*)*$", before) \
                        or re.match(r"\s*;", after) and re.search(r"=>?\s*$", before) \
                        or re.search(r"\bMethodInfo\s+\w+\s*,\s*$", before):
                    continue
                if re.match(r"\s*\??\s*\.\s*Invoke\s*\(", after):
                    invokes += 1
                    a = calls(code[p:], name + "?.Invoke" if re.match(r"\s*\?", after) else name + ".Invoke")
                    if not a:
                        a = calls(code[p:].replace("?.Invoke", ".Invoke", 1), name + ".Invoke")
                    parts = args_of(a[0]) if a else []
                    arr = parts[1] if len(parts) == 2 else ""
                    am = re.match(r"^new\s+object\s*\[\s*\]\s*\{\s*(.*?)\s*\}$", arr)
                    arg = am.group(1) if am else None
                    if typed:
                        regs.append((n, line, "E", name))
                        continue
                    if arg is None:
                        rej.append(("G10-census", "%s:%d %s.Invoke with an argument the census cannot read" % (n, line, name)))
                        continue
                    fm = re.match(r"^ClickHandler\.ButtonListener\(\s*(\w+)\s*\)$", arg)
                    reg_encl = tree.enclosing(n, p)
                    body = code[reg_encl[4]:reg_encl[5]] if reg_encl else ""
                    if fm:
                        v = fm.group(1)
                        if re.search(r"\.onClick\s*=\s*\(\s*\)\s*=>\s*\{\s*if\s*\(\s*ClickGuard\.Claim\(\s*%s\s*\)\s*\)" % v, body):
                            regs.append((n, line, "F", v))
                        else:
                            rej.append(("G10-census", "%s:%d ButtonListener(%s) without the guarded handler" % (n, line, v)))
                        continue
                    target = _delegate_target(tree, n, reg_encl, arg)
                    if target and not re.search(r"\bClickHandler\b", code) and \
                            any(t[0] == n for t in tree.by_name.get(target, ())):
                        regs.append((n, line, "V", target))
                    else:
                        rej.append(("G10-census", "%s:%d %s.Invoke registers %s, neither the gesture listener nor a "
                                                  "single-source method" % (n, line, name, norm(arg)[:60])))
                    continue
                rej.append(("G10-census", "%s:%d adder %s used outside a lookup, alias, null test or Invoke" % (n, line, name)))
    tokens = sum(len(re.findall(r'"AddListener"', tree.lits[n])) for n in tree.code)
    return regs, rej, {"lookups": tokens, "adders": len(adders), "invokes": invokes}


def _delegate_target(tree, n, encl, arg, depth=0):
    if depth > 3:
        return None
    m = re.match(r"^\(\s*UnityEngine\.Events\.UnityAction\s*\)\s*(\w+)$", arg) \
        or re.match(r"^new\s+UnityEngine\.Events\.UnityAction\s*\(\s*(\w+)\s*\)$", arg)
    if m:
        return m.group(1)
    m = re.match(r"^(\w+)$", arg)
    if not m:
        return None
    name = m.group(1)
    if any(t[0] == n for t in tree.by_name.get(name, ())):
        return name
    code = tree.code[n]
    lo = encl[4] if encl else 0
    dm = None
    for dm in re.finditer(r"\b%s\s*=(?![=>])\s*([^;]+);" % re.escape(name), code):
        pass
    if dm is None:
        return None
    return _delegate_target(tree, n, encl, dm.group(1).strip(), depth + 1)


_FACTORIES = (("CreateButton", 6), ("AddClick", 1), ("WireButton", 2))
_BIND = re.compile(r"\bPoolBinding\s*\.\s*Bind\s*\(")
_LAMBDA = re.compile(r"^\s*(?:\(\s*\)|\w+|\([^()]*\))\s*=>")


def _arg_spans(code, open_paren):
    """[(a, b)] spans of the top-level arguments of the call whose '(' is at open_paren."""
    out, depth, start = [], 0, open_paren + 1
    j = open_paren
    while j < len(code):
        c = code[j]
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth == 0:
                out.append((start, j))
                return out
        elif c == "," and depth == 1:
            out.append((start, j))
            start = j + 1
        j += 1
    return out


def _strip_span(code, a, b):
    while a < b and code[a].isspace():
        a += 1
    while b > a and code[b - 1].isspace():
        b -= 1
    return a, b


def callback_sites(tree):
    """[(file, offset, enclosing method, (a, b) span of the callback expression, origin)]."""
    out = []
    names = [f for f, _ in _FACTORIES]
    for fac, idx in _FACTORIES:
        decl = [(t[0], t[6], t[4]) for t in tree.by_name.get(fac, ())]
        rx = re.compile(r"%s\s*\(" % fac)
        for n, code in sorted(tree.code.items()):
            for m in rx.finditer(code):
                if m.start() > 0 and (code[m.start() - 1].isalnum() or code[m.start() - 1] == "_"):
                    continue
                if any(f == n and h <= m.start() < a for f, h, a in decl):
                    continue
                spans = _arg_spans(code, m.end() - 1)
                pick = None
                for (a, b) in spans:
                    nm = re.match(r"\s*onClick\s*:", code[a:b])
                    if nm:
                        pick = (a + nm.end(), b)
                        break
                if pick is None and len(spans) > idx and not re.match(r"\s*\w+\s*:", code[spans[idx][0]:spans[idx][1]]):
                    pick = spans[idx]
                encl = tree.enclosing(n, m.start())
                out.append((n, m.start(), encl, _strip_span(code, *pick) if pick else None, fac))
    for n, code in sorted(tree.code.items()):
        for m in re.finditer(r"(?<![\w.])\w+\s*\.\s*onClick\s*=(?![=>])", code):
            encl = tree.enclosing(n, m.start())
            if encl is not None and encl[1] in names:
                continue
            a, depth, j = m.end(), 0, m.end()
            while j < len(code):
                c = code[j]
                if c in "([{":
                    depth += 1
                elif c in ")]}":
                    if depth == 0:
                        break
                    depth -= 1
                elif c == ";" and depth == 0:
                    break
                j += 1
            out.append((n, m.start(), encl, _strip_span(code, a, j), "onClick="))
    return out


def site_token_count(tree):
    """The independent count the census must equal: factory call tokens plus
    raw `.onClick =` tokens outside the factories, less the declarations."""
    k = 0
    names = [f for f, _ in _FACTORIES]
    for n, code in tree.code.items():
        for fac in names:
            k += sum(1 for m in re.finditer(r"%s\s*\(" % fac, code)
                     if not (m.start() > 0 and (code[m.start() - 1].isalnum() or code[m.start() - 1] == "_")))
        for m in re.finditer(r"(?<![\w.])\w+\s*\.\s*onClick\s*=(?![=>])", code):
            e = tree.enclosing(n, m.start())
            k += 0 if (e is not None and e[1] in names) else 1
    return k - sum(len(tree.by_name.get(f, ())) for f in names)


def _top_ternary(expr):
    """(a, b, c): the then-branch span (a, b) and the else-branch start c of
    a top-level `cond ? x : y`, or None."""
    depth, qpos = 0, -1
    for i, ch in enumerate(expr):
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif depth == 0 and ch == "?" and qpos < 0 and expr[i + 1:i + 2] not in ("?", ".", "["):
            qpos = i
        elif depth == 0 and ch == ":" and qpos >= 0:
            return (qpos + 1, i, i + 1)
    return None


def _resolve(tree, n, encl, span, depth, out, rej, origin):
    """Append (file, encl, body span or None, kind, origin) for the callback expression at span."""
    code = tree.code[n]
    a, b = span
    expr = code[a:b]
    line = _line(code, a)
    if depth > 3:
        rej.append(("G13-census", "%s:%d a wrapper chain deeper than three levels" % (n, line)))
        return
    if expr == "null":
        return
    cm = re.match(r"^\(\s*(?:UnityEngine\.Events\.UnityAction|System\.Action|Action)\s*\)\s*\(", expr)
    if cm and expr.endswith(")"):
        _resolve(tree, n, encl, (a + cm.end(), b - 1), depth, out, rej, origin)
        return
    q = _top_ternary(expr)
    if q:
        _resolve(tree, n, encl, _strip_span(code, a + q[0], a + q[1]), depth, out, rej, origin)
        _resolve(tree, n, encl, _strip_span(code, a + q[2], b), depth, out, rej, origin)
        return
    lm = _LAMBDA.match(expr)
    if lm:
        out.append((n, encl, (a + lm.end(), b), "L", origin))
        return
    im = re.match(r"^(\w+)$", expr)
    if im and encl is not None:
        name = im.group(1)
        pnames = [p for _, p in _params(encl[3])]
        if name in pnames:
            k = pnames.index(name)
            for (cn, cencl, cp, _) in tree.callers(encl[1]):
                ccode = tree.code[cn]
                spans = _arg_spans(ccode, ccode.find("(", cp))
                pick = None
                for (x, y) in spans:
                    nm = re.match(r"\s*%s\s*:" % name, ccode[x:y])
                    if nm:
                        pick = (x + nm.end(), y)
                if pick is None and len(spans) > k and not re.match(r"\s*\w+\s*:", ccode[spans[k][0]:spans[k][1]]):
                    pick = spans[k]
                if pick is None:
                    # an optional callback left out registers nothing only
                    # when its default is null (SETTINGS-R4 H2: else REJECT)
                    pdef = [p_ for p_ in args_of(encl[3]) if re.search(r"\b%s\s*(?:=|$)" % name, p_.strip())]
                    if not pdef or not re.search(r"=\s*null\s*$", pdef[0].strip()):
                        rej.append(("G13-census", "%s:%d a call of %s leaves out callback %s whose default is not null"
                                    % (cn, _line(ccode, cp), encl[1], name)))
                    continue
                _resolve(tree, cn, cencl, _strip_span(ccode, *pick), depth + 1, out, rej, origin)
            return
        locs = _locals(tree, encl, a)
        if name in locs and locs[name][1] and not locs[name][1].startswith("foreach:"):
            init = locs[name][1]
            ia = code.rfind(init, encl[4], a)
            if ia >= 0:
                _resolve(tree, n, encl, (ia, ia + len(init)), depth + 1, out, rej, origin)
                return
        if tree.by_name.get(name) and name not in locs:
            out.append((n, encl, None, "M", origin))
            return
    rej.append(("G13-census", "%s:%d a callback the census cannot resolve: %s" % (n, line, norm(expr)[:70])))


def _static_name(tree, expr, locs):
    """The static field an expression names: `F` (not shadowed by a local)
    or `Class.F` (Class a plugin class), else None."""
    m = re.match(r"^(?:(\w+)\s*\.\s*)?(\w+)$", expr.strip())
    if not m:
        return None
    q, f = m.group(1), m.group(2)
    if q is None:
        hit = f if (f in tree.static_fields and f not in locs) else None
    else:
        hit = f if (q in tree.classes and f in tree.static_fields and q not in locs) else None
    return _store(tree, hit) if hit else None


def _store(tree, f, depth=0):
    """SETTINGS-R5 H2: a static property IS its backing store: `P =>
    F` (or `get { return F; }`) names F, transitively. A property whose
    getter is anything else is returned as itself, and every reader REJECTS
    a name that is still a computed property (_unresolved_prop)."""
    st = [p for p in tree.props.get(f, ()) if p[2]]
    if not st or depth > 4:
        return f
    expr = st[0][3]
    if expr is None or len(st) > 1:
        return f
    m = re.match(r"^(?:(\w+)\s*\.\s*)?(\w+)$", expr)
    if not m:
        return f
    q, g = m.group(1), m.group(2)
    if g in tree.static_fields and (q is None or q in tree.classes):
        return _store(tree, g, depth + 1)
    return f


def _unresolved_prop(tree, f):
    """True when f is a static computed property _store could not resolve."""
    return any(p[2] for p in tree.props.get(f, ()))


def _assigned(tree, encl, name, locs):
    """SETTINGS-R5 H2: every value the local `name` takes in its scope -
    its initializer and every later `name = expr` (inside lambdas and loops
    too) up to the end of the block that declares it; an `out name`
    argument contributes `out:<call receiver>`. None when the local has no
    declaration the census can read."""
    code = tree.code[encl[0]]
    decl = None
    for pos, nm, typ, init in _decls(tree, encl):
        if nm == name and (locs.upto is None or pos < locs.upto):
            decl = (pos, init)
    if decl is None:
        return None
    o, c = _g18_block(code, encl, decl[0])
    vals = [decl[1]] if decl[1] else []
    rx = re.compile(r"(?<![\w.])%s\s*(=(?![=>])|\+=|-=)" % re.escape(name))
    for m in rx.finditer(code, decl[0] + len(name), c):
        if m.group(1) != "=":
            continue
        j, depth = m.end(), 0
        while j < c:
            ch = code[j]
            if ch in "([{":
                depth += 1
            elif ch in ")]}":
                if depth == 0:
                    break
                depth -= 1
            elif ch in ";," and depth == 0:
                break
            j += 1
        vals.append(code[m.end():j].strip())
    for m in re.finditer(r"\b(?:out|ref)\s+%s\b" % re.escape(name), code[decl[0]:c]):
        k = decl[0] + m.start()
        call = re.search(r"((?:\w+\s*\.\s*)*\w+)\s*\.\s*(\w+)\s*\([^;]*$", code[max(o, k - 200):k])
        vals.append("out:%s.%s" % (norm(call.group(1)), call.group(2)) if call else "out:?")
    return vals


_COLL = re.compile(r"^(?:List|IList|HashSet|Queue|Stack|IEnumerable|IReadOnlyList|ICollection|Dictionary|IDictionary|"
                   r"SortedList|SortedDictionary)<|\[\]$")


def _prov(tree, name, locs, depth=0):
    """SETTINGS-R4 H2, the provenance of a captured local: ("elem", F) an
    element of the static collection F (`var x = F[i]`, `foreach (var x in
    F)`, through aliases); ("alias", F) the collection F itself (`var a =
    F`, `Class.F`); ("none", why) proven to hold neither (a `new`, a literal,
    a parameter, a member of another object); ("rej", why) unresolved -
    never a silent drop."""
    if depth > 4:
        return ("rej", "an alias chain deeper than four")
    if name not in locs:
        f = _static_name(tree, name, locs)
        if f and _unresolved_prop(tree, f):
            return ("rej", "%s is a property whose getter the census cannot resolve" % f)
        return ("alias", f) if f else ("rej", "%s is neither a local nor a static field" % name)
    encl = getattr(locs, "encl", None)
    if encl is None:
        return ("rej", "%s: a local whose method the census was not given" % name)
    pnames = [p for _, p in _params(encl[3])]
    vals = _assigned(tree, encl, name, locs)
    if vals is None and name in pnames:
        return _prov_param(tree, encl, name, locs, depth)
    if not vals:
        return ("rej", "%s: a local with no assignment the census can read" % name)
    # SETTINGS-R5 H2: the join of every value the local takes
    got = []
    for v in vals:
        p = _prov_value(tree, v, locs, depth)
        if p[0] == "rej":
            return p
        if p[0] != "none":
            got.append(p)
    if not got:
        return ("none", "every assignment is a fresh value or another object's member")
    if len(set(got)) > 1:
        return ("rej", "%s takes more than one collection: %s" % (name, sorted(set(got))))
    return got[0]


def _prov_param(tree, encl, name, locs, depth):
    """SETTINGS-R5 H2: a parameter of a collection type is what every
    caller passes in its place (three levels of callers; beyond that,
    unresolved, a REJECT). A parameter of an element type is an object
    reference fixed at the call: the object it names is the one the caller
    displayed, and its fields are read through the MEM rule."""
    typ = ([t for t, p in _params(encl[3]) if p == name] or [""])[0]
    if not _COLL.search(typ or ""):
        return ("none", "an element-typed parameter (its fields are MEM reads)")
    if depth > 2:
        return ("rej", "%s: a collection parameter beyond three levels of callers" % name)
    k = [p for _, p in _params(encl[3])].index(name)
    cs = tree.callers(encl[1])
    if not cs:
        return ("rej", "%s: a collection parameter of %s, which has no caller the census can read" % (name, encl[1]))
    got = []
    for (cn, cencl, cp, _) in cs:
        if cencl is None:
            return ("rej", "%s: a call of %s outside any method" % (name, encl[1]))
        ccode = tree.code[cn]
        spans = _arg_spans(ccode, ccode.find("(", cp))
        if k >= len(spans):
            continue                             # an optional argument left out: its default
        av = norm(ccode[spans[k][0]:spans[k][1]])
        av = re.sub(r"^(?:ref|out|in)\s+", "", av)
        p = _prov_value(tree, av, _locals(tree, cencl, cp), depth + 1)
        if p[0] == "rej":
            return p
        if p[0] != "none":
            got.append(p)
    if len(set(got)) > 1:
        return ("rej", "%s: callers pass more than one collection" % name)
    return got[0] if got else ("none", "every caller passes a fresh value")


_LINQ = ("Where", "Select", "OrderBy", "OrderByDescending", "ThenBy", "Skip", "Take", "Reverse", "Concat",
         "Distinct", "SelectMany", "Cast", "OfType", "AsEnumerable", "TakeWhile", "SkipWhile")


def _prov_value(tree, init, locs, depth):
    """The provenance of one value a local takes (see _prov)."""
    init = (init or "").strip()
    if init.startswith("foreach:"):
        coll = init[8:].strip()
        p = _prov(tree, coll, locs, depth + 1) if re.match(r"^(?:\w+\s*\.\s*)?\w+$", coll) else \
            _prov_value(tree, coll, locs, depth + 1)
        return ("elem", p[1]) if p[0] in ("alias", "elem") else p
    if init.startswith("out:"):
        recv = init[4:]
        m = re.match(r"^(.*)\.TryGetValue$", recv)
        if m:
            p = _prov_value(tree, m.group(1), locs, depth + 1)
            return ("elem", p[1]) if p[0] in ("alias", "elem") else p
        if re.match(r"^(?:\w+\.)*(?:int|float|double|long|bool)\.TryParse$|^(?:int|float|double|long)\.TryParse$", recv):
            return ("none", "a parsed number")
        return ("rej", "an out argument of %s" % recv)
    f = _static_name(tree, init, locs)
    if f:
        if _unresolved_prop(tree, f):
            return ("rej", "%s is a property whose getter the census cannot resolve" % f)
        return ("alias", f)
    m = re.match(r"^(\w+)$", init)
    if m:
        return _prov(tree, m.group(1), locs, depth + 1)
    m = re.match(r"^((?:\w+\s*\.\s*)?\w+)\s*\[[^\[\]]*\]$", init)
    if m:
        p = _prov(tree, m.group(1), locs, depth + 1) if "." not in m.group(1) or _static_name(tree, m.group(1), locs) \
            else ("none", "an element of another object's member")
        return ("elem", p[1]) if p[0] in ("alias", "elem") else p
    # a LINQ view over a static collection that is never materialised
    lm = re.match(r"^((?:\w+\s*\.\s*)?\w+)\s*\.\s*(\w+)\s*\(", init)
    if lm and lm.group(2) in _LINQ and _static_name(tree, lm.group(1), locs) \
            and not re.search(r"\.\s*(?:ToList|ToArray|ToDictionary|ToHashSet|Count|Any|First\w*|Last\w*|Sum|Max|Min)\s*\([^()]*\)\s*$", init):
        return ("rej", "a lazy view over the static %s" % lm.group(1))
    # a plugin call: the join of every return path of every overload
    cm = re.match(r"^(?:(?:[\w.]+)\s*\.\s*)?(\w+)\s*(?:<[^<>()]*>)?\s*\(", init)
    if cm and tree.by_name.get(cm.group(1)):
        sp = _arg_spans(init, cm.end() - 1)
        if sp and init[sp[-1][1]:].strip() == ")":
            return _prov_call(tree, cm.group(1), depth)
    if re.match(r"^(?:new\b|\$?\"|'|-?\d|true\b|false\b|null\b)", init) or \
            re.match(r"^\w+\s*\.\s*\w+(?:\s*\.\s*\w+)*$", init) or re.search(r"[-+*/%<>!=?:]", init) \
            and "[" not in init:
        return ("none", "a fresh value or another object's member")
    if re.match(r"^(?:[\w.]+\.)?\w+\s*(?:<[^<>()]*>)?\s*\([^\[\]]*\)$", init):
        return ("none", "a call result outside the plugin")
    return ("rej", "initializer %s" % norm(init)[:50])


def _prov_call(tree, name, depth):
    """SETTINGS-R5 H2: what a plugin method returns, over every return
    path of every overload (two levels of callees; beyond, a REJECT)."""
    if depth > 3:
        return ("rej", "a call of %s beyond two levels of callees" % name)
    got = []
    for t in tree.by_name.get(name, ()):
        if re.match(r"^(?:void|bool|int|float|double|long|string|object)$", re.sub(r"\s+", "", t[2] or "")):
            continue
        code = tree.code[t[0]]
        body = code[t[4]:t[5]]
        expr_bodied = t[5] < len(code) and code[t[5]:t[5] + 1] == ";" and not re.search(r"\breturn\b", body)
        rets = [body] if expr_bodied else []
        if not expr_bodied:
            for m in re.finditer(r"\breturn\b", body):
                j, d = m.end(), 0
                while j < len(body):
                    c = body[j]
                    if c in "([{":
                        d += 1
                    elif c in ")]}":
                        d -= 1
                    elif c == ";" and d <= 0:
                        break
                    j += 1
                rets.append((t[4] + m.end(), body[m.end():j]))
        cl = _locals(tree, t, t[5])
        for r in rets:
            if isinstance(r, tuple):
                cl = _locals(tree, t, r[0])
                r = r[1]
            p = _prov_value(tree, r, cl, depth + 1)
            if p[0] == "rej":
                return p
            if p[0] != "none":
                got.append(p)
    if len(set(got)) > 1:
        return ("rej", "%s returns more than one collection" % name)
    return got[0] if got else ("none", "%s returns fresh values" % name)


def _idx_source(tree, name, locs, depth=0):
    """F when the captured local is, transitively, an element of the static field F."""
    p = _prov(tree, name, locs, depth)
    return p[1] if p[0] == "elem" else None


def _reads(tree, body, cap, locs, rej, where):
    """({F}, {(C, m)}): the pooled-read candidates in body for the captured names cap."""
    idx, mem = set(), set()
    capn = set(cap)
    for m in re.finditer(r"(?<![\w.])((?:\w+\s*\.\s*)?\w+)\s*\[([^\[\]]*)\]", body):
        f, e = m.group(1), m.group(2)
        sf = _static_name(tree, f, locs)
        if sf and (set(re.findall(r"\w+", e)) & capn):
            if _unresolved_prop(tree, sf):
                rej.append(("G13-census", "%s: %s, a property whose getter the census cannot resolve" % (where, sf)))
                continue
            idx.add(sf)
            continue
        # SETTINGS-R4 H2: an indexed captured local is a read of the
        # collection it aliases (or holds an element of); unresolved = REJECT
        if "." not in f and f in capn:
            p = _prov(tree, f, locs)
            if p[0] in ("alias", "elem"):
                idx.add(p[1])
            elif p[0] == "rej":
                rej.append(("G13-census", "%s: an indexed captured local %s whose provenance the census cannot "
                                          "resolve (%s)" % (where, f, p[1])))
    for v in sorted(capn):
        src = _idx_source(tree, v, locs)
        if src:
            idx.add(src)
        c = _class_of(tree, v, locs)
        for m in re.finditer(r"(?<![\w.])%s\s*\.\s*(\w+)\b(?!\s*\()" % re.escape(v), body):
            fld = m.group(1)
            owners = list(tree.owners.get(fld, ()))
            cp = [p for p in tree.props.get(fld, ()) if not p[2] and (c is None or p[1] == c)]
            if cp:
                # SETTINGS-R5 H2: a member property is the fields its getter reads
                if len(cp) > 1 or cp[0][3] is None:
                    rej.append(("G13-census", "%s: %s.%s, a property whose getter the census cannot resolve"
                                % (where, v, fld)))
                    continue
                pc = cp[0][1]
                for g in sorted(set(re.findall(r"(?<![\w.])([A-Za-z_]\w*)\b(?!\s*\()", cp[0][3]))):
                    if g in tree.classes.get(pc, {}) and not any(not p[2] and p[1] == pc for p in tree.props.get(g, ())):
                        mem.add((pc, g))
                    elif g in tree.classes.get(pc, {}):
                        rej.append(("G13-census", "%s: %s.%s reads the property %s in turn" % (where, v, fld, g)))
                continue
            if c and fld in tree.classes.get(c, {}):
                mem.add((c, fld))
            elif c is None and len(owners) == 1:
                mem.add((owners[0], fld))
            elif c is None and len(owners) > 1:
                rej.append(("G13-census", "%s: %s.%s, a receiver of unknown class whose field %d classes declare"
                            % (where, v, fld, len(owners))))
    return idx, mem


def _expand(tree, body, cap, locs, rej, where):
    """The callback body's reads plus one level into each plugin method it
    calls with a captured argument (the callee's parameter stands for it)."""
    idx, mem = _reads(tree, body, cap, locs, rej, where)
    capn = set(cap)
    for m in re.finditer(r"(?<![\w.])(\w+)\s*\(", body):
        name = m.group(1)
        if name in _KEYWORDS or not tree.by_name.get(name):
            continue
        spans = _arg_spans(body, m.end() - 1)
        argv = [body[x:y].strip() for x, y in spans]
        if not any(set(re.findall(r"\w+", av)) & capn for av in argv):
            continue
        if not any(len(_params(t[3])) >= len([x for x in argv if x]) for t in tree.by_name[name]):
            rej.append(("G13-census", "%s: a call of %s with captured arguments no overload takes" % (where, name)))
        for t in tree.by_name[name]:
            ps = _params(t[3])
            if len(ps) < len([x for x in argv if x]):
                continue
            cbody = tree.code[t[0]][t[4]:t[5]]
            ccap = {}
            for k, av in enumerate(argv):
                if k >= len(ps) or not (set(re.findall(r"\w+", av)) & capn):
                    continue
                ptype, pname = ps[k]
                src = av if av in locs else None
                cls = _class_of(tree, src, locs) if src else None
                ccap[pname] = (cls or ptype, None)
                if src and _idx_source(tree, src, locs):
                    idx.add(_idx_source(tree, src, locs))
            if not ccap:
                continue
            cl2 = _locals(tree, t, t[5])
            cl2.update(ccap)
            i2, m2 = _reads(tree, cbody, ccap, cl2, rej, where + " via " + name)
            idx |= i2
            mem |= m2
    return idx, mem


_ENGINE = ("name", "enabled", "tag", "layer", "hideFlags", "isActiveAndEnabled", "transform", "gameObject")


def _writers(tree, bodies, idx, mem, rej):
    """{datum: [(file, writer method, line, kind, receiver text, offset)]}
    for the pooled data read; kind is elem, assign, grow (Add/AddRange),
    mutate (the other mutators) or member. Memoised per datum on the tree,
    with the datum's rejections (SETTINGS-R4 H2: a cache hit replays them,
    so a second census on one tree drops nothing)."""
    cache = tree.__dict__.setdefault("_wcache", {})
    out = {}
    for f in sorted(idx):
        key = ("F", f)
        if key in cache:
            rej.extend(cache[key][1])
        else:
            mark = len(rej)
            ws = []
            rx = re.compile(r"%s\s*(?:(\[[^\[\]]*\])\s*(?:=(?![=>])|\+=|-=)|=(?![=>])|\.\s*(\w+)\s*\()" % re.escape(f))
            for n, code in sorted(tree.code.items()):
                for m in rx.finditer(code):
                    if m.start() > 0 and (code[m.start() - 1].isalnum() or code[m.start() - 1] == "_"):
                        continue
                    if m.start() > 0 and code[m.start() - 1] == ".":
                        # a member of an object, not the static; `Class.F`
                        # (Class a plugin class) is the static (SETTINGS-R4 H2)
                        qm = re.search(r"(?<![\w.])(\w+)\s*\.$", code[max(0, m.start() - 60):m.start()])
                        if not qm or qm.group(1) not in tree.classes:
                            continue
                    w = tree.enclosing(n, m.start())
                    line = _line(code, m.start())
                    meth = m.group(2)
                    if meth is not None and meth in _READS:
                        continue
                    if meth is not None and meth not in _MUTATORS:
                        rej.append(("G13-census", "%s:%d %s.%s(), a call on pooled data the census cannot classify"
                                    % (n, line, f, meth)))
                        continue
                    if w is None or any(n == bn and ba <= m.start() < bb for bn, ba, bb in bodies):
                        continue
                    if f in _locals(tree, w, m.start() + 1):
                        continue
                    kind = "elem" if m.group(1) else ("assign" if meth is None else
                                                      ("grow" if meth in ("Add", "AddRange") else "mutate"))
                    ws.append((n, w, line, kind, f + (m.group(1) or ""), m.start()))
            cache[key] = (ws, rej[mark:])
        out[key] = cache[key][0]
    for (c, fld) in sorted(mem):
        key = ("M", c, fld)
        if key in cache:
            rej.extend(cache[key][1])
        else:
            mark = len(rej)
            ws = []
            owners = list(tree.owners.get(fld, ()))
            rx = re.compile(r"%s\s*(?:=(?![=>])|\+=|-=|\+\+|--)" % re.escape(fld))
            for n, code in sorted(tree.code.items()):
                for m in rx.finditer(code):
                    d = m.start()
                    if d > 0 and (code[d - 1].isalnum() or code[d - 1] == "_"):
                        continue
                    while d > 0 and code[d - 1].isspace():
                        d -= 1
                    if d == 0 or code[d - 1] != ".":
                        # SETTINGS-R4 H2: a bare write inside class c's own
                        # method is a member write on this object
                        w = tree.enclosing(n, m.start())
                        if w is None or any(n == bn and ba <= m.start() < bb for bn, ba, bb in bodies) \
                                or fld in _locals(tree, w, m.start() + 1) or tree.class_at(n, m.start()) != c:
                            continue
                        if fld in tree.static_fields and tree.classes.get(c, {}).get(fld) is None:
                            continue
                        ws.append((n, w, _line(code, m.start()), "member", "this", m.start()))
                        continue
                    k = d - 1
                    while k > 0 and code[k - 1].isspace():
                        k -= 1
                    rm = re.search(r"(?<![\w.])(\w+)$", code[max(0, k - 80):k])
                    im = re.search(r"(?<![\w.])(\w+\s*\[[^\[\]]*\])$", code[max(0, k - 120):k])
                    if not rm and not im:
                        # SETTINGS-R4 H2: a member-chain receiver (`m.Combat.Title =`)
                        # is typed through its chain; any other receiver (a call
                        # result, a cast) on a field class c declares is a REJECT
                        w0 = tree.enclosing(n, m.start())
                        if w0 is None or fld in _ENGINE or c not in owners \
                                or any(n == bn and ba <= m.start() < bb for bn, ba, bb in bodies):
                            continue
                        cm = re.search(r"(?<![\w.])(\w+(?:\s*\.\s*\w+)+)$", code[max(0, k - 120):k])
                        ct = _type_of_expr(tree, norm(cm.group(1)), _locals(tree, w0, m.start())) if cm else None
                        ct = ct.split(".")[-1] if ct else None
                        if ct == c:
                            ws.append((n, w0, _line(code, m.start()), "member", norm(cm.group(1)), m.start()))
                        elif ct is None:
                            rej.append(("G13-census", "%s:%d a write of .%s on a receiver the census cannot read"
                                        % (n, _line(code, m.start()), fld)))
                        continue
                    w = tree.enclosing(n, m.start())
                    if w is None or any(n == bn and ba <= m.start() < bb for bn, ba, bb in bodies):
                        continue
                    line = _line(code, m.start())
                    recv = rm.group(1) if rm else None
                    locs = _locals(tree, w, m.start())
                    rc = _class_of(tree, recv, locs) if recv else None
                    if rc is None and im:
                        fm = re.match(r"^(\w+)", im.group(1))
                        coll = fm.group(1) if fm else None
                        rc = _elem(_type_of(tree, coll, locs) or "") if coll else None
                    rtext = norm(im.group(1)) if im else recv
                    if rc == c or (rc is None and owners == [c]):
                        ws.append((n, w, line, "member", rtext, m.start()))
                    elif rc is None and c in owners and fld not in _ENGINE:
                        rej.append(("G13-census", "%s:%d a write of .%s on a receiver of unknown class" % (n, line, fld)))
            cache[key] = (ws, rej[mark:])
        out[key] = cache[key][0]
    return out


def _bind_calls(tree, w):
    """The argument texts of every PoolBinding.Bind call in method w."""
    code = tree.code[w[0]]
    out = []
    for m in _BIND.finditer(code, w[4], w[5]):
        a = _arg_spans(code, m.end() - 1)
        out.append(" ".join(norm(code[x:y]) for x, y in a))
    return out


def _base(recv):
    m = re.match(r"\s*(\w+)", recv or "")
    return m.group(1) if m else None


def _binds_recv(tree, w, recv, any_bind=False):
    """w binds the written receiver: a PoolBinding.Bind call in w whose
    arguments name the receiver's base identifier (`t.print =` and
    `Bind(t.root, ...)`; `keys[i] =` and `Bind(btns[i], keys[i])`)."""
    base = _base(recv)
    if not base:
        return False
    calls_ = _bind_calls(tree, w)
    if any_bind and base in tree.static_fields and base not in [n_ for _, n_ in _params(w[3])] \
            and base not in _locals(tree, w, w[5]):
        return bool(calls_)     # a pooled data list: its fill binds the row controls it refills
    rx = re.compile(r"(?<![\w.])%s\b" % re.escape(base))
    return any(rx.search(a) for a in calls_)


def _retired(tree, n, off, recv):
    """A member write `recv.m = null;` whose receiver is deactivated before
    its block closes (`recv.root.SetActive(false)`): the row is retired, not
    refilled - a hidden control takes no input, and its press is voided by
    a later-frame enable (G15)."""
    code = tree.code[n]
    if not recv or not re.compile(r"\w+\s*=\s*null\s*;").match(code, off):
        return False
    end = code.find("}", off)
    end = len(code) if end < 0 else end
    rx = r"%s(?:\s*\.\s*\w+)?\s*\.\s*SetActive\s*\(\s*false\s*\)" % re.escape(recv).replace("\\ ", r"\s*")
    return re.search(rx, code[off:end]) is not None


def _binds_with(tree, w, recv):
    """True when method w passes the written receiver to a plugin method
    that binds the parameter it receives."""
    base = _base(recv)
    if not base:
        return False
    code = tree.code[w[0]]
    for m in re.finditer(r"(?<![\w.])(\w+)\s*\(", code[w[4]:w[5]]):
        spans = _arg_spans(code, w[4] + m.end() - 1)
        for k, (x, y) in enumerate(spans):
            if _base(code[x:y]) != base:
                continue
            for t in tree.by_name.get(m.group(1), ()):
                ps = _params(t[3])
                if k < len(ps) and _binds_recv(tree, t, ps[k][1]):
                    return True
    return False


def _page_root(tree, w):
    cs = tree.callers(w[1])
    return bool(cs) and all(c[1] is not None and re.search(r"pageGO\.SetActive\(false\);\s*UnityEngine\.Object\.Destroy\(pageGO\);\s*\}[^;]*;?\s*pageBuilt\s*=\s*false;\s*$",
                                                           tree.code[c[0]][max(c[1][4], c[2] - 400):c[2]]) for c in cs)


def _covered(tree, w, recv, depth, memo, any_bind=False):
    """A writer is covered when it binds the receiver it writes, or passes
    that receiver to a method binding the parameter, or is the page build
    (its callers deactivate and destroy the old page first), or when every
    caller is covered for what it passes in the receiver's place: the
    argument at the receiver's parameter position, or the receiver itself
    when it is a static field (six levels). A receiver that is a local of
    the writer is covered only in the writer."""
    key = (w[0], w[6], recv, depth, any_bind)
    if key in memo:
        return memo[key]
    memo[key] = False
    ok = _binds_recv(tree, w, recv, any_bind) or _binds_with(tree, w, recv) or _page_root(tree, w)
    base = _base(recv)
    names = [n_ for _, n_ in _params(w[3])]
    if not ok and base and base not in names:
        # a local found on another object (`var b = row.transform.Find(..)`):
        # covered when what its initializer reads is
        locs = _locals(tree, w, w[5])
        init = locs.get(base, (None, None))[1] or "" if base in locs else ""
        for nm in sorted(set(re.findall(r"(?<![\w.])([A-Za-z_]\w*)\b", init))):
            if nm != base and (nm in locs or nm in names) and _covered(tree, w, nm, depth, memo):
                ok = True
                break
    if not ok and depth > 0:
        if base in names:
            pos = names.index(base)
        elif base in tree.static_fields:
            pos = None
        else:
            memo[key] = False
            return False
        cs = tree.callers(w[1])
        ok = bool(cs)
        for (cn, cencl, cp, _) in cs:
            if cencl is None:
                ok = False
                break
            if pos is None:
                passed = recv
            else:
                ccode = tree.code[cn]
                spans = _arg_spans(ccode, ccode.find("(", cp))
                passed = norm(ccode[spans[pos][0]:spans[pos][1]]) if pos < len(spans) else None
            if not _covered(tree, cencl, passed, depth - 1, memo):
                ok = False
                break
    memo[key] = ok
    return ok


def _construction(tree, wn, w, kind, recv, off, encl):
    """A write that builds the control's own data rather than refilling it:
    a member write in the registering method or on an object that method
    created with `new`, and an append (grow) in the registering method."""
    if encl is not None and w[0] == encl[0] and w[6] == encl[6] and kind in ("member", "grow"):
        return True
    if kind == "member" and recv and re.match(r"^\w+$", recv):
        init = _locals(tree, w, off).get(recv, (None, None))[1] or ""
        if re.match(r"^new\s+[\w.]+\s*[({]", init):
            return True
        fm = re.match(r"^(\w+)\s*\(", init)
        if fm:
            sp = _arg_spans(init, fm.end() - 1)
            whole = bool(sp) and init[sp[-1][1]:].strip() == ")"
            ts = tree.by_name.get(fm.group(1), ())
            # SETTINGS-R5 H2: fresh only when EVERY overload returns a fresh
            # object on EVERY return path (a GetOrCreate that can hand back a
            # pooled element is a refill, whatever else its body builds)
            if whole and ts and all(_fresh_factory(tree, t) for t in ts):
                return True
    return False


def _fresh_factory(tree, t):
    """True when every return of method t yields an object built by `new`
    in that call: `return new T(..)`, or a local every assignment of which
    (initializer included) is `new`. An expression-bodied method is its one
    return. No return found: not fresh."""
    code = tree.code[t[0]]
    body = code[t[4]:t[5]]
    if t[5] < len(code) and code[t[5]:t[5] + 1] == ";" and not re.search(r"\breturn\b", body):
        rets = [body]                            # `=> expr`
    else:
        rets = []
        for m in re.finditer(r"\breturn\b", body):
            j, depth = m.end(), 0
            while j < len(body):
                c = body[j]
                if c in "([{":
                    depth += 1
                elif c in ")]}":
                    depth -= 1
                elif c == ";" and depth <= 0:
                    break
                j += 1
            rets.append(body[m.end():j])
    if not rets:
        return False
    locs = _locals(tree, t, t[5])
    for r in rets:
        r = r.strip()
        if re.match(r"^new\s+[\w.]+\s*(?:<[^<>()]*>)?\s*[({]", r):
            continue
        if re.match(r"^\w+$", r) and r in locs and r not in [p for _, p in _params(t[3])]:
            vals = _assigned(tree, t, r, locs)
            if vals is not None and vals and all(re.match(r"^new\s+[\w.]+\s*(?:<[^<>()]*>)?\s*[({]", v) for v in vals):
                continue
        return False
    return True


def _view_class(tree, c):
    """A class that holds controls (a GameObject, Transform or RectTransform
    field): its objects are pooled rows a fill rewrites. The construction-
    per-paint rule (C) admits no read of one."""
    return any(v in ("GameObject", "Transform", "RectTransform") for v in tree.classes.get(c, {}).values())


# ---------------------------------------------------------------- G18-target (SETTINGS-R4 H1)
#
# A pooled control is bound by the COMPLETE displayed operation target. For
# every B row of the census and each of its live writers:
# * a member write `recv.f = EXPR` (or `+=`, `++`) or an element write
#   `L[i] = EXPR` is COVERED when every value chain of EXPR is a chain of
#   the identity of a PoolBinding.Bind in that writer on recv's base (or in
#   a plugin method the writer passes recv to, its parameter read as recv),
#   or when such an identity reads the written datum itself after the write;
#   a whole-object value `t` is covered by an identity chain rooted at t
#   (its key; the object's other fields are read fresh from a same-key
#   refill, which the server arbitrates by that key);
# * a callback (or a plugin method it passes a bound field to) that looks a
#   static up by a bound value derives its target at release: covered only
#   when that method refuses on a comparison with a bound value before it
#   acts (an `if` holding `!= p`, `!Equals(.., p)` or `!string.Equals(.., p)`
#   whose branch returns);
# * a control bound directly (`Bind(S, ID)` on a static GameObject S that
#   is a callback site's control) is covered when its callback refuses on a
#   comparison with a static the binding method writes from ID's chains.
# Anything the rule cannot read - no Bind on the path, an identity it cannot
# parse - is a REJECT (G18-target), never a pass. Value chains: the maximal
# member-access chains rooted at a local, parameter or static field (method
# names dropped, receivers kept; literals, ALL_CAPS constants, type names
# and null-test operands dropped; a bare local replaced by its initializer,
# depth 4; `Class.F` read as the static F).

_G18_CH = re.compile(r"(?<![\w.])([A-Za-z_]\w*(?:\s*\.\s*[A-Za-z_]\w*)*)\s*(\()?")
_G18_KW = set("null true false new this typeof default nameof is as out ref var".split())


def _g18_chains(tree, expr, locs):
    """The raw value chains of an expression (no local expansion)."""
    e = re.sub(r"\bthis\s*\.\s*", "", expr)
    e = re.sub(r"([\w.\[\]]+)\s*[!=]=\s*null\b|\bnull\s*[!=]=\s*([\w.\[\]]+)", " ", e)
    out = set()
    for m in _G18_CH.finditer(e):
        c = re.sub(r"\s+", "", m.group(1))
        if m.group(2):
            if "." not in c:
                continue                        # a plain call: its arguments are read on their own
            c = c.rsplit(".", 1)[0]             # a member call: its receiver is read
        parts = c.split(".")
        if parts[0] in _G18_KW or parts[0] in _KEYWORDS:
            continue
        if re.match(r"^[A-Z][A-Z0-9_]+$", parts[-1]) and len(parts[-1]) > 1:
            continue                            # a constant
        root = parts[0]
        if root in locs or root in tree.static_fields:
            out.add(c)
        elif root in tree.classes and len(parts) > 1 and parts[1] in tree.static_fields:
            out.add(".".join(parts[1:]))
        # else a type, namespace or method-group name: not a value
    return out


def _g18_expand(tree, chains, locs, depth=0):
    """chains plus, for each bare local with an initializer, its
    initializer's chains (depth 4)."""
    out = set(chains)
    if depth >= 4:
        return out
    for c in chains:
        if "." not in c and c in locs and locs[c][1] and not locs[c][1].startswith("foreach:"):
            out |= _g18_expand(tree, _g18_chains(tree, locs[c][1], locs), locs, depth + 1)
    return out


def _g18_block(code, w, off):
    """(o, c): the innermost brace block of method w holding off."""
    best = (w[4], w[5])
    for o, c in _brace_map(code).items():
        if w[4] <= o < off < c and o > best[0]:
            best = (o, c)
    return best


def _g18_binds(tree, w, recv, off, elem):
    """[(identity text, offset, method)]: every Bind in method w, in a block
    that holds the write at off, whose root argument has recv's base (an
    element write: any Bind there, as G13 reads a list's fill); and the
    methods w passes recv's base to that bind their parameter (renamed)."""
    code = tree.code[w[0]]
    base = _base(recv)
    idx = re.search(r"\[([^\[\]]*)\]", recv or "")
    out = []
    for m in _BIND.finditer(code, w[4], w[5]):
        o, c = _g18_block(code, w, m.start())
        if not (o <= off < c):
            continue
        a = _arg_spans(code, m.end() - 1)
        if len(a) != 2:
            continue
        root = norm(code[a[0][0]:a[0][1]])
        ri = re.search(r"\[([^\[\]]*)\]", root)
        if _base(root) == base or elem:     # an element of a static list: any Bind of that fill (G13's any_bind)
            out.append((code[a[1][0]:a[1][1]], m.start(), w))
    for m in re.finditer(r"(?<![\w.])(\w+)\s*\(", code[w[4]:w[5]]):
        spans = _arg_spans(code, w[4] + m.end() - 1)
        for k, (x, y) in enumerate(spans):
            if norm(code[x:y]) != base:
                continue
            for t in tree.by_name.get(m.group(1), ()):
                ps = _params(t[3])
                if k >= len(ps) or t is w:
                    continue
                tc = tree.code[t[0]]
                for bm in _BIND.finditer(tc, t[4], t[5]):
                    ba = _arg_spans(tc, bm.end() - 1)
                    if len(ba) == 2 and _base(tc[ba[0][0]:ba[0][1]]) == ps[k][1]:
                        ident = re.sub(r"(?<![\w.])%s\b" % re.escape(ps[k][1]), base, tc[ba[1][0]:ba[1][1]])
                        out.append((ident, w[4] + m.start(), t))
    return out


def _g18_rhs(code, off):
    """(operator, expression) of the assignment whose target starts at off."""
    m = re.compile(r"[\w.\s\[\]]*?(\+\+|--|\+=|-=|=(?![=>]))").match(code, off)
    if not m:
        return None, None
    if m.group(1) in ("++", "--"):
        return m.group(1), ""
    j, depth = m.end(), 0
    while j < len(code):
        c = code[j]
        if c in "([{":
            depth += 1
        elif c in ")]}":
            if depth == 0:
                break
            depth -= 1
        elif c in ";," and depth == 0:
            break
        j += 1
    return m.group(1), code[m.end():j]


def _g18_refuses(body, names):
    """True when body holds an `if` comparing against one of names whose
    branch returns (the release refusing a changed target)."""
    for m in re.finditer(r"\bif\s*\(", body):
        a = _arg_spans(body, m.end() - 1)
        if not a:
            continue
        cond = body[a[0][0]:a[-1][1]]
        hit = any(re.search(r"!=\s*%s\b|(?<![\w.])%s\s*!=|!\s*(?:string\s*\.\s*)?Equals\s*\([^;]*\b%s\b" % (q, q, q), cond)
                  for q in names)
        if not hit:
            continue
        tail = body[a[-1][1] + 1:a[-1][1] + 400]
        stmt = re.match(r"\s*(\{[^{}]*\}|[^;]*;)", tail)
        if stmt and re.search(r"\breturn\b", stmt.group(1)):
            return True
    return False


def target_problems(tree, res):
    """G18-target over the census rows: [(code, message)]."""
    out = []
    seen = set()
    for item in res.get("g18", ()):
        n, line, encl, body, cap, locs, writers = item
        bound_fields = set()
        for (datum, wn, w, wline, wkind, recv, off) in writers:
            if datum[0] == "M":
                bound_fields.add(datum[2])
            key = (wn, off)
            if key in seen or wkind not in ("member", "elem"):
                continue                        # list growth or replacement: G13-bind's fill rule
            seen.add(key)
            code = tree.code[wn]
            op, rhs = _g18_rhs(code, off)       # off: the written field (member) or list (elem) token
            target = norm(recv + ("." + datum[2] if wkind == "member" else ""))
            if op is None:
                out.append(("G18-target", "%s:%d a write of %s the rule cannot read" % (wn, wline, target)))
                continue
            if re.match(r"^\s*null\s*$", rhs or ""):
                continue                        # a cleared slot (retired, G13's _retired)
            wlocs = _locals(tree, w, off)
            vch = _g18_chains(tree, rhs, wlocs)
            if op != "=":
                vch.add(target)                 # an accumulation reads the datum it writes
            binds = _g18_binds(tree, w, recv if wkind == "member" else recv, off, wkind == "elem")
            if not binds:
                out.append(("G18-target", "%s:%d writes %s for the callback at %s:%d with no Bind on %s in %s"
                            % (wn, wline, target, n, line, _base(recv), w[1])))
                continue
            ich, itexts = set(), []
            for (ident, boff, bw) in binds:
                bl = _locals(tree, w, boff) if bw is w else wlocs
                ich |= _g18_expand(tree, _g18_chains(tree, ident, bl), bl)
                itexts.append((norm(ident), boff))
            rx_t = r"(?<![\w.])%s(?![\w])" % re.escape(target)
            if any(re.search(rx_t, t) and bo > off for t, bo in itexts):
                continue                        # the identity reads the datum after its write

            def ok(c, depth=0):
                if c in ich or any(x.startswith(c + ".") for x in ich):
                    return True
                if depth < 4 and "." not in c and c in wlocs and wlocs[c][1] and not wlocs[c][1].startswith("foreach:"):
                    sub = _g18_chains(tree, wlocs[c][1], wlocs)
                    return bool(sub) and all(ok(s, depth + 1) for s in sub)
                return False
            miss = sorted(c for c in vch if not ok(c))
            if miss:
                out.append(("G18-target", "%s:%d writes %s from %s, not in the binding (%s) the callback at %s:%d "
                                          "acts on" % (wn, wline, target, ", ".join(miss),
                                                       " + ".join(t for t, _ in itexts)[:80], n, line)))
        # SETTINGS-R5 H1: the operation the release performs, by data flow
        bound_cls = set(d[1] for (d, _wn, _w, _wl, _wk, _r, _o) in writers if d[0] == "M")
        bound_idx = set(d[1] for (d, _wn, _w, _wl, _wk, _r, _o) in writers if d[0] == "F")
        out.extend(_g18_operation(tree, n, line, body, cap, locs, bound_fields, bound_cls, bound_idx))
        # R4's derived-target rule stays alongside: a callee that looks a
        # plugin static up by a bound field and calls the server must refuse
        # on that bound value
        out.extend(_g18_derived(tree, n, line, body, cap, locs, bound_fields))
    out.extend(_g18_direct(tree, res))
    out.extend(_g18_rewire(tree))
    return out


# ---------------------------------------------------------------- SETTINGS-R5 H1, the operation snapshot
#
# G18-target, the operation a release performs (replacing R4's "an inequality
# on any bound parameter" test, which accepted `lineId != ln.line`):
# every B-row callback is followed into each plugin method it hands a bound
# value or a bound row object to, and on into that method's callees (two
# levels). In a method that OPERATES - an ApiClient call, a call of a plugin
# method that makes one, or an append to a static queue a sender drains -
# every read of a SERVER-ANSWER CACHE (`ApiClient.Cached*`, or a static
# property whose getter names one) must be
#   (i)   the argument of a lookup whose key argument is a bound value;
#   (ii)  followed, before the operation, by a refusing `if` that compares
#         EACH other bound parameter with a chain of the DERIVED result (a
#         local valued from the lookup, transitively); a comparison of two
#         bound values, or of a key with its own lookup, proves nothing;
#   (iii) the source of each derived target argument of the operation only
#         through a selection whose `==` names a bound value and no derived
#         chain.
# Anything else, or anything the rule cannot read, is G18-target. G18_TABLE
# collects one verdict per (callback, method) for the hand-back.

G18_TABLE = []
_CACHE_RX = re.compile(r"\bApiClient\s*\.\s*(Cached\w+)\b")


def _cache_names(tree):
    """The static names that read a server-answer cache: ApiClient.Cached*
    and every static property whose getter names one (transitively)."""
    hit = tree.__dict__.get("_cachenames")
    if hit is not None:
        return hit
    names = set()
    for _ in range(4):
        for pn, vs in tree.props.items():
            for (_f, _c, st, expr) in vs:
                if st and expr and (_CACHE_RX.search(expr) or
                                    any(re.search(r"(?<![\w.])%s\b" % re.escape(x), expr) for x in names)):
                    names.add(pn)
    tree._cachenames = names
    return names


def _cache_reads(tree, code, a, b):
    """[(offset, text)] of the cache reads in code[a:b]."""
    out = [(m.start(), m.group(0)) for m in _CACHE_RX.finditer(code, a, b)]
    for nm in sorted(_cache_names(tree)):
        for m in re.finditer(r"(?<![\w.])(?:\w+\s*\.\s*)?%s\b(?!\s*\()" % re.escape(nm), code[a:b]):
            out.append((a + m.start(), norm(m.group(0))))
    return sorted(set(out))


def _drained_queues(tree):
    """Static lists a sender drains: read (`F[`) in a method that makes an
    ApiClient call."""
    hit = tree.__dict__.get("_queues")
    if hit is not None:
        return hit
    qs = set()
    for t in tree.methods:
        body = tree.code[t[0]][t[4]:t[5]]
        if not re.search(r"\bApiClient\s*\.\s*\w+\s*\(", body):
            continue
        for m in re.finditer(r"(?<![\w.])(\w+)\s*\[", body):
            f = m.group(1)
            if f in tree.static_fields and _COLL.search(tree.static_fields.get(f) or "") and f not in _locals(tree, t, t[5]):
                qs.add(f)
    tree._queues = qs
    return qs


def _operates(tree, name, depth=0):
    """True when plugin method `name` makes an ApiClient call (or calls one that does, two levels)."""
    for t in tree.by_name.get(name, ()):
        body = tree.code[t[0]][t[4]:t[5]]
        if re.search(r"\bApiClient\s*\.\s*\w+\s*\(", body):
            return True
        if depth < 1:
            for m in re.finditer(r"(?<![\w.])(\w+)\s*\(", body):
                if m.group(1) not in _KEYWORDS and m.group(1) != name and tree.by_name.get(m.group(1)) \
                        and _operates(tree, m.group(1), depth + 1):
                    return True
    return False


def _ops_in(tree, code, a, b, self_name):
    """[(offset, kind, [argument texts])] of the operations in code[a:b]."""
    out = []
    for m in re.finditer(r"\bApiClient\s*\.\s*(\w+)\s*\(", code[a:b]):
        if m.group(1).startswith("Cached"):
            continue
        sp = _arg_spans(code, a + m.end() - 1)
        out.append((a + m.start(), "ApiClient." + m.group(1), [norm(code[x:y]) for x, y in sp]))
    for m in re.finditer(r"(?<![\w.])(\w+)\s*\.\s*(Add|AddRange|Insert)\s*\(", code[a:b]):
        if m.group(1) in _drained_queues(tree):
            sp = _arg_spans(code, a + m.end() - 1)
            out.append((a + m.start(), "%s.%s" % (m.group(1), m.group(2)), [norm(code[x:y]) for x, y in sp]))
    for m in re.finditer(r"(?<![\w.])(\w+)\s*\(", code[a:b]):
        nm = m.group(1)
        if nm in _KEYWORDS or nm == self_name or not tree.by_name.get(nm):
            continue
        if re.search(r"\.\s*$", code[max(a, a + m.start() - 3):a + m.start()]):
            continue
        if _operates(tree, nm):
            sp = _arg_spans(code, a + m.end() - 1)
            out.append((a + m.start(), nm, [norm(code[x:y]) for x, y in sp]))
    return out


def _contexts(code, a, b):
    """[(start, end, [holes])]: the body code[a:b] outside its nested
    lambdas first, then each nested lambda body (block or expression), each
    with the lambdas nested in it as holes."""
    spans = []
    for m in re.finditer(r"=>", code[a:b]):
        j = a + m.end()
        while j < b and code[j].isspace():
            j += 1
        if j < b and code[j] == "{":
            e = _brace_end(code, j)
        else:
            e, depth = j, 0
            while e < b:
                c = code[e]
                if c in "([{":
                    depth += 1
                elif c in ")]}":
                    if depth == 0:
                        break
                    depth -= 1
                elif c in ",;" and depth == 0:
                    break
                e += 1
        spans.append((j, min(e, b)))
    out = []
    for (s0, s1) in [(a, b)] + spans:
        holes = [(h0, h1) for (h0, h1) in spans if s0 <= h0 and h1 <= s1 and (h0, h1) != (s0, s1)]
        holes = [h for h in holes if not any(o != h and o[0] <= h[0] and h[1] <= o[1] for o in holes)]
        out.append((s0, s1, holes))
    return out


def _guard_of(code, lo, pos):
    """The condition text of the innermost `if` in code[lo:pos] whose
    statement holds pos, or None."""
    best = None
    for m in re.finditer(r"\bif\s*\(", code[lo:pos]):
        o = lo + m.end() - 1
        sp = _arg_spans(code, o)
        if not sp:
            continue
        ce = sp[-1][1]
        j = ce + 1
        while j < len(code) and code[j].isspace():
            j += 1
        if j < len(code) and code[j] == "{":
            se = _brace_end(code, j)
        else:
            se = code.find(";", j)
        if ce < pos <= se:
            best = code[o + 1:ce]
    return best


def _cmp_pairs(cond, op):
    """[(left, right)] of the top-level `op` comparisons in cond (op is != or ==),
    plus `!Equals(a, b)` / `!string.Equals(a, b)` for !=."""
    out = []
    for part in re.split(r"\|\||&&", cond):
        part = part.strip().strip("()").strip()
        m = re.match(r"^(.+?)\s*%s\s*(.+)$" % re.escape(op), part)
        if m:
            out.append((norm(m.group(1)).strip("() "), norm(m.group(2)).strip("() ")))
        if op == "!=":
            em = re.match(r"^!\s*(?:string\s*\.\s*)?Equals\s*\((.+),(.+)\)$", part)
            if em:
                out.append((norm(em.group(1)), norm(em.group(2))))
    return out


def _root(expr):
    m = re.match(r"^\s*(?:this\s*\.\s*)?([A-Za-z_]\w*)", expr or "")
    return m.group(1) if m else None


def _g18_operation(tree, n, line, body, cap, locs, bound_fields, bound_cls, bound_idx):
    out = []
    capn = set(cap)
    bobjs = set(v for v in capn if _class_of(tree, v, locs) in bound_cls) | \
        set(v for v in capn if _idx_source(tree, v, locs) in bound_idx)

    def is_bound(expr, bvals, bo):
        e = norm(expr)
        if e in bvals:
            return True
        m = re.match(r"^(\w+)\s*\.\s*(\w+)$", e)
        if m and m.group(1) in bo and m.group(2) in bound_fields:
            return True
        m = re.match(r"^(\w+)\s*\[[^\[\]]*\](?:\s*\.\s*(\w+))?$", e)
        if m and m.group(1) in bound_idx and (m.group(2) is None or m.group(2) in bound_fields):
            return True
        return False

    seen = set()

    def visit(fname, a, b, bvals, bo, depth, where, self_name, encl):
        code = tree.code[fname]
        key = (fname, a, tuple(sorted(bvals)), tuple(sorted(bo)))
        if key in seen:
            return
        seen.add(key)
        mlocs = _locals(tree, encl, b) if encl is not None else locs
        # each execution context judged on its own: the method (or callback)
        # body outside nested lambdas, and each nested lambda body, which runs
        # later (a fetch answer, a picker or confirm choice) - its reads and
        # its operations are its own
        ctxs = _contexts(code, a, b)
        for ci, (ca, cb_, holes) in enumerate(ctxs):
            inside = lambda o, holes=holes, ca=ca, cb_=cb_: ca <= o < cb_ and not any(h0 <= o < h1 for h0, h1 in holes)
            ops = [x for x in _ops_in(tree, code, a, b, self_name) if inside(x[0])]
            reads = [x for x in _cache_reads(tree, code, a, b) if inside(x[0])]
            if ops:
                verdict = _g18_judge(tree, code, a, b, ops, reads, bvals, bo, mlocs, encl, is_bound)
                tag = (self_name or "(callback)") + ("" if ci == 0 else " lambda@%d" % _line(code, ca))
                G18_TABLE.append((where, tag, verdict[0]))
                for msg in verdict[1]:
                    out.append(("G18-target", "%s: %s %s" % (where, tag, msg)))
        if depth >= 2:
            return
        for m in re.finditer(r"(?<![\w.])(\w+)\s*\(", code[a:b]):
            nm = m.group(1)
            if nm in _KEYWORDS or nm == self_name or not tree.by_name.get(nm):
                continue
            sp = _arg_spans(code, a + m.end() - 1)
            argv = [norm(code[x:y]) for x, y in sp]
            fed = [(k, av) for k, av in enumerate(argv) if is_bound(av, bvals, bo) or av in bo]
            if not fed:
                continue
            for t in tree.by_name[nm]:
                ps = _params(t[3])
                if len(ps) < len([x for x in argv if x]):
                    continue
                nb, no = set(), set()
                for k, av in fed:
                    if k < len(ps):
                        (no if av in bo else nb).add(ps[k][1])
                visit(t[0], t[4], t[5], nb, no, depth + 1, where, t[1], t)

    # the callback body itself, then its callees
    code = tree.code[n]
    bpos = code.find(body)
    if bpos >= 0:
        visit(n, bpos, bpos + len(body), set(), bobjs, 0, "%s:%d" % (n, line), None, getattr(locs, "encl", None))
    return out


def _g18_judge(tree, code, a, b, ops, reads, bvals, bo, mlocs, encl, is_bound):
    """(verdict, [problems]) for one operating method."""
    probs = []
    if not reads:
        return ("operates on bound values only (no cache read)", probs)
    first_op = min(o for o, _, _ in ops)
    keys, lookups = set(), []
    for (ro, rt) in reads:
        # (i) the cache read is an argument of a call whose key argument is bound
        hit = None
        for cm in re.finditer(r"(?<![\w.])(\w+)\s*\(", code[max(a, ro - 200):ro]):
            o = max(a, ro - 200) + cm.end() - 1
            sp = _arg_spans(code, o)
            if sp and sp[0][0] <= ro < sp[-1][1]:
                args = [norm(code[x:y]) for x, y in sp]
                kb = [x for x in args if is_bound(x, bvals, bo)]
                if kb and cm.group(1) not in _KEYWORDS:
                    hit = (cm.group(1), kb, o)
        if hit is None:
            probs.append("reads the cache %s at line %d other than through a lookup keyed by a bound value (i)"
                         % (rt, _line(code, ro)))
            continue
        keys |= set(hit[1])
        lookups.append(hit)
    if probs:
        return ("REFUSED (i)", probs)
    # the derived locals: valued from a lookup, transitively
    decl_names = set(nm for _, nm, _, _ in _decls(tree, encl)) if encl is not None else set()
    derived = set()
    for _ in range(4):
        for nm in sorted(decl_names):
            vals = _assigned(tree, encl, nm, mlocs) or []
            for v in vals:
                if any(norm(v).find(lk[0] + "(") >= 0 for lk in lookups) or \
                        any(re.search(r"(?<![\w.])%s\b" % re.escape(d), v) for d in derived) or _CACHE_RX.search(v):
                    derived.add(nm)
        # an out argument of a call fed a derived value is derived too
        for m in re.finditer(r"(?<![\w.])(\w+)\s*\(([^;]*)\)", code[a:b]):
            if any(re.search(r"(?<![\w.])%s\b" % re.escape(d), m.group(2)) for d in derived):
                for om in re.finditer(r"\bout\s+(\w+)", m.group(2)):
                    derived.add(om.group(1))
    # (ii) each bound parameter that is not a lookup key is compared with a derived chain in a refusal
    nonkey = sorted(x for x in bvals if x not in keys)
    refusals = []
    for m in re.finditer(r"\bif\s*\(", code[a:first_op]):
        sp = _arg_spans(code, a + m.end() - 1)
        if not sp:
            continue
        cond = code[sp[0][0]:sp[-1][1]]
        tail = code[sp[-1][1] + 1:sp[-1][1] + 400]
        stmt = re.match(r"\s*(\{[^{}]*\}|[^;]*;)", tail)
        if stmt and re.search(r"\breturn\b", stmt.group(1)):
            refusals.extend(_cmp_pairs(cond, "!="))
    for q in nonkey:
        ok = any((l == q and _root(r) in derived) or (r == q and _root(l) in derived) for l, r in refusals)
        if not ok:
            probs.append("never refuses on the bound %s against the derived result before it operates (ii)" % q)
    # (iii) each derived target argument is selected by equality with a bound value only
    for (oo, kind, args) in ops:
        for av in args:
            if "=>" in av:
                continue
            r = _root(av)
            if r is None or r not in derived:
                continue
            vals = _assigned(tree, encl, r, mlocs) or []
            decl = [p for p, nm, _, _ in _decls(tree, encl) if nm == r]
            sites = [mm.start() for mm in re.finditer(r"(?<![\w.])%s\s*=(?![=>])" % re.escape(r), code[a:oo])]
            good = bool(sites)
            for s in sites:
                cond = _guard_of(code, a, a + s)
                eqs = _cmp_pairs(cond or "", "==")
                fine = [p for p in eqs if is_bound(p[0], bvals, bo) or is_bound(p[1], bvals, bo)]
                bad = [p for p in eqs if not (is_bound(p[0], bvals, bo) or is_bound(p[1], bvals, bo))
                       and (_root(p[0]) in derived or _root(p[1]) in derived)
                       and not re.match(r"^null$", p[1]) and not re.match(r"^null$", p[0])]
                init_only = norm(code[a + s:a + s + 80]).startswith(r + " = null")
                if init_only:
                    continue
                if not fine or bad:
                    good = False
            if not good:
                probs.append("sends %s (%s), a target derived without a selection by a bound value (iii)" % (av, kind))
    return ("REFUSED" if probs else "lookup by %s; refuses on %s; targets selected by bound values"
            % (", ".join(sorted(keys)), ", ".join(nonkey) or "(no other bound value)"), probs)


def _g18_rewire(tree):
    """SETTINGS-R5 H1, re-registration: WireButton binds its control to its
    `op` parameter before it replaces the callback, and every WireButton call
    passes an `op` holding every chain and literal its callback captures
    (resolved through a wrapper's parameters, three levels)."""
    out = []
    ts = tree.by_name.get("WireButton", ())
    for t in ts:
        code = tree.code[t[0]]
        ps = [p for _, p in _params(t[3])]
        body = code[t[4]:t[5]]
        bm = re.search(r"\bPoolBinding\s*\.\s*Bind\s*\(\s*(\w+)\s*,\s*(\w+)\s*\)\s*;", body)
        am = re.search(r"\.\s*onClick\s*=(?![=>])", body)
        if len(ps) < 3 or not bm or (bm.group(1), bm.group(2)) != (ps[0], ps[1]) or not am or bm.start() > am.start():
            out.append(("G18-target", "%s:%d WireButton does not bind its control to its op before it replaces the "
                                      "callback" % (t[0], _line(code, t[4]))))
    for (cn, cencl, cp, _) in tree.callers("WireButton"):
        if cencl is None:
            continue
        ccode = tree.code[cn]
        sp = _arg_spans(ccode, ccode.find("(", cp))
        if len(sp) != 3:
            out.append(("G18-target", "%s:%d a WireButton call without its op" % (cn, _line(ccode, cp))))
            continue
        out.extend(_rewire_pair(tree, cn, cencl, sp[1], sp[2], 0))
    return out


def _rewire_pair(tree, n, encl, ops, cbs, depth):
    code, lits = tree.code[n], tree.lits[n]
    op, cb = norm(code[ops[0]:ops[1]]), norm(code[cbs[0]:cbs[1]])
    pnames = [p for _, p in _params(encl[3])]
    if op in pnames and cb in pnames:
        if depth >= 3:
            return [("G18-target", "%s:%d a WireButton op passed on past three levels" % (n, _line(code, ops[0])))]
        out = []
        ko, kc = pnames.index(op), pnames.index(cb)
        for (cn, cencl, cp, _) in tree.callers(encl[1]):
            if cencl is None:
                continue
            cc = tree.code[cn]
            sp = _arg_spans(cc, cc.find("(", cp))
            if max(ko, kc) >= len(sp):
                continue
            if norm(cc[sp[kc][0]:sp[kc][1]]) == "null":
                continue                          # a hidden button: no callback wired
            out.extend(_rewire_pair(tree, cn, cencl, sp[ko], sp[kc], depth + 1))
        return out
    lm = _LAMBDA.match(cb)
    if not lm:
        return [("G18-target", "%s:%d a WireButton callback the rule cannot read: %s" % (n, _line(code, cbs[0]), cb[:60]))]
    wl = _locals(tree, encl, cbs[0])
    cch = _g18_chains(tree, cb[lm.end():], wl)
    och = _g18_expand(tree, _g18_chains(tree, op, wl), wl)
    miss = sorted(c for c in cch if not (c in och or any(x.startswith(c + ".") for x in och)))
    tok = lambda s: set(re.findall(r'"[^"]*"|(?<![\w.])\d+(?![\w.])', s))
    lc, lo = tok(lits[cbs[0]:cbs[1]]), tok(lits[ops[0]:ops[1]])
    miss += sorted(x for x in lc - lo)
    if miss:
        return [("G18-target", "%s:%d a WireButton op (%s) without %s, which its callback acts on"
                 % (n, _line(code, ops[0]), op[:60], ", ".join(miss)))]
    return []


def _g18_derived(tree, n, line, body, cap, locs, bound_fields):
    out = []
    for m in re.finditer(r"(?<![\w.])(\w+)\s*\(", body):
        name = m.group(1)
        if name in _KEYWORDS or not tree.by_name.get(name):
            continue
        spans = _arg_spans(body, m.end() - 1)
        argv = [norm(body[x:y]) for x, y in spans]
        fed = [k for k, av in enumerate(argv)
               if re.match(r"^(\w+)\s*\.\s*(\w+)$", av) and re.match(r"^(\w+)\s*\.\s*(\w+)$", av).group(1) in cap
               and re.match(r"^(\w+)\s*\.\s*(\w+)$", av).group(2) in bound_fields]
        if not fed:
            continue
        for t in tree.by_name[name]:
            ps = _params(t[3])
            if len(ps) < len([a for a in argv if a]):
                continue
            names = [ps[k][1] for k in fed if k < len(ps)]
            cbody = tree.code[t[0]][t[4]:t[5]]
            clocs = _locals(tree, t, t[5])
            look = None
            for lm in re.finditer(r"(?<![\w.])(\w+)\s*\(|(?<![\w.])((?:\w+\s*\.\s*)?\w+)\s*\[", cbody):
                if lm.group(1):
                    sp = _arg_spans(cbody, lm.end() - 1)
                    args = [norm(cbody[x:y]) for x, y in sp]
                else:
                    args = [norm(lm.group(2))]
                    j = cbody.find("]", lm.end())
                    args.append(norm(cbody[lm.end():j]) if j > 0 else "")
                uses_p = any(re.search(r"(?<![\w.])%s\b" % re.escape(q), a) for a in args for q in names)
                stat = [a for a in args if _static_name(tree, a, clocs)]
                if uses_p and stat:
                    look = (stat[0], _line(tree.code[t[0]], t[4] + lm.start()),
                            [q for q in names if any(re.search(r"(?<![\w.])%s\b" % re.escape(q), a_) for a_ in args)])
                    break
            # an operation: a server call (ApiClient.*) the method makes after
            # deriving; a lookup that only paints (a dropdown toggle) acts on
            # the bound key itself. SETTINGS-R5 H1: EACH bound value is refused
            # on by its own comparison, unless it is the lookup's key or is
            # sent to the server as it is (then it is the snapshot itself)
            if look and re.search(r"\bApiClient\s*\.\s*\w+\s*\(", cbody):
                sent = set()
                for am in re.finditer(r"\bApiClient\s*\.\s*\w+\s*\(", cbody):
                    sent |= set(norm(cbody[x:y]) for x, y in _arg_spans(cbody, am.end() - 1))
                for q in names:
                    if q in look[2] or q in sent or _g18_refuses(cbody, [q]):
                        continue
                    out.append(("G18-target", "%s:%d hands %s to %s, which derives its target from %s at %s:%d "
                                              "and never refuses on the bound %s" % (n, line, ", ".join(names), name,
                                                                                   look[0], t[0], look[1], q)))
    return out


def _g18_direct(tree, res):
    """Controls bound directly: a static GameObject S whose ClickHandler a
    raw `.onClick =` site wires. Its callback's plugin callees that refuse
    on a static X (`!= X`) act on a painted target: S must be bound with
    PoolBinding.Bind(S, ID) in the method that writes X, X's value drawn
    from ID's chains; and a bound S's callees must refuse on such an X."""
    out = []
    for n, code in sorted(tree.code.items()):
        for site in re.finditer(r"(\w+)\s*=\s*(\w+)\s*\.\s*AddComponent\s*<\s*ClickHandler\s*>\s*\(\s*\)\s*;\s*\1\s*\.\s*onClick\s*=", code):
            ctrl = site.group(2)
            if ctrl not in tree.static_fields:
                continue
            cb = code[site.end():code.find(";", site.end())]
            callees = [t for cm in re.finditer(r"(?<![\w.])(\w+)\s*\(", cb) for t in tree.by_name.get(cm.group(1), ())]
            refused = set()
            for t in callees:
                cbody = tree.code[t[0]][t[4]:t[5]]
                for x in sorted(tree.static_fields):
                    if re.search(r"!=\s*%s\b" % re.escape(x), cbody) and _g18_refuses(cbody, [x]):
                        refused.add(x)
            binds = []
            for bn, bcode in sorted(tree.code.items()):
                for m in _BIND.finditer(bcode):
                    a = _arg_spans(bcode, m.end() - 1)
                    if len(a) == 2 and norm(bcode[a[0][0]:a[0][1]]) == ctrl:
                        binds.append((bn, m, a))
            line = _line(code, site.start())
            if not binds:
                if refused:
                    out.append(("G18-target", "%s:%d %s's callback refuses on the painted %s, but %s is never bound "
                                              "where it is painted" % (n, line, ctrl, ", ".join(sorted(refused)), ctrl)))
                continue
            for (bn, m, a) in binds:
                bcode = tree.code[bn]
                w = tree.enclosing(bn, m.start())
                if w is None:
                    out.append(("G18-target", "%s:%d binds %s outside a method" % (bn, _line(bcode, m.start()), ctrl)))
                    continue
                ident = bcode[a[1][0]:a[1][1]]
                wl_ = _locals(tree, w, m.start())
                ich = _g18_expand(tree, _g18_chains(tree, ident, wl_), wl_)
                painted = []
                for sm in re.finditer(r"(?<![\w.])(\w+)\s*=(?![=>])\s*([^;]+);", bcode[w[4]:w[5]]):
                    if sm.group(1) in refused:
                        vc = _g18_chains(tree, sm.group(2), _locals(tree, w, w[4] + sm.start()))
                        if (vc and vc <= ich) or norm(sm.group(2)) == norm(ident) or                                 (norm(ident) == sm.group(1) and w[4] + sm.start() < m.start()):
                            painted.append(sm.group(1))
                if not painted:
                    out.append(("G18-target", "%s:%d binds %s directly, but its callback never refuses on a target "
                                              "painted from that binding (%s)" % (bn, _line(bcode, m.start()), ctrl,
                                                                                 ", ".join(sorted(refused)) or "none")))
    return out


def pooled(tree, skip_site=None):
    """The census: every callback site resolved and classified (M a method
    group, N no pooled read, B pooled and every writer covered, R pooled with
    an uncovered writer). Writers in the settings drive (a test seam no
    player input reaches, G9) are listed as drive writers, not refills."""
    rej = []
    sites = callback_sites(tree)
    if skip_site is not None:
        sites = sites[:skip_site] + sites[skip_site + 1:]
    resolved = []
    for (n, p, encl, span, origin) in sites:
        if span is None:
            rej.append(("G13-census", "%s:%d a %s call whose callback argument the census cannot find"
                        % (n, _line(tree.code[n], p), origin)))
            continue
        _resolve(tree, n, encl, span, 0, resolved, rej, origin)
    bodies = [(n, sp[0], sp[1]) for (n, encl, sp, kind, _) in resolved if sp]
    rows, memo, drive, g18 = [], {}, set(), []
    for (n, encl, sp, kind, origin) in resolved:
        line = _line(tree.code[n], sp[0] if sp else (encl[4] if encl else 0))
        if kind == "M" or encl is None:
            rows.append((n, line, "M", (), ()))
            continue
        body = tree.code[n][sp[0]:sp[1]]
        locs = _locals(tree, encl, sp[0])
        used = set(re.findall(r"(?<![\w.])([A-Za-z_]\w*)\b", body))
        cap = {k: v for k, v in locs.items() if k in used}
        idx, mem = _expand(tree, body, cap, locs, rej, "%s:%d" % (n, line))
        if not idx and not mem:
            rows.append((n, line, "N", (), ()))
            continue
        if not any(_view_class(tree, d[0]) for d in mem) and not (used & set(idx)) \
                and _fresh_build(tree, n, encl, sp[0]):
            rows.append((n, line, "C", tuple(sorted([("F", f) for f in idx] + [("M",) + tuple(d) for d in mem])), ()))
            continue
        ws = _writers(tree, bodies, idx, mem, rej)
        bad, cover, live = [], set(), set()
        g18w = []
        for datum, wl in sorted(ws.items()):
            for (wn, w, wline, wkind, recv, off) in wl:
                if _construction(tree, wn, w, wkind, recv, off, encl):
                    continue
                if wn == "NativeUI.SettingsDrive.cs":
                    drive.add((wn, wline))
                    continue
                live.add(datum)
                g18w.append((datum, wn, w, wline, wkind, recv, off))
                if wkind == "member" and _retired(tree, wn, off, recv):
                    cover.add((wn, w[1], w[6]))
                elif _covered(tree, w, recv, 6, memo, any_bind=wkind != "member"):
                    cover.add((wn, w[1], w[6]))
                else:
                    bad.append((datum, wn, wline, w[1]))
        if not live:
            rows.append((n, line, "N", (), ()))
        elif bad:
            for datum, wn, wline, wname in bad:
                rej.append(("G13-bind", "%s:%d reads %s, written at %s:%d (%s) with no PoolBinding.Bind on that path"
                            % (n, line, ".".join(datum[1:]), wn, wline, wname)))
            rows.append((n, line, "R", tuple(sorted(live)), tuple(sorted(cover))))
        else:
            rows.append((n, line, "B", tuple(sorted(live)), tuple(sorted(cover))))
            g18.append((n, line, encl, body, cap, locs, g18w))
    rewired = _rewires(tree, sites, rej, memo)
    return {"sites": len(sites), "rows": rows, "rej": rej, "tokens": site_token_count(tree), "drive": sorted(drive),
            "rewired": rewired, "g18": g18}


_BUILT = re.compile(r"AddComponent\s*<|\bnew\s+GameObject\b|\bCreate\w*\s*\(|\bInstantiate\s*\(|\bBuild\w*\s*\(")


def _rewires(tree, sites, rej, memo):
    """RE-REGISTRATION: a WireButton call or raw `.onClick =` on a control the
    registering method did not build (its control is a parameter, or a local
    found on an existing object), whose callback captures a local or
    parameter other than the control: each run of that method retargets an
    existing control, so the method is a writer of that control and must be
    covered for it (or for a name its initializer reads, the row it was
    found on) - else REJECTED as G13-bind. [(file, line, method, covered)]."""
    out = []
    for (n, p, encl, sp, origin) in sites:
        if origin not in ("WireButton", "onClick=") or encl is None or sp is None:
            continue
        code = tree.code[n]
        if origin == "WireButton":
            spans = _arg_spans(code, code.find("(", p))
            ctrl = norm(code[spans[0][0]:spans[0][1]]) if spans else ""
        else:
            ctrl = re.match(r"\w+", code[p:]).group()
        base = _base(ctrl)
        if not base or _BUILT.search(ctrl):
            continue
        locs = _locals(tree, encl, p)
        init = (locs.get(base, (None, None))[1] or "") if base in locs else ""
        if base in locs and _BUILT.search(init):
            continue
        params = [n_ for _, n_ in _params(encl[3])]
        body = code[sp[0]:sp[1]]
        used = set(re.findall(r"(?<![\w.])([A-Za-z_]\w*)\b", body))
        cap = [v for v in used if (v in locs or v in params) and v != base]
        if not cap:
            continue
        line = _line(code, p)
        ok = _covered(tree, encl, base, 6, memo)
        out.append((n, line, encl[1], ok))
        if not ok:
            rej.append(("G13-bind", "%s:%d %s re-registers a callback on an existing control (%s) capturing %s, "
                                    "with no PoolBinding.Bind on that path" % (n, line, encl[1], ctrl, ", ".join(sorted(cap)))))
    return out


def _fresh_build(tree, n, encl, off):
    """The site's method destroys a container's children (KillChildren)
    before the site and the site's control is built under that container in
    the same pass: each control is created per paint, its captured locals
    were evaluated at its creation, and no fill rewrites it (it is
    destroyed by the next paint's KillChildren)."""
    code = tree.code[n]
    km = None
    for km in re.finditer(r"(?<![\w.])KillChildren\s*\(\s*(\w+)", code[encl[4]:off]):
        pass
    if km is None:
        return False
    cont = km.group(1)
    seg = code[encl[4] + km.end():off]
    return re.search(r"(?<![\w.])%s\b" % re.escape(cont), seg) is not None


def _report_unused(res):
    import collections
    c = collections.Counter(r[2] for r in res["rows"])
    print("sites", res["sites"], "tokens", res["tokens"], dict(c))
    for r in res["rows"]:
        if r[2] in ("B", "R"):
            print(r[2], r[0], r[1], [".".join(d[1:]) for d in r[3]], sorted(set(x[1] for x in r[4])))
    for r in res["rej"]:
        print("REJ", r)


# ---------------------------------------------------------------- the R3 M2 / M4 helpers

CENSUS_SKIP = [None]   # the census-skip control: a census that drops one site must turn G13-count red

_HIDE_ALL = (
    # foreach (var r in L) r(.m)*.SetActive(false)
    re.compile(r"foreach\s*\(\s*var\s+(\w+)\s+in\s+(\w+)\s*\)\s*\{?\s*\1(?:\s*\.\s*\w+)*\s*\.\s*SetActive\s*\(\s*false\s*\)"),
    # for (int i = 0; i < L.Count; i++) L[i](.m)*.SetActive(false)
    re.compile(r"for\s*\(\s*int\s+(\w+)\s*=\s*0\s*;\s*\1\s*<\s*(\w+)\s*\.\s*(?:Count|Length)\s*;[^)]*\)\s*\{?\s*"
               r"\2\s*\[\s*\1\s*\](?:\s*\.\s*\w+)*\s*\.\s*SetActive\s*\(\s*false\s*\)"),
)
_SHOW = re.compile(r"\.\s*SetActive\s*\(\s*(?!false\b)[^)\s]")


def _reshow_rx(recv, chain):
    """A non-false SetActive on `recv` + `chain` (recv a regex)."""
    return re.compile(r"%s%s\s*\.\s*SetActive\s*\(\s*(?!false\b)[^)\s]" % (recv, re.escape(chain).replace(r"\.", r"\s*\.\s*")))


def _stmt_end(code, j):
    """End (exclusive) of the statement starting at j: a brace block, or up
    to its `;` (a nested braceless if/for/while/else counted through)."""
    while j < len(code) and code[j].isspace():
        j += 1
    if j < len(code) and code[j] == "{":
        return _brace_end(code, j) + 1
    m = re.compile(r"(?:if|for|foreach|while|using|lock)\s*\(").match(code, j)
    if m:
        sp = _arg_spans(code, m.end() - 1)
        e = _stmt_end(code, sp[-1][1] + 1) if sp else j + 1
        if code.startswith("if", j):
            k = e
            while k < len(code) and code[k].isspace():
                k += 1
            if re.compile(r"else\b").match(code, k):
                e = _stmt_end(code, k + 4)
        return e
    if re.compile(r"else\b").match(code, j):
        return _stmt_end(code, j + 4)
    depth = 0
    while j < len(code):
        c = code[j]
        if c in "([{":
            depth += 1
        elif c in ")]}":
            if depth == 0:
                return j
            depth -= 1
        elif c == ";" and depth == 0:
            return j + 1
        j += 1
    return j


def _if_chains(code, a, b):
    """[[(arm start, arm end), ...]] for every if/else-if/else chain in
    code[a:b]: its arms in order (the then-statement of each if, then the
    final else)."""
    out = []
    for m in re.finditer(r"(?<![\w.])if\s*\(", code[a:b]):
        p = a + m.start()
        if re.search(r"\belse\s*$", code[max(a, p - 12):p]):
            continue                              # an arm of an earlier chain
        arms, j = [], p
        while True:
            sp = _arg_spans(code, j + code[j:].index("(")) if "(" in code[j:j + 8] else None
            if not sp:
                break
            s0 = sp[-1][1] + 1
            e = _stmt_end(code, s0)
            arms.append((s0, e))
            k = e
            while k < b and code[k].isspace():
                k += 1
            if not re.compile(r"else\b").match(code, k):
                break
            k += 4
            while k < b and code[k].isspace():
                k += 1
            if re.compile(r"if\s*\(").match(code, k):
                j = k
                continue
            arms.append((k, _stmt_end(code, k)))
            break
        if arms:
            out.append(arms)
    return out


def _lambda_spans(code, a, b):
    """(start, end) of every lambda or anonymous-delegate body in code[a:b]
    (block or expression form)."""
    out = [(s0, s1) for (s0, s1, _h) in _contexts(code, a, b)[1:]]
    for m in re.finditer(r"(?<![\w.])delegate\s*(?:\([^()]*\))?\s*\{", code[a:b]):
        o = a + m.end() - 1
        out.append((o, _brace_end(code, o) + 1))
    return out


def _executes(tree, n, w, hide, o):
    """SETTINGS-R5 H3: (runs, conditional) for the statement at o in method
    w of file n, relative to the hide at `hide` (None inside a callee):
    runs is False when o is inside a lambda or anonymous delegate the hide
    is not in, under a constant-false condition, in an arm exclusive with
    the hide's (another arm of the same if/else chain), or past an
    unconditional exit of the hide's block; conditional is True when an
    if/loop/switch holds o but not the hide (the re-show may be skipped)."""
    code = tree.code[n]
    a, b = w[4], w[5]
    for (s0, s1) in _lambda_spans(code, a, b):
        if s0 <= o < s1 and not (hide is not None and s0 <= hide < s1):
            return (False, False)
    for m in re.finditer(r"(?<![\w.])(?:if|while)\s*\(\s*(?:false|!\s*true)\s*\)", code[a:b]):
        s0 = a + m.end()
        if s0 <= o < _stmt_end(code, s0):
            return (False, False)
    cond = False
    for arms in _if_chains(code, a, b):
        ia = [k for k, (s0, s1) in enumerate(arms) if s0 <= o < s1]
        ih = [k for k, (s0, s1) in enumerate(arms) if hide is not None and s0 <= hide < s1]
        if ia and ih and ia[0] != ih[0]:
            return (False, False)
        if ia and not ih:
            cond = True
    for m in re.finditer(r"(?<![\w.])(?:for|foreach|while|switch)\s*\(", code[a:b]):
        sp = _arg_spans(code, a + m.end() - 1)
        if not sp:
            continue
        s0, s1 = sp[0][0], _stmt_end(code, sp[-1][1] + 1)
        if s0 <= o < s1 and not (hide is not None and s0 <= hide < s1):
            cond = True
    if hide is not None:
        bo, bc = _g18_block(code, w, hide)
        if o >= bc:
            j, depth = hide, 0
            while j < bc:
                c = code[j]
                if c == "{":
                    depth += 1
                elif c == "}":
                    depth -= 1
                elif depth == 0:
                    em = re.compile(r"(?<![\w.])(?:return|break|continue|throw)\b").match(code, j)
                    if em and (j == 0 or not (code[j - 1].isalnum() or code[j - 1] == "_")):
                        k = j - 1
                        while k > bo and code[k].isspace():
                            k -= 1
                        prev = code[k]
                        if prev in ";{}" and not re.search(r"\belse\s*$", code[max(bo, k - 6):k + 1]):
                            return (False, False)
                j += 1
    return (True, cond)


def _reshows_in(tree, n, lo, hi, coll, chain, depth, seen, hide=None):
    """[(offset, how, conditional)]: the re-shows of an element of list
    `coll` (with the member chain `chain`) in code[lo:hi] of file n that
    EXECUTE (SETTINGS-R5 H3, _executes): on `coll[e]`, on a local
    initialized from `coll[e]`, on a foreach variable over coll, through a
    synchronous plugin callee handed `coll[e]` (or such a local) whose own
    re-show executes, and inside a callee that re-shows an element of coll
    itself (a GetOrCreate); the call site must execute too; callees to
    depth 2."""
    code = tree.code[n]
    out = []
    w = tree.enclosing(n, lo)
    if w is None:
        return out

    def ex(o):
        return _executes(tree, n, w, hide, o)
    for m in _reshow_rx(r"(?<![\w.])%s\s*\[[^\[\]]*\]" % re.escape(coll), chain).finditer(code, lo, hi):
        r_, c_ = ex(m.start())
        if r_:
            out.append((m.start(), "%s[..]%s" % (coll, chain), c_))
    aliases = set()
    if w is not None:
        for pos, nm, typ, init in _decls(tree, w):
            if init and (re.match(r"^%s\s*\[" % re.escape(coll), init) or init.strip() == "foreach:" + coll):
                aliases.add(nm)
    for a in sorted(aliases):
        for m in _reshow_rx(r"(?<![\w.])%s" % re.escape(a), chain).finditer(code, lo, hi):
            r_, c_ = ex(m.start())
            if r_:
                out.append((m.start(), "%s (an element of %s)%s" % (a, coll, chain), c_))
    if depth >= 2:
        return out
    for cm in re.finditer(r"(?<![\w.])(\w+)\s*\(", code[lo:hi]):
        name = cm.group(1)
        if name in _KEYWORDS or not tree.by_name.get(name):
            continue
        site_runs, site_cond = ex(lo + cm.start())
        if not site_runs:
            continue                              # a call that never runs on the hide's path
        pos = lo + cm.end() - 1
        spans = _arg_spans(code, pos)
        for t in tree.by_name[name]:
            key = (t[0], t[6], coll, chain)
            if key in seen or (w is not None and t[0] == w[0] and t[6] == w[6]):
                continue
            seen.add(key)
            ps = _params(t[3])
            for k, (x, y) in enumerate(spans):
                av = norm(code[x:y])
                if k < len(ps) and (re.match(r"^%s\s*\[" % re.escape(coll), av) or av in aliases):
                    for pm in _reshow_rx(r"(?<![\w.])%s" % re.escape(ps[k][1]), chain).finditer(tree.code[t[0]], t[4], t[5]):
                        r2, c2 = _executes(tree, t[0], t, None, pm.start())
                        if r2:
                            out.append((lo + cm.start(), "%s(%s) re-shows its parameter %s at line %d"
                                        % (name, av, ps[k][1], _line(tree.code[t[0]], pm.start())), site_cond or c2))
                            break
            # a callee re-showing an element of the list itself: only a static
            # list names the same object in another method's scope
            if coll in tree.static_fields and w is not None and coll not in _locals(tree, w, lo):
                for (o2, how, c2) in _reshows_in(tree, t[0], t[4], t[5], coll, chain, depth + 1, seen):
                    out.append((lo + cm.start(), "%s re-shows %s" % (name, how), site_cond or c2))
            seen.discard(key)
    return out


def same_frame_problems(tree):
    """C2 (W41c), receiver-associated (SETTINGS-R4 H3): ([hide sites], [problems]).
    Every loop in the plugin that hides a whole list of objects (the two
    forms of _HIDE_ALL: `foreach (var r in L) r.CH.SetActive(false)` and
    `for (..) L[i].CH.SetActive(false)`) gets one disposition:
    * DEFERRED: the method returns before the hide while a press is held
      (ClickHandler.PressHeldUnder, or a guard on Input.GetMouseButton(0) and
      Input.GetMouseButtonUp(0)) - the live pools - and, when it does run,
      re-shows exactly as below (a deferral alone proves nothing);
    * RE-SHOWN: a non-false SetActive on the SAME receiver - `L[e].CH`, a
      local initialized from `L[e]`, a foreach variable over L, a parameter
      of a synchronous plugin callee handed `L[e]`, or inside a callee that
      re-shows an element of L (a GetOrCreate) - later in the same
      synchronous body: no yield, async or await in the method, no
      coroutine start or Invoke between the hide and that re-show. A
      SetActive on any other object never counts. SETTINGS-R5 H3: the
      re-show must EXECUTE (_executes), in the hide's method and in every
      callee on the path, call sites included: never inside a lambda or
      anonymous delegate (block or expression), under a constant-false
      condition, in an arm exclusive with the hide's, or past an
      unconditional exit of the hide's block. A re-show under a condition
      the hide does not share is RETIRED OR RE-SHOWN: a row it skips stays
      hidden (the retired half below), a row it reaches is re-shown;
    * RETIRED: the block holding the hide ends in `return` with no re-show
      of L in it, or (R5 H3) the hide sits in one arm of an if/else chain
      and every re-show of L in the method lies in another arm (the rows
      give way to another view in this state) - a hidden handler is not
      polled, the flush polls active members only, and the later-frame
      enable voids its press - G15).
    A hide none of these proves is a problem naming the site, never
    skipped. A tail hide (`for (int i = n; ...)`, the surplus rows past the
    new count) does not match _HIDE_ALL. Each hide site is returned as
    (file, line, list, method, disposition)."""
    hides, out = [], []
    for n, code in sorted(tree.code.items()):
        for rx in _HIDE_ALL:
            for m in rx.finditer(code):
                line = code.count("\n", 0, m.start()) + 1
                coll = m.group(2)
                hm = re.search(r"((?:\s*\.\s*\w+)*)\s*\.\s*SetActive\s*\(\s*false\s*\)$", m.group(0))
                chain = norm(hm.group(1)).replace(" ", "") if hm else ""
                w = tree.enclosing(n, m.start())
                site = "%s:%d" % (n, line)
                if w is None:
                    hides.append((n, line, coll, None, "none"))
                    out.append("%s hides %s outside any method" % (site, coll))
                    continue
                pre = code[w[4]:m.start()]
                defer = ""
                if "PressHeldUnder(" in pre:
                    defer = "deferred (ClickHandler.PressHeldUnder before the hide) and "
                elif re.search(r"Input\s*\.\s*GetMouseButton\s*\(\s*0\s*\)\s*\|\|\s*Input\s*\.\s*GetMouseButtonUp\s*\(\s*0\s*\)", pre) \
                        and re.search(r"\breturn\s*;", pre):
                    defer = "deferred (a held or released mouse button returns before the hide) and "
                body = code[w[4]:w[5]]
                if re.search(r"\byield\b|\basync\b|\bawait\b", body) or re.search(r"\bIEnumerator\b", w[2] or ""):
                    hides.append((n, line, coll, w[1], "none"))
                    out.append("%s %s hides %s in an iterator or async body" % (site, w[1], coll))
                    continue
                bo, bc = _g18_block(code, w, m.start())
                rs = sorted(_reshows_in(tree, n, m.end(), w[5], coll, chain, 0, set(), hide=m.start()))
                inblock = [r for r in rs if r[0] < bc]
                tail = code[m.end():bc]
                if not inblock and not defer and re.search(r"\breturn\s*;\s*$", tail):
                    hides.append((n, line, coll, w[1], "retired: its block returns with no re-show of %s" % coll))
                    continue
                if not rs and not defer:
                    # SETTINGS-R5 H3: retired by exclusion - the hide sits in one
                    # arm of an if/else chain and every re-show of the list the
                    # method writes lies in another arm (the list is shown in the
                    # other states, never on this path)
                    allr = sorted(_reshows_in(tree, n, w[4], w[5], coll, chain, 0, set(), hide=None))
                    arms = [ar for ar in _if_chains(code, w[4], w[5]) if any(s0 <= m.start() < s1 for s0, s1 in ar)]
                    excl = [r for r in allr if any(any(s0 <= r[0] < s1 for s0, s1 in ar if not (s0 <= m.start() < s1))
                                                   for ar in arms)]
                    if excl:
                        hides.append((n, line, coll, w[1], "retired: the arm holding the hide re-shows no %s; its "
                                      "re-shows are in exclusive arms (lines %s)"
                                      % (coll, ", ".join(str(_line(code, r[0])) for r in excl))))
                        continue
                if not rs:
                    hides.append((n, line, coll, w[1], "none"))
                    out.append("%s %s hides %s and never re-shows it in the same body" % (site, w[1], coll))
                    continue
                first, how, cond_ = rs[0]
                if all(r[2] for r in rs):
                    how = "retired or re-shown: %s, under a condition the hide does not share (a row it skips " \
                          "stays hidden; G13b voids its press)" % how
                if re.search(r"\bStartCoroutine\b|(?<![\w.])Invoke(?:Repeating)?\s*\(", code[m.end():first]):
                    hides.append((n, line, coll, w[1], "none"))
                    out.append("%s %s defers between the hide of %s and its re-show" % (site, w[1], coll))
                    continue
                bm = _brace_map(code)
                if any(o < first < c_ and re.search(r"=>\s*$", code[max(w[4], o - 12):o])
                       for o, c_ in bm.items() if w[4] <= o < first and not (o < m.start() < c_)):
                    hides.append((n, line, coll, w[1], "none"))
                    out.append("%s %s re-shows %s inside a lambda" % (site, w[1], coll))
                    continue
                hides.append((n, line, coll, w[1], ("%s%s at line %d" if how.startswith("retired or") else
                                                    "%sre-shown by %s at line %d") % (defer, how, _line(code, first))))
    if not hides:
        out.append("no list hide found: the C2 enumeration matched nothing")
    return hides, out


def drive_registry(drv_lits):
    """(dispatch arm ids, accepted ids) of the settings drive, read from its
    literal view (comments blanked, string contents kept)."""
    arms = set(re.findall(r'\bcase\s+"(\w+)"\s*:\s*return\s+Drive\w+\(\s*\)\s*;', drv_lits))
    acc = set()
    for name in ("SettingsDriveScenarios", "SettingsDriveNamed"):
        m = re.search(r"\b%s\s*=\s*\{([^}]*)\}" % name, drv_lits)
        if m:
            acc |= set(re.findall(r'"(\w+)"', m.group(1)))
    return arms, acc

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
     ["G1-q", "G18-target"]),   # R4: the restored cell's callback also reads an unbound pooled target
    ("M10-listener-invokes-without-the-gesture",
     lambda t: _sub(t, N, "if (h != null) h.FromButton(); };", "if (h != null && h.onClick != null) h.onClick(); };"),
     ["G10-listener", "G5-once"]),
    ("M11-createbutton-guarded-listener-restored",
     lambda t: _sub(t, N, "new object[]{ClickHandler.ButtonListener(go)}",
                    "new object[]{new UnityEngine.Events.UnityAction(()=>{if(ClickGuard.Claim(go))onClick();})}"),
     ["G10-census", "G10-listener", "G8-factory"]),
    ("M12-wirebutton-guarded-listener-restored",
     lambda t: _sub(t, N, "add.Invoke(ev, new object[] { ClickHandler.ButtonListener(btn) });",
                    "add.Invoke(ev, new object[] { (UnityEngine.Events.UnityAction)(() => onClick()) });"),
     ["G10-census", "G10-listener"]),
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
     ["G12-sdr-shared", "G7-guardkey"]),
    ("M16-sdr-confirm-takes-the-arming-frame",
     lambda t: _sub(t, N, "                    if (Time.frameCount == sdrArmFrame) return;   // the arming gesture's own frame (M1)\n"
                          "                    var id = MatchTracker.LocalSteamId;",
                    "                    var id = MatchTracker.LocalSteamId;"),
     ["G12-sdr-frame"]),
    ("M17-release-ignores-the-identity",
     lambda t: _sub(t, N, "bool click = pressed && !dragged && SameTarget() && SameDisplay();",
                    "bool click = pressed && !dragged && SameDisplay();"),
     ["G21-digest", "G5-release"]),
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


PC, DRV = "PlayerCardsUI.cs", "NativeUI.SettingsDrive.cs"


def _filltile_unbound(t):
    """R3 M3 counterexample 2: FillTile copied to an unbound FillTileUnbound
    and the binder's fill routed to the copy, the bound original left in place."""
    src = t[PC]
    code = mask(src)[0]
    m = re.search(SIG["FillTile"], code)
    ab = span_at(code, SIG["FillTile"])
    assert m and ab
    copy = src[m.start():ab[1] + 1].replace("private static void FillTile(", "private static void FillTileUnbound(", 1)
    bind = "\n            PoolBinding.Bind(t.root, p != null ? p.print_id : null);"
    bind2 = "\n            if (t.btnDupes != null) PoolBinding.Bind(t.btnDupes, DupesKey(p != null ? p.print_id : null, t.dupes, t.dupeIds));"
    assert copy.count(bind) == 1 and copy.count(bind2) == 1
    copy = copy.replace(bind, "").replace(bind2, "")   # SETTINGS-R6 H4: the copy carries neither binding
    out = src[:ab[1] + 1] + "\n\n        " + copy + src[ab[1] + 1:]
    call = "FillTile(binderTiles[i], p, d, others);"
    assert out.count(call) == 1
    return dict(t, **{PC: out.replace(call, "FillTileUnbound(binderTiles[i], p, d, others);")})


R3_MUTANTS = (
    ("M28-parameterless-claim-restored",
     lambda t: _sub(t, N, "bdClick.onClick = () => { if (ClickGuard.Claim(bd)) HideCardPreview(); };",
                    "bdClick.onClick = () => { if (ClickGuard.Claim()) HideCardPreview(); };"),
     ["G7-guardkey"]),
    ("M29-ondisable-clears-the-press",
     lambda t: _sub(t, N, "private void OnDisable() { disabledFrame = Time.frameCount; drvRelease = false; }",
                    "private void OnDisable() { pressed = false; disabledFrame = Time.frameCount; drvRelease = false; }"),
     ["G15-life"]),
    ("M30-later-frame-enable-keeps-the-press",
     lambda t: _sub(t, N, "if (disabledFrame != Time.frameCount || (!held && !releasedNow)) { ClearPress(); return; }",
                    "if (!held && !releasedNow) { ClearPress(); return; }"),
     ["G15-life"]),
    ("M31-live-rebuild-not-deferred",
     lambda t: _sub(t, N, "            if (liveBetsContainer != null && ClickHandler.PressHeldUnder(liveBetsContainer.transform)) return;\n", ""),
     ["G16-live"]),
    ("M32-tile-swap-drops-the-press",
     lambda t: _sub(t, PC, "            ClickHandler.CarryPress(t.textBlock, t.face, () =>\n            {\n"
                          "                t.face.SetActive(true);\n                if (t.textBlock != null) t.textBlock.SetActive(false);\n"
                          "                PlaceTopCard(t);\n            });\n",
                    "            t.face.SetActive(true);\n            if (t.textBlock != null) t.textBlock.SetActive(false);\n"
                    "            PlaceTopCard(t);\n"),
     ["G16-tile"]),
    ("M33-yield-between-hide-and-show",
     lambda t: _sub(t, N, "foreach(var r in lbRows)r.root.SetActive(false);",
                    "foreach(var r in lbRows)r.root.SetActive(false);yield return null;"),
     ["G16-sameframe"]),
    ("M34-coroutine-between-hide-and-show",
     lambda t: _sub(t, N, "foreach(var r in cardRows)r.root.SetActive(false);",
                    "foreach(var r in cardRows)r.root.SetActive(false);Plugin.Instance.StartCoroutine(CardRowsLater());"),
     ["G16-sameframe"]),
    ("M35-g12-not-accepted",
     lambda t: _sub(t, DRV, '"g11", "g12", "g13",', '"g11", "g13",'),
     ["G17-registry"]),
    ("M36-arm-without-an-accepted-id",
     lambda t: _sub(t, DRV, '                case "g13": return DriveG13();\n',
                    '                case "g13": return DriveG13();\n                case "g99": return DriveG13();\n'),
     ["G17-registry"]),
    ("M37-counterexample-alias-registers-a-raw-callback",
     lambda t: _sub(t, N, "add.Invoke(ev, new object[] { ClickHandler.ButtonListener(btn) });",
                    "add.Invoke(ev, new object[] { ClickHandler.ButtonListener(btn) }); var add2 = add; "
                    "add2.Invoke(ev, new object[] { (UnityEngine.Events.UnityAction)(() => onClick()) });"),
     ["G10-census"]),
    ("M38-counterexample-unbound-filltile-copy", _filltile_unbound, ["G13-bind"]),
)


R4_MUTANTS = (
    # SETTINGS-R4 H2, the reviewer's two counterexamples: a qualified adder
    # registering a raw listener after CreateButton's own registration, and
    # a captured alias of a static collection indexed in a callback whose
    # binding is removed. Each must be a REJECT naming its line.
    ("M39-counterexample-qualified-adder-raw-listener",
     lambda t: _sub(t, N, "new object[]{ClickHandler.ButtonListener(go)});}",
                    "new object[]{ClickHandler.ButtonListener(go)});UIFactory.mOnClickAdd.Invoke(pBtnOnClick.GetValue(btn),\n"
                    "       new object[]{new UnityEngine.Events.UnityAction(()=>onClick())});}"),
     ["G10-census"]),
    ("M40-counterexample-captured-collection-alias",
     lambda t: _subs(t, [
         (N, "                GameObject sesBtn=null;\n                var tComp=t as Component;",
             "                GameObject sesBtn=null;\n                var recentKeys=ovtRecentSessionKeys;\n                var tComp=t as Component;"),
         (N, "()=>{if(idx<ovtRecentSessionKeys.Count)OpenSessionReport(\"series\",ovtRecentSessionKeys[idx]);}",
             "()=>{if(idx<recentKeys.Count)OpenSessionReport(\"series\",recentKeys[idx]);}"),
         (N, "                if(ovtRecentSessionBtns[i]!=null)PoolBinding.Bind(ovtRecentSessionBtns[i],ovtRecentSessionKeys[i]);",
             "")]),
     ["G13-bind"]),
    ("M47-flush-removed-from-tick",
     lambda t: _sub(t, N, "            ClickHandler.FlushRelease();\n            // Item 13 round 2:", "            // Item 13 round 2:"),
     ["G20-flush"]),
    ("M48-flush-decides-nothing",
     lambda t: _sub(t, N, "                if (driven ? h.drvRelease : realUp) h.Poll();\n", "\n"),
     ["G20-flush"]),
    ("M49-enable-clears-a-press-in-its-release-frame",
     lambda t: _sub(t, N, "if (disabledFrame != Time.frameCount || (!held && !releasedNow)) { ClearPress(); return; }",
                    "if (disabledFrame != Time.frameCount || !held) { ClearPress(); return; }"),
     ["G15-life"]),
    ("M50-carry-does-not-register-the-press",
     lambda t: _sub(t, N, "            livePresses.Add(b);\n", ""),
     ["G20-flush"]),
    ("M68-live-rebuild-without-the-flush",
     lambda t: _sub(t, N, "            ClickHandler.FlushRelease();\n            if (liveBetsContainer != null && ClickHandler.PressHeldUnder(",
                    "            if (liveBetsContainer != null && ClickHandler.PressHeldUnder("),
     ["G20-flush"]),
    ("M51-destroy-keeps-a-dead-member",
     lambda t: _sub(t, N, "        private void OnDestroy() { livePresses.Remove(this); }\n", ""),
     ["G20-flush"]),
    # SETTINGS-R4 H1: the complete target (G18-target)
    ("M52-ffa-bet-binding-without-the-game-number",
     lambda t: _sub(t, N, "FfaBetKey(lobby.lobby_id,playerUi.gameNumber,player.steam_id,playerUi.displayName)",
                    "FfaBetKey(lobby.lobby_id,0,player.steam_id,playerUi.displayName)"),
     ["G18-target"]),
    ("M53-forfeit-binding-removed",
     lambda t: _sub(t, N, "            PoolBinding.Bind(tForfeitBtn, tForfeitPaintedKey);   // SETTINGS-R4 H1\n", ""),
     ["G18-target"]),
    ("M54-forfeit-acts-on-a-recomputed-match",
     lambda t: _sub(t, N, "            if (ForfeitKey(t.tournament_id, matchId) != tForfeitPaintedKey) return;   "
                          "// SETTINGS-R4 H1: only the match the button was painted for\n", ""),
     ["G18-target"]),
    ("M55-ladder-recomputes-the-sku-at-release",
     lambda t: _subs(t, [
         ("TitleLaddersUI.cs", "            if (d.TargetSku != boundSku || d.Price != boundPrice)\n            {\n"
                               "                SetMsgRaw(I18n.Tr(\"<color=#FF8888>The price changed - check the new price and buy again.</color>\"));\n"
                               "                return;\n            }\n", ""),
         ("TitleLaddersUI.cs", "ln.rungs[i].sku == boundSku) { r = ln.rungs[i]; break; }",
                               "ln.rungs[i].sku == d.TargetSku) { r = ln.rungs[i]; break; }")]),
     ["G18-target"]),
    ("M56-lobby-bet-binding-without-the-amount",
     lambda t: _sub(t, N, "                    // all of it is the target a held press keeps.\n"
                          "                    PoolBinding.Bind(row.root,row.lobbyId+\"|\"+row.hasPassword+\"|\"+row.betAmount+\"|\"+LobbyTargetsKey(row.betTargets));",
                    "                    // all of it is the target a held press keeps.\n"
                    "                    PoolBinding.Bind(row.root,row.lobbyId+\"|\"+row.hasPassword+\"|\"+LobbyTargetsKey(row.betTargets));"),
     ["G18-target"]),
    ("M57-shop-binding-without-the-price",
     lambda t: _sub(t, N, " + \"|\" + it.price + \"|\" + r.paintedActive);", " + \"|\" + r.paintedActive);"),
     ["G18-target"]),
    ("M58-card-tier-ignores-the-painted-filter",
     lambda t: _sub(t, N, "            if (cardFilter != boundFilter) return;\n", ""),
     ["G18-target"]),
    # SETTINGS-R4 H3: each list hide's re-show removed (receiver-associated)
    ("M59-live-pool-reshow-removed",
     lambda t: _sub(t, N, "                UnityEngine.Object.Destroy(child);\n            }\n            row.SetActive(true);\n",
                    "                UnityEngine.Object.Destroy(child);\n            }\n"),
     ["G16-sameframe"]),
    ("M60-history-fillrow-reshow-removed",
     lambda t: _sub(t, N, "oppBuildBody);row.root.SetActive(true)", "oppBuildBody);"),
     ["G16-sameframe"]),
    ("M61-leaderboard-reshow-removed-lbprev-left",
     lambda t: _sub(t, N, "row.root.SetActive(true);}UIFactory.SetTextRaw(txtLBCount", "}UIFactory.SetTextRaw(txtLBCount"),
     ["G16-sameframe"]),
    ("M62-cardstats-reshow-removed",
     lambda t: _sub(t, N, " + \"|\" + row.tier);\n                row.root.SetActive(true);}}",
                    " + \"|\" + row.tier);\n                }}"),
     ["G16-sameframe"]),
    ("M63-tournament-bet-pool-reshow-removed",
     lambda t: _sub(t, N, "                UnityEngine.Object.Destroy(row.transform.GetChild(i).gameObject);\n            row.SetActive(true);\n",
                    "                UnityEngine.Object.Destroy(row.transform.GetChild(i).gameObject);\n"),
     ["G16-sameframe"]),
    ("M64-ffa-bet-lobbies-neither-retired-nor-reshown",
     lambda t: _subs(t, [
         (N, "ffaBetLobbyRows[i].root.SetActive(false);\n                return;\n", "ffaBetLobbyRows[i].root.SetActive(false);\n"),
         (N, "                SetFfaBetLobbyHeight(ui,playerRows);\n                ui.root.SetActive(true);\n",
             "                SetFfaBetLobbyHeight(ui,playerRows);\n")]),
     ["G16-sameframe"]),
    ("M65-ffa-browser-reshow-removed",
     lambda t: _sub(t, N, "                    row.root.SetActive(true);\n                }\n                UIFactory.SetText(txtFfaLobbyBody,n==0",
                    "                }\n                UIFactory.SetText(txtFfaLobbyBody,n==0"),
     ["G16-sameframe"]),
    ("M66-hosted-rows-reshow-removed",
     lambda t: _sub(t, N, "                    row.root.SetActive(true);\n                }\n                UIFactory.SetTextRaw(bodyTxt,n==0",
                    "                }\n                UIFactory.SetTextRaw(bodyTxt,n==0"),
     ["G16-sameframe"]),
    ("M67-bracket-reshows-removed",   # all four of the method's re-shows of the pool
     lambda t: (lambda c: (c.count("tBracketRowPool[brkIdx].SetActive(true);") == 3 or None) and
                _sub(dict(t, **{N: c.replace("tBracketRowPool[brkIdx].SetActive(true);", ";")}), N,
                     "row.SetActive(true);\n                        _tBracketRowPurposes.Add(",
                     "_tBracketRowPurposes.Add("))(t[N]),
     ["G16-sameframe"]),
    ("M41-alias-through-a-property",
     lambda t: _sub(t, N, "new object[]{ClickHandler.ButtonListener(go)});}",
                    "new object[]{ClickHandler.ButtonListener(go)});AddViaProp.Invoke(pBtnOnClick.GetValue(btn),"
                    "new object[]{(UnityEngine.Events.UnityAction)(()=>onClick())});}"
                    "\n        private static System.Reflection.MethodInfo AddViaProp => UIFactory.mOnClickAdd;"),
     ["G10-census"]),
)


def _bound_writers():
    """[(file, method tuple)]: every writer the census covers by a
    PoolBinding.Bind in its own body (a pooled read's writer, or a
    re-registering method), from the census itself."""
    tree = tree_of(TEXTS)
    res = pooled(tree)
    keys = set()
    for r in res["rows"]:
        for (wn, wname, h) in r[4]:
            keys.add((wn, h))
    for (n_, line, mname, ok) in res["rewired"]:
        if ok:
            for t in tree.by_name.get(mname, ()):
                if t[0] == n_:
                    keys.add((n_, t[6]))
    out = []
    for (wn, h) in sorted(keys):
        if wn == DRV:
            continue
        t = [x for x in tree.ranges.get(wn, ()) if x[6] == h]
        if t and _bind_calls(tree, t[0]):
            out.append((wn, t[0]))
    return out


def _bind_mutants():
    """One mutant per bound writer (SETTINGS-R3 M3, derived): every
    PoolBinding.Bind call in that writer's body removed, exactly G13-bind
    red. The census proves each bound writer needs its binds; it does not
    attribute each Bind call to one read (a method with two binds naming
    `row`, or a static list's fill, is covered by either)."""
    out = []
    for (wn, t) in _bound_writers():
        code = mask(TEXTS[wn])[0]
        spans = [m.span() for m in re.finditer(r" ?\bPoolBinding\s*\.\s*Bind\s*\([^;]*\);", code[:t[5]])
                 if m.start() >= t[4]]

        def mut(tx, nm=wn, sp=tuple(spans)):
            src = tx[nm]
            for (x, y) in reversed(sp):
                src = src[:x] + src[y:]
            return dict(tx, **{nm: src})
        # R4 H1: a writer that also binds a refused static control (the
        # tournament Forfeit, checked by _g18_direct) loses that binding too
        exp = ["G13-bind", "G18-target"] if (wn, t[1]) in _BIND_ALSO_TARGET else ["G13-bind"]
        out.append(("B%02d-unbound-writer-%s-%s" % (len(out) + 1, wn, t[1]), mut, exp))
    return tuple(out)


_BIND_ALSO_TARGET = {("NativeUI.cs", "RefreshTournaments")}   # binds tForfeitBtn by tForfeitPaintedKey


def _arg_mutants():
    """One mutant per derived click registration (F and V; an E registration
    is a typed value-event lookup, not a click): its listener argument
    replaced by a raw lambda. G10-census is red for each; an F registration
    (a factory's) also turns G10-listener red, the factory gate's own
    check of that listener."""
    out = []
    regs = registrations(tree_of(TEXTS))[0]
    for (name, line, cls, detail) in sorted(regs):
        if cls == "E":
            continue
        src = TEXTS[name]
        a = sum(len(x) + 1 for x in src.split("\n")[:line - 1])
        e = src.index("\n", a)
        m = re.compile(r"new\s+object\s*\[\s*\]\s*\{").search(src, a, e)
        assert m, (name, line)
        j, depth = m.end(), 1
        while depth:
            depth += {"{": 1, "}": -1}.get(src[j], 0)
            j += 1
        raw = "(UnityEngine.Events.UnityAction)(() => {})"
        out.append(("A%02d-raw-listener-%s-%d" % (len(out) + 1, name, line),
                    (lambda nm, s0, s1: lambda t: dict(t, **{nm: t[nm][:s0] + " " + raw + " " + t[nm][s1:]}))(name, m.end(), j - 1),
                    ["G10-census", "G10-listener"] if cls == "F" else ["G10-census"]))
    return tuple(out)


BIND_MUTANTS = _bind_mutants()
ARG_MUTANTS = _arg_mutants()


def test_every_bind_and_registration_has_its_mutant():
    """The generated controls are sized by the source, never a constant."""
    assert len(BIND_MUTANTS) == len(_bound_writers()) > 0
    regs = registrations(tree_of(TEXTS))[0]
    assert len(ARG_MUTANTS) == sum(1 for r in regs if r[2] != "E") > 0


def test_census_resolves_everything_on_this_tree():
    """R4 H2 / D4: the census on this tree - every registration and callback
    site resolved, 0 rejected, 0 uncovered (no R row), and the production
    PoolBinding.Bind sites (outside the settings drive) counted."""
    import collections
    tree = tree_of(TEXTS)
    regs, rrej, tok = registrations(tree)
    res = pooled(tree)
    kinds = collections.Counter(r[2] for r in res["rows"])
    assert rrej == [] and res["rej"] == []
    assert len(regs) == 7 and res["sites"] == res["tokens"]
    assert kinds["R"] == 0 and kinds["B"] > 0
    binds = sum(len(re.findall(r"\bPoolBinding\s*\.\s*Bind\s*\(", c))
                for n, c in tree.code.items() if n != "NativeUI.SettingsDrive.cs")
    assert binds == BIND_SITES, binds


BIND_SITES = 44   # SETTINGS-R6 H4: + the Dupes button's own binding (DupesKey). The production Bind call sites at W41e: + WireButton, the card tier fill and cycle; - the admin flag and ban rows (their buttons bound by WireButton); the shop row bound once, with its painted state (42 at W41d, 37 at f7fd9394)


def test_census_that_skips_a_site_is_red():
    """G13-count's own control: the census with one site dropped."""
    CENSUS_SKIP[0] = 0
    try:
        got = codes(check(TEXTS))
    finally:
        CENSUS_SKIP[0] = None
    assert got == ["G13-count"]


# SETTINGS-R5 H2: the reviewer's three counterexamples, applied exactly as
# given (each green on the R4 census), plus a property getter the census
# cannot read. Each must be red: a non-N row the target gate refuses, or a
# REJECT.
_ART_BIND = ('PoolBinding.Bind(row.root, row.sku + "|" + row.name + "|" + row.price + "|" + row.stock + "|" + '
             'row.catalogReady + "|" + row.isMusic);')
_BLK_BIND = 'PoolBinding.Bind(row.root, row.steamId + "|" + row.name);'
_SES_CB = '()=>{if(idx<ovtRecentSessionKeys.Count)OpenSessionReport("series",ovtRecentSessionKeys[idx]);}'
_SES_ALIAS_CB = '()=>{if(idx<recentKeys.Count)OpenSessionReport("series",recentKeys[idx]);}'
_SES_BIND = 'if(ovtRecentSessionBtns[i]!=null)PoolBinding.Bind(ovtRecentSessionBtns[i],ovtRecentSessionKeys[i]);'
_SES_SLOT = 'if(ovtRecentSessionBtns[i]!=null)PoolBinding.Bind(ovtRecentSessionBtns[i],i);'
_SES_ANCHOR = "                var tComp=t as Component;"
_SES_DECL = "        private static readonly List<string> ovtRecentSessionKeys = new List<string>();\n"


def _ses_alias(decl_prop, local):
    pairs = [(N, _SES_ANCHOR, local + "\n" + _SES_ANCHOR), (N, _SES_CB, _SES_ALIAS_CB), (N, _SES_BIND, _SES_SLOT)]
    if decl_prop:
        pairs.insert(0, (N, _SES_DECL, _SES_DECL + decl_prop + "\n"))
    return lambda t: _subs(t, pairs)


R5_CENSUS_NEGATIVES = (
    ("N-A1-artist-callbacks-bound-to-the-slot",
     lambda t: _subs(t, [(N, _ART_BIND, "PoolBinding.Bind(row.root, i);"), (N, _BLK_BIND, "PoolBinding.Bind(row.root, bi);")]),
     ["G18-target"]),
    ("N-A2-collection-through-a-property",
     _ses_alias("        private static List<string> RecentKeys => ovtRecentSessionKeys;",
                "                var recentKeys=NativeUI.RecentKeys;"),
     ["G18-target"]),
    ("N-A3-collection-assigned-after-its-declaration",
     _ses_alias(None, "                List<string> recentKeys; recentKeys=ovtRecentSessionKeys;"),
     ["G18-target"]),
    ("N-A4-property-getter-the-census-cannot-read",
     _ses_alias("        private static List<string> RecentKeys => isOpen ? ovtRecentSessionKeys : null;",
                "                var recentKeys=NativeUI.RecentKeys;"),
     ["G13-census"]),
)


def test_census_negatives_are_never_n():
    """SETTINGS-R5 H2: under each counterexample the Session or artist
    callback is a non-N row or the census REJECTS it."""
    for cid, mutate, _exp in R5_CENSUS_NEGATIVES:
        tx = mutate(TEXTS)
        tree = tree_of(tx)
        res = pooled(tree)
        lines = [i + 1 for i, s in enumerate(tx[N].split("\n"))
                 if "OpenSessionReport(\"series\",recentKeys[idx])" in s or "CreateButton(\"nm\", row.root.transform, \"Name\"" in s]
        rows = {r[1]: r[2] for r in res["rows"] if r[0] == N}
        hits = [rows.get(ln) for ln in lines if ln in rows]
        assert res["rej"] or (hits and "N" not in hits), (cid, hits, res["rej"][:2])


# SETTINGS-R5 H1: the operation snapshot. N-L1/N-L2 are the reviewer's two
# in-memory ladder replacements (each green on the R4 gate); M69-M74 restore
# a re-derived operation or drop part of a bound one.
TL = "TitleLaddersUI.cs"
R5_OPERATION_NEGATIVES = (
    ("N-L1-ladder-refusal-compares-the-key-with-its-own-lookup",
     lambda t: _sub(t, TL, "            if (d.TargetSku != boundSku || d.Price != boundPrice)\n",
                    "            if (lineId != ln.line)\n"),
     ["G18-target"]),
    ("N-L2-ladder-rung-selected-by-the-derived-sku",
     lambda t: _sub(t, TL, "ln.rungs[i].sku == boundSku) { r = ln.rungs[i]; break; }",
                    "ln.rungs[i].sku == d.TargetSku) { r = ln.rungs[i]; break; }"),
     ["G18-target"]),
    ("M69-dupes-queue-re-derived-from-the-collection",
     lambda t: _sub(t, PC, "            discardQueue.AddRange(DiscardQueueFor(p.print_id, t.dupeIds, dupes));\n",
                    "            if (!dupes) discardQueue.Add(p.print_id);\n            else\n            {\n"
                    "                string key = FaceKey(p);\n                var col = ApiClient.CachedPcCollection;\n"
                    "                if (col != null)\n                    foreach (var o in col.prints)\n"
                    "                        if (o.print_id != p.print_id && FaceKey(o) == key) discardQueue.Add(o.print_id);\n"
                    "            }\n"),
     ["G18-target"]),
    # M70 is also G13-bind: the admin flag and ban rows no longer bind
    # themselves, so without WireButton's binding their buttons are unbound.
    ("M70-wirebutton-replaces-the-callback-without-binding-its-operation",
     lambda t: _sub(t, N, "            try\n            {\n                PoolBinding.Bind(btn, op);\n", "            try\n            {\n"),
     ["G13-bind", "G18-target"]),
    ("M71-admin-win-t1-op-without-its-action",
     lambda t: _sub(t, N, 'AdminOpKey(e.series_id, "complete", 1), () => ConfirmResolveTeam(e, "complete", 1));',
                    'AdminOpKey(e.series_id, "", 0), () => ConfirmResolveTeam(e, "complete", 1));'),
     ["G18-target"]),
    ("M72-dupes-binding-without-its-ids",
     lambda t: _sub(t, PC, "PoolBinding.Bind(t.btnDupes, DupesKey(p != null ? p.print_id : null, t.dupes, t.dupeIds));",
                    "PoolBinding.Bind(t.btnDupes, DupesKey(p != null ? p.print_id : null, t.dupes, null));"),
     ["G18-target"]),
    ("M73-set-active-re-derives-equip-from-the-stats",
     lambda t: _sub(t, N, "                        long apiItemId = painted ? 0L : r.itemId;\n",
                    "                        long apiItemId = ShopItemActive(ApiClient.CachedPlayerStats, r.kind, r.sku, r.itemName) ? 0L : r.itemId;\n"),
     ["G18-target"]),
    ("M74-card-tier-cycles-from-the-current-map",
     lambda t: _sub(t, N, "            if (current != boundTier) return;\n", ""),
     ["G18-target"]),
)


# SETTINGS-R5 H3: a re-show is credited only when it executes. The
# reviewer's negatives: FillRow's sole re-show as an uninvoked block lambda
# (both history lists stay hidden), the leaderboard's in an uninvoked
# expression lambda, and the bracket's two reachable placeholder re-shows
# removed (only the `if (false)` legacy ones left: nothing shows the
# placeholders in any state, so the exclusion that retires the hide's arm
# is gone and the gate is red).
R5_SAMEFRAME_NEGATIVES = (
    ("N-S1-fillrow-reshow-in-an-uninvoked-lambda",
     lambda t: _sub(t, N, "oppBuildBody);row.root.SetActive(true);}",
                    "oppBuildBody);System.Action neverCalled = () => { row.root.SetActive(true); };}"),
     ["G16-sameframe"]),
    ("N-S2-leaderboard-reshow-in-an-uninvoked-expression-lambda",
     lambda t: _sub(t, N, "SetLbRowOutline(row,e.rank<=3);row.root.SetActive(true);}UIFactory.SetTextRaw(txtLBCount",
                    "SetLbRowOutline(row,e.rank<=3);System.Action neverCalled = () => row.root.SetActive(true);}"
                    "UIFactory.SetTextRaw(txtLBCount"),
     ["G16-sameframe"]),
    ("N-S3-bracket-reachable-reshows-removed",
     lambda t: (lambda c: (c.count("tBracketRowPool[brkIdx].SetActive(true);") == 3 or None) and
                dict(t, **{N: c.replace("tBracketRowPool[brkIdx].SetActive(true);", ";", 2)}))(t[N]),
     ["G16-sameframe"]),
)

# SETTINGS-R5 H3: the ten families, each proven separately, by name:
# (method, hidden list) -> the disposition's required opening words.
SAME_FRAME_FAMILIES = {
    "FFA betting": (("RenderFfaBettingSection", "ffaBetLobbyRows"), "retired: its block returns"),
    "FFA browser": (("RenderFfaLobbySection", "ffaBrowserRows"), "retired: the arm holding the hide"),
    "hosted browser": (("RenderHostLobbySection", "rows"), "retired: the arm holding the hide"),
    "live betting": (("RefreshLiveSeries", "liveBetRowPool"), "deferred (ClickHandler.PressHeldUnder before the hide) "
                                                             "and retired or re-shown"),
    "ranked history": (("RefreshHistory", "rankedRows"), "retired or re-shown: FillRow(rankedRows[ri])"),
    "casual history": (("RefreshHistory", "casualRows"), "retired or re-shown: FillRow(casualRows[ri])"),
    "leaderboard": (("RefreshLeaderboard", "lbRows"), "retired or re-shown: row (an element of lbRows)"),
    "card statistics": (("RefreshCardStats", "cardRows"), "retired or re-shown: row (an element of cardRows)"),
    "tournament betting": (("RefreshTournamentBets", "tTournBetRowPool"),
                           "deferred (a held or released mouse button returns before the hide) and retired or re-shown"),
    "bracket placeholders": (("RefreshTournaments", "tBracketRowPool"), "retired: the arm holding the hide"),
}


def test_same_frame_families_each_have_their_disposition():
    """SETTINGS-R5 H3: every whole-list hide is one of the ten families and
    each family carries its stated disposition. "retired" (and the retired
    half of "retired or re-shown"): a hidden handler is not polled,
    FlushRelease drops an inactive member, and a later-frame re-show voids
    the press (G15-life / G13b, G20-flush in the contract test): zero
    activations. "re-shown": the same receiver is shown again in the same
    frame, where SameTarget decides the release (G13)."""
    hides, problems = same_frame_problems(tree_of(TEXTS))
    assert problems == []
    got = {(h[3], h[2]): h[4] for h in hides}
    assert len(got) == len(hides) == len(SAME_FRAME_FAMILIES), sorted(got)
    for fam, (key, want) in sorted(SAME_FRAME_FAMILIES.items()):
        assert key in got, (fam, key)
        assert got[key].startswith(want), (fam, got[key])


# SETTINGS-R6 (ruling ASK10-R6-A1): the digest's mutants. M75 the release
# no longer compares the display; M76 the press records no digest; M77
# CarryPress takes its baseline before the swap; M78 a write of the drive's
# seam outside the drive; M79 a renderer marked volatile outside the table.
R6_DIGEST_MUTANTS = (
    ("M75-release-without-the-display-comparison",
     lambda t: _sub(t, N, "bool click = pressed && !dragged && SameTarget() && SameDisplay();",
                    "bool click = pressed && !dragged && SameTarget();"),
     ["G5-release", "G21-digest"]),
    ("M76-press-records-no-digest",
     lambda t: _sub(t, N, "            pressRoot = RowDigest.RootOf(this); pressDigest = RowDigest.Timed(pressRoot, out pressDigestN, out pressMicros);\n"
                          "            livePresses.Add(this);",
                    "            livePresses.Add(this);"),
     ["G21-digest"]),
    ("M77-carry-baseline-before-the-swap",
     lambda t: _sub(t, N, "            if (swap != null) swap();\n            if (!carry) return;\n",
                    "            if (!carry) { if (swap != null) swap(); return; }\n"),
     ["G21-digest"]),
    ("M78-seam-written-outside-the-drive",
     lambda t: _sub(t, N, "            ClickHandler.FlushRelease();\n            // Item 13 round 2:",
                    "            ClickHandler.FlushRelease(); ClickHandler.DriveSetSkipDisplay(true);\n            // Item 13 round 2:"),
     ["G20-flush", "G21-digest"]),
    ("M79-a-datum-renderer-marked-volatile",
     lambda t: _sub(t, PC, "PoolBinding.Bind(t.btnDupes, DupesKey(p != null ? p.print_id : null, t.dupes, t.dupeIds));",
                    "PoolBinding.Bind(t.btnDupes, DupesKey(p != null ? p.print_id : null, t.dupes, t.dupeIds)); RowDigest.Volatile(t.btnDupes);"),
     ["G21-volatile"]),
)


ALL_MUTANTS = R6_DIGEST_MUTANTS + MUTANTS + R3_MUTANTS + R4_MUTANTS + R5_CENSUS_NEGATIVES + R5_OPERATION_NEGATIVES + R5_SAMEFRAME_NEGATIVES \
    + BIND_MUTANTS + ARG_MUTANTS


@pytest.mark.parametrize("case", ALL_MUTANTS, ids=[m[0] for m in ALL_MUTANTS])
def test_ask10_each_mutation_gives_its_exact_diagnostic_set(case):
    cid, mutate, expected = case
    mutated = mutate(TEXTS)
    assert mutated != TEXTS, cid
    assert codes(check(mutated)) == sorted(expected), (cid, check(mutated))

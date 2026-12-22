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
  (G13-census), finds a PoolBinding.Bind on every writer path of each
  pooled read (G13-bind, a lint), and equals an independent token count of the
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
  is one of the ten listed families, each still found, with its known
  re-show or deferral text pinned (G16-lint, SETTINGS-R6 item 3: a lint,
  not a proof; each family is witnessed in game by drive sf1-sf10,
  test_same_frame_families_each_have_their_witness);
* G18-lint (SETTINGS-R6 item 3; R5's operation layer is withdrawn) the
  operation shapes R5's counterexamples named stay pinned where they are
  (operation_pins): the discard queue is the bound ids, WireButton binds
  before it rewires, each admin op key carries its confirm's action, the
  Dupes binding carries the ids, the ladder refuses on both bound values
  and selects by the bound sku, Set Active takes the painted state, the
  tier cycle refuses a moved tier;
* G20-flush (R4 M1) a release is decided before any repaint:
  FlushRelease polls every active pressed handler over a snapshot, Tick
  and RefreshLiveSeries and the tile swaps call it first, and the
  live-press set is kept at exactly its maintenance points (witness g20,
  in-game only);
* G17-registry (R3 M4) every settings-drive dispatch arm is an accepted
  scenario id (SettingsDriveScenarios or SettingsDriveNamed) and back;
* G19-rule (SETTINGS-R6, ruling ASK10-R6-A1) one finite, fail-closed
  syntactic rule over the enumerated release callbacks: continuations see
  only immutable captures, whitelisted statics and statement-position
  operations; a release reads no fetched store except through a painted
  value, a cited pure/local helper or a keyed accepted row; its tables are
  linted at each callee's definition (condition E2). It runs as its own
  tests (test_g19_*), not inside check(), so each mutant does not pay its
  cost; its negatives are red by the rule alone and by name.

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
            or "if (!ModalAllows()) return;" not in sub \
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
            or "ranO = DrvUgui(o.Row);" not in g12 or "if (ranO && ranR && a1 == a0 && b1 == b0 && n.Are(0, 0))" not in g12 \
            or g13 is None or "SetButtonInteractable(row, false);" not in g13 \
            or "() => SetButtonInteractable(row, true)," not in g13 \
            or "ClickHandler.DriveButtonFrame(true, () => DrvUgui(row))" not in g13 \
            or "if (ran && v1 == v0 && n.Are(0, 0))" not in g13:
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
    # G18-lint (SETTINGS-R6 item 3) the known operation shapes, pinned
    for msg in operation_pins(tree):
        bad("G18-lint", msg)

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
    # G13-drive (SETTINGS-R6 item 3) the drive's counting swap puts the row's
    # callback back in a finally, whatever the gesture did
    dsf = masked.get("NativeUI.SettingsDrive.cs", ("", ""))[0]
    if dsf.count("ch.onClick = () => hits++;") != 1 or dsf.count("finally { if (ch != null) ch.onClick = saved; }") != 1:
        bad("G13-drive", "DrvSameFrame does not restore the row's saved onClick in a finally")
    # W41l (K8, the class swept): DrvRealControl's counting swap chains the real
    # callback and puts it back in a finally, inside that method only
    rcb = span_at(dsf, r"private static IEnumerator DrvRealControl\(")
    rct = dsf[rcb[0]:rcb[1]] if rcb else ""
    for t in ("ch.onClick = () => { hits++; real(); };", "finally { if (ch != null) ch.onClick = real; }"):
        if dsf.count(t) != 1 or rct.count(t) != 1:
            bad("G13-drive", "DrvRealControl does not restore the control's real onClick in a finally")
            break
    # client fold fix 1 (M8): DrvCounts.Watch's counting swap chains each handler's real
    # callback, inside Watch only; Stop puts every one back
    wcb = span_at(dsf, r"internal static DrvCounts Watch\(")
    wct = dsf[wcb[0]:wcb[1]] if wcb else ""
    scb = span_at(dsf, r"internal void Stop\(\)")
    sct = dsf[scb[0]:scb[1]] if scb else ""
    for t, part in (("ch.onClick = () => { c.Calls++; if (real != null) real(); };", wct),
                    ("foreach (var kv in _swapped) if (kv.Key != null) kv.Key.onClick = kv.Value;", sct)):
        if dsf.count(t) != 1 or part.count(t) != 1:
            bad("G13-drive", "DrvCounts does not chain and restore the handlers' real onClick")
            break
    # G22-putback (SETTINGS-R6 L2) the drive's final read of BroadcastCustomMusic
    # is an assert the run fails on, printed as a line the log keeps
    rab = span_at(dsf, r"private static void DrvRestoreBroadcastMusic\(string tag\)")
    rbm = masked.get("NativeUI.SettingsDrive.cs", ("", ""))[1][rab[0]:rab[1]] if rab else ""
    if 'string line = tag + " put back: BroadcastCustomMusic=" + (back ? "true" : "false");' not in norm(rbm) \
            or "if (back) DrvOk(line); else DrvBad(line);" not in norm(rbm):
        bad("G22-putback", "DrvRestoreBroadcastMusic does not assert and print the final BroadcastCustomMusic read")
    # G16-lint (SETTINGS-R6 item 3) the whole-list hides, enumerated and pinned
    for problem in same_frame_lint(tree)[1]:
        bad("G16-lint", problem)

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
    # renderer the digest skips (RowDigest.Volatile: the subtree; SETTINGS-R7
    # H2, RowDigest.VolatileTint: colour and colour tags only), by its marking statement, with what covers
    # the datum it would have shown (VOLATILE_SITES). A marking site not in
    # the table, or a table row with no site, is red.
    got = []
    for name in sorted(masked):
        mc = masked[name][0]
        for m in re.finditer(r"\bRowDigest\s*\.\s*Volatile(?:Tint)?\s*\(", mc):   # SETTINGS-R7 H2: the colour-only mark too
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
    ("NativeUI.SettingsDrive.cs", "DrvPagerRow", "RowDigest.Volatile(DrvGo(cnt));",
     "witness h1pu only, the production pager's count mark in its shape (h1p: the page beside it stays hashed)"),
    # SETTINGS-R7 H2: cosmetic changes no operation consumes
    ("NativeUI.cs", "BuildRankedRow", "RowDigest.VolatileTint(qSearchBtn);",
     "colour only: TickRankedHint's per-frame tint on Search's own Image; Search consumes no colour, its label stays hashed; witnesses h2s (tint: once), h2sx (label: refused)"),
    ("NativeUI.cs", "RefreshFfaTab", "RowDigest.VolatileTint((row.txtName as Component)?.gameObject);",
     "colour only: TickPodiumSparkle's colour tags on the FFA podium name; the characters stay hashed and the row's binding carries the entry; witnesses h2p, h2px"),
    ("NativeUI.cs", "RefreshLeaderboard", "RowDigest.VolatileTint((row.txtName as Component)?.gameObject);",
     "colour only: TickPodiumSparkle's colour tags on the leaderboard podium name; the characters stay hashed and the row's binding carries the player; witnesses h2p, h2px"),
    ("NativeUI.cs", "RefreshTeamTab", "RowDigest.VolatileTint((row.txtName as Component)?.gameObject);",
     "colour only: TickPodiumSparkle's colour tags on the team podium name; the characters stay hashed and the row's binding carries the entry; witnesses h2p, h2px"),
    ("NativeUI.cs", "CreateTeamLiveRow", "RowDigest.Volatile((r.txt as Component)?.gameObject);",
     "the live line's names and watching count; Watch reads only r.gameId, carried by the row's binding (LiveRowKey + gameId); witness h2w"),
    # SHOP-FIX-9: a press and its release on a shop card can see two frames of its picture
    ("NativeUI.cs", "CreateShopRow", "RowDigest.Volatile(row.artImgGO);",
     "the shop card's picture: an animated item's frames change by themselves (TickAnimatedThumbnails) and a face's art can arrive late; every press on the card acts on the item, which the card's binding names (ApplyShopRow: the sku first)"),
    ("PlayerCardsUI.cs", "CreateTile", "RowDigest.Volatile(t.btnDupes);",
     "the copy count and Dupes' shown state: consumed only by Dupes, whose own binding DupesKey(print, count, ids) carries them (refused by identity, witness h2dd); Discard and View act on the print, the tile's binding (h4d, h2da, h2db)"),
    ("NativeUI.SettingsDrive.cs", "DrvTileRow", "RowDigest.Volatile(dupes);",
     "witnesses h4a-h4d, h2da, h2db, h2dd: the tile row in CreateTile's shape"),
    ("NativeUI.SettingsDrive.cs", "DrvSearchRow", "RowDigest.VolatileTint(search);",
     "witnesses h2s and h2sx: BuildRankedRow's mark in its shape"),
    ("NativeUI.SettingsDrive.cs", "DrvMarkedRow", "RowDigest.Volatile(DrvGo(t));",
     "witnesses h2m and h2w: the aggregate's and the live line's marks in their shape"),
    ("NativeUI.SettingsDrive.cs", "DrvPodiumRow", "RowDigest.VolatileTint(DrvGo(name));",
     "witnesses h2p and h2px: the podium names' mark in its shape"),
    ("NativeUI.cs", "BuildLeaderboardTab", "RowDigest.Volatile((txtLBCount as Component)?.gameObject);",
     "SETTINGS-R7 H1: the active-player count beside the pager; Prev/Next consume only lbPagePainted (txtLBPage, hashed)"),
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
# * PROVENANCE (SETTINGS-R5 H2: over every assignment the census reads,
#   never by the text of one declaration alone; SETTINGS-R7 H6: this and
#   every classification below is a fallible SYNTACTIC census
#   classification of the masked source text, not a semantic guarantee -
#   a shape the patterns do not model is classified by what its text looks
#   like, and _H6_PROBES records two such results): a local's provenance
#   is the JOIN of every value the census reads it taking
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
#   plugin CALL RESULT is the join of every return statement the census
#   reads in every overload (two levels of callees). A lazy LINQ view over a static collection is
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
#   object whose initializer text is one whole `new` expression there or a
#   call of a factory method every return statement of which classifies
#   the same way - SETTINGS-R5 H2: a GetOrCreate that can hand back a
#   pooled element classifies as a refill; SETTINGS-R7 H6: this is a
#   SYNTACTIC classification of return-statement text and it is fallible,
#   _H6_PROBES records what it states for the Holder shape and one shape
#   it cannot see),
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


def _content_key(texts):
    """W41k K1: the one cache key for a whole tree, its (name, text) pairs.
    It holds the texts themselves, so an entry is found only for equal
    content, never for an object that happens to reuse a freed address."""
    return tuple(sorted(texts.items()))


def tree_of(texts):
    key = _content_key(texts)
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
    if m and _whole_new(init):                   # R7 H6: `new H{..}.Row` is not an H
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
                        continue
                    via = _param_delegate_targets(tree, n, reg_encl, arg)
                    if via:
                        for cf, cl, tg in via:
                            regs.append((cf, cl, "V", tg))
                    else:
                        rej.append(("G10-census", "%s:%d %s.Invoke registers %s, neither the gesture listener nor a "
                                                  "single-source method" % (n, line, name, norm(arg)[:60])))
                    continue
                rej.append(("G10-census", "%s:%d adder %s used outside a lookup, alias, null test or Invoke" % (n, line, name)))
    tokens = sum(len(re.findall(r'"AddListener"', tree.lits[n])) for n in tree.code)
    return regs, rej, {"lookups": tokens, "adders": len(adders), "invokes": invokes}


def _dparams(ptext):
    """[(type, name)] of a parameter list, split at the top-level commas only
    (a generic's own comma, as in Func<GameObject, UnityAction>, stays in its
    type); whitespace removed from each type."""
    parts, depth, start = [], 0, 0
    for j, ch in enumerate(ptext):
        if ch in "<([{":
            depth += 1
        elif ch in ">)]}":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(ptext[start:j])
            start = j + 1
    parts.append(ptext[start:])
    out = []
    for p in parts:
        p = re.sub(r"=.*$", "", p).strip()
        p = re.sub(r"^(?:this|ref|out|in|params)\s+", "", p)
        m = re.match(r"^(.+?)\s+(\w+)$", p, re.S)
        if m:
            out.append((re.sub(r"\s+", "", m.group(1)), m.group(2)))
    return out


def _param_delegate_targets(tree, n, encl, arg):
    """CLIENT-FOLD-4-FIX1 (F2's one helper for menu clones): a registration
    whose listener is a local the enclosing method takes from one of its OWN
    delegate parameters (`v = ... P(x) ...`, P typed Func<..., UnityAction>)
    is resolved at every call of that method: each call's argument at P's
    place must be a lambda whose one returned value names a method group of
    the calling file (`go => M`, `go => a.B<T>().M`, or a block with exactly
    one `return E;`), in a file whose code names no ClickHandler. One V row
    per call, at the lambda's line. A call that does not resolve rejects the
    whole registration (None), as every other unresolved shape does. A call
    that hands the parameter on unchanged (its argument is a delegate
    parameter of the calling method) is followed to that method's own calls,
    at most three methods deep."""
    if not encl or not re.match(r"^\w+$", arg):
        return None
    code = tree.code[n]
    dm = None
    for dm in re.finditer(r"\b%s\s*=(?![=>])\s*([^;]+);" % re.escape(arg), code[encl[4]:encl[5]]):
        pass
    if dm is None:
        return None
    idx = [i for i, (pt, pn) in enumerate(_dparams(encl[3]))
           if pt.startswith("Func<") and pt.endswith("UnityAction>")
           and re.search(r"(?<![\w.])%s\s*\(" % re.escape(pn), dm.group(1))]
    if len(idx) != 1:
        return None
    return _lambda_sites(tree, n, encl, idx[0], 0)


def _lambda_sites(tree, n, encl, idx, depth):
    """The V rows of every call of the method encl (in file n) at its
    delegate parameter idx: see _param_delegate_targets. None when any call
    does not resolve, or when no call is found."""
    if depth > 3:
        return None
    nparams = len(_dparams(encl[3]))
    own = set(re.findall(r"\bclass\s+(\w+)", tree.code[n]))
    out = []
    for cf, cencl, off, _ in tree.callers(encl[1]):
        c2 = tree.code[cf]
        q = re.search(r"(\w+)\s*\.\s*$", c2[max(0, off - 80):off])
        if q is None and cf != n or q is not None and q.group(1) not in own:
            continue
        spans = _arg_spans(c2, c2.index("(", off))
        if len(spans) != nparams:
            return None
        a, b = _strip_span(c2, *spans[idx])
        lam = c2[a:b]
        if re.match(r"^\w+$", lam) and cencl is not None:
            hand = [i for i, (pt, pn) in enumerate(_dparams(cencl[3]))
                    if pn == lam and pt.startswith("Func<") and pt.endswith("UnityAction>")]
            if len(hand) != 1:
                return None
            more = _lambda_sites(tree, cf, cencl, hand[0], depth + 1)
            if more is None:
                return None
            out.extend(more)
            continue
        lm = _LAMBDA.match(lam)
        if not lm:
            return None
        rest = lam[lm.end():].strip()
        if rest.startswith("{"):
            rets = re.findall(r"\breturn\s+([^;]+);", rest)
            if len(rets) != 1:
                return None
            rest = rets[0].strip()
        tm = re.search(r"(?<![\w])(\w+)$", rest)
        if not tm or rest.endswith(")") or re.search(r"\bClickHandler\b", c2) \
                or not any(t[0] == cf for t in tree.by_name.get(tm.group(1), ())):
            return None
        out.append((cf, _line(c2, a), tm.group(1)))
    return out or None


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


# SETTINGS-R6 item 3: the drive's counting swap. DrvSameFrame (NativeUI.
# SettingsDrive.cs) replaces a live row control's onClick with a counter and
# puts the saved callback back in a finally (pinned in check(), G13-drive):
# a drive seam like the drive writers above, not a production registration,
# so neither the census nor the independent token count enumerates it.
_DRIVE_COUNTERS = {("NativeUI.SettingsDrive.cs", "DrvSameFrame"),
                   ("NativeUI.SettingsDrive.cs", "DrvRealControl"),   # W41l K8: the same swap on a real control, G13-drive
                   ("NativeUI.SettingsDrive.cs", "Watch")}   # client fold fix 1 (M8): DrvCounts.Watch, the G witnesses' counter, G13-drive


def _drive_counter(n, encl):
    return encl is not None and (n, encl[1]) in _DRIVE_COUNTERS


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
            if encl is not None and encl[1] in names or _drive_counter(n, encl):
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
            k += 0 if (e is not None and e[1] in names) or _drive_counter(n, e) else 1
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
            if hasattr(out, "groups"):
                out.groups.append(name)        # G19-rule reads the named method's body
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
    F`, `Class.F`); ("none", why) read to hold neither (a `new`, a literal,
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
    # a plugin call: the join of every return statement read in every overload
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
    statement the census reads in every overload (a syntactic reading) (two levels of callees; beyond, a REJECT)."""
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


# CLIENT-FOLD-6 FIX 1F: the teardown form. A write that EMPTIES a pooled
# field (`F.Clear();`, `F = null;`, `F = new T();`) is a retirement, not a
# refill, when the same block then calls, as a whole statement and with no
# return, throw or yield break between, a plugin method that destroys the page
# roots under which EVERY object the reading callback's method builds stands.
# Shapes only, judged from the tree; a syntactic classification, fallible:
# - destroyed roots (_destroyed_roots): in the called method's own top-level
#   block, `Destroy(Y);` of a static field Y, or a loop
#   `for (int p = 0; p < X.Length; p++) { .. Destroy(X[p]); .. }` over a static
#   array X with no break, continue or return in its body; either may stand
#   under its own operand's null check. A loop over part of X destroys no root.
# - the rows (_builds_under): the callback's method parents everything it
#   builds (each Create*(name, parent, ..) call's parent argument and each
#   SetParent target) to one of its parameters q or to its own locals so
#   parented; a `new GameObject` left unparented, or an Instantiate, fails it.
# - reached from a root (_rooted/_under): every caller passes in q's place a
#   name that is a root's stored page (a local the caller returns, each of
#   whose callers stores the call in a destroyed root), a parameter judged the
#   same way at its own callers, a local or static field built by a plugin
#   call that receives such a name and passes it on, each non-null write of
#   that field judged so (six levels).
_EMPTYING = re.compile(r"\s*(?:\.\s*Clear\s*\(\s*\)|=\s*(?:null|new\s+[\w.]+\s*(?:<[^;(){}]*>)?\s*\(\s*\)))\s*;")
_FOR_ALL = re.compile(r"\bfor\s*\(\s*int\s+(\w+)\s*=\s*0\s*;\s*\1\s*<\s*(\w+)\s*\.\s*Length\s*;\s*(?:\1\s*\+\+|\+\+\s*\1)\s*\)\s*\{")
_DESTROY = re.compile(r"(?:UnityEngine\s*\.\s*)?(?:Object\s*\.\s*)?Destroy\s*\(\s*(\w+)\s*(?:\[\s*(\w+)\s*\])?\s*\)\s*;")
_EXITS = re.compile(r"\breturn\b|\bthrow\b|\byield\s+break\b|\bgoto\b|\bbreak\b|\bcontinue\b")
_PARENT_OF = re.compile(r"(?<![\w.])(?:(?:var|[A-Z]\w*)\s+)?(\w+)\s*=\s*new\s+GameObject\s*\("
                        r"|(?<![\w.])(?:(?:var|[A-Z]\w*)\s+)?(\w+)\s*=\s*(?:\w+\s*\.\s*)?Create\w*\s*\("
                        r"|(?<![\w.])(\w+)\s*\.\s*transform\s*\.\s*SetParent\s*\("
                        r"|(?<![\w.])(?:\w+\s*\.\s*)?(Create\w*)\s*\("
                        r"|(?<![\w.])(Instantiate)\s*\(|\.\s*(SetParent)\s*\(")


def _strip_tf(a):
    return re.sub(r"\s*\.\s*(?:transform|gameObject)$", "", norm(a or ""))


def _destroyed_roots(tree, d):
    """{("F", Y) | ("A", X)}: what method d destroys whole (see above)."""
    code = tree.code[d[0]]
    top = (d[4], d[5])
    out = set()
    for m in _DESTROY.finditer(code, d[4], d[5]):
        if code[m.start() - 1].isalnum() or code[m.start() - 1] in "_." :
            continue
        name, ix = m.group(1), m.group(2)
        if name not in tree.static_fields:
            continue
        cut = max(code.rfind(c, d[4], m.start()) for c in ";{}")
        guard = code[cut + 1:m.start()]
        gm = re.match(r"^\s*(?:if\s*\(\s*(\w+)\s*(?:\[\s*(\w+)\s*\])?\s*!=\s*null\s*\)\s*)?$", guard)
        if not gm or (gm.group(1) is not None and (gm.group(1), gm.group(2)) != (name, ix)):
            continue
        blk = _g18_block(code, d, m.start())
        if ix is None:
            if blk == top and not _EXITS.search(code, d[4], m.start()):
                out.add(("F", name))
            continue
        for fm in _FOR_ALL.finditer(code, d[4], d[5]):
            if fm.end() - 1 != blk[0] or (fm.group(1), fm.group(2)) != (ix, name):
                continue
            if _g18_block(code, d, fm.start()) != top or _EXITS.search(code, d[4], fm.start()) \
                    or _EXITS.search(code, blk[0], blk[1]):
                continue
            out.add(("A", name))
    return out


def _builds_under(tree, r, q):
    """True when everything method r builds is parented to its parameter q,
    directly or through r's own locals so parented (see above)."""
    code = tree.code[r[0]]
    allowed, pending, seen_q = {q}, set(), False
    for m in _PARENT_OF.finditer(code, r[4], r[5]):
        if m.group(5):
            return False                           # Instantiate: a parent the rule cannot read
        if m.group(1):                             # var L = new GameObject(..)
            pending.add(m.group(1))
            continue
        sp = _arg_spans(code, m.end() - 1)
        if m.group(3) or m.group(6):               # L.transform.SetParent(X, ..) / x.SetParent(X, ..)
            if not sp:
                return False
            par = _strip_tf(code[sp[0][0]:sp[0][1]])
            if par not in allowed:
                return False
            seen_q |= par == q
            if m.group(3):
                if m.group(3) in pending:
                    pending.discard(m.group(3))
                    allowed.add(m.group(3))
                elif m.group(3) not in allowed:
                    return False
            continue
        if len(sp) < 2:                            # Create*(name, parent, ..)
            return False
        par = _strip_tf(code[sp[1][0]:sp[1][1]])
        if par not in allowed:
            return False
        seen_q |= par == q
        if m.group(2):
            allowed.add(m.group(2))
    return seen_q and not pending


def _passes_on(tree, g, k):
    ts = [t for t in tree.by_name.get(g, ()) if len(_params(t[3])) > k]
    if not ts:
        return False
    for t in ts:
        pk = _params(t[3])[k][1]
        if not re.search(r"[(,]\s*%s\b(?:\s*\.\s*(?:transform|gameObject))?\s*[,)]" % re.escape(pk),
                         tree.code[t[0]][t[4]:t[5]]):
            return False
    return True


def _built_from(tree, n, expr, off, roots, depth, memo):
    e = (expr or "").strip()
    m = re.match(r"^(?:\w+\s*\.\s*)?(\w+)\s*\(", e)
    if not m:
        return False
    sp = _arg_spans(e, m.end() - 1)
    if not sp or not re.match(r"^\)\s*(?:\.\s*\w+\s*)*$", e[sp[-1][1]:]):
        return False
    for k, (x, y) in enumerate(sp):
        a = _strip_tf(e[x:y])
        if re.match(r"^\w+$", a) and _passes_on(tree, m.group(1), k) \
                and _under(tree, n, a, off, roots, depth - 1, memo):
            return True
    return False


def _stored_in_root(tree, n, roots):
    cs = tree.callers(n[1])
    if not cs:
        return False
    for (cn, cencl, cp, _) in cs:
        pre = tree.code[cn][max(0, cp - 200):cp]
        mm = re.search(r"(?<![\w.])(\w+)\s*(\[[^\[\];]*\])?\s*=\s*$", pre)
        if not mm or (("A" if mm.group(2) else "F"), mm.group(1)) not in roots:
            return False
    return True


def _rooted(tree, m, q, roots, depth, memo):
    key = ("rooted", m[0], m[6], q, depth)
    if key in memo:
        return memo[key]
    memo[key] = False
    names = [p for _, p in _params(m[3])]
    cs = tree.callers(m[1])
    ok = depth > 0 and q in names and bool(cs)
    for (cn, cencl, cp, _) in cs if ok else ():
        ccode = tree.code[cn]
        spans = _arg_spans(ccode, ccode.find("(", cp))
        k = names.index(q)
        if cencl is None or k >= len(spans):
            ok = False
            break
        a = _strip_tf(ccode[spans[k][0]:spans[k][1]])
        if not re.match(r"^\w+$", a) or not _under(tree, cencl, a, cp, roots, depth - 1, memo):
            ok = False
            break
    memo[key] = ok
    return ok


def _under(tree, n, name, off, roots, depth, memo):
    if depth <= 0:
        return False
    if name in [p for _, p in _params(n[3])]:
        return _rooted(tree, n, name, roots, depth, memo)
    code = tree.code[n[0]]
    locs = _locals(tree, n, off)
    wrx = re.compile(r"(?<![\w.])%s\s*=(?![=>])" % re.escape(name))
    if name in locs:
        body = code[n[4]:n[5]]
        if len(wrx.findall(body)) != 1:
            return False                           # declared once, never written again
        rets = re.findall(r"\breturn\b\s*([^;]*);", body)
        if rets and all(norm(x) == name for x in rets) and _stored_in_root(tree, n, roots):
            return True
        return _built_from(tree, n, locs[name][1], off, roots, depth, memo)
    if name not in tree.static_fields:
        return False
    found = False
    for fn_, c in sorted(tree.code.items()):
        for m in wrx.finditer(c):
            if m.start() > 0 and c[m.start() - 1] in "_.":
                continue
            w = tree.enclosing(fn_, m.start())
            if w is None:
                return False
            if name in _locals(tree, w, m.start() + 1):
                continue
            op, rhs = _g18_rhs(c, m.start())
            if op != "=":
                return False
            if re.match(r"^\s*(?:\w+\s*=\s*)*null\s*$", rhs or ""):
                continue
            if not _built_from(tree, w, rhs, m.start(), roots, depth, memo):
                return False
            found = True
    return found


def _torn_down(tree, wn, w, recv, off, encl, memo):
    """The teardown form (see above): True when the write at off empties
    recv and the same block then tears down every row encl builds."""
    code = tree.code[wn]
    if not recv or encl is None or not re.match(r"^\w+$", recv) or not code.startswith(recv, off):
        return False
    em = _EMPTYING.match(code, off + len(recv))
    if not em:
        return False
    blk = _g18_block(code, w, off)
    qs = [p for _, p in _params(encl[3])]
    for cm in re.compile(r"(?<![\w.])(\w+)\s*\(").finditer(code, em.end(), blk[1]):
        pos = cm.start()
        if _g18_block(code, w, pos) != blk or code[code.rfind("\n", 0, pos) + 1:pos].strip():
            continue                               # not a statement of the write's own block
        if _EXITS.search(code, em.end(), pos):
            return False
        sp = _arg_spans(code, cm.end() - 1)
        close = sp[-1][1] if sp else code.find(")", cm.end() - 1)
        if not re.match(r"^\s*\)?\s*;", code[close:close + 4]):
            continue
        for d in tree.by_name.get(cm.group(1), ()):
            roots = _destroyed_roots(tree, d)
            if roots and any(_builds_under(tree, encl, q) and _rooted(tree, encl, q, roots, 6, memo) for q in qs):
                return True
    return False


def _whole_new(expr):
    """SETTINGS-R7 H6: a SYNTACTIC classification of one expression's text,
    fallible: True only when the WHOLE expression is one object-creation
    expression, `new T(..)`, `new T(..) { .. }` or `new T { .. }`, with
    nothing after it. A member access or call on the created object
    (`new Holder { Row = rows[0] }.Row`) is not a creation and classifies
    False. It says nothing about what a constructor or initializer does
    with the object; the recorded probes (_H6_PROBES) state one shape it
    cannot see."""
    e = (expr or "").strip()
    m = re.match(r"^new\s+[\w.]+\s*(?:<[^<>()]*>)?\s*", e)
    if not m:
        return False
    j, seen = m.end(), False

    def close(o, a, b):
        depth = 0
        for k in range(o, len(e)):
            if e[k] == a:
                depth += 1
            elif e[k] == b:
                depth -= 1
                if depth == 0:
                    return k
        return -1

    while j < len(e) and e[j] == "[":            # array ranks: new T[n], new T[] { .. }
        k = close(j, "[", "]")
        if k < 0:
            return False
        j, seen = k + 1, True
        while j < len(e) and e[j].isspace():
            j += 1
    if j < len(e) and e[j] == "(":
        k = close(j, "(", ")")
        if k < 0:
            return False
        j, seen = k + 1, True
        while j < len(e) and e[j].isspace():
            j += 1
    if j < len(e) and e[j] == "{":
        k = close(j, "{", "}")
        if k < 0:
            return False
        j, seen = k + 1, True
    return seen and e[j:].strip() == ""


def _construction(tree, wn, w, kind, recv, off, encl):
    """A write the census CLASSIFIES as building the control's own data
    rather than refilling it - a syntactic classification, fallible (see
    _whole_new): a member write in the registering method, a member write
    on a local whose initializer text is one whole `new` expression or a
    call of a factory _fresh_factory classifies fresh, and an append (grow)
    in the registering method."""
    if encl is not None and w[0] == encl[0] and w[6] == encl[6] and kind in ("member", "grow"):
        return True
    if kind == "member" and recv and re.match(r"^\w+$", recv):
        init = _locals(tree, w, off).get(recv, (None, None))[1] or ""
        if _whole_new(init):
            return True
        fm = re.match(r"^(\w+)\s*\(", init)
        if fm:
            sp = _arg_spans(init, fm.end() - 1)
            whole = bool(sp) and init[sp[-1][1]:].strip() == ")"
            ts = tree.by_name.get(fm.group(1), ())
            # SETTINGS-R5 H2 / R7 H6: classified fresh only when the census
            # classifies every return of every overload as a whole `new`
            # expression (a GetOrCreate that can hand back a pooled element
            # classifies as a refill). A syntactic reading of return
            # statements, not a guarantee about the returned object.
            if whole and ts and all(_fresh_factory(tree, t) for t in ts):
                return True
    return False


def _fresh_factory(tree, t):
    """SETTINGS-R7 H6: a SYNTACTIC census classification, fallible. True
    when the text of every return statement of method t is one whole `new`
    expression (_whole_new), or a non-parameter local every assignment
    text of which (initializer included) is one. An expression-bodied
    method is its one return. No return found: not fresh. It reads return
    statements only; a constructor that stores the object somewhere a later
    fill reuses is invisible to it (_H6_PROBES records that shape)."""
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
        if _whole_new(r):
            continue
        if re.match(r"^\w+$", r) and r in locs and r not in [p for _, p in _params(t[3])]:
            vals = _assigned(tree, t, r, locs)
            if vals is not None and vals and all(_whole_new(v) for v in vals):
                continue
        return False
    return True


# SETTINGS-R7 H6: recorded probes of the fallible freshness classification.
# Each row is (id, plugin text, the method, the RESULT the census states).
# They record what the syntactic census says, not what is true of the
# object: "ctor-registers" is a pooled object the census classifies fresh,
# because a constructor's body is not a return statement it reads.
_H6_PROBES = [
    ("holder", "class Row { public int x; } class Holder { public Row Row; } static class P {"
               " static List<Row> artistRows = new List<Row>();"
               " static Row Make() { return new Holder { Row = artistRows[0] }.Row; } }", "Make", False),
    ("holder-local", "class Row { public int x; } class Holder { public Row Row; } static class P {"
                     " static List<Row> artistRows = new List<Row>();"
                     " static Row Make() { var r = new Holder { Row = artistRows[0] }.Row; return r; } }", "Make", False),
    ("ctor-registers", "class Row { public static List<Row> All = new List<Row>(); public int x;"
                       " public Row() { All.Add(this); } } static class P {"
                       " static Row Make() { return new Row(); } }", "Make", True),
    ("plain-new", "class Row { public int x; } static class P { static Row Make() { return new Row { x = 1 }; } }",
     "Make", True),
    ("pooled", "class Row { public int x; } static class P { static List<Row> artistRows = new List<Row>();"
               " static Row Make() { return artistRows[0]; } }", "Make", False),
]


@pytest.mark.parametrize("pid,text,meth,want", _H6_PROBES, ids=[p[0] for p in _H6_PROBES])
def test_h6_fresh_census_probe_recorded(pid, text, meth, want):
    tree = Tree({"Probe.cs": text})
    ts = list({(t[0], t[4], t[5]): t for t in tree.by_name.get(meth, ())}.values())
    assert len(ts) == 1, "probe %s: method %s indexed at %d spans" % (pid, meth, len(ts))
    got = _fresh_factory(tree, ts[0])
    assert got is want, "probe %s: the census states %s, recorded %s" % (pid, got, want)


def test_h6_holder_probe_discriminates():
    """Negative control: the round-6 prefix test admitted the Holder return
    (the probe is red under it); _whole_new refuses it and still admits a
    creation with an initializer and an array creation."""
    old = re.compile(r"^new\s+[\w.]+\s*(?:<[^<>()]*>)?\s*[({]")
    ret = "new Holder { Row = artistRows[0] }.Row"
    assert old.match(ret), "the old prefix test no longer admits the Holder shape: the control is vacuous"
    assert not _whole_new(ret)
    assert _whole_new("new Row { x = 1 }") and _whole_new("new Row(a, b) { x = 1 }")
    assert _whole_new("new int[] { 1, 2 }") and _whole_new("new List<Row>()")
    assert not _whole_new("new Row().Clone()") and not _whole_new("new Row()[0]")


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
    out.extend(_g18_direct(tree, res))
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
                elif wkind in ("mutate", "assign") and _torn_down(tree, wn, w, recv, off, encl, memo):
                    cover.add((wn, w[1], w[6]))    # CLIENT-FOLD-6 FIX 1F: emptied, then its rows torn down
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
    found on) - else REJECTED as G13-bind. [(file, line, method, covered,
    control text)]."""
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
        out.append((n, line, encl[1], ok, ctrl))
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


# ---------------------------------------------------------------- G16-lint / G18-lint (SETTINGS-R6 item 3)
#
# Ruling ASK10-R6-A1 withdraws the checker's proof claims: R4/R5's same-frame
# proof (a re-show must execute, through every callee) and R5's operation
# layer are deleted. What stays is a lint of KNOWN SHAPES, which a change can
# step around: the guarantee is the runtime display digest (G21-digest) and
# the in-game witnesses (sf1-sf10 for the hides, g21/g22/d0-d9 for the
# operations). Each lint flags exactly the shapes listed below and nothing
# else; the census's pooled/fresh letters (B/N/M/C) are information, it
# enumerates the callbacks and no longer certifies them.
#
# G16-lint: every whole-list hide (the two _HIDE_ALL forms) is one of the ten
# families of SAME_FRAME_FAMILIES, each family's hide is still found, and
# each family's known re-show or deferral text holds its count (in its method,
# or file-wide in NativeUI.cs where the method is None).
SAME_FRAME_PINS = {
    "ranked history": [("RefreshHistory", "FillRow(rankedRows[ri]", 2),
                       (None, "oppBuildBody);row.root.SetActive(true);}", 1)],
    "casual history": [("RefreshHistory", "FillRow(casualRows[ri]", 1)],
    # UI pass 1 (1B): the board fit (FitBoard) now follows the row loop, before the count text.
    # CLIENT-FOLD-6 (WORD-5): the pin holds its left context, the row's tint statement, across the comment that stands
    # between them (blank in the view the lint reads, so any whitespace), so the re-show counts only as the statement of
    # the row loop and never inside a lambda put before it (N-S2, N-S2b). Bug report 470 part A cut the outline call
    # that had been this context.
    "leaderboard": [("RefreshLeaderboard",
                     re.compile(r"UIFactory\.SetImageColor\(row\.hlWrap,LbRowTint\(e\.rank,sel\)\);\s*"
                                r"row\.root\.SetActive\(true\);\}if\(FitBoard\(lbFit"), 1)],
    "card statistics": [(None, " + \"|\" + row.tier);\n                row.root.SetActive(true);}}", 1)],
    "live betting": [("RefreshLiveSeries", "ClickHandler.PressHeldUnder(", 1),
                     (None, "                UnityEngine.Object.Destroy(child);\n            }\n            row.SetActive(true);\n", 1)],
    "tournament betting": [("RefreshTournamentBets", "if (TournBetsMouseHeld())", 1),   # SETTINGS-R7 H5: the deferral on its source
                           (None, "                UnityEngine.Object.Destroy(row.transform.GetChild(i).gameObject);\n"
                                  "            row.SetActive(true);\n", 1)],
    "FFA betting": [(None, "ffaBetLobbyRows[i].root.SetActive(false);\n                return;\n", 1),
                    (None, "                SetFfaBetLobbyHeight(ui,playerRows);\n                ui.root.SetActive(true);\n", 1)],
    "FFA browser": [(None, "                    row.root.SetActive(true);\n                }\n"
                           "                UIFactory.SetText(txtFfaLobbyBody,n==0", 1)],
    "hosted browser": [(None, "                    row.root.SetActive(true);\n                }\n"
                              "                UIFactory.SetTextRaw(bodyTxt,n==0", 1)],
    "bracket placeholders": [("RefreshTournaments", "tBracketRowPool[brkIdx].SetActive(true);", 3),
                             (None, "row.SetActive(true);\n                        _tBracketRowPurposes.Add(", 1)],
}
# a family method that yields, starts a coroutine or Invokes splits its hide
# from its re-show across frames: refused (M33, M34)
_SF_DEFER = re.compile(r"\byield\b|\bStartCoroutine\b|(?<![\w.])Invoke(?:Repeating)?\s*\(")


def _nui_bodies(tree, meth, f="NativeUI.cs"):
    """The literal views (comments blanked, strings kept) of meth's bodies in f."""
    return [tree.lits[f][t[4]:t[5]] for t in tree.by_name.get(meth, ()) if t[0] == f]


def same_frame_lint(tree):
    """G16-lint: ([(file, line, list, method)], [problems])."""
    hides, out = [], []
    fam_of = {v[0]: fam for fam, v in SAME_FRAME_FAMILIES.items()}
    for n, code in sorted(tree.code.items()):
        for rx in _HIDE_ALL:
            for m in rx.finditer(code):
                w = tree.enclosing(n, m.start())
                meth, coll, line = (w[1] if w else None), m.group(2), _line(code, m.start())
                hides.append((n, line, coll, meth))
                if (meth, coll) not in fam_of:
                    out.append("%s:%d %s hides the whole list %s, which is no listed family" % (n, line, meth, coll))
    seen = set((h[3], h[2]) for h in hides)
    for fam, v in sorted(SAME_FRAME_FAMILIES.items()):
        if v[0] not in seen:
            out.append("family %s: no hide of %s in %s" % (fam, v[0][1], v[0][0]))
        for b in _nui_bodies(tree, v[0][0]):
            if _SF_DEFER.search(b):
                out.append("family %s: %s yields, starts a coroutine or Invokes" % (fam, v[0][0]))
    for fam, pins in sorted(SAME_FRAME_PINS.items()):
        for meth, text, want in pins:
            cnt = (lambda s: len(text.findall(s))) if hasattr(text, "findall") else (lambda s: s.count(text))   # a text or a pattern
            got = sum(cnt(b) for b in _nui_bodies(tree, meth)) if meth else cnt(tree.lits["NativeUI.cs"])
            if got != want:
                out.append("family %s: %s holds %d of %r, want %d" % (fam, meth or "NativeUI.cs", got, text, want))
    return hides, out


# G18-lint: the operation shapes R5's counterexamples named, pinned where they
# are: the discard queue is the bound ids, WireButton binds before it
# rewires, each admin op key carries the action its confirm performs, the
# Dupes binding carries the ids, the ladder refuses on both bound values and
# selects its rung by the bound sku, Set Active takes the painted state, and
# the tier cycle refuses a moved tier or filter.
_ADMIN_OP = re.compile(r'AdminOpKey\(e\.series_id, "(\w*)", (\d+)\), \(\) => '
                       r'(?:ConfirmResolveTeam\(e, "(\w*)", (\d+)\)|(ConfirmReverseSeries)\(e\))')


def operation_pins(tree):
    out = []

    def count(f, meth, text):
        if meth is None:
            return tree.lits.get(f, "").count(text)
        bs = _nui_bodies(tree, meth, f)
        return bs[0].count(text) if len(bs) == 1 else -1

    def pin(f, meth, text, want, why):
        got = count(f, meth, text)
        if got != want:
            out.append("%s %s: %s (%r %d times, want %d)" % (f, meth or "(file)", why, text, got, want))

    pin("PlayerCardsUI.cs", "OnDiscardClick", "DiscardQueueFor(p.print_id, t.dupeIds, dupes)", 1,
        "the discard queue is not the bound ids")
    pin("PlayerCardsUI.cs", "OnDiscardClick", "CachedPcCollection", 0, "the discard re-derives from the collection")
    wb = _nui_bodies(tree, "WireButton")
    if len(wb) != 1 or not re.match(r"\s*\{?\s*try\s*\{\s*PoolBinding\.Bind\(btn, op\);", wb[0]):
        out.append("NativeUI.cs WireButton: does not bind its control to its op first, before it replaces the callback")
    pin("PlayerCardsUI.cs", None,
        "PoolBinding.Bind(t.btnDupes, DupesKey(p != null ? p.print_id : null, t.dupes, t.dupeIds));", 1,
        "the Dupes binding does not carry the ids")
    lits = tree.lits.get("NativeUI.cs", "")
    calls = lits.count("AdminOpKey(e.series_id")
    ok = 0
    for m in _ADMIN_OP.finditer(lits):
        if m.group(5) == "ConfirmReverseSeries":
            ok += m.group(1) == "reverse"
        else:
            ok += m.group(1) == m.group(3) and m.group(2) == m.group(4)
    if calls != 4 or ok != calls:
        out.append("NativeUI.cs: %d AdminOpKey(e.series_id ...) bindings, %d carry the action and winner their confirm "
                   "performs, want 4 and 4" % (calls, ok))
    pin("TitleLaddersUI.cs", "OnActionClicked", "if (d.TargetSku != boundSku || d.Price != boundPrice)", 1,
        "the ladder does not refuse on both bound values")
    pin("TitleLaddersUI.cs", "OnActionClicked", "ln.rungs[i].sku == boundSku) { r = ln.rungs[i]; break; }", 1,
        "the ladder rung is not selected by the bound sku")
    pin("NativeUI.cs", None, "long apiItemId = painted ? 0L : r.itemId;", 1, "Set Active does not take the painted state")
    pin("NativeUI.cs", None, "if (current != boundTier) return;", 1, "the tier cycle does not refuse a moved tier")
    pin("NativeUI.cs", None, "if (cardFilter != boundFilter) return;", 1, "the tier cycle does not refuse a moved filter")
    return out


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

# ---------------------------------------------------------------- G19-rule
# SETTINGS-R6 (ruling ASK10-R6-A1, item 2): ONE finite, fail-closed syntactic
# rule over the release callbacks the census enumerates (the bodies _resolve
# returns: a lambda, a method group's method, a forwarded parameter's caller
# arguments, both arms of a ternary). It is a rule about the TEXT of those
# bodies, not a proof about the program: it reads no callee except where the
# table lint (g19_table_problems, condition E2) reads a cited row's own body;
# the stated gap is the bodies of callees called in statement position. It
# trades soundness over all source for coverage over the enumerated callbacks:
# the gap is narrowed to the rule's whitelists, not closed by proof. The
# runtime display digest (G21-digest) is what refuses a release whose row
# changed. Its two clauses:
#
# F1, continuations. In a lambda or anonymous delegate NESTED in a release
#   body, every free identifier is (a) its own parameter or local (a deeper
#   lambda's included), (b) a literal or keyword, (c) an outer local or
#   parameter whose DECLARED type is immutable (G19_IMM, plugin enums and
#   readonly structs; `var` only where _g19_var_type reads its exact type
#   from one of five initializer shapes) or a
#   chain rooted there, (d) a static in G19_W_STATIC, (e) a call in
#   G19_K_CALL in statement position (its result discarded; its arguments
#   are held to these same rules), (f) a G19_K_PURE or G19_K_LOCAL member,
#   or (g) inside the continuation of a fetch in G19_W_FETCH, the store that
#   fetch fills. Anything else is refused.
# F2, release-time reads. In the body outside its nested lambdas: a call
#   whose VALUE is used (an initializer, an operand, a condition, an
#   argument, a return) is a K-PURE or K-LOCAL member or an immutable
#   local's member; a `Type.Member` read of another class is in W-STATIC,
#   K-PURE or K-LOCAL; a captured outer local is immutable, a ROW (a plugin
#   class with a `GameObject root` field) read through its FIELDS only, a UI
#   handle (G19_HANDLES) or a server RECORD (G19_RECORDS), and is assigned
#   exactly once in its method (or declared `= null` and assigned once,
#   unconditionally, in its declaring block); an own-class static read is listed in
#   G19_OWN_STATICS and none of its writes sits in a response continuation
#   (a lambda handed to an ApiClient call) or an iterator (condition E1). A
#   read whose only use is the condition of an `if` whose body is notices
#   and `return` (it can stop the release, never redirect it) is exempt.
#
# Also exempt, each by a named table: notice-call argument lists, locals used
# only in exempt spans, writes (as opposed to reads), enum members and type
# names, display suppliers (G19_DISPLAY_ARGS: what a picker paints), publishers
# of this client's own appearance (G19_K_SELF, statement position only), and
# the reads G19_SITE_ACCEPT keys by (file, method, identifier) with the reason
# that read cannot redirect the operation.
#
# An identifier the rule cannot classify is refused; a callback the census
# cannot resolve to a body is refused. Every refusal is G19-rule.

G19_IMM = {"string", "int", "long", "short", "byte", "sbyte", "uint", "ulong", "ushort", "float", "double",
           "decimal", "bool", "char"}
G19_KW = set("if else for foreach while do switch case default break continue return new typeof sizeof nameof "
             "try catch finally throw using lock in is as out ref params true false null this base var void "
             "await async yield when checked unchecked goto object dynamic".split()) | G19_IMM
# UI handles a release body may hold: reading them is reading the display,
# which the runtime digest compares.
G19_HANDLES = {"GameObject", "Transform", "RectTransform", "Component", "object", "Sprite"}
# Server records: the parse builds a new object per response and nothing
# writes their fields afterwards (each listed type: no `.<field> =` write
# outside ApiClient.cs's parser, checked by g19_records_unwritten).
G19_RECORDS = {"ApiClient.AdminSeriesEntry", "ApiClient.BannedUserEntry", "ApiClient.FlaggedMatchEntry"}
# Statics a release body may name anywhere (reason per row).
G19_W_STATIC = {
    "MatchTracker.LocalSteamId": "the local player's own id: set at sign-in, never by a fetch of another entity",
    "MatchTracker.LocalDisplayName": "the local player's own name, as LocalSteamId",
    "MusicCatalog.VANILLA_SKU": "a const",
    "dirty": "NativeUI's repaint flag: written (set) by a release, never read to choose an operation",
    "txtShopStatus": "a label handle written once at build; a release writes its text",
    "I18N_GRANT_LANG_LABELS": "static readonly array of literals",
    "I18N_GRANT_LANG_CODES": "static readonly array of literals",
    "ApiClient.PriceChangedSentinel": "a const string compared against a response",
    "C_WARN": "static readonly colour", "C_DIM": "static readonly colour", "C_WHITE": "static readonly colour",
    "C_LABEL": "static readonly colour", "C_GOLD": "static readonly colour", "C_GREEN": "static readonly colour",
    "C_RED": "static readonly colour", "C_BLUE": "static readonly colour", "C_TAB": "static readonly colour",
    "C_TABACT": "static readonly colour", "C_BTN": "static readonly colour", "C_SUB": "static readonly colour",
}
# Pure helpers: they read only their arguments (or constant tables).
G19_K_PURE = {
    "ClickGuard.Claim": "NativeUI.cs:44 the control's own debounce key",
    "string": "System.String members", "String": "System.String members", "Mathf": "UnityEngine.Mathf",
    "Math": "System.Math", "Time": "UnityEngine.Time (the clock)", "Color": "UnityEngine.Color",
    # SETTINGS-R7 H4: member entries only for a plugin class (no whole-class row)
    "I18n.Tr": "I18n.cs:940: a catalogue lookup of its argument (the text it returns words a label or notice)",
    "I18n.TrF": "I18n.cs:968: a catalogue lookup of its template, formatted with its arguments",
    "Trunc": "NativeUI.cs: truncates its argument",
    "PointerInsideRect": "the pointer test of the release itself", "PointerOverActive": "the pointer test of the release itself",
    "NativeUI.PointerOverActive": "the pointer test of the release itself", "MouseInsidePickerBox": "the pointer test of the release itself",
    "Vector2": "UnityEngine.Vector2", "Vector3": "UnityEngine.Vector3", "Input": "this client's own input devices",
    "StringComparison": "an enum", "CultureInfo": "System.Globalization", "Array": "System.Array helpers on its arguments",
    "TrShopRefusal": "NativeUI.cs: maps its argument to a message",
}
# Client-local state: written only by this client's own input or engine,
# never by a fetch.
G19_K_LOCAL = {
    # SETTINGS-R7 H4: member entries only for a plugin class (no whole-class row)
    "MusicEngine.IsSelected": "MusicEngine.cs:436: the local engine's own track selection",
    "MusicEngine.IsAlbumEnabled": "MusicEngine.cs:460: the local engine's own album toggles",
    "MusicEngine.PlayPause": "MusicEngine.cs:509: the local player's own playback",
    "MusicEngine.Stop": "MusicEngine.cs:543: the local player's own playback",
    "MusicEngine.Skip": "MusicEngine.cs:556: the local player's own playback",
    "MusicEngine.PlayPrevious": "MusicEngine.cs:578: the local player's own playback",
    "MusicEngine.UseVanilla": "MusicEngine.cs:678: the local engine's own source choice",
    "MusicEngine.LoopEnabled": "the local engine's own loop toggle (a property, MusicEngine.cs line 693)",
    "MusicEngine.ShuffleEnabled": "the local engine's own shuffle toggle (a property, MusicEngine.cs line 706)",
    "MusicAssets.TierReady": "MusicAssets.cs:170: the local asset cache's own tier state",
    "ApiClient.TournamentKind": "the local tournament sub-tab selection (written only by its own buttons)",
    "System.IO": "the local file system", "CosmeticUploadDir": "a local folder path",
    "Plugin.Log": "the plugin logger (a field, Plugin.cs line 35)",
    "Plugin.RankedEnabled": "this client's own config entry (a field, Plugin.cs line 51)",
    "Plugin.BinderSort": "this client's own config entry, the binder order its header button writes (a field, Plugin.cs line 194)",
    "GameStateWatcher.IsInMatch": "the local game state",
    "BroadcastMode.IsBroadcastIdentity": "the local identity check",
}
# Statement-position calls a continuation may make: each is judged at its
# definition (condition E2) as acting only on its arguments or on this
# client's own input state; a callee that reads a fetched store is not here.

# A continuation of one of these fetches may read the store that fetch fills.
G19_W_FETCH = {"ApiClient.FetchArtistsList": "ApiClient.CachedAllArtists",
               "ApiClient.FetchI18nGrants": "ApiClient.CachedI18nGrants",
               "ApiClient.FetchAdminAlerts": "ApiClient.CachedAdminAlerts"}
# Condition E1: each own-class static a release body reads, by its writers'
# class ("input": written only by releases and this client's own UI state;
# "paint": written only by fill and refresh code beside what it renders).
# A static written in a response continuation or an iterator is never here.




# SETTINGS-R7 H4: ShowInfoPopup(title, body) opens a read-only popup that
# paints its two strings and issues nothing: both arguments are display
# suppliers (ModeInfoText.Ffa's live lobby numbers are what the popup shows,
# never an operation's input). The ModeInfoText members are therefore no
# K-PURE entry at all.
G19_DISPLAY_ARGS = {"ShowPicker": (1, 2, 3, 4), "ShowInfoPopup": (0, 1)}
# CLIENT-FOLD-6: the trade's confirm view. OpenConfirm's title (1) and its two card lists (2, 3) are what the view
# paints; the operation is its key (4), made of composeTo, composeGive and composeGet. The view's Yes sends only terms
# whose key is the key the view was opened with (SendProposal: ConfirmPasses against confirmKey), and terms that move
# under the open view close it (RefreshConfirm). test_binder_ui_client.py
# test_g19_the_confirm_view_sends_the_key_it_was_opened_with pins both, each with its mutant.
G19_DISPLAY_ARGS["OpenConfirm"] = (1, 2, 3)


G19_RENDER_RX = r"^(?:Refresh|Render|Fill|Paint|Hydrate|Show|Update|Rebuild|Build|Draw|Layout|Set\w*Visual)"

# External (engine and BCL) classes: a statement-position call of one is an
# operation; a value read needs a K-PURE or K-LOCAL row.
G19_EXTERN = {"Application", "PlayerPrefs", "StringComparer", "Guid", "Convert", "DateTime", "TimeSpan", "Enum",
              "Path", "File", "Directory", "Debug", "GUIUtility", "Screen", "Cursor", "PhotonNetwork", "UnityEngine",
              "System", "Math", "Mathf", "Time", "Color", "Vector2", "Vector3", "Input", "string", "String", "Array",
              "StringComparison", "CultureInfo", "Encoding", "Uri", "Process", "Resources", "Object", "GC"}
G19_K_PURE.update({
    "StringComparer": "System.StringComparer: comparers", "Guid.NewGuid": "a fresh random id",
    "Convert": "System.Convert: conversions of its arguments", "DateTime": "System.DateTime: the clock and parsing",
    "TimeSpan": "System.TimeSpan", "Path": "System.IO.Path: string operations on its arguments",
    "UnityEngine.Object": "the engine's object identity tests", "Encoding": "System.Text.Encoding",
})
G19_K_LOCAL.update({
    "Application": "this client's own process and paths", "PlayerPrefs": "this client's own preference store",
    "Screen": "this client's own screen", "Cursor": "this client's own cursor", "GUIUtility": "this client's IMGUI state",
})
G19_W_STATIC.update({
    "GROUP_MEMBERS": "static readonly literal table (tab groups)",
    "RECORD_PAGES": "static readonly literal table (record pages)",
    "ApiClient.PC_DISCARD_BATCH_CAP": "a const", "C_TOAST": "static readonly colour",
})
# ---- G19 GENERATED BEGIN (scratch gen_tables.py; cites each callee at its definition)
# ---- generated by gen_tables.py from the spec: each plugin callee cited at its definition

G19_K_CALL = {
    'CompetitiveUI.ShowNotification': ('CompetitiveUI.cs:49', 'queues a notice of its text', ()),
    'CompetitiveUI.OpenConfirm': ('CompetitiveUI.cs:5071', 'opens a confirm over its text and its callback', ()),
    'CompetitiveUI.OpenArtistInput': ('CompetitiveUI.cs:5239', 'opens a text input over its arguments', ()),
    'CompetitiveUI.OpenArtistPicker': ('CompetitiveUI.cs:5277', 'opens a picker over the labels and ids it is given', ()),
    'CompetitiveUI.OpenCosmeticTestPreview': ('CompetitiveUI.cs:5508', 'opens a preview of the bytes it is given', ()),
    'ShowArtistResult': ('NativeUI.cs:11007', 'a notice of its two arguments', ()),
    'UIFactory.SetTextRaw': ('NativeUI.cs:1108', 'writes its text to the label it is given', ()),
    'NativeUI.MarkDirty': ('NativeUI.cs:2856', 'sets the repaint flag', ()),
    'MarkDirty': ('NativeUI.cs:2856', 'sets the repaint flag', ()),
    'ShowView': ('MailUI.cs:1010', "switches the mail popup's own view", ()),
    'ResetComposer': ('MailUI.cs:1248', "clears the mail composer's own fields", ()),
    'SetComposeStatus': ('MailUI.cs:1398', "writes the composer's status line", ()),
    'RemoveId': ('MailUI.cs:1652', 'removes the id from the list it is given', ()),
    'FetchBlocks': ('MailUI.cs:778', "refetches this client's own block list", ()),
    'Say': ('PlayerCardsUI.cs:288', 'a notice of its text', ()),
    'ConfirmUnban': ('NativeUI.cs:25526', 'opens the unban confirm for the target id it is given; the confirm unbans that id', ()),
    'BeginOpenHeld': ('PlayerCardsUI.cs:3052', 'opens the held pack whose id it is given', ()),
    'MailClient.AddBlock': ('MailClient.cs:595', 'blocks the steam id it is given', ()),
    'MailClient.Delete': ('MailClient.cs:535', 'deletes the message id it is given', ()),
    'ApiClient.ArtistSetName': ('ApiClient.cs:7664', 'posts its arguments', ()),
    'ApiClient.ArtistSetDesc': ('ApiClient.cs:7676', 'posts its arguments', ()),
    'ApiClient.ArtistSetPrice': ('ApiClient.cs:7652', 'posts its arguments', ()),
    'ApiClient.ArtistSetStock': ('ApiClient.cs:7756', 'posts its arguments', ()),
    'ApiClient.ArtistGift': ('ApiClient.cs:8450', 'posts its arguments', ()),
    'ApiClient.ArtistBlock': ('ApiClient.cs:8462', 'posts its arguments', ()),
    'ApiClient.ArtistStartCatalogPlacementRevision': ('ApiClient.cs:8332', 'posts its arguments', ()),
    'ApiClient.ArtistUpdateCosmeticPlacement': ('ApiClient.cs:8306', 'posts its arguments', ()),
    'ApiClient.AdminSetItemArtist': ('ApiClient.cs:8589', 'posts its arguments', ()),
    'ApiClient.AdminSetArtist': ('ApiClient.cs:8578', 'posts its arguments', ()),
    'ApiClient.AdminSetI18nGrant': ('ApiClient.cs:8554', 'posts its arguments', ()),
    'ApiClient.AdminCreateAlert': ('ApiClient.cs:15974', 'posts its arguments', ()),
    'ApiClient.AdminRevokeAlert': ('ApiClient.cs:15988', 'posts its arguments', ()),
    'ApiClient.FfaCreateLobby': ('ApiClient.cs:20863', 'posts its arguments', ()),
    'ApiClient.FfaJoinLobby': ('ApiClient.cs:20892', 'posts its arguments; whether a refusal is a recovery is its caller\'s argument (SETTINGS-R7 H4)', ()),
    'ApiClient.OvtLobbyCreate': ('ApiClient.cs:23534', 'posts its arguments', ()),
    'ApiClient.TeamLobbyCreate': ('ApiClient.cs:23528', 'posts its arguments', ()),
    'ApiClient.FetchCosmeticSubmissionPreview': ('ApiClient.cs:8284', 'fetches the submission id it is given', ()),
    'ApiClient.FetchActiveTeamSeries': ('ApiClient.cs:3851', 'a fetch', ()),
    'ApiClient.FetchPlayerStats': ('ApiClient.cs:10783', 'a fetch of the id it is given', ('CachedPlayerStats',)),
    'ApiClient.FetchActiveSeries': ('ApiClient.cs:3268', 'a fetch of the id it is given', ('CachedActiveSeries',)),
    'ApiClient.FetchMyBets': ('ApiClient.cs:3479', 'a fetch of the id it is given', ('CachedMyBets',)),
    'ApiClient.FetchRecordsBoard': ('ApiClient.cs:11746', 'a fetch of the board it is given', ()),
    'ApiClient.FetchPcMe': ('ApiClient.cs:4976', 'a fetch of the id it is given', ('CachedPcMe',)),
}
G19_K_SELF = {
    'NametagStyler.PublishToPhoton': ('NametagStyler.cs:378', "republishes the local player's nametag style from the local player's own stats"),
    'PlayerColorCosmetic.PublishLocalProps': ('PlayerColorCosmetic.cs:161', "republishes the local player's colour prop from the local player's own stats"),
    'PlayerColorCosmetic.OnMatchStart': ('PlayerColorCosmetic.cs:188', 're-applies the local colour'),
    'PlayerColorCosmetic.OnMatchEnd': ('PlayerColorCosmetic.cs:209', 'clears the local colour'),
    'PlayerEffectCosmetic.PublishLocalProps': ('PlayerEffectCosmetic.cs:75', "republishes the local player's effect prop from the local player's own stats"),
    'PlayerEffectCosmetic.OnMatchStart': ('PlayerEffectCosmetic.cs:102', 're-applies the local effect'),
    'PlayerEffectCosmetic.OnMatchEnd': ('PlayerEffectCosmetic.cs:117', 'clears the local effect'),
    'CursorColorCosmetic.ApplyFromStats': ('CursorColorCosmetic.cs:101', "re-tints the local hardware cursor from the local player's own stats"),
}
G19_K_PURE.update({
    'NewNonce': 'PlayerCardsUI.cs:285: a fresh random nonce',
    'IsFrameFileName': 'NativeUI.cs:10649: a test of the file name it is given',
    'DupesShardSet': 'PlayerCardsUI.cs:3624: a key of its arguments',
    'SelShardSet': 'PlayerCardsUI.cs:3519: a key of its argument',
    'PcTradeRules.TermsKey': 'PcTradeRules.cs:245: a key of its arguments',
    'BinderViewRules.KeepsHiddenState': 'BinderViewRules.cs:80: whether the view kept after a toggle is the one with the options',
    'BinderViewRules.SideNext': "BinderViewRules.cs:274: the next first card of a side from the three numbers it is given",
    'BinderSortRules.NameOf': 'BinderSortRules.cs:188: the name of the sort it is given',
    'San': 'MailUI.cs:1574: sanitises the text it is given',
    'CleanSubject': 'MailUI.cs:1584: trims the subject it is given',
    'CleanBody': 'MailUI.cs:1597: trims the body it is given',
    'Fingerprint': 'MailUI.cs:1356: a hash of its arguments',
    'TrMetric': 'NativeUI.cs:19282: translates the metric key it is given',
    'ApiClient.PcErrorCode': 'ApiClient.cs:6865: parses the response it is given',
    'ApiClient.PcStr': 'ApiClient.cs:6244: parses the response it is given',
    'ApiClient.PcTopLevel': 'ApiClient.cs:6239: parses the response it is given',
    'MailClient.RetryAfterSeconds': 'MailClient.cs:396: parses the response it is given',
    'MailClient.ErrorDetail': 'MailClient.cs:424: parses the response it is given',
    # client fold 7 fix 1, P-G19: the admin roster flows (ROSTER-OWNER-1's port, 6958fdf2) word their confirm
    # and result text by these two; each body reads only its arguments: AdminDisplay a StringBuilder over its
    # value, then Trunc; AdminRosterOkText the answer's status word (ExtractJsonStringPublic of the answer it
    # is given), AdminDisplay of the id it is given and I18n.TrF. The E2 lint reads both bodies.
    'AdminDisplay': 'NativeUI.cs:25240: flattens and truncates the value it is given',
    'AdminRosterOkText': "NativeUI.Admin.cs:2063: the result text of the answer and the id it is given",
})
G19_K_LOCAL.update({
    'LocalId': "PlayerCardsUI.cs:279: the local player's own steam id",
    'ApiClient.BestKnownPhotonRegion': "ApiClient.cs:28093: this client's own Photon region",
    'SettingsModel.SubTabHomes': "a static readonly table of the settings sub-tab homes (a field, SettingsModel.cs line 20)",
    'SettingsModel.ResetSet': "SettingsModel.cs:108: the keys of the settings home it is given (this client's own configuration)",
    'SettingsDescriptorWriters.InvokeReset': "SettingsDescriptorWriters.g.cs:16: resets the local setting it is given",
})
G19_W_PAINTED = {
    'TFencedTournament': 'NativeUI.cs:26673: returns the cached snapshot only when it IS the object the tournament panel last painted (ReferenceEquals tPaintedTournament) and of the selected kind, else null with a notice',
    'FfaCfgShown': 'NativeUI.cs:4137: the value the stepper of that field shows (ffa*Painted, written with its text in RefreshFfaTab); -1 before the first paint, when the step refuses',
    'ShownPack': 'PlayerCardsUI.cs:3487: the pack the reveal panel shows (packHistory at historyIndex, both written by the reveal and its arrows)',
}
G19_SITE_ACCEPT = {
    ('NativeUI.cs', 'BuildRankedRow', 'ApiClient.CurrentQueueState'):
        'a cleanup: turning ranked off leaves the queue when the live queue state says queued; the target is the local player',
    ('NativeUI.cs', 'StartCosmeticPlacementAdjustment', 'ApiClient.CachedMySubmissions'):
        'builds the picker this release opens; the picked id names an entry of this same snapshot, which the picker shows',
    ('NativeUI.cs', 'StartCosmeticPlacementAdjustment', 'ApiClient.CachedArtistItems'):
        'builds the picker this release opens (as above)',
    ('NativeUI.cs', 'StartCosmeticPlacementAdjustment', 'legacyItems.FirstOrDefault'):
        "the picker's own snapshot, built at the release (as above)",
    ('NativeUI.cs', 'StartCosmeticPlacementAdjustment', 'linkedSkus.Contains'):
        "the picker's own snapshot, built at the release (as above)",
    ('NativeUI.cs', 'StartCosmeticUpload', 'ValidateAndNameCosmetic'):
        "the local file picker's continuation: acts on the path the player chose",
    ('NativeUI.cs', 'OpenBanSearchPicker', 'FindBannedUser'):
        'the display name shown in the unban confirm beside the target id; the operation takes the picked id',
    ('NativeUI.cs', 'BuildCompareRecordsPanel', 'ApiClient.RecordsBoards'):
        "drops the board's cached page so the next paint refetches it (a write)",
    ('PlayerCardsUI.cs', 'CycleSort', 'CurrentStandings'):
        'a local view preference: which sort modes the current answer can serve; no operation',
    ('PlayerCardsUI.cs', 'ClaimDaily', 'ApiClient.CachedPcMe'):
        "the player's own daily state: the server refuses a second claim and the held pack is the player's own",
    # SETTINGS-R7 H3: guards whose bodies hold an operation (no longer exempt
    # by shape); each condition reviewed here by name.
    ('PlayerCardsUI.cs', 'ClaimDaily', 'HasIntent'):
        "this client's own pending-open journal (Plugin.PcOpenIntent, a local config entry): a pending entry stops the claim with a notice and runs the local recovery",
    ('PlayerCardsUI.cs', 'ClaimDaily', 'HasUnopened'):
        "the player's own daily state (as ApiClient.CachedPcMe above): a held daily pack opens instead of a second claim the server would refuse",
    ('PlayerCardsUI.cs', 'OnShardPackClick', 'ApiClient.CachedPcCollection'):
        "a null guard on the binder: while it is absent the release refetches it and refuses with a notice; its one later read words the confirm notice",
    ('PlayerCardsUI.cs', 'OnShardPackClick', 'PackShardIds'):
        "two-press arm on the exact set: the first press shows the set's count and arms its key (ShardConfirmed); the second sends only an identical set",
    ('PlayerCardsUI.cs', 'OnShardDupesClick', 'PackDupeIds'):
        'two-press arm on the exact set (as above)',
    ('PlayerCardsUI.cs', 'OnShardDupesClick', 'ApiClient.CachedPcCollection'):
        'two-press arm on the exact set (as above)',
    ('PlayerCardsUI.cs', 'OnShardSelectedClick', 'ApiClient.CachedPcCollection'):
        'two-press arm on the exact set (as above)',
    ('PlayerCardsUI.cs', 'OnShardSelectedClick', 'byId.ContainsKey'):
        'two-press arm on the exact set (as above)',
    ('PlayerCardsUI.cs', 'SendProposal', 'composeNonce'):
        "the retry nonce bound to the terms this release builds from the composer's own lists: reused only when composeNonceKey equals this release's TermsKey (the same proposal re-sent after a lost answer), else fresh; it names no target",
    ('PlayerCardsUI.cs', 'SendProposal', 'composeNonceKey'):
        "the retry nonce's terms key (as above)",
    ('MailUI.cs', 'PaintChips', 'list.Remove'):
        "the composer's own recipient list (this client's input); the chip removes its own entry",
    ('MailUI.cs', 'DeleteCurrent', 'Unread'):
        "the delete's response bookkeeping for the id it took; it issues no operation",
    ('MailUI.cs', 'DeleteCurrent', 'current'):
        "the delete's response bookkeeping (as above)",
    ('MailUI.cs', 'DeleteCurrent', 'current.id'):
        "the delete's response bookkeeping (as above)",
    ('MailUI.cs', 'DeleteCurrent', 'inboxItems'):
        "the delete's response bookkeeping (as above)",
    ('MailUI.cs', 'DeleteCurrent', 'sentItems'):
        "the delete's response bookkeeping (as above)",
    ('MailUI.cs', 'DeleteCurrent', 'view'):
        "the delete's response bookkeeping (as above)",
    ('MailUI.cs', 'DeleteCurrent', 'summary'):
        "the delete's response bookkeeping (as above)",
    ('MailUI.cs', 'DeleteCurrent', 'summary.IsUnread'):
        "the delete's response bookkeeping (as above)",
}
G19_ROWS_EXTRA = {'SettingsRowRec': "one record per settings row, built once with the row; its fields are that row's own controls"}
G19_RECORDS = G19_RECORDS | set(['MailClient.Block', 'MailClient.Person', 'MailClient.Summary'])
G19_RECORDS_WHY = {'MailClient.Block': 'parsed per response', 'MailClient.Person': 'parsed per response', 'MailClient.Summary': 'parsed per response; the one later write marks its own row read (a display mark)'}
# Condition E1: each own-class static a release body reads, by the class of its writers
# ('input': no write in a fill or render method; 'render': a write in one). A static
# written in a response continuation or an iterator is never listed: the read is refused.
G19_OWN_STATICS = {
    'ActiveMetricIndex': ('render',),
    'ActiveMetrics': ('input',),
    'Now': ('input',),
    'PP_CARD_NAMES_FULL': ('input',),
    'SETTINGS_TABS': ('input',),
    'TAB_COLLECTION': ('input',),
    'TAB_INFO': ('input',),
    '_historyCardsFull': ('input',),
    '_nextManualRefreshAt': ('render',),
    '_tBracketExpanded': ('render',),
    '_tBracketRowPurposes': ('render',),
    '_teamSeriesExpanded': ('input',),
    '_tournamentDispatchedMatches': ('render',),
    'achEarnersPage': ('render',),
    'achSort': ('render',),
    'achSortDesc': ('render',),
    'binderOptions': ('input',),
    'binderSort': ('render',),
    'cBody': ('render',),
    'cCc': ('input',),
    'cIdem': ('input',),
    'cIdemFor': ('input',),
    'cReplyAll': ('input',),
    'cReplyToId': ('input',),
    'cSubject': ('render',),
    'cTo': ('input',),
    'cardFilterBtns': ('render',),
    'cardFilterTexts': ('render',),
    'cardPopupFrame': ('render',),
    'cardSort': ('render',),
    'cardSortDesc': ('render',),
    'casualPage': ('render',),
    'compareCardsSelected': ('render',),
    'compareSelected': ('render',),
    'compareSubTab': ('render',),
    'composeGet': ('input',),
    'composeGive': ('input',),
    'composeTo': ('input',),
    'confirmKind': ('input',),
    'discordRevealed': ('render',),
    'ffaRankedPainted': ('render',),
    'ffaRecentCasPageReq': ('render',),
    'ffaRecentPageReq': ('render',),
    'ffaSamePainted': ('render',),
    'h2hSeriesPage': ('render',),
    'langPromptGO': ('input',),
    'lbBlockPaintedSid': ('render',),
    'lbPagePainted': ('render',),
    'lbRows': ('render',),
    'lbSort': ('render',),
    'lbSortDesc': ('render',),
    'listLoading': ('render',),
    'liveSeriesPage': ('render',),
    'ovtExtraPainted': ('render',),
    'ovtFfPainted': ('render',),
    'ovtPreferredSide': ('render',),
    'ovtRecentPageReq': ('render',),
    'ovtRecentSessionKeys': ('render',),
    'ovtScPainted': ('render',),
    'ovtSeatedPainted': ('render',),
    'ovtSidePainted': ('render',),
    'ovtSoloExtraPick': ('render',),
    'pickerCutRows': ('render',),
    'pickerGO': ('render',),
    'pickerItems': ('render',),
    'pickerMulti': ('render',),
    'pickerPickFn': ('render',),
    'popupGen': ('input',),
    'rankedPage': ('render',),
    'readerFromSent': ('input',),
    'readerShown': ('render',),
    'readerSummary': ('input',),
    'recExclArmAt': ('render',),
    'recExclArmKey': ('render',),
    'recentSeriesPage': ('render',),
    'recordsPage': ('render',),
    'selectedIds': ('render',),
    'selectedSteamId': ('input',),
    'selecting': ('input',),
    'settingsMoreKey': ('input',),
    'settingsRebuildOwed': ('input',),
    'settingsResetDepth': ('input',),
    'settingsSubTab': ('input',),
    'shardFlight': ('input',),
    'shardKey': ('input',),
    'shardKeyFor': ('input',),
    'shopArtistPickFn': ('input',),
    # shop fix 9: one object. Its writes stand in its own methods (Settle at a refresh; Pick and NotePaint at a click), which
    # the write rule below does not read as writes of this name
    'shopArtists': ('input',),
    'shopRows': ('render',),
    'shopSelectedSku': ('input',),
    'tForfeitBtn': ('render',),
    'tSlotChecked': ('render',),
    'teamFfPainted': ('render',),
    'teamLobbyPrefTeam': ('render',),
    'teamPrefPainted': ('render',),
    'teamScPainted': ('render',),
    'teamSeriesPageReq': ('render',),
    'uiEpoch': ('input',),
}
# ---- G19 GENERATED END
# CLIENT-FOLD-4-FIX2, judged at their definitions: H2's follow-up sends the request it is
# handed as the identity current at its sending, under its route's flag, and nothing else;
# M4's surface ticket is a count of this client's own requests that open a surface, which
# the completion compares before it opens one; it chooses no target and no argument.
G19_K_CALL = dict(G19_K_CALL, **{
    'ApiClient.FollowUp': ('ApiClient.cs:7443', "sends the request it is handed as the identity current now, under its route's flag", ()),
    # CLIENT-FOLD-6 FIX 1C C3: the Shop's buy and equip answers write the status line through SetShopStatus, which is
    # the SetTextRaw write those answers made before, with the text's tags lifted against the page.
    'SetShopStatus': ('NativeUI.cs:12939', "writes its text, its tags lifted against the page, to the Shop's own status line", ()),
    # CLIENT-FOLD-6 FIX 1 M1: an admin page's toast is ShowNotification's notice, marked so that the page's departure
    # erases it (the record-exclusion answers of BuildCompareRecordsPanel show it).
    'CompetitiveUI.ShowAdminNotification': ('CompetitiveUI.cs:78', "queues a notice of its text, marked as an admin page's toast", ()),
})
_G19_TICKET = "M4 (FIX2): the surface ticket, a count of this client's own requests that open a surface; it chooses no target"
G19_SITE_ACCEPT = dict(G19_SITE_ACCEPT)
G19_SITE_ACCEPT.update({
    ('NativeUI.Admin.cs', 'BuildAdminServer', 'SurfaceTicket'): _G19_TICKET,
    ('NativeUI.Admin.cs', 'BuildAdminTranslators', 'SurfaceTicket'): _G19_TICKET,
    ('NativeUI.cs', 'CreateShopRow', 'SurfaceTicket'): _G19_TICKET,
    # CLIENT-FOLD-6 FIX 1C C8: the cosmetic load keeps its own ticket in a static as well as in the completion's local,
    # so the local is no longer one the guard alone reads and the ticket's call is judged here like CreateShopRow's.
    ('NativeUI.cs', 'StartCosmeticPlacementAdjustment', 'SurfaceTicket'): _G19_TICKET,
})
# client fold 7 fix 1, P-G19: the page-ticket wrappers P2-F1 (07d001c5) put on the artist and admin
# answers and the Records UI's removal, and the admin roster's add flow (ROSTER-OWNER-1's port,
# 6958fdf2), each judged at its definition (cited, so the E2 lint reads its body). Ticketed and
# TicketedArtist take the surface ticket at the send (the count M4's rows accept per site) and return
# the answer's completion; SurfaceDue compares a ticket with this client's own count and page;
# ModerationShown is a function of its arguments. The statement calls show the answer's result, queue
# an admin toast, ask the Server page's read again on that page, or post their arguments.
G19_K_LOCAL.update({
    'Ticketed': "NativeUI.cs:25916: takes this client's surface ticket at the send and returns the answer's completion",
    'TicketedArtist': "NativeUI.cs:11022: Ticketed over the artist result notice of the words it is given",
    'SurfaceDue': "NativeUI.cs:2950: compares the ticket it is given with this client's own request count and page",
})
G19_K_PURE.update({
    'OverlayRules.ModerationShown': "OverlayRules.cs:186: the text its arguments choose",
})
G19_K_CALL = dict(G19_K_CALL, **{
    'ShowModerationResult': ('NativeUI.cs:25897', "shows the answer's result under the page ticket it is given", ()),
    'ShowModerationLate': ('NativeUI.cs:25908', "queues an admin toast of its text", ()),
    'AdminServerChanged': ('NativeUI.Admin.cs:1865', "asks the Server page's read again while that page is shown", ()),
    'ApiClient.AdminRosterAdd': ('ApiClient.cs:9863', 'posts its arguments', ()),
    'ApiClient.AdminRosterRemove': ('ApiClient.cs:9873', 'posts its arguments', ()),
})
# SHOP-REDESIGN-1: the artist filter became a multi-select picker (T3); its pick ticks or unticks one name in the
# shop's own filter (shop fix 7: or, for the picker's All, clears it) and marks the page, nothing else. Every press of
# a card checks, at the press, that the card is shown and bound to the sku it acts on (B5): ShopRules.PressAllowed
# compares the binding's first field with the sku. Shop fix 9: one object of ShopRules holds that filter: its ticks, what
# the picker offers and the rows it last painted.
G19_K_CALL = dict(G19_K_CALL, **{
    'ToggleShopArtist': ('NativeUI.cs:13966', "ticks or unticks the name it is given in the Shop's own artist filter, or clears that filter for the picker's All, and marks the page", ()),
})
# Shop fix 9 (rule 2): an equip that fails does not stay on the page. The release notes its own press and keeps the
# number for the answer; the answer goes to ShopRules.Equips, which puts back the fields that this press wrote into this
# client's copy of the player's own stats, or says that they are to be read again. What is equipped is still the item of
# the pressed card.
G19_K_CALL = dict(G19_K_CALL, **{
    'ShopEquipAnswered': ('NativeUI.cs:14232', "puts back what this client wrote into its own stats for an equip that failed, or reads them again", ()),
})
G19_SITE_ACCEPT[('NativeUI.cs', 'CreateShopRow', 'ShopEquipPressed')] = \
    "the number of this client's own press, kept for its answer; it chooses no operation"
G19_K_PURE.update({
    'ShopRules.PressAllowed': "ShopRules.cs:733: whether the card is shown and its binding names the sku it is given",
})
_G19_LAM =re.compile(r"(\(\s*[^()]*\)|\b\w+)\s*=>|\bdelegate\s*(\([^()]*\))?\s*(?=\{)")
_G19_DECL = re.compile(r"(?:\b(var|[A-Za-z_][\w.]*(?:<[^<>;=()]*(?:<[^<>;=()]*>)?[^<>;=()]*>)?(?:\[\])?\??)\s+(\w+)\s*(?==|;|\bin\b|\)|,))"
                       r"|\bout\s+(?:var|[\w.<>\[\]]+)\s+(\w+)|\bcatch\s*\(\s*[\w.]+\s+(\w+)")
_G19_VALUE = re.compile(r"(==|!=|<=|>=|&&|\|\||\?\?|[=(,!?:+\-*/<>\[%&|^~]|\breturn|\bin|\bthrow)\s*$")
_G19_ENUMS = {}


def _g19_enums(tree):
    key = _content_key(tree.code)
    hit = _G19_ENUMS.get("k")
    if hit is not None and hit[0] == key:
        return hit[1]
    e = set()
    for code in tree.code.values():
        e.update(re.findall(r"\benum\s+(\w+)", code))
        e.update(re.findall(r"\breadonly\s+struct\s+(\w+)", code))
    _G19_ENUMS["k"] = (key, e)
    return e


def _g19_expr_end(code, j, hi):
    depth = 0
    while j < hi:
        c = code[j]
        if c in "([{":
            depth += 1
        elif c in ")]}":
            if depth == 0:
                return j
            depth -= 1
        elif c in ",;" and depth == 0:
            return j
        j += 1
    return hi


def _g19_lambdas(code, a, b):
    """The outermost lambdas strictly inside [a, b): (parameter text, body a, body b, arrow start)."""
    out, j = [], a
    while j < b:
        m = _G19_LAM.search(code, j, b)
        if not m:
            break
        k = m.end()
        while k < b and code[k].isspace():
            k += 1
        if k < b and code[k] == "{":
            e = _brace_end(code, k)
            body = (k, e + 1)
        else:
            body = (k, _g19_expr_end(code, k, b))
        out.append((m.group(1) or m.group(2) or "", body[0], body[1], m.start()))
        j = body[1]
    return out


def _g19_params(ptext):
    names = set()
    for p in ptext.strip().strip("()").split(","):
        w = p.strip().split()
        if w:
            names.add(w[-1])
    return names


def _g19_declared(text):
    """{name: declared type or 'var:<T>' or 'var'} for the declarations in text."""
    out = {}
    for m in _G19_DECL.finditer(text):
        if m.group(2):
            typ, nm = m.group(1), m.group(2)
            if typ in G19_KW and typ != "var" and typ not in G19_IMM:
                continue
            if typ == "var":
                init = re.match(r"\s*=\s*new\s+([\w.]+(?:<[^<>;()]*>)?)\s*[({]", text[m.end():])
                if init:                         # R7 H6: only a WHOLE `new` initializer types the local
                    whole = re.match(r"\s*=\s*([^;]*);", text[m.end():])
                    init = init if whole and _whole_new(whole.group(1)) else None
                typ = "var:" + init.group(1) if init else "var"
            out[nm] = typ
        else:
            for g in (m.group(3), m.group(4)):
                if g:
                    out[g] = "out"
    for m in _G19_LAM.finditer(text):
        for nm in _g19_params(m.group(1) or m.group(2) or ""):
            out.setdefault(nm, "param")
    return out


def _g19_roots(text):
    """(root, chain, is_call, pos) for each identifier chain not after a dot."""
    for m in re.finditer(r"(?<![\w.])([A-Za-z_]\w*)((?:\s*\??\.\s*\w+)*)\s*(\()?", text):
        r = m.group(1)
        if r in G19_KW:
            continue
        pre = text[max(0, m.start() - 120):m.start()].rstrip()
        post = text[m.end(2):]
        if not m.group(3) and re.match(r"\s*:(?!:)", post) and pre[-1:] in ("(", ","):
            continue                                   # a named-argument label
        if pre.endswith("new") or re.search(r"\b(?:typeof|nameof|is|as)\s*\(?$", pre):
            continue                                   # a type
        if not m.group(2) and not m.group(3) and re.match(r"\s*(?:<[^<>;()]*>)?\s*\??\s*(?:\[\s*\])?\s*[A-Za-z_]", post):
            continue                                   # a declaration's type
        if pre.endswith("(") and re.match(r"\s*\)\s*[\w(]", post) and not m.group(3):
            continue                                   # a cast
        if re.match(r"\s*<[^<>;()=]*>\s*\(", post) and not m.group(3):
            pass
        chain = re.sub(r"\s+", "", m.group(2)).replace("?", "")
        yield r, chain, bool(m.group(3)), m.start()


def _g19_q(root, chain):
    parts = [p for p in chain.split(".") if p]
    return root + ("." + parts[0] if parts else "")


def _g19_listed(q, root, table):
    return q in table or root in table


def _g19_type_ok(tree, typ):
    base = (typ or "").strip().rstrip("?")
    if base.startswith("var:"):
        base = base[4:]
    return base in G19_IMM or base in _g19_enums(tree)


_G19_RESP = {}


def _g19_response_spans(tree, n):
    """The bodies of lambdas handed to an ApiClient call in file n (cached on its text)."""
    code = tree.code[n]
    hit = _G19_RESP.get(n)
    if hit is not None and hit[0] is code:
        return hit[1]
    spans = []
    for lm in _G19_LAM.finditer(code):
        call = code[max(0, lm.start() - 400):lm.start()]
        if not re.search(r"\bApiClient\s*\.\s*\w+\s*\([^;{}]*$", call):
            continue
        k = lm.end()
        while k < len(code) and code[k].isspace():
            k += 1
        end = _brace_end(code, k) + 1 if k < len(code) and code[k] == "{" else _g19_expr_end(code, k, min(len(code), k + 4000))
        spans.append((lm.start(), end))
    _G19_RESP[n] = (code, spans)
    return spans


_G19_WRX = re.compile(r"(?<![\w.])([A-Za-z_]\w*)\s*(?:\[[^\]\n]*\]\s*)?(?:[+\-*/|&]?=(?![=>])|\+\+|--)"
                      r"|(?:\+\+|--)([A-Za-z_]\w*)"
                      r"|(?<![\w.])([A-Za-z_]\w*)\s*\.\s*(?:Add|AddRange|Clear|Insert|Remove|RemoveAt|RemoveAll|Sort|Reverse)\s*\(")
_G19_WIDX = {}


def _g19_write_index(tree):
    """{name: [(file, offset)]} of every write-shaped token, one pass per file text."""
    key = _content_key(tree.code)
    hit = _G19_WIDX.get("k")
    if hit is not None and hit[0] == key:
        return hit[1]
    idx = {}
    for n, code in tree.code.items():
        for m in _G19_WRX.finditer(code):
            nm = m.group(1) or m.group(2) or m.group(3)
            pre = code[max(0, m.start() - 160):m.start()]
            if re.search(r"\b(?:static|readonly|const)\b[^;{}()]*$", pre):
                continue                               # a declaration's initializer
            idx.setdefault(nm, []).append((n, m.start()))
    _G19_WIDX["k"] = (key, idx)
    return idx


class _G19Got(list):
    def __init__(self):
        list.__init__(self)
        self.groups = []




# SETTINGS-R7 H3: the NAMED notice-only operations a guard body may hold
# (each writes a message, a log line or the repaint flag): the guard's
# condition is exempt only when every statement before its return is one of
# these (or `dirty = true`), and the argument list of a call marked `msg`
# is a message, exempt from the read rule. W41k K6: this table is the ONE
# source of both expressions below, and a notice's arguments may call only
# the pure helpers of G19_NOTICE_PURE (g19_notice_problems refuses any other
# call there, an ApiClient call included).
#   name: (expression of the callee, msg, why)
G19_NOTICE_ONLY = {
    "Say": (r"Say", True, "PlayerCardsUI.cs:288: a notice of its text"),
    "ShowArtistResult": (r"ShowArtistResult", True, "NativeUI.cs: a notice of its two arguments"),
    "SetComposeStatus": (r"SetComposeStatus", True, "MailUI.cs: writes the composer's status line"),
    "CompetitiveUI.ShowNotification*": (r"CompetitiveUI\s*\.\s*ShowNotification\w*", True,
                                        "CompetitiveUI.cs:49: queues a notice of its text"),
    # CLIENT-FOLD-6 FIX 1G: FIX 1 M1's admin toast, which shows as ShowNotification
    # does; FIX 1B moved the admin pages' results onto it, so without this row
    # K6 no longer saw those notices' arguments (the record removal's Trunc).
    "CompetitiveUI.ShowAdminNotification": (r"CompetitiveUI\s*\.\s*ShowAdminNotification", True,
                                            "CompetitiveUI.cs:78: the admin pages' notice of its text"),
    # CLIENT-FOLD-7 FIX 1, NOTE G4-K6: P2-F1 moved the artist and admin answers' words into
    # TicketedArtist, and the Records removal and the roster add show theirs through
    # ShowModerationLate and ShowModerationResult; each only shows its words, so without
    # these rows K6 no longer saw those notices' arguments (the translator grant's
    # ToUpperInvariant went unused).
    "TicketedArtist": (r"TicketedArtist", True, "NativeUI.cs:11022: its words become the artist result notice (P2-F1)"),
    "ShowModerationLate": (r"ShowModerationLate", True, "NativeUI.cs:25908: queues an admin toast of its text"),
    "ShowModerationResult": (r"ShowModerationResult", True,
                             "NativeUI.cs:25897: the admin answer's toast or refusal popup of its words"),
    "Plugin.Log.Log*": (r"Plugin\s*\.\s*Log\s*\.\s*Log\w+", True, "the plugin logger"),
    "Debug.Log*": (r"Debug\s*\.\s*Log\w*", True, "the engine logger"),
    "DrvNote": (r"DrvNote", True, "the settings drive's log line (the test seam)"),
    "DrvOk": (r"DrvOk", True, "the settings drive's log line (the test seam)"),
    "DrvBad": (r"DrvBad", True, "the settings drive's log line (the test seam)"),
    "FrozenInput": (r"FrozenInput", False, "PlayerCardsUI.cs:5657: one log line naming the refused input"),
    "MarkDirty / NativeUI.MarkDirty": (r"(?:NativeUI\s*\.\s*)?MarkDirty", False, "the repaint flag"),
}
_G19_NOTICE = re.compile(r"(?<![\w.])(?:%s)\s*\(" % "|".join(v[0] for v in G19_NOTICE_ONLY.values() if v[1]))
_G19_NOTICE_ANY = re.compile(r"(?<![\w.])(?:%s)\s*\(" % "|".join(v[0] for v in G19_NOTICE_ONLY.values()))
_G19_NOTICE_STMT = (r"(?:(?:(?<![\w.])(?:%s)" % "|".join(v[0] for v in G19_NOTICE_ONLY.values())
                    + r"\s*\([^;{}]*\)|(?<![\w.])dirty\s*=\s*true)\s*;\s*)")
# W41k K6: the pure helpers a notice's arguments may call - the translation
# and formatting calls the admitted notice bodies use today (each entry is
# used by at least one release body: test_k6_notice_arguments_are_pure). An
# entry starting with "." admits that method on any receiver.
G19_NOTICE_PURE = {
    "I18n.Tr": "the translation lookup",
    "I18n.TrF": "the translation lookup with format arguments",
    "ReasonText": "the refusal reason's translated wording",
    "new Color": "a colour value",
    "OnlyCopyNote": "PlayerCardsUI.cs: words the last-copy warning",
    "TradedNote": "PlayerCardsUI.cs: words the traded-copies note",
    "string.Join": "joins text",
    "San": "MailUI.cs:1574: escapes tags in text",
    "Trunc": "MailUI.cs:1580: truncates text",
    "MailClient.ErrorDetail": "MailClient.cs:424: the localised wording of a response's error code",
    "MailClient.RateLimitText": "MailClient.cs:411: the localised wording of a wait in seconds",
    "TradeState": "PlayerCardsUI.cs:4747: the localised wording of the trading state",
    "Math.Ceiling": "arithmetic",
    ".ToArray": "copies a collection for string.Join",
    ".ToUpperInvariant": "upper-cases text",
    ".GetType": "an exception's type, whose name alone the line writes (M1, FIX2)",
    "OverlayRules.ModerationShown": "OverlayRules.cs:186: the text its arguments choose",
    "AdminRosterOkText": "NativeUI.Admin.cs:2063: the result text of the answer and the id it is given",
}
_G19_CALLEE = re.compile(r"(\bnew\s+)?(?<![\w.])([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)\s*\(")
_G19_CALL_KEYWORDS = {"if", "for", "foreach", "while", "switch", "return", "catch", "using", "lock"}


def _g19_notice_callees(args):
    """[(callee, pure entry or None)] for each call in a notice's argument text."""
    out = []
    flat = re.sub(r"\s*\??\.\s*", ".", args)
    for m in _G19_CALLEE.finditer(flat):
        nm = ("new " if m.group(1) else "") + m.group(2)
        if nm in _G19_CALL_KEYWORDS:
            continue
        hit = nm if nm in G19_NOTICE_PURE else None
        if hit is None and "." in nm and "." + nm.rsplit(".", 1)[1] in G19_NOTICE_PURE:
            hit = "." + nm.rsplit(".", 1)[1]
        out.append((nm, hit))
    return out


def _g19_notice_impure(text):
    """The callees, on no pure-helper entry, of every notice call in text."""
    bad = []
    for nm in _G19_NOTICE_ANY.finditer(text):
        o = nm.end() - 1
        bad.extend(c for c, hit in _g19_notice_callees(text[o + 1:_g19_paren_end(text, o)]) if hit is None)
    return bad
_G19_WRITE = re.compile(r"\s*(?:\[[^\]\n]*\]\s*)?(?:[+\-*/|&]?=(?![=>])|\+\+|--)")
_G19_REASSIGN = re.compile(r"\s*(?:[+\-*/|&]?=(?![=>])|\+\+|--)")


def _g19_roots5(text):
    """_g19_roots with the end offset of each chain."""
    for m in re.finditer(r"(?<![\w.])([A-Za-z_]\w*)((?:\s*\??\.\s*\w+)*)\s*(\()?", text):
        r = m.group(1)
        if r in G19_KW:
            continue
        pre = text[max(0, m.start() - 120):m.start()].rstrip()
        post = text[m.end(2):]
        if not m.group(3) and re.match(r"\s*:(?!:)", post[:4]) and pre[-1:] in ("(", ","):
            continue                                   # a named-argument label
        if pre.endswith("new") or re.search(r"\b(?:typeof|nameof|is|as)\s*\(?$", pre):
            continue                                   # a type
        if not m.group(2) and not m.group(3) and re.match(r"\s*(?:<[^<>;()]*>)?\s*\??\s*(?:\[\s*\])?\s*[A-Za-z_]", post[:120]):
            continue                                   # a declaration's type
        if pre.endswith("(") and re.match(r"\s*\)\s*[\w(]", post[:40]) and not m.group(3):
            continue                                   # a cast
        chain = re.sub(r"\s+", "", m.group(2)).replace("?", "")
        yield r, chain, bool(m.group(3)), m.start(), m.end(2)


def _g19_paren_end(text, o):
    depth, j = 0, o
    while j < len(text):
        if text[j] == "(":
            depth += 1
        elif text[j] == ")":
            depth -= 1
            if depth == 0:
                return j
        j += 1
    return len(text)


def _g19_exempt(text):
    """Spans whose reads cannot redirect an operation: the condition of an
    `if` whose body is only statements of the NAMED notice-only list
    (G19_NOTICE_ONLY: a notice, a log line, the repaint flag) and a return
    (it can stop the release, never choose its target), and the argument
    list of a notice call (a message, never an operation's input).
    SETTINGS-R7 H3: any other statement in the body - a call of any other
    method, an assignment - leaves the condition subject to the rule."""
    out = []
    for gm in re.finditer(r"\bif\s*\(", text):
        o = gm.end() - 1
        j = _g19_paren_end(text, o)
        stmt = _G19_NOTICE_STMT
        gm2 = re.match(r"\s*(?:%s)?return(?:\s+(?:false|null|true|0))?\s*;|\s*\{\s*%s*return(?:\s+(?:false|null|true|0))?\s*;\s*\}"
                       % (stmt, stmt), text[j + 1:j + 1 + 600])
        if gm2 and not _g19_notice_impure(gm2.group(0)):      # W41k K6: a notice of pure arguments only
            out.append((o, j))
    for nm in _G19_NOTICE.finditer(text):
        o = nm.end() - 1
        e = _g19_paren_end(text, o)
        if not _g19_notice_impure(text[nm.start():e + 1]):   # W41k K6: an argument calling an operation is not a message
            out.append((o, e))
    return out


def g19_notice_problems(tree, bodies):
    """W41k K6: (problems, pure entries used) over the release bodies: each
    call inside a notice's arguments is on G19_NOTICE_PURE, else refused by
    the callee's name."""
    probs, used = [], set()
    for (n, encl, lo, hi) in bodies:
        code = tree.code[n]
        body = code[lo:hi]
        for nm in _G19_NOTICE_ANY.finditer(body):
            o = nm.end() - 1
            for c, hit in _g19_notice_callees(body[o + 1:_g19_paren_end(body, o)]):
                if hit is None:
                    probs.append(("%s:%d" % (n, _line(code, lo + nm.start())), encl[1] if encl else "?",
                                  "a notice argument calls %s, which is not a G19_NOTICE_PURE helper" % c, "N1"))
                else:
                    used.add(hit)
    return probs, used


def _g19_local_values(text, nm):
    """SETTINGS-R7 H3: every value text the local nm takes in text - its
    initializer and each later `nm = expr` (a compound assignment, a ++ or
    a foreach/out binding is recorded as a non-alias value)."""
    vals = []
    for m in re.finditer(r"(?<![\w.])%s\s*(=(?![=>])|[+\-*/|&]=|\+\+|--)" % re.escape(nm), text):
        if m.group(1) != "=":
            vals.append("<compound>")
            continue
        j, depth = m.end(), 0
        while j < len(text):
            c = text[j]
            if c in "([{":
                depth += 1
            elif c in ")]}":
                if depth == 0:
                    break
                depth -= 1
            elif c in ";," and depth == 0:
                break
            j += 1
        vals.append(text[m.end():j].strip())
    if re.search(r"\bforeach\s*\(\s*[\w.<>\[\]]+\s+%s\s+in\b" % re.escape(nm), text) \
            or re.search(r"\bout\s+(?:[\w.<>\[\]]+\s+)?%s(?!\w)" % re.escape(nm), text):
        vals.append("<binding>")
    return vals


def _g19_exempt_locals(text, ex):
    """Extend the exempt spans with the initializer of each local whose every
    later use already sits in an exempt span (a value used only to stop the
    release or to word a notice); twice, for a local feeding another."""
    for _ in range(2):
        for m in re.finditer(r"(?:\bvar|\b[A-Za-z_][\w.]*(?:<[^;=()]*>)?(?:\[\])?)\s+(\w+)\s*=(?![=>])", text):
            nm = m.group(1)
            j = m.end()
            depth = 0
            while j < len(text):
                c = text[j]
                if c in "([{":
                    depth += 1
                elif c in ")]}":
                    if depth == 0:
                        break
                    depth -= 1
                elif c == ";" and depth == 0:
                    break
                j += 1
            uses = [u.start() for u in re.finditer(r"(?<![\w.])%s(?!\w)" % re.escape(nm), text[j:])]
            if uses and all(any(o < j + u < e for (o, e) in ex) for u in uses):
                if not any(o <= m.start() and j <= e for (o, e) in ex):
                    ex.append((m.start() - 1, j))
    return ex


def _g19_var_type(tree, init, known, depth=0):
    """The exact type of `var x = init` for five initializer shapes, else None:
    new T(...) / new T[...], `y` (a typed local), `y as T`, `y[...]` (an element
    of a typed array or List<T>), a call of the one plugin method of that name."""
    init = (init or "").strip()
    m = re.match(r"^new\s+([\w.]+(?:<[^;()]*>)?)\s*([\[({])", init)
    if m and _whole_new(init):                   # R7 H6: `new H{..}.Row` is not an H
        return m.group(1) + ("[]" if m.group(2) == "[" else "")
    m = re.match(r"^.+\s+as\s+([\w.]+)$", init)
    if m:
        return m.group(1)
    m = re.match(r"^(\w+)$", init)
    if m and m.group(1) not in known and m.group(1) in tree.static_fields:
        return tree.static_fields[m.group(1)]
    if m and m.group(1) in known and depth < 3:
        t = known[m.group(1)]
        return t if t and t != "var" else None
    m = re.match(r"^(\w+)\s*\[[^\[\]]*\]$", init)
    if m and (m.group(1) in known or m.group(1) in tree.static_fields):
        t = known.get(m.group(1)) or tree.static_fields.get(m.group(1)) or ""
        if t.endswith("[]"):
            return t[:-2]
        lm = re.match(r"^(?:List|IList|IReadOnlyList)<(.+)>$", t)
        if lm:
            return lm.group(1)
        return None
    m = re.match(r"^(?:[\w.]+\.)?(\w+)\s*\(", init)
    if m and init.endswith(")") and len(tree.by_name.get(m.group(1), ())) == 1:
        return re.sub(r"\s+", "", tree.by_name[m.group(1)][0][2])
    return None


def _g19_types(tree, encl, lo):
    """{name: type} for the method's parameters and the locals declared before lo, var resolved."""
    out = {}
    if encl is None:
        return out
    for typ, nm in _params(encl[3]):
        out[nm] = typ
    for pos, nm, typ, init in _decls(tree, encl):
        if pos >= lo:
            break
        if typ:
            out[nm] = typ
        elif init and init.startswith("foreach:"):
            src = init[8:].strip()
            out[nm] = _g19_var_type(tree, src + "[0]", out) or "var"
        else:
            out[nm] = _g19_var_type(tree, init, out) or "var"
    code = tree.code[encl[0]]
    for m in re.finditer(r"(?<![\w.])([A-Za-z_][\w.]*(?:\[\])+)\s*([A-Za-z_]\w*)\s*=(?!=)", code[encl[4]:lo]):
        out.setdefault(m.group(2), re.sub(r"\s+", "", m.group(1)))
    # the parameters of an enclosing lambda: typed when the lambda is written
    # with explicit parameter types or assigned to an Action<...>/Func<...>
    for lm in _G19_LAM.finditer(code, encl[4], lo):
        k = lm.end()
        while k < lo and code[k].isspace():
            k += 1
        end = _brace_end(code, k) + 1 if k < len(code) and code[k] == "{" else _g19_expr_end(code, k, encl[5])
        if not (lm.start() < lo < end):
            continue
        ptext = (lm.group(1) or lm.group(2) or "").strip().strip("()")
        names = [x.strip() for x in ptext.split(",") if x.strip()]
        decl = re.search(r"\b(Action|Func)\s*<(.*)>\s*\w+\s*=\s*$", code[max(encl[4], lm.start() - 300):lm.start()])
        gargs = []
        if decl:
            depth, cur = 0, ""
            for ch in decl.group(2):
                if ch == "<":
                    depth += 1
                elif ch == ">":
                    depth -= 1
                if ch == "," and depth == 0:
                    gargs.append(cur.strip()); cur = ""
                else:
                    cur += ch
            gargs.append(cur.strip())
        for i, nm in enumerate(names):
            w = nm.split()
            if len(w) >= 2:
                out[w[-1]] = re.sub(r"\s+", "", " ".join(w[:-1]))
            elif decl and i < len(gargs):
                out[w[-1]] = re.sub(r"\s+", "", gargs[i])
            else:
                out[w[-1]] = "var"
    return out


def _g19_base(typ):
    t = (typ or "").strip().rstrip("?")
    t = re.sub(r"^global::", "", t)
    return t


def _g19_imm(tree, typ):
    t = _g19_base(typ)
    return t in G19_IMM or t in _g19_enums(tree) or t.split(".")[-1] in _g19_enums(tree)


def _g19_rows(tree):
    rows = {c for c, f in tree.classes.items() if f.get("root") == "GameObject"}
    return rows | set(G19_ROWS_EXTRA)


def _g19_writes_after(code, name, a, b, whole=False):
    """Writes of the local `name` in code[a:b] that are not a redeclaration.
    whole=True counts only writes of the variable itself (an element write
    `name[i] = ...` leaves the captured reference unchanged)."""
    k = 0
    pat = _G19_REASSIGN.pattern if whole else _G19_WRITE.pattern
    for m in re.finditer(r"(?<![\w.])%s%s" % (re.escape(name), pat), code[a:b]):
        pre = code[max(a, a + m.start() - 60):a + m.start()]
        if re.search(r"(?:\b[A-Za-z_][\w.<>\[\],]*|\bvar)\s+$", pre) and not re.search(r"\b(?:return|else|in)\s+$", pre):
            continue                                   # a declaration of another local of that name
        k += 1
    return k


def _g19_same_block(code, a, b):
    """True when code[a:b] never leaves or enters a block (its braces balance at
    every prefix) and the statement at b is not the body of a brace-less
    if/else/for/foreach/while: so a write at b runs once, in the block that
    holds a."""
    before = code[max(a, b - 200):b].rstrip()
    if not before or before[-1] not in ";{}" or re.search(r"\belse\s*$", before):
        return False
    d = 0
    for ch in code[a:b]:
        if ch == "{":
            d += 1
        elif ch == "}":
            d -= 1
            if d < 0:
                return False
    return d == 0


def _g19_class_names(tree):
    return set(tree.classes) | _g19_enums(tree)


def _g19_static_class(tree, name, writers):
    """'response' / 'iterator' when any write sits in a response continuation
    or an iterator; else 'render' when one sits in a fill or render method,
    else 'input'."""
    kinds = set(k for (_, _, k, _) in writers)
    if "response" in kinds:
        return "response"
    if "iterator" in kinds:
        return "iterator"
    if any(re.match(G19_RENDER_RX, m or "") for (_, _, _, m) in writers):
        return "render"
    return "input"


def _g19_static_writers2(tree, name):
    out = []
    for (n, pos) in _g19_write_index(tree).get(name, ()):
        code = tree.code[n]
        e = tree.enclosing(n, pos)
        kind = "ok"
        if n == "ApiClient.cs":
            kind = "response"
        elif e is not None and re.search(r"\bIEnumerator\b", e[2] or ""):
            kind = "iterator"
        elif any(a < pos < b for (a, b) in _g19_response_spans(tree, n)):
            kind = "response"
        out.append((n, _line(code, pos), kind, e[1] if e else None))
    return out


def _g19_display_spans(code, lo, hi):
    """The argument spans (absolute) of each G19_DISPLAY_ARGS callee at its
    listed positions: display suppliers (what a picker paints), never the
    operation's continuation."""
    out = []
    for callee, idxs in G19_DISPLAY_ARGS.items():
        for cm in re.finditer(r"(?<![\w.])%s\s*\(" % re.escape(callee), code[lo:hi]):
            o = lo + cm.end() - 1
            spans = _arg_spans(code, o)
            for i in idxs:
                if i < len(spans):
                    out.append(spans[i])
    return out


def _g19_display_lambdas(code, lo, hi, lams):
    skip = set()
    for (a, b) in _g19_display_spans(code, lo, hi):
        for (pt, la, lb, s0) in lams:
            if a <= s0 < b:
                skip.add(s0)
    return skip


def g19_refusals(tree):
    """([(site, method, identifier, clause)], bodies checked, statics {name: class})."""
    sites = callback_sites(tree)
    out, bodies, seen = [], [], set()
    for (n, p, encl, span, origin) in sites:
        if span is None:
            out.append(("%s:%d" % (n, _line(tree.code[n], p)), encl[1] if encl else "?", "an unresolvable callback", "F0"))
            continue
        got, r0 = _G19Got(), []
        _resolve(tree, n, encl, span, 0, got, r0, origin)
        for (_, msg) in r0:
            out.append((msg.split(" ")[0], encl[1] if encl else "?", msg, "F0"))
        for (bn, bencl, sp, kind, _o) in got:
            if sp is not None and (bn, sp[0]) not in seen:
                seen.add((bn, sp[0]))
                bodies.append((bn, bencl, sp[0], sp[1]))
        for nm in got.groups:
            ms = tree.by_name.get(nm, ())
            if len(ms) != 1:
                out.append(("%s:%d" % (n, _line(tree.code[n], p)), encl[1] if encl else "?",
                            "a method group %s with %d bodies" % (nm, len(ms)), "F0"))
                continue
            m = ms[0]
            if (m[0], m[4]) not in seen:
                seen.add((m[0], m[4]))
                bodies.append((m[0], m, m[4], m[5]))
    rows = _g19_rows(tree)
    classes = _g19_class_names(tree)
    enums = _g19_enums(tree)
    statics = {}

    def static_ok(r):
        if r in G19_W_STATIC:
            return None
        cls = statics.get(r)
        if cls is None:
            cls = statics[r] = _g19_static_class(tree, r, _g19_static_writers2(tree, r))
        if cls in ("response", "iterator"):
            return "%s (an own-class static written in %s)" % (r, "an iterator" if cls == "iterator" else "a response")
        want = G19_OWN_STATICS.get(r)
        if want is None:
            return "%s (an own-class static not in G19_OWN_STATICS)" % r
        if want[0] != cls:
            return "%s (G19_OWN_STATICS says %s, its writers are %s)" % (r, want[0], cls)
        return None

    for (n, encl, lo, hi) in bodies:
        code = tree.code[n]
        site = "%s:%d" % (n, _line(code, lo))
        meth = encl[1] if encl else "?"
        own_cls = tree.class_at(n, lo)
        otypes = _g19_types(tree, encl, lo)
        lams = _g19_lambdas(code, lo, hi)
        disp = _g19_display_lambdas(code, lo, hi, lams)
        topl = list(code[lo:hi])
        for (_, a, b, s0) in lams:
            for i in range(s0 - lo, b - lo):
                topl[i] = " "
        top = "".join(topl)
        cdecl = {}
        for nm, t in _g19_declared(top).items():
            cdecl[nm] = t
        for m in _G19_DECL.finditer(top):
            if m.group(2) and m.group(1) == "var":
                im = re.match(r"\s*=\s*([^;]+);", top[m.end():])
                cdecl[m.group(2)] = _g19_var_type(tree, im.group(1) if im else "", dict(otypes, **cdecl)) or "var"
        mend = encl[5] if encl else hi
        if encl is not None:
            for (o, nm2, t2, i2) in _decls(tree, encl):
                if lo <= o < hi and nm2 not in cdecl:
                    cdecl[nm2] = t2 or "var"

        def accepted(q):
            return (n, meth, q) in G19_SITE_ACCEPT

        def local_member(r, chain, text, decl, depth=0):
            """SETTINGS-R7 H3: a member read through a local of the body (or of
            a continuation), by position through its values. None: admitted;
            (root, chain): classify it in its source's place; a string: the
            refusal. A local whose every value is one bare identifier chain is
            an ALIAS of it (`var localRow = t;` makes localRow.m a read of
            t.m); a local of an immutable, handle or record type admits its
            members; a row-typed local admits fields only; any other local
            admits members that are not a plugin-class instance PROPERTY (a
            getter that computes from other state)."""
            typ = decl.get(r) or ""
            if typ in ("param", "out"):
                return None
            base = _g19_base(typ[4:] if typ.startswith("var:") else typ)
            if base and base != "var" and (_g19_imm(tree, base) or base in G19_HANDLES or base in G19_RECORDS):
                return None
            vals = _g19_local_values(text, r)
            bare = [re.sub(r"\s+", "", v) for v in vals if re.match(r"^[A-Za-z_]\w*(?:\s*\.\s*\w+)*$", v)]
            if vals and len(bare) == len(vals) and len(set(bare)) == 1:
                parts = bare[0].split(".")
                root, ch = parts[0], "".join("." + x for x in parts[1:]) + chain
                if root == r:
                    return "%s%s (a local assigned only from itself)" % (r, chain)
                if root in decl:
                    return local_member(root, ch, text, decl, depth + 1) if depth < 4 else \
                        "%s%s (an alias chain past four locals)" % (r, chain)
                return (root, ch)
            parts = [x for x in chain.split(".") if x]
            if not parts:
                return None
            if base in rows:
                flds = tree.classes.get(base, {})
                if parts[0] not in flds or any(pv[1] == base for pv in tree.props.get(parts[0], ())):
                    return "%s.%s (a row member that is not a field, through the local %s)" % (r, parts[0], r)
                return None
            if any(not pv[2] for pv in tree.props.get(parts[0], ())) and not any(
                    parts[0] in tree.classes.get(c, {}) for c in tree.classes):
                return "%s.%s (a plugin property read through the local %s)" % (r, parts[0], r)
            return None

        def common(r, chain, is_call, pos, end, text, exempt):
            """True when the identifier is allowed by a clause F1 and F2 share."""
            if any(o < pos < j for (o, j) in exempt):
                return True
            q = _g19_q(r, chain)
            if not is_call and _G19_WRITE.match(text, end) and chain.count(".") <= 1:
                return True                            # a write of the name or of its member, not a read
            if r in enums:
                return True                            # an enum member
            parts = [x for x in chain.split(".") if x]
            if r in classes and (not parts or parts[0] in classes):
                return True                            # a type name
            if q in G19_W_STATIC or r in G19_W_STATIC or q in G19_K_PURE or r in G19_K_PURE \
                    or q in G19_K_LOCAL or r in G19_K_LOCAL:
                return True
            if accepted(q):
                return True
            return False

        # F1: the nested lambdas (continuations)
        for (ptext, a, b, s0) in lams:
            if s0 in disp:
                continue
            text = code[a:b]
            inner = _g19_declared(text)
            inner.update({k: "param" for k in _g19_params(ptext)})
            ex = _g19_exempt_locals(text, _g19_exempt(text))
            fetch = None
            call = code[max(lo, s0 - 300):s0]
            for f, store in G19_W_FETCH.items():
                if re.search(r"\b%s\s*\([^;{}]*$" % re.escape(f), call):
                    fetch = store
            for (r, chain, is_call, pos, end) in _g19_roots5(text):
                if r in inner:
                    if not chain or common(r, chain, is_call, pos, end, text, ex):
                        continue
                    lm = local_member(r, chain, text, inner)       # SETTINGS-R7 H3: taint through locals
                    if lm is None:
                        continue
                    if isinstance(lm, str):
                        out.append((site, meth, lm, "F1-local"))
                        continue
                    r, chain = lm
                if common(r, chain, is_call, pos, end, text, ex):
                    continue
                q = _g19_q(r, chain)
                pre40 = text[max(0, pos - 40):pos].rstrip()
                stmt = pre40.endswith("=>") or not _G19_VALUE.search(pre40)
                if r in cdecl or r in otypes:
                    typ = cdecl.get(r) or otypes.get(r)
                    base = _g19_base(typ)
                    if _g19_imm(tree, base):
                        continue
                    if base.endswith("[]") and _g19_imm(tree, base[:-2]) \
                            and not re.search(r"(?<![\w.])%s\s*\[[^\]]*\]\s*=(?!=)" % re.escape(r), code[encl[4]:mend] if encl else ""):
                        continue                       # an array of immutables never written element-wise
                    out.append((site, meth, "%s%s (outer %s)" % (r, chain, typ), "F1"))
                    continue
                if fetch and q == fetch:
                    continue
                if r in G19_EXTERN and chain and not is_call:
                    out.append((site, meth, q, "F1"))
                    continue
                if is_call:
                    if (q in G19_K_CALL or (not chain and r in G19_K_CALL) or q in G19_K_SELF) and stmt:
                        continue
                    out.append((site, meth, "%s() in a continuation%s" % (q, "" if stmt else " (value position)"), "F1"))
                    continue
                out.append((site, meth, q, "F1"))
        # F2: the release body outside its nested lambdas
        ex = _g19_exempt_locals(top, _g19_exempt(top))
        ex.extend((a - lo - 1, b - lo) for (a, b) in _g19_display_spans(code, lo, hi))
        for (r, chain, is_call, pos, end) in _g19_roots5(top):
            if r in cdecl:
                if not chain or common(r, chain, is_call, pos, end, top, ex):
                    continue
                lm = local_member(r, chain, top, cdecl)            # SETTINGS-R7 H3: taint through locals
                if lm is None:
                    continue
                if isinstance(lm, str):
                    out.append((site, meth, lm, "F2-local"))
                    continue
                r, chain = lm
            if common(r, chain, is_call, pos, end, top, ex):
                continue
            q = _g19_q(r, chain)
            value = bool(_G19_VALUE.search(top[max(0, pos - 40):pos].rstrip()))
            if r in otypes:
                typ = otypes.get(r) or ""
                base = _g19_base(typ)
                if typ == "var":
                    out.append((site, meth, "%s (a var capture the rule cannot type)" % r, "F2"))
                    continue
                decl_at = None
                if encl is not None:
                    for (o, nm2, _t, _i) in _decls(tree, encl):
                        if nm2 == r and o < lo:
                            decl_at = o
                first = re.compile(r"(?<![\w.])%s\s*=(?![=>])" % re.escape(r)).search(code, decl_at) if decl_at is not None else None
                if encl is not None and first is not None:
                    later = list(re.finditer(r"(?<![\w.])%s%s" % (re.escape(r), _G19_REASSIGN.pattern), code[first.end():mend]))
                    nlater = _g19_writes_after(code, r, first.end(), mend, whole=True)
                    # the one allowed shape: declared `= null`, then assigned exactly once in
                    # the declaring block itself (same brace depth, so never in a loop or branch)
                    null_once = (nlater == 1 and re.match(r"\s*null\s*;", code[first.end():first.end() + 12]) is not None
                                 and bool(later) and _g19_same_block(code, first.end(), first.end() + later[0].start()))
                    if nlater > 0 and not null_once:
                        out.append((site, meth, "%s (a capture assigned again)" % r, "F2"))
                        continue
                if re.match(r"^(?:System\.)?(?:Action|Func)\b|^UnityEngine\.Events\.UnityAction\b", base):
                    if is_call and value and not accepted(q):
                        out.append((site, meth, "%s() (a captured delegate invoked for its value)" % r, "F2"))
                    continue
                if _g19_imm(tree, base) or base in G19_HANDLES or base in G19_RECORDS:
                    continue
                if base.endswith("[]") and (_g19_imm(tree, base[:-2]) or base[:-2] in G19_HANDLES):
                    continue
                if base in rows:
                    parts = [x for x in chain.split(".") if x]
                    flds = tree.classes.get(base, {})
                    prop = parts and any(pv[1] == base for pv in tree.props.get(parts[0], ()))
                    if parts and (parts[0] not in flds or prop):
                        out.append((site, meth, "%s.%s (a row member that is not a field)" % (r, parts[0]), "F2"))
                    continue
                out.append((site, meth, "%s (captured %s)" % (r, base or "?"), "F2"))
                continue
            if r in G19_EXTERN and chain:
                if is_call and not value:
                    continue                           # an operation in statement position
                out.append((site, meth, q + ("()" if is_call else ""), "F2"))
                continue
            if r in tree.by_name and not chain and not is_call and r not in tree.static_fields:
                if r in G19_K_PURE or r in G19_W_PAINTED or accepted(r):
                    continue
                out.append((site, meth, "%s (a method passed as a delegate)" % r, "F2"))
                continue
            if r in classes:
                parts = [x for x in chain.split(".") if x]
                if r == own_cls and parts:
                    r, chain = parts[0], "".join("." + x for x in parts[1:])
                    q = _g19_q(r, chain)
                else:
                    if is_call and not value:
                        continue                       # an operation in statement position
                    if q in G19_W_PAINTED:
                        continue
                    out.append((site, meth, q + ("()" if is_call else ""), "F2"))
                    continue
            if is_call and not chain:
                if not value:
                    continue                           # an own operation in statement position
                if r in G19_W_PAINTED or accepted(r):
                    continue
                out.append((site, meth, r + "()", "F2"))
                continue
            if r in tree.static_fields:
                why = static_ok(r)
                if why and not accepted(r):
                    out.append((site, meth, why, "F2-static"))
                continue
            if accepted(q):
                continue
            out.append((site, meth, "%s (an identifier the rule cannot classify)" % q, "F2"))
    for r, row in sorted(G19_OWN_STATICS.items()):
        if r not in statics:
            out.append(("G19_OWN_STATICS", "-", "%s (a row no release body reads)" % r, "table"))
    out.extend(g19_notice_problems(tree, bodies)[0])         # W41k K6
    return out, len(bodies), statics


# ---------------------------------------------------------------- SETTINGS-R7 H4: the response-writer census
# Each (table member, response-populated static) read the lint found and a
# reviewer dispositioned: the read cannot choose an operation's target or
# arguments. Any other read refuses; a row that matches no read refuses
# (stale). None of round 7's three cases is here: ModeInfoText is no entry
# (its members feed a display argument), the Plugin getters have no entry,
# and FfaJoinLobby takes its recovery flag from its caller.
G19_REACH_REVIEWED = {
    ("ClickGuard.Claim", "ClickGuard._lastByKey"):
        "the debounce map Claim itself keeps (the stamp of the control's own key); it can only refuse a repeat",
    ("I18n.Tr", "I18n._serverOverlay"): "the translation overlay: it chooses the wording of the returned text only",
    ("I18n.Tr", "I18n._serverOverlayLocale"): "the translation overlay's locale (as above)",
    ("MouseInsidePickerBox", "NativeUI.pickerBoxRT"): "the open picker's own rect handle: the pointer test of the release",
    ("PointerInsideRect", "NativeUI.overlayCanvasGO"): "the overlay canvas handle: the pointer test of the release",
    ("GameStateWatcher.IsInMatch", "GameStateWatcher.isTracking"): "this client's own match-tracking flag",
    ("LocalId", "MatchTracker.LocalSteamId"): "the local player's own id (a G19_W_STATIC row: set at sign-in)",
    ("ApiClient.AdminCreateAlert", "MatchTracker.LocalSteamId"): "the local player's own id, the request's actor",
    ("ApiClient.AdminRevokeAlert", "MatchTracker.LocalSteamId"): "the local player's own id, the request's actor",
    ("ApiClient.FollowUp", "MatchTracker.LocalSteamId"):
        "the local player's own id at the sending, the follow-up's actor (H2, CLIENT-FOLD-4-FIX2); never its target",
    ("ConfirmUnban", "MatchTracker.LocalSteamId"): "the local player's own id, the request's actor",
    ("ShopEquipAnswered", "MatchTracker.LocalSteamId"): "the local player's own id: whose stats are read again (shop fix 9)",
    ("ApiClient.FetchPcMe", "ApiClient._pcCacheEpoch"):
        "the identity epoch captured at the call for the answer's staleness check; it names no target",
    ("ApiClient.FetchPcMe", "ApiClient.pcMeAttemptAt"): "the fetch's own throttle stamp: it can only skip the fetch",
    ("ApiClient.FetchPcMe", "ApiClient.pcMeInFlight"): "the fetch's own in-flight flag: it can only skip the fetch",
    ("ApiClient.FetchPlayerStats", "ApiClient.IdentityEpoch"):
        "the identity epoch captured at the call for the answer's staleness check; it names no target",
    ("ApiClient.FfaCreateLobby", "ApiClient._ffaLobbyActionGen"):
        "the action generation captured at the call so a later answer can tell it is stale; it names no target",
    ("ApiClient.FfaCreateLobby", "ApiClient.ffaGen"): "the lobby generation, captured and advanced at the call (as above)",
    ("ApiClient.FfaJoinLobby", "ApiClient._ffaLobbyActionGen"): "the action generation (as FfaCreateLobby)",
    ("ApiClient.FfaJoinLobby", "ApiClient.ffaGen"): "the lobby generation (as FfaCreateLobby)",
    ("CompetitiveUI.OpenCosmeticTestPreview", "CompetitiveUI.cosTestInitialOffset"):
        "the preview's own offset, read on the line after the call assigns it from its argument",
    # client fold 7 fix 1, P-G19: the page ticket's own state (M4) decides only whether an answer may open
    # its popup on the page that sent it, and the shown tab only whether the Server page is read again
    ("SurfaceDue", "NativeUI.surfaceAsked"): "this client's own count of surface requests: it can only hold back a popup",
    ("SurfaceDue", "NativeUI.surfacePageAt"): "the page the last surface request was sent from (as above)",
    ("SurfaceDue", "NativeUI.PageEpoch"): "this client's own page count (as above)",
    ("SurfaceDue", "NativeUI.isOpen"): "whether this client's menu is open (as above)",
    ("AdminServerChanged", "NativeUI.currentTab"): "the shown tab: it decides only whether the Server page's read is asked again",
    # client fold 7 fix 1, P-G19: reached once the response-writer census reads the answers wrapped in
    # UnderSameAuthority (below); each flag decides only whether a request is sent, never its target or arguments
    ("AdminServerChanged", "ApiClient.IsAdmin"): "the admin flag: it decides only whether the Server page's read is asked again",
    ("ApiClient.FollowUp", "ApiClient.IsAdmin"):
        "the route's flag at the sending (H2, CLIENT-FOLD-4-FIX2): without it the follow-up is not sent; never its target",
    ("ApiClient.FollowUp", "ApiClient.IsChatModerator"): "the route's flag at the sending (as above)",
}
_G19_REQ_CALL = re.compile(r"(?<![\w.])(?:GetRequest|PostRequest\w*|SendRequest)\s*\(")
_G19_RESPF = {}


def _g19_static_keys(tree, fname, pos, nm, qual=None):
    """SETTINGS-R7 H4: the `Class.Name` keys a static reference names: a
    qualified `C.X` is C.X; a bare X inside class C is C.X when C declares
    X, else every class that declares a static X (a census by name, widened
    to every owner when the reference cannot be pinned)."""
    if qual is not None:
        return {"%s.%s" % (qual, nm)}
    c = tree.class_at(fname, pos)
    if c is not None and (nm in tree.classes.get(c, {}) or any(pv[1] == c for pv in tree.props.get(nm, ()))):
        return {"%s.%s" % (c, nm)}
    own = set(tree.owners.get(nm, ())) | set(pv[1] for pv in tree.props.get(nm, ()) if pv[2])
    return {"%s.%s" % (o, nm) for o in own} or ({"?.%s" % nm} if nm in tree.static_fields else set())


def _g19_written_keys(tree, fname, a, text, local):
    """The static keys a span writes: a bare `X =` / `X[..] =` / `X++` /
    `X.Add(..)`-style write (locals excluded) and a qualified `C.X =`."""
    got = set()
    for m in _G19_WRX.finditer(text):
        nm = m.group(1) or m.group(2) or m.group(3)
        if nm and nm not in local and nm not in G19_KW and nm in tree.static_fields:
            got |= _g19_static_keys(tree, fname, a + m.start(), nm)
    for m in re.finditer(r"(?<![\w.])([A-Z]\w*)\s*\.\s*(\w+)\s*(?:\[[^\]\n]*\]\s*)?(?:[+\-*/|&]?=(?![=>])|\+\+|--)", text):
        if m.group(1) in tree.classes and m.group(2) in tree.static_fields:
            got |= _g19_static_keys(tree, fname, a + m.start(), m.group(2), m.group(1))
    return got


def g19_response_fields(tree):
    """SETTINGS-R7 H4: the RESPONSE-POPULATED statics, by a census of the
    response writers rather than a name pattern. Writers: (1) every lambda
    handed to an ApiClient call in any file, and every lambda or method group
    handed to a request helper (GetRequest, PostRequest*, SendRequest) in
    ApiClient.cs; (2) an iterator method's body after its first yield; (3)
    every plugin method a writer calls, two levels down. Populated: each
    static a writer assigns, appends to or mutates (its own locals and
    parameters excluded), keyed `Class.Name`, and each static property
    whose getter names a populated static (twice, for a property over a
    property). A syntactic census: `{key: 'file:line of one writer'}`."""
    key = _content_key(tree.code)
    hit = _G19_RESPF.get("k")
    if hit is not None and hit[0] == key:
        return hit[1]
    spans = []                                   # (file, a, b)
    for n, code in tree.code.items():
        for (a, b) in _g19_response_spans(tree, n):
            spans.append((n, a, b))
        if n == "ApiClient.cs":
            for cm in _G19_REQ_CALL.finditer(code):
                o = cm.end() - 1
                for (sa, sb) in _arg_spans(code, o):
                    arg = code[sa:sb].strip()
                    if _G19_LAM.match(arg):
                        spans.append((n, sa, sb))
                    elif re.match(r"^\w+$", arg) and arg in tree.by_name:
                        for t in tree.by_name[arg]:
                            spans.append((t[0], t[4], t[5]))
                    else:
                        # client fold 7 fix 1, P-G19: an answer wrapped in a call argument
                        # (UnderSameAuthority((ok, body) => ...)) is a writer too
                        for (_p, la, lb, _s) in _g19_lambdas(code, sa, sb):
                            spans.append((n, la, lb))
        for t in tree.ranges.get(n, ()):
            if re.search(r"\bIEnumerator\b", t[2] or ""):
                y = re.search(r"\byield\b", code[t[4]:t[5]])
                if y:
                    spans.append((n, t[4] + y.start(), t[5]))
    pop, seen, frontier = {}, set(), list(spans)
    for depth in range(3):
        nxt = []
        for (n, a, b) in frontier:
            if (n, a, b) in seen:
                continue
            seen.add((n, a, b))
            code = tree.code[n]
            text = code[a:b]
            e = tree.enclosing(n, a)
            local = set(_g19_declared(text))
            if e is not None:
                local |= set(p for _, p in _params(e[3]))
                local |= set(nm2 for (_o, nm2, _t, _i) in _decls(tree, e))
            for k in _g19_written_keys(tree, n, a, text, local):
                pop.setdefault(k, "%s:%d" % (n, _line(code, a)))
            if depth < 2:
                for cm in re.finditer(r"(?<![\w.])(?:[A-Z]\w*\s*\.\s*)?(\w+)\s*\(", text):
                    for t in tree.by_name.get(cm.group(1), ()):
                        nxt.append((t[0], t[4], t[5]))
        frontier = nxt
    for _ in range(2):
        for pn, pvs in tree.props.items():
            for pv in pvs:
                if not pv[2]:
                    continue                     # an instance property: the row rules judge it
                pk = "%s.%s" % (pv[1], pn)
                if pk in pop:
                    continue
                g = pv[3] or ""
                hits = set()
                for rm in re.finditer(r"(?<![\w.])(?:([A-Z]\w*)\s*\.\s*)?([A-Za-z_]\w*)", g):
                    q, nm = rm.group(1), rm.group(2)
                    if q is not None and q not in tree.classes:
                        continue
                    for k in ({"%s.%s" % (q, nm)} if q else
                              ({"%s.%s" % (pv[1], nm)} if nm in tree.classes.get(pv[1], {}) else
                               {"%s.%s" % (o, nm) for o in tree.owners.get(nm, ())})):
                        if k in pop:
                            hits.add(k)
                if hits:
                    pop[pk] = "%s: a getter over %s" % (pv[0], ", ".join(sorted(hits))[:120])
    _G19_RESPF["k"] = (key, pop)
    return pop


def _g19_member_body(tree, q, fname=None):
    """The definition(s) of a table member `C.M` / `M`: [(file, offset,
    text)] for each method body of that name in class C (any class when
    unqualified), else each property getter (offset None). [] when the
    member is not a plugin method or property."""
    parts = q.split(".")
    nm, cls = parts[-1], (parts[-2] if len(parts) > 1 else None)
    out = []
    for t in tree.by_name.get(nm, ()):
        if (cls is None or tree.class_at(t[0], t[4]) == cls) and (fname is None or t[0] == fname):
            out.append((t[0], t[4], tree.code[t[0]][t[4]:t[5]]))
    if not out:
        for pv in tree.props.get(nm, ()):
            if (cls is None or pv[1] == cls) and (fname is None or pv[0] == fname):
                out.append((pv[0], None, pv[3] or "", pv[1]))
    return out


def g19_member_reaches(tree, q, allow=(), fname=None):
    """SETTINGS-R7 H4: the response-populated statics member q's definition
    reads at the call itself: its body outside nested lambdas (a lambda is
    a continuation that runs on the answer), writes and notice-only guard
    conditions excluded. A property it reads counts when the census closed
    that property over a populated static (FfaTargetNow -> OpenFfaLobbyId).
    The bodies of the methods it calls are not followed: the stated
    statement-callee-body gap, unchanged by this lint. Keys `Class.Name`."""
    pop = g19_response_fields(tree)
    got = set()
    for d in _g19_member_body(tree, q, fname):
        dfile, off, body = d[0], d[1], d[2]
        lams = _g19_lambdas(body, 0, len(body))
        tl = list(body)
        for (_, a, b, s0) in lams:
            for i in range(s0, b):
                tl[i] = " "
        top = "".join(tl)
        ex = _g19_exempt(top)
        local = set(_g19_declared(top))
        for (r, chain, is_call, pos, end) in _g19_roots5(top):
            if any(o < pos < j for (o, j) in ex):
                continue
            names = [r] + [x for x in chain.split(".") if x]
            if not is_call and _G19_WRITE.match(top, end) and len(names) <= 2:
                continue
            if len(names) > 1 and r in tree.classes:
                keys = {"%s.%s" % (r, names[1])}
            elif r in local or r in G19_KW:
                continue
            elif off is not None:
                keys = _g19_static_keys(tree, dfile, off + pos, r)
            else:
                cls = d[3]
                if r in tree.classes.get(cls, {}) or any(pv[1] == cls for pv in tree.props.get(r, ())):
                    keys = {"%s.%s" % (cls, r)}
                else:
                    keys = {"%s.%s" % (o, r) for o in set(tree.owners.get(r, ())) | set(pv[1] for pv in tree.props.get(r, ()) if pv[2])}
            for k in keys:
                if k in pop and k not in allow and k.split(".")[-1] not in allow:
                    got.add(k)
    return got


# ---------------------------------------------------------------- SETTINGS-R7 H1: painted-operand admission
# A painted read (W41k K3: as _PAINTED_RD and _PAINTED_ACC match it: any
# identifier ending in Painted, the row copies prefTeamBound, prefSideBound
# and prefExtraBound, or a call of FfaCfgShown, TFencedTournament or
# ShownPack) in a callback body or one plugin callee down needs a row whose
# relation holds in the source. Each (file, method, operand) read has a row:
# ("root", control, renderer): the control and the renderer share a bound
# ancestor in the building method (a MkBoundGroup group or a PoolBinding.Bind
# holder in the file; that RowDigest then hashes the renderer with the control
# is the binding's own rule, not checked here); ("self", control, None): a
# GetButtonText(control) statement anywhere in the file names the operand; ("self", control,
# "painter:param:local"): a shared painter writes the operand from the local
# its param's label shows, and every call naming the control passes it at
# that param; W41k K4 ("identity", "copy=static|...", "binder:bind call"):
# in the binder method each row copy is assigned from its painted static,
# from no other source, before the bind call whose key names the copy, and
# the callback reads every copy and none of the statics; W41k K5 ("fence",
# accessor, None): the accessor's only non-null return is the statement of
# an `if` whose condition is a conjunction (no top-level ||) holding
# ReferenceEquals(returned, ...), every other return being `return null`;
# W41k K3 ("arm", gate, operation): in the method's own text a refusing
# guard `if (!gate(arg)) {... return;}` follows the painted read, its arg
# names the read's local (or a local initialised from it), and every call of
# the operation comes after that guard (the gate's own two-press rule is not
# checked here); W41k K5 ("display", None, None): neither the method nor any
# plugin method it calls (one level down, as painted_reads walks) makes an
# ApiClient call.
PAINTED_OPERANDS = {
    ("NativeUI.cs", "BuildFfaTab", "FfaCfgShown"): ("root", "minus|plus", "valTxt"),
    ("NativeUI.cs", "BuildFfaTab", "ffaSamePainted"): ("self", "ffaCfgSameBtn", None),
    ("NativeUI.cs", "BuildFfaTab", "ffaRankedPainted"): ("self", "ffaCfgRankedBtn", None),
    ("NativeUI.cs", "BuildLeaderboardTab", "lbPagePainted"): ("root", "lbPrev|lbNext", "txtLBPage"),
    ("NativeUI.cs", "BuildOneVTwoTab", "ovtSidePainted"): ("root", "ovtLobbyCreateBtn|ovtLobbyCreatePrivBtn|ovtSideBtn", "ovtSideBtn"),
    ("NativeUI.cs", "BuildOneVTwoTab", "ovtExtraPainted"): ("root", "ovtLobbyCreateBtn|ovtLobbyCreatePrivBtn|ovtExtraBtn", "ovtExtraBtn"),
    ("NativeUI.cs", "BuildOneVTwoTab", "ovtSeatedPainted"): ("root", "ovtSideBtn|ovtExtraBtn", "ovtLobbyCreateBtn"),
    ("NativeUI.cs", "BuildOneVTwoTab", "ovtFfPainted"): ("self", "ovtLobbyFfBtn", "RenderHostLobbySection:ffBtn:ff"),
    ("NativeUI.cs", "BuildOneVTwoTab", "ovtScPainted"): ("self", "ovtLobbyScBtn", "RenderHostLobbySection:scBtn:sc"),
    ("NativeUI.cs", "BuildTeamTab", "teamPrefPainted"): ("root", "teamLobbyCreateBtn|teamLobbyCreatePrivBtn|teamLobbyPrefBtn", "teamLobbyPrefBtn"),
    ("NativeUI.cs", "BuildTeamTab", "teamSeatedPainted"): ("root", "teamLobbyPrefBtn", "teamLobbyCreateBtn"),
    ("NativeUI.cs", "BuildTeamTab", "teamFfPainted"): ("self", "teamLobbyFfBtn", "RenderHostLobbySection:ffBtn:ff"),
    ("NativeUI.cs", "BuildTeamTab", "teamScPainted"): ("self", "teamLobbyScBtn", "RenderHostLobbySection:scBtn:sc"),
    ("NativeUI.cs", "JoinHostLobbyRow", "prefTeamBound"): ("identity", "prefTeamBound=teamPrefPainted|prefSideBound=ovtSidePainted|prefExtraBound=ovtExtraPainted",
                                                           "RenderHostLobbySection:PoolBinding.Bind(row.root"),
    ("NativeUI.cs", "BuildTournamentsTab", "TFencedTournament"): ("fence", "TFencedTournament", None),
    ("NativeUI.cs", "OnForfeitClicked", "TFencedTournament"): ("fence", "TFencedTournament", None),
    # the shown pack is response-populated (a reveal appends to packHistory):
    # its consumers call SendShard only after a refusing ShardConfirmed guard
    # on a value derived from the read
    ("PlayerCardsUI.cs", "OnShardPackClick", "ShownPack"): ("arm", "ShardConfirmed", "SendShard"),
    ("PlayerCardsUI.cs", "OnShardDupesClick", "ShownPack"): ("arm", "ShardConfirmed", "SendShard"),
    # a callee of a settings row's release that reads LastPainted: no
    # ApiClient call in it or in the plugin methods it calls (one level)
    ("NativeUI.Settings.cs", "SettingsRenderPane", "LastPainted"): ("display", None, None),
}
_PAINTED_RD = re.compile(r"(?<![\w])(\w*Painted|prefTeamBound|prefSideBound|prefExtraBound)\b(?!\s*=(?!=))")
_PAINTED_ACC = re.compile(r"(?<![\w.])(FfaCfgShown|TFencedTournament|ShownPack)\s*\(")


def g19_bodies(tree):
    """[(file, enclosing method, lo, hi)] of every release callback body G19 checks."""
    sites = callback_sites(tree)
    bodies, seen = [], set()
    for (n, p, encl, span, origin) in sites:
        if span is None:
            continue
        got, r0 = _G19Got(), []
        _resolve(tree, n, encl, span, 0, got, r0, origin)
        for (bn, bencl, sp, kind, _o) in got:
            if sp is not None and (bn, sp[0]) not in seen:
                seen.add((bn, sp[0]))
                bodies.append((bn, bencl, sp[0], sp[1]))
        for nm in got.groups:
            ms = tree.by_name.get(nm, ())
            if len(ms) == 1 and (ms[0][0], ms[0][4]) not in seen:
                seen.add((ms[0][0], ms[0][4]))
                bodies.append((ms[0][0], ms[0], ms[0][4], ms[0][5]))
    return bodies


def painted_reads(tree):
    """{(file, method, operand): first line} for each painted read in a
    callback body and one level into each plugin method the body calls
    (keyed by that callee: JoinHostLobbyRow), the accessors excepted."""
    out = {}
    spans = []
    for (n, encl, lo, hi) in g19_bodies(tree):
        spans.append((n, encl[1] if encl else "?", lo, hi))
        for cm in re.finditer(r"(?<![\w.])([A-Z]\w*)\s*\(", tree.code[n][lo:hi]):
            if _PAINTED_ACC.match(cm.group(0) + ")"):
                continue
            ms = tree.by_name.get(cm.group(1), ())
            if len(ms) == 1:
                spans.append((ms[0][0], ms[0][1], ms[0][4], ms[0][5]))
    for (n, meth, lo, hi) in spans:
        code = tree.code[n]
        body = code[lo:hi]
        for m in list(_PAINTED_RD.finditer(body)) + list(_PAINTED_ACC.finditer(body)):
            nm = m.group(1)
            if nm in ("prefSideBound", "prefExtraBound"):
                nm = "prefTeamBound"                  # one row: the three copies share the key
            out.setdefault((n, meth, nm), _line(code, lo + m.start()))
    return out


def _bound_chain(text, file_text, expr, depth=0):
    """The ancestors of a control expression in a building method's text,
    itself first: each `V = ...Create*(name, P.transform` / `CreateIconButton
    (P.transform` / `MkBoundGroup(name, P.transform` / `V.transform.SetParent
    (P.transform` step. Returns [(expr, bound)]: bound when the expression is
    a MkBoundGroup result or a PoolBinding.Bind holder in the file."""
    out = []
    cur = expr
    for _ in range(8):
        e = re.escape(cur)
        bound = bool(re.search(r"(?<![\w.])%s\s*=\s*MkBoundGroup\s*\(" % e, text)) or \
            bool(re.search(r"PoolBinding\s*\.\s*Bind\s*\(\s*%s\s*," % e, file_text))
        out.append((cur, bound))
        m = re.search(r"(?<![\w.])%s\s*=\s*(?:UIFactory\s*\.\s*)?(?:Create\w*|MkBoundGroup)\s*\(\s*(?:[^,()]|\([^()]*\))*,\s*([\w.\[\]]+?)\.transform\b" % e, text)
        if m is None:
            m = re.search(r"(?<![\w.])%s\s*=\s*UIFactory\s*\.\s*CreateIconButton\s*\(\s*([\w.\[\]]+?)\.transform\b" % e, text)
        if m is None:
            m = re.search(r"(?<![\w.])%s\s*\.\s*transform\s*\.\s*SetParent\s*\(\s*([\w.\[\]]+?)\.transform\b" % e, text)
        if m is None:
            break
        cur = m.group(1)
    return out


def _top_or(cond):
    """True when cond holds a || outside every parenthesis."""
    depth = 0
    for i, c in enumerate(cond):
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        elif c == "|" and depth == 0 and cond[i:i + 2] == "||":
            return True
    return False


def _fence_problem(tree, acc):
    """W41k K5: None when the accessor's only non-null return is guarded by a
    conjunction holding ReferenceEquals(returned, ...)."""
    ts = tree.by_name.get(acc, ())
    if len(ts) != 1:
        return "%d bodies" % len(ts)
    body = tree.code[ts[0][0]][ts[0][4]:ts[0][5]]
    rets = [(m.start(), m.group(1)) for m in re.finditer(r"\breturn\s+([^;]*?)\s*;", body)]
    live = [(p, v) for (p, v) in rets if v != "null"]
    if len(live) != 1 or not re.match(r"^\w+$", live[0][1]):
        return "non-null returns %s" % [v for _, v in live]
    p, v = live[0]
    for im in re.finditer(r"\bif\s*\(", body):
        o = im.end() - 1
        j = _g19_paren_end(body, o)
        if re.match(r"\s*return\s+%s\s*;" % re.escape(v), body[j + 1:]) and j + 1 + len(body[j + 1:]) - len(body[j + 1:].lstrip()) == p:
            cond = body[o + 1:j]
            if _top_or(cond):
                return "the guard of `return %s;` is a disjunction" % v
            if not re.search(r"\bReferenceEquals\s*\(\s*%s\s*,|\bReferenceEquals\s*\([^;()]*,\s*%s\s*\)" % (re.escape(v), re.escape(v)), cond):
                return "the guard of `return %s;` holds no ReferenceEquals(%s, ...)" % (v, v)
            return None
    return "`return %s;` is not the statement of an if" % v


def _arm_problem(tree, text, nm, gate, op):
    """W41k K3: None when, in the method's own text, a refusing guard
    `if (!gate(arg)) {... return;}` follows the painted read, arg names the
    read's local or a local initialised from it, and every call of op comes
    after the guard."""
    rd = re.search(r"(?<![\w.])(\w+)\s*=\s*%s\s*\(\s*\)" % re.escape(nm), text)
    if rd is None:
        return "the read is not bound to a local"
    loc = rd.group(1)
    names = {loc}
    for dm in re.finditer(r"(?<![\w.])(\w+)\s*=(?![=>])([^;]*);", text):
        if re.search(r"(?<![\w.])%s\b" % re.escape(loc), dm.group(2)) and dm.group(1) != loc:
            names.add(dm.group(1))
    guard = None
    for gm in re.finditer(r"\bif\s*\(\s*!\s*%s\s*\(" % re.escape(gate), text):
        o = gm.end() - 1
        arg = text[o + 1:_g19_paren_end(text, o)]
        j = _g19_paren_end(text, text.index("(", gm.start()))
        after = text[j + 1:]
        if after.lstrip().startswith("{"):
            k = j + 1 + (len(after) - len(after.lstrip()))
            blk = text[k:_brace_end(text, k) + 1]
        else:
            blk = after[:after.find(";") + 1]
        if re.search(r"\breturn\s*;", blk) and any(re.search(r"(?<![\w.])%s\b" % re.escape(x), arg) for x in names):
            guard = gm.start()
            break
    if guard is None:
        return "no refusing guard if (!%s(...)) {... return;} on the read's value (%s)" % (gate, sorted(names))
    if guard < rd.start():
        return "the guard precedes the read"
    ops = [m.start() for m in re.finditer(r"(?<![\w.])%s\s*\(" % re.escape(op), text)]
    if not ops:
        return "no call of %s" % op
    if min(ops) < guard:
        return "a call of %s precedes the guard" % op
    return None


def _identity_problems(tree, n, text, ctl, rnd):
    """W41k K4: in the binder each row copy is assigned from its painted
    static (from no other source) before the bind call naming the copy; the
    callback (text) reads every copy and none of the statics."""
    out = []
    binder, bcall = rnd.split(":", 1)
    code = tree.code.get(n, "")
    bs = [t for t in tree.by_name.get(binder, ()) if t[0] == n]
    btext = "".join(code[t[4]:t[5]] for t in bs)
    pairs = [p.split("=") for p in ctl.split("|")]
    bre = r"PoolBinding\s*\.\s*Bind\s*\(\s*row\s*\.\s*root\b" if bcall == "PoolBinding.Bind(row.root" else re.escape(bcall)
    binds = []
    for bm in re.finditer(bre, btext):
        o = btext.index("(", bm.start())
        binds.append((bm.start(), btext[o:_g19_paren_end(btext, o) + 1]))
    for cp, st in pairs:
        named = [p for (p, a) in binds if re.search(r"\.\s*%s\b" % re.escape(cp), a)]
        if not named:
            out.append("no binding %s...) in %s carries %s" % (bcall, binder, cp))
            continue
        asg = [(m.start(), m.group(1)) for m in re.finditer(r"\brow\s*\.\s*%s\s*=(?!=)\s*([^;]*?)\s*;" % re.escape(cp), btext)]
        other = [v for (_, v) in asg if v != st]
        if other:
            out.append("%s's copy %s is assigned from %s, not its painted static %s" % (binder, cp, other[0], st))
        if not any(p < min(named) for (p, v) in asg if v == st):
            out.append("%s assigns %s from %s only after the binding that names it" % (binder, cp, st))
        if not re.search(r"\.\s*%s\b" % re.escape(cp), text):
            out.append("the callback does not read the copy %s" % cp)
        if re.search(r"(?<![\w.])%s\b" % re.escape(st), text):
            out.append("the callback reads the painted static %s, not its row copy %s" % (st, cp))
    if not bs:
        out.append("no binder method %s" % binder)
    return out


def painted_problems(tree):
    """SETTINGS-R7 H1: each painted read has a PAINTED_OPERANDS row and the
    row's relation holds in the source; a row no read uses is stale."""
    out = []
    reads = painted_reads(tree)
    for key, ln in sorted(reads.items()):
        if key not in PAINTED_OPERANDS:
            out.append("%s:%d %s reads the painted %s with no PAINTED_OPERANDS row" % (key[0], ln, key[1], key[2]))
    for key, (kind, ctl, rnd) in sorted(PAINTED_OPERANDS.items()):
        n, meth, nm = key
        if key not in reads:
            out.append("%s %s: PAINTED_OPERANDS row for %s matches no read (stale)" % (n, meth, nm))
            continue
        code = tree.code.get(n, "")
        ms = [t for t in tree.by_name.get(meth, ()) if t[0] == n]
        text = "".join(code[t[4]:t[5]] for t in ms)
        if kind == "root":
            rchain = _bound_chain(text, code, rnd)
            rb = set(e for e, b in rchain if b)
            for c in ctl.split("|"):
                cb = set(e for e, b in _bound_chain(text, code, c) if b)
                if not cb or not (cb & rb):
                    out.append("%s %s: the renderer %s of %s is outside the bound root of %s (control %s, renderer %s)"
                               % (n, meth, rnd, nm, c, [e for e, _ in _bound_chain(text, code, c)], [e for e, _ in rchain]))
        elif kind == "self":
            if rnd is None:
                ok = re.search(r"GetButtonText\s*\(\s*%s\s*\)[^;]*\b%s\b" % (re.escape(ctl), re.escape(nm)), code)
            else:
                # painted by a shared painter: nm is written from the local v,
                # the painter's parameter prm's label shows v, and every call
                # of the painter that names ctl passes it at prm's position
                pm, prm, v = rnd.split(":")
                ts = [t for t in tree.by_name.get(pm, ()) if t[0] == n]
                ok = len(ts) == 1
                if ok:
                    pt = code[ts[0][4]:ts[0][5]]
                    idx = [i for i, (_, q) in enumerate(_params(ts[0][3])) if q == prm]
                    ok = bool(idx) and bool(re.search(r"\b%s\s*=\s*%s\s*;" % (re.escape(nm), re.escape(v)), pt)) \
                        and bool(re.search(r"GetButtonText\s*\(\s*%s\s*\)[^;]*\b%s\b" % (re.escape(prm), re.escape(v)), pt))
                    calls = [cm for cm in re.finditer(r"(?<![\w.])%s\s*\(" % re.escape(pm), code)
                             if not (ts[0][6] <= cm.start() < ts[0][4])]
                    named = []
                    for cm in calls:
                        args = [code[a:b].strip() for (a, b) in _arg_spans(code, cm.end() - 1)]
                        if ctl in args:
                            named.append(args.index(ctl) == idx[0] if idx else False)
                    ok = ok and bool(named) and all(named)
            if not ok:
                out.append("%s %s: %s is not painted onto %s's own label" % (n, meth, nm, ctl))
        elif kind == "fence":
            why = _fence_problem(tree, ctl)
            if why:
                out.append("%s %s: the accessor %s does not fence its returned object: %s" % (n, meth, ctl, why))
        elif kind == "arm":
            why = _arm_problem(tree, text, nm, ctl, rnd)
            if why:
                out.append("%s %s: %s is not gated by %s before %s: %s" % (n, meth, nm, ctl, rnd, why))
        elif kind == "display":
            callers = [(meth, text)]
            for cm in re.finditer(r"(?<![\w.])([A-Z]\w*)\s*\(", text):
                cs = tree.by_name.get(cm.group(1), ())
                if len(cs) == 1 and cm.group(1) != meth:
                    callers.append((cm.group(1), tree.code[cs[0][0]][cs[0][4]:cs[0][5]]))
            for (cn, ct) in callers:
                am = re.search(r"\bApiClient\s*\.\s*(\w+)\s*\(", ct)
                if am:
                    out.append("%s %s: %s is read where %s makes the ApiClient call %s"
                               % (n, meth, nm, cn if cn != meth else "the method itself", am.group(1)))
        elif kind == "identity":
            for why in _identity_problems(tree, n, text, ctl, rnd):
                out.append("%s %s: %s" % (n, meth, why))
        else:
            out.append("%s %s: unknown PAINTED_OPERANDS kind %s" % (n, meth, kind))
    return out


_G19_CITE = re.compile(r"^([\w.]+\.cs):(\d+)(?::|$)")


def g19_table_problems(tree):
    """Condition E2, a lint of the cited tables: each cited row names the line
    of its callee's definition, a K-CALL body names no fetched store beyond
    the ones it fills, a cited K-PURE/K-LOCAL body names none, and a K-SELF
    body makes no ApiClient call."""
    out = []

    def body_of(q, cite):
        m = _G19_CITE.match(cite or "")
        if not m:
            out.append("%s: no file:line citation" % q)
            return None
        f, ln = m.group(1), int(m.group(2))
        nm = q.split(".")[-1]
        for t in tree.by_name.get(nm, ()):
            if t[0] == f and _line(tree.code[f], t[6]) == ln:
                return tree.code[f][t[4]:t[5]]
        out.append("%s: %s is not its definition" % (q, cite))
        return None

    for q, (cite, why, fills) in sorted(G19_K_CALL.items()):
        b = body_of(q, cite)
        if b is not None:
            extra = sorted(set(re.findall(r"\bCached\w+", b)) - set(fills))
            if extra:
                out.append("%s (K-CALL) reads the fetched store %s" % (q, ", ".join(extra)))
    for q, (cite, why) in sorted(G19_K_SELF.items()):
        b = body_of(q, cite)
        if b is not None and re.search(r"\bApiClient\s*\.\s*\w+\s*\(", b):
            out.append("%s (K-SELF) makes an ApiClient call" % q)
    for table, label in ((G19_K_PURE, "K-PURE"), (G19_K_LOCAL, "K-LOCAL"), (G19_W_PAINTED, "W-PAINTED")):
        for q, why in sorted(table.items()):
            if not _G19_CITE.match(why):
                continue
            b = body_of(q, why)
            if b is not None and label != "W-PAINTED" and re.search(r"\bCached\w+", b):
                out.append("%s (%s) reads a fetched store" % (q, label))
    # SETTINGS-R7 H4: no entry names a whole plugin class; every entry that
    # names a plugin member is linted against the response-writer census,
    # cited or not (a K-CALL's own filled stores excepted).
    pcls = set(tree.classes) | set(c for sp in tree.class_spans.values() for (_, _, c) in sp)
    reached = set()
    for table, label in ((G19_K_PURE, "K-PURE"), (G19_K_LOCAL, "K-LOCAL"), (G19_K_CALL, "K-CALL")):
        for q in sorted(table):
            parts = q.split(".")
            if len(parts) == 1 and q in pcls:
                out.append("%s (%s) is a whole-class entry for a plugin class" % (q, label))
                continue
            if len(parts) > 1 and parts[-2] in pcls and not _g19_member_body(tree, q) \
                    and parts[-1] not in tree.classes.get(parts[-2], {}) and parts[-1] not in tree.static_fields \
                    and not any(re.search(r"\bstatic\b[^;{}=()]*\b%s\b" % re.escape(parts[-1]), c) for c in tree.code.values()):
                out.append("%s (%s) names no member of the plugin class %s" % (q, label, parts[-2]))
                continue
            fills = tuple(table[q][2]) if label == "K-CALL" else ()
            cm = _G19_CITE.match(table[q][0] if label == "K-CALL" else table[q])
            reach = g19_member_reaches(tree, q, allow=fills, fname=cm.group(1) if cm else None)
            for k in sorted(reach):
                reached.add((q, k))
                if (q, k) not in G19_REACH_REVIEWED:
                    out.append("%s (%s) reaches the response-populated %s" % (q, label, k))
    for (q, k) in sorted(set(G19_REACH_REVIEWED) - reached):
        out.append("%s: G19_REACH_REVIEWED row for %s matches no read (stale)" % (q, k))
    return out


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
     lambda t: _sub(t, N, "            if (!ModalAllows()) return;\n            onClick.Invoke();\n",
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
     ["G16-lint", "G16-live"]),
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
     ["G16-lint"]),
    ("M34-coroutine-between-hide-and-show",
     lambda t: _sub(t, N, "foreach(var r in cardRows)r.root.SetActive(false);",
                    "foreach(var r in cardRows)r.root.SetActive(false);Plugin.Instance.StartCoroutine(CardRowsLater());"),
     ["G16-lint"]),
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
     ["G18-lint"]),
    ("M56-lobby-bet-binding-without-the-amount",
     lambda t: _sub(t, N, "                    // all of it is the target a held press keeps.\n"
                          "                    PoolBinding.Bind(row.root,row.lobbyId+\"|\"+row.hasPassword+\"|\"+row.betAmount+\"|\"+LobbyTargetsKey(row.betTargets));",
                    "                    // all of it is the target a held press keeps.\n"
                    "                    PoolBinding.Bind(row.root,row.lobbyId+\"|\"+row.hasPassword+\"|\"+LobbyTargetsKey(row.betTargets));"),
     ["G18-target"]),
    ("M57-shop-binding-without-the-price",
     lambda t: _sub(t, N, "PoolBinding.Bind(r.root, it.sku + \"|\" + it.id + \"|\" + it.kind + \"|\" + it.name + \"|\" + it.preview_color + \"|\" + it.price + \"|\" + r.paintedActive);",
                    "PoolBinding.Bind(r.root, it.sku + \"|\" + it.id + \"|\" + it.kind + \"|\" + it.name + \"|\" + it.preview_color + \"|\" + r.paintedActive);"),
     ["G18-target"]),
    # the control beside _BIND_TARGET_ONLY: when the refresh releases no card either, nothing binds the row on the
    # paint's path, and G13-bind names the paint
    ("M57b-shop-paint-unbound-and-no-release",
     lambda t: _subs(t, [
         (N, "PoolBinding.Bind(r.root, it.sku + \"|\" + it.id + \"|\" + it.kind + \"|\" + it.name + \"|\" + it.preview_color + \"|\" + it.price + \"|\" + r.paintedActive);", ";"),
         (N, "if (op.Index < slots.Count) ReleaseShopCard(slots[op.Index]);", ";")]),
     ["G13-bind"]),
    ("M58-card-tier-ignores-the-painted-filter",
     lambda t: _sub(t, N, "            if (cardFilter != boundFilter) return;\n", ""),
     ["G18-lint"]),
    # SETTINGS-R4 H3: each list hide's re-show removed (receiver-associated)
    ("M59-live-pool-reshow-removed",
     lambda t: _sub(t, N, "                UnityEngine.Object.Destroy(child);\n            }\n            row.SetActive(true);\n",
                    "                UnityEngine.Object.Destroy(child);\n            }\n"),
     ["G16-lint"]),
    ("M60-history-fillrow-reshow-removed",
     lambda t: _sub(t, N, "oppBuildBody);row.root.SetActive(true)", "oppBuildBody);"),
     ["G16-lint"]),
    ("M61-leaderboard-reshow-removed-lbprev-left",
     lambda t: _sub(t, N, "row.root.SetActive(true);}if(FitBoard(lbFit,", "}if(FitBoard(lbFit,"),
     ["G16-lint"]),
    ("M62-cardstats-reshow-removed",
     lambda t: _sub(t, N, " + \"|\" + row.tier);\n                row.root.SetActive(true);}}",
                    " + \"|\" + row.tier);\n                }}"),
     ["G16-lint"]),
    ("M63-tournament-bet-pool-reshow-removed",
     lambda t: _sub(t, N, "                UnityEngine.Object.Destroy(row.transform.GetChild(i).gameObject);\n            row.SetActive(true);\n",
                    "                UnityEngine.Object.Destroy(row.transform.GetChild(i).gameObject);\n"),
     ["G16-lint"]),
    ("M64-ffa-bet-lobbies-neither-retired-nor-reshown",
     lambda t: _subs(t, [
         (N, "ffaBetLobbyRows[i].root.SetActive(false);\n                return;\n", "ffaBetLobbyRows[i].root.SetActive(false);\n"),
         (N, "                SetFfaBetLobbyHeight(ui,playerRows);\n                ui.root.SetActive(true);\n",
             "                SetFfaBetLobbyHeight(ui,playerRows);\n")]),
     ["G16-lint"]),
    ("M65-ffa-browser-reshow-removed",
     lambda t: _sub(t, N, "                    row.root.SetActive(true);\n                }\n                UIFactory.SetText(txtFfaLobbyBody,n==0",
                    "                }\n                UIFactory.SetText(txtFfaLobbyBody,n==0"),
     ["G16-lint"]),
    ("M66-hosted-rows-reshow-removed",
     lambda t: _sub(t, N, "                    row.root.SetActive(true);\n                }\n                UIFactory.SetTextRaw(bodyTxt,n==0",
                    "                }\n                UIFactory.SetTextRaw(bodyTxt,n==0"),
     ["G16-lint"]),
    ("M67-bracket-reshows-removed",   # all four of the method's re-shows of the pool
     lambda t: (lambda c: (c.count("tBracketRowPool[brkIdx].SetActive(true);") == 3 or None) and
                _sub(dict(t, **{N: c.replace("tBracketRowPool[brkIdx].SetActive(true);", ";")}), N,
                     "row.SetActive(true);\n                        _tBracketRowPurposes.Add(",
                     "_tBracketRowPurposes.Add("))(t[N]),
     ["G16-lint"]),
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
    for (n_, line, mname, ok, ctrl) in res["rewired"]:
        if ok:
            for t in tree.by_name.get(mname, ()):
                # CLIENT-FOLD-4-FIX2: a re-registration whose control the
                # method hands to a method that binds it (WireButton binds
                # its button by its operation) or that the page build covers
                # is not covered by the method's own Bind: removing that Bind
                # leaves the control bound, so it is no bound writer here
                # (WireButton's own binding is held red by M70)
                if t[0] == n_ and not _binds_with(tree, t, ctrl) and not _page_root(tree, t):
                    keys.add((n_, t[6]))
    out = []
    for (wn, h) in sorted(keys):
        if wn == DRV:
            continue
        t = [x for x in tree.ranges.get(wn, ()) if x[6] == h]
        if t and _bind_calls(tree, t[0]):
            binds = re.findall(r"\bPoolBinding\s*\.\s*Bind\s*\([^;]*\);", TEXTS[wn][t[0][4]:t[0][5]])
            if binds and all(x in _PAINTED_ROOT_BINDS for x in binds):
                continue
            out.append((wn, t[0]))
    return out


# SETTINGS-R7 H1: a writer whose only PoolBinding.Bind binds a painted-operand
# root (the leaderboard pager bar: BuildLeaderboardTab also builds the lbRows
# pool, whose census binding is CreateLBRow's) has no census binding to drop;
# that Bind's red control is H1_PAINTED_NEGATIVES p2-pager-unbound.
_PAINTED_ROOT_BINDS = {'PoolBinding.Bind(lbPg,"lbpager");'}


def _bind_mutants():
    """One mutant per bound writer (SETTINGS-R3 M3, derived): every
    PoolBinding.Bind call in that writer's body removed, exactly G13-bind
    red. The census lint finds each bound writer needs its binds; it does not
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
        exp = ["G18-target"] if (wn, t[1]) in _BIND_TARGET_ONLY else exp
        exp = sorted(exp + [_BIND_ALSO_LINT[(wn, t[1])]]) if (wn, t[1]) in _BIND_ALSO_LINT else exp
        out.append(("B%02d-unbound-writer-%s-%s" % (len(out) + 1, wn, t[1]), mut, exp))
    return tuple(out)


_BIND_ALSO_TARGET = {("NativeUI.cs", "RefreshTournaments")}   # binds tForfeitBtn by tForfeitPaintedKey
# SHOP-REDESIGN-1: the card's paint has one caller, the refresh, and that refresh also releases cards
# (ReleaseShopCard binds the row it releases), so the path counts as bound and G13-bind stays silent. With the
# paint's own Bind gone, G18-target refuses its writes. Shop fix 9: the second fit paints one text of a card
# again and writes no field of it, so it is no second way to the paint.
_BIND_TARGET_ONLY = {("NativeUI.cs", "ApplyShopRow")}
# SETTINGS-R6 item 3: a writer whose Bind is part of a pinned known shape
_BIND_ALSO_LINT = {("PlayerCardsUI.cs", "FillTile"): "G18-lint",          # the Dupes binding carries the ids
                   ("NativeUI.cs", "RefreshCardStats"): "G16-lint"}       # the card row's bind ends its re-show pin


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
        if m is None and cls == "V":
            # CLIENT-FOLD-4-FIX1: a site of a helper's delegate parameter
            # (_param_delegate_targets): the lambda that names the method
            # returns a raw lambda instead
            lm = re.compile(r"(?<![\w.])\w+\s*=>").search(src, a, e)
            assert lm, (name, line)
            j, depth = lm.end(), 0
            while depth or src[j] not in ",)":
                depth += {"(": 1, "[": 1, "{": 1, ")": -1, "]": -1, "}": -1}.get(src[j], 0)
                j += 1
            raw = " (UnityEngine.Events.UnityAction)(() => {})"
            out.append(("A%02d-raw-listener-%s-%d" % (len(out) + 1, name, line),
                        (lambda nm, s0, s1: lambda t: dict(t, **{nm: t[nm][:s0] + raw + t[nm][s1:]}))(name, lm.end(), j),
                        ["G10-census"]))
            continue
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
    # 8 at the client fold 2 tip: + the avatar preset menu row's OnClick (ask item 5, AvatarPresetPicker.cs).
    # UI pass 1 turn 2: the picker is gone; its place in the 8 is the preset grid's choice rows' OnClick
    # (AvatarGridControls.cs), so the count stays 8.
    assert len(regs) == 8 and res["sites"] == res["tokens"]
    assert kinds["R"] == 0 and kinds["B"] > 0
    binds = sum(len(re.findall(r"\bPoolBinding\s*\.\s*Bind\s*\(", c))
                for n, c in tree.code.items() if n != "NativeUI.SettingsDrive.cs")
    assert binds == BIND_SITES, binds


BIND_SITES = 49   # CLIENT-FOLD-6: + BINDER-UI-1's trade row (its two buttons each bound by the trade id where the row's one binding stood: 47 at the fold's merges) and the side pager's two (SidePage, SidePageReset). ADMIN-UI-1: + the mute row of the Chat page and the alert row of the Server page (44 before). Client fold 2: - the two custom-album bindings (a custom album's header and track rows in the Music tab), with the albums main withdrew (46 at the settings lane's tip). SETTINGS-R7 H1: + MkBoundGroup (the stepper and lobby-pref groups) and the leaderboard pager bar. SETTINGS-R6 H4: + the Dupes button's own binding (DupesKey). The production Bind call sites at W41e: + WireButton, the card tier fill and cycle; - the admin flag and ban rows (their buttons bound by WireButton); the shop row bound once, with its painted state (42 at W41d, 37 at f7fd9394)


def test_census_follows_the_menu_clone_helpers_click_to_each_site_and_refuses_one_it_cannot_name():
    """CLIENT-FOLD-4-FIX1: MenuRowClone.Make registers the click its caller's
    lambda hands it; the census resolves that registration at each of the
    three sites to the method the lambda names, and a site whose lambda
    returns a raw lambda (no method of its file) is rejected (G10-census)."""
    regs = registrations(tree_of(TEXTS))[0]
    got = {(r[0], r[2], r[3]) for r in regs}
    want = {("Plugin.cs", "V", "OnButtonClick"), ("AvatarGridControls.cs", "V", "OnClick"),
            ("EscLeaveRow.cs", "V", "OnRowClicked")}
    assert want <= got, sorted(got)
    old = "go => go.AddComponent<CompetitiveMenuButton>().OnButtonClick"
    assert TEXTS["Plugin.cs"].count(old) == 1
    mt = dict(TEXTS)
    mt["Plugin.cs"] = TEXTS["Plugin.cs"].replace(old, "go => () => { }")
    assert "G10-census" in codes(check(mt))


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
             'row.catalogReady);')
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


# SETTINGS-R5 H1's counterexamples, re-dispositioned by SETTINGS-R6 item 3
# onto G18-lint (operation_pins): N-L1/N-L2 the two in-memory ladder
# replacements; M69-M74 a re-derived operation or a dropped part of a bound
# one. Each is a known shape the lint pins; the runtime digest and the
# g21/g22 witnesses are the guarantee.
TL = "TitleLaddersUI.cs"
R5_OPERATION_NEGATIVES = (
    ("N-L1-ladder-refusal-compares-the-key-with-its-own-lookup",
     lambda t: _sub(t, TL, "            if (d.TargetSku != boundSku || d.Price != boundPrice)\n",
                    "            if (lineId != ln.line)\n"),
     ["G18-lint"]),
    ("N-L2-ladder-rung-selected-by-the-derived-sku",
     lambda t: _sub(t, TL, "ln.rungs[i].sku == boundSku) { r = ln.rungs[i]; break; }",
                    "ln.rungs[i].sku == d.TargetSku) { r = ln.rungs[i]; break; }"),
     ["G18-lint"]),
    ("M69-dupes-queue-re-derived-from-the-collection",
     lambda t: _sub(t, PC, "            discardQueue.AddRange(DiscardQueueFor(p.print_id, t.dupeIds, dupes));\n",
                    "            if (!dupes) discardQueue.Add(p.print_id);\n            else\n            {\n"
                    "                string key = FaceKey(p);\n                var col = ApiClient.CachedPcCollection;\n"
                    "                if (col != null)\n                    foreach (var o in col.prints)\n"
                    "                        if (o.print_id != p.print_id && FaceKey(o) == key) discardQueue.Add(o.print_id);\n"
                    "            }\n"),
     ["G18-lint"]),
    # M70 is also G13-bind: the admin flag and ban rows no longer bind
    # themselves, so without WireButton's binding their buttons are unbound.
    ("M70-wirebutton-replaces-the-callback-without-binding-its-operation",
     lambda t: _sub(t, N, "            try\n            {\n                PoolBinding.Bind(btn, op);\n", "            try\n            {\n"),
     ["G13-bind", "G18-lint"]),
    ("M71-admin-win-t1-op-without-its-action",
     lambda t: _sub(t, N, 'AdminOpKey(e.series_id, "complete", 1), () => ConfirmResolveTeam(e, "complete", 1));',
                    'AdminOpKey(e.series_id, "", 0), () => ConfirmResolveTeam(e, "complete", 1));'),
     ["G18-lint"]),
    ("M72-dupes-binding-without-its-ids",
     lambda t: _sub(t, PC, "PoolBinding.Bind(t.btnDupes, DupesKey(p != null ? p.print_id : null, t.dupes, t.dupeIds));",
                    "PoolBinding.Bind(t.btnDupes, DupesKey(p != null ? p.print_id : null, t.dupes, null));"),
     ["G18-lint", "G18-target"]),
    ("M73-set-active-re-derives-equip-from-the-stats",
     lambda t: _sub(t, N, "                        long apiItemId = painted ? 0L : r.itemId;\n",
                    "                        long apiItemId = ShopItemActive(ApiClient.CachedPlayerStats, r.kind, r.sku, r.itemName) ? 0L : r.itemId;\n"),
     ["G18-lint"]),
    ("M74-card-tier-cycles-from-the-current-map",
     lambda t: _sub(t, N, "            if (current != boundTier) return;\n", ""),
     ["G18-lint"]),
)


# SETTINGS-R5 H3's negatives, re-dispositioned by SETTINGS-R6 item 3 onto
# G16-lint (the pinned re-show texts; drive sf5-sf7 and sf10 witness them): FillRow's sole re-show as an uninvoked block lambda
# (both history lists stay hidden), the leaderboard's in an uninvoked
# expression lambda and in an uninvoked block lambda (N-S2b), and the bracket's two reachable placeholder re-shows
# removed (only the `if (false)` legacy ones left: nothing shows the
# placeholders in any state, so the exclusion that retires the hide's arm
# is gone and the gate is red).
R5_SAMEFRAME_NEGATIVES = (
    ("N-S1-fillrow-reshow-in-an-uninvoked-lambda",
     lambda t: _sub(t, N, "oppBuildBody);row.root.SetActive(true);}",
                    "oppBuildBody);System.Action neverCalled = () => { row.root.SetActive(true); };}"),
     ["G16-lint"]),
    ("N-S2-leaderboard-reshow-in-an-uninvoked-expression-lambda",
     lambda t: _sub(t, N, "row.root.SetActive(true);}if(FitBoard(lbFit",
                    "System.Action neverCalled = () => row.root.SetActive(true);}"
                    "if(FitBoard(lbFit"),
     ["G16-lint"]),
    # CLIENT-FOLD-6 (WORD-5): the same re-show inside an uninvoked BLOCK lambda
    ("N-S2b-leaderboard-reshow-in-an-uninvoked-block-lambda",
     lambda t: _sub(t, N, "row.root.SetActive(true);}if(FitBoard(lbFit",
                    "System.Action neverCalled = () => { row.root.SetActive(true); };}"
                    "if(FitBoard(lbFit"),
     ["G16-lint"]),
    ("N-S3-bracket-reachable-reshows-removed",
     lambda t: (lambda c: (c.count("tBracketRowPool[brkIdx].SetActive(true);") == 3 or None) and
                dict(t, **{N: c.replace("tBracketRowPool[brkIdx].SetActive(true);", ";", 2)}))(t[N]),
     ["G16-lint"]),
)

# SETTINGS-R6 item 3: the ten families, each with its in-game witness and the
# pool that witness presses: (method, hidden list) -> (drive id, pool).
SAME_FRAME_FAMILIES = {
    "FFA betting": (("RenderFfaBettingSection", "ffaBetLobbyRows"), "sf1", "ffaBetLobbyRows"),
    "FFA browser": (("RenderFfaLobbySection", "ffaBrowserRows"), "sf2", "ffaBrowserRows"),
    "hosted browser": (("RenderHostLobbySection", "rows"), "sf3", "ovtLobbyBrowserRows"),
    "live betting": (("RefreshLiveSeries", "liveBetRowPool"), "sf4", "liveBetRowPool"),
    "ranked history": (("RefreshHistory", "rankedRows"), "sf5", "rankedRows"),
    "casual history": (("RefreshHistory", "casualRows"), "sf6", "casualRows"),
    "leaderboard": (("RefreshLeaderboard", "lbRows"), "sf7", "lbRows"),
    "card statistics": (("RefreshCardStats", "cardRows"), "sf8", "cardRows"),
    "tournament betting": (("RefreshTournamentBets", "tTournBetRowPool"), "sf9", "tTournBetRowPool"),
    "bracket placeholders": (("RefreshTournaments", "tBracketRowPool"), "sf10", "tBracketRowPool"),
}


def test_same_frame_families_each_have_their_witness():
    """SETTINGS-R6 item 3: G16-lint is clean, and each family names an in-game
    witness that "5:drive" runs (a dispatch arm and an entry of
    SettingsDriveScenarios) and that presses a row of the family's pool and
    runs the family's refresh while held (DrvSameFrame). W41g: a seat with no
    row of the family builds its own through the family's fixture (a DrvFx
    whose install is a DrvFx* method of the drive, writing the store the
    family's response handler writes), and the store is put back in a finally
    (DrvFxPutBack); a family whose fixture shows no row still fails by name.
    W41h: every store write in an install is followed at once by the record of
    its put-back (rec.Wrote) and the install names its live probe (rec.live);
    DrvFxInstall puts the record back in its own finally; a pass needs the
    fixture still live at the release (else "fixture replaced", one retry); the
    controls sfx1 (a throwing install) and sfx2 (a replaced fixture) run in
    "5:drive". W41i: every store put-back restores the exact reference the
    install found (`var wasX = <store>;`), a fixture replaced before the scan
    retries like one replaced before the release, sfx1 takes its as-found
    reference inside the install and compares it in the verdict sink, and the
    FFA browser fixture has a row shape that renders Join and Bet."""
    tree = tree_of(TEXTS)
    hides, problems = same_frame_lint(tree)
    assert problems == []
    assert len(set((h[3], h[2]) for h in hides)) == len(SAME_FRAME_FAMILIES)
    drv = TEXTS[DRV]
    arms, _acc = drive_registry(mask(drv)[1])
    scen = re.search(r"SettingsDriveScenarios\s*=\s*\{([^}]*)\}", drv).group(1)
    mdrv = mask(drv)
    for fam, ((_meth, _coll), sf, pool) in sorted(SAME_FRAME_FAMILIES.items()):
        assert sf in arms and '"%s"' % sf in scen, (fam, sf)
        rx = r'IEnumerator Drive%s\(\) \{ return DrvSameFrame\("%s", "[^"]*\(%s\)", \d+, \(\) => DrvRoots\(%s,' \
             % (sf.capitalize(), sf, pool, pool)
        assert re.search(rx, drv), (fam, sf, pool)
        ab = span_at(mdrv[0], r"private static IEnumerator Drive%s\(\)" % sf.capitalize())
        body = mdrv[1][ab[0]:ab[1]] if ab else ""
        fx = re.search(r'new DrvFx \{ via = "[^"]+", clear = "[^"]+", install = (?:rec => )?(DrvFx\w+)', body)
        assert fx, (fam, sf, "no fixture")
        ab = span_at(mdrv[0], r"private static void %s\(DrvFxRec rec" % fx.group(1))
        assert ab, (fam, sf, fx.group(1))
        ins = [l.strip() for l in mdrv[1][ab[0]:ab[1]].split("\n") if l.strip()]
        assert any(l.startswith("rec.live = () => ReferenceEquals(") for l in ins), (fam, sf, "no live probe")
        writes = 0
        for i, l in enumerate(ins):
            if re.match(r"(DrvApiSet\(|ApiClient\.\w+ = |cli\.CachedLobbies = |histSearch = |cardStatsSearch = |rankedPage = |ShowTournamentBetsPopup\(\)|thr\.SetValue\()", l):
                writes += 1
                assert i + 1 < len(ins) and ins[i + 1].startswith("rec.Wrote("), (fam, sf, "write not recorded at once", l)
            if l.startswith("rec.Wrote(() => { if (ReferenceEquals("):
                m = re.match(r'rec\.Wrote\(\(\) => \{ if \(ReferenceEquals\(([\w.]+), (\w+)\)\) (?:\1 = (\w+)|DrvApiSet\("(\w+)", (\w+)\)); \}\);$', l)
                v = m and (m.group(3) or m.group(5))
                ok = bool(v) and v.startswith("was") and ("var %s = %s;" % (v, m.group(1))) in "\n".join(ins) \
                    and (m.group(4) is None or m.group(1) == "ApiClient." + m.group(4))
                assert ok, (fam, sf, "put-back does not restore the as-found reference", l)
        assert writes >= 1, (fam, sf, "no store write")
    assert '"sfx1", "sfx2"' in scen and "sfx1" in arms and "sfx2" in arms
    ab = span_at(mdrv[0], r"private static IEnumerator DrvSameFrame\(")
    dsf = mdrv[1][ab[0]:ab[1]] if ab else ""
    assert "finally { if (rec != null) DrvFxPutBack(tag, rec, refresh); }" in dsf
    assert "replaced = rec != null && !rec.live();" in dsf
    assert 'if (replaced) line = tag + ": fixture replaced before the release (" + got + ")";' in dsf
    assert "if (replaced && attempt == 0)" in dsf
    assert "if (!rec.live()) { replacedAtScan = true; break; }" in dsf
    assert 'say(tag + ": fixture replaced before the scan", false);' in dsf
    assert 'say(tag + ": no visible row with a control on this seat; " + blockedWhy, false);' in dsf
    ab = span_at(mdrv[0], r"private static IEnumerator DriveSfx1\(\)")
    dx1 = mdrv[1][ab[0]:ab[1]] if ab else ""
    assert "install = rec => { asFound = ApiClient.CachedFfaBettable; DrvFxFfaBets(rec);" in dx1, "sfx1 takes its as-found reference outside the install"
    assert "storeAsFound = ReferenceEquals(now, asFound);" in dx1.split("yield return DrvSameFrame(", 1)[-1].split("string line", 1)[0], \
        "sfx1 compares outside the verdict sink"
    ab = span_at(mdrv[0], r"private static void DrvFxFfaLobbies\(DrvFxRec rec")
    dfl = re.sub(r"\s+", " ", mdrv[1][ab[0]:ab[1]] if ab else "")
    assert "player_count = 1, max_players = 8, bets_open = true," in dfl \
        and "bet_targets = new List<ApiClient.LobbyBetTarget> { new ApiClient.LobbyBetTarget { id = DrvFxSteamA," in dfl, "the FFA browser fixture renders no control"
    assert 'say(tag + ": fixture install failed (" + rec.err + "); its stores were put back", false);' in dsf
    assert 'DrvNote(sfn + " fixture: " + shown + " rows via " + fx.via + ", cleared via " + fx.clear' in dsf
    assert 'DrvNote(sfn + " real row used");' in dsf
    ab = span_at(mdrv[0], r"private static DrvFxRec DrvFxInstall\(")
    dfi = mdrv[1][ab[0]:ab[1]] if ab else ""
    assert "finally { if (!done) DrvFxPutBack(tag, rec, refresh); }" in dfi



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
    # SETTINGS-R7 H2: re-aimed from Dupes (now marked by design, its datum in
    # its own binding) to Discard, whose label shows the armed state
    ("M79-a-datum-renderer-marked-volatile",
     lambda t: _sub(t, PC, "t.btnDiscardTxt = UIFactory.GetButtonText(t.btnDiscard);",
                    "t.btnDiscardTxt = UIFactory.GetButtonText(t.btnDiscard); RowDigest.Volatile(t.btnDiscard);"),
     ["G21-volatile"]),
    ("M79b-a-datum-renderer-tint-marked",
     lambda t: _sub(t, PC, "t.btnDiscardTxt = UIFactory.GetButtonText(t.btnDiscard);",
                    "t.btnDiscardTxt = UIFactory.GetButtonText(t.btnDiscard); RowDigest.VolatileTint(t.btnDiscard);"),
     ["G21-volatile"]),
)


# SETTINGS-R6 H3's two shapes at FillRow's re-show (both were green on the
# R5 proof): an unreachable re-show and a false activation argument. G16-lint
# pins the re-show text; drive sf5/sf6 witness it in game.
R6_H3_NEGATIVES = (
    ("R6-H3a-fillrow-reshow-after-a-return",
     lambda t: _sub(t, N, "oppBuildBody);row.root.SetActive(true);}", "oppBuildBody);return; row.root.SetActive(true);}"),
     ["G16-lint"]),
    ("R6-H3b-fillrow-reshow-with-a-false-argument",
     lambda t: _sub(t, N, "oppBuildBody);row.root.SetActive(true);}", "oppBuildBody);row.root.SetActive(!true);}"),
     ["G16-lint"]),
    ("R6-L2-putback-noted-not-asserted",
     lambda t: _sub(t, DRV, "if (back) DrvOk(line); else DrvBad(line);", "DrvNote(line);"),
     ["G22-putback"]),
    ("R6-sf-drive-swap-not-restored",
     lambda t: _sub(t, DRV, "finally { if (ch != null) ch.onClick = saved; }", "if (ch != null) { }"),
     ["G13-drive"]),
    ("K8-real-control-swap-not-restored",
     lambda t: _sub(t, DRV, "finally { if (ch != null) ch.onClick = real; }", "if (ch != null) { }"),
     ["G13-drive"]),
)


# CLIENT-FOLD-6 FIX 1F: the teardown form's negatives. Each leaves the
# emptying write where it stands and takes away one leg of the form: the
# teardown call (A), its order after the write (B), or the destroy of every
# page root (C, a loop that skips the first page). Each must be red by
# G13-bind alone, at that write (test_fix1f_each_teardown_negative_is_red_at_the_write).
AD = "NativeUI.Admin.cs"
_F1F_DROP = ("            adminQuarantineRowBindings.Clear();\n            playerReportOpen = 0;\n"
             "            ClearAdminPages();\n            dirty = true;\n")
_F1F_LOOP = ("            for (int p = 0; p < adminPages.Length; p++)\n            {\n"
             "                if (adminPages[p] != null) UnityEngine.Object.Destroy(adminPages[p]);")
FIX1F_TEARDOWN_NEGATIVES = (
    ("F1F-A-no-teardown-call",
     lambda t: _sub(t, AD, _F1F_DROP, _F1F_DROP.replace("            ClearAdminPages();\n", "")),
     ["G13-bind"]),
    ("F1F-B-teardown-before-the-write",
     lambda t: _sub(t, AD, _F1F_DROP, "            ClearAdminPages();\n" + _F1F_DROP.replace("            ClearAdminPages();\n", "")),
     ["G13-bind"]),
    ("F1F-C-teardown-leaves-a-page-root",
     lambda t: _sub(t, AD, _F1F_LOOP, _F1F_LOOP.replace("int p = 0;", "int p = 1;")),
     ["G13-bind"]),
)


def test_fix1f_each_teardown_negative_is_red_at_the_write():
    """Each negative's G13-bind names the emptying write's own line, and
    nothing else is rejected; on the tree that write is covered."""
    write = "            adminQuarantineRowBindings.Clear();\n"
    for cid, mutate, _exp in FIX1F_TEARDOWN_NEGATIVES:
        t = mutate(TEXTS)
        assert t[AD].count(write) == 1, cid
        line = t[AD][:t[AD].index(write)].count("\n") + 1
        rej = pooled(tree_of(t))["rej"]
        assert rej and all(c == "G13-bind" and ("written at %s:%d " % (AD, line)) in msg for c, msg in rej), (cid, rej)
    assert not [r for r in pooled(tree_of(TEXTS))["rej"]]


ALL_MUTANTS = R6_H3_NEGATIVES + R6_DIGEST_MUTANTS + MUTANTS + R3_MUTANTS + R4_MUTANTS + R5_CENSUS_NEGATIVES + R5_OPERATION_NEGATIVES + R5_SAMEFRAME_NEGATIVES \
    + BIND_MUTANTS + ARG_MUTANTS + FIX1F_TEARDOWN_NEGATIVES


@pytest.mark.parametrize("case", ALL_MUTANTS, ids=[m[0] for m in ALL_MUTANTS])
def test_ask10_each_mutation_gives_its_exact_diagnostic_set(case):
    cid, mutate, expected = case
    mutated = mutate(TEXTS)
    assert mutated != TEXTS, cid
    assert codes(check(mutated)) == sorted(expected), (cid, check(mutated))

# SETTINGS-R6 item 2: the rule's negatives, each red by G19-rule alone and by
# name (the refusal names the identifier in the third field). A negative that
# stops naming its identifier, or that leaves the rule silent, fails.
MU = "MailUI.cs"
G19_NEGATIVES = (
    ("n1-ternary-captured-list",
     lambda t: _subs(t, [
         (MU, "                bool unread = view == View.Inbox && s.IsUnread;\n",
          "                List<string> n1ids = s.IsUnread ? new List<string>() : null;\n"
          "                bool unread = view == View.Inbox && s.IsUnread;\n"),
         (MU, "() => OpenMessage(s, rowSent)", "() => OpenMessage(s, rowSent && n1ids.Count > 0)")]),
     "n1ids (captured List<string>)"),
    ("n2-lazy-enumerable-capture",
     lambda t: _subs(t, [
         (MU, "                bool unread = view == View.Inbox && s.IsUnread;\n",
          "                IEnumerable<string> n2lz = items.Select(x => x.id);\n"
          "                bool unread = view == View.Inbox && s.IsUnread;\n"),
         (MU, "() => OpenMessage(s, rowSent)", "() => OpenMessage(s, rowSent && n2lz.Contains(s.id))")]),
     "n2lz (captured IEnumerable<string>)"),
    ("n3-continuation-reads-the-row",
     lambda t: _sub(t, N, "                            ApiClient.ArtistSetName(MatchTracker.LocalSteamId, rSku, v,",
                    "                            ApiClient.ArtistSetName(MatchTracker.LocalSteamId, r.sku, v,"),
     "r.sku (outer ArtistRow)"),
    ("n4-release-reads-the-store",
     lambda t: _sub(t, N, "MusicEngine.PlayTrack(t.albumSku, t.trackIdx);", "MusicEngine.PlayTrack(t.albumSku, MusicRatings.GetOwn(t.albumSku, t.trackIdx));"),
     "MusicRatings.GetOwn()"),
    ("n5-var-capture",
     lambda t: _sub(t, MU, "MailClient.Summary s = items[i];", "var s = items[i];"),
     "s (a var capture"),
    ("n6-reassigned-capture",
     lambda t: _sub(t, MU, "                UIFactory.SetFlexW(row, 1);\n                var txt = UIFactory.GetButtonText(row);",
                    "                UIFactory.SetFlexW(row, 1); s = items[0];\n                var txt = UIFactory.GetButtonText(row);"),
     "s (a capture assigned again)"),
    ("n7-unresolvable-callback",
     lambda t: _sub(t, N, '"Clear",11f,C_LABEL,new Color(0.25f,0.3f,0.4f,0.9f),()=>{lbSearch="";dirty=true;}',
                    '"Clear",11f,C_LABEL,new Color(0.25f,0.3f,0.4f,0.9f),lbClearCbs[0]'),
     "a callback the census cannot resolve: lbClearCbs[0]"),
    ("n8-operation-in-value-position",
     lambda t: _sub(t, N, "()=>{ApiClient.OvtLobbyCreate(ovtSidePainted,ovtExtraPainted);dirty=true;}",
                    "()=>{var z=ApiClient.OvtLobbyCreate(ovtSidePainted,ovtExtraPainted);dirty=true;}"),
     "ApiClient.OvtLobbyCreate()"),
    ("n9-row-property-read",
     lambda t: _subs(t, [
         (N, "            public string albumSku; public int trackIdx; public bool menuOnly;", "            public int OwnShown { get { return trackIdx; } }\n            public string albumSku; public int trackIdx; public bool menuOnly;"),
         (N, "MusicEngine.PlayTrack(t.albumSku, t.trackIdx);", "MusicEngine.PlayTrack(t.albumSku, t.OwnShown);")]),
     "t.OwnShown (a row member that is not a field)"),
    ("n10-painted-static-written-in-an-iterator",
     lambda t: _sub(t, N, "        private static System.Collections.IEnumerator ScrollLbToSelectedCo(string sid)\n        {\n",
                    "        private static System.Collections.IEnumerator ScrollLbToSelectedCo(string sid)\n        {\n"
                    "            lbPagePainted = 0;\n"),
     "lbPagePainted (an own-class static written in an iterator)"),
    ("n6b-null-declared-capture-assigned-twice",
     lambda t: _sub(t, S, "            rec = new SettingsRowRec\n            {\n                Key = key, Kind = SettingsKind.Destructive,",
                    "            if (cell == null) rec = null;\n            rec = new SettingsRowRec\n            {\n                Key = key, Kind = SettingsKind.Destructive,"),
     "rec (a capture assigned again)"),
    ("n6c-null-declared-capture-assigned-in-a-branch",
     lambda t: _sub(t, S, "            rec = new SettingsRowRec\n            {\n                Key = key, Kind = SettingsKind.Destructive,",
                    "            if (cell != null) rec = new SettingsRowRec\n            {\n                Key = key, Kind = SettingsKind.Destructive,"),
     "rec (a capture assigned again)"),
    # SETTINGS-R7 H3 (a): a guard whose body holds an operation is not
    # notice-only; its fetched condition is refused.
    ("n11-operation-bearing-guard",
     lambda t: _sub(t, N, "                        MusicEngine.PlayTrack(t.albumSku, t.trackIdx);\n",
                    "                        if (MusicRatings.GetOwn(t.albumSku, t.trackIdx) == 0) { MusicRatings.Rate(t.albumSku, t.trackIdx, 0); return; }\n"
                    "                        MusicEngine.PlayTrack(t.albumSku, t.trackIdx);\n"),
     "MusicRatings.GetOwn()"),
    # SETTINGS-R7 H3 (b): a row property reached through a callback-local alias.
    ("n12-row-property-through-a-local-alias",
     lambda t: _subs(t, [
         (N, "            public string albumSku; public int trackIdx; public bool menuOnly;", "            public int OwnFetched { get { return MusicRatings.GetOwn(albumSku, trackIdx); } }\n            public string albumSku; public int trackIdx; public bool menuOnly;"),
         (N, "                        MusicEngine.PlayTrack(t.albumSku, t.trackIdx);\n",
          "                        var localRow = t;\n"
          "                        MusicEngine.PlayTrack(t.albumSku, localRow.OwnFetched);\n")]),
     "t.OwnFetched (a row member that is not a field)"),
    # SETTINGS-R7 H4 (b): a response-derived Plugin getter is no longer admitted
    # by a whole-class K-LOCAL entry.
    ("n13-plugin-pending-getter",
     lambda t: _sub(t, N, "                        MusicEngine.PlayTrack(t.albumSku, t.trackIdx);\n",
                    "                        MusicEngine.PlayTrack(t.albumSku, Plugin.PendingFfaSlot);\n"),
     "Plugin.PendingFfaSlot"),
    # BAN-CLIENT-1 turn 3 (the Bans page): the two forms its release callbacks
    # left, each back once: the picker's search passed as a method, and a ban
    # row's window opened through the `var` local the rule cannot type.
    ("n14-ban-picker-search-method-group",
     lambda t: _sub(t, N, "multiSelect: false, searchBans: true);", "multiSelect: false, searchText: BanPickerSearch);"),
     "BanPickerSearch (a method passed as a delegate)"),
    ("n15-ban-row-var-capture",
     lambda t: _sub(t, N, "() => BanAdminUI.OpenDetails(e.rec)", "() => BanAdminUI.OpenDetails(b)"),
     "b (a var capture the rule cannot type)"),
    # CLIENT-FOLD-6 FIX 1C (G19 ruling 3): the busy flag the cosmetic load's answer writes, read outside the
    # notice-and-return guard as an operand that chooses what the picker is built from, is still refused. (Written as
    # a comparison: `flag ? null : x` is read by _g19_roots5 as a nullable declaration's type and skipped.)
    ("n16-response-written-flag-chooses-the-picker",
     lambda t: _sub(t, N, "var all = ApiClient.CachedMySubmissions;",
                    "var all = cosmeticPlacementLoading == false ? ApiClient.CachedMySubmissions : null;"),
     "cosmeticPlacementLoading (an own-class static written in a response)"),
    # CLIENT-FOLD-6 FIX 1C (G19 ruling 3): the admin toast is admitted in statement position only; its value used is
    # still refused.
    ("n17-admin-notice-value-used",
     lambda t: _sub(t, N, 'CompetitiveUI.ShowAdminNotification(I18n.Tr("Record removed."), Color.green, 4f);',
                    'bool n17 = CompetitiveUI.ShowAdminNotification(I18n.Tr("Record removed."), Color.green, 4f);'),
     "CompetitiveUI.ShowAdminNotification() in a continuation (value position)"),
)

# SETTINGS-R7 H3: positive controls - the legitimate notice-only guard (a
# notice, the repaint flag, a return) still exempts its fetched condition,
# and an alias of a row FIELD is still admitted.
G19_POSITIVES = (
    ("p1-notice-only-guard",
     lambda t: _sub(t, N, "                        MusicEngine.PlayTrack(t.albumSku, t.trackIdx);\n",
                    "                        if (MusicRatings.GetOwn(t.albumSku, t.trackIdx) < 0) { CompetitiveUI.ShowNotification(I18n.Tr(\"x\"), C_WARN, 3f); dirty = true; return; }\n"
                    "                        MusicEngine.PlayTrack(t.albumSku, t.trackIdx);\n")),
    ("p2-alias-of-a-field",
     lambda t: _sub(t, N, "                        MusicEngine.PlayTrack(t.albumSku, t.trackIdx);\n",
                    "                        var localRow = t;\n"
                    "                        MusicEngine.PlayTrack(t.albumSku, localRow.trackIdx);\n")),
)


# SETTINGS-R7 H1: painted-operand admission holds on this tree, and each red
# control (a renderer moved outside, a binding dropped, an identity copy
# dropped, a new unlisted painted read) is named.
def test_h1_painted_operands_hold():
    probs = painted_problems(tree_of(TEXTS))
    assert probs == [], probs
    # 20 on the settings lane's tree; 19 at the client fold (2026-11-18): the
    # one read gone is CreateMusicTrackRow's ownPainted, with the star rating
    # main removed. Every other read the lane counted is still found.
    assert len(painted_reads(tree_of(TEXTS))) >= 19


H1_PAINTED_NEGATIVES = (
    ("p1-stepper-value-outside-the-group",
     lambda t: _sub(t, N, 'var valTxt=UIFactory.CreateText("V_"+field,stepGrp.transform,',
                    'var valTxt=UIFactory.CreateText("V_"+field,ffaSettingsRow.transform,'),
     "NativeUI.cs BuildFfaTab: the renderer valTxt of FfaCfgShown is outside the bound root of minus"),
    ("p2-pager-unbound",
     lambda t: _sub(t, N, 'PoolBinding.Bind(lbPg,"lbpager");', ''),
     "NativeUI.cs BuildLeaderboardTab: the renderer txtLBPage of lbPagePainted is outside the bound root of lbPrev"),
    ("p3-ovt-side-outside-the-group",
     lambda t: _sub(t, N, 'ovtSideBtn=UIFactory.CreateButton("O1HSide",o1hPrefs.transform,',
                    'ovtSideBtn=UIFactory.CreateButton("O1HSide",o1hCtl.transform,'),
     "NativeUI.cs BuildOneVTwoTab: the renderer ovtSideBtn of ovtSidePainted is outside the bound root of ovtLobbyCreateBtn"),
    ("p4-browser-row-identity-dropped",
     lambda t: _sub(t, N, '+"|p"+(team?row.prefTeamBound.ToString():row.prefSideBound+","+row.prefExtraBound)', ''),
     "NativeUI.cs JoinHostLobbyRow: no binding PoolBinding.Bind(row.root...) in RenderHostLobbySection carries prefTeamBound"),
    ("p5-unlisted-painted-read",
     lambda t: _sub(t, N, '()=>{lbPage=lbPagePainted+1;', '()=>{lbPage=lbPagePainted+1+(ovtSidePainted>9?1:0);'),
     "reads the painted ovtSidePainted with no PAINTED_OPERANDS row"),
)


@pytest.mark.parametrize("case", H1_PAINTED_NEGATIVES, ids=[c[0] for c in H1_PAINTED_NEGATIVES])
def test_h1_painted_negative_is_named(case):
    cid, mutate, want = case
    mutated = mutate(TEXTS)
    assert mutated != TEXTS, cid
    probs = painted_problems(tree_of(mutated))
    assert any(want in p for p in probs), (cid, probs)


# SETTINGS-R7 H5: the same-frame transitions. Each retirement branch has a
# transition scenario (want "hidden", its retire setup) and a runtime mutant
# (the branch's hide undone, red required); sf9 runs through the real deferral
# predicate with its input source held, and sf9m with it free.
SAME_FRAME_RETIRES = {
    "sf1": ("sf1r", "sf1m", "DrvRetireFfaBets", "RenderFfaBettingSection",
            "for(int i=0;i<ffaBetLobbyRows.Count;i++)ffaBetLobbyRows[i].root.SetActive(false);"),
    "sf2": ("sf2r", "sf2m", "DrvRetireFfaInLobby", "RenderFfaLobbySection",
            "for(int i=0;i<ffaBrowserRows.Count;i++)ffaBrowserRows[i].root.SetActive(false);"),
    "sf3": ("sf3r", "sf3m", "DrvRetireOvtSeated", "RenderHostLobbySection",
            "for(int i=0;i<rows.Count;i++)rows[i].root.SetActive(false);"),
    "sf10": ("sf10r", "sf10m", "DrvRetireBracket", "RefreshTournaments",
             "for (int i = 0; i < tBracketRowPool.Count; i++) tBracketRowPool[i].SetActive(false);"),
}
# Ruling ASK10-DRIVE-KINDS: the refusal kind each transition and its mutant
# name. A bound row hidden under the hold is refused by identity: the release
# checks identity first (NativeUI.cs GestureRelease) and the binding lookup
# does not search inactive objects. The bracket rows carry no binding and are
# refused by display. Each bound transition has a kind control (its row's
# bindings removed for the gesture), which must read DrvRedNoIdentity.
SAME_FRAME_KIND = {"sf1": "identity", "sf2": "identity", "sf3": "identity", "sf10": "display"}
SAME_FRAME_KIND_CONTROLS = {"sf1": "sf1i", "sf2": "sf2i", "sf3": "sf3i"}


def same_frame_retire_problems(texts):
    """Named problems of the H5 transitions on this tree: [] when every
    retirement branch's hide exists in its method, its transition asserts
    hidden through its retire setup, its mutant undoes the hide under the
    mutant verdict, sf9/sf9m drive the deferral source, and the verdict is one
    outcome per scenario."""
    out = []
    drv = texts[DRV]
    md = mask(drv)
    arms, _acc = drive_registry(md[1])
    scen = re.search(r"SettingsDriveScenarios\s*=\s*\{([^}]*)\}", drv).group(1)
    tree = tree_of(texts)

    def body(name):
        ab = span_at(md[0], r"private static IEnumerator Drive%s\(\)" % (name[0].upper() + name[1:]))
        return md[1][ab[0]:ab[1]] if ab else ""
    for sf, (r, m, setup, meth, hide) in sorted(SAME_FRAME_RETIRES.items()):
        ms = [t for t in tree.by_name.get(meth, ()) if t[0] == N]
        if len(ms) != 1 or hide not in tree.code[N][ms[0][4]:ms[0][5]]:
            out.append("%s: the hide %r is not in %s" % (sf, hide, meth))
        for x in (r, m):
            if x not in arms or '"%s"' % x not in scen:
                out.append("%s: %s is not a registered drive scenario" % (sf, x))
        br, bm = body(r), body(m)
        kind = SAME_FRAME_KIND[sf]
        kw = 'want: "hidden", ' + ("" if kind == "display" else 'refusal: "%s", ' % kind)
        if 'want: "hidden", ' not in br or 'retire: %s)' % setup not in br or "undoHide" in br or "unbind" in br:
            out.append("%s: %s does not assert hidden through %s" % (sf, r, setup))
        elif kw + 'retire: %s)' % setup not in br:
            out.append("%s: %s does not want refusal %s" % (sf, r, kind))
        if 'verdict: DrvMutantVerdict("%s"), ' % m.upper() + kw + 'retire: %s, undoHide: true)' % setup not in bm:
            out.append("%s: %s does not undo the hide under the mutant verdict" % (sf, m))
        ctl = SAME_FRAME_KIND_CONTROLS.get(sf)
        if ctl:
            if ctl not in arms or '"%s"' % ctl not in scen:
                out.append("%s: %s is not a registered drive scenario" % (sf, ctl))
            if 'verdict: DrvMutantVerdict("%s"), ' % ctl.upper() + kw + 'retire: %s, unbind: true)' % setup not in body(ctl):
                out.append("%s: %s does not remove the bindings under the mutant verdict" % (sf, ctl))
        ab = span_at(md[0], r"private static void %s\(DrvFxRec rec\)" % setup)
        sb = md[1][ab[0]:ab[1]] if ab else ""
        if "rec.retire = () =>" not in sb or not ("rec.Wrote(" in sb or "rec.unretire = () =>" in sb):
            out.append("%s: %s names no change with its put-back" % (sf, setup))
    b9, b9m = body("sf9"), body("sf9m")
    if "retire: DrvRetireTournBetsHeld, check: () => tournBetsFillPending ? null :" not in b9:
        out.append("sf9: the held press does not run through the deferral with its check")
    if 'verdict: DrvMutantVerdict("SF9M"), retire: DrvRetireTournBetsFree)' not in b9m:
        out.append("sf9m: the deferral-off mutant is missing")
    # W41k K7: each mutant passes only on its own stated red, read from the
    # release's measured line; the red texts are in that line's own format.
    for cn, val in (("DrvRedUndoneHide", "visible, 1 activation(s), refusal none"),
                    ("DrvRedNoDeferral", "visible, 0 activation(s), refusal display"),
                    ("DrvRedNoIdentity", "hidden, 0 activation(s), refusal display")):
        if 'private const string %s = "%s";' % (cn, val) not in md[1]:
            out.append("the stated red %s is not %r" % (cn, val))
    ab = span_at(md[0], r"private static System\.Action<string, bool> DrvMutantVerdict\(string sfn\)")
    mvb = md[1][ab[0]:ab[1]] if ab else ""
    if 'bool stated = red != null && measured && !good && l.Contains(": " + red + "; want ");' not in mvb \
            or "if (stated) DrvOk(" not in mvb or "DrvOk(" in mvb.replace("if (stated) DrvOk(", ""):
        out.append("DrvMutantVerdict: a mutant passes on any red, not only on its stated red")
    if 'string red = sfn == "SF9M" ? DrvRedNoDeferral\n                : (sfn == "SF1I" || sfn == "SF2I" || sfn == "SF3I") ? DrvRedNoIdentity\n' \
            '                : (sfn == "SF1M" || sfn == "SF2M" || sfn == "SF3M" || sfn == "SF10M") ? DrvRedUndoneHide : null;' \
            not in mvb.replace("\r\n", "\n"):
        out.append("DrvMutantVerdict: the stated reds are not mapped (sf9m DrvRedNoDeferral; sf1i, sf2i, sf3i DrvRedNoIdentity; "
                   "sf1m, sf2m, sf3m, sf10m DrvRedUndoneHide)")
    mapped = set(re.findall(r'sfn == "(SF\d+[MI])"', mvb))
    named = set(m.upper() for (_r, m, _s, _h, _hd) in SAME_FRAME_RETIRES.values()) | {"SF9M"} \
        | set(c.upper() for c in SAME_FRAME_KIND_CONTROLS.values())
    if mapped != named:
        out.append("DrvMutantVerdict: the stated-red map names %s, the mutants are %s" % (sorted(mapped), sorted(named)))
    ab = span_at(md[0], r"private static IEnumerator DrvSameFrame\(")
    if 'string got = (visNow ? "visible" : "hidden") + ", " + hits + " activation(s), refusal " + (whyNow ?? "none");' \
            not in (md[1][ab[0]:ab[1]] if ab else ""):
        out.append("DrvSameFrame: the measured line is not in the stated reds' format")
    ab = span_at(md[0], r"private static void DrvRetireTournBets\(DrvFxRec rec, bool held\)")
    sb = md[1][ab[0]:ab[1]] if ab else ""
    if "if (held) TournBetsMouseHeld = DrvHeldInput;" not in sb or "rec.unretire = () => TournBetsMouseHeld = PhysicalMouseHeld;" not in sb:
        out.append("sf9: the input source is not set held and put back")
    ab = span_at(md[0], r"private static IEnumerator DrvSameFrame\(")
    dsf = md[1][ab[0]:ab[1]] if ab else ""
    if 'good = want == "hidden" ? (!visNow && hits == 0 && whyNow == refusal) : (visNow && hits == 1 && whyNow == null);' not in dsf \
            or '"; want hidden + 0, refusal " + refusal' not in dsf \
            or md[1].replace("\r\n", "\n").count('System.Func<string> check = null,\n            string refusal = "display", bool unbind = false)') != 1:
        out.append("DrvSameFrame: the verdict is not one outcome per scenario")
    # ASK10-DRIVE-KINDS: the kind control removes the pressed row's bindings
    # only when asked, and puts each back in a finally around the gesture.
    for t in ("if (unbind)", "UnityEngine.Object.DestroyImmediate(ub);",
              "finally { foreach (var ux in unbound) if (ux.Key != null) PoolBinding.Bind(ux.Key, ux.Value); }"):
        if dsf.count(t) != 1:
            out.append("DrvSameFrame: the kind control does not remove the row's bindings and put each back in a finally")
            break
    if "if (pass == 0 && retire != null) continue;" not in dsf:
        out.append("DrvSameFrame: a transition may use a real row")
    return out


def deferral_source_problems(texts):
    """The unit control for sf9's seam: production's source is the physical
    mouse (the field's initializer), the deferral reads the source, and only
    the drive writes it (and resets it at its finish)."""
    out = []
    nat = mask(texts[N])[1]
    if "internal static System.Func<bool> TournBetsMouseHeld = PhysicalMouseHeld;" not in nat:
        out.append("the deferral source's default is not PhysicalMouseHeld")
    if "private static bool PhysicalMouseHeld() { return Input.GetMouseButton(0) || Input.GetMouseButtonUp(0); }" not in nat:
        out.append("PhysicalMouseHeld does not read the physical mouse")
    tree = tree_of(texts)
    ms = [t for t in tree.by_name.get("RefreshTournamentBets", ()) if t[0] == N]
    if len(ms) != 1 or not re.search(r"if \(TournBetsMouseHeld\(\)\)\s*\{\s*tournBetsFillPending = true;\s*return;", tree.code[N][ms[0][4]:ms[0][5]]):
        out.append("RefreshTournamentBets does not defer on the source")
    for name in sorted(texts):
        mc = mask(texts[name])[1]
        for mm in re.finditer(r"\bTournBetsMouseHeld\s*=(?!=)", mc):
            line = mc[mc.rfind("\n", 0, mm.start()) + 1:mc.find("\n", mm.start())]
            if name != DRV and "internal static System.Func<bool> TournBetsMouseHeld = PhysicalMouseHeld;" not in line:
                out.append("%s:%d writes TournBetsMouseHeld outside the settings drive" % (name, _line(texts[name], mm.start())))
    ab = span_at(mask(texts[DRV])[0], r"private static void SettingsDriveFinish\(\)")
    if not ab or "TournBetsMouseHeld = PhysicalMouseHeld;" not in mask(texts[DRV])[1][ab[0]:ab[1]]:
        out.append("SettingsDriveFinish does not reset the deferral source")
    return out


def test_h5_same_frame_transitions_hold():
    assert same_frame_retire_problems(TEXTS) == []


def test_h5_deferral_source_defaults_to_the_physical_mouse():
    assert deferral_source_problems(TEXTS) == []


H5_NEGATIVES = (
    ("q1-transition-asserts-either-outcome",
     lambda t: _sub(t, DRV, 'want: "hidden", refusal: "identity", retire: DrvRetireFfaBets); }', 'refusal: "identity", retire: DrvRetireFfaBets); }'),
     same_frame_retire_problems, "sf1: sf1r does not assert hidden through DrvRetireFfaBets"),
    # Ruling ASK10-DRIVE-KINDS: a bound transition wanting display again, a
    # kind control that keeps the bindings or that is read under another red,
    # a changed kind red, and bindings not put back are each refused by name.
    ("q12-bound-transition-wants-display-again",
     lambda t: _sub(t, DRV, 'want: "hidden", refusal: "identity", retire: DrvRetireOvtSeated); }', 'want: "hidden", retire: DrvRetireOvtSeated); }'),
     same_frame_retire_problems, "sf3: sf3r does not want refusal identity"),
    ("q13-kind-control-keeps-the-bindings",
     lambda t: _sub(t, DRV, 'verdict: DrvMutantVerdict("SF2I"), want: "hidden", refusal: "identity", retire: DrvRetireFfaInLobby, unbind: true); }',
                    'verdict: DrvMutantVerdict("SF2I"), want: "hidden", refusal: "identity", retire: DrvRetireFfaInLobby); }'),
     same_frame_retire_problems, "sf2: sf2i does not remove the bindings under the mutant verdict"),
    ("q14-kind-control-under-another-red",
     lambda t: _sub(t, DRV, '(sfn == "SF1I" || sfn == "SF2I" || sfn == "SF3I") ? DrvRedNoIdentity', '(sfn == "SF1I" || sfn == "SF2I" || sfn == "SF3I") ? DrvRedUndoneHide'),
     same_frame_retire_problems, "DrvMutantVerdict: the stated reds are not mapped"),
    ("q15-kind-red-changed",
     lambda t: _sub(t, DRV, 'private const string DrvRedNoIdentity = "hidden, 0 activation(s), refusal display";',
                    'private const string DrvRedNoIdentity = "hidden, 0 activation(s), refusal identity";'),
     same_frame_retire_problems, "the stated red DrvRedNoIdentity is not"),
    ("q16-bindings-not-put-back",
     lambda t: _sub(t, DRV, "finally { foreach (var ux in unbound) if (ux.Key != null) PoolBinding.Bind(ux.Key, ux.Value); }", "finally { }"),
     same_frame_retire_problems, "DrvSameFrame: the kind control does not remove the row's bindings and put each back in a finally"),
    ("q17-verdict-ignores-the-kind",
     lambda t: _sub(t, DRV, "whyNow == refusal) :", 'whyNow == "display") :'),
     same_frame_retire_problems, "DrvSameFrame: the verdict is not one outcome per scenario"),
    ("q2-mutant-keeps-the-hide",
     lambda t: _sub(t, DRV, 'verdict: DrvMutantVerdict("SF10M"), want: "hidden", retire: DrvRetireBracket, undoHide: true); }',
                    'verdict: DrvMutantVerdict("SF10M"), want: "hidden", retire: DrvRetireBracket); }'),
     same_frame_retire_problems, "sf10: sf10m does not undo the hide under the mutant verdict"),
    # W41k K7: the old either-way verdict (any measured non-pass counts as red),
    # a mutant under another red, and a stated red that is not the undone
    # branch's outcome are each refused by name.
    ("q8-mutant-verdict-either-way",
     lambda t: _sub(t, DRV, 'bool stated = red != null && measured && !good && l.Contains(": " + red + "; want ");',
                    'bool stated = measured && !good;'),
     same_frame_retire_problems, "DrvMutantVerdict: a mutant passes on any red, not only on its stated red"),
    ("q9-mutant-under-another-red",
     lambda t: _sub(t, DRV, 'string red = sfn == "SF9M" ? DrvRedNoDeferral\n', 'string red = sfn == "SF9M" ? DrvRedUndoneHide\n'),
     same_frame_retire_problems, "DrvMutantVerdict: the stated reds are not mapped"),
    # ASK10-DRIVE-KINDS: sf9m's red is the display kind; the old stated kind
    # (identity, which assumed a binding the bet rows do not carry) is refused.
    ("q10-stated-red-the-old-kind",
     lambda t: _sub(t, DRV, 'private const string DrvRedNoDeferral = "visible, 0 activation(s), refusal display";',
                    'private const string DrvRedNoDeferral = "visible, 0 activation(s), refusal identity";'),
     same_frame_retire_problems, "the stated red DrvRedNoDeferral is not"),
    ("q11-a-mutant-without-a-stated-red",
     lambda t: _sub(t, DRV, '(sfn == "SF1M" || sfn == "SF2M" || sfn == "SF3M" || sfn == "SF10M")', '(sfn == "SF1M" || sfn == "SF2M" || sfn == "SF3M")'),
     same_frame_retire_problems, "DrvMutantVerdict: the stated-red map names"),
    ("q3-the-hide-removed",
     lambda t: _sub(t, N, "for(int i=0;i<ffaBrowserRows.Count;i++)ffaBrowserRows[i].root.SetActive(false);", ""),
     same_frame_retire_problems, "sf2: the hide"),
    ("q4-either-or-verdict",
     lambda t: _sub(t, DRV, 'good = want == "hidden" ? (!visNow && hits == 0 && whyNow == refusal) : (visNow && hits == 1 && whyNow == null);',
                    'good = (visNow && hits == 1) || (!visNow && hits == 0);'),
     same_frame_retire_problems, "DrvSameFrame: the verdict is not one outcome per scenario"),
    ("q5-source-default-changed",
     lambda t: _sub(t, N, "internal static System.Func<bool> TournBetsMouseHeld = PhysicalMouseHeld;",
                    "internal static System.Func<bool> TournBetsMouseHeld = () => false;"),
     deferral_source_problems, "the deferral source's default is not PhysicalMouseHeld"),
    ("q6-source-written-in-production",
     lambda t: _sub(t, N, "            if (TournBetsMouseHeld())", "            TournBetsMouseHeld = PhysicalMouseHeld; if (TournBetsMouseHeld())"),
     deferral_source_problems, "writes TournBetsMouseHeld outside the settings drive"),
    ("q7-deferral-on-the-physical-mouse-again",
     lambda t: _sub(t, N, "            if (TournBetsMouseHeld())", "            if (Input.GetMouseButton(0) || Input.GetMouseButtonUp(0))"),
     deferral_source_problems, "RefreshTournamentBets does not defer on the source"),
)


@pytest.mark.parametrize("case", H5_NEGATIVES, ids=[c[0] for c in H5_NEGATIVES])
def test_h5_negative_is_named(case):
    cid, mutate, lint, want = case
    mutated = mutate(TEXTS)
    assert mutated != TEXTS, cid
    probs = lint(mutated)
    assert any(want in p for p in probs), (cid, probs)


@pytest.mark.parametrize("case", G19_POSITIVES, ids=[c[0] for c in G19_POSITIVES])
def test_g19_positive_is_admitted(case):
    cid, mutate = case
    mutated = mutate(TEXTS)
    assert mutated != TEXTS, cid
    out, _nb, _st = g19_refusals(tree_of(mutated))
    assert out == [], (cid, out)


# Condition E2's lint, red by name: a K-CALL whose body reads a fetched store,
# a cited row whose definition moved, a K-SELF body that calls the server.
G19_TABLE_NEGATIVES = (
    ("t1-k-call-reads-a-store",
     lambda t: _sub(t, N, "            string known = ok ? null : TrShopRefusal(msg);",
                    "            string known = ok ? null : TrShopRefusal(msg); var zz = ApiClient.CachedPcMe;"),
     "ShowArtistResult (K-CALL) reads the fetched store CachedPcMe"),
    ("t2-cited-definition-moved",
     lambda t: _sub(t, N, "        private static void ShowArtistResult(bool ok, string msg)",
                    "\n        private static void ShowArtistResult(bool ok, string msg)"),
     "ShowArtistResult: NativeUI.cs:"),
    ("t3-k-self-calls-the-server",
     lambda t: _sub(t, "CursorColorCosmetic.cs", "            var s = ApiClient.CachedPlayerStats;\n            string sku = s?.active_cursor_color_sku",
                    "            var s = ApiClient.CachedPlayerStats;\n            ApiClient.FetchPcMe(MatchTracker.LocalSteamId); string sku = s?.active_cursor_color_sku"),
     "CursorColorCosmetic.ApplyFromStats (K-SELF) makes an ApiClient call"),
    # SETTINGS-R7 H4 (c): FfaJoinLobby choosing its recovery flag from the
    # lobby poll again is refused by the census lint.
    ("t4-k-call-reads-a-response-populated-static",
     lambda t: _sub(t, "ApiClient.cs", "            bool wasRecovery = recovery;", "            bool wasRecovery = OpenFfaLobbyId == lobbyId;"),
     "ApiClient.FfaJoinLobby (K-CALL) reaches the response-populated ApiClient.OpenFfaLobbyId"),
)

# SETTINGS-R7 H4: table-entry red controls - each re-adds one entry round 7
# found admitting fetched state, and the table lint names it.
G19_ENTRY_NEGATIVES = (
    ("e1-modeinfotext-whole-class", "G19_K_PURE", "ModeInfoText", "literal mode descriptions",
     "ModeInfoText (K-PURE) is a whole-class entry for a plugin class"),
    ("e2-modeinfotext-ffa-member", "G19_K_PURE", "ModeInfoText.Ffa", "the FFA description",
     "ModeInfoText.Ffa (K-PURE) reaches the response-populated ModeInfoText.FfaTargetNow"),
    ("e3-plugin-whole-class", "G19_K_LOCAL", "Plugin", "the plugin's own config entries and logger",
     "Plugin (K-LOCAL) is a whole-class entry for a plugin class"),
    ("e4-plugin-pending-getter", "G19_K_LOCAL", "Plugin.PendingFfaSlot", "the pending FFA slot",
     "Plugin.PendingFfaSlot (K-LOCAL) reaches the response-populated Plugin.pendingFfaSlot"),
)


@pytest.mark.parametrize("case", G19_ENTRY_NEGATIVES, ids=[c[0] for c in G19_ENTRY_NEGATIVES])
def test_g19_entry_negative_is_named(case):
    cid, table, key, why, want = case
    tab = globals()[table]
    assert key not in tab, cid
    tab[key] = why
    try:
        probs = g19_table_problems(tree_of(TEXTS))
    finally:
        del tab[key]
    assert any(p.startswith(want) for p in probs), (cid, probs)


def test_g19_rule_holds_on_this_tree():
    """SETTINGS-R6 item 2 (G19-rule): no release callback on this tree is
    refused, the tables' citations and bodies pass the E2 lint, and the cost
    is printed (pytest -s shows it)."""
    import time
    t0 = time.perf_counter()
    tree = tree_of(TEXTS)
    out, nb, _statics = g19_refusals(tree)
    dt = time.perf_counter() - t0
    print("G19-rule: %d bodies, %d refusals, %.1f s" % (nb, len(out), dt))
    assert out == [], ["G19-rule %s %s: %s (%s)" % r for r in out]
    assert nb >= 300, nb
    assert g19_table_problems(tree) == []


@pytest.mark.parametrize("case", G19_NEGATIVES, ids=[c[0] for c in G19_NEGATIVES])
def test_g19_negative_is_refused_by_name(case):
    cid, mutate, want = case
    mutated = mutate(TEXTS)
    assert mutated != TEXTS, cid
    out, _nb, _st = g19_refusals(tree_of(mutated))
    assert out and all(want in r[2] for r in out), (cid, out)


@pytest.mark.parametrize("case", G19_TABLE_NEGATIVES, ids=[c[0] for c in G19_TABLE_NEGATIVES])
def test_g19_table_negative_is_named(case):
    cid, mutate, want = case
    mutated = mutate(TEXTS)
    assert mutated != TEXTS, cid
    probs = g19_table_problems(tree_of(mutated))
    assert any(p.startswith(want) for p in probs), (cid, probs)


# ---------------------------------------------------------------- W41k (integrator 80a77003): the lint's own controls
# K1: every whole-tree cache answers by content. The census, write index and
# enum caches were keyed on id() of objects they did not hold, so a later
# tree could be answered from an earlier tree's entry once an address was
# reused. id_keyed_cache_problems reads this module's source: an id() key is
# admitted only in the three per-text caches whose entry holds the text and
# checks `hit[0] is code` before answering.
_ID_GUARDED = ("_brace_map", "_line", "_decls")


def id_keyed_cache_problems(src):
    """Each id() call in the module's lint half (before TEXTS is read) sits in a
    guarded per-text cache; every empty module cache is declared there."""
    out = []
    head = src.split("\nTEXTS = read_tree(REPO)", 1)[0]
    lines = head.split("\n")
    fn, doc = None, False
    for i, ln in enumerate(lines):
        if ln.count('"""') % 2 == 1:
            doc = not doc                             # a docstring line is text, not code
            continue
        if doc:
            continue
        m = re.match(r"^def (\w+)", ln)
        if m:
            fn = m.group(1)
        elif re.match(r"^\S", ln):
            fn = None
        code = re.sub(r'"[^"\n]*"|\'[^\'\n]*\'', '""', ln).split("#", 1)[0]   # string text is not code
        if re.search(r"(?<![\w.])id\s*\(", code):
            if fn not in _ID_GUARDED:
                out.append("%s keys a cache on id() at line %d" % (fn or "module", i + 1))
    for fn in _ID_GUARDED:
        m = re.search(r"\ndef %s\(.*?(?=\ndef |\Z)" % fn, head, re.S)
        if m is None or not re.search(r"hit\[0\] is (?:not )?code\b", m.group(0)):
            out.append("%s keys on id() without holding the text (no `hit[0] is code`)" % fn)
    tail = src.split("\nTEXTS = read_tree(REPO)", 1)[1] if "\nTEXTS = read_tree(REPO)" in src else ""
    for m in re.finditer(r"(?m)^(_[A-Z0-9_]+) = \{\}$", tail):
        out.append("%s is a module cache declared after the lint half" % m.group(1))
    return out


_K1_SRC = Path(__file__).read_text(encoding="utf-8").replace("\r\n", "\n")


def test_k1_no_cache_is_keyed_on_an_address():
    assert id_keyed_cache_problems(_K1_SRC) == []


K1_NEGATIVES = (
    ("k1-write-index-keyed-on-id",
     lambda s: s.replace('    """{name: [(file, offset)]} of every write-shaped token, one pass per file text."""\n'
                         '    key = _content_key(tree.code)\n',
                         '    """{name: [(file, offset)]} of every write-shaped token, one pass per file text."""\n'
                         '    key = tuple(sorted((n, id(c)) for n, c in tree.code.items()))\n', 1),
     "_g19_write_index keys a cache on id()"),
    ("k1-enums-keyed-on-the-tree-object",
     lambda s: s.replace("    key = _content_key(tree.code)\n    hit = _G19_ENUMS.get(\"k\")\n",
                         "    key = id(tree)\n    hit = _G19_ENUMS.get(\"k\")\n", 1),
     "_g19_enums keys a cache on id()"),
    ("k1-guard-dropped",
     lambda s: s.replace("    if hit is None or hit[0] is not code:\n", "    if hit is None:\n", 1),
     "_line keys on id() without holding the text"),
)


@pytest.mark.parametrize("case", K1_NEGATIVES, ids=[c[0] for c in K1_NEGATIVES])
def test_k1_id_key_is_refused_by_name(case):
    cid, mutate, want = case
    mutated = mutate(_K1_SRC)
    assert mutated != _K1_SRC, cid
    probs = id_keyed_cache_problems(mutated)
    assert any(want in p for p in probs), (cid, probs)


def test_k1_trees_differing_in_one_file_are_never_one_entry():
    """Behaviour, without relying on address reuse: equal content in new string
    objects is ONE entry (so the key is the content, not the object), and a
    tree whose code differs in one file gets its own answer from each cache,
    and the first tree its own again afterwards."""
    a = dict(TEXTS)
    b = {k: (v[:1] + v[1:]) if len(v) > 1 else v for k, v in a.items()}
    assert any(b[k] is not a[k] for k in a)
    assert tree_of(b) is tree_of(a)
    c = _sub(TEXTS, N, "            public string albumSku; public int trackIdx; public bool menuOnly;",
             "            public string albumSku; public int trackIdx; public bool menuOnly;\n            enum K1ProbeEnum { A }\n"
             "            static void K1ProbeWriter() { k1ProbeStatic = 1; }")
    ta, tc = tree_of(a), tree_of(c)
    assert ta is not tc
    assert "K1ProbeEnum" not in _g19_enums(ta)
    assert "K1ProbeEnum" in _g19_enums(tc)
    assert "K1ProbeEnum" not in _g19_enums(ta)
    assert "k1ProbeStatic" not in _g19_write_index(ta)
    assert "k1ProbeStatic" in _g19_write_index(tc)
    assert "k1ProbeStatic" not in _g19_write_index(ta)
    g19_response_fields(tc)
    assert _G19_RESPF["k"][0] == _content_key(tc.code)
    g19_response_fields(ta)
    assert _G19_RESPF["k"][0] == _content_key(ta.code)


# K2-K5: one named red control per PAINTED_OPERANDS kind (root's are H1's p1-p3)
# and per stale check, each executed through painted_problems and asserted by
# the identifier its problem text names.
PAINTED_KIND_NEGATIVES = (
    ("k2-self-label-of-another-control",
     lambda t: _sub(t, N, "UIFactory.SetText(UIFactory.GetButtonText(ffaCfgSameBtn),",
                    "UIFactory.SetText(UIFactory.GetButtonText(ffaCfgRankedBtn),"),
     "NativeUI.cs BuildFfaTab: ffaSamePainted is not painted onto ffaCfgSameBtn's own label"),
    ("k5-fence-disjunction",
     lambda t: _sub(t, N, "&& ReferenceEquals(t, tPaintedTournament))", "|| ReferenceEquals(t, tPaintedTournament))"),
     "the accessor TFencedTournament does not fence its returned object: the guard of `return t;` is a disjunction"),
    ("k5-fence-reference-not-on-the-returned-object",
     lambda t: _sub(t, N, "&& ReferenceEquals(t, tPaintedTournament))",
                    "&& ReferenceEquals(tPaintedTournament, tPaintedTournament))"),
     "the accessor TFencedTournament does not fence its returned object: the guard of `return t;` holds no ReferenceEquals(t, ...)"),
    ("k3-arm-operation-before-the-guard",
     lambda t: _sub(t, "PlayerCardsUI.cs", "            if (!ShardConfirmed(PackShardSet(shown.pack_id, ids)))",
                    "            SendShard(id, shown.pack_id, ids, shown.pack_id);\n"
                    "            if (!ShardConfirmed(PackShardSet(shown.pack_id, ids)))"),
     "PlayerCardsUI.cs OnShardPackClick: ShownPack is not gated by ShardConfirmed before SendShard: a call of SendShard precedes the guard"),
    ("k3-arm-gate-on-another-value",
     lambda t: _sub(t, "PlayerCardsUI.cs", "ShardConfirmed(PackShardSet(shown.pack_id, ids))", "ShardConfirmed(armedShard)"),
     "PlayerCardsUI.cs OnShardPackClick: ShownPack is not gated by ShardConfirmed before SendShard: no refusing guard"),
    ("k3-arm-guard-before-the-read",
     lambda t: _sub(t, "PlayerCardsUI.cs",
                    "            var shown = ShownPack();\n            if (shown == null || !ShardToken(shown.pack_id)) return;",
                    "            if (!ShardConfirmed(shown.pack_id)) { return; }\n"
                    "            var shown = ShownPack();\n            if (shown == null || !ShardToken(shown.pack_id)) return;"),
     "PlayerCardsUI.cs OnShardDupesClick: ShownPack is not gated by ShardConfirmed before SendShard: the guard precedes the read"),
    ("k5-display-own-api-call",
     lambda t: _sub(t, S, "            settingsPaneDirty = false;",
                    "            settingsPaneDirty = false;\n            ApiClient.FetchTournamentCurrent(\"x\", force: true);"),
     "NativeUI.Settings.cs SettingsRenderPane: LastPainted is read where the method itself makes the ApiClient call FetchTournamentCurrent"),
    ("k5-display-callee-api-call",
     lambda t: _sub(t, S, "            settingsPaneDirty = false;",
                    "            settingsPaneDirty = false;\n            TFencedTournament();"),
     "NativeUI.Settings.cs SettingsRenderPane: LastPainted is read where TFencedTournament makes the ApiClient call FetchTournamentCurrent"),
    ("k4-identity-copy-after-the-bind",
     lambda t: _subs(t, [
         (N, "                    row.prefTeamBound=teamPrefPainted;row.prefSideBound=ovtSidePainted;row.prefExtraBound=ovtExtraPainted;   // SETTINGS-R7 H1\n", ""),
         (N, '+"|p"+(team?row.prefTeamBound.ToString():row.prefSideBound+","+row.prefExtraBound));',
          '+"|p"+(team?row.prefTeamBound.ToString():row.prefSideBound+","+row.prefExtraBound));'
          'row.prefTeamBound=teamPrefPainted;row.prefSideBound=ovtSidePainted;row.prefExtraBound=ovtExtraPainted;')]),
     "NativeUI.cs JoinHostLobbyRow: RenderHostLobbySection assigns prefTeamBound from teamPrefPainted only after the binding that names it"),
    ("k4-identity-copy-from-another-source",
     lambda t: _sub(t, N, "row.prefSideBound=ovtSidePainted;", "row.prefSideBound=ovtSideCycle;"),
     "NativeUI.cs JoinHostLobbyRow: RenderHostLobbySection's copy prefSideBound is assigned from ovtSideCycle, not its painted static ovtSidePainted"),
    ("k4-identity-callback-reads-the-static",
     lambda t: _sub(t, N, "int tPref=row.prefTeamBound,", "int tPref=teamPrefPainted,"),
     "NativeUI.cs JoinHostLobbyRow: the callback reads the painted static teamPrefPainted, not its row copy prefTeamBound"),
    ("k2-stale-row-no-read",
     lambda t: _sub(t, N, "                    if (teamSeatedPainted)\n", "                    if (true)\n"),
     "NativeUI.cs BuildTeamTab: PAINTED_OPERANDS row for teamSeatedPainted matches no read (stale)"),
)


@pytest.mark.parametrize("case", PAINTED_KIND_NEGATIVES, ids=[c[0] for c in PAINTED_KIND_NEGATIVES])
def test_k2_painted_kind_negative_is_named(case):
    cid, mutate, want = case
    mutated = mutate(TEXTS)
    assert mutated != TEXTS, cid
    probs = painted_problems(tree_of(mutated))
    assert any(want in p for p in probs), (cid, probs)


def test_k2_every_painted_kind_has_a_red_control():
    """Each kind used by PAINTED_OPERANDS has a named negative: root in H1's
    p1-p3, the others here; the kinds this tree uses are exactly these six."""
    kinds = set(v[0] for v in PAINTED_OPERANDS.values())
    assert kinds == {"root", "self", "identity", "fence", "arm", "display"}, kinds
    named = {"root": [c[0] for c in H1_PAINTED_NEGATIVES if "outside the bound root" in c[2]]}
    for k, pre in (("self", "k2-self"), ("identity", "k4-identity"), ("fence", "k5-fence"),
                   ("arm", "k3-arm"), ("display", "k5-display")):
        named[k] = [c[0] for c in PAINTED_KIND_NEGATIVES if c[0].startswith(pre)]
    assert all(named[k] for k in kinds), named


def test_k2_stale_painted_row_is_named(monkeypatch):
    monkeypatch.setitem(PAINTED_OPERANDS, ("NativeUI.cs", "BuildFfaTab", "k2NoSuchPainted"), ("self", "ffaCfgSameBtn", None))
    probs = painted_problems(tree_of(TEXTS))
    assert any("NativeUI.cs BuildFfaTab: PAINTED_OPERANDS row for k2NoSuchPainted matches no read (stale)" in p
               for p in probs), probs


def test_k2_stale_reach_reviewed_pair_is_named(monkeypatch):
    monkeypatch.setitem(G19_REACH_REVIEWED, ("I18n.Tr", "I18n._k2NoSuchField"), "a pair no longer reached")
    probs = g19_table_problems(tree_of(TEXTS))
    assert "I18n.Tr: G19_REACH_REVIEWED row for I18n._k2NoSuchField matches no read (stale)" in probs, probs


# K6: the notice-only table is the one source of both notice expressions, and
# a notice's arguments call only the pure helpers of G19_NOTICE_PURE.
def test_k6_notice_expressions_derive_from_the_table():
    for name, (rx, msg, _why) in G19_NOTICE_ONLY.items():
        assert rx in _G19_NOTICE_STMT, name
        assert (rx in _G19_NOTICE.pattern) == msg, name
        assert rx in _G19_NOTICE_ANY.pattern, name


def test_k6_notice_arguments_are_pure():
    tree = tree_of(TEXTS)
    probs, used = g19_notice_problems(tree, g19_bodies(tree))
    print("K6 unlisted callees:", sorted(set(p[2].split(" calls ")[1].split(",")[0] for p in probs)))
    print("K6 unused entries:", sorted(set(G19_NOTICE_PURE) - used))
    assert probs == [], probs
    assert used == set(G19_NOTICE_PURE), ("entries no release body uses", sorted(set(G19_NOTICE_PURE) - used))


def test_k6_without_the_admin_notice_row_trunc_goes_unseen(monkeypatch):
    """FIX 1G's negative control: the notice expressions derived WITHOUT the
    admin notice's row (the table before the fix) see no release body that
    calls Trunc in a notice, so K6 is red with exactly ['Trunc']."""
    rows = {k: v for k, v in G19_NOTICE_ONLY.items() if k != "CompetitiveUI.ShowAdminNotification"}
    assert len(rows) == len(G19_NOTICE_ONLY) - 1
    g = globals()
    monkeypatch.setitem(g, "_G19_NOTICE", re.compile(
        r"(?<![\w.])(?:%s)\s*\(" % "|".join(v[0] for v in rows.values() if v[1])))
    monkeypatch.setitem(g, "_G19_NOTICE_ANY", re.compile(
        r"(?<![\w.])(?:%s)\s*\(" % "|".join(v[0] for v in rows.values())))
    monkeypatch.setitem(g, "_G19_NOTICE_STMT", r"(?:(?:(?<![\w.])(?:%s)" % "|".join(v[0] for v in rows.values())
                        + r"\s*\([^;{}]*\)|(?<![\w.])dirty\s*=\s*true)\s*;\s*)")
    tree = tree_of(TEXTS)
    probs, used = g19_notice_problems(tree, g19_bodies(tree))
    assert probs == [], probs
    assert sorted(set(G19_NOTICE_PURE) - used) == ["Trunc"], sorted(set(G19_NOTICE_PURE) - used)


_K6_AT = "                        MusicEngine.PlayTrack(t.albumSku, t.trackIdx);\n"

G19_NOTICE_NEGATIVES = (
    ("k6-api-call-as-a-notice-argument",
     lambda t: _sub(t, N, _K6_AT, "                            CompetitiveUI.ShowNotification(ApiClient.RateTrackProbe(t.albumSku));\n" + _K6_AT),
     "a notice argument calls ApiClient.RateTrackProbe, which is not a G19_NOTICE_PURE helper"),
    ("k6-operation-in-a-guard-notice",
     lambda t: _sub(t, N, _K6_AT, "                            if (t.trackIdx < 0) { Say(MusicRatings.Rate(t.albumSku, t.trackIdx, 0)); return; }\n" + _K6_AT),
     "a notice argument calls MusicRatings.Rate, which is not a G19_NOTICE_PURE helper"),
)


@pytest.mark.parametrize("case", G19_NOTICE_NEGATIVES, ids=[c[0] for c in G19_NOTICE_NEGATIVES])
def test_k6_impure_notice_argument_is_refused_by_name(case):
    cid, mutate, want = case
    mutated = mutate(TEXTS)
    assert mutated != TEXTS, cid
    out, _nb, _st = g19_refusals(tree_of(mutated))
    assert any(want in r[2] and r[3] == "N1" for r in out), (cid, out)


def test_k6_pure_notice_argument_is_admitted():
    mutated = _sub(TEXTS, N, _K6_AT, "                            CompetitiveUI.ShowNotification(I18n.Tr(\"k6\"));\n" + _K6_AT)
    out, _nb, _st = g19_refusals(tree_of(mutated))
    assert [r for r in out if r[3] == "N1"] == [], out
    assert out == [], out


# ------------------------------------------------- W41l (brief_W41k K8): real controls
# The production controls the H1 fix bound, driven on the real controls through
# the real click path, with no request leaving the client. Each scenario: the
# control it presses (a NativeUI static), the tab whose panel holds it, want
# (1: an unchanged repaint during the hold, one activation that moves the page
# or the preference by one; 0: the shown page or label repainted during the
# hold, refused "display", nothing moved) and the case builder it hands to
# DrvRealControl.
REAL_CONTROL_SCENARIOS = {
    "k8n": ("lbNext", 1, 1, "DrvLbPagerCase(true, false)"),
    "k8nx": ("lbNext", 1, 0, "DrvLbPagerCase(true, true)"),
    "k8p": ("lbPrev", 1, 1, "DrvLbPagerCase(false, false)"),
    "k8px": ("lbPrev", 1, 0, "DrvLbPagerCase(false, true)"),
    "k8s": ("ovtSideBtn", 11, 1, "DrvOvtSideCase(false)"),
    "k8sx": ("ovtSideBtn", 11, 0, "DrvOvtSideCase(true)"),
    "k8t": ("teamLobbyPrefBtn", 8, 1, "DrvTeamPrefCase(false)"),
    "k8tx": ("teamLobbyPrefBtn", 8, 0, "DrvTeamPrefCase(true)"),
}
# The pressed controls' production callbacks: (the anchor of the CreateButton
# call, the one statement a press may make a call in, whitespace removed). The
# pager's callbacks make no call; Side's and Team's only call is the prefs
# PATCH, under the seated flag the callback reads.
REAL_CONTROL_CALLBACKS = {
    "lbNext": ('lbNext=UIFactory.CreateButton("lbN",', None),
    "lbPrev": ('lbPrev=UIFactory.CreateButton("lbP",', None),
    "ovtSideBtn": ('ovtSideBtn=UIFactory.CreateButton("O1HSide",', "if(ovtSeatedPainted)ApiClient.OvtLobbyPrefsSide(ovtPreferredSide);"),
    "teamLobbyPrefBtn": ('teamLobbyPrefBtn = UIFactory.CreateButton("THLPref",', "if(teamSeatedPainted)ApiClient.TeamLobbyPrefs(teamLobbyPrefTeam);"),
}
# A builder whose control sends a request while seated refuses a seated
# account as its first statement, before any write.
REAL_CONTROL_SEATED = {
    "DrvOvtSideCase": "if (ovtSeatedPainted || !string.IsNullOrEmpty(ApiClient.OvtLobby.OpenLobbyId)) return new DrvRealCase { Refused = ",
    "DrvTeamPrefCase": "if (teamSeatedPainted || !string.IsNullOrEmpty(ApiClient.TeamLobby.OpenLobbyId)) return new DrvRealCase { Refused = ",
}
# Not driven, each because its press sends a request: no drive code names them.
REAL_CONTROL_NOT_DRIVEN = {
    "ovtLobbyCreateBtn": "Create: a 1v2 lobby create",
    "ovtLobbyCreatePrivBtn": "Create Private: a 1v2 lobby create",
    "ovtExtraBtn": "Solo extra pick: a prefs PATCH while seated",
    "teamLobbyCreateBtn": "Create: a 2v2 lobby create",
    "teamLobbyCreatePrivBtn": "Create Private: a 2v2 lobby create",
    "ffaCfgHostBtns": "the FFA steppers: the seated config write",
}
_RC_ASSIGN = re.compile(r"(?<![\w.])(\w+)\s*=(?![=>])")
_RC_ACTIVE = re.compile(r"(?<![\w.])(\w+)\s*\.\s*SetActive\s*\(")
_RC_TEXT = re.compile(r"UIFactory\s*\.\s*SetTextRaw\s*\(\s*(\w+)\s*,")
_RC_CALL = re.compile(r"(?<![\w.])([A-Za-z_][\w.]*)\s*\(")


def _rc_block(code, i):
    """(a, b): the offsets inside the first brace block at or after code[i:],
    braces counted in the masked code view; None when there is none."""
    k = code.find("{", i)
    if k < 0:
        return None
    depth = 0
    for e in range(k, len(code)):
        if code[e] == "{":
            depth += 1
        elif code[e] == "}":
            depth -= 1
            if depth == 0:
                return (k + 1, e)
    return None


def _rc_writes(text):
    """The targets a text writes: (assigned names, SetActive targets, SetTextRaw targets)."""
    return (set(_RC_ASSIGN.findall(text)) - {"dirty"}, set(_RC_ACTIVE.findall(text)), set(_RC_TEXT.findall(text)))


def real_control_problems(texts):
    """Named problems of the K8 real-control scenarios on this tree: [] when each
    is a registered scenario pressing its production control through
    ClickHandler.DriveGesture with one outcome, request-free (no tab switch, no
    ApiClient call but the seated reads, a seated account refused before any
    write, the not-driven controls never named, each pressed callback making no
    call but its seated-guarded PATCH) and putting back every write: the
    builder's setup, its repaint and the pressed callback's own."""
    out = []
    md = mask(texts[DRV])
    code, lits = md
    arms, _acc = drive_registry(lits)
    scen = re.search(r"SettingsDriveScenarios\s*=\s*\{([^}]*)\}", lits).group(1)

    def body(sig):
        ab = span_at(code, sig)
        return ab
    nmd = mask(texts[N])
    effects = {}
    for ctl, (anchor, guarded) in sorted(REAL_CONTROL_CALLBACKS.items()):
        if nmd[1].count(anchor) != 1:
            out.append("%s: its CreateButton call is not found once in NativeUI.cs" % ctl)
            continue
        i = nmd[1].find(anchor)
        j = nmd[0].find("=>", i)
        ab = _rc_block(nmd[0], j) if j >= 0 else None
        if ab is None:
            out.append("%s: its callback is not found" % ctl)
            continue
        bc, bl = nmd[0][ab[0]:ab[1]], nmd[1][ab[0]:ab[1]]
        calls = [c for c in _RC_CALL.findall(bc) if c not in ("if", "for", "while", "switch", "return")]
        effects[ctl] = _rc_writes(bc)[0]
        if guarded is None:
            if calls:
                out.append("%s's press calls %s" % (ctl, ", ".join(calls)))
        else:
            want = re.match(r"if\(\w+\)([\w.]+)\(", guarded).group(1)
            if calls != [want] or guarded not in re.sub(r"\s+", "", bl):
                out.append("%s's press calls %s outside %s" % (ctl, ", ".join(calls) or "nothing", guarded.split(")")[0] + ")"))
    seen = {}
    builders = {}
    for sid, (ctl, tab, want, build) in sorted(REAL_CONTROL_SCENARIOS.items()):
        if sid not in arms or '"%s"' % sid not in scen:
            out.append("%s is not a registered drive scenario" % sid)
        ab = body(r"private static IEnumerator Drive%s\(\)" % (sid[0].upper() + sid[1:]))
        b = norm(lits[ab[0]:ab[1]]) if ab else ""
        rx = r'^return DrvRealControl\("%s", "[^"]*\(%s\)[^"]*", %d, %d, \(\) => %s\);$' % (sid, ctl, tab, want, re.escape(build))
        if not re.match(rx, b):
            out.append("%s does not press %s on tab %d wanting %d through %s" % (sid, ctl, tab, want, build))
        seen.setdefault(ctl, set()).add(want)
        builders.setdefault(build.split("(")[0], set()).add(ctl)
    for ctl in sorted(REAL_CONTROL_CALLBACKS):
        if seen.get(ctl) != {0, 1}:
            out.append("%s has no pair of scenarios (an unchanged repaint, want 1; a repainted one, want 0)" % ctl)
    k8 = []
    ab = span_at(code, r"private sealed class DrvRealCase\b")
    fields = set(re.findall(r"(\w+)\s*(?=[;,])", code[ab[0]:ab[1]])) if ab else set()
    if fields != {"Press", "Repaint", "PutBack", "Moved", "Refused"}:
        out.append("DrvRealCase's fields are %s" % sorted(fields))
    for bname, ctls in sorted(builders.items()):
        ab = body(r"private static DrvRealCase %s\(" % bname)
        if ab is None:
            out.append("%s is not found" % bname)
            continue
        k8.append((bname, ab))
        bc, bl = code[ab[0]:ab[1]], lits[ab[0]:ab[1]]
        for ctl in sorted(ctls):
            if not re.search(r"\bPress = [^,\n]*(?<![\w.])%s\b" % ctl, bc):
                out.append("%s: Press is not %s" % (bname, ctl))
        seat = REAL_CONTROL_SEATED.get(bname)
        if seat is not None and not norm(bl).startswith(seat):
            out.append("%s does not refuse a seated account before its first write" % bname)
        m = re.search(r"\btry\s*\{", bc)
        sb = _rc_block(bc, m.start()) if m else None
        if sb is None or not norm(bc[sb[1] + 1:]).startswith("catch { c.PutBack(); throw; }"):
            out.append("%s has no setup block that puts back on a throw" % bname)
            continue
        pre = bc[:m.start()]
        pm = re.search(r"\bPutBack\s*=\s*\(\)\s*=>", pre)
        pb = _rc_block(pre, pm.end()) if pm else None
        rm = re.search(r"\bc\s*\.\s*Repaint\s*=\s*\(\)\s*=>", bc)
        rb = _rc_block(bc, rm.end()) if rm else None
        if pb is None or rb is None:
            out.append("%s names no PutBack or no Repaint" % bname)
            continue
        put = _rc_writes(pre[pb[0]:pb[1]])
        need = [_rc_writes(bc[sb[0]:sb[1]]), _rc_writes(bc[rb[0]:rb[1]])]
        need.append((set().union(*(effects.get(c, set()) for c in ctls)), set(), set()))
        for (asg, act, txt) in need:
            for x in sorted(asg - put[0]):
                out.append("%s does not put back %s" % (bname, x))
            for x in sorted(act - put[1]):
                out.append("%s does not put back the active flag of %s" % (bname, x))
            for x in sorted(txt - put[2]):
                out.append("%s does not put back the text of %s" % (bname, x))
        # before the setup block: declarations of locals and the case's own
        # fields only (no static, active flag or text is written there)
        outside = pre[:pb[0]] + pre[pb[1]:]
        local = set()
        for dm in re.finditer(r"\b(?:var|int|bool|string)\s+(\w+)\s*=([^;]*);", outside):
            local.add(dm.group(1))
            local |= set(re.findall(r",\s*(\w+)\s*=", dm.group(2)))
        w = _rc_writes(outside)
        extra = sorted(w[0] - local - fields) + sorted(w[1]) + sorted(w[2])
        if extra:
            out.append("%s writes %s before its setup block" % (bname, ", ".join(extra)))
    ab = body(r"private static IEnumerator DrvRealControl\(")
    rc = norm(lits[ab[0]:ab[1]]) if ab else ""
    if ab:
        k8.append(("DrvRealControl", ab))
    if "yield return ClickHandler.DriveGesture(c.Press.transform, p, p, 0.3f, c.Repaint, () => DrvUgui(c.Press), uguiFirst: true);" not in rc:
        out.append("DrvRealControl does not press through ClickHandler.DriveGesture (the pressed control its root, the Button listener first)")
    if re.search(r"onClick\s*(?:\.\s*Invoke\s*)?\(|\breal\s*\((?!\); \};)", rc):
        out.append("DrvRealControl invokes the control's callback outside the gesture")
    if "if (panel == null || !isOpen || currentTab != TAB_SETTINGS || panel.activeSelf)" not in rc:
        out.append("DrvRealControl does not require the settings page with the control's panel hidden")
    if not (0 <= rc.find("if (c.Refused != null)") < rc.find("panel.SetActive(true);")):
        out.append("DrvRealControl shows the panel before honouring a builder's refusal")
    if "finally { if (scrollBack != null) scrollBack(); panel.SetActive(false); c.PutBack(); }" not in rc:
        out.append("DrvRealControl does not put back the panel, the scroll and the case in a finally")
    if 'bool good = want == 1 ? (hits == 1 && why == null && moved == 1) : (hits == 0 && why == "display" && moved == 0);' not in rc:
        out.append("DrvRealControl: the verdict is not one outcome per scenario")
    ab = body(r"private static System\.Action DrvScrollIntoView\(GameObject go\)")
    if ab:
        k8.append(("DrvScrollIntoView", ab))
    for sid in REAL_CONTROL_SCENARIOS:
        ab = body(r"private static IEnumerator Drive%s\(\)" % (sid[0].upper() + sid[1:]))
        if ab:
            k8.append(("Drive" + sid[0].upper() + sid[1:], ab))
    for (name, (a, b)) in k8:
        bc = code[a:b]
        if re.search(r"(?<![\w.])(?:SwitchTab|DevOpenTab|DrvShowTab|DrvOpenSettings)\s*\(", bc):
            out.append("%s switches the tab (a tab switch fetches the tab's data)" % name)
        for mm in re.finditer(r"\bApiClient\s*\.\s*(\w+)", bc):
            if mm.group(1) not in ("OvtLobby", "TeamLobby") or not bc[mm.end():].lstrip().startswith(".OpenLobbyId"):
                out.append("%s calls ApiClient.%s (only the seated reads are request-free)" % (name, mm.group(1)))
    if len(k8) != len(builders) + 2 + len(REAL_CONTROL_SCENARIOS):
        out.append("the K8 methods read are %s" % sorted(n for (n, _ab) in k8))
    for name, why in sorted(REAL_CONTROL_NOT_DRIVEN.items()):
        if re.search(r"(?<![\w.])%s\b" % name, code):
            out.append("the drive names the not-driven %s (%s)" % (name, why))
    return out


def test_l1_real_controls_hold():
    """W41l (K8): every real-control scenario holds on this tree; each control has
    its pair; each not-driven name is a NativeUI static the drive never names."""
    assert real_control_problems(TEXTS) == []
    assert set(c for (c, _t, _w, _b) in REAL_CONTROL_SCENARIOS.values()) == set(REAL_CONTROL_CALLBACKS)
    nat = mask(TEXTS[N])[0]
    for name in REAL_CONTROL_NOT_DRIVEN:
        assert re.search(r"(?<![\w.])%s\s*=" % name, nat) or re.search(r"(?<![\w.])%s\s*\.\s*Clear\s*\(" % name, nat), name


REAL_CONTROL_NEGATIVES = (
    ("r1-scenario-unregistered",
     lambda t: _sub(t, DRV, '"k8n", "k8nx", ', '"k8nx", '),
     "k8n is not a registered drive scenario"),
    ("r2-callback-invoked-not-pressed",
     lambda t: _sub(t, DRV, "yield return ClickHandler.DriveGesture(c.Press.transform, p, p, 0.3f, c.Repaint, () => DrvUgui(c.Press), uguiFirst: true);",
                    "c.Repaint(); ch.onClick(); yield return 0f;"),
     "DrvRealControl does not press through ClickHandler.DriveGesture"),
    ("r3-side-pressed-while-seated",
     lambda t: _sub(t, DRV, '            if (ovtSeatedPainted || !string.IsNullOrEmpty(ApiClient.OvtLobby.OpenLobbyId)) return new DrvRealCase { Refused = "seated in a 1v2 lobby: Side would send a prefs PATCH" };\n', ''),
     "DrvOvtSideCase does not refuse a seated account before its first write"),
    ("r4-tab-switched",
     lambda t: _sub(t, DRV, "            panel.SetActive(true);\n            try\n", "            SwitchTab(tab);\n            panel.SetActive(true);\n            try\n"),
     "DrvRealControl switches the tab"),
    ("r5-page-not-put-back",
     lambda t: _sub(t, DRV, "                    lbPage = page0;\n", ""),
     "DrvLbPagerCase does not put back lbPage"),
    ("r6-not-driven-control-named",
     lambda t: _sub(t, DRV, "                Press = ovtSideBtn,\n", "                Press = ovtLobbyCreateBtn,\n"),
     "the drive names the not-driven ovtLobbyCreateBtn"),
    ("r7-pager-press-sends",
     lambda t: _sub(t, N, "()=>{lbPage=lbPagePainted+1;dirty=true;}", "()=>{lbPage=lbPagePainted+1;ApiClient.FetchLeaderboard();dirty=true;}"),
     "lbNext's press calls ApiClient.FetchLeaderboard"),
    ("r8-side-patch-unguarded",
     lambda t: _sub(t, N, "                    if(ovtSeatedPainted)\n                        ApiClient.OvtLobbyPrefsSide(ovtPreferredSide);",
                    "                        ApiClient.OvtLobbyPrefsSide(ovtPreferredSide);"),
     "ovtSideBtn's press calls ApiClient.OvtLobbyPrefsSide outside if(ovtSeatedPainted)"),
    ("r9-verdict-either-way",
     lambda t: _sub(t, DRV, 'bool good = want == 1 ? (hits == 1 && why == null && moved == 1) : (hits == 0 && why == "display" && moved == 0);',
                    'bool good = (hits == 1 && why == null) || (hits == 0 && why == "display");'),
     "DrvRealControl: the verdict is not one outcome per scenario"),
    ("r10-repainted-scenario-wants-once",
     lambda t: _sub(t, DRV, '"k8nx", "leaderboard Next (lbNext) with the page repainted 2/4 -> 3/4", 1, 0,',
                    '"k8nx", "leaderboard Next (lbNext) with the page repainted 2/4 -> 3/4", 1, 1,'),
     "k8nx does not press lbNext on tab 1 wanting 0"),
    ("r11-repaint-text-not-put-back",
     lambda t: _sub(t, DRV, '                    UIFactory.SetTextRaw(txtLBCount, cntTxt0 ?? "");\n', ""),
     "DrvLbPagerCase does not put back the text of txtLBCount"),
    ("r12-panel-left-shown",
     lambda t: _sub(t, DRV, "finally { if (scrollBack != null) scrollBack(); panel.SetActive(false); c.PutBack(); }", "finally { c.PutBack(); }"),
     "DrvRealControl does not put back the panel, the scroll and the case in a finally"),
    ("r13-team-request-in-the-drive",
     lambda t: _sub(t, DRV, "                teamLobbyPrefTeam = 0; teamPrefPainted = 0;\n",
                    "                teamLobbyPrefTeam = 0; teamPrefPainted = 0; ApiClient.TeamLobbyPrefs(0);\n"),
     "DrvTeamPrefCase calls ApiClient.TeamLobbyPrefs"),
)


@pytest.mark.parametrize("case", REAL_CONTROL_NEGATIVES, ids=[c[0] for c in REAL_CONTROL_NEGATIVES])
def test_l1_real_control_negative_is_named(case):
    cid, mutate, want = case
    mutated = mutate(TEXTS)
    assert mutated != TEXTS, cid
    probs = real_control_problems(mutated)
    assert any(want in p for p in probs), (cid, probs)


# -- client fold fix 1 (M8): the G witnesses count, beside the final value -------------------------

SD = "NativeUI.SettingsDrive.cs"
M8_CASES = {"G6": (1, 1), "G10": (1, 1), "G11": (1, 1), "G7": (0, 0), "G12": (0, 0), "G13": (0, 0)}


def _m8_method(text, name):
    """The summary and the body of DriveGn, the body read by braces (these bodies hold no brace in a literal)."""
    sig = "private static IEnumerator Drive%s()" % name
    at = text.find(sig)
    if at < 0 or text.count(sig) != 1:
        return None, None
    doc = text[text.rfind("/// <summary>", 0, at):at]
    i = text.index("{", at)
    depth, j = 0, i
    while j < len(text):
        depth += {"{": 1, "}": -1}.get(text[j], 0)
        if depth == 0:
            break
        j += 1
    return doc, text[i:j + 1]


def m8_problems(texts):
    out = []
    sd = texts.get(SD, "")
    cls = sd[sd.find("private sealed class DrvCounts"):]
    for want in ("ch.onClick = () => { c.Calls++; if (real != null) real(); };", "c.Writes++;",
                 "Plugin.ConfigFileForLevers.SettingChanged += c._onWrite;",
                 "Plugin.ConfigFileForLevers.SettingChanged -= _onWrite;",
                 "foreach (var kv in _swapped) if (kv.Key != null) kv.Key.onClick = kv.Value;",
                 "return Calls == calls && Writes == writes;"):
        if "private sealed class DrvCounts" not in sd or want not in cls:
            out.append("DrvCounts lacks %r" % want)
    for name, (calls, writes) in sorted(M8_CASES.items()):
        doc, body = _m8_method(sd, name)
        if body is None:
            out.append("%s: no single DriveG method" % name)
            continue
        watch, drive = body.find("var n = DrvCounts.Watch("), body.find("ClickHandler.Drive")
        stop, ok = body.find("finally { n.Stop(); }"), body.find("DrvOk(")
        are = "n.Are(%d, %d)) DrvOk(" % (calls, writes)
        if body.count("var n = DrvCounts.Watch(") != 1 or body.count("finally { n.Stop(); }") != 1:
            out.append("%s: not one watch stopped in a finally" % name)
        elif not (0 <= watch < drive < stop < ok):
            out.append("%s: the watch does not span the gesture, or stops after the verdict" % name)
        if body.count(are) != 1 or body.count("DrvOk(") != 1:
            out.append("%s: the verdict does not assert %d callback call(s) and %d config write(s)" % (name, calls, writes))
        if calls and not ("callback once" in doc and "config once" in doc):
            out.append("%s: the summary claims one activation without naming the counts that prove it" % name)
        if "toggles exactly once" in doc or "toggles it exactly once" in doc:
            out.append("%s: the summary keeps the unproved 'exactly once'" % name)
    return out


M8_MUTANTS = (
    ("g6-final-value-only", lambda t: _sub(t, SD, "n.Are(1, 1)) DrvOk(\"G6", ") DrvOk(\"G6"),
     "G6: the verdict does not assert"),
    ("g12-final-value-only", lambda t: _sub(t, SD, "n.Are(0, 0)) DrvOk(\"G12", ") DrvOk(\"G12"),
     "G12: the verdict does not assert"),
    ("writes-not-counted", lambda t: _sub(t, SD, "                    c.Writes++;\n", ""),
     "DrvCounts lacks 'c.Writes++;'"),
    ("calls-not-counted", lambda t: _sub(t, SD, "{ c.Calls++; if (real != null) real(); }", "{ if (real != null) real(); }"),
     "DrvCounts lacks"),
    ("g11-watch-after-the-press", lambda t: _sub(t, SD,
     "            var n = DrvCounts.Watch(r);\n            bool ran;\n            try\n            {\n"
     "                ran = ClickHandler.DriveButtonFrame(false, () => DrvUgui(r.Row));\n",
     "            bool ran;\n            ran = ClickHandler.DriveButtonFrame(false, () => DrvUgui(r.Row));\n"
     "            var n = DrvCounts.Watch(r);\n            try\n            {\n"),
     "G11: the watch does not span the gesture"),
)


def test_m8_each_g_witness_asserts_its_counts_beside_the_value():
    assert m8_problems(TEXTS) == []


@pytest.mark.parametrize("case", M8_MUTANTS, ids=[c[0] for c in M8_MUTANTS])
def test_m8_a_witness_on_its_final_value_alone_reds(case):
    cid, mutate, want = case
    probs = m8_problems(mutate(TEXTS))
    assert any(p.startswith(want) for p in probs), (cid, probs)


def test_m8_control_a_comment_changes_nothing():
    t = _sub(TEXTS, SD, "        private sealed class DrvCounts\n", "        // control\n        private sealed class DrvCounts\n")
    assert m8_problems(t) == []

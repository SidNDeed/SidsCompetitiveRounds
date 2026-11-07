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
    if ub is None or "bool down=Input.GetMouseButtonDown(0),up=Input.GetMouseButtonUp(0);" not in ub \
            or "if(down)GesturePress(mp);" not in ub or "if(up)GestureRelease(mp);" not in ub \
            or "GestureTrack(mp);" not in ub or re.search(r"\bonClick\s*(?:\.\s*Invoke\s*)?\(", ub):
        bad("G5-update", "ClickHandler.Update does not record the press on the down edge and release on the up edge")
    pb = inner("Press")
    if pb is None or re.search(r"\bonClick\b", pb) or "pressed = true; pressPos = mp;" not in pb \
            or "if (!Eligible(mp)) return;" not in pb:
        bad("G5-press", "GesturePress invokes, or does not record an eligible press")
    relb = inner("Release")
    if relb is None or "bool click = pressed && !dragged;" not in relb \
            or "if (click && Eligible(mp)) onClick.Invoke();" not in relb:
        bad("G5-release", "GestureRelease does not invoke once for an undragged, eligible press")
    if len(re.findall(r"\bonClick\s*\.\s*Invoke\s*\(", ch)) > 1 or re.search(r"\bonClick\s*\(\s*\)", ch):
        bad("G5-once", "the ClickHandler class invokes onClick at more than the one release site")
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
    if fb is None or fb.count("ClickGuard.Claim(go)") != 2 or re.search(r"ClickGuard\.Claim\((?!go\))", fb):
        bad("G8-factory", "CreateButton does not claim its own GameObject's key on both paths")
    if len(re.findall(SIG["AddClick"], nui)) != 1:
        bad("G8-factory", "AddClick has more than one overload")
    else:
        ab = span(nui, SIG["AddClick"])
        if ab is None or "var gk=go;" not in ab or ab.count("ClickGuard.Claim(gk)") != 2 \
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
     ["G5-press", "G5-release"]),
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


@pytest.mark.parametrize("case", MUTANTS, ids=[m[0] for m in MUTANTS])
def test_ask10_each_mutation_gives_its_exact_diagnostic_set(case):
    cid, mutate, expected = case
    mutated = mutate(TEXTS)
    assert mutated != TEXTS, cid
    assert codes(check(mutated)) == sorted(expected), (cid, check(mutated))

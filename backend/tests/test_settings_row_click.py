"""Ask item 10 (4 Nov batch): the settings rows lose the "?" button and the
whole line becomes the click target, the control staying on the right.

A source-level check in the style of test_settings_controls_keyset.py. It
pins, against plugin/*.cs:

* no "_q" cell is built anywhere, and nothing still reaches for the retired
  help button (SettingsRowRec.Help, SettingsHelpClicked);
* SettingsNewRow wires the row click exactly once, through
  SettingsWireRowClick, whose one AddClick on the row claims the row's
  shared ClickKey and yields to the controls inside the row;
* every control constructor (switch track, segments, dropdown face, action
  and disclosure glyphs, the three keybind buttons, the delete row's
  buttons) claims that same key, so one physical click fires once;
* the row-click handler selects the row (SettingsSelectRec) before any
  primary action, and a segmented row only selects: no segment is picked;
* the factory halves the key rides on: the keyed AddClick claims the given
  key on both its paths and hands the yield flag to the poller, CreateButton
  claims its guard key on both paths, and the poller skips a click that
  lands on a child control while the flag is set.

Each mutation (#391) must turn the check red: the row click removed; a
second, unshared key on the row; the "?" button restored; the segmented
row given a primary action; one control left on its own key.
"""
from __future__ import annotations

import io
import os
import re
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
FILES = ("NativeUI.cs", "NativeUI.Settings.cs", "NativeUI.Keybinds.cs", "NativeUI.SettingsDrive.cs")


def read_tree(root):
    plugin = os.path.join(str(root), "plugin")
    out = {}
    for n in sorted(os.listdir(plugin)):
        if n.endswith(".cs"):
            out[n] = io.open(os.path.join(plugin, n), encoding="utf-8", newline="").read().replace("\r\n", "\n")
    return out


def body(src, signature):
    """The text between the braces of the one method whose signature
    matches (a regex); None when absent or ambiguous. String and char
    literals are skipped while counting braces."""
    hits = list(re.finditer(signature, src))
    if len(hits) != 1:
        return None
    i = src.index("{", hits[0].end())
    depth, j, n = 0, i, len(src)
    while j < n:
        ch = src[j]
        if ch == '"':
            j += 1
            while j < n and src[j] != '"':
                j += 2 if src[j] == "\\" else 1
        elif ch == "'":
            j += 1
            while j < n and src[j] != "'":
                j += 2 if src[j] == "\\" else 1
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return src[i + 1:j]
        j += 1
    return None


def calls(text, name):
    """Each call `name(` in text with its full argument text."""
    out = []
    for m in re.finditer(r"\b%s\s*\(" % re.escape(name), text):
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


def last_arg(args):
    depth, cur, parts = 0, "", []
    for ch in args:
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
    return re.sub(r"\s+", " ", parts[-1]).strip()


CONTROLS = (
    # (file, method signature, factory call, expected key expression, expected count)
    ("NativeUI.Settings.cs", r"internal static GameObject SettingsSwitch\(", "UIFactory.AddClick", "rec.ClickKey", 1),
    ("NativeUI.Settings.cs", r"internal static GameObject SettingsSegmented\(", "UIFactory.CreateButton", "rec.ClickKey", 1),
    ("NativeUI.Settings.cs", r"internal static GameObject SettingsDropdown\(", "UIFactory.CreateButton", "rec.ClickKey", 1),
    ("NativeUI.Settings.cs", r"internal static GameObject SettingsAction\(", "UIFactory.CreateButton", "rec.ClickKey", 1),
    ("NativeUI.Settings.cs", r"internal static GameObject SettingsDisclosure\(", "UIFactory.CreateButton", "rec.ClickKey", 1),
    ("NativeUI.Settings.cs", r"internal static GameObject SettingsDestructive\(", "UIFactory.CreateButton", "sdr != null ? sdr.ClickKey : null", 1),
    ("NativeUI.Keybinds.cs", r"private static GameObject SettingsKeybind\(Transform parent, int row\)", "UIFactory.CreateButton", "rec.ClickKey", 3),
)


def check(texts):
    """Problems found; an empty list is green."""
    p = []
    st = texts.get("NativeUI.Settings.cs", "")
    nui = texts.get("NativeUI.cs", "")

    # 1. the "?" button is gone everywhere
    for name, src in sorted(texts.items()):
        if '"_q"' in src:
            p.append("%s builds or names a _q cell" % name)
        if re.search(r"\bSettingsHelpClicked\b", src):
            p.append("%s still has SettingsHelpClicked" % name)
        if name.startswith("NativeUI.Settings") and re.search(r"\.Help\b|\bHelp\s*=", src):
            p.append("%s still reaches SettingsRowRec.Help" % name)
    if re.search(r"internal GameObject [^;]*\bHelp\b", st):
        p.append("SettingsRowRec still declares Help")

    # 2. SettingsNewRow wires the row click once, with the row's shared key
    nb = body(st, r"private static SettingsRowRec SettingsNewRow\(Transform parent, string key, SettingsKind kind, string desc\)")
    if nb is None:
        p.append("SettingsNewRow not found")
    elif len(re.findall(r"\bSettingsWireRowClick\s*\(\s*rec\s*\)\s*;", nb)) != 1:
        p.append("SettingsNewRow does not call SettingsWireRowClick(rec) exactly once")
    wb = body(st, r"private static void SettingsWireRowClick\(SettingsRowRec rec\)")
    if wb is None:
        p.append("SettingsWireRowClick not found")
    else:
        adds = calls(wb, "UIFactory.AddClick")
        if len(adds) != 1:
            p.append("SettingsWireRowClick has %d AddClick calls, want 1" % len(adds))
        else:
            a = re.sub(r"\s+", " ", adds[0])
            if not re.match(r"rec\.Row, \(\) => SettingsRowClicked\(rec\), rec\.ClickKey, yieldToChildControls: true$", a):
                p.append("the row's AddClick is not (rec.Row, () => SettingsRowClicked(rec), rec.ClickKey, yieldToChildControls: true): %s" % a)
    rows_wired = sum(len(re.findall(r"\bAddClick\s*\(\s*(?:rec|grp|r)\.Row\b", s)) for s in texts.values())
    if rows_wired != 1:
        p.append("%d AddClick calls on a settings row across the plugin, want exactly 1" % rows_wired)
    if not re.search(r"settingsByKey\[\"SDR\"\] = grp;\s*SettingsWireRowClick\(grp\);", st):
        p.append("the delete row's group record is not wired with SettingsWireRowClick(grp)")

    # 3. every control constructor claims the same key
    for fname, sig, factory, key, count in CONTROLS:
        b = body(texts.get(fname, ""), sig)
        if b is None:
            p.append("%s: %s not found" % (fname, sig))
            continue
        cs = calls(b, factory)
        keyed = [c for c in cs if last_arg(c) == key]
        if len(cs) != count or len(keyed) != count:
            p.append("%s %s: %d of %d %s calls claim %s, want %d of %d" % (fname, sig, len(keyed), len(cs), factory, key, count, count))

    # 4. the row-click handler: select first; segmented selects only
    rb = body(st, r"private static void SettingsRowClicked\(SettingsRowRec rec\)")
    if rb is None:
        p.append("SettingsRowClicked not found")
    else:
        sel = rb.find("SettingsSelectRec(rec);")
        sw = rb.find("switch (rec.Kind)")
        if sel < 0 or (sw >= 0 and sel > sw):
            p.append("SettingsRowClicked does not call SettingsSelectRec(rec) before the primary action")
        if re.search(r"SettingsKind\.Segmented|SettingsPickValue|rec\.Pick\b|SettingsKind\.Keybind|SettingsKind\.Slider|SettingsKind\.Destructive", rb):
            p.append("SettingsRowClicked gives a select-only kind (segmented, slider, keybind, delete) an action")
        for kind, act in (("Switch", r"rec\.Toggle\(\)"), ("Dropdown", r"SettingsOpenDropdown\(rec\)"),
                          ("Action", r"rec\.Act\(\)"), ("Disclosure", r"rec\.Toggle\(\)")):
            if not re.search(r"case SettingsKind\.%s:[^\n]*%s" % (kind, act), rb):
                p.append("SettingsRowClicked: %s does not perform its primary action" % kind)

    # 5. the factory halves
    ab = body(nui, r"public static void AddClick\(GameObject go,UnityEngine\.Events\.UnityAction onClick,object guardKey,bool yieldToChildControls=false\)")
    if ab is None:
        p.append("the keyed AddClick overload not found")
    else:
        if ab.count("ClickGuard.Claim(gk)") != 2 or "ClickGuard.Claim(go)" in ab:
            p.append("the keyed AddClick does not claim its guard key on both paths")
        if "ch.yieldToChildControls=yieldToChildControls;" not in ab:
            p.append("the keyed AddClick does not hand the yield flag to the poller")
    cb = body(nui, r"public static GameObject CreateButton\(string name,Transform parent,string label,float fontSize,Color textColor,Color bgColor,UnityEngine\.Events\.UnityAction onClick,Vector2\? sizeDelta=null,object guardKey=null\)")
    if cb is None:
        p.append("CreateButton with a guard key not found")
    elif cb.count("ClickGuard.Claim(gk??go)") != 2 or "ClickGuard.Claim(go)" in cb:
        p.append("CreateButton does not claim its guard key on both paths")
    if "&&!(yieldToChildControls&&OverChildControl(mp)))onClick.Invoke();" not in nui:
        p.append("the ClickHandler poller does not yield to child controls")
    return p


TEXTS = read_tree(REPO)


def _sub(texts, name, old, new):
    t = dict(texts)
    assert t[name].count(old) == 1, (name, old[:70], t[name].count(old))
    t[name] = t[name].replace(old, new)
    return t


MUTANTS = (
    ("M1-row-click-removed",
     lambda t: _sub(t, "NativeUI.Settings.cs", "            SettingsWireRowClick(rec);\n            return rec;", "            return rec;"),
     "SettingsWireRowClick(rec) exactly once"),
    ("M2-second-unshared-key-on-the-row",
     lambda t: _sub(t, "NativeUI.Settings.cs",
                    "            UIFactory.AddClick(rec.Row, () => SettingsRowClicked(rec), rec.ClickKey, yieldToChildControls: true);\n",
                    "            UIFactory.AddClick(rec.Row, () => SettingsRowClicked(rec), rec.ClickKey, yieldToChildControls: true);\n"
                    "            UIFactory.AddClick(rec.Row, () => SettingsRowClicked(rec));\n"),
     "AddClick calls"),
    ("M2b-row-on-its-own-key",
     lambda t: _sub(t, "NativeUI.Settings.cs", "() => SettingsRowClicked(rec), rec.ClickKey,", "() => SettingsRowClicked(rec), rec.Row,"),
     "the row's AddClick is not"),
    ("M3-help-button-restored",
     lambda t: _sub(t, "NativeUI.Settings.cs",
                    "        private static object SettingsDecorateRow(GameObject row, string key)\n        {\n",
                    "        private static object SettingsDecorateRow(GameObject row, string key)\n        {\n"
                    "            var q = UIFactory.CreateButton(key + \"_q\", row.transform, \"\", 14f, C_WHITE, C_BTN,\n"
                    "                () => SettingsSelectRec(settingsByKey[key]), new Vector2(26, 26));\n"),
     "builds or names a _q cell"),
    ("M4-segmented-given-the-primary-action",
     lambda t: _sub(t, "NativeUI.Settings.cs",
                    "                case SettingsKind.Dropdown: SettingsOpenDropdown(rec); break;\n",
                    "                case SettingsKind.Dropdown: SettingsOpenDropdown(rec); break;\n"
                    "                case SettingsKind.Segmented: if (rec.Ids != null && rec.Ids.Length > 0) SettingsPickValue(rec, rec.Ids[0]); break;\n"),
     "select-only kind"),
    ("M5-a-control-on-its-own-key",
     lambda t: _sub(t, "NativeUI.Settings.cs",
                    "() => { SettingsSelectRec(rec); SettingsPickValue(rec, id); }, new Vector2(150, 24), rec.ClickKey);",
                    "() => { SettingsSelectRec(rec); SettingsPickValue(rec, id); }, new Vector2(150, 24));"),
     "SettingsSegmented"),
    ("M6-select-dropped-from-the-row-click",
     lambda t: _sub(t, "NativeUI.Settings.cs",
                    "            SettingsSelectRec(rec);\n            SettingsRenderPane();\n            switch (rec.Kind)",
                    "            SettingsRenderPane();\n            switch (rec.Kind)"),
     "SettingsSelectRec(rec) before"),
    ("M7-poller-does-not-yield",
     lambda t: _sub(t, "NativeUI.cs", "&&!(yieldToChildControls&&OverChildControl(mp)))onClick.Invoke();", ")onClick.Invoke();"),
     "does not yield"),
)


def test_ask10_the_row_click_contract_holds_on_this_tree():
    assert check(TEXTS) == []


@pytest.mark.parametrize("case", MUTANTS, ids=[m[0] for m in MUTANTS])
def test_ask10_each_mutation_turns_the_check_red(case):
    cid, mutate, needle = case
    mutated = mutate(TEXTS)
    assert mutated != TEXTS, cid
    problems = check(mutated)
    assert problems and any(needle in x for x in problems), (cid, problems)

"""CLIENT-FOLD-4-FIX2 M5: one rule decides each Escape for every surface that
stands over the overlay page, the player report form and the admin report
viewer included; the topmost surface closes alone, and the page closes only on
a press that no surface takes.

The census is generated from the OPERATION, not from a list of handlers: every
read of the Escape key in plugin/ (each `KeyCode.Escape` in code, and each call
of NativeUI.EscDown, Tick's key read). Each site is classified by what its
source shows:
  - RULE: the page's one read of the key (NativeUI.EscDown, called once, from
    Tick, in the branch that asks CompetitiveUI.ConsumePromptEscape and closes
    the page only when no surface took the press);
  - DEFERS: an IMGUI Escape branch of a surface that is a target of the one rule
    (its open flag in CompetitiveUI.EscapeOpen, its line in
    OverlayRules.EscapeCloses, its case in ConsumePromptEscape) and whose
    condition does nothing in a frame whose Escape Tick took
    (OverlayInputGate.EscapeConsumedThisFrame);
  - OUTSIDE: a branch that is never live while the overlay is open, by a source
    assertion of its own (the ban page, which the overlay never stands beside;
    the spectator menu, which yields while the overlay is open).
Any other site is red. The claims run three ways by _source_claims.py's
machinery (tree green, mutation red, control green), each mutation named
(M-M5-<k>) for the fold's mutant runner. The rule's order itself is executed by
the client rules harness (suite "overlay", the escape cases).
"""
import re

import pytest

from _source_claims import CsParseError, _body, _check, _code, _masked, _replace, _replace_within, _tree  # noqa: F401  (_tree: the mutant runner)
from test_client_fold_fix1 import BA, CU, NU, OR, _comment_in, _in, _m, _once, _order, _plugin

MAIL, SRV, PRU, BUI, SPEC, DRIVE = ("MailUI.cs", "SessionReportView.cs", "PlayerReportUI.cs", "BanUI.cs",
                                    "SpectatorHud.cs", "NativeUI.SettingsDrive.cs")
GATE = "!OverlayInputGate.EscapeConsumedThisFrame"
OPERATION = re.compile(r"\bKeyCode\.Escape\b|\bEscDown\(\)")
SIG = re.compile(r"^ {8}(?:(?:public|private|internal|protected|static|override|unsafe|new)\s+)+[\w<>\[\],.?]+(?:\s+[\w<>\[\],.?]+)*?\s+(\w+)\s*\([^;{]*$",
                 re.M)

CONSUME = "public static bool ConsumePromptEscape()"
ESC_OPEN = "private static EscapeTarget EscapeOpen()"
ESC_RULE = "internal static EscapeTarget EscapeCloses(EscapeTarget open)"
TICK = "public static void Tick()"
OPEN = "public static void Open()"
ESC_DOWN = "private static bool EscDown()"
TICK_READ = "if(EscDown()){EscConsumedFrame=Time.frameCount;bool took=false;try{took=CompetitiveUI.ConsumePromptEscape();}catch{}if(!took)Close();return;}"
CONTROL = _comment_in(CU, "            return false;\n        }\n\n        private static void DrawConfirm()")

# The surface each IMGUI Escape branch belongs to: (file, method) -> (rule target,
# the open flag as EscapeOpen reads it). Checked against the source, never trusted.
TARGET_OF = {
    (CU, "DrawCustomBetPrompt"): ("CustomBetPrompt", "NativeUI.CustomBetPromptOpen"),
    (CU, "DrawLfpPrompt"): ("LfpPrompt", "NativeUI.LfpPromptOpen"),
    (CU, "DrawBugReportAdminViewer"): ("BugAdminViewer", "bugAdminOpen"),
    (CU, "DrawConfirm"): ("Confirm", "confirmOpen"),
    (CU, "DrawArtistPicker"): ("ArtistPicker", "artistPickerOpen"),
    (CU, "DrawPlayerSearch"): ("PlayerSearch", "playerSearchOpen"),
    (CU, "DrawCosmeticTestPreview"): ("CosmeticTest", "cosTestOpen"),
    (CU, "DrawCosmeticReview"): ("CosmeticReview", "cosReviewOpen"),
    (CU, "DrawCosmeticReleaseQueue"): ("ReleaseQueue", "cosReleaseOpen"),
    (CU, "DrawFlagEvidence"): ("FlagEvidence", "flagEvidenceOpen"),
    (CU, "DrawArtistInput"): ("ArtistInput", "artistPromptOpen"),
    (CU, "DrawAdminPrompt"): ("AdminPrompt", "adminPromptOpen"),
    (CU, "DrawBugReportModal"): ("BugReport", "bugModalOpen"),
    (CU, "DrawLogViewerModal"): ("LogViewer", "logViewerOpen"),
    (CU, "DrawChatInput"): ("ChatInput", "chatInputOpen"),
    (CU, "DrawDanceWheel"): ("DanceWheel", "danceWheelOpen"),
    (CU, "DrawQuickChat"): ("QuickChat", "quickChatOpen"),
    (MAIL, "DrawReportModal"): ("MailReport", "MailUI.ModalOpen"),
    (PRU, "Draw"): ("ReportForm", "PlayerReportUI.FormOpen"),
    (PRU, "DrawAdmin"): ("ReportViewer", "PlayerReportUI.ViewerOpen"),
    (SRV, "HandleKey"): ("SessionReport", "SessionReportView.Active"),
    (BA, "Draw"): ("BanWindow", "BanAdminUI.AnyOpen"),
}

# The surfaces the rule closes that have no IMGUI Escape branch of their own.
RULE_ONLY = {"Capture", "LangPrompt", "CardPreview", "InfoPopup", "ListPicker", "TournBetsPopup", "RecentTournPopup",
             "UtilityPopup", "ProfileCard",
             # CLIENT-FOLD-6 FIX 1 M4: the binder's uGUI surfaces (no IMGUI Escape branch of their own)
             "BinderCard", "BinderConfirm", "BinderPlayerList"}
NEW_TARGETS = ("SessionReport", "MailReport", "AdminPrompt", "CustomBetPrompt", "LfpPrompt", "LogViewer", "CosmeticTest",
               "CosmeticReview", "ReleaseQueue", "FlagEvidence", "BugAdminViewer", "ReportViewer", "ReportForm", "BugReport",
               "ChatInput", "QuickChat", "DanceWheel", "LangPrompt", "CardPreview", "InfoPopup", "ListPicker",
               "TournBetsPopup", "RecentTournPopup", "UtilityPopup", "ProfileCard")


def _flat(t):
    return re.sub(r"\s+", "", t)


class _Mask(object):
    """Masks each text once per run: the tree's files through _source_claims'
    memo, a mutated copy here (it is masked afresh for every run otherwise)."""

    def __init__(self):
        self._seen = {}

    def __call__(self, text):
        k = id(text)
        if k not in self._seen:
            self._seen[k] = (text, _masked(text))
        return self._seen[k][1]


def _close(masked, ob):
    depth = 0
    for i in range(ob, len(masked)):
        if masked[i] == "{":
            depth += 1
        elif masked[i] == "}":
            depth -= 1
            if depth == 0:
                return i
    return None


def _cut(text, sig, mk):
    """The comment-stripped block after `sig` when `sig` stands once, else ""."""
    masked = mk(text)
    at = [m.start() for m in re.finditer(re.escape(sig), masked)]
    if len(at) != 1:
        return ""
    ob = masked.find("{", at[0] + len(sig))
    end = _close(masked, ob) if ob != -1 else None
    return _code(text[ob:end + 1]) if end is not None else ""


def _sites(src, mk):
    """Every read of the Escape key in plugin/: (file, method, signature, line no, line)."""
    out = []
    for f, text in _plugin(src):
        # masking only blanks text, so a file whose raw text holds neither
        # spelling holds no site; the rest are masked and searched
        if "KeyCode.Escape" not in text and "EscDown" not in text:
            continue
        masked = mk(text)
        assert len(masked) == len(text), "offsets moved in " + f
        sigs = list(SIG.finditer(masked))
        for m in OPERATION.finditer(masked):
            a = masked.rfind("\n", 0, m.start()) + 1
            b = masked.find("\n", m.start())
            line = _code(text[a:b]).strip()
            if m.group(0) == "EscDown()" and re.match(r"(?:private|internal|public)\s+static\s+bool\s+EscDown\(\)", line):
                continue   # the definition, not a read
            name, sig = "?", "?"
            for s in reversed([s for s in sigs if s.start() < m.start()]):
                ob = masked.find("{", s.end() - 1)
                end = _close(masked, ob) if ob != -1 else None
                if end is not None and ob < m.start() < end:
                    name, sig = s.group(1), text[s.start():s.end()].strip()
                    break
            out.append((f, name, sig, masked.count("\n", 0, m.start()) + 1, line))
    return out


def _parts(src, mk):
    """Every span the claims read, cut once per run."""
    return {
        "open": _flat(_cut(src[CU], ESC_OPEN, mk)),
        "rule": _cut(src[OR], ESC_RULE, mk),
        "consume": _cut(src[CU], CONSUME, mk),
        "tick": _cut(src[NU], TICK, mk),
        "down": _cut(src[DRIVE], ESC_DOWN, mk),
        "nu_open": _cut(src[NU], OPEN, mk),
        "ban_page": _cut(src[BUI], "internal static void DrawPage()", mk),
        "spec": _cut(src[SPEC], "internal static void Draw()", mk),
        "enum": _cut(src[OR], "internal enum EscapeTarget", mk),
    }


def _in_rule(p, target, flag):
    """The target is in the one rule: read, ordered and acted on."""
    esc_open, rule, consume = p["open"], p["rule"], p["consume"]
    if ("Esc(%s,EscapeTarget.%s)" % (flag, target)) not in esc_open and flag is not None:
        return False
    if flag is None and (",EscapeTarget.%s)" % target) not in esc_open:
        return False
    if rule.count("if (On(open, EscapeTarget.%s)) return EscapeTarget.%s;" % (target, target)) != 1:
        return False
    m = re.search(r"case EscapeTarget\.%s:(.*?)(?=case EscapeTarget\.|\}\s*return false;)" % target, consume, re.S)
    return bool(m) and m.group(1).strip() != "return false;"


def _rule_place(p):
    tick, down, consume = p["tick"], p["down"], p["consume"]
    return (tick.count("EscDown()") == 1 and TICK_READ in tick
            and "return settingsDriveEscFrame == Time.frameCount || Input.GetKeyDown(KeyCode.Escape);" in down
            and consume.count("OverlayRules.EscapeCloses(EscapeOpen())") == 1)


def _outside(p, f, name):
    """A source assertion that the branch is never live while the overlay is open."""
    if (f, name) == (BUI, "DrawPage"):
        # the ban page is drawn only while the account is locked; the overlay
        # opens the ban page instead of itself then, and Tick closes it
        page = p["ban_page"]
        guard = page.find("if (!BanState.Locked) { ClosePage(); return; }")
        return (0 <= guard < page.find("KeyCode.Escape")
                and "if(BanState.Locked){try{EnsureOverlayCanvas();}catch{}BanUI.ShowPage();return;}" in p["nu_open"]
                and "if(BanState.Locked){deleteArmed=false;if(isOpen){Close();return;}}" in _flat(p["tick"]))
    if (f, name) == (SPEC, "Draw"):
        # the spectator menu's branch yields while the overlay is open
        body = p["spec"]
        at = body.find("KeyCode.Escape")
        rest = body[at:]
        y, g = rest.find("|| NativeUI.IsOpen"), rest.find("if (!yield)")
        return at != -1 and 0 <= y < g
    return False


def _classify(src, p=None, mk=None):
    mk = mk or _Mask()
    p = p or _parts(src, mk)
    rows = []
    for f, name, sig, n, line in _sites(src, mk):
        if (f, name) in ((DRIVE, "EscDown"), (NU, "Tick")) and _rule_place(p):
            cls = "RULE"
        elif _outside(p, f, name):
            cls = "OUTSIDE"
        elif GATE in line and (f, name) in TARGET_OF and _in_rule(p, *TARGET_OF[(f, name)]):
            cls = "DEFERS"
        else:
            cls = "UNCLASSIFIED"
        rows.append((cls, f, name, sig, n, line))
    return rows


def _census(src):
    mk = _Mask()
    p = _parts(src, mk)
    rows = _classify(src, p, mk)
    bad = ["%s:%d %s: %s" % (f, n, name, line) for cls, f, name, _s, n, line in rows if cls == "UNCLASSIFIED"]
    assert not bad, "Escape handlers outside the one rule: " + " | ".join(bad)
    seen = {(f, name) for _c, f, name, _s, _n, _l in rows}
    stale = sorted("%s %s" % k for k in TARGET_OF if k not in seen)
    assert not stale, "a mapped handler is gone: %s" % stale
    assert sum(1 for r in rows if r[0] == "RULE") == 2, "the page reads Escape in more than one place"
    # every surface of the rule is complete: read, ordered and acted on
    members = re.findall(r"\b(\w+)\s*=\s*1L?\s*<<\s*\d+", p["enum"])   # FIX 1 M4: a long member is 1L << n
    assert len(members) == len(re.findall(r"<<", p["enum"])), "an enum member the census does not read"
    mapped = {t for t, _f in TARGET_OF.values()}
    assert set(members) == mapped | RULE_ONLY, "the rule's surfaces and the census disagree: %r" % sorted(set(members) ^ (mapped | RULE_ONLY))
    for t in members:
        flag = next((fl for tt, fl in TARGET_OF.values() if tt == t), None)
        assert _in_rule(p, t, flag), "the rule does not close " + t


def _counts(rows):
    out = {}
    for r in rows:
        out[r[0]] = out.get(r[0], 0) + 1
    return out


def test_m5_census_every_escape_handler_is_in_the_one_rule_defers_to_it_or_is_outside():
    src = _tree()
    _census(src)
    c = _counts(_classify(src))
    assert c.get("RULE") == 2 and c.get("DEFERS", 0) >= len(TARGET_OF) and c.get("OUTSIDE") == 2, c


PLANT = ("        private static bool plantedOpen;\n"
         "        private static void DrawPlantedWindow()\n"
         "        {\n"
         "            if (!plantedOpen) return;\n"
         "            if (!NativeUI.IsOpen) { plantedOpen = false; return; }\n"
         "            var ev = Event.current;\n"
         "            if (ev != null && ev.type == EventType.KeyDown && ev.keyCode == KeyCode.Escape%s) { plantedOpen = false; ev.Use(); return; }\n"
         "        }\n\n")
ANCHOR = "        private static void DrawConfirm()"


def test_m5_census_plant_a_new_escape_handler_over_the_page_goes_red():
    for mutation in (
            _m("M-M5-P1 a new window over the page with an Escape branch of its own",
               lambda s: _replace(s, CU, ANCHOR, PLANT % "" + ANCHOR)),
            _m("M-M5-P2 a new window that defers but is no target of the rule",
               lambda s: _replace(s, CU, ANCHOR, PLANT % (" && " + GATE) + ANCHOR)),
            _m("M-M5-P3 a second read of the key in Tick",
               lambda s: _replace(s, NU, TICK_READ, "if(EscDown()){}" + TICK_READ))):
        _check(_census, mutation, CONTROL)


def _drop_rule_line(t):
    line = "            if (On(open, EscapeTarget.%s)) return EscapeTarget.%s;\n" % (t, t)
    return lambda s: _replace(s, OR, line, "")


@pytest.mark.parametrize("target", NEW_TARGETS)
def test_m5_census_each_new_target_removed_from_the_rule_goes_red(target):
    _check(_census, _m("M-M5-R-%s the rule no longer closes %s" % (target, target), _drop_rule_line(target)), CONTROL)


def _defers_sites():
    return [(f, name, sig, line) for cls, f, name, sig, _n, line in _classify(_tree()) if cls == "DEFERS"]


@pytest.mark.parametrize("site", _defers_sites(), ids=lambda s: "%s-%s" % (s[0], s[1]))
def test_m5_census_each_defers_check_removed_goes_red(site):
    f, name, sig, line = site
    plain = line.replace(" && " + GATE, "").replace("if (" + GATE + ") ", "")
    assert plain != line

    def mutation(s):
        return _replace_within(s, f, sig, line, plain)
    _check(_census, _m("M-M5-D-%s-%s the branch acts on a press Tick took" % (f, name), mutation), CONTROL)


# -- the report form's and the viewer's steps -----------------------------------------

def _steps(src):
    pru = src[PRU]
    _in(_flat(_code(pru)), "internalstaticboolFormOpen{get{return_open;}}", "internalstaticboolViewerOpen{get{return_adminOpen;}}")
    _in(_body(pru, "internal static void CloseForm()"), "_open = false;")
    step = _body(pru, "internal static void EscapeStep()")
    _order(step, "switch (OverlayRules.ViewerEscapeStep(_logFor != null, _confirm.Length > 0))",
           "case ViewerStep.Log: _logFor = null; _logLines = null; break;",
           "case ViewerStep.Question: _confirm = \"\"; break;", "default: _adminOpen = false; break;")
    _order(_body(src[OR], "internal static ViewerStep ViewerEscapeStep(bool logShown, bool asking)"),
           "if (logShown) return ViewerStep.Log;", "if (asking) return ViewerStep.Question;", "return ViewerStep.Viewer;")
    _in(_body(pru, "internal static void Draw()"), "{ CloseForm(); ev.Use(); return; }")
    _once(_body(pru, "internal static void DrawAdmin()"), "EscapeStep();")
    consume = _body(src[CU], CONSUME)
    _in(consume, "case EscapeTarget.ReportViewer: PlayerReportUI.EscapeStep(); return true;",
        "case EscapeTarget.ReportForm: PlayerReportUI.CloseForm(); return true;")


def test_m5_the_report_form_and_the_viewer_step_once_per_press():
    for mutation in (
            _m("M-M5-S1 the rule's answer for the form closes nothing",
               lambda s: _replace(s, CU, "case EscapeTarget.ReportForm: PlayerReportUI.CloseForm(); return true;",
                                  "case EscapeTarget.ReportForm: return true;")),
            _m("M-M5-S2 the form's close leaves the form open",
               lambda s: _replace_within(s, PRU, "internal static void CloseForm()", "_open = false;", "")),
            _m("M-M5-S3 the viewer's log step leaves the log",
               lambda s: _replace(s, PRU, "case ViewerStep.Log: _logFor = null; _logLines = null; break;", "case ViewerStep.Log: break;")),
            _m("M-M5-S4 the viewer asks the question away before the log",
               lambda s: _replace(s, OR, "            if (logShown) return ViewerStep.Log;\n            if (asking) return ViewerStep.Question;\n",
                                  "            if (asking) return ViewerStep.Question;\n            if (logShown) return ViewerStep.Log;\n")),
            _m("M-M5-S5 the rule's answer for the viewer takes no step",
               lambda s: _replace(s, CU, "case EscapeTarget.ReportViewer: PlayerReportUI.EscapeStep(); return true;",
                                  "case EscapeTarget.ReportViewer: return true;")),
            _m("M-M5-S6 the viewer's own branch closes the viewer whole",
               lambda s: _replace_within(s, PRU, "internal static void DrawAdmin()", "EscapeStep();", "_adminOpen = false;"))):
        _check(_steps, mutation, CONTROL)

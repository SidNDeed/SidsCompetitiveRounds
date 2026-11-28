"""Fold fix 1 (F5): the surfaces that own the input, and the one rule that says
which click handlers act under them.

While a surface owns the input (ClickHandler.ModalBlockInput) every handler asks
InputSurfaceRules.Acts, the press, the release and the Submit alike. The rule is
executed by the client rules harness (suite "inputsurface"); here is what it is
asked over: every uGUI term of CompetitiveUI's predicates has its InputSurface on
its root, by name, so a new surface without one is red.

Every claim runs three ways, by _source_claims.py's machinery: on the tree, on
an in-memory mutation (red) and on an in-memory control edit (green)."""
import re

from _source_claims import (_body, _check, _code, _control_comment, _expr, _replace, _replace_within,
                           _tree)  # noqa: F401  (_tree: mutants_claims.py)
from _cs_structure import CsParseError  # noqa: F401

NU, CU, PC = "NativeUI.cs", "CompetitiveUI.cs", "PlayerCardsUI.cs"
IS, RL = "InputSurface.cs", "InputSurfaceRules.cs"

# Every uGUI surface that owns the input: the term CompetitiveUI asks, the file
# and the field of its root, and what the term reads.
SURFACES = {
    "NativeUI.InfoPopupOpen": (NU, "infoPopupGO", "InfoPopupOpen => infoPopupGO != null;"),
    "NativeUI.TournBetsPopupOpen": (NU, "tournBetsPopupGO", "TournBetsPopupOpen => tournBetsPopupGO != null;"),
    "NativeUI.RecentTournPopupOpen": (NU, "recentTournPopupGO", "RecentTournPopupOpen => recentTournPopupGO != null;"),
    "NativeUI.PickerOpen": (NU, "pickerGO", "PickerOpen => pickerGO != null;"),
    "NativeUI.LangPromptOpen": (NU, "langPromptGO", "LangPromptOpen => langPromptGO != null;"),
    "NativeUI.CardPreviewOpen": (NU, "cardPreviewGO", "CardPreviewOpen => cardPreviewGO != null;"),
    "PlayerCardsUI.CardPopupOpen": (PC, "cardPopupGO", "CardPopupOpen { get { return cardPopupGO != null; } }"),
    # CLIENT-FOLD-6 FIX 1 M4: the binder's trade confirm view
    "PlayerCardsUI.ConfirmOpen": (PC, "confirmGO", "ConfirmOpen { get { return confirmGO != null; } }"),
    "NativeUI.UtilityPopupOpen": (NU, "utilPopupGO", "UtilityPopupOpen => utilKind != UtilKind.None;"),
}
# The terms that are drawn in IMGUI: they have no uGUI root and no handler of their own.
# CLIENT-FOLD-6 FIX 1 M4: the binder's player match list is drawn in IMGUI (DrawBinderPlayerSearch)
IMGUI = {"BackdroplessModalOpen", "!Plugin.DataConsentAsked", "quickChatOpen", "danceWheelOpen", "Keybinds.CaptureOwnsInput",
         "PlayerCardsUI.PlayerListOwnsInput"}
PREDICATES = ("KeyboardInputOwnedByModal", "AnyModalOwnsInput", "OtherModalOwnsInput")
WRITER = "ClickHandler.ModalBlockInput = "
SUSPENDED = "ClickHandler.BypassSuspended = BackdroplessModalOpen || !Plugin.DataConsentAsked;"

MODAL = "private bool ModalAllows()"
ELIGIBLE = "private bool Eligible(Vector3 mp)"
SUBMIT = "private void SubmitActivate()"
RULE = "internal static bool Acts(bool blocked, bool suspended, bool[] under, bool marked)"
UNDER = "internal static bool[] Under(Transform handler)"
DEV_UNDER = "private static string DevPressUnder(Transform root, string name)"
DEV_PRESS = "internal static string DevPressButton(string name)"
DEV_TAKES = "internal bool DevTakesClick()"
# F9 (CLIENT-FOLD-4-FIX1): the rule is asked in OwnerAllows alone; the press's gate and the
# cut-text line's SurfaceOwns both ask it there.
OWNER = "private static bool OwnerAllows(Transform t, bool bypass)"
OWNS = "internal static bool SurfaceOwns(Transform t)"
ASKED = "return OwnerAllows(transform, bypassModalBlock);"
RULE = "return InputSurfaceRules.Acts(ModalBlockInput, BypassSuspended, InputSurface.Under(t), bypass);"


def _terms(code):
    """The leaves of the input block's writer, its predicates read through."""
    assert code.count(WRITER) == 1, "ModalBlockInput has %d writers" % code.count(WRITER)
    i = code.index(WRITER) + len(WRITER)
    todo, out = [code[i:code.index(";", i)]], set()
    while todo:
        for term in re.split(r"\|\|", todo.pop()):
            term = term.strip()
            if term in PREDICATES:
                todo.append(_expr(code, "bool " + term))
            else:
                out.add(term)
    return out


def _roots(src):
    got = _terms(_code(src[CU]))
    assert got - IMGUI == set(SURFACES), (
        "the terms that own the input and this table differ: a new surface needs its InputSurface and its line here: %s"
        % sorted((got - IMGUI) ^ set(SURFACES)))
    assert IMGUI <= got, "an IMGUI term is gone: %s" % sorted(IMGUI - got)
    for term, (fname, field, reads) in sorted(SURFACES.items()):
        code = _code(src[fname])
        assert re.sub(r"\s+", " ", code).count(reads) == 1, "%s does not read %s" % (term, reads)
        made = [m.end() for m in re.finditer(r"(?<![\w.])%s\s*=\s*new GameObject\(" % field, code)]
        assert len(made) == 1, "%s is made in %d places" % (field, len(made))
        mark = "%s.AddComponent<InputSurface>();" % field
        assert code.count(mark) == 1, "%s: %d InputSurface on its root %s (want 1)" % (term, code.count(mark), field)
        first = code.find("UIFactory.CreatePanel(", made[0])
        assert made[0] < code.index(mark) < first, "%s gets its InputSurface after its first child" % field
    n = sum(_code(t).count("AddComponent<InputSurface>()") for f, t in src.items() if f.endswith(".cs") and "/" not in f)
    assert n == len(SURFACES), "%d InputSurface in the plugin, %d surfaces" % (n, len(SURFACES))


def test_f5_every_surface_that_owns_the_input_has_its_root():
    _check(_roots, lambda s: _replace(s, NU, "                pickerGO.AddComponent<InputSurface>();\n", ""),
           _control_comment(IS, UNDER))


def test_m4_fix1_the_binders_confirm_view_has_its_root():
    _check(_roots, lambda s: _replace(s, PC, "            confirmGO.AddComponent<InputSurface>();\n", ""),
           _control_comment(IS, UNDER))


def test_m4_fix1_the_player_list_term_is_counted():
    _check(_roots, lambda s: _replace(s, CU, "            || PlayerCardsUI.PlayerListOwnsInput\n",
                                      "            || PlayerCardsUI.PlayerListOwnsInput || PlayerCardsUI.ListPopupOpen\n"),
           _control_comment(IS, UNDER))


def test_f5_the_language_prompt_has_its_root():
    _check(_roots, lambda s: _replace(s, NU, "                langPromptGO.AddComponent<InputSurface>();\n", ""),
           _control_comment(IS, UNDER))


def test_f5_a_new_surface_without_a_root_is_seen():
    _check(_roots,
           lambda s: _replace(s, CU, "            || NativeUI.PickerOpen || NativeUI.LangPromptOpen\n",
                              "            || NativeUI.PickerOpen || NativeUI.LangPromptOpen || NativeUI.NewPopupOpen\n"),
           _control_comment(IS, UNDER))


def test_f5_a_new_term_in_the_writer_is_seen():
    _check(_roots,
           lambda s: _replace(s, CU, WRITER + "KeyboardInputOwnedByModal || ", WRITER + "KeyboardInputOwnedByModal || NativeUI.NewPopupOpen || "),
           _control_comment(IS, UNDER))


def _gate(src):
    nu = _code(src[NU])
    assert ASKED in _body(src[NU], MODAL), "ModalAllows asks something else than the rule"
    assert RULE in _body(src[NU], OWNER), "the one place asks something else than the rule"
    assert "return t != null && OwnerAllows(t, false);" in _body(src[NU], OWNS), "the cut-text line's question is not the gate's"
    assert nu.count("OwnerAllows(") == 3, "the rule's one place is asked elsewhere"
    assert "if (!ModalAllows()) return false;" in _body(src[NU], ELIGIBLE), "the press and the release do not ask ModalAllows"
    assert "if (!ModalAllows()) return;" in _body(src[NU], SUBMIT), "the Submit does not ask ModalAllows"
    assert "if (!ModalAllows()) return GateBehind;" in _body(src[NU], "internal string GateAt(Vector3 mp)"), "GateAt's verdict does not ask ModalAllows"
    assert nu.count("ModalAllows()") == 4, "ModalAllows is asked elsewhere"
    plugin = [(f, _code(t)) for f, t in src.items() if f.endswith(".cs") and "/" not in f]
    assert sum(t.count("InputSurfaceRules.Acts(") for _, t in plugin) == 1, "the rule is asked in a second place"
    assert not [f for f, t in plugin if re.search(r"bypassModalBlock\s*(\|\||&&)|!\s*bypassModalBlock|BypassSuspended\s*(\|\||&&|\))", t)], \
        "a second copy of the modal question"
    for f in plugin:
        assert len(re.findall(r"BypassSuspended\s*=(?!=)", f[1])) == (1 if f[0] == CU else 0), "BypassSuspended's writer"
    assert SUSPENDED in _code(src[CU]), "the suspended half lost a modal that is drawn over every surface"


def test_f5_the_submit_asks_the_one_rule():
    _check(_gate,
           lambda s: _replace_within(s, NU, SUBMIT, "if (!ModalAllows()) return;",
                                     "if (ModalBlockInput && (!bypassModalBlock || BypassSuspended)) return;"),
           _control_comment(NU, SUBMIT))


def test_f5_the_press_asks_the_one_rule():
    _check(_gate,
           lambda s: _replace_within(s, NU, ELIGIBLE, "if (!ModalAllows()) return false;",
                                     "if (ModalBlockInput && (!bypassModalBlock || BypassSuspended)) return false;"),
           _control_comment(NU, ELIGIBLE))


def test_f9_the_cut_text_line_asks_the_gates_own_rule():
    _check(_gate,
           lambda s: _replace_within(s, NU, OWNS, "return t != null && OwnerAllows(t, false);",
                                     "return t != null && !ModalBlockInput;"),
           _control_comment(NU, OWNS))


def test_f5_the_consent_question_is_over_every_surface():
    _check(_gate,
           lambda s: _replace(s, CU, SUSPENDED, "ClickHandler.BypassSuspended = BackdroplessModalOpen;"),
           _control_comment(NU, MODAL))


def _component(src):
    c = re.sub(r"\s+", " ", _code(src[IS]))
    assert "private void OnEnable() { InputSurfaceRules.Shown(open, this); }" in c, "an enabled surface does not register"
    assert "private void OnDisable() { InputSurfaceRules.Gone(open, this); }" in c, "a disabled surface stays registered"
    assert "under[i] = handler.IsChildOf(open[i].transform);" in c, "under is not asked of the surface's own root"
    assert "var top = InputSurfaceRules.Top(open);" in c
    assert c.count("open") == len(re.findall(r"\bopen\b", c)) and len(re.findall(r"\bopen\b", c)) == 6, "the list has another reader or writer"


def test_f5_a_closed_surface_is_not_the_top():
    _check(_component,
           lambda s: _replace(s, IS, "private void OnDisable() { InputSurfaceRules.Gone(open, this); }", "private void OnDisable() { }"),
           _control_comment(IS, UNDER))


def _lever(src):
    under = _body(src[NU], DEV_UNDER)
    ask = under.find('if (!found.DevTakesClick()) return "the control takes no click')
    press = under.find("found.onClick();")
    assert -1 < ask < press and under.count("onClick(") == 1, "the lever presses what a click could not"
    takes = _body(src[NU], DEV_TAKES)
    assert "if (Eligible(DriveScreenPoint(rt, fx, fy))) return true;" in takes and takes.count("return true") == 1, \
        "the lever's gate is not the handler's own"
    top = _body(src[NU], DEV_PRESS)
    assert "Transform top = InputSurface.TopRoot;" in top
    assert -1 < top.find("DevPressUnder(top, name)") < top.find('if (!isOpen || pageGO == null) return "the overlay is closed";') \
        < top.find("DevPressUnder(pageGO.transform, name)"), "the top surface is not asked before the page"


def test_f5_the_lever_asks_the_handlers_own_gate():
    _check(_lever,
           lambda s: _replace_within(s, NU, DEV_UNDER, "if (!found.DevTakesClick()) return", "if (found == null) return"),
           _control_comment(NU, DEV_UNDER))


def test_f5_the_levers_gate_is_the_press_gate():
    _check(_lever,
           lambda s: _replace_within(s, NU, DEV_TAKES, "if (Eligible(DriveScreenPoint(rt, fx, fy))) return true;", "return true;"),
           _control_comment(NU, DEV_TAKES))


def test_f5_the_lever_finds_the_top_surface():
    _check(_lever,
           lambda s: _replace_within(s, NU, DEV_PRESS, "Transform top = InputSurface.TopRoot;", "Transform top = null;"),
           _control_comment(NU, DEV_PRESS))

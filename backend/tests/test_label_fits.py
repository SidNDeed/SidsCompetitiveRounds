"""Fold fix 1: labels that hold or end their text by measure.

F6: the level card of My Stats. Its three labels take the width their text
measures, after each write, as preferred and as minimum width.

Every claim runs three ways, as in test_avatar_preset_picker.py: on the tree, on
an in-memory mutation (red) and on an in-memory control edit (green)."""
from test_avatar_preset_picker import (_body, _check, _code, _control_comment, _replace, _replace_within,
                                       _tree)  # noqa: F401  (_tree: mutants_claims.py)
from _cs_structure import CsParseError  # noqa: F401

NU = "NativeUI.cs"
HOLD = "public static void HoldWidth(object t)"


def _f6(src):
    code = _code(src[NU])
    for label, built in (("txtLevel", 'txtLevel=UIFactory.CreateText("Lv"'),
                         ("txtXPProg", 'txtXPProg=UIFactory.CreateText("XPP"'),
                         ("txtTotalXP", 'txtTotalXP=UIFactory.CreateText("TXP"')):
        assert code.count(built) == 1, built
        fit, hold = "UIFactory.FitOneLine(%s);" % label, "UIFactory.HoldWidth(%s);" % label
        assert code.count(fit) == 1 and code.index(built) < code.index(fit), "%s is cut when it is not measured" % label
        assert code.count(hold) == 1, "%s does not take its text's width once" % label
        writes = [code.rfind("UIFactory.%s(%s," % (w, label)) for w in ("SetText", "SetTextRaw")]
        assert -1 < max(writes) < code.index(hold), "%s is written after its width was taken" % label
    body = _body(src[NU], HOLD)
    order = ["float w=MeasureTextWidth(t,GetTmpText(t));", "if(w<=0f)return;", "w=Mathf.Ceil(w)+2f;", "SetPrefW(go,w);", "SetMinW(go,w);"]
    at = [body.find(x) for x in order]
    assert min(at) > -1 and at == sorted(at), "HoldWidth does not take the width the shown text measures: %s" % at


def test_f6_the_levels_points_take_their_texts_width():
    _check(_f6, lambda s: _replace(s, NU, "UIFactory.HoldWidth(txtXPProg);", ""), _control_comment(NU, HOLD))


def test_f6_the_level_itself_takes_its_texts_width():
    _check(_f6, lambda s: _replace(s, NU, "UIFactory.HoldWidth(txtLevel);", ""), _control_comment(NU, HOLD))


def test_f6_the_width_is_taken_after_the_text():
    _check(_f6,
           lambda s: _replace(_replace(s, NU, "UIFactory.HoldWidth(txtXPProg);", ""), NU,
                              "if(s.level<100&&s.xp_for_next_level>0){", "UIFactory.HoldWidth(txtXPProg);if(s.level<100&&s.xp_for_next_level>0){"),
           _control_comment(NU, HOLD))


def test_f6_the_width_is_measured_not_a_wider_constant():
    _check(_f6, lambda s: _replace_within(s, NU, HOLD, "float w=MeasureTextWidth(t,GetTmpText(t));", "float w=200f;"),
           _control_comment(NU, HOLD))


def test_f6_the_row_cannot_squeeze_the_label():
    _check(_f6, lambda s: _replace_within(s, NU, HOLD, "            SetMinW(go,w);\n", ""), _control_comment(NU, HOLD))


def test_f6_an_unmeasured_label_is_not_cut():
    _check(_f6, lambda s: _replace(s, NU, "UIFactory.FitOneLine(txtXPProg);", ""), _control_comment(NU, HOLD))

"""Fold fix 1: labels that hold or end their text by measure.

F6: the level card of My Stats. Its three labels take the width their text
measures, after each write, as preferred and as minimum width.

F7: a row of the list picker. Its text starts at the left edge and ends by
measure (TextFitRules, executed by the harness suite "textfit"); a cut row shows
its whole text in a hover line; the search hint is the field's own size. A
ban's row (the bans search; the look of 2026-11-24, L2) is as high as its text
wrapped and is not cut: F7 holds the row's height line, and
test_bans_page_client.py holds that branch.

Every claim runs three ways, as in test_avatar_preset_picker.py: on the tree, on
an in-memory mutation (red) and on an in-memory control edit (green)."""
from test_avatar_preset_picker import (_body, _check, _code, _control_comment, _replace, _replace_within,
                                       _tree)  # noqa: F401  (_tree: mutants_claims.py)
from _cs_structure import CsParseError  # noqa: F401

NU, CU = "NativeUI.cs", "CompetitiveUI.cs"
HOLD = "public static void HoldWidth(object t)"
LIST = "private static void RebuildPickerList()"
HOVER = "internal static string PickerCutRowUnderPointer(out Rect row)"
SEARCH = "private static void DrawPickerSearch()"
DRAW_HOVER = "private static void DrawPickerHover()"
FIT = "string fits = TextFitRules.CutAtEnd(disp, PICKER_ROW_W - 2f * PICKER_ROW_PAD,"
MEASURE = 't => UIFactory.MeasureTextWidth(rowTxt, "<b>" + composed(t) + "</b>"), out cut);'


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


def _f7(src):
    code = _code(src[NU])
    body = _body(src[NU], LIST)
    order = ['var b = UIFactory.CreateButton($"Pk{i}", pickerListContent.transform, "", 15f, C_WHITE,',
             "sizeDelta: new Vector2(PICKER_ROW_W, 26));",
             "float rowH = pickerSearchBans ? (float)BanRules.PickerRowHeight(disp) : 26f;",
             "UIFactory.AddLE(b, prefW: PICKER_ROW_W, minH: pickerSearchBans ? rowH : -1f, prefH: rowH, flexW: 0, flexH: 0);",
             "var rowTxt = UIFactory.GetButtonText(b);", "UIFactory.FitOneLine(rowTxt);",
             "UIFactory.SetAlign(rowTxt, UIFactory.AlignMidLeft);",
             "rowTxtRT.offsetMin = new Vector2(PICKER_ROW_PAD, 0f);", "rowTxtRT.offsetMax = new Vector2(-PICKER_ROW_PAD, 0f);",
             'Func<string, string> composed = t => lead + FfaSafeRich(t) + "</color>";',
             FIT, MEASURE, "UIFactory.SetTextRaw(rowTxt, composed(fits));", "if (cut) pickerCutRows.Add("]
    at = [body.find(x) for x in order]
    assert min(at) > -1 and at == sorted(at), [x for x, i in zip(order, at) if i < 0] or "the row's steps moved"
    assert "b.GetComponent<RectTransform>(), disp));" in body, "the hover text is not the row's whole text"
    assert body.count("pickerCutRows.Clear();") == 1 and code.count("pickerCutRows.Clear();") == 2, "cut rows of a list that is gone stay"
    hover = _body(src[NU], HOVER)
    for gate in ("InputSurface.TopRoot != pickerGO.transform) return null;",
                 "if (!PickerPixelRect(pickerListContent.transform.parent as RectTransform).Contains(mp)) return null;",
                 "if (!r.Contains(mp)) continue;"):
        assert gate in hover, "the hover line lost %r" % gate
    search = _body(src[CU], SEARCH)
    for piece in ("padding = pickerSearchStyle.padding", "pickerSearchHintStyle.fontSize = pickerSearchStyle.fontSize;",
                  'GUI.Label(fieldRect, I18n.Tr("<color=#7788AA><i>search...</i></color>"), pickerSearchHintStyle);',
                  "DrawPickerHover();"):
        assert piece in search, "the search field lost %r" % piece
    draw = _body(src[CU], DRAW_HOVER)
    assert "float h = pickerHoverStyle.CalcHeight(new GUIContent(text), row.width);" in draw, "the hover line is not measured"
    assert "wordWrap = true" in draw and "richText = false" in draw
    assert "if (y + h > Screen.height) y = row.y - 2f - h;" in draw


def test_f7_a_row_starts_at_its_left_edge():
    _check(_f7, lambda s: _replace_within(s, NU, LIST, "UIFactory.SetAlign(rowTxt, UIFactory.AlignMidLeft);", ""), _control_comment(NU, HOVER))


def test_f7_a_row_is_cut_by_what_it_measures():
    _check(_f7, lambda s: _replace_within(s, NU, LIST, MEASURE, "t => t.Length * 8f, out cut);"), _control_comment(NU, HOVER))


def test_f7_a_cut_row_has_its_whole_text():
    _check(_f7, lambda s: _replace_within(s, NU, LIST, "b.GetComponent<RectTransform>(), disp));", "b.GetComponent<RectTransform>(), fits));"),
           _control_comment(NU, HOVER))


def test_f7_the_hover_line_is_the_top_surfaces():
    _check(_f7, lambda s: _replace_within(s, NU, HOVER, " || InputSurface.TopRoot != pickerGO.transform", ""), _control_comment(CU, DRAW_HOVER))


def test_f7_the_search_hint_is_the_fields_own_size():
    _check(_f7, lambda s: _replace_within(s, CU, SEARCH, "pickerSearchHintStyle.fontSize = pickerSearchStyle.fontSize;", "pickerSearchHintStyle.fontSize = 12;"),
           _control_comment(CU, DRAW_HOVER))

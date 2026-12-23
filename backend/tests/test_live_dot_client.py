"""The dot of "Live Ranked Games" draws itself.

Its beat used to mark the page, so the open Leaderboard was painted whole every
2.5 seconds, bet rows included, to change one colour. The beat writes the one
label, and only while the page is built and shown."""
import re
from pathlib import Path

import pytest

from _cs_structure import code_of, guard_chain

NATIVE = Path(__file__).resolve().parents[2] / "plugin" / "NativeUI.cs"
TICK = "public static void MaybeRefreshLiveSeries()"
DOT = "private static void PaintLiveDot()"
PANEL = "private static void RefreshLiveSeries()"
BEAT = "if (isOpen && pageBuilt) PaintLiveDot();"


def dot_problems(src):
    problems = []
    tick, dot, panel = code_of(src, TICK), code_of(src, DOT), code_of(src, PANEL)
    for name, body in (("the beat", tick), ("the dot", dot)):
        if re.search(r"\bdirty\s*=", body) or "MarkDirty" in body or "RefreshCurrentTab" in body:
            problems.append("%s repaints the page" % name)
    if tick.count("PaintLiveDot();") != 1 or guard_chain(src, TICK, "PaintLiveDot();")[1:] != ["isOpen && pageBuilt"]:
        problems.append("the beat does not write the dot of the shown page")
    elif not tick.index("liveHeaderPulseFilled = !liveHeaderPulseFilled;") < tick.index("PaintLiveDot();"):
        problems.append("the beat writes the dot before it flips it")
    if dot.count("UIFactory.SetText(txtLiveHeader,") != 1 or "liveHeaderPulseFilled ?" not in dot:
        problems.append("the dot's label is not written from the beat's state")
    if panel.count("PaintLiveDot();") != 1:
        problems.append("a painted page and the beat no longer show the same dot")
    return problems


def test_the_dot_draws_itself():
    assert dot_problems(NATIVE.read_text(encoding="utf-8")) == []


@pytest.mark.parametrize("planted", ["dirty = true;", "PaintLiveDot();", ""],
                         ids=["the page is painted", "a closed page", "no dot"])
def test_a_planted_fault_fails_the_check(planted):
    src = NATIVE.read_text(encoding="utf-8")
    assert src.count(BEAT) == 1
    assert dot_problems(src.replace(BEAT, planted))

"""A short date of another year names its year.

The rule itself is run by the harness suite "dates". Here: that every short date
of the client goes through it, and that the two narrow cells hold the result."""
import re
from pathlib import Path

import pytest

from _cs_structure import code_of

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "plugin"
HARNESS = ROOT / "tools" / "client-rules-harness"
SHORT = "public static string Short(DateTime d)"
RULE = "if (DateRules.NamesYear(d, DateTime.Now, DateTime.UtcNow)) return FullShortYear(d);"
DATE_CELL = 'row.txtDate=UIFactory.CreateText("d",main.transform,"",15f,C_DIM,UIFactory.AlignMidRight,sizeDelta:new Vector2(79,25));'
YEAR_ROOM = (
    "yr = Mathf.Max(yr, DateRules.RecordRoom(ShortRecDate(d.dates[r])));",
    "new Vector2(colW - 130f - adm - yr, rowH)",
    "new Vector2(x + colW - 130f - adm - yr, y), new Vector2(64, rowH)",
    "new Vector2(x + colW - 62f - adm - yr, y), new Vector2(56 + yr, rowH)",
)


def _sources():
    return {p.name: p.read_text(encoding="utf-8-sig") for p in sorted(PLUGIN.glob("*.cs"))}


def date_problems(src):
    problems = []
    if not re.match(r"\{\s*" + re.escape(RULE), code_of(src["DateFmt.cs"], SHORT)):
        problems.append("Short does not ask for the year first")
    # MonthDay never writes a year: only the mail list, which looks at the year
    # itself, may call it.
    callers = sorted(n for n, t in src.items() if "DateFmt.MonthDay(" in t and "DateFmt.MonthDay(" in code_of(t))
    if callers != ["MailUI.cs"]:
        problems.append("a date that never names its year: %s" % callers)
    native = code_of(src["NativeUI.cs"])
    if native.count(DATE_CELL) != 1:
        problems.append("the match history's date cell cuts a date with its year")
    if any(native.count(piece) != 1 for piece in YEAR_ROOM):
        problems.append("the Records row makes no room for the year")
    return problems


def test_every_short_date_names_another_year():
    assert date_problems(_sources()) == []


@pytest.mark.parametrize("name, old, new", [
    ("DateFmt.cs", RULE, ""),
    ("NativeUI.cs", "return DateFmt.Short(new DateTime(", "return DateFmt.MonthDay(new DateTime("),
    ("NativeUI.cs", DATE_CELL, DATE_CELL.replace("79,25", "45,25")),
    ("NativeUI.cs", "new Vector2(56 + yr, rowH)", "new Vector2(56, rowH)"),
], ids=["no rule", "a record without its year", "the narrow history cell", "the narrow record cell"])
def test_a_planted_fault_fails_the_check(name, old, new):
    src = _sources()
    assert src[name].count(old) == 1
    src[name] = src[name].replace(old, new)
    assert date_problems(src)


def test_the_harness_runs_the_rule():
    main = (HARNESS / "Main.cs").read_text(encoding="utf-8-sig")
    proj = (HARNESS / "client-rules-harness.csproj").read_text(encoding="utf-8-sig")
    assert main.count('RunSuite("dates"') == 1
    assert proj.count('Include="../../plugin/DateRules.cs"') == 1
    assert proj.count('Include="DateRulesSelfTest.cs"') == 1

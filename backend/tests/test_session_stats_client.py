"""SESSION-STATS-1, client part: the "Your play" page of the Session report.

Source pins over the client files (no database, no build): who asks for the
part, where the page sits in the pager, that the broadcast playback is
unchanged, that every string a player sees goes through the catalogue and is
in the extracted source list, and the private line (T8) for the client files.
The page's maths are executed by the client harness (test_client_rules_harness:
test_the_your_play_page_rules_each_have_a_case).
"""
import json
import re
from pathlib import Path

from _cs_structure import method_spans, strip_comments_only

REPO = Path(__file__).resolve().parents[2]
PLUGIN = REPO / "plugin"
VIEW = PLUGIN / "SessionReportView.cs"
MODEL = PLUGIN / "SessionReportModel.cs"
RULES = PLUGIN / "SessionReportPlayStats.cs"
POST = PLUGIN / "PostSessionReport.cs"


def _cs_body(path, signature):
    spans = list(method_spans(path, signature))
    assert spans, f"signature not found: {signature}"
    open_brace, end = spans[0]
    return strip_comments_only(path.read_text(encoding="utf-8")[open_brace:end])


def test_only_the_f5_view_asks_for_the_part():
    """T6/T7: the F5 view sends `stats=1`; the broadcast seat's request is the
    one it made before the part existed (it gets today's body)."""
    opened = _cs_body(VIEW, "public static void Open(string selector, string key)")
    assert "ApiClient.FetchSessionReport(selector, key, null, true, (ok, body) => OnFetched(g, ok, body));" in opened
    post = strip_comments_only(POST.read_text(encoding="utf-8"))
    assert 'ApiClient.FetchSessionReport("sitting", anchor, viewer, (ok, body) => OnReportFetched(gen, ok, body));' in post
    assert ", true, (ok" not in post


def test_the_page_sits_after_progress_and_before_the_builds():
    """A6: the six fixed pages keep their indices; the "Your play" pages come
    next; the builds follow them. The broadcast playback draws none of them."""
    page = _cs_body(VIEW, "private static void DrawPage(Rect body, SessionReportModel.Model m, int pg, int mine)")
    assert page.index("DrawMine(body, m, pg - fixedN)") < page.index("pg -= mine")
    for call in ("case 0:", "case 1:", "case 2: DrawSetPage(body, m)", "case 3: DrawPlayersPage(body, m)",
                 "case 4: DrawPerGamePage(body, m)", "case 5: DrawProgressPage(body, m)",
                 "default: DrawBuilds(body, m, pg - SessionReportModel.FIXED_PAGES)"):
        assert call in page, call
    whole = strip_comments_only(VIEW.read_text(encoding="utf-8"))
    assert ("private static int PageCount() => SessionReportModel.FIXED_PAGES + Mathf.Max(1, minePages)"
            " + Mathf.Max(1, buildPages);") in whole
    b = _cs_body(VIEW, "internal static int DrawBroadcast(SessionReportModel.Model m, int pg)")
    assert "DrawPage(body, m, pg, 0);" in b and "PageLine(m, pg, pages, 0)" in b
    assert "minePages" not in b and "MeasureMinePages" not in b
    assert "FIXED_PAGES = 6" in strip_comments_only(MODEL.read_text(encoding="utf-8"))


def test_the_pages_are_measured_by_the_executed_packer():
    measure = _cs_body(VIEW, "private static void MeasureMinePages(Rect body, SessionReportModel.Model m)")
    assert measure.count("SessionReportRules.MinePageStarts(") == 1
    draw = _cs_body(VIEW, "public static void Draw()")
    assert "MeasureMinePages(body, model)" in draw


def test_a_missing_part_or_game_is_said_never_drawn_as_zero():
    """T5/A4 (client side): a body without the part says so; a game without a
    bar draws its absence line; the set bar reads only games with a bar."""
    build = _cs_body(MODEL, "internal static Mine BuildMine(Model m, Envelope env)")
    assert "var lanes = env.PStatsV == PS_WIRE_V ? PlayLanes(env.Games) : new List<string>();" in build
    assert "if (lanes.Count == 0)" in build and 'I18n.Tr("Your play stats are not in this report")' in build
    side = _cs_body(MODEL, "private static MineSide BuildSide(Model m, Envelope env, string id, List<PlayStats> parts)")
    assert "ComposeBar(parts)" in side and "if (set.Games == 0) s.SetAbsent = SetAbsence(parts);" in side
    absent = _cs_body(MODEL, "private static string AbsenceLine(PlayStats p)")
    for words in ('I18n.Tr("Not recorded in this mode")', 'I18n.Tr("No longer kept")',
                  'I18n.Tr("Not recorded for this game")', 'I18n.Tr("Not in this report")'):
        assert words in absent, words
    assert 'I18n.Tr("Some presses were not recorded")' in side
    lane = _cs_body(MODEL, "private static MineLane BuildLane(PlayStats p)")
    assert "if (p == null || !p.HasBar)" in lane and "lane.Absent = AbsenceLine(p);" in lane
    draw = _cs_body(VIEW, "private static void DrawMine(Rect body, SessionReportModel.Model m, int sub)")
    assert "y.Missing != null" in draw
    row = _cs_body(VIEW, "private static void DrawMineRow(Rect r, SessionReportModel.MineRow row, SessionReportModel.Mine y)")
    assert "if (lane.Bar != null) DrawTimingBar(" in row and "lane.Absent" in row
    compose = _cs_body(RULES, "internal static TimingBar ComposeBar(IList<PlayStats> games)")
    assert "if (p == null || !p.HasBar) continue;" in compose


def test_every_new_player_string_is_in_the_extracted_catalogue():
    """A6: every literal the page shows goes through I18n.Tr / TrF in the model
    and is in tools/i18n_source.json (extracted from the model's call sites)."""
    src = json.loads((REPO / "tools" / "i18n_source.json").read_text(encoding="utf-8"))
    strings = set(src["strings"] if isinstance(src, dict) else src)
    build = _cs_body(MODEL, "internal static Mine BuildMine(Model m, Envelope env)")
    helpers = "".join(_cs_body(MODEL, s) for s in (
        "private static MineSide BuildSide(Model m, Envelope env, string id, List<PlayStats> parts)",
        "private static MineLane BuildLane(PlayStats p)",
        "private static string PressWords(int? ms)", "private static string AbsenceLine(PlayStats p)",
        "private static string SetAbsence(List<PlayStats> parts)", "private static string NotMeasured(List<PlayStats> parts)",
        "private static Tile MsTile(string label, List<int> xs, bool any, List<PlayStats> parts)"))
    lits = re.findall(r'I18n\.TrF?\("((?:[^"\\]|\\.)*)"', build + helpers)
    assert len(lits) >= 40, len(lits)
    missing = [s for s in lits if s not in strings]
    assert not missing, missing
    rules = strip_comments_only(RULES.read_text(encoding="utf-8"))
    assert "I18n." not in rules, "the Unity-free rules carry no catalogue string (#464)"


def test_formb_each_column_reads_only_its_own_players_parts():
    """FORM B (RULING-7): one column per player a part names, in the server's
    order (the asker's own first); each column and each game lane is built
    from THAT player's part, found by its `of`, never by its place; the page
    carries its one line on what the numbers are."""
    build = _cs_body(MODEL, "internal static Mine BuildMine(Model m, Envelope env)")
    assert "y.Sides.Add(BuildSide(m, env, id, PartsOf(env.Games, id)));" in build
    assert "row.Lanes.Add(BuildLane(PartOf(g, id)));" in build
    assert 'y.Note = I18n.Tr("Measured values of how each player played. This page decides nothing.");' in build
    part_of = _cs_body(RULES, "internal static PlayStats PartOf(Game g, string of)")
    assert "if (p.Of == of) return p;" in part_of
    view = _cs_body(VIEW, "private static void DrawMineSet(Rect r, SessionReportModel.Mine y)")
    assert "y.Note" in view and "y.Sides[i]" in view


def test_the_client_part_holds_the_private_line():
    """T8 (client files): nothing of the page names a rule, a verdict, a family
    or the admin report's adapter; the page reads only the part's own keys."""
    for path in (RULES, VIEW, MODEL):
        text = strip_comments_only(path.read_text(encoding="utf-8")).lower()
        for word in ("verdict", "review_rules", "reviewrules", "rule_id", "family", "admin_evidence"):
            assert word not in text, f"{path.name}: {word}"


def test_the_block_bar_range_is_fixed_at_minus_800_to_plus_400_ms():
    """R22: the block bar's range is ONE fixed pair of constants, -800 ms to
    +400 ms against the contact (the number BLOCK-BAR-RANGE names and the
    admin page shares), ticks every 200 ms; no end is read from the drawn
    values; a press beyond it is drawn at the edge with its own mark and
    counted in words, never dropped."""
    rules = strip_comments_only(RULES.read_text(encoding="utf-8"))
    assert "internal const int BAR_LO_MS = -800, BAR_HI_MS = 400;" in rules
    assert rules.count("BAR_LO_MS = ") == 1 and rules.count("BAR_HI_MS = ") == 1
    compose = _cs_body(RULES, "internal static TimingBar ComposeBar(IList<PlayStats> games)")
    assert "if (v < BAR_LO_MS) { b.Left++; continue; }" in compose
    assert "if (v > BAR_HI_MS) { b.Right++; continue; }" in compose
    assert "Max(" not in compose and "Min(" not in compose, "no end from the values"
    bar = _cs_body(VIEW, "private static void DrawTimingBar(Rect t, SessionReportRules.TimingBar b, "
                         "string left, string right, string zero, bool big)")
    assert "for (int ms = SessionReportRules.BAR_LO_MS; ms <= SessionReportRules.BAR_HI_MS; ms += 200)" in bar
    assert "if (b.Left > 0) DrawEdgeMark(t, true);" in bar and "if (b.Right > 0) DrawEdgeMark(t, false);" in bar
    model = strip_comments_only(MODEL.read_text(encoding="utf-8"))
    assert 'I18n.TrF("< {0} earlier, beyond the bar", n)' in model
    assert 'I18n.TrF("{0} later, beyond the bar >", n)' in model

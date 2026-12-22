"""SESSION-STATS-1, client part: the "Your play" page of the Session report.

Source pins over the client files (no database, no build): who asks for the
part, where the page sits in the pager, that the broadcast playback is
unchanged, that every string a player sees goes through the catalogue and is
in the extracted source list, and the private line (T8) for the client files.
The page's maths are executed by the client harness (test_client_rules_harness:
test_the_your_play_page_rules_each_have_a_case).
"""
import json
import math
import re
from pathlib import Path

import pytest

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


def test_the_f5_view_and_the_broadcast_playback_ask_for_the_part():
    """T6/T7 and T12 (RULING-10): the F5 view sends `stats=1`; the broadcast
    playback asks with the stats too (the server gives the broadcast seat both
    parts of the named viewer's body, T12 server part)."""
    opened = _cs_body(VIEW, "public static void Open(string selector, string key)")
    assert "ApiClient.FetchSessionReport(selector, key, null, true, (ok, body) => OnFetched(g, ok, body));" in opened
    post = strip_comments_only(POST.read_text(encoding="utf-8"))
    assert ('ApiClient.FetchSessionReport("sitting", anchor, viewer, true, (ok, body) => OnReportFetched(gen, ok, body));'
            in post)
    assert post.count("ApiClient.FetchSessionReport(") == 1
    # RULING-16 F-B: the whole list of askers, over every client file.
    askers = []
    for path in sorted(PLUGIN.glob("*.cs")):
        text = strip_comments_only(path.read_text(encoding="utf-8"))
        for call in re.findall(r"ApiClient\.FetchSessionReport\(([^;]*)\);", text):
            if re.match(r"[^,]+,[^,]+,[^,]+,\s*true\s*,", call):
                askers.append(path.name)
    assert askers == ["PostSessionReport.cs", "SessionReportView.cs"], \
        "F-B: a caller other than the F5 view and the broadcast playback asks for the part: %r" % askers


def test_the_page_sits_after_progress_and_before_the_builds():
    """A6: the six fixed pages keep their indices; the "Your play" pages come
    next; the builds follow them. The broadcast playback draws the set page
    alone, in the same place (T12, RULING-11)."""
    page = _cs_body(VIEW, "private static void DrawPage(Rect body, SessionReportModel.Model m, int pg, int mine, bool rows)")
    assert page.index("DrawMine(body, m, pg - fixedN, rows)") < page.index("pg -= mine")
    for call in ("case 0:", "case 1:", "case 2: DrawSetPage(body, m)", "case 3: DrawPlayersPage(body, m)",
                 "case 4: DrawPerGamePage(body, m)", "case 5: DrawProgressPage(body, m)",
                 "default: DrawBuilds(body, m, pg - SessionReportModel.FIXED_PAGES)"):
        assert call in page, call
    whole = strip_comments_only(VIEW.read_text(encoding="utf-8"))
    assert ("private static int PageCount() => SessionReportModel.FIXED_PAGES + Mathf.Max(1, minePages)"
            " + Mathf.Max(1, buildPages);") in whole
    b = _cs_body(VIEW, "internal static int DrawBroadcast(SessionReportModel.Model m, int pg)")
    assert "DrawPage(body, m, pg, mine, false);" in b and "PageLine(m, pg, pages, mine)" in b
    assert "minePages" not in b and "MeasureMinePages" not in b
    f5 = _cs_body(VIEW, "public static void Draw()")
    assert "DrawPage(body, model, page, Mathf.Max(1, minePages), true);" in f5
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
    assert "var lanes = MineLanes(env);" in build
    assert "if (lanes.Count == 0)" in build and 'I18n.Tr("Play stats are not in this report")' in build
    side = _cs_body(MODEL, "private static MineSide BuildSide(Model m, Envelope env, string id, List<PlayStats> parts)")
    assert "ComposeBar(parts)" in side and "if (set.Games == 0) s.SetAbsent = SetAbsence(parts);" in side
    absent = _cs_body(MODEL, "private static string AbsenceLine(PlayStats p)")
    for words in ('I18n.Tr("Not recorded in this mode")', 'I18n.Tr("No longer kept")',
                  'I18n.Tr("Not recorded for this game")', 'I18n.Tr("Not in this report")'):
        assert words in absent, words
    assert 'I18n.Tr("Some presses were not recorded")' in side
    lane = _cs_body(MODEL, "private static MineLane BuildLane(PlayStats p)")
    assert "if (p == null || !p.HasBar)" in lane and "lane.Absent = AbsenceLine(p);" in lane
    draw = _cs_body(VIEW, "private static void DrawMine(Rect body, SessionReportModel.Model m, int sub, bool rows)")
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
    """FORM B (RULING-7): one column per lane; each column and each game lane is built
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


_STREAM_PAGES = re.compile(r"internal static int BroadcastMinePages\(Envelope env\)\s*=>\s*([^;]*);")


def _check_one_page_decision(rules_text, model_text):
    """RULING-17 FIX 1 (c): MineLanes is the one function that decides the
    page; BuildMine and BroadcastMinePages both take it and hold no condition
    of their own; PlayLanes reads each game's players (its scores) besides
    the parts that arrived."""
    lanes = _cs_text_body(rules_text, "internal static List<string> MineLanes(Envelope env)")
    assert lanes is not None, "FIX 1: no MineLanes"
    assert "env.PStatsV == PS_WIRE_V" in lanes and "PlayLanes(env.Games)" in lanes
    build = _cs_text_body(model_text, "internal static Mine BuildMine(Model m, Envelope env)")
    assert "var lanes = MineLanes(env);" in build, "FIX 1: BuildMine does not take its lanes from MineLanes"
    assert "PStatsV" not in build and "PlayLanes(" not in build, "FIX 1: BuildMine holds a condition of its own"
    stream = _STREAM_PAGES.search(strip_comments_only(rules_text))
    assert stream and stream.group(1).strip() == "MineLanes(env).Count > 0 ? 1 : 0", \
        "FIX 1: the stream decides the page by a condition of its own"
    play = _cs_text_body(rules_text, "internal static List<string> PlayLanes(IList<Game> games)")
    assert "g.Scores.Keys" in play, "FIX 1: the lanes come from the parts that arrived only"


def _cs_text_body(text, signature):
    """The comment-stripped body of `signature` in a C# source text, or None."""
    i = text.find(signature)
    if i < 0:
        return None
    j = text.index("{", i)
    depth, k = 0, j
    while True:
        c = text[k]
        depth += c == "{"
        depth -= c == "}"
        k += 1
        if depth == 0:
            return strip_comments_only(text[j:k])


def test_fix1_one_function_decides_the_page_for_f5_and_the_stream():
    """RULING-17 FIX 1 (c): the F5 model and the stream ask one function
    whether the page is built, its lanes read each game's scores besides the
    parts, and no other client file derives lanes."""
    rules = RULES.read_text(encoding="utf-8")
    model = MODEL.read_text(encoding="utf-8")
    _check_one_page_decision(rules, model)
    for path in sorted(PLUGIN.glob("*.cs")):
        if path.name == RULES.name:
            continue
        text = strip_comments_only(path.read_text(encoding="utf-8"))
        assert "PlayLanes(" not in text, f"FIX 1: {path.name} derives lanes outside MineLanes"


def test_fix1_mutant_the_streams_own_condition_reds():
    """RULING-17 FIX 1: BroadcastMinePages with the condition of its own it had
    before the fix reds the one-decision check; control: the tree's text."""
    rules = RULES.read_text(encoding="utf-8")
    model = MODEL.read_text(encoding="utf-8")
    _check_one_page_decision(rules, model)
    own = "=> env != null && env.PStatsV == PS_WIRE_V && PlayLanes(env.Games).Count > 0 ? 1 : 0;"
    mutant = _STREAM_PAGES.sub("internal static int BroadcastMinePages(Envelope env)\n            " + own, rules)
    assert mutant != rules
    with pytest.raises(AssertionError, match="FIX 1: the stream decides the page by a condition of its own"):
        _check_one_page_decision(mutant, model)


def test_fix2_the_parse_keeps_units_and_magazine_sizes_apart():
    """RULING-17 FIX 2 (D7): the parse reads `cyc.units` and `cyc.mag` into
    two lists and cuts neither to the other's length."""
    parse = _cs_body(RULES, "internal static PlayStats ParsePlayStats(string obj)")
    assert "IntList(e.Value, p.CycUnits, PS_CYC_CAP)" in parse and "IntList(e.Value, p.CycMag, PS_CYC_CAP)" in parse
    assert "RemoveRange" not in parse, "FIX 2: the parse cuts one cycle list to the other's length"


_SIDE_SIG = "private static MineSide BuildSide(Model m, Envelope env, string id, List<PlayStats> parts)"
_AIM_SUB = 'I18n.TrF("the middle aim error, {0} volleys", AimTotal(aim))'


def _check_aim_number_is_the_bin_sum(side, rules_text):
    """FIX 5: the aim tile's number is AimTotal of the summed histogram the
    picture is drawn from, and AimFractions shares each side over AimTotal."""
    assert _AIM_SUB in side, "FIX 5: the number beside the aim picture is not the sum its shares are over"
    fractions = _cs_text_body(rules_text, "internal static List<float[]> AimFractions(IList<long[]> sides)")
    assert "long n = AimTotal(h);" in fractions
    total = _cs_text_body(rules_text, "internal static long AimTotal(long[] h)")
    assert "n += Math.Max(0L, v);" in total


def test_fix5_the_aim_tile_shows_the_sum_its_shares_are_over():
    """RULING-17 FIX 5: the number beside each aim picture is AimTotal (the
    bins' sum), the sum AimFractions shares the bins over; the tile's string
    is unchanged."""
    side = _cs_body(MODEL, _SIDE_SIG)
    _check_aim_number_is_the_bin_sum(side, RULES.read_text(encoding="utf-8"))
    assert "s.AimH = aim;" in side


def test_fix5_mutant_the_record_count_beside_the_picture_reds():
    """RULING-17 FIX 5: the tile with the parts' volley count (the number before
    the fix) reds the check; control: the tree's text."""
    side = _cs_body(MODEL, _SIDE_SIG)
    rules = RULES.read_text(encoding="utf-8")
    _check_aim_number_is_the_bin_sum(side, rules)
    mutant = side.replace(_AIM_SUB, 'I18n.TrF("the middle aim error, {0} volleys", aimN)')
    assert mutant != side
    with pytest.raises(AssertionError, match="FIX 5: the number beside the aim picture is not the sum"):
        _check_aim_number_is_the_bin_sum(mutant, rules)


def test_the_client_part_holds_the_private_line():
    """T8 (client files): nothing of the page names a rule, a verdict, a family
    or the admin report's adapter; the page reads only the part's own keys."""
    # T12: the broadcast path (PostSessionReport's fetch, model and DrawBroadcast) too.
    for path in (RULES, VIEW, MODEL, POST):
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


# -- T12 client part (RULING-10, RULING-11, RULING-12, QUESTION-6 (B)) ---------

RULES_CORE = PLUGIN / "SessionReportRules.cs"


def _axis_numbers():
    """The colour the page writes its axis numbers in: the report's muted ink
    (SessionReportRules.MUTED_HEX), which the view's MUTED_OPEN wears. At the
    beta 11 trial join (claude/b11-trial-1201) the stack's raw #8FA3B8 became
    that theme token, the client fold's mapping of the same ink (ask 9 stage C)."""
    view = strip_comments_only(VIEW.read_text(encoding="utf-8"))
    assert 'MUTED_OPEN = "<color=" + SessionReportRules.MUTED_HEX + ">";' in view
    m = re.search(r'MUTED_HEX = "(#[0-9A-Fa-f]{6})"', strip_comments_only(RULES_CORE.read_text(encoding="utf-8")))
    assert m
    return m.group(1)


def _hex(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _view_colour(name):
    """A colour constant of the view as 8-bit RGB (`new Color(64f / 255f, ...)`)."""
    whole = strip_comments_only(VIEW.read_text(encoding="utf-8"))
    m = re.search(r"static readonly Color " + name + r" = new Color\(([^)]*)\);", whole)
    assert m, name
    out = []
    for term in m.group(1).split(",")[:3]:
        num, _, den = term.replace("f", "").strip().partition("/")
        out.append(round(float(num) / (float(den) if den else 1.0) * 255))
    return tuple(out)


COLOUR_RULES = PLUGIN / "SessionReportRules.cs"


def _band():
    """The dark band SessionReportRules.SnapTint holds a series colour to, read
    from the client's own declaration (TINT_L_MIN, TINT_L_MAX, TINT_C_MIN,
    TINT_C_GREY), never restated here."""
    rules = strip_comments_only(COLOUR_RULES.read_text(encoding="utf-8"))
    out = {}
    for name in ("TINT_L_MIN", "TINT_L_MAX", "TINT_C_MIN", "TINT_C_GREY"):
        m = re.search(r"\b" + name + r" = (-?[0-9.]+)f\b", rules)
        assert m, name
        out[name] = float(m.group(1))
    return out


def _snap_tint(rgb, band):
    """SessionReportRules.SnapTint over 8-bit RGB, line for line (OKLab: hue
    kept, lightness clamped to the band, chroma raised to its floor, then eased
    back by 0.92 until the colour is inside the sRGB gamut)."""
    def lin(c):
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    def gam(c):
        return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055

    def cbrt(x):
        return x ** (1 / 3) if x >= 0 else -((-x) ** (1 / 3))

    def clamp01(v):
        return 0.0 if v < 0 else 1.0 if v > 1 else v

    def from_oklab(lum, a, b):
        l_ = lum + 0.3963377774 * a + 0.2158037573 * b
        m_ = lum - 0.1055613458 * a - 0.0638541728 * b
        s_ = lum - 0.0894841775 * a - 1.2914855480 * b
        l, m, s = l_ ** 3, m_ ** 3, s_ ** 3
        return (gam(4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s),
                gam(-1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s),
                gam(-0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s))

    rl, gl, bl = (lin(clamp01(v / 255)) for v in rgb)
    l = cbrt(0.4122214708 * rl + 0.5363325363 * gl + 0.0514459929 * bl)
    m = cbrt(0.2119034982 * rl + 0.6806995451 * gl + 0.1073969566 * bl)
    s = cbrt(0.0883024619 * rl + 0.2817188376 * gl + 0.6299787005 * bl)
    lum = 0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s
    a = 1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s
    b = 0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s
    c, h = math.hypot(a, b), math.atan2(b, a)
    lum = min(max(lum, band["TINT_L_MIN"]), band["TINT_L_MAX"])
    if band["TINT_C_GREY"] <= c < band["TINT_C_MIN"]:
        c = band["TINT_C_MIN"]
    for _ in range(24):
        out = from_oklab(lum, c * math.cos(h), c * math.sin(h))
        if all(-0.002 <= v <= 1.002 for v in out):
            return tuple(round(clamp01(v) * 255) for v in out)
        c *= 0.92
    return tuple(round(clamp01(v) * 255) for v in from_oklab(lum, 0.0, 0.0))


def _player_colours():
    """Every colour the report can give a player whose part can draw a mark, as
    the client draws it. The route sends each player a colour by roster place
    (_REPORT_PALETTE); the client holds every colour it is sent to its dark
    band (SessionReportRules.SnapTint, ported above), gives a player it is sent
    none the next validated slot (SLOT_HEX), and the muted ink past eight
    (MUTED_HEX). A body names its own player colours only in the FFA lobby
    form, and that mode records no evidence, so none of its parts draws a mark.
    The port is held to the client's rule by the client's own fact: the eight
    slots are fixed points of the snap, which the harness asserts in C#
    ("colour: the eight validated slots are fixed points of the band snap")."""
    model = strip_comments_only(MODEL.read_text(encoding="utf-8"))
    assert "SnapTint(ref r, ref g, ref b);" in model, "the client no longer snaps a sent colour"
    assert "SLOTS[m.Players.Count - 1] : MUTED;" in model, "the client no longer takes a slot, then the muted ink"
    rules = strip_comments_only(COLOUR_RULES.read_text(encoding="utf-8"))
    m = re.search(r"SLOT_HEX =\s*\{([^}]*)\}", rules)
    assert m
    slots = [_hex(h) for h in re.findall(r'"(#[0-9A-Fa-f]{6})"', m.group(1))]
    muted = re.search(r'MUTED_HEX = "(#[0-9A-Fa-f]{6})"', rules)
    assert muted
    main = (REPO / "backend" / "api" / "main.py").read_text(encoding="utf-8")
    s = re.search(r"_REPORT_PALETTE = \(([^)]*)\)", main)
    assert s
    server = [_hex(h) for h in re.findall(r'"(#[0-9A-Fa-f]{6})"', s.group(1))]
    assert len(slots) == 8 and len(server) == 8
    band = _band()
    assert [_snap_tint(c, band) for c in slots] == slots, "the port does not hold the slots fixed"
    return sorted(set([_snap_tint(c, band) for c in server] + slots + [_hex(muted.group(1))]))


def _too_close_to_a_player(c, players, margin=40.0):
    """The player colours a state colour equals or sits within `margin` of
    (straight distance in 8-bit RGB): a near twin reads as the player's mark."""
    return [p for p in players if sum((a - b) ** 2 for a, b in zip(c, p)) ** 0.5 < margin]


def test_t12_neither_state_colour_is_a_player_colour():
    """RULING-11 (i): the not-active mark is a neutral light grey, brighter
    than the axis numbers; active stays cyan; neither equals, or sits near, any
    colour the report can give a player.
    The beta 11 trial join (claude/b11-trial-1201): the client fold draws each
    sent colour through the band snap, so the colours a player is drawn in are
    no longer the route's eight as sent. The two mutants pinned before (the
    mock-up's cyan (102,217,230), the route's sixth #66D9E6 as sent, and the
    first build's amber (1, 0.70, 0.28), one step from the seventh #FFB347)
    stand 72 and 83 from every drawn colour. MUTANTS now, each red here for its
    own reason: the drawn sixth colour one step off (20 up in red) is caught as
    that colour alone; and the mock-up's cyan, which the route's colour as sent
    catches, is not caught by the drawn set, so a colour set that skipped the
    snap is red here."""
    players = _player_colours()
    active, not_active = _view_colour("BAR_ACTIVE"), _view_colour("BAR_NOT_ACTIVE")
    assert not _too_close_to_a_player(active, players), active
    assert not _too_close_to_a_player(not_active, players), not_active
    sixth = _snap_tint(_hex("#66D9E6"), _band())
    assert sixth in players and sixth != _hex("#66D9E6")
    assert _too_close_to_a_player((sixth[0] + 20, sixth[1], sixth[2]), players) == [sixth], "mutant: the drawn sixth"
    assert _too_close_to_a_player((102, 217, 230), [_hex("#66D9E6")]) == [_hex("#66D9E6")], "mutant: as sent"
    assert _too_close_to_a_player((102, 217, 230), players) == [], "the drawn set, not the sent one"
    assert not_active == (205, 211, 219)
    assert max(not_active) - min(not_active) <= 16, "a neutral grey"

    def lum(c):
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
    assert lum(not_active) > lum(_hex(_axis_numbers())), "at least the axis numbers' contrast on the dark track"
    assert active[2] >= active[1] > active[0] + 100, "cyan"
    assert "BAR_MISS" not in strip_comments_only(VIEW.read_text(encoding="utf-8"))


def test_t12_a_state_key_mark_is_drawn_by_the_lane_marks_call():
    """RULING-12 (a): one shape and one colour per state. The lane's marks and
    the key's marks are drawn by the same call (DrawPressMark, whose shape is
    SessionReportRules.PressMarkSegments, executed by the harness: "mark (a)");
    the two state colours are read there and nowhere else."""
    mark = _cs_body(VIEW, "private static void DrawPressMark(float x, float y, float h, bool active)")
    assert "Color c = active ? BAR_ACTIVE : BAR_NOT_ACTIVE;" in mark
    assert "SessionReportRules.PressMarkSegments(y, h, active)" in mark
    bar = _cs_body(VIEW, "private static void DrawTimingBar(Rect t, SessionReportRules.TimingBar b, "
                         "string left, string right, string zero, bool big)")
    assert "DrawPressMark(t.x + t.width * b.X[i] - 1.5f, t.y, t.height, i < b.Act.Count && b.Act[i]);" in bar
    key = _cs_body(VIEW, "private static void DrawMineSet(Rect r, SessionReportModel.Mine y)")
    assert "DrawPressMark(tx, ky, 18f, true);" in key and "DrawPressMark(kx, ky, 18f, false);" in key
    assert key.index("DrawPressMark(tx, ky, 18f, true);") < key.index("y.KeyActive")
    assert key.index("DrawPressMark(kx, ky, 18f, false);") < key.index("y.KeyMiss")
    whole = strip_comments_only(VIEW.read_text(encoding="utf-8"))
    for name in ("BAR_ACTIVE", "BAR_NOT_ACTIVE"):
        assert len(re.findall(r"\b" + name + r"\b", whole)) == 2, name   # its declaration and DrawPressMark


_BAR_SIG = ("private static void DrawTimingBar(Rect t, SessionReportRules.TimingBar b, "
            "string left, string right, string zero, bool big)")
_PRESS_LOOP = "for (int i = 0; i < b.X.Count; i++)"
_PRESS_CALL = "DrawPressMark(t.x + t.width * b.X[i] - 1.5f, t.y, t.height, i < b.Act.Count && b.Act[i]);"
_ZERO_CALL = "DrawZeroMark(t, b.Zero);"


def _check_zero_mark_under_the_presses(bar):
    """FIX 3: in DrawTimingBar's own span the 0 mark is drawn by one call, and
    it and the edge marks stand before the press loop; after the loop no mark
    is filled (only the two count labels follow)."""
    loop = bar.index(_PRESS_LOOP)
    assert "b.Zero" in bar and bar.index("b.Zero") < loop, "FIX 3: the 0 mark is painted after the press marks"
    assert bar.count(_ZERO_CALL) == 1 and bar.count("b.Zero") == 1, "FIX 3: the 0 mark is not drawn by one call"
    assert bar.index("if (b.Left > 0) DrawEdgeMark(t, true);") < loop
    assert bar.index("if (b.Right > 0) DrawEdgeMark(t, false);") < loop
    after = bar[loop:].replace(_PRESS_LOOP, "", 1).replace(_PRESS_CALL, "", 1)
    assert "Fill(" not in after and "Draw" not in after and "b.Zero" not in after, \
        "FIX 3: a mark is painted over the track after the press marks"


def _contrast(a, b):
    def lin(v):
        v = v / 255.0
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4

    def lum(c):
        r, g, bl = (lin(x) for x in c)
        return 0.2126 * r + 0.7152 * g + 0.0722 * bl
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_fix3_the_zero_mark_is_painted_under_the_presses_and_each_state_reads_on_it():
    """RULING-17 FIX 3 (X1): the 0 mark and the edge marks are painted before
    the press marks; the mark's line through the track is a colour on which
    both press colours stand at a contrast of 3 or more, and which stands at 3
    or more on the track; its two white stubs lie outside the track (above
    and below it), where no press mark is drawn."""
    bar = _cs_body(VIEW, _BAR_SIG)
    _check_zero_mark_under_the_presses(bar)
    line, track = _view_colour("ZERO_MARK_LINE"), _view_colour("BAR_TRACK")
    for name in ("BAR_ACTIVE", "BAR_NOT_ACTIVE"):
        assert _contrast(_view_colour(name), line) >= 3.0, name
    assert _contrast(line, track) >= 3.0
    mark = _cs_body(VIEW, "private static float DrawZeroMark(Rect t, float zero)")
    fills = re.findall(r"Fill\(new Rect\(([^;]*)\), ([A-Za-z_.]+)\);", mark)
    assert sorted(c for _, c in fills) == ["Color.white", "Color.white", "ZERO_MARK_LINE"], fills
    stubs = [r for r, c in fills if c == "Color.white"]
    assert any("t.y - 6f, 4f, 6f" in r for r in stubs) and any("t.yMax, 4f, 6f" in r for r in stubs), stubs


def test_fix3_mutant_the_zero_mark_after_the_presses_reds():
    """RULING-17 FIX 3: the bar's body with the 0 mark's call moved after the
    press loop (the order before the fix) reds the order check; control: the
    tree's body."""
    bar = _cs_body(VIEW, _BAR_SIG)
    _check_zero_mark_under_the_presses(bar)
    mutant = bar.replace(_ZERO_CALL, "", 1).replace(_PRESS_CALL, _PRESS_CALL + "\n            " + _ZERO_CALL, 1)
    assert mutant != bar
    with pytest.raises(AssertionError, match="FIX 3: the 0 mark is painted after the press marks"):
        _check_zero_mark_under_the_presses(mutant)


def test_t12_the_bar_head_and_the_count_column_never_read_as_one_count():
    """RULING-12 (b): the bar's head says which presses it shows ("presses
    that met a shot"); the count column beside it names ALL shots that reached
    the player and shows the record's whole total (Hits), never the bar's own
    count (Drawn), which it names apart when the two differ."""
    build = _cs_body(MODEL, "internal static Mine BuildMine(Model m, Envelope env)")
    assert 'y.BarTitle = I18n.Tr("Block timing: presses that met a shot");' in build
    assert 'y.SetLabels[0] = I18n.Tr("Shots that reached the player");' in build
    side = _cs_body(MODEL, "private static MineSide BuildSide(Model m, Envelope env, string id, List<PlayStats> parts)")
    assert 's.SetValues[0] = set.Hits.HasValue ? set.Hits.Value.ToString(INV) : "-";' in side
    assert ('s.SetSubs[0] = set.Hits.HasValue && set.Hits.Value != set.Drawn ? I18n.TrF("({0} drawn)", set.Drawn) : "";'
            in side)
    lane = _cs_body(MODEL, "private static MineLane BuildLane(PlayStats p)")
    assert 'string hits = p.Hits.HasValue ? p.Hits.Value.ToString(INV) : "-";' in lane
    assert 'I18n.TrF("{0} shots reached the player", hits)' in lane
    compose = _cs_body(RULES, "internal static TimingBar ComposeBar(IList<PlayStats> games)")
    assert "if (p.Hits.HasValue) hits += p.Hits.Value; else hitsKnown = false;" in compose
    assert "b.Drawn += p.Drawn;" in compose
    view = _cs_body(VIEW, "private static void DrawMineSet(Rect r, SessionReportModel.Mine y)")
    assert view.index("y.BarTitle") < view.index("y.SetLabels[k]")
    assert "s.SetValues[k]" in view and "s.SetSubs[k]" in view


def test_fa_the_view_draws_the_aim_pictures_from_the_models_one_top_fractions():
    """RULING-16 F-A: the model computes both players' fractions on one top
    (SessionReportRules.AimFractions, executed by the harness: "aim F-A");
    the view only multiplies each fraction by the picture's height."""
    build = _cs_body(MODEL, "internal static Mine BuildMine(Model m, Envelope env)")
    assert "var aimF = AimFractions(y.Sides.ConvertAll(s => s.AimH));" in build \
        and "y.Sides[si].AimF = aimF[si];" in build, "F-A: the model does not set the one-top fractions"
    draw = _cs_body(VIEW, "private static void DrawAimHist(Rect r, float[] frac, Color c)")
    assert "float h = r.height * frac[k];" in draw and draw.count("/") == 1 and "foreach" not in draw, \
        "F-A: the view scales the aim picture itself"
    view = strip_comments_only(VIEW.read_text(encoding="utf-8"))
    assert "y.Sides[s].AimF, y.Sides[s].Tint);" in view and "y.Sides[s].AimH" not in view, \
        "F-A: the view draws from the raw histogram"


def test_t12_the_aim_spread_reads_in_degrees_and_the_model_keeps_mrad():
    """RULING-11 (ii): the value and the histogram's axis are written in
    degrees with one decimal (SessionReportRules.AimDegrees, executed by the
    harness: "aim (ii)"); the record's edges and the histogram stay mrad."""
    side = _cs_body(MODEL, "private static MineSide BuildSide(Model m, Envelope env, string id, List<PlayStats> parts)")
    assert 'I18n.TrF("{0}-{1}°", AimDeg(bin), AimDeg(bin + 1))' in side
    assert 'I18n.TrF("{0}+°", AimDeg(bin))' in side
    build = _cs_body(MODEL, "internal static Mine BuildMine(Model m, Envelope env)")
    assert 'y.AimAxis = I18n.Tr("aim error, degrees");' in build
    assert "y.AimLo = AimDeg(0);" in build and 'y.AimHi = AimDeg(PS_AIM_BINS - 1) + "+";' in build
    deg = _cs_body(MODEL, "private static string AimDeg(int i)")
    assert "CombatEvidenceCore.AIM_EDGES" in deg and "AimDegrees(e[i])" in deg
    model = strip_comments_only(MODEL.read_text(encoding="utf-8"))
    lits = re.findall(r'I18n\.TrF?\("((?:[^"\\]|\\.)*)"', model)
    assert not [s for s in lits if "mrad" in s]
    rules = strip_comments_only(RULES.read_text(encoding="utf-8")).replace("\r\n", "\n")
    assert ('internal static string AimDegrees(long mrad)\n'
            '            => (mrad * 180.0 / (Math.PI * 1000.0)).ToString("F1", CultureInfo.InvariantCulture);') in rules
    core = strip_comments_only((PLUGIN / "CombatEvidenceCore.cs").read_text(encoding="utf-8"))
    assert ("internal static readonly long[] AIM_EDGES = "
            "{ 0, 5, 10, 20, 35, 50, 75, 100, 150, 200, 300, 400, 600, 800, 1200, 2000 };") in core


def test_t12_a_tile_head_wraps_inside_its_tile():
    """RULING-11 (iii): the head is laid by SessionReportRules.HeadRows (the
    harness's "head (iii)" cases) in at most two rows of the tile's inner
    width, measured with the style that draws it; the values sit under the two
    rows. test_session_stats_heads_drawn.py draws every locale's longest head."""
    tiles = _cs_body(VIEW, "private static void DrawMineTiles(Rect r, SessionReportModel.Mine y)")
    assert "var head = TileHeadRows(y.Sides[0].Tiles[i].Label, t.width - 20f);" in tiles
    assert "new Rect(t.x + 10f, t.y + 4f + k * TILE_HEAD_ROW_H, t.width - 20f, TILE_HEAD_ROW_H)" in tiles
    assert "float top = t.y + 8f + 2f * TILE_HEAD_ROW_H;" in tiles and "float vy = top + s * 50f;" in tiles
    rows = _cs_body(VIEW, "private static List<string> TileHeadRows(string head, float w)")
    assert 'SessionReportRules.HeadRows(head ?? "", s => stSmall.CalcSize(new GUIContent(s)).x, w, 2)' in rows
    assert "const float TILE_HEAD_ROW_H = 20f;" in strip_comments_only(VIEW.read_text(encoding="utf-8"))


def test_t12_the_stream_shows_the_set_page_alone_for_twice_the_page_time():
    """RULING-10 and RULING-11: the stream keeps the report's own page order
    (the set page after Progress), shows the set page alone (no game rows)
    when MineLanes gives a lane, and keeps it on screen twice the
    standard page time: one constant beside the standard one."""
    core = strip_comments_only(RULES_CORE.read_text(encoding="utf-8"))
    assert core.count("internal const float BROADCAST_MINE_PAGE_TIMES = 2f;") == 1
    beside = core.index("internal const float BROADCAST_MINE_PAGE_TIMES") - core.index("internal const float BROADCAST_PAGE_SECONDS")
    assert 0 < beside < 800, beside
    dwell = _cs_body(RULES_CORE, "internal static float BroadcastDwellOf(int page, int firstMine, int minePages, float configured)")
    assert "float d = BroadcastPageDwell(configured);" in dwell and "d * BROADCAST_MINE_PAGE_TIMES" in dwell
    rules = strip_comments_only(RULES.read_text(encoding="utf-8")).replace("\r\n", "\n")
    assert ("internal static int BroadcastMinePages(Envelope env)\n"
            "            => MineLanes(env).Count > 0 ? 1 : 0;") in rules
    mine = _cs_body(VIEW, "private static void DrawMine(Rect body, SessionReportModel.Model m, int sub, bool rows)")
    assert mine.index("DrawMineTiles(") < mine.index("if (!rows) return;") < mine.index("mineStarts[sub]")
    b = _cs_body(VIEW, "internal static int DrawBroadcast(SessionReportModel.Model m, int pg)")
    assert "int mine = SessionReportRules.BroadcastMinePages(m.Env);" in b
    assert "int pages = SessionReportModel.FIXED_PAGES + mine + Mathf.Max(1, buildPages);" in b
    tick = _cs_body(POST, "public static void Tick(bool directorIdleNoTicket)")
    assert ("_pageRemaining = SessionReportRules.BroadcastDwellOf(_pageIdx, SessionReportModel.FIXED_PAGES, "
            "_srMinePages, PageSecondsConfigured());") in tick


def _view_float(name):
    m = re.search(r"\b" + name + r" = ([0-9.]+)f", strip_comments_only(VIEW.read_text(encoding="utf-8")))
    assert m, name
    return float(m.group(1))


def _stream_scale():
    m = re.search(r"internal const float STREAM_MINE_SCALE = ([0-9.]+)f;",
                  strip_comments_only(RULES_CORE.read_text(encoding="utf-8")))
    assert m
    return float(m.group(1))


def _page_inside_the_stream_frame(scale, page_h, screen_w=1920.0, screen_h=1080.0):
    """The set page as DrawStreamMine draws it at the broadcast's resolution:
    the body of ContentRect/BodyRect, the page laid in body / scale and drawn
    through a scale matrix. Its screen rect, and whether that stays inside the
    frame and inside the body (above the footer)."""
    side = min(40.0, screen_w * 0.03)
    cx, cy, cw, ch = side, 22.0, screen_w - 2 * side, screen_h - 44.0
    bx, by, bw, bh = cx, cy + 90.0, cw, ch - 90.0 - 50.0
    x0, y0 = (bx / scale) * scale, (by / scale) * scale
    x1, y1 = x0 + (bw / scale) * scale, y0 + page_h * scale
    inside = x0 >= 0 and y0 >= 0 and x1 <= screen_w and y1 <= screen_h and y1 <= by + bh
    return (x0, y0, x1, y1), inside


def test_t12_the_stream_draws_its_page_under_a_scale_of_its_own():
    """QUESTION-8 (B) (RULING-14): the stream draws the "Your play" set page
    under ONE constant scale so it reads as the taken mock-up does; F5 keeps
    the view's sizes. The page drawn under the scale stays inside the stream's
    frame at the broadcast's 1920x1080 (nothing cut at an edge, nothing over
    the footer). MUTANTS, each red here: a scale of 2 (the page runs past the
    body's foot), and the game rows drawn on the stream's page too. The
    runtime guard (StreamPageScale: 1 where the page would not fit) is
    executed by the harness ("stream scale" cases)."""
    scale = _stream_scale()
    assert scale == 1.6
    core = strip_comments_only(RULES_CORE.read_text(encoding="utf-8"))
    assert core.count("STREAM_MINE_SCALE = ") == 1
    assert "StreamPageFits(bx, by, bw, bh, pageH, STREAM_MINE_SCALE, sw, sh) ? STREAM_MINE_SCALE : 1f" in core
    view = strip_comments_only(VIEW.read_text(encoding="utf-8"))
    assert "float W = Screen.width, H = Screen.height, side = Mathf.Min(40f, W * 0.03f);" in view
    assert "return new Rect(side, 22f, W - 2f * side, H - 44f);" in view
    assert "=> new Rect(content.x, content.y + 90f, content.width, content.height - 90f - 50f);" in view
    page_h = _view_float("MINE_SET_H") + _view_float("MINE_GAP") + _view_float("MINE_TILES_H")
    rect, inside = _page_inside_the_stream_frame(scale, page_h)
    assert inside, rect
    assert not _page_inside_the_stream_frame(2.0, page_h)[1], "mutant: a scale of 2"
    rows_too = page_h + _view_float("MINE_ROWS_HEAD") + _view_float("MINE_ROW_H")
    assert not _page_inside_the_stream_frame(scale, rows_too)[1], "mutant: the game rows on the stream's page"
    s = _cs_body(VIEW, "private static void DrawStreamMine(Rect body, SessionReportModel.Model m)")
    assert "float pageH = MINE_SET_H + MINE_GAP + MINE_TILES_H;" in s
    assert ("SessionReportRules.StreamPageScale(body.x, body.y, body.width, body.height, pageH, "
            "Screen.width, Screen.height)") in s
    assert "GUI.matrix = saved * Matrix4x4.Scale(new Vector3(k, k, 1f));" in s
    assert "DrawMine(new Rect(body.x / k, body.y / k, body.width / k, body.height / k), m, 0, false);" in s
    assert s.index("finally") < s.index("GUI.matrix = saved;", s.index("finally"))
    b = _cs_body(VIEW, "internal static int DrawBroadcast(SessionReportModel.Model m, int pg)")
    assert "if (mine > 0 && pg == SessionReportModel.FIXED_PAGES) DrawStreamMine(body, m);" in b
    assert view.count("DrawStreamMine(") == 2   # its declaration and DrawBroadcast: F5 never scales
    assert "DrawStreamMine" not in _cs_body(VIEW, "public static void Draw()")


def test_t12_question_6_the_two_lines_are_neutral_and_the_title_stays():
    """QUESTION-6 = (B) (RULING-10C): the two lines speak to no reader; the
    page's title "Your play" stays."""
    model = strip_comments_only(MODEL.read_text(encoding="utf-8"))
    assert 'y.Missing = I18n.Tr("Play stats are not in this report");' in model
    assert 'I18n.TrF("middle time after sight came back, {0} times", xs.Count)' in model
    assert "Your play stats are not in this report" not in model and "after you saw them again" not in model
    assert 'var y = new Mine { Title = I18n.Tr("Your play") };' in model

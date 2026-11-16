"""The profile's shown streaks read the server's number only.

The profile's casual "Streak" was once counted on the client by CalcStreak
over the casual rows of the loaded match history (bug report 463). The
player-stats answer carries current_casual_streak and
current_ranked_game_streak, signed ints (negative = a loss streak) from the
server's full-history walks. A series a moderator voided stays out of every
streak a player is shown, and only the server's walks can leave it out: the
loaded history rows include voided games and cannot mark them. So the profile
shows the server's number and nothing else; a 0 from the server is a real 0
(the server sends both fields; JsonUtility leaves an absent key 0).

This file pins, in the plugin source:

(a) PlayerStatsData declares `public int current_casual_streak;` and
    `public int current_ranked_game_streak;`, and that class is filled by
    JsonUtility.FromJson<PlayerStatsData>.
(b) In RefreshMyStats the casual streak `st` is exactly
    `s.current_casual_streak`, and its line is blank only when both figures
    on it are 0 (`if(st!=0||s.best_casual_streak>0)`); a current 0 with a best
    above 0 shows the 0 through the W key, then the best, as the ranked line
    does (review music2b-r1 L1).
(c) In RefreshMyStats the ranked game streak `gCur` is exactly
    `s.current_ranked_game_streak`.
(d) No local walk stands behind either: no CalcStreak is declared or called
    anywhere in the plugin.
(e) Provenance of the SHOWN value, for both streaks: between the declaration
    from the server's field and the variable's last use in RefreshMyStats,
    nothing writes it (no plain or compound assignment, no increment or
    decrement, no ref, out or in pass), and the text handed to the UI is built
    from it (the casual text in its SetText call, the ranked text in `l1`):
    the figure argument of the streak text behind the W key is the variable,
    behind the L key its negation, and nothing else (review music2b-r2, G4).
    The other streak sites (the Top Streaks leaderboard columns in NativeUI,
    ProfileCard's series streak, TitleLaddersUI's runs) hold no local between
    the server's field and the text: each formats the parsed field where it is
    read, so this check has nothing to cover there.

Each check is a function over source text. The planted controls below feed
each one a small made-up source that breaks its own rule and nothing else,
and the mutant puts the old fall-back back into the real source.
"""
import io
import os
import re

from _cs_structure import code_of

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
PLUGIN = os.path.join(REPO, "plugin")

STATS_CLASS = "public class PlayerStatsData"
PROFILE = "private static void RefreshMyStats()"


def _read(name):
    with io.open(os.path.join(PLUGIN, name), encoding="utf-8") as fh:
        return fh.read()


def _flat(text):
    return re.sub(r"\s+", "", text)


def field_problems(api_src):
    problems = []
    block = _flat(code_of(api_src, STATS_CLASS))
    for field in ("current_casual_streak", "current_ranked_game_streak"):
        n = block.count("publicint%s;" % field)
        if n != 1:
            problems.append("PlayerStatsData declares `public int %s;` %d times, not once" % (field, n))
    if "JsonUtility.FromJson<PlayerStatsData>(" not in _flat(api_src):
        problems.append("no JsonUtility.FromJson<PlayerStatsData>( fills the class")
    return problems


def _initializer(native_src, var):
    """The text after `int <var>=` up to its `;`, inside RefreshMyStats (exactly
    one such declaration there), whitespace removed."""
    body = _flat(code_of(native_src, PROFILE))
    starts = [m.end() for m in re.finditer(r"(?<![\w.])int%s=" % re.escape(var), body)]
    if len(starts) != 1:
        return None, "RefreshMyStats declares `int %s=` %d times, not once" % (var, len(starts))
    end = body.find(";", starts[0])
    return body[starts[0]:end], None


def casual_problems(native_src):
    init, err = _initializer(native_src, "st")
    if err:
        return [err]
    problems = []
    if init != "s.current_casual_streak":
        problems.append("the casual streak is not the server's number alone: %r" % init)
    body = _flat(code_of(native_src, PROFILE))
    if body.count("if(st!=0||s.best_casual_streak>0){") != 1 or "if(st!=0){" in body:
        problems.append("the casual streak line is not blank exactly when both st and the best are 0")
    if "UIFactory.SetText(txtCasualStrk,(st>=0?I18n.TrF(" not in body:
        problems.append("a current casual streak of 0 is not shown through the W key")
    return problems


def ranked_problems(native_src):
    init, err = _initializer(native_src, "gCur")
    if err:
        return [err]
    if init != "s.current_ranked_game_streak":
        return ["the ranked game streak is not the server's number alone: %r" % init]
    return []


# A write to a local: a plain or compound assignment, an increment or decrement
# on either side, or a pass by ref or out. `{v}` is the variable's name.
_WRITES = (
    r"(?<![\w.]){v}\s*(?:=(?!=)|\+=|-=|\*=|/=|%=|&=|\|=|\^=|<<=|>>=|\?\?=|\+\+|--)",
    r"(?:\+\+|--)\s*{v}\b",
    r"\b(?:ref|out|in)\s+{v}\b",
)

# Where the UI is handed each shown streak's text (ruling 9's two streaks): the
# SetText call, and the local the text is built in when it is not built in the
# call itself.
SHOWN = {
    "st": ("UIFactory.SetText(txtCasualStrk,", None),
    "gCur": ("UIFactory.SetText(txtRankedStrk,", "l1"),
}


def _call_text(flat, at):
    """The flat text of the call whose `(` is the first one at or after `at`."""
    i = flat.find("(", at)
    depth = 0
    for j in range(i, len(flat)):
        if flat[j] == "(":
            depth += 1
        elif flat[j] == ")":
            depth -= 1
            if depth == 0:
                return flat[i:j + 1]
    return flat[i:]


def provenance_problems(native_src, var):
    """Between the declaration `int <var>=<server field>;` and the variable's
    last use inside RefreshMyStats nothing writes the variable, and the text
    the UI is handed is built from it."""
    code = code_of(native_src, PROFILE)
    decl = [m for m in re.finditer(r"(?<![\w.])int\s+%s\s*=" % re.escape(var), code)]
    if len(decl) != 1:
        return ["RefreshMyStats declares `int %s=` %d times, not once" % (var, len(decl))]
    start = code.find(";", decl[0].end()) + 1
    ident = re.compile(r"(?<![\w.])%s\b" % re.escape(var))
    uses = [m.end() for m in ident.finditer(code, start)]
    span = code[start:uses[-1] + 2] if uses else ""
    out = []
    for pat in _WRITES:
        for m in re.finditer(pat.format(v=re.escape(var)), span):
            out.append("RefreshMyStats writes %s after its declaration: %r" % (var, _flat(m.group(0))))
    call, local = SHOWN[var]
    flat = _flat(code[start:])
    # Every non-blank text this member hands that UI line (the blank `""` of
    # the no-streak case shows no figure).
    shown = [(m.start(), _call_text(flat, m.start())) for m in re.finditer(re.escape(call), flat)]
    shown = [(at, text) for at, text in shown if not text.endswith(',"")')]
    if not shown:
        return out + ["RefreshMyStats hands the UI no %s text" % var]
    for at, text in shown:
        if local is not None:
            if not re.match(r"\(txtRankedStrk,%s\+" % local, text):
                out.append("the %s text handed to the UI is not built in %s" % (var, local))
                continue
            d = flat.rfind("string%s=" % local, 0, at)
            text = flat[d:flat.find(";", d)] if d >= 0 else ""
        out.extend(figure_problems(text, var))
    return out


def _top_args(inner):
    """The top-level arguments of a call's flat inner text; a string literal is
    kept whole (a comma or a bracket inside it is not structure)."""
    args, cur, depth, quoted, i = [], [], 0, False, 0
    while i < len(inner):
        ch = inner[i]
        cur.append(ch)
        if quoted:
            if ch == "\\" and i + 1 < len(inner):
                cur.append(inner[i + 1])
                i += 1
            elif ch == '"':
                quoted = False
        elif ch == '"':
            quoted = True
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif ch == "," and depth == 0:
            cur.pop()
            args.append("".join(cur))
            cur = []
        i += 1
    args.append("".join(cur))
    return args


_STREAK_KEY = re.compile(r'\{1\}([WL])</color>"$')


def figure_problems(text, var):
    """The streak texts in `text` (flat) are the I18n.TrF calls whose format
    ends in the W or the L key; the figure argument of each (the last) is the
    variable behind the W key and its negation behind the L key, and nothing
    else - one of each (review music2b-r2, G4)."""
    figs = {"W": [], "L": []}
    for m in re.finditer(r"I18n\.TrF\(", text):
        args = _top_args(_call_text(text, m.start())[1:-1])
        k = _STREAK_KEY.search(args[0])
        if k:
            figs[k.group(1)].append(args[-1])
    out = []
    for key, want in (("W", var), ("L", "-" + var)):
        if figs[key] != [want]:
            out.append("the %s text's %s figure is not %s alone: %s" % (var, key, want, figs[key]))
    return out


def local_walk_problems(sources):
    out = []
    for name, src in sorted(sources.items()):
        if re.search(r"\bCalcStreak\b", _flat_code(src)):
            out.append("%s names CalcStreak" % name)
    return out


def _flat_code(src):
    # comments out, so prose naming the old function cannot fail the check
    src = re.sub(r"/\*.*?\*/", " ", src, flags=re.S)
    return re.sub(r"//[^\n]*", " ", src)


def _plugin_sources():
    return {n: _read(n) for n in sorted(os.listdir(PLUGIN)) if n.endswith(".cs")}


# -- the plugin -----------------------------------------------------------------

def test_a_the_stats_class_declares_both_streaks():
    assert field_problems(_read("ApiClient.cs")) == []


def test_b_the_casual_streak_is_the_servers_number_only():
    assert casual_problems(_read("NativeUI.cs")) == []


def test_c_the_ranked_game_streak_is_the_servers_number_only():
    assert ranked_problems(_read("NativeUI.cs")) == []


def test_d_no_local_walk_stands_behind_a_shown_streak():
    assert local_walk_problems(_plugin_sources()) == []


def test_e_both_shown_streaks_reach_the_ui_unchanged_from_the_server():
    native = _read("NativeUI.cs")
    assert provenance_problems(native, "st") == []
    assert provenance_problems(native, "gCur") == []


DECLS = {"st": "int st=s.current_casual_streak;", "gCur": "int gCur=s.current_ranked_game_streak;"}
LATER_WRITES = {
    "plain": ("{v}=Recount(rows);", "{v}="),
    "compound": ("{v}+=Recount(rows);", "{v}+="),
    "ref": ("Recount(ref {v});", "ref{v}"),
}


def test_mutants_a_later_write_to_a_shown_streak_is_red():
    native = _read("NativeUI.cs")
    for var, decl in DECLS.items():
        assert native.count(decl) == 1
        for kind, (stmt, flat) in LATER_WRITES.items():
            mutant = native.replace(decl, decl + stmt.format(v=var), 1)
            got = provenance_problems(mutant, var)
            assert got == ["RefreshMyStats writes %s after its declaration: %r" % (var, flat.format(v=var))], (var, kind, got)
            # red for that reason alone: the other streak and the other checks hold
            other = "gCur" if var == "st" else "st"
            assert provenance_problems(mutant, other) == [], (var, kind)


# The streak texts as the source writes them, and their figure arguments.
FIGURES = {
    "st": {"W": ('"  <color={0}>Streak: {1}W</color>",c,st)', "st"),
           "L": ('"  <color={0}>Streak: {1}L</color>",c,-st)', "-st")},
    "gCur": {"W": ('"  <color={0}>Game streak: {1}W</color>",gc,gCur)', "gCur"),
             "L": ('"  <color={0}>Game streak: {1}L</color>",gc,-gCur)', "-gCur")},
}
# Per route, the figure put in place of the right one: another local of the
# member (sweepG, gBest), and an arithmetic expression on the variable.
FIGURE_ROUTES = {
    "another local": {"st": {"W": "sweepG", "L": "-sweepG"}, "gCur": {"W": "gBest", "L": "-gBest"}},
    "arithmetic": {"st": {"W": "st+1", "L": "-st+1"}, "gCur": {"W": "gCur+1", "L": "-gCur+1"}},
}


def test_mutants_a_shown_streak_figure_other_than_the_variable_is_red():
    native = _read("NativeUI.cs")
    assert provenance_problems(native, "st") == [] and provenance_problems(native, "gCur") == []
    for route, per_var in FIGURE_ROUTES.items():
        for var, per_key in per_var.items():
            for key, fig in per_key.items():
                text, right = FIGURES[var][key]
                assert native.count(text) == 1, text
                mutant = native.replace(text, text[:-len(right) - 1] + fig + ")", 1)
                got = provenance_problems(mutant, var)
                assert got == ["the %s text's %s figure is not %s alone: %s" % (var, key, right, [fig])], (route, var, key, got)
                other = "gCur" if var == "st" else "st"
                assert provenance_problems(mutant, other) == [], (route, var, key)


def test_mutant_the_old_fallbacks_put_back_are_red():
    native = _read("NativeUI.cs")
    flat = "int st=s.current_casual_streak;"
    assert native.count(flat) == 1
    m1 = native.replace(flat, "int st=s.current_casual_streak!=0?s.current_casual_streak:(sC.Count>0?CalcStreak(sC):0);", 1)
    assert casual_problems(m1)
    flat_g = "int gCur=s.current_ranked_game_streak;"
    assert native.count(flat_g) == 1
    m2 = native.replace(flat_g, "int gCur=s.current_ranked_game_streak!=0?s.current_ranked_game_streak:(sR.Count>0?CalcStreak(sR):0);", 1)
    assert ranked_problems(m2)
    assert local_walk_problems({"NativeUI.cs": m2}) == ["NativeUI.cs names CalcStreak"]


# -- planted controls (made-up sources, so a change to the plugin cannot move them)

_API_OK = ("namespace X { class ApiClient { public class PlayerStatsData { public int best_casual_streak; "
           "public int current_casual_streak; public int current_ranked_game_streak; } "
           "void F(string r) { var d = JsonUtility.FromJson<PlayerStatsData>(r); } } }")
_NAT_OK = ("class N { private static void RefreshMyStats(){var s=Get();var sC=Rows();"
           "{int gCur=s.current_ranked_game_streak;Show(gCur);}"
           "{int st=s.current_casual_streak;"
           "if(st!=0||s.best_casual_streak>0){UIFactory.SetText(txtCasualStrk,(st>=0?I18n.TrF(\"W\",st)"
           ":I18n.TrF(\"L\",-st)));}else Show(0);}} }")


def test_the_well_formed_controls_pass():
    assert field_problems(_API_OK) == []
    assert casual_problems(_NAT_OK) == []
    assert ranked_problems(_NAT_OK) == []
    assert local_walk_problems({"N.cs": _NAT_OK}) == []


def test_a_planted_missing_field_fails_the_field_check():
    planted = _API_OK.replace("public int current_ranked_game_streak; ", "")
    assert planted != _API_OK
    assert field_problems(planted)


def test_a_planted_casual_fallback_fails_the_casual_and_walk_checks():
    planted = _NAT_OK.replace("int st=s.current_casual_streak;",
                              "int st=s.current_casual_streak!=0?s.current_casual_streak:(sC.Count>0?CalcStreak(sC):0);")
    assert planted != _NAT_OK
    assert casual_problems(planted)
    assert ranked_problems(planted) == []
    assert local_walk_problems({"N.cs": planted})


def test_a_planted_line_for_a_zero_streak_fails_the_casual_check():
    planted = _NAT_OK.replace("if(st!=0||s.best_casual_streak>0){", "if(st!=0||sC.Count>0){")
    assert planted != _NAT_OK
    assert casual_problems(planted)


def test_mutant_the_casual_line_blank_while_a_best_exists_is_red():
    """L1: the line was blank whenever the current streak was 0, even with a
    best above 0. Putting that condition back, or the W key for a strictly
    positive current only, is red."""
    native = _read("NativeUI.cs")
    cond = "if(st!=0||s.best_casual_streak>0){"
    assert native.count(cond) == 1
    assert casual_problems(native.replace(cond, "if(st!=0){", 1)) == [
        "the casual streak line is not blank exactly when both st and the best are 0"]
    key = "UIFactory.SetText(txtCasualStrk,(st>=0?"
    assert native.count(key) == 1
    assert casual_problems(native.replace(key, "UIFactory.SetText(txtCasualStrk,(st>0?", 1)) == [
        "a current casual streak of 0 is not shown through the W key"]


def test_a_planted_ranked_fallback_fails_only_the_ranked_check():
    planted = _NAT_OK.replace("int gCur=s.current_ranked_game_streak;",
                              "int gCur=s.current_ranked_game_streak!=0?s.current_ranked_game_streak:0;")
    assert planted != _NAT_OK
    assert ranked_problems(planted)
    assert casual_problems(planted) == []


def test_a_comment_naming_the_old_walk_is_not_a_walk():
    assert local_walk_problems({"N.cs": "/* CalcStreak was removed */ class N {} // CalcStreak"}) == []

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
    `s.current_casual_streak`, and its line is written only when `st!=0`
    (else the line is empty, as for a player without a streak).
(c) In RefreshMyStats the ranked game streak `gCur` is exactly
    `s.current_ranked_game_streak`.
(d) No local walk stands behind either: no CalcStreak is declared or called
    anywhere in the plugin.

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
    if "if(st!=0){" not in body or "if(st!=0||" in body:
        problems.append("the casual streak line is not written exactly when st!=0")
    return problems


def ranked_problems(native_src):
    init, err = _initializer(native_src, "gCur")
    if err:
        return [err]
    if init != "s.current_ranked_game_streak":
        return ["the ranked game streak is not the server's number alone: %r" % init]
    return []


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
           "if(st!=0){Show(st);}else Show(0);}} }")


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
    planted = _NAT_OK.replace("if(st!=0){", "if(st!=0||sC.Count>0){")
    assert planted != _NAT_OK
    assert casual_problems(planted)


def test_a_planted_ranked_fallback_fails_only_the_ranked_check():
    planted = _NAT_OK.replace("int gCur=s.current_ranked_game_streak;",
                              "int gCur=s.current_ranked_game_streak!=0?s.current_ranked_game_streak:0;")
    assert planted != _NAT_OK
    assert ranked_problems(planted)
    assert casual_problems(planted) == []


def test_a_comment_naming_the_old_walk_is_not_a_walk():
    assert local_walk_problems({"N.cs": "/* CalcStreak was removed */ class N {} // CalcStreak"}) == []

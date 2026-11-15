"""The profile's casual streak (bug report 463): the server's number first.

The profile's casual "Streak" was counted on the client by CalcStreak over the
casual rows of the loaded match history, which holds the newest 400 matches,
so a long streak stopped growing while "Best" (the server's full-history walk)
kept growing. The player-stats answer now carries current_casual_streak, a
signed int (negative = a loss streak) from the same walk as
best_casual_streak; a server without it leaves the key out, and JsonUtility
then leaves the field 0. The ranked game streak already reads its server
number this way.

This file pins three things in the plugin source:

(a) PlayerStatsData declares `public int current_casual_streak;`, and that
    class is filled by JsonUtility.FromJson<PlayerStatsData>.
(b) In RefreshMyStats the casual streak is the server's number when it is
    non-zero: the initializer of `st` is a conditional whose condition is
    `s.current_casual_streak!=0` and whose true branch is
    `s.current_casual_streak`, and the line is written when `st!=0` even
    with no casual rows loaded.
(c) The local count stays as the fallback: the same initializer still holds
    `sC.Count>0?CalcStreak(sC):0`.

Each check is a function over source text. The planted controls below feed
each one a small made-up source that breaks its own rule and nothing else.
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
    n = block.count("publicintcurrent_casual_streak;")
    if n != 1:
        problems.append("PlayerStatsData declares `public int current_casual_streak;` %d times, not once" % n)
    if "JsonUtility.FromJson<PlayerStatsData>(" not in _flat(api_src):
        problems.append("no JsonUtility.FromJson<PlayerStatsData>( fills the class")
    return problems


def _streak_initializer(native_src):
    """The text after `int st=` up to its `;`, inside RefreshMyStats (exactly
    one such declaration there), whitespace removed."""
    body = _flat(code_of(native_src, PROFILE))
    starts = [m.end() for m in re.finditer(r"(?<![\w.])intst=", body)]
    if len(starts) != 1:
        return None, "RefreshMyStats declares `int st=` %d times, not once" % len(starts)
    end = body.find(";", starts[0])
    return body[starts[0]:end], None


def prefers_server_problems(native_src):
    init, err = _streak_initializer(native_src)
    if err:
        return [err]
    problems = []
    if not init.startswith("s.current_casual_streak!=0?s.current_casual_streak:"):
        problems.append("the casual streak's initializer does not take s.current_casual_streak when it is non-zero: %r" % init)
    body = _flat(code_of(native_src, PROFILE))
    if "if(st!=0||sC.Count>0)" not in body:
        problems.append("the casual streak line is not written for a non-zero st when no casual rows are loaded")
    return problems


def fallback_problems(native_src):
    init, err = _streak_initializer(native_src)
    if err:
        return [err]
    if "sC.Count>0?CalcStreak(sC):0" not in init:
        return ["the casual streak's initializer lost the local fallback `sC.Count>0?CalcStreak(sC):0`: %r" % init]
    return []


# -- the plugin -----------------------------------------------------------------

def test_a_the_stats_class_declares_current_casual_streak():
    assert field_problems(_read("ApiClient.cs")) == []


def test_b_the_profile_prefers_the_servers_casual_streak():
    assert prefers_server_problems(_read("NativeUI.cs")) == []


def test_c_the_local_count_stays_as_the_fallback():
    assert fallback_problems(_read("NativeUI.cs")) == []


# -- planted controls (made-up sources, so a change to the plugin cannot move them)

_API_OK = ("namespace X { class ApiClient { public class PlayerStatsData { public int best_casual_streak; "
           "public int current_casual_streak; } void F(string r) { var d = JsonUtility.FromJson<PlayerStatsData>(r); } } }")
_NAT_OK = ("class N { private static void RefreshMyStats(){var s=Get();var sC=Rows();"
           "{int st=s.current_casual_streak!=0?s.current_casual_streak:(sC.Count>0?CalcStreak(sC):0);"
           "if(st!=0||sC.Count>0){Show(st);}else Show(0);}} }")


def test_the_well_formed_controls_pass():
    assert field_problems(_API_OK) == []
    assert prefers_server_problems(_NAT_OK) == []
    assert fallback_problems(_NAT_OK) == []


def test_a_planted_missing_field_fails_only_the_field_check():
    planted = _API_OK.replace("public int current_casual_streak; ", "")
    assert planted != _API_OK
    assert field_problems(planted)


def test_a_planted_local_only_streak_fails_only_the_server_check():
    planted = _NAT_OK.replace("s.current_casual_streak!=0?s.current_casual_streak:", "")
    assert planted != _NAT_OK
    assert prefers_server_problems(planted)
    assert fallback_problems(planted) == []


def test_a_planted_server_only_streak_fails_only_the_fallback_check():
    planted = _NAT_OK.replace("(sC.Count>0?CalcStreak(sC):0)", "0")
    assert planted != _NAT_OK
    assert fallback_problems(planted)
    assert prefers_server_problems(planted) == []

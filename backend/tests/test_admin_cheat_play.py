"""The play read's arithmetic (admin_cheat_play.py) and the rules it shares with the session report
(aim_normal.py, play_why.py), no database: the three states, the causes, the histogram's bounds, the
band, one measurement version at a time. Every number is worked out in the comment beside it. The read against PostgreSQL is test_admin_cheat_play_db.py."""

import asyncio
import json
import re
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

import admin_cheat_play as pl
import aim_normal as an
import card_measures
import combat_evidence_fixtures as cf
import combat_measures as cm
import play_why as pw

PLUGIN = Path(__file__).resolve().parents[2] / "plugin"


def _hist(**bins):
    h = [0] * 16
    for k, n in bins.items():
        h[int(k[1:])] = n
    return h


def test_the_bin_edges_are_the_clients_own():
    src = (PLUGIN / "CombatEvidenceCore.cs").read_text(encoding="utf-8")
    (lit,) = re.findall(r"long\[\] AIM_EDGES = \{([^}]*)\};", src)
    assert tuple(int(x) for x in lit.split(",")) == an.AN_EDGES
    # a record's histogram has one count per bin, and its largest error is the open bin's end
    assert cm.SPEC["a1s"][1] == an.AN_BINS and cm.SPEC["rx_s"][3][3][2] == an.AN_TOP


def test_the_error_a_share_of_the_volleys_lies_within():
    # 2 volleys in 0..5, 4 in 20..35, 2 in 35..50: 8 in all.
    h = _hist(b0=2, b3=4, b4=2)
    assert an.an_hist_bound(h, 0.5) == 27.5       # the 4th: 2 of the 4 in 20..35, 20 + 15 * 2/4
    assert an.an_hist_bound(h, 0.8) == 38.0       # the 6.4th: 0.4 of the 2 in 35..50, 35 + 15 * 0.4/2
    assert an.an_hist_bound(_hist(b15=1), 0.5) == 2571.0     # the open bin: 2000 + 1142 / 2
    assert an.an_hist_bound([0] * 16, 0.5) is None


def test_the_band_counts_each_player_once_and_is_missing_below_the_fixed_number(monkeypatch):
    # middles: 2.5 (one bin 0..5), 27.5 (20..35), 58.3 (1 in 0..5 and 3 in 50..75: 50 + 25 * 1/3)
    hists = [_hist(b0=2), _hist(b3=700), _hist(b0=1, b5=3), [0] * 16]
    monkeypatch.setattr(an, "AN_MIN_PLAYERS", 3)
    monkeypatch.setattr(an, "AN_MIN_VOLLEYS", 1)
    b = an.an_band(hists, 1)
    # places 0.2, 1 and 1.8 of the three: 2.5 + 0.2 * 25; 27.5; 27.5 + 0.8 * 30.8
    assert (b["state"], b["p10_mrad"], b["p50_mrad"], b["p90_mrad"]) == ("ok", 7.5, 27.5, 52.1)
    assert (b["players"], b["min_players"], b["consts_version"]) == (3, 3, 1)     # the empty one is not counted
    monkeypatch.setattr(an, "AN_MIN_PLAYERS", 4)
    b = an.an_band(hists, 1)
    assert (b["state"], b["reason"], b["players"]) == ("missing", "few_players", 3)
    assert [b[k] for k in ("p10_mrad", "p50_mrad", "p90_mrad")] == [None] * 3


def test_a_player_with_too_few_volleys_is_not_in_the_band(monkeypatch):
    monkeypatch.setattr(an, "AN_MIN_PLAYERS", 1)
    monkeypatch.setattr(an, "AN_MIN_VOLLEYS", 5)
    few, enough = _hist(b0=4), _hist(b3=5)
    b = an.an_band([few, enough], 1)
    assert (b["players"], b["min_volleys"], b["p10_mrad"], b["p90_mrad"]) == (1, 5, 27.5, 27.5)
    assert an.an_band([few], 1)["reason"] == "few_players"


def test_a_band_that_could_not_be_read_is_missing_and_is_not_kept(monkeypatch):
    monkeypatch.setattr(an, "_AN_CACHE", {})
    monkeypatch.setattr(an, "AN_MIN_PLAYERS", 1)
    monkeypatch.setattr(an, "AN_MIN_VOLLEYS", 1)
    answers = [None, [{"h": _hist(b0=2)}]]

    async def rows(db, sql, params):
        return answers.pop(0)

    def read():
        return asyncio.run(an.aim_normal(None, 1, date(2026, 1, 9), rows=rows))
    b = read()
    assert (b["state"], b["reason"], b["players"], b["p50_mrad"]) == ("missing", "not_read", None, None)
    b = read()                                              # the next request reads again
    assert (b["state"], b["reason"], b["players"], b["p50_mrad"]) == ("ok", None, 1, 2.5)


def test_the_band_has_one_shape_whatever_its_state(monkeypatch):
    monkeypatch.setattr(an, "AN_MIN_PLAYERS", 1)
    monkeypatch.setattr(an, "AN_MIN_VOLLEYS", 1)
    keys = ["state", "reason", "consts_version", "p10_mrad", "p50_mrad", "p90_mrad", "players", "players_capped",
            "min_players", "min_volleys", "days"]
    assert list(an.an_band([_hist(b0=2)], 1)) == list(an.an_band([], 1)) == list(an.an_missing(1, "not_read")) == keys
    assert an.an_missing(1, "not_read")["days"] == 60
    # nobody was read, so nothing is said about a cut; nobody found is not a cut
    assert (an.an_missing(1, "not_read")["players_capped"], an.an_band([], 1)["players_capped"]) == (None, False)


@pytest.mark.parametrize("stored, players, capped", [(2, 2, False), (3, 2, True)])
def test_more_players_than_the_band_counts_are_said(monkeypatch, stored, players, capped):
    monkeypatch.setattr(an, "_AN_CACHE", {})
    monkeypatch.setattr(an, "AN_MIN_PLAYERS", 1)
    monkeypatch.setattr(an, "AN_MIN_VOLLEYS", 5)
    monkeypatch.setattr(an, "AN_PLAYERS_MAX", 2)
    asked = []

    async def rows(db, sql, params):
        asked.append(params)
        return [{"h": _hist(b0=5)}, {"h": _hist(b0=5)}, {"h": _hist(b3=5)}][:min(stored, params["an_lim"])]
    b = asyncio.run(an.aim_normal(None, 1, date(2026, 1, 9), rows=rows))
    assert (b["state"], b["players"], b["players_capped"], b["p90_mrad"]) == ("ok", players, capped, 2.5)
    assert (asked[0]["an_least"], asked[0]["an_lim"]) == (5, 3)       # the least number goes into the statement
    monkeypatch.setattr(an, "AN_MIN_PLAYERS", 9)
    monkeypatch.setattr(an, "_AN_CACHE", {})
    b = asyncio.run(an.aim_normal(None, 1, date(2026, 1, 9), rows=rows))
    assert (b["reason"], b["players"], b["players_capped"]) == ("few_players", players, capped)


@pytest.mark.parametrize("found, capped", [(2, False), (3, True)])
def test_older_games_that_the_usual_share_leaves_out_are_said(monkeypatch, found, capped):
    # the reading takes two games; its row without a player says how many it found
    monkeypatch.setattr(pl, "PL_ONE_GAMES_MAX", 2)
    monkeypatch.setattr(an, "AN_MIN_PLAYERS", 1)
    monkeypatch.setattr(pl, "PL_USUAL_MIN_FACED", 4)
    rows = [{"p": None, "faced": found, "absorbed": 0}] + _faced((1, 4), (1, 4))
    u = pl._pl_usual_both(rows)[0]
    assert (u["state"], u["players"], u["players_capped"], u["p90_share"]) == ("ok", 2, capped, 0.25)
    monkeypatch.setattr(an, "AN_MIN_PLAYERS", 9)
    u = pl._pl_usual_both(rows)[0]
    assert (u["reason"], u["players"], u["players_capped"]) == ("few_players", 2, capped)
    # nobody was read, so nothing is said about a cut
    assert pl.pl_usual_answer("missing", "not_read", None)["players_capped"] is None


def test_the_band_is_read_once_per_version_until_its_time_is_up(monkeypatch):
    monkeypatch.setattr(an, "_AN_CACHE", {})
    monkeypatch.setattr(an, "AN_MIN_PLAYERS", 1)
    monkeypatch.setattr(an, "AN_MIN_VOLLEYS", 1)
    clock, asked = [100.0], []
    monkeypatch.setattr(an, "_an_clock", lambda: clock[0])

    async def rows(db, sql, params):
        asked.append(params)
        return [{"h": _hist(b0=2)}]

    def read(cv):
        return asyncio.run(an.aim_normal(None, cv, date(2026, 1, 9), rows=rows))
    first = read(1)
    first["p50_mrad"] = "changed by its reader"
    assert read(1)["p50_mrad"] == 2.5 and [a["an_cv"] for a in asked] == [1]
    assert read(2)["consts_version"] == 2 and [a["an_cv"] for a in asked] == [1, 2]
    clock[0] += an.AN_CACHE_S
    read(1)
    assert [a["an_cv"] for a in asked] == [1, 2, 1]


def test_the_three_states():
    assert [pl.pl_state(0, 0), pl.pl_state(2, 0), pl.pl_state(2, 1)] == ["missing", "none", "ok"]


def test_blocking_tells_the_three_states_apart_and_names_each_count_of_games():
    d1, d2 = date(2026, 1, 1), date(2026, 1, 2)
    games = [{"id": 1, "day": d1, "used": 0}, {"id": 2, "day": d1, "used": None}]
    out = pl.pl_blocking(games, [d1, d2], {1: [11, 0, 11]}, {})
    t = out["total"]
    assert (t["used_state"], t["used"], t["used_games"]) == ("none", 0, 1)          # measured, never blocked
    assert (t["shots_state"], t["absorbed"], t["faced"], t["shots_games"]) == ("ok", 0, 11, 1)      # 0 of 11
    assert (t["refused_state"], t["refused"], t["refused_games"]) == ("missing", None, 0)   # not recorded
    assert t["games_played"] == 2
    assert [r["day"] for r in out["daily"]] == ["2026-01-01", "2026-01-02"]
    assert [out["daily"][1][k] for k in ("used", "faced", "absorbed", "refused")] == [None] * 4


def _faced(*pairs):
    return [{"p": str(i), "absorbed": a, "faced": f} for i, (a, f) in enumerate(pairs)]


def test_the_usual_share_of_blocks_counts_each_player_once_and_is_missing_below_the_fixed_number(monkeypatch):
    monkeypatch.setattr(an, "AN_MIN_PLAYERS", 3)
    monkeypatch.setattr(pl, "PL_USUAL_MIN_FACED", 10)
    # shares 0.1 (over two games), 0.25 (of 400 shots: one player still) and 0.6; the fourth faced 9 shots, the fifth none
    rows = _faced((0, 4), (100, 400), (6, 10), (9, 9), (0, 0)) + [{"p": "0", "absorbed": 1, "faced": 6}]
    u = pl.pl_usual(rows)
    # places 0.2, 1 and 1.8 of the three: 0.1 + 0.2 * 0.15; 0.25; 0.25 + 0.8 * 0.35
    assert (u["state"], u["reason"], u["p10_share"], u["p50_share"], u["p90_share"]) == ("ok", None, 0.13, 0.25, 0.53)
    assert (u["players"], u["min_players"], u["min_faced"], u["days"]) == (3, 3, 10, 60)
    monkeypatch.setattr(an, "AN_MIN_PLAYERS", 4)
    few = pl.pl_usual(rows)
    assert (few["state"], few["reason"], few["players"]) == ("missing", "few_players", 3)
    assert [few[k] for k in ("p10_share", "p50_share", "p90_share")] == [None] * 3
    # one shape, and the aim band's words for all but the numbers and the least volleys
    assert list(few) == list(u) == ["state", "reason", "p10_share", "p50_share", "p90_share", "players",
                                    "players_capped", "min_players", "min_faced", "days"]


def test_a_player_who_blocked_nothing_is_a_share_of_zero_in_the_range(monkeypatch):
    monkeypatch.setattr(an, "AN_MIN_PLAYERS", 1)
    monkeypatch.setattr(pl, "PL_USUAL_MIN_FACED", 1)
    u = pl.pl_usual(_faced((0, 5)))
    assert (u["state"], u["players"], u["p10_share"], u["p50_share"], u["p90_share"]) == ("ok", 1, 0.0, 0.0, 0.0)


def test_the_usual_share_is_read_once_until_its_time_is_up_and_a_failed_read_is_not_kept(monkeypatch):
    monkeypatch.setattr(an, "_AN_CACHE", {})
    monkeypatch.setattr(an, "AN_MIN_PLAYERS", 1)
    monkeypatch.setattr(pl, "PL_USUAL_MIN_FACED", 1)
    clock, asked, fails = [100.0], [], [True]
    monkeypatch.setattr(an, "_an_clock", lambda: clock[0])

    async def rows(db, sql, params):
        asked.append((sql, params))
        if fails[0]:
            raise TimeoutError("made up")
        return _faced((1, 4))
    monkeypatch.setattr(pl._pl_cp, "_cp_rows", rows)
    now = datetime(2026, 3, 2, 15, 0, tzinfo=timezone.utc)

    def read():
        return asyncio.run(pl.pl_usual_blocks(None, now))
    with pytest.raises(TimeoutError):
        read()
    fails[0] = False
    first = read()                                              # the failed read is not held
    assert (first["p50_share"], len(asked)) == (0.25, 2)
    # sixty UTC days with today: 30 of January from the 2nd on, 28 of February, 2 of March
    assert asked[1] == (pl.PL_USUAL_SQL, {"since": datetime(2026, 1, 2, tzinfo=timezone.utc), "now": now, "lim": 5001})
    first["p50_share"] = "changed by its reader"
    assert read()["p50_share"] == 0.25 and len(asked) == 2      # held: no second read
    # held beside the aim band's, under a name no measurement version has
    assert list(an._AN_CACHE) == [pl.PL_USUAL_HELD] and not isinstance(pl.PL_USUAL_HELD, int)
    clock[0] += an.AN_CACHE_S
    read()
    assert len(asked) == 3


def _aim_row(rec, cv=1):
    return {"cv": cv, "caps": json.dumps(rec["caps"]), "lost": json.dumps(rec.get("drop")),
            "hist": json.dumps(rec["a1s"]), "summed": json.dumps(rec["a1sum"][0]),
            "guns": json.dumps(rec["gun_s"]), "guns_cut": json.dumps(rec["omit"]["gun_s"])}


def _volleys(n_bin3, no_sight=0, spr=()):
    rec = cf.empty_record()
    rec["a1s"][3] = n_bin3
    rec["a1sum"][0] = [n_bin3, 0, 0, no_sight]
    rec["gun_s"] = [cf.gun(pt=i, spr=s) for i, s in enumerate(spr)]
    return rec


def test_aim_never_adds_two_measurement_versions_nor_a_part_of_a_game():
    # two games of version 2 (4 + 6 volleys), one of version 1, one of version 2 that lost aim inputs
    rows = [_aim_row(_volleys(4, 1, (10, 30)), 2), _aim_row(_volleys(6, 2, (50,)), 2), _aim_row(_volleys(90), 1),
            _aim_row(cf.amend(_volleys(70), aim=1), 2)]
    a = pl.pl_aim(9, rows)
    assert (a["state"], a["consts_version"], a["volleys"], a["hist"][3]) == ("ok", 2, 10, 10)
    assert (a["games_played"], a["games_recorded"], a["games_partial"], a["games_other_version"]) == (9, 2, 1, 1)
    assert (a["no_sight"], a["no_sight_share"], a["gun_spread_mrad"], a["gun_points"]) == (3, 0.3, 30, 3)
    # control: the same record, amended with nothing lost, is added
    assert pl.pl_aim(9, rows[:3] + [_aim_row(cf.amend(_volleys(70)), 2)])["volleys"] == 80


def test_aim_none_is_a_game_without_a_volley_and_missing_is_no_whole_record():
    a = pl.pl_aim(1, [_aim_row(_volleys(0))])
    assert (a["state"], a["volleys"], a["middle_mrad"], a["no_sight_share"]) == ("none", 0, None, None)
    a = pl.pl_aim(1, [_aim_row(cf.amend(_volleys(70), aim=1))])
    assert (a["state"], a["reason"], a["volleys"], a["hist"]) == ("missing", "record_partial", None, None)
    a = pl.pl_aim(1, [])
    assert (a["state"], a["reason"], a["consts_version"]) == ("missing", "not_recorded", None)
    assert pl.pl_aim(0, [])["reason"] == "no_games"


@pytest.mark.parametrize("raw", [None, "null", "3", "[1, 2]", "[1, 2, -3]", "[1, 2, true]", "[1, 2, 2.5]"])
def test_a_stored_row_that_is_not_counts_is_not_recorded(raw):
    assert pl._pl_counts(raw, 3) is None
    assert pl._pl_counts("[1, 2, 3]", 3) == [1, 2, 3]


V140, V141 = (1, 40, 3), (1, 41, 0)


@pytest.mark.parametrize("proof, word", [
    ({"ranked": False}, "mode"),
    ({"never": True}, "nomod"),
    ({"build": V140}, "old"),
    ({"build": V141}, "lost"),
    ({"sibling": True}, "lost"),                            # the same player's other record of the game came
    ({"came": True, "purged": True}, "gone"),
    ({}, None),                                             # the mod signed in, no build on the game: nothing proved
    ({"came": True, "build": V141}, None),                  # the record came: its value is unreadable, not lost
    # two proofs at once
    ({"ranked": False, "never": True}, "mode"),
    ({"never": True, "build": V141}, "lost"),               # a build on the game outweighs an unstamped account
    ({"never": True, "sibling": True}, "lost"),
    ({"build": V140, "sibling": True}, "lost"),             # a build that sent one record sends the other
    ({"came": True, "purged": True, "build": V140}, "gone"),
])
def test_each_cause_is_proved_or_not_said(proof, word):
    assert pw.pw_record(**proof) == word


@pytest.mark.parametrize("proof, word", [
    ({"own_volleys": 8}, "lost"),                           # the player fired, so the counters did not arrive
    ({"own_volleys": 0, "build": V141}, None),              # NULL also stands for a player who did nothing
    ({"build": V141}, None), ({"build": V140}, None),
    ({"never": True}, "nomod"),
    ({"never": True, "build": V140}, None), ({"never": True, "record": True}, None),
    ({"counted": False, "never": True}, "mode"),
])
def test_the_block_counters_cause_needs_a_record_in_which_the_player_fired(proof, word):
    assert pw.pw_counter(**proof) == word


def test_a_players_build_is_the_reports_or_what_the_opponents_record_names():
    assert pw.pw_game_build(True, "1.40.3", "1.41.0|STANDALONE|abc") == V140
    assert pw.pw_game_build(False, "1.40.3", "1.41.0|STANDALONE|abc") == V141
    assert pw.pw_game_build(False, "1.40.3", None) is None


def test_the_causes_of_a_game_come_from_the_right_seat():
    """Game 1: the opponent sent the report (1.41.0) and a seat record that names the player's build, 1.40.3; nothing
    of the player's own came."""
    def rows(told):
        return ([{"match_id": 1, "own": True, "never": False, "filed": False, "ver": "1.41.0"},
                 {"match_id": 1, "own": False, "never": True, "filed": True, "ver": "1.41.0"}],
                [{"match_id": 1, "own": False, "imp": None, "told": told}], [], [])
    c = pl.pl_causes([{"id": 1}], *rows("1.40.3|STANDALONE|abc"))
    assert {k: v[1] for k, v in c.items()} == {
        "used": None, "shots": "old", "refused": "old", "aim": "old", "gun": "old", "self": "old", "other": "lost"}
    # control: the record names no build
    c = pl.pl_causes([{"id": 1}], *rows(""))
    assert {k: v[1] for k, v in c.items()} == {
        "used": None, "shots": None, "refused": None, "aim": None, "gun": None, "self": None, "other": "lost"}


def test_a_record_that_waits_for_its_lanes_pass_is_not_called_lost():
    """One game right after its end: no record is attached yet, so none is read. The player sent the report, whose
    build sends all three records; the mod never signed in for the opponent."""
    def said(never=False, ver="1.41.0", **stored):
        builds = [dict({"match_id": 1, "own": True, "never": never, "filed": True, "ver": ver}, **stored),
                  {"match_id": 1, "own": False, "never": True, "filed": False, "ver": ver}]
        return {k: v[1] for k, v in pl.pl_causes([{"id": 1}], builds, [], [], []).items()}
    lost = {"used": None, "shots": "lost", "refused": "lost", "aim": "lost", "gun": "lost", "self": "lost",
            "other": "nomod"}
    assert said() == said(seat_stored=False, combat_stored=False, card_stored=False) == lost      # none came
    assert said(combat_stored=True) == dict(lost, refused=None, aim=None, gun=None)
    assert said(seat_stored=True) == dict(lost, shots=None)
    assert said(card_stored=True) == {**lost, "self": None}
    assert said(seat_stored=True, combat_stored=True, card_stored=True) == dict(dict.fromkeys(lost), other="nomod")
    # an account the mod never signed in for, and no build on the game: a stored record says that it had the mod
    assert said(never=True, ver=None) == dict.fromkeys(lost, "nomod")
    assert said(never=True, ver=None, seat_stored=True) == dict(lost, shots=None)


def test_a_part_says_a_cause_only_when_every_game_gives_it():
    assert pl.pl_one_word(["old", "old"]) == "old"
    assert pl.pl_one_word(["old", "lost"]) is pl.pl_one_word(["old", None]) is pl.pl_one_word([]) is None


@pytest.mark.parametrize("raw, want", [
    ("1.41.0", V141), ("1.41.0|STANDALONE|abc", V141), ("1.41.0.2", (1, 41, 0, 2)),
    (None, None), ("", None), ("1.41.0-beta", None), ("1.41", None), ("a.b.c", None)])
def test_a_stored_build_that_is_not_dotted_digits_is_no_build(raw, want):
    assert pw.pw_build(raw) == want


def test_a_measured_part_never_carries_a_cause():
    out = pl.pl_blocking([{"id": 1, "day": date(2026, 1, 1), "used": 0}], [], {}, {},
                         {"used": {1: "lost"}, "shots": {1: "lost"}})["total"]
    assert (out["used_state"], out["used_reason"], "used_why" in out) == ("none", None, False)
    assert (out["shots_state"], out["shots_reason"], out["shots_why"]) == ("missing", "not_recorded", "lost")
    assert (out["refused_reason"], "refused_why" in out) == ("not_recorded", False)      # missing, nothing proved


def test_the_guns_spread_can_be_gone_while_the_histogram_stands():
    a = pl.pl_aim(1, [_aim_row(_volleys(8))], {"aim": {1: None}, "gun": {1: "gone"}})
    assert (a["state"], "why" in a, a["gun_state"], a["gun_why"], a["gun_spread_mrad"]) == (
        "ok", False, "missing", "gone", None)


def test_the_guns_spread_of_a_part_of_a_game_is_not_said_to_be_unrecorded():
    a = pl.pl_aim(1, [_aim_row(cf.amend(_volleys(70, 0, (10,)), aim=1))])
    assert (a["gun_state"], a["gun_reason"], a["gun_spread_mrad"]) == ("missing", "record_partial", None)
    # control: a whole record without the gun's list, beside a part
    a = pl.pl_aim(2, [_aim_row(_volleys(8)), _aim_row(cf.amend(_volleys(70), aim=1))])
    assert (a["state"], a["gun_state"], a["gun_reason"]) == ("ok", "missing", "not_recorded")


@pytest.mark.parametrize("left_out", (1, None))
def test_the_guns_spread_of_a_cut_list_is_not_known(left_out):
    """The list keeps a game's first states. The spread stands beside the aim of all the games added, so one cut list,
    or a count that cannot be read, takes it from all of them."""
    whole, part = _volleys(8, 0, (10, 30)), _volleys(6, 0, (50,))
    part["omit"]["gun_s"] = left_out
    a = pl.pl_aim(2, [_aim_row(whole), _aim_row(part)])
    assert (a["state"], a["volleys"], a["games_partial"]) == ("ok", 14, 0)               # the aim's own figures stay
    assert (a["gun_state"], a["gun_reason"], a["gun_spread_mrad"], a["gun_points"]) == (
        "missing", "record_partial", None, 0)
    part["omit"]["gun_s"] = 0
    a = pl.pl_aim(2, [_aim_row(whole), _aim_row(part)])                                   # control: both are whole
    assert (a["gun_state"], a["gun_reason"], a["gun_spread_mrad"], a["gun_points"]) == ("ok", None, 30, 3)
    whole["gun_s"], whole["omit"]["gun_s"] = [], 4                                        # a list that was removed by age
    a = pl.pl_aim(1, [_aim_row(whole)], {"gun": {1: "gone"}})
    assert (a["gun_state"], a["gun_reason"], a["gun_why"]) == ("missing", "not_recorded", "gone")


def test_hands_that_entered_no_sum_are_not_said_to_be_unrecorded():
    assert [pl.pl_luck_seat(None, listed)["reason"] for listed in (True, False)] == ["not_weighed", "not_recorded"]


def _hand_row(omit=None, inc=0, own=True, slots=(0, 1), n=2, match_id=1, role=None, **places):
    hand = [0] * 18
    f = card_measures._hand_fields(list(range(18)))         # name -> its place in a hand's row
    role = role if role is not None else 0 if own else 1
    hand[f["w"]], hand[f["n"]], hand[f["sl"]], hand[f["sp"]] = role, n, list(slots), []
    for name, value in places.items():
        hand[f[name]] = value
    return {"match_id": match_id, "own": own, "hands": json.dumps([hand]), "cards": json.dumps([[0, "Aa", 0], [1, "Bb", 2]]),
            "omitted": json.dumps(dict({"hd": 0, "sl": 0}, **(omit or {}))), "inc": json.dumps(inc)}


@pytest.mark.parametrize("omit, inc, partial", [
    ({}, 0, 0), ({"hd": 1}, 0, 1), ({"sl": 1}, 0, 1), ({}, 1, 1), ({}, 2, 1), ({}, 4, 1),
    ({"ap": 1, "sp": 1}, 0, 0)])        # the control: lists that hold no card shown
def test_a_record_that_misses_cards_shown_is_counted_as_a_part(omit, inc, partial):
    s = pl.pl_offers(1, [_hand_row(omit, inc)], [])["self"]
    assert (s["shown_state"], s["cards_shown"], s["shown_games_partial"]) == ("ok", 2, partial)


def _shown(*rows):
    s = pl.pl_offers(len(rows), list(rows), [])["self"]
    return (s["shown_state"], s["shown_reason"], s["cards_shown"], [r["shown"] for r in s["rarities"]],
            s["shown_games"], s["shown_games_partial"], s["hands"])


@pytest.mark.parametrize("row", [
    dict(slots=(), n=5, omit={"sl": 5}),            # the hand's cards were left out, and the record says so twice
    dict(slots=(), n=5),                            # the hand's own number alone says it
    dict(slots=(), n=0, omit={"hd": 1}),            # another hand was left out
    dict(slots=(), n=0, inc=2)])                    # the collector missed something
def test_no_card_read_from_a_part_of_a_record_is_missing_and_not_zero(row):
    assert _shown(_hand_row(**row)) == ("missing", "record_partial", None, [None] * 4, 1, 1, 1)
    # beside cards that were read the counts stand, and the part is said
    assert _shown(_hand_row(**row), _hand_row(match_id=2)) == ("ok", None, 2, [1, 0, 1, 0], 2, 1, 2)


def test_a_hand_of_no_card_is_one_whose_cards_were_not_captured():
    # the collector closes a hand opened by a spawn it does not keep with n 0 and an empty list
    assert _shown(_hand_row(slots=(), n=0)) == ("missing", "record_partial", None, [None] * 4, 1, 1, 1)
    assert _shown(_hand_row(slots=(), n=0), _hand_row(match_id=2)) == ("ok", None, 2, [1, 0, 1, 0], 2, 1, 2)


@pytest.mark.parametrize("omit, role, reason", [
    ({"hd": 1}, 1, "record_partial"),               # hands were left out; the one that stands is the opponent's
    (None, -1, "record_partial"),                   # a hand of unknown role may be the player's
    (None, 1, "not_recorded")])                     # control: a whole record that holds the opponent's hand alone
def test_a_part_without_a_hand_of_the_player_is_said_and_counts_for_nothing(omit, role, reason):
    row = _hand_row(omit, role=role)
    assert _shown(row) == ("missing", reason, None, [], 0, 0, None)
    s = pl.pl_offers(1, [row], [{"match_id": 1, "rarity": "Rare", "n": 3}])["self"]
    assert (s["taken_state"], s["taken_reason"], s["cards_taken"]) == ("missing", "no_hands", None)
    # beside a hand that was read the word is not needed
    assert _shown(row, _hand_row(match_id=2))[:5] == ("ok", None, 2, [1, 0, 1, 0], 1)


def test_a_hand_of_unknown_role_beside_the_players_makes_the_record_a_part():
    row = _hand_row()
    row["hands"] = json.dumps(json.loads(row["hands"]) + json.loads(_hand_row(role=-1)["hands"]))
    assert _shown(row) == ("ok", None, 2, [1, 0, 1, 0], 1, 1, 1)


@pytest.mark.parametrize("ds, pk, partial", [
    (0, -2, 1),         # no end pick came, and another actor's spawn was not kept
    (-1, -2, 0),        # no end pick came, and every spawn was kept
    (0, 1, 0)])         # the end pick came: its own list is whole, whoever sent the spawns
def test_a_hand_whose_spawns_were_not_all_kept_is_a_part(ds, pk, partial):
    assert card_measures.W["pk_none"] == -2
    assert _shown(_hand_row(ds=ds, pk=pk)) == ("ok", None, 2, [1, 0, 1, 0], 1, partial, 1)


def test_a_hand_with_fewer_cards_listed_than_it_had_is_a_part():
    assert _shown(_hand_row(n=5)) == ("ok", None, 2, [1, 0, 1, 0], 1, 1, 1)
    assert _shown(_hand_row(n=2))[5] == 0           # control: every card listed


def test_taken_cards_without_a_known_hand_say_that_the_hands_are_missing():
    picks = [{"match_id": 1, "rarity": "Rare", "n": 3}]
    s = pl.pl_offers(1, [], picks)["self"]
    assert (s["shown_reason"], s["taken_state"], s["taken_reason"], s["cards_taken"]) == (
        "not_recorded", "missing", "no_hands", None)
    # controls: hands known and no pick reported; both known
    s = pl.pl_offers(1, [_hand_row()], [])["self"]
    assert (s["taken_state"], s["taken_reason"]) == ("missing", "not_recorded")
    s = pl.pl_offers(1, [_hand_row()], picks)["self"]
    assert (s["taken_state"], s["taken_reason"], s["cards_taken"]) == ("ok", None, 3)


def test_hands_dealt_that_could_not_be_weighed_are_missing_and_said():
    row = {"games": 1, "hands": 0, "slots": 0, "notrun": 6}
    p = pl.pl_luck_seat(row)
    assert (p["state"], p["reason"], p["hands"], p["hands_not_run"], p["rarities"]) == (
        "missing", "hands_not_run", None, 6, [])

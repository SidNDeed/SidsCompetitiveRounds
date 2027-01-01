"""GAME-IDENTITY, the pure rules (api/game_identity.py): no database.

ROWS is the truth table of `same_game`: two reports that name the same set of
players, and whether they are one game. Each mutant in MUTANTS changes one
rule in a copy of the module's source and must flip exactly the rows it names.
"""

import asyncio
import os
import sys
import types
from datetime import datetime, timedelta, timezone

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))

import game_identity as gid  # noqa: E402

DAY = datetime(2026, 12, 1, tzinfo=timezone.utc)
A, B = "seat-a", "seat-b"


def _at(hms, day=0):
    return DAY + timedelta(days=day, hours=int(hms[:2]), minutes=int(hms[2:4]), seconds=int(hms[4:]))


def _rep(hms, who, *, total=4, room="team_x", started="own", day=0):
    """(report room, started_at, reporter); `started` "own" is the token's own time on `day`."""
    return "%s_%s_r%d" % (room, hms, total), (_at(hms, day) if started == "own" else started), who


# name: (mode, first report, second report, one game?[, what else is known])
ROWS = {
    "same token, another total": ("team", _rep("120000", A), _rep("120000", A, total=3), True),
    "same token, another seat": ("ovt", _rep("120000", A), _rep("120000", B), True),
    "same token, no start named": ("team", _rep("120000", A, started=None), _rep("120000", B), True),
    "same token, another day": ("team", _rep("120000", A), _rep("120000", A, day=1), False),
    "same token, another day, 1v1": ("1v1", _rep("120000", A), _rep("120000", B, day=1), False),
    "another room": ("team", _rep("120000", A), _rep("120000", A, room="team_y"), False),
    "two seats 1 s apart": ("team", _rep("120000", A), _rep("120001", B), True),
    "two seats 96 s apart": ("team", _rep("120000", A), _rep("120136", B), True),
    "two seats 120 s apart": ("ovt", _rep("120000", A), _rep("120200", B), True),
    "two seats 121 s apart": ("ovt", _rep("120000", A), _rep("120201", B), False),
    "two seats 232 s apart": ("team", _rep("120000", A), _rep("120352", B), False),
    "two seats 1 s apart, another day": ("team", _rep("120000", A), _rep("120001", B, day=1), False),
    "one seat 100 s apart": ("team", _rep("120000", A), _rep("120140", A), False),
    "a reporter not on record": ("team", _rep("120000", None), _rep("120001", B), False),
    "around midnight": ("team", _rep("235959", A), _rep("000001", B, day=1), True),
    "a token that is no time": ("team", _rep("999999", A, started=None), _rep("999998", B, started=None), False),
    "1v1 clock tokens 2 s apart": ("1v1", _rep("120000", A), _rep("120002", B), True),
    "1v1 clock tokens around midnight": ("1v1", _rep("235959", A), _rep("000001", B, day=1), True),
    "1v1 clock tokens 284 s apart": ("1v1", _rep("120000", A), _rep("120444", B), False),
    "1v1 two published tokens": ("1v1", _rep("654321", A, started=_at("120000")),
                                 _rep("654322", B, started=_at("120001")), False),
    "1v1 one published, one clock": ("1v1", _rep("654321", A, started=_at("120000")), _rep("120001", B), True),
    "1v1 one published, one clock, 10 min apart": ("1v1", _rep("654321", A, started=_at("120000")),
                                                   _rep("121000", B), False),
    "1v1 a published token drawn again": ("1v1", _rep("654321", A, started=_at("120000")),
                                          _rep("654321", A, total=5, started=_at("121000")), False),
    "1v1 a published token, clocks 3 min apart": ("1v1", _rep("654321", A, started=_at("120000")),
                                                  _rep("654321", B, started=_at("120300")), True),
    "1v1 a published token that is a later game's clock": ("1v1", _rep("123000", A, started=_at("120000")),
                                                          _rep("123000", B, total=5), False),
    "1v1 a published token that is the same game's clock": ("1v1", _rep("120001", A, started=_at("120000")),
                                                           _rep("120001", B), True),
    "no start named, 1 h later": ("ovt", _rep("120000", A, started=None), _rep("120000", A, total=3, started=None),
                                  True, dict(received=_at("130000"), other_ended=_at("120000"))),
    "no start named, the next day": ("ovt", _rep("120000", A, started=None), _rep("120000", A, total=3, started=None),
                                     False, dict(received=_at("120500", 1), other_ended=_at("120500"))),
    "two seats 1 s apart, no start named, the next day": (
        "ovt", _rep("120000", A, started=None), _rep("120001", B, started=None),
        False, dict(received=_at("120500", 1), other_ended=_at("120500"))),
    "the stored report sent again the next day": (
        "ovt", _rep("120000", A, started=None), _rep("120000", A, started=None),
        True, dict(received=_at("120500", 1), other_ended=_at("120500"))),
    "two named games, clocks 104 s apart": ("ovt", _rep("120136", A, started=None), _rep("120320", B, started=None),
                                            False, dict(game="g1", other_game="g2")),
    "one named game, clocks 150 s apart": ("ovt", _rep("120000", A, started=None), _rep("120230", B, started=None),
                                           True, dict(game="g1", other_game="g1")),
    "one of two games named, clocks 104 s apart": (
        "ovt", _rep("120136", A, started=None), _rep("120320", B, started=None), True, dict(game="g1")),
    "on record before the named game started": (
        "ovt", _rep("120152", B, started=None), _rep("120000", A, started=None),
        False, dict(game="g2", game_started=_at("120252"), other_ended=_at("120230"))),
    "on record after the named game started": (
        "ovt", _rep("120152", B, started=None), _rep("120000", A, started=None),
        True, dict(game="g2", game_started=_at("120252"), other_ended=_at("120330"))),
    "on record before the named game can have been over": (
        "ovt", _rep("120152", B, started=None), _rep("120000", A, started=None),
        False, dict(length=250, game="g2", game_started=_at("120252"), other_ended=_at("120606"))),
    "on record when the named game can have been over": (
        "ovt", _rep("120152", B, started=None), _rep("120000", A, started=None),
        True, dict(length=250, game="g2", game_started=_at("120252"), other_ended=_at("120607"))),
    "one seat's report under two games": ("team", _rep("120000", A), _rep("120000", A), True,
                                          dict(game="g1", other_game="g2")),
    "one seat, one clock second, two named games": (
        "ovt", _rep("120000", A, started=None), _rep("120000", A, total=3, started=None),
        False, dict(game="g1", other_game="g2")),
    "one game over, one seat came back": ("team", _rep("120000", A), _rep("120250", B), True, dict(overs=4)),
    "two ids, one game over": ("team", _rep("120000", A), _rep("120010", B), False,
                             dict(game="g2", other_game="g1", overs=2)),
    "one id of the two, one game over": ("team", _rep("120000", A), _rep("120250", B), True, dict(game="g1", overs=60)),
    "one game over, on record before the named game can have been over": (
        "team", _rep("120000", A), _rep("120250", B),
        False, dict(overs=4, length=250, game="g2", game_started=_at("120252"), other_ended=_at("120606"))),
    "one game over, on record when the named game can have been over": (
        "team", _rep("120000", A), _rep("120250", B),
        True, dict(overs=4, length=250, game="g2", game_started=_at("120252"), other_ended=_at("120607"))),
    "one game over by clocks 96 s apart": ("ovt", _rep("120000", A), _rep("120250", B), True, dict(overs=96)),
    "two games over 108 s apart": ("ovt", _rep("120000", A), _rep("120001", B), False, dict(overs=108)),
    "two games over, near starts": ("team", _rep("120000", A), _rep("120010", B), False, dict(overs=400)),
    "one id, a clock 400 s off": ("team", _rep("120000", A), _rep("120640", B), True,
                                  dict(game="g1", other_game="g1", overs=400)),
    "one seat and one id, two games over": ("team", _rep("120000", A), _rep("120352", A), False,
                                            dict(game="g1", other_game="g1", overs=240)),
    "one seat and two ids, one game over": ("team", _rep("120000", A), _rep("120001", A), False,
                                            dict(game="g1", other_game="g2", overs=1)),
    "one whole string, whatever its length": ("team", _rep("120000", A), _rep("120000", B), True, dict(overs=400)),
    "1v1 clock tokens, no start named": ("1v1", _rep("120000", A, started=None), _rep("120001", B, started=None), False),
    "a start with no zone is UTC": ("1v1", _rep("120000", A, started=datetime(2026, 12, 1, 12)), _rep("120002", B), True),
    "whole strings, equal": ("1v1", ("qp_1", None, A), ("qp_1", None, B), True),
    "whole strings, different": ("1v1", ("qp_1", None, A), ("qp_2", None, A), False),
    "a whole string and its report form": ("team", ("team_x", None, A), _rep("120000", A), False),
}


def _wrong(mod):
    """The rows a module answers wrongly, asked both ways round."""
    out = set()
    for name, (mode, one, two, want, *known) in ROWS.items():
        kw = known[0] if known else {}
        if mod.same_game(mode, *one, *two, **kw) != want or mod.same_game(mode, *two, *one, **kw) != want:
            out.add(name)
    return out


def test_the_rules_answer_the_table():
    assert _wrong(gid) == set()


SRC = open(gid.__file__, encoding="utf-8").read()


def mutated(old, new, src=None):
    """The module built from its source with one text changed."""
    src = SRC if src is None else src
    assert src.count(old) == 1, ("the mutated text moved", src.count(old), old[:80])
    mod = types.ModuleType("game_identity_mutant")
    mod.__file__ = gid.__file__
    exec(compile(src.replace(old, new), "<mutant>", "exec"), mod.__dict__)
    return mod


_NEAR = {"two seats 1 s apart", "two seats 96 s apart", "two seats 120 s apart", "around midnight",
         "1v1 clock tokens 2 s apart", "1v1 clock tokens around midnight", "a start with no zone is UTC",
         "1v1 one published, one clock", "one of two games named, clocks 104 s apart",
         "on record after the named game started", "on record when the named game can have been over"}
_ONE_OVER = {"one game over, one seat came back", "one id of the two, one game over", "one game over by clocks 96 s apart",
             "one game over, on record when the named game can have been over"}
_OVERS = _ONE_OVER | {"two games over 108 s apart", "two games over, near starts"}
_EARLY = "one game over, on record before the named game can have been over"
MUTANTS = {
    "the games over are not compared": (
        "    if overs is not None and one != two:", "    if False:", _OVERS),
    "one game over does not make one game": (
        "        return overs <= OVER_APART_S and not before\n",
        "        if overs > OVER_APART_S:\n            return False\n", _ONE_OVER),
    "two games over do not make two games": (
        "        return overs <= OVER_APART_S and not before\n",
        "        if overs <= OVER_APART_S and not before:\n            return True\n",
        {"two games over 108 s apart", "two games over, near starts"}),
    "one game over, whenever it came on record": (
        "        return overs <= OVER_APART_S and not before\n", "        return overs <= OVER_APART_S\n", {_EARLY}),
    "one whole string can be two games": (
        "    if overs is not None and one != two:", "    if overs is not None:", {"one whole string, whatever its length"}),
    "R1 compares the whole string": (
        "    if one.token == two.token:\n", "    if one == two:\n",
        {"same token, another total", "no start named, 1 h later"}),
    "R1 for two kinds of number": (
        "        return own == other_own or _apart(started_at, other_started) <= NEAR_START_S\n",
        "        return True\n", {"1v1 a published token that is a later game's clock"}),
    "R1 never for two kinds of number": (
        "        return own == other_own or _apart(started_at, other_started) <= NEAR_START_S\n",
        "        return own == other_own\n", {"1v1 a published token that is the same game's clock"}),
    "R1 without the day": (
        "    if not _times_agree(started_at, other_started, same_seat, received, other_ended):\n",
        "    if False:\n",
        {"same token, another day", "same token, another day, 1v1", "two seats 1 s apart, another day",
         "1v1 a published token drawn again", "no start named, the next day",
         "two seats 1 s apart, no start named, the next day"}),
    "one seat with the term of two": (
        "        return apart <= NEAR_START_S if same_seat else apart < OTHER_GAME_S\n",
        "        return apart < OTHER_GAME_S\n", {"1v1 a published token drawn again"}),
    "two seats with the term of one": (
        "        return apart <= NEAR_START_S if same_seat else apart < OTHER_GAME_S\n",
        "        return apart <= NEAR_START_S\n", {"1v1 a published token, clocks 3 min apart"}),
    "no start named, no other time read": (
        "    return _apart(as_utc(received), as_utc(other_ended)) <= OTHER_GAME_S\n", "    return True\n",
        {"no start named, the next day", "two seats 1 s apart, no start named, the next day"}),
    "the stored report sent again is another game": (
        "        return one == two and (started_at is None or other_started is None)\n", "        return False\n",
        {"the stored report sent again the next day"}),
    "R0 removed": (
        "    if game is not None and other_game is not None and not same_seat:\n", "    if False:\n",
        {"two named games, clocks 104 s apart", "one named game, clocks 150 s apart", "two ids, one game over",
         "one id, a clock 400 s off"}),
    "R0 only where no games over are known": (
        "    if game is not None and other_game is not None and not same_seat:\n",
        "    if overs is None and game is not None and other_game is not None and not same_seat:\n",
        {"two ids, one game over", "one id, a clock 400 s off"}),
    "R0 for one seat too": (
        "    if game is not None and other_game is not None and not same_seat:\n",
        "    if game is not None and other_game is not None:\n",
        {"one seat's report under two games", "one seat and one id, two games over"}),
    "R0 never for one seat": (
        "    if same_seat and one != two and None not in (game, other_game) and str(game) != str(other_game):\n",
        "    if False:\n", {"one seat, one clock second, two named games", "one seat and two ids, one game over"}),
    "R2 removed": (
        "    return _near_start(mode, one.token, started_at, two.token, other_started)\n",
        "    return False\n", _NEAR),
    "R2 without another reporter": (
        "    if same_seat or reporter is None or other_reporter is None:\n",
        "    if False:\n", {"one seat 100 s apart", "a reporter not on record"}),
    "R2 bound 90": ("NEAR_START_S = 120\n", "NEAR_START_S = 90\n",
                    {"two seats 96 s apart", "two seats 120 s apart",
                     "one of two games named, clocks 104 s apart", "on record after the named game started",
                     "on record when the named game can have been over"}),
    "R2 bound 300": ("NEAR_START_S = 120\n", "NEAR_START_S = 300\n",
                     {"two seats 121 s apart", "two seats 232 s apart", "1v1 clock tokens 284 s apart"}),
    "RE bound 95": ("OVER_APART_S = 102\n", "OVER_APART_S = 95\n", {"one game over by clocks 96 s apart"}),
    "RE bound 120": ("OVER_APART_S = 102\n", "OVER_APART_S = 120\n", {"two games over 108 s apart"}),
    "no midnight wrap": ("    return min(apart, _DAY_S - apart)\n", "    return apart\n", {"around midnight"}),
    "on record before is not asked": (
        "    before = game_started is not None and other_ended", "    before = False and other_ended",
        {"on record before the named game started", "on record before the named game can have been over", _EARLY}),
    "on record before asks no length": (
        "timedelta(seconds=max(0, length - LATE_START_S))", "timedelta(0)",
        {"on record before the named game can have been over", _EARLY}),
    "on record before, a start row at most 30 s late": (
        "LATE_START_S = 55\n", "LATE_START_S = 30\n",
        {"on record when the named game can have been over",
         "one game over, on record when the named game can have been over"}),
    "on record before with the term of two clocks": (
        "timedelta(seconds=max(0, length - LATE_START_S))", "timedelta(seconds=max(0, length - NEAR_START_S))",
        {"on record before the named game can have been over", _EARLY}),
    "1v1 takes any two tokens": (
        "    if token != _hms(started_at) and other_token != _hms(other_started):\n", "    if False:\n",
        {"1v1 two published tokens"}),
    "1v1 a published and a clock token are two games": (
        "    if token != _hms(started_at) and other_token != _hms(other_started):\n",
        "    if token != _hms(started_at) or other_token != _hms(other_started):\n",
        {"1v1 one published, one clock"}),
}


@pytest.mark.parametrize("name", list(MUTANTS))
def test_each_mutant_flips_the_rows_it_names(name):
    old, new, red = MUTANTS[name]
    assert _wrong(mutated(old, new)) == red


# A report on file under game g1, which started at 12:00: (the id it names, its start, its length, when it was received,
# whether g1's start is on record, whether it shows that it is of g1). By started_at, and by the digits alone.
FILED = {
    "it names g1": ("g1", "110000", None, "125000", False, True),
    "over 121 s behind the start": (None, "115901", 180, "120301", True, True),
    "over 120 s behind the start": (None, "115900", 180, "120300", True, False),
    "it names another game, over 121 s behind the start": ("g9", "115901", 180, "120201", True, True),
    "it names another game, over 120 s behind the start": ("g9", "115900", 180, "120200", True, False),
    "it came 61 s behind its game over": (None, "120020", 180, "120421", True, False),
    "no length": (None, "120020", None, "120320", True, False),
    "the start of g1 is not on record": (None, "120020", 180, "120320", False, False),
}


def _filed_wrong(mod=gid):
    """The rows of FILED that a module answers wrongly."""
    out = set()
    for name, (named, began, lasted, received, known, want) in FILED.items():
        for start in (_at(began).isoformat(), None):
            row = dict(room="room_%s_r3" % began, began=start, lasted=lasted and str(lasted), named=named,
                       received_at=_at(received), game_started=_at("120000") if known else None)
            try:
                got = mod.tells_its_game(row, "g1")
            except (TypeError, AttributeError) as exc:
                got = exc
            if got is not want:
                out.add(name)
    return out


_BY_ID = "    if str(filed[\"named\"]) == str(game):\n"
_BY_OVER = "    return over is not None and over > NEAR_START_S\n"


@pytest.mark.parametrize("old, new, red", [
    ("", "", set()),
    (_BY_ID, "    if False:\n", {"it names g1"}),
    (_BY_ID, "    if filed[\"named\"]:\n", {"it names another game, over 120 s behind the start"}),
    (_BY_OVER, "    return over is not None\n",
     {"over 120 s behind the start", "it names another game, over 120 s behind the start"}),
    (_BY_OVER, "    return over is not None and over > 121\n",
     {"over 121 s behind the start", "it names another game, over 121 s behind the start"}),
    (_BY_OVER, "    return over is None or over > NEAR_START_S\n", {"it came 61 s behind its game over", "no length"}),
    ("    if not filed[\"room\"] or filed[\"game_started\"] is None:\n", "    if not filed[\"room\"]:\n",
     {"the start of g1 is not on record"}),
], ids=["the rule", "the id is not asked", "any id counts", "any confirmed game over", "121 s", "any receipt",
        "the start is not asked"])
def test_a_filed_report_shows_its_game_by_its_id_or_its_game_over(old, new, red):
    assert _filed_wrong(mutated(old, new) if old else gid) == red


# A report that is received at 13:00:00 and put to the stored game g1, of which seat a told: (what differs from _shown's
# own words, whether the report shows that the row is its game). As _shown has them both games over are confirmed, the
# report's at 12:59:30 and the stored one's at 12:57:48, which is 102 s apart. In _LATE both reports say 12:58:59 and
# one room string, and the report came 61 s behind it; in _OFF the two clocks are 1 s apart. The clock of _SLOW is 600 s
# slow, and its report came 102 s behind the end of g1: its start on record and the length that the stored report names.
_LATE = dict(began="125359", lasted=300, other="125359", other_lasted=300, came="125901")
_OFF = dict(_LATE, other="125358")
_SLOW = dict(began="124500", started="125155", other_lasted=383, came="125825", names="g1")
SHOWS = {
    "102 s apart": ({}, True),
    "103 s apart": (dict(other_lasted=347), False),
    "103 s apart, one id": (dict(other_lasted=347, names="g1"), False),
    "102 s apart, two ids": (dict(names="g2"), False),
    "102 s apart, two ids, one told by its game over": (dict(names="g2", told=None, started="125547"), False),
    "102 s apart, two ids, one only its window's": (dict(names="g2", told=None, started="125548"), True),
    "102 s apart, two ids, one length": (dict(names="g2", other="125318", other_lasted=270), False),
    "102 s apart, the stored one of no started game": (dict(names="g2", game=None), True),
    "one room string a day apart": (dict(other="125500", other_lasted=270, came="125933", day=-1), False),
    "late, one room string": (_LATE, True),
    "late, one room string, two ids": (dict(_LATE, names="g2", other_lasted=240, came="125801"), False),
    "late, one room string and length, two ids": (dict(_LATE, names="g2"), True),
    "late, one room string and length, two ids, one seat": (dict(_LATE, names="g2", teller="b"), True),
    "late, one room string and length, which fell to g1": (dict(_LATE, names="g2", told="g2", teller="b"), True),
    "late, another total": (dict(_LATE, total=4), False),
    "late, another second": (_OFF, False),
    "late, its id": (dict(_OFF, names="g1"), True),
    "late, an id that is only the window's": (dict(_OFF, names="g1", told=None, started="125700"), False),
    "late, its id, 102 s apart": (dict(_OFF, names="g1", other_lasted=199, came="125720"), True),
    "late, its id, 103 s apart": (dict(_OFF, names="g1", other_lasted=198, came="125720"), False),
    "late, its id, no length": (dict(_OFF, names="g1", lasted=None), True),
    "a slow clock, its id": (_SLOW, True),
    "a slow clock, its id, 103 s behind the end": (dict(_SLOW, other_lasted=382), False),
    "a slow clock, its id, no start on record": (dict(_SLOW, started=None), False),
    "a slow clock, no id": (dict(_SLOW, names=None), False),
    "the stored one from a slow clock, its id": (dict(_SLOW, began="125500", other="124150"), True),
    "the stored one from a slow clock, no id": (dict(_SLOW, began="125500", other="124150", names=None), False),
    "a slow clock, the id of a game before, told by a fast one": (
        dict(_SLOW, started="125100", other="125800", other_lasted=300, came="125633"), False),
    "the stored one came 61 s late": (dict(came="125849"), False),
    "the stored one came 61 s late, its id": (dict(came="125849", names="g1"), True),
    "the row was made 72 s after the game": (dict(stored="125900"), False),
    "the row was made 72 s after the game, its id": (
        dict(stored="125900", names="g1", told=None, started="125548"), True),
}


class _Made:
    """The one read of shows_its_game: the journal row of the report that the stored row was made from."""
    def __init__(self, row):
        self.row = row

    async def execute(self, _statement, params):
        assert params == {"room": "room", "g": "g1"}, params
        return self

    def mappings(self):
        return self

    def first(self):
        return self.row


def _shown(mod, starts, *, names=None, began="125500", lasted=270, other="125200", other_lasted=348, came="125750",
           stored=None, game="g1", told="g1", teller="a", started="125000", total=3, day=0):
    """What a module answers seat b. The stored game's report is of seat `teller`, names `told` and `came` then; its row
    was made when it `stored` (as the report came, when that is None), and g1 `started` then. With `starts` both reports
    name their start, else their digits alone tell it, as in a 1v2 report."""
    rep = types.SimpleNamespace(photon_room_id="room_%s_r3" % began, started_at=_at(began) if starts else None,
                                match_duration=lasted, reported_by_steam_id="b")
    room, at = "room_%s_r%d" % (other, total), _at(other, day) if starts else None
    row = dict(photon_room_id=room, started_at=at, lasted=other_lasted, ended_at=_at(stored or came, day), game_id=game)
    made = dict(room=room, began=at and at.isoformat(), lasted=str(other_lasted), named=told, teller=teller,
                received_at=_at(came, day), game_started=started and _at(started))
    return asyncio.run(mod.shows_its_game(_Made(made), rep, row, names, _at("130000")))


def _shows_wrong(mod=gid):
    """The rows of SHOWS that a module answers wrongly."""
    return {name for name, (differs, want) in SHOWS.items() for starts in (True, False)
            if _shown(mod, starts, **differs) is not want}


_SENT_AGAIN = ("(made[\"room\"] or \"\")[:64], _filed(made).match_duration) != (whole, report.match_duration)")
_TWO_IDS = ("        if tells and str(named) != str(row[\"game_id\"]) and (\n"
            "                " + _SENT_AGAIN + ":\n            return False\n")
_ONE_MOMENT = "    if None not in (here, there):\n        return abs(here - there) <= OVER_APART_S\n"
_ONE_STRING = "    if row[\"photon_room_id\"] == whole:\n        return True\n"
_BOTH_OVER = "_game_over(report, now, now), _game_over(times, at, now)\n"
_WHEN_READ = "(_filed(made), made[\"received_at\"])"
_BY_ITS_ID = "    if not tells or str(named) != str(row[\"game_id\"]):\n        return False\n"
_NOT_APART = "    if None in (here, there) or abs(here - there) <= OVER_APART_S:\n        return True\n"
_SO_SOON = "    return began is not None and (now - began).total_seconds() - _length(times) <= OVER_APART_S\n"
# the two changes that ask a report sent again for its seat too: _Made always has it, the server's read does not
_ITS_SEAT = (_SENT_AGAIN,
             "made[\"teller\"], " + _SENT_AGAIN.replace("(whole, ", "(report.reported_by_steam_id, whole, "))
_READS_THE_SEAT = ("            \"       g.started_at AS game_started\"\n",
                   "            \"       g.started_at AS game_started, j.reporter_steam AS teller\"\n")


@pytest.mark.parametrize("old, new, red", [
    ("", "", set()),
    (_TWO_IDS, "", {"102 s apart, two ids", "102 s apart, two ids, one told by its game over",
                    "102 s apart, two ids, one length", "late, one room string, two ids"}),
    (_TWO_IDS, _TWO_IDS.replace("tells and ", ""), {"102 s apart, two ids, one only its window's"}),
    (_TWO_IDS, _TWO_IDS.replace(" and (\n                " + _SENT_AGAIN, ""),
     {"late, one room string and length, two ids", "late, one room string and length, two ids, one seat",
      "late, one room string and length, which fell to g1"}),
    (*_ITS_SEAT, {"late, one room string and length, two ids"}),
    (_SENT_AGAIN, "_filed(made).match_duration,) != (report.match_duration,)", {"102 s apart, two ids, one length"}),
    (_SENT_AGAIN, "(made[\"room\"] or \"\")[:64],) != (whole,)", {"late, one room string, two ids"}),
    (_ONE_MOMENT, "", {"102 s apart", "102 s apart, two ids, one only its window's",
                       "102 s apart, the stored one of no started game", "one room string a day apart",
                       "the row was made 72 s after the game, its id"}),
    (_ONE_MOMENT, _ONE_MOMENT.replace("OVER_APART_S", "101"),
     {"102 s apart", "102 s apart, two ids, one only its window's",
      "102 s apart, the stored one of no started game", "the row was made 72 s after the game, its id"}),
    (_ONE_MOMENT, _ONE_MOMENT.replace("OVER_APART_S", "NEAR_START_S"), {"103 s apart", "103 s apart, one id"}),
    (_BOTH_OVER, _BOTH_OVER.replace("now, now)", "now, now, True)"),
     {"late, another total", "late, another second", "late, an id that is only the window's", "a slow clock, its id"}),
    (_BOTH_OVER, _BOTH_OVER.replace("at, now)", "at, now, True)"),
     {"the stored one from a slow clock, its id", "the stored one came 61 s late",
      "the row was made 72 s after the game"}),
    (_WHEN_READ, "(_filed(made), row[\"ended_at\"])", {"the row was made 72 s after the game, its id"}),
    (_ONE_MOMENT + _ONE_STRING, _ONE_STRING + _ONE_MOMENT, {"one room string a day apart"}),
    (_ONE_STRING, "", {"late, one room string", "late, one room string and length, two ids",
                       "late, one room string and length, two ids, one seat",
                       "late, one room string and length, which fell to g1"}),
    (_BY_ITS_ID, _BY_ITS_ID.replace("not tells or ", ""), {"late, an id that is only the window's"}),
    (_BY_ITS_ID, "    return False\n",
     {"late, its id", "late, its id, 102 s apart", "late, its id, no length", "a slow clock, its id",
      "the stored one from a slow clock, its id", "the stored one came 61 s late, its id"}),
    (_NOT_APART, "    return True\n",
     {"late, its id, 103 s apart", "a slow clock, its id, 103 s behind the end",
      "a slow clock, its id, no start on record", "a slow clock, the id of a game before, told by a fast one"}),
    (_NOT_APART, _NOT_APART.replace("OVER_APART_S", "101"),
     {"late, its id, 102 s apart", "the stored one came 61 s late, its id"}),
    (_NOT_APART, _NOT_APART.replace("OVER_APART_S", "NEAR_START_S"), {"late, its id, 103 s apart"}),
    (_SO_SOON, "    return False\n", {"a slow clock, its id", "the stored one from a slow clock, its id"}),
    (_SO_SOON, _SO_SOON.replace("OVER_APART_S", "101"),
     {"a slow clock, its id", "the stored one from a slow clock, its id"}),
    (_SO_SOON, _SO_SOON.replace("OVER_APART_S", "NEAR_START_S"), {"a slow clock, its id, 103 s behind the end"}),
    (_SO_SOON, _SO_SOON.replace("_length(times)", "_length(report)"),
     {"a slow clock, its id", "the stored one from a slow clock, its id"}),
    (_SO_SOON, "    return there >= -OVER_APART_S\n",
     {"a slow clock, its id, 103 s behind the end", "a slow clock, its id, no start on record",
      "the stored one from a slow clock, its id", "a slow clock, the id of a game before, told by a fast one"}),
], ids=["the rule", "two ids", "two ids, one only its window's", "a report sent again", "sent again by its own seat",
        "sent again in any room", "sent again with any length", "the games over", "101 s", "120 s",
        "any receipt of the report", "any receipt of the stored one", "when the row was made",
        "the room string before the games over", "the room string", "the id of the window", "no id",
        "an id of any time", "an id up to 101 s", "an id up to 120 s", "so soon behind the end",
        "up to 101 s behind the end", "up to 120 s behind the end", "the end by the report's own length",
        "the end by the stored report's clock"])
def test_a_report_shows_its_game_by_the_times_its_room_string_or_its_id(old, new, red):
    assert _shows_wrong(mutated(old, new) if old else gid) == red


# A report is received at 13:00:00 and put to the window of a game: (its start and length, when that game started and
# when the next one did, whether it is shown to be of that game). By started_at, and by the digits alone.
SHOWN = {
    "over 103 s behind the start": (("125500", 270), "125747", None, True),
    "over 102 s behind the start": (("125500", 270), "125748", None, False),
    "over 102 s behind the next start": (("125500", 270), "125100", "125748", True),
    "over 103 s behind the next start": (("125500", 270), "125100", "125747", False),
    "over in front of the next start": (("125500", 270), "125455", "125952", True),
    "received 60 s late": (("125400", 300), "125355", None, True),
    "received 61 s late": (("125359", 300), "125355", None, False),
    "received 61 s early": (("125600", 301), "125555", None, False),
    "no start on record": (("125500", 270), None, None, False),
    "it names no length": (("125500", None), "125455", None, False),
}


def _shown_wrong(mod=gid):
    """The rows of SHOWN that a module answers wrongly."""
    out = set()
    for name, ((began, lasted), start, after, want) in SHOWN.items():
        for named in (True, False):
            rep = types.SimpleNamespace(photon_room_id="room_%s_r3" % began, started_at=_at(began) if named else None,
                                        match_duration=lasted)
            starts = [None if t is None else _at(t) for t in (start, after)]
            if mod.is_shown_of(rep, _at("130000"), *starts) is not want:
                out.add(name)
    return out


_BEHIND_A_START = "        return None if start is None else _game_over(report, received, as_utc(start))\n"


@pytest.mark.parametrize("old, new, red", [
    ("", "", set()),
    ("own > OVER_APART_S and", "own > 103 and", {"over 103 s behind the start"}),
    ("own > OVER_APART_S and", "own > 101 and", {"over 102 s behind the start"}),
    ("other <= OVER_APART_S)", "other <= 101)", {"over 102 s behind the next start"}),
    ("other <= OVER_APART_S)", "other <= 103)", {"over 103 s behind the next start"}),
    ("other is None or other <= OVER_APART_S)", "True)", {"over 103 s behind the next start"}),
    (_BEHIND_A_START, _BEHIND_A_START.replace("(start))", "(start), True)"),
     {"received 61 s late", "received 61 s early"}),
], ids=["the rule", "own 103 s", "own 101 s", "next 101 s", "next 103 s", "no next game", "any receipt"])
def test_a_report_is_shown_to_be_of_a_game_by_its_confirmed_game_over(old, new, red):
    assert _shown_wrong(mutated(old, new) if old else gid) == red


def test_the_latest_start_comes_from_the_start_else_from_the_length():
    """The start is `started_at`, or what the digits name beside a length; without either, the length bounds it. A
    start and a length count only when the receipt confirms them."""
    now = _at("130000")

    def rep(started, duration, digits="999999"):
        return types.SimpleNamespace(started_at=started, match_duration=duration, photon_room_id="room_%s_r3" % digits)

    def latest(*names):
        base, secs = gid.latest_start(rep(*names), now)
        return base if base is None else base + timedelta(seconds=secs)
    assert latest(_at("125500"), 300) == latest(None, 300, "125500") == _at("125700")
    assert latest(_at("120000"), None) == _at("120200")
    assert latest(_at("120000"), 300) is latest(None, 300, "120000") is None
    assert gid.own_start(rep(None, 300, "130200"), now) == _at("130200"), "a clock 120 s ahead"
    assert gid.own_start(rep(None, 300, "130201"), now) == _at("130201", -1), "the day before"
    for start, confirms in (("125400", True), ("125359", False), ("125600", True), ("125601", False)):
        assert gid.receipt_confirms(rep(_at(start), 300), now) is confirms, start
        assert gid.receipt_confirms(rep(None, 300, start), now) is confirms, start
    assert gid.receipt_confirms(rep(_at("125500"), None), now) is gid.receipt_confirms(rep(None, 300), now) is None
    assert latest(None, 300) == _at("125700") and latest(None, 0) == _at("130200")
    assert latest(None, 10 ** 30) == _at("010200")
    assert latest(None, None) is latest(None, None, "120000") is None


# Three started games, G2 232 s behind G1 and G3 232 s behind G2, each over 210 s behind its own start by the report
# that gave it a result, which came a second later (! = 61 s later still). A report that names no game, received at
# `at`, was taken for one of `taken`:
# (taken, its start, its length, at, the games that have a row, those that have a result, the game it is of, sure)
_GAMES = {"g1": 0, "g2": 232, "g3": 464}
BESIDE = {
    "g2 as it is": ("g2", 252, 190, 445, "g1 g2", "", "g2", True),
    "g3 has no row, and g2 has a result": ("g2", 484, 190, 676, "g1 g2", "g2", None, True),
    "g2, whose result is over 120 s from it": ("g2", 372, 190, 562, "g1 g2", "g2", "g2", True),
    "g2, whose result is over 121 s from it": ("g2", 373, 190, 563, "g1 g2", "g2", None, True),
    "it ends 120 s behind the start of g3": ("g2", 340, 244, 584, "g1 g2 g3", "", "g2", True),
    "it ends 121 s behind the start of g3": ("g2", 341, 244, 585, "g1 g2 g3", "", None, True),
    "g1 or g2, which is younger than that length by 55 s": ("g2", 142, 190, 367, "g1 g2", "", "g2", False),
    "g1: g2 is younger than that length by 56 s": ("g2", 142, 190, 366, "g1 g2", "", "g1", True),
    "it came back into g1: one game over": ("g2", 140, 70, 240, "g1 g2", "g1", "g1", True),
    # the game began 43 and 60 s before its row, and its first fight 4 and 2 s behind that
    "the row of g2 came 43 s late": ("g2", 193, 210, 404, "g1 g2", "g1", "g2", True),
    "the row of g2 came 60 s late: beyond the number": ("g2", 174, 210, 385, "g1 g2", "g1", None, True),
    "g1 has no row, and it ends 102 s behind the row of g2": ("g2", 144, 190, 393, "g2", "", "g2", False),
    "g1 has no row, and it ends 103 s behind the row of g2": ("g2", 145, 190, 393, "g2", "", "g2", True),
    "it came back into g1, which has no row": ("g2", 246, 5, 300, "g2", "", "g2", False),
    "g2 has no row between two that have one": ("g3", 460, 5, 500, "g1 g3", "g1", "g3", False),
    "g1 has no row, and g2 is younger than that length": ("g2", 116, 190, 300, "g2", "", None, True),
    "it came 60 s behind its game over": ("g2", 484, 190, 734, "g1 g2", "g2", None, True),
    "it came 61 s behind its game over": ("g2", 484, 190, 735, "g1 g2", "g2", "g2", False),
    "it came 60 s before its game over": ("g2", 484, 190, 614, "g1 g2", "g2", None, True),
    "it came 61 s before its game over": ("g2", 484, 190, 613, "g1 g2", "g2", "g2", False),
    "the result of g2 came late": ("g2", 484, 190, 676, "g1 g2", "g2!", "g2", True),
    "it came late, and g2 is younger than that length": ("g2", 20, 190, 360, "g1 g2", "g1", "g1", False),
    "no length": ("g2", 484, None, 676, "g1 g2", "g2", "g2", False),
    "a day later, by its digits": ("g2", 86420, 190, 86615, "g1 g2", "g2", "g2", False),
    "a day later, by its start": ("g2", 86420, 190, 86615, "g1 g2", "g2", None, True),
    "its row went meanwhile": ("g2", 252, 190, 445, "g1", "", "g2", False),
}


class _Rows:
    """The one read of game_of."""
    def __init__(self, known, results, starts):
        self.rows = []
        for g in known.split():
            began, has = _at("120000") + timedelta(seconds=_GAMES[g] + 20), g in results.replace("!", "").split()
            late = 252 if g + "!" in results else 191
            self.rows.append({"id": g, "started_at": began - timedelta(seconds=20),
                              "room": began.strftime("room_%H%M%S_r4") if has else None,
                              "began": began.isoformat() if has and starts else None,
                              "lasted": "190" if has else None,
                              "received_at": began + timedelta(seconds=late) if has else None})

    async def execute(self, _statement, _params):
        return self

    def mappings(self):
        return self

    def all(self):
        return self.rows


def _beside(mod=gid):
    """The rows of BESIDE that a module answers wrongly."""
    out = set()
    for name, (taken, began, length, at, known, results, want, sure) in BESIDE.items():
        start = _at("120000") + timedelta(seconds=began)
        # by started_at, and by the digits alone
        for named in {"by its digits": (None,), "by its start": (start,)}.get(name[-13:].lstrip(" ,"), (start, None)):
            rep = types.SimpleNamespace(started_at=named, match_duration=length,
                                        photon_room_id="room_%s_r3" % start.strftime("%H%M%S"))
            try:
                got = asyncio.run(mod.game_of(_Rows(known, results, named is not None), rep, taken,
                                              _at("120000") + timedelta(seconds=at)))
            except ValueError as exc:
                got = exc
            if got != (want, sure):
                out.add(name)
    return out


def test_a_report_leaves_a_game_only_on_a_proof():
    assert _beside() == set()


_OVERS = "overs[at] is not None and abs(end - overs[at]) > NEAR_START_S"
_BEHIND = "at + 1 < len(games) and end > starts[at + 1] + NEAR_START_S"
_YOUNG = "-starts[at] < length - LATE_START_S)\n"
_CONFIRMED = " - length) <= CONFIRMED_S"
_SURE = "end is not None and end > starts[at] + OVER_APART_S\n"
_RED = {
    "overs off": {"g3 has no row, and g2 has a result", "g2, whose result is over 121 s from it",
        "it came 60 s behind its game over", "it came 60 s before its game over", "a day later, by its start"},
    "overs119": {"g2, whose result is over 120 s from it"},
    "overs300": {"g3 has no row, and g2 has a result", "g2, whose result is over 121 s from it",
        "it came 60 s behind its game over", "it came 60 s before its game over"},
    "behind off": {"g3 has no row, and g2 has a result", "g2, whose result is over 121 s from it",
        "it ends 121 s behind the start of g3", "it came 60 s behind its game over",
        "it came 60 s before its game over", "a day later, by its start"},
    "behind119": {"it ends 120 s behind the start of g3"},
    "young off": {"g1: g2 is younger than that length by 56 s", "it came back into g1: one game over",
        "the row of g2 came 60 s late: beyond the number", "g1 has no row, and g2 is younger than that length",
        "it came late, and g2 is younger than that length"},
    "young0": {"g1 or g2, which is younger than that length by 55 s", "the row of g2 came 43 s late",
        "g1 has no row, and it ends 102 s behind the row of g2",
        "g1 has no row, and it ends 103 s behind the row of g2"},
    "young60": {"g1: g2 is younger than that length by 56 s", "the row of g2 came 60 s late: beyond the number"},
    "late30": {"g1 or g2, which is younger than that length by 55 s", "the row of g2 came 43 s late"},
    "any receipt": {"it came 61 s behind its game over", "it came 61 s before its game over",
        "the result of g2 came late", "it came late, and g2 is younger than that length"},
    "conf59": {"it came 60 s behind its game over", "it came 60 s before its game over"},
    "sure always": {"g1 or g2, which is younger than that length by 55 s",
        "g1 has no row, and it ends 102 s behind the row of g2", "it came back into g1, which has no row",
        "g2 has no row between two that have one", "it came 61 s behind its game over",
        "it came 61 s before its game over", "it came late, and g2 is younger than that length"},
    "sure by any end": {"g1 or g2, which is younger than that length by 55 s",
        "g1 has no row, and it ends 102 s behind the row of g2", "it came back into g1, which has no row",
        "g2 has no row between two that have one"},
    "sure101": {"g1 has no row, and it ends 102 s behind the row of g2"},
    "sure103": {"g1 has no row, and it ends 103 s behind the row of g2"},
    "no day": {"a day later, by its digits"},
    "any day": {"a day later, by its start"},
    "row went": {"its row went meanwhile"},
}


@pytest.mark.parametrize("old, new, red", [
    (_OVERS, "False", _RED["overs off"]),
    (_OVERS, _OVERS.replace("NEAR_START_S", "119"), _RED["overs119"]),
    (_OVERS, _OVERS.replace("NEAR_START_S", "300"), _RED["overs300"]),
    (_BEHIND, "False", _RED["behind off"]),
    (_BEHIND, _BEHIND.replace("NEAR_START_S", "119"), _RED["behind119"]),
    (_YOUNG, "False)\n", _RED["young off"]),
    (_YOUNG, "-starts[at] < length)\n", _RED["young0"]),
    (_YOUNG, "-starts[at] < length - 60)\n", _RED["young60"]),
    ("LATE_START_S = 55\n", "LATE_START_S = 30\n", _RED["late30"]),
    (_CONFIRMED, " - length) < 1e9", _RED["any receipt"]),
    (_CONFIRMED, " - length) <= 59", _RED["conf59"]),
    (_SURE, "True\n", _RED["sure always"]),
    (_SURE, "end is not None\n", _RED["sure by any end"]),
    (_SURE, _SURE.replace("OVER_APART_S", "101"), _RED["sure101"]),
    (_SURE, _SURE.replace("OVER_APART_S", "103"), _RED["sure103"]),
    (" or report.started_at is None and starts[ids.index(str(game))] < -OTHER_GAME_S:\n", ":\n", _RED["no day"]),
    (" or report.started_at is None and starts", " or starts", _RED["any day"]),
    ("    if str(game) not in ids or report", "    if report", _RED["row went"]),
])
def test_each_proof_and_each_bound_is_needed(old, new, red):
    assert _beside(mutated(old, new)) == red


class _Stored:
    """One 2v2 game on record, and no report of any seat."""
    def __init__(self):
        self.asked = 0

    async def execute(self, _statement, params):
        assert "None" not in params.values(), "a reporter without an account is asked for"
        self.asked += 1
        self.rows = [] if "pid" in params else [
            {"id": "m1", "game_id": "g1", "photon_room_id": "room_120000_r4", "started_at": _at("120000"),
             "ended_at": _at("120500"), "received": _at("120600"), "reported_by": A, "lasted": 300}]
        return self

    def mappings(self):
        return self

    def all(self):
        return self.rows


@pytest.mark.parametrize("known, reads", [(True, 2), (False, 1)])
def test_a_reporter_without_an_account_has_filed_nothing(known, reads):
    db, rep = _Stored(), types.SimpleNamespace(
        photon_room_id="room_120000_r4", started_at=_at("120000"), series_id="s1", match_duration=300,
        reported_by_steam_id="b")
    row = asyncio.run(gid.recorded_game(db, "team", rep, {"a": A, **({"b": B} if known else {})}))
    assert (row["id"], db.asked) == ("m1", reads)


class _OneGame(_Stored):
    """A 1v2 game on record since 00:03:30, as the released client reports it: its start is the clock 23:59:50 in the
    room string and nothing else, its length 200 s."""

    async def execute(self, _statement, params):
        self.rows = [] if "pid" in params else [
            {"id": "m1", "game_id": None, "photon_room_id": "room_235950_r4", "started_at": None, "lasted": self.lasted,
             "ended_at": _at("000330", 1), "received": _at("000400", self.day), "reported_by": A}]
        return self


@pytest.mark.parametrize("hms, length, lasted, day, one", [
    ("000040", 150, 200, 1, True), ("000240", 30, 200, 1, True), ("000040", 150, 200, 2, False), ("000240", 230, 200, 1, False),
    ("000040", 400, None, 1, True), ("000240", 30, None, 1, False), ("000040", None, 200, 1, True), ("000040", 0, 200, 1, True)],
    ids=["the other seat", "a seat that came back", "the same clock a day later", "the next game", "no length on record",
         "no length on record, a return", "no length in the report", "a length of 0 s"])
def test_a_1v2_game_is_known_by_its_digits_and_its_length_over_midnight(hms, length, lasted, day, one):
    db, rep = _OneGame(), types.SimpleNamespace(
        photon_room_id="room_%s_r4" % hms, started_at=None, series_id="s1", match_duration=length, reported_by_steam_id="b")
    db.lasted, db.day = lasted, day
    assert (asyncio.run(gid.recorded_game(db, "ovt", rep, {"a": A, "b": B})) is not None) == one


def test_a_start_whose_utc_time_has_no_date_is_no_start():
    edge = datetime(1, 1, 1, tzinfo=timezone(timedelta(hours=5)))
    assert gid.as_utc(edge) is None


def test_the_clock_allowance_lies_between_the_two_measured_numbers():
    """96 s between two seats' clocks, 232 s between two games in one room; the shortest whole game lasted 204 s, so
    two games over lie at least 204 - 96 s apart by any two clocks."""
    assert 96 < gid.NEAR_START_S < 232 and 96 < gid.OVER_APART_S < 204 - 96


@pytest.mark.parametrize("report_room, want", [
    ("team_a_b_120000_r4", ("team_a_b", "120000", 4)),
    ("ranked_1_654321_r10", ("ranked_1", "654321", 10)),
    ("qp_dupA_000001", ("qp_dupA_000001", None, None)),
    ("lobby_r3", ("lobby_r3", None, None)),
    ("x_120000_r4\n", ("x_120000_r4\n", None, None)),
    ("", ("", None, None)), (None, ("", None, None))])
def test_parse(report_room, want):
    assert gid.parse(report_room) == want


# -- the log line of a differing second account ---------------------------------------

IDS = {"s1": 1, "s2": 2, "s3": 3, "s4": 4}


def _p(sid):
    return types.SimpleNamespace(steam_id=sid)


def _team(order, r1, r2):
    a, b, c, d = (_p(x) for x in order)
    return types.SimpleNamespace(t1a=a, t1b=b, t2a=c, t2b=d, t1_rounds_won=r1, t2_rounds_won=r2)


TEAM_ROW = {"id": "m", "t1a_id": 1, "t1b_id": 2, "t2a_id": 3, "t2b_id": 4, "t1_rounds_won": 3, "t2_rounds_won": 1}
OVT_ROW = {"id": "m", "solo_id": 1, "duo_a_id": 2, "duo_b_id": 3, "solo_rounds_won": 3, "duo_rounds_won": 1}
PAIR_ROW = {"id": "m", "player1_id": 1, "player2_id": 2, "p1_rounds_won": 5, "p2_rounds_won": 1}


def _ovt(solo, r1, r2):
    duo = [s for s in ("s1", "s2", "s3") if s != solo]
    return types.SimpleNamespace(solo=_p(solo), duo_a=_p(duo[0]), duo_b=_p(duo[1]),
                                 solo_rounds_won=r1, duo_rounds_won=r2)


def _pair(one, two, r1, r2):
    return types.SimpleNamespace(player1=_p(one), player2=_p(two), p1_rounds_won=r1, p2_rounds_won=r2)


@pytest.mark.parametrize("mode, row, report, want", [
    ("team", TEAM_ROW, _team(("s1", "s2", "s3", "s4"), 3, 1), None),
    ("team", TEAM_ROW, _team(("s4", "s3", "s2", "s1"), 1, 3), None),
    ("team", TEAM_ROW, _team(("s3", "s4", "s1", "s2"), 0, 3), "stored=3-1 reported=3-0"),
    ("team", TEAM_ROW, _team(("s1", "s2", "s3", "s4"), 1, 3), "stored=3-1 reported=1-3"),
    ("team", TEAM_ROW, _team(("s1", "s3", "s2", "s4"), 3, 1), "with other sides"),
    ("ovt", OVT_ROW, _ovt("s1", 3, 1), None),
    ("ovt", OVT_ROW, _ovt("s1", 3, 0), "stored=3-1 reported=3-0"),
    ("ovt", OVT_ROW, _ovt("s2", 3, 1), "with a different solo seat"),
    ("1v1", PAIR_ROW, _pair("s2", "s1", 1, 5), None),
    ("1v1", PAIR_ROW, _pair("s2", "s1", 5, 1), "stored=5-1 reported=1-5"),
])
def test_a_differing_second_account_leaves_one_line(capsys, mode, row, report, want):
    line = gid.note_second_account(mode, row, report, IDS)
    out = capsys.readouterr().out
    if want is None:
        assert (line, out) == (None, "")
    else:
        assert out == line + "\n" and want in line and "match=m" in line and "s1" not in line, line

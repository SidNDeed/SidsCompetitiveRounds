"""R-008, server part: the `blk` and `aim2` parts of GET /api/v1/report?stats=1
and what goes beside them on the envelope (backend/api/report_play.py), with the
rules it shares with the Cheats tab's play read (aim_normal.py, play_why.py). The
usual ranges are admin_cheat_play.py's: their numbers are held by
test_admin_cheat_play.py, and here only that the report sends them, when, and at
what cost.

No database. The rules run over planted rows; the route runs over
test_session_report.py's scripted session. What the seats and band statements
select is held on PostgreSQL by test_report_play_pg.py, and the ranges' three by
test_admin_cheat_play_db.py: a scripted session proves no SQL.

Every rule is one `check_*` function over a report_play module. Its test runs
it on the real module and then on a copy of it with one line changed in it or in
one of the two shared modules (MUTANTS), which the same check must refuse for its own reason. Expected
numbers are written here, never read from the module.
"""
import inspect
import json
import re
import types
from datetime import datetime, timezone
from pathlib import Path

import pytest

import aim_normal
import combat_evidence_fixtures as cfx
import main
import play_why
import report_play
import test_session_report as sr

SRC = {m: Path(m.__file__).read_text(encoding="utf-8") for m in (report_play, aim_normal, play_why)}
SHARED = {aim_normal: "_rplay_an", play_why: "_rplay_pw"}       # the names report_play reads them by
A, B = sr.CALLER, sr.OPP
PA, PB = sr.PID_A, sr.PID_B
PURGED_AT = datetime(2026, 12, 1, tzinfo=timezone.utc)
EDGES = [0, 5, 10, 20, 35, 50, 75, 100, 150, 200, 300, 400, 600, 800, 1200, 2000]
BLK_KEYS = {"id", "state", "why", "used", "ok", "hit_state", "hit_why", "faced", "absorbed",
            "ref_state", "ref_why", "refused", "echo_state", "echo_why", "echo",
            "card_state", "card_why"}
BLK_NUMBERS = {"used", "ok", "faced", "absorbed", "refused", "echo"}
AIM_KEYS = {"id", "state", "why", "reason", "consts_version", "n", "no_sight", "hist", "mid", "p80",
            "spr_state", "spr_why", "spr_reason", "spr"}
RANGES = ("hit_share", "block_share", "aim_middle_mrad", "ping_ms")


def no_band(reason, players):
    """The normal band without a number, in the one shape both pages get."""
    return {"state": "missing", "reason": reason, "consts_version": 1, "p10_mrad": None, "p50_mrad": None,
            "p90_mrad": None, "players": players, "players_capped": None if players is None else False,
            "min_players": 30, "min_volleys": 100, "days": 60}


def mutated(old, new):
    """A copy of report_play in which `old`, which stands once in the three modules, is `new`."""
    assert [s.count(old) for s in SRC.values() if old in s] == [1], old
    (home,) = [m for m, s in SRC.items() if old in s]

    def load(m):
        mod = types.ModuleType(m.__name__ + "_mutant")
        exec(compile(SRC[m].replace(old, new), mod.__name__, "exec"), mod.__dict__)
        return mod
    bad = load(report_play)
    if home is not report_play:
        setattr(bad, SHARED[home], load(home))
    return bad


# -- planted rows --------------------------------------------------------------------

def fact_row(*, reporter=PA, version="1.41.2", never=(), seat=None, imp=(11, 0, 11), sent=(),
             omit="0", other_build="", purged=False, fights=()):
    """One row of the seats statement for the game "g1" of A and B. `fights`: the players whose combat record of
    the game is stored, attached or not."""
    other = {PA: PB, PB: PA}.get(seat)
    row = {"match_id": "g1", "player1_id": PA, "player2_id": PB, "reported_by": reporter,
           "reporter_mod_version": version, "p1_never": PA in never, "p2_never": PB in never,
           "p1_combat": PA in fights, "p2_combat": PB in fights,
           "seat_player_id": seat, "imp": None, "blk_sent": None, "blk_omit": None,
           "other_build": None, "lists_purged_at": None}
    if other:
        row.update(imp=json.dumps(list(imp)), blk_omit=omit, other_build=other_build,
                   blk_sent=None if purged else json.dumps([list(e) for e in sent]),
                   lists_purged_at=PURGED_AT if purged else None)
    return row


def combat(seat, *, hist=None, no_sight=0, refused=0, volleys=0, spreads=(), left_out=0, purged=False):
    rec = cfx.empty_record()
    if hist:
        rec["a1s"] = list(hist)
        rec["a1sum"][0] = [sum(hist), 1, 1, no_sight]
    rec["b5_tot"] = cfx.named_row("b5_tot", own_refused=refused)
    rec["tot_s"] = list(rec["tot_s"])
    rec["tot_s"][1] = volleys                   # tot_s: cycles, volleys, ...
    rec["gun_s"] = [cfx.gun(pt=i, spr=s) for i, s in enumerate(spreads)]
    rec["omit"]["gun_s"] = left_out
    if purged:
        del rec["gun_s"]
    return {"seat": seat, "other": {PA: PB, PB: PA}[seat], "rec": rec, "purged": purged}


def hist_of(**bins):
    out = [0] * 16
    for k, v in bins.items():
        out[int(k[1:])] = v
    return out


def parts(rp, *, rows=None, records=(), totals=None, mode="1v1", ranked=True, names=(A, B)):
    rows = [fact_row()] if rows is None else rows
    shown = {"match_id": "g1", "scores": {n: 1 for n in names},
             "totals": totals if totals is not None else {}}
    game = {"id": "g1", "is_ranked": ranked, "slots": [{"pid": PA}, {"pid": PB}]}
    got = rp.rplay_game_parts(shown, game, mode=mode, order=list(names), reader=A, cpid=PA,
                              facts=rp.rplay_facts(rows).get("g1"), records=list(records))
    for p in got["blk"]:
        assert set(p) <= BLK_KEYS, "a block part carries a key that is not in the contract: %s" % (
            sorted(set(p) - BLK_KEYS))
    for p in got.get("aim2", ()):
        assert set(p) <= AIM_KEYS, "an aim part carries a key that is not in the contract"
    return got


def blk(rp, i=0, **kw):
    return parts(rp, **kw)["blk"][i]


def aim(rp, i=0, **kw):
    return parts(rp, **kw)["aim2"][i]


# -- the block part ------------------------------------------------------------------

def check_null_counter(rp):
    p = blk(rp, totals={A: {"shots": 3}})
    assert p["state"] == "missing" and "used" not in p and "ok" not in p, "a NULL counter was given a number"


def check_used_zero_is_none(rp):
    p = blk(rp, totals={A: {"blocks": 0, "blocks_ok": 0}})
    assert p["state"] == "none" and p["used"] == 0, "no block used does not read none"
    p = blk(rp, totals={A: {"blocks": 5, "blocks_ok": 0}})
    assert (p["state"], p["used"], p["ok"]) == ("ok", 5, 0)


def check_own_seat_only(rp):
    rows = [fact_row(seat=PB, imp=(11, 4, 7))]
    a, b = parts(rp, rows=rows)["blk"]
    assert (b["hit_state"], b["faced"], b["absorbed"]) == ("ok", 11, 4)
    assert a["hit_state"] == "missing" and "faced" not in a and "absorbed" not in a, \
        "a player was given the other player's record"


def check_newest_record(rp):
    """The statement gives a seat's newest record first (test_report_play_pg.py holds that)."""
    p = blk(rp, rows=[fact_row(seat=PA, imp=(11, 4, 7)), fact_row(seat=PA, imp=(90, 0, 90))])
    assert (p["faced"], p["absorbed"]) == (11, 4), "an older record of the same seat was used"


def check_hit_zero_is_none(rp):
    p = blk(rp, rows=[fact_row(seat=PA, imp=(0, 0, 0))])
    assert (p["hit_state"], p["faced"], p["absorbed"]) == ("none", 0, 0), "no shot arrived does not read none"


def check_purged_lists(rp):
    p = blk(rp, rows=[fact_row(seat=PA, imp=(9, 2, 7), purged=True)])
    assert p["echo_state"] == "missing" and "echo" not in p, "removed lists were given an Echo count"
    assert p["echo_why"] == "gone"
    assert (p["hit_state"], p["faced"], p["absorbed"]) == ("ok", 9, 2)


def check_cut_list(rp):
    whole = [(1, 0, 0, 0), (2, 3, 1, 200), (3, 3, 1, 400), (4, 1, 2, 0)]
    p = blk(rp, rows=[fact_row(seat=PA, sent=whole)])
    assert (p["echo_state"], p["echo"]) == ("ok", 2)
    p = blk(rp, rows=[fact_row(seat=PA, sent=whole[:1])])
    assert (p["echo_state"], p["echo"]) == ("none", 0)
    p = blk(rp, rows=[fact_row(seat=PA, sent=whole, omit="7")])
    assert p["echo_state"] == "missing" and "echo" not in p and "echo_why" not in p, \
        "a list that left entries out was counted as whole"


def check_contract_keys(rp):
    """`unpair` is in no part: it is not selected, and a part has no key
    outside BLK_KEYS (parts() holds that)."""
    assert "unpair" not in rp.RPLAY_SEATS_SQL
    p = blk(rp, rows=[fact_row(seat=PA)], totals={A: {"blocks": 1, "blocks_ok": 1}})
    assert (p["card_state"], p["card_why"]) == ("missing", "card_blocks_not_recorded")


def check_other_modes(rp):
    """Records and facts are planted and must not be used in another mode; the counters are every mode's."""
    rows, recs = [fact_row(seat=PA)], [combat(PA, refused=3)]
    for mode, ranked in (("team", False), ("ovt", False), ("ffa", False), ("1v1", False)):
        got = parts(rp, rows=rows, records=recs, mode=mode, ranked=ranked, totals={A: {"blocks": 2, "blocks_ok": 1}})
        assert set(got) == {"blk"}, "aim2 on a game that is no ranked 1v1"
        p = got["blk"][0]
        assert (p["state"], p["used"], p["ok"]) == ("ok", 2, 1)
        for st in ("hit", "ref", "echo"):
            assert p[st + "_state"] == "missing", "a mode that records nothing was given a value"
            assert p[st + "_why"] == "mode"
        assert not {"faced", "absorbed", "refused", "echo"} & set(p), "a mode that records nothing was given a number"


def check_refused(rp):
    p = blk(rp, records=[combat(PA, refused=4), combat(PB, refused=9)])
    assert (p["ref_state"], p["refused"]) == ("ok", 4)
    p = blk(rp, records=[combat(PA, refused=0)])
    assert (p["ref_state"], p["refused"]) == ("none", 0)
    p = blk(rp, records=[combat(PA, refused=4, purged=True)])
    assert (p["ref_state"], p.get("refused")) == ("ok", 4), "a purged record's stored refused count was hidden"
    assert "ref_why" not in p, "the word says removed, and the count is still stored"


def check_deleted(rp):
    gone = "deleted_0a1b2c3d"
    got = parts(rp, rows=[fact_row(seat=PB)], records=[combat(PB, refused=2, hist=hist_of(b3=5))],
                totals={gone: {"blocks": 4, "blocks_ok": 2}}, names=(A, gone))
    p, q = got["blk"][1], got["aim2"][1]
    assert p == {"id": gone, "state": "missing", "hit_state": "missing", "ref_state": "missing",
                 "echo_state": "missing", "card_state": "missing"}, "a deleted account's part carries more than states"
    assert q == {"id": gone, "state": "missing", "spr_state": "missing"}


# -- the aim part ---------------------------------------------------------------------

def check_aim_own_record(rp):
    recs = [combat(PB, hist=hist_of(b6=8), no_sight=1), combat(PA, hist=hist_of(b2=6), no_sight=2)]
    recs[1]["rec"]["consts"] = 7                # the fixture's records say 1
    a, b = parts(rp, records=recs)["aim2"]
    assert (a["id"], a["n"], a["no_sight"], a["hist"]) == (A, 6, 2, hist_of(b2=6)), \
        "an aim part is not from that player's own record"
    assert (b["id"], b["n"], b["no_sight"], b["hist"]) == (B, 8, 1, hist_of(b6=8))
    # after the two above: a swapped record names the wrong version too, and is told as what it is
    assert (a["consts_version"], b["consts_version"]) == (7, 1), "an aim part does not name its own measurement version"
    a, b = parts(rp, records=recs[:1])["aim2"]
    assert a["state"] == "missing" and not {"n", "hist", "mid", "p80"} & set(a), \
        "an aim part is not from that player's own record"


def check_aim_none(rp):
    p = aim(rp, records=[combat(PA)])
    assert (p["state"], p["n"]) == ("none", 0) and not {"hist", "mid", "p80"} & set(p), "no volley does not read none"


def check_middle(rp):
    # 4 in 20-35, 5 in 35-50, 1 in 300-400. The fifth of ten is the first of the five in 35-50:
    # 35 + 15 * 1/5. The eighth is the fourth of them: 35 + 15 * 4/5.
    p = aim(rp, records=[combat(PA, hist=hist_of(b3=4, b4=5, b10=1))])
    assert p["mid"] == 38.0, "the middle aim error is not read inside its bin"
    assert p["p80"] == 47.0, "p80 is not the error that four in five lie within"
    p = aim(rp, records=[combat(PA, hist=hist_of(b14=1))])        # 1200-2000
    assert (p["mid"], p["p80"]) == (1600.0, 1840.0)
    p = aim(rp, records=[combat(PA, hist=hist_of(b15=3))])        # 2000 and more: the bin ends at 3142
    assert (p["mid"], p["p80"]) == (2571.0, 2913.6)


def check_partial(rp):
    """A record that says it lost inputs of the player's own aim is not shown as the game."""
    rec = combat(PA, hist=hist_of(b3=70), spreads=(10,), refused=2)
    cfx.amend(rec["rec"], aim=1)
    got = parts(rp, records=[rec])
    assert got["aim2"][0] == {"id": A, "state": "missing", "reason": "record_partial",
                              "spr_state": "missing", "spr_reason": "record_partial"}, \
        "a part of a game was shown as the game"
    assert got["blk"][0]["refused"] == 2                           # the loss is of the aim alone
    whole = combat(PA, hist=hist_of(b3=70), spreads=(10,))
    cfx.amend(whole["rec"])                                        # control: amended, nothing lost
    p = aim(rp, records=[whole])
    assert (p["state"], p["n"], p["spr"], "reason" in p) == ("ok", 70, 10, False)
    assert "reason" not in aim(rp), "a reason that speaks of a record, and none came"


def check_spread(rp):
    p = aim(rp, records=[combat(PA, hist=hist_of(b3=1), spreads=(50, 10, 30, 20))])
    assert (p["spr_state"], p["spr"]) == ("ok", 20), "the spread is not the lower middle of the gun rows"
    p = aim(rp, records=[combat(PA, hist=hist_of(b3=1), purged=True)])
    assert p["state"] == "ok" and p["n"] == 1, "the bins are kept when the lists are removed"
    assert (p["spr_state"], p["spr_why"]) == ("missing", "gone") and "spr" not in p
    p = aim(rp, records=[combat(PA, hist=hist_of(b3=1))])
    assert p["spr_state"] == "missing" and not {"spr_why", "spr_reason"} & set(p)


def check_spread_of_a_part(rp):
    """The list of the gun's states keeps the first ones: with others left out, or a count of them that cannot be read,
    its middle is not the game's."""
    for left_out in (1, None):
        p = aim(rp, records=[combat(PA, hist=hist_of(b3=1), spreads=(50, 10, 30, 20), left_out=left_out)])
        assert (p["state"], p["spr_state"]) == ("ok", "missing"), "the spread of a cut list was given as the game's"
        assert p.get("spr_reason") == "record_partial", "a cut list was not called a part"
        assert not {"spr", "spr_why", "reason"} & set(p)
    p = aim(rp, records=[combat(PA, hist=hist_of(b3=1), left_out=1, purged=True)])
    assert (p["spr_state"], p["spr_why"], "spr_reason" in p) == ("missing", "gone", False)     # removed by age, not cut


# -- the why words: each is proved, and the order holds ---------------------------------

def check_why_mode(rp):
    assert blk(rp, ranked=False).get("hit_why") == "mode", "WORD-MODE"
    for mode in ("team", "ovt", "ffa"):         # each mode's table has the counters: a NULL proves nothing
        assert "why" not in blk(rp, mode=mode, ranked=False), mode


def check_why_gone(rp):
    p = blk(rp, rows=[fact_row(reporter=None, version=None, seat=PA, purged=True)])
    assert p.get("echo_why") == "gone", "WORD-GONE"


def check_why_nomod(rp):
    got = parts(rp, rows=[fact_row(never=(PB,))])
    b, q = got["blk"][1], got["aim2"][1]
    assert (b.get("hit_why"), b.get("ref_why"), b.get("echo_why"), q.get("why"), q.get("spr_why")) == ("nomod",) * 5, \
        "WORD-NOMOD"
    assert b["why"] == "nomod"
    # a build named by the other player's record: the account did have the mod
    b = blk(rp, 1, rows=[fact_row(never=(PB,), seat=PA, other_build="1.41.0|STANDALONE|abc")])
    assert b["hit_why"] == "lost" and "why" not in b


def check_why_counter_nomod(rp):
    b = blk(rp, 1, ranked=False, rows=[fact_row(never=(PB,))])
    assert b.get("why") == "nomod", "COUNTER-NOMOD"
    assert "why" not in blk(rp, 0, ranked=False, rows=[fact_row(never=(PB,))])


def check_why_old(rp):
    a, b = parts(rp, rows=[fact_row(version="1.40.3")])["blk"]
    assert a.get("hit_why") == "old" and a.get("ref_why") == "old" and a.get("echo_why") == "old", "WORD-OLD"
    assert not {"hit_why", "ref_why", "echo_why", "why"} & set(b), "a word for a player whose build is not stored"
    b = blk(rp, 1, rows=[fact_row(seat=PA, other_build="1.40.9|STANDALONE|abc")])
    assert b["ref_why"] == "old"


def check_why_lost(rp):
    a, b = parts(rp, rows=[fact_row(version="1.41.0")])["blk"]
    assert a.get("hit_why") == "lost" and a.get("ref_why") == "lost", "WORD-LOST"
    assert "hit_why" not in b
    b = blk(rp, 1, rows=[fact_row(seat=PA, other_build="1.41.0|STANDALONE|abc")])
    assert b["hit_why"] == "lost"


def check_why_lost_sibling(rp):
    got = parts(rp, rows=[fact_row(reporter=None, version=None)], records=[combat(PB, refused=1)])
    assert got["blk"][1].get("hit_why") == "lost", "lost: the player's other record is stored"
    got = parts(rp, rows=[fact_row(reporter=None, version=None, seat=PB)])
    assert got["blk"][1].get("ref_why") == "lost" and got["aim2"][1].get("why") == "lost"


def check_why_unread(rp):
    """The seats statement did not answer (no facts of the game at all): nobody knows whether a seat record came, so
    its values get no word. The combat record's are as ever, and a game of another kind still says so."""
    shown = {"match_id": "g1", "scores": {A: 1, B: 1}, "totals": {}}

    def mine(ranked):
        game = {"id": "g1", "is_ranked": ranked, "slots": [{"pid": PA}, {"pid": PB}]}
        return rp.rplay_game_parts(shown, game, mode="1v1", order=[A, B], reader=A, cpid=PA, facts=None,
                                   records=[combat(PA, refused=3)])["blk"][0]
    p = mine(True)
    assert (p["ref_state"], p["refused"], p["hit_state"], p["echo_state"]) == ("ok", 3, "missing", "missing")
    assert not {"hit_why", "echo_why"} & set(p), "a seat record that was not read was called lost"
    assert mine(False)["hit_why"] == "mode"


def check_why_unattached(rp):
    """A report opened right after a game: the combat record is stored and the worker's pass has not attached it, so
    the loader does not have it. Its values get no word, and no reason either: nobody has read the record."""
    for row in (fact_row(fights=(PA,)), fact_row(seat=PA, other_build="1.41.0|STANDALONE|abc", fights=(PA,))):
        got = parts(rp, rows=[row])
        (p, b), (q, c) = got["blk"], got["aim2"]
        assert p["ref_state"] == "missing" and "ref_why" not in p, "a combat record that is stored was called lost"
        assert (q["state"], q["spr_state"]) == ("missing", "missing")
        assert not {"why", "spr_why"} & set(q), "an aim that is stored was called lost"
        assert not {"reason", "spr_reason"} & set(q), "a record that was not read was called partial"
    # control, in the second row: the other player had such a build too, and no record of theirs is stored
    assert (b.get("ref_why"), c.get("why"), c.get("spr_why")) == ("lost",) * 3


def check_why_unattached_sibling(rp):
    """The stored combat record proves as much as an attached one: the player's seat record did not come, and the
    account did have the mod."""
    a, b = parts(rp, rows=[fact_row(reporter=None, version=None, fights=(PB,))])["blk"]
    assert b.get("hit_why") == b.get("echo_why") == "lost", "the stored combat record says nothing of the seat record"
    assert not {"hit_why", "echo_why"} & set(a)
    b = blk(rp, 1, rows=[fact_row(never=(PB,), fights=(PB,))])
    assert b["state"] == "missing" and "why" not in b, "an account whose record is stored was called one without the mod"


def check_why_counter_lost(rp):
    b = blk(rp, 1, records=[combat(PB, volleys=12)])
    assert b["state"] == "missing" and b.get("why") == "lost", "COUNTER-LOST"
    assert "why" not in blk(rp, 1, records=[combat(PB, volleys=0)])


def check_why_order(rp):
    assert blk(rp, 1, ranked=False, rows=[fact_row(never=(PB,))])["hit_why"] == "mode", "the words' order"
    assert blk(rp, 0, ranked=False, rows=[fact_row(version="1.40.3")])["hit_why"] == "mode", "the words' order"
    assert blk(rp, 0, rows=[fact_row(seat=PA, purged=True)])["echo_why"] == "gone", "the words' order"
    # a build that sent one record sends the other, whatever number the report names
    p = blk(rp, 0, rows=[fact_row(version="1.40.3")], records=[combat(PA)])
    assert p["hit_why"] == "lost", "the words' order"


# -- the normal band --------------------------------------------------------------------

THREE = [hist_of(b1=10), hist_of(b3=10), hist_of(b2=10)]      # middles 7.5, 27.5, 15


# places 0.2, 1 and 1.8 of the three: 7.5 + 0.2 * 7.5; 15; 15 + 0.8 * 12.5
THREE_BAND = {"state": "ok", "reason": None, "consts_version": 1, "p10_mrad": 9.0, "p50_mrad": 15.0, "p90_mrad": 25.0,
              "players": 3, "players_capped": False, "min_players": 3, "min_volleys": 10, "days": 60}


def band(rp, hists, players, volleys):
    """aim_normal's band, by the module that `rp` reads it from."""
    with pytest.MonkeyPatch.context() as m:
        m.setattr(rp._rplay_an, "AN_MIN_PLAYERS", players)
        m.setattr(rp._rplay_an, "AN_MIN_VOLLEYS", volleys)
        return rp._rplay_an.an_band(hists, 1)


def check_band(rp):
    assert band(rp, THREE, 3, 10) == THREE_BAND


def check_band_players(rp):
    got = band(rp, THREE, 4, 1)
    assert (got["state"], got["reason"], got["p50_mrad"]) == ("missing", "few_players", None), \
        "a band under its number of players"
    assert band(rp, [], 1, 1)["state"] == "missing"


def check_band_volleys(rp):
    got = band(rp, THREE + [hist_of(b15=2)], 1, 3)
    assert got["players"] == 3, "a player under the number of volleys is in the band"


# -- the usual ranges: sent once, from the tab's own reading --------------------------------

# What the ranges' three statements answer: two sides of one game, three players' shots that arrived, one aim.
USUAL_ROWS = {
    "usual_games": [{"p1": PA, "fired1": 40, "hit1": 10, "ping1": 30, "p2": PB, "fired2": 20, "hit2": 10, "ping2": 0,
                     "ver": "1.39.4"}],
    "usual_blocks": [{"p": "pa", "faced": 30, "absorbed": 3}, {"p": "pb", "faced": 250, "absorbed": 50},
                     {"p": "pc", "faced": 250, "absorbed": 100}],
    "usual_aims": [{"p": PA, "hist": json.dumps(hist_of(b3=20))}]}


def ranked_answer(rp, db):
    """A ranked 1v1 set's answer with stats=1, by the module `rp`."""
    with pytest.MonkeyPatch.context() as m:
        m.setattr(main, "_rplay", rp)
        return sr._call(db, A, series=sr.SERIES, stats="1")


def usual_reads(db):
    """The names of the ranges' statements that `db` was asked, in order."""
    names = {norm(s): n for n, s in report_play.RPLAY_STATEMENTS.items() if n.startswith("usual_")}
    return [names[s] for s, _ in db.statements if s in names]


class NoGames(sr.FakeDb):
    """The scripted session when the first of the ranges' statements fails."""
    tries = 0

    async def execute(self, stmt, params=None):
        if norm(stmt) == norm(report_play.RPLAY_STATEMENTS["usual_games"]):
            self.tries += 1
            raise RuntimeError("no such column")
        return await super().execute(stmt, params)


def check_usual_two_kinds(rp):
    """`usual` is over single games of 20 shots or more, `blk_normal` over players of 200 or more."""
    aim_normal._AN_CACHE.clear()
    with pytest.MonkeyPatch.context() as m:
        m.setattr(aim_normal, "AN_MIN_PLAYERS", 1)
        env = ranked_answer(rp, sr.FakeDb(play_usual=USUAL_ROWS))
    one, over = env["usual"], env["blk_normal"]
    assert set(one) == {"days", "partial"} | set(RANGES)
    assert {k: (one[k]["state"], one[k]["players"], one[k]["games"], one[k]["min_count"]) for k in RANGES} == {
        "hit_share": ("ok", 2, 2, 20), "block_share": ("ok", 3, 3, 20), "aim_middle_mrad": ("ok", 1, 1, 20),
        "ping_ms": ("ok", 1, 1, 0)}                       # a stored ping of 0 is no measured ping
    assert one["block_share"]["p50"] == 0.2 and one["aim_middle_mrad"]["consts_version"] == 1
    assert (over.get("state"), over.get("players"), over.get("min_faced")) == ("ok", 2, 200), \
        "the blocks' range over players is not the tab's"


def check_usual_held(rp):
    aim_normal._AN_CACHE.clear()
    first, second = sr.FakeDb(), sr.FakeDb()
    a, b = ranked_answer(rp, first), ranked_answer(rp, second)
    assert usual_reads(first) == ["usual_games", "usual_blocks", "usual_aims"]
    assert usual_reads(second) == [], "held ranges were read again"
    assert (a["usual"], a["blk_normal"]) == (b["usual"], b["blk_normal"])


def check_usual_failed(rp):
    """A range that cannot be read says so, costs nothing else, and is not tried again before a minute."""
    aim_normal._AN_CACHE.clear()
    clock = [100.0]
    with pytest.MonkeyPatch.context() as m:
        m.setattr(aim_normal, "_an_clock", lambda: clock[0])
        dbs = [NoGames(), NoGames(), NoGames()]
        env = ranked_answer(rp, dbs[0])
        assert [env["usual"][k]["reason"] for k in RANGES] == ["not_read"] * 4
        assert (env["blk_normal"]["state"], env["blk_normal"]["reason"]) == ("missing", "not_read")
        assert env["aim_normal"] == no_band("few_players", 0)
        assert all(g["blk"][0]["state"] == "ok" for g in env["games"])
        ranked_answer(rp, dbs[1])
        assert dbs[1].tries == 0, "a range that failed was tried again at once"
        clock[0] += 61
        ranked_answer(rp, dbs[2])
        assert dbs[2].tries == 1


def check_usual_together(rp):
    """The range over players can grow old first, for the play page may have read it earlier."""
    aim_normal._AN_CACHE.clear()
    assert ranked_answer(rp, sr.FakeDb())["blk_normal"]["reason"] == "few_players"
    del aim_normal._AN_CACHE[report_play._rplay_pl.PL_USUAL_HELD]
    assert ranked_answer(rp, sr.FakeDb())["blk_normal"]["reason"] == "few_players", \
        "the range over players was lost while the ranges over single games were held"


def check_usual_time(rp):
    """The band's statement gets two seconds, and each of the ranges' what is left of another two; the page's own
    five are put back after either."""
    aim_normal._AN_CACHE.clear()
    db = sr.FakeDb()
    db.info = {}
    with pytest.MonkeyPatch.context() as m:
        m.setattr(report_play._rplay_pl._pl_cp, "_cp_clock", lambda: 50.0)
        ranked_answer(rp, db)
    limits = [p["ms"] for s, p in db.statements if s == norm(report_play._rplay_pl.PL_LIMIT_SQL)]
    assert limits[:2] == ["2000", "5000"], "a report may wait longer than its time for the band"
    assert limits[2:] == ["2000", "2000", "2000", "5000"], "a report may wait longer than its time for the ranges"
    assert db.info == {}, "the ranges' deadline was left on the session"


def check_attach(rp):
    """Newest first; the first game that does not fit stops the walk; no game
    is dropped; with no room for the omit forms the body comes back as it was."""
    wire = main._report_wire_bytes
    plain = {"games": [{"match_id": "g%d" % i, "pstats": [i]} for i in range(3)], "pstats_v": 2}
    whole = {"g%d" % i: {"blk": [{"id": A, "state": "ok", "used": 1, "pad": "x" * 200}],
                         "aim2": [{"id": A, "state": "ok", "pad": "y" * 200}]} for i in range(3)}

    def run(room):
        env = json.loads(json.dumps(plain))
        top = wire(plain) + room
        out = rp.rplay_attach_parts(env, json.loads(json.dumps(whole)), {"aim_edges": [1]},
                                    max_bytes=top, wire_bytes=wire)
        assert wire(out) <= top, "the parts went over the bound"
        assert [g["match_id"] for g in out["games"]] == ["g0", "g1", "g2"], "a game was dropped for the parts"
        assert [g["pstats"] for g in out["games"]] == [[0], [1], [2]]
        return out
    assert run(20) == plain
    states = [[g[k][0]["state"] for k in ("blk", "aim2")] for g in run(1300)["games"]]
    assert states == [["omit", "omit"], ["ok", "ok"], ["ok", "ok"]]
    full = run(5000)
    assert all(g["blk"] == whole[g["match_id"]]["blk"] for g in full["games"]) and full["aim_edges"] == [1]


# (check, the line changed, what it becomes, the reason the check gives)
MUTANTS = [
    (check_null_counter, 'rplay_int(totals.get("blocks")), ', 'rplay_int(totals.get("blocks", 0)), ',
     "a NULL counter was given a number"),
    (check_used_zero_is_none, '("ok" if used else "none"), used', '"ok", used', "no block used does not read none"),
    (check_own_seat_only, '(facts.get("seat") or {}).get(pid) if ranked',
     'next(iter((facts.get("seat") or {}).values()), None) if ranked', "a player was given the other player's record"),
    (check_newest_record, 'first = seat is not None and seat not in f["seat"]', "first = seat is not None",
     "an older record of the same seat was used"),
    (check_hit_zero_is_none, '"ok" if imp[0] else "none"', '"ok"', "no shot arrived does not read none"),
    (check_purged_lists, 'seat["echo"] if seat and not seat["purged"] else None',
     'seat["echo"] if seat and not seat["purged"] else 0', "removed lists were given an Echo count"),
    (check_cut_list, 'rplay_int(row["blk_omit"]) == 0', 'rplay_int(row["blk_omit"]) is not None',
     "a list that left entries out was counted as whole"),
    (check_contract_keys, '    out["card_state"], out["card_why"] = ',
     '    out["unpair"] = 0\n    out["card_state"], out["card_why"] = ', "a key that is not in the contract: ['unpair']"),
    (check_other_modes, '''        out.update(rplay_missing("hit_state", _rplay_pw.pw_record(
            came=seat is not None, sibling=sibling, **known)))
''', '        out["hit_state"], out["faced"] = "none", 0\n', "a mode that records nothing was given a value"),
    (check_refused, '"own_refused") if rec else None', '"own_refused") if rec and not combat.get("purged") else None',
     "a purged record's stored refused count was hidden"),
    (check_deleted, "if not pstats_live_id(name):", "if False:", "a deleted account's part carries more than states"),
    (check_aim_own_record, 'ranked and str(r["seat"]) == pid', 'ranked and str(r["other"]) == pid',
     "an aim part is not from that player's own record"),
    (check_aim_own_record, 'rplay_int(rec.get("consts"))', "rplay_consts_version()",
     "an aim part does not name its own measurement version"),
    (check_aim_none, 'out["state"], out["n"] = "none", 0', 'out["state"], out["n"] = "ok", 0',
     "no volley does not read none"),
    (check_middle, "an_hist_bound(hist, 0.8)", "an_hist_bound(hist, 0.5)",
     "p80 is not the error that four in five lie within"),
    (check_middle, "return round(lo + (hi - lo) * (want - seen) / n, 1)", "return hi",
     "the middle aim error is not read inside its bin"),
    (check_partial, " or an_aim_lost(caps, lost):", ":", "a part of a game was shown as the game"),
    (check_spread, "return xs[(len(xs) - 1) // 2] if xs else None", "return xs[-1] if xs else None",
     "the spread is not the lower middle"),
    (check_spread_of_a_part, "return None if rows and an_count(left_out) != 0 else [", "return [",
     "the spread of a cut list was given as the game's"),
    # play_why.py's rules
    (check_why_mode, "    if not ranked:\n", "    if False:\n", "WORD-MODE"),
    (check_why_gone, 'return "gone" if purged else None', "return None", "WORD-GONE"),
    (check_why_nomod, 'return "nomod" if never else None', "return None", "WORD-NOMOD"),
    (check_why_counter_nomod, 'return "nomod" if never and build is None and not record else None', "return None",
     "COUNTER-NOMOD"),
    (check_why_old, 'return "old" if build < PW_FIRST_BUILD else "lost"', 'return "lost"', "WORD-OLD"),
    (check_why_lost, 'return "old" if build < PW_FIRST_BUILD else "lost"',
     'return "old" if build < PW_FIRST_BUILD else None', "WORD-LOST"),
    (check_why_lost_sibling, "    if sibling:\n", "    if False:\n", "the player's other record is stored"),
    (check_why_unread, "came and seat_read", "came", "a seat record that was not read was called lost"),
    (check_why_unattached, "    came = combat is not None or combat_stored\n", "    came = combat is not None\n",
     "a combat record that is stored was called lost"),
    (check_why_unattached, 'p1: bool(r["p1_combat"])', 'p1: bool(r["p2_combat"])',
     "a combat record that is stored was called lost"),
    (check_why_unattached, '"came": combat is not None or combat_stored', '"came": combat is not None',
     "an aim that is stored was called lost"),
    (check_why_unattached, "pw_record(**known), partial=combat is not None", 'pw_record(**known), partial=known["came"]',
     "a record that was not read was called partial"),
    (check_why_unattached, "partial=combat is not None and (aim is None or spreads is None)",
     'partial=known["came"] and (aim is None or spreads is None)', "a record that was not read was called partial"),
    (check_spread_of_a_part, "partial=combat is not None and (aim is None or spreads is None)",
     "partial=combat is not None and aim is None", "a cut list was not called a part"),
    (check_why_unattached_sibling, "sibling = came and seat_read", "sibling = combat is not None and seat_read",
     "the stored combat record says nothing of the seat record"),
    (check_why_unattached_sibling, "record=seat is not None or came", "record=seat is not None or combat is not None",
     "an account whose record is stored was called one without the mod"),
    (check_why_counter_lost, "    if own_volleys:\n", "    if False:\n", "COUNTER-LOST"),
    (check_why_order, "    if sibling:\n", "    if sibling and build is None:\n", "the words' order"),
    # aim_normal.py's band
    (check_band_players, "    if len(mids) < max(1, AN_MIN_PLAYERS):\n", "    if not mids:\n",
     "a band under its number of players"),
    (check_band_volleys, "if sum(h) >= max(1, AN_MIN_VOLLEYS)]", "if sum(h) >= 1]",
     "a player under the number of volleys is in the band"),
    # the usual ranges
    (check_usual_two_kinds, "dict(blocks[1]) if blocks", "dict(blocks[2]) if blocks",
     "the blocks' range over players is not the tab's"),
    (check_usual_held, '    if one and not blocks and one[1]["block_share"]["reason"] != "not_read":\n', "    if one:\n",
     "held ranges were read again"),
    (check_usual_failed, ' and one[1]["block_share"]["reason"] != "not_read":', ":",
     "a range that failed was tried again at once"),
    (check_usual_together, "_rplay_an._AN_CACHE.pop(_rplay_pl.PL_ONE_HELD, None)", "pass",
     "the range over players was lost"),
    (check_usual_time, "    if isinstance(info, dict):                 #", "    if False:     #",
     "a report may wait longer than its time for the band"),
    (check_usual_time, "limited=True)", "limited=False)", "a report may wait longer than its time for the band"),
    (check_usual_time, "    with rplay_time(db):\n        usual = ", "    if True:\n        usual = ",
     "a report may wait longer than its time for the ranges"),
    (check_usual_time, "info.pop(_rplay_pl", "info.get(_rplay_pl", "the ranges' deadline was left on the session"),
    (check_attach, "        if size + grow > max_bytes:\n", "        if False:\n", "the parts went over the bound"),
]
CHECKS = [v for k, v in sorted(globals().items()) if k.startswith("check_")]


@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__)
def test_rule(check):
    check(report_play)


@pytest.mark.parametrize("check, old, new, reason", MUTANTS,
                         ids=["%02d-%s" % (i, m[0].__name__) for i, m in enumerate(MUTANTS)])
def test_rule_mutant_reds(check, old, new, reason):
    bad = mutated(old, new)
    with pytest.raises(AssertionError, match=re.escape(reason)):
        check(bad)


def test_the_edges_are_the_clients_sixteen():
    assert list(aim_normal.AN_EDGES) == EDGES


def test_rows_the_rules_cannot_read_are_missing_and_raise_nothing():
    """A stored record that lacks a key, or holds another shape, costs only
    the value it would have given."""
    for rec in ({}, {"a1s": [1] * 15}, {"a1s": "x", "a1sum": 3, "b5_tot": [], "gun_s": [[1]], "tot_s": None}, None):
        got = parts(report_play, records=[{"seat": PA, "other": PB, "rec": rec, "purged": False}])
        assert got["blk"][0]["ref_state"] == "missing"
        assert (got["aim2"][0]["state"], got["aim2"][0]["reason"]) == ("missing", "record_partial")
    row = dict(fact_row(seat=PA), imp="[3]", blk_sent="not json", blk_omit=None)
    p = blk(report_play, rows=[row])
    assert p["hit_state"] == "missing" and p["echo_state"] == "missing"
    assert not BLK_NUMBERS & set(p) and "hit_why" not in p, "the record is stored, so no word is true"

# -- the route -------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def world(monkeypatch):
    """Sessions pass, the band's memory is empty, no combat record is stored."""
    async def _ok(request, steam_id, db):
        return steam_id in (sr.CALLER, sr.OPP, sr.BROADCAST)

    async def _none(db, match_ids):
        return {}
    aim_normal._AN_CACHE.clear()
    monkeypatch.setattr(main, "_strict_steam_session_ok", _ok)
    monkeypatch.setattr(main, "_pstats_reader", lambda: (_none, main._cpe.player_block_aim))
    yield
    aim_normal._AN_CACHE.clear()


def plant_records(monkeypatch, by_match):
    async def load(db, match_ids):
        return {m: by_match[m] for m in match_ids if m in by_match}
    monkeypatch.setattr(main, "_pstats_reader", lambda: (load, main._cpe.player_block_aim))


def seat_row(seat, imp, sent=(), omit="0", purged=False, other_build=""):
    return {"seat_player_id": seat, "imp": json.dumps(imp), "blk_sent": json.dumps([list(e) for e in sent]),
            "blk_omit": omit, "other_build": other_build, "lists_purged_at": PURGED_AT if purged else None}


def games_of(n, **over):
    out = []
    for i in range(n):
        m = sr.match_row(str(sr.uuid.uuid4()), PA, PB, minute=5 * i, series_id=sr.SERIES)
        m.update(over)
        out.append(m)
    return out


def test_acceptance_four_ranked_games(monkeypatch):
    """The brief's acceptance, in one answer: (1) counters NULL and no record;
    (2) no block used, nothing absorbed; (3) five used, none took a shot, 11
    arrived; (4) no block used, but one absorbed."""
    ms = games_of(4)
    for m, (used, ok) in zip(ms, ((None, None), (0, 0), (5, 0), (0, 0))):
        m.update(p1_blocks_activated=used, p1_blocks_successful=ok)
    seats = {ms[1]["id"]: [seat_row(PA, [6, 0, 6])], ms[2]["id"]: [seat_row(PA, [11, 0, 11])],
             ms[3]["id"]: [seat_row(PA, [7, 1, 6])]}
    env = sr._call(sr.FakeDb(matches=ms, play_seats=seats), A, series=sr.SERIES, stats="1")
    got = [g["blk"][0] for g in env["games"]]
    assert [p["id"] for p in got] == [A] * 4
    pick = [{k: p[k] for k in ("state", "used", "ok", "hit_state", "faced", "absorbed") if k in p} for p in got]
    assert pick == [
        {"state": "missing", "hit_state": "missing"},
        {"state": "none", "used": 0, "ok": 0, "hit_state": "ok", "faced": 6, "absorbed": 0},
        {"state": "ok", "used": 5, "ok": 0, "hit_state": "ok", "faced": 11, "absorbed": 0},
        {"state": "none", "used": 0, "ok": 0, "hit_state": "ok", "faced": 7, "absorbed": 1}]
    assert env["aim_edges"] == EDGES and env["aim_normal"] == no_band("few_players", 0)


NEW_TOP, NEW_GAME = ("aim_edges", "aim_normal", "blk_normal", "usual"), ("blk", "aim2")


def without_parts(env):
    out = json.loads(json.dumps(env, default=str))
    for k in NEW_TOP + ("pstats_v",):
        out.pop(k, None)
    for g in out["games"]:
        for k in NEW_GAME + ("pstats",):
            g.pop(k, None)
    return out


def check_plain_body(call):
    env = call()
    assert not set(NEW_TOP) & set(env) and not any(set(NEW_GAME) & set(g) for g in env["games"]), \
        "a body asked without the word holds the new parts"


def test_without_the_word_nothing_is_added_and_with_it_nothing_else_moves(monkeypatch):
    for sel in ({"series": sr.SERIES}, {"session": sr.SESSION}, {"match": sr.TM1}, {"lobby": sr.FFA1}):
        plain = sr._call(sr.FakeDb(), A, **sel)
        check_plain_body(lambda: plain)
        asked = sr._call(sr.FakeDb(), A, stats="1", **sel)
        assert without_parts(asked) == json.loads(json.dumps(plain, default=str)), sel
        assert all([p["id"] for p in g["blk"]] and {p["id"] for p in g["blk"]} == set(g["scores"])
                   for g in asked["games"]), ("one block part per player of the game", sel)
    real = main._report_pstats_fit

    async def always(db, stats, *rest):
        return await real(db, "1", *rest)
    monkeypatch.setattr(main, "_report_pstats_fit", always)
    with pytest.raises(AssertionError, match="a body asked without the word holds the new parts"):
        check_plain_body(lambda: sr._call(sr.FakeDb(), A, series=sr.SERIES))


class LoaderDb(sr.FakeDb):
    """The scripted session with an answer for the combat loader's statement."""
    async def execute(self, stmt, params=None):
        if norm(stmt) == norm(main._REPORT_COMBAT_RECORDS_SQL):
            self.statements.append((norm(stmt), params))
            return sr._Res([])
        return await super().execute(stmt, params)


def norm(sql):
    return " ".join(str(sql).split())


def added_statements(n):
    """The statements stats=1 adds over n ranked games."""
    ms = games_of(n)
    runs = []
    for extra in ({}, {"stats": "1"}):
        aim_normal._AN_CACHE.clear()
        db = LoaderDb(matches=ms)
        env = sr._call(db, A, series=sr.SERIES, **extra)
        assert len(env["games"]) == n
        runs.append([s for s, _ in db.statements])
    plain, asked = runs
    assert asked[:len(plain)] == plain
    return asked[len(plain):]


def check_added_statements():
    """Three, the seats' after its own limits, and while they are not held the band's and the ranges' three, each after
    its own time limit, and the limit put back after either. added_statements() empties the memory before each call."""
    pl = report_play._rplay_pl
    want = [norm(s) for s in (main._REPORT_ROSTER_SQL, main._REPORT_COMBAT_RECORDS_SQL,
                              main._rplay.RPLAY_LIMITS_SQL, main._rplay.RPLAY_SEATS_SQL,
                              pl.PL_LIMIT_SQL, aim_normal.AN_SQL, pl.PL_LIMIT_SQL,
                              pl.PL_LIMIT_SQL, pl.PL_ONE_GAMES_SQL, pl.PL_LIMIT_SQL, pl.PL_USUAL_SQL,
                              pl.PL_LIMIT_SQL, pl.PL_ONE_AIM_SQL, pl.PL_LIMIT_SQL)]
    assert added_statements(1) == want
    assert added_statements(24) == want, "the number of statements grows with the number of games"


def test_the_same_statements_at_one_game_and_at_24(monkeypatch):
    monkeypatch.setattr(main, "_pstats_reader",
                        lambda: (main._cpe.combat_records_for_matches, main._cpe.player_block_aim))
    check_added_statements()
    bad = mutated('''        facts = rplay_facts(await rplay_rows(db, RPLAY_SEATS_SQL, {
            "rp_ids": kept[:RPLAY_MATCHES_MAX], "rp_n": RPLAY_MATCHES_MAX * 4}))
''', '''        for one in kept:
            facts.update(rplay_facts(await rplay_rows(db, RPLAY_SEATS_SQL, {"rp_ids": [one], "rp_n": 4})))
''')
    monkeypatch.setattr(main, "_rplay", bad)
    with pytest.raises(AssertionError, match="grows with the number of games"):
        check_added_statements()


def test_the_band_is_served_from_memory_and_read_again_when_it_is_old(monkeypatch):
    monkeypatch.setattr(aim_normal, "AN_MIN_PLAYERS", 3)
    monkeypatch.setattr(aim_normal, "AN_MIN_VOLLEYS", 10)
    clock = [100.0]
    monkeypatch.setattr(aim_normal, "_an_clock", lambda: clock[0])

    def reads():
        db = sr.FakeDb(play_band=[{"h": h} for h in THREE])
        assert sr._call(db, A, series=sr.SERIES, stats="1")["aim_normal"] == THREE_BAND
        return db.count("FROM combat_player_daily d")
    assert [reads(), reads()] == [1, 0]
    clock[0] += 601                                         # ten minutes and a second
    assert reads() == 1, "an old band was served"


def test_a_casual_set_reads_the_seats_once_and_says_nomod_only_where_it_is_proved():
    db = sr.FakeDb(play_never={PB})
    ms = [dict(m, p2_blocks_activated=None, p2_blocks_successful=None) for m in db.matches]
    db.matches = ms
    env = sr._call(db, A, session=sr.SESSION, stats="1")
    assert not set(NEW_TOP) & set(env) and db.count("FROM matches rpm") == 1
    assert db.count("FROM combat_player_daily d") == 0 and usual_reads(db) == []
    for g in env["games"]:
        a, b = g["blk"]
        assert "aim2" not in g and a["state"] == "ok" and "why" not in a
        assert (b["state"], b["why"], b["hit_why"]) == ("missing", "nomod", "mode")


def test_a_failing_statement_costs_its_values_and_nothing_else(monkeypatch, capsys):
    """Released clients read the same answer: when a new statement fails, the
    rest of the body, `pstats` included, is what it was."""
    whole = sr._call(sr.FakeDb(), A, series=sr.SERIES, stats="1")
    aim_normal._AN_CACHE.clear()
    assert "[RPLAY-UNREAD]" not in capsys.readouterr().out, "control: every statement was answered"

    class Failing(sr.FakeDb):
        async def execute(self, stmt, params=None):
            if "FROM matches rpm" in str(stmt) or "combat_player_daily" in str(stmt):
                raise RuntimeError("no such column")
            return await super().execute(stmt, params)
    env = sr._call(Failing(), A, series=sr.SERIES, stats="1")
    assert [g["pstats"] for g in env["games"]] == [g["pstats"] for g in whole["games"]]
    assert without_parts(env) == without_parts(whole)
    for g in env["games"]:
        for p in g["blk"]:
            assert p["state"] == "ok" and p["hit_state"] == "missing" and "hit_why" not in p
    assert env["aim_normal"] == no_band("not_read", None) and 1 not in aim_normal._AN_CACHE, "a failed read was kept"
    assert (env["usual"], env["blk_normal"]) == (whole["usual"], whole["blk_normal"])
    lines = [ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("[RPLAY-UNREAD]")]
    assert lines == ["[RPLAY-UNREAD] seats: RuntimeError", "[RPLAY-UNREAD] band: RuntimeError"]


def ranked_worst():
    db = sr._worst_1v1_world()
    for m in db.matches:
        m["is_ranked"] = True
    return db


def check_games_kept(plain, asked):
    assert [g["match_id"] for g in asked["games"]] == [g["match_id"] for g in plain["games"]], \
        "the new parts cost a game"
    assert sr._wire_bytes(asked) <= main._REPORT_MAX_BYTES
    states = [g["blk"][0]["state"] for g in asked["games"]]
    assert states == sorted(states, key=lambda s: s != "omit"), "omit stands only on the oldest games"
    return states


def test_a_game_that_does_not_fit_says_omit_and_no_game_is_dropped(monkeypatch):
    world_ = ranked_worst()
    plain = sr._call(world_, A, session=sr.BIG_SESSION)
    roomy = sr._call(world_, A, session=sr.BIG_SESSION, stats="1")
    assert "omit" not in check_games_kept(plain, roomy), "control: at the real bound every game has its parts"
    small = len(plain["games"])
    omit_size = 0
    for g in roomy["games"]:            # the size of the answer with every new part in its omit form
        forms = report_play.rplay_omit_form({k: g[k] for k in NEW_GAME})
        omit_size += sum(sr._wire_bytes(g[k]) - sr._wire_bytes(forms[k]) for k in NEW_GAME)
    monkeypatch.setattr(main, "_REPORT_MAX_BYTES", sr._wire_bytes(roomy) - omit_size + 1500)
    tight = sr._call(world_, A, session=sr.BIG_SESSION, stats="1")
    states = check_games_kept(plain, tight)
    assert 0 < states.count("omit") < small and states[-1] != "omit", states

    real = main._report_pstats_fit

    async def before(db, stats, viewer, reader, cpid, mode, games, broadcast, env):
        with pytest.MonkeyPatch.context() as m:
            m.setattr(main, "_REPORT_MAX_BYTES", 10 ** 9)
            env = await real(db, stats, viewer, reader, cpid, mode, games, broadcast, env)
        return main._report_fit(env)
    monkeypatch.setattr(main, "_report_pstats_fit", before)
    with pytest.raises(AssertionError, match="the new parts cost a game"):
        check_games_kept(plain, sr._call(world_, A, session=sr.BIG_SESSION, stats="1"))


def check_first_sample():
    def timelines(prefix):
        m = sr.match_row(sr.M1, PA, PB, minute=0, series_id=sr.SERIES)
        m["p1_block_timeline"] = prefix + m["p1_block_timeline"]
        return sr._call(sr.FakeDb(matches=[m]), A, series=sr.SERIES)["games"][0]["timelines"]
    assert timelines("v2|") == timelines(""), "the form mark cost a block sample"


def test_the_first_block_sample_survives_the_form_mark(monkeypatch):
    check_first_sample()
    src = inspect.getsource(main._report_samples)
    assert src.count('csv.removeprefix("v2|").split') == 1
    ns = {}
    exec(compile(src.replace('csv.removeprefix("v2|").split', "csv.split"), "samples_mutant", "exec"),
         main.__dict__, ns)
    monkeypatch.setattr(main, "_report_samples", ns["_report_samples"])
    with pytest.raises(AssertionError, match="the form mark cost a block sample"):
        check_first_sample()


def test_the_room_key_is_compared_and_never_leaves_the_server():
    sql = norm(report_play.RPLAY_SEATS_SQL)
    head, rest = sql.split(" FROM ", 1)
    for word in ("photon_room", "attach_key", "room", "steam_id", "*"):
        assert word not in head, word
    assert sql.count("photon_room_id") == 3
    for record in ("rpe", "rpc1", "rpc2"):          # the seat record, and each player's combat record
        assert "%s.attach_key = rpm.photon_room_id" % record in rest, record
    assert "steam_id" not in aim_normal.AN_SQL
    db = sr.FakeDb(play_seats={sr.M1: [seat_row(PA, [6, 0, 6])]})
    env = sr._call(db, A, series=sr.SERIES, stats="1")
    assert sr.ROOM_SECRET in json.dumps(db.matches, default=str) and sr._no_room_leak(env)


def test_the_statements_are_named_to_the_health_probe():
    assert main._REPORT_PLAY_STATEMENTS is report_play.RPLAY_STATEMENTS
    assert main._SESSION_REPORT_NAMED["_REPORT_PLAY_STATEMENTS"] is main._REPORT_PLAY_STATEMENTS
    pl = report_play._rplay_pl
    assert report_play.RPLAY_STATEMENTS == {
        "seats": report_play.RPLAY_SEATS_SQL, "band": aim_normal.AN_SQL, "usual_games": pl.PL_ONE_GAMES_SQL,
        "usual_blocks": pl.PL_USUAL_SQL, "usual_aims": pl.PL_ONE_AIM_SQL}
    for sql in (pl.PL_LIMIT_SQL, report_play.RPLAY_LIMITS_SQL):
        assert " FROM " not in norm(sql), "a statement that is not named reads no row"
    for sql in report_play.RPLAY_STATEMENTS.values():
        assert sql in main._SESSION_REPORT_STATEMENTS and "EXISTS (" + sql + ")" in main._SESSION_REPORT_PROBE
        assert "LATERAL" not in sql.upper()
    assert {"rp_ids", "rp_n", "an_cv", "an_today", "an_days", "an_least", "an_lim", "since", "now", "lim", "cv", "d0",
            "d1"} <= set(main._SESSION_REPORT_BINDS)

"""The one reader of a player's block timing events and aim numbers (R17):
the matching rule's planted cases, the two lanes, only_met, the record
states, the reaction bit, the bounds, and that it holds nothing admin-only.
Seats and stamps are invented."""

import ast
import asyncio
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.join(HERE, "..", "api")
sys.path.insert(0, API)
sys.path.insert(0, HERE)

import combat_evidence_fixtures as cfx  # noqa: E402
import combat_measures as cm  # noqa: E402
import combat_player_events as cpe  # noqa: E402

P, Q = "seat-p", "seat-q"


def press(tb, press_off=0, open_off=0, length=300):
    return cfx.named_row("b5_s", tb=tb, press=press_off, open=open_off, len=length)


def contact(tc, pid=1, cord=0):
    return cfx.named_row("b5_c", pid=pid, cord=cord, tc=tc, since_c=-1, own_since=-2)


def rec_with(presses=(), contacts=(), rx=True, **omit):
    r = cfx.empty_record()
    r["b5_s"] = list(presses)
    r["b5_c"] = list(contacts)
    if rx:
        r["caps"] |= cm.CAPS_RX
    for k, v in omit.items():
        r["omit"][k] = v
    return r


def records(rec_p, rec_q=None):
    out = [{"seat": P, "other": Q, "rec": rec_p, "purged": False}]
    if rec_q is not None:
        out.append({"seat": Q, "other": P, "rec": rec_q, "purged": False})
    return out


def test_a_press_just_before_a_contact_matches_with_a_negative_offset_and_is_active():
    got = cpe.player_block_aim(records(rec_with([press(1000)], [contact(1050)])), P)
    assert got["presses"] == [{"offset_ms": -50, "active": True, "contacts": 1}]
    assert got["contacts"]["active"] == 1 and got["contacts"]["no_press"] == 0


def test_a_press_just_after_a_contact_matches_right_of_zero_and_is_not_active():
    got = cpe.player_block_aim(records(rec_with([press(1100)], [contact(1050)])), P)
    assert got["presses"] == [{"offset_ms": 50, "active": False, "contacts": 1}]


def test_two_presses_around_one_contact_the_nearer_wins_and_the_other_met_no_shot():
    got = cpe.player_block_aim(records(rec_with([press(900), press(1080)], [contact(1050)])), P)
    assert [p["offset_ms"] for p in got["presses"]] == [30]
    assert got["no_shot"] == [{"start": 900}]


def test_a_tie_goes_to_the_earlier_press():
    got = cpe.player_block_aim(records(rec_with([press(1100), press(1000)], [contact(1050)])), P)
    assert [p["offset_ms"] for p in got["presses"]] == [-50]


def test_a_contact_with_no_press_in_reach_is_counted():
    got = cpe.player_block_aim(records(rec_with([press(100, length=50)], [contact(1050)])), P)
    assert got["presses"] == [] and got["contacts"]["no_press"] == 1
    assert got["no_shot"] == [{"start": 100}]


def test_a_press_with_an_unmeasured_window_never_matches():
    got = cpe.player_block_aim(records(rec_with([press(1000, length=-1)], [contact(1050)])), P)
    assert got["presses"] == [] and got["contacts"]["no_press"] == 1


def test_the_reach_is_the_presses_own_window_length():
    assert cpe.match_presses([(1000, 1000, 49)], [1050]) == [None]
    assert cpe.match_presses([(1000, 1000, 50)], [1050]) == [0]


def test_stamps_wrap_on_the_thirty_two_bit_clock():
    top = 2 ** 31 - 10
    got = cpe.player_block_aim(records(rec_with([press(top)], [contact(cm.wrap(top + 30))])), P)
    assert got["presses"][0]["offset_ms"] == -30


def test_only_met_drops_presses_with_no_shot_from_every_number():
    rs = records(rec_with([press(900), press(1080)], [contact(1050)]))
    assert "no_shot" not in cpe.player_block_aim(rs, P, only_met=True)
    assert cpe.player_block_aim(rs, P, only_met=True)["presses"] == \
        cpe.player_block_aim(rs, P)["presses"]


def test_self_reads_only_the_subjects_own_record():
    mine = rec_with([press(1000)], [contact(1050)])
    theirs = rec_with([press(5000)], [contact(5050), contact(6000)])
    got = cpe.player_block_aim(records(mine, theirs), P)
    assert got["contacts"]["listed"] == 1


def test_the_other_lane_reads_the_other_records_copy_and_hits():
    copy = cfx.named_row("b5_o", tb=2000, open_c=0, len_c=300)
    hit = cfx.named_row("b5_h", stamp=2040, pid=1, cord=0, since_ms=-1)
    theirs = cfx.empty_record()
    theirs["b5_o"], theirs["b5_h"] = [copy], [hit]
    got = cpe.player_block_aim(records(rec_with(), theirs), P, source="meas")
    assert got["presses"] == [{"offset_ms": -40, "active": True, "contacts": 1}]
    both = cpe.player_block_aim(records(rec_with(), theirs), P, source="both")
    assert both["meas"]["presses"] == got["presses"] and both["self"]["presses"] == []


def test_record_states_absent_and_purged():
    assert cpe.player_block_aim([], P)["record"] == "absent"
    rs = records(rec_with())
    rs[0]["purged"] = True
    assert cpe.player_block_aim(rs, P)["record"] == "purged"


def test_cut_names_a_cut_press_or_contact_list():
    assert cpe.player_block_aim(records(rec_with(b5_c=2)), P)["cut"] is True
    assert cpe.player_block_aim(records(rec_with()), P)["cut"] is False


def test_cut_is_said_when_more_presses_met_a_shot_than_are_listed():
    def met(n):
        at = [1000 * (i + 1) for i in range(n)]
        rec = rec_with([press(t) for t in at], [contact(t + 50) for t in at])
        return cpe.player_block_aim(records(rec), P)
    full, over = met(cpe.PRESSES_MAX), met(cpe.PRESSES_MAX + 1)
    assert (len(full["presses"]), full["cut"]) == (cpe.PRESSES_MAX, False)
    assert (len(over["presses"]), over["cut"]) == (cpe.PRESSES_MAX, True)
    assert over["contacts"]["active"] == cpe.PRESSES_MAX + 1


def test_without_the_reaction_bit_the_reactions_are_not_collected_and_show_no_rows():
    r = rec_with(rx=False)
    r["rx_s"] = [cfx.named_row("rx_s", onset=10, aim_on=100, first=200, err=5)]
    got = cpe.player_block_aim(records(r), P)["aim"]["reaction"]
    assert got == {"collected": False, "omitted": 0, "rows": []}


def test_reaction_rows_say_not_reached_as_none():
    r = rec_with()
    r["rx_s"] = [cfx.named_row("rx_s", onset=10, aim_on=-1, first=250, err=7)]
    rows = cpe.player_block_aim(records(r), P)["aim"]["reaction"]["rows"]
    assert rows == [{"aim_on": None, "first": 250, "err": 7}]


def test_a_cycle_whose_gun_state_is_not_known_has_no_magazine():
    """Behind a list with entries left out, and at the number that ends the count of a room's points."""
    for pt, left_out, mag in ((0, 1, 3), (1, 0, 3), (1, 1, None), (98, 0, 3), (99, 0, None)):
        r = rec_with(gun_s=left_out)
        r["gun_s"], r["sh_s"] = [cfx.gun(pt=0)], [cfx.cycle_group(0, 1, 4)]
        r["sh_s"][0][0][cm.HDR["pt"]] = pt
        (cycle,) = cpe.player_block_aim(records(r), P)["cycles"]
        assert (cycle["mag"], cycle["units"], cycle["vol"], cycle["complete"]) == (mag, 4, 4, True)
        r["sh_s"][0][1].pop()                                # one shot of the group is no longer listed
        (cycle,) = cpe.player_block_aim(records(r), P)["cycles"]
        assert (cycle["mag"], cycle["units"], cycle["vol"], cycle["complete"]) == (mag, 4, None, False)


def test_the_volley_histogram_has_sixteen_bins():
    got = cpe.player_block_aim(records(rec_with()), P)["aim"]["volley"]
    assert len(got["hist"]) == cpe.HIST_BINS == 16
    assert set(got) == {"n", "mean", "sd", "no_sight", "hist"}


def test_the_volley_numbers_are_read_from_their_own_columns():
    r = rec_with()
    r["a1sum"][list(cm.A1_SETS).index(cpe.OWN_VOLLEY_SET)] = \
        cfx.named_row("a1sum", n=7, mean=-12, sd=33, no_sight=2)
    got = cpe.player_block_aim(records(r), P)["aim"]["volley"]
    assert (got["n"], got["mean"], got["sd"], got["no_sight"]) == (7, -12, 33, 2)


def test_the_bounds():
    assert (cpe.PRESSES_MAX, cpe.REACTION_MAX, cpe.CYCLES_MAX, cpe.LOADER_MATCHES_MAX) == \
        (64, 48, 160, 24)


def test_the_reader_imports_no_rules_module_and_no_verdict_adapter():
    with open(os.path.join(API, "combat_player_events.py"), encoding="utf-8") as f:
        tree = ast.parse(f.read())
    names = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            names |= {a.name for a in n.names}
        elif isinstance(n, ast.ImportFrom):
            names.add(n.module)
    assert names <= {"__future__", "combat_measures", "json", "sqlalchemy"}
    code = ("import sys; sys.path.insert(0, %r); import combat_player_events; "
            "print(sorted(m for m in ('review_rules', 'admin_evidence_verdict', "
            "'admin_evidence') if m in sys.modules))" % API)
    out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True,
                         timeout=120)
    assert out.returncode == 0 and out.stdout.strip() == "[]"


def test_the_answer_holds_no_admin_word():
    got = repr(cpe.player_block_aim(records(rec_with([press(1000)], [contact(1050)])), P,
                                    source="both"))
    for word in ("verdict", "rule", "family", "flag", "note", "label"):
        assert word not in got


class _Db:
    def __init__(self, rows):
        self.rows, self.calls = rows, []

    async def execute(self, stmt, binds):
        self.calls.append((str(stmt), binds))

        class R:
            def __init__(s, rows):
                s._rows = rows

            def mappings(s):
                return s

            def all(s):
                return s._rows
        return R(self.rows)


def test_the_loader_groups_by_match_and_reads_with_one_bounded_statement():
    rows = [{"match_id": "m1", "seat_player_id": P, "other_player_id": Q, "payload": "{}",
             "lists_purged_at": None},
            {"match_id": "m1", "seat_player_id": Q, "other_player_id": P, "payload": {},
             "lists_purged_at": "x"}]
    db = _Db(rows)
    got = asyncio.run(cpe.combat_records_for_matches(db, ["m1"] + ["m%d" % i for i in range(40)]))
    assert list(got) == ["m1"] and [r["purged"] for r in got["m1"]] == [False, True]
    (stmt, binds), = db.calls
    assert stmt == cpe.COMBAT_RECORDS_FOR_MATCHES_SQL and len(binds["ids"]) == 24
    assert binds["n"] == 48 and " FOR " not in stmt and stmt.startswith("SELECT ")
    assert asyncio.run(cpe.combat_records_for_matches(_Db([]), [])) == {}

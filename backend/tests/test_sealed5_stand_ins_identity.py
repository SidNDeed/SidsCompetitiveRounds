"""Identity and clock measures: a census that never ran and a rate that was not
read answer None; a name that IS outside the named list is still found on a cut
list. Counts from a cut list are in test_sealed5_at_least.py. Every level here
is made up."""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import pytest  # noqa: E402

import identity_clock_fixtures as fx  # noqa: E402
import identity_clock_measures as icm  # noqa: E402
import review_measures as rm  # noqa: E402

PARAMS = {"params.ic_cad": {"window": 2}, "params.ic_point": {"rung": 1}}
OUTSIDE = rm.REGISTRY["op.ic_any_outside"].impl[0]


def _rows(rec, other=None):
    views = [{"seat": "A", "other": "B", "rec": rec}]
    if other is not None:
        views.append({"seat": "B", "other": "A", "rec": other})
    return icm.icm_subjects(views, {"release": {}, "game_files": set()})


def read(name, rec, other=None):
    entry = rm.REGISTRY[name]
    return entry.impl[0](_rows(rec, other)[entry.subject][0],
                         PARAMS.get(entry.family) if entry.family else None)


def _cut(key, **over):
    rec = fx.base_record(**over)
    rec["omit"][key] = 1
    return rec


CENSUS = {"asm_total": 40, "asm_dynamic": 2, "asm_added": 0, "asm_removed": 0, "asm_origin_other": 0,
          "hp_foreign_methods": 1, "hp_all_patched": 120,
          "asm_names": ["CompetitiveRounds", "UnityEngine"], "hp_owner_names": ["CompetitiveRounds"],
          "hp_all_owner_names": ["CompetitiveRounds", "UnboundLib"]}


@pytest.mark.parametrize("name", sorted(CENSUS))
def test_a_census_that_never_ran_says_nothing(name):
    assert read("ic.seat." + name, fx.base_record()) == CENSUS[name]
    never = fx.base_record(asm_n=[0, 0, 0, 0], asm=[], hp=[], hp_all=[0, 0, []])
    assert read("ic.seat." + name, never) is None



@pytest.mark.parametrize("name,key", [
    ("asm_names", "asm"), ("hp_owner_names", "hp"), ("rpc_names", "rpc_o")])
def test_a_cut_list_of_names_still_shows_a_name_that_is_outside(name, key):
    whole, cut = read("ic.seat." + name, fx.base_record()), read("ic.seat." + name, _cut(key))
    assert whole == cut and len(whole) > 0                       # the names it has are shown
    assert OUTSIDE(whole, whole) is False and OUTSIDE(cut, whole) is None
    assert OUTSIDE(whole, []) is True and OUTSIDE(cut, []) is True


def test_owners_beyond_the_named_ones_leave_the_answer_open():
    name = "ic.seat.hp_all_owner_names"
    more = read(name, fx.base_record(hp_all=[120, 3, ["CompetitiveRounds", "UnboundLib"]]))
    assert OUTSIDE(more, ["CompetitiveRounds", "UnboundLib"]) is None and OUTSIDE(more, []) is True
    assert OUTSIDE(read(name, fx.base_record()), ["CompetitiveRounds", "UnboundLib"]) is False


@pytest.mark.parametrize("cfg,start,end,changes", [
    ([30, 30, 30, 30, 2], 30, 30, 2), ([30, 0, 30, 0, 0], None, None, None),
    ([30, 30, 30, 30, 0], 30, 30, 0)])
def test_a_rate_that_was_not_read_is_not_known(cfg, start, end, changes):
    rec = fx.base_record(send_cfg=cfg)
    assert read("ic.seat.ser_rate_start", rec) == start
    assert read("ic.seat.ser_rate_end", rec) == end
    assert read("ic.seat.send_cfg_changes", rec) == changes



def test_a_published_frame_rate_of_nought_is_not_known():
    own, other = fx.base_record(), fx.base_record(proc=fx.PROC_B)
    name = "ic.point.seen_pub_fps"
    row = _rows(own, other)["ic.point"][0]
    assert row.seen["pub_fps"] and read(name, own, other) == row.seen["pub_fps"]
    row.seen = dict(row.seen, pub_fps=0)
    assert rm.REGISTRY[name].impl[0](row, None) is None

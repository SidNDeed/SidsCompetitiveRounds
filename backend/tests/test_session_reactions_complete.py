"""The session report draws a game's reactions from a whole list only, as its aim chart (combat_player_events._aim).

  RX1  a list that the collector marked incomplete is not drawn: the report's part has no `rx`;
  RX2  a whole one is drawn as before, also beside a mark of something else;
  RX3  a mark on the first shots alone leaves those out and keeps the times to aim."""
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(HERE, "..", "api"), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import combat_evidence_fixtures as cfx  # noqa: E402
import combat_player_events as cpe  # noqa: E402
import session_stats  # noqa: E402
from mail_watch_kit import mutant, red  # noqa: E402

P, Q = "seat-p", "seat-q"


def reactions(**marks):
    rec = cfx.empty_record()
    rec["rx_s"] = [cfx.named_row("rx_s", onset=10, aim_on=180, first=260, err=5),
                   cfx.named_row("rx_s", onset=900, aim_on=-1, first=340, err=7)]
    rec = cfx.amend(rec, **marks)
    return session_stats.pstats_game_part(
        recorded_mode=True, subject=P, records=[{"seat": P, "other": Q, "rec": rec, "purged": False}],
        build=lambda records, subject: cpe.player_block_aim(records, subject, only_met=True, source="self"))["rx"]


def scene():
    for got in (reactions(), reactions(aim=2), reactions(vol_o=1)):
        assert got == {"on": [180], "first": [260, 340]}, ("RX2", got)
    assert reactions(ray_full=1) is None, ("RX1", reactions(ray_full=1))
    assert reactions(vol_s=1) == {"on": [180], "first": []}, ("RX3", reactions(vol_s=1))


def test_reactions_are_withheld_from_an_incomplete_list():
    scene()


MUTANTS = {
    "drawn-all-the-same": ("RX1", [(" and lst not in marks", "")]),
    "first-shots-kept": ("RX3", [(' or lst + ".first" in marks', "")]),
    "withheld-for-any-mark": ("RX2", [("lst not in marks", "not marks")]),
}


@pytest.mark.parametrize("name", sorted(MUTANTS))
def test_each_rule_is_seen(monkeypatch, name):
    tag, pairs = MUTANTS[name]
    mutant(monkeypatch, cpe, "_aim", pairs)
    with red(tag):
        scene()

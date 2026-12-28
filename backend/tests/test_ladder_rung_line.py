"""A ladder rung that a ranked game reached has its line in the api's log (title_ladders).

  LL1  the line names the ladder, both tiers, the player's row, the rungs granted and the title worn now;
  LL2  a game that reaches no rung leaves none, and a rung that is missing from the shop keeps its own line."""
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(HERE, "..", "api"), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import main  # noqa: E402
import test_title_ladders as base  # noqa: E402
import title_ladders as tl  # noqa: E402
from mail_watch_kit import mutant, red  # noqa: E402

CONTROL = pytest.mark.parametrize("anchor", ["print(f\"[LADDER] {line} tier {tier_before} -> {earned}"])


def played(mp, capsys, games, missing=()):
    mp.setattr(main, "_grant_title_item", base._grant_all_but(set(missing)))
    db = base._LadderDB(sku="title_ladder_rat_1", games=games, tier=1)
    base._run(tl.record_completed_games(db, ["p1"], mode="1v1", reference_id="g1"))
    return [s for s in capsys.readouterr().out.splitlines() if s.startswith("[LADDER] ")]


def a_line(mp, capsys):
    two, three = (tl.rungs_at_tier("rat", t)[0]["sku"] for t in (2, 3))
    got = played(mp, capsys, 40)
    want = f"[LADDER] rat tier 1 -> 3 for p1 at 40: granted {[two, three]}, now wearing {three}"
    assert got == [want], ("LL1", got)


def test_a_rung_leaves_its_line(monkeypatch, capsys):
    a_line(monkeypatch, capsys)


@CONTROL
def test_without_the_print_it_is_seen(monkeypatch, capsys, anchor):
    mutant(monkeypatch, tl, "record_completed_games", [(anchor, anchor.replace("print(", "str(", 1))])
    with red("LL1"):
        a_line(monkeypatch, capsys)


def test_no_rung_no_line(monkeypatch, capsys):
    assert played(monkeypatch, capsys, 14) == [], "LL2 no rung"
    two = tl.rungs_at_tier("rat", 2)[0]["sku"]
    got = played(monkeypatch, capsys, 15, missing=[two])
    assert len(got) == 1 and "NOT granted" in got[0], ("LL2 a missing rung", got)

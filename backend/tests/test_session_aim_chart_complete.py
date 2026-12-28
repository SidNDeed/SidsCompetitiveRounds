"""The session report's aim chart is drawn from a whole count only, as the day's figures are (combat_player_events._aim).

  AC1  a set that the collector marked incomplete gives no chart: the report's part has no `aim`;
  AC2  a whole one is drawn as before, also beside a mark of something else, and from a record without marks;
  AC3  the rest of the part (the blocks) stays when the chart is withheld."""
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(HERE, "..", "api"), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import combat_evidence_fixtures as cfx  # noqa: E402
import combat_measures as cm  # noqa: E402
import combat_player_events as cpe  # noqa: E402
import session_stats  # noqa: E402
from mail_watch_kit import mutant, red  # noqa: E402

P, Q = "seat-p", "seat-q"


def part(**marks):
    """The report's part of a game whose record holds seven volleys, one block and these loss counters."""
    rec = cfx.empty_record()
    rec["a1sum"][list(cm.A1_SETS).index(cpe.OWN_VOLLEY_SET)] = cfx.named_row("a1sum", n=7, mean=-12, sd=33, no_sight=2)
    rec["b5_s"] = [cfx.named_row("b5_s", tb=1000, press=0, open=0, len=300)]
    rec["b5_c"] = [cfx.named_row("b5_c", pid=1, cord=0, tc=1050, since_c=-1, own_since=-2)]
    if marks:
        rec = cfx.amend(rec, **marks)
    return session_stats.pstats_game_part(
        recorded_mode=True, subject=P, records=[{"seat": P, "other": Q, "rec": rec, "purged": False}],
        build=lambda records, subject: cpe.player_block_aim(records, subject, only_met=True, source="self"))


def scene():
    for got in (part(), part(mask=0), part(wait=3)):
        assert got["aim"] and got["aim"]["n"] == 7, ("AC2", got)
    cut = part(aim=1)
    assert cut["aim"] is None, ("AC1", cut)
    assert cut["state"] == "ok" and cut["off"] == part()["off"] == [-50], ("AC3", cut)


def test_the_chart_is_withheld_from_an_incomplete_count():
    scene()


MUTANTS = {
    "drawn-all-the-same": ("AC1", [(' and not {"a1sum", key} & set(cm.a1_marks(rec))', "")]),
    "withheld-for-any-mark": ("AC2", [('{"a1sum", key} & set(cm.a1_marks(rec))', "cm.a1_marks(rec)")]),
}


@pytest.mark.parametrize("name", sorted(MUTANTS))
def test_each_rule_is_seen(monkeypatch, name):
    tag, pairs = MUTANTS[name]
    mutant(monkeypatch, cpe, "_aim", pairs)
    with red(tag):
        scene()

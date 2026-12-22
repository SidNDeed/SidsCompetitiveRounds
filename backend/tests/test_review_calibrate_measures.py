"""The measures each rule reads, per unit (integrator parts 4 and 5).

Part 4: every counted rule's line carries `inputs=<n>`: of the units the
rule was evaluated on (the rows of its subject), the number where EVERY
measure its `when` reads was present (not None).

Part 5: the report ends with a `measures` section: for every measure that
the `when` of at least one counted rule reads, one line with the number of
units where it was present and, when its values are numbers, the 50th, 90th,
95th and 99th percentile (nearest rank) and the maximum. A measure is read
once per unit, however many rules read it. Numbers and measure names only.

The planted card hands below carry their measure values directly (a card
hand row is its measures, card_measures.card_subjects); every value and seat
is synthetic.
"""

import asyncio
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import test_review_calibrate as base  # noqa: E402 -- the tool's own test kit (fakes, planted revision)
import review_calibrate as rc  # noqa: E402

M, V, cmp, rule = base.M, base.V, base.cmp, base._rule
ID_BOTH = "r7e5ce001"      # reads dup AND heldrej
ID_SPX = "r7e5ce002"       # reads spx (planted as words: not a number)
ID_DUP = "r7e5ce003"       # reads dup again: the dup measure is still read once per unit
DUP, HELD, SPX = "b4.hand.dup", "b4.hand.heldrej", "b4.hand.spx"


def doc():
    d = base.planted_doc()
    d["rules"] = [
        rule(ID_BOTH, "card", "card.hand",
             {"all": [cmp(M(DUP), "gt", V(0.375)), cmp(M(HELD), "gt", V(7.25))]},
             [["dup", DUP]], "both {dup}"),
        rule(ID_SPX, "card", "card.hand", {"op": "op.truth", "args": {"a": M(SPX)}},
             [["spx", SPX]], "spx {spx}"),
        rule(ID_DUP, "card", "card.hand", cmp(M(DUP), "gt", V(0.5)),
             [["dup", DUP]], "dup {dup}"),
    ]
    return d


@pytest.fixture(scope="module")
def rs(tmp_path_factory):
    root, rev = base.build_planted(tmp_path_factory.mktemp("measures"), doc())
    return rc.rr.load_dir(os.path.join(root, "rules-" + rev))


def h(dup, held, spx="w"):
    row, meta = base.hand()
    row.update({DUP: dup, HELD: held, SPX: spx})
    return row, meta


# Five hands over two games. dup present on 3 (1.0, 0.25, 3.0); heldrej on 4
# (8, 9, 2, 10); spx on 5 (words). Both dup and heldrej: hands 1, 4, 5.
GAMES = [
    [h(1.0, 8), h(None, 9)],
    [h(None, None), h(0.25, 2), h(3.0, 10)],
]


def walk(rs, games=GAMES):
    items = {"card": [("game", (base.view(*g), base.DAY0)) for g in games]}
    tally = asyncio.run(rc.calibrate_walk(rs, base.FakeFetch(items)))
    return tally, rc.calibrate_render(tally)


def line_of(lines, rid):
    got = [ln for ln in lines if ln.startswith("rule %s " % rid)]
    assert len(got) == 1, lines
    return got[0]


# -- part 4: inputs= ------------------------------------------------------------------------------

def test_inputs_counts_the_units_where_every_measure_the_rule_reads_is_present(rs):
    _t, lines = walk(rs)
    assert line_of(lines, ID_BOTH).endswith(" inputs=3"), line_of(lines, ID_BOTH)
    assert line_of(lines, ID_SPX).endswith(" inputs=5"), line_of(lines, ID_SPX)
    assert line_of(lines, ID_DUP).endswith(" inputs=3"), line_of(lines, ID_DUP)


def test_a_rule_that_never_had_its_inputs_reads_inputs_zero_beside_evaluated(rs):
    """The case the field exists for: evaluated on every game, never once
    with all its measures present."""
    tally, lines = walk(rs, [[h(None, 8), h(1.0, None)], [h(None, None)]])
    assert line_of(lines, ID_BOTH) == (
        "rule %s scope=card class=flag evaluated=2 fired=0 errors=0 inputs=0" % ID_BOTH)


# -- part 5: the measures section -------------------------------------------------------------------

def section(lines):
    i = lines.index("measures: 3")
    return lines[i + 1:i + 4]


def test_the_measures_section_gives_presence_and_percentiles_per_measure_read_once_per_unit(rs):
    _t, lines = walk(rs)
    assert section(lines) == [
        "measure %s present=3 p50=1 p90=3 p95=3 p99=3 max=3" % DUP,
        "measure %s present=4 p50=8 p90=10 p95=10 p99=10 max=10" % HELD,
        "measure %s present=5" % SPX,                  # words: presence only
    ]
    assert lines[-1] == "report end" and lines.index("measures: 3") == len(lines) - 5


def test_the_percentiles_are_nearest_rank_over_the_present_values(rs):
    _t, lines = walk(rs, [[h(float(v), float(101 - v)) for v in range(1, 101)]])
    assert section(lines)[:2] == [
        "measure %s present=100 p50=50 p90=90 p95=95 p99=99 max=100" % DUP,
        "measure %s present=100 p50=50 p90=90 p95=95 p99=99 max=100" % HELD,
    ]


def test_r1_46_the_numeric_samples_are_a_bounded_summary_and_a_thinned_one_says_so(rs):
    """r1 line 46: one game of 10000 hands, dup = 1 .. 10000 in order. The
    tally holds at most 4096 values per measure while it walks (an even
    sample: every value until 4096 are held, then every second, and so on),
    so the report sorts at most 4096 numbers per measure; the count and the
    maximum stay exact, and a thinned sample says so. The sample here is
    every fourth value (1, 5, ..., 9997: 2500 values), so the nearest-rank
    percentiles are 4997, 8997, 9497 and 9897."""
    n = 10000
    tally, lines = walk(rs, [[h(float(v), 8) for v in range(1, n + 1)]])
    assert len(tally.spread[DUP]["values"]) <= 4096, len(tally.spread[DUP]["values"])
    assert section(lines)[0] == (
        "measure %s present=10000 p50=4997 p90=8997 p95=9497 p99=9897 max=10000 sample=2500 of 10000"
        % DUP), section(lines)[0]
    assert section(lines)[1] == (
        "measure %s present=10000 p50=8 p90=8 p95=8 p99=8 max=8 sample=2500 of 10000" % HELD)
    # control: 100 values are under the bound, held whole, and the line names no sample
    _t, small = walk(rs, [[h(float(v), 8) for v in range(1, 101)]])
    assert section(small)[0] == "measure %s present=100 p50=50 p90=90 p95=95 p99=99 max=100" % DUP


def test_the_measures_section_names_no_seat_and_is_cut_marked_in_a_cut_run(rs, monkeypatch):
    tally, lines = walk(rs)
    out = "\n".join(lines)
    assert base.SEAT_P not in out and base.SEAT_Q not in out
    tally.cut = "deadline"
    cut = rc.calibrate_render(tally)
    assert "cut measures: 3" in cut and "cut measure %s present=4 p50=8 p90=10 p95=10 p99=10 max=10" % HELD in cut

"""The largest step of the time between updates, over buckets built as the client
builds them (IdentityClockCore.cs, Cadence and Cut): an update states the time
since the last one its game sent, and its gap is the time since the last one
received; the game's first update has none; a bucket is ten seconds of arrivals
and holds the lower median of each. Every rhythm here is made up."""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import pytest  # noqa: E402

import identity_clock_fixtures as ix  # noqa: E402
import identity_clock_measures as icm  # noqa: E402
import review_measures as rm  # noqa: E402

BUCKET, LONGEST, UNTIL = 10000, 100, 80000


def _median(xs):
    return sorted(xs)[(len(xs) - 1) // 2] if xs else -1


def _sent(first, lost=()):
    """Updates of a game that draws so that every other time between two of them is 33 ms and every other 50 ms:
    (arrival, stated time) from the first arrival on, without the lost ones (by their number)."""
    out, at, i = [], first, 0
    while at < UNTIL:
        if i not in lost:
            out.append((at, 50 if i % 2 else 33))
        i += 1
        at += 50 if i % 2 else 33                                # the time update i states is the time to it
    return out


def _buckets(updates):
    cells, before = {}, None
    for at, stated in updates:
        gaps, times = cells.setdefault(at // BUCKET, ([], []))
        times.append(min(stated, LONGEST))
        if before is not None:
            gaps.append(min(at - before, 1000))
        before = at
    return [[b, len(times), _median(gaps), _median(times), sum(t >= LONGEST for t in times)]
            for b, (gaps, times) in sorted(cells.items())]


def _step(rows, window):
    r = icm.icm_subjects([{"seat": "A", "other": "B", "rec": ix.base_record(cad_b=rows)}],
                         {"release": {}, "game_files": set()})
    out = []
    for name in ("ic.seat.cad_step_ratio", "ic.seat.cad_step_bucket"):
        entry = rm.REGISTRY[name]
        out.append(entry.impl[0](r[entry.subject][0], {"window": window}))
    return tuple(out)


@pytest.mark.parametrize("window", [1, 2, 3])
def test_the_first_update_of_an_honest_game_makes_no_step(window):
    rows = _buckets(_sent(1710))
    assert rows[0] == [0, 200, 50, 33, 0]                        # 200 stated times, 199 gaps: one rank apart
    assert [r[2] for r in rows[1:]] == [r[3] for r in rows[1:]] and {r[2] for r in rows[1:]} == {33, 50}
    assert _step(rows, window)[0] == 1


@pytest.mark.parametrize("window", [2, 3])
def test_one_lost_update_in_an_honest_game_makes_no_step(window):
    rows = _buckets(_sent(1740, lost={801}))
    assert rows[3] == [3, 240, 50, 33, 0]                        # the two medians fell on different updates
    assert all(r[2] == r[3] for r in rows if r[0] != 3)
    assert _step(rows, window)[0] == 1


@pytest.mark.parametrize("window", [2, 3])
def test_every_other_update_lost_from_a_time_on_is_still_a_step(window):
    every_other = {i for i in range(1, 2000, 2) if 1790 + 83 * (i // 2) >= 30000}
    rows = _buckets(_sent(1740, lost=every_other))
    assert [r[2:4] for r in rows[1:4]] == [[50, 50], [33, 33], [83, 33]]
    assert _step(rows, window)[0] == 83 / 33
    assert window != 2 or _step(rows, window)[1] == 3

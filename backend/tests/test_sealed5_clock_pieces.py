"""The clock fit over the server's stamp: a stamp of another server's clock ends
a piece, a late arrival and the stamp's own wrap do not, and the answer is one
piece's. Every number here is made up."""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import identity_clock_measures as icm  # noqa: E402

T0 = 1_700_000_000_000
GAP = 1_200_000                      # twenty minutes between two sends


def wrapped(v):
    return ((v + 2 ** 31) % 2 ** 32) - 2 ** 31


def series(n, start, *, first=0, gap=GAP, speed=1.0):
    """`n` sends of one program: (received, stopwatch, game clock, stamp). The
    server's stamp stands at `start` at the first of them."""
    out = []
    for i in range(first, first + n):
        t = i * gap
        out.append((T0 + t, 10_000 + t, 50_000 + t, wrapped(start + int((i - first) * gap * speed))))
    return out


def test_a_change_of_server_ends_the_piece_and_the_longer_one_answers():
    samples = series(6, 100_000) + series(9, 900_000_000, first=6)
    rate, err, points, span = icm.icm_fit_all(samples)["photon"]
    assert (points, span) == (9, 8 * GAP) and abs(rate) < 1 and err < 1
    # the piece's place does not matter
    samples = series(9, 100_000) + series(6, 900_000_000, first=9)
    rate, _err, points, span = icm.icm_fit_all(samples)["photon"]
    assert (points, span) == (9, 8 * GAP) and abs(rate) < 1


def test_a_jump_back_ends_the_piece_as_well():
    samples = series(3, 900_000_000) + series(5, 100_000, first=3)
    rate, _err, points, _span = icm.icm_fit_all(samples)["photon"]
    assert points == 5 and abs(rate) < 1


def test_one_server_is_one_piece_across_the_wrap():
    samples = series(12, 2 ** 31 - 3 * GAP)
    assert samples[0][3] > 0 > samples[-1][3]                    # the stamp did wrap
    rate, _err, points, span = icm.icm_fit_all(samples)["photon"]
    assert (points, span) == (12, 11 * GAP) and abs(rate) < 1


def test_the_latest_arrival_never_ends_a_piece():
    # sent at 0, 61 and 62 seconds, the first one a whole flight late: a step of
    # one second between two arrivals, of 61 seconds between their stamps
    early = icm.icm_photon_pieces([T0 + 60_000, T0 + 61_000, T0 + 62_000], [5000, 66_000, 67_000])
    assert [times for times, _stamps in early] == [[T0 + 60_000, T0 + 61_000, T0 + 62_000]]
    # sent at 0 and 1 seconds, the second one a whole flight late
    ((_times, stamps),) = icm.icm_photon_pieces([T0, T0 + 61_000], [5000, 6000])
    assert stamps == [5000, 6000]


def test_the_bound_is_the_step_and_one_sends_longest_flight():
    at = [T0, T0 + 1000]
    inside = icm.icm_photon_pieces(at, [5000, 5000 + 1000 + 61_000])
    beyond = icm.icm_photon_pieces(at, [5000, 5000 + 1000 + 61_001])
    assert (len(inside), len(beyond)) == (1, 2)
    inside = icm.icm_photon_pieces(at, [5000, 5000 + 1000 - 61_000])
    beyond = icm.icm_photon_pieces(at, [5000, 5000 + 1000 - 61_001])
    assert (len(inside), len(beyond)) == (1, 2)


def test_a_clock_at_double_speed_stays_one_piece_and_shows_its_rate():
    rate, _err, points, _span = icm.icm_fit_all(series(8, 100_000, speed=2.0))["photon"]
    assert points == 8 and abs(rate - 1_000_000) < 1


def test_no_piece_with_two_points_is_no_fit():
    samples = [s for i in range(4) for s in series(1, 100_000 + i * 400_000_000, first=i)]
    fit = icm.icm_fit_all(samples)
    assert fit["photon"] is None
    # the program's own two clocks are one series all the same
    assert fit["sw"][2] == 4 and abs(fit["sw"][0]) < 1
    assert fit["unity"][2] == 4 and abs(fit["unity"][0]) < 1


def test_no_send_at_all_has_no_fit():
    assert icm.icm_fit_all([]) == {"sw": None, "unity": None, "photon": None}

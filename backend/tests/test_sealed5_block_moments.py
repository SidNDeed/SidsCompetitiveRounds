"""One delayed block as the client records it, from the lengths of the frames of
the two games (CombatEvidence.cs): the press is stamped in the frame it falls in;
the sending comes in the first frame that starts the wait after that frame's end;
the other game reads the message in its first frame after it arrives; a point
counts the length of a frame at the frame after it, from the frame it starts in
to the last one it is live in. The client writes the player's first block
message after a press beside it, whichever block sent it. Every length here is
made up."""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import pytest  # noqa: E402

import combat_evidence_fixtures as fx  # noqa: E402
import combat_measures as cm  # noqa: E402
import review_measures as rm  # noqa: E402

WAIT = 200                                                       # what a delayed block waits, as `o_pred` states it


def _starts(lengths):
    """When each frame starts, in ms of the shared server clock."""
    out = [0]
    for n in lengths:
        out.append(out[-1] + n)
    return out


def _point(starts, first, end):
    """The clock row of a point live from frame `first` until frame `end`, which finds it over."""
    lengths = [starts[i] - starts[i - 1] for i in range(first, end)]
    return fx.point(ps=starts[first], srv=starts[end] - starts[first], real=sum(lengths), game=sum(lengths),
                    frames=len(lengths), dt_med_us=sorted(lengths)[len(lengths) // 2] * 1000,
                    dt_max_us=max(lengths) * 1000)


def _record(starts, end, median):
    rec = fx.empty_record()
    rec["tb"], rec["frame_p50_us"], rec["caps"] = [_point(starts, 1, end)], median * 1000, fx.CAPS_ALL
    return rec


def _block(own, other, press, flight, held=0, own_end=None):
    """The row of a block pressed at `press` and held back `held` ms more than the wait."""
    after = next(t for t in own if t > press)                    # the frame of the press ends
    sent = next(t for t in own if t >= after + WAIT + held)
    read = next(t for t in other if t >= sent + flight)
    victim = _record(own, own_end or len(own) - 1, 15)
    shooter = _record(other, len(other) - 1, 20)
    victim["b5_s"] = [fx.named_row("b5_s", tb=sent, kind=1, ord=0, press=press - sent, open=press - sent,
                                   len=300, len_g=300, cd=1000, gap_prev=-1, fr=20)]
    shooter["b5_o"] = [fx.named_row("b5_o", tb=sent, kind=1, ord=0, ta=read - sent, open_c=read - sent, started=1,
                                    len_c=300, len_cg=300, o_pred=-WAIT, cd_c=1000, gap_prev_s=-1, fr=15)]
    (row,) = cm.blocks(victim, shooter)
    return row


OWN, OTHER = _starts([15] * 80), _starts([20] * 60)              # neither game has a long frame


def test_an_honest_block_late_by_a_part_of_two_frames_lies_inside_the_ends():
    """Pressed 14 ms before its frame ends; the wait ends 10 ms before the next frame starts."""
    row = _block(OWN, OTHER, press=301, flight=36)
    assert (row["tb"], row["d_pred"]) == (525, -24)
    assert row["d_pred"] + 15 < 0                                # later than its longest frame
    assert (row["d_pred_lo"], row["d_pred_hi"]) == (-54, 6)


def test_a_block_held_back_longer_still_lies_outside_the_ends():
    row = _block(OWN, OTHER, press=301, flight=36, held=90)
    assert (row["tb"], row["d_pred"], row["d_pred_lo"], row["d_pred_hi"]) == (615, -114, -144, -84)


def test_the_two_games_starts_of_an_honest_block_lie_inside_the_bound():
    """The same block, read by the other game 19 ms after it arrived."""
    row = _block(OWN, OTHER, press=301, flight=36)
    beyond = row["d_open"] - WAIT - 36                           # what the wait and the flight leave
    assert (row["d_open"], beyond, row["frame_bound"]) == (279, 43, 50)
    assert 15 + 20 < beyond <= row["frame_bound"]                # more than one longest frame of each game


def test_a_copy_that_started_much_later_still_lies_outside_the_bound():
    row = _block(OWN, OTHER, press=301, flight=96)
    assert row["d_open"] - WAIT - 36 == 103 > row["frame_bound"] == 50


# -- whose sending stands beside a press ----------------------------------------------------------------

LONG = _starts([15] * 400)                                       # one point of 6 s, or two
OWN_SENDING = 525                                                # of a press at 301, as above


def _beside(sent, others=(), points=((1, 398),), press=301, wait=WAIT, reopen=0, left_out=0, opened=None,
            died=(), deaths_out=0, other_died=(), caps=fx.CAPS_ALL):
    """(the row, its press as a measure) of a press with the message sent at `sent` written beside it; the other seat
    lists that message and those sent at `others`, each with an ordinal of its own. Each seat lists the deaths of its
    own player (`died`, `other_died`) and those of the other."""
    victim, shooter = fx.empty_record(), fx.empty_record()
    for rec in (victim, shooter):
        rec["tb"], rec["frame_p50_us"] = [_point(LONG, *p) for p in points], 15000
        for j, e in enumerate(rec["tb"]):
            e[cm.TB["pt"]] = j
    opened = press - sent if opened is None else opened
    victim["b5_s"] = [fx.named_row("b5_s", tb=sent, kind=1, ord=0, press=opened, open=opened, len=300, len_g=300,
                                   cd=1000, gap_prev=-1, fr=20, reopen=reopen)]
    shooter["b5_o"] = [fx.named_row("b5_o", tb=t, kind=1, ord=j, ta=45, open_c=45, started=1, len_c=300, len_cg=300,
                                    o_pred=-wait, cd_c=1000, gap_prev_s=-1, fr=20)
                       for j, t in enumerate((sent,) + tuple(others))]
    shooter["omit"]["b5_o"] = left_out
    for rec, own, opp in ((victim, died, other_died), (shooter, other_died, died)):
        for key, times in (("bd_s", own), ("bd_o", opp)):
            rec[key] = [fx.named_row(key, ord=j, stamp=t, cause=2) for j, t in enumerate(times)]
    victim["omit"]["bd_s"], victim["caps"], shooter["caps"] = deaths_out, caps, fx.CAPS_ALL
    subjects = cm.combat_subjects(cm.pair_view(fx.records(victim, shooter)))["combat.block"]
    entry = rm.REGISTRY["b5.ctl.press"].impl[0]
    (row,) = cm.blocks(victim, shooter)
    return row, entry(subjects[0], None)


def _compared(row):
    """The row's differences, or None where not one of them is given."""
    said = {k: row[k] for k in cm.BLOCK_DIFFS}
    assert row["not_run"] == ("sending_unknown" if set(said.values()) == {None} else None)
    assert row["meas"] is not None                                # both rows are there either way
    return None if set(said.values()) == {None} else (row["d_pred_lo"], row["d_pred"], row["d_pred_hi"])


def test_the_press_of_an_ordinary_block_is_compared_with_its_own_sending():
    row, press = _beside(OWN_SENDING)
    assert _compared(row) == (-54, -24, 6) and press == -224
    assert (row["d_open"], row["d_len"], row["d_len_g"], row["frame_bound"]) == (269, 0, 0, 45)
    row, press = _beside(OWN_SENDING + 90)                        # held back longer: still compared
    assert _compared(row) == (-144, -114, -84) and press == -314


def test_a_revives_message_beside_the_press_before_the_death_is_not_compared():
    """Pressed at 301, dead before its sending, revived at 3315: the revive's own block starts within the window that
    stood still, and its message comes one wait later."""
    row, press = _beside(3525, reopen=1)
    assert _compared(row) is None and press is None
    side = {k: None if k == "meas" else v for k, v in row.items()}                # one side of the row alone
    assert cm.m_block_press(cm.CombatCtx(("combat.block", 0), side, None), None) is None
    assert _compared(_beside(3525)[0]) == (-3054, -3024, -2994)   # control: the same row without that second start


def test_a_message_of_the_next_point_is_not_compared_with_a_press_of_this_one():
    """Pressed at 301; the point ends at 555 and the next one starts at 1500."""
    two = ((1, 37), (100, 398))
    row, press = _beside(1800, points=two)
    assert _compared(row) is None and press is None
    assert _compared(_beside(1800)[0]) == (-1329, -1299, -1269)   # control: one point from press to message
    row, press = _beside(1800, points=two, wait=0)                # nor for a block without a delay
    assert _compared(row) is None and press is None


def test_a_message_of_an_automatic_block_is_not_compared_where_the_presss_own_follows():
    """An automatic block started at 230: its message, sent at 450, is the first one after the press at 301."""
    row, press = _beside(450, others=(OWN_SENDING,))
    assert _compared(row) is None and press is None


@pytest.mark.parametrize("other,compared", [(300, True), (301, False), (531, False), (532, True), (900, True)])
def test_only_a_further_message_that_can_be_the_presss_own_counts(other, compared):
    """The press's own sending comes within the wait and two frames: 230 ms."""
    assert (_compared(_beside(OWN_SENDING, others=(other,))[0]) is not None) == compared


def test_a_second_start_from_the_same_message_is_no_further_message():
    assert _compared(_beside(OWN_SENDING, others=(OWN_SENDING,))[0]) == (-54, -24, 6)


@pytest.mark.parametrize("others,compared", [((), False), ((100,), False), ((900,), True)])
def test_a_list_with_messages_left_out_has_to_reach_beyond_the_window(others, compared):
    assert (_compared(_beside(OWN_SENDING, others=others, left_out=1)[0]) is not None) == compared
    assert _compared(_beside(OWN_SENDING, others=others)[0]) is not None          # control: nothing left out


@pytest.mark.parametrize("end,compared", [(35, False), (36, True)])
def test_a_point_that_ends_before_the_presss_own_sending_is_due_is_not_compared(end, compared):
    """The message at 450 stands alone; the point ends at 525, or at 540."""
    assert LONG[35:37] == [525, 540]
    assert (_compared(_beside(450, points=((1, end),))[0]) is not None) == compared


SOON = 351                                                       # an automatic block's message 50 ms after the press


def test_a_death_in_the_wait_leaves_another_blocks_message_alone_beside_the_press():
    """An automatic block started 150 ms before the press at 301; the player dies 180 ms after the press, before its
    own sending, and the point ends on their seat one round trip of about 100 ms later, at 585."""
    assert LONG[39] == 585
    row, press = _beside(SOON, points=((1, 39),), died=(481,))
    assert _compared(row) is None and press is None
    row, press = _beside(SOON, points=((1, 39),))                 # control: the same times without a death
    assert _compared(row) == (120, 150, 180) and press == -50
    row, press = _beside(SOON, points=((1, 39),), other_died=(481,))  # nor does the other player's death count
    assert _compared(row) == (120, 150, 180) and press == -50


@pytest.mark.parametrize("death,compared", [(300, True), (301, False), (531, False), (532, True), (900, True)])
def test_only_a_death_from_the_press_until_its_sending_is_due_counts(death, compared):
    """The wait and two frames after the press at 301: 230 ms. A death outside of it leaves the difference shown."""
    assert (_compared(_beside(SOON, died=(death,))[0]) is not None) == compared


@pytest.mark.parametrize("died", [(), (100,), (900,), (100, 900)])
def test_a_list_of_deaths_that_is_not_whole_or_not_collected_says_nothing(died):
    """A pair's record of a larger game leaves deaths out of the middle, so a later entry does not make the list whole;
    a record without the section of deaths lists none."""
    assert _compared(_beside(SOON, died=died, deaths_out=1)[0]) is None
    assert _compared(_beside(SOON, died=died)[0]) == (120, 150, 180)              # control: the whole list


def test_a_record_without_its_deaths_leaves_a_delayed_block_not_compared():
    bare = fx.CAPS_ALL - cm.W["caps"]["death"]
    assert _compared(_beside(SOON, caps=bare)[0]) is None
    assert _compared(_beside(SOON)[0]) == (120, 150, 180)         # control: collected, and no death
    assert _compared(_beside(301, wait=0, caps=bare)[0]) == (-15, 0, 15)          # a block without a delay needs none


def test_a_block_without_a_delay_has_one_moment_on_its_own_seat():
    row, press = _beside(301, wait=0, others=(302,), reopen=1)    # its message is sent within the press's call
    assert _compared(row) == (-15, 0, 15) and (press, row["frame_bound"]) == (0, 30)
    row, _press = _beside(301, wait=0, opened=-20)
    assert _compared(row) == (-35, -20, -5)                       # more than one frame apart: outside its ends


def test_versions_that_do_not_compare_leave_no_bound(monkeypatch):
    monkeypatch.setattr(cm, "consts_ok", lambda *_a: False)
    victim, shooter = fx.empty_record(), fx.empty_record()
    for rec in (victim, shooter):
        rec["tb"], rec["frame_p50_us"] = [_point(LONG, 1, 398)], 15000
    victim["b5_s"] = [fx.named_row("b5_s", tb=OWN_SENDING, kind=1, ord=0, press=-224, open=-224, len=300)]
    shooter["b5_o"] = [fx.named_row("b5_o", tb=OWN_SENDING, kind=1, ord=0, open_c=45, len_c=300, o_pred=-WAIT)]
    (row,) = [r for b in cm.pair_view(fx.records(victim, shooter))["blocks"] for r in b["rows"]]
    assert row["not_run"] == "incompatible" and {row[k] for k in cm.BLOCK_DIFFS} == {None}


# frame 60 is long and the point is over when it ends: its length is in no count
LAST = _starts([15] * 60 + [60] + [15] * 20)


@pytest.mark.parametrize("sent,known", [(885, True), (899, True), (900, False), (901, False), (959, False)])
def test_a_moment_in_the_frame_a_point_ended_in_has_no_ends(sent, known):
    assert (LAST[59], LAST[60], LAST[61]) == (885, 900, 960)     # that frame
    victim, shooter = _record(LAST, 61, 15), _record(OTHER, 59, 20)
    victim["b5_s"] = [fx.named_row("b5_s", tb=sent, kind=1, ord=0, press=-211, open=-211, len=300, len_g=300,
                                   cd=1000, gap_prev=-1, fr=20)]
    shooter["b5_o"] = [fx.named_row("b5_o", tb=sent, kind=1, ord=0, ta=40, open_c=40, started=1, len_c=300,
                                    len_cg=300, o_pred=-WAIT, cd_c=1000, gap_prev_s=-1, fr=15)]
    (row,) = cm.blocks(victim, shooter)
    assert (row["d_pred_lo"], row["d_pred_hi"]) == ((-41, 19) if known else (None, None))
    assert row["frame_bound"] == (50 if known else None)

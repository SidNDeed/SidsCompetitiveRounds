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
import team_pairs as tp  # noqa: E402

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
            died=(), deaths_out=0, other_died=(), caps=fx.CAPS_ALL, starts=LONG):
    """(the row, its press as a measure) of a press with the message sent at `sent` written beside it; the other seat
    lists that message and those sent at `others`, each with an ordinal of its own. Each seat lists the deaths of its
    own player (`died`, `other_died`) and those of the other."""
    victim, shooter = fx.empty_record(), fx.empty_record()
    for rec in (victim, shooter):
        rec["tb"], rec["frame_p50_us"] = [_point(starts, *p) for p in points], 15000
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


def _press(victim, shooter):
    """The press of the victim's one block as the page and a rule read it."""
    (ctx,) = cm.combat_subjects(cm.pair_view(fx.records(victim, shooter)))["combat.block"]
    return rm.REGISTRY["b5.ctl.press"].impl[0](ctx, None)


def _one_sided(sent, press=301, theirs=0, left_out=0, reopen=0, died=()):
    """Two whole records of a press with the message sent at `sent` beside it, of which the other seat lists `theirs`
    copies. A list with `left_out` messages left out is full: the messages before the press fill it."""
    victim, shooter = fx.empty_record(), fx.empty_record()
    for rec in (victim, shooter):
        rec["tb"], rec["frame_p50_us"], rec["caps"] = [_point(LONG, 1, 398)], 15000, fx.CAPS_ALL
    victim["b5_s"] = [fx.named_row("b5_s", tb=sent, kind=1, ord=0, press=press - sent, open=press - sent, len=300,
                                   len_g=300, cd=1000, gap_prev=-1, fr=20, reopen=reopen)]
    most = cm.SPEC["b5_o"][1]
    before = [press - 5000 * j for j in range(most - theirs, 0, -1)] if left_out else []
    shooter["b5_o"] = [fx.named_row("b5_o", tb=t, kind=1, ord=0, ta=45, open_c=45, started=1, len_c=300,
                                    len_cg=300, o_pred=0 if press == sent else -WAIT, cd_c=1000, gap_prev_s=-1, fr=20)
                       for t in before + [sent] * theirs]
    assert len(shooter["b5_o"]) == (most if left_out else theirs)
    shooter["omit"]["b5_o"] = left_out
    victim["bd_s"] = [fx.named_row("bd_s", ord=j, stamp=t, cause=2) for j, t in enumerate(died)]
    return victim, shooter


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
    assert _compared(_beside(3525)[0]) == (-3054, -3024, -2994)   # control: the same row without that second start


def test_a_revives_message_whose_copy_the_full_list_left_out_is_not_the_presss_sending():
    """Pressed at 301, dead at 481, a message at 3525. The other seat's list of blocks was full before it, so it holds
    no copy of that message; the blocking player's record alone does not say whose it is."""
    for reopen in (1, 0):
        victim, shooter = _one_sided(3525, left_out=1, reopen=reopen, died=(481,))
        (row,) = cm.blocks(victim, shooter)
        assert (row["meas"], row["not_run"], row["self"]["press"]) == (None, "trimmed", -3224)
        assert row["own_sending"] is False and _press(victim, shooter) is None
        assert {row.get(k) for k in cm.BLOCK_DIFFS} == {None}
    assert _press(*_one_sided(3525, theirs=1, died=(481,))) is None              # nor with its copy, for the death


@pytest.mark.parametrize("theirs,left_out,why", [
    (0, 0, "uncounted"), (0, 1, "trimmed"), (2, 0, "ambiguous")], ids=["no-copy", "cut-list", "two-copies"])
@pytest.mark.parametrize("sent", [301, 311, OWN_SENDING], ids=["in-the-call", "within-a-frame", "after-the-wait"])
def test_without_the_one_copy_no_press_has_a_sending_of_its_own(sent, theirs, left_out, why):
    """Also where press and message lie within one frame: the press of a block that waits can have another block's
    message there, as the press of one that does not wait has its own, and which it is stands in the copy alone."""
    victim, shooter = _one_sided(sent, theirs=theirs, left_out=left_out)
    (row,) = cm.blocks(victim, shooter)
    assert (row["not_run"], row["own_sending"]) == (why, False)
    assert _press(victim, shooter) is None
    if sent != 311:                                               # control: with the one copy both are read
        assert _press(*_one_sided(sent, theirs=1)) == 301 - sent


def test_an_automatic_blocks_message_ten_ms_after_a_delayed_press_is_not_its_own():
    """Press at 301, the automatic block's message at 311, the press's own at 525: the other seat lists both. Nor
    is it in the press's own millisecond."""
    for sent in (311, 301):
        row, press = _beside(sent, others=(OWN_SENDING,))
        assert _compared(row) is None and press is None and row["own_sending"] is False


def test_an_empty_other_record_leaves_the_press_unknown_and_the_rest_of_the_row_as_it_was():
    victim, _shooter = _one_sided(301)
    (ctx,) = cm.combat_subjects(cm.pair_view(fx.records(victim, fx.empty_record())))["combat.block"]
    want = {"press": None, "cd": 1000, "gap_prev": None, "len_g": 300, "reopen": 0, "fr": 20}
    assert {name: rm.REGISTRY["b5.ctl." + name].impl[0](ctx, None) for name in want} == want
    assert cm.combat_subjects(cm.pair_view(fx.records(victim, None)))["combat.block"] == []   # no record: no row


def test_a_press_that_opened_no_block_has_no_sending_of_its_own():
    """It is accepted, no block starts, and the player's next message is written beside it, near or far."""
    for sent in (301, OWN_SENDING, 3525):
        victim, shooter = _one_sided(sent, theirs=1)
        assert _press(victim, shooter) == 301 - sent              # control: the same row with a block opened
        victim["b5_s"][0][cm.IX["b5_s"]["open"]] = cm.OPEN_NEVER
        (row,) = cm.blocks(victim, shooter)
        assert row["own_sending"] is False and _press(victim, shooter) is None
        assert _compared(row) is None


def test_the_stand_in_for_no_opening_is_not_a_time_in_a_very_long_point():
    """Six hundred seconds after the message is what the row holds for no opening; a point of seven hundred holds it."""
    victim, shooter = _one_sided(301, theirs=1)
    victim["tb"] = [fx.point(srv=700000, real=700000, game=700000, frames=42000)]
    assert _press(victim, shooter) == 0                           # control: the same row with a block opened
    victim["b5_s"][0][cm.IX["b5_s"]["open"]] = cm.OPEN_NEVER
    assert _press(victim, shooter) is None and _compared(cm.blocks(victim, shooter)[0]) is None


def test_a_later_message_of_a_block_without_a_wait_still_shows_that_it_is_late():
    """The other game says that this player's blocks do not wait. A press held back longer than a frame, with nothing
    else in the time from press to message, is the difference there is to show."""
    for sent, held in ((391, 90), (3525, 3224)):
        row, press = _beside(sent, wait=0)
        assert _compared(row) == (-held - 15, -held, -held + 15) and press == -held
        row, press = _beside(sent, wait=0, left_out=1, others=(9000,))            # a cut list that reaches beyond it
        assert _compared(row) == (-held - 15, -held, -held + 15) and press == -held


@pytest.mark.parametrize("between", [
    dict(reopen=1), dict(died=(481,)), dict(others=(OWN_SENDING,)), dict(left_out=1), dict(deaths_out=1),
    dict(caps=fx.CAPS_ALL - cm.W["caps"]["death"])],
    ids=["second-start", "death", "other-message", "cut-messages", "cut-deaths", "no-deaths-collected"])
def test_a_later_message_is_not_the_presss_own_by_the_word_that_it_does_not_wait(between):
    """Pressed at 301 with a wait, dead at 481, the revive's own message at 3525. The word of the other game is one
    about the player's blocks when that message came: it does not say that the press had no wait."""
    row, press = _beside(3525, wait=0, **between)
    assert _compared(row) is None and press is None and row["own_sending"] is False


@pytest.mark.parametrize("death,compared", [(300, True), (301, False), (391, False), (392, True)])
def test_without_a_wait_a_death_counts_from_the_press_to_the_message(death, compared):
    assert (_compared(_beside(391, wait=0, died=(death,))[0]) is not None) == compared


@pytest.mark.parametrize("wait", [0, WAIT])
@pytest.mark.parametrize("after", [1, 15, 30, 3000])
def test_a_message_stamped_before_its_press_is_not_known_as_its_own(wait, after):
    """The client stamps the press and then the message: a press recorded behind the message was stamped by a clock
    set back between the two, by however little."""
    row, press = _beside(301, wait=wait, opened=after)
    assert _compared(row) is None and press is None and row["own_sending"] is False
    row, press = _beside(301, wait=wait, opened=0)                # control: one stamp for both
    assert _compared(row) is not None and press == 0


# one frame of 4 s, over at 4300, in a point that lasts to 15085; every other frame has 15 ms
STALL = _starts([15] * 20 + [4000] + [15] * 720)
STALLED = dict(press=5301, wait=0, starts=STALL, points=((1, 740),))
NO_DEATHS = fx.CAPS_ALL - cm.W["caps"]["death"]


@pytest.mark.parametrize("between", [
    dict(died=(5481,)), dict(reopen=1), dict(others=(5501,)), dict(left_out=1), dict(deaths_out=1),
    dict(caps=NO_DEATHS)],
    ids=["death", "second-start", "other-message", "cut-messages", "cut-deaths", "no-deaths-collected"])
def test_a_stall_elsewhere_in_the_point_does_not_make_a_later_message_the_presss_own(between):
    """Pressed at 5301, dead at 5481, the revive's own message at 8525: less than the longest frame of the point
    behind the press, and yet not the press's."""
    assert (STALL[20], STALL[21], STALL[740]) == (300, 4300, 15085)
    row, press = _beside(8525, **STALLED, **between)
    assert _compared(row) is None and press is None and row["own_sending"] is False
    row, press = _beside(8525, **STALLED)                         # control: nothing between, so it is late
    assert _compared(row) == (-7224, -3224, 776) and press == -3224


@pytest.mark.parametrize("beside", [
    dict(), dict(died=(5481,), reopen=1, others=(8525,)), dict(left_out=1), dict(caps=NO_DEATHS)],
    ids=["alone", "revived", "cut-messages", "no-deaths-collected"])
def test_an_honest_block_without_a_wait_beside_a_stall_has_its_own_sending(beside):
    """Press and message in one millisecond: whatever comes after them is not asked."""
    row, press = _beside(5301, **STALLED, **beside)
    assert _compared(row) == (-4000, 0, 4000) and press == 0 and row["own_sending"] is True


def test_a_stall_does_not_make_a_message_before_the_press_its_own():
    row, press = _beside(5301, opened=3000, **STALLED)
    assert _compared(row) is None and press is None


@pytest.mark.parametrize("between", [dict(died=(305,)), dict(others=(305,)), dict(reopen=1), dict(caps=NO_DEATHS)],
                         ids=["death", "other-message", "second-start", "no-deaths-collected"])
def test_a_message_within_one_frame_of_a_press_without_a_wait_is_asked_too(between):
    assert _beside(311, wait=0, **between)[0]["own_sending"] is False
    assert _compared(_beside(311, wait=0)[0]) == (-25, -10, 5)    # control: nothing between
    for behind in (dict(died=(312,)), dict(others=(312,))):       # nor does what comes after the message count
        assert _beside(311, wait=0, **behind)[0]["own_sending"] is True


@pytest.mark.parametrize("between,compared", [
    (dict(died=(600,)), False), (dict(others=(600,)), False), (dict(left_out=1), False),
    (dict(died=(3526,)), True), (dict(others=(3526,)), True), (dict(left_out=1, others=(9000,)), True)],
    ids=["death", "other-message", "cut-messages", "death-after", "message-after", "list-that-reaches"])
def test_a_message_far_behind_the_wait_is_asked_over_the_whole_time_from_the_press(between, compared):
    """Pressed at 301 with a wait: its own message is due by 531. One at 3525 behind a death at 600 is the revive's."""
    row, press = _beside(3525, **between)
    assert (_compared(row) is not None) == compared and press == (-3224 if compared else None)


def test_a_message_before_its_press_where_no_frame_is_known_is_not_its_own():
    """The message at 530 stands in the last frame of its point, whose length is in no count."""
    for after, own in ((0, True), (1, False)):
        row, press = _beside(530, wait=0, opened=after, points=((1, 36),))
        assert row["own_sending"] is own and press == (after if own else None) and row["d_pred_lo"] is None


@pytest.mark.parametrize("sent,wait", [(301, 0), (1800, 0), (OWN_SENDING, WAIT), (1800, WAIT)])
@pytest.mark.parametrize("points", [(), ((1, 20),), ((100, 398),), ((1, 20), (100, 398))],
                         ids=["none", "neither", "the-later-one", "two-others"])
def test_where_no_listed_point_holds_press_and_message_the_sending_is_not_known(points, sent, wait):
    """The point of the press, from 15 on, is listed to 300 only; the next one starts at 1500."""
    assert (LONG[20], LONG[100]) == (300, 1500)
    row, press = _beside(sent, wait=wait, points=points)
    assert _compared(row) is None and press is None and row["own_sending"] is False
    row, press = _beside(sent, wait=wait)                         # control: one point holds both
    assert _compared(row) is not None and press == 301 - sent


def test_a_press_in_a_point_the_full_list_left_out_is_not_known():
    """The list of points is full with the points before this one."""
    victim, shooter = _one_sided(301, theirs=1)
    assert _press(victim, shooter) == 0                           # control: its point is listed
    most = cm.SPEC["tb"][1]
    victim["tb"] = [fx.point(pt=j, ps=(j - most) * 10000, srv=9000, real=9000, game=9000) for j in range(most)]
    victim["omit"]["tb"] = 1
    assert _press(victim, shooter) is None and cm.blocks(victim, shooter)[0]["not_run"] == "sending_unknown"


def test_the_press_is_read_from_the_own_side_of_a_row_alone():
    """A pair of a larger game is judged by each side of the row too; the other side holds no press and no fault."""
    victim, shooter = _one_sided(OWN_SENDING, theirs=1)
    (ctx,) = cm.combat_subjects(cm.pair_view(fx.records(victim, shooter)))["combat.block"]
    for name, want in (("b5.ctl.press", -224), ("b5.ctl.press_after_shot", None)):
        read = rm.REGISTRY[name].impl[0]
        ((_s, own, _w),), ((_s, other, _w),) = (tp._one_side([("combat.block", ctx, None)], side) for side in tp.SIDES)
        assert (read(own, None), read(other, None)) == (want, None)


def test_versions_that_do_not_compare_leave_the_sending_unknown(monkeypatch):
    whole = _one_sided(301, theirs=1)
    assert _press(*whole) == 0 and cm.blocks(*whole)[0]["frame_bound"] == 30      # control
    monkeypatch.setattr(cm, "consts_ok", lambda *_a: False)
    assert _press(*whole) is None
    (row,) = [r for b in cm.pair_view(fx.records(*whole))["blocks"] for r in b["rows"]]
    assert row["not_run"] == "incompatible" and {row[k] for k in cm.BLOCK_DIFFS} == {None}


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
    assert _compared(_beside(301, wait=0, caps=bare)[0]) == (-15, 0, 15)          # sent in the press's millisecond
    assert _compared(_beside(302, wait=0, caps=bare)[0]) is None                  # one later is asked


def test_a_block_without_a_delay_has_one_moment_on_its_own_seat():
    row, press = _beside(301, wait=0, others=(302,), reopen=1)    # its message has the press's own stamp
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

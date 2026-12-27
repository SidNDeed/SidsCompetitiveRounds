"""An account deleted in the middle of a 1v2 or a 2v2 series: the others' report.

The rule of 23 Dec 2026 by class (test_ffa_deleted_left_pg.py has the free-for-all):
a report of the ones who stay names the deleted seat, and that is no reason to lose
their game. 1v2: the game is recorded and pays the others what it always pays, the
deleted account nothing. 2v2: the deletion leaves the series to staff
(dc_incomplete), so the report is kept for them, as a late report of any ended
series is; before, it was refused and nothing of it was kept. While ANOTHER seat of
the game is held, the report waits for that seat as every report does, unless the deletion
ended the series: nobody comes back to one that is over. WHETHER THE REPORT CAME BEFORE OR
AFTER THE DELETION MAKES NO DIFFERENCE: the last part of this file.

On the hold suite's case schema, with the real routes: delete_player_data,
/ovt/matches and /team/matches. Each assertion's message says what stood before.
"""

import json
import os
import sys
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))
sys.path.insert(0, HERE)

import test_match_hold_deletion_pg as deletion_test  # noqa: E402
import test_match_hold_pg as hold_test  # noqa: E402
import test_match_hold_reports_pg as reports_test  # noqa: E402
import database  # noqa: E402
import main  # noqa: E402
# The deletion answers an id outside the id domain without acting: this module's accounts have digits too.
from test_match_hold_deletion_pg import _seed_players_in_id_domain  # noqa: E402,F401  (autouse fixture)

GONE = 2   # the second duo seat; in 2v2 the first seat of team 2
OLD = '"p2"'   # the display name the reports give that seat (reports_test._pmd), as JSON text


async def _delete(env, s, monkeypatch, victim=GONE):
    answer = await deletion_test._fix1_h4_delete(env, s, victim, monkeypatch)
    assert answer["status"] == "anonymized", answer
    return await env.conn.fetchval("SELECT steam_id FROM players WHERE id = $1", s.pid(victim))


async def _purse(env, s):
    return [tuple(await env.conn.fetchrow(
        "SELECT COALESCE(total_xp, 0), COALESCE(gold_earned, 0) FROM players WHERE id = $1", s.pid(i)))
        for i in range(len(s.seats))]


async def _ledger(env, s, seat):
    return await env.conn.fetchval(
        "SELECT count(*) FROM gold_transactions WHERE player_id = $1", s.pid(seat))


async def _post(mode, s, i, g=None, token="123456"):
    make = reports_test.team_report if mode == "team" else reports_test.ovt_report
    return await reports_test._call(
        "POST", "/api/v1/%s/matches" % mode, s.steam(i), make(s, i, g, token=token))


async def _journal(env, s):
    return " ".join(r["body"] for r in await env.conn.fetch(
        "SELECT payload::text AS body FROM match_report_journal WHERE room_name = $1", s.room))


async def _window_ends(env, s):
    """The window's 30 seconds are over: the janitor settles what waits in it."""
    await env.conn.execute(
        "UPDATE match_report_windows SET settle_after = clock_timestamp() - interval '1 second'"
        " WHERE room_name = $1", s.room)
    await main._report_window_janitor()


async def _hold_lapses(env, hid):
    await hold_test.shift_hold(env, hid, 300)
    async with env.sm() as db:
        await main._match_hold.hold_sweep(db)
    await main._report_window_janitor()


async def _no_queue_rows(env, s):
    """The deletion cancels a 1v2 series that has queue rows and no game on record, and
    nobody comes back to a cancelled series. A series further on is not cancelled."""
    await env.conn.execute("DELETE FROM ovt_queue WHERE series_id = $1", s.sid)


async def _open(env, s):
    return await env.conn.fetchval("SELECT status FROM ovt_series WHERE id = $1", s.sid) == "active"


async def _kept(env, s):
    return [dict(r) for r in await env.conn.fetch(
        "SELECT reason, payload::text AS body FROM match_report_quarantine WHERE group_id = $1", s.sid)]


def _run(monkeypatch, body, prefix):
    async def mounted(env):
        reports_test._mount(env, monkeypatch)
        await body(env)
    hold_test.run_env(monkeypatch, mounted, prefix=prefix)


@pytest.mark.parametrize("flag", [False, True], ids=["ordinary_room", "flagged_room"])
def test_a_1v2_game_with_a_deleted_seat_is_recorded_and_pays_the_others(monkeypatch, flag):
    """Twin series, the same report; in one of them a duo seat deleted its account
    first. The others get the same XP and gold, the deleted account none. In a
    flagged room with no other seat held it is settled at once; without the
    deletion the lowest seat that is present, or the end of the window, settles it."""
    async def body(env):
        twin = await hold_test.seed_series(env.conn, "ovt", flag=False)
        r = await _post("ovt", twin, 0)
        assert r.status_code == 200, ("the ordinary report", r.text)
        want = await _purse(env, twin)

        s = await hold_test.seed_series(env.conn, "ovt", flag=flag)
        g = (await hold_test.game_start(env, s, 0))["game_id"] if flag else None
        await _delete(env, s, monkeypatch)
        before = await _purse(env, s)
        r = await _post("ovt", s, 0, g)
        assert r.status_code == 200, ("RED BEFORE: 404, the others' game was refused", r.status_code, r.text)
        got = await _purse(env, s)
        assert got[:2] == want[:2] and got[0][0] > 0, (got, want)
        assert got[GONE] == before[GONE] and await _ledger(env, s, GONE) == 0, \
            ("a deleted account is paid", before, got)
        row = await env.conn.fetchrow(
            "SELECT solo_id, duo_a_id, duo_b_id FROM ovt_matches WHERE series_id = $1", s.sid)
        assert {row["solo_id"], row["duo_a_id"], row["duo_b_id"]} == {p for p, _ in s.seats}

        again = await _post("ovt", s, 0, g)
        assert again.status_code == 200 and await _purse(env, s) == got, \
            ("the same report a second time", again.status_code, again.text)
        assert await env.conn.fetchval(
            "SELECT count(*) FROM ovt_matches WHERE series_id = $1", s.sid) == 1
    _run(monkeypatch, body, "sdl12")


def test_the_deciding_1v2_game_pays_the_series_to_the_others_only(monkeypatch):
    """One game on record, then the deletion, then the report of the game that ends
    the series: the series completes, and its gold goes to the two who stay."""
    async def body(env):
        s = await hold_test.seed_series(env.conn, "ovt", flag=False)
        assert (await _post("ovt", s, 0)).status_code == 200
        rows = await _ledger(env, s, GONE)
        await _delete(env, s, monkeypatch)
        before = await _purse(env, s)
        r = await _post("ovt", s, 0, token="654321")
        assert r.status_code == 200, ("RED BEFORE: 404", r.status_code, r.text)
        assert r.json()["series_status"] == "completed", r.text
        after = await _purse(env, s)
        assert after[GONE] == before[GONE] and await _ledger(env, s, GONE) == rows, (before, after)
        paid = {x["player_id"] for x in await env.conn.fetch(
            "SELECT player_id FROM gold_transactions WHERE reference_id = $1"
            " AND reason IN ('ovt_series_win', 'ovt_series_loss')", str(s.sid))}
        assert paid == {s.pid(0), s.pid(1)}, ("series gold", paid)
    _run(monkeypatch, body, "sdl12s")


def test_a_1v2_report_journaled_before_the_deletion_still_settles(monkeypatch):
    """A flagged room: the report waits in its window, then a player it names deletes
    the account. The kept report gets the new name, so the window can settle it."""
    async def body(env):
        s = await hold_test.seed_series(env.conn, "ovt")
        g = (await hold_test.game_start(env, s, 0))["game_id"]
        r = await _post("ovt", s, 0, g)
        assert r.status_code == 202, ("fixture: the report waits", r.status_code, r.text)
        raw = s.steam(GONE)
        tomb = await _delete(env, s, monkeypatch)
        text = await _journal(env, s)
        assert raw not in text and tomb in text, ("the kept report's name for the seat", tomb)
        assert OLD not in text and '"p1"' in text, ("RED BEFORE: the old display name stays", text)
        await _window_ends(env, s)
        assert await env.conn.fetchval(
            "SELECT count(*) FROM ovt_matches WHERE series_id = $1", s.sid) == 1, \
            "RED BEFORE: the scrubbed report named nobody and was dropped"
        assert (await _purse(env, s))[GONE] == (0, 0)
    _run(monkeypatch, body, "sdl12j")


@pytest.mark.parametrize("status", ["dc_incomplete", "active"], ids=["ended", "left_open"])
def test_a_2v2_report_with_a_deleted_seat_is_kept_for_staff(monkeypatch, status):
    """The deletion ends a begun 2v2 for staff to decide; `left_open` is the rare one it
    could not end (its row was held). Either way the others' report is on file under
    the seat's new name, and nothing is settled or paid by it."""
    async def body(env):
        s = await hold_test.seed_series(env.conn, "team", flag=False)
        await env.conn.execute("UPDATE team_series SET spawn_confirmations = 4 WHERE id = $1", s.sid)
        raw = s.steam(GONE)
        tomb = await _delete(env, s, monkeypatch)
        assert await env.conn.fetchval(
            "SELECT status FROM team_series WHERE id = $1", s.sid) == "dc_incomplete"
        await env.conn.execute("UPDATE team_series SET status = $2 WHERE id = $1", s.sid, status)
        before = await _purse(env, s)
        r = await _post("team", s, 0)
        assert r.status_code == 400, (r.status_code, r.text)
        kept = await _kept(env, s)
        assert len(kept) == 1, ("RED BEFORE: refused and nothing kept", kept)
        assert kept[0]["reason"] == "series_" + status and raw not in kept[0]["body"] \
            and tomb in kept[0]["body"], kept
        assert await _purse(env, s) == before and await env.conn.fetchval(
            "SELECT count(*) FROM team_matches WHERE series_id = $1", s.sid) == 0
    _run(monkeypatch, body, "sdl22")


@pytest.mark.parametrize("walked", [True, False], ids=["behind the walk", "in front of the walk"])
@pytest.mark.parametrize("planted", [False, True], ids=["as it is", "red without the mend"])
@pytest.mark.parametrize("figures", [{}, {"t1_game_points": 1, "t2_game_points": 0}], ids=["no game points", "both game points"])
def test_a_held_2v2_report_sent_again_behind_the_deletion_is_not_kept_twice(monkeypatch, walked, planted, figures):
    """The report was on file for staff before the account was deleted. Sent again it carries the seat's new name, and is
    known by the text it was sent with (_quarantine_same_report)."""
    async def body(env):
        if planted:
            monkeypatch.setattr(main, "_quarantine_same_report",
                                lambda mode, stored, incoming, as_sent: main._quarantine_same_payload(stored, incoming))
        s = await hold_test.seed_series(env.conn, "team", flag=False)
        await env.conn.execute(
            "UPDATE team_series SET spawn_confirmations = 4, status = 'dc_incomplete' WHERE id = $1", s.sid)
        raw, report = s.steam(GONE), json.dumps({**reports_test.team_report(s, 0, None), **figures})

        async def send():
            r = await reports_test._call("POST", "/api/v1/team/matches", s.steam(0), json.loads(report))
            assert r.status_code == 400, (r.status_code, r.text)
            return await _kept(env, s)
        (first,) = await send()
        assert raw in first["body"] and OLD in first["body"], "premise: held as it was sent"
        assert {k: v for k, v in json.loads(first["body"]).items() if k in ("t1_game_points", "t2_game_points")} == figures, (
            "premise: the row holds the figures that came and no key for one that did not", first["body"][:300])
        await _delete(env, s, monkeypatch)
        if walked:
            monkeypatch.setattr(database, "async_session", env.sm)
            assert (await main._quarantine_scrub_pass())["closed"] == 1
        assert [len(await send()) for _ in range(2)] == ([2, 2] if planted else [1, 1]), "a repeat is a second row"
        if walked and not planted:
            ((kept,),) = [await _kept(env, s)]
            assert raw not in kept["body"] and OLD not in kept["body"], kept
    _run(monkeypatch, body, "sdl22r")


async def _ended_2v2(env, name, card):
    """A begun 2v2 that staff have to decide, and seat 0's report of it: the seat GONE is called `name`, seat 0 picked `card`."""
    s = await hold_test.seed_series(env.conn, "team", flag=False)
    await env.conn.execute(
        "UPDATE team_series SET spawn_confirmations = 4, status = 'dc_incomplete' WHERE id = $1", s.sid)
    report = reports_test.team_report(s, 0, None)
    report["t2a"]["display_name"] = name
    report["t1a"]["cards"] = [{"card_name": card, "pick_order": 1, "round_number": 1}]
    return s, json.loads(json.dumps(report))


async def _send_2v2(env, s, report):
    r = await reports_test._call("POST", "/api/v1/team/matches", s.steam(0), json.loads(json.dumps(report)))
    assert r.status_code == 400, (r.status_code, r.text)
    return [json.loads(k["body"]) for k in await _kept(env, s)]


@pytest.mark.parametrize("name,card,other", [("Poison", "Poison", "Poison+"), ("ann", "Cannon", "Cannoneer")],
                         ids=["the whole name", "a part of a word"])
def test_a_2v2_report_that_differs_in_a_card_quoting_the_deleted_player_is_kept_beside_the_walked_row(
        monkeypatch, name, card, other):
    """The held report has a card named like the player (or a word with the name in it), the player's account is deleted
    and the walk rewrote the row; then a report comes that differs in that card only. Both are kept."""
    async def body(env):
        s, first = await _ended_2v2(env, name, card)
        assert len(await _send_2v2(env, s, first)) == 1, "premise: held as it was sent"
        await _delete(env, s, monkeypatch)
        monkeypatch.setattr(database, "async_session", env.sm)
        assert (await main._quarantine_scrub_pass())["closed"] == 1
        first["t1a"]["cards"][0]["card_name"] = other
        kept = await _send_2v2(env, s, first)
        assert len(kept) == 2, "RED BEFORE: the second report was taken for the first and dropped"
        assert [b["t1a"]["cards"][0]["card_name"] for b in kept] == [main.QSCRUB_TEXT_GONE] * 2, kept
    _run(monkeypatch, body, "sdl22d")


def test_a_2v2_report_that_comes_after_the_walk_is_kept_without_the_texts_that_quote_the_deleted_player(monkeypatch):
    """The deletion's walk has ended; then the first report of the game comes, its card and its version text quoting the
    player's old name and old id. The row for staff holds neither, and all else as it was sent, under the seat's new name.
    The same report without a quote is kept as it is, and a repeat of it adds no row."""
    async def body(env):
        for quoted in (False, True):
            s, sent = await _ended_2v2(env, "Qzxvlate", "by Qzxvlate" if quoted else "Buckshot")
            raw = s.steam(GONE)
            sent["game_version"] = "v %s" % raw if quoted else "1.41.0"
            tomb = await _delete(env, s, monkeypatch)
            with monkeypatch.context() as patch:
                patch.setattr(database, "async_session", env.sm)
                assert (await main._quarantine_scrub_pass())["closed"] == 1, "premise: the walk has ended"
            (kept,) = await _send_2v2(env, s, sent)
            text = json.dumps(kept).casefold()
            assert raw not in text and "qzxvlate" not in text, "RED BEFORE: the row quotes the deleted player"
            want = json.loads(json.dumps(sent))
            want["t2a"].update(steam_id=tomb, display_name="[Deleted User]")
            if quoted:
                want["game_version"] = want["t1a"]["cards"][0]["card_name"] = main.QSCRUB_TEXT_GONE
            want = main._held_report_body(main.TeamMatchReport.model_validate(want))
            assert json.loads(json.dumps(want, default=str)) == kept
            if not quoted:
                assert len(await _send_2v2(env, s, sent)) == 1, "a repeat is a second row"
    _run(monkeypatch, body, "sdl22q")


@pytest.mark.parametrize("plain", [False, True], ids=["as it is", "the plain dump is another text"])
def test_the_text_a_repeat_is_known_by_is_the_text_on_file(monkeypatch, plain):
    """_report_as_sent has to write what the capture writes (_held_report_body). The comparison forgives a key that one
    side lacks, so no repeat would show a difference: the two texts are compared here, key by key. The report has no
    game points, which the plain dump writes as null and the row does not hold."""
    async def body(env):
        s = await hold_test.seed_series(env.conn, "team", flag=False)
        await env.conn.execute(
            "UPDATE team_series SET spawn_confirmations = 4, status = 'dc_incomplete' WHERE id = $1", s.sid)
        sent = json.dumps(reports_test.team_report(s, 0, None))
        r = await reports_test._call("POST", "/api/v1/team/matches", s.steam(0), json.loads(sent))
        assert r.status_code == 400, (r.status_code, r.text)
        (kept,) = await _kept(env, s)
        report = main.TeamMatchReport.model_validate(json.loads(sent))
        noted = json.dumps(report.model_dump(), default=str) if plain else main._report_as_sent(report, [s.steam(GONE)])[0]
        on_file, noted = json.loads(kept["body"]), json.loads(noted)
        other = sorted(k for k in on_file.keys() | noted.keys() if on_file.get(k, "absent") != noted.get(k, "absent"))
        assert other == (["t1_game_points", "t2_game_points"] if plain else []), "the noted text is not the one on file"
    _run(monkeypatch, body, "sdl22t")


def test_only_the_series_own_deleted_member_is_taken(monkeypatch):
    """Refused as before: an id no account ever had, a deleted account in a series
    nobody deleted from, and a series with two deleted members (nobody can say which is which)."""
    async def body(env):
        other = await hold_test.seed_series(env.conn, "ovt", flag=False)
        stranger = other.steam(GONE)
        await _delete(env, other, monkeypatch)

        for wrong in ("s2neverknown0", stranger):
            s = await hold_test.seed_series(env.conn, "ovt", flag=False)
            if wrong != stranger:
                await _delete(env, s, monkeypatch)
            s.seats = [s.seats[0], s.seats[1], (s.seats[2][0], wrong)]
            r = await _post("ovt", s, 0)
            assert r.status_code == 404, (wrong, r.status_code, r.text)
            assert await env.conn.fetchval(
                "SELECT count(*) FROM ovt_matches WHERE series_id = $1", s.sid) == 0

        s = await hold_test.seed_series(env.conn, "ovt", flag=False)
        for victim in (1, 2):
            await _delete(env, s, monkeypatch, victim=victim)
        assert (await _post("ovt", s, 0)).status_code == 404
        # the 404 alone would also stand if one of the two had been named by a guess
        report = main.OvtMatchReport.model_validate(reports_test.ovt_report(s, 0))
        before = report.model_dump()
        async with env.sm() as db:
            assert await main._series_name_deleted_seats(db, "ovt", s.sid, report) == frozenset()
        assert report.model_dump() == before, "one of two deleted seats was named by a guess"
    _run(monkeypatch, body, "sdlno")


# -- another seat is held -------------------------------------------------------

def _watch(patch, texts):
    """Every statement of the api from here on, with its first bind value."""
    execute = AsyncSession.execute

    async def seen(db, statement, params=None, *args, **kwargs):
        texts.append((" ".join(str(statement).split()), params.get("sid") if isinstance(params, dict) else None))
        return await execute(db, statement, params, *args, **kwargs)
    patch.setattr(AsyncSession, "execute", seen)


@pytest.mark.parametrize("back", [True, False], ids=["comes_back", "stays_away"])
def test_a_late_1v2_report_waits_for_another_seat_that_is_held(monkeypatch, back):
    """Seat 1 lost its connection and its seat is held for it; then seat 2 deletes the
    account; then the report of that game comes. It takes the window's rule like any
    report: it waits, is recorded and paid when seat 1 is back in the game, and does
    not count when seat 1 stays away."""
    async def body(env):
        s, g, hid = await hold_test.held(env, "ovt", held_seat=1)
        await _no_queue_rows(env, s)
        raw = s.steam(GONE)
        tomb = await _delete(env, s, monkeypatch)
        assert await _open(env, s), "fixture: the series goes on"
        before = await _purse(env, s)
        texts = []
        with monkeypatch.context() as patch:
            _watch(patch, texts)
            r = await _post("ovt", s, 0, g)
        assert r.status_code == 202 and r.json().get("state") == "held", \
            ("RED BEFORE: settled past the seat that is held", r.status_code, r.text)
        assert await reports_test.recorded(env, "ovt", s) == [] and await _purse(env, s) == before
        text = await _journal(env, s)
        assert raw not in text and OLD not in text, ("the waiting report names the deleted account", text)
        # the deleted member's key is one of the ordered first pass, not a late one
        keyed = [i for i, (x, sid) in enumerate(texts) if "pg_advisory_xact_lock" in x and sid == tomb]
        holds = [i for i, (x, _) in enumerate(texts) if "FROM match_seat_holds" in x]
        assert keyed and holds and keyed[0] < holds[0], (keyed, holds)

        if back:
            assert (await hold_test.claim(env, s, 1, hid))["status"] == "claimed"
            seen = [(10, s.steam(0)), (21, s.steam(1))]
            await hold_test.beat(env, s, 0, seen=seen)
            assert (await hold_test.bind(env, s, 1, hid, 21))["status"] == "bound"
            await hold_test.beat(env, s, 0, seen=seen)
            assert (await hold_test.entered(env, s, 1, hid, g, 21))["status"] == "entered"
            await _window_ends(env, s)
            assert len(await reports_test.recorded(env, "ovt", s)) == 1
            after = await _purse(env, s)
            assert after[0] > before[0] and after[1] > before[1] and after[GONE] == before[GONE], \
                (before, after)
            assert await _ledger(env, s, GONE) == 0
            return
        await _hold_lapses(env, hid)
        window, _ = await reports_test.window_state(env, s, g)
        assert window["superseded_at"] is not None and window["settled_at"] is None, dict(window)
        r = await _post("ovt", s, 0, g)
        assert r.status_code == 202 and r.json().get("state") == "superseded", \
            ("RED BEFORE: settled after the hold ran out", r.status_code, r.text)
        assert await reports_test.recorded(env, "ovt", s) == [] and await _purse(env, s) == before
    _run(monkeypatch, body, "sdl12h")


def test_the_next_1v2_game_without_an_id_is_recorded(monkeypatch):
    """Game 1 is on record and its window closed. The account that then goes was the
    room's master, so game 2 has no id of its own, and the only game of the room is the
    first. Game 2 is recorded and paid; in the window it would read as a second report of
    game 1."""
    async def body(env):
        s = await hold_test.seed_series(env.conn, "ovt")
        g = (await hold_test.game_start(env, s, GONE))["game_id"]
        assert (await _post("ovt", s, 0, g)).status_code == 202
        await _window_ends(env, s)
        assert len(await reports_test.recorded(env, "ovt", s)) == 1, "fixture: game 1 is on record"
        await _delete(env, s, monkeypatch)
        before = await _purse(env, s)
        r = await _post("ovt", s, 0, token="654321")
        assert r.status_code == 200, ("RED BEFORE: 404", r.status_code, r.text)
        assert len(await reports_test.recorded(env, "ovt", s)) == 2
        after = await _purse(env, s)
        assert after[0] > before[0] and after[GONE] == before[GONE], (before, after)
    _run(monkeypatch, body, "sdl12n")


@pytest.mark.parametrize("came_back", [True, False], ids=["came_back", "still_away"])
def test_a_game_with_a_hold_the_deleted_account_opened_counts(monkeypatch, came_back):
    """Ruled 23 Dec 2026: seat 2 opened the hold for seat 1 and then deleted the account,
    which takes that hold with it. The game counts for the others as it was played,
    whether seat 1 was back by then or not."""
    async def body(env):
        s, g, _ = await hold_test.opened_series(env, "ovt", held=1, opener=GONE)
        opened = (await hold_test.open_hold(env, s, 1, GONE, g)).json()
        assert opened["status"] == "opened", opened
        await _no_queue_rows(env, s)
        if came_back:
            hid = opened["hold_id"]
            await hold_test.claim(env, s, 1, hid)
            seen = [(10, s.steam(0)), (21, s.steam(1))]
            await hold_test.beat(env, s, 0, seen=seen)
            await hold_test.bind(env, s, 1, hid, 21)
            await hold_test.beat(env, s, 0, seen=seen)
            assert (await hold_test.entered(env, s, 1, hid, g, 21))["status"] == "entered"
        await _delete(env, s, monkeypatch)
        assert await env.conn.fetchval(
            "SELECT count(*) FROM match_seat_holds WHERE room_name = $1", s.room) == 0
        before = await _purse(env, s)
        r = await _post("ovt", s, 0, g)
        assert r.status_code == 200, ("RED BEFORE: 404", r.status_code, r.text)
        assert len(await reports_test.recorded(env, "ovt", s)) == 1
        after = await _purse(env, s)
        assert after[0] > before[0] and after[1] > before[1] and after[GONE] == before[GONE], (before, after)
    _run(monkeypatch, body, "sdl12o")


@pytest.mark.parametrize("case", ["waited_before_the_deletion", "nobody_held", "another_seat_held"])
def test_a_2v2_report_of_a_flagged_room_keeps_no_name_of_the_deleted(monkeypatch, case):
    """The deletion ends the 2v2 for staff. A report that already waited in the window goes
    to the quarantine, and so does one that comes after, also with another seat held: nobody
    comes back to an ended series, so there is nothing to wait for. In every case the deleted
    account's Steam id and display name are in neither table, and nothing is settled or paid."""
    async def body(env):
        if case == "another_seat_held":
            s, g, _ = await hold_test.held(env, "team", held_seat=1)
        else:
            s = await hold_test.seed_series(env.conn, "team")
            g = (await hold_test.game_start(env, s, 0))["game_id"]
        await env.conn.execute("UPDATE team_series SET spawn_confirmations = 4 WHERE id = $1", s.sid)
        raw = s.steam(GONE)
        if case == "waited_before_the_deletion":
            assert (await _post("team", s, 0, g)).status_code == 202
            assert OLD in await _journal(env, s), "fixture: the waiting report has the name"
        tomb = await _delete(env, s, monkeypatch)
        assert await env.conn.fetchval(
            "SELECT status FROM team_series WHERE id = $1", s.sid) == "dc_incomplete"
        before = await _purse(env, s)
        if case == "waited_before_the_deletion":
            await _window_ends(env, s)
        else:
            r = await _post("team", s, 0, g)
            assert r.status_code == 400, ("RED BEFORE: 404, or 202 and then never on staff's table",
                                          r.status_code, r.text)
        on_file = [k["body"] for k in await _kept(env, s)]
        assert len(on_file) == 1 and tomb in on_file[0] and '"p1"' in on_file[0], \
            ("RED BEFORE: nothing on file", on_file)
        for body_text in on_file + [await _journal(env, s)]:
            assert raw not in body_text and OLD not in body_text, \
                ("RED BEFORE: the old name stays on file", body_text)
        assert await _purse(env, s) == before and await env.conn.fetchval(
            "SELECT count(*) FROM team_matches WHERE series_id = $1", s.sid) == 0
    _run(monkeypatch, body, "sdl22w")


# -- the report came before the deletion ----------------------------------------
#
# The reporters have their 202 and do not send again, so what the deletion makes of the
# report is the game's end. It has to be the end a report has that comes after it.

async def _armed(env, s):
    """The window is open and ends within its 30 seconds; the janitor needs no help."""
    w = await env.conn.fetchrow(
        "SELECT settled_at, superseded_at, settle_after <= clock_timestamp() + interval '31 seconds' AS soon"
        "  FROM match_report_windows WHERE room_name = $1", s.room)
    assert w["settled_at"] is None and w["superseded_at"] is None and w["soon"], \
        ("RED BEFORE: the deletion closed the window over the waiting report", dict(w))


async def _states(env, s):
    return sorted(r["state"] for r in await env.conn.fetch(
        "SELECT state FROM match_report_journal WHERE room_name = $1", s.room))


async def _comes_back(env, s, g, hid, seat=1):
    seen = [(10, s.steam(0)), (21, s.steam(seat))]
    assert (await hold_test.claim(env, s, seat, hid))["status"] == "claimed"
    await hold_test.beat(env, s, 0, seen=seen)
    assert (await hold_test.bind(env, s, seat, hid, 21))["status"] == "bound"
    await hold_test.beat(env, s, 0, seen=seen)
    assert (await hold_test.entered(env, s, seat, hid, g, 21))["status"] == "entered"


async def _both_paid(env, s, before):
    assert len(await reports_test.recorded(env, "ovt", s)) == 1, "the game is on record once"
    after = await _purse(env, s)
    assert after[0] > before[0] and after[1] > before[1] and after[GONE] == before[GONE], (before, after)
    assert await _ledger(env, s, GONE) == 0


@pytest.mark.parametrize("case", ["came_back", "still_away", "own_seat_held"])
def test_a_1v2_report_that_came_before_the_deletion_counts_like_a_later_one(monkeypatch, case):
    """The account that goes had opened the hold for seat 1, or its own seat was held. The
    report is on file: in the window when seat 1 had come back, held when not. After the
    deletion the window runs from now, the game is recorded once and the two others are
    paid, as test_a_game_with_a_hold_the_deleted_account_opened_counts has it for a
    report that comes later."""
    async def body(env):
        held_seat, opener = (GONE, 0) if case == "own_seat_held" else (1, GONE)
        s, g, _ = await hold_test.opened_series(env, "ovt", held=held_seat, opener=opener)
        opened = (await hold_test.open_hold(env, s, held_seat, opener, g)).json()
        assert opened["status"] == "opened", opened
        await _no_queue_rows(env, s)
        reporters = (0,)
        if case == "came_back":
            await _comes_back(env, s, g, opened["hold_id"])
            for i in range(3):     # nobody is seen present, so no report settles by itself
                await hold_test.backdate_presence(env, s, i, 600)
            reporters = (0, 1)
        for i in reporters:
            r = await _post("ovt", s, i, g)
            assert r.status_code == 202, ("fixture: the report waits", i, r.status_code, r.text)
        assert await _states(env, s) == (["journaled"] * 2 if case == "came_back" else ["held"])
        before = await _purse(env, s)

        await _delete(env, s, monkeypatch)
        assert await _states(env, s) == ["journaled"] * len(reporters), "RED BEFORE: superseded"
        await _armed(env, s)
        await _window_ends(env, s)
        await _both_paid(env, s, before)
    _run(monkeypatch, body, "sdl12e")


@pytest.mark.parametrize("back", [True, False], ids=["comes_back", "stays_away"])
def test_an_early_1v2_report_goes_on_waiting_for_another_members_hold(monkeypatch, back):
    """Two holds in one game: the deleted account's own, over since it came back, and the
    one of seat 1, open. The report waited for the first; it waits for the second now, and
    the second decides: recorded with the return, superseded without it."""
    async def body(env):
        s, g, hid = await hold_test.held(env, "ovt", held_seat=1)
        await _no_queue_rows(env, s)
        await reports_test.entered_hold(env, s, GONE, g)
        assert (await _post("ovt", s, 0, g)).json().get("state") == "held", "fixture"
        await env.conn.execute(
            "UPDATE match_report_journal SET payload = jsonb_set(payload, '{_causal_hold_id}', to_jsonb(("
            "  SELECT CAST(id AS text) FROM match_seat_holds WHERE room_name = $1 AND player_id = $2)))"
            " WHERE room_name = $1", s.room, s.pid(GONE))
        before = await _purse(env, s)
        await _delete(env, s, monkeypatch)
        assert await _states(env, s) == ["held"], ("RED BEFORE: superseded, seat 1 or not", await _states(env, s))
        if back:
            await _comes_back(env, s, g, hid)
            await main._report_window_janitor()
            await _window_ends(env, s)
            await _both_paid(env, s, before)
            return
        await _hold_lapses(env, hid)
        assert await _states(env, s) == ["superseded"]
        assert await reports_test.recorded(env, "ovt", s) == [] and await _purse(env, s) == before
    _run(monkeypatch, body, "sdl12w")


async def _runs_out_behind_the_deletion(env, s, hid):
    """100 seconds pass: the hold, begun before the deletion and open at it, has run out."""
    await env.conn.execute(
        "UPDATE players SET deleted_at = deleted_at - interval '95 seconds' WHERE id = $1", s.pid(GONE))
    await hold_test.shift_hold(env, hid, 100)
    async with env.sm() as db:
        await main._match_hold.hold_sweep(db)


@pytest.mark.parametrize("mode", ["ovt", "team"])
def test_a_hold_that_was_open_when_the_deletion_ended_the_series_decides_nothing(monkeypatch, mode):
    """Seat 1 is held, one report waits for it, and the deletion ends the series, to which
    seat 1 cannot come back. The waiting report ends as the one that comes after the
    deletion: 1v2 recorded, 2v2 with staff. Then the window is closed and the janitor
    does not come back to that hold."""
    async def body(env):
        s, g, hid = await hold_test.held(env, mode, held_seat=1)
        if mode == "team":
            await env.conn.execute("UPDATE team_series SET spawn_confirmations = 4 WHERE id = $1", s.sid)
        r = await _post(mode, s, 0, g)
        assert r.json().get("state") == "held", ("fixture", r.text)
        tomb = await _delete(env, s, monkeypatch)
        assert await env.conn.fetchval(
            "SELECT status FROM %s WHERE id = $1" % ("team_series" if mode == "team" else "ovt_series"),
            s.sid) == ("dc_incomplete" if mode == "team" else "canceled"), "fixture: the series is over"
        await _runs_out_behind_the_deletion(env, s, hid)
        await main._report_window_janitor()
        if mode == "team":
            kept = await _kept(env, s)
            assert len(kept) == 1 and tomb in kept[0]["body"], ("RED BEFORE: superseded, staff never see it", kept)
            assert await _states(env, s) == ["kept"]
        else:
            assert len(await reports_test.recorded(env, mode, s)) == 1, "RED BEFORE: superseded"
        w = await env.conn.fetchrow(
            "SELECT settled_at, superseded_at FROM match_report_windows WHERE room_name = $1", s.room)
        assert w["settled_at"] is not None or w["superseded_at"] is not None, "the window is still open"
        assert await main._report_window_janitor() == {}, "the janitor comes back to this hold at every tick"

        # the same, for a report that comes only now
        late = await _post(mode, s, 3 if mode == "team" else 1, g)
        assert late.status_code == (400 if mode == "team" else 200), (late.status_code, late.text)
        assert len(await reports_test.recorded(env, mode, s)) == (0 if mode == "team" else 1)
    _run(monkeypatch, body, "sdlend")


def test_a_late_1v2_report_of_a_canceled_series_does_not_wait(monkeypatch):
    """The deletion cancels a 1v2 with no game on record while seat 1 is held. The late
    report is recorded at once; waiting for seat 1 would have lost the game."""
    async def body(env):
        s, g, _ = await hold_test.held(env, "ovt", held_seat=1)
        await _delete(env, s, monkeypatch)
        assert not await _open(env, s), "fixture: canceled"
        before = await _purse(env, s)
        r = await _post("ovt", s, 0, g)
        assert r.status_code == 200, ("RED BEFORE: 202, and superseded when the hold runs out", r.text)
        await _both_paid(env, s, before)
    _run(monkeypatch, body, "sdl12c")


def test_a_seat_that_had_stayed_away_before_the_deletion_still_decides(monkeypatch):
    """The hold of seat 1 ran out, then the deletion ended the series. That game did not
    count before the deletion, and it does not count after it."""
    async def body(env):
        s, g, hid = await hold_test.held(env, "ovt", held_seat=1)
        await hold_test.shift_hold(env, hid, 300)
        await _delete(env, s, monkeypatch)
        assert not await _open(env, s), "fixture: canceled"
        r = await _post("ovt", s, 0, g)
        assert r.status_code == 202 and r.json().get("state") == "superseded", (r.status_code, r.text)
        assert await reports_test.recorded(env, "ovt", s) == []
    _run(monkeypatch, body, "sdl12b")


@pytest.mark.parametrize("report", ["early", "late"])
def test_a_hold_that_began_after_the_deletion_decides_as_ever(monkeypatch, report):
    """The account is deleted and the 1v2 goes on; later seat 1 is held and stays away, so
    that game does not count. The series ends after that. A report of the game does not
    count then either, whether it waited for the hold or comes when all is over."""
    async def body(env):
        s, g, hid = await hold_test.held(env, "ovt", held_seat=1)
        await _no_queue_rows(env, s)
        await _delete(env, s, monkeypatch)
        assert await _open(env, s), "fixture: the series goes on"
        # _hold_lapses moves the hold 300 seconds back: the deletion stands before its begin
        await env.conn.execute(
            "UPDATE players SET deleted_at = deleted_at - interval '400 seconds' WHERE id = $1", s.pid(GONE))
        before = await _purse(env, s)
        if report == "early":
            assert (await _post("ovt", s, 0, g)).json().get("state") == "held", "fixture"
        await env.conn.execute("UPDATE ovt_series SET status = 'canceled' WHERE id = $1", s.sid)
        await _hold_lapses(env, hid)
        r = await _post("ovt", s, 0, g)
        assert r.status_code == 202 and r.json().get("state") == "superseded", \
            ("RED BEFORE: taken for a hold the deletion had cut off, and recorded", r.status_code, r.text)
        assert await reports_test.recorded(env, "ovt", s) == [] and await _purse(env, s) == before
    _run(monkeypatch, body, "sdl12a")


def test_an_early_and_a_late_report_of_one_game_are_recorded_once(monkeypatch):
    """Seat 0's report waits in its window when seat 2 deletes the account. Seat 1's report
    of the same game comes after it and is recorded at once. Then the window ends: the
    waiting report finds the game on record, is kept, and nobody is paid a second time."""
    async def body(env):
        s = await hold_test.seed_series(env.conn, "ovt")
        g = (await hold_test.game_start(env, s, 0))["game_id"]
        await _no_queue_rows(env, s)
        assert (await _post("ovt", s, 0, g)).status_code == 202, "fixture: the report waits"
        before = await _purse(env, s)
        await _delete(env, s, monkeypatch)
        r = await _post("ovt", s, 1, g)
        assert r.status_code == 200, (r.status_code, r.text)
        await _both_paid(env, s, before)
        paid = await _purse(env, s)
        assert await _states(env, s) == ["journaled"], "fixture: the early report still waits"
        await _window_ends(env, s)
        assert await _states(env, s) == ["kept"]
        await _both_paid(env, s, before)
        assert await _purse(env, s) == paid, ("paid twice", paid, await _purse(env, s))
    _run(monkeypatch, body, "sdl12t")


def test_a_deletion_between_the_names_and_the_keys_is_answered_try_again(monkeypatch):
    """The report read the members' names, then the deletion committed: the seat's new name
    is not among the keys the report holds. It takes no key late (two reports could wait
    for each other); it answers 503 with nothing written, and sent again it counts."""
    async def body(env):
        s = await hold_test.seed_series(env.conn, "ovt")
        g = (await hold_test.game_start(env, s, 0))["game_id"]
        await _delete(env, s, monkeypatch)

        async def nobody_yet(db, members):
            return set()
        with monkeypatch.context() as patch:
            patch.setattr(main, "_series_deleted_names", nobody_yet)
            r = await _post("ovt", s, 0, g)
        assert r.status_code == 503 and r.json()["detail"] == "report_window_retry", (r.status_code, r.text)
        assert await reports_test.recorded(env, "ovt", s) == [] and await _journal(env, s) == ""
        assert (await _post("ovt", s, 0, g)).status_code == 200
        assert len(await reports_test.recorded(env, "ovt", s)) == 1
    _run(monkeypatch, body, "sdl12r")


@pytest.mark.parametrize("mode", ["ovt", "team"])
def test_a_deletion_under_the_windows_settle_leaves_no_key_to_be_asked_for_late(monkeypatch, mode):
    """The janitor read the names of an expired window; then the deletion commits, and a late
    receipt of the same game has the key of the new name and is about to ask for seat 1's. RED
    BEFORE: the janitor took the old names' keys and asked for the new one behind them, so each
    of the two waited for a key of the other. It gives its keys back at once and waits for
    nothing; the next tick has every name in one pass and ends the game."""
    from sqlalchemy import text
    key = "SELECT %s(hashtext(CAST(:sid AS text)))"

    async def body(env):
        s = await hold_test.seed_series(env.conn, mode)
        g = (await hold_test.game_start(env, s, 0))["game_id"]
        if mode == "team":
            await env.conn.execute("UPDATE team_series SET spawn_confirmations = 4 WHERE id = $1", s.sid)
        assert (await _post(mode, s, 0, g)).status_code == 202, "fixture: the report waits"
        await env.conn.execute(
            "UPDATE match_report_windows SET settle_after = clock_timestamp() - interval '1 second'"
            " WHERE room_name = $1", s.room)
        guard, seen = main._match_hold._guard_identities, []
        async with env.sm() as late:
            async def between(db, steam_ids):
                if not seen:
                    seen.append("under way")
                    seen.append(await _delete(env, s, monkeypatch))
                    await late.execute(text(key % "pg_advisory_xact_lock"), {"sid": seen[1]})
                return await guard(db, steam_ids)
            with monkeypatch.context() as patch:
                patch.setattr(main._match_hold, "_guard_identities", between)
                out = await main._report_window_janitor()
            free = (await late.execute(text(key % "pg_try_advisory_xact_lock"), {"sid": s.steam(1)})).scalar()
            await late.rollback()
        assert len(seen) == 2 and out == {"retry": 1}, ("RED BEFORE: it waited for the new name's key", seen, out)
        assert free, "the late receipt goes on"
        assert await _states(env, s) == ["journaled"] and seen[1] in await _journal(env, s)

        out = await main._report_window_janitor()
        ends = await reports_test.recorded(env, "ovt", s) if mode == "ovt" else await _kept(env, s)
        assert len(ends) == 1, ("the next tick ends the game", out, ends)
    _run(monkeypatch, body, "sdlkey")


async def _told(s, g, start, lasted):
    """Seat 0's report of the game that began at `start` and lasted `lasted` seconds, as
    v1.41.0 sends it: the digits of its room name are that start in UTC."""
    body = reports_test.ovt_report(s, 0, g, token=start.strftime("%H%M%S"))
    body["match_duration"] = lasted
    return await reports_test._call("POST", "/api/v1/ovt/matches", s.steam(0), body)


def test_a_late_1v2_report_is_measured_against_its_own_game(monkeypatch):
    """Seat 1's hold in game 1 ran out, so game 1 does not count. Then the three play game
    2, in which nobody was held. A report of game 1 that comes now without an id lasted
    longer than the server has known game 2, so it is game 1's and still does not count:
    asked of the room's latest game, no hold stands against it, and it would be recorded
    and paid. Game 2's own report counts."""
    async def body(env):
        s, g, hid = await hold_test.held(env, "ovt", held_seat=1)
        await _no_queue_rows(env, s)
        now = (await hold_test.dbclock(env)).replace(microsecond=0)
        first, second = now - timedelta(minutes=20), now - timedelta(minutes=5)
        await env.conn.execute("UPDATE ovt_series SET created_at = $2 WHERE id = $1",
                               s.sid, now - timedelta(minutes=30))
        await env.conn.execute("UPDATE match_games SET started_at = $2 WHERE id = $1::uuid", str(g), first)
        await _delete(env, s, monkeypatch)
        assert await _open(env, s), "fixture: the series goes on"
        r = await _told(s, g, first, 600)
        assert r.status_code == 202 and r.json().get("state") == "held", ("fixture", r.status_code, r.text)
        await _hold_lapses(env, hid)
        assert await _states(env, s) == ["superseded"], "fixture: game 1 does not count"
        started = await hold_test.game_start(env, s, 0, prev=g)
        assert started["status"] == "ok" and started["minted"], ("fixture: game 2 has a row", started)
        later = started["game_id"]
        await env.conn.execute("UPDATE match_games SET started_at = $2 WHERE id = $1::uuid", str(later), second)
        before = await _purse(env, s)

        r = await _told(s, None, first, 600)
        assert await reports_test.recorded(env, "ovt", s) == [] and await _purse(env, s) == before, \
            ("game 1 was judged by game 2, and recorded", r.status_code, r.text)
        assert r.status_code == 202, (r.status_code, r.text)

        r = await _told(s, later, second, 290)
        assert r.status_code == 200, ("game 2 counts", r.status_code, r.text)
        assert len(await reports_test.recorded(env, "ovt", s)) == 1
        after = await _purse(env, s)
        assert after[0] > before[0] and after[GONE] == before[GONE], (before, after)
    _run(monkeypatch, body, "sdl12g")


# -- a late report whose texts quote the deleted player -------------------------
#
# In every report below seat 1, who stays, is called Jo<the old name>na and picked a card called like the deleted player.

LATE_QUOTES = [("Poison", "by Poison %s", main.QSCRUB_TEXT_GONE), ("a", "v1.1.2.a75ee335a", "v1.1.2.a75ee335a")]
LATE_QUOTE_IDS = ["name and id in the version text", "a version with a build"]


def _quoting(mode, s, g, name, version):
    make, gone, other = (reports_test.team_report, "t2a", "t1b") if mode == "team" else (
        reports_test.ovt_report, "duo_b", "duo_a")
    report = make(s, 0, g)
    report[gone]["display_name"] = name
    report[other].update(display_name="Jo%sna" % name, cards=[{"card_name": name, "pick_order": 1, "round_number": 1}])
    report["game_version"] = version.replace("%s", s.steam(GONE))
    return report


async def _send(mode, s, report):
    return await reports_test._call("POST", "/api/v1/%s/matches" % mode, s.steam(0), json.loads(json.dumps(report)))


def _is_unquoted(mode, s, body_text, tomb, name, version):
    """A kept body has the old id nowhere and the old name only in the card and in the other player's name."""
    assert s.steam(GONE) not in body_text, ("RED BEFORE: the old id is on file", body_text)
    body = json.loads(body_text)
    gone, other = (body["t2a"], body["t1b"]) if mode == "team" else (body["duo_b"], body["duo_a"])
    assert body["game_version"] == version, ("RED BEFORE: the version text as it was sent", body["game_version"])
    assert (gone["steam_id"], gone["display_name"]) == (tomb, "[Deleted User]"), gone
    assert (other["display_name"], other["cards"][0]["card_name"]) == ("Jo%sna" % name, name), other


@pytest.mark.parametrize("name,sent,left", LATE_QUOTES, ids=LATE_QUOTE_IDS)
def test_a_late_2v2_report_waits_and_is_held_for_staff_without_the_quote(monkeypatch, name, sent, left):
    """The deletion could not end the 2v2 (its row was held) and seat 1 is held, so the late report waits in the
    journal; a repeat of it is answered as the one on file. Then the series ends and staff get the report from the
    journal's row. Neither the journal nor the held row has the quote; the card, the other player's name and a
    well-formed version stay."""
    async def body(env):
        s, g, hid = await hold_test.held(env, "team", held_seat=1)
        await env.conn.execute("UPDATE team_series SET spawn_confirmations = 4 WHERE id = $1", s.sid)
        report = _quoting("team", s, g, name, sent)
        tomb = await _delete(env, s, monkeypatch)
        await env.conn.execute("UPDATE team_series SET status = 'active' WHERE id = $1", s.sid)
        for _ in range(2):
            r = await _send("team", s, report)
            assert r.status_code == 202 and r.json().get("state") == "held", ("premise: it waits", r.status_code, r.text)
        _is_unquoted("team", s, await _journal(env, s), tomb, name, left)
        await env.conn.execute("UPDATE team_series SET status = 'dc_incomplete' WHERE id = $1", s.sid)
        await _runs_out_behind_the_deletion(env, s, hid)
        await main._report_window_janitor()
        kept = await _kept(env, s)
        assert len(kept) == 1 and await _states(env, s) == ["kept"], ("premise: staff have it", kept)
        for text in (kept[0]["body"], await _journal(env, s)):
            _is_unquoted("team", s, text, tomb, name, left)
    _run(monkeypatch, body, "sdl22j")


@pytest.mark.parametrize("name,sent,left", LATE_QUOTES, ids=LATE_QUOTE_IDS)
def test_a_late_1v2_report_waits_and_is_recorded_without_the_quote(monkeypatch, name, sent, left):
    """Seat 1 is held, so the late report waits in the journal (a repeat is answered as the one on file); seat 1 comes
    back and the game is recorded. Neither the journal nor the game's row has the quote; the card is on record under
    its name and a well-formed version stays."""
    async def body(env):
        s, g, hid = await hold_test.held(env, "ovt", held_seat=1)
        await _no_queue_rows(env, s)
        report = _quoting("ovt", s, g, name, sent)
        tomb = await _delete(env, s, monkeypatch)
        before = await _purse(env, s)
        for _ in range(2):
            r = await _send("ovt", s, report)
            assert r.status_code == 202 and r.json().get("state") == "held", ("premise: it waits", r.status_code, r.text)
        _is_unquoted("ovt", s, await _journal(env, s), tomb, name, left)
        await _comes_back(env, s, g, hid)
        await _window_ends(env, s)
        await _both_paid(env, s, before)
        _is_unquoted("ovt", s, await _journal(env, s), tomb, name, left)
        await _recorded_1v2(env, s, name, left)
    _run(monkeypatch, body, "sdl12q")


async def _recorded_1v2(env, s, name, version):
    row = await env.conn.fetchrow(
        "SELECT m.game_version, to_jsonb(m)::text AS body FROM ovt_matches m WHERE m.series_id = $1", s.sid)
    assert row["game_version"] == version and s.steam(GONE) not in row["body"], ("RED BEFORE: the quote is on record", row)
    cards = await env.conn.fetch(
        "SELECT c.card_name FROM ovt_match_cards c JOIN ovt_matches m ON m.id = c.match_id WHERE m.series_id = $1", s.sid)
    assert [c["card_name"] for c in cards] == [name], "the card keeps its name"


def test_a_1v2_report_that_is_recorded_at_once_loses_the_quote_and_pays_the_same(monkeypatch):
    """No journal: twin series, the same late report with a true version and with a quote. Both are recorded with the same
    result and pay the ones who stay the same XP and gold; the quote is not on record."""
    async def body(env):
        ends = []
        for sent, left in (("v1.1.2.a75ee335a", "v1.1.2.a75ee335a"), ("by Poison %s", main.QSCRUB_TEXT_GONE)):
            s = await hold_test.seed_series(env.conn, "ovt", flag=False)
            report = _quoting("ovt", s, None, "Poison", sent)
            await _delete(env, s, monkeypatch)
            r = await _send("ovt", s, report)
            assert r.status_code == 200, (r.status_code, r.text)
            await _recorded_1v2(env, s, "Poison", left)
            result = await env.conn.fetchrow(
                "SELECT winner_side, solo_rounds_won, duo_rounds_won FROM ovt_matches WHERE series_id = $1", s.sid)
            ends.append((tuple(result), await _purse(env, s)))
        assert ends[0] == ends[1] and ends[0][1][0][0] > 0, ends
    _run(monkeypatch, body, "sdl12t")


# -- a 2v2 series that the deletion could not end, and a report window of it -----

async def _left_open(env, s, monkeypatch):
    """The deletion of seat GONE had no time to end the series: it stays open, for the look."""
    monkeypatch.setattr(main, "_DELETION_ENDS_S", 0.0)
    monkeypatch.setattr(main, "DELETED_SERIES_WIN_FROM", datetime(2026, 1, 1, tzinfo=timezone.utc))
    await env.conn.execute("DELETE FROM team_queue WHERE series_id = $1", s.sid)   # a series that waits is cancelled
    await _delete(env, s, monkeypatch)
    assert await _series_status(env, s) == "active", "fixture: the deletion left the series open"


async def _series_status(env, s):
    return await env.conn.fetchval("SELECT status FROM team_series WHERE id = $1", s.sid)


async def _look(env):
    """The look that ends what a deletion could not; answers how many series it ended."""
    async with env.sm() as db:
        return await main._end_team_series_of_deleted(db)


async def _window_is_open(env, s):
    return await env.conn.fetchval(
        "SELECT settled_at IS NULL AND superseded_at IS NULL FROM match_report_windows WHERE room_name = $1", s.room)


async def _ended_for_staff(env, s, before):
    """The look ends the series by the leave rule, and nothing of the reports, XP or gold moves with it."""
    kept, states = await _kept(env, s), await _states(env, s)
    assert await _look(env) == 1, "RED BEFORE: passed over for good, and the clean-up later cancels the series"
    row = await env.conn.fetchrow("SELECT status, dc_player_id, dc_team_remaining, invalidation_reason"
                                  " FROM team_series WHERE id = $1", s.sid)
    assert tuple(row) == ("dc_incomplete", s.pid(GONE), 1, "dc_manual_pending"), dict(row)
    assert (await _kept(env, s), await _states(env, s), await _purse(env, s)) == (kept, states, before)
    assert await _look(env) == 0, "a second look finds nothing"


def test_a_2v2_whose_reports_were_all_kept_is_ended_and_stands_for_staff(monkeypatch):
    """While the report is journaled, the series is passed over: the janitor settles it first. The settling hands it to
    staff and leaves the window open, with no work left in it. RED BEFORE: that window held the series up for good."""
    async def body(env):
        s = await hold_test.seed_series(env.conn, "team")
        g = (await hold_test.game_start(env, s, 0))["game_id"]
        await env.conn.execute("UPDATE team_series SET spawn_confirmations = 4 WHERE id = $1", s.sid)
        assert (await _post("team", s, 0, g)).status_code == 202, "fixture: the report waits"
        await _left_open(env, s, monkeypatch)
        before = await _purse(env, s)
        assert await _states(env, s) == ["journaled"]
        assert (await _look(env), await _series_status(env, s)) == (0, "active"), "ended over a report that waits"

        await _window_ends(env, s)
        assert await _states(env, s) == ["kept"] and await _window_is_open(env, s), "fixture: kept, the window open"
        assert [k["reason"] for k in await _kept(env, s)] == ["series_active"], "fixture: the report is with staff"
        await _ended_for_staff(env, s, before)
    _run(monkeypatch, body, "sdl22k")


@pytest.mark.parametrize("end", ["lapsed", "came_back"])
def test_a_2v2_with_a_hold_still_to_be_worked_off_is_passed_over(monkeypatch, end):
    """Seat 1 is held and a report waits for it. The look passes the series over while the hold is open, and once it has
    closed until the janitor has finished it: superseded without the return; with it the report is journaled, and the
    series waits for that one too. Then the look ends the series."""
    async def body(env):
        s, g, hid = await hold_test.held(env, "team", held_seat=1)
        await env.conn.execute("UPDATE team_series SET spawn_confirmations = 4 WHERE id = $1", s.sid)
        assert (await _post("team", s, 0, g)).json().get("state") == "held", "fixture: the report waits for seat 1"
        # a released report of class c is settled at once; this one waits in its window
        await env.conn.execute("UPDATE match_report_journal SET cls = 'u' WHERE room_name = $1", s.room)
        await _left_open(env, s, monkeypatch)
        before = await _purse(env, s)
        assert (await _look(env), await _states(env, s)) == (0, ["held"]), "ended while the hold is open"

        if end == "lapsed":
            await hold_test.shift_hold(env, hid, 300)
            async with env.sm() as db:
                await main._match_hold.hold_sweep(db)
        else:
            await env.conn.execute(
                "UPDATE match_seat_holds SET entered_at = clock_timestamp(), closed_at = clock_timestamp(),"
                " closed_reason = 'entered' WHERE room_name = $1", s.room)
        assert await env.conn.fetchval("SELECT closed_reason FROM match_seat_holds WHERE room_name = $1",
                                       s.room) == ("lapsed" if end == "lapsed" else "entered"), "fixture"
        assert (await _look(env), await _states(env, s)) == (0, ["held"]), "ended before the janitor finished the hold"

        await main._report_window_janitor()
        if end == "came_back":
            assert await _states(env, s) == ["journaled"], "fixture: released into its window"
            assert await _look(env) == 0, "ended over the released report"
            # the window ends 30 seconds after the return, whatever its row says (_arm_window)
            await env.conn.execute(
                "UPDATE match_seat_holds SET entered_at = entered_at - interval '31 seconds',"
                " closed_at = closed_at - interval '31 seconds' WHERE room_name = $1", s.room)
            await _window_ends(env, s)
        assert await _states(env, s) == ["superseded" if end == "lapsed" else "kept"]
        await _ended_for_staff(env, s, before)
    _run(monkeypatch, body, "sdl22h")

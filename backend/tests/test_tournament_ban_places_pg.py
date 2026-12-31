"""TOURNAMENT-SETTLE part 2: a ban does not take prizes from others, on
PostgreSQL (tour_frame_pg, CF_TEST_PG_DSN; the data invented).

Until part 3 a ban voided each open series of the player, a tournament's too, and
those rows stay: the cases run with that void ("before") and with the open series
a ban leaves now ("now"; main._ban_void_apply, as the product runs it). A match decided by a forfeit leaves its series open, so that
void used to read as a reversal and withheld every place of the tournament. A
series counts as reversed unless a ban voided it; and an account that was banned
when that match asked about a ban, or is removed, gets no place from a forfeit itself.
"""
import uuid

import pytest

import tour_frame_pg as F
import tournaments
from inv_pg import case
from test_ban_record_tournament_rows_pg import _remove

FIRST = ("p", "tournament_rank_1", 1000)
SECOND_Q = ("q", "tournament_rank_2", 600)
THIRD = ("r", "tournament_rank_3", 120)


def _run(monkeypatch, body):
    case(monkeypatch, body, prefix="tban")


async def _void(w, sid, *, status=None, reason=None):
    await w.env.conn.execute("UPDATE ranked_series SET invalidated_at = NOW(), invalidation_reason = $2,"
                             " status = COALESCE($3, status) WHERE id = $1", sid, reason, status)


FORMS = pytest.mark.parametrize("form", ["before", "now"])


async def _ban(w, who, form):
    await F.ban(w, who)
    if form == "before":
        await w.env.conn.execute("UPDATE ranked_series SET status = 'abandoned', invalidated_at = NOW(),"
                                 " invalidation_reason = 'member_banned' WHERE status = 'active'"
                                 " AND $1 IN (player1_id, player2_id)", getattr(w, who).id)


@FORMS
def test_a_finalist_banned_with_the_final_ready_pays_the_other_once(monkeypatch, form):
    async def body(env):
        w = await F.finals(env)
        await _ban(w, "q", form)
        s = await env.conn.fetchrow("SELECT status, invalidation_reason, invalidated_at FROM ranked_series"
                                    " WHERE id = $1", w.sid)
        assert (s["status"], s["invalidation_reason"], s["invalidated_at"] is not None) == (
            ("abandoned", "member_banned", True) if form == "before" else ("active", None, False))
        await F.tick(w)
        assert (await F.row(w))["status"] == "forfeit"
        assert await F.podium(w) == ("completed", "p", None, "r")
        want = ([FIRST, THIRD], {"p": 5000, "q": 0, "r": 150})
        assert await F.paid(w) == want
        champion = await env.conn.fetchval("SELECT count(*) FROM player_achievements WHERE player_id = $1", w.p.id)
        await F.tick(w)
        assert await F.paid(w) == want and await F.podium(w) == ("completed", "p", None, "r")
        assert await env.conn.fetchval("SELECT count(*) FROM player_achievements WHERE player_id = $1",
                                       w.p.id) == champion
    _run(monkeypatch, body)


@FORMS
def test_a_winners_bracket_finalist_banned_the_reset_goes_to_the_other(monkeypatch, form):
    async def body(env):
        w = await F.finals(env)
        await _ban(w, "p", form)
        for _ in range(2):
            await F.tick(w)
        assert [r["status"] for r in await env.conn.fetch(
            "SELECT status FROM tournament_matches WHERE tournament_id = $1 AND bracket_side = 'GF_RESET'",
            w.tid)] == ["forfeit"]
        assert await F.podium(w) == ("completed", "q", None, "r")
        assert (await F.paid(w))[0] == [("q", "tournament_rank_1", 1000), THIRD]
    _run(monkeypatch, body)


async def _ended(w, mid, ago, due):
    """The match `mid` ended `ago` before now, and its deadline was `due` before now (a negative one is still to
    come: then the match was conceded, which pulls ready_deadline_at alone). F.ban's ban began two hours ago."""
    end, due = F._now() - ago, F._now() - due
    await w.env.conn.execute("UPDATE tournament_matches SET ended_at = $2, deadline_at = $3, ready_deadline_at = $4"
                             " WHERE id = $1", mid, end, due, min(end, due))


@FORMS
def test_a_ban_of_a_player_long_out_takes_no_place(monkeypatch, form):
    """He gets no third place: he was banned when he gave his last match up."""
    async def body(env):
        w = await F.finals(env, lb="forfeit")            # r conceded; his series is still open
        await _ended(w, w.lbf, F.H, -F.H)
        await _ban(w, "r", form)
        await F.present(w, "p")
        await F.tick(w)
        # the final is paid; the banned loser of the losers' final is not third
        assert await F.podium(w) == ("completed", "p", None, None)
        assert (await F.paid(w))[0] == [FIRST]
    _run(monkeypatch, body)


def test_control_an_unbanned_loser_who_conceded_keeps_the_third_place(monkeypatch):
    async def body(env):
        w = await F.finals(env, lb="forfeit")
        await F.present(w, "p")
        await F.tick(w)
        assert await F.podium(w) == ("completed", "p", None, "r")
        assert (await F.paid(w))[0] == [FIRST, THIRD]
    _run(monkeypatch, body)


REVERSED = {
    "a_void_without_a_reason": dict(status="abandoned", reason=None),
    "another_reason": dict(status="abandoned", reason="phantom"),
    "a_played_result_reversed_with_the_bans_word": dict(status="completed", reason="member_banned"),
    "an_open_series_reversed_with_the_bans_word": dict(status="active", reason="member_banned"),
}


@pytest.mark.parametrize("name", REVERSED)
def test_a_reversed_series_still_withholds_every_forfeit_place(monkeypatch, name):
    async def body(env):
        w = await F.finals(env)
        lb = await env.conn.fetchval("SELECT series_id FROM tournament_matches WHERE id = $1", w.lbf)
        await _void(w, lb, **REVERSED[name])
        await F.present(w, "p")
        await F.tick(w)
        assert (await F.row(w))["status"] == "forfeit"
        assert await F.podium(w) == ("completed", None, None, "r")   # the played third place stays
        assert (await F.paid(w))[0] == [THIRD]
    _run(monkeypatch, body)


@FORMS
@pytest.mark.parametrize("who,want", [("p", ("completed", None, "q", "r")), ("q", ("completed", "p", None, "r"))])
def test_a_refused_seat_of_a_conceded_final_leaves_its_own_place_empty(monkeypatch, who, want, form):
    async def body(env):
        w = await F.finals(env, gf="forfeit")            # q conceded the final: no mark on either seat
        await _ended(w, w.mid, F.H, -F.H)
        await _ban(w, who, form)
        assert await F.flags(w) == (False, False)
        printed = await F.tick(w)
        assert await F.podium(w) == want
        assert "gets no place" in printed
    _run(monkeypatch, body)


PLACES = {"p": FIRST, "q": SECOND_Q, "r": THIRD}


# hours before now: the match's end, its deadline; the ban began two hours ago -> does it take the place
MOMENTS = {"before the deadline": (0.5, 1, True), "between the deadline and the end": (1, 3, False),
           "after the end": (3, 4, False), "after a concession and before the deadline": (3, -1, False),
           "before a concession": (1, -1, True), "a removal after the end": (3, 4, True)}


@pytest.mark.parametrize("who", ["p", "q", "r"])
@pytest.mark.parametrize("name", list(MOMENTS))
def test_a_place_asks_about_a_ban_when_its_match_did(monkeypatch, name, who):
    """Both last matches ended by a forfeit and the tournament's end is still to come. A ban that did not count for
    the match that gives a place takes neither the place nor its gold; a removed account is out whenever it went."""
    ended, due, out = MOMENTS[name]

    async def body(env):
        w = await F.finals(env, lb="forfeit", gf="forfeit")
        for mid in (w.lbf, w.mid):
            await _ended(w, mid, ended * F.H, due * F.H)
        if name.startswith("a removal"):
            await _remove(env, getattr(w, who))
        else:
            await _ban(w, who, "now")
        printed = await F.tick(w)
        kept = [x for x in "pqr" if x != who or not out]
        assert await F.podium(w) == ("completed", *[x if x in kept else None for x in "pqr"]), printed
        assert (await F.paid(w))[0] == [PLACES[x] for x in kept], printed
        assert ("gets no place" in printed) == out, printed
    _run(monkeypatch, body)


def test_a_finalist_banned_behind_the_deadline_loses_the_final_and_keeps_the_second_place(monkeypatch):
    """The tick decides the final and writes the places in one go: the match and the place ask at one moment."""
    async def body(env):
        w = await F.finals(env)                          # the deadline was an hour ago
        await F.ban(w, "q", frm=-0.5)
        await F.present(w, "p")
        await F.tick(w)
        assert (await F.row(w))["status"] == "forfeit" and await F.flags(w) == (False, False)
        assert await F.podium(w) == ("completed", "p", "q", "r")
        assert (await F.paid(w))[0] == [FIRST, SECOND_Q, THIRD]
    _run(monkeypatch, body)


@pytest.mark.parametrize("when", ["during the pass", "behind it"])
def test_a_final_that_ends_as_it_opens_asks_about_a_ban_at_its_own_moment(monkeypatch, when):
    """q is out already, so the final ends as the pass comes to it. A ban of p that began while the pass ran is older
    than that end and takes his place; one that begins behind the end takes nothing."""
    during = when == "during the pass"

    async def body(env):
        w = await F.finals(env)
        await env.conn.execute(
            "UPDATE tournament_matches SET status = 'pending', p1_signup_id = NULL, p2_signup_id = NULL, series_id = NULL,"
            " started_at = NULL, deadline_at = NULL, ready_deadline_at = NULL, photon_room_name = NULL WHERE id = $1", w.mid)
        await env.conn.execute("UPDATE tournament_signups SET forfeited = TRUE WHERE id = $1", w.sq)
        real, runs = tournaments._assert_tournament_service_policy, []

        async def policy(db, *a, **kw):
            if during and not runs:
                runs.append(await F.ban(w, "p", frm=0.0, void=False))
            return await real(db, *a, **kw)
        monkeypatch.setattr(tournaments, "_assert_tournament_service_policy", policy)
        await F.tick(w, ("_activate_ready_matches",))
        m = await F.row(w)
        assert (m["status"], m["winner_signup_id"], m["started_at"]) == ("forfeit", w.sp, None), dict(m)
        assert len(runs) == int(during)
        if not during:
            await F.ban(w, "p", frm=0.0, void=False)
        printed = await F.tick(w)
        assert await F.podium(w) == ("completed", None if during else "p", None, "r"), printed
        assert (await F.paid(w))[0] == ([THIRD] if during else [FIRST, THIRD]), printed
        assert ("gets no place" in printed) == during, printed
    _run(monkeypatch, body)


async def _played_reset(env, reason):
    """The first final conceded by p, its series open and then voided; the reset
    played and won by q 2-1, its report's advance still to run."""
    w = await F.finals(env, gf="forfeit")
    await env.conn.execute("UPDATE tournament_matches SET winner_signup_id = $2 WHERE id = $1", w.mid, w.sq)
    await _void(w, w.sid, status="abandoned", reason=reason)
    w.reset_sid = await F.series(env, w.tid, w.p, w.q, (1, 2), "completed", w.q.id)
    w.reset = await F.match(env, w.tid, "GF_RESET", 6, 0, w.sp, w.sq, "ready", sid=w.reset_sid,
                            due=w.deadline + 7 * F.DAY, prereqs=[w.mid, w.mid], roles=["L", "W"])

    async def advance(db):
        await tournaments.advance_tournament_match(db, uuid.UUID(str(w.reset_sid)))
    return w, advance


def test_a_played_reset_pays_when_a_ban_voided_the_first_final(monkeypatch):
    async def body(env):
        w, advance = await _played_reset(env, "member_banned")
        assert (await F._call(env, advance))[0][0] == "ok"
        assert (await F.row(w, w.reset))["status"] == "completed"
        assert await F.podium(w) == ("completed", "q", "p", "r")
        assert (await F.paid(w))[0] == [("q", "tournament_rank_1", 1000), ("p", "tournament_rank_2", 600), THIRD]
    _run(monkeypatch, body)


def test_control_a_played_reset_pays_no_first_place_when_the_first_final_was_reversed(monkeypatch):
    async def body(env):
        w, advance = await _played_reset(env, None)
        assert (await F._call(env, advance))[0][0] == "ok"
        assert (await F.row(w, w.reset))["status"] == "completed"
        assert await F.podium(w) == ("completed", None, None, "r")
        assert (await F.paid(w))[0] == [THIRD]
    _run(monkeypatch, body)

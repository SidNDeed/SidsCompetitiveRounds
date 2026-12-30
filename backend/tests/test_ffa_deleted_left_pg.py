"""An account deleted in the middle of a free-for-all is a player who left.

Ruled 23 Dec 2026: the deleted seat counts as one who left early (before two
field points never rated, no game gold, no XP, whatever the tally), and the
others' game is recorded, rated and paid as after any leave. A deleted account
itself gets no gold and no XP from any game. Before this, the deletion closed the
lobby and the others' report was refused, so they lost the game, its rating, its
pay and their bets.

Against a local PostgreSQL through cf_pg, with the real routes: the deletion
(delete_player_data) and the report (submit_ffa_match). Every report here is
signed, because the ledger of deletions (_is_steam_id_purged) and the journal's
settlement both need the secret. Each assertion's message says what stood before.
"""

import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import main  # noqa: E402
import schemas  # noqa: E402
import test_ffa_assembly_pg as A  # noqa: E402
import test_ffa_readmit_pg as R  # noqa: E402


def run_env(monkeypatch, body):
    A.run_env(monkeypatch, body, prefix="fdl")


def _secret(env):
    env.mp.setattr(main, "MATCH_HMAC_SECRET", A._BET_SECRET)


def _sign(rep):
    return rep.model_copy(update={"hmac_signature": A._sig(main._ffa_hmac_canonical(rep, True))})


async def _delete(env, sid):
    """The account's own deletion; the secret stays on afterwards (the helper clears it)."""
    a = await A._delete_member(env, sid)
    assert a.status == 200, ("deletion", a)
    _secret(env)


async def _lobby(env, n=4, *, live=True, games_played=0, t=60.0):
    """An ungated active lobby of n seats; live: a heartbeat of its running game was heard."""
    _secret(env)
    lob = await env.lobby(n, gated=False, t=t, games_played=games_played)
    if live:
        env.mp.setattr(main, "_in_match_seen", {**main._in_match_seen, str(lob.lid): env.mono})
    return lob


PLAYED_S = 600.0   # long enough for every battle of a report: a younger lobby's pay is capped by the seconds it stood


def _results(lob, last=(0, 1)):
    tallies = [(5, 10), (3, 7), (2, 5)][:lob.n - 1] + [last]
    return dict(zip(lob.sids, tallies))


async def _left(env, lob, g=1, *, slot=3, fig=3, last=(0, 1), kills=0, reporter=0, **kw):
    """Game g as the others report it: the seat in `slot` left with the field at `fig` half points."""
    sid = lob.sids[slot]
    rep = await env.report_req(lob, g, kw.pop("results", None) or _results(lob, last),
                               reporter=lob.sids[reporter], left={sid}, gp_leave={sid: fig}, **kw)
    for p in rep.players:
        if p.steam_id == sid:
            p.kills = kills
    return _sign(rep)


def _money(row):
    return (row["rating_change"], row["xp_gained"], row["gold_gained"], bool(row["absent"]))


async def _rate(env, lob, slot, rating):
    """The seat's rating before the game, away from the start value."""
    await env.conn.execute(
        "INSERT INTO glicko_ratings_ffa (player_id, rating, peak_rating) VALUES ($1, $2, $2)"
        " ON CONFLICT (player_id) DO UPDATE SET rating = EXCLUDED.rating", lob.pids[slot], float(rating))


async def _raw(env, sid):
    """How many kept report bodies still hold the raw id."""
    return await env.conn.fetchval(
        "SELECT (SELECT count(*) FROM match_report_quarantine WHERE strpos(payload::text, $1) > 0)"
        "     + (SELECT count(*) FROM ffa_report_journal WHERE strpos(payload::text, $1) > 0)", sid)


async def _games(env, lob):
    return [dict(r) for r in await env.conn.fetch(
        "SELECT m.game_number, m.reported_by, m.winner_id FROM ffa_matches m"
        " WHERE m.lobby_id = $1 ORDER BY m.game_number", lob.lid)]


async def _tomb(env, pid):
    return await env.conn.fetchval("SELECT steam_id FROM players WHERE id = $1", pid)


# -- the three cases -----------------------------------------------------------

@pytest.mark.parametrize("fig,last,rated", [(3, (0, 1), False), (12, (1, 3), True)],
                         ids=["before_two_field_points", "after_two_field_points"])
def test_the_others_are_rated_and_paid_as_after_an_ordinary_leave(monkeypatch, fig, last, rated):
    """Case 1 and 2. Twin lobbies, one game each, the same report: in one the last
    seat leaves, in the other its account is deleted. The others' rating, XP and
    gold are the same numbers. Under two field points the seat is not rated in
    either; from there on its rating moves in both, and only the deleted account
    gets no XP, no gold and no achievement."""
    async def body(env):
        twin = await _lobby(env, t=PLAYED_S)
        await _rate(env, twin, 3, 1800)
        rep = await _left(env, twin, fig=fig, last=last, kills=51)
        assert (await env.leave(twin, 3, cause="in_room_exit")).status == 200
        a = await env.submit(rep)
        assert a.status == 200, ("the ordinary leave", a)

        lob = await _lobby(env, t=PLAYED_S)
        await _rate(env, lob, 3, 1800)
        rep = await _left(env, lob, fig=fig, last=last, kills=51)   # built with the raw id
        await _delete(env, lob.sids[3])
        before = await A._econ(env, lob.pids[3])
        a = await env.submit(rep)
        assert a.status == 200, ("RED BEFORE: 404, the others' game was refused", a)

        want, got = await A._mp(env, twin, 1), await A._mp(env, lob, 1)
        for slot in (0, 1, 2):
            assert _money(got[slot]) == _money(want[slot]), (slot, got[slot], want[slot])
            assert got[slot]["rating_change"] is not None and got[slot]["xp_gained"] > 0
        row = got[3]
        assert row["left_early"] is True and row["game_points_at_leave"] == fig, row
        assert (row["xp_gained"] or 0, row["gold_gained"] or 0) == (0, 0), ("a deleted account is paid", row)
        assert row["rating_change"] == want[3]["rating_change"], (row, want[3])
        assert (row["rating_change"] is not None) is rated and bool(row["absent"]) is not rated, row
        after = await A._econ(env, lob.pids[3])
        assert after[1] == before[1], ("a deleted account's XP and gold moved", before, after)
        assert await A._grace_kill_awards(env, lob.pids[3]) == ([], []), "an achievement for a deleted account"
        credits = [(await A._ladder_state(env, lob.pids[x], "gold_rush"))[0] for x in (0, 3)]
        assert credits == [1, 0], ("title credit: the winner has one, the deleted account none", credits)
        assert await _raw(env, lob.sids[3]) == 0
    run_env(monkeypatch, body)


def test_the_reporter_deleted_his_account_the_next_seat_reports(monkeypatch):
    """Case 3, the usual one: the lowest seat (the reporter of the game) deletes and
    leaves; the next seat files, and wins."""
    async def body(env):
        lob = await _lobby(env)
        s = lob.sids
        rep = await _left(env, lob, slot=0, fig=3, reporter=1,
                          results={s[0]: (0, 1), s[1]: (5, 10), s[2]: (3, 7), s[3]: (2, 5)})
        await _delete(env, s[0])
        a = await env.submit(rep)
        assert a.status == 200, ("RED BEFORE: 404", a)
        assert [(g["reported_by"], g["winner_id"]) for g in await _games(env, lob)] == [
            (lob.pids[1], lob.pids[1])]
        rows = await A._mp(env, lob, 1)
        assert A._unrated(rows[0]) and all(A._rated(rows[x]) for x in (1, 2, 3)), rows
    run_env(monkeypatch, body)


def test_the_reporters_own_report_that_was_under_way_settles(monkeypatch):
    """Case 3, the report the deleted account had already sent: past the session check
    it waits for the identity key that the deletion holds. (The kit's session check
    admits everybody, so the report sent after the deletion is that report.) The
    others' game stands; the reporter's row is the anonymised one."""
    async def body(env):
        lob = await _lobby(env)
        rep = _sign(await env.report_req(lob, 1, _results(lob, (1, 2)), reporter=lob.sids[0]))
        await _delete(env, lob.sids[0])
        a = await env.submit(rep)
        assert a.status == 200, ("RED BEFORE: 404", a)
        assert [g["reported_by"] for g in await _games(env, lob)] == [lob.pids[0]]
        rows = await A._mp(env, lob, 1)
        assert all(A._rated(rows[x]) for x in (1, 2, 3)), rows
        assert (rows[0]["xp_gained"] or 0, rows[0]["gold_gained"] or 0) == (0, 0), \
            ("the winner's pay went to a deleted account", rows[0])
        assert await A._grace_kill_awards(env, lob.pids[0]) == ([], [])
        assert await _raw(env, lob.sids[0]) == 0
    run_env(monkeypatch, body)


def test_a_readmission_lobby_settles_from_the_others_reports(monkeypatch):
    """Case 3 in a readmission lobby, where every seat files: the elected seat's
    account is gone, the others' reports settle at once or when the window ends."""
    async def body(env):
        _secret(env)
        lob = await R._rdm_lobby(env)
        await env.at(lob, 60.0)
        s = lob.sids
        res = {s[0]: (1, 3), s[1]: (5, 10), s[2]: (3, 7), s[3]: (2, 5)}
        reps = [await _left(env, lob, slot=0, fig=12, reporter=r, results=res) for r in (1, 2)]
        await _delete(env, s[0])
        for rep in reps:
            a = await env.submit(rep)
            assert a.status in (200, 202), ("RED BEFORE: 404", a)
        await env.at(lob, 91.0)
        await A._janitor_tick(env)
        assert [g["winner_id"] for g in await _games(env, lob)] == [lob.pids[1]]
        rows = await A._mp(env, lob, 1)
        assert all(A._rated(rows[x]) for x in (1, 2, 3)), rows
        assert await _raw(env, s[0]) == 0
    run_env(monkeypatch, body)


def test_a_report_journaled_before_the_deletion_still_settles(monkeypatch):
    """The deletion takes the raw id out of a waiting report. It signs the body anew,
    or the window's settlement would refuse it for its signature."""
    async def body(env):
        _secret(env)
        lob = await R._rdm_lobby(env)
        await env.at(lob, 60.0)
        a = await env.submit(await _left(env, lob, reporter=2))
        assert a.status == 202, ("setup: journaled", a)
        assert await _raw(env, lob.sids[3]) == 1, "setup: the raw id is in the waiting report"
        await _delete(env, lob.sids[3])
        assert await _raw(env, lob.sids[3]) == 0
        kept = await env.conn.fetchval(
            "SELECT payload FROM ffa_report_journal WHERE lobby_id = $1 AND state = 'held'", lob.lid)
        kept = schemas.FfaMatchReport.model_validate(json.loads(kept) if isinstance(kept, str) else kept)
        assert main._verify_ffa_hmac(kept) == "v2", "RED BEFORE: no signature covered the waiting report"
        assert kept.players[3].steam_id == await _tomb(env, lob.pids[3])
        await env.at(lob, 91.0)
        await A._janitor_tick(env)
        assert [g["reported_by"] for g in await _games(env, lob)] == [lob.pids[2]], "RED BEFORE: superseded"
        rows = await A._mp(env, lob, 1)
        assert A._unrated(rows[3]) and all(A._rated(rows[x]) for x in (0, 1, 2)), rows
    run_env(monkeypatch, body)


def test_the_deletion_changes_the_names_in_a_waiting_report_and_nothing_else(monkeypatch):
    """A report that a later version stored has entries this one's model does not know, in the
    report, in a player and deeper. RED BEFORE: the body was written back as the model read it,
    without them. Now only the account's id, its name and the signature change; an id in an
    entry the model does not know goes too, by the scrub behind it. `refused_figures` stands for
    such an entry here, and for one that a model of its own would count anew."""
    async def body(env):
        _secret(env)
        lob = await R._rdm_lobby(env)
        await env.at(lob, 60.0)
        a = await env.submit(await _left(env, lob, reporter=2))
        assert a.status == 202, ("setup: journaled", a)
        gone, stays = lob.sids[3], lob.sids[0]
        await env.conn.execute(
            "UPDATE ffa_report_journal SET payload = jsonb_set(jsonb_set(payload || $2::jsonb,"
            " '{players,0,later}', $3::jsonb), '{players,3,later}', $3::jsonb) WHERE lobby_id = $1", lob.lid,
            json.dumps({"refused_figures": ["slot3.telemetry.kills"], "later_list": [1, {"of": stays, "about": gone}], "later_none": None}),
            json.dumps({"deep": {"deeper": [0.5, None, "x"]}}))
        read = "SELECT CAST(payload AS text) FROM ffa_report_journal WHERE lobby_id = $1 AND state = 'held'"
        before = json.loads(await env.conn.fetchval(read, lob.lid))
        await _delete(env, gone)
        after = json.loads(await env.conn.fetchval(read, lob.lid))
        tomb = await _tomb(env, lob.pids[3])
        assert await _raw(env, gone) == 0 and main._verify_ffa_hmac(schemas.FfaMatchReport.model_validate(after)) == "v2"
        assert (after["players"][3]["steam_id"], after["players"][3]["display_name"]) == (tomb, "[Deleted User]")
        about = after["later_list"][1].pop("about", None)
        assert about not in (None, gone), ("the entry stands without the id", about)
        del before["later_list"][1]["about"]
        before["players"][3].update(steam_id=tomb, display_name="[Deleted User]")
        before["hmac_signature"] = after["hmac_signature"]
        assert after["refused_figures"] == ["slot3.telemetry.kills"], "RED BEFORE: gone, or an empty list"
        assert after == before, "RED BEFORE: the entries the model does not know are lost"
        await env.at(lob, 91.0)
        await A._janitor_tick(env)
        assert [g["reported_by"] for g in await _games(env, lob)] == [lob.pids[2]], "and it settles"
    run_env(monkeypatch, body)


# -- the deleted account is still in the room -----------------------------------

def test_one_who_plays_on_after_the_deletion(monkeypatch):
    """Nobody saw a leave, so none is invented: the others' numbers are those of an
    ordinary game, twin against twin. The deleted account draws nothing from it."""
    async def body(env):
        twin, lob = await _lobby(env, t=PLAYED_S), await _lobby(env, t=PLAYED_S)
        a = await env.submit(_sign(await env.report_req(twin, 1, _results(twin, (4, 9)), reporter=twin.sids[0])))
        assert a.status == 200, a
        rep = await env.report_req(lob, 1, _results(lob, (4, 9)), reporter=lob.sids[0])
        await _delete(env, lob.sids[3])
        before = await A._econ(env, lob.pids[3])
        a = await env.submit(_sign(rep))
        assert a.status == 200, ("RED BEFORE: 404", a)
        want, got = await A._mp(env, twin, 1), await A._mp(env, lob, 1)
        for slot in (0, 1, 2):
            assert _money(got[slot]) == _money(want[slot]), (slot, got[slot], want[slot])
        assert got[3]["left_early"] is False and not got[3]["absent"], got[3]
        assert (got[3]["xp_gained"] or 0, got[3]["gold_gained"] or 0) == (0, 0), got[3]
        assert (await A._econ(env, lob.pids[3]))[1] == before[1]
    run_env(monkeypatch, body)


def test_who_leaves_while_the_deleted_one_stays_is_still_seen_to_leave(monkeypatch):
    """A readmission lobby. The last seat deletes and stays; the others' clients go on
    naming it by the old id. Seat 1 then leaves, and two censuses say so. It is
    rated for the game it left and for no later one."""
    async def body(env):
        _secret(env)
        lob = await R._rdm_lobby(env, 5)
        s = lob.sids
        res = {s[0]: (5, 10), s[1]: (1, 3), s[2]: (3, 7), s[3]: (2, 5), s[4]: (2, 4)}
        reps = {1: await env.report_req(lob, 1, res, reporter=s[0], left={s[1]}, gp_leave={s[1]: 12}),
                2: await env.report_req(lob, 2, {**res, s[1]: (0, 0)}, reporter=s[0],
                                        left={s[1]}, absent={s[1]})}   # built with the old id
        await R._present(env, lob, 1, 50.0)
        await _delete(env, s[4])
        await env.at(lob, 70.0)
        for witness in (2, 0):   # the kit's census names every seat by the id it had
            a = await env.census_of(lob, witness, [0, 2, 3, 4])
            assert a.status == 200, a
        assert (await A._gone(env, lob, 1))[0] == 1, \
            "RED BEFORE: one unnamed body in the room, and nobody is ever seen to leave"
        for g, t in ((1, 90.0), (2, 240.0)):
            await env.at(lob, t)
            for witness in (2, 0):
                await env.census_of(lob, witness, [0, 2, 3, 4], game=g)
            a = await env.submit(_sign(reps[g]))
            assert a.status in (200, 202), (g, a)
            await env.at(lob, t + 40.0)
            await A._janitor_tick(env)
        one, two = await A._mp(env, lob, 1), await A._mp(env, lob, 2)
        assert A._rated(one[1]), ("the game it left", one[1])
        assert A._unrated(two[1]), ("RED BEFORE: rated and paid for a game it never played", two[1])
        assert all(A._rated(two[x]) for x in (0, 2, 3)), two
    run_env(monkeypatch, body)


def test_betting_ends_at_the_deletion_and_a_standing_bet_has_an_end(monkeypatch):
    """The room's master alone sends the score that closes a game's betting; when he
    deletes and stays, nothing would close it. So the lobby takes no bet from the
    deletion on. A bet that stands is returned when no report ever comes."""
    async def body(env):
        lob = await _lobby(env, t=5.0)
        (pid, sid), (_, late) = await env.bettor(), await env.bettor()
        a = await env._call(await A._bet(env, lob, sid, 1))
        assert a.status == 200, ("setup: the lobby takes bets", a)
        await _delete(env, lob.sids[0])
        a = await env._call(await A._bet(env, lob, late, 1))
        assert (a.status, a.body) == (409, "Betting is closed for this lobby"), \
            ("RED BEFORE: a bet in the middle of the game", a)
        bet, = await env.bets(lob)
        assert bet["settled_at"] is None, "the bet waits for the game's report"
        await env.conn.execute("UPDATE ffa_lobbies SET status = 'completed' WHERE id = $1", lob.lid)
        await env.conn.execute(
            "UPDATE ffa_bets SET created_at = now() - interval '11 minutes' WHERE lobby_id = $1", lob.lid)
        await A._janitor_tick(env)
        bet, = await env.bets(lob)
        assert bet["settled_at"] is not None and await env.refunds(lob) == 1, bet
        assert await env.conn.fetchval("SELECT gold_spent FROM players WHERE id = $1", pid) == 0
    run_env(monkeypatch, body)


# -- the lobby at the deletion -------------------------------------------------

@pytest.mark.parametrize("sign", ["stored_hold", "young_process"])
def test_a_game_is_known_to_run_without_a_heartbeat(monkeypatch, sign):
    """No start grant and no heartbeat in this process: the hold stored in the lobby's
    row, and the minutes after a restart, keep a game 1 from being canceled."""
    async def body(env):
        lob = await _lobby(env, live=False)
        if sign == "stored_hold":
            await env.conn.execute(
                "UPDATE ffa_lobbies SET last_in_match_at = clock_timestamp() WHERE id = $1", lob.lid)
        else:
            env.mp.setattr(main, "_in_match_evidence_trustworthy", lambda: False)
            env.mp.setattr(main, "_PROCESS_STARTED_WALL", await env.conn.fetchval("SELECT clock_timestamp()"))
        await _delete(env, lob.sids[3])
        row = await env.lobby_row(lob)
        assert row["status"] == "active" and list(row["departed_ids"]) == [lob.pids[3]], \
            ("the running game was canceled", row["status"])
    run_env(monkeypatch, body)



def test_a_running_first_game_keeps_its_lobby_and_its_bets(monkeypatch):
    """Game 1 runs in a lobby with no start grant. The deletion records a departure and
    nothing else; the report pays the bet on the winner."""
    async def body(env):
        lob = await _lobby(env)
        bettor, _ = await env.bettor()
        await env.wager(lob, bettor, lob.pids[0])
        rep = await _left(env, lob)
        await _delete(env, lob.sids[3])
        row = await env.lobby_row(lob)
        assert row["status"] == "active" and list(row["departed_ids"]) == [lob.pids[3]], \
            ("RED BEFORE: canceled, the bets returned", row["status"], row["departed_ids"])
        assert [b["settled_at"] for b in await env.bets(lob)] == [None]
        for slot in (0, 1, 2):
            q = await env.queue_row(lob, slot)
            assert q is not None and q["status"] == "ready_join" and q["series_id"] == lob.lid, (slot, q)
            assert await env.lease(lob, slot) is not None, slot
        assert await env.queue_row(lob, 3) is None and await env.lease(lob, 3) is None
        assert (await env.submit(rep)).status == 200
        bet, = await env.bets(lob)
        assert bet["settled_at"] is not None and bet["payout"] == 250, bet
        assert await env.refunds(lob) == 0
    run_env(monkeypatch, body)


def test_a_lobby_that_never_began_is_canceled_as_before(monkeypatch):
    """No game recorded, none running: the lobby goes, its bets are returned and the
    others search again."""
    async def body(env):
        lob = await _lobby(env, live=False, t=5.0)
        bettor, _ = await env.bettor()
        await env.wager(lob, bettor, lob.pids[0])
        await _delete(env, lob.sids[3])
        row = await env.lobby_row(lob)
        assert (row["status"], row["dissolve_path"]) == ("canceled", "member_deleted"), row["status"]
        assert all(b["settled_at"] is not None for b in await env.bets(lob))
        q = await env.queue_row(lob, 0)
        assert q["status"] == "searching" and q["series_id"] is None, q
    run_env(monkeypatch, body)


@pytest.mark.parametrize("live", [True, False], ids=["game_running", "between_games"])
def test_when_one_member_is_left(monkeypatch, live):
    """The deletion leaves one member. With a game running the lobby stays for its
    report, and that member's seat and lease are free, as after a leave; with none
    running the lobby ends as before."""
    async def body(env):
        lob = await _lobby(env, 3, live=live, games_played=0 if live else 1)
        await env.conn.execute("UPDATE ffa_lobbies SET departed_ids = $2 WHERE id = $1",
                               lob.lid, [lob.pids[1]])
        s = lob.sids
        rep = await env.report_req(lob, 1, {s[0]: (5, 10), s[1]: (3, 7), s[2]: (2, 5)}, reporter=s[0],
                                   left={s[1], s[2]}, gp_leave={s[1]: 20, s[2]: 22})
        await _delete(env, s[2])
        row = await env.lobby_row(lob)
        if not live:
            assert (row["status"], row["dissolve_path"]) == ("completed", "member_deleted_played"), row["status"]
            assert (await env.queue_row(lob, 0))["status"] == "searching"
            return
        assert row["status"] == "active", ("RED BEFORE: closed under the report", row["status"])
        assert await env.queue_row(lob, 0) is None and await env.lease(lob, 0) is None, \
            "the last member is held by a lobby that has no next game"
        a = await env.submit(_sign(rep))
        assert a.status == 200, a
        rows = await A._mp(env, lob, 1)
        assert A._rated(rows[0]) and A._rated(rows[1]), rows
    run_env(monkeypatch, body)


def test_a_settled_report_keeps_no_name_of_the_deleted(monkeypatch):
    """A report that is settled stays on file. The deletion takes the raw id and the
    display name of that seat out of it, and of that seat alone."""
    async def body(env):
        _secret(env)
        lob = await R._rdm_lobby(env)
        await env.at(lob, 60.0)
        assert (await env.submit(await _left(env, lob, reporter=2))).status == 202
        await env.at(lob, 91.0)
        await A._janitor_tick(env)

        async def on_file():
            row = await env.conn.fetchrow(
                "SELECT state, payload::text AS body FROM ffa_report_journal WHERE lobby_id = $1", lob.lid)
            return row["state"], json.loads(row["body"])["players"]
        state, was = await on_file()
        assert state == "settled" and was[3]["steam_id"] == lob.sids[3], ("fixture", state, was[3])
        await _delete(env, lob.sids[3])
        _, now = await on_file()
        assert now[3]["steam_id"] != lob.sids[3] and now[3]["display_name"] == "[Deleted User]", \
            ("RED BEFORE: the old name stays on file", now[3])
        assert now[:3] == was[:3], (was, now)
    run_env(monkeypatch, body)


def test_the_last_two_leases_are_taken_in_id_order(monkeypatch):
    """One member is left with a game running, so the deletion frees two leases: that
    member's and the account's own. One statement locks both in id order before either
    is deleted, whichever of the two has the lower id."""
    from sqlalchemy.ext.asyncio import AsyncSession

    async def body(env):
        lob = await _lobby(env, 3)
        await env.conn.execute("UPDATE ffa_lobbies SET departed_ids = $2 WHERE id = $1",
                               lob.lid, [lob.pids[1]])
        assert await env.lease(lob, 0) and await env.lease(lob, 2), "fixture: both hold a lease"
        execute, texts = AsyncSession.execute, []

        async def seen(db, statement, *args, **kwargs):
            if "queue_leases" in str(statement):
                texts.append(" ".join(str(statement).split()))
            return await execute(db, statement, *args, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(AsyncSession, "execute", seen)
            await _delete(env, lob.sids[2])
        gone = next(i for i, x in enumerate(texts) if x.startswith("DELETE FROM queue_leases"))
        first = [i for i, x in enumerate(texts) if x.endswith("ORDER BY player_id FOR UPDATE")]
        assert first and first[0] < gone, ("RED BEFORE: two leases one after the other", texts)
        assert "player_id = :pid" in texts[first[0]] and "group_id = :lid" in texts[first[0]], texts
        assert await env.lease(lob, 0) is None and await env.lease(lob, 2) is None
    run_env(monkeypatch, body)


@pytest.mark.parametrize("held", ["queue_leases", "ffa_queue"])
def test_a_held_row_of_the_last_member_ends_no_deletion(monkeypatch, held):
    """One member is left with a game running, and another transaction holds that member's
    lease or queue row for the whole deletion. RED BEFORE: 503 after fifteen seconds and
    nothing is deleted. The deletion ends, the member keeps both rows (all or nothing), and
    the game is recorded; a closer of the lobby takes what is left when it is quiet."""
    from sqlalchemy import text

    async def body(env):
        lob = await _lobby(env, 3)
        await env.conn.execute("UPDATE ffa_lobbies SET departed_ids = $2 WHERE id = $1",
                               lob.lid, [lob.pids[1]])
        s = lob.sids
        rep = await env.report_req(lob, 1, {s[0]: (5, 10), s[1]: (3, 7), s[2]: (2, 5)}, reporter=s[0],
                                   left={s[1], s[2]}, gp_leave={s[1]: 20, s[2]: 22})
        async with env.sm() as holder:
            await holder.execute(text("SELECT 1 FROM %s WHERE player_id = :p FOR UPDATE" % held), {"p": lob.pids[0]})
            await _delete(env, s[2])
            await holder.rollback()
        assert (await env.lobby_row(lob))["status"] == "active"
        assert await env.queue_row(lob, 0) is not None and await env.lease(lob, 0) is not None, "half of the step"
        assert await env.queue_row(lob, 2) is None and await env.lease(lob, 2) is None, "the account's own rows go"
        a = await env.submit(_sign(rep))
        assert a.status == 200, a
        await env.conn.execute("UPDATE ffa_lobbies SET created_at = NOW() - INTERVAL '2 days' WHERE id = $1", lob.lid)
        await env.conn.execute("UPDATE ffa_matches SET ended_at = NOW() - INTERVAL '1 day' WHERE lobby_id = $1", lob.lid)
        await A._janitor_tick(env)
        seat = await env.queue_row(lob, 0)
        assert (await env.lobby_row(lob))["status"] != "active" and (seat is None or seat["series_id"] != lob.lid), \
            "the closers of the lobby take the seat that was left"
    run_env(monkeypatch, body)


# -- later games, repeats, refusals --------------------------------------------

def test_the_next_game_of_the_sitting_by_either_name(monkeypatch):
    """The deleted seat stays in the sitting's roster as one who is absent. A client
    names it by the id it knew or, after a poll, by the anonymised name."""
    async def body(env):
        lob = await _lobby(env)
        s = lob.sids
        first = _sign(await env.report_req(lob, 1, _results(lob, (1, 2)), reporter=s[0]))
        assert (await env.submit(first)).status == 200
        by_id = await env.report_req(lob, 2, _results(lob, (0, 0)), reporter=s[0],
                                     left={s[3]}, absent={s[3]})
        await _delete(env, s[3])
        assert (await env.lobby_row(lob))["status"] == "active", "RED BEFORE: the sitting was over"
        a = await env.submit(_sign(by_id))
        assert a.status == 200, a
        tomb = await _tomb(env, lob.pids[3])
        by_name = await env.report_req(lob, 3, _results(lob, (0, 0)), reporter=s[0],
                                       left={tomb}, absent={tomb})
        assert by_name.players[3].steam_id == tomb
        a = await env.submit(_sign(by_name))
        assert a.status == 200, a
        for g in (2, 3):
            rows = await A._mp(env, lob, g)
            assert A._unrated(rows[3]) and all(A._rated(rows[x]) for x in (0, 1, 2)), (g, rows)
    run_env(monkeypatch, body)


def test_a_repeat_of_a_game_recorded_before_the_deletion(monkeypatch):
    """The outbox sends a recorded game again after the deletion: the recorded result
    is the answer, nothing is paid twice."""
    async def body(env):
        lob = await _lobby(env)
        rep = await _left(env, lob)
        assert (await env.submit(rep.model_copy(deep=True))).status == 200
        await _delete(env, lob.sids[3])
        before = await A._econ(env, lob.pids[0])
        a = await env.submit(rep)
        assert a.status == 200, ("RED BEFORE: 404 on a game that is recorded", a)
        assert len(await _games(env, lob)) == 1
        assert await A._econ(env, lob.pids[0]) == before
    run_env(monkeypatch, body)


def test_only_the_deleted_members_own_slot_is_taken(monkeypatch):
    """An id with no account stays refused: a deleted account's id on another member's
    slot (here in a lobby where nobody deleted), and an id that no deletion holds on
    the deleted member's slot. Nothing is recorded, the lobby stays open."""
    async def body(env):
        lob, other = await _lobby(env), await _lobby(env)
        rep_a = await _left(env, lob)
        rep_b = await env.report_req(other, 1, _results(other, (1, 2)), reporter=other.sids[0])
        await _delete(env, lob.sids[3])
        rep_b.players[3].steam_id = lob.sids[3]
        a = await env.submit(_sign(rep_b))
        assert a.status == 404, ("a member who is there was taken for the deleted account", a)
        rep_a.players[3].steam_id = "7" * 17
        a = await env.submit(_sign(rep_a))
        assert a.status == 404, ("an unknown id was taken for the deleted account", a)
        for x in (lob, other):
            assert await _games(env, x) == [] and (await env.lobby_row(x))["status"] == "active"
    run_env(monkeypatch, body)


def test_a_deleted_winner_draws_nothing(monkeypatch):
    """The deleted account wins 5-0 (it left the room last, or its own report was under
    way): the game stands and the bet on it pays, but no shutout, no gold, no XP."""
    async def body(env):
        lob = await _lobby(env)
        s = lob.sids
        bettor, _ = await env.bettor()
        await env.wager(lob, bettor, lob.pids[3])
        favourite, _ = await env.bettor()
        await env.wager(lob, favourite, lob.pids[3], amount=1000, odds=1.5)
        rep = _sign(await env.report_req(
            lob, 1, {s[0]: (0, 1), s[1]: (0, 1), s[2]: (0, 0), s[3]: (5, 10)}, reporter=s[0]))
        await _delete(env, s[3])
        before = await A._econ(env, lob.pids[3])
        a = await env.submit(rep)
        assert a.status == 200, a
        assert [g["winner_id"] for g in await _games(env, lob)] == [lob.pids[3]]
        assert await A._grace_kill_awards(env, lob.pids[3]) == ([], []), "a shutout for a deleted account"
        assert (await A._econ(env, lob.pids[3]))[1] == before[1]
        rows = await A._mp(env, lob, 1)
        assert all(A._rated(rows[x]) for x in (0, 1, 2)), rows
        # The second bet's odds are the ones that leave the winner a share: the bettor gets
        # what he always gets, and the share goes to nobody.
        net, share = main._bet_fighter_tax(1000, 1.5, 1500)
        assert share > 0, "setup: these odds carry no share"
        assert sorted(b["payout"] for b in await env.bets(lob)) == [250, net]
        assert await env.conn.fetchval(
            "SELECT count(*) FROM gold_transactions WHERE player_id = $1", lob.pids[3]) == 0
    run_env(monkeypatch, body)


def test_a_report_kept_for_review_holds_no_raw_id(monkeypatch):
    """A refused report is kept whole. It carries the anonymised name, and its
    signature verifies, so staff see a report and not a broken one."""
    async def body(env):
        lob = await _lobby(env)
        s = lob.sids
        rep = await _left(env, lob, results={s[0]: (4, 9), s[1]: (3, 7), s[2]: (2, 5), s[3]: (0, 1)})
        await _delete(env, s[3])
        a = await env.submit(rep)
        assert a.status == 409, ("setup: nobody reached the target", a)
        body_ = await env.conn.fetchval(
            "SELECT payload FROM match_report_quarantine WHERE group_id = $1", lob.lid)
        assert body_ is not None and await _raw(env, s[3]) == 0
        body_ = json.loads(body_) if isinstance(body_, str) else body_
        kept = schemas.FfaMatchReport.model_validate(
            {k: v for k, v in body_.items() if k in schemas.FfaMatchReport.model_fields})
        assert kept.players[3].steam_id == await _tomb(env, lob.pids[3])
        assert main._verify_ffa_hmac(kept) == "v2"
    run_env(monkeypatch, body)


def test_an_older_clients_signature_keeps_its_form(monkeypatch):
    """A report signed without the kills is signed anew without them: signed the newer
    way it would claim figures its client never vouched for."""
    async def body(env):
        lob = await _lobby(env)
        s = lob.sids
        rep = await _left(env, lob, results={s[0]: (4, 9), s[1]: (3, 7), s[2]: (2, 5), s[3]: (0, 1)})
        rep = rep.model_copy(update={"hmac_signature": A._sig(main._ffa_hmac_canonical(rep, False))})
        await _delete(env, s[3])
        names = {s[3]: await _tomb(env, lob.pids[3])}
        form = main._verify_ffa_hmac(rep)
        assert form == "v1", "setup: the older form"
        main._ffa_rename_in_report(rep, names, form)
        assert main._verify_ffa_hmac(rep) == "v1" and rep.players[3].steam_id == names[s[3]]
    run_env(monkeypatch, body)


# -- a late report whose texts quote the deleted player -------------------------
#
# In every report below seat 1, who stays, is called Jo<the old name>na and picked a card called like the deleted player.

LATE_QUOTES = [("Poison", "by Poison %s", main.QSCRUB_TEXT_GONE), ("a", "v1.1.2.a75ee335a", "v1.1.2.a75ee335a")]
LATE_QUOTE_IDS = ["name and id in the version text", "a version with a build"]


def _quoting(rep, name, version):
    """`rep` with those texts, signed; its last seat is called `name`. %s in the version is that seat's id."""
    rep = rep.model_copy(deep=True)
    rep.game_version = version.replace("%s", rep.players[3].steam_id)
    rep.players[3].display_name, rep.players[1].display_name = name, "Jo%sna" % name
    rep.players[1].cards = [schemas.CardPick(card_name=name, card_rarity="Common", pick_order=1, round_number=1)]
    return _sign(rep)


def _is_unquoted(text, raw, tomb, name, version):
    """A kept body has the old id nowhere and the old name only in the card and in the other player's name."""
    assert raw not in text, ("RED BEFORE: the old id is on file", text)
    body = json.loads(text)
    assert body["game_version"] == version, ("RED BEFORE: the version text as it was sent", body["game_version"])
    gone, other = body["players"][3], body["players"][1]
    assert (gone["steam_id"], gone["display_name"]) == (tomb, "[Deleted User]"), gone
    assert (other["display_name"], other["cards"][0]["card_name"]) == ("Jo%sna" % name, name), other
    assert main._verify_ffa_hmac(schemas.FfaMatchReport.model_validate(
        {k: v for k, v in body.items() if k in schemas.FfaMatchReport.model_fields})) == "v2", "signed as it now reads"


async def _recorded(env, lob, raw, name, version):
    row = await env.conn.fetchrow(
        "SELECT m.game_version, to_jsonb(m)::text AS body FROM ffa_matches m WHERE m.lobby_id = $1", lob.lid)
    assert row["game_version"] == version and raw not in row["body"], ("RED BEFORE: the quote is on record", row)
    cards = await env.conn.fetch(
        "SELECT c.card_name FROM ffa_match_cards c JOIN ffa_matches m ON m.id = c.match_id WHERE m.lobby_id = $1", lob.lid)
    assert [c["card_name"] for c in cards] == [name], "the card keeps its name"


@pytest.mark.parametrize("end", ["recorded", "refused"])
@pytest.mark.parametrize("name,sent,left", LATE_QUOTES, ids=LATE_QUOTE_IDS)
def test_a_late_report_that_waits_in_the_journal_ends_without_the_quote(monkeypatch, name, sent, left, end):
    """A readmission lobby: the report comes behind the deletion and waits for its window (a repeat is answered as the one
    on file). `recorded`: the janitor settles it. `refused`: the lobby was closed meanwhile, so the settlement is
    refused and the report is held for review from the journal's row. No row has the quote; the card, the other player's
    name and a well-formed version stay."""
    async def body(env):
        _secret(env)
        lob = await R._rdm_lobby(env)
        await env.at(lob, 60.0)
        raw = lob.sids[3]
        rep = _quoting(await _left(env, lob, reporter=2), name, sent)
        await _delete(env, raw)
        tomb = await _tomb(env, lob.pids[3])
        for _ in range(2):
            a = await env.submit(rep.model_copy(deep=True))
            assert a.status == 202 and a["status"] == "journaled", ("premise: it waits", a)

        async def journal():
            (row,) = await env.conn.fetch(
                "SELECT payload::text AS body FROM ffa_report_journal WHERE lobby_id = $1", lob.lid)
            return row["body"]
        _is_unquoted(await journal(), raw, tomb, name, left)
        if end == "refused":
            await env.set_lobby(lob, status="completed")
        await env.at(lob, 91.0)
        await A._janitor_tick(env)
        held = [r["body"] for r in await env.conn.fetch(
            "SELECT payload::text AS body FROM match_report_quarantine WHERE group_id = $1", lob.lid)]
        assert (len(held), len(await _games(env, lob))) == ((1, 0) if end == "refused" else (0, 1)), ("premise", held)
        for text in [await journal(), *held]:
            _is_unquoted(text, raw, tomb, name, left)
        if end == "recorded":
            await _recorded(env, lob, raw, name, left)
    run_env(monkeypatch, body)


def test_a_late_report_with_a_quote_moves_the_same_numbers_as_the_same_report_without_it(monkeypatch):
    """Twin lobbies, no journal, the same late report of the ones who stay: once with a true version and region, once with
    the deleted player quoted in both. Winner, rating, XP and gold of the three are the same; the quote is not on record."""
    async def body(env):
        ends = []
        for sent, region, left in (("v1.1.2.a75ee335a", "us", ("v1.1.2.a75ee335a", "us")),
                                   ("by Poison %s", "Poison", (main.QSCRUB_TEXT_GONE, main.QSCRUB_TEXT_SHORT))):
            lob = await _lobby(env, t=PLAYED_S)
            raw = lob.sids[3]
            rep = _quoting(await _left(env, lob), "Poison", sent)
            rep.region = region   # no part of what is signed
            await _delete(env, raw)
            a = await env.submit(rep)
            assert a.status == 200, a
            await _recorded(env, lob, raw, "Poison", left[0])
            assert await env.conn.fetchval("SELECT region FROM ffa_matches WHERE lobby_id = $1", lob.lid) == left[1]
            rows, (game,) = await A._mp(env, lob, 1), await _games(env, lob)
            ends.append((lob.pids.index(game["winner_id"]), [_money(rows[x]) for x in (0, 1, 2)]))
        assert ends[0] == ends[1] and ends[0][1][0][0] is not None, ends
    run_env(monkeypatch, body)

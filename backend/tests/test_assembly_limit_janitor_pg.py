"""SITTING-GOES-ON, part 2: a 2v2 match is not called off while its fourth
player still loads.

The janitor cancels a matched 2v2 series with fewer than four arrivals once its
queue rows are quiet. Players stop polling when the room is handed out, so the
quiet said nothing: it cancelled 60 to 120 s after the last poll, where the
server's own limit is main._ASSEMBLY_DEADLINE_SECONDS after the room. It waits
for that limit now, and the sweep of quiet queue rows in the same loop leaves
the rows until then: the cancel finds its series through them.

One series and several passes of the loop, its clocks set back 60 s between two
passes. Needs the live test database (cf_pg), through test_qclose1_pg's harness.
"""
import test_qclose1_pg as QC

main = QC.main
QUIET = ("active", None)
CALLED_OFF = ("cancelled", "stale_queue_rows")
KEEP = "IS NOT TRUE"
LIMIT = "AND (ts.room_issued_at IS NULL OR ts.room_issued_at"


async def rows(env, gid):
    return await env.conn.fetchval("SELECT count(*) FROM team_queue WHERE series_id = $1", gid)


async def later(env, gid, secs=60):
    """The series, `secs` seconds older."""
    await env.conn.execute("UPDATE team_series SET created_at = created_at - make_interval(secs => $2),"
                           " room_issued_at = room_issued_at - make_interval(secs => $2) WHERE id = $1",
                           gid, float(secs))
    await env.conn.execute("UPDATE team_queue SET matched_at = matched_at - make_interval(secs => $2),"
                           " last_polled = last_polled - make_interval(secs => $2) WHERE series_id = $1",
                           gid, float(secs))


async def passes(env, gid, n, loop=None):
    """[(the series' row, its queue rows)] after each of n passes, 60 s apart."""
    out = []
    for i in range(n):
        if i:
            await later(env, gid)
        await QC.tick(env, loop or main.team_queue_cleanup_loop)
        out.append((await QC.row(env, "team", gid), await rows(env, gid)))
    return out


async def balance(env, gid):
    return await env.conn.fetchval(
        "SELECT p.gold_earned - p.gold_spent FROM players p JOIN team_bets b ON b.player_id = p.id"
        " WHERE b.team_series_id = $1", gid)


async def handed_out(env):
    """The room was handed out 50 s ago, at the last poll of all four: passes
    fall 50, 110, 170 and 230 s after it, clear of 60, 90 and 180."""
    gid, _ = await QC.team_group(env, age_s=70, room_s=50, polled_s=50)
    await QC._team_bet(env, gid)
    return gid


def test_the_match_stands_until_the_limit_and_is_then_called_off(monkeypatch):
    assert main._ASSEMBLY_DEADLINE_SECONDS == 180

    async def body(env):
        gid = await handed_out(env)
        assert await passes(env, gid, 3) == [(QUIET, 4)] * 3
        assert (await QC._team_bet_settled(env, gid), await balance(env, gid)) == (False, 900)
        await later(env, gid)
        assert await passes(env, gid, 1) == [(CALLED_OFF, 0)]
        assert (await QC._team_bet_settled(env, gid), await balance(env, gid)) == (True, 1000)
    QC.run(monkeypatch, body, prefix="cf_asl")


def test_without_a_room_the_sixty_seconds_stay(monkeypatch):
    async def body(env):
        gid, _ = await QC.team_group(env, age_s=70, polled_s=61)
        assert await passes(env, gid, 1) == [(CALLED_OFF, 0)]
    QC.run(monkeypatch, body, prefix="cf_asn")


def test_a_continued_evening_stands_through_the_same_passes(monkeypatch):
    """Active, no arrival counted, no room hand-out, no queue row."""
    async def body(env):
        gid, _ = await QC.team_group(env, age_s=59)
        assert await passes(env, gid, 5) == [(QUIET, 0)] * 5
    QC.run(monkeypatch, body, prefix="cf_asc")


def test_the_rows_of_a_match_that_began_go_after_ninety_seconds(monkeypatch):
    """Four arrivals: nothing waits for these rows. And a series the cancel
    does not take (its stored hold) keeps them only up to the limit and two
    passes."""
    async def body(env):
        began, _ = await QC.team_group(env, age_s=130, room_s=119, polled_s=119)
        await env.conn.execute("UPDATE team_series SET spawn_confirmations = 4 WHERE id = $1", began)
        assert await passes(env, began, 1) == [(QUIET, 0)]
        held, _ = await QC.team_group(env, age_s=300, room_s=245, polled_s=245)
        await QC.stamp(env, "team", held, 5)
        assert await passes(env, held, 2) == [(QUIET, 4), (QUIET, 0)]
    QC.run(monkeypatch, body, prefix="cf_asr")


def test_mutant_without_the_kept_rows_the_match_hangs(monkeypatch):
    async def body(env):
        gid = await handed_out(env)
        loop = QC.mutant(main.team_queue_cleanup_loop, KEEP, "IS NOT NULL")
        got = await passes(env, gid, 4, loop)
        assert got == [(QUIET, 4), (QUIET, 0), (QUIET, 0), (QUIET, 0)], got
        assert await QC._team_bet_settled(env, gid) is False
    QC.run(monkeypatch, body, prefix="cf_asm1")


def test_mutant_without_the_limit_the_match_is_called_off_early(monkeypatch):
    async def body(env):
        gid = await handed_out(env)
        loop = QC.mutant(main.team_queue_cleanup_loop, LIMIT, LIMIT.replace("IS NULL", "IS NULL OR TRUE"))
        got = await passes(env, gid, 2, loop)
        assert got[1] == (CALLED_OFF, 0), got
    QC.run(monkeypatch, body, prefix="cf_asm2")

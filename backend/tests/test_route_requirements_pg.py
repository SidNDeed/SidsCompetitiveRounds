"""What some routes require before they read or write, against a real
PostgreSQL: each refusal with no table changed behind it, and the answer the
route gives when the requirement is met.

    LADDER_TEST_PG_DSN = the lane database
"""
import os
import sys
import time
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.normpath(os.path.join(HERE, "..", "api"))
for _p in (API, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pytest  # noqa: E402
from sqlalchemy import text  # noqa: E402

import main  # noqa: E402
from ban_sweep_pg_bounds import bounded_pg  # noqa: E402,F401  (autouse: every session bounded)
import test_ban_sweep_live as L  # noqa: E402
from test_ban_sweep_live import case  # noqa: E402,F401  (fixture)
import test_title_ladder_hooks_live as lh  # noqa: E402
from test_title_ladder_hooks_live import opened  # noqa: E402,F401  (fixture)


# -- a report filed as casual soon after a restart ----------------------------

@pytest.mark.parametrize("process_age,stamp_age,ranked,what", [
    (100, 30, True, "plain"),           # red without the change
    (100, 150, True, "plain"),          # red without the change
    (100, 30, True, "second reports"),  # red without the change: the first player is the opponent
    (100, 200, False, "plain"),         # control: too old for the map as well
    (100, None, False, "plain"),        # control: the account has no stamp
    (1000, 30, False, "plain"),         # control: the process is old enough for its own map to answer
    (100, 30, False, "reporter off"),   # control: one of the two has ranked off
    (100, 30, False, "opponent off"),   # control
])
def test_a_casual_report_after_a_restart_reads_the_stored_presence(
        case, opened, monkeypatch, process_age, stamp_age, ranked, what):
    monkeypatch.setattr(main, "_presence_seen", {})
    monkeypatch.setattr(main, "_PROCESS_STARTED_AT", time.monotonic() - process_age)
    monkeypatch.setattr(main, "_podium_cache",
                        {**main._podium_cache, "at": 0.0, "ok": False, "ids": [], "map": {}})
    room = "zz-restart-" + uuid.uuid4().hex[:12]

    async def body(sm):
        a, b = L._sid(), L._sid()
        async with sm() as db:
            pa = (await main.get_or_create_player(db, a, "zz a")).id
            pb = (await main.get_or_create_player(db, b, "zz b")).id
            await db.execute(text(
                "UPDATE players SET mod_seen_at = NOW(), ranked_enabled = TRUE, presence_seen_at = NULL"
                " WHERE id IN (:a, :b)"), {"a": pa, "b": pb})
            if stamp_age is not None:       # the opponent's stamp; the reporter has none
                await db.execute(text(
                    "UPDATE players SET presence_seen_at = clock_timestamp()"
                    " - make_interval(secs => CAST(:s AS double precision)) WHERE id = :o"),
                    {"s": stamp_age, "o": pa if what == "second reports" else pb})
            if what.endswith(" off"):
                await db.execute(text("UPDATE players SET ranked_enabled = FALSE WHERE id = :p"),
                                 {"p": pa if what == "reporter off" else pb})
            await db.commit()
        report = lh._report_1v1(room, a=a, b=b, ranked=False)
        if what == "second reports":
            report.reported_by_steam_id = b
        ans, exc, lines = await lh._submit(sm, main.submit_match, report)
        assert exc is None, exc
        async with sm() as db:
            stored = (await db.execute(text(
                "SELECT is_ranked, series_id IS NOT NULL FROM matches WHERE photon_room_id = :r"),
                {"r": room})).all()
            series = (await db.execute(text(
                "SELECT count(*) FROM ranked_series WHERE player1_id IN (:a, :b)"
                " AND player2_id IN (:a, :b)"), {"a": pa, "b": pb})).scalar()
        return ans, lines, [tuple(r) for r in stored], series
    ans, lines, stored, series = L._with_sm(case, body)
    assert stored == [(ranked, ranked)], (stored, lines)
    assert series == (1 if ranked else 0)
    assert (ans.series_status == "active") is ranked, ans
    word = "upgraded to ranked via stored presence" if ranked else "upgrade skipped"
    # with ranked off the upgrade is not looked at, and nothing is printed
    assert any(word in ln for ln in lines) is not what.endswith(" off"), lines

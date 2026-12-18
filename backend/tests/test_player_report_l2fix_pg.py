"""Ask 14 (the player report form), landing 2's cold round on the server part,
on PostgreSQL: what the routes do, for the report-route rows it required. The
case schema, the test app and the seeding are test_player_reports_pg.py's.

  R14  the admin log download's log line carries the admin's account id
       shortened as the bot's _discord_tail shortens an id, never whole.

The claims over the sources are test_player_report_l2fix.py's.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))
sys.path.insert(0, HERE)

from test_player_reports_pg import LOG, run_env, seed_game  # noqa: E402


# -- R14: the admin's account id in the log download's line -------------------------------

def test_r14_the_log_download_line_carries_the_admins_id_shortened_never_whole(monkeypatch, capsys):
    async def body(env):
        adm = await env.admin()
        me, ann = await env.players(2)
        token = await env.session(me.steam)
        g = await seed_game(env.conn, "1v1", [me.pid, ann.pid])
        r = await env.submit(token, "1v1", g, ann.steam, log_text=LOG)
        assert r.json() == {"ok": True, "log_stored": True}, r.text
        rid = await env.report_of(me, ann)
        capsys.readouterr()
        r = await env.log(adm, rid)
        assert r.status_code == 200, r.text
        lines = [x for x in capsys.readouterr().out.splitlines() if x.startswith("[PLAYER-REPORT]")]
        said = "[PLAYER-REPORT] log of %s downloaded by ...%s (" % (rid, adm.steam[-4:])
        assert len(lines) == 1 and lines[0].startswith(said), lines
        assert adm.steam not in lines[0], lines
    run_env(monkeypatch, body, prefix="plrtail")

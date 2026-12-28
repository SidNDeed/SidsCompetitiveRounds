"""A long version name does not lose a bug report, on PostgreSQL.

bug_reports.mod_version and game_version hold 32 characters, display_name 64. The report is stored with each field cut to its
column; the validator that cuts the two versions also serves the display name, which keeps its 64."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(HERE, "..", "api"), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from inv_pg import Req, case  # noqa: E402

import main  # noqa: E402
import schemas  # noqa: E402

VERSION = "1.42.0-beta.3+build.20261222.0a1b2c3d4e5f"       # 41 characters
NAME = "N" * 70


def _report(sid):
    return schemas.BugReportRequest(steam_id=sid, display_name=NAME, mod_version=VERSION, game_version=VERSION,
                                    description="it broke")


def test_the_two_versions_are_cut_to_their_columns_and_nothing_else_is():
    assert len(VERSION) == 41
    req = _report("76561190040600001")
    assert (req.mod_version, req.game_version) == (VERSION[:32], VERSION[:32])
    assert req.display_name == "N" * 64
    short = schemas.BugReportRequest(steam_id="76561190040600001", mod_version="1.42.0", game_version=None,
                                     severity="s" * 80, description="it broke")
    assert (short.mod_version, short.game_version, short.severity) == ("1.42.0", None, "s" * 64)


def test_a_report_with_a_long_version_is_stored(monkeypatch):
    async def body(env):
        p = await env.player()

        async def file(req):
            return await env.call(lambda db: main.submit_bug_report(req, Req(p.sid), db))
        ans = await file(_report(p.sid))
        assert ans.status == 200, ans
        got = await env.conn.fetchrow("SELECT mod_version, game_version, display_name FROM bug_reports"
                                      " WHERE steam_id = $1", p.sid)
        assert tuple(got) == (VERSION[:32], VERSION[:32], "N" * 64), dict(got)

        # MUTANT: the width the validator had before, set past it. The row is refused by its column and the report is lost.
        for field in ("mod_version", "game_version"):
            req = _report(p.sid)
            setattr(req, field, VERSION)
            req.description = "it broke, and %s is long" % field
            raised = None
            try:
                await file(req)
            except Exception as exc:
                raised = exc
            assert raised is not None and "character varying(32)" in str(raised), (field, raised)
        assert await env.conn.fetchval("SELECT count(*) FROM bug_reports WHERE steam_id = $1", p.sid) == 1
    case(monkeypatch, body, prefix="bugver")

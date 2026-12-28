"""The admin list of moderation cases, on PostgreSQL.

  OC1  more open cases than one page: every case is listed once, newest first, over the pages;
  OC2  the count is of all open cases, on every page, and no next page is named after the last."""
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(HERE, "..", "api"), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from inv_pg import case  # noqa: E402

import main  # noqa: E402
from mail_watch_kit import mutant, red  # noqa: E402


async def listed(env):
    a = await env.player()
    await env.conn.execute("INSERT INTO admin_users (steam_id, notes) VALUES ($1, 'a test admin')", a.sid)

    async def signed(*_a, **_kw):
        return None
    env.mp.setattr(main, "_require_admin", signed)
    for i in range(7):                                    # the 2nd to the 5th of one moment: the id decides between them
        await env.conn.execute(
            "INSERT INTO moderation_cases (kind, subject_player_id, evidence, bucket_key, status, created_at)"
            " VALUES ('mail_spam', $1, '{}', $2, $3, TIMESTAMPTZ '2026-01-01 00:00:00.123456+00' + make_interval(mins => $4))",
            a.id, "b%d" % i, "open" if i < 6 else "resolved", 1 if 1 <= i <= 4 else i)
    want = [str(r["id"]) for r in await env.conn.fetch(
        "SELECT id FROM moderation_cases WHERE status = 'open' ORDER BY created_at DESC, id DESC")]
    seen, cursor, pages = [], "", 0
    while pages < 9:
        ans = await env.call(lambda db: main.admin_moderation_cases(a.sid, "", "open", 2, db, cursor))
        assert ans.status == 200, ("OC1 the answer", ans)
        assert ans["total"] == 6, ("OC2", ans["total"])
        seen += [c["id"] for c in ans["cases"]]
        pages, cursor = pages + 1, ans["next_cursor"]
        if not cursor:
            break
    assert seen == want, ("OC1", len(seen))
    assert pages == 3, ("OC2", pages)


MUTANTS = {
    "the-moment-alone-pages": ("OC1", lambda mp: mutant(
        mp, main, "admin_moderation_cases", [(" AND c.id < CAST(:c_id AS uuid)", " AND CAST(:c_id AS uuid) IS NULL")])),
    "the-page-is-counted": ("OC2", lambda mp: mutant(
        mp, main, "admin_moderation_cases", [('"total": int(total)', '"total": len(out)')])),
}


def test_no_case_falls_off_the_end(monkeypatch):
    case(monkeypatch, listed, prefix="mwlist")


@pytest.mark.parametrize("name", sorted(MUTANTS))
def test_each_rule_is_seen(monkeypatch, name):
    tag, plant = MUTANTS[name]
    plant(monkeypatch)
    with red(tag):
        case(monkeypatch, listed, prefix="mwlistm")

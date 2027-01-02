"""What can be stored can be fetched: a bug report's log over the reader's limit, on PostgreSQL.

Both admin readers refuse a stored log over _BUG_LOG_MAX_GZ bytes. The submission asks the same number: a log over it is not
kept, and the ticket stands and says "log too large" in its answer, in its "created" event and where the admin's page shows the
log. A log exactly at the limit is kept, and both readers serve it."""
import gzip
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(HERE, "..", "api"), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from inv_pg import Req, case  # noqa: E402

import main  # noqa: E402
import schemas  # noqa: E402
from mail_watch_kit import mutant  # noqa: E402
from test_ban_record_pg import _admin, _open, _sig  # noqa: E402

LOG = "line one\nline two\nline three"
SIZE = len(gzip.compress(LOG.encode()))


async def post(env, p, words):
    req = schemas.BugReportRequest(steam_id=p.sid, description=words, log_text=LOG)
    return await env.call(lambda db: main.submit_bug_report(req, Req(p.sid), db))


async def readers(env, admin, rid):
    """The admin page's log text, and the download's answer."""
    page = await env.call(lambda db: main.get_bug_report(
        rid, admin_steam_id=admin, hmac_signature=_sig(admin, "bug_reports", rid), include_log=True, db=db))
    assert page.status == 200, page

    async def fetch(db):
        out = await main.download_bug_report_log(
            rid, admin_steam_id=admin, hmac_signature=_sig(admin, "bug_reports_log", rid), db=db)
        return {"text": bytes(out.body).decode()}
    return page["log_text"], await env.call(fetch)


def test_a_log_the_readers_would_refuse_is_not_kept_and_the_ticket_says_so(monkeypatch, tmp_path):
    async def body(env):
        _open(env)
        # The bug number comes from a sequence that the models do not know: the ground takes it from its migration.
        with open(os.path.join(HERE, "..", "sql", "086_bug_report_number.sql"), encoding="utf-8") as fh:
            await env.conn.execute(fh.read())
        env.mp.setattr(main, "BUG_REPORT_LOG_DIR", str(tmp_path))
        env.mp.setattr(main, "_BUG_REPORT_RECENT", {})
        admin, p = await _admin(env), await env.player()

        # At the limit: kept, and both readers serve it.
        env.mp.setattr(main, "_BUG_LOG_MAX_GZ", SIZE)
        kept = await post(env, p, "at the limit")
        assert kept["log_persisted"] is True and "log_note" not in kept.body, kept
        page, file = await readers(env, admin, kept["id"])
        assert page == LOG and file.status == 200 and file["text"] == LOG, (page, file)

        # One byte over it: the ticket stands and says why it has no log.
        env.mp.setattr(main, "_BUG_LOG_MAX_GZ", SIZE - 1)
        over = await post(env, p, "over the limit")
        assert over.status == 200 and over["bug_number"] > kept["bug_number"], over
        assert (over["log_persisted"], over.get("log_note")) == (False, "log too large"), over
        row = await env.conn.fetchrow("SELECT log_filename, log_bytes, description FROM bug_reports WHERE bug_number = $1",
                                      over["bug_number"])
        assert tuple(row) == (None, 0, "over the limit"), dict(row)
        page, file = await readers(env, admin, over["id"])
        assert page == "[log too large]" and file.status == 404, (page, file)
        assert len(list(tmp_path.iterdir())) == 1, list(tmp_path.iterdir())     # the kept one's; no marker, no part
        assert await post(env, p, "over the limit") == over                     # sent again: the same answer

        # MUTANT: the question left out. The answer says the log is there, and neither reader can give it.
        mutant(env.mp, main, "submit_bug_report", [("if len(data) > _BUG_LOG_MAX_GZ:", "if False:")])
        lost = await post(env, p, "over the limit, not asked")
        assert lost["log_persisted"] is True, lost
        page, file = await readers(env, admin, lost["id"])
        assert page.startswith("[log read error: ") and file.status == 413, (page, file)
    case(monkeypatch, body, prefix="buglog")

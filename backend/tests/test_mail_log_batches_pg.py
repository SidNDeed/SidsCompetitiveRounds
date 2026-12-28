"""The mail logs past their days, on PostgreSQL: the hourly sweep deletes at most 500 and reads none of them back.

  ML1  503 old ones: a sweep takes 500 and says so, the next one the last 3; a young one stays;
  ML2  the statement answers with their number alone."""
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(HERE, "..", "api"), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from inv_pg import case  # noqa: E402

import main  # noqa: E402
from mail_watch_kit import red  # noqa: E402

DELETE = "DELETE FROM mail_censor_hits WHERE id IN"
LAST = "               FOR UPDATE SKIP LOCKED)"


async def batches(env, delete=DELETE):
    p = await env.player()
    await env.conn.execute(
        "INSERT INTO mail_censor_hits (sender_id, created_at)"
        " SELECT $1, NOW() - make_interval(days => $2) FROM generate_series(1, 503)", p.id, main.MAIL_CENSOR_HITS_KEEP_DAYS + 1)
    await env.conn.execute("INSERT INTO mail_censor_hits (sender_id, created_at) VALUES ($1, NOW())", p.id)
    got = []
    with env.rewriting(delete, delete) as sent:
        for _ in range(3):
            async with env.sm() as db:
                got.append((await main._mail_retention_sweep(db))[2])
                await db.commit()
    left = await env.conn.fetchval("SELECT count(*) FROM mail_censor_hits")
    assert len(sent) == 3 and not any("RETURNING" in s for s in sent), ("ML2", sent)
    assert (got, left) == ([500, 3, 0], 1), ("ML1", got, left)


MUTANTS = {"no-bound": ("ML1", "               LIMIT 500" + LAST, LAST), "read-back": ("ML2", LAST, LAST + " RETURNING 1")}


def test_the_sweep_takes_500_a_pass(monkeypatch):
    case(monkeypatch, batches, prefix="mwlog")


@pytest.mark.parametrize("name", sorted(MUTANTS))
def test_each_rule_is_seen(monkeypatch, name):
    tag, old, new = MUTANTS[name]
    seen = {}

    async def body(env):
        with env.rewriting(old, new, where="DELETE FROM mail_censor_hits") as hits:
            seen["hits"] = hits
            await batches(env)
    with red(tag):
        case(monkeypatch, body, prefix="mwlogm")
    assert seen["hits"], name

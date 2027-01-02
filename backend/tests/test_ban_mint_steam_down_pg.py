"""A ban session is asked for while Steam gives no answer, on PostgreSQL, through main.app.

  SD1  no answer from Steam (the check is busy, or a fault's name): 502 steam_unavailable, nothing stored or recorded;
  SD2  Steam says no: 401 ticket_verification_failed, as before;
  SD3  the status is none of the three that the client takes as "this server cannot do it" (its fallback asks every five
       minutes): it asks again after the mint's spacing, as after a 401. The three are read from the client's own source."""
import os
import re
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(HERE, "..", "api"), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from inv_pg import case  # noqa: E402

import ban_mail_kit as K  # noqa: E402
import main  # noqa: E402
from mail_watch_kit import mutant, red  # noqa: E402

ASKED = 'word not in ("OK", "not_ok", "bad_ticket")'


def given_up_on():
    with open(os.path.join(HERE, "data", "ban_mail_fold", "BanRules.cs"), encoding="utf-8") as f:
        body = f.read().split("internal static Outcome ClassifyMint(", 1)[1].split("internal static", 1)[0]
    (line,) = re.findall(r"if \(((?:st == \d+(?: \|\| )?)+)\) return Outcome\.Unavailable;", body)
    assert "return Outcome.Retry;" in body.split(line, 1)[1], body
    return {int(s) for s in re.findall(r"\d+", line)}


async def steam_is_down(env):
    K.world(env)
    admin, p = await K._admin(env), await env.player("Mint Steam Down")
    unavailable = given_up_on()
    assert unavailable == {404, 503, 410}, unavailable
    async with K._client(env) as c:
        await K._ban(c, admin, p.sid)
        seen = K.seen(env)
        for word in ("busy", "TimeoutError", "HTTPError", "URLError"):
            K.steam(env, verdict=word)
            r = await K.mint(c, p.sid)
            assert r.status_code not in unavailable, ("SD3", word, r.status_code)
            assert (r.status_code, K.detail(r)) == (502, "steam_unavailable"), ("SD1", word, r.status_code, r.text)
        for word in ("not_ok", "bad_ticket"):
            K.steam(env, verdict=word)
            r = await K.mint(c, p.sid)
            assert (r.status_code, K.detail(r)) == (401, "ticket_verification_failed"), ("SD2", word, r.status_code, r.text)
        assert seen == [] and await env.conn.fetchval("SELECT count(*) FROM ban_sessions") == 0, ("SD1", "stored", seen)


MUTANTS = {"a-fault-is-a-refused-ticket": ("SD1", (ASKED, "False")),
           "a-refused-ticket-is-a-fault": ("SD2", (ASKED, 'word != "OK"')),
           "the-word-of-a-server-without-it": ("SD3", ("status_code=502", "status_code=503"))}


def test_steam_gives_no_answer(monkeypatch):
    case(monkeypatch, steam_is_down, prefix="mwsdn")


@pytest.mark.parametrize("name", sorted(MUTANTS))
def test_each_rule_is_seen(monkeypatch, name):
    tag, pair = MUTANTS[name]

    async def body(env):
        mutant(env.mp, main, "_ban_mint", [pair])
        await steam_is_down(env)
    with red(tag):
        case(monkeypatch, body, prefix="mwsdnm")

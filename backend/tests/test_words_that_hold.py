"""Three texts say what the code does: who may write a triage note, what the Discord text helper copies, where a 2v2 game is credited.

  WD1  the two internal bug-comment routes ask for the key and for no place in the network, and their models say so;
  WD2  an address is copied whole, an @ in it included; no < of a typed text is left bare, so no user mention forms;
  WD3  the ladder module's header names the functions that /health counts as its call sites."""
import asyncio
import os
import re
import sys
import types
import uuid

import pytest
from fastapi import HTTPException

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))

import discord_text  # noqa: E402
import main  # noqa: E402
import schemas  # noqa: E402
import title_ladders  # noqa: E402

ROUTES = (
    (main.internal_comment_on_bug_report, "report_id", str(uuid.uuid4()),
     schemas.BugReportInternalCommentRequest(actor_name="System", comment=" ")),
    (main.user_comment_on_bug_report, "bug_number", 1,
     schemas.BugReportUserCommentRequest(discord_id="1", comment=" ")))


@pytest.mark.parametrize("route,name,value,body", ROUTES, ids=["note", "reporter"])
def test_the_key_decides_and_the_model_says_so(monkeypatch, route, name, value, body):
    monkeypatch.setenv("API_SECRET_KEY", "the-key")

    def answer(address, key):
        request = types.SimpleNamespace(client=types.SimpleNamespace(host=address), headers={})
        with pytest.raises(HTTPException) as e:
            asyncio.run(route(**{name: value}, req=body, request=request, x_internal_key=key, db=None))
        return e.value.status_code
    assert answer("127.0.0.1", None) == 403, "WD1 from here without the key"
    assert answer("203.0.113.9", "the-key") == 400, "WD1 from anywhere with it: the empty comment is refused"
    said = type(body).__doc__
    assert "X-Internal-Key" in said and not re.search(r"localhost|local-network", said, re.I), "WD1 " + said


def test_an_address_is_copied_whole_and_no_mention_forms():
    typed = "see https://example.org/@everyone/a_b<@123> and <@123> @here"
    out = discord_text.escape_text(typed)
    assert out.startswith("see https://example.org/@everyone/a_b\\<\\@123"), "WD2 " + out
    assert "<" not in out.replace("\\<", "") and out.endswith("\\@here"), "WD2 " + out
    assert "every @ in it is escaped" not in " ".join(discord_text.__doc__.split()), "WD2 the module's own words"


def test_the_header_names_the_call_sites():
    said = title_ladders.__doc__.split("1. THE HOOK.")[1].split("2. THE ROUTER.")[0]
    named = re.findall(r"``(\w+)``\s+\((?:1v1|2v2|FFA)\)", said)
    assert named == [f.__name__ for f in main._LADDER_HOOK_SITES], ("WD3", named)

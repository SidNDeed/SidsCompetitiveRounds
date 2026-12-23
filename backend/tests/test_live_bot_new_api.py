"""The api of set 5 is live one day before its bot. Here the bot that is live then (its own text, read from the history)
polls what the new api makes of a flag: the evidence as the review worker writes it, flag_payload, and the mark of a
beta version. No database. Rules, ids, names and lines are MADE UP; the feed and the acknowledgement answer as main.py's
two routes do: a flag leaves the feed when its present revision is acknowledged, and any other revision gets 409.

When the bot of set 5 is live this file has done its work and can go."""

import asyncio
import datetime as dt
import json
import os
import subprocess
import sys
import types
from collections import defaultdict

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import flag_evidence as fe  # noqa: E402
import flag_now as fn  # noqa: E402
import seat_evidence as se  # noqa: E402
import test_bot_text_escape as bt  # noqa: E402

REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
LIVE_BOT = "befbae0aef16dc97d2b41a67fc5d48d00a1f6559"           # the main whose bot runs until the bot step
FLAG = "00000000-0000-0000-0000-0000000000f1"
GAME = "00000000-0000-0000-0000-0000000000a1"
LOWER, HIGHER = "1000000000000011", "1000000000000012"          # the pair's Steam ids, the lower player id's first
FIELD = 700                                                     # what the bot shows of a flag's evidence
LONG = ["%d %s" % (i, "x" * 120) for i in range(6)]


def _live_bot(commit):
    """The bot's text at `commit`. A clone without it fails here and says so: a skip would read as a passed row."""
    out = subprocess.run(["git", "-C", REPO, "show", commit + ":backend/discord_bot.py"], capture_output=True, timeout=60)
    if out.returncode:
        pytest.fail("this clone does not hold the live bot's text (commit %s); the row needs a clone with main's "
                    "history. git says: %s" % (commit[:8], out.stderr.decode("utf-8", "replace")[:200]))
    return out.stdout.decode("utf-8")


class _Rules:
    rev = "made-up"

    def render_line(self, _rule, items):
        return "\n".join("synthetic %s" % it["n"] for it in items)


def _details(kind, said=None):
    """The evidence of a flag as post_finding stores it (seat_evidence.review_flag_payload)."""
    pair, hands = (LOWER, HIGHER), None
    if kind == "game":
        rule = types.SimpleNamespace(id="r1", sitting=None, scope="game", when=("v", 1))
        said = LONG if said is None else said
        det = {"items": [{"n": n} for n in said], "subject_is_lo": [True] * len(said)}
    elif kind == "day":                                         # the check is about the opponent of the games counted
        rule = types.SimpleNamespace(id="r2", sitting=(types.SimpleNamespace(name="sitting.binomial_vs_own"), {}))
        det = {"items": [{"n": "day", "subject_is_lo": True}]}
    else:                                                       # the hands of one player over some days, a cut list
        rule, hands = types.SimpleNamespace(id="r3", sitting=None, scope="card", when=("v", 1)), HIGHER
        det = {"items": [{"n": "window"}], "subject_is_lo": [None], "truncated": True}
    return json.loads(json.dumps(se.review_flag_payload(_Rules(), rule, 7, det, pair, hands)))


def _row(kind, revision):
    """The flag's row as fetch_flag_context_rows reads it; what the match does not hold is None."""
    row = defaultdict(lambda: None)
    row.update({"id": FLAG, "match_id": GAME, "discord_evidence_revision": revision, "flag_reason": "review",
                "flag_details": _details(kind), "auto_invalidated": False, "restoration_required": False,
                "p1_steam_id": LOWER, "p1_name": "One", "p2_steam_id": HIGHER, "p2_name": "Two", "is_ranked": True,
                "duration": 321, "created_at": dt.datetime(2026, 1, 5, 12, 0, tzinfo=dt.timezone.utc)})
    return row


class _Session:
    """The database session of the feed's look for beta versions: the lower player ran one in this game."""

    def begin_nested(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        return False

    async def rollback(self):
        pass

    async def execute(self, sql, _binds):
        rows = [{"t": True}] if str(sql) == fn._fn_ob.OB_TABLE_SQL else [{"game": GAME, "steam_id": LOWER}]
        return types.SimpleNamespace(mappings=lambda: types.SimpleNamespace(all=lambda: rows))


class _Api:
    """The bot's http session with the new api behind it: one flag, due until its present revision is acknowledged.
    `meanwhile`: what happens between the post and its acknowledgement, once."""

    def __init__(self, row, meanwhile=None):
        self.row, self.meanwhile, self.due = row, meanwhile, True
        self.asked, self.shown, self.acked = [], [], []

    def get(self, url, **kw):
        assert url.endswith("/api/v1/internal/recent-flags")
        self.asked.append(kw["params"])
        return _Feed(self)

    def post(self, url, **kw):
        assert url.endswith("/api/v1/internal/recent-flags/ack")
        change, self.meanwhile = self.meanwhile, None
        if change:
            change(self.row)
        flag_id, revision = kw["params"]["flag_id"], kw["params"]["evidence_revision"]
        right = flag_id == FLAG and revision == self.row["discord_evidence_revision"]
        self.due = self.due and not right
        self.acked.append((revision, 200 if right else 409))
        return bt._Resp(200 if right else 409, {})


class _Feed:
    status = 200

    def __init__(self, api):
        self.api = api

    async def __aenter__(self):
        flags = [fe.flag_payload(self.api.row)] if self.api.due else []
        self.flags = await fn.fn_beta_feed(_Session(), flags)
        self.api.shown += self.flags
        return self

    async def __aexit__(self, *_exc):
        return False

    async def json(self):
        return {"flags": self.flags}


def _polls(api, times):
    """What the live bot posts in so many polls of one process."""
    sink = bt._Sink()
    ns = bt._lift_bot(_live_bot(LIVE_BOT), ("poll_anticheat_flags", "_ack_anticheat_flag", "_flag_color_and_emoji",
                                            "_review_flag_line", "_flag_embed_text", "_escape_text", "_escape_md"),
                      bt.HELPER_PARTS,
                      {"http_session": api, "API_SECRET_KEY": "x", "ADMIN_CHANNEL_ID": 1, "API_BASE_URL": "http://made.up",
                       "aiohttp": bt._AIOHTTP, "discord": bt._discord(), "datetime": dt.datetime,
                       "_flag_posts_pending_ack": {},
                       "bot": types.SimpleNamespace(get_channel=lambda _i: sink)})

    async def go():
        for _i in range(times):
            await ns["poll_anticheat_flags"]()
    asyncio.run(go())
    return sink.sent


@pytest.mark.parametrize("kind,revision,line,suspect", [
    ("game", 2, "\n".join("(about player %s) synthetic %s" % (LOWER, n) for n in LONG), LOWER),
    ("day", 1, "(about player %s; the games counted are the other player's) synthetic day" % HIGHER, HIGHER),
    ("window", 3, "The list was cut.\n(the hands of player %s were counted) synthetic window" % HIGHER,
     "not attributable")])
def test_the_live_bot_posts_a_flag_of_the_new_api_once_and_whole(kind, revision, line, suspect):
    api = _Api(_row(kind, revision))
    sent = _polls(api, 2)
    assert api.asked == [{"limit": 50}] * 2                     # it does not ask for the other modes
    (flag,) = api.shown                                         # the second poll had nothing to post
    assert flag["beta_words"] == "Beta version, run by One" and flag["flag_details"]["line"] == line
    (e,) = sent
    assert "review" in e.title and GAME in e.description and "advisory" in e.description
    assert e.field("Detector evidence") == (line if len(line) <= FIELD else line[:FIELD - 3] + "...")
    assert (len(line) > FIELD) == (kind == "game")              # one of the three is longer than its field
    assert e.field("Steam IDs / suspect").splitlines()[-1] == "Suspect(s): " + suspect
    assert not any("Beta" in value for _name, value in e.fields)     # the mark is missing that day, and nothing else is
    assert api.acked == [(revision, 200)]


def test_evidence_rewritten_before_its_acknowledgement_is_posted_once_more():
    """The worker writes the flag again between the post and its acknowledgement: that one gets 409 and the next poll
    posts the new wording under its own revision. The poll after it posts nothing."""
    def rewritten(row):
        row.update(flag_details=_details("game", ["new wording"]), discord_evidence_revision=3)
    api = _Api(_row("game", 2), rewritten)
    first, second = _polls(api, 3)
    assert first.field("Detector evidence").startswith("(about player %s) synthetic 0 xxx" % LOWER)
    assert second.field("Detector evidence") == "(about player %s) synthetic new wording" % LOWER
    assert api.acked == [(2, 409), (3, 200)] and api.asked == [{"limit": 50}] * 3


def test_a_clone_without_the_live_bots_commit_is_red_and_says_why():
    try:
        _live_bot("0" * 40)
    except BaseException as exc:                                # noqa: BLE001 -- pytest's fail and skip are no Exception
        got = exc
    assert type(got) is pytest.fail.Exception and "does not hold the live bot's text (commit 00000000)" in str(got)

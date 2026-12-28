"""TOUR-NOSHOW-ASK, the Discord side: discord_bot.py's functions lifted over
the harness's fake transport (no database, no Discord). The server's answers
are written here by hand; test_tournament_noshow_ask_pg.py proves that the
server gives them."""
import ast
import os
import re
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

import discord_collection_harness as H

ASK = "6f1c2d3e-0000-4000-8000-0000000000ab"
DID = {1: 912345678901234567, 2: 912345678901230002}
UNTIL = 1790000000
FUNCS = {"on_interaction", "poll_noshow_asks", "noshow_decide", "tournament_advance", "_stuck_reply",
         "api_get", "_modcase_uuid_ok", "_unix_ts",
         "_md_name", "_api_refusal_text", "_discord_tail", "_scrub_discord_id", "_bracket_progress_lines",
         "_tmatch_notice_message", "_tmatch_next_steps",
         "_noshow_did", "_noshow_until", "_noshow_player_message", "_noshow_organizer_message", "_noshow_post",
         "_noshow_ack", "_noshow_ask_player", "_noshow_tell_organizers", "_noshow_reply", "_noshow_click"}
ASSIGNS = {"_noshow_unacked", "_noshow_poll_ok", "_NOSHOW_CHECKIN", "_NOSHOW_DM", "_NOSHOW_HOW", "_NOSHOW_ORDER",
           "_NOSHOW_ORDER_LONG", "_NOSHOW_WHEN",
           "API_REFUSAL_SHOWN_MAX", "_BRACKET_SIDE_LABEL", "_BRACKET_SIDE_ORDER", "ASYNC_DEADLINE_DAYS"}


class Closed(Exception):
    pass


class Missing(Exception):
    pass


class View:
    def __init__(self, timeout=None):
        self.timeout, self.items = timeout, []

    def add_item(self, item):
        self.items.append(item)


class Embed(SimpleNamespace):
    def __init__(self, **kw):
        super().__init__(footer=None, **kw)

    def set_footer(self, text=None, **kw):
        self.footer = text


class World:
    """The bot over a fake gateway: `dms` and `posts` hold what was sent."""

    def __init__(self, asks=(), answer=None, send_error=None):
        self.asks, self.dms, self.posts, self.replies, self.edits = list(asks), [], [], [], []
        self.answer, self.send_error, self.order = answer, send_error, []
        world = self

        def user(uid):
            async def send(**kw):
                if world.send_error is not None:
                    raise world.send_error(uid) if callable(world.send_error) else world.send_error
                world.dms.append((uid, kw))
            return SimpleNamespace(id=uid, send=send)

        async def post(**kw):
            world.posts.append(kw)
        channel = SimpleNamespace(send=post)
        discord = SimpleNamespace(
            Interaction=object, InteractionType=SimpleNamespace(component="component"),
            AllowedMentions=SimpleNamespace(none=lambda: "none"), Forbidden=Closed, NotFound=Missing,
            Embed=Embed, ButtonStyle=SimpleNamespace(primary=1, secondary=2),
            ui=SimpleNamespace(View=View, Button=lambda **kw: SimpleNamespace(**kw)))
        self.rig = H.BotRig(self._handle, funcs=FUNCS, assigns=ASSIGNS, extra={
            "discord": discord, "ADMIN_CHANNEL_ID": 7,
            "bot": SimpleNamespace(get_user=user, get_channel=lambda cid: channel if cid == 7 else None)})

    async def _handle(self, call):
        if call.method == "GET":
            assert call.path == "/internal/tournaments/noshow-asks/outbox"
            return H.Reply(200, json={"asks": self.asks})
        got = self.answer(call) if self.answer else {"result": "recorded"}
        return got if isinstance(got, H.Reply) else H.Reply(200, json=got)

    def poll(self):
        H.run(self.rig.ns["poll_noshow_asks"]())

    def posted(self):
        """(the route's last part, the body) of each POST."""
        return [(c.path.rsplit("/", 1)[-1], c.payload) for c in self.rig.calls if c.method == "POST"]

    def press(self, cid, uid=DID[1]):
        world = self

        async def defer(**kw):
            world.order.append(("defer", kw))

        async def say(content=None, **kw):
            world.order.append(("reply", kw))
            world.replies.append(content)

        async def edit(**kw):
            world.edits.append(kw)
        H.run(self.rig.ns["on_interaction"](SimpleNamespace(
            type="component", data={"custom_id": cid}, user=SimpleNamespace(id=uid),
            response=SimpleNamespace(defer=defer, send_message=say), followup=SimpleNamespace(send=say),
            message=SimpleNamespace(edit=edit))))
        return self.replies[-1] if self.replies else None


def _ask(**kw):
    seats = [{"seat": n, "name": name, "dm_state": "pending", "discord_id": str(DID[n]), "choice": None,
              "facts": {"last_ready_ts": None, "checkin_answer": None, "checkin_ts": None, "extension_ts": None,
                        "series_wins": 0}} for n, name in ((1, "al*pha"), (2, "beta"))]
    a = {"ask_id": ASK, "code": ASK[:8], "kind": "async", "open": True, "side_label": "WB R1", "state": "asking",
         "short": False, "ask_until_ts": UNTIL, "organizer_until_ts": None, "seats": seats, "games_played": 0,
         "casual_games": 0, "organizer_choice": None, "decided_by": None, "decided_seat": None,
         "org_event_rev": 1, "org_posted_rev": 0}
    a.update(kw)
    return a


def _done(a, rev):
    """The ask with its two questions reported and `rev` as its newest event."""
    for s in a["seats"]:
        s.update(dm_state="sent", discord_id=None)
    return dict(a, org_event_rev=rev, org_posted_rev=rev - 1)


def _ids(kw):
    return [b.custom_id for b in kw["view"].items] if kw.get("view") else []


# -- what is sent --------------------------------------------------------------

def test_one_poll_asks_both_players_posts_once_and_reports_each():
    w = World([_ask()])
    w.poll()
    assert [uid for uid, _ in w.dms] == [DID[1], DID[2]] and len(w.posts) == 1
    assert w.posted() == [("delivery", {"channel": "dm_p1", "outcome": "sent"}),
                          ("delivery", {"channel": "dm_p2", "outcome": "sent"}),
                          ("delivery", {"channel": "org", "outcome": "sent", "rev": 1})]
    kw = w.dms[0][1]
    assert _ids(kw) == [f"tnsa:{ASK}:self", f"tnsa:{ASK}:opp"] and kw["view"].timeout is None
    assert kw["allowed_mentions"] == "none" and w.posts[0]["allowed_mentions"] == "none"
    text = kw["embed"].description
    assert f"<t:{UNTIL}:F>" in text and "A played result counts." in text and "beta" in text
    assert "al\\*pha" in w.posts[0]["embed"].description
    assert _ids(w.posts[0]) == [], "no buttons while the players are asked"
    assert [ln for ln in w.rig.logs if ln == "[NOSHOW] outbox poll ok n=1"]
    w.poll()
    assert len([ln for ln in w.rig.logs if ln.startswith("[NOSHOW] outbox poll ok")]) == 1


def test_the_short_question_says_that_the_loss_is_of_this_match_only():
    ask = World().rig.ns["_noshow_player_message"]
    words = "does not count as a missed tournament"
    said = ask(_ask(short=True), 1)[1].description
    assert words in said and words not in ask(_ask(), 1)[1].description
    assert "The Forfeit button in the game gives up this match only; a later match has its own." in said


def test_the_long_question_says_what_an_away_player_without_an_answer_loses():
    ask = World().rig.ns["_noshow_player_message"]
    said, short = ask(_ask(), 1)[1].description, ask(_ask(short=True), 1)[1].description
    keeps, loses = "answered here, or your game is open", "Otherwise you are out of the whole tournament"
    assert said.index(keeps) < said.index(loses) and "it counts as a missed tournament" in said
    # who was called up and never told of it is out too, without the miss (tournaments._recompute_player_penalty)
    assert "not if you came from the waiting list and the message about your place never reached you" in said
    assert keeps not in short and loses not in short


@pytest.mark.parametrize("short", [False, True])
@pytest.mark.parametrize("casual", [0, 1])
def test_the_question_and_its_post_stay_true_when_a_game_is_recorded_as_they_are_sent(casual, short):
    """The page was read at 0-0: no word says that nothing was played."""
    ns = World().rig.ns
    content, embed, _ = ns["_noshow_player_message"](_ask(short=short, games_played=0, casual_games=casual), 1)
    post = ns["_noshow_organizer_message"](_ask(short=short, games_played=0, casual_games=casual))[0]
    assert "was not finished" in content and "was not finished" in embed.description
    for words in (content, embed.description, post.title, post.description):
        assert not re.search(r"(?i)not play(ed)?\b|did not start|played it|no game on record|casual games only", words), words


def test_after_a_casual_game_the_long_question_promises_no_order(monkeypatch):
    """The server holds the match then, whoever leads. The short form does not wait for it."""
    ns = World().rig.ns
    ask, order = ns["_noshow_player_message"], ns["_NOSHOW_ORDER_LONG"]
    for games, says in ((0, "The two of you played casual games while it was open."), (1, "was not finished")):
        content, embed, _ = ask(_ask(casual_games=1, games_played=games), 1)
        text = embed.description
        assert says in text and "was not finished" in content
        assert ("played casual games" in text) is (games == 0), text
        assert "the server sends nobody on by itself" in text and "this decides" not in text and order not in text
    assert "this decides: " + order in ask(_ask(), 1)[1].description
    assert "this decides: " + ns["_NOSHOW_ORDER"] in ask(_ask(short=True, casual_games=1), 1)[1].description
    assert [_sent_on(monkeypatch, short, {"lead": 2}, casual=1) for short in (False, True)] == [None, 2]


def test_a_question_sent_in_the_organizers_time_names_the_end_of_that_time():
    ask = World().rig.ns["_noshow_player_message"]
    late = ask(_ask(state="organizer", organizer_until_ts=UNTIL + 5), 1)[1].description
    assert f"until <t:{UNTIL + 5}:F>" in late and f"<t:{UNTIL}:F>" not in late
    assert f"until <t:{UNTIL}:F>" in ask(_ask(), 1)[1].description


def test_the_short_form_names_its_own_order_and_never_waits_for_an_organizer():
    ns = World().rig.ns
    order = "leads the series, else the only answer, else the player who missed the smaller share of"
    content, embed, _ = ns["_noshow_player_message"](_ask(short=True), 1)
    assert "was not finished" in content and "was not finished" in embed.description and order in embed.description
    assert "did more" not in embed.description

    def post(**kw):
        return ns["_noshow_organizer_message"](_ask(short=True, **kw))[0].description
    text = post(casual_games=2)
    assert "2 casual game(s)" in text and order in text and f"until <t:{UNTIL}:F>" in text
    assert "sends nobody on" not in text and "once a day" not in text
    assert order in post(state="decided", open=False, decided_by="effort", decided_seat=1)
    assert order not in ns["_noshow_player_message"](_ask(), 1)[1].description                # control: the long form


def _api(name):
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api", name)
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def test_the_order_in_the_words_is_the_order_in_the_server():
    """The keys of the short form as the code asks them, one behind the other, and the words the same way."""
    src = _api("tournament_noshow.py")
    step = src[src.index("async def _step("):src.index("def _alone_there(")]
    assert step.index("_alone_there(ask, p1, p2, now) if short") < step.index("if alone else await _by_record(")
    record = src[src.index("async def _by_record("):src.index("async def short_ask_open(")]
    assert record.index("_given_way(ask)") < record.index('"series_lead"') < record.index("answer_seat")
    keys = src[src.index("def answer_seat("):src.index("async def advance_asks(")]
    assert keys.index('"lone_answer"') < keys.index('"missed_share"') < keys.index('"signed_up"')
    (stale,) = re.findall(r"^READY_STALE_SECONDS = (\d+)", _api("tournaments.py"), re.M)
    (after,) = re.findall(r"^IN_PLAY_MINUTES = (\d+)", _api("tournaments.py"), re.M)
    ns = World().rig.ns
    post = ns["_noshow_organizer_message"](_ask(short=True))[0].description
    done = ns["_noshow_organizer_message"](_ask(short=True, state="decided", open=False, decided_by="effort",
                                                decided_seat=2))[0].description
    for text in (ns["_noshow_player_message"](_ask(short=True), 1)[1].description, post, done):
        at = [text.index(x) for x in ("game is open when the server decides (when this time ends, but not while a "
                                      f"fight of this match runs and not within {after} minutes after its last game)",
                                      f"closed for {int(stale) // 60} minutes",
                                      "named the other", "the other one named, if nobody else answered",
                                      "leads the series", "the only answer",
                                      "missed the smaller share", "the earlier signup")]
        assert at == sorted(at), text


def test_the_long_form_names_every_key_of_the_server_in_its_order():
    """The question, the organizers' post in their time and the post of the decision; and no "did more": the last
    keys, the only answer, the missed share and the signup, say nothing of the kind."""
    src = _api("tournament_noshow.py")
    record = src[src.index("async def _by_record("):src.index("async def short_ask_open(")]
    assert (record.index("_given_way(ask)") < record.index('"series_lead"')
            < record.index("effort_seat if ask.ask_minutes == LONG_MINUTES"))
    keys = src[src.index("def effort_seat("):src.index("async def advance_asks(")]
    at = [keys.index(f'"{k}"') for k in ("ready_up", "checkin", "extension", "lone_answer", "missed_share",
                                         "signed_up")]
    assert at == sorted(at)
    (equal,) = re.findall(r"^READY_EQUAL_SECONDS = (\d+) \* 60 ", src, re.M)
    (ranks,) = re.findall(r"^_CHECKIN_RANK = \{(.*)\}$", src, re.M)
    rank = {k: int(v) for k, v in re.findall(r'"(\w+)": (\d+)', ranks)}
    said = {"contacted_no_response": "wrote and got no answer", "yes_playing": "would play", "not_yet": "still arranging"}
    assert sorted(rank) == sorted(said)
    ns = World().rig.ns
    org = ns["_noshow_organizer_message"]
    for text in (ns["_noshow_player_message"](_ask(), 1)[1].description,
                 org(_ask(state="organizer", organizer_until_ts=UNTIL))[0].description,
                 org(_ask(state="decided", open=False, decided_by="effort", decided_seat=1))[0].description):
        text = text[text.index("the other one named"):]
        at = [text.index(x) for x in ("the other one named, if nobody else answered", "leads the series",
                                      "by what each did before this question",
                                      f"open last, by at least {equal} minutes",
                                      *[said[k] for k in sorted(rank, key=rank.get, reverse=True)],
                                      "asked for more time", "the only answer", "missed the smaller share",
                                      "the earlier signup")]
        assert at == sorted(at) and "did more" not in text, text


# what decides -> its words in the order that the question and the post name
SAID = {"there": "whose game is open when the server decides", "named": "the other one named",
        "lead": "who leads the series", "open last": "whose game was open last",
        "check-in": "the stronger check-in answer", "later check-in": "of two equal ones the later",
        "more time": "who asked for more time", "only answer": "the only answer", "missed": "missed the smaller share",
        "signup": "the earlier signup"}
# never two in one ask: a lone answer names one player, and two check-in answers are equal or they are not
APART = [{"named", "only answer"}, {"check-in", "later check-in"}]


def _speak(ask, sig, score, now, key, n):
    """`key` speaks for seat n, by no more than the words ask for."""
    o, hour = 3 - n, timedelta(hours=1)

    def put(seat, **kw):
        for k, v in kw.items():
            setattr(ask, f"p{seat}_{k}", v)
    if key == "there":
        sig[n].ready_at = now
    elif key == "named":
        put(o, choice_signup_id=sig[n].id)
    elif key == "lead":
        score[n - 1] = 1
    elif key == "open last":
        put(n, last_ready_at=now - hour)
        put(o, last_ready_at=now - hour - timedelta(minutes=30))
    elif key == "check-in":                                      # the stronger one, though it is the earlier
        put(n, checkin_answer="yes_playing", checkin_at=now - 2 * hour)
        put(o, checkin_answer="not_yet", checkin_at=now - hour)
    elif key == "later check-in":
        put(n, checkin_answer="not_yet", checkin_at=now - hour)
        put(o, checkin_answer="not_yet", checkin_at=now - 2 * hour)
    elif key == "more time":
        put(n, extension_at=now - hour)
    elif key == "only answer":
        put(n, choice_signup_id=sig[n].id)
    elif key == "missed":
        sig[o].penalty_at_signup = 1
    else:
        assert key == "signup", key
        sig[n].signed_up_at = now - 2 * hour


def _server(monkeypatch, short, keys, *, casual=0, just_played=False, there=(), banned_since=False, **fields):
    """The server's own step at the end of an ask (tournament_noshow._step, and in it _alone_there, _by_record and
    _write_result), on plain objects: the two seats are equal but for `keys`, {what decides: the seat it speaks for}.
    Every read of the database is answered here. Returns (the ask, the signups by seat, whose miss was counted)."""
    import main  # noqa: F401
    import tournament_noshow as N
    import tournaments as T
    now = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
    sig = {n: SimpleNamespace(id=f"s{n}", player_id=f"player {n}", ready_at=now if n in there else None,
                              penalty_at_signup=0, signed_up_at=now - timedelta(hours=1), forfeited=False,
                              disqualified_at=None) for n in (1, 2)}
    ask = SimpleNamespace(ask_minutes=N.SHORT_MINUTES if short else N.LONG_MINUTES, due_at=now, org_event_rev=1,
                          state="asking" if short else "organizer", organizer_until=now,
                          organizer_choice_signup_id=None, decided_signup_id=None)
    for n in (1, 2):
        setattr(ask, f"p{n}_signup_id", sig[n].id)
        setattr(ask, f"p{n}_dm_state", "sent")
        for k in ("choice_signup_id", "answered_at", "last_ready_at", "checkin_answer", "checkin_at", "extension_at"):
            setattr(ask, f"p{n}_{k}", None)
    score, missed = [0, 0], []
    for key, n in keys.items():
        _speak(ask, sig, score, now, key, n)
    vars(ask).update(fields)
    m = SimpleNamespace(id="m", series_id="x", status=N.MATCH_STATUS, winner_signup_id=None, ended_at=None)

    def always(x):
        async def fn(*a, **kw):
            return x
        return fn

    async def count_the_miss(db, player_id):
        missed.append(player_id)

    async def signups(stmt):
        return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: list(sig.values())))
    for mod, name, fn in (
            (N, "_locked", always((m, ask))), (N, "_clock", always(now)), (N, "_fight_running", always(False)),
            (N, "_casual_games", always(casual)), (N, "_score", always(tuple(score))),
            (T, "_decided_series_takes_precedence", always(False)), (T, "_game_just_ended", always(just_played)),
            (T, "_assert_tournament_service_policy", always(None)), (T, "_ban_moment", lambda m: now),
            (T, "_evidence", always(T._Seen(now, True, {}, frozenset(), frozenset(("s1", "s2") if banned_since else ())))),
            (T, "_a_ban_is_being_written", always(False)),
            (T, "_match_checkin_answers", always({})), (T, "_recompute_player_penalty", count_the_miss),
            (T, "_apply_terminal_transitions", always(None)), (T, "_enqueue_match_completion_notices", always(None))):
        monkeypatch.setattr(mod, name, fn)
    H.run(N._step(SimpleNamespace(execute=signups, flush=always(None)), "a", "m"))
    return ask, sig, missed


def _sent_on(monkeypatch, short, keys, **kw):
    """The seat that the server sends on, or None when it writes no result."""
    return {"s1": 1, "s2": 2, None: None}[_server(monkeypatch, short, keys, **kw)[0].decided_signup_id]


@pytest.mark.parametrize("short", [True, False])
def test_the_server_decides_in_the_order_of_the_words(monkeypatch, short):
    """The rule itself against the words, not words against words. The order is read off the bot's own sentence. For
    each two of its keys, one for each seat, the server sends on the seat of the one that is named first; each key
    decides alone; and a key that the sentence of this form leaves out decides nothing in it. When either side
    changes without the other, this is red."""
    ns = World().rig.ns
    order = ns["_NOSHOW_ORDER" if short else "_NOSHOW_ORDER_LONG"]
    for text in (ns["_noshow_player_message"](_ask(short=short), 1)[1].description,
                 ns["_noshow_organizer_message"](_ask(short=short, state="organizer"))[0].description,
                 ns["_noshow_organizer_message"](_ask(short=short, state="decided", open=False, decided_by="effort",
                                                      decided_seat=1))[0].description):
        assert order in text
    said = sorted((k for k in SAID if SAID[k] in order), key=lambda k: order.index(SAID[k]))
    left_out = {"open last", "check-in", "later check-in", "more time"} if short else {"there"}
    assert set(said) == set(SAID) - left_out
    if short:                                       # the exception in brackets: their own word before their open game
        alone = order.index("(unless they alone answered and named the other)")
        assert order.index(SAID["there"]) < alone < order.index(SAID["named"])
        both = dict(p1_choice_signup_id="s2", p2_choice_signup_id="s1")          # each named the other: no lone answer
        assert [_sent_on(monkeypatch, short, {"there": n}, **both) for n in (1, 2)] == [1, 2]
        said.remove("named")
        said.insert(said.index("there"), "named")
        assert _sent_on(monkeypatch, short, {"there": 2}, just_played=True) is None, "not within the minutes it names"
    for i, first in enumerate(said):
        assert [_sent_on(monkeypatch, short, {first: n}) for n in (1, 2)] == [1, 2], first
        for then in said[i + 1:]:
            if {first, then} not in APART:
                got = [_sent_on(monkeypatch, short, {first: n, then: 3 - n}) for n in (1, 2)]
                assert got == [1, 2], f"the words name {first!r} before {then!r}"
    for key in left_out:
        assert _sent_on(monkeypatch, short, {key: 2}) == 1, f"{key!r} decides, and the words do not say so"


@pytest.mark.parametrize("short", [True, False])
def test_the_price_in_the_words_is_what_the_server_writes(monkeypatch, short):
    """Seat 1 leads, so seat 2 reads what it costs not to go on. One whom a ban keeps away since the deadline is not
    marked either: the long question says that a ban has its own rules."""
    text = World().rig.ns["_noshow_player_message"](_ask(short=short), 2)[1].description
    long_price = ("If you do not go on but answered here, or your game is open when this is decided, you lose this "
                  "match only. Otherwise you are out of the whole tournament, and it counts as a missed tournament "
                  "(not if you came from the waiting list and the message about your place never reached you). "
                  "A ban has its own rules.")
    short_price = "The player who does not go on loses this match only; it does not count as a missed tournament."
    assert (long_price in text, short_price in text) == (not short, short)
    for answered in (False, True):
        for there in ((), (1, 2)):
            ask, sig, missed = _server(monkeypatch, short, {"lead": 1}, there=there,
                                       p2_choice_signup_id="s2" if answered else None)
            assert ask.decided_signup_id == "s1" and not sig[1].forfeited
            out = not (short or answered or there)
            assert (sig[2].forfeited, missed) == ((True, ["player 2"]) if out else (False, [])), (answered, there)
    if not short:
        ask, sig, missed = _server(monkeypatch, short, {"lead": 1}, banned_since=True)
        assert (ask.decided_signup_id, sig[2].forfeited, missed) == ("s1", False, [])


@pytest.mark.parametrize("short", [True, False])
@pytest.mark.parametrize("said,whose", [((2, None), "al\\*pha"), ((None, 1), "beta"), ((1, None), None),
                                        ((None, 2), None), ((2, 1), None), ((None, None), None)])
def test_the_post_says_when_a_players_own_answer_decided(short, said, whose):
    """A lone answer for the opponent comes before everything on record: then no order is named, and not that nobody
    chose in time."""
    a = _ask(short=short, state="decided", open=False, decided_by="effort", decided_seat=1 if said[1] == 1 else 2)
    for seat, choice in zip(a["seats"], said):
        seat["choice"] = choice
    text = World().rig.ns["_noshow_organizer_message"](a)[0].description
    late = "no organizer chose in time; the order is " in text
    assert (f"{whose}'s own answer decided" in text, late) == ((True, False) if whose else (False, True))
    assert "own answer decided" not in text or whose


@pytest.mark.parametrize("tail,result", [("self", "agreed"), ("org:1", "recorded")])
def test_a_choice_says_how_long_the_bracket_can_wait(tail, result):
    """The two numbers are the server's: its look every so many seconds, and the minutes after a game, which hold a
    choice only in a tournament without a start time."""
    (looks,) = re.findall(r"await _aio\.sleep\((\d+)\)", _api("tournaments.py"))
    (after,) = re.findall(r"^IN_PLAY_MINUTES = (\d+)", _api("tournaments.py"), re.M)
    said = World(answer=lambda c: {"result": result, "until_ts": UNTIL}).press(f"tnsa:{ASK}:{tail}")
    assert int(looks) < 60 and "within a minute, or when a running fight of this match is over" in said
    assert f"without a start time it can take until {after} minutes after the last game" in said


def test_two_different_choices_name_no_rule_of_one_form_only():
    said = World(answer=lambda c: {"result": "to_organizers", "until_ts": UNTIL}).press(f"tnsa:{ASK}:self")
    assert "the server decides by the rule named in the question" in said and "did more" not in said


def test_a_report_the_server_did_not_take_is_repeated_and_the_message_is_not():
    down = {"on": True}
    w = World([_ask()], answer=lambda c: H.Reply(503, json={}) if down["on"] else {"result": "recorded"})
    w.poll()
    assert (len(w.dms), len(w.posts)) == (2, 1)
    w.asks = [_ask()]                     # the server still owes all three
    down["on"] = False
    w.poll()
    assert (len(w.dms), len(w.posts)) == (2, 1), "sent twice"
    assert w.posted()[3:] == w.posted()[:3] and w.rig.ns["_noshow_unacked"] == {}


@pytest.mark.parametrize("why,outcome", [("no_account", "no_link"), (Closed(), "dm_closed"),
                                         (Missing(), "dm_closed"),
                                         (lambda uid: RuntimeError(f"to {uid}"), None)])
def test_a_question_that_cannot_arrive_is_reported_as_what_it_is(why, outcome):
    a = _ask(org_posted_rev=1)
    if why == "no_account":
        for s in a["seats"]:
            s["discord_id"] = None
    w = World([a], send_error=None if why == "no_account" else why)
    w.poll()
    want = [] if outcome is None else [("delivery", {"channel": f"dm_p{n}", "outcome": outcome}) for n in (1, 2)]
    assert w.posted() == want and w.dms == []
    assert [ln for ln in w.rig.logs if str(DID[1]) in ln or str(DID[2]) in ln] == []
    if outcome is None:
        for did in DID.values():
            assert [ln for ln in w.rig.logs if "again next tick" in ln and "..." + str(did)[-4:] in ln]


def test_no_question_goes_out_for_an_ask_that_is_over():
    w = World([_ask(open=False, state="decided", decided_by="effort", decided_seat=1)])
    w.poll()
    assert w.dms == [] and len(w.posts) == 1


def test_the_organizers_post_follows_the_state():
    w = World()
    org = w.rig.ns["_noshow_organizer_message"]
    buttons = [f"tnsa:{ASK}:org:1", f"tnsa:{ASK}:org:2"]

    def post(a):
        embed, view = org(a)
        return embed.title + "\n" + embed.description, _ids({"view": view})
    text, ids = post(_ask())
    assert ids == [] and f"until <t:{UNTIL}:F>" in text
    text, ids = post(_done(_ask(state="organizer", organizer_until_ts=UNTIL + 5), 2))
    assert ids == buttons and f"<t:{UNTIL + 5}:F>" in text and f"/noshow-decide {ASK[:8]} 1" in text
    assert "casual" not in text
    text, ids = post(_done(_ask(state="organizer", organizer_until_ts=UNTIL, casual_games=2), 3))
    assert ids == buttons and "2 casual game(s)" in text and "sends nobody on by itself" in text
    assert "again once a day" in text
    assert post(_ask(short=True))[1] == buttons, "the short form has one stage: an organizer chooses in it"
    answered = _ask(state="decided", open=False, decided_by="organizer", decided_seat=2)
    answered["seats"][0]["choice"] = 1
    text, ids = post(answered)
    assert ids == [] and "**beta** goes on: an organizer chose." in text and "answered: al\\*pha goes on" in text
    assert "**beta** goes on: the other player gave this match up." in post(dict(answered, decided_by="conceded"))[0]


def test_every_word_the_server_can_store_for_a_decision_has_its_words_here():
    sql = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sql", "483_tournament_noshow_ask.sql")
    with open(sql, encoding="utf-8") as fh:
        (words,) = re.findall(r"decided_by IN \(([^)]*)\)", fh.read())
    assert sorted(re.findall(r"'(\w+)'", words)) == sorted(World().rig.ns["_NOSHOW_HOW"])


# -- a press ----------------------------------------------------------------------

@pytest.mark.parametrize("tail,uid,route,body", [
    ("self", DID[1], "answer", {"actor_discord_id": str(DID[1]), "choice": "self"}),
    ("opp", DID[2], "answer", {"actor_discord_id": str(DID[2]), "choice": "opponent"}),
    ("org:1", 55, "organizer-decision", {"actor_discord_id": "55", "advance": 1}),
    ("org:2", 55, "organizer-decision", {"actor_discord_id": "55", "advance": 2}),
])
def test_a_press_reaches_its_route_with_the_pressers_own_id(tail, uid, route, body):
    w = World()
    said = w.press(f"tnsa:{ASK}:{tail}", uid)
    assert w.posted() == [(route, body)]
    assert w.rig.calls[0].path == f"/internal/tournaments/noshow-asks/{ASK}/{route}"
    assert w.rig.calls[0].total == 10
    assert w.order[0] == ("defer", {"ephemeral": True}) and w.order[1][1]["ephemeral"] is True
    assert said.startswith("✅ Recorded") and w.edits == [{"view": None}]
    assert [ln for ln in w.rig.logs if str(DID[1]) in ln or str(DID[2]) in ln] == []


@pytest.mark.parametrize("cid", [f"tnsa:{ASK}", f"tnsa:{ASK}:me", f"tnsa:{ASK}:org", f"tnsa:{ASK}:org:3",
                                 "tnsa:x:self", f"tnsa:{ASK}:self:1"])
def test_a_button_of_another_shape_reaches_no_route(cid):
    w = World()
    assert "Unrecognized" in w.press(cid) and w.posted() == []


@pytest.mark.parametrize("tail,result,words,buttons_go", [
    ("self", "agreed", "You both named the same player", True),
    ("self", "to_organizers", "an organizer can choose", True),
    ("self", "already_recorded", "already gave this answer", True),
    ("self", "already_answered", "cannot be changed", True),
    ("self", "not_your_match", "not your match", False),
    ("self", "not_linked", "/link", False),
    ("self", "closed", "decided already", True),
    ("org:1", "already_decided", "The first choice stands", True),
    ("org:1", "refused_not_organizer", "Only an organizer", False),
    ("org:1", "refused_own_match", "your own match", False),
    ("org:1", "not_open_to_organizers", "still being asked", False),
    ("org:1", "a_new_word", "does not know", False),
])
def test_each_answer_of_the_server_has_its_words(tail, result, words, buttons_go):
    w = World(answer=lambda c: {"result": result, "until_ts": UNTIL})
    assert words in w.press(f"tnsa:{ASK}:{tail}") and bool(w.edits) == buttons_go


def test_a_different_answer_behind_the_end_promises_no_organizer_yet():
    """The server gives no time then: the organizers' time opens with its next look, or never."""
    said = World(answer=lambda c: {"result": "to_organizers", "until_ts": None}).press(f"tnsa:{ASK}:self")
    assert "the time to answer is over" in said and "looks at the match next" in said and "<t:" not in said


def test_a_refusal_and_a_silent_server_keep_the_buttons():
    w = World(answer=lambda c: H.Reply(409, json={"detail": "Banned: participant"}))
    assert "Banned: participant" in w.press(f"tnsa:{ASK}:self") and w.edits == []

    def dead(call):
        raise RuntimeError(f"no route for {DID[1]}")
    w = World(answer=dead)
    assert "did not answer" in w.press(f"tnsa:{ASK}:self") and w.edits == []
    assert [ln for ln in w.rig.logs if "got no answer" in ln] and not [ln for ln in w.rig.logs if str(DID[1]) in ln]


def test_the_command_does_what_the_button_does():
    w = World()
    ctx = w.rig.ctx(55)
    H.run(w.rig.ns["noshow_decide"](ctx, ASK[:8].upper(), 2))
    assert w.posted() == [("organizer-decision", {"actor_discord_id": "55", "advance": 2})]
    assert w.rig.calls[0].path == f"/internal/tournaments/noshow-asks/{ASK[:8]}/organizer-decision"
    for code, player in (("6f1c2d3", 1), ("6f1c2d3x", 1), (ASK[:8], 3)):
        H.run(w.rig.ns["noshow_decide"](ctx, code, player))
    assert len(w.posted()) == 1, "a wrong code or number reached the server"


def test_the_organizers_command_says_what_it_is_for():
    """The match can have stood at 1-1 as its ask opened: the words Discord shows beside the command fit that too."""
    with open(os.path.join(os.path.dirname(H.BOT_PATH), "discord_bot.py"), encoding="utf-8") as fh:
        (fn,) = [f for f in ast.parse(fh.read()).body if getattr(f, "name", "") == "noshow_decide"]
    said = [k.value.value for d in fn.decorator_list if isinstance(d, ast.Call) for k in d.keywords if k.arg == "description"]
    assert said == ["Organizers: choose who goes on after a tournament match that was not finished"]
    assert len(said[0]) <= 100                          # Discord's own limit


# -- the staff's command for a stuck match ---------------------------------------------

def _advance(w, code=ASK[:8]):
    ctx = w.rig.ctx(55)
    H.run(w.rig.ns["tournament_advance"](ctx, code))
    return w.rig.sent[-1]


def test_the_staff_command_passes_on_who_asked_and_which_match():
    w = World(answer=lambda c: {"result": "moved_on", "label": "Winners R1"})
    said = _advance(w, " " + ASK[:8].upper() + " ")
    assert w.posted() == [("advance", {"actor_discord_id": "55"})]
    assert w.rig.calls[0].path == f"/internal/tournaments/stuck/{ASK[:8]}/advance"
    assert said.ephemeral and "Winners R1: the match has moved on" in said.content
    for code in ("6f1c2d3", "6f1c2d3x", ASK + "0"):
        assert "8 characters" in _advance(w, code).content
    assert len(w.posted()) == 1, "a wrong code reached the server"
    _advance(w, ASK)                                     # the whole id, for a code that two matches share
    assert w.rig.calls[-1].path == f"/internal/tournaments/stuck/{ASK}/advance"


@pytest.mark.parametrize("result,words", [
    ("already", "had moved on before"), ("series_void", "its series is void"), ("no_result", "no result yet"),
    ("no_signup", "no seat in this tournament"), ("not_moved", "did not move on"), ("failed", "failed again"),
    ("no_match", "No tournament match has this code"), ("refused_not_staff", "Only staff can do this"),
    ("a_new_word", "does not know")])
def test_each_outcome_of_the_staff_command_has_its_words(result, words):
    said = _advance(World(answer=lambda c: {"result": result, "label": "Losers R2"})).content
    assert words in said and "✅" not in said


def test_the_staff_command_says_a_refusal_and_a_silent_server():
    two = World(answer=lambda c: H.Reply(409, json={"detail": "More than one match has this code: use its whole id"}))
    assert "More than one match" in _advance(two).content

    def dead(call):
        raise RuntimeError("no route")
    assert "never moves a match twice" in _advance(World(answer=dead)).content


# -- the board, the result message, the two lists of statuses -------------------------

def test_the_board_says_who_is_waited_for():
    lines = World().rig.ns["_bracket_progress_lines"]
    m = {"bracket_side": "W", "round": 1, "slot_idx": 0, "p1_name": "alpha", "p2_name": "beta"}
    for state, words in (("organizer", "waiting for an organizer"),
                         ("asking", "not finished, the players are asked who goes on")):
        assert lines({"kind": "async", "matches": [dict(m, status="noshow_ask", noshow_state=state)]}) == [
            f"`WB R1` alpha vs beta — ⚖️ {words}"]
    assert lines({"kind": "async", "matches": [dict(m, status="pending")]}) == [
        "`WB R1` alpha vs beta — upcoming"]


@pytest.mark.parametrize("kind,due,words", [("async", UNTIL, f"open, due <t:{UNTIL}:R>"), ("async", None, "open"),
                                            ("sync", None, "ready")])
@pytest.mark.parametrize("score", [(0, 0), (1, 1)])
def test_the_boards_words_for_a_ready_match_hold_also_when_a_game_was_played(kind, due, words, score):
    """A match stays 'ready' while its series is played: at 1-1 it is neither still to be played nor waiting to start."""
    m = {"bracket_side": "W", "round": 1, "slot_idx": 0, "p1_name": "alpha", "p2_name": "beta", "status": "ready",
         "p1_score": score[0], "p2_score": score[1], "deadline_at": due}
    assert World().rig.ns["_bracket_progress_lines"]({"kind": kind, "matches": [m]}) == [
        f"`WB R1` alpha vs beta — ⏳ {words}"]


@pytest.mark.parametrize("ntype", ["match_won_next_ready", "match_won_waiting", "match_lost_lb", "match_lost_out",
                                   "tournament_won"])
@pytest.mark.parametrize("cause,words", [("noshow_agreed", "both named the same player"),
                                         ("noshow_organizer", "an organizer chose"),
                                         ("noshow_effort", "the server's rule decided"),
                                         ("noshow_lead", "led the series"),
                                         ("noshow_ban", "no longer in the tournament"),
                                         ("nostart_agreed", "both named the same player"),
                                         ("nostart_organizer", "an organizer chose"),
                                         ("nostart_effort", "the server's rule decided"),
                                         ("nostart_lead", "led the series"),
                                         ("nostart_ban", "can no longer play it")])
def test_the_result_message_says_how_it_was_decided(ntype, cause, words):
    fn = World().rig.ns["_tmatch_notice_message"]

    def text(payload):
        content, embed = fn(ntype, {"kind": "async"}, dict(payload, opponent_name="beta", match_label="Winners R1"))
        return f"{content}\n{embed.title}\n{embed.description}"
    said = text({"resolution": "forfeit", "cause": cause})
    this_match_only = cause.startswith("nostart_") and ntype.startswith("match_lost")
    banned = "Your account was banned before that match was decided, so your opponent goes on."
    if this_match_only and cause == "nostart_ban":               # who lost by it hears why; the other one does not
        words = banned
    assert words in said and "opponent forfeited" not in said and (banned in said) == (words == banned)
    assert ("does not count as a missed tournament" in said) == this_match_only
    # it can have stood at 1-1; the last keys are no effort; a lone answer for the opponent is a choice in time
    for wrong in ("not played", "did more", "nobody chose"):
        assert wrong not in said
    if cause in ("nostart_agreed", "nostart_organizer", "nostart_effort"):
        assert "You were both there" in said
        # the next match's deadline may be named (_tmatch_next_steps), this one's not
        this_match = said.lower().replace("get the deadline here the moment it goes live", "")
        for absent in ("no-show", "no show", "deadline", "not played", "did more"):
            assert absent not in this_match
    assert words not in text({"resolution": "forfeit"})          # control: a plain forfeit reads as before


def test_the_ready_message_calls_the_kind_by_its_name():
    content, _ = World().rig.ns["_tmatch_notice_message"]("match_ready", {"kind": "async"}, {"opponent_name": "beta"})
    assert "Your Async tournament match vs **beta** is live!" in content


@pytest.mark.parametrize("why,words", [("ban", "Your account was banned"), ("absent", "your game was not open"),
                                       ("removed", None), (None, None)])
def test_who_was_put_out_reads_that_and_not_a_congratulation(why, words):
    """Each word the server can write (tournaments._enqueue_completion_notices_inner._out). None: a row of
    before, and a player who was beaten out."""
    fn = World().rig.ns["_tmatch_notice_message"]
    payload = {"resolution": "forfeit", "match_label": "Winners R1", "eliminated": True}
    content, embed = fn("match_lost_out", {"kind": "async"}, dict(payload, **({"out": why} if why else {})))
    said = f"{content}\n{embed.title}\n{embed.description}"
    assert ("congrats on the run" in said) == (why is None)
    assert ("out of the tournament" in said.lower()) == (why is not None) and "NOT out" not in said
    assert words is None or words in said
    assert ("does not count as a missed tournament" in said) == (why == "ban")
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api", "tournaments.py")
    with open(path, encoding="utf-8") as fh:
        assert 'return "removed" if r["deleted_at"] else "ban" if r["disqualified_at"] else "absent"' in fh.read()


def test_the_loop_is_started_and_the_opponent_lookup_knows_the_status():
    with open(os.path.join(os.path.dirname(H.BOT_PATH), "discord_bot.py"), encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    fns = {f.name: f for f in ast.walk(tree) if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))}
    started = {n.func.value.id for n in ast.walk(fns["on_ready"]) if isinstance(n, ast.Call)
               and isinstance(n.func, ast.Attribute) and n.func.attr == "start"
               and isinstance(n.func.value, ast.Name)}
    assert {"poll_tournament_notices", "poll_noshow_asks"} <= started
    words = {c.value for c in ast.walk(fns["_find_active_opponent_discord_id"]) if isinstance(c, ast.Constant)}
    assert {"ready", "noshow_ask"} <= words

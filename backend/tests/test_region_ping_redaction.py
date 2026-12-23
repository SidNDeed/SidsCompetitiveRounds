"""PING-ONE-HOUR: a client log, received, stored and served, holds no ping map.

The mod logs each region sweep as
    [REGION-PINGS] n=<targets> ok=<k> ms=<elapsed> aborted=<b> map={us:42,...}
and log_redaction replaces what stands between the braces with the number of
regions it held. The unit cases pin the rule; the test_pg_ cases send a log and
free text through POST /api/v1/bug-reports and read them back, and read a row
stored before the rule, through the api's own handlers over PostgreSQL (the
harness and the DSN variable of test_ticket_redaction).
"""

import gzip
import inspect
import os
import random
import re
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import auto_logs  # noqa: E402
import log_redaction  # noqa: E402
import main  # noqa: E402
import player_report_rules  # noqa: E402
import test_ticket_redaction as T  # noqa: E402

# The line as RegionPingSweep.Finish writes it behind BepInEx's own prefix.
PREFIX = "[Info   :Competitive Rounds] "
MAP = "us:637,eu:641,asia:643"
NUMBERS = ("637", "641", "643")


def line(content=MAP, n="15", ok="3", ms="1234", aborted="false", tail=" rev=2 yielded_ms=50"):
    return "%s[REGION-PINGS] n=%s ok=%s ms=%s aborted=%s map={%s}%s" % (PREFIX, n, ok, ms, aborted, content, tail)


SENT = "boot\n" + line() + "\nround 1 over\n"
STORED = "boot\n" + line("3 regions") + "\nround 1 over\n"


# The line a client writes between the head and the tail it keeps of a log over
# its limit (LogBundleCore.CapMarkerLine). Up to v1.41.0 the tail behind it
# begins at any character.
CAP = ("[LOG-CAP] omitted bytes 180000 to 912345 (732345 bytes) of a 1500000-byte file; "
       "kept the first 180000 and the last 587655 bytes (cap 768000)")
# What the sweep writes behind the brace of a map with a region in it.
TAILS = (" rev=2 yielded_ms=50", " rev=17", " deadline=true rev=2", " err=SocketException rev=2",
         " errs=us:timeout eu:no-address rev=2")


def capped(first_line):
    """A log cut by the client, `first_line` directly behind the mark. The line
    below it has the form of a rest too, and is not the first."""
    return "head of the log\n" + CAP + "\n" + first_line + "\nround 1 over\n9,sa:77} rev=3\n"


def rest_of(whole, k):
    """The rest of a sweep line from character k on, as sent and as stored."""
    opened, closed = whole.index("{") + 1, whole.index("}")
    if k <= opened:
        return whole[k:], whole[k:opened] + "3 regions" + whole[closed:]
    left = sum(whole.index(x) + len(x) > k for x in NUMBERS)     # a cut number counts
    return whole[k:], ("%d regions" % left if left else "") + whole[max(k, closed):]


def no_number(text):
    return [x for x in NUMBERS if x in text]


# ── the rule ──────────────────────────────────────────────────────────────


def test_a_map_becomes_its_number_of_regions_and_the_rest_of_the_line_stays():
    assert log_redaction.redact_credentials(SENT) == STORED
    one = line("eu:9", tail="")
    assert log_redaction.redact_credentials(one) == line("1 regions", tail="")
    full = ",".join("%s%s:%d" % (a, b, 1000 + i) for i, (a, b) in enumerate((x, y) for x in "abcd" for y in "uvwxyz"))
    assert log_redaction.redact_credentials(line(full, ok="24")) == line("24 regions", ok="24")
    late = line(tail=" deadline=true err=SocketException errs=us:timeout eu:no-address")
    assert log_redaction.redact_credentials(late) == late.replace(MAP, "3 regions")
    two = line() + "\r\n" + line("sa:77,jp:78", tail="") + "\r\n"
    assert log_redaction.redact_credentials(two) == line("3 regions") + "\r\n" + line("2 regions", tail="") + "\r\n"


def test_a_map_without_its_closing_brace_is_replaced_too():
    head = line().split(MAP)[0]
    for cut in (MAP, "us:637,eu:641,as", "us:637,", "us:6"):
        assert log_redaction.redact_credentials(head + cut) == head + "%d regions" % cut.count(":"), cut
        assert log_redaction.redact_credentials(head + cut + "\nnext") == head + "%d regions\nnext" % cut.count(":"), cut


def test_every_other_text_is_the_same_object():
    """The controls: other lines of the sweep, an empty map, the marker itself,
    a map shape behind another label, and the label behind other words."""
    for text_ in ("", "[Info   : Unity Log] round 3 over: p1=2 p2=1\n",
                  line("", ok="0", aborted="true"), line("3 regions"), line("us:", tail=""),
                  "[REGION-PINGS] sweep skipped: in a room", "[REGION-PINGS] sweep skipped map={us:42}",
                  "[REGION-CATALOG] map={us:42,eu:97}", "map={us:42,eu:97}", "[REGION-PINGS] map={us:42}",
                  "X-Region-Pings: us:42,eu:97", "[REGION-PINGS]\nn=1 ok=1 map={us:42}"):
        out, tickets = log_redaction.redact_credentials_counted(text_)
        assert out is text_ and tickets == 0, text_
    assert log_redaction.redact_credentials(None) is None


def test_the_rest_of_a_sweep_line_behind_the_cut_mark_holds_no_ping_wherever_it_was_cut():
    """Every place a client's cut can fall in one sweep line: inside the label,
    a word, "map={", a region's code, a number, in front of a comma or the
    brace, and behind the map, where nothing is left to replace."""
    for tail in TAILS:
        whole = line(tail=tail)
        closed = whole.index("}")
        for k in range(len(whole) + 1):
            sent, stored = rest_of(whole, k)
            for end in ("", "\r"):
                text_ = capped(sent + end)
                out, tickets = log_redaction.redact_credentials_counted(text_)
                assert (out, tickets) == (capped(stored + end), 0), (k, sent)
                assert (out is text_) == (k >= closed), (k, sent)
                again = log_redaction.redact_credentials(out)
                assert again is out, (k, sent)
    # by hand, three of them
    for sent, stored in (("s:637,eu:641,asia:643} rev=2", "3 regions} rev=2"), ("7,eu:641} rev=2", "2 regions} rev=2"),
                         ("ms=9 aborted=false map={us:637} rev=2", "ms=9 aborted=false map={1 regions} rev=2")):
        assert log_redaction.redact_credentials(capped(sent)) == capped(stored)


def test_a_first_line_that_is_no_rest_of_a_sweep_line_stays_as_it_is():
    """Behind the mark: braces, pairs and numbers of other lines, and the
    marker itself. And a rest that no complete mark stands directly before."""
    for first in ("", "{a:1,b:2}", '{"a:1,b:2"}', "a:1,b:2", "a:1,b:2}", "p={a:1,b:2} x=3", "stats {a:1,b:2} rev=2",
                  "cards map={a:1,b:2} rev=2", "map={a:1,b:2}", "map={a:1,b:2} done", "a:1,b:2} revision 4",
                  "a:1, b:2} rev=2", "a:1;b:2} rev=2", "ok=3 n=15 map={a:1,b:2} rev=2", "37", "37} and more",
                  "x} rev=2", "} rev=2", "{} rev=2", "3 regions} rev=2", "map={3 regions} rev=2",
                  "[Info   : Unity Log] round 3 over: p1=2 p2=1"):
        text_ = capped(first)
        assert log_redaction.redact_credentials(text_) is text_, first
    rest = "37,eu:641,asia:643} rev=2\n"
    for before in ("", "\n", "[LOG-CAP] loose\n", "[LOG-CAP] omitted 10 bytes\n", CAP + " \n", CAP + "\n\n", CAP + " ", CAP,
                   CAP + "\nround 1 over\n", CAP.replace("[LOG-CAP]", "[LOG-CUT]") + "\n"):
        text_ = before + rest
        assert log_redaction.redact_credentials(text_) is text_, before


def test_the_count_stays_a_count_of_tickets_and_a_second_pass_changes_nothing():
    hx = T.synthetic_hex("beside-a-map", 64)
    text_ = SENT + T.GAME_PREFIX + hx + "\n" + line()
    out, tickets = log_redaction.redact_credentials_counted(text_)
    assert tickets == 1
    assert out == STORED + T.GAME_PREFIX + T.expected_marker(hx) + "\n" + line("3 regions")
    again, none = log_redaction.redact_credentials_counted(out)
    assert again is out and none == 0
    only_map, zero = log_redaction.redact_credentials_counted(SENT)
    assert (only_map, zero) == (STORED, 0)


def test_file_bytes_and_the_ops_filter_carry_the_rule():
    raw = b"head \x80\n" + SENT.encode()
    assert log_redaction.redact_credentials_bytes(raw) == (b"head \x80\n" + STORED.encode(), 0)
    wide = b"\xff\xfe" + SENT.encode("utf-16-le")
    assert log_redaction.redact_credentials_bytes(wide) == (b"\xff\xfe" + STORED.encode("utf-16-le"), 0)
    same = STORED.encode()
    assert log_redaction.redact_credentials_bytes(same)[0] is same
    proc = subprocess.run([sys.executable, T.LOG_REDACTION_SRC], input=raw, capture_output=True, timeout=60)
    assert (proc.returncode, proc.stdout) == (0, b"head \x80\n" + STORED.encode()), proc.stderr


# ── a text that arrives in pieces ─────────────────────────────────────────


def test_settled_length_holds_back_an_unfinished_map_line():
    head, whole = "head line\n" + PREFIX, line()[len(PREFIX):]
    closed = whole.index("}")
    for k in range(1, closed + 1):
        assert log_redaction.settled_length(head + whole[:k]) == len(head), whole[:k]
    for k in range(closed + 1, len(whole) + 1):
        assert log_redaction.settled_length(head + whole[:k]) == len(head) + k, whole[:k]
    for done in (head + "[REGION-PINGS] sweep skipped: in a room", head + "[REGION-PINGS]\n", head + "[REGION-CATALOG]"):
        assert log_redaction.settled_length(done) == len(done), done
    # Both rules have an unfinished end: the earlier one is the answer.
    both = head + "[REGION-PINGS] n=1 ok=1 map={us:42\n" + "Session Ticket: ab"
    assert log_redaction.settled_length(both) == both.index("Session")


def test_the_rules_over_pieces_equal_the_rules_over_the_whole():
    """Random texts of map and ticket fragments, cut at random points: applied
    piece by piece with settled_length, as main._read_bug_log_sync does, the
    rules give exactly what they give over the whole text."""
    rng = random.Random(20261222)
    atoms = ["[REGION-PINGS]", "[REGION-PINGS] n=2 ok=2 ms=9 aborted=false map={", "[REGION-", "[", " n=2", " ok=1",
             " map={", "us:42", ",eu:97", ",", "}", " ", "\n", "S", "Session Ticket: ", "a" * 33, "3 regions",
             line(), "x"]
    maps = split = 0
    for _ in range(600):
        text_ = "".join(rng.choice(atoms) for _ in range(rng.randint(1, 12)))
        whole = log_redaction.redact_credentials(text_)
        maps += bool(re.search(r"map=\{\d+ regions", whole)) and whole != text_
        spans = [m.span() for m in re.finditer(r"\[REGION-PINGS\](?: [a-z]+=[a-z0-9]+)+ map=\{[a-z]+:\d[a-z0-9:,]*", text_)]
        for _ in range(6):
            k = min(len(text_) - 1, rng.randint(1, 4))
            cuts = rng.sample(range(1, len(text_)), k) if k > 0 else []
            assert T._stream(text_, cuts) == whole, (text_, cuts)
            split += any(a < c < b for c in cuts for a, b in spans)
    # A generator that made no map, or never cut one, would prove nothing.
    assert maps >= 60 and split >= 100, (maps, split)


def test_the_rest_behind_the_cut_mark_may_arrive_in_pieces():
    """For every place of the client's cut: the text in two pieces, split at
    every place, and one character at a time, gives what the whole gives."""
    whole = line()
    for k in range(whole.index("[") + 1, whole.index("}") + 2):
        sent, stored = rest_of(whole, k)
        text_, want = capped(sent), capped(stored)
        for cut in range(1, len(text_)):
            assert T._stream(text_, [cut]) == want, (k, cut)
        assert T._stream(text_, range(1, len(text_))) == want, k
    # What waits begins at the mark, until the line behind the mark has ended.
    head, waits = "head line\n", CAP + "\n37,eu:641} rev=2"
    for k in range(1, len(waits) + 1):
        assert log_redaction.settled_length(head + waits[:k]) == len(head), waits[:k]
    assert log_redaction.settled_length(head + waits + "\n") == len(head + waits) + 1
    # Nothing waits without bound: neither a line behind the mark nor a mark line.
    for endless in (head + CAP + "\n" + "us:42," * 1000, head + "[LOG-CAP] " + "x" * 1000):
        assert log_redaction.settled_length(endless) == len(endless)


def test_the_over_ceiling_read_holds_a_map_split_between_two_reads(tmp_path):
    ceiling = main._BUG_LOG_MAX_TEXT
    boundary = ceiling + 1 + (1 << 20)          # the first read, then one chunk
    own = line()
    keep = own.index("eu:641") + 4              # the read ends inside eu's number
    text_ = T.filler(boundary - keep - 1) + "\n" + own + "\n" + T.filler(5000)
    path = T._gz(tmp_path / "map.log.gz", text_)
    with gzip.open(path, "rt", encoding="utf-8", errors="replace") as f:
        first_two = f.read(ceiling + 1) + f.read(1 << 20)
    assert first_two.endswith("map={us:637,eu:6"), "the reads no longer split this map"
    out = main._read_bug_log_sync(path)
    assert no_number(out) == []
    assert out == T.BANNER + text_.replace(MAP, "3 regions")[-ceiling:]


def test_a_long_line_without_a_closing_brace_costs_a_scan():
    """The cost follows the length: four times the text takes well under the
    sixteen times a quadratic scan would, for a map that never closes, for the
    label over and over, for a header that never reaches a map, and for the cut
    mark over and over with a rest that never closes."""
    def cost(text_):
        best = None
        for _ in range(3):
            t0 = time.perf_counter()
            log_redaction.redact_credentials(text_)
            log_redaction.settled_length(text_)
            took = time.perf_counter() - t0
            best = took if best is None or took < best else best
        return best
    head = line().split(MAP)[0]
    for unit in ("us:42,", "[REGION-PINGS] n=1", " n=1 ok=1", "\n" + CAP + "\n37" + ",eu:641" * 41):
        small, large = head + unit * (250_000 // len(unit)), head + unit * (1_000_000 // len(unit))
        a, b = cost(small), cost(large)
        assert b < 2.0 and b < 10 * a + 0.05, (unit, a, b)
    # Nothing of such a line waits for the next piece without bound.
    endless = head + "us:42," * 200_000
    assert log_redaction.settled_length(endless) == len(endless)


# ── the receive paths ─────────────────────────────────────────────────────


def test_every_receive_path_takes_the_map_out():
    auto = auto_logs.AutoLogRequest(steam_id=T.REPORTER, log_text=SENT, room_name="[REGION-PINGS] n=1 ok=1 map={us:637}")
    assert auto.log_text == STORED
    assert auto.room_name == "[REGION-PINGS] n=1 ok=1 map={1 regions}"
    gz, _chars = player_report_rules.prepare_log(SENT)
    assert player_report_rules.unpack_log(gz) == STORED
    assert player_report_rules.clean_text(line(), 4000) == line("3 regions")
    body, counts, _ids = main._scrub_pass_one(SENT)
    assert body == STORED and counts["credential"] == 0
    # and the rest of a line behind the client's cut mark
    sent, stored = (capped(x) for x in rest_of(line(), line().index("641")))
    assert auto_logs.AutoLogRequest(steam_id=T.REPORTER, log_text=sent).log_text == stored
    assert player_report_rules.unpack_log(player_report_rules.prepare_log(sent)[0]) == stored
    assert no_number(main._scrub_pass_one(sent)[0]) == []


def test_the_admin_list_serves_a_report_filed_before_the_rule_without_a_ping():
    """The free text of a player report, stored as it was sent."""
    at = datetime(2026, 1, 1, tzinfo=timezone.utc)
    row = dict(id=uuid.UUID(int=21), created_at=at, status="open", reason="other", details="it lagged:\n" + line(),
               game_kind="2v2", game_id=uuid.UUID(int=11), game_ended_at=at, reporter_steam_id="S_ME",
               reporter_name="", reported_steam_id="S_ANN", reported_name="Ann", reporters_30d=None,
               log_stored=True, closed_at=None, closed_by_name=None, close_note="")
    assert player_report_rules.list_row(row, at)["details"] == "it lagged:\n" + line("3 regions")
    assert player_report_rules.list_row(dict(row, details=None), at)["details"] is None
    assert player_report_rules.list_row(dict(row, details="lag"), at)["details"] == "lag"
    # and the note a moderator closed it with
    for note, served in (("seen in the log: " + line(), "seen in the log: " + line("3 regions")), ("no fault", "no fault"), ("", "")):
        assert player_report_rules.list_row(dict(row, close_note=note), at)["close_note"] == served


def _sent_texts():
    return SENT, "my ping looks wrong:\n" + line(), "1. queue\n2. " + line("sa:637", tail="")


def _want_texts():
    return STORED, "my ping looks wrong:\n" + line("3 regions"), "1. queue\n2. " + line("1 regions", tail="")


async def _doors(env, rid):
    """What each door that serves a report answers for it."""
    detail = T.ok(await env.client.get(f"/api/v1/bug-reports/{rid}", params={
        "admin_steam_id": T.ADMIN, "hmac_signature": T.sig("bug_reports", rid)})).json()
    download = T.ok(await env.client.get(f"/api/v1/bug-reports/{rid}/log", params={
        "admin_steam_id": T.ADMIN, "hmac_signature": T.sig("bug_reports_log", rid)}))
    listed = T.ok(await env.client.get("/api/v1/bug-reports", params={
        "admin_steam_id": T.ADMIN, "hmac_signature": T.sig("bug_reports", "list")})).json()["reports"]
    env.mp.setenv("API_SECRET_KEY", T.INTERNAL_KEY)     # the feed requires the bot's key
    feed = T.ok(await env.client.get("/api/v1/bug-reports/recent", params={"unposted": "true"},
                                     headers={"X-Internal-Key": T.INTERNAL_KEY})).json()["reports"]
    return {"detail log": detail["log_text"], "detail description": detail["description"],
            "detail repro": detail["repro_steps"], "download": download.text,
            "list": next(r["description"] for r in listed if r["id"] == rid),
            "feed": next(r["description"] for r in feed if r["id"] == rid)}


def _assert_doors(got, log=STORED):
    _, description, repro = _want_texts()
    assert got == {"detail log": log, "detail description": description, "detail repro": repro,
                   "download": log, "list": description, "feed": description}


def test_pg_a_received_log_is_stored_and_served_without_a_ping(monkeypatch, tmp_path):
    async def body():
        async with T.Env(monkeypatch, tmp_path) as env:
            log, description, repro = _sent_texts()
            sent = T.ok(await env.client.post("/api/v1/bug-reports", json={
                "steam_id": T.REPORTER, "display_name": "fixture player", "mod_version": "1.41.0",
                "severity": "high", "category": "other", "description": description,
                "repro_steps": repro, "log_text": log})).json()
            assert sent["log_persisted"] is True, sent
            row = await env.row(sent["id"])
            return env.stored_bundle(row["log_filename"]), row, await _doors(env, sent["id"])

    bundle, row, served = T.run(body())
    log, description, repro = _want_texts()
    log = log.strip()       # the route stores a received log without the space at its two ends
    assert (bundle, row["description"], row["repro_steps"]) == (log, description, repro)
    _assert_doors(served, log)


def test_pg_a_row_stored_before_the_rule_is_served_without_a_ping(monkeypatch, tmp_path):
    """The stored file and columns keep what they were written with; what each
    door serves holds no map."""
    async def body():
        async with T.Env(monkeypatch, tmp_path) as env:
            rid, fname = await env.legacy_report(*_sent_texts())
            return env.stored_bundle(fname), await _doors(env, rid)

    bundle, served = T.run(body())
    assert bundle == SENT, "control: the row no longer holds what it was written with"
    _assert_doors(served)


def test_the_checks_above_fail_without_the_rule(monkeypatch):
    """Negative control: with the map rule replaced by the identity, the same
    texts keep their numbers."""
    monkeypatch.setattr(log_redaction, "redact_region_ping_maps", lambda t: t)
    assert log_redaction.redact_credentials(SENT) == SENT
    assert no_number(main._scrub_pass_one(SENT)[0]) == list(NUMBERS)


def test_the_map_pattern_has_an_upper_bound_on_every_repetition():
    """What the linear cost rests on, read from the pattern itself: no `*`, no
    `+` and no open `{n,}` outside a character class."""
    for rx in (log_redaction._MAP_RE, log_redaction._UNSETTLED_MAP_RE, log_redaction._CAP_RE,
               log_redaction._UNSETTLED_CAP_RE):
        bare = re.sub(r"\[[^\]]*\]", "C", rx.pattern.replace(r"\[", "").replace(r"\]", "").replace(r"\{", ""))
        assert "*" not in bare and "+" not in bare and not re.search(r"\{\d+,\}", bare), bare
    source = inspect.getsource(log_redaction.redact_region_ping_maps)
    assert "_MAP_RE.sub" in source and "_CAP_RE.sub" in source

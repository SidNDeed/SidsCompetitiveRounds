"""TICKET-REDACTION: the credential rule, its receive path, its read-back doors
and its /health marker, EXECUTED.

The rule (backend/api/log_redaction.py) replaces the value after
"Session Ticket:" -- 32 or more hex characters, either case -- with
"[redacted len=<n> sha256=<first 8 hex of SHA-256>]" and alters nothing else.
The unit cases pin that contract; the route cases run the api's own handlers,
mounted on a test app, against a real PostgreSQL:

  * POST /api/v1/bug-reports, the receive path: the stored bundle file and the
    two free-text columns carry the marker and never the value;
  * a row stored BEFORE the rule (raw file, raw columns -- the T3 choice is
    read-time redaction, so those stay raw on disk), read through each of the
    five doors that serve stored text: the detail pane, the log download, the
    admin list, the Discord feed and the reporter-DM event feed;
  * the four comment receive paths (admin comment, status change, internal
    comment, the reporter's reply the bot relays): the stored
    bug_report_events.comment carries the marker; and a comment stored before
    the rule, read through the two doors that serve it -- the bot's own feed,
    at the exact URL the bot polls, and the detail pane's timeline;
  * the rule BEFORE EVERY CUT (round 2, M2): a ticket planted across each
    clamp's boundary -- the log's 12,000,000-character tail, the description's
    and repro steps' 8000-character head, the reply's 2000-character head and
    the over-ceiling bundle read's window -- where a cut made first leaves the
    rule too little to recognise;
  * the automatic post-match upload (L6), a CONTRACT: its module is not on
    this tree, so its two cases skip here and run at merge; the same checker
    runs on this tree against a stand-in with the real route's write path;
  * /api/v1/health: `ticket_redaction` == 1 on both arms.

Every ticket value here is COMPOSED at run time from a SHA-256 of a fixture
label: no hex run of ticket length is written in this file, so a pin or a lane
folder carrying it is not itself a credential hit for the scanners.

Live PostgreSQL is REQUIRED for the test_pg_ cases, and a missing DSN FAILS,
naming the variable (the harness shape of test_ffa_quarantine_triage.py):
    TICKET_REDACTION_TEST_PG_DSN=postgresql+asyncpg://user@host:port/<lane database>
    TICKET_REDACTION_TEST_PG_OPTOUT=1   says out loud that this run skips them
Each case requests termination of its own role's other client backends on
that database (#940) and drops and recreates its own tables there, so the
harness REFUSES, before either, a database whose
name lacks this lane's scratch marker, that holds any relation or sequence --
in any schema, another session's temporary schema included (round 4) --
other than this harness's own fixtures, or whose fixture tables hold anything
but its synthetic rows (rounds 2 and 3, M3). Every table and sequence the
harness touches is named with its schema, public, and every connection that
sends a statement after those refusals is bound to that schema at connect
(round 3). Every terminate and every drop the harness sends on a raw
connection goes through one function, _send_destructive; the only other
destructive text in this file is the DROP block the seed engine sends, and a
test reads this file to check both (round 4).
"""

import ast
import asyncio
import gzip
import hashlib
import hmac
import inspect
import os
import random
import re
import secrets
import subprocess
import sys
import uuid

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import event, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

import database
import log_redaction
import main
import models
from ban_read_tables import with_ban_read_tables
import ticket_redaction_autolog_standin as standin

LOG_REDACTION_SRC = os.path.abspath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "api", "log_redaction.py"))

# ── fixtures: composed at run time ─────────────────────────────────────────

LABEL = "Session Ticket: "
GAME_PREFIX = "Steam Login success. " + LABEL


def synthetic_hex(seed: str, n: int = 256, upper: bool = True) -> str:
    """A synthetic ticket-shaped value: SHA-256 digests of a fixture label,
    concatenated and cut to n hex characters."""
    out, i = "", 0
    while len(out) < n:
        out += hashlib.sha256(f"ticket-redaction-fixture:{seed}:{i}".encode()).hexdigest()
        i += 1
    out = out[:n]
    return out.upper() if upper else out


def expected_marker(value: str) -> str:
    """The marker, computed HERE from the brief's format, not by the module."""
    digest8 = hashlib.sha256(value.encode("utf-8")).hexdigest()[:8]
    return "[redacted len=%d sha256=%s]" % (len(value), digest8)


def expect(sent: str, *values: str) -> str:
    """What the stored or served text must be: the input with each value
    replaced by its marker and every other character as sent."""
    for v in values:
        sent = sent.replace(v, expected_marker(v))
    return sent


def assert_redacted(sent: str, stored: str, *values: str):
    """The check every route case uses: no value survives, each marker is
    present, and nothing else moved."""
    for v in values:
        assert v not in stored, "a ticket value survived"
        assert expected_marker(v) in stored, "a marker is missing"
    assert stored == expect(sent, *values), "text other than the ticket value changed"


# ── the rule ──────────────────────────────────────────────────────────────


def test_a_ticket_at_the_end_of_a_line_becomes_its_marker():
    hx = synthetic_hex("line-end")
    text_ = "[Info   : Unity Log] boot\n" + GAME_PREFIX + hx + "\n[Info   : Unity Log] next"
    out = log_redaction.redact_credentials(text_)
    assert out == "[Info   : Unity Log] boot\n" + GAME_PREFIX + expected_marker(hx) + "\n[Info   : Unity Log] next"
    at_eof = GAME_PREFIX + hx
    assert log_redaction.redact_credentials(at_eof) == GAME_PREFIX + expected_marker(hx)
    crlf = "a\r\n" + GAME_PREFIX + hx + "\r\nb"
    assert log_redaction.redact_credentials(crlf) == "a\r\n" + GAME_PREFIX + expected_marker(hx) + "\r\nb"


def test_a_ticket_followed_by_text_keeps_the_text():
    hx = synthetic_hex("followed", 128)
    for tail in (" and more words", "\tcol2", "|next", ".", "g"):
        text_ = GAME_PREFIX + hx + tail
        assert log_redaction.redact_credentials(text_) == GAME_PREFIX + expected_marker(hx) + tail, tail


def test_two_tickets_in_one_text_get_two_markers():
    a, b = synthetic_hex("two-a", 200), synthetic_hex("two-b", 96)
    text_ = GAME_PREFIX + a + "\nmiddle line\n[Warning: x] " + LABEL + b + " end"
    out, n = log_redaction.redact_credentials_counted(text_)
    assert n == 2
    assert out == GAME_PREFIX + expected_marker(a) + "\nmiddle line\n[Warning: x] " + LABEL + expected_marker(b) + " end"
    one_line = LABEL + a + " " + LABEL + b
    assert log_redaction.redact_credentials(one_line) == LABEL + expected_marker(a) + " " + LABEL + expected_marker(b)


def test_lowercase_hex_is_a_ticket_and_is_digested_as_logged():
    upper = synthetic_hex("case", 64)
    lower = upper.lower()
    assert log_redaction.redact_credentials(LABEL + lower) == LABEL + expected_marker(lower)
    assert expected_marker(lower) != expected_marker(upper)
    mixed = upper[:32] + lower[32:]
    assert log_redaction.redact_credentials(LABEL + mixed) == LABEL + expected_marker(mixed)


def test_31_hex_characters_are_untouched():
    hx31 = synthetic_hex("short", 31)
    for text_ in (LABEL + hx31, GAME_PREFIX + hx31 + "\n", LABEL + hx31 + " tail"):
        out, n = log_redaction.redact_credentials_counted(text_)
        assert n == 0 and out is text_
    hx32 = synthetic_hex("short", 32)
    assert log_redaction.redact_credentials(LABEL + hx32) == LABEL + expected_marker(hx32)


def test_a_text_without_a_ticket_is_the_same_object_byte_for_byte():
    hash16 = hashlib.sha256(b"a plain hash").hexdigest()[:16]
    digest64 = hashlib.sha256(b"a digest with no label").hexdigest()
    texts = [
        "[Info   : Unity Log] round 3 over: p1=2 p2=1\n",
        "Session Ticket:\n",
        "Session Ticket: " + hash16 + "\n",
        "commit " + digest64 + "\n",
        "a\r\nb\r\n",
        "unicode text: café — 日本 \U0001F600\n",
        GAME_PREFIX + expected_marker(synthetic_hex("already")) + "\n",
        "Session Ticket - " + synthetic_hex("no-colon") + "\n",
        "",
    ]
    for t in texts:
        out, n = log_redaction.redact_credentials_counted(t)
        assert n == 0 and out is t, t[:40]
        assert log_redaction.count_credentials(t) == 0
    assert log_redaction.redact_credentials(None) is None


def test_the_marker_matches_the_known_answer_and_the_client_format():
    value = "0123456789ABCDEF" * 2              # 32 hex characters, composed
    assert log_redaction.ticket_marker(value) == "[redacted len=32 sha256=cd6c1f7d]"
    assert log_redaction.ticket_marker(value.lower()) == "[redacted len=32 sha256=3eb1bd43]"
    # The game's own line comes out exactly as the client's redaction writes it.
    hx = synthetic_hex("game-line", 468)
    assert (log_redaction.redact_credentials(GAME_PREFIX + hx)
            == "Steam Login success. Session Ticket: " + expected_marker(hx))


def test_the_whitespace_after_the_colon_is_kept():
    hx = synthetic_hex("ws", 48)
    for gap in ("", " ", "  ", "\t", " \t "):
        text_ = "Session Ticket:" + gap + hx
        assert log_redaction.redact_credentials(text_) == "Session Ticket:" + gap + expected_marker(hx), repr(gap)


def test_a_second_pass_is_a_no_op():
    text_ = GAME_PREFIX + synthetic_hex("idem-a") + "\n" + LABEL + synthetic_hex("idem-b", 40)
    once = log_redaction.redact_credentials(text_)
    twice, n = log_redaction.redact_credentials_counted(once)
    assert n == 0 and twice is once


def test_file_bytes_are_counted_in_utf8_and_in_utf16_at_either_alignment():
    hx = synthetic_hex("bytes", 96)
    line = "x\n" + GAME_PREFIX + hx + "\ny"
    assert log_redaction.count_credentials_bytes(line.encode("utf-8")) == 1
    assert log_redaction.count_credentials_bytes((line + "\n" + line).encode("utf-8")) == 2
    wide = line.encode("utf-16-le")
    assert log_redaction.count_credentials_bytes(b"\xff\xfe" + wide) == 1
    assert log_redaction.count_credentials_bytes(b"\x01" + wide) == 1          # odd offset
    assert log_redaction.count_credentials_bytes(b"\x01\x02" + wide) == 1      # even offset, no mark
    hash16 = hashlib.sha256(b"a plain hash").hexdigest()[:16]
    assert log_redaction.count_credentials_bytes(("Session Ticket: " + hash16).encode()) == 0
    assert log_redaction.count_credentials_bytes(b"") == 0


def test_file_bytes_are_rewritten_with_every_other_byte_kept():
    hx = synthetic_hex("rewrite", 64)
    raw = b"head \x80\x81 not utf-8\n" + (GAME_PREFIX + hx).encode() + b"\ntail\xff"
    out, n = log_redaction.redact_credentials_bytes(raw)
    assert n == 1
    assert out == b"head \x80\x81 not utf-8\n" + (GAME_PREFIX + expected_marker(hx)).encode() + b"\ntail\xff"
    wide_text = "a\r\n" + GAME_PREFIX + hx + "\r\nb"
    wide = b"\xff\xfe" + wide_text.encode("utf-16-le")
    out_w, n_w = log_redaction.redact_credentials_bytes(wide)
    assert n_w == 1
    assert out_w == b"\xff\xfe" + expect(wide_text, hx).encode("utf-16-le")
    clean = b"nothing here\n"
    same, zero = log_redaction.redact_credentials_bytes(clean)
    assert zero == 0 and same is clean


def test_the_module_filters_stdin_to_stdout_for_the_ops_verbs():
    hx = synthetic_hex("filter", 128)
    raw = ("line one\n" + GAME_PREFIX + hx + "\nline three\n").encode()
    proc = subprocess.run([sys.executable, LOG_REDACTION_SRC], input=raw,
                          capture_output=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == ("line one\n" + GAME_PREFIX + expected_marker(hx) + "\nline three\n").encode()
    assert b"credentials redacted: 1" in proc.stderr


def test_the_module_is_standard_library_only():
    # The ops filter runs it inside the api container and the local tools load
    # it by path; neither may depend on anything the api's requirements add.
    src = inspect.getsource(log_redaction)
    imports = sorted({ln.split()[1].split(".")[0] for ln in src.splitlines()
                      if ln.startswith(("import ", "from ")) and not ln.startswith("from __future__")})
    assert imports == ["codecs", "hashlib", "re", "sys"], imports


def test_the_bundle_scrub_redacts_credentials_first_and_counts_them():
    a, b = synthetic_hex("pass-a"), synthetic_hex("pass-b", 64)
    body = "boot\n" + GAME_PREFIX + a + "\nlater " + LABEL + b + "\n"
    out, counts, ids = main._scrub_pass_one(body)
    assert counts["credential"] == 2
    assert out == expect(body, a, b)
    empty_out, empty_counts, _ = main._scrub_pass_one("")
    assert empty_counts["credential"] == 0 and empty_out == ""
    assert main._BUG_LOG_SCRUB_VERSION == "3"


# ── the rule before every cut (round 2, M2): the pieces a reader holds ─────

FILLER_LINE = "[Info   : Unity Log] [CR] round over: p1=1 p2=0 frame ok\n"
BANNER = "[scrubber: bundle exceeded the read ceiling; OLDEST lines dropped, tail kept]\n"


def filler(n: int) -> str:
    """n characters of ordinary log lines: no ticket, no path, no id."""
    return (FILLER_LINE * (n // len(FILLER_LINE) + 1))[:n]


def _gz(path, text_) -> str:
    path.write_bytes(gzip.compress(text_.encode("utf-8"), compresslevel=1))
    return str(path)


def _stream(text_, cuts):
    """The rule applied the way a reader that gets `text_` in pieces applies
    it (main._read_bug_log_sync): each piece joins what was held back, the
    settled prefix is redacted, the unfinished end waits for the next piece."""
    out, pending = [], ""
    bounds = [0] + sorted(cuts) + [len(text_)]
    for i in range(len(bounds) - 1):
        pending += text_[bounds[i]:bounds[i + 1]]
        last = i == len(bounds) - 2
        settled = len(pending) if last else log_redaction.settled_length(pending)
        out.append(log_redaction.redact_credentials(pending[:settled]))
        pending = pending[settled:]
    return "".join(out)


def test_settled_length_holds_back_only_an_unfinished_end():
    hx = synthetic_hex("settle", 40)
    head = "head line\n"
    assert log_redaction.settled_length("") == 0
    assert log_redaction.settled_length(head) == len(head)
    for tail in ("S", "Sess", "Session Ticket", "Session Ticket:", "Session Ticket: \t",
                 LABEL + hx[:10], LABEL + hx):
        assert log_redaction.settled_length(head + tail) == len(head), repr(tail)
    for done in (head + LABEL + hx + "\nnext", head + LABEL + hx[:10] + "z", "ends with s",
                 head + "Session Ticket - " + hx):
        assert log_redaction.settled_length(done) == len(done), repr(done[-20:])


def test_the_rule_over_pieces_equals_the_rule_over_the_whole():
    """settled_length's promise, differentially: over texts dense in label
    fragments, spaces, tabs and hex runs either side of 32, cut into pieces at
    random points, the piecewise rule gives exactly the whole-text rule. A
    reader that redacted each piece as it came, holding nothing back, splits a
    ticket between two pieces and leaves part of it raw."""
    rng = random.Random(20260925)
    atoms = [LABEL, "Session Ticket:", "Session Tic", "S", "Sess", " ", "\t", "\n", ":", "x",
             "Ticket: ", "Session Ticket:  \t", synthetic_hex("prop-a", 31), synthetic_hex("prop-b", 32),
             synthetic_hex("prop-c", 40, upper=False), synthetic_hex("prop-d", 5)]
    checked = with_ticket = split = 0
    for _ in range(400):
        text_ = "".join(rng.choice(atoms) for _ in range(rng.randint(1, 14)))
        whole = log_redaction.redact_credentials(text_)
        with_ticket += whole != text_
        spans = [m.span() for m in re.finditer(log_redaction.TICKET_PATTERN, text_)]
        for _ in range(6):
            k = min(len(text_) - 1, rng.randint(1, 4))
            cuts = rng.sample(range(1, len(text_)), k) if k > 0 else []
            assert _stream(text_, cuts) == whole, (text_, cuts)
            checked += 1
            split += any(start < cut < end for cut in cuts for start, end in spans)
    # With this seed, 61 of the 400 texts carry a ticket and 280 of the 2400
    # checks cut through one -- the case the hold-back exists for, and the
    # checks a reader holding nothing back gets wrong. The floors are half of
    # each, so an edit that thins the generator out fails here.
    assert checked == 2400 and with_ticket >= 30 and split >= 140, (checked, with_ticket, split)


def test_the_over_ceiling_read_holds_a_ticket_split_between_two_reads(tmp_path):
    """A bundle over the read ceiling is read in pieces; a ticket whose value
    runs across the end of one piece is held back, not redacted in halves.
    Redacting each piece as it came would turn the first 40 characters into a
    marker and serve the other 216 raw, with no label left to find them by."""
    ceiling = main._BUG_LOG_MAX_TEXT
    boundary = ceiling + 1 + (1 << 20)          # the first read, then one chunk
    hx = synthetic_hex("carry", 256)
    text_ = filler(boundary - len(LABEL) - 40) + LABEL + hx + "\n" + filler(5000)
    path = _gz(tmp_path / "carry.log.gz", text_)
    # The geometry this case rests on, read the way the reader reads.
    with gzip.open(path, "rt", encoding="utf-8", errors="replace") as f:
        first_two = f.read(ceiling + 1) + f.read(1 << 20)
    assert first_two.endswith(LABEL + hx[:40]), "the reads no longer split this ticket"
    out = main._read_bug_log_sync(path)
    assert hx[40:] not in out and hx[:40] not in out
    assert out == BANNER + expect(text_, hx)[-ceiling:]


def test_the_over_ceiling_read_refuses_an_unfinished_run_longer_than_the_carry(tmp_path):
    """The hold-back is bounded: an unfinished run after the label longer than
    _BUG_LOG_CARRY_MAX -- no ticket any client writes -- refuses the read (the
    download answers 413, the detail pane a read error) instead of holding it
    without bound or cutting it where the rule no longer sees a label."""
    ceiling = main._BUG_LOG_MAX_TEXT
    boundary = ceiling + 1 + (1 << 20)
    run_ = synthetic_hex("carry-bound", main._BUG_LOG_CARRY_MAX + (1 << 20), upper=False)
    text_ = filler(boundary - len(LABEL) - 64) + LABEL + run_ + "\n"
    path = _gz(tmp_path / "bound.log.gz", text_)
    refused = None
    try:
        main._read_bug_log_sync(path)
    except ValueError as ex:
        refused = str(ex)
    assert refused is not None, "an unfinished run longer than the hold-back bound was served"
    assert "unfinished ticket-shaped run" in refused and run_[:32] not in refused


# ── live PostgreSQL gate ──────────────────────────────────────────────────

DSN = os.environ.get("TICKET_REDACTION_TEST_PG_DSN")


def _optout(raw) -> bool:
    """Only an affirmative word opts out; "0", "false" or an unknown value do
    not, so the live checks then FAIL and name the DSN (#438)."""
    return str(raw or "").strip().lower() in {"1", "true", "yes", "on"}


OPTOUT = _optout(os.environ.get("TICKET_REDACTION_TEST_PG_OPTOUT"))


def require_pg():
    if DSN:
        return DSN
    if OPTOUT:
        pytest.skip("TICKET_REDACTION_TEST_PG_OPTOUT is set -- live-PostgreSQL checks deliberately "
                    "not run in this invocation")
    pytest.fail(
        "TICKET_REDACTION_TEST_PG_DSN is not set, so the bug-report receive path, the five "
        "read-back doors and the /health marker were never executed. Set "
        "TICKET_REDACTION_TEST_PG_DSN=postgresql+asyncpg://... to run them, or "
        "TICKET_REDACTION_TEST_PG_OPTOUT=1 to say out loud that this run skips them.")


@pytest.mark.parametrize("raw,opts_out", [
    ("1", True), ("true", True), (" yes ", True), ("on", True),
    ("0", False), ("false", False), ("", False), (None, False), ("maybe", False),
])
def test_only_an_affirmative_opt_out_turns_the_live_checks_into_skips(raw, opts_out):
    assert _optout(raw) is opts_out


def test_the_live_checks_cannot_be_skipped_by_a_missing_dsn_alone():
    assert "pytest.fail(" in inspect.getsource(require_pg)
    mod = sys.modules[__name__]
    for name in dir(mod):
        fn = getattr(mod, name)
        if callable(fn) and name.startswith("test_pg_"):
            marks = {m.name for m in getattr(fn, "pytestmark", [])}
            assert "skipif" not in marks and "skip" not in marks, name
    saved_dsn, saved_opt = globals()["DSN"], globals()["OPTOUT"]
    globals()["DSN"], globals()["OPTOUT"] = None, False
    try:
        with pytest.raises(BaseException) as ex:
            require_pg()
        assert "Failed" in type(ex.value).__name__
        assert "TICKET_REDACTION_TEST_PG_DSN" in str(ex.value)
        globals()["OPTOUT"] = True
        with pytest.raises(BaseException) as sk:
            require_pg()
        assert "Skipped" in type(sk.value).__name__
    finally:
        globals()["DSN"], globals()["OPTOUT"] = saved_dsn, saved_opt


def run(coro):
    return asyncio.run(coro)


# ── the harness ───────────────────────────────────────────────────────────
# bug_reports is 083's DDL plus 086's bug_number sequence, 102's
# channel_posted_at, 336's kind and 373's descending automatic-number sequence
# (owned by bug_number, so the table's DROP removes it and the census admits
# it as a column-owned sequence) with its CHECK; bug_report_events is 085's plus 102's
# notified_at. players, the shop_items its cosmetic columns reference, and
# admin_users come from the ORM, because submit_bug_report selects every mapped
# Player column. gen_random_uuid()
# stands in for 083's uuid_generate_v4(), which needs an extension.
#
# ONE SCHEMA (round 3, R2 finding 1). Every table and sequence the harness
# touches is named with its schema, BOUND_SCHEMA: in the statements below,
# in the seed engine's (its schema_translate_map names it in what create_all
# and the ORM render), and in the refusals' reads. Every connection that
# sends a statement after the refusals is bound to it at connect
# (search_path = BOUND_SCHEMA): _clean_slate's, the seed engine's, and
# database.py's two engines through _redirect_for, because the routes' own
# SQL names no schema. Each case checks from its own record that it named no
# fixture table or sequence without the schema (_unbound_references). The
# drops are RESTRICT, in dependency order: each removes its table and what
# PostgreSQL made for it -- its indexes, a sequence one of its columns owns --
# and an object elsewhere that depends on it makes the drop fail instead of
# being dropped with it.

BOUND_SCHEMA = "public"

DROP = """
DROP TABLE IF EXISTS public.bug_report_events RESTRICT;
DROP TABLE IF EXISTS public.bug_reports RESTRICT;
DROP TABLE IF EXISTS public.player_bans RESTRICT;
DROP SEQUENCE IF EXISTS public.bug_reports_number_seq RESTRICT;
DROP TABLE IF EXISTS public.admin_users RESTRICT;
DROP TABLE IF EXISTS public.players RESTRICT;
DROP TABLE IF EXISTS public.shop_items RESTRICT;
DROP TABLE IF EXISTS public.steam_sessions RESTRICT
"""

BUG_DDL = """
CREATE SEQUENCE public.bug_reports_number_seq;
CREATE TABLE public.bug_reports (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    player_id         UUID REFERENCES public.players(id) ON DELETE SET NULL,
    steam_id          VARCHAR(32),
    display_name      VARCHAR(64),
    mod_version       VARCHAR(32),
    game_version      VARCHAR(32),
    severity          VARCHAR(16) NOT NULL DEFAULT 'medium',
    category          VARCHAR(16) NOT NULL DEFAULT 'other',
    description       TEXT NOT NULL,
    repro_steps       TEXT,
    log_filename      VARCHAR(96),
    log_bytes         INTEGER,
    status            VARCHAR(16) NOT NULL DEFAULT 'open',
    triage_notes      TEXT,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    bug_number        BIGINT NOT NULL DEFAULT nextval('public.bug_reports_number_seq') UNIQUE,
    channel_posted_at TIMESTAMPTZ,
    kind              VARCHAR(16) NOT NULL DEFAULT 'report' CHECK (kind IN ('report', 'auto'))
);
CREATE SEQUENCE public.bug_reports_auto_number_seq AS BIGINT
    INCREMENT BY -1 MINVALUE -9223372036854775807 MAXVALUE -1 START WITH -1 CACHE 1 NO CYCLE;
ALTER SEQUENCE public.bug_reports_auto_number_seq OWNED BY public.bug_reports.bug_number;
ALTER TABLE public.bug_reports ADD CONSTRAINT bug_reports_auto_number_negative
    CHECK (kind <> 'auto' OR bug_number < 0);
CREATE TABLE public.bug_report_events (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    bug_report_id   UUID NOT NULL REFERENCES public.bug_reports(id) ON DELETE CASCADE,
    actor_steam_id  VARCHAR(32),
    actor_name      VARCHAR(96) NOT NULL,
    event_type      VARCHAR(24) NOT NULL,
    old_status      VARCHAR(16),
    new_status      VARCHAR(16),
    comment         TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    notified_at     TIMESTAMPTZ
)
"""

ADMIN = "900000000000000900"       # synthetic 18-digit ids, outside every real account range
REPORTER = "900000000000000901"
ADMIN_SECRET = "ticket-redaction-admin-secret"
INTERNAL_KEY = "ticket-redaction-internal-key"
REPORTER_DISCORD = "900000000000000977"    # synthetic, the linked account the reply path checks
OUTSIDER = "900000000000000999"            # synthetic, and NOT a fixture id: a row keyed on it is "someone else's"

# (path, method) in registration order: the two feeds before {report_id}.
ROUTES = (
    ("/api/v1/bug-reports", "POST"),
    ("/api/v1/bug-reports", "GET"),
    ("/api/v1/bug-reports/events/recent", "GET"),
    ("/api/v1/bug-reports/recent", "GET"),
    ("/api/v1/bug-reports/{report_id}", "GET"),
    ("/api/v1/bug-reports/{report_id}/log", "GET"),
    ("/api/v1/bug-reports/{report_id}/comment", "POST"),
    ("/api/v1/bug-reports/{report_id}/status", "POST"),
    ("/api/v1/internal/bug-reports/{report_id}/comment", "POST"),
    ("/api/v1/internal/bug-reports/by-number/{bug_number}/user-comment", "POST"),
    ("/api/v1/health", "GET"),
)


# ── M3: the refusals, before anything destructive ─────────────────────────
#
# What a case does to its database, in order: request the end of this role's
# other client backends on it (_clean_slate, #753), then DROP the tables below
# and recreate them. Pointed at the wrong database, the first requests the
# end of someone's clients and the second deletes their data. So three
# refusals run first, on their own connection:
#
#   NAME    the database's name carries this lane's scratch marker -- the
#           scr_bug391 lane-database gate, generalised from one literal to
#           the lane's prefix, because this lane runs on more than one
#           database (scr_ticket_redaction; the whole-suite run's own);
#   CENSUS  every relation and sequence in every schema -- pg_toast and
#           every session's pg_temp_N and pg_toast_temp_N included (round 4,
#           R3 finding 2), all but what initdb made -- is one of this
#           harness's own fixtures, matched by name: in BOUND_SCHEMA a
#           harness table or sequence by its own name, an index or a
#           column-owned sequence by its table's, and in pg_toast a TOAST
#           table or its index by the table it stores for (_foreign_objects),
#           never by a count. A same-named table or sequence in a schema an
#           unbound search path reaches before public -- the object an
#           unqualified DROP would have removed (round 3, R2 finding 1) -- is
#           refused; so is another session's temporary table or sequence,
#           which ending that session would destroy (round 4), and a table
#           the harness never creates;
#   ROWS    every table the DROP names holds only this harness's own
#           synthetic fixtures (rows keyed on ADMIN or REPORTER, nothing in
#           shop_items). A database a real player's row lives in is refused
#           whatever its name.
#
# The refusal connection alone is not bound to BOUND_SCHEMA, on purpose: it
# reads the search path an unbound session of this database gets, and every
# table it reads is named with its schema.
#
# A refusal is a RuntimeError naming the database and what it would have
# lost, raised before the first terminate or DROP is SENT. Every statement a
# case sends on the way in is written down (Env.sent), and every case checks
# from its own record that all three refusals ran before its first terminate
# or DROP -- so the order is proved on every run, not only by the cases that
# point the harness at the wrong database.

SCRATCH_MARKER = "scr_ticket_redaction"
SCRATCH_DB_RE = re.compile(re.escape(SCRATCH_MARKER) + r"(?:_[a-z0-9_]+)?")
FIXTURE_IDS = (ADMIN, REPORTER)
# player_bans: the bug report and log upload routes read the reporter's ban
# (bans part 2a); the harness holds the table and no row in it.
HARNESS_TABLES = ("bug_report_events", "bug_reports", "player_bans", "admin_users", "players",
                  "shop_items", "steam_sessions")
# BUG_DDL's own sequence. shop_items' serial id makes a second one, which the
# census admits as the sequence a harness table's column owns.
FIXTURE_SEQUENCES = ("bug_reports_number_seq",)
# (table, the column a row's identity is, whether NULL is a fixture's): a
# fixture row is keyed on a FIXTURE_IDS value; shop_items gets no row at all.
POPULATION = (
    ("players", "steam_id", False),
    ("admin_users", "steam_id", False),
    ("bug_reports", "steam_id", False),
    ("bug_report_events", "actor_steam_id", True),    # the internal comment has no actor id
    ("steam_sessions", "steam_id", False),
    ("player_bans", "steam_id", False),
    ("shop_items", None, False),
)
NAME_GATE_SQL = "SELECT pg_catalog.current_database() /* ticket-redaction scratch-name gate */"
ROWS_GATE_TAG = "/* ticket-redaction population gate */"
CENSUS_TAG = "/* ticket-redaction census */"
# One row per relation -- table, index, sequence, view, TOAST table, any
# pg_class kind -- in every schema (round 4, R3 finding 2): pg_toast and every
# session's pg_temp_N and pg_toast_temp_N are read like public. The rows left
# out are the ones initdb made -- the system catalogs, information_schema's
# tables, their TOAST tables -- by PostgreSQL's own line between those and
# everything made after (access/transam.h): OIDs below FirstNormalObjectId,
# 16384, are assigned while initdb runs; the OID generator starts at it and
# wraps back to it. On this server a fresh database holds no relation at or
# above it, and every relation below it is in pg_catalog, information_schema
# or pg_toast (round 4 notes). `owner` is the table an index belongs to, the
# table whose column owns a sequence, or the table a TOAST table -- or that
# TOAST table's index -- stores for.
FIRST_NORMAL_OID = 16384
CENSUS_SQL = (
    "SELECT n.nspname::text AS schema, c.relname::text AS name, c.relkind::text AS kind,"
    " n.nspname = ANY (pg_catalog.current_schemas(false)) AS on_path,"
    " COALESCE(bn.nspname::text || '.' || b.relname::text,"
    " tn.nspname::text || '.' || t.relname::text,"
    " sn.nspname::text || '.' || s.relname::text) AS owner"
    " FROM pg_catalog.pg_class c"
    " JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace"
    " LEFT JOIN pg_catalog.pg_index x ON x.indexrelid = c.oid"
    " LEFT JOIN pg_catalog.pg_class t ON t.oid = x.indrelid"
    " LEFT JOIN pg_catalog.pg_namespace tn ON tn.oid = t.relnamespace"
    " LEFT JOIN pg_catalog.pg_class b"
    " ON b.reltoastrelid = CASE WHEN c.relkind = 't' THEN c.oid WHEN t.relkind = 't' THEN t.oid END"
    " LEFT JOIN pg_catalog.pg_namespace bn ON bn.oid = b.relnamespace"
    " LEFT JOIN pg_catalog.pg_depend d ON c.relkind = 'S' AND d.objid = c.oid AND d.deptype IN ('a', 'i')"
    " AND d.classid = 'pg_catalog.pg_class'::pg_catalog.regclass"
    " AND d.refclassid = 'pg_catalog.pg_class'::pg_catalog.regclass"
    " LEFT JOIN pg_catalog.pg_class s ON s.oid = d.refobjid"
    " LEFT JOIN pg_catalog.pg_namespace sn ON sn.oid = s.relnamespace"
    f" WHERE c.oid >= {FIRST_NORMAL_OID}"
    " ORDER BY 1, 2 " + CENSUS_TAG)
CENSUS_PATH_SQL = "SELECT pg_catalog.current_schemas(false)::text[] " + CENSUS_TAG
_KINDS = {"r": "table", "p": "partitioned table", "v": "view", "m": "materialized view",
          "f": "foreign table", "S": "sequence", "i": "index", "I": "partitioned index",
          "c": "composite type", "t": "TOAST table"}


def _foreign_objects(census):
    """The census rows that are NOT this harness's own: the name-set match,
    never a count. Admitted, in BOUND_SCHEMA: a table named in
    HARNESS_TABLES and a sequence named in FIXTURE_SEQUENCES; and what
    PostgreSQL makes for such a table and drops with it -- its indexes and a
    sequence one of its columns owns, in BOUND_SCHEMA, and its TOAST table
    and that TOAST table's index, in pg_toast (round 4) -- by the qualified
    name of the table it belongs to. Anything else, in any schema, is
    someone else's."""
    tables = {f"{BOUND_SCHEMA}.{t}" for t in HARNESS_TABLES}
    return [r for r in census
            if not ((r["schema"] == BOUND_SCHEMA
                     and ((r["kind"] == "r" and r["name"] in HARNESS_TABLES)
                          or (r["kind"] == "S" and r["name"] in FIXTURE_SEQUENCES)
                          or (r["kind"] in ("i", "S") and r["owner"] in tables)))
                    or (r["schema"] == "pg_toast" and r["kind"] in ("t", "i") and r["owner"] in tables))]


# A harness table or sequence named after one of these words, or inside
# nextval('...'), must carry BOUND_SCHEMA (_unbound_references).
_OBJECT_REF_RE = re.compile(
    r'\b(?:(?:TABLE|SEQUENCE)(?:\s+IF\s+(?:NOT\s+)?EXISTS)?|INTO|FROM|JOIN|UPDATE|TRUNCATE|REFERENCES|ON)'
    r'\s+((?:"?\w+"?\.)?"?\w+"?)', re.IGNORECASE)
_NEXTVAL_RE = re.compile(r"nextval\('([^']+)'", re.IGNORECASE)


def _unbound_references(sent):
    """(reference, statement) for every harness table or sequence that a
    statement names without BOUND_SCHEMA: the proof, from a case's own
    record, that the harness named each of its tables and sequences with the
    schema."""
    own = set(HARNESS_TABLES) | set(FIXTURE_SEQUENCES)
    found = []
    for s in sent:
        refs = [m.group(1) for m in _OBJECT_REF_RE.finditer(s)]
        refs += [m.group(1) for m in _NEXTVAL_RE.finditer(s)]
        for ref in refs:
            schema, _, obj = ref.replace('"', "").rpartition(".")
            if obj in own and schema != BOUND_SCHEMA:
                found.append((ref, " ".join(s.split())[:120]))
    return found


def _assert_bound(sent):
    bad = _unbound_references(sent)
    assert not bad, f"the harness named a fixture object without its schema {BOUND_SCHEMA!r}: {bad[:3]}"


def _destructive(sql: str) -> bool:
    s = " ".join(sql.split()).upper()
    return "PG_TERMINATE_BACKEND" in s or s.startswith("DROP ")


class _Recorded:
    """An asyncpg connection that writes each statement into `sent` BEFORE it
    sends it: the record the M3 checks read. A terminate or a drop
    (_destructive) it refuses, unsent and unrecorded: one reaches a raw
    connection only through _send_destructive (round 4)."""

    def __init__(self, conn, sent):
        self._conn, self._sent = conn, sent

    async def _send(self, method, sql, args):
        _refuse_outside_the_gate(sql)
        self._sent.append(sql)
        return await getattr(self._conn, method)(sql, *args)

    async def execute(self, sql, *args):
        return await self._send("execute", sql, args)

    async def fetchval(self, sql, *args):
        return await self._send("fetchval", sql, args)

    async def fetch(self, sql, *args):
        return await self._send("fetch", sql, args)

    async def close(self):
        await self._conn.close()


def _refuse_outside_the_gate(sql):
    if _destructive(sql):
        raise RuntimeError("a terminate or a drop reached a recorded connection outside _send_destructive, "
                           f"the one sender: {' '.join(sql.split())[:80]!r}")


async def _send_destructive(conn, sql, sent):
    """THE GATE (round 4, R3 finding 1): the one function in this file that
    sends a terminate or a drop on a raw connection. `sent` is required and
    must be the record `conn` writes into -- the list its caller keeps and
    reads back -- and the statement is written there before it is sent, as
    _Recorded writes every other one. It sends nothing _destructive() does
    not match. Its callers are the destructive paths _GATE_CALLERS names;
    _sender_census reads this file for any other sender."""
    if not _destructive(sql):
        raise RuntimeError(f"_send_destructive sends terminates and drops only: {' '.join(sql.split())[:80]!r}")
    if not isinstance(conn, _Recorded) or conn._sent is not sent:
        raise RuntimeError("_send_destructive sends only on a recorded connection, into the record it writes")
    sent.append(sql)
    return await conn._conn.execute(sql)


async def _connect(url, sent, database=None, **settings):
    import asyncpg
    conn = await asyncpg.connect(host=url.host, port=url.port, user=url.username,
                                 password=url.password or None, database=database or url.database,
                                 server_settings=settings or None)
    return _Recorded(conn, sent)


async def _refuse_unless_only_fixtures(conn, name, lost):
    """CENSUS (above): refuses unless every relation and sequence the census
    reads is one of this harness's own fixtures, and names each one that is
    not, with its schema, its kind and whether an unbound search path reaches
    it."""
    path = list(await conn.fetchval(CENSUS_PATH_SQL) or [])
    foreign = _foreign_objects(await conn.fetch(CENSUS_SQL))
    if foreign:
        shown = "; ".join(
            f"{r['schema']}.{r['name']} ({_KINDS.get(r['kind'], r['kind'])}"
            f"{', on the search path' if r['on_path'] else ''})" for r in foreign[:10])
        more = f"; and {len(foreign) - 10} more" if len(foreign) > 10 else ""
        raise RuntimeError(
            f"database {name!r} holds {len(foreign)} object(s) this harness never creates: "
            f"{shown}{more}. An unbound session's search path here is "
            f"{', '.join(path) or '(empty)'}. Refusing to end its sessions or drop {lost}.")


async def _refuse_unless_scratch(url, sent):
    """M3: the NAME, CENSUS and ROWS refusals (above), in that order, on
    their own connection, before _clean_slate and the DROP block. A table
    another session holds locked cannot stall them into skipping: a read that
    waits 5 s fails, and a read that fails is a refusal."""
    conn = await _connect(url, sent, lock_timeout="5s")
    try:
        name = await conn.fetchval(NAME_GATE_SQL)
        lost = ", ".join(f"{BOUND_SCHEMA}.{t}" for t in HARNESS_TABLES + FIXTURE_SEQUENCES)
        if not SCRATCH_DB_RE.fullmatch(name or ""):
            raise RuntimeError(
                f"TICKET_REDACTION_TEST_PG_DSN points at database {name!r}. Each case ends every "
                f"other session on its database and drops {lost}, so it runs only on a database "
                f"whose name carries the scratch marker {SCRATCH_MARKER!r}.")
        await _refuse_unless_only_fixtures(conn, name, lost)
        for table, column, null_ok in POPULATION:
            qualified = f"{BOUND_SCHEMA}.{table}"
            if not await conn.fetchval("SELECT pg_catalog.to_regclass($1) IS NOT NULL " + ROWS_GATE_TAG,
                                       qualified):
                continue
            if column is None:
                sql, args = f"SELECT count(*) FROM {qualified} " + ROWS_GATE_TAG, ()
            elif null_ok:
                sql = (f"SELECT count(*) FROM {qualified} WHERE {column} IS NOT NULL"
                       f" AND {column} <> ALL($1::text[]) " + ROWS_GATE_TAG)
                args = (list(FIXTURE_IDS),)
            else:
                sql = (f"SELECT count(*) FROM {qualified} WHERE {column} IS NULL"
                       f" OR {column} <> ALL($1::text[]) " + ROWS_GATE_TAG)
                args = (list(FIXTURE_IDS),)
            try:
                n = await conn.fetchval(sql, *args)
            except Exception as ex:
                raise RuntimeError(
                    f"database {name!r}: could not read {qualified} ({type(ex).__name__}), so this "
                    f"harness cannot show it holds only its own fixtures; refusing to drop it.") from ex
            if n:
                raise RuntimeError(
                    f"database {name!r} holds {n} row(s) in {qualified} that are not this harness's "
                    f"synthetic fixtures; refusing to end its sessions or drop {lost}.")
    finally:
        await conn.close()


def _assert_the_refusals_came_first(sent):
    first = next((i for i, s in enumerate(sent) if _destructive(s)), None)
    assert first is not None, "this case sent no terminate and no DROP, so its record proves no order"
    before = sent[:first]
    assert NAME_GATE_SQL in before, "the scratch-name refusal did not run before the first terminate or DROP"
    assert any(CENSUS_TAG in s for s in before), "the census did not run before the first terminate or DROP"
    assert any(ROWS_GATE_TAG in s for s in before), \
        "the population refusal did not run before the first terminate or DROP"


def sig(action: str, target: str) -> str:
    return hmac.new(ADMIN_SECRET.encode(), main._admin_canonical(ADMIN, action, target).encode(),
                    hashlib.sha256).hexdigest()


def _redirect_for(url):
    """database.py's engines, as the routes get them: pointed at the lane
    database, and bound to BOUND_SCHEMA at connect, because the routes' own
    SQL names no schema. The listener opens the connection itself, from a
    copy of the engine's connect parameters, and returns it: SQLAlchemy
    hands every do_connect listener the engine's own parameter dict, made
    once per engine, so an edit in place outlives the listener's removal,
    and every later module in the same process that connects through
    database.py's engines reaches this file's lane database (lesson 1240;
    discord_collection_harness._redirect_for has the same form). This
    listener writes nothing to that dict; the binding test checks it."""
    def redirect(dialect, conn_rec, cargs, cparams):
        params = dict(cparams, host=url.host, port=url.port, user=url.username, database=url.database)
        if url.password:
            params["password"] = url.password
        else:
            params.pop("password", None)
        params["server_settings"] = dict(params.get("server_settings") or {}, search_path=BOUND_SCHEMA)
        return dialect.connect(*cargs, **params)
    return redirect


class _ConnectProbeStop(Exception):
    """Raised by the probe below, so the probe opens no connection."""


def _engine_connect_params(eng):
    """What `eng` would connect with now (the probe of
    test_discord_collection_server.py, in the same form). A do_connect
    listener placed ahead of any other records the parameter dict SQLAlchemy
    hands it and stops the connect before a socket opens; the pool is first
    swapped for an empty one, without closing, so the connect cannot be
    served from a pooled connection. It runs on an event loop of its own and
    leaves the thread's current loop as it was, because it also runs when
    this module is imported (below), before any test body."""
    seen = []

    def probe(dialect, conn_rec, cargs, cparams):
        seen.append({k: (dict(v) if isinstance(v, dict) else v) for k, v in cparams.items()})
        raise _ConnectProbeStop()

    async def attempt():
        await eng.dispose(close=False)
        with pytest.raises(_ConnectProbeStop):
            async with eng.connect():
                pass

    event.listen(eng.sync_engine, "do_connect", probe, insert=True)
    loop = asyncio.new_event_loop()
    try:
        loop.run_until_complete(attempt())
    finally:
        event.remove(eng.sync_engine, "do_connect", probe)
        loop.close()
    assert len(seen) == 1, len(seen)
    return seen[0]


# The baseline of database.py's two engines, captured when this module is
# imported: pytest imports every module before it runs any test body, so no
# test in the process has run yet.
_APP_ENGINE_PARAMS_AT_IMPORT = [_engine_connect_params(e) for e in (database.engine, database.release_engine)]


def _moved_app_engine_params():
    """(engine index, key) of every connect parameter of database.py's two
    engines that differs now from this module's import-time baseline. Names
    only, never values."""
    after = [_engine_connect_params(e) for e in (database.engine, database.release_engine)]
    return [(i, k) for i, (b, a) in enumerate(zip(_APP_ENGINE_PARAMS_AT_IMPORT, after))
            for k in sorted(set(b) | set(a)) if b.get(k) != a.get(k)]


async def _clean_slate(url, sent):
    """#753: a case starts from a slate it TAKES -- termination is requested
    first for every other client backend of this role on the lane database
    (#940), so a lock a dead case left behind is released once that backend
    exits; a conflicting lock that persists through the 5 s DDL lock_timeout
    fails that DDL.
    The lane database is this file's alone, which is what
    _refuse_unless_scratch establishes before this runs (Env.__aenter__)."""
    conn = await _connect(url, sent, search_path=BOUND_SCHEMA)
    try:
        # #940: the sweep names only this role's own client backends. Run by a
        # role that is not a superuser (the seat role), an unfiltered sweep
        # raises InsufficientPrivilegeError while a superuser session or an
        # autovacuum worker is on the database; a superuser DSN sees no such
        # error. A skipped session fails the case only if it stays connected and
        # keeps a conflicting lock past the 5 s DDL lock_timeout.
        await _send_destructive(conn, "SELECT pg_catalog.pg_terminate_backend(pid) FROM pg_catalog.pg_stat_activity"
                                      " WHERE datname = pg_catalog.current_database()"
                                      " AND pid <> pg_catalog.pg_backend_pid()"
                                      " AND backend_type = 'client backend' AND usename = current_user",
                                      sent)
    finally:
        await conn.close()


def _app():
    app = FastAPI()
    for path, method in ROUTES:
        hits = [r for r in main.app.routes
                if getattr(r, "path", None) == path and method in (getattr(r, "methods", None) or ())]
        assert len(hits) == 1, (path, method, hits)
        app.add_api_route(path, hits[0].endpoint, methods=[method],
                          response_model=hits[0].response_model)
    return app


# The seed engine's binding: search_path at connect, and the schema named in
# every statement create_all and the ORM render (text() names its own).
_BOUND_CONNECT = {"server_settings": {"search_path": BOUND_SCHEMA}}
_BOUND_EXECUTION = {"schema_translate_map": {None: BOUND_SCHEMA}}


class Env:
    """database.py's own engines redirected to the lane database and bound to
    BOUND_SCHEMA, fresh tables there, the bundle directory in a pytest
    temporary directory."""

    def __init__(self, monkeypatch, log_dir):
        self.mp = monkeypatch
        self.log_dir = log_dir

    async def __aenter__(self):
        self.url = make_url(require_pg())
        self.sent = []     # every statement sent on the way in, in order (M3)
        # M3, before anything destructive: the scratch-name, census and
        # population refusals. Only then is the slate taken and are the
        # tables dropped.
        await _refuse_unless_scratch(self.url, self.sent)
        await _clean_slate(self.url, self.sent)
        self.seed = create_async_engine(require_pg(), pool_size=2, max_overflow=4,
                                        connect_args=_BOUND_CONNECT,
                                        execution_options=_BOUND_EXECUTION)
        event.listen(self.seed.sync_engine, "before_cursor_execute", self._record)
        try:
            async with self.seed.begin() as conn:
                await conn.execute(text("SET LOCAL lock_timeout = '5s'"))
                for stmt in [s for s in DROP.split(";") if s.strip()]:
                    await conn.execute(text(stmt))
                await conn.run_sync(models.Base.metadata.create_all,
                                    tables=with_ban_read_tables(
                                        [models.ShopItem.__table__, models.Player.__table__]))
                # models.Player.mail_discord_relay (the v1.41.0 beta's migration 330)
                # leaves its default to SQL (FetchedValue), which create_all does not
                # render: the column gets migration 330's DEFAULT here, as it has in
                # production.
                await conn.execute(text("ALTER TABLE public.players ALTER COLUMN mail_discord_relay SET DEFAULT true"))
                for stmt in [s for s in BUG_DDL.split(";") if s.strip()]:
                    await conn.execute(text(stmt))
                await conn.execute(text("INSERT INTO public.admin_users (steam_id, granted_at) VALUES (:s, now())"),
                                   {"s": ADMIN})
            # This case's own proof that the refusals came first, and that it
            # named every fixture object with the schema.
            _assert_the_refusals_came_first(self.sent)
            _assert_bound(self.sent)
        except BaseException:
            await self.seed.dispose()
            raise
        self.mp.setattr(main, "ADMIN_HMAC_SECRET", ADMIN_SECRET)
        self.mp.setattr(main, "MATCH_HMAC_SECRET", "")
        self.mp.setattr(main, "BUG_REPORT_LOG_DIR", str(self.log_dir))
        self._redirect = _redirect_for(self.url)
        for eng in (database.engine, database.release_engine):
            # These engines are module globals shared by the whole suite. An
            # earlier module can leave connections checked in that were made on
            # its own event loop, now closed (and perhaps to another database);
            # handed to a route here, such a connection fails and the route
            # answers 500. Drop the old pool untouched (close=False: its
            # connections belong to a loop that no longer runs), so every
            # connection this check uses is new and made through the redirect.
            await eng.dispose(close=False)
            event.listen(eng.sync_engine, "do_connect", self._redirect)
        self.app = _app()
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app, raise_app_exceptions=False),
                                        base_url="http://ticket-redaction.test")
        return self

    async def __aexit__(self, *exc):
        await self.client.aclose()
        for eng in (database.engine, database.release_engine):
            await eng.dispose()
            event.remove(eng.sync_engine, "do_connect", self._redirect)
        await self.seed.dispose()
        if exc[0] is None:
            _assert_bound(self.sent)     # the whole case's record, the seed engine's statements included
        return False

    def _record(self, conn, cursor, statement, parameters, context, executemany):
        self.sent.append(statement)

    async def ex(self, sql, params=None):
        async with self.seed.begin() as conn:
            await conn.execute(text(sql), params or {})

    async def event_comments(self, rid):
        """Every non-NULL bug_report_events.comment of a report, oldest first."""
        async with self.seed.connect() as conn:
            return [r[0] for r in (await conn.execute(text(
                "SELECT comment FROM public.bug_report_events WHERE bug_report_id = CAST(:i AS uuid)"
                " AND comment IS NOT NULL ORDER BY created_at, id"), {"i": str(rid)})).all()]

    async def legacy_event(self, rid, comment):
        """A comment row written the way a build before the rule wrote it: raw,
        unnotified. Returns the event id."""
        eid = str(uuid.uuid4())
        await self.ex(
            "INSERT INTO public.bug_report_events (id, bug_report_id, actor_steam_id, actor_name, event_type, comment)"
            " VALUES (CAST(:e AS uuid), CAST(:i AS uuid), :a, 'fixture admin', 'comment', :c)",
            {"e": eid, "i": str(rid), "a": ADMIN, "c": comment})
        return eid

    async def bug_number(self, rid):
        async with self.seed.connect() as conn:
            return (await conn.execute(text(
                "SELECT bug_number FROM public.bug_reports WHERE id = CAST(:i AS uuid)"), {"i": str(rid)})).scalar()

    async def linked_reporter(self):
        """The reporter's player row with REPORTER_DISCORD linked: the reply
        path's ownership check. Through the ORM, whose Python-side defaults
        fill the many NOT NULL columns a raw INSERT would have to name."""
        async with AsyncSession(self.seed) as s:
            s.add(models.Player(steam_id=REPORTER, display_name="fixture player",
                                discord_id=REPORTER_DISCORD))
            await s.commit()

    async def row(self, rid):
        async with self.seed.connect() as conn:
            return (await conn.execute(text(
                "SELECT description, repro_steps, log_filename FROM public.bug_reports WHERE id = CAST(:i AS uuid)"),
                {"i": str(rid)})).mappings().first()

    async def set_triage_notes(self, rid, notes):
        """A triage note written straight into a report's row: no route, bot
        path or migration in this tree writes the column, so a case that needs
        one stored writes it itself."""
        await self.ex("UPDATE public.bug_reports SET triage_notes = :v WHERE id = CAST(:i AS uuid)",
                      {"v": notes, "i": str(rid)})

    async def triage_notes(self, rid):
        """The stored triage_notes of a report, raw."""
        async with self.seed.connect() as conn:
            return (await conn.execute(text(
                "SELECT triage_notes FROM public.bug_reports WHERE id = CAST(:i AS uuid)"),
                {"i": str(rid)})).scalar()

    def stored_bundle(self, fname) -> str:
        return gzip.decompress((self.log_dir / fname).read_bytes()).decode("utf-8")

    async def legacy_report(self, log_text, description, repro_steps):
        """A row and a bundle written the way a build before the rule wrote
        them: raw file, raw columns, one unnotified event, not yet posted."""
        rid = uuid.uuid4()
        fname = f"{rid}.log.gz"
        blob = gzip.compress(log_text.encode("utf-8"), compresslevel=1)
        (self.log_dir / fname).write_bytes(blob)
        await self.ex(
            "INSERT INTO public.bug_reports (id, steam_id, display_name, severity, category, description,"
            " repro_steps, log_filename, log_bytes)"
            " VALUES (CAST(:i AS uuid), :s, 'fixture player', 'high', 'other', :d, :r, :f, :b)",
            {"i": str(rid), "s": REPORTER, "d": description, "r": repro_steps, "f": fname, "b": len(blob)})
        await self.ex(
            "INSERT INTO public.bug_report_events (bug_report_id, actor_steam_id, actor_name, event_type, comment)"
            " VALUES (CAST(:i AS uuid), :a, 'fixture admin', 'comment', 'looking into it')",
            {"i": str(rid), "a": ADMIN})
        return str(rid), fname


def ok(resp):
    assert resp.status_code == 200, (resp.status_code, resp.text[:2000])
    return resp


LOG_HEAD = ("[Message:   BepInEx] BepInEx 5.4.1901 - ROUNDS\n"
            "[Info   : Unity Log] Initializing Steam\n")
LOG_TAIL = ("[Info   : Unity Log] [CR] menu ready\n"
            "[Info   : Unity Log] [CR] round 1 over: p1=1 p2=0")


def legacy_texts():
    hx_log, hx_desc, hx_repro = synthetic_hex("legacy-log"), synthetic_hex("legacy-desc", 96), \
        synthetic_hex("legacy-repro", 64, upper=False)
    log_text = LOG_HEAD + GAME_PREFIX + hx_log + "\n" + LOG_TAIL
    description = "crashed after login, log line pasted below\n" + GAME_PREFIX + hx_desc
    repro = "1. launch\n2. " + LABEL + hx_repro + " then open the menu"
    return (hx_log, hx_desc, hx_repro), (log_text, description, repro)


# ── the receive path ──────────────────────────────────────────────────────


async def _submit(env):
    values, sent = legacy_texts()
    resp = ok(await env.client.post("/api/v1/bug-reports", json={
        "steam_id": REPORTER, "display_name": "fixture player", "mod_version": "1.40.3",
        "severity": "high", "category": "other",
        "description": sent[1], "repro_steps": sent[2], "log_text": sent[0]}))
    body = resp.json()
    assert body["status"] == "received" and body["log_persisted"] is True, body
    row = await env.row(body["id"])
    return values, sent, env.stored_bundle(row["log_filename"]), row


def test_pg_submit_stores_the_marker_and_never_the_value(monkeypatch, tmp_path):
    async def body():
        async with Env(monkeypatch, tmp_path) as env:
            return await _submit(env)

    (hx_log, hx_desc, hx_repro), (log_text, description, repro), bundle, row = run(body())
    assert_redacted(log_text, bundle, hx_log)
    assert_redacted(description, row["description"], hx_desc)
    assert_redacted(repro, row["repro_steps"], hx_repro)


def test_pg_submit_check_fails_when_the_rule_is_bypassed(monkeypatch, tmp_path):
    """Negative control for the receive path: with the rule replaced by the
    identity, the SAME check reports every field."""
    monkeypatch.setattr(log_redaction, "redact_credentials", lambda t: t)

    async def body():
        async with Env(monkeypatch, tmp_path) as env:
            return await _submit(env)

    (hx_log, hx_desc, hx_repro), (log_text, description, repro), bundle, row = run(body())
    for sent, stored, value in ((log_text, bundle, hx_log), (description, row["description"], hx_desc),
                                (repro, row["repro_steps"], hx_repro)):
        with pytest.raises(AssertionError):
            assert_redacted(sent, stored, value)
        assert value in stored


# ── the read-back doors, over a row stored before the rule ─────────────────


async def _legacy_env_read(env, reader):
    values, sent = legacy_texts()
    rid, fname = await env.legacy_report(*sent)
    served = await reader(env, rid)
    stored = (env.stored_bundle(fname), await env.row(rid))
    return values, sent, served, stored


def _assert_still_raw_on_disk(values, sent, stored):
    """T3 is read-time redaction: the stored bundle and columns keep the text
    they were written with; only what a door SERVES changes."""
    bundle, row = stored
    assert bundle == sent[0] and values[0] in bundle
    assert row["description"] == sent[1] and row["repro_steps"] == sent[2]


def test_pg_legacy_row_detail_pane_serves_the_marker(monkeypatch, tmp_path):
    async def reader(env, rid):
        return ok(await env.client.get(f"/api/v1/bug-reports/{rid}", params={
            "admin_steam_id": ADMIN, "hmac_signature": sig("bug_reports", rid)})).json()

    async def body():
        async with Env(monkeypatch, tmp_path) as env:
            return await _legacy_env_read(env, reader)

    (hx_log, hx_desc, hx_repro), (log_text, description, repro), served, stored = run(body())
    assert_redacted(log_text, served["log_text"], hx_log)
    assert_redacted(description, served["description"], hx_desc)
    assert_redacted(repro, served["repro_steps"], hx_repro)
    assert served["log_scrub_version"] == "3"
    _assert_still_raw_on_disk((hx_log, hx_desc, hx_repro), (log_text, description, repro), stored)


def test_pg_legacy_row_log_download_serves_the_marker(monkeypatch, tmp_path):
    async def reader(env, rid):
        resp = ok(await env.client.get(f"/api/v1/bug-reports/{rid}/log", params={
            "admin_steam_id": ADMIN, "hmac_signature": sig("bug_reports_log", rid)}))
        return resp.text, resp.headers.get("X-Scrub-Version")

    async def body():
        async with Env(monkeypatch, tmp_path) as env:
            return await _legacy_env_read(env, reader)

    values, sent, (served, version), stored = run(body())
    assert_redacted(sent[0], served, values[0])
    assert version == "3"
    _assert_still_raw_on_disk(values, sent, stored)


def test_pg_legacy_row_admin_list_serves_the_marker(monkeypatch, tmp_path):
    async def reader(env, rid):
        reports = ok(await env.client.get("/api/v1/bug-reports", params={
            "admin_steam_id": ADMIN, "hmac_signature": sig("bug_reports", "list")})).json()["reports"]
        return [r for r in reports if r["id"] == rid]

    async def body():
        async with Env(monkeypatch, tmp_path) as env:
            return await _legacy_env_read(env, reader)

    values, sent, served, stored = run(body())
    assert len(served) == 1, served
    assert_redacted(sent[1], served[0]["description"], values[1])
    _assert_still_raw_on_disk(values, sent, stored)


def test_pg_legacy_row_discord_feed_serves_the_marker(monkeypatch, tmp_path):
    async def reader(env, rid):
        monkeypatch.setenv("API_SECRET_KEY", INTERNAL_KEY)
        reports = ok(await env.client.get("/api/v1/bug-reports/recent", params={"unposted": "true"},
                                          headers={"X-Internal-Key": INTERNAL_KEY})).json()["reports"]
        return [r for r in reports if r["id"] == rid]

    async def body():
        async with Env(monkeypatch, tmp_path) as env:
            return await _legacy_env_read(env, reader)

    values, sent, served, stored = run(body())
    assert len(served) == 1, served
    assert_redacted(sent[1], served[0]["description"], values[1])
    _assert_still_raw_on_disk(values, sent, stored)


def test_pg_legacy_row_event_feed_redacts_before_the_140_character_cut(monkeypatch, tmp_path):
    async def reader(env, rid):
        monkeypatch.setenv("API_SECRET_KEY", INTERNAL_KEY)
        events = ok(await env.client.get("/api/v1/bug-reports/events/recent", params={"unnotified": "true"},
                                         headers={"X-Internal-Key": INTERNAL_KEY})).json()["events"]
        return [e for e in events if e["bug_report_id"] == rid]

    async def body():
        async with Env(monkeypatch, tmp_path) as env:
            values, sent = legacy_texts()
            # A second row whose ticket starts at character 116, so a cut at 140
            # made BEFORE the rule would leave 24 hex characters of it -- under
            # the rule's 32 -- in the snippet, unredacted.
            hx_cut = synthetic_hex("legacy-cut", 96)
            straddle = "x" * 100 + LABEL + hx_cut + " end"
            assert straddle.index(hx_cut) == 116
            rid_a, _ = await env.legacy_report(sent[0], sent[1], sent[2])
            rid_b, _ = await env.legacy_report(sent[0], straddle, None)
            return values, sent, (hx_cut, straddle), await reader(env, rid_a), await reader(env, rid_b)

    values, sent, (hx_cut, straddle), served_a, served_b = run(body())
    assert len(served_a) == 1 and len(served_b) == 1, (served_a, served_b)
    snippet_a, snippet_b = served_a[0]["description_snippet"], served_b[0]["description_snippet"]
    assert snippet_a == expect(sent[1], values[1])[:140]
    assert values[1][:24] not in snippet_a
    assert snippet_b == expect(straddle, hx_cut)[:140]
    assert hx_cut[:24] not in snippet_b


def test_pg_legacy_check_fails_when_the_rule_is_bypassed(monkeypatch, tmp_path):
    """Negative control for the read-back doors: with both entry points of the
    rule replaced by the identity, the SAME check reports the detail pane's
    three fields."""
    monkeypatch.setattr(log_redaction, "redact_credentials", lambda t: t)
    monkeypatch.setattr(log_redaction, "redact_credentials_counted", lambda t: (t, 0))

    async def reader(env, rid):
        return ok(await env.client.get(f"/api/v1/bug-reports/{rid}", params={
            "admin_steam_id": ADMIN, "hmac_signature": sig("bug_reports", rid)})).json()

    async def body():
        async with Env(monkeypatch, tmp_path) as env:
            return await _legacy_env_read(env, reader)

    (hx_log, hx_desc, hx_repro), (log_text, description, repro), served, _stored = run(body())
    for sent, got, value in ((log_text, served["log_text"], hx_log),
                             (description, served["description"], hx_desc),
                             (repro, served["repro_steps"], hx_repro)):
        with pytest.raises(AssertionError):
            assert_redacted(sent, got, value)
        assert value in got


# ── the /health marker (the train's build discriminator) ──────────────────


class _Unreachable:
    """A session whose first statement fails, as an unreachable database's does."""

    async def execute(self, *a, **k):
        raise OSError("database unreachable")


def test_pg_ticket_redaction_health_carries_the_marker_on_both_arms(monkeypatch, tmp_path):
    async def body():
        async with Env(monkeypatch, tmp_path) as env:
            api = [r for r in main.app.routes if getattr(r, "path", None) == "/api/v1/health"]
            assert len(api) == 1 and api[0].endpoint is main.health_check, api
            up = await env.client.get("/api/v1/health")
            env.app.dependency_overrides[main.get_db] = lambda: _Unreachable()
            down = await env.client.get("/api/v1/health")
            return up, down

    up, down = run(body())
    assert (up.status_code, down.status_code) == (200, 200), (up.text[:500], down.text[:500])
    up, down = up.json(), down.json()
    assert (up["status"], up["database"]) == ("ok", "connected"), up
    assert (down["status"], down["database"]) == ("degraded", "disconnected"), down
    assert up.get("ticket_redaction") == 1, up
    assert down.get("ticket_redaction") == 1, down


# ── M1: the comment receive paths, the comment store, its two read doors ───
#
# All four receive paths reach bug_report_events.comment through ONE write,
# main._record_bug_event, which applies the rule; the reporter's reply path
# also applies it before its own 2000-character cut (M2). Each case below
# reads the STORED row, which is what a read-time rule cannot fix.

LEGACY_EVENT_COMMENT = "looking into it"     # legacy_report's own event
COMMENT_HEAD = "tried it again, same crash; the log line:\n"


def _comment_with_ticket(seed, n=256):
    hx = synthetic_hex(seed, n)
    return hx, COMMENT_HEAD + GAME_PREFIX + hx + "\nthen the menu froze"


def _new_comments(stored):
    return [c for c in stored if c != LEGACY_EVENT_COMMENT]


def test_pg_admin_comment_stores_the_marker_and_never_the_value(monkeypatch, tmp_path):
    async def body():
        async with Env(monkeypatch, tmp_path) as env:
            rid, _ = await env.legacy_report(*legacy_texts()[1])
            hx, sent = _comment_with_ticket("admin-comment")
            ok(await env.client.post(f"/api/v1/bug-reports/{rid}/comment", json={
                "admin_steam_id": ADMIN, "hmac_signature": sig("bug_reports_comment", rid),
                "comment": sent}))
            return hx, sent, await env.event_comments(rid)

    hx, sent, stored = run(body())
    new = _new_comments(stored)
    assert len(new) == 1, stored
    assert_redacted(sent, new[0], hx)


def test_pg_status_change_comments_store_the_marker_and_never_the_value(monkeypatch, tmp_path):
    """Both of the status route's writes: the comment riding a status change,
    and a comment sent with the status unchanged (the comment arm)."""
    async def body():
        async with Env(monkeypatch, tmp_path) as env:
            rid, _ = await env.legacy_report(*legacy_texts()[1])
            (hx1, sent1), (hx2, sent2) = _comment_with_ticket("status-change"), \
                _comment_with_ticket("status-same", 96)
            for sent in (sent1, sent2):
                ok(await env.client.post(f"/api/v1/bug-reports/{rid}/status", json={
                    "admin_steam_id": ADMIN, "hmac_signature": sig("bug_reports_status", rid),
                    "new_status": "triaged", "comment": sent}))
            return (hx1, sent1, hx2, sent2), await env.event_comments(rid)

    (hx1, sent1, hx2, sent2), stored = run(body())
    new = _new_comments(stored)
    assert len(new) == 2, stored
    assert_redacted(sent1, new[0], hx1)
    assert_redacted(sent2, new[1], hx2)


def test_pg_internal_comment_stores_the_marker_and_never_the_value(monkeypatch, tmp_path):
    async def body():
        async with Env(monkeypatch, tmp_path) as env:
            monkeypatch.setenv("API_SECRET_KEY", INTERNAL_KEY)
            rid, _ = await env.legacy_report(*legacy_texts()[1])
            hx, sent = _comment_with_ticket("internal-comment", 128)
            ok(await env.client.post(f"/api/v1/internal/bug-reports/{rid}/comment",
                                     json={"actor_name": "fixture assistant", "comment": sent},
                                     headers={"X-Internal-Key": INTERNAL_KEY}))
            return hx, sent, await env.event_comments(rid)

    hx, sent, stored = run(body())
    new = _new_comments(stored)
    assert len(new) == 1, stored
    assert_redacted(sent, new[0], hx)


def test_pg_reporter_reply_redacts_before_the_2000_character_cut(monkeypatch, tmp_path):
    """The reply the bot relays from a reporter's Discord DM. Its value starts
    at character 1976, so a cut at 2000 made BEFORE the rule would keep 24 hex
    characters of it -- under the rule's 32 -- and the store would take them."""
    async def body():
        async with Env(monkeypatch, tmp_path) as env:
            monkeypatch.setenv("API_SECRET_KEY", INTERNAL_KEY)
            await env.linked_reporter()
            rid, _ = await env.legacy_report(*legacy_texts()[1])
            number = await env.bug_number(rid)
            hx, plain = _comment_with_ticket("reply", 64)
            hx_cut = synthetic_hex("reply-cut", 256)
            straddle = ("still happening after a relaunch. " * 60)[:1960] + LABEL + hx_cut + " end"
            assert straddle.index(hx_cut) == 1976
            for sent in (plain, straddle):
                ok(await env.client.post(
                    f"/api/v1/internal/bug-reports/by-number/{number}/user-comment",
                    json={"discord_id": REPORTER_DISCORD, "comment": sent},
                    headers={"X-Internal-Key": INTERNAL_KEY}))
            return (hx, plain, hx_cut, straddle), await env.event_comments(rid)

    (hx, plain, hx_cut, straddle), stored = run(body())
    new = _new_comments(stored)
    assert len(new) == 2, stored
    assert_redacted(plain, new[0], hx)
    assert hx_cut[:24] not in new[1], "the head of the ticket survived the cut"
    assert new[1] == expect(straddle, hx_cut)[:2000]


def test_pg_legacy_comment_is_served_redacted_on_the_bots_own_feed(monkeypatch, tmp_path):
    """THE BOT PATH. discord_bot.poll_bug_report_events polls exactly this URL
    and republishes `comment` verbatim into the reporter's DM and the bug
    thread mirror; a comment stored before the rule must leave this door
    redacted, which is what keeps the bot itself unchanged."""
    async def body():
        async with Env(monkeypatch, tmp_path) as env:
            rid, _ = await env.legacy_report(*legacy_texts()[1])
            hx, sent = _comment_with_ticket("legacy-feed-comment")
            eid = await env.legacy_event(rid, sent)
            monkeypatch.setenv("API_SECRET_KEY", INTERNAL_KEY)
            events = ok(await env.client.get(
                "/api/v1/bug-reports/events/recent?unnotified=true",
                headers={"X-Internal-Key": INTERNAL_KEY})).json()["events"]
            return hx, sent, [e for e in events if e["event_id"] == eid], await env.event_comments(rid)

    hx, sent, served, stored = run(body())
    assert len(served) == 1, served
    assert_redacted(sent, served[0]["comment"], hx)
    assert sent in stored, "the stored row changed: T3 is read-time redaction"


def test_pg_legacy_comment_is_served_redacted_in_the_detail_timeline(monkeypatch, tmp_path):
    async def body():
        async with Env(monkeypatch, tmp_path) as env:
            rid, _ = await env.legacy_report(*legacy_texts()[1])
            hx, sent = _comment_with_ticket("legacy-detail-comment", 200)
            eid = await env.legacy_event(rid, sent)
            detail = ok(await env.client.get(f"/api/v1/bug-reports/{rid}", params={
                "admin_steam_id": ADMIN, "hmac_signature": sig("bug_reports", rid)})).json()
            return hx, sent, [e for e in detail["events"] if e["id"] == eid], await env.event_comments(rid)

    hx, sent, served, stored = run(body())
    assert len(served) == 1, served
    assert_redacted(sent, served[0]["comment"], hx)
    assert sent in stored, "the stored row changed: T3 is read-time redaction"


# -- the detail pane's triage notes (round 3 addendum) -------------------------

TRIAGE_PLAIN = "seen twice on the same map; waiting on a second log before a fix"


def test_pg_stored_triage_notes_are_served_redacted_in_the_detail_pane(monkeypatch, tmp_path):
    """get_bug_report returns bug_reports.triage_notes, so it applies the rule
    there as it does to description and repro_steps. Nothing in this tree
    writes the column, so each note is written straight into the fixture
    database. Three reports: a note holding a ticket is served with its
    marker, a NULL note is served as None, and a note without a ticket is
    served as stored; every stored note still holds what was written (T3 is
    read-time redaction)."""
    async def body():
        async with Env(monkeypatch, tmp_path) as env:
            hx, with_ticket = _comment_with_ticket("triage-notes")
            notes = {"ticket": with_ticket, "null": None, "plain": TRIAGE_PLAIN}
            served, stored = {}, {}
            for case, note in notes.items():
                rid, _ = await env.legacy_report(*legacy_texts()[1])
                if note is not None:
                    await env.set_triage_notes(rid, note)
                served[case] = ok(await env.client.get(f"/api/v1/bug-reports/{rid}", params={
                    "admin_steam_id": ADMIN, "hmac_signature": sig("bug_reports", rid)})).json()
                stored[case] = await env.triage_notes(rid)
            return hx, notes, served, stored

    hx, notes, served, stored = run(body())
    assert_redacted(notes["ticket"], served["ticket"]["triage_notes"], hx)
    assert served["null"]["triage_notes"] is None
    assert served["plain"]["triage_notes"] == notes["plain"]
    assert stored == notes and hx in stored["ticket"], "a stored note changed: T3 is read-time redaction"


# ── M2: the rule before every cut, at each cut's own boundary ──────────────


def test_pg_submit_redacts_before_every_clamp(monkeypatch, tmp_path):
    """BugReportRequest's clamps. The log keeps its TAIL: its value ends 24
    characters past the 12,000,000-character cut, so a cut made first keeps
    those 24 and not the label. The description and the repro steps keep
    their HEAD: their values start at 7976, so a cut at 8000 made first keeps
    24 characters after the label -- under the rule's 32."""
    ceiling = 12_000_000
    hx_log, hx_desc = synthetic_hex("clamp-log"), synthetic_hex("clamp-desc")
    hx_repro = synthetic_hex("clamp-repro", upper=False)
    log_text = LOG_HEAD + LABEL + hx_log + filler(ceiling - 24)
    assert len(log_text) - ceiling == log_text.index(hx_log) + len(hx_log) - 24
    description = ("the menu froze right after login. " * 300)[:7960] + LABEL + hx_desc + " end"
    repro = ("1. launch 2. open the menu 3. wait " * 300)[:7960] + LABEL + hx_repro + " then quit"
    assert description.index(hx_desc) == repro.index(hx_repro) == 7976

    async def body():
        async with Env(monkeypatch, tmp_path) as env:
            resp = ok(await env.client.post("/api/v1/bug-reports", json={
                "steam_id": REPORTER, "display_name": "fixture player", "mod_version": "1.40.3",
                "severity": "high", "category": "other",
                "description": description, "repro_steps": repro, "log_text": log_text}))
            row = await env.row(resp.json()["id"])
            return env.stored_bundle(row["log_filename"]), row

    bundle, row = run(body())
    assert hx_log[-24:] not in bundle, "the tail of the log's ticket survived the cut"
    assert bundle == expect(log_text, hx_log)[-ceiling:].strip()
    assert hx_desc[:24] not in row["description"], "the head of the description's ticket survived the cut"
    assert row["description"] == expect(description, hx_desc)[:8000].strip()
    assert hx_repro[:24] not in row["repro_steps"], "the head of the repro steps' ticket survived the cut"
    assert row["repro_steps"] == expect(repro, hx_repro)[:8000].strip()


def test_pg_legacy_bundle_over_the_read_ceiling_is_redacted_before_the_window(monkeypatch, tmp_path):
    """A stored bundle over the read ceiling, served by both doors. Its value
    ends 24 characters past where the window's tail cut falls, so a window
    cut first keeps those 24 without their label and the scrub after it
    cannot see them."""
    ceiling = main._BUG_LOG_MAX_TEXT
    hx = synthetic_hex("window", 256)
    log_text = LOG_HEAD + LABEL + hx + filler(ceiling - 24)
    assert len(log_text) - ceiling == log_text.index(hx) + len(hx) - 24

    async def body():
        async with Env(monkeypatch, tmp_path) as env:
            rid, _ = await env.legacy_report(log_text, "window case", None)
            dl = ok(await env.client.get(f"/api/v1/bug-reports/{rid}/log", params={
                "admin_steam_id": ADMIN, "hmac_signature": sig("bug_reports_log", rid)}))
            detail = ok(await env.client.get(f"/api/v1/bug-reports/{rid}", params={
                "admin_steam_id": ADMIN, "hmac_signature": sig("bug_reports", rid)})).json()
            return dl.text, detail["log_text"]

    served_download, served_detail = run(body())
    want = BANNER + expect(log_text, hx)[-ceiling:]
    for door, served in (("download", served_download), ("detail", served_detail)):
        assert hx[-24:] not in served, f"the {door} door served the tail of the ticket"
        assert served == want, door


# ── M3: the harness refuses a wrong or populated database ─────────────────


# Each refusal case drives the harness against a probe database made for it
# (round 4, R3 finding 1). Its name is new (_probe_name); CREATE DATABASE runs
# once, and a name that is taken stops the case there -- a refusal, never a
# drop. After the case the probe is censused, and dropped through the gate
# only if this run created it and it holds nothing the harness or the case
# did not make (_drop_probe_database). Every statement every connection of
# the case sends is recorded, and the case judges that whole record, not
# Env's alone.

RESOLVE_SQL = ("SELECT n.nspname::text FROM pg_catalog.pg_class c"
               " JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace"
               " WHERE c.oid = pg_catalog.to_regclass($1)")
BACKEND_ALIVE_SQL = "SELECT count(*) FROM pg_catalog.pg_stat_activity WHERE pid = $1"

# The probe databases this run created and has not dropped: the only names
# _drop_probe_database acts on.
_PROBES_CREATED = set()


def _probe_name(prefix):
    """`prefix` and 16 random lowercase hexadecimal characters, so a name
    that carries the scratch marker still fullmatches SCRATCH_DB_RE. Never a
    process id: the OS reuses those, and clients on other hosts sharing the
    server can hold the same one."""
    return f"{prefix}_{secrets.token_hex(8)}"


async def _create_probe_database(lane, name, sent):
    """CREATE DATABASE `name`, once. A name that is already taken raises here
    (asyncpg's DuplicateDatabaseError, SQLSTATE 42P04) and the case fails:
    no retry under another name, and nothing is dropped."""
    admin = await _connect(lane, sent)
    try:
        await admin.execute(f'CREATE DATABASE "{name}"')
    finally:
        await admin.close()
    _PROBES_CREATED.add(name)


async def _drop_probe_database(lane, name, sent, planted=frozenset()):
    """A probe database's cleanup, the one place this file drops a database.
    Refused for a name this run did not create. Then a census of every
    relation and sequence in it (CENSUS_SQL, on a connection to it), and the
    drop only if each one is this harness's own (_foreign_objects) or one the
    case planted, by (schema, name); anything else is a refusal naming it,
    and the database is left in place."""
    if name not in _PROBES_CREATED:
        raise RuntimeError(f"{name!r} is not a probe database this run created; it is left alone")
    conn = await _connect(lane, sent, database=name)
    try:
        census = await conn.fetch(CENSUS_SQL)
    finally:
        await conn.close()
    stray = [r for r in _foreign_objects(census) if (r["schema"], r["name"]) not in planted]
    if stray:
        shown = "; ".join(f"{r['schema']}.{r['name']} ({_KINDS.get(r['kind'], r['kind'])})" for r in stray[:10])
        raise RuntimeError(f"probe database {name!r} holds {len(stray)} object(s) that neither this harness nor "
                           f"its case made: {shown}. It is left in place.")
    admin = await _connect(lane, sent)
    try:
        # #940: request termination only for this role's client backends.
        # PostgreSQL 16 FORCE prechecks every backend's signal rights and can
        # raise 42501 for a seat role that is not a superuser. The plain drop
        # signals autovacuum workers itself and waits for backends to leave;
        # a foreign client that stays connected can still cause 55006 after
        # that wait. The sweep does not confirm that its candidates exited.
        await _send_destructive(admin,
                                ("SELECT pg_catalog.pg_terminate_backend(pid) FROM pg_catalog.pg_stat_activity"
                                 " WHERE datname = '%s' AND pid <> pg_catalog.pg_backend_pid()"
                                 " AND backend_type = 'client backend' AND usename = current_user")
                                % name.replace("'", "''"), sent)
        await _send_destructive(admin, f'DROP DATABASE "{name}"', sent)
    finally:
        await admin.close()
    _PROBES_CREATED.discard(name)


async def _await_backend_exit(lane, sent, pid, tenths=100):
    """Waits until backend `pid` has left pg_stat_activity, at most `tenths`
    tenths of a second. PostgreSQL removes a backend's temporary objects on
    its way out (RemoveTempRelationsCallback, a before_shmem_exit callback)
    before it clears the backend's activity entry (an on_shmem_exit hook), so
    a census after this reads none of them; one still there would be refused
    by that census, not missed."""
    conn = await _connect(lane, sent)
    try:
        for _ in range(tenths):
            if not await conn.fetchval(BACKEND_ALIVE_SQL, pid):
                return
            await asyncio.sleep(0.1)
    finally:
        await conn.close()


async def _drive_env_against_async(monkeypatch, tmp_path, probe, setup_sql, count_sql, resolve=None,
                                   planted=frozenset()):
    """Point the harness at a probe database `probe`, created here, holding
    what `setup_sql` puts there, with one canary session open on it, and
    enter it exactly as every case does. Returns what __aenter__ raised (None
    if it entered); every statement sent from the probe's creation to the
    canary's exit, on every connection -- the probe's creator, the canary,
    the resolver and Env's own; whether the canary session survived; what
    `count_sql` reads afterwards; when `resolve` names an object, the schema
    a fresh, unbound session finds it in when it names it without one; and
    the cleanup's own record, the probe's census and then its drop
    (_drop_probe_database, with `planted`)."""
    lane = make_url(require_pg())
    record = []     # every connection of this call writes here (round 4, item 4)
    await _create_probe_database(lane, probe, record)
    try:
        canary = await _connect(lane, record, database=probe)
        try:
            canary_pid = await canary.fetchval("SELECT pg_catalog.pg_backend_pid()")
            await canary.execute(setup_sql)
            resolved = None
            if resolve:
                fresh = await _connect(lane, record, database=probe)
                try:
                    resolved = await fresh.fetchval(RESOLVE_SQL, resolve)
                finally:
                    await fresh.close()
            monkeypatch.setattr(sys.modules[__name__], "DSN",
                                lane.set(database=probe).render_as_string(hide_password=False))
            env = Env(monkeypatch, tmp_path)
            raised, entered = None, False
            try:
                await env.__aenter__()
                entered = True
            except Exception as ex:
                raised = ex
            if entered:
                await env.__aexit__(None, None, None)
            record.extend(getattr(env, "sent", []))     # Env's own record: its refusals, slate and seed engine
            try:
                alive, rows = True, await canary.fetchval(count_sql)
            except Exception:
                alive, rows = False, None
        finally:
            try:
                await canary.close()
            except Exception:
                pass
        await _await_backend_exit(lane, record, canary_pid)
    except BaseException:
        await _drop_probe_database(lane, probe, record, frozenset(planted))
        raise
    cut = len(record)
    await _drop_probe_database(lane, probe, record, frozenset(planted))
    return raised, record[:cut], alive, rows, resolved, record[cut:]


def _drive_env_against(monkeypatch, tmp_path, probe, setup_sql, count_sql, resolve=None, planted=frozenset()):
    return run(_drive_env_against_async(monkeypatch, tmp_path, probe, setup_sql, count_sql, resolve, planted))


def _assert_the_probe_cleanup(cleanup, probe):
    """The cleanup's own record: the probe's census ran, then a termination
    request and a plain drop were sent, in order, naming this probe."""
    census = next((i for i, s in enumerate(cleanup) if CENSUS_TAG in s), None)
    destructive = [i for i, s in enumerate(cleanup) if _destructive(s)]
    assert census is not None, f"the probe's cleanup ran no census: {cleanup}"
    assert len(destructive) == 2 and destructive[0] > census, \
        f"the probe's cleanup did not send exactly two destructive statements after its census: {cleanup}"
    sweep, drop = (cleanup[i] for i in destructive)
    escaped = probe.replace("'", "''")
    assert sweep.startswith("SELECT ") and f" WHERE datname = '{escaped}' AND " in sweep, \
        f"the probe's cleanup did not request termination on {probe!r} first: {cleanup}"
    assert drop.split(maxsplit=2) == ["DROP", "DATABASE", f'"{probe}"'], \
        f"the probe's cleanup did not send a plain drop of {probe!r} second: {cleanup}"


def test_pg_the_harness_refuses_a_database_without_the_scratch_marker(monkeypatch, tmp_path):
    """The NAME refusal alone: the database holds only a fixture row, which
    the ROWS refusal would accept, so the name is all that stands between its
    sessions and tables and the terminate and DROP."""
    probe = _probe_name("ticket_redaction_gate_probe")
    assert not SCRATCH_DB_RE.fullmatch(probe)
    raised, sent, alive, rows, _, cleanup = _drive_env_against(
        monkeypatch, tmp_path, probe,
        f"CREATE TABLE public.players (steam_id varchar(32)); INSERT INTO public.players VALUES ('{REPORTER}')",
        "SELECT count(*) FROM public.players")
    assert isinstance(raised, RuntimeError), f"the harness entered {probe!r}: {raised!r}"
    assert repr(probe) in str(raised) and SCRATCH_MARKER in str(raised), str(raised)
    assert NAME_GATE_SQL in sent, sent
    assert [s for s in sent if _destructive(s)] == [], "a terminate or DROP was sent before the refusal"
    assert alive and rows == 1, "the canary session or its table did not survive the refusal"
    _assert_the_probe_cleanup(cleanup, probe)


@pytest.mark.parametrize("setup_sql,table,gate", [
    (f"CREATE TABLE public.players (steam_id varchar(32)); INSERT INTO public.players VALUES ('{OUTSIDER}')",
     "players", ROWS_GATE_TAG),
    ("CREATE TABLE public.bug_report_events (actor_steam_id varchar(32));"
     f" INSERT INTO public.bug_report_events VALUES ('{OUTSIDER}')", "bug_report_events", ROWS_GATE_TAG),
    ("CREATE TABLE public.shop_items (id int); INSERT INTO public.shop_items VALUES (1)", "shop_items",
     ROWS_GATE_TAG),
    ("CREATE TABLE public.matches (id int); INSERT INTO public.matches VALUES (1)", "matches", CENSUS_TAG),
], ids=["players", "events", "shop_items", "foreign_table"])
def test_pg_the_harness_refuses_a_populated_scratch_database(monkeypatch, tmp_path, setup_sql, table, gate):
    """The ROWS refusal: a database named with the marker, holding a row keyed
    on someone other than this harness's fixtures, or a shop item; and the
    CENSUS refusal of a table the harness never creates."""
    probe = _probe_name(f"{SCRATCH_MARKER}_gate_populated")
    assert SCRATCH_DB_RE.fullmatch(probe)
    raised, sent, alive, rows, _, cleanup = _drive_env_against(
        monkeypatch, tmp_path, probe, setup_sql, f"SELECT count(*) FROM public.{table}",
        planted={("public", table)})
    assert isinstance(raised, RuntimeError), f"the harness entered a populated {probe!r}: {raised!r}"
    assert repr(probe) in str(raised) and table in str(raised), str(raised)
    assert NAME_GATE_SQL in sent and any(gate in s for s in sent), sent
    assert [s for s in sent if _destructive(s)] == [], "a terminate or DROP was sent before the refusal"
    assert alive and rows == 1, "the canary session or its row did not survive the refusal"
    _assert_the_probe_cleanup(cleanup, probe)


# ── round 3, R2 finding 1: the census and the one-schema binding ──────────

SHADOW_SCHEMA = "ticket_redaction_shadow"


def _lane_role(sent):
    """The role this file connects as, read on a connection that records
    into `sent`. The default search path is "$user", public: a schema named
    for this role comes first."""
    async def body():
        conn = await _connect(make_url(require_pg()), sent)
        try:
            return await conn.fetchval("SELECT current_user")
        finally:
            await conn.close()
    return run(body())


def _shadow_case(variant, role, probe):
    """(schema, object, setup SQL, the read that shows the object intact, what
    that read returns while it is): ONE object, named like a harness fixture,
    in a schema an unbound session's search path reaches before public. A
    table's one row is keyed on OUTSIDER, someone else's; the sequence stands
    at 4242; public holds nothing."""
    user = f'"{role}"'
    if variant == "user_schema_table":
        return (role, "players",
                f"CREATE SCHEMA {user} AUTHORIZATION {user};"
                f" CREATE TABLE {user}.players (steam_id varchar(32));"
                f" INSERT INTO {user}.players VALUES ('{OUTSIDER}')",
                f"SELECT count(*) FROM {user}.players", 1)
    if variant == "database_path_table":
        return (SHADOW_SCHEMA, "admin_users",
                f"CREATE SCHEMA {SHADOW_SCHEMA};"
                f" CREATE TABLE {SHADOW_SCHEMA}.admin_users (steam_id varchar(20));"
                f" INSERT INTO {SHADOW_SCHEMA}.admin_users VALUES ('{OUTSIDER}');"
                f' ALTER DATABASE "{probe}" SET search_path = {SHADOW_SCHEMA}, public',
                f"SELECT count(*) FROM {SHADOW_SCHEMA}.admin_users", 1)
    assert variant == "user_schema_sequence", variant
    return (role, "bug_reports_number_seq",
            f"CREATE SCHEMA {user} AUTHORIZATION {user};"
            f" CREATE SEQUENCE {user}.bug_reports_number_seq;"
            f" SELECT pg_catalog.setval('{user}.bug_reports_number_seq', 4242)",
            f"SELECT last_value FROM {user}.bug_reports_number_seq", 4242)


@pytest.mark.parametrize("variant", ["user_schema_table", "database_path_table", "user_schema_sequence"])
def test_pg_the_harness_refuses_a_same_named_object_ahead_of_public(monkeypatch, tmp_path, variant):
    """The CENSUS refusal: a database named with the marker whose public
    schema is EMPTY, so the NAME and ROWS refusals both pass it, but where an
    unbound session's search path reaches a same-named table or sequence
    first -- the object an unqualified DROP would have removed. That schema is
    the connecting role's own ("$user", first on the default path), or one
    the database's own search_path setting puts first. It is refused before
    the first terminate or DROP; the object and the canary session survive."""
    probe = _probe_name(f"{SCRATCH_MARKER}_gate_shadow")
    assert SCRATCH_DB_RE.fullmatch(probe)
    role_sent = []
    schema, obj, setup_sql, read_sql, intact = _shadow_case(variant, _lane_role(role_sent), probe)
    raised, sent, alive, rows, resolved, cleanup = _drive_env_against(
        monkeypatch, tmp_path, probe, setup_sql, read_sql, resolve=obj, planted={(schema, obj)})
    sent = role_sent + sent     # the role's read too: every connection this case opened
    assert resolved == schema, f"setup: an unbound session finds {obj} in {resolved!r}, not {schema!r}"
    destructive = [" ".join(s.split())[:70] for s in sent if _destructive(s)]
    assert not destructive, (f"the harness accepted {probe!r}: it sent {len(destructive)} terminate or DROP "
                             f"statement(s), the first {destructive[0]!r}, and raised {raised!r}")
    assert isinstance(raised, RuntimeError), f"the harness stopped without a refusal: {raised!r}"
    message = str(raised)
    assert repr(probe) in message and f"{schema}.{obj}" in message, message
    assert NAME_GATE_SQL in sent and any(CENSUS_TAG in s for s in sent), sent
    assert alive and rows == intact, \
        f"{schema}.{obj} or the canary session did not survive the refusal: alive={alive}, read {rows!r}"
    _assert_the_probe_cleanup(cleanup, probe)
    print(f"REFUSED [{variant}]: {message}")
    print(f"INTACT [{variant}]: {read_sql} -> {rows!r}, read through the canary session, still connected")


def test_pg_every_harness_connection_is_bound_to_one_schema(monkeypatch, tmp_path):
    """The BINDING: the seed engine, and both of database.py's engines as the
    routes get them, run with search_path = BOUND_SCHEMA; the harness's own
    DDL, create_all's included, names every table it creates with it; the
    case's record names no fixture object without it; and after the case,
    the connect parameters of database.py's two engines equal the ones this
    module captured at import, so the binding stayed inside the harness
    (lesson 1240). Only the names of changed keys are reported, never their
    values."""
    async def body():
        async with Env(monkeypatch, tmp_path) as env:
            paths = {}
            for label, eng in (("seed", env.seed), ("database.engine", database.engine),
                               ("database.release_engine", database.release_engine)):
                async with eng.connect() as conn:
                    paths[label] = (await conn.execute(text("SHOW search_path"))).scalar()
            return paths, list(env.sent)

    paths, sent = run(body())
    assert paths == dict.fromkeys(paths, BOUND_SCHEMA), f"a harness connection is not bound: {paths}"
    created = {m.group(1) for s in sent for m in re.finditer(r"CREATE TABLE (\S+) \(", s)}
    expected = {f"{BOUND_SCHEMA}.{t}" for t in HARNESS_TABLES if t != "steam_sessions"}
    assert expected <= created, f"the harness's DDL did not name {sorted(expected - created)}: {sorted(created)}"
    assert _unbound_references(sent) == [], _unbound_references(sent)
    moved = _moved_app_engine_params()
    assert not moved, f"connect parameters changed since this module was imported (engine index, key): {moved}"
    print(f"BOUND: {paths}; created {sorted(created)}")


def _census_row(schema, name, kind, owner=None):
    return {"schema": schema, "name": name, "kind": kind, "owner": owner, "on_path": True}


def test_the_census_admits_the_harnesss_own_objects_by_name_and_nothing_else():
    """_foreign_objects on rows shaped like CENSUS_SQL's. Every admitted row
    names an object the lane database holds after a run."""
    own = [_census_row("public", t, "r") for t in HARNESS_TABLES]
    own += [_census_row("public", "bug_reports_number_seq", "S"),
            _census_row("public", "shop_items_id_seq", "S", "public.shop_items"),
            _census_row("public", "players_pkey", "i", "public.players"),
            _census_row("public", "ix_players_steam_id", "i", "public.players"),
            _census_row("public", "bug_reports_bug_number_key", "i", "public.bug_reports"),
            _census_row("public", "shop_items_sku_key", "i", "public.shop_items"),
            _census_row("pg_toast", "pg_toast_16500", "t", "public.bug_reports"),        # round 4: TOAST
            _census_row("pg_toast", "pg_toast_16500_index", "i", "public.bug_reports"),
            _census_row("pg_toast", "pg_toast_16510", "t", "public.bug_report_events")]
    assert _foreign_objects(own) == []
    for row in (_census_row("postgres", "players", "r"),               # same name, another schema
                _census_row("shadow", "bug_reports_number_seq", "S"),  # same-named sequence, another schema
                _census_row("public", "players", "v"),                 # the right name, another kind
                _census_row("public", "players", "p"),
                _census_row("public", "matches", "r"),                 # a table the harness never creates
                _census_row("public", "matches_pkey", "i", "public.matches"),
                _census_row("public", "orders_id_seq", "S", "public.orders"),
                _census_row("public", "stray_seq", "S"),
                _census_row("shadow", "players_pkey", "i", "shadow.players"),
                _census_row("shadow", "shop_items_id_seq", "S", "public.shop_items"),
                _census_row("pg_toast", "pg_toast_16600", "t", "public.matches"),     # a foreign table's TOAST
                _census_row("pg_toast", "pg_toast_16700", "t", "shadow.players"),     # a same-named table's
                _census_row("pg_toast", "pg_toast_16800", "r", "public.players"),     # the right owner, a table
                _census_row("public", "pg_toast_16500", "t", "public.bug_reports"),   # a TOAST kind off pg_toast
                _census_row("pg_temp_3", "players", "r"),                             # another session's temporary
                _census_row("pg_temp_3", "bug_reports_number_seq", "S"),              # table and sequence
                _census_row("pg_toast_temp_3", "pg_toast_16900", "t", "pg_temp_3.players"),
                _census_row("information_schema", "players", "r")):                   # a table in a system schema
        assert _foreign_objects(own + [row]) == [row], row


def test_the_binding_check_finds_a_fixture_named_without_its_schema():
    bound = ["DROP TABLE IF EXISTS public.players RESTRICT",
             "DROP SEQUENCE IF EXISTS public.bug_reports_number_seq RESTRICT",
             "CREATE TABLE public.bug_reports (id uuid, player_id uuid REFERENCES public.players(id),"
             " bug_number bigint DEFAULT nextval('public.bug_reports_number_seq'))",
             "INSERT INTO public.admin_users (steam_id) VALUES ($1)",
             "SELECT count(*) FROM public.shop_items WHERE id IS NULL",
             "CREATE INDEX ix_players_steam_id ON public.players (steam_id)",
             CENSUS_SQL, NAME_GATE_SQL]
    assert _unbound_references(bound) == []
    for s in ("DROP TABLE IF EXISTS players RESTRICT",
              "DROP SEQUENCE IF EXISTS bug_reports_number_seq",
              "CREATE TABLE bug_reports (id uuid)",
              "CREATE TABLE public.x (p uuid REFERENCES players(id))",
              "CREATE TABLE public.y (n bigint DEFAULT nextval('bug_reports_number_seq'))",
              "INSERT INTO admin_users (steam_id) VALUES ($1)",
              "UPDATE bug_report_events SET comment = NULL",
              'SELECT count(*) FROM "postgres".players',
              "CREATE INDEX ix ON players (steam_id)"):
        assert _unbound_references([s]), s


# -- round 4, R3 finding 1: one sender of a terminate or a drop -------------
#
# A terminate or a drop the harness sends on a raw connection goes through
# _send_destructive, and a recorded connection refuses one sent any other way
# (_Recorded). The seed engine sends the DROP block's statements, as round 3
# left it. _sender_census reads this file and returns every place that could
# send one besides those two, with its line and why:
#   - the text of a terminate or a drop (_SENDER_WORDS, in any string but a
#     docstring) anywhere except in a call of the gate, the DROP block, the
#     pattern itself, or a function that holds such text only as data
#     (_DATA_ONLY). Every string, not only a send's argument: a statement
#     reaches a send through a variable too, as the DROP block itself does;
#   - a send, or a connection opened, inside a _DATA_ONLY function;
#   - a database driver imported or used outside _connect, so every raw
#     connection is a recorded one;
#   - a recorded connection's _conn or _sent reached outside _Recorded and
#     the gate;
#   - the DROP block used anywhere but Env.__aenter__'s one loop;
#   - the gate called from a function _GATE_CALLERS does not name, or
#     defined other than once at module level;
#   - a connection recording into no list its caller keeps;
#   - an engine made anywhere but the seed engine in Env.__aenter__.

_SENDER_WORDS = re.compile(
    r"pg_terminate_backend|\bDROP\s+(?:DATABASE|SCHEMA|TABLE|SEQUENCE|INDEX|VIEW|MATERIALIZED|OWNED|TYPE"
    r"|FUNCTION|EXTENSION|ROLE)\b|\(\s*FORCE\s*\)", re.IGNORECASE)
_SEND_METHODS = frozenset({"execute", "executemany", "fetch", "fetchval", "fetchrow", "exec_driver_sql"})
_GATE = "_send_destructive"
# Every caller of the gate, by name: the two destructive paths -- the slate a
# case takes (#753) and a probe database's cleanup -- and the gate's own unit
# test, which sends only to a stand-in connection (_FakeConnection).
_GATE_UNIT_TEST = "test_a_recorded_connection_sends_a_terminate_or_a_drop_only_through_the_gate"
_GATE_CALLERS = frozenset({"_clean_slate", "_drop_probe_database", _GATE_UNIT_TEST})
# The functions that hold a terminate's or a drop's text only as data: the
# classifier, the binding check's fixtures, the census's own probes.
_DATA_ONLY = frozenset({"_destructive", "test_the_binding_check_finds_a_fixture_named_without_its_schema",
                        "test_the_sender_census_finds_every_kind_of_second_sender"})
_DRIVERS = frozenset({"asyncpg", "psycopg", "psycopg2", "pg8000"})
_OPENERS = frozenset({"_connect", _GATE, "Env", "run", "create_async_engine", "create_engine",
                      "_drive_env_against", "_drive_env_against_async", "_create_probe_database",
                      "_drop_probe_database", "_clean_slate", "_refuse_unless_scratch", "_lane_role"})


def _sender_census(source):
    """(unexplained, accounted) for the module text `source`: every place
    that could send a terminate or a drop and is not accounted for, as
    (line, why), and every destructive path and text that is, as (what,
    where) -- so the census shows what it found, not only that it found
    nothing wrong (#732)."""
    tree = ast.parse(source)
    docs = {id(n.body[0].value) for n in ast.walk(tree)
            if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and n.body and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)
            and isinstance(n.body[0].value.value, str)}
    unexplained, accounted, drop_uses, gate_defs = [], [], [], []

    def visit(node, scope, as_data):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if node.name == _GATE and not isinstance(node, ast.ClassDef):
                gate_defs.append(scope)
            scope = scope + (node.name,)
        where = ".".join(scope) or "module level"
        data_only = any(s in _DATA_ONLY for s in scope)
        line = getattr(node, "lineno", 0)
        if isinstance(node, ast.Assign) and not scope and any(
                isinstance(t, ast.Name) and t.id in ("DROP", "_SENDER_WORDS") for t in node.targets):
            as_data = True
            accounted.append(("module text", node.targets[0].id))
        if (isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs
                and _SENDER_WORDS.search(node.value) and not (as_data or data_only or _GATE in scope)):
            unexplained.append((line, f"the text of a terminate or a drop, outside the gate, in {where}"))
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
            if any(n.split(".")[0] in _DRIVERS for n in names) and scope != ("_connect",):
                unexplained.append((line, f"a database driver imported in {where}, not in _connect"))
        if isinstance(node, ast.Name) and node.id in _DRIVERS and scope != ("_connect",):
            unexplained.append((line, f"a database driver used in {where}, not in _connect"))
        if isinstance(node, ast.Name) and node.id == "DROP" and isinstance(node.ctx, ast.Load):
            drop_uses.append(scope)
        if (isinstance(node, ast.Attribute) and node.attr in ("_conn", "_sent")
                and "_Recorded" not in scope and _GATE not in scope):
            unexplained.append((line, f"a recorded connection's {node.attr} reached in {where}"))
        if isinstance(node, ast.Call):
            f = node.func
            name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
            if data_only and (name in _OPENERS or (isinstance(f, ast.Attribute) and name in _SEND_METHODS)):
                unexplained.append((line, f"{name}() in {where}, which holds that text only as data"))
            if name in ("create_async_engine", "create_engine") and scope != ("Env", "__aenter__"):
                unexplained.append((line, f"an engine made in {where}, not the seed engine"))
            if name == "_connect":
                sent = node.args[1] if len(node.args) > 1 else next(
                    (k.value for k in node.keywords if k.arg == "sent"), None)
                if not isinstance(sent, ast.Name):
                    unexplained.append((line, f"a connection in {where} that records into no list its caller keeps"))
            if name == _GATE:
                if any(s in _GATE_CALLERS for s in scope):
                    accounted.append(("gate call", where))
                else:
                    unexplained.append((line, f"the gate called from {where}, which _GATE_CALLERS does not name"))
                as_data = True      # what it is handed is sent through the gate
        for child in ast.iter_child_nodes(node):
            visit(child, scope, as_data)

    visit(tree, (), False)
    if gate_defs != [()]:
        unexplained.append((0, f"{_GATE} is not defined exactly once, at module level: {gate_defs}"))
    if drop_uses == [("Env", "__aenter__")]:
        accounted.append(("DROP block sent", "Env.__aenter__"))
    else:
        unexplained.append((0, f"the DROP block is used other than by Env.__aenter__'s one loop: {drop_uses}"))
    return sorted(unexplained), sorted(accounted)


def test_every_destructive_statement_goes_through_the_one_gate():
    """Round 4, item 1, read from this file's own text: nothing sends a
    terminate or a drop but the gate, called from the two destructive paths,
    and the DROP block's one loop; and the census found exactly those, so
    its empty list is a finding, not a census that read nothing."""
    unexplained, accounted = _sender_census(open(__file__, encoding="utf-8").read())
    assert unexplained == [], f"a second sender of a terminate or a drop: {unexplained}"
    assert accounted == [("DROP block sent", "Env.__aenter__"), ("gate call", "_clean_slate"),
                         ("gate call", "_drop_probe_database"), ("gate call", "_drop_probe_database"),
                         ("gate call", f"{_GATE_UNIT_TEST}.body"),
                         ("gate call", f"{_GATE_UNIT_TEST}.body"), ("module text", "DROP"),
                         ("module text", "_SENDER_WORDS")], accounted
    print(f"CENSUS: 0 unexplained; accounted {accounted}")


def test_the_sender_census_finds_every_kind_of_second_sender():
    """The census's closure probes (#757), each appended to this file's own
    text in memory -- nothing is written: every kind of second sender is
    found, at the probe's own line, and every inert twin is not."""
    own = open(__file__, encoding="utf-8").read()
    base = len(own.splitlines())
    finds = {
        "a raw execute of a drop's text":
            'async def _zz(conn):\n    await conn.execute("DROP TABLE IF EXISTS public.zzz_probe")\n',
        "a drop's text held in a variable, sent later":
            'async def _zz(conn):\n    sql = "DROP SCHEMA zzz_probe CASCADE"\n    await conn.execute(sql)\n',
        "a drop's text through a forwarding helper":
            'async def _zz(env):\n    await env.ex("DROP TABLE public.zzz_probe")\n',
        "a terminate through an engine's connection":
            'async def _zz(conn):\n    await conn.execute(text("SELECT pg_terminate_backend(42)"))\n',
        "a FORCE variant held at module level":
            'ZZ_PROBE = \'DROP DATABASE "zzz_probe" WITH (FORCE)\'\n',
        "a second raw connection":
            'async def _zz():\n    import asyncpg\n    return await asyncpg.connect()\n',
        "a reach past the record":
            'async def _zz(conn):\n    await conn._conn.execute("SELECT 1")\n',
        "a second use of the DROP block":
            'def _zz():\n    return DROP.split(";")\n',
        "the gate from a path not named":
            'async def _zz(conn, sent):\n    await _send_destructive(conn, "SELECT 1", sent)\n',
        "an unrecorded connection":
            'async def _zz(url):\n    return await _connect(url, [])\n',
        "a second engine":
            'def _zz():\n    return create_async_engine("postgresql+asyncpg://zzz_probe")\n',
        "a send from a function that holds a drop's text as data":
            'async def test_the_binding_check_finds_a_fixture_named_without_its_schema(conn):\n'
            '    await conn.fetch("SELECT 1")\n',
    }
    twins = {
        "a drop's text in a comment, beside a benign execute":
            'async def _zz(conn):\n    await conn.execute("SELECT 1")  # DROP TABLE IF EXISTS public.zzz_probe\n',
        "a drop's text in a docstring":
            'async def _zz(conn):\n    """DROP TABLE IF EXISTS public.zzz_probe"""\n    await conn.execute("SELECT 1")\n',
        "prose that says drop":
            'def _zz():\n    raise RuntimeError("refusing to drop it, or its sessions")\n',
        "a recorded connection":
            'async def _zz(url, sent):\n    return await _connect(url, sent)\n',
    }
    for what, probe in finds.items():
        unexplained, _ = _sender_census(own + "\n\n" + probe)
        assert unexplained, f"the census missed {what}"
        assert all(line > base or line == 0 for line, _ in unexplained), (what, unexplained)
    for what, probe in twins.items():
        unexplained, _ = _sender_census(own + "\n\n" + probe)
        assert unexplained == [], (what, unexplained)
    print(f"PROBES: {len(finds)} found, {len(twins)} inert twins not")


class _FakeConnection:
    """Stands in for an asyncpg connection in the gate's unit test: writes
    down each statement that reaches it."""

    def __init__(self):
        self.got = []

    async def execute(self, sql, *args):
        self.got.append(sql)
        return "SENT"

    async def fetchval(self, sql, *args):
        self.got.append(sql)

    async def fetch(self, sql, *args):
        self.got.append(sql)
        return []

    async def close(self):
        pass


def test_a_recorded_connection_sends_a_terminate_or_a_drop_only_through_the_gate(monkeypatch):
    """The gate at run time (round 4, item 1): every send method of a
    recorded connection refuses what _destructive() matches -- unsent and
    unrecorded -- and the gate sends it, written into the record first. The
    gate refuses a record that is not the connection's own, a connection
    that is not recorded, and a statement _destructive() does not match. No
    real terminate or drop is written here: the classifier is pointed at a
    marker for this case."""
    marker = "ticket-redaction-gate-marker"
    monkeypatch.setattr(sys.modules[__name__], "_destructive", lambda sql: marker in sql)
    marked, plain = f"SELECT '{marker}'", "SELECT 1"

    async def body():
        fake, sent, elsewhere = _FakeConnection(), [], []
        conn = _Recorded(fake, sent)
        refused = []
        for method in ("execute", "fetchval", "fetch"):
            try:
                await getattr(conn, method)(marked)
            except RuntimeError:
                refused.append(method)
        await conn.execute(plain)
        before_gate = (list(fake.got), list(sent))
        gate_refused = 0
        for args in ((conn, plain, sent), (conn, marked, elsewhere), (fake, marked, sent)):
            try:
                await _send_destructive(*args)
            except RuntimeError:
                gate_refused += 1
        answer = await _send_destructive(conn, marked, sent)
        return refused, before_gate, gate_refused, answer, list(fake.got), list(sent), elsewhere

    refused, before_gate, gate_refused, answer, got, sent, elsewhere = run(body())
    assert refused == ["execute", "fetchval", "fetch"], f"a recorded connection sent a marked statement: {refused}"
    assert before_gate == (["SELECT 1"], ["SELECT 1"]), before_gate
    assert gate_refused == 3, gate_refused
    assert (answer, got, sent, elsewhere) == ("SENT", ["SELECT 1", marked], ["SELECT 1", marked], []), \
        (answer, got, sent, elsewhere)


def test_pg_a_probe_name_already_taken_is_a_refusal_never_a_drop(monkeypatch, tmp_path):
    """Round 4, item 2 (R3 finding 1): the probe's name is taken -- by a
    database this case makes first, with a session open on it and a row in
    it -- and the harness is pointed at that name. It stops at CREATE
    DATABASE: the error propagates, nothing is terminated or dropped, and
    the database, its session and its row are all still there after."""
    probe = _probe_name(f"{SCRATCH_MARKER}_gate_taken")
    lane = make_url(require_pg())

    async def body():
        record = []
        await _create_probe_database(lane, probe, record)      # someone's database, at the probe's name
        holder = await _connect(lane, record, database=probe)
        try:
            await holder.execute("CREATE TABLE public.theirs (v int); INSERT INTO public.theirs VALUES (7)")
            try:
                await _drive_env_against_async(monkeypatch, tmp_path, probe, "SELECT 1", "SELECT 1")
                second = None
            except Exception as ex:
                second = ex
            try:
                kept = await holder.fetchval("SELECT v FROM public.theirs")
            except Exception as ex:
                kept = ex
        finally:
            try:
                await holder.close()
            except Exception:
                pass
        check = await _connect(lane, record)
        try:
            present = await check.fetchval("SELECT count(*) FROM pg_catalog.pg_database WHERE datname = $1", probe)
        finally:
            await check.close()
        return second, kept, present, record

    cleanup = []
    try:
        second, kept, present, record = run(body())
        assert getattr(second, "sqlstate", None) == "42P04", \
            f"the second claim of {probe!r} was not refused as a duplicate database: {second!r}"
        assert kept == 7, f"the holder's session or its row did not survive the second claim: {kept!r}"
        assert present == 1, f"{probe!r} is gone"
        assert [s for s in record if _destructive(s)] == [], "a terminate or DROP was sent"
        print(f"REFUSED [taken]: {type(second).__name__}: {second}")
    finally:
        if probe in _PROBES_CREATED:
            run(_drop_probe_database(lane, probe, cleanup, planted={("public", "theirs")}))
    _assert_the_probe_cleanup(cleanup, probe)


# -- round 4, R3 finding 2: another session's temporary objects -------------


@pytest.mark.parametrize("kind", ["temp_table", "temp_sequence"])
def test_pg_the_harness_refuses_another_sessions_temporary_object(monkeypatch, tmp_path, kind):
    """The CENSUS refusal of a same-SESSION object (round 4, R3 finding 2):
    the canary session -- another backend than the harness's refusal
    connection -- holds a temporary table or sequence, named like a harness
    fixture, in its own pg_temp_N schema, which no other session's search
    path names. The probe's public schema is empty, so the NAME and ROWS
    refusals pass it, and ending the canary's session would destroy the
    object. The harness refuses before the first terminate or DROP, and the
    canary and its object survive."""
    probe = _probe_name(f"{SCRATCH_MARKER}_gate_temp")
    assert SCRATCH_DB_RE.fullmatch(probe)
    if kind == "temp_table":
        obj, value = "players", 1
        setup_sql = f"CREATE TEMP TABLE players (steam_id varchar(32)); INSERT INTO players VALUES ('{OUTSIDER}')"
        read_sql = "SELECT count(*) FROM pg_temp.players"
    else:
        obj, value = "bug_reports_number_seq", 4242
        setup_sql = ("CREATE TEMP SEQUENCE bug_reports_number_seq;"
                     " SELECT pg_catalog.setval('pg_temp.bug_reports_number_seq', 4242)")
        read_sql = "SELECT last_value FROM pg_temp.bug_reports_number_seq"
    # the canary's own temporary schema, and the object read through it
    count_sql = (f"SELECT n.nspname::text || ':' || ({read_sql})::text FROM pg_catalog.pg_namespace n"
                 " WHERE n.oid = pg_catalog.pg_my_temp_schema()")
    raised, sent, alive, rows, _, cleanup = _drive_env_against(monkeypatch, tmp_path, probe, setup_sql, count_sql)
    destructive = [" ".join(s.split())[:70] for s in sent if _destructive(s)]
    assert not destructive, (f"the harness accepted {probe!r}: it sent {len(destructive)} terminate or DROP "
                             f"statement(s), the first {destructive[0]!r}, and raised {raised!r}")
    assert isinstance(raised, RuntimeError), f"the harness stopped without a refusal: {raised!r}"
    assert alive and rows, f"the canary session did not survive the refusal: alive={alive}, read {rows!r}"
    schema, _, read = rows.partition(":")
    assert re.fullmatch(r"pg_temp_[0-9]+", schema) and read == str(value), \
        f"the canary's temporary {obj} is not intact: {rows!r}"
    message = str(raised)
    assert repr(probe) in message and f"{schema}.{obj}" in message, message
    assert NAME_GATE_SQL in sent and any(CENSUS_TAG in s for s in sent), sent
    _assert_the_probe_cleanup(cleanup, probe)
    print(f"REFUSED [{kind}]: {message}")
    print(f"INTACT [{kind}]: {read_sql} -> {read}, read through the canary session ({schema}), still connected")


def test_pg_the_census_admits_the_harnesss_own_toast_tables_on_a_reused_database(monkeypatch, tmp_path):
    """The census reads pg_toast now (round 4), where PostgreSQL keeps a
    TOAST table, and its index, for each harness table with an unbounded
    text column. The proof that this is no false refusal on a database
    already used: enter the harness, leave, read what the next entry's
    census will read -- the first entry's TOAST tables and indexes, each
    owned by a harness table -- and enter again on that same database."""
    async def census_now(url):
        seen = []
        conn = await _connect(url, seen)
        try:
            return [dict(r) for r in await conn.fetch(CENSUS_SQL)]
        finally:
            await conn.close()

    async def body():
        async with Env(monkeypatch, tmp_path):
            pass
        between = await census_now(make_url(require_pg()))
        async with Env(monkeypatch, tmp_path) as again:
            sent = list(again.sent)
        return between, sent

    between, sent = run(body())
    toast = [r for r in between if r["schema"] == "pg_toast"]
    owners = {r["owner"] for r in toast}
    assert {f"{BOUND_SCHEMA}.bug_reports", f"{BOUND_SCHEMA}.bug_report_events"} <= owners, \
        f"the census read no TOAST table of the harness's own text columns: {toast}"
    assert {r["kind"] for r in toast} == {"t", "i"}, toast
    assert _foreign_objects(between) == [], f"the census refuses the harness's own objects: {_foreign_objects(between)}"
    _assert_the_refusals_came_first(sent)
    print(f"REUSED: the second entry's census read {len(toast)} pg_toast row(s), owned by {sorted(owners)}")


# ── L6: the automatic post-match upload, as a CONTRACT ────────────────────
#
# POST /api/v1/logs/auto (backend/api/auto_logs.py on the v1.41.0 branches)
# is not on this tree. The contract every tree where it exists must meet:
# the shared scrub, main._scrub_pass_one -- which carries the credential rule
# -- runs on the upload BEFORE its bundle is written, and a ticket straddling
# the upload's own clamp is not stored in part. The two cases against the
# real module skip ONLY where backend/api/auto_logs.py is absent -- here --
# and run at merge; the third runs the same checker here against
# ticket_redaction_autolog_standin, which carries the real route's write
# path, and the controls plant the defects in it.

AUTO_ROUTE = "/api/v1/logs/auto"
STANDIN_ROUTE = "/api/v1/ticket-redaction-standin/logs/auto"
AUTO_TOKEN = "ticket-redaction-session-token"
AUTO_LOGS_SRC = os.path.join(os.path.dirname(LOG_REDACTION_SRC), "auto_logs.py")


def _require_auto_logs():
    """backend/api/auto_logs.py, imported. The case SKIPS only when this tree
    has no such file, the expected result here. A file that is present but
    does not import, or carries no POST route at AUTO_ROUTE, FAILS: the
    contract is then unjudged, which is not the same as absent. The route
    comes from the module's own router, so the contract does not depend on
    how, or whether, main.app mounts it."""
    if not os.path.exists(AUTO_LOGS_SRC):
        pytest.skip("backend/api/auto_logs.py is not on this tree (it lives on the v1.41.0 branches): "
                    "this case runs at merge, when the module lands. The same checker runs here "
                    "against the stand-in (test_pg_auto_log_contract_holds_on_the_stand_in).")
    import auto_logs
    hits = [r for r in auto_logs.router.routes
            if getattr(r, "path", None) == AUTO_ROUTE and "POST" in (getattr(r, "methods", None) or ())]
    assert len(hits) == 1, f"backend/api/auto_logs.py carries no single POST {AUTO_ROUTE}: {hits}"
    return auto_logs


def _auto_log_ceiling(auto_logs):
    """The length the module's own request model clamps log_text to, read by
    driving the model with a plain text 5 characters over it, so the straddle
    case sits on the real cut and cannot pass by missing it."""
    ceiling = auto_logs.BUG_REPORT_LOG_MAX_CHARS
    got = auto_logs.AutoLogRequest.model_validate({"steam_id": REPORTER, "log_text": "x" * (ceiling + 5)})
    assert len(got.log_text) == ceiling, (len(got.log_text), ceiling)
    return ceiling


class _ScrubSpy:
    """main._scrub_pass_one for one case, writing down at each call which
    files the bundle directory held when the call began."""

    def __init__(self, monkeypatch, log_dir):
        self.real, self.log_dir, self.calls = main._scrub_pass_one, log_dir, []
        monkeypatch.setattr(main, "_scrub_pass_one", self)

    def __call__(self, body):
        self.calls.append(set(os.listdir(self.log_dir)))
        return self.real(body)


async def _auto_upload(env, spy, path, log_text):
    """POST one automatic upload; (the scrub calls it made, its bundle file
    name, the bundle it stored)."""
    before = len(spy.calls)
    resp = ok(await env.client.post(path, json={"steam_id": REPORTER, "log_text": log_text},
                                    headers={"X-Session-Token": AUTO_TOKEN}))
    fname = f"{resp.json()['id']}.log.gz"
    return spy.calls[before:], fname, env.stored_bundle(fname)


def _assert_scrubbed_before_the_write(calls, fname):
    assert calls, "the shared scrub, main._scrub_pass_one, never ran on this upload"
    assert any(fname not in listing for listing in calls), \
        "the shared scrub ran only after this upload's bundle was written"


async def _arm_the_real_auto_route(env, monkeypatch, auto_logs):
    """What the real route reads before its body: a session row for the token,
    and the strict session check (satisfied for REPORTER only); then the
    module's own router, mounted on the test app."""
    await env.ex("CREATE TABLE public.steam_sessions (token_hash text PRIMARY KEY, steam_id varchar(32) NOT NULL)")
    await env.ex("INSERT INTO public.steam_sessions (token_hash, steam_id) VALUES (:h, :s)",
                 {"h": hashlib.sha256(AUTO_TOKEN.encode()).hexdigest(), "s": REPORTER})

    async def session_ok(request, steam_id, db):
        return steam_id == REPORTER

    monkeypatch.setattr(main, "_strict_steam_session_ok", session_ok)
    # THE MODULE'S BLOB-RESERVE STATE IS PROCESS STATE, AND EVERY CASE HERE RUNS
    # ON A NEW EVENT LOOP (`run` is asyncio.run). `_BLOB_RESERVE_LOCK` is an
    # asyncio.Lock made at import: once it has been contended it is bound to that
    # loop, and a section abandoned as its loop closed never runs the hand-on
    # that releases it. A case meeting such a lock on its own loop gets
    # RuntimeError from the acquire, which the route answers 503 "log storage
    # unavailable", so the case would measure an earlier case and not the scrub.
    # Each case is given the lock and the in-flight stamp a fresh process has.
    monkeypatch.setattr(auto_logs, "_BLOB_RESERVE_LOCK", asyncio.Lock())
    monkeypatch.setattr(auto_logs, "_BLOB_WRITE_STARTED", [0.0])
    env.app.include_router(auto_logs.router)


def test_pg_auto_log_route_scrubs_before_it_writes(monkeypatch, tmp_path):
    auto_logs = _require_auto_logs()

    async def body():
        async with Env(monkeypatch, tmp_path) as env:
            await _arm_the_real_auto_route(env, monkeypatch, auto_logs)
            spy = _ScrubSpy(monkeypatch, tmp_path)
            hx = synthetic_hex("auto-real", 256)
            sent = LOG_HEAD + GAME_PREFIX + hx + "\n" + LOG_TAIL
            return (hx, sent), await _auto_upload(env, spy, AUTO_ROUTE, sent)

    (hx, sent), (calls, fname, stored) = run(body())
    _assert_scrubbed_before_the_write(calls, fname)
    assert_redacted(sent.strip(), stored, hx)


def test_pg_auto_log_route_redacts_before_its_clamp(monkeypatch, tmp_path):
    auto_logs = _require_auto_logs()
    ceiling = _auto_log_ceiling(auto_logs)

    async def body():
        async with Env(monkeypatch, tmp_path) as env:
            await _arm_the_real_auto_route(env, monkeypatch, auto_logs)
            spy = _ScrubSpy(monkeypatch, tmp_path)
            hx = synthetic_hex("auto-real-cut", 256)
            sent = LOG_HEAD + LABEL + hx + filler(ceiling - 24)
            return hx, await _auto_upload(env, spy, AUTO_ROUTE, sent)

    hx, (calls, fname, stored) = run(body())
    _assert_scrubbed_before_the_write(calls, fname)
    assert hx[-24:] not in stored, "the upload stored the tail of a ticket its clamp cut from its label"


def _a_reserve_lock_held_on_a_closed_loop():
    """An asyncio.Lock in the state an earlier case can leave the module's
    reserve lock in: HELD, and bound (by one contended acquire) to a loop that
    has since closed."""
    lock = asyncio.Lock()

    async def hold_and_contend():
        await lock.acquire()
        waiter = asyncio.ensure_future(lock.acquire())
        await asyncio.sleep(0)
        waiter.cancel()
        try:
            await waiter
        except asyncio.CancelledError:
            pass

    run(hold_and_contend())
    assert lock.locked() and getattr(lock, "_loop", None) is not None
    return lock


def test_pg_auto_log_route_harness_does_not_inherit_the_reserve_lock_of_a_closed_loop(monkeypatch, tmp_path, capsys):
    """The two real-route cases above go red when an EARLIER case in the same
    process leaves `auto_logs._BLOB_RESERVE_LOCK` held on a loop that closed:
    their upload answers 503 "log storage unavailable" and prints
    "blob write failed ...: RuntimeError" (the whole-suite run at 603fdcd7). The
    harness gives each case a lock of its own, so with the module's lock
    poisoned before the arm the upload still lands.

    CONTROL: the same poisoned lock installed AFTER the arm -- the harness as it
    was -- answers that 503 with that line, so this case can fail."""
    auto_logs = _require_auto_logs()
    monkeypatch.setattr(auto_logs, "_BLOB_RESERVE_LOCK", _a_reserve_lock_held_on_a_closed_loop())
    # Made here, outside any running loop: the poisoning runs a loop of its own.
    second_poison = _a_reserve_lock_held_on_a_closed_loop()

    async def body(poison_after_arm):
        async with Env(monkeypatch, tmp_path) as env:
            await _arm_the_real_auto_route(env, monkeypatch, auto_logs)
            if poison_after_arm:
                monkeypatch.setattr(auto_logs, "_BLOB_RESERVE_LOCK", second_poison)
            resp = await env.client.post(AUTO_ROUTE, json={"steam_id": REPORTER, "log_text": LOG_HEAD + LOG_TAIL},
                                         headers={"X-Session-Token": AUTO_TOKEN})
            return resp.status_code, resp.text

    status, body_text = run(body(False))
    assert status == 200, (status, body_text[:500])

    capsys.readouterr()
    status, body_text = run(body(True))
    printed = capsys.readouterr().out
    assert status == 503 and "log storage unavailable" in body_text, (status, body_text[:500])
    assert "blob write failed" in printed and "RuntimeError" in printed, printed[-2000:]


def test_pg_auto_log_contract_holds_on_the_stand_in(monkeypatch, tmp_path):
    """L6 on this tree: both checks above, run against the stand-in. The
    controls turn this RED with no scrub, with the scrub after the write and
    with the clamp before the rule, and keep it GREEN with an extra inert
    scrub call after the write -- the contract asks for a scrub BEFORE the
    write, not for exactly one."""
    ceiling = standin.LOG_MAX_CHARS

    async def body():
        async with Env(monkeypatch, tmp_path) as env:
            env.app.include_router(standin.router)
            spy = _ScrubSpy(monkeypatch, tmp_path)
            hx = synthetic_hex("auto-standin", 256)
            plain = LOG_HEAD + GAME_PREFIX + hx + "\n" + LOG_TAIL
            hx_cut = synthetic_hex("auto-standin-cut", 256)
            straddle = LOG_HEAD + LABEL + hx_cut + filler(ceiling - 24)
            return ((hx, plain, await _auto_upload(env, spy, STANDIN_ROUTE, plain)),
                    (hx_cut, straddle, await _auto_upload(env, spy, STANDIN_ROUTE, straddle)))

    (hx, plain, (calls, fname, stored)), (hx_cut, straddle, (calls2, fname2, stored2)) = run(body())
    _assert_scrubbed_before_the_write(calls, fname)
    assert_redacted(plain.strip(), stored, hx)
    _assert_scrubbed_before_the_write(calls2, fname2)
    assert hx_cut[-24:] not in stored2, "the upload stored the tail of a ticket its clamp cut from its label"
    assert stored2 == expect(straddle, hx_cut)[-ceiling:].strip()

"""Mail <-> Discord relay (v1.41.0 item 5): outbound DM + reply from Discord.

Mounted from main.py. Two entry points and nothing else:

  queue_mail_relay(...)   called by _mail_finish_send INSIDE the send
                          transaction, once the fan-out has decided who
                          actually receives the mail.
  POST /api/v1/internal/mail/reply-from-discord
                          the bot's reply route.

THE QUEUE IS `pending_dms`, NOT A NEW OUTBOX. PLAN.md specified a fresh
`mail_discord_outbox` with state/lease_until/attempts plus a second bot poll
loop, citing learning #167. But #167 is the learning `pending_dms`
(migration 129) already implements, in production: durable unacknowledged
rows, deterministic created_at order, an internal-key ack, and an in-memory
sent-but-unacked set so an ack retry does not repost. #167 calls the one
remaining gap -- a crash between send and ack -- "the correct at-least-once
tradeoff". Migration 330 adds what that queue genuinely lacked and reuses
everything else. This docstring is the record of that deviation: the
schema half is backend/sql/330_mail_discord_relay.sql, and
backend/tests/test_mail_discord_relay.py runs the fan-out over pending_dms.

HOW A REPLY FINDS ITS THREAD, AND WHY IT IS NOT INFERRED. Every DM carries a
`relay_code` on its own final line. The code is minted and stored in the SAME
transaction that composes the text, so it is durable strictly BEFORE the
Discord message exists -- which is the property no Discord message id can
have, because a snowflake only exists after the message does. A reply names
its thread by carrying that code back, and a reply that names none is
REFUSED with a list to pick from.

Four review rounds were spent patching the alternative. Process-local maps,
a content-substring identity test, an exact-then-recent ladder and a 24-hour
window each answered "which thread did they mean?" with a guess, and the
server-side envelope check can only answer "may they write here" -- so a
guess that lands on another authorized thread is accepted and the player's
words are committed to it. Learning #174 states the general form: request
arrival time is not identity. #177 adds the disposition: retaining
unattached evidence is safer than accusing the wrong match.

WHY THE FAN-OUT READS `mail_recipients` AND NOT THE ADDRESSEE LIST. The
relay must never deliver a copy the in-game path suppressed. Rather than
re-derive the block / mail_from / played rules here -- where they would
drift -- the relay selects from the rows `_MAIL_FANOUT_SQL` has just
written, filtered to `delivery = 'delivered'`. A recipient who blocked the
sender, or who has mail_from = 'nobody', produces a 'suppressed' row and so
produces no DM, by construction rather than by a second copy of the rule.

WHY THERE IS A bind(). The reply route must run the SAME core the in-game
route runs -- every gate, both callers, no rule reachable from one and not
the other. That core lives in main.py, which imports this module, so a
top-level import here would be circular. main.py calls bind() immediately
after defining the core, and asserts at import that the bind happened; an
unbound handler raises rather than quietly doing something less careful.
"""
import re
import secrets
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
import discord_text as _dtext   # BOT-TEXT-ESCAPE-1: typed text in composed Discord text

router = APIRouter()

# main.py binds the real implementations here at import time.
_BOUND: dict = {}
_REQUIRED = ("reply_core", "discord_safe", "internal_key", "retention_days")


def bind(**fns) -> None:
    """Called once from main.py, after the bound functions exist."""
    unknown = set(fns) - set(_REQUIRED)
    if unknown:
        raise RuntimeError("mail_discord.bind: unknown %s" % sorted(unknown))
    _BOUND.update(fns)


def bound_ok() -> bool:
    """True once every required implementation is present. main.py asserts
    this at import so an incomplete wiring fails at startup, not at the
    first player reply."""
    return all(_BOUND.get(k) is not None for k in _REQUIRED)


def _need(name):
    fn = _BOUND.get(name)
    if fn is None:
        raise HTTPException(
            status_code=500,
            detail="mail_relay_unbound")
    return fn


# ── Outbound ──────────────────────────────────────────────────────────────

# Typed binds throughout (#275/#448): asyncpg will not infer a parameter's
# type from an INSERT ... SELECT's target column.
#
# sender_steam_id (migration 349): who sent the mail, written on the row so
# the account erasure can still find a row whose mail has been purged
# (v1.41.0 beta round 2, finding 8). NULLIF: an empty sender id names nobody.
_RELAY_FANOUT_SQL = (
    "INSERT INTO pending_dms (steam_id, content, mail_id, relay_code, sender_steam_id)"
    " SELECT p.steam_id, CAST(:content AS text), CAST(:mid AS uuid),"
    "        CAST(:code AS text), NULLIF(CAST(:sender AS text), '')"
    "   FROM mail_recipients r"
    "   JOIN players p ON p.id = r.recipient_id"
    "  WHERE r.message_id = CAST(:mid AS uuid)"
    "    AND r.delivery = 'delivered'"
    # Defensive: inside the sending transaction an envelope written moments
    # ago cannot be soft-deleted yet. Carried anyway because every other
    # reader of this table carries it, and a relay that is the one reader
    # without it is a trap for whoever reuses the statement.
    "    AND r.deleted_at IS NULL"
    "    AND p.discord_id IS NOT NULL"
    "    AND p.mail_discord_relay"
)

# Discord's own hard limit is 2000 characters for a message. The mail body
# alone may be 2000, so it is clipped well short of it and the rest of the
# budget goes to the header, the footer and the marker line; a reader who
# wants the whole thing has it in-game, which the footer says.

# ── The marker: the one thing that says which thread a DM is ────────────────
#
# `SCR-` + 12 Crockford base32 characters (I, L, O and U are not in the
# alphabet, so the shapes a player can mis-read or mis-type are not in it
# either). 60 bits: a collision inside one player's threads is unreachable,
# and the unique index means one would be refused rather than mis-resolve.
#
# It appears in a DM as its own FINAL line and is recognised only by an
# anchored pattern on that line. `discord_safe` rewrites a line-leading "-#"
# and collapses intra-line whitespace, so no player-authored field can render
# as this line -- the marker is a thing whose only purpose is to be probed
# (#306), never product copy and never translated. Contrast what the previous
# revision tested, the sentence "Reply to this message to answer in-game",
# which is product copy and was the identity check.
RELAY_DM_MAX = 2000
RELAY_CODE_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
RELAY_CODE_LEN = 12
_CODE_BODY = "[0-9A-HJKMNP-TV-Z]{%d}" % RELAY_CODE_LEN
# The ONE definition of "this message names a thread".
RELAY_CODE_RE = re.compile(r"(?m)^-# \u21a9 (SCR-" + _CODE_BODY + r")[ \t]*$")
# "this message is one of ours and MENTIONS a thread without naming one" --
# the pick-a-thread listing, whose text contains several codes and must never
# be read as naming any of them.
RELAY_CODE_ANY_RE = re.compile(r"SCR-" + _CODE_BODY)


def mint_relay_code() -> str:
    return "SCR-" + "".join(secrets.choice(RELAY_CODE_ALPHABET)
                            for _ in range(RELAY_CODE_LEN))


def relay_code_line(code: str) -> str:
    return "\n-# \u21a9 %s" % code


def normalize_relay_code(s: str) -> str:
    """A code the PLAYER typed -> the stored form, or "" if it is not one.

    Crockford decoding: case-insensitive, and I/L read as 1 while O reads as
    0, because those are the substitutions a person makes when copying a code
    by eye. U is not in the alphabet and is deliberately NOT remapped -- it is
    simply not a code."""
    t = re.sub(r"[^0-9A-Z]", "", (s or "").strip().upper())
    if not t.startswith("SCR"):
        return ""
    t = t[3:].replace("I", "1").replace("L", "1").replace("O", "0")
    if len(t) != RELAY_CODE_LEN or any(c not in RELAY_CODE_ALPHABET for c in t):
        return ""
    return "SCR-" + t


# ── Resolution: one path, shared by the resolver and the listing ────────────
#
# One fragment so the two can never disagree about what is answerable (#412).
# A thread the listing offers is by construction one the resolver accepts.
_RELAY_ROW_FROM = (
    "  FROM pending_dms d"
    "  JOIN mail_messages m ON m.id = d.mail_id"
    "  JOIN players sp ON sp.id = m.sender_id"
    "  JOIN mail_recipients r ON r.message_id = d.mail_id"
    "                       AND r.recipient_id = CAST(:pid AS uuid)"
    " WHERE d.steam_id = :s AND d.mail_id IS NOT NULL"
    "   AND d.relay_code IS NOT NULL AND NOT d.undeliverable"
    "   AND d.cancelled_at IS NULL"
    "   AND r.delivery = 'delivered' AND r.deleted_at IS NULL")
# NO `d.delivered_at IS NOT NULL`. That predicate would re-create the
# send-to-ack window this design exists to remove: a reply sent two seconds
# after the DM lands must resolve, and the row is not acked yet. NOT
# undeliverable is kept -- a refused DM is one the player never saw, so its
# code is not one they can be quoting.
#
# NO time bound. The 24-hour window was a property of the GUESS, not of the
# authorization: the envelope check in main.py's _mail_reply_core (the read
# that loads `orig`) has no time bound either, and a year-old thread is
# still the player's thread.
# Once the player names the thread there is nothing for a window to protect.
#
# `d.cancelled_at IS NULL` is carried explicitly rather than left to
# `r.deleted_at IS NULL`, which already excludes the same rows today. Two
# reasons: the partial index idx_pending_dms_relay_recent is predicated on it
# and a query that does not state it cannot use the index, and the two
# columns are written by different paths, so relying on their agreement is
# relying on something no statement here enforces.

# LIMIT 2, and the caller requires exactly one. The unique index
# idx_pending_dms_relay_code makes two rows unreachable; this is what keeps
# it unreachable, rather than trusting that it is.
_REPLY_BY_CODE_SQL = ("SELECT d.mail_id" + _RELAY_ROW_FROM +
                      "   AND d.relay_code = :c LIMIT 2")

# A code the resolver cannot answer is not always a code that was never this
# player's (v1.41.0 beta round 3, finding 11). Migration 330 keeps a relay
# row when its mail is purged -- mail_id SET NULL, relay_code kept -- so that
# a reply quoting the code can be told "this code was yours and its mail is
# gone" rather than "this code is not yours"; the route still said the
# second, because _RELAY_ROW_FROM joins the mail and the row drops out. This
# is asked only after the resolver has found nothing, and it is keyed like
# the unique index, on the name and the player (relay_code, steam_id) --
# never on mail_id, the pointer that goes NULL. "Gone" means gone from THIS
# player's mailbox: the mail purged, or their own copy deleted, by them or by
# retention. The purge cannot come before that (it waits for every live
# delivered copy), and a reply in game to a deleted copy is refused as
# not_found too, so the answer is the one the game gives.
#
# No DM-state predicate (undeliverable, cancelled_at, delivered_at). The
# answer is a statement about the MAIL and is true whatever became of the
# DM; the DM's state decides only whether the player can be holding the code
# at all.
_RELAY_GONE_SQL = (
    "SELECT 1 FROM pending_dms d"
    " WHERE d.steam_id = :s AND d.relay_code = :c"
    "   AND (d.mail_id IS NULL"
    "        OR EXISTS (SELECT 1 FROM mail_recipients r"
    "                    WHERE r.message_id = d.mail_id"
    "                      AND r.recipient_id = CAST(:pid AS uuid)"
    "                      AND r.deleted_at IS NOT NULL))"
    " LIMIT 1")

# The listing the refusal offers. This is PRESENTATION order, not identity:
# the player names the thread by tapping it, so ordering decides only what is
# shown first and can never decide what is answered. One row more than the
# listing shows (RELAY_THREADS_SHOWN): it says that there are older ones.
RELAY_THREADS_SHOWN = 5
_RELAY_THREADS_SQL = (
    "SELECT d.relay_code, m.subject, sp.display_name AS sender_name,"
    "       d.created_at"
    + _RELAY_ROW_FROM +
    " ORDER BY d.created_at DESC, d.id DESC LIMIT 6")

# What the reply ACTUALLY answered, read back from the committed reply's
# own in_reply_to rather than from the id this request resolved. An
# idempotent replay returns the ORIGINAL reply, which may answer a
# different mail than the one the recent-window branch would pick today --
# naming the latter told the player they had answered a mail they had not.
_REPLIED_TO_SQL = (
    "WITH t AS MATERIALIZED (SELECT clock_timestamp() AS now_)"
    " SELECT m.id, m.subject, p.display_name AS sender_name,"
    # The code of the thread that was ACTUALLY answered, so the bot's
    # confirmation carries a marker line of its own. Replying to the last
    # message in a DM conversation is what people do, and without this every
    # such reply would name no thread and be refused.
    "       (SELECT d.relay_code FROM pending_dms d"
    "         WHERE d.mail_id = m.id AND d.steam_id = :sid"
    "           AND d.relay_code IS NOT NULL AND NOT d.undeliverable"
    "         ORDER BY d.id DESC LIMIT 1) AS relay_code"
    "  FROM mail_messages rep CROSS JOIN t"
    "  JOIN mail_messages m ON m.id = rep.in_reply_to"
    "  JOIN players p ON p.id = m.sender_id"
    " WHERE rep.id = CAST(:rid AS uuid)"
    # The replier's own view, as the game gives it (migration 415's change):
    # the reply while it is in their Sent -- not deleted by them, inside
    # the sender's clock -- and the thread while they could open it, through
    # a live delivered copy or as its sender inside the same clock. The
    # clock is read inside this statement, once, after its snapshot and after
    # every lock the reply core waited for (`t`; main._MAIL_CLOCK_CTE says
    # why): a row these admit cannot have been purged in this snapshot, and a
    # row that was is past the clock and refused too, so whether a replay
    # names its thread follows the replier's own deletes and the clock, never
    # whether an addressee's copy was delivered or suppressed.
    "   AND rep.sender_id = CAST(:pid AS uuid) AND rep.deleted_by_sender_at IS NULL"
    "   AND rep.created_at > t.now_ - make_interval(days => CAST(:ret_days AS integer))"
    "   AND (EXISTS (SELECT 1 FROM mail_recipients r"
    "                 WHERE r.message_id = m.id AND r.recipient_id = CAST(:pid AS uuid)"
    "                   AND r.delivery = 'delivered' AND r.deleted_at IS NULL)"
    # Migration 416's change: an invite's sender holds no handle on its
    # mail row, so the sender branch leaves kind 'invite' out.
    "        OR (m.sender_id = CAST(:pid AS uuid) AND m.deleted_by_sender_at IS NULL"
    "            AND m.kind NOT IN ('invite', 'ban_appeal')"
    "            AND m.created_at > t.now_ - make_interval(days => CAST(:ret_days AS integer))))")

# The idempotency namespace, and the derivation as a function rather than
# an expression buried in the route: a structural pin could see a uuid5
# call and a namespace without either one reaching the key (Codex r2).
_REPLY_KEY_NS = "scr:mail-reply-from-discord:"


def reply_idempotency_key(source_message_id: str) -> str:
    """The key a Discord-originated reply is sent under.

    Discord may redeliver a message, and a reply can commit while its
    confirmation never reaches the player. Both are a repeat of the SAME
    message, so the key has to be a function OF that message: uuid5 over
    the message id collapses the repeat onto the original reply, where a
    fresh uuid4 per request made every retry a second in-game mail.

    Without a source there is nothing to be idempotent about, so the caller
    gets a unique key rather than a shared constant -- a constant would
    collapse UNRELATED replies onto the first one ever sent."""
    src = (source_message_id or "").strip()
    if not src:
        return str(uuid.uuid4())
    return str(uuid.uuid5(uuid.NAMESPACE_URL, _REPLY_KEY_NS + src))

RELAY_NAME_MAX = 64
RELAY_SUBJECT_MAX = 120
RELAY_BODY_MAX = 1500
# The bound of a *_raw field (a name or a subject served unescaped for the
# bot to escape once itself). The bot cuts each to its own slot after that.
RELAY_RAW_MAX = 200


def older_bot_name(name) -> str:
    """The `sender_name` field, for a bot that predates the *_raw fields
    (BOT-TEXT-ESCAPE-1). That bot shows this field on two paths. In its
    markdown slots (the sent-reply line and the which-mail question) the
    field passes that bot's own name escape, which backslash-escapes
    \\ * _ ~ | ` [ ] < > and a line-opening mark but not @: so the field
    carries no backslash escape (that bot's escape is the one pass). In the
    mail picker's Button label, a plain slot that renders no markdown, the
    field is shown raw, as a plain slot requires. On both paths the field
    keeps the neutralisation it had before -- < > as ( ), @everyone and
    @here without their @ -- so that bot shows no mention form. One line, at
    most RELAY_NAME_MAX characters. A bot that reads sender_name_raw never
    shows this field."""
    s = _dtext.flat(name).replace("<", "(").replace(">", ")")
    s = re.sub(r"@(everyone|here)", r"\1", s, flags=re.IGNORECASE)
    return s[:RELAY_NAME_MAX]

RELAY_FOOTER = (
    "\n\n-# Reply to this message to answer in-game "
    "\u00b7 `/mail relay off` to stop these DMs")


def relay_dm_text(safe, *, sender_name: str, sender_steam_id: str,
                  subject: str, body: str, code: str) -> str:
    """The DM a relayed mail becomes. Every field is player-authored and is
    therefore hostile text (#253). Since BOT-TEXT-ESCAPE-1 each passes the
    shared helpers of discord_text once, here, where the DM is composed: the
    name escape_name, the subject and the body escape_text, so the player
    sees the characters the sender typed and no mark or mention form takes
    effect. `safe` is still accepted from the callers and no longer used.
    The body keeps its line breaks -- a relayed mail collapsed onto one line
    is unreadable -- with runs of spaces and of blank lines collapsed first
    (layout only, as before); a line of the body can never read as the
    marker line, whose leading "-#" escape_text escapes.

    The marker line is LAST and the bot sends `content[:2000]`, so the body
    budget is computed from the assembled head, footer and marker rather than
    asserted afterwards. A raised RELAY_BODY_MAX, a longer footer or a new
    locale then shortens the BODY -- which the player still has in full in
    game -- instead of truncating the marker, which is not recoverable at all
    and would leave the DM promising a reply route it cannot honour."""
    line = relay_code_line(code)
    head = ("\U0001f4ec **New in-game mail** from "
            "**%s** (`%s`)\n"
            "**%s**\n\n" % (
                _dtext.escape_name(_dtext.flat(sender_name) or "?", RELAY_NAME_MAX),
                sender_steam_id or "?",
                _dtext.escape_text(_dtext.flat(subject) or "(no subject)", RELAY_SUBJECT_MAX)))
    budget = RELAY_DM_MAX - len(head) - len(RELAY_FOOTER) - len(line)
    return (head
            + _dtext.escape_text(_relay_body_layout(body), max(0, min(RELAY_BODY_MAX, budget)))
            + RELAY_FOOTER + line)


def _relay_body_layout(body) -> str:
    """Layout only, no escape: per line, runs of spaces collapse; at most one
    blank line survives in a row; the whole is stripped (the earlier
    keep_lines handling of _mail_discord_safe, without its escape)."""
    kept, blanks = [], 0
    for line in str(body or "").splitlines():
        line = " ".join(line.split())
        if line:
            blanks = 0
            kept.append(line)
        else:
            blanks += 1
            if blanks <= 1:
                kept.append("")
    return "\n".join(kept).strip()


async def queue_mail_relay(db: AsyncSession, *, mail_id, sender_name: str,
                           sender_steam_id: str, subject: str,
                           body: str) -> int:
    """Queue a Discord DM for every recipient who actually received this
    mail and has the relay on. Runs INSIDE the send transaction and does not
    commit: a mail that rolls back queues nothing, and a mail that commits
    always has its DMs queued. Returns the number of rows queued.

    Never raises into the send path. A relay is an extra; a failure here
    must not fail the mail itself, which is already durable in the same
    transaction -- so the caller keeps its mail and this returns -1, and the
    mail is MARKED in that transaction: relay_owed_sweep queues it later. A
    failed queueing leaves no row to try again, and a sweep for "mail without
    a row" would send old mail to everybody who turns the relay on later."""
    try:
        safe = _BOUND.get("discord_safe")
        if safe is None:
            raise RuntimeError("discord_safe is not bound")
        # Mint, THEN compose. One local feeds both the DM text and the bind,
        # so the code stored on the row and the code the player can see are
        # the same object rather than two derivations that agree today.
        for attempt in (1, 2):
            code = mint_relay_code()
            content = relay_dm_text(
                safe, sender_name=sender_name, sender_steam_id=sender_steam_id,
                subject=subject, body=body, code=code)
            # SAVEPOINT, not a bare try/except. PostgreSQL aborts the WHOLE
            # transaction on a failed statement, so catching the exception
            # without one leaves a dead transaction and the caller's COMMIT
            # of the mail itself then fails -- i.e. the handler written to
            # protect the mail would be the thing that lost it.
            # begin_nested() rolls back to the savepoint and leaves the outer
            # transaction usable, so the docstring above states a property
            # rather than an intention. It is also what makes the retry below
            # possible: a unique violation aborts the savepoint, not the mail.
            try:
                async with db.begin_nested():
                    res = await db.execute(
                        text(_RELAY_FANOUT_SQL),
                        {"content": content, "mid": str(mail_id), "code": code,
                         "sender": sender_steam_id or ""})
                return res.rowcount or 0
            except IntegrityError:
                # Named rather than folded into the handler below, because
                # that one returns -1, which is indistinguishable from "no
                # recipient has the relay on" -- this case would otherwise
                # ship a mail with no DM and no signal anywhere.
                print("[MAIL-RELAY] CODE COLLISION mail=%s attempt=%d"
                      % (mail_id, attempt))
                if attempt == 2:
                    raise
    except Exception as ex:
        # A silently unqueued DM is otherwise indistinguishable from a
        # recipient with no linked Discord, so the mail id goes in the line.
        try:
            async with db.begin_nested():
                await db.execute(text(_RELAY_OWE_SQL), {"mid": str(mail_id)})
            later = "marked, tried again by the sweep"
        except Exception as mx:
            later = "NOT marked (%s)" % type(mx).__name__
        print("[MAIL-RELAY] QUEUE FAILED mail=%s: %s; %s" % (mail_id, ex, later))
        return -1


# ── A mail whose DM could not be queued ─────────────────────────────────────
#
# mail_messages.relay_owed_at: when its queueing first failed, NULL once it is
# queued or no longer wanted. Tried again for RELAY_OWED_HOURS; after that the
# player has the mail in game and a DM about it would be news of yesterday.
RELAY_OWED_HOURS = 24
RELAY_OWED_PASS = 100
_RELAY_OWE_SQL = (
    "UPDATE mail_messages SET relay_owed_at = COALESCE(relay_owed_at, clock_timestamp())"
    " WHERE id = CAST(:mid AS uuid)")
_RELAY_OWED_DUE_SQL = (
    "SELECT id FROM mail_messages"
    " WHERE relay_owed_at > NOW() - make_interval(hours => CAST(:hours AS integer))"
    " ORDER BY relay_owed_at, id LIMIT CAST(:n AS integer)")
# The mail, held; `wanted` is false for an invite that has ended meanwhile.
_RELAY_OWED_TAKE_SQL = (
    "SELECT m.sender_id, m.subject, m.body,"
    "       (m.kind <> 'invite' OR EXISTS ("
    "          SELECT 1 FROM lobby_invites i WHERE i.mail_message_id = m.id"
    "             AND i.state = 'pending' AND i.expires_at > clock_timestamp())) AS wanted"
    "  FROM mail_messages m"
    " WHERE m.id = CAST(:mid AS uuid) AND m.relay_owed_at IS NOT NULL"
    " FOR NO KEY UPDATE OF m SKIP LOCKED")
# The players rows a send holds FOR KEY SHARE when it queues its relay rows:
# the recipients' (RELAY_OFF_GATE_BY_DISCORD_SQL says why) and here the
# sender's too, whose identity key a send holds and this does not (an account
# deletion takes the players row before it takes the relay rows). SKIP LOCKED:
# this pass waits for nobody, and a mail it cannot hold whole is left to the
# next pass.
_RELAY_OWED_WHOM = (
    "  FROM players p"
    " WHERE p.id = CAST(:sender AS uuid)"
    "    OR p.id IN (SELECT r.recipient_id FROM mail_recipients r"
    "                 WHERE r.message_id = CAST(:mid AS uuid)"
    "                   AND r.delivery = 'delivered' AND r.deleted_at IS NULL)")
_RELAY_OWED_HOLD_SQL = ("SELECT p.id" + _RELAY_OWED_WHOM
                        + " ORDER BY p.id FOR KEY SHARE OF p SKIP LOCKED")
_RELAY_OWED_COUNT_SQL = "SELECT COUNT(*)" + _RELAY_OWED_WHOM
_RELAY_OWED_SENDER_SQL = (
    "SELECT steam_id, display_name FROM players"
    " WHERE id = CAST(:sender AS uuid) AND deleted_at IS NULL")
_RELAY_OWED_DONE_SQL = (
    "UPDATE mail_messages SET relay_owed_at = NULL WHERE id = CAST(:mid AS uuid)")


async def relay_owed_sweep(session_factory) -> int:
    """Queue the DMs of the MARKED mails, each in a transaction of its own:
    the queueing and the mark's end commit together, so no mail is queued
    twice. Who gets one is asked again by the same fan-out statement, as the
    recipients stand now. Returns the number of DMs queued."""
    async with session_factory() as db:
        due = [str(r[0]) for r in (await db.execute(text(_RELAY_OWED_DUE_SQL), {
            "hours": RELAY_OWED_HOURS, "n": RELAY_OWED_PASS})).all()]
    queued = 0
    for mid in due:
        async with session_factory() as db:
            m = (await db.execute(text(_RELAY_OWED_TAKE_SQL), {"mid": mid})).mappings().first()
            if m is None:
                continue
            whom = {"mid": mid, "sender": str(m["sender_id"])}
            held = (await db.execute(text(_RELAY_OWED_HOLD_SQL), whom)).all()
            if len(held) != (await db.execute(text(_RELAY_OWED_COUNT_SQL), whom)).scalar():
                continue
            who = (await db.execute(text(_RELAY_OWED_SENDER_SQL),
                                    {"sender": whom["sender"]})).mappings().first()
            if m["wanted"] and who is not None:
                n = await queue_mail_relay(
                    db, mail_id=mid, sender_name=who["display_name"] or "",
                    sender_steam_id=who["steam_id"] or "", subject=m["subject"], body=m["body"])
                if n < 0:
                    continue        # still marked, with its first time
                queued += n
            await db.execute(text(_RELAY_OWED_DONE_SQL), {"mid": mid})
            await db.commit()
    return queued


# ── Inbound ───────────────────────────────────────────────────────────────

class _ReplyFromDiscord(BaseModel):
    discord_id: str = Field("", max_length=32)
    # The thread the player named. This is the ONLY way a target is chosen.
    # `dm_message_id`, `mail_id` and `use_recent` are gone with the ladder
    # they fed: a Discord message id could only be recorded after the message
    # existed, and `use_recent` answered "which thread?" with "the newest
    # one", which is arrival time used as identity (#174).
    relay_code: str = Field("", max_length=24)
    # The Discord message that TRIGGERED this reply (H5). Discord can
    # redeliver a message, and a reply can commit while its confirmation
    # never reaches the player -- both are a repeat of the SAME message and
    # must collapse onto one in-game reply.
    source_message_id: str = Field("", max_length=32)
    body: str = ""
    idempotency_key: str = Field("", max_length=64)


@router.post("/api/v1/internal/mail/reply-from-discord", tags=["Internal"])
async def mail_reply_from_discord(
    req: _ReplyFromDiscord,
    x_internal_key: str | None = Header(None, alias="X-Internal-Key"),
    db: AsyncSession = Depends(get_db),
):
    """Bot-only. The bot forwards the Discord actor id; the actor is resolved
    HERE from `players.discord_id` and never trusted from the request body
    (#545). `discord_id` is UNIQUE (sql/008:16), which is what makes that
    resolution single-valued.

    The reply then runs `_mail_reply_core` -- the identical function the
    in-game route runs -- so blocks, the sender gates, the censor, the
    length rules, the recipient cap, the rate window and the idempotency
    key all apply exactly as they do in game. The only thing this route
    does differently is how it learns who is speaking, and that `via` is
    recorded as 'discord'."""
    expected = _BOUND.get("internal_key")
    expected = expected() if callable(expected) else expected
    if not expected or x_internal_key != expected:
        raise HTTPException(status_code=403, detail="Invalid internal key")

    did = (req.discord_id or "").strip()
    if not did:
        raise HTTPException(status_code=400, detail="discord_id_required")

    me = (await db.execute(text(
        "SELECT id, steam_id, display_name, mod_seen_at, mail_from"
        "  FROM players WHERE discord_id = :d"
    ), {"d": did})).mappings().first()
    if me is None:
        raise HTTPException(status_code=404, detail="not_linked")
    me = dict(me)

    # ONE path. The player named a thread or they did not; there is no
    # ladder, no fallback and no third branch, because every additional way
    # of arriving at a target was another way of arriving at the WRONG one.
    # `_mail_reply_core`'s envelope check still answers "may this player
    # write here", which is the only question it was ever able to answer.
    # Which thread is answered is settled by `_target` below, which the core
    # calls under its locks right AFTER the repeated-key check (migration
    # 415's change): a retry of a reply that was sent is answered from the
    # reply's receipt even when the code no longer resolves (the player has
    # deleted their copy of the thread since), as a retry in game is. What
    # is checked before the core runs is the request alone: a code and
    # something to key on.
    code = normalize_relay_code(req.relay_code)
    if not code:
        raise HTTPException(status_code=400, detail="target_required")

    key = (req.idempotency_key or "").strip()
    src = (req.source_message_id or "").strip()
    if not key and not src:
        # Neither a key nor anything to derive one from. Minting a uuid4
        # here would make a retry of this very request a second in-game
        # reply, which is the defect the derivation exists to prevent --
        # so the request is refused rather than quietly made unsafe.
        raise HTTPException(status_code=400, detail="idempotency_source_required")
    key = key or reply_idempotency_key(src)

    async def _target() -> str:
        rows = (await db.execute(text(_REPLY_BY_CODE_SQL),
                                 {"c": code, "s": me["steam_id"],
                                  "pid": str(me["id"])})).mappings().all()
        if len(rows) != 1:
            # Zero is a code that names no thread of this player's that can
            # still be answered. Two is unreachable while
            # idx_pending_dms_relay_code exists, and is refused rather than
            # resolved so that it stays unreachable instead of silently
            # becoming "pick one".
            if not rows and (await db.execute(
                    text(_RELAY_GONE_SQL),
                    {"c": code, "s": me["steam_id"], "pid": str(me["id"])},
            )).first() is not None:
                # The code WAS this player's and its mail is gone (finding
                # 11; _RELAY_GONE_SQL says why): the answer a reply in game
                # to that mail gets, which the bot words as "it was deleted"
                # and not as "doesn't match any mail sent to you".
                raise HTTPException(status_code=404, detail="not_found")
            raise HTTPException(status_code=404, detail="unknown_code")
        return str(rows[0]["mail_id"])

    reply_core = _need("reply_core")
    out = await reply_core(
        db, me, resolve_target=_target, body=req.body, reply_all=False,
        idempotency_key=key, via="discord")
    out = dict(out or {})
    # Read the thread AFTER the send, from the reply's own in_reply_to. The
    # core may have returned an EARLIER reply under the same key, and that
    # reply's parent -- not the id resolved above -- is what the player
    # actually answered. Naming the resolved id told a player who retried a
    # lost confirmation that they had answered a mail they had not.
    #
    # Wrapped, because it runs after the reply has COMMITTED: letting a
    # transient failure here become a 500 tells the player their reply did
    # not send when it did, and their retry arrives with a new Discord
    # message id and therefore a new key -- a duplicate mail caused
    # entirely by the cosmetic half of the response.
    ctx = None
    rid = str((out or {}).get("id") or "")
    if rid:
        try:
            ctx = (await db.execute(
                text(_REPLIED_TO_SQL),
                {"rid": rid, "sid": me["steam_id"], "pid": str(me["id"]),
                 "ret_days": _need("retention_days")})).mappings().first()
        except Exception as ex:
            print("[MAIL-RELAY] replied_to lookup failed for %s: %s" % (rid, ex))
    safe = _need("discord_safe")
    out["replied_to"] = {
        # For a bot that does not read *_raw: the subject escaped here (that
        # bot shows it as it stands), the name in the form that bot's own
        # name escape shows once (older_bot_name).
        "subject": safe((ctx["subject"] if ctx else "") or "", RELAY_SUBJECT_MAX),
        "sender_name": older_bot_name((ctx["sender_name"] if ctx else "") or ""),
        # BOT-TEXT-ESCAPE-1: the same two values RAW. A bot that reads *_raw
        # escapes each once with its own helper.
        "subject_raw": str((ctx["subject"] if ctx else "") or "")[:RELAY_RAW_MAX],
        "sender_name_raw": str((ctx["sender_name"] if ctx else "") or "")[:RELAY_RAW_MAX],
        # False when the thread could not be read back at all -- the bot
        # must not print "replied to them - (no subject)" as if it knew.
        "known": ctx is not None,
        # The thread this reply actually answered, so the bot's confirmation
        # carries a marker line and can itself be replied to. Read from the
        # COMMITTED reply's own in_reply_to, so an idempotent replay names
        # the thread that was answered rather than the one this request
        # asked about. Empty when the thread was never relayed to this
        # player -- a reply sent in game, for instance.
        "relay_code": (ctx["relay_code"] if ctx else "") or "",
    }
    # `inferred` is gone from this response with the branch that set it. It
    # reported whether the route had chosen the target on the player's
    # behalf; nothing does that any more, so a flag answering the question
    # would be describing a state that cannot occur.
    return out


# ── The pick-a-thread listing a refusal offers ────────────────────────────

class _RelayThreadsReq(BaseModel):
    discord_id: str = Field("", max_length=32)


@router.post("/api/v1/internal/mail/relay-threads", tags=["Internal"])
async def mail_relay_threads(
    req: _RelayThreadsReq,
    x_internal_key: str | None = Header(None, alias="X-Internal-Key"),
    db: AsyncSession = Depends(get_db),
):
    """Bot-only: the threads a reply could be naming, newest first.

    This is what makes the refusal affordable. A reply that names no thread
    is refused rather than guessed, and the cost of that refusal is one tap
    -- but only because this exists to tap (#430: a guard is judged by what
    its refusal costs).

    POST rather than GET: the Discord id is personal data and does not belong
    in a query string or an access log, and this matches the internal-key,
    server-side-actor-resolution shape of the two routes beside it (#545).
    The caller forwards only the Discord id; the player is resolved here from
    `players.discord_id`, which is UNIQUE (sql/008:16).

    Ordering here is PRESENTATION only. The player names the thread by
    tapping it, so nothing in this list can decide what gets answered --
    which is exactly the property the deleted recency branch did not have."""
    expected = _BOUND.get("internal_key")
    expected = expected() if callable(expected) else expected
    if not expected or x_internal_key != expected:
        raise HTTPException(status_code=403, detail="Invalid internal key")
    did = (req.discord_id or "").strip()
    if not did:
        raise HTTPException(status_code=400, detail="discord_id_required")

    me = (await db.execute(text(
        "SELECT id, steam_id FROM players WHERE discord_id = :d"
    ), {"d": did})).mappings().first()
    if me is None:
        raise HTTPException(status_code=404, detail="not_linked")

    rows = (await db.execute(text(_RELAY_THREADS_SQL),
                             {"s": me["steam_id"],
                              "pid": str(me["id"])})).mappings().all()
    safe = _need("discord_safe")
    return {"older": len(rows) > RELAY_THREADS_SHOWN, "threads": [{
        "relay_code": r["relay_code"],
        # For a bot that does not read *_raw, as in the replied_to block.
        "subject": safe(r["subject"] or "", RELAY_SUBJECT_MAX),
        "sender_name": older_bot_name(r["sender_name"] or ""),
        # BOT-TEXT-ESCAPE-1: raw (see the replied_to block).
        "subject_raw": str(r["subject"] or "")[:RELAY_RAW_MAX],
        "sender_name_raw": str(r["sender_name"] or "")[:RELAY_RAW_MAX],
        "created_at": r["created_at"].isoformat() if r["created_at"] else "",
    } for r in rows[:RELAY_THREADS_SHOWN]]}


# ── Relay preference, read and written by the bot's /mail relay command ───

# Turning the relay OFF withdraws what is still queued. Defined here and used
# from BOTH toggle sites -- this route and the client's mail-settings PUT in
# main.py -- because the same statement written out twice in two files is the
# drift this project has already paid for (#329/#341).
#
# Undelivered only: a DM already sent is out, and the row has to survive so
# the code in that DM still resolves. Cancelling rather than deleting is the
# same reasoning as the mail-delete path.
#
# Keyed on relay_code, not mail_id (v1.41.0 beta round 2, finding 6): a queued
# relay row whose mail has been purged is a tombstone with mail_id NULL, and
# it is still this player's queued mail, so it is withdrawn with the rest.
RELAY_OFF_CANCEL_SQL = (
    "UPDATE pending_dms SET cancelled_at = NOW(),"
    "       claim_id = NULL, claim_until = NULL"
    " WHERE steam_id = :sid AND relay_code IS NOT NULL"
    "   AND delivered_at IS NULL AND cancelled_at IS NULL")
# MDPL R4, one lock order on pending_dms (main._ERASE_RELAY_DMS_LOCK_SQL says
# why): the OFF edge takes the rows it cancels in one statement, in id order,
# before it writes any of them; FOR NO KEY UPDATE, the lock its UPDATE takes.
# No row joins the set before the UPDATE: a send to this player holds FOR KEY
# SHARE on their players row, which both callers lock FOR UPDATE first (the
# OFF edge's gate, RELAY_OFF_GATE_BY_DISCORD_SQL / RELAY_OFF_GATE_BY_ID_SQL).
RELAY_OFF_LOCK_SQL = (
    "SELECT id FROM pending_dms"
    " WHERE steam_id = :sid AND relay_code IS NOT NULL"
    "   AND delivered_at IS NULL AND cancelled_at IS NULL"
    " ORDER BY id FOR NO KEY UPDATE")

# The OFF edge's row lock (v1.41.0 beta round 3, finding 19). A send holds
# FOR KEY SHARE on each recipient's players row from its envelope fan-out
# (main._MAIL_FANOUT_SQL) until it commits, and queues its relay rows
# (_RELAY_FANOUT_SQL) later in that same transaction, reading
# mail_discord_relay as it does. The toggle's UPDATE of that non-key column
# takes FOR NO KEY UPDATE, which does not conflict with FOR KEY SHARE. So
# without this lock a send could read the relay as still on, queue a row
# the off-sweep above could not see yet, and commit it after the sweep: a
# live relay row for a player whose relay is off, sent once it is turned
# back on.
#
# FOR UPDATE is the only row-lock mode that conflicts with FOR KEY SHARE,
# which makes it the weakest mode that does this job (#202's rule, applied
# to what this lock has to wait for; the conflict table was checked on
# PostgreSQL 16 for this change). Taken on the OFF edge only, as its own
# statement, before the preference write and before the sweep:
#   a send locked the row first -> the toggle waits for that send to
#     commit, and the sweep, a later statement, sees its relay row and
#     cancels it
#   the toggle locked it first  -> the send's envelope fan-out waits for
#     the toggle to commit, and the relay statement after it reads the
#     relay as off
# Taken first, so the toggle holds no row lock of its own while it waits.
# The cost is the one #202 warns of, accepted here for three statements:
# while the toggle holds it, an FK insert that references this player's
# row waits too. The ON edge takes no lock: a send that reads a stale
# "off" queues nothing, which is the safe way round.
#
# What this covers: relay rows queued by a transaction that holds the
# envelope's FOR KEY SHARE on the recipient. _mail_finish_send is the one
# producer of relay rows and runs _MAIL_FANOUT_SQL before queue_mail_relay;
# a producer that does not hold that lock is not covered by this gate.
RELAY_OFF_GATE_BY_DISCORD_SQL = (
    "SELECT steam_id FROM players WHERE discord_id = :d FOR UPDATE")
RELAY_OFF_GATE_BY_ID_SQL = (
    "SELECT steam_id FROM players WHERE id = :me FOR UPDATE")


class _RelayPrefReq(BaseModel):
    discord_id: str = Field("", max_length=32)
    enabled: bool = True


@router.post("/api/v1/internal/mail/relay-pref", tags=["Internal"])
async def mail_relay_pref(
    req: _RelayPrefReq,
    x_internal_key: str | None = Header(None, alias="X-Internal-Key"),
    db: AsyncSession = Depends(get_db),
):
    """Bot-only: `/mail relay on|off`. Same server-side actor resolution as
    the reply route. This exists so a 1.40.3 player can turn the relay off
    today, without waiting for the 1.41.0 client's Mail settings row."""
    expected = _BOUND.get("internal_key")
    expected = expected() if callable(expected) else expected
    if not expected or x_internal_key != expected:
        raise HTTPException(status_code=403, detail="Invalid internal key")
    did = (req.discord_id or "").strip()
    if not did:
        raise HTTPException(status_code=400, detail="discord_id_required")
    if not req.enabled:
        # The row lock first, before the preference write and the sweep
        # (finding 19; RELAY_OFF_GATE_BY_DISCORD_SQL says why). Its row is
        # not used: an unlinked id locks nothing, and the UPDATE below
        # answers not_linked exactly as it did.
        await db.execute(text(RELAY_OFF_GATE_BY_DISCORD_SQL), {"d": did})
    row = (await db.execute(text(
        "UPDATE players SET mail_discord_relay = :v WHERE discord_id = :d"
        " RETURNING steam_id"
    ), {"v": bool(req.enabled), "d": did})).first()
    if row is None:
        raise HTTPException(status_code=404, detail="not_linked")
    withdrawn = 0
    if not req.enabled:
        # The preference alone only ever governed rows the fan-out had yet
        # to create. Anything already queued was still DMed.
        await db.execute(text(RELAY_OFF_LOCK_SQL), {"sid": row[0]})
        withdrawn = (await db.execute(
            text(RELAY_OFF_CANCEL_SQL), {"sid": row[0]})).rowcount or 0
    await db.commit()
    return {"discord_relay": bool(req.enabled), "withdrawn": withdrawn}

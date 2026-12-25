"""Redaction for client log text: the credential rule, and the ping map rule.

THE CREDENTIAL RULE REMOVES
  ROUNDS' own Steam runtime writes the first web-API ticket delivered to its
  callback into the Unity log as "Steam Login success. Session Ticket: <hex>".
  The mod requests its own ticket for POST /api/v1/auth/steam, so that hex can
  be the very credential the endpoint exchanges for a session, and the line
  rides every bundle the client sends: the bug report's attachment and the
  automatic post-match upload.

  The rule replaces the VALUE after "Session Ticket:" -- a run of 32 or more
  hexadecimal characters, either case, starting after any spaces or tabs that
  follow the colon and ending where the hex ends (in the game's line, the end of
  the line) -- with a fixed marker:

      [redacted len=<number of hex characters> sha256=<first 8 hex of SHA-256>]

  the digest taken over the value's UTF-8 bytes exactly as logged. The label and
  the whitespace before the value stay; nothing after the value is touched.
  The marker is byte-identical to the client's own redaction of the same line
  (the v1.41.0 client lane's LogScrub pass 0), so a log redacted by either layer
  reads the same, and 32 bits of a digest tell two logs' tickets apart without
  giving one back.

THE PING MAP RULE REMOVES
  The mod logs each completed region sweep as
      [REGION-PINGS] n=15 ok=14 ms=1234 aborted=false map={us:42,eu:97,...} ...
  and the player is told that the measured pings are kept for at most one hour.
  A stored log is kept longer. The rule replaces what stands between the braces
  with the number of regions it held:
      map={14 regions}
  Everything before and after it stays, so the line still says how many regions
  were asked, how many answered and how long the sweep took. It is applied by
  the same functions, behind the credential rule: a caller of
  redact_credentials() has both. The counts these functions return are tickets
  alone. A map with no closing brace (the log ended inside the line) is
  replaced in the same way. An empty map is left as it is.

  A log over its size limit is cut by the client before it is sent: it keeps a
  head and a tail, with a line "[LOG-CAP] omitted bytes ..." between them. Up
  to v1.41.0 the tail begins at any character, so the first line behind that
  mark can be the rest of a sweep line, without its label:
      97,asia:210,jp:180} rev=2
  In that one line, directly behind a complete mark, the pings are replaced
  wherever the cut fell: "3 regions} rev=2". The number counts the regions of
  the piece, one whose ping was itself cut in two included. What makes the line
  the rest of a sweep line and no other: all of it up to the closing brace has
  the sweep's own form, and behind the brace stands the word the sweep writes
  next (deadline=true, err=, errs= or rev=; a map with a region in it always
  has its rev=).

WHAT IT DOES NOT DO
  Nothing else is altered: a text with neither comes back as the SAME object,
  byte-identical, and a text with tickets or maps differs only inside the
  replaced values. A map without its [REGION-PINGS] label is recognised only
  directly behind a complete [LOG-CAP] line, and there only with its closing
  brace and the word behind it: not where a person pasted a part of a line, nor
  where some other tool cut the log. Of a map longer than _MAP_RUN_MAX
  characters only that many are replaced; the mod sweeps at most 24 regions,
  about 260 characters.
  A run of 31 hex characters is not a ticket. The label is matched
  exactly as the game writes it, behind anything (a log-level tag, a
  timestamp); the hex in either case. A value already in marker form carries no
  hex run, so a second pass is a no-op.

THE RULE RUNS BEFORE ANY CUT
  Every reader that shortens a text (a length clamp, a head or tail window, a
  snippet) applies the rule to the text as it has it FIRST. A cut made before
  the rule can drop a ticket's label and keep its value, or keep a head of the
  value shorter than 32 characters; either way the rule no longer recognises
  what is left, and what is left is part of the credential. A reader that gets
  its text in pieces uses settled_length() below to apply the rule to each
  piece as it arrives without splitting a ticket between two pieces.

WHY IT IS ITS OWN MODULE, STANDARD LIBRARY ONLY
  Three kinds of reader load this file: the api (every receive path and every
  read-back door of stored log text), a filter the ops wrapper can pipe a stored
  bundle through inside the api container (`python log_redaction.py`, stdin to
  stdout), and the local evidence tools that scan or scrub pins and lane folders,
  which load it by path. One file keeps the three from drifting into three rules.
"""
from __future__ import annotations

# Aliased to names no other api module binds. The route-manifest gate
# (backend/tests/test_route_manifest_net_seat.py) resolves a bare name in EVERY
# api module and folds every match into a route's fingerprint, so a plain
# `import re` here would enter every route that names `re` anywhere and move
# some two hundred fingerprints that do not depend on this file.
import codecs as _lr_codecs
import hashlib as _lr_hashlib
import re as _lr_re
import sys as _lr_sys

# THE RULE, stated once. Group 1 is kept (the label and the whitespace after
# its colon); group 2 is the value. The hex class names both cases itself, so
# no flag is needed, and NO FLAG IS WANTED: the label is matched exactly as the
# game writes it, which is what keeps it a literal prefix the engine can search
# for at memory speed. With re.IGNORECASE the same scan of a 12 MB bundle with
# no ticket in it took ~250 ms, one uninterrupted scan holding the GIL on an api
# that runs one worker by design (#125).
TICKET_PATTERN = r"(Session Ticket:[ \t]*)([0-9A-Fa-f]{32,})"
TICKET_RE = _lr_re.compile(TICKET_PATTERN)
_TICKET_RE_BYTES = _lr_re.compile(TICKET_PATTERN.encode("ascii"))

MARKER_FORMAT = "[redacted len={length} sha256={digest8}]"

# THE PING MAP RULE. The label, one to eight `key=value` words, the opening
# brace (all kept), then the map's content; the lookahead asks that the content
# begin as a map does (a region code, a colon, a digit), so the marker itself,
# an empty map and any other text in braces do not match. The pattern begins
# with a literal, and every repetition in it has an upper bound, so one
# label costs at most a fixed number of steps whatever follows it: the scan is
# linear in the length of the text. The closing brace is not part of the match,
# so a map cut before it is replaced as well. No character class here holds a
# "[" or a capital letter: a ticket and a map never overlap.
_MAP_LABEL = "[REGION-PINGS]"
_MAP_RUN_MAX = 1024
_MAP_WORDS = r"\[REGION-PINGS\](?: [a-z_]{1,16}=[a-z0-9-]{1,16})"
_MAP_RE = _lr_re.compile(
    _MAP_WORDS + r"{1,8} map=\{(?=[a-z]{1,8}:[0-9])[a-z0-9:,]{1,%d}" % _MAP_RUN_MAX)
# The unfinished end of such a line in a text that is still arriving: the label
# and any beginning of what _MAP_RE asks behind it, running to the very end.
_UNSETTLED_MAP_RE = _lr_re.compile(
    _MAP_WORDS + r"{0,8}(?: [a-z_]{0,16}| [a-z_]{1,16}=[a-z0-9-]{0,16}| map=\{[a-z0-9:,]{0,%d})?\Z" % _MAP_RUN_MAX)

# THE REST OF A SWEEP LINE BEHIND THE CLIENT'S CUT MARK. _CAP_LINE is the whole
# mark line as LogBundleCore.CapMarkerLine writes it. The line behind it is
# read as one of two: cut in front of the map (_CAP_HEAD: any end of
# "[REGION-PINGS] n=15 ok=3 ms=1234 aborted=false map={" that has lost its
# first character, then whole pairs), or cut inside the map (the end of a pair
# or none, then whole pairs; (?!\}) asks for at least one character). Either way
# _CAP_NEXT must follow. The same two bounds hold as above: a literal first,
# and an upper bound on every repetition. A match is shorter than _CAP_REST
# characters behind the mark line, the look at the next word included.
_CAP_LABEL = "[LOG-CAP]"
_CAP_REST = 800
_CAP_LINE = (r"\[LOG-CAP\] omitted bytes N to N \(N bytes\) of a N-byte file; "
             r"kept the first N and the last N bytes \(cap N\)\r?\n").replace("N", "[0-9]{1,12}")
_CAP_HEAD = (r"(?:(?:(?:(?:(?:R?E?G?I?O?N?-?P?I?N?G?S?\])? ?n?=)?[0-9]{0,16} ?o?k?=)?"
             r"[0-9]{0,16} ?m?s?=)?[0-9]{0,16} ?a?b?o?r?t?e?d?=)?f?a?l?s?e? ?m?a?p?=?\{")
_CAP_PAIR = r"[a-z]{1,8}:[0-9]{1,6}"
_CAP_NEXT = r"(?=\} (?:deadline=true|errs?=|rev=[0-9]))"
_CAP_RE = _lr_re.compile(
    "(" + _CAP_LINE + ")(?:(" + _CAP_HEAD + ")(" + _CAP_PAIR + "(?:," + _CAP_PAIR + "){0,40})"
    r"|(?!\})((?:(?:[a-z]{0,8}:)?[0-9]{1,6})?(?:," + _CAP_PAIR + "){0,40}))" + _CAP_NEXT)
# What waits for more text: a mark line that has not ended (the longest has
# under 200 characters behind its label), or the line behind one.
_UNSETTLED_CAP_RE = _lr_re.compile(r"\[LOG-CAP\][^\n]{0,200}(?:\n[^\n]{0,%d})?\Z" % _CAP_REST)


def redact_region_ping_maps(text):
    """The text with the content of every region ping map replaced by its
    number of regions, the rest of one behind the client's cut mark included;
    the same object when there is none (None and "" too)."""
    if not text:
        return text
    replaced = False

    def _count(m):
        nonlocal replaced
        replaced = True
        head, _brace, content = m.group(0).partition("{")
        return "%s{%d regions" % (head, content.count(":"))

    def _count_rest(m):
        nonlocal replaced
        replaced = True
        mark, head, whole_map, rest = m.groups()
        pings = [p for p in (whole_map or rest).split(",") if p]
        return "%s%s%d regions" % (mark, head or "", len(pings))

    out = text
    if _MAP_LABEL in text:
        out = _MAP_RE.sub(_count, out)
    if _CAP_LABEL in text:
        out = _CAP_RE.sub(_count_rest, out)
    return out if replaced else text


def ticket_marker(value: str) -> str:
    """The marker for one ticket value: its length and the first 8 hex digits
    of the SHA-256 of its UTF-8 bytes."""
    digest8 = _lr_hashlib.sha256(value.encode("utf-8")).hexdigest()[:8]
    return MARKER_FORMAT.format(length=len(value), digest8=digest8)


def redact_credentials_counted(text):
    """(redacted text, number of tickets replaced). Both rules are applied and
    the number counts tickets alone. A falsy input (None, "") and a text with
    neither a ticket nor a ping map come back as the same object with 0."""
    if not text:
        return text, 0
    replaced = 0

    def _marker(m):
        nonlocal replaced
        replaced += 1
        return m.group(1) + ticket_marker(m.group(2))

    out = TICKET_RE.sub(_marker, text)
    return redact_region_ping_maps(out if replaced else text), replaced


def redact_credentials(text):
    """The text with every ticket value replaced by its marker and every region
    ping map by its number of regions (see above)."""
    return redact_credentials_counted(text)[0]


# The unfinished end of a text that is still arriving: the label, the spaces
# and tabs after it and any hex after those, running to the very end. The next
# piece can still complete it into a ticket, or lengthen a value that already
# counts as one.
_UNSETTLED_TAIL_RE = _lr_re.compile(r"Session Ticket:[ \t]*[0-9A-Fa-f]*\Z")
_LABEL = "Session Ticket:"


def _settled_map_length(text: str) -> int:
    """settled_length for the ping map rule alone, its two patterns. A match of
    either holds one "[", its own first character, so only the LAST label of a
    kind can be unfinished; the earlier of the two is the answer. A label is
    held back with less than 1400 characters behind it. Behind [LOG-CAP] any
    line waits for its end, a sweep line or not: that holds back more than the
    rule needs, never less."""
    held = len(text)
    for label, unfinished in ((_MAP_LABEL, _UNSETTLED_MAP_RE), (_CAP_LABEL, _UNSETTLED_CAP_RE)):
        start = text.rfind(label)
        if start >= 0 and unfinished.match(text, start):
            held = min(held, start)
        for n in range(min(len(label) - 1, len(text)), 0, -1):
            if text.endswith(label[:n]):
                held = min(held, len(text) - n)
                break
    return held


def settled_length(text: str) -> int:
    """How many leading characters of `text` both rules can be applied to NOW,
    when more text may still follow it: the smaller of the two rules' answers.
    What follows is the credential rule's; the ping map rule's is above, with
    "[" in the place of the "S". The smaller index cuts no match of the other
    rule: a ticket holds no "[", and a map's line, or the rest of one with the
    cut mark before it, holds no capital "S" but the one in its label, which
    "]" follows.

    For any continuation, redact_credentials(text[:n]) followed by the rule over
    text[n:] + the continuation equals the rule over the whole. The part held
    back is an unfinished end: the label with its spaces/tabs and any hex after
    them running to the end, or the first characters of the label itself. No
    match can straddle the returned index. When something is held back, the
    index is the label's capital "S", and a match holds that character only as
    its own first one. When nothing is held back, a match running on into the
    next piece would begin with an unfinished end, which would have been held
    back. A reader that applies the rule to a stream (a bundle read in pieces,
    then cut to a window) redacts each settled prefix and carries the rest into
    the next piece.
    """
    if not text:
        return 0
    m = _UNSETTLED_TAIL_RE.search(text)
    maps = _settled_map_length(text)
    if m:
        return min(m.start(), maps)
    for n in range(min(len(_LABEL) - 1, len(text)), 0, -1):
        if text.endswith(_LABEL[:n]):
            return min(len(text) - n, maps)
    return maps


def count_credentials(text) -> int:
    """How many ticket values a text carries (0 for None or "")."""
    if not text:
        return 0
    return sum(1 for _ in TICKET_RE.finditer(text))


def count_credentials_bytes(data: bytes) -> int:
    """How many ticket values a file's bytes carry, whatever its text encoding.

    One scan of the bytes finds a ticket in UTF-8, ASCII or any single-byte
    encoding. A file holding NUL bytes is also read as UTF-16LE at BOTH byte
    alignments: text written by a tool that defaults to UTF-16, or a wide string
    inside a binary, can start at an odd offset, and a single view from byte 0
    reads every such string as noise. A given ticket is visible in exactly one
    of the three views, so the counts add.
    """
    if not data:
        return 0
    total = sum(1 for _ in _TICKET_RE_BYTES.finditer(data))
    if b"\x00" in data:
        for start in (0, 1):
            total += count_credentials(data[start:].decode("utf-16-le", "ignore"))
    return total


def redact_credentials_bytes(data: bytes):
    """(bytes, number of tickets replaced) for a whole file, both rules applied.
    A UTF-16 file with a byte order mark is rewritten in its own encoding with
    its own mark; anything else is read as UTF-8 with every undecodable byte
    carried through unchanged, so the only bytes that move are the replaced
    values. A file with nothing to replace comes back as the same object."""
    if not data:
        return data, 0
    for bom, codec in ((_lr_codecs.BOM_UTF16_LE, "utf-16-le"), (_lr_codecs.BOM_UTF16_BE, "utf-16-be")):
        if data.startswith(bom):
            try:
                text = data[len(bom):].decode(codec)
            except UnicodeDecodeError:
                break   # not really UTF-16: fall through to the byte view
            out, replaced = redact_credentials_counted(text)
            if out is text:
                return data, 0
            return bom + out.encode(codec), replaced
    text = data.decode("utf-8", "surrogateescape")
    out, replaced = redact_credentials_counted(text)
    if out is text:
        return data, 0
    return out.encode("utf-8", "surrogateescape"), replaced


def _filter_stdin_to_stdout() -> int:
    """`python log_redaction.py`: redact stdin onto stdout. The count goes to
    stderr, so a caller gets a positive signal without it mixing into the text."""
    data = _lr_sys.stdin.buffer.read()
    out, replaced = redact_credentials_bytes(data)
    _lr_sys.stdout.buffer.write(out)
    _lr_sys.stdout.buffer.flush()
    print(f"[log_redaction] credentials redacted: {replaced}", file=_lr_sys.stderr)
    return 0


if __name__ == "__main__":
    _lr_sys.exit(_filter_stdin_to_stdout())

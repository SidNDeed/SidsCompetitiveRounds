"""The server's log text mask: network addresses and chat message text.

mask_log_text(text, kind) takes the whole decoded text of a log and returns a
MaskResult: .text is the masked text, .counts holds six integer counts (keys:
COUNT_KEYS) and .revision is MASK_REVISION. It keeps no state between calls.

WIRING
Nothing in the server calls this module yet; wiring it in is a later slice.
That slice masks the whole decoded text once, before any truncation, and
compresses only the masked result; it stores the counts and the revision with
the text, and never passes stored text through the mask again at the same
revision.

KINDS
"bundle" (the default) is for log uploads and ordinary reports: addresses and
chat text are masked. "chat_evidence" is only for the evidence of a chat
report: addresses are masked and chat text stays. Any other kind behaves as
"bundle".

ADDRESSES (every kind)
- A run is a maximal stretch of the characters 0-9, a-f, A-F, x, X, colon and
  dot. Each run is scanned on its own; a run with fewer than two colons and
  fewer than three dots holds no address and is passed over.
- An address may begin at any hex digit of a run, or at a colon followed by a
  colon (can_start), and may end at any character of the run: no neighbouring
  character hides it, a digit included (place_ends).
- IPv4: four dotted parts, each read by the standard rule: decimal when it
  begins with 1-9, octal behind a leading 0 (an 8 or 9 then ends the part),
  hexadecimal behind a single leading 0 and an x; each at most 255
  (part_ends, parse_ipv4). Leading zeros of any length are read. The first
  part may begin at any of its digits and the last may end behind any of its
  digits that leaves it valid, so a part that overflows when read to its end
  does not hide a shorter valid part before it. An address written in fewer
  than four parts is not read (see STATED LIMITS).
- IPv6: what ipaddress.IPv6Address accepts, the bare double colon included
  (parse_ipv6).
- A zone right behind an IPv6 label ("%" and ASCII letters, digits, "_" or
  "-") is dropped with it, whatever its length, but it ends where the next
  address of the line begins (zone_end): which characters the addresses cover
  is decided first, so a zone never takes another address's characters.
- M12 (a), the choice (choose_parses): of the sets of addresses of one run
  that do not overlap each other, the set that covers the most characters of
  the run is taken. On equal coverage, the set with fewer addresses whose
  first character directly follows a Unicode letter, a Unicode digit or "_"
  (follows_word) is taken, and if that does not decide, the set whose first
  address that differs begins further left.
- M12 (b), the backstop (run_spans): a stretch that lies inside some address
  but outside every taken one and holds a letter or a digit (readable_char)
  is covered by the label beside it (the one on its left, else the one on its
  right), whose span grows over the stretch; the counts do not grow. Other
  colons and dots outside every taken address stay.
- M12 (c), the work on one run of n characters is linear in n. IPv6 looks at
  most MAX_IPV6_CHARS characters ahead of a place. An IPv4 part is read until
  its value passes 255, so at most three digits behind its leading zeros, and
  a run of zeros is read once: a start on a zero that follows a zero is not
  tried (unless an x follows it), since the start on the zero before it gives
  the same address one character longer, and inside a leading run of zeros
  the last part offers only the run's end. Every address so left out lies
  inside one that is offered, so the backstop still covers its characters.
- Memory: a run of n characters holds four tables of n machine integers
  (choose_parses); the addresses of a place are read when the choice reaches
  it and dropped after. The masked text is written into one list of pieces
  and joined once.
- The label is addr-N, N counting distinct addresses in order of first
  appearance in this text; an IPv4-mapped IPv6 address shares the label of its
  IPv4 address. Brackets, ports and other text beside an address stay, unless
  M12 (b) covers them.
- An IPv4 address stays only inside the version field of one of two exact
  line templates, each matched from the line's start to its end
  (version_field):
    the loader's load-entry line for a plugin,
      "[Info   :   BepInEx] Loading [<name> <version>]";
    this mod's banner (plugin/Plugin.cs:1389),
      "[Info   :Competitive ROUNDS] Competitive ROUNDS v<version> initializing (consent=<value>)...".
  <version> is two to four decimal parts, each 0 or without a leading zero
  and at most 2147483647 (the range of a System.Version part). Everywhere
  else, text that parses as an address is masked, a four-part version number
  included.
  The client's build-property line ("[BUILD-PROP] staged cr_build=...",
  plugin/PeerBuild.cs:90) is not a template: its version is the mod's own,
  which has three parts, and a form of fewer than four parts is never masked
  (STATED LIMITS), so that line keeps its version without one.

CHAT TEXT (kind "bundle")
- Records are split on CRLF, LF and a lone CR. A record starts at a line in
  the strict form of the loader's own lines, at a section header in the
  producer's full form, or at a gap mark in its full form (is_record_start).
- On a line that holds a marker of chat_forms(), the text behind the first
  marker on the line becomes "<chat out, N chars, L lines removed>" or
  "<chat in, N chars, L lines removed>", and every following line is removed
  until the next record start. N counts the characters (code points) of the
  message and of the removed lines, without line ends (char_count); L counts
  the removed lines, and so does lines_dropped.
- The client writes these marks (plugin/LogBundleCore.cs):
    the gap mark "[LOG-CAP] omitted bytes ..." (CapMarkerLine, lines 211-215,
      written on its own line between a file's head and tail, lines 73-75);
    "===== BepInEx LogOutput-prev.log [<path>]  (<n> chars, cap <n>) ====="
      (line 354);
    "===== BepInEx LogOutput.log [<path>]  (<n> chars, cap <n>) =====" (358);
    "===== Unity Player.log [<path>]  (<n> chars, cap <n>) =====" (361);
    "===== audio self-check (at submit) =====" (364).
  <n> is digits with group separators. A line that only begins like a header
  is not one: it is chat text when it follows a chat line.
  The first two headers open sections in the loader's form
  (is_loader_section); a text before any header counts as such a section, so
  a bundle of an older client that lacks some sections is read the same way.
- The gap rule (opens_gap): behind a gap mark in any section, and behind the
  header of a section in the loader's form, every line that is not a record
  start is removed, up to the first line that is one. lines_dropped counts
  these lines, and chat_unknown counts the blocks removed this way. In the
  Unity section the tail behind a gap mark is withheld this way; the lines
  behind its header are kept with their addresses masked. The chat rule above
  applies in every section.
- Every kept line keeps its own line end. When a removal reaches the end of a
  text that has no final line end, the line before it gets none either.
- Input that looks like a note or a label is ordinary text: its chat body is
  removed and counted, and an address beside a label-shaped word is masked.
  The tests check that a second pass over masked output brings back none of
  the removed strings they name.

STATED LIMITS
- A host name that holds no address text stays.
- An address written in fewer than four parts stays, as one bare integer
  stays: masking those forms would mask every version and every decimal
  number in the log.
- An address split across two lines, neither half of which is an address,
  stays.
- A message line with the exact shape of a record start ends the removal.
- A typed message that itself holds a line break followed by text in the
  exact form of a record start cannot be told from a real record: the lines
  after such a break are kept.
- A line that matches one of the two exempt templates from its start to its
  end keeps the text of its version field, a four-part decimal text included.
  A typed message can form such a line only through the limit above.
- A gap mark of an older client that this module does not recognise opens no
  gap: the lines after it are kept, unless they follow a chat record.
- Chat text written by a line form that chat_forms() does not list stays.
Session tickets, home paths and Discord ids are other code's job.
"""

import ipaddress as _ltm_ipaddress
import re as _ltm_re
from array import array as _ltm_array
from dataclasses import dataclass as _ltm_dataclass
from typing import (Dict as _ltm_Dict, Iterator as _ltm_Iterator, List as _ltm_List,
                    Optional as _ltm_Optional, Sequence as _ltm_Sequence, Tuple as _ltm_Tuple)

MASK_REVISION = 3

# The keys of MaskResult.counts, in this order.
COUNT_KEYS = ("addr_occurrences", "addr_distinct", "chat_out", "chat_in",
              "chat_unknown", "lines_dropped")

# The longest text form of an IPv6 address (six groups and a dotted quad).
MAX_IPV6_CHARS = 45

# The client's cut mark line: plugin/LogBundleCore.cs lines 37 and 211-215.
_CAP_LINE_RE = _ltm_re.compile(
    r"\[LOG-CAP\] omitted bytes [0-9]+ to [0-9]+ \([0-9]+ bytes\) of a [0-9]+-byte file; "
    r"kept the first [0-9]+ and the last [0-9]+ bytes \(cap [0-9]+\)")

# The bundle's section headers in the producer's full form:
# plugin/LogBundleCore.cs lines 354, 358, 361 (the sizes are written with N0,
# digits with the group separator of the client's culture) and 364.
_SIZE_FIELD = r"[0-9]+(?:[,.'  ’ ][0-9]+)*"
_SECTION_RE = _ltm_re.compile(
    r"===== (?:BepInEx LogOutput-prev\.log|BepInEx LogOutput\.log|Unity Player\.log) "
    r"\[.*\]  \(" + _SIZE_FIELD + r" chars, cap " + _SIZE_FIELD + r"\) =====")
_SECTION_MARK = "===== "
_AUDIO_SECTION = "===== audio self-check (at submit) ====="
# The headers of the sections in the loader's form (lines 354 and 358).
_LOADER_SECTION_STARTS = ("===== BepInEx LogOutput-prev.log [", "===== BepInEx LogOutput.log [")

# The loader's line form: "[" level padded to 7 ":" source right-aligned to 10 "] ".
_LEVELS = tuple(level.ljust(7) for level in
                ("Fatal", "Error", "Warning", "Message", "Info", "Debug"))
_MAX_SOURCE_CHARS = 128

# The two exempt templates (version_field), each matched whole.
_LTM_VERSION = r"(?P<v>(?:0|[1-9][0-9]{0,9})(?:\.(?:0|[1-9][0-9]{0,9})){1,3})"
_LOAD_ENTRY_RE = _ltm_re.compile(
    r"\[Info   :   BepInEx\] Loading \[[^\[\]\r\n]+ " + _LTM_VERSION + r"\]")
_MOD_BANNER_RE = _ltm_re.compile(
    r"\[Info   :Competitive ROUNDS\] Competitive ROUNDS v" + _LTM_VERSION
    + r" initializing \(consent=[^\r\n]*\)\.\.\.")
_EXEMPT_LINE_START = "[Info   :"
_MAX_VERSION_PART = 2147483647

_EOL_RE = _ltm_re.compile(r"\r\n?|\n")
_RUN_RE = _ltm_re.compile(r"[0-9A-Fa-fxX:.]+")
_ZONE_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-")
# The run characters that are not letters or digits (M12 (b)).
_SEPARATORS = frozenset(".:")
# The shortest address text (the bare double colon).
_MIN_ADDRESS_CHARS = 2
_HEX_DIGITS = frozenset("0123456789abcdefABCDEF")
_DECIMAL_DIGITS = frozenset("0123456789")
_OCTAL_DIGITS = frozenset("01234567")
_NO_ENDS: _ltm_Tuple[int, ...] = ()

# The first 12 bytes of an IPv4-mapped IPv6 address.
_MAPPED_PREFIX = bytes(10) + b"\xff\xff"


@_ltm_dataclass(frozen=True)
class MaskResult:
    """The masked text, the counts (keys: COUNT_KEYS) and the mask revision."""
    text: str
    counts: _ltm_Dict[str, int]
    revision: int


class _Held:
    """A chat line (direction "out" or "in"), or a block behind a gap mark or
    section header (direction None), whose following lines are being removed.
    For a block, own_end is the line end of the mark line before it."""
    __slots__ = ("start", "head", "direction", "chars", "lines", "own_end", "last_removed")

    def __init__(self, start: int, head: str, direction: _ltm_Optional[str], chars: int,
                 own_end: str) -> None:
        self.start = start
        self.head = head
        self.direction = direction
        self.chars = chars
        self.lines = 0
        self.own_end = own_end
        self.last_removed: _ltm_Optional[str] = None


# ---- the rules, one small module-level function each ----------------------

def masks_chat(kind: str) -> bool:
    """The kind rule: chat text is masked for every kind but "chat_evidence"."""
    return kind != "chat_evidence"


def chat_forms() -> _ltm_Tuple[_ltm_Tuple[str, str], ...]:
    """The chat form table: (marker, direction) for each client line form that
    writes message text behind its marker. The size-only form
    "[CHAT] -> sent (<n>B)" (plugin/ChatClient.cs:579) is not listed."""
    return (
        # plugin/ChatClient.cs:310, "[CHAT] queued: {message}"
        ("[CHAT] queued: ", "out"),
        # plugin/ChatClient.cs:515, "[CHAT] <- {text}"
        ("[CHAT] <- ", "in"),
        # plugin/CompetitiveUI.cs:7976, "[CHAT] -> sent: {text}"
        ("[CHAT] -> sent: ", "out"),
    )


def find_chat_form(line: str) -> _ltm_Optional[_ltm_Tuple[int, str]]:
    """Where the body begins and its direction, for the marker of
    chat_forms() that comes first on the line; None when the line holds no
    marker."""
    best: _ltm_Optional[_ltm_Tuple[int, int, str]] = None
    for marker, direction in chat_forms():
        at = line.find(marker)
        if at >= 0 and (best is None or at < best[0]):
            best = (at, at + len(marker), direction)
    if best is None:
        return None
    return best[1], best[2]


def char_count(text: str) -> int:
    """The character count of a note: code points, not bytes or UTF-16 units."""
    return len(text)


def chat_note(direction: str, chars: int, lines: int) -> str:
    """The note that replaces a chat body."""
    return "<chat " + direction + ", " + str(chars) + " chars, " + str(lines) + " lines removed>"


def loader_prefix(line: str) -> _ltm_Optional[_ltm_Tuple[str, int]]:
    """(source without padding, offset of the message) for a line in the
    strict form of the loader's own lines, or None."""
    if len(line) < 21 or line[0] != "[" or line[8] != ":" or line[1:8] not in _LEVELS:
        return None
    close = line.find("]", 9, 9 + _MAX_SOURCE_CHARS + 1)
    if close < 0 or not line.startswith(" ", close + 1):
        return None
    source = line[9:close]
    if len(source) < 10 or source[-1] == " ":
        return None
    if len(source) > 10 and source[0] == " ":
        return None
    return source.lstrip(" "), close + 2


def is_loader_line(line: str) -> bool:
    """A line in the strict form of the loader's own lines."""
    return loader_prefix(line) is not None


def is_section_header(line: str) -> bool:
    """A section header of the client's bundle, in the producer's full form:
    its name, the path in brackets and both size fields."""
    if not line.startswith(_SECTION_MARK):
        return False
    return line == _AUDIO_SECTION or _SECTION_RE.fullmatch(line) is not None


def is_loader_section(header: str) -> bool:
    """The section rule: true for a section header whose section holds the
    loader's own log (the current one or the previous one)."""
    return any(header.startswith(start) for start in _LOADER_SECTION_STARTS)


def is_cap_mark(line: str) -> bool:
    """The client's cut mark line, in its exact form."""
    return _CAP_LINE_RE.fullmatch(line) is not None


def is_record_start(line: str) -> bool:
    """The record start rule: a loader line, a section header or a cut mark,
    each in its strict form. An empty line is not a record start."""
    return is_loader_line(line) or is_section_header(line) or is_cap_mark(line)


def opens_gap(line: str, loader_form: bool) -> bool:
    """The gap rule: a cut mark opens a gap in every section; a section header
    opens one when its section is in the loader's form (loader_form is the
    form of the section the line belongs to)."""
    if is_cap_mark(line):
        return True
    return loader_form and is_section_header(line)


def kept_line_end(own_end: str, last_removed: _ltm_Optional[str]) -> str:
    """The line end of a note line: its own, except when the last removed
    line was the end of a text without a final line end."""
    if last_removed == "":
        return ""
    return own_end


def iter_lines(text: str) -> _ltm_Iterator[_ltm_Tuple[int, int, int]]:
    """(start, end of the content, end of the line end) for each line, one at
    a time. CRLF, LF and a lone CR end a line; a text that ends with a line end
    has no empty last line."""
    start = 0
    for match in _EOL_RE.finditer(text):
        yield start, match.start(), match.end()
        start = match.end()
    if start < len(text):
        yield start, len(text), len(text)


def can_start(line: str, index: int) -> bool:
    """The start rule: an address may begin at line[index] when that is a hex
    digit, or a colon followed by a colon. No neighbouring character hides it."""
    ch = line[index]
    if ch == ":":
        return line.startswith(":", index + 1)
    return ch in _HEX_DIGITS


def part_ends(line: str, index: int, run_end: int) -> _ltm_List[_ltm_Tuple[int, int]]:
    """Every end the dotted part that begins at line[index] can take, with its
    value, shortest first: (end, value). Decimal when it begins with 1-9.
    Otherwise its leading run of zeros is read once and offers one end, at the
    run's end; then octal digits follow, or, behind a single 0, an x, a run of
    hex zeros read the same way, and hex digits. Reading stops at the first
    character that would make the part invalid or its value pass 255."""
    ends: _ltm_List[_ltm_Tuple[int, int]] = []
    if index >= run_end or line[index] not in _DECIMAL_DIGITS:
        return ends
    digits, base = _DECIMAL_DIGITS, 10
    if line[index] == "0":
        first = index
        while index < run_end and line[index] == "0":
            index += 1
        ends.append((index, 0))
        digits, base = _OCTAL_DIGITS, 8
        if index - first == 1 and index < run_end and line[index] in "xX":
            index += 1
            digits, base = _HEX_DIGITS, 16
            zeros = index
            while index < run_end and line[index] == "0":
                index += 1
            if index > zeros:
                ends.append((index, 0))
    value = 0
    while index < run_end and line[index] in digits:
        value = value * base + int(line[index], 16)
        if value > 255:
            break
        index += 1
        ends.append((index, value))
    return ends


def parse_ipv4(text: str) -> _ltm_Optional[bytes]:
    """The 4 bytes of a dotted quad (decimal, octal or hex parts), or None."""
    parts = text.split(".")
    if len(parts) != 4:
        return None
    values = []
    for part in parts:
        value = _ipv4_part(part)
        if value is None:
            return None
        values.append(value)
    return bytes(values)


def parse_ipv6(text: str) -> _ltm_Optional[bytes]:
    """The 16 bytes of an IPv6 address, or None."""
    if ":" not in text:
        return None
    try:
        return _ltm_ipaddress.IPv6Address(text).packed
    except ValueError:
        return None


def packed_of(text: str) -> _ltm_Optional[bytes]:
    """The bytes of an address text: IPv6 when it holds a colon, else IPv4."""
    if ":" in text:
        return parse_ipv6(text)
    return parse_ipv4(text)


def place_ends(line: str, start: int, run_end: int) -> _ltm_Sequence[int]:
    """Every end of an address that begins at line[start] and ends at or
    before run_end, longest first. An IPv6 text holds a colon and an IPv4 text
    none, so no end is offered twice."""
    if not can_start(line, start):
        return _NO_ENDS
    six = _ipv6_ends(line, start, run_end)
    four = _ipv4_ends(line, start, run_end)
    if not four:
        return six
    if not six:
        return four
    return sorted(six + four, reverse=True)


def zone_end(line: str, end: int, limit: int) -> int:
    """Where the zone behind an IPv6 label that ends at line[end] ends: "%"
    and the zone characters behind it, but not past limit, where the next
    address of the line begins. end itself when no zone character follows
    within that. The zone has no length limit of its own."""
    if end >= limit or line[end] != "%":
        return end
    index = end + 1
    while index < limit and line[index] in _ZONE_CHARS:
        index += 1
    return index if index > end + 1 else end


def version_field(line: str) -> _ltm_Optional[_ltm_Tuple[int, int]]:
    """The version field rule: the span of <version> when the whole line is
    one of the two exempt templates (the module comment), its parts decimal
    and at most _MAX_VERSION_PART; None otherwise."""
    if not line.startswith(_EXEMPT_LINE_START):
        return None
    for template in (_LOAD_ENTRY_RE, _MOD_BANNER_RE):
        match = template.fullmatch(line)
        if match is not None:
            if all(int(part) <= _MAX_VERSION_PART for part in match.group("v").split(".")):
                return match.span("v")
            return None
    return None


def in_version_field(field: _ltm_Optional[_ltm_Tuple[int, int]], start: int, end: int) -> bool:
    """True when line[start:end] lies inside the version field (from
    version_field) of its line."""
    return field is not None and field[0] <= start and end <= field[1]


def label_for(table: _ltm_Dict[bytes, str], packed: bytes) -> str:
    """The label table rule: one label per distinct address in this text, in
    order of first appearance. An IPv4-mapped IPv6 address is looked up by
    its IPv4 bytes, so it shares the IPv4 address's label."""
    key = packed
    if len(packed) == 16 and packed[:12] == _MAPPED_PREFIX:
        key = packed[12:]
    label = table.get(key)
    if label is None:
        label = "addr-" + str(len(table) + 1)
        table[key] = label
    return label


def follows_word(line: str, index: int) -> bool:
    """The tie class of M12: true when line[index] directly follows a Unicode
    letter, a Unicode digit or "_"."""
    if index == 0:
        return False
    ch = line[index - 1]
    return ch == "_" or ch.isalpha() or ch.isdecimal()


def readable_char(ch: str) -> bool:
    """The backstop class of M12 (b): a run character that is a letter or a
    digit. A stretch holding one is covered by a label."""
    return ch not in _SEPARATORS


def choose_parses(line: str, run_start: int,
                  run_end: int) -> _ltm_Tuple[_ltm_Sequence[int], _ltm_Sequence[int]]:
    """M12 (a): of the sets of addresses of the run line[run_start:run_end]
    that do not overlap, the one with the most covered characters, then the
    fewest starts that follow a word character (follows_word). One pass from
    the right: the best set of the text from each place on either skips the
    place or takes an address that begins there (place_ends, read at that
    place and dropped after). On a full tie it takes the address, so the set
    whose first differing address begins further left wins; of two addresses
    at one place, the longer.
    Returns (pick, far), by offset in the run: pick[o] is the end of the
    address the best set takes at that place when the set reaches it, else
    -1; far[o] is the end of the longest address that begins there, else 0."""
    size = run_end - run_start
    cover = _ltm_array("q", [0]) * (size + 1)
    words = _ltm_array("q", [0]) * (size + 1)
    pick = _ltm_array("q", [-1]) * size
    far = _ltm_array("q", [0]) * size
    for offset in range(size - 1, -1, -1):
        start = run_start + offset
        skip_cover = cover[offset + 1]
        skip_words = words[offset + 1]
        ends = place_ends(line, start, run_end)
        if ends:
            far[offset] = ends[0]
            word = -1 if follows_word(line, start) else 0
            best_cover, best_words, best_end = -1, 0, -1
            for end in ends:
                rest = end - run_start
                value_cover = end - start + cover[rest]
                value_words = word + words[rest]
                if (value_cover, value_words) > (best_cover, best_words):
                    best_cover, best_words, best_end = value_cover, value_words, end
            if (best_cover, best_words) >= (skip_cover, skip_words):
                cover[offset] = best_cover
                words[offset] = best_words
                pick[offset] = best_end
                continue
        cover[offset] = skip_cover
        words[offset] = skip_words
    return pick, far


def run_spans(line: str, run_start: int,
              run_end: int) -> _ltm_Iterator[_ltm_Tuple[int, int, int, int]]:
    """The taken addresses of one run, in order, as (start, end, span start,
    span end): the span is what the label replaces. M12 (b): a stretch inside
    some address but outside every taken one that holds a readable_char is
    added to the span of the taken address that ends where it begins, else of
    the one that begins where it ends. (Under M12 (a) one of the two exists:
    an address that overlaps no taken one would have been taken.) One pass
    from the left over the tables of choose_parses."""
    pick, far = choose_parses(line, run_start, run_end)
    pending: _ltm_Optional[_ltm_List[int]] = None    # the last taken address, not yet given
    taken_end = run_start                  # the end of the last taken address
    reach = run_start                      # the end of the furthest address begun so far
    gap_start = -1                         # the start of the current stretch, or -1
    readable = False
    for index in range(run_start, run_end):
        offset = index - run_start
        if far[offset] > reach:
            reach = far[offset]
        if index < taken_end:
            continue
        if pick[offset] >= 0:
            item = [index, pick[offset], index, pick[offset]]
            if gap_start >= 0:
                if readable:
                    if pending is not None and pending[1] == gap_start:
                        pending[3] = index
                    else:
                        item[2] = gap_start
                gap_start = -1
            if pending is not None:
                yield pending[0], pending[1], pending[2], pending[3]
            pending = item
            taken_end = item[1]
        elif reach > index:
            if gap_start < 0:
                gap_start, readable = index, False
            if not readable and readable_char(line[index]):
                readable = True
        elif gap_start >= 0:
            if readable and pending is not None and pending[1] == gap_start:
                pending[3] = index
            gap_start = -1
    if gap_start >= 0 and readable and pending is not None and pending[1] == gap_start:
        pending[3] = run_end
    if pending is not None:
        yield pending[0], pending[1], pending[2], pending[3]


def mask_addresses(line: str, table: _ltm_Dict[bytes, str], counts: _ltm_Dict[str, int],
                   out: _ltm_List[str]) -> bool:
    """Append the line to out with each address replaced by its label, and
    count each label. Returns False, having appended nothing, when nothing was
    replaced. A zone behind an IPv6 label is passed over only once the next
    address of the line is known, and ends where that address begins."""
    copied = 0
    wrote = False
    field: _ltm_Optional[_ltm_Tuple[int, int]] = None
    field_read = False
    zone_from = -1      # the end of the last label, when a zone may follow it
    for run in _RUN_RE.finditer(line):
        run_start, run_end = run.span()
        if run_end - run_start < _MIN_ADDRESS_CHARS:
            continue
        if line.count(":", run_start, run_end) < 2 and line.count(".", run_start, run_end) < 3:
            continue
        for start, end, span_start, span_end in run_spans(line, run_start, run_end):
            if zone_from >= 0:
                copied = zone_end(line, zone_from, span_start)
                zone_from = -1
            packed = packed_of(line[start:end])
            if len(packed) == 4:
                if not field_read:
                    field, field_read = version_field(line), True
                if in_version_field(field, span_start, span_end):
                    continue
            out.append(line[copied:span_start])
            out.append(label_for(table, packed))
            copied = span_end
            wrote = True
            counts["addr_occurrences"] += 1
            # A zone is dropped behind an IPv6 label, and behind a span grown to
            # the right (towards masking: the stretch may end an IPv6 address).
            if len(packed) == 16 or span_end != end:
                zone_from = span_end
    if zone_from >= 0:
        copied = zone_end(line, zone_from, len(line))
    if wrote:
        out.append(line[copied:])
    return wrote


# ---- the function ---------------------------------------------------------

def mask_log_text(text: str, kind: str = "bundle") -> MaskResult:
    """Mask the whole decoded text of a log as the module comment says. Works
    line by line into one list of pieces and joins it once."""
    counts = {key: 0 for key in COUNT_KEYS}
    table: _ltm_Dict[bytes, str] = {}
    chat_on = masks_chat(kind)
    out: _ltm_List[str] = []
    copied = 0
    held: _ltm_Optional[_Held] = None
    gap = False          # the line before opened a gap (gap mark or header)
    mark_end = ""        # the line end of that line
    loader_form = True   # the current section is in the loader's form
    for start, stop, end in iter_lines(text):
        content = text[start:stop]
        if held is not None:
            if not is_record_start(content):
                held.chars += char_count(content)
                held.lines += 1
                held.last_removed = text[stop:end]
                counts["lines_dropped"] += 1
                continue
            copied = _emit_held(out, text, copied, held, start, table, counts)
            held = None
        if gap and not is_record_start(content):
            held = _Held(start, "", None, char_count(content), mark_end)
            held.lines = 1
            held.last_removed = text[stop:end]
            counts["chat_unknown"] += 1
            counts["lines_dropped"] += 1
            gap = False
            continue
        gap = False
        hit = find_chat_form(content) if chat_on else None
        if hit is not None:
            body_start, direction = hit
            held = _Held(start, content[:body_start], direction,
                         char_count(content[body_start:]), text[stop:end])
            counts["chat_" + direction] += 1
            continue
        mark = len(out)
        out.append("")
        if mask_addresses(content, table, counts, out):
            out[mark] = text[copied:start]
            copied = stop
        else:
            out.pop()
        if is_section_header(content):
            loader_form = is_loader_section(content)
        gap = chat_on and opens_gap(content, loader_form)
        mark_end = text[stop:end]
    if held is not None:
        copied = _emit_held(out, text, copied, held, len(text), table, counts)
    counts["addr_distinct"] = len(table)
    if not out:
        return MaskResult(text, counts, MASK_REVISION)
    out.append(text[copied:])
    return MaskResult("".join(out), counts, MASK_REVISION)


# ---- helpers --------------------------------------------------------------

def _emit_held(out: _ltm_List[str], text: str, copied: int, held: _Held, resume: int,
               table: _ltm_Dict[bytes, str], counts: _ltm_Dict[str, int]) -> int:
    """Append the text before the held line and, for a chat line, its note
    line; return the offset where copying resumes (behind the last removed
    line). A removed block leaves nothing; the mark line before it loses its
    line end only when the block ran to the end of a text without one."""
    if held.direction is None:
        kept = kept_line_end(held.own_end, held.last_removed)
        out.append(text[copied:held.start - len(held.own_end) + len(kept)])
        return resume
    out.append(text[copied:held.start])
    line = held.head + chat_note(held.direction, held.chars, held.lines)
    if not mask_addresses(line, table, counts, out):
        out.append(line)
    out.append(kept_line_end(held.own_end, held.last_removed))
    return resume


def _ipv4_part(part: str) -> _ltm_Optional[int]:
    """One part of a dotted quad by the standard rule: decimal (at most three
    digits, no leading zero), octal behind a leading 0 (only the digits 0-7),
    hex behind a leading 0x; at most 255; None otherwise."""
    if part[:2] in ("0x", "0X"):
        digits = part[2:]
        if digits == "" or any(ch not in _HEX_DIGITS for ch in digits):
            return None
        value = int(digits, 16)
    elif part != "" and all(ch in _DECIMAL_DIGITS for ch in part):
        if part[0] == "0":
            if any(ch not in _OCTAL_DIGITS for ch in part):
                return None
            value = int(part, 8)
        elif len(part) > 3:
            return None
        else:
            value = int(part)
    else:
        return None
    return value if value <= 255 else None


def _ipv4_ends(line: str, start: int, run_end: int) -> _ltm_List[int]:
    """Every end of a dotted quad that begins at line[start], longest first.
    The first three parts run to their dot; the last may end at any end that
    part_ends offers. A start on a zero that follows a zero is not tried
    unless an x follows it: the start on the zero before it gives the same
    address one character longer."""
    if (line[start] == "0" and start > 0 and line[start - 1] == "0"
            and not line.startswith(("0x", "0X"), start)):
        return []
    index = start
    for _ in range(3):
        ends = part_ends(line, index, run_end)
        if not ends:
            return []
        index = ends[-1][0]
        if index >= run_end or line[index] != ".":
            return []
        index += 1
    return [end for end, _ in reversed(part_ends(line, index, run_end))]


def _ipv6_shape(colons: int, double: bool, dots: int) -> bool:
    """A cheap test that text with these counts could be an IPv6 address."""
    if colons < 2 or colons > 8 or dots not in (0, 3):
        return False
    if double:
        return True
    return (colons == 7 and dots == 0) or (colons == 6 and dots == 3)


def _ipv6_ends(line: str, start: int, run_end: int) -> _ltm_List[int]:
    """Every end of an IPv6 address that begins at line[start], longest first.
    Looks at most MAX_IPV6_CHARS characters ahead and stops at a group of more
    than four characters, an x, a ninth colon, a second double colon, a dot
    before the second colon, a colon behind a dot or a fourth dot: no end
    behind those can pass _ipv6_shape. An end may fall inside a group."""
    limit = min(run_end, start + MAX_IPV6_CHARS)
    shaped: _ltm_Optional[_ltm_List[int]] = None
    colons = 0
    dots = 0
    group = 0
    double = False
    index = start
    while True:
        if index > start and _ipv6_shape(colons, double, dots):
            if shaped is None:
                shaped = []
            shaped.append(index)
        if index == limit:
            break
        ch = line[index]
        if ch == ":":
            if dots:
                break
            colons += 1
            group = 0
            if colons > 8:
                break
            if index > start and line[index - 1] == ":":
                if double:
                    break
                double = True
        elif ch == ".":
            if colons < 2:
                break
            dots += 1
            group = 0
            if dots > 3:
                break
        elif ch in "xX":
            break
        else:
            group += 1
            if group > 4:
                break
        index += 1
    if shaped is None:
        return []
    return [end for end in reversed(shaped) if parse_ipv6(line[start:end]) is not None]

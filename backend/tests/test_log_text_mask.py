"""Tests for backend/api/log_text_mask.py, the server's log text mask.

No database, no network, no fixtures: plain functions and plain asserts.
Every address is built from parts at run time, from the documentation ranges
only (192.0.2.0/24, 198.51.100.0/24, 203.0.113.0/24, 2001:db8::/32), so no
line of this file holds an address. The checks named check_... are each run
once as a test and once more under a negative control, where one rule of the
module is swapped for a wrong one and the check must fail at the assertion
whose message the control names; a failure at any other assertion does not
count.
"""

import ast
import os
import re
import sys
import time
import tracemalloc

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))

import log_text_mask as m  # noqa: E402

# Addresses, built from parts (documentation ranges only).
V4_A = ".".join(["192", "0", "2", "7"])
V4_B = ".".join(["198", "51", "100", "7"])
V4_C = ".".join(["203", "0", "113", "7"])
HEX_A = ".".join(["0xc0", "0", "0x2", "07"])    # V4_A with hex and octal parts
OCT_A = ".".join(["0300", "00", "02", "7"])     # V4_A with octal parts
V6_EXPANDED = ":".join(["2001", "0db8", "0000", "0000", "0000", "0000", "0000", "0007"])
V6_COMPRESSED = ":".join(["2001", "db8", "", "7"])
V6_UPPER = V6_COMPRESSED.upper()
V6_OTHER = ":".join(["2001", "db8", "", "8"])
V6_OPEN_END = ":".join(["2001", "db8", "", ""])  # ends on its double colon
MAPPED_A = ":".join(["", "", "ffff", V4_A])
MAPPED_C = ":".join(["", "", "ffff", V4_C])

# Other text built from parts so that no line holds colon-separated digits.
TIME = ":".join(["12", "34", "56"])
MAC6 = ":".join(["00", "1a", "2b", "3c", "4d", "5e"])

# The loader's line prefixes, in its strict form.
INFO = "[Info   :Competitive ROUNDS] "
ERROR = "[Error  :Competitive ROUNDS] "
LOADER_MSG = "[Message:   BepInEx] "
LOADER_INFO = "[Info   :   BepInEx] "
LOADER_DEBUG = "[Debug  :   BepInEx] "

# The chat line forms of the client.
QUEUED = INFO + "[CHAT] queued: "
RECEIVED = INFO + "[CHAT] <- "
SENT = INFO + "[CHAT] -> sent: "

# The client's cut mark line and section headers (plugin/LogBundleCore.cs).
CAP_LINE = ("[LOG-CAP] omitted bytes 10 to 20 (10 bytes) of a 30-byte file; "
            "kept the first 10 and the last 10 bytes (cap 5)")
LOG_HEADER = "===== BepInEx LogOutput.log [(path unknown)]  (100 chars, cap 1,000) ====="
PREV_HEADER = "===== BepInEx LogOutput-prev.log [(path unknown)]  (50 chars, cap 1,000) ====="
HEADER = "===== Unity Player.log [(path unknown)]  (0 chars, cap 10) ====="
AUDIO_HEADER = "===== audio self-check (at submit) ====="
# Lines that only begin like a header: no closing bracket, no size fields.
BAD_HEADERS = ["===== Unity Player.log [" + "Y =====",
               "===== BepInEx LogOutput.log [(path unknown)] ====="]

EXPECTED_KEYS = ("addr_occurrences", "addr_distinct", "chat_out", "chat_in",
                 "chat_unknown", "lines_dropped")

NOTE_RE = re.compile(r"<chat (?:out|in), [0-9]+ chars, [0-9]+ lines removed>")


def mask(text, kind="bundle"):
    return m.mask_log_text(text, kind)


def counts_of(**nonzero):
    counts = {key: 0 for key in EXPECTED_KEYS}
    counts.update(nonzero)
    return counts


def note(direction, chars, lines=0):
    return "<chat " + direction + ", " + str(chars) + " chars, " + str(lines) + " lines removed>"


def fragment(chars):
    return "<fragment after the log cap, " + str(chars) + " chars>"


def expect(result, text, counts, where):
    assert result.text == text, where + ": text"
    assert result.counts == counts, where + ": counts"


ONE = counts_of(addr_occurrences=1, addr_distinct=1)


# ---- the checks (each one is a test, and the target of a negative control) --

# Addresses.

def check_bare_ipv4():
    expect(mask("connect " + V4_A), "connect addr-1", ONE, "bare ipv4")


def check_port_kept():
    text = ("peer " + V4_A + " then " + V4_A + ":7777 then http://" + V4_A
            + ":8443/api/v1")
    expect(mask(text), "peer addr-1 then addr-1:7777 then http://addr-1:8443/api/v1",
           counts_of(addr_occurrences=3, addr_distinct=1), "port kept")


def check_same_label_for_repeats():
    expect(mask(V4_A + " " + V4_B + " " + V4_A), "addr-1 addr-2 addr-1",
           counts_of(addr_occurrences=3, addr_distinct=2), "repeats")


def check_ipv6_forms():
    text = ("x " + V6_EXPANDED + " y " + V6_COMPRESSED + " z " + V6_UPPER
            + " w [" + V6_COMPRESSED + "]:443 v " + V6_OTHER)
    expect(mask(text), "x addr-1 y addr-1 z addr-1 w [addr-1]:443 v addr-2",
           counts_of(addr_occurrences=5, addr_distinct=2), "ipv6 forms")


def check_zone_dropped():
    text = ("link " + V6_COMPRESSED + "%eth0 and [" + V6_COMPRESSED + "%3]:443 and "
            + V6_UPPER)
    expect(mask(text), "link addr-1 and [addr-1]:443 and addr-1",
           counts_of(addr_occurrences=3, addr_distinct=1), "zone dropped")


def check_zone_stops_at_next_address():
    # The zone behind an IPv6 address never takes the characters of the next
    # address: which characters the addresses cover is decided first.
    cases = [(V6_COMPRESSED + "%" + V4_A, "addr-1%addr-2"),
             (V6_COMPRESSED + "%eth0" + V4_A, "addr-1addr-2")]
    for number, (text, expected) in enumerate(cases):
        expect(mask(text), expected, counts_of(addr_occurrences=2, addr_distinct=2),
               "zone stop " + str(number))


def check_mapped_label():
    expect(mask(V4_A + " " + MAPPED_A + " " + MAPPED_C + " " + V4_C),
           "addr-1 addr-1 addr-2 addr-2", counts_of(addr_occurrences=4, addr_distinct=2),
           "mapped label")


def check_hex_and_octal_quads():
    expect(mask(V4_A + " " + HEX_A + " " + OCT_A), "addr-1 addr-1 addr-1",
           counts_of(addr_occurrences=3, addr_distinct=1), "hex and octal")


def check_colon_before_address():
    expect(mask("id:" + V4_A + ":443"), "id:addr-1:443", ONE, "colon before")


def check_sentence_final_ipv6():
    expect(mask("from " + V6_OPEN_END + "."), "from addr-1.", ONE, "sentence final")


def check_host_colon_before_mapped():
    expect(mask("host:" + MAPPED_A), "host:addr-1", ONE, "host colon mapped")


# M12: the choice, the tie rule and the backstop.

def check_tie_after_word_colon():
    # A letter and three colons: two double colons of equal length overlap;
    # the one that does not follow a letter is taken, so the colon stands
    # before the label. Any Unicode letter counts as a letter.
    cases = [("host" + ":" * 3 + " next", "host:addr-1 next", "tie ascii"),
             ("λ" + ":" * 3, "λ:addr-1", "tie unicode")]
    for text, expected, where in cases:
        expect(mask(text), expected, ONE, where)


def check_open_end_then_port():
    # An address that ends on its double colon, then a colon and a port. The
    # port's digits lie inside the address made of the run's last two colons
    # and the port, so M12 (b) covers ":443" with the one label.
    expect(mask("to " + V6_OPEN_END + ":443"), "to addr-1", ONE, "open end port")


def check_mapped_alone_and_bracketed():
    expect(mask(MAPPED_A), "addr-1", ONE, "mapped alone")
    expect(mask("[" + MAPPED_A + "]:443"), "[addr-1]:443", ONE, "mapped bracketed")


def check_two_addresses_in_one_run():
    two = counts_of(addr_occurrences=2, addr_distinct=2)
    expect(mask(V4_A + ":" + V4_B), "addr-1:addr-2", two, "two in run 0")
    expect(mask(V4_A + ":" + MAPPED_C), "addr-1:addr-2", two, "two in run 1")


def check_ipv4_colon_ipv6():
    # The IPv6 address from the last digit of the IPv4 address is the longest,
    # but the two addresses cover more of the run (M12 (a)).
    expect(mask(V4_A + ":" + V6_COMPRESSED), "addr-1:addr-2",
           counts_of(addr_occurrences=2, addr_distinct=2), "ipv4 colon ipv6")


def check_five_parts_no_digit_left():
    # Five dotted parts; two IPv4 addresses overlap and only one is taken.
    for number, text in enumerate((V4_A + ".1", "1." + V4_A)):
        where = "five parts " + str(number)
        result = mask(text)
        expect(result, "addr-1", ONE, where)
        assert not any(ch in "0123456789" for ch in result.text.replace("addr-1", "")), \
            where + ": digit"


def check_percent_and_digit_before_address():
    expect(mask("0%-" + V4_A), "0%-addr-1", ONE, "percent digit")


def check_port_with_leading_zeros():
    expect(mask("http://" + V4_A + ":000080/x"), "http://addr-1:000080/x", ONE, "port zeros")


def check_non_ascii_neighbour():
    expect(mask("x " + V4_A + "½ y"), "x addr-1½ y", ONE, "non-ascii neighbour")


def check_long_zone():
    for length in (52, 53, 200):
        expect(mask(V6_COMPRESSED + "%" + "z" * length + " end"), "addr-1 end", ONE,
               "long zone " + str(length))


def check_long_runs():
    for repeat in (10, 2000):
        head = "deadbeef" * repeat + ":"
        assert len(head + V4_A) > 64
        expect(mask(head + V4_A + " x"), head + "addr-1 x", ONE, "long runs " + str(repeat))


def check_glued_to_letters():
    text = "id" + V4_A + "z and _" + V6_COMPRESSED + "_x and v" + V4_B
    expect(mask(text), "idaddr-1z and _addr-2_x and vaddr-3",
           counts_of(addr_occurrences=3, addr_distinct=3), "glued")


def check_digit_neighbours():
    # P1: a digit right before or after an address does not hide it.
    expect(mask("9" + V4_A), "9addr-1", ONE, "digit before")
    # The last part may end behind any of its digits: 79 is taken, the
    # second 9 (799 is above 255) lies inside no address and stays.
    expect(mask(V4_A + "99"), "addr-19", ONE, "digit after")


def check_overflowing_last_part():
    # P1: a last part that overflows when read to its end does not hide the
    # shorter valid part before it.
    cases = [(".".join(["192", "0", "2", "0x7ff"]), "addr-1f", "hex overflow"),
             (".".join(["192", "0", "2", "256"]), "addr-16", "decimal overflow")]
    for text, expected, where in cases:
        expect(mask(text), expected, ONE, where)


def check_zero_padded_part():
    # P1: a part with leading zeros of any length is read by the octal rule.
    padded = "0" * 14 + "300" + "." + ".".join(["0", "2", "7"])
    expect(mask(V4_A + " " + padded), "addr-1 addr-1",
           counts_of(addr_occurrences=2, addr_distinct=1), "zero padded")


def check_label_shaped_text():
    # M1: a word shaped like a label is ordinary text; the address beside it
    # is masked and counted.
    expect(mask("addr-1 then " + V4_A), "addr-1 then addr-1", ONE, "label shaped")


# Version fields.

def check_version_fields_kept():
    lines = [
        LOADER_INFO + "Loading [Some Plugin " + V4_A + "]",
        INFO + "Competitive ROUNDS v" + V4_A + " initializing (consent=yes)...",
    ]
    text = "\n".join(lines) + "\n"
    expect(mask(text), text, counts_of(), "version kept")


OTHER_PLACES = [
    ("peer " + V4_A, V4_A),
    ("Loading [Some Plugin " + V4_A + "]", V4_A),
    (INFO + "Loading [Some Plugin " + V4_A + "]", V4_A),
    (LOADER_INFO + "Loading [Some Plugin " + V4_A + "] now", V4_A),
    (LOADER_INFO + "Loaded 1 patcher method from [BepInEx.Preloader " + V4_A + "]", V4_A),
    # The loader's own banner is not exempt.
    (LOADER_MSG + "BepInEx " + V4_A + " - ROUNDS", V4_A),
    (LOADER_MSG + "BepInEx " + V4_A + " x", V4_A),
    ("/?BepInEx=" + V4_A, V4_A),
    # A load entry at a level the loader does not write it at.
    (LOADER_DEBUG + "Loading [Q " + V4_A + "]", V4_A),
    # Versions that are not decimal.
    (LOADER_INFO + "Loading [Q " + HEX_A + "]", HEX_A),
    (LOADER_INFO + "Loading [Q " + OCT_A + "]", OCT_A),
    # The mod's banner, incomplete or at another level.
    (INFO + "Competitive ROUNDS v" + V4_A + " x", V4_A),
    (INFO + "Competitive ROUNDS v" + V4_A + " initializing (", V4_A),
    ("[Debug  :Competitive ROUNDS] Competitive ROUNDS v" + V4_A
     + " initializing (consent=yes)...", V4_A),
    # Lines that are not exempt at all.
    (ERROR + "[COMPAT] ROUNDS version " + V4_A
     + " is NOT supported! This mod requires vanilla ROUNDS v1.1.2.", V4_A),
    (INFO + "[COMPAT] Game version OK: " + V4_A, V4_A),
    (INFO + "[BUILD-PROP] staged cr_build=" + V4_A + "|standalone|abc123 pre-join (x, state=y)",
     V4_A),
]


def check_other_places_masked():
    lines = [line for line, _ in OTHER_PLACES]
    expected = [line.replace(address, "addr-1") for line, address in OTHER_PLACES]
    expect(mask("\n".join(lines)), "\n".join(expected),
           counts_of(addr_occurrences=len(lines), addr_distinct=1), "other places")


# Chat forms.

def check_queued_form():
    expect(mask(QUEUED + "hello\n"), QUEUED + note("out", 5) + "\n", counts_of(chat_out=1),
           "queued")


def check_received_form():
    body = '{"m":"hi"}'
    assert len(body) == 10
    expect(mask(RECEIVED + body + "\n"), RECEIVED + note("in", 10) + "\n",
           counts_of(chat_in=1), "received")


def check_sent_form():
    # "meet me" (7) + "line two" (8), one line removed.
    expect(mask(SENT + "meet me\nline two\n" + INFO + "next\n"),
           SENT + note("out", 15, 1) + "\n" + INFO + "next\n",
           counts_of(chat_out=1, lines_dropped=1), "sent")


def check_directions():
    in_body = '{"type":"chat","message":"gg"}'
    assert len(in_body) == 30
    text = QUEUED + "hello there\n" + RECEIVED + in_body + "\n" + SENT + "see you\n"
    expect(mask(text), (QUEUED + note("out", 11) + "\n" + RECEIVED + note("in", 30) + "\n"
                        + SENT + note("out", 7) + "\n"),
           counts_of(chat_out=2, chat_in=1), "directions")


def check_size_only_form():
    text = INFO + "[CHAT] -> sent (87B)\n"
    expect(mask(text), text, counts_of(), "size only")


def check_first_marker_wins():
    # Two markers on one line: the one that comes first on the line decides.
    body = "x [CHAT] queued: y"
    expect(mask(RECEIVED + body + "\n"), RECEIVED + note("in", len(body)) + "\n",
           counts_of(chat_in=1), "first marker")


def check_non_ascii_counts():
    # Characters are code points: 5 on the chat line, 1 on the removed line.
    text = QUEUED + "été \U0001d11e\nü\n" + INFO + "x\n"
    expect(mask(text), QUEUED + note("out", 6, 1) + "\n" + INFO + "x\n",
           counts_of(chat_out=1, lines_dropped=1), "non-ascii counts")


# Removal behind a chat line or a gap.

LOOSE_LINES = [
    "second part",
    "",
    "[Info:X] loose",
    "[Info   :x] a longer loose line",
    "=====",
    "[LOG-CAP] loose",
]


def check_continuation_dropped():
    text = QUEUED + "first\n" + "\n".join(LOOSE_LINES) + "\n" + INFO + "next record\n"
    chars = len("first") + sum(len(line) for line in LOOSE_LINES)
    expect(mask(text), QUEUED + note("out", chars, len(LOOSE_LINES)) + "\n" + INFO
           + "next record\n", counts_of(chat_out=1, lines_dropped=len(LOOSE_LINES)),
           "continuation")


def check_removal_has_no_cap():
    tail = ["c" + str(number) for number in range(120)]
    text = QUEUED + "x\n" + "\n".join(tail) + "\n" + INFO + "next\n"
    chars = 1 + sum(len(line) for line in tail)
    expect(mask(text), QUEUED + note("out", chars, 120) + "\n" + INFO + "next\n",
           counts_of(chat_out=1, lines_dropped=120), "no cap")


def check_fragment():
    text = CAP_LINE + "\nued: secret words here\n" + INFO + "next\n"
    expect(mask(text), CAP_LINE + "\n" + INFO + "next\n",
           counts_of(chat_unknown=1, lines_dropped=1), "fragment")


def check_fragment_has_no_cap():
    tail = ["f" + str(number) for number in range(70)]
    text = CAP_LINE + "\nued: a\n" + "\n".join(tail) + "\n" + INFO + "next\n"
    expect(mask(text), CAP_LINE + "\n" + INFO + "next\n",
           counts_of(chat_unknown=1, lines_dropped=71), "fragment no cap")


def check_gap_tail_chat_continuation():
    text = CAP_LINE + "\nrest of a message\nsecond line of it\n" + INFO + "next\n"
    expect(mask(text), CAP_LINE + "\n" + INFO + "next\n",
           counts_of(chat_unknown=1, lines_dropped=2), "gap tail")


def check_record_after_the_cut_mark():
    text = CAP_LINE + "\n" + INFO + "next\n"
    expect(mask(text), text, counts_of(), "record after cut")


def check_section_start_line_removed():
    expect(mask(LOG_HEADER + "\nrest of a message\n" + INFO + "next\n"),
           LOG_HEADER + "\n" + INFO + "next\n",
           counts_of(chat_unknown=1, lines_dropped=1), "section start")


def check_malformed_header_is_chat():
    # P3: a line that only begins like a header does not end the removal.
    for number, bad in enumerate(BAD_HEADERS):
        text = RECEIVED + "X\n" + bad + "\nZ\n"
        expect(mask(text), RECEIVED + note("in", 1 + len(bad) + 1, 2) + "\n",
               counts_of(chat_in=1, lines_dropped=2), "malformed header " + str(number))


GAP_TEXTS = [
    CAP_LINE + "\nrest of a message\nsecond line of it\n" + INFO + "next\n",
    CAP_LINE + "\n" + INFO + "next\n",
    LOG_HEADER + "\nrest of a message\n" + INFO + "next\n",
    HEADER + "\nfirst line\n" + CAP_LINE + "\nued: words\nmore words\n",
]


# The Unity section.

def check_unity_lines_kept():
    text = HEADER + "\nInitialize engine version\npeer " + V4_A + "\n"
    expect(mask(text), HEADER + "\nInitialize engine version\npeer addr-1\n", ONE,
           "unity lines")


def check_unity_tail_after_cut_withheld():
    # P4: behind the cut mark of the Unity section every line without a
    # strict record start is removed and counted.
    text = HEADER + "\nfirst line\n" + CAP_LINE + "\nued: words\nmore words\n"
    expect(mask(text), HEADER + "\nfirst line\n" + CAP_LINE + "\n",
           counts_of(chat_unknown=1, lines_dropped=2), "unity tail")


def check_unity_chat_form_masked():
    text = (HEADER + "\nboot\n[CHAT] queued: hi\nmore words\n\n" + AUDIO_HEADER
            + "\naudio ok\n")
    # "hi" (2) + "more words" (10) + the empty line (0); two lines removed.
    expect(mask(text), (HEADER + "\nboot\n[CHAT] queued: " + note("out", 12, 2) + "\n"
                        + AUDIO_HEADER + "\naudio ok\n"),
           counts_of(chat_out=1, lines_dropped=2), "unity chat")


def check_older_client_bundle():
    # A bundle of an older client: no previous log and no audio section.
    text = LOG_HEADER + "\nrest of a message\n" + INFO + "started\n\n" + HEADER + "\nUnity line\n"
    expect(mask(text), LOG_HEADER + "\n" + INFO + "started\n\n" + HEADER + "\nUnity line\n",
           counts_of(chat_unknown=1, lines_dropped=1), "older client 0")
    # Older still: no header at all; the text counts as a loader section.
    text = "rest of a message\n" + INFO + "x\n"
    expect(mask(text), text, counts_of(), "older client 1")


# Input that imitates the mask's own output is ordinary text (M1).

def check_note_shaped_message():
    body = note("in", 1)
    text = RECEIVED + body + "\nsecret line\n" + INFO + "next\n"
    chars = len(body) + len("secret line")
    expect(mask(text), RECEIVED + note("in", chars, 1) + "\n" + INFO + "next\n",
           counts_of(chat_in=1, lines_dropped=1), "note shaped")


def check_fragment_note_shaped():
    text = CAP_LINE + "\n" + fragment(5) + "\nsecret line\n" + INFO + "next\n"
    expect(mask(text), CAP_LINE + "\n" + INFO + "next\n",
           counts_of(chat_unknown=1, lines_dropped=2), "fragment note")


# Kinds, line ends, the public call.

def check_chat_evidence_kind():
    text = QUEUED + "meet at " + V4_A + "\nmore text\n"
    expect(mask(text, kind="chat_evidence"), QUEUED + "meet at addr-1\nmore text\n", ONE,
           "evidence kind")


def check_lone_cr_splits():
    text = CAP_LINE + "\rued: secret\r" + INFO + "next\r"
    expect(mask(text), CAP_LINE + "\r" + INFO + "next\r",
           counts_of(chat_unknown=1, lines_dropped=1), "lone cr")


def check_note_keeps_own_line_end():
    expect(mask(QUEUED + "a\r\nb\n" + INFO + "next"),
           QUEUED + note("out", 2, 1) + "\r\n" + INFO + "next",
           counts_of(chat_out=1, lines_dropped=1), "own line end")


def check_default_kind():
    expect(m.mask_log_text(QUEUED + "hi\n"), QUEUED + note("out", 2) + "\n",
           counts_of(chat_out=1), "default kind")


def check_revision():
    result = m.mask_log_text("peer " + V4_A)
    assert isinstance(result, m.MaskResult), "revision: type"
    assert result.text == "peer addr-1", "revision: text"
    assert result.revision == 3, "revision: value"
    assert m.MASK_REVISION == 3, "revision: constant"


# ---- addresses ---------------------------------------------------------------

def test_bare_ipv4():
    check_bare_ipv4()


def test_ipv4_with_port_and_in_url_share_one_label():
    check_port_kept()


def test_second_host_gets_the_next_label():
    check_same_label_for_repeats()


def test_ipv6_forms_share_one_label():
    check_ipv6_forms()


def test_ipv6_zone_is_dropped_brackets_and_port_stay():
    check_zone_dropped()


def test_zone_stops_where_the_next_address_begins():
    check_zone_stops_at_next_address()


def test_ipv4_mapped_form_takes_the_ipv4_label():
    check_mapped_label()
    expect(mask(MAPPED_A + " then " + V4_A), "addr-1 then addr-1",
           counts_of(addr_occurrences=2, addr_distinct=1), "mapped then ipv4")


def test_hex_and_octal_quads_are_masked():
    check_hex_and_octal_quads()


def test_word_and_colon_before_address():
    check_colon_before_address()


def test_sentence_final_period_after_compressed_ipv6():
    check_sentence_final_ipv6()


def test_host_colon_before_mapped_address():
    check_host_colon_before_mapped()


def test_letter_and_three_colons_tie_goes_to_the_later_double_colon():
    check_tie_after_word_colon()


def test_open_end_address_then_colon_and_port():
    check_open_end_then_port()


def test_mapped_address_alone_and_in_brackets():
    check_mapped_alone_and_bracketed()


def test_two_addresses_in_one_run():
    check_two_addresses_in_one_run()


def test_ipv4_colon_ipv6_two_labels():
    check_ipv4_colon_ipv6()


def test_five_dotted_parts_leave_no_digit():
    check_five_parts_no_digit_left()


def test_percent_and_digit_zone_before_address():
    check_percent_and_digit_before_address()


def test_port_with_leading_zeros():
    check_port_with_leading_zeros()


def test_non_ascii_neighbour_does_not_hide_address():
    check_non_ascii_neighbour()


def test_zone_of_any_length_is_never_emitted():
    check_long_zone()


def test_address_in_a_long_run_is_masked():
    check_long_runs()


def test_digit_neighbours_do_not_hide_an_address():
    check_digit_neighbours()


def test_overflowing_last_part_does_not_hide_the_valid_prefix():
    check_overflowing_last_part()


def test_zero_padded_part_is_read_as_octal():
    check_zero_padded_part()


def test_end_of_sentence_and_glued_forms():
    text = "from " + V4_A + ". and " + V4_A + ": and host:" + V4_B + " and x" + V4_C
    expect(mask(text), "from addr-1. and addr-1: and host:addr-2 and xaddr-3",
           counts_of(addr_occurrences=4, addr_distinct=3), "sentence forms")


def test_address_glued_to_letters_is_masked():
    check_glued_to_letters()


def test_label_shaped_word_is_ordinary_text():
    check_label_shaped_text()


def test_percent_after_ipv4_is_not_a_zone():
    expect(mask("ip=" + V4_A + "%20next"), "ip=addr-1%20next", ONE, "percent after ipv4")


def test_times_dates_identifiers_and_frames_unchanged():
    lines = [
        TIME,
        TIME + ".789",
        "2026-12-12",
        "[CLOCK] utc=2026-12-12T" + TIME + ".789Z rt=123.456 photon_offset_ms=-678",
        "deadbeef cafe 0x7ffe1234 ABCDEF12 " + MAC6,
        "room SCR-ab12cd34 game_id=3f2504e0-4f89-11d3-9a0c-0305e82c3301",
        "at Object.Internal (System.Object) [0x00012] in <abc123def456>:0",
        "UnityEngine.Debug:Log (object)",
        LOADER_INFO + "CLR runtime version: " + ".".join(["4", "0", "30319", "42000"]),
        INFO + "Competitive ROUNDS v1.41.0 initializing (consent=yes)...",
        INFO + "[COMPAT] Game version OK: 1.1.2",
    ]
    text = "\n".join(lines) + "\n"
    expect(mask(text), text, counts_of(), "unchanged forms")


def test_version_fields_kept():
    check_version_fields_kept()


def test_same_digits_in_other_places_masked():
    check_other_places_masked()


# ---- chat text -----------------------------------------------------------------

def test_queued_form():
    check_queued_form()


def test_received_form():
    check_received_form()


def test_sent_form():
    check_sent_form()


def test_each_form_with_direction_and_count():
    check_directions()


def test_size_only_form_unchanged():
    check_size_only_form()


def test_first_marker_on_the_line_decides():
    check_first_marker_wins()


def test_character_counts_on_non_ascii_text():
    check_non_ascii_counts()


def test_continuation_lines_are_dropped_and_counted():
    check_continuation_dropped()


def test_removal_has_no_line_limit():
    check_removal_has_no_cap()


def test_each_strict_record_start_ends_removal():
    stops = (HEADER, LOG_HEADER, PREV_HEADER, AUDIO_HEADER, CAP_LINE, INFO + "tail",
             LOADER_INFO + "tail")
    for number, stop in enumerate(stops):
        text = QUEUED + "a\n" + "b\n" + stop + "\n"
        expect(mask(text), QUEUED + note("out", 2, 1) + "\n" + stop + "\n",
               counts_of(chat_out=1, lines_dropped=1), "record start " + str(number))


def test_malformed_header_does_not_end_removal():
    check_malformed_header_is_chat()


def test_fragment_after_the_cut_mark():
    check_fragment()


def test_fragment_removal_has_no_line_limit():
    check_fragment_has_no_cap()


def test_record_after_the_cut_mark_unchanged():
    check_record_after_the_cut_mark()


def test_gap_tail_with_chat_continuation_removed():
    check_gap_tail_chat_continuation()


def test_section_start_line_removed():
    check_section_start_line_removed()


def test_gap_rule_off_for_evidence():
    for number, text in enumerate(GAP_TEXTS):
        expect(mask(text, kind="chat_evidence"), text, counts_of(),
               "evidence gap " + str(number))


def test_gap_removal_at_the_end_adds_no_line_end():
    expect(mask(LOG_HEADER + "\nx"), LOG_HEADER, counts_of(chat_unknown=1, lines_dropped=1),
           "gap at end")
    assert mask(LOG_HEADER + "\r\nx\r\n").text == LOG_HEADER + "\r\n"


def test_unity_section_lines_kept_and_masked():
    check_unity_lines_kept()


def test_unity_section_tail_after_cut_mark_withheld():
    check_unity_tail_after_cut_withheld()


def test_unity_section_chat_form_masked_to_section_end():
    check_unity_chat_form_masked()


def test_bundle_of_an_older_client():
    check_older_client_bundle()


# A bundle as plugin/LogBundleCore.cs Assemble writes it (lines 345-366).
PREV_SECTION = [PREV_HEADER, "rest of a message", INFO + "prev started", ""]
LOG_SECTION = [LOG_HEADER, LOADER_MSG + "BepInEx loader - ROUNDS", INFO + "started",
               INFO + "peer " + V4_A, ""]
UNITY_LINES = ["Initialize engine version", "Picking Card: Leach",
               "UnityEngine.Debug:Log (object)", "Unity line four", "Unity line five",
               "Unity line six", ""]
AUDIO_LINES = ["audio: 3 sources", "audio: ok"]
BUNDLE = "\n".join(PREV_SECTION + LOG_SECTION + [HEADER] + UNITY_LINES + [AUDIO_HEADER]
                   + AUDIO_LINES) + "\n"


def test_bundle_sections():
    # The previous log's first line is the rest of a cut record: removed. The
    # Unity section's 7 lines and the audio section's 2 lines are all kept.
    kept = ([PREV_HEADER] + PREV_SECTION[2:] + LOG_SECTION[:3] + [INFO + "peer addr-1", ""]
            + [HEADER] + UNITY_LINES + [AUDIO_HEADER] + AUDIO_LINES)
    expect(mask(BUNDLE), "\n".join(kept) + "\n",
           counts_of(addr_occurrences=1, addr_distinct=1, chat_unknown=1, lines_dropped=1),
           "bundle")
    expect(mask(BUNDLE, kind="chat_evidence"), BUNDLE.replace(V4_A, "addr-1"), ONE,
           "bundle evidence")


def test_message_imitating_a_note_is_masked():
    check_note_shaped_message()


def test_fragment_imitating_a_note_is_masked():
    check_fragment_note_shaped()


def test_chat_evidence_keeps_chat_and_masks_addresses():
    check_chat_evidence_kind()


def test_bundle_masks_the_same_chat_line():
    assert len(V4_A) == 9
    text = QUEUED + "meet at " + V4_A + "\nmore text\n"
    # "meet at " (8) + the address (9) + "more text" (9); one line removed.
    expect(mask(text), QUEUED + note("out", 26, 1) + "\n",
           counts_of(chat_out=1, lines_dropped=1), "bundle chat line")


def test_unknown_kind_behaves_as_bundle():
    text = QUEUED + "hello there\n"
    assert mask(text, kind="something else").text == mask(text).text
    assert mask(text, kind="something else").counts == counts_of(chat_out=1)


def test_default_kind_is_bundle():
    check_default_kind()


# ---- stated limits (each shows a limit the module header states) --------------

def test_stated_limits():
    unchanged = [
        "connect relay.example.org now",            # a host name with no address text
        "count 4096",                               # one bare integer
        "peer " + V4_A[:5] + "\n" + V4_A[5:],       # split across two lines
        ".".join(["192", "0", "7"]),                # fewer than four parts
        "x [CHAT] typed: hello",                    # a chat form not listed
        "[LOG-CAP] omitted 10 bytes\nrest of a message\n",  # an older gap mark
    ]
    for number, text in enumerate(unchanged):
        expect(mask(text), text, counts_of(), "limits " + str(number))
    shaped = QUEUED + "a\n" + INFO + "shaped like a record\n"
    expect(mask(shaped), QUEUED + note("out", 1) + "\n" + INFO + "shaped like a record\n",
           counts_of(chat_out=1), "limits shaped")


# ---- the whole text ------------------------------------------------------------

MIXED_LINES = [
    "===== BepInEx LogOutput.log [(path unknown)]  (1,234 chars, cap 5,000) =====",
    LOADER_MSG + "BepInEx loader - ROUNDS",
    INFO + "[CHAT] WS connected: ws://" + V4_A + ":8443/api/v1/ws/chat",
    QUEUED + "hi " + V4_B,
    "line two of it",
    RECEIVED + '{"m":"yo"}',
    INFO + "[CHAT] -> sent (40B)",
    SENT + "ok",
    INFO + "peer " + V4_A + " and [" + V6_COMPRESSED + "]:443",
    CAP_LINE,
    "ent text",
    "more of it",
    INFO + "host " + MAPPED_C,
    "",
]
MIXED = "\n".join(MIXED_LINES) + "\n"

EXPECTED_MIXED = "\n".join([
    MIXED_LINES[0],
    MIXED_LINES[1],
    INFO + "[CHAT] WS connected: ws://addr-1:8443/api/v1/ws/chat",
    # "hi " (3) + the address (12) + "line two of it" (14); one line removed.
    QUEUED + note("out", 29, 1),
    # '{"m":"yo"}' is 10 characters.
    RECEIVED + note("in", 10),
    INFO + "[CHAT] -> sent (40B)",
    SENT + note("out", 2),
    INFO + "peer addr-1 and [addr-2]:443",
    CAP_LINE,
    # "ent text" and "more of it" are removed by the gap rule.
    INFO + "host addr-3",
    "",
]) + "\n"

MIXED_COUNTS = counts_of(addr_occurrences=4, addr_distinct=3, chat_out=2, chat_in=1,
                         chat_unknown=1, lines_dropped=3)

# MIXED plus input that imitates notes and labels.
SECOND_INPUT = MIXED + "\n".join([
    RECEIVED + note("in", 3),
    "hidden words",
    INFO + "label addr-1 near " + V4_A,
    CAP_LINE,
    fragment(4),
    "more hidden",
    INFO + "end",
]) + "\n"
ADDRESS_SECRETS = [V4_A, V4_B, V4_C, V6_COMPRESSED]
TEXT_SECRETS = ["line two of it", '"yo"', "ent text", "more of it", "hidden words",
                "more hidden"]


def check_second_pass():
    for kind, secrets in (("bundle", ADDRESS_SECRETS + TEXT_SECRETS),
                          ("chat_evidence", ADDRESS_SECRETS)):
        first = m.mask_log_text(SECOND_INPUT, kind)
        for secret in secrets:
            assert secret in SECOND_INPUT, "second pass: input holds"
            assert secret not in first.text, "second pass: first hides"
        second = m.mask_log_text(first.text, kind)
        assert isinstance(second, m.MaskResult), "second pass: type"
        for secret in secrets:
            assert secret not in second.text, "second pass: second hides"


def test_counts_of_one_mixed_text():
    assert len(V4_B) == 12
    result = mask(MIXED)
    expect(result, EXPECTED_MIXED, MIXED_COUNTS, "mixed")
    assert tuple(result.counts) == EXPECTED_KEYS


def test_second_pass_reveals_nothing():
    check_second_pass()


def test_function_is_pure():
    before = {name: repr(value) for name, value in vars(m).items()
              if not name.startswith("__")}
    first = mask(SECOND_INPUT)
    mask("peer " + V4_B)
    mask(MIXED, "chat_evidence")
    mask("")
    again = mask(SECOND_INPUT)
    after = {name: repr(value) for name, value in vars(m).items()
             if not name.startswith("__")}
    assert first == again
    assert first.counts is not again.counts
    assert before == after


def test_crlf_line_ends_are_kept():
    expect(mask(MIXED.replace("\n", "\r\n")), EXPECTED_MIXED.replace("\n", "\r\n"),
           MIXED_COUNTS, "crlf")


def test_lone_cr_ends_a_record():
    check_lone_cr_splits()


def test_note_line_keeps_its_own_line_end():
    check_note_keeps_own_line_end()


def test_no_line_end_is_added():
    assert mask("peer " + V4_A).text == "peer addr-1"
    assert mask(QUEUED + "a\nb").text == QUEUED + note("out", 2, 1)
    expect(mask(QUEUED + "a\r\nb"), QUEUED + note("out", 2, 1),
           counts_of(chat_out=1, lines_dropped=1), "no line end")


def test_empty_text():
    expect(mask(""), "", counts_of(), "empty")
    assert tuple(m.COUNT_KEYS) == EXPECTED_KEYS


def test_long_runs_and_long_lines():
    for number, text in enumerate(("." * 200000, "0123456789abcdef" * 12500,
                                   "word " * 40000, "deadbeef" * 25000)):
        assert len(text) == 200000
        expect(mask(text), text, counts_of(), "long text " + str(number))
    expect(mask((V4_A + " ") * 20000), "addr-1 " * 20000,
           counts_of(addr_occurrences=20000, addr_distinct=1), "many addresses")


def test_dense_run_bounded_memory_and_time():
    # P6: one run of 199999 characters, every place of it a candidate start.
    # The choice keeps four tables of machine integers per run and no list of
    # candidates, and the output is joined once.
    text = ":".join([V4_A] * 20000)
    assert len(text) == 199999
    expected = ":".join(["addr-1"] * 20000)
    started = time.perf_counter()
    result = mask(text)
    elapsed = time.perf_counter() - started
    expect(result, expected, counts_of(addr_occurrences=20000, addr_distinct=1), "dense run")
    assert elapsed < 10, "dense run took " + str(elapsed) + " s"
    tracemalloc.start()
    try:
        mask(text)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < 16 * 1024 * 1024, "dense run peak " + str(peak) + " bytes"


def test_many_short_lines():
    text = "x\n" * 300000
    expect(mask(text), text, counts_of(), "short lines")
    text = QUEUED + "a\n" + "b\n" * 200000 + INFO + "end\n"
    expect(mask(text), QUEUED + note("out", 200001, 200000) + "\n" + INFO + "end\n",
           counts_of(chat_out=1, lines_dropped=200000), "long removal")


def test_mask_revision():
    check_revision()


# ---- negative controls: each rule swapped for a wrong one ------------------

def expect_attr_fails(target, name, wrong, check, message):
    """check passes as it is, and fails at the assertion whose message is
    message once target.name is set to wrong; a failure at any other
    assertion does not count. Restored in finally."""
    check()
    original = getattr(target, name)
    setattr(target, name, wrong)
    try:
        try:
            check()
        except AssertionError as error:
            # Under pytest the message is the first line of the error text.
            failed_at = str(error).partition("\n")[0]
            assert failed_at == message, ("the check failed at " + repr(failed_at)
                                          + ", not at " + repr(message))
        else:
            raise AssertionError("the check still passes with a wrong " + name)
    finally:
        setattr(target, name, original)


def expect_check_fails(name, wrong, check, message):
    expect_attr_fails(m, name, wrong, check, message)


def wrapped(name, change):
    """A wrong version of m.name: change(original, *args)."""
    original = getattr(m, name)

    def wrong(*args):
        return change(original, *args)
    return wrong


def ends_filter(keep):
    """A wrong place_ends that drops each end e of an address at line[start]
    for which keep(line, start, e) is false."""
    def change(original, line, start, run_end):
        return [end for end in original(line, start, run_end) if keep(line, start, end)]
    return wrapped("place_ends", change)


def greedy_choice(key, limit=None):
    """A wrong choose_parses: the addresses taken one by one in key order,
    each one that overlaps none taken before (at most limit of them)."""
    def choose(line, run_start, run_end):
        size = run_end - run_start
        parses = [(start, end) for start in range(run_start, run_end)
                  for end in m.place_ends(line, start, run_end)]
        taken = []
        for parse in sorted(parses, key=lambda p: key(p[0], p[1])):
            if limit is not None and len(taken) >= limit:
                break
            if all(parse[1] <= other[0] or parse[0] >= other[1] for other in taken):
                taken.append(parse)
        pick = [-1] * size
        far = [0] * size
        for start, end in parses:
            far[start - run_start] = max(far[start - run_start], end)
        for start, end in taken:
            pick[start - run_start] = end
        return pick, far
    return choose


# Addresses.

def test_control_ipv4_reader_off():
    expect_check_fails("part_ends", lambda line, index, run_end: [], check_bare_ipv4,
                       "bare ipv4: text")


def test_control_decimal_only_quads():
    def decimal_only(original, line, index, run_end):
        return [(end, value) for end, value in original(line, index, run_end)
                if line[index] != "0" or end == index + 1]
    expect_check_fails("part_ends", wrapped("part_ends", decimal_only),
                       check_hex_and_octal_quads, "hex and octal: text")


def test_control_ipv6_switched_off():
    expect_check_fails("parse_ipv6", lambda text: None, check_ipv6_forms, "ipv6 forms: text")


def test_control_port_swallowed():
    def to_run_end(original, line, run_start, run_end):
        return [(start, end, span_start, run_end)
                for start, end, span_start, _ in original(line, run_start, run_end)]
    expect_check_fails("run_spans", wrapped("run_spans", to_run_end), check_port_kept,
                       "port kept: text")


def test_control_port_with_leading_zero_refused():
    expect_check_fails("place_ends", ends_filter(
        lambda line, start, end: not line.startswith(":0", end)),
        check_port_with_leading_zeros, "port zeros: text")


def test_control_no_start_after_colon():
    def run_start_only(original, line, index):
        if index > 0 and line[index - 1] in ".:":
            return False
        return original(line, index)
    expect_check_fails("can_start", wrapped("can_start", run_start_only),
                       check_colon_before_address, "colon before: text")


def test_control_no_start_on_colon():
    def no_colon(original, line, index):
        return line[index] != ":" and original(line, index)
    expect_check_fails("can_start", wrapped("can_start", no_colon),
                       check_host_colon_before_mapped, "host colon mapped: text")


def test_control_no_start_on_colon_mapped_alone():
    def no_colon(original, line, index):
        return line[index] != ":" and original(line, index)
    expect_check_fails("can_start", wrapped("can_start", no_colon),
                       check_mapped_alone_and_bracketed, "mapped alone: text")


def test_control_leftmost_parse_first():
    # The rule before M12: the first place that parses, with its longest parse.
    leftmost = greedy_choice(lambda start, end: (start, start - end))
    expect_check_fails("choose_parses", leftmost, check_host_colon_before_mapped,
                       "host colon mapped: text")


def test_control_choice_takes_one_parse_per_run():
    # The two addresses do not overlap, so only taking every one matters: this
    # choice takes the first address of a run and no more. The second address
    # then gets no label, and its digits touch no taken address, so the
    # backstop has no label to grow.
    first_only = greedy_choice(lambda start, end: (start, start - end), limit=1)
    expect_check_fails("choose_parses", first_only, check_two_addresses_in_one_run,
                       "two in run 0: text")


def test_control_longest_single_parse_first():
    # An earlier rule: the longest parse first, then each side on its own.
    longest = greedy_choice(lambda start, end: (start - end, start))
    expect_check_fails("choose_parses", longest, check_ipv4_colon_ipv6,
                       "ipv4 colon ipv6: text")


def test_control_tie_rule_dropped():
    expect_check_fails("follows_word", lambda line, index: False, check_tie_after_word_colon,
                       "tie ascii: text")


def test_control_tie_class_ascii_only():
    ascii_word = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_")
    expect_check_fails("follows_word", lambda line, index: index > 0 and line[index - 1] in ascii_word,
                       check_tie_after_word_colon, "tie unicode: text")


def test_control_backstop_dropped():
    for check, message in ((check_five_parts_no_digit_left, "five parts 0: text"),
                           (check_open_end_then_port, "open end port: text")):
        expect_check_fails("readable_char", lambda ch: False, check, message)


def test_control_no_end_before_period():
    expect_check_fails("place_ends", ends_filter(
        lambda line, start, end: end >= len(line) or line[end] != "."),
        check_sentence_final_ipv6, "sentence final: text")


def test_control_unicode_neighbour_blocks_an_address():
    expect_check_fails("place_ends", ends_filter(
        lambda line, start, end: end >= len(line) or not line[end].isalnum()),
        check_non_ascii_neighbour, "non-ascii neighbour: text")


def test_control_dash_blocks_an_address():
    def after_dash(original, line, index):
        return (index == 0 or line[index - 1] != "-") and original(line, index)
    expect_check_fails("can_start", wrapped("can_start", after_dash),
                       check_percent_and_digit_before_address, "percent digit: text")


def test_control_letters_block_an_address():
    def after_letter(original, line, index):
        before = line[index - 1] if index > 0 else " "
        return not (before == "_" or ("a" <= before.lower() <= "z")) and original(line, index)
    expect_check_fails("can_start", wrapped("can_start", after_letter),
                       check_glued_to_letters, "glued: text")


def test_control_digit_blocks_an_address():
    # The rule before P1: no address begins right behind a digit.
    def after_digit(original, line, index):
        return (index == 0 or line[index - 1] not in "0123456789") and original(line, index)
    expect_check_fails("can_start", wrapped("can_start", after_digit),
                       check_digit_neighbours, "digit before: text")


def test_control_overflowing_part_hides_the_shorter_one():
    # The rule before P1: a part is read to its end, and an overflow there
    # leaves no address.
    def greedy_part(original, line, index, run_end):
        ends = original(line, index, run_end)
        if ends and ends[-1][0] < run_end and line[ends[-1][0]] not in ".:":
            return []
        return ends
    expect_check_fails("part_ends", wrapped("part_ends", greedy_part),
                       check_overflowing_last_part, "hex overflow: text")


def test_control_part_length_bound_put_back():
    def bounded(original, line, index, run_end):
        ends = original(line, index, run_end)
        if ends and ends[-1][0] - index > 12:
            return []
        return ends
    expect_check_fails("part_ends", wrapped("part_ends", bounded),
                       check_zero_padded_part, "zero padded: text")


def test_control_zone_kept():
    expect_check_fails("zone_end", lambda line, end, limit: end, check_zone_dropped,
                       "zone dropped: text")


def test_control_zone_length_capped():
    def capped(original, line, end, limit):
        return min(original(line, end, limit), end + 1 + 52)
    expect_check_fails("zone_end", wrapped("zone_end", capped), check_long_zone,
                       "long zone 53: text")


def test_control_zone_passes_the_next_address():
    def unlimited(original, line, end, limit):
        return original(line, end, len(line))
    expect_check_fails("zone_end", wrapped("zone_end", unlimited),
                       check_zone_stops_at_next_address, "zone stop 0: text")


RUN_CHARS = frozenset("0123456789abcdefABCDEFxX:.")


def test_control_run_length_limit_put_back():
    def limited(original, line, index):
        first = index
        while first > 0 and line[first - 1] in RUN_CHARS:
            first -= 1
        last = index
        while last < len(line) and line[last] in RUN_CHARS:
            last += 1
        return last - first <= 64 and original(line, index)
    expect_check_fails("can_start", wrapped("can_start", limited), check_long_runs,
                       "long runs 10: text")


def test_control_new_label_for_every_occurrence():
    def always_new(table, packed):
        label = "addr-" + str(len(table) + 1)
        table[("occurrence", len(table))] = label
        return label
    expect_check_fails("label_for", always_new, check_same_label_for_repeats, "repeats: text")


def test_control_mapped_form_gets_its_own_label():
    def own_label(table, packed):
        label = table.get(packed)
        if label is None:
            label = "addr-" + str(len(table) + 1)
            table[packed] = label
        return label
    expect_check_fails("label_for", own_label, check_mapped_label, "mapped label: text")


def test_control_label_shaped_line_taken_as_masked():
    def skips_labels(original, line, table, counts, out):
        if "addr-" in line:
            return False
        return original(line, table, counts, out)
    expect_check_fails("mask_addresses", wrapped("mask_addresses", skips_labels),
                       check_label_shaped_text, "label shaped: text")


# Version fields.

def test_control_version_field_never():
    expect_check_fails("in_version_field", lambda field, start, end: False,
                       check_version_fields_kept, "version kept: text")


def test_control_version_field_always():
    expect_check_fails("in_version_field", lambda field, start, end: True,
                       check_other_places_masked, "other places: text")


def test_control_version_template_loose():
    expect_check_fails("version_field", lambda line: (0, len(line)),
                       check_other_places_masked, "other places: text")


# Chat forms.

def without_marker(marker):
    original = m.chat_forms
    return lambda: tuple(form for form in original() if form[0] != marker)


def test_control_queued_form_missing():
    expect_check_fails("chat_forms", without_marker("[CHAT] queued: "), check_queued_form,
                       "queued: text")


def test_control_received_form_missing():
    expect_check_fails("chat_forms", without_marker("[CHAT] <- "), check_received_form,
                       "received: text")


def test_control_sent_form_missing():
    expect_check_fails("chat_forms", without_marker("[CHAT] -> sent: "), check_sent_form,
                       "sent: text")


def test_control_size_only_form_listed():
    original = m.chat_forms
    expect_check_fails("chat_forms", lambda: original() + (("[CHAT] -> sent ", "out"),),
                       check_size_only_form, "size only: text")


def test_control_directions_swapped():
    original = m.chat_forms

    def swapped():
        return tuple((marker, "in" if direction == "out" else "out")
                     for marker, direction in original())
    expect_check_fails("chat_forms", swapped, check_directions, "directions: text")


def test_control_kind_ignored():
    expect_check_fails("masks_chat", lambda kind: True, check_chat_evidence_kind,
                       "evidence kind: text")


def test_control_marker_by_table_order():
    def table_order(line):
        for marker, direction in m.chat_forms():
            at = line.find(marker)
            if at >= 0:
                return at + len(marker), direction
        return None
    expect_check_fails("find_chat_form", table_order, check_first_marker_wins,
                       "first marker: text")


def test_control_counts_utf8_bytes():
    expect_check_fails("char_count", lambda text: len(text.encode("utf-8")),
                       check_non_ascii_counts, "non-ascii counts: text")


# Removal.

def test_control_continuation_left_in_place():
    expect_check_fails("is_record_start", lambda line: True, check_continuation_dropped,
                       "continuation: text")


def test_control_empty_line_starts_a_record():
    def empty_starts(original, line):
        return line == "" or original(line)
    expect_check_fails("is_record_start", wrapped("is_record_start", empty_starts),
                       check_continuation_dropped, "continuation: text")


def test_control_loose_loader_form():
    def loose(line):
        return line.startswith("[Info")
    expect_check_fails("is_loader_line", loose, check_continuation_dropped,
                       "continuation: text")


def capped_record_start():
    """A wrong is_record_start that ends every removal after 50 lines."""
    original = m.is_record_start
    calls = [0]

    def capped(line):
        calls[0] += 1
        return calls[0] > 51 or original(line)
    return capped


def test_control_removal_capped():
    expect_check_fails("is_record_start", capped_record_start(), check_removal_has_no_cap,
                       "no cap: text")


def test_control_fragment_removal_capped():
    expect_check_fails("is_record_start", capped_record_start(), check_fragment_has_no_cap,
                       "fragment no cap: text")


def test_control_loose_section_header():
    # The rule before P3: a line that begins and ends like a header is one.
    starts = ("===== BepInEx LogOutput-prev.log [", "===== BepInEx LogOutput.log [",
              "===== Unity Player.log [")

    def loose(line):
        return line == AUDIO_HEADER or (line.startswith(starts) and line.endswith(" ====="))
    expect_check_fails("is_section_header", loose, check_malformed_header_is_chat,
                       "malformed header 0: text")


# The gap rule and the Unity section.

def test_control_gap_after_cut_mark_off():
    expect_check_fails("is_cap_mark", lambda line: False, check_gap_tail_chat_continuation,
                       "gap tail: text")


def test_control_record_start_rejected_after_cut_mark():
    expect_check_fails("is_loader_line", lambda line: False, check_record_after_the_cut_mark,
                       "record after cut: text")


def test_control_section_header_not_recognised():
    expect_check_fails("is_section_header", lambda line: False,
                       check_section_start_line_removed, "section start: text")


def test_control_gap_rule_in_every_section_unity_lines():
    expect_check_fails("is_loader_section", lambda header: True, check_unity_lines_kept,
                       "unity lines: text")


def test_control_cut_gap_only_in_loader_sections():
    # The rule before P4: the Unity section keeps the lines behind a cut mark.
    def loader_only(line, loader_form):
        return loader_form and (m.is_cap_mark(line) or m.is_section_header(line))
    expect_check_fails("opens_gap", loader_only, check_unity_tail_after_cut_withheld,
                       "unity tail: text")


def test_control_older_bundle_without_loader_sections():
    expect_check_fails("is_loader_section", lambda header: False, check_older_client_bundle,
                       "older client 0: text")


def test_control_unity_chat_form_missing():
    expect_check_fails("chat_forms", without_marker("[CHAT] queued: "),
                       check_unity_chat_form_masked, "unity chat: text")


def test_control_fragment_rule_off():
    expect_check_fails("is_cap_mark", lambda line: False, check_fragment, "fragment: text")


# Input imitating output (M1).

def test_control_note_shaped_body_taken_as_masked():
    def skips_notes(original, line):
        hit = original(line)
        if hit is not None and NOTE_RE.fullmatch(line, hit[0]) is not None:
            return None
        return hit
    expect_check_fails("find_chat_form", wrapped("find_chat_form", skips_notes),
                       check_note_shaped_message, "note shaped: text")


def test_control_fragment_note_taken_as_masked():
    def note_starts(original, line):
        return line.startswith("<fragment after the log cap, ") or original(line)
    expect_check_fails("is_record_start", wrapped("is_record_start", note_starts),
                       check_fragment_note_shaped, "fragment note: text")


def test_control_identity_mask():
    def identity(text, kind="bundle"):
        return m.MaskResult(text, counts_of(), m.MASK_REVISION)
    expect_check_fails("mask_log_text", identity, check_second_pass, "second pass: first hides")


# Line ends (M6).

def lf_only(text):
    start = 0
    while True:
        at = text.find("\n", start)
        if at < 0:
            break
        yield start, at, at + 1
        start = at + 1
    if start < len(text):
        yield start, len(text), len(text)


def test_control_lone_cr_not_a_line_end():
    expect_check_fails("iter_lines", lf_only, check_lone_cr_splits, "lone cr: text")


def test_control_note_takes_last_removed_line_end():
    def last_removed_end(own_end, last_removed):
        return own_end if last_removed is None else last_removed
    expect_check_fails("kept_line_end", last_removed_end, check_note_keeps_own_line_end,
                       "own line end: text")


# The public call (M7, M9).

def test_control_default_kind_changed():
    expect_attr_fails(m.mask_log_text, "__defaults__", ("chat_evidence",), check_default_kind,
                      "default kind: text")


def test_control_empty_function_body():
    def empty(text, kind="bundle"):
        pass
    expect_check_fails("mask_log_text", empty, check_revision, "revision: type")


# ---- the route manifest's fold by name ---------------------------------------
# The route manifest gate (test_route_manifest_net_seat.py) resolves a bare name
# in every api module and folds each match into a route's fingerprint. A name
# that log_text_mask.py binds at its top level and that another api module also
# spells would put this module into the fingerprints of routes that never run
# it, and every change here would move them. So every import here is aliased
# with the module's own prefix, and the check below requires that no other api
# module spells any top-level name of this module.

API_DIR = os.path.join(HERE, "..", "api")


def _module_level_names(source):
    """The names a module binds at its top level: defs, classes, assigned
    names and import aliases."""
    names = set()
    for node in ast.parse(source).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            for target in (node.targets if isinstance(node, ast.Assign) else [node.target]):
                names.update(n.id for n in ast.walk(target) if isinstance(n, ast.Name))
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names.update((a.asname or a.name).split(".")[0] for a in node.names)
    return names


def _spelled_names(source):
    """Every name a module spells bare anywhere: a Name, a def or class name,
    an import alias or a parameter."""
    names = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.alias):
            names.add((node.asname or node.name).split(".")[0])
        elif isinstance(node, ast.arg):
            names.add(node.arg)
    return names


def _clashes(mine, others):
    return {name: sorted(fn for fn, spelled in others.items() if name in spelled)
            for name in sorted(mine) if any(name in spelled for spelled in others.values())}


def test_no_module_level_name_is_spelled_by_another_api_module():
    with open(os.path.join(API_DIR, "log_text_mask.py"), encoding="utf-8") as handle:
        mine = _module_level_names(handle.read())
    # The reader sees the aliased imports and the renamed constant, so the
    # check runs over what the module really binds.
    assert {"_ltm_ipaddress", "_ltm_re", "_ltm_array", "_ltm_dataclass", "_ltm_Dict",
            "_ltm_Iterator", "_ltm_List", "_ltm_Optional", "_ltm_Sequence", "_ltm_Tuple",
            "_LTM_VERSION", "mask_log_text", "MaskResult", "MASK_REVISION"} <= mine, sorted(mine)
    others = {}
    for name in sorted(os.listdir(API_DIR)):
        path = os.path.join(API_DIR, name)
        if name.endswith(".py") and name != "log_text_mask.py" and os.path.isfile(path):
            with open(path, encoding="utf-8") as handle:
                others[name] = _spelled_names(handle.read())
    assert len(others) >= 30, sorted(others)
    assert _clashes(mine, others) == {}


def test_the_spelling_check_finds_a_plain_import_and_a_shared_name():
    others = {"x.py": _spelled_names("import re\nimport ipaddress\n\n"
                                     "def mask_log_text(a):\n    return re.sub('a', '', a)\n")}
    mine = _module_level_names("import re\nimport ipaddress as _i\nLIST = 1\n\n"
                               "def mask_log_text(raw):\n    return raw\n")
    assert _clashes(mine, others) == {"mask_log_text": ["x.py"], "re": ["x.py"]}

"""The shop and artist 409 refusals that carry no machine code reach the
player translated, and so do the tournament bracket and list surfaces.

The server sends six refusals as plain English 409 details with no machine
code: the per-item client floor (migration 397) from the shop purchase route
and the artist gift route, the music album floor and the approved-but-not-
shipped cosmetic from the purchase route, and the not-yet-shipped cosmetic
from the artist gift and set-stock routes. The client recognises each by its
status and exact detail in ServerTextRules (NativeUI.TrShopRefusal calls it),
reading the body structurally, and shows the catalogue row instead of the raw
body. The one exception is the music album floor: the albums were withdrawn
after community feedback (every purchase refunded in full), this client lists
none to buy, so it maps that detail to nothing; the server still sends it to
older clients, and test_the_withdrawn_album_floor_is_not_mapped holds both.

The same lane routes the tournament bracket's "BYE" / "TBD" labels, the time
slot's "(TBD)", and the tournament page's status, deadline, countdown, room
code, signup placement and in-game indicator text through the catalogue, and
adds the live shop names "Straw Hat", "FloraBelle", "Red mouth", "Soft eyes"
and "Clavar la Bala" to the shop snapshot the extractor registers.

These tests read source only (no build, no database). They fail if the server
rewords a detail without the client following, if the helper stops matching
or translating one, if a purchase, gift or set-stock failure site stops
routing its answer through the helper, if a bracket, slot or tournament label
goes back to a raw literal, if the snapshot loses a name, or if a bundled
catalogue loses a row.
"""
import ast
import io
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]

G1 = "This item requires a newer mod version"
G2 = ("This item requires a newer mod version than the recipient has used; "
      "they need to update the mod first")
ALBUM = "This album requires a newer mod version"
UNSHIPPED_BUY = "This cosmetic is approved but has not shipped in the mod yet"
UNSHIPPED_GIFT = "This cosmetic has not shipped in the mod yet and cannot be gifted"
UNSHIPPED_STOCK = "This cosmetic has not shipped in the mod yet; stock stays closed until it does"

# detail -> the main.py route function that raises it as a 409
REFUSALS = {G1: "purchase_item", G2: "artist_gift", ALBUM: "purchase_item",
            UNSHIPPED_BUY: "purchase_item", UNSHIPPED_GIFT: "artist_gift",
            UNSHIPPED_STOCK: "artist_set_stock"}
# The details the client maps: every refusal but the withdrawn album floor.
MAPPED = {s: fn for s, fn in REFUSALS.items() if s != ALBUM}


def _read(rel):
    return io.open(str(ROOT / rel), encoding="utf-8").read()


def _server_409_details():
    """{function name: [detail constants of every HTTPException(409, ...)]}."""
    tree = ast.parse(_read("backend/api/main.py"))
    out = {}
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for node in ast.walk(fn):
            if not (isinstance(node, ast.Call) and getattr(node.func, "id", None) == "HTTPException"):
                continue
            kw = {k.arg: k.value for k in node.keywords}
            code = kw.get("status_code")
            detail = kw.get("detail")
            if (isinstance(code, ast.Constant) and code.value == 409
                    and isinstance(detail, ast.Constant) and isinstance(detail.value, str)):
                out.setdefault(fn.name, []).append(detail.value)
    return out


def _member(src, signature):
    """The body of the C# member whose declaration line contains signature,
    by brace matching from the first '{' after it."""
    i = src.index(signature)
    assert src.count(signature) == 1, signature
    b = src.index("{", i)
    depth = 0
    for j in range(b, len(src)):
        if src[j] == "{":
            depth += 1
        elif src[j] == "}":
            depth -= 1
            if depth == 0:
                return src[b:j + 1]
    raise AssertionError("unbalanced member " + signature)


def _helper():
    return _member(_read("plugin/ServerTextRules.cs"), "private static string TrRefusalDetail(int status, string d)")


def test_server_still_sends_every_detail_as_409():
    details = _server_409_details()
    for s, fn in REFUSALS.items():
        assert s in details.get(fn, []), (fn, s, details.get(fn))


def test_helper_matches_each_detail_and_returns_its_catalogue_row():
    # Round 2 moved the six onto the full refusal map (status plus exact
    # detail), round 3 into ServerTextRules with a structural read of the
    # body; test_i18n_late_label_coverage.py proves the map's coverage.
    assert ("internal static string TrShopRefusal(string resp) => ServerTextRules.TrRefusal(resp);"
            in _read("plugin/NativeUI.cs"))
    tr = _member(_read("plugin/ServerTextRules.cs"), "internal static string TrRefusal(string resp)")
    assert "if (r.Detail != null) return TrRefusalDetail(r.Status, r.Detail);" in tr
    body = _helper()
    assert 'string k = status + "|" + d;' in body
    for s in MAPPED:
        lit = '"%s"' % s
        assert body.count('if (k == "409|%s") return I18n.Tr(%s);' % (s, lit)) == 1, s
        assert body.count('return I18n.Tr(%s);' % lit) == 1, s


def test_the_withdrawn_album_floor_is_not_mapped():
    # The server still raises it (test_server_still_sends_every_detail_as_409
    # keeps ALBUM in REFUSALS); the client shows nothing of its own for it and
    # no longer harvests its text.
    assert ALBUM in REFUSALS and ALBUM not in MAPPED
    rules = _read("plugin/ServerTextRules.cs")
    assert '"%s"' % ALBUM not in rules, "the withdrawn album floor is mapped again"
    assert "music_purchase_requires_update" not in rules.split("TrRefusalObject(int status, string code)", 1)[1].split("\n        }", 1)[0]
    assert '"%s",' % ALBUM not in _read("plugin/I18nSourceKeys.g.cs")
    # Control: the same scan sees a mapped detail.
    assert '"%s"' % G1 in rules


# -- a small reader of C# expressions, for the gift and set-stock callbacks ---
# It skips string and char literals (with interpolation holes), comments and
# bracketed groups, so a call's arguments and a conditional's branches are read
# by their real boundaries, never by a regular expression that could stop at,
# or run past, the wrong parenthesis. Anything it cannot read fails closed.
_CS_OPEN = {"(": ")", "[": "]", "{": "}"}


def _cs_string_end(src, i):
    """Index just past the string literal starting at src[i] (", @", $", $@" or @$")."""
    j, verbatim, interp = i, False, False
    while src[j] in "@$":
        verbatim, interp, j = verbatim or src[j] == "@", interp or src[j] == "$", j + 1
    assert src[j] == '"', ("not a string literal", src[i:i + 40])
    j += 1
    while True:
        c = src[j]
        if c == "\\" and not verbatim:
            j += 2
        elif c == '"' and verbatim and src[j + 1:j + 2] == '"':
            j += 2
        elif c == '"':
            return j + 1
        elif interp and c == "{" and src[j + 1:j + 2] == "{":
            j += 2
        elif interp and c == "{":
            j = _cs_scan(src, j + 1, "}") + 1
        else:
            j += 1


def _cs_scan(src, j, stop):
    """Walks C# code from j; returns the index of the first character of `stop`
    met outside literals, comments and bracketed groups (len(src) if none)."""
    while j < len(src):
        c, k = src[j], j
        while k < len(src) and k - j < 2 and src[k] in "@$":
            k += 1
        if src[k:k + 1] == '"':
            j = _cs_string_end(src, j)
        elif c == "'":
            j = src.index("'", j + 3 if src[j + 1] == "\\" else j + 2) + 1
        elif src.startswith("//", j):
            n = src.find("\n", j)
            j = len(src) if n < 0 else n
        elif src.startswith("/*", j):
            j = src.index("*/", j) + 2
        elif c in stop:
            return j
        elif c in _CS_OPEN:
            e = _cs_scan(src, j + 1, _CS_OPEN[c])
            assert e < len(src), ("unbalanced C#", src[j:j + 60])
            j = e + 1
        else:
            assert c not in ")]}", ("unbalanced C#", src[max(0, j - 60):j + 1])
            j += 1
    return j


def _cs_args(src, i):
    """(the top-level arguments, stripped; the index past the closing parenthesis)
    of the argument list whose "(" is src[i]."""
    assert src[i] == "(", src[i:i + 40]
    args, j = [], i + 1
    while True:
        e = _cs_scan(src, j, ",)")
        assert e < len(src), ("unclosed argument list", src[i:i + 60])
        args.append(src[j:e].strip())
        if src[e] == ")":
            return args, e + 1
        j = e + 1


def _cs_ternary(expr):
    """(condition, then, else) when expr's top level holds exactly one '?' and
    one ':' after it, else None. Every '?' or ':' outside literals and brackets
    counts, so a nested conditional, '??', '?.', a nullable type or '::' at the
    top level is not read (it fails closed); a nested conditional in a branch
    must stand in parentheses."""
    marks, j = [], 0
    while True:
        j = _cs_scan(expr, j, "?:")
        if j >= len(expr):
            break
        marks.append((j, expr[j]))
        j += 1
    if [m for _, m in marks] != ["?", ":"]:
        return None
    q, c = marks[0][0], marks[1][0]
    return expr[:q].strip(), expr[q + 1:c].strip(), expr[c + 1:].strip()


def _failure_words_are_resp(expr):
    """True when expr is `ok ? <anything> : resp`: on a failure the server's words, as they came."""
    t = _cs_ternary(expr)
    return t is not None and t[0] == "ok" and t[2] == "resp"


def _artist_callback_shape(native, call):
    """'old' when ApiClient.<call>(...)'s last argument is exactly
    (ok, resp) => ShowArtistResult(ok, ok ? ... : resp); 'ticketed' when it is exactly
    TicketedArtist(<surface>, (ok, resp) => ok ? ... : resp); else None. The call must
    be a statement of its own."""
    head = "ApiClient.%s" % call
    args, end = _cs_args(native, native.index(head + "(") + len(head))
    if not native[end:].lstrip().startswith(";"):
        return None
    cb = " ".join(args[-1].split())
    lam = re.match(r"\(ok, resp\) => ", cb)
    if lam and cb.startswith("ShowArtistResult(", lam.end()):
        inner, e = _cs_args(cb, lam.end() + len("ShowArtistResult"))
        if e == len(cb) and len(inner) == 2 and inner[0] == "ok" and _failure_words_are_resp(inner[1]):
            return "old"
    if cb.startswith("TicketedArtist("):
        inner, e = _cs_args(cb, len("TicketedArtist"))
        if e == len(cb) and len(inner) == 2:
            words = re.match(r"\(ok, resp\) => ", inner[1])
            if words and _failure_words_are_resp(inner[1][words.end():]):
                return "ticketed"
    return None


def _flat_member(src, signature):
    """_member's body with every run of whitespace made one space."""
    return " ".join(_member(src, signature).split())


def test_every_purchase_gift_and_stock_failure_routes_through_the_helper():
    native = _read("plugin/NativeUI.cs")
    ladders = _read("plugin/TitleLaddersUI.cs")
    frame = 'I18n.TrF("<color=#FF8888>Purchase failed: {0}</color>", '
    assert native.count(frame + "TrShopRefusal(resp) ?? resp)") == 1
    assert native.count(frame) == 1, "a Shop purchase failure site does not use the helper"
    assert ladders.count(frame + "NativeUI.TrShopRefusal(resp) ?? resp)") == 1
    assert ladders.count(frame) == 1, "a ladder purchase failure site does not use the helper"
    # every client purchase goes through one of those two callbacks (the shop
    # row's second, price-attested call left with the withdrawn music albums)
    assert len(re.findall(r"ApiClient\.PurchaseItem\(", native)) == 1
    assert len(re.findall(r"ApiClient\.PurchaseItem\(", ladders)) == 1
    show = _member(native, "private static void ShowArtistResult(bool ok, string msg)")
    # the mapping is the body's first statement, so nothing before it changes msg
    assert _flat_member(native, "private static void ShowArtistResult(bool ok, string msg)").startswith(
        "{ string known = ok ? null : TrShopRefusal(msg); "), "ShowArtistResult does not map msg first"
    assert 'known != null ? I18n.TrF("Failed: {0}", known)' in show
    # the gift and set-stock answers reach ShowArtistResult unchanged on failure.
    # Each call's last argument (read by _cs_args, never by a pattern) is one of
    # two callbacks whose failure branch is exactly resp (read by _cs_ternary):
    # the first shape, (ok, resp) => ShowArtistResult(ok, ok ? ... : resp); or,
    # since CLIENT-FOLD-7 FIX 1's P2-F1, TicketedArtist(<surface>, (ok, resp) =>
    # ok ? ... : resp). The second counts only while the chain passes those
    # words on unchanged, read as whole bodies (or, for ShowArtistResultAt, its
    # first statement) so that no added statement can replace them: Ticketed
    # hands the answer to its completion, and TicketedArtist's completion gives
    # words(ok, resp) to ShowArtistResult, directly or through
    # ShowArtistResultAt while the page ticket is due (after the page is left,
    # P2-F1 shows the action's title and outcome alone, by design).
    ticketed = []
    for call in ("ArtistGift", "ArtistSetStock"):
        sites = re.findall(r"ApiClient\.%s\(" % call, native)
        assert len(sites) == 1, call
        shape = _artist_callback_shape(native, call)
        assert shape in ("old", "ticketed"), call
        if shape == "ticketed":
            ticketed.append(call)
    if ticketed:
        assert _flat_member(native, "private static Action<bool, string> Ticketed(Action<int, bool, string> done)") == (
            "{ int ticket = SurfaceTicket(); return (ok, resp) => done(ticket, ok, resp); }"), (
            "Ticketed does not pass the answer on", ticketed)
        ta = _flat_member(native, "private static Action<bool, string> TicketedArtist(string surface, Func<bool, string, string> words)")
        direct = ta == "{ return Ticketed((ticket, ok, resp) => ShowArtistResult(ok, words(ok, resp))); }"
        via_at = ta == "{ return Ticketed((ticket, ok, resp) => ShowArtistResultAt(ticket, surface, ok, () => words(ok, resp))); }"
        assert direct or via_at, ("TicketedArtist does not pass the words on to ShowArtistResult", ticketed)
        if via_at:
            at = _flat_member(native, "private static void ShowArtistResultAt(int ticket, string surface, bool ok, Func<string> words)")
            assert at.startswith("{ if (SurfaceDue(ticket)) { ShowArtistResult(ok, words()); return; } "), (
                "ShowArtistResultAt does not pass the words on to ShowArtistResult", ticketed)


# -- the tournament surfaces --------------------------------------------------

# keys this lane added that a tournament site shows through I18n.Tr / TrF
TOURNAMENT_KEYS = [
    "Reconnecting to {0} (region {1})", "default",
    " starts in <color=#FFDE88>{0}:{1:00}</color>",
    "  <color=#7FE8C3>(Play Now sent - waiting on opponent)</color>",
    "  <color=#888>(both press Play Now to skip the break)</color>",
    "Next match (R{0}{1}): vs <color=#FFDE88>{2}</color> -{3}{4}",
    "<color=#60FF80>both ready - connecting...</color>",
    "<color=#FFD94D>waiting on opponent to ready</color>",
    "<color=#FF9060>press Ready Up</color>",
    "Tournament match starting vs {0}",
    "Room code: <color=#C0E0FF>{0}</color>{1}  <color=#888>(if auto-connect fails, "
    "Reconnect or join via Private Lobby)</color>",
    "<color=#FFD850>1st</color>", "<color=#C0C0C0>2nd</color>", "<color=#CD7F32>3rd</color>",
    "<color=#FFD850>CHAMPION</color>", "<color=#FF6060>FORFEIT</color>",
    "<color=#60FF60>ready</color>",
    "<i>Bracket revealed when the tournament starts ({0}).</i>",
    "<color=#FFD94D>{0}/{1}</color> <color=#888>({2} live)</color>",
    "forfeit", "double forfeit",
    "<color=#FFD94D>* {0} TOURNAMENT GAME - vs {1}  (results auto-recorded)</color>",
    "SYNC", "ASYNC",
]
# existing keys the tournament sites now reuse
REUSED_KEYS = [
    "vs {0}", " 3rd Place", "opponent",
    "Your match (R{0}{1}): vs <color=#FFDE88>{2}</color>",
    "<color=#FFAA44>deadline: {0}d {1}h left</color>",
    "<color=#FF6060>deadline: {0}h {1}m left</color>",
    "<color=#FF4040>deadline passed</color>",
]


def test_every_tournament_key_is_shown_through_the_catalogue():
    native = _read("plugin/NativeUI.cs")
    for s in TOURNAMENT_KEYS:
        lit = '"%s"' % s
        # each new key has exactly one site, so losing its Tr loses the count
        n = native.count("I18n.Tr(%s)" % lit) + native.count("I18n.TrF(%s," % lit)
        assert n == 1, (s, n)


def test_the_tournament_sites_that_reuse_existing_keys_keep_them():
    native = _read("plugin/NativeUI.cs")
    sites = [
        # the async next-match line and the sync my-match line
        r'I18n\.TrF\("Next match \(R\{0\}\{1\}\): vs <color=#FFDE88>\{2\}</color> -\{3\}\{4\}",\s+'
        r'm\.round, m\.bracket_side == "TP" \? I18n\.Tr\(" 3rd Place"\) : "",\s+'
        r'opp2 \?\? "\?", cdown, earlyState\);',
        r'I18n\.TrF\("Your match \(R\{0\}\{1\}\): vs <color=#FFDE88>\{2\}</color>",\s+'
        r'm\.round, m\.bracket_side == "TP" \? I18n\.Tr\(" 3rd Place"\) : "",\s+'
        r'opp \?\? "\?"\)\s+\+ "  -  " \+ readyState;',
        # the in-game indicator's opponent fallback
        r'kindTag, m\.opponent_display_name \?\? I18n\.Tr\("opponent"\)\)\);',
        # the bracket list row's deadline tails
        r'deadlineLine = remaining\.TotalDays >= 1\s+'
        r'\? "   " \+ I18n\.TrF\("<color=#FFAA44>deadline: \{0\}d \{1\}h left</color>", '
        r'\(int\)remaining\.TotalDays, remaining\.Hours\)\s+'
        r': "   " \+ I18n\.TrF\("<color=#FF6060>deadline: \{0\}h \{1\}m left</color>", '
        r'remaining\.Hours, remaining\.Minutes\);',
    ]
    for pat in sites:
        assert len(re.findall(pat, native)) == 1, pat


def test_the_bracket_list_row_status_and_deadline_are_translated():
    native = _read("plugin/NativeUI.cs")
    assert native.count('UIFactory.SetText(txt, "        " + p1 + "  " + I18n.TrF("vs {0}", p2) + scoreLine + deadlineLine);') == 1
    assert native.count('m.status == "forfeit" ? I18n.Tr("forfeit")') == 1
    assert native.count('m.status == "double_forfeit" ? I18n.Tr("double forfeit")') == 1
    assert native.count('else deadlineLine = "   " + I18n.Tr("<color=#FF4040>deadline passed</color>");') == 1


# raw tournament-surface literals this lane replaced; none may come back
RAW_TOURNAMENT_LITERALS = [
    '$"        {p1}  vs  {p2}',
    '$" ({m.status.Replace',
    '$"   <color=#FFAA44>deadline:',
    '$"   <color=#FF6060>deadline:',
    '"   <color=#FF4040>deadline passed</color>"',
    '$"Reconnecting to ',
    '$" starts in ',
    '$"Next match (R',
    '$"Your match (R',
    '$"Tournament match starting vs ',
    '$"Room code: ',
    '$"<i>Bracket revealed',
    '$"<color=#FFD94D>{completed}/',
    'TOURNAMENT GAME - vs {m.',
    'status = "<color=#FFD850>1st',
    'status = "<color=#C0C0C0>2nd',
    'status = "<color=#CD7F32>3rd',
    'status = "<color=#FFD850>CHAMPION',
    'status = "<color=#FF6060>FORFEIT',
    'status = "<color=#60FF60>ready',
    ': "  <color=#888>(both press Play Now',
    '? "<color=#60FF80>both ready',
    ': "<color=#FFD94D>waiting on opponent',
    ': "<color=#FF9060>press Ready Up',
]


def test_no_replaced_tournament_literal_is_left():
    native = _read("plugin/NativeUI.cs")
    left = [s for s in RAW_TOURNAMENT_LITERALS if s in native]
    assert not left, left


# Keys this lane added, and whether the row may equal the English: FloraBelle
# and the album title Clavar la Bala are proper names and are kept as-is in
# every catalogue (the convention the "Pumpking Hat" rows follow); SYNC and
# ASYNC keep the English mode names the "Sync (weekly)" rows keep; every other
# row must be a real translation.
LANE_KEYS = dict({s: False for s in MAPPED},
                 **{"BYE": False, "TBD": False, "(TBD)": False,
                    "Straw Hat": False, "FloraBelle": True,
                    "Red mouth": False, "Soft eyes": False, "Clavar la Bala": True})
LANE_KEYS.update({s: s in ("SYNC", "ASYNC") for s in TOURNAMENT_KEYS})


def _catalogue_blocks():
    cs = _read("plugin/I18nCatalogues.cs")
    blocks = cs.split("private static readonly Dictionary<string, string> ")[1:]
    assert [b[:2] for b in blocks] == ["ES", "RU", "UK", "SV"]
    return [(b[:2], b[:b.index("\n        };")]) for b in blocks]


def _rows(body, s):
    return re.findall(r'^\s+\["%s"\] = "((?:[^"\\]|\\.)*)",$' % re.escape(s), body, re.M)


def test_every_lane_key_ships_in_every_bundled_catalogue():
    for lang, body in _catalogue_blocks():
        for s, identity_ok in LANE_KEYS.items():
            rows = _rows(body, s)
            assert len(rows) == 1, (lang, s)
            assert rows[0] and (identity_ok or rows[0] != s), (lang, s)
        for s in REUSED_KEYS:
            assert len(_rows(body, s)) == 1, (lang, s)
    keys = _read("plugin/I18nSourceKeys.g.cs")
    for s in list(LANE_KEYS) + REUSED_KEYS:
        assert keys.count('"%s",' % s) == 1, s


# -- the bracket's BYE / TBD labels and the slot's (TBD) ----------------------

def test_bracket_labels_go_through_the_catalogue():
    native = _read("plugin/NativeUI.cs")
    pair = '(m.is_bye ? I18n.Tr("BYE") : I18n.Tr("TBD"))'
    for n in ("1", "2"):
        # The graphical bracket keeps its blankNames "?" path unchanged. The
        # fence lane wraps the same fallback in its fully-vacant-bye dash,
        # (vacantBye ? "-" : <pair>); either form must route BYE/TBD through
        # the catalogue, and exactly one p<n>Name declaration may exist.
        plain = 'string p%sName = blankNames ? "?" : (m.p%s_display_name ?? %s);' % (n, n, pair)
        fenced = ('string p%sName = blankNames ? "?" : (m.p%s_display_name ?? (vacantBye ? "-" : %s));'
                  % (n, n, pair))
        assert native.count(plain) + native.count(fenced) == 1, n
        assert native.count("string p%sName = " % n) == 1, n
        # the list bracket
        assert native.count('string p%s = m.p%s_display_name ?? %s;' % (n, n, pair)) == 1
    slot = _member(native, "private static string _FmtSlot(string iso, bool includeTz = true)")
    assert 'if (string.IsNullOrEmpty(iso)) return I18n.Tr("(TBD)");' in slot


def test_no_raw_bye_or_tbd_display_literal_is_left_in_the_plugin():
    raw = re.compile(r'(?<!I18n\.Tr\()"\(?(?:BYE|TBD)\)?"')
    left = []
    for path in sorted((ROOT / "plugin").rglob("*.cs")):
        if path.name in ("I18nCatalogues.cs", "I18nSourceKeys.g.cs"):
            continue
        for k, line in enumerate(io.open(str(path), encoding="utf-8").read().splitlines(), 1):
            if line.lstrip().startswith("//"):
                continue
            if raw.search(line):
                left.append("%s:%d %s" % (path.name, k, line.strip()[:100]))
    assert not left, left


# -- the shop names -----------------------------------------------------------

def test_the_shop_snapshot_carries_every_lane_name():
    import json
    snap = json.loads(_read("tools/shop_strings.json"))["strings"]
    assert snap == sorted(snap)
    for s in ("Straw Hat", "FloraBelle", "Red mouth", "Soft eyes", "Clavar la Bala"):
        assert snap.count(s) == 1, s

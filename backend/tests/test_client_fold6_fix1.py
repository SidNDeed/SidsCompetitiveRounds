"""CLIENT-FOLD-6 FIX 1: source pins for M1 (an admin page's toast is closed and erased with its page and
with the authority), M2 (a list read keeps nothing of an older read's answer) and M3 (a moderation
answer opens a popup, or names its target, only for the page it was asked from while it is the current
request). Each claim runs three ways: on the tree (green), on a mutation (red) and on a control edit
(green). What the rules decide is executed by the client rules harness (ListState.IsCurrent, suite
"adminpage"); these pins hold the wiring, each by its operation inside its own function's span.
"""
import io
import re
from pathlib import Path

from _cs_structure import CsParseError, mask_code, strip_comments_only

PLUGIN = Path(__file__).resolve().parents[2] / "plugin"
AC, CU, NU, NA, BA = "ApiClient.cs", "CompetitiveUI.cs", "NativeUI.cs", "NativeUI.Admin.cs", "BanAdminUI.cs"
TL, PC = "TitleLaddersUI.cs", "PlayerCardsUI.cs"
COMMENT = "            /* control edit */\n"
_CACHE, _MASKED = {}, {}


def _tree():
    if not _CACHE:
        for f in (AC, CU, NU, NA, BA, TL, PC):
            with io.open(str(PLUGIN / f), encoding="utf-8") as fh:
                _CACHE[f] = fh.read()
    return dict(_CACHE)


def _mask(t):
    m = _MASKED.get(t)
    if m is None:
        m = _MASKED[t] = mask_code(t)
    return m


def _close(m, ob):
    depth = 0
    for i in range(ob, len(m)):
        if m[i] == "{":
            depth += 1
        elif m[i] == "}":
            depth -= 1
            if depth == 0:
                return i + 1
    raise CsParseError("unbalanced braces")


def _body(text, sig):
    m = _mask(text)
    at = [mo.start() for mo in re.finditer(re.escape(sig), m)]
    assert len(at) == 1, "%d blocks match %r" % (len(at), sig)
    ob = m.find("{", at[0] + len(sig))
    return strip_comments_only(text[ob:_close(m, ob)])


HEAD = re.compile(r"^[ \t]+(?:(?:public|internal|private)\s+)?static\s+[\w.<>\[\], ]+?\s(\w+)\s*\([^;{]*\)\s*\{", re.M)


def _enclosing(text, at):
    """(name, start, end) of the static method whose block holds offset `at`."""
    m = _mask(text)
    best = None
    for mo in HEAD.finditer(m, 0, at):
        ob = mo.end() - 1
        end = _close(m, ob)
        if ob < at < end:
            best = (mo.group(1), ob, end)
    assert best, "no method holds offset %d" % at
    return best


def _replace(src, f, old, new):
    s = dict(src)
    assert s[f].count(old) == 1, "edit anchor %r occurs %d times in %s" % (old, s[f].count(old), f)
    s[f] = s[f].replace(old, new, 1)
    return s


def _comment_in(f, anchor):
    return lambda src: _replace(src, f, anchor, COMMENT + anchor)


def _check(claim, mutation, control):
    src = _tree()
    claim(src)
    m = mutation(src)
    assert m != src, "the mutation changed nothing"
    try:
        claim(m)
    except CsParseError as e:
        raise AssertionError("the mutation broke parsing instead of the claim: %s" % e)
    except AssertionError:
        pass
    else:
        raise AssertionError("the mutation STAYED GREEN")
    c = control(src)
    assert c != src
    claim(c)


# == M2: the check before the first write ===================================================
#
# OPERATION: every `cb = AskList(<List>, cb);` read of ApiClient (the admin lists' read state).
# RULE: inside that read's method, `int lg = <List>.Gen;` stands once, on the line after the AskList,
# and the answer callback's first statement is `if (!<List>.IsCurrent(lg)) return;` (the quarantine's
# own flight release alone may stand before it: it writes nothing of the answer).

ASK = re.compile(r"(\w+) = AskList\((\w+List), \1\);")
M2_LISTS = {"ArtistsList", "TranslatorsList", "FlaggedList", "RejectedList", "SeriesList", "AdminsList", "MutesList", "AlertsList"}


def claim_m2(src):
    t = src[AC]
    m = _mask(t)
    reads = list(ASK.finditer(m))
    assert {mo.group(2) for mo in reads} == M2_LISTS and len(reads) == len(M2_LISTS), [mo.group(2) for mo in reads]
    for mo in reads:
        lst = mo.group(2)
        name, a, b = _enclosing(t, mo.start())
        fn = strip_comments_only(t[a:b])
        take = "int lg = %s.Gen;" % lst
        check = "if (!%s.IsCurrent(lg)) return;" % lst
        assert fn.count(take) == 1 and fn.count(check) == 1, "%s: %s / %s" % (name, fn.count(take), fn.count(check))
        after = strip_comments_only(t[mo.end():b]).lstrip()
        assert after.startswith(take), "%s: the generation is not taken right after AskList" % name
        cb = re.search(r"\(ok, (?:resp|body)\) =>\s*\{", m[mo.end():b])
        assert cb, "%s: no answer callback" % name
        first = strip_comments_only(t[mo.end() + cb.end():b]).lstrip()
        if lst == "RejectedList":
            assert first.startswith("QuarantineFlight.Release(qG);"), name
            first = first[len("QuarantineFlight.Release(qG);"):].lstrip()
        assert first.startswith(check), "%s: the answer's first statement is not the IsCurrent check: %r" % (name, first[:80])


def test_m2_every_list_read_refuses_an_older_answer_before_it_keeps_anything():
    claim_m2(_tree())


def test_m2_a_read_without_the_check_or_with_it_late_is_red():
    ctl = _comment_in(AC, "            int lg = FlaggedList.Gen;")
    _check(claim_m2, lambda s: _replace(s, AC, "                if (!FlaggedList.IsCurrent(lg)) return;   // M2 (FIX 1): an older read's answer keeps nothing of itself\n", ""), ctl)
    _check(claim_m2, lambda s: _replace(s, AC, "                if (!AdminsList.IsCurrent(lg)) return;", "                if (!AdminsList.IsCurrent(lg + 1)) return;"), ctl)
    # the quarantine's check moved below its first statement that reads the answer
    _check(claim_m2, lambda s: _replace(s, AC,
                                        "                if (!RejectedList.IsCurrent(lg)) return;   // M2 (FIX 1): an older read's answer keeps nothing of itself\n"
                                        "                if (!ok)",
                                        "                if (!ok)"), ctl)


# == M1: an admin page's toast goes with its page and the authority ===========================
#
# OPERATION: the toast slot's writers in CompetitiveUI, and every toast an admin or artist page makes.
# RULE: ShowAdminNotification marks the slot; every other writer (ShowNotification, the critical cue, the
# queue's pop) clears the mark; DropAdminData (each departure, the end of the authority) erases a marked
# slot; the draw erases it when its time is up; no admin page makes a plain toast.

ADMIN_TOASTERS = {
    NU: ("private static void ShowArtistResult(bool ok, string msg)", "private static void OnAdminQuarantineAction(",
         "private static void ShowModerationOk(int ticket,", "private static void ShowModerationLate(string surface, bool ok)"),
    CU: ("private static void SubmitFlagEvidenceVerdict(string action)", "private static void SubmitFlagRestorationComplete("),
}


def claim_m1(src):
    cu = src[CU]
    show = _body(cu, "public static bool ShowNotification(string text, Color color, float duration = 5f)")
    assert show.count("notifAdmin = false;") == 1, "a player's toast keeps an admin mark"
    crit = _body(cu, "public static void ShowNotificationCritical(string text, Color color, float duration = 5f)")
    assert crit.count("notifAdmin = false;") == 1
    adm = _body(cu, "internal static bool ShowAdminNotification(string text, Color color, float duration = 5f)")
    assert adm.count("ShowNotification(text, color, duration)") == 1 and adm.count("if (placed) notifAdmin = true;") == 1
    drop = _body(cu, "internal static void DropAdminNotifications()")
    assert drop.count("if (notifAdmin) DropAdminNotificationSlot();") == 1
    slot = _body(cu, "private static void DropAdminNotificationSlot()")
    assert slot.count('notifText = "";') == 1 and slot.count("notifTimer = 0f;") == 1 and slot.count("notifAdmin = false;") == 1
    assert _body(cu, "internal static void DropAdminData()").count("DropAdminNotifications();") == 1, "the drop leaves the toast"
    draw = _body(cu, "private static void DrawNotification()")
    assert draw.count("if (notifTimer <= 0f && notifAdmin) DropAdminNotificationSlot();") == 1, "an expired admin toast keeps its text"
    assert draw.count("notifTimer = n.dur; notifAdmin = false;") == 1, "a queued toast inherits the admin mark"
    # the slot's writers: notifText is written only by these four functions
    writers = set()
    for mo in re.finditer(r"(?<![\w.])notifText\s*=(?!=)", _mask(cu)):
        if re.search(r"static\s+string\s+$", cu[max(0, mo.start() - 40):mo.start()]):
            continue   # the field's own declaration
        writers.add(_enclosing(cu, mo.start())[0])
    assert writers == {"ShowNotification", "ShowNotificationCritical", "DrawNotification", "DropAdminNotificationSlot"}, writers
    # no admin page makes a plain toast
    for f in (NA, BA):
        assert "ShowNotification(" not in _mask(src[f]), f
    for f, sigs in ADMIN_TOASTERS.items():
        for sig in sigs:
            b = _body(src[f], sig)
            assert "ShowAdminNotification(" in b and not re.search(r"(?<![\w])ShowNotification\(", b), sig
    cos = strip_comments_only(cu)
    for line in ('ShowAdminNotification($"Approved \'{nm}\'."', 'ShowAdminNotification($"Denied \'{nm}\'."',
                 'ShowAdminNotification("Approve failed: "', 'ShowAdminNotification("Deny failed: "'):
        assert cos.count(line) == 1, line
    for sig in ("private static void ConfirmAdminBan(", "private static void PickBanLength(", "private static void StartBanLengthChange("):
        assert not re.search(r"(?<![\w])ShowNotification\(", _body(src[NU], sig)), sig


def test_m1_an_admin_pages_toast_is_erased_with_its_page_and_the_authority():
    claim_m1(_tree())


def test_m1_a_toast_left_standing_or_made_plain_is_red():
    ctl = _comment_in(CU, "            DropAdminNotifications();   // FIX 1 M1")
    _check(claim_m1, lambda s: _replace(s, CU, "            DropAdminNotifications();   // FIX 1 M1: the toasts these pages made go with them\n", ""), ctl)
    _check(claim_m1, lambda s: _replace(s, NU, "            if (SurfaceDue(ticket)) CompetitiveUI.ShowAdminNotification(message, color, duration);",
                                        "            if (SurfaceDue(ticket)) CompetitiveUI.ShowNotification(message, color, duration);"), ctl)
    _check(claim_m1, lambda s: _replace(s, CU, "            if (notifTimer <= 0f && notifAdmin) DropAdminNotificationSlot();", ""), ctl)
    _check(claim_m1, lambda s: _replace(s, CU, "            notifTimer = duration;\n            notifAdmin = false;\n            return true;",
                                        "            notifTimer = duration;\n            return true;"), ctl)
    _check(claim_m1, lambda s: _replace(s, NU, "CompetitiveUI.ShowAdminNotification(BanRules.CustomDaysRefusal()",
                                        "CompetitiveUI.ShowNotification(BanRules.CustomDaysRefusal()"), ctl)


# == M3: a moderation answer and its page ===================================================
#
# OPERATION: every completion that reaches ShowModerationRefusal / Ok / Result. RULE: each takes its
# page ticket at the send (Ticketed, or the read's own surfaceAt); the popup and the toast that names the
# target open only while SurfaceDue(ticket); otherwise ShowModerationLate, which takes no answer text.

def claim_m3(src):
    nu = src[NU]
    ref = _body(nu, "private static void ShowModerationRefusal(int ticket, string surface, string raw)")
    assert ref.count("if (SurfaceDue(ticket)) ShowInfoPopupRaw(") == 1 and ref.count("else ShowModerationLate(surface, false);") == 1
    assert "IsOpen" not in ref, "the popup follows the overlay, not the page it was asked from"
    ok = _body(nu, "private static void ShowModerationOk(int ticket, string surface, string message, Color color, float duration)")
    assert ok.count("if (SurfaceDue(ticket)) CompetitiveUI.ShowAdminNotification(message, color, duration);") == 1
    assert ok.count("else ShowModerationLate(surface, true);") == 1
    tk = _body(nu, "private static Action<bool, string> Ticketed(Action<int, bool, string> done)")
    assert tk.count("int ticket = SurfaceTicket();") == 1 and tk.count("done(ticket, ok, resp)") == 1
    code = _mask(nu)
    assert code.count("Ticketed((mtk, ok, resp) =>") == 9, code.count("Ticketed((mtk, ok, resp) =>")
    args = re.findall(r"(?<![\w])ShowModeration(?:Result|Refusal|Ok)\((?!int )(\w+)", code)
    assert args and set(args) <= {"mtk", "surfaceAt", "ticket"}, sorted(set(args))
    assert "Ticketed(" not in _body(nu, "private static void ShowModerationLate(string surface, bool ok)")


def test_m3_a_moderation_answer_opens_its_popup_only_on_its_page_while_current():
    claim_m3(_tree())


def test_m3_a_popup_on_the_overlay_alone_or_a_send_without_a_ticket_is_red():
    ctl = _comment_in(NU, "            int ticket = SurfaceTicket();")
    _check(claim_m3, lambda s: _replace(s, NU, "            if (SurfaceDue(ticket)) ShowInfoPopupRaw(", "            if (IsOpen) ShowInfoPopupRaw("), ctl)
    _check(claim_m3, lambda s: _replace(s, NU, "Ticketed((mtk, ok, resp) => ShowModerationResult(mtk, ok, I18n.Tr(\"Delete message\")",
                                        "Ticketed((mtk, ok, resp) => ShowModerationResult(SurfaceTicket(), ok, I18n.Tr(\"Delete message\")"), ctl)
    _check(claim_m3, lambda s: _replace(s, NU, "            if (SurfaceDue(ticket)) CompetitiveUI.ShowAdminNotification(message, color, duration);",
                                        "            CompetitiveUI.ShowAdminNotification(message, color, duration);"), ctl)


# == L3 and L4: the measured status and the maintenance mark ================================
#
# OPERATION: every NoteResult call of ApiClient, and the notes AnswerNote writes. RULE (L4): NoteResult
# is handed the request and raises the maintenance state only through ServerTextRules.IsMaintenance;
# no call hands it a bare status. RULE (L3): AnswerNote names BanRules.NoteStatus(answer, _answerStatus),
# and GetRequest sets the measured status around its callback and puts it back after.

def claim_l3_l4(src):
    t = src[AC]
    code = _mask(t)
    nr = _body(t, "private static void NoteResult(bool success, UnityWebRequest request)")
    assert nr.count("if (ServerTextRules.IsMaintenance(code, body)) LastResponseWasMaintenance = true;") == 1
    assert nr.count("LastResponseWasMaintenance = true") == 1 and "== 503) { LastResponseWasMaintenance" not in nr
    calls = re.findall(r"(?<![\w])NoteResult\(([^;]*?)\);", code)
    assert len(calls) == 11 and all(c in ("success, request", "false, request") for c in calls), calls
    note = _body(t, "internal static string AnswerNote(bool ok, string answer)")
    assert note.count("BanRules.NoteStatus(answer, _answerStatus)") == 1 and "StatusOf(" not in note
    m = re.search(r"long heldStatus = _answerStatus;.*?_answerStatus = request\.responseCode;\s*try\s*\{\s*callback\(success, success"
                  r".*?\}\s*finally \{ _answerStatus = heldStatus; \}", strip_comments_only(t), re.S)
    assert m and len(m.group(0)) < 700, "GetRequest's callback runs without the measured status"
    writes = re.findall(r"(?<![\w.])_answerStatus\s*=(?!=)", code)
    assert len(writes) == 2, len(writes)


def test_l3_l4_notes_carry_the_measured_status_and_only_maintenance_raises_maintenance():
    claim_l3_l4(_tree())


def test_l3_l4_a_bare_503_rule_or_a_note_without_the_measured_status_is_red():
    ctl = _comment_in(AC, "            long code = request != null ? request.responseCode : 0;")
    _check(claim_l3_l4, lambda s: _replace(s, AC, "            if (ServerTextRules.IsMaintenance(code, body)) LastResponseWasMaintenance = true;",
                                           "            if (code == 503) LastResponseWasMaintenance = true;"), ctl)
    _check(claim_l3_l4, lambda s: _replace(s, AC, "BanRules.NoteStatus(answer, _answerStatus)", "BanRules.StatusOf(answer)"), ctl)
    _check(claim_l3_l4, lambda s: _replace(s, AC, "                        finally { _answerStatus = heldStatus; }", "                        finally { }"), ctl)


# == M1, kept strings: what an admin page keeps from an answer outside the census goes with the authority ===
#
# OPERATION: the Log page's filter and page fields and the quarantine rows' entries (written by clicks and by
# the row paint, not by a request's callback, so test_client_fold_fix1's census does not see them). RULE: each
# is written once in NativeUI.DropAdminData, which ApiClient.DropAuthorityData calls.

KEPT = ('adminLogPlayer = "";', 'adminLogPlayerName = "";', 'adminLogKind = "";', 'adminLogKindLabel = "";',
        'adminLogActor = "";', 'adminLogActorName = "";', 'adminLogSearch = "";', 'adminLogAsked = "";',
        "adminLogKeys.Clear();", 'adminLogAfter = "";', "adminLogSeek = false;", "adminLogSeekAt = null;",
        'adminLogSeekAction = "";', "adminQuarantineRowBindings.Clear();")


def claim_m1_kept(src):
    b = _body(src[NA], "internal static void DropAdminData()")
    for st in KEPT:
        assert re.search(r"(?<![\w.])" + re.escape(st), b) and len(re.findall(r"(?<![\w.])" + re.escape(st), b)) == 1, st
    assert _body(src[AC], "internal static void DropAuthorityData()").count("NativeUI.DropAdminData();") == 1


def test_m1_kept_strings_go_with_the_authority():
    claim_m1_kept(_tree())


def test_m1_a_kept_string_left_standing_is_red():
    ctl = _comment_in(NA, '            adminLogPlayer = "";')
    _check(claim_m1_kept, lambda s: _replace(s, NA, '            adminLogActorName = "";\n', ""), ctl)
    _check(claim_m1_kept, lambda s: _replace(s, NA, "            adminQuarantineRowBindings.Clear();\n", ""), ctl)


# == M5: every text colour of the title ladder and the binder, judged =====================================
#
# OPERATION: every text colour the two files draw: UIFactory.CreateText's colour, UIFactory.CreateButton's text
# colour (on its button), UIFactory.SetColor's colour, Say's colour and every colour tag in a string literal; and
# the binder's two search hints (CompetitiveUI.DrawBinderSearch, DrawBinderPlayerSearch). RULE: inside the title
# ladder's paint functions every SetColor goes through NativeUI.OnSurface against a named model and every text
# carrying a colour tag through ReadableColorRules.Spans; a text made on a card's face or picture is lifted at
# the draw against the dimmed face; everywhere else a colour is lifted at the draw (NativeUI.OnSurface), or it is
# a constant or tag that reads at 4.5 to 1 or more on the page model (ReadableColorRules.Background, #1A1F29, the
# lightest dark at rest; the ladder's C_PANEL, C_CARD and C_DROP are darker), a binder text on its lightest
# surface (PC_LIGHTEST, a tile over a foil legendary frame; its panels and the 0.80 black strip are darker), a button's text on its button laid on that model. A variable colour names the constants it can hold.

PAGE_MODEL = "#1A1F29"
# the binder's lightest text surface, measured in CLIENT-FOLD-6 (work/cdim.txt): a tile's inner C_CARD at 0.97 over a
# foil legendary frame; every other binder surface is darker
PC_LIGHTEST = "#352D21"
# the Player Cards rows of the settings page: their painters write the value word on a settings row, a plain row
# of the page (the page model, as the UI pass ruled for plain rows); a tag anywhere else in the file is judged on
# PC_LIGHTEST
PC_SETTINGS_PAINT = ("internal static void PaintCollectionPublic(object t, bool? on)", "internal static void PaintAnnounce(object t, bool? on)",
                     "internal static void PaintTrades(object t, bool? on)", "internal static void PaintPreset(object t, int v)",
                     "internal static void PaintDance(object t, string label)")
TL_PAINT = ("private static void PaintDrop(ApiClient.TitleLadderLine ln)",
            "private static void PaintTierRow(TierRow row, ApiClient.TitleLadderRung r, TitleLadderRules.Rung rr,",
            "private static void PaintAction(GameObject btn, object txt, TitleLadderRules.Decision d, string back)",
            "private static void PaintEntry(Entry e, ApiClient.TitleLadderLine ln)",
            "private static void SetMsgRaw(string s)")
VARS = {(PC, "sc"): ("C_LABEL", "C_WARN", "C_OK"), (PC, "hc"): ("C_WHITE", "C_WARN"),
        (PC, "lastMsgColor"): ("C_LABEL", "C_WARN", "C_OK"), (PC, "c"): ("C_GOLD", "C_WHITE", "C_SUB", "C_DIM", "C_LABEL")}
_CDEF = re.compile(r"static readonly Color (C_\w+) = (?:new Color\(([0-9.]+)f, ([0-9.]+)f, ([0-9.]+)f(?:, ([0-9.]+)f)?\)|(Color\.white))\s*;")
_TAG = re.compile(r"<color=#([0-9A-Fa-f]{3}|[0-9A-Fa-f]{6})>")


def _lin(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _gam(v):
    v = max(0.0, min(1.0, v))
    return 12.92 * v if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055


def _rgb(h):
    h = h.lstrip("#")
    h = "".join(ch * 2 for ch in h) if len(h) == 3 else h
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def _lum(rgb):
    return 0.2126 * _lin(rgb[0]) + 0.7152 * _lin(rgb[1]) + 0.0722 * _lin(rgb[2])


def _ratio(a, b):
    la, lb = _lum(a), _lum(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def _laid(beneath, t):
    """A tint (r, g, b, a) on a model, in linear light, on the lighter side (ReadableSurfaces.On)."""
    a = max(0.0, min(1.0, t[3]))
    got = tuple(round(_gam(_lin(b) + (_lin(c) - _lin(b)) * a) * 255) / 255.0 for b, c in zip(beneath, t[:3]))
    return got if _lum(got) >= _lum(beneath) else beneath


def _args(text, at):
    """The top-level arguments of the call whose '(' is at `at` (strings and nested calls kept whole)."""
    depth, cur, out, i, q = 0, [], [], at + 1, None
    while i < len(text):
        ch = text[i]
        if q:
            cur.append(ch)
            if ch == "\\":
                cur.append(text[i + 1])
                i += 1
            elif ch == q:
                q = None
        elif ch in "\"'":
            q = ch
            cur.append(ch)
        elif ch in "([{":
            depth += 1
            cur.append(ch)
        elif ch in ")]}":
            if depth == 0:
                out.append("".join(cur).strip())
                return out
            depth -= 1
            cur.append(ch)
        elif ch == "," and depth == 0:
            out.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
        i += 1
    raise CsParseError("unclosed call")


def _colour_sites(f, text):
    """(where, colour expression, button colour or None, parent) for every text colour the file draws."""
    code = strip_comments_only(text)
    sites = []
    for name, pos in (("CreateText", 4), ("SetColor", 1), ("Say", 1), ("CreateButton", 4)):
        for mo in re.finditer(r"(?<![\w.])(?:UIFactory\.|NativeUI\.)?%s\(" % name, code):
            if name == "Say" and re.search(r"void\s+$", code[max(0, mo.start() - 30):mo.start()]):
                continue   # Say's own declaration
            if name != "Say" and not re.match(r"(?:UIFactory|NativeUI)\.", code[mo.start():]):
                continue   # a declaration, or another class's member of the same name
            a = _args(code, mo.end() - 1)
            if len(a) > pos:
                line = code.count("\n", 0, mo.start()) + 1
                sites.append(("%s:%d %s" % (f, line, name), a[pos],
                              a[pos + 1] if name == "CreateButton" and len(a) > pos + 1 else None,
                              a[1] if name == "CreateText" else ""))
    return sites


def claim_m5(src):
    tl, pc, cu = src[TL], src[PC], src[CU]
    # (A) the ladder's paint functions: every colour through the rule against a named model
    spans = []
    for sig in TL_PAINT:
        b = _body(tl, sig)
        sets = [mo.end() - 1 for mo in re.finditer(r"UIFactory\.SetColor\(", b)]
        for at in sets:
            col = _args(b, at)[1]
            assert col.startswith("NativeUI.OnSurface(") and re.search(r",\s*(back|pb|ReadableSurfaces\.On\(back,[^)]*\))\)$", col), (sig, col)
        for at in [mo.end() - 1 for mo in re.finditer(r"UIFactory\.SetTextRaw\(", b)]:
            arg = _args(b, at)[1]
            if "<color=" in arg or "lastMsg" in arg or 's ?? ""' in arg:
                assert arg.startswith("ReadableColorRules.Spans("), (sig, arg)
                spans.append(arg)
        if sig.startswith("private static void PaintTierRow("):
            assert len(sets) == 5 and b.count("ReadableSurfaces.ModelOf(ReadableSurfaces.LadderDropHeld, rc.r, rc.g, rc.b)") == 1 \
                and b.count(": ReadableSurfaces.Model(ReadableSurfaces.LadderDropRow);") == 1, (len(sets), sig)
        if sig.startswith("private static void PaintDrop("):
            assert len(sets) == 3 and b.count("string pb = ReadableSurfaces.Model(ReadableSurfaces.LadderDrop);") == 1, (len(sets), sig)
    assert len(spans) == 4, spans
    # (B) every other text colour: lifted at the draw, or reads on the page model as written
    consts = {}
    for f in (TL, PC):
        for mo in _CDEF.finditer(strip_comments_only(src[f])):
            consts[(f, mo.group(1))] = (1.0, 1.0, 1.0, 1.0) if mo.group(6) else \
                (float(mo.group(2)), float(mo.group(3)), float(mo.group(4)), float(mo.group(5) or 1.0))
    bad, judged = [], 0
    for f in (TL, PC):
        page = _rgb(PAGE_MODEL if f == TL else PC_LIGHTEST)
        for where, col, btn, parent in _colour_sites(f, src[f]):
            if col.startswith("NativeUI.OnSurface("):
                judged += 1
                continue
            if re.search(r"\bface\b|\bimg\.transform", parent):
                bad.append("%s: a text on a card's face or picture drawn plain (%s)" % (where, col))
                continue
            tern = re.match(r"^[^?]*\?\s*(\w+)\s*:\s*(\w+)$", col)   # a choice between two colours
            for nm in [n for g in (tern.groups() if tern else (col,)) for n in VARS.get((f, g), (g,))]:
                if (f, nm) not in consts:
                    bad.append("%s: %s is not a constant of the file" % (where, nm))
                    continue
                under = page
                if btn is not None:
                    assert (f, btn) in consts, (where, btn)
                    under = _laid(page, consts[(f, btn)])
                c = _ratio(consts[(f, nm)][:3], under)
                judged += 1
                if c < 4.5:
                    bad.append("%s: %s reads %.2f" % (where, nm, c))
    tags = 0
    pc_code = strip_comments_only(pc)
    pc_rows = []
    for sig in PC_SETTINGS_PAINT:
        assert pc_code.count(sig) == 1, sig
        a = pc_code.index(sig)
        pc_rows.append((a, pc_code.index("        }", a)))   # the member's own closing brace (members stand at 8)
    for f, text in ((TL, tl), (PC, pc), (CU, _body(cu, "private static void DrawBinderSearch()") + _body(cu, "private static void DrawBinderPlayerSearch()"))):
        code = strip_comments_only(text)
        for mo in _TAG.finditer(code):
            tags += 1
            stmt = code[code.rfind(";", 0, mo.start()) + 1:code.find(";", mo.end())]
            if "ReadableColorRules.Spans(" in stmt:
                continue
            back = PAGE_MODEL
            if f == PC:
                back = PC_LIGHTEST if not any(a <= mo.start() < b for a, b in pc_rows) else PAGE_MODEL
            c = _ratio(_rgb(mo.group(1)), _rgb(back))
            if c < 4.5:
                bad.append("%s tag #%s reads %.2f" % (f, mo.group(1), c))
    assert not bad, bad
    assert judged > 60 and tags >= 8, (judged, tags)


def test_m5_every_text_colour_of_the_ladder_and_the_binder_reads_or_goes_through_the_rule():
    claim_m5(_tree())


def test_m5_a_colour_outside_the_rule_is_red():
    ctl = _comment_in(TL, "            string pb = ReadableSurfaces.Model(ReadableSurfaces.LadderDrop);")
    # the reported colour drawn plain again on a tier row
    _check(claim_m5, lambda s: _replace(s, TL, "UIFactory.SetColor(row.txtReq, NativeUI.OnSurface(rr.Owned ? C_DIM : (r.price > 0 ? C_GOLD : C_LABEL), back));",
                                        "UIFactory.SetColor(row.txtReq, rr.Owned ? C_DIM : (r.price > 0 ? C_GOLD : C_LABEL));"), ctl)
    # the held tier judged against the plain row
    _check(claim_m5, lambda s: _replace(s, TL, "ReadableSurfaces.ModelOf(ReadableSurfaces.LadderDropHeld, rc.r, rc.g, rc.b)",
                                        "ReadableSurfaces.Model(ReadableSurfaces.LadderDropRow)"), ctl)
    # a message shown without the rule
    _check(claim_m5, lambda s: _replace(s, TL, 'UIFactory.SetTextRaw(dropMsg, ReadableColorRules.Spans(lastMsg ?? "", pb));',
                                        'UIFactory.SetTextRaw(dropMsg, lastMsg ?? "");'), ctl)
    # the planted positive of the literal scan: the binder's grey taken back under 4.5
    _check(claim_m5, lambda s: _replace(s, PC, "C_DIM = new Color(0.612f, 0.612f, 0.659f);", "C_DIM = new Color(0.45f, 0.45f, 0.5f);"), ctl)
    # a dim hint tag in the binder's player search
    _check(claim_m5, lambda s: _replace(s, CU, 'I18n.Tr("<color=#7788AA><i>search players...</i></color>"), compareSearchHintStyle);\n                // every frame',
                                        'I18n.Tr("<color=#555566><i>search players...</i></color>"), compareSearchHintStyle);\n                // every frame'), ctl)
    # the house grey tag (5.0 on the page model) in a binder line outside the settings painters: judged on the
    # binder's lightest surface, where it reads 3.83
    _check(claim_m5, lambda s: _replace(s, PC, 'UIFactory.SetText(txtBinderHint, "Click a card to view it");',
                                        'UIFactory.SetText(txtBinderHint, "Click a card <color=#888>to view it</color>");'), ctl)
    # a stamp on the dimmed face drawn plain
    _check(claim_m5, lambda s: _replace(s, PC, 't.face.transform, "", 14f, NativeUI.OnSurface(C_WARN, FaceDimModel),',
                                        't.face.transform, "", 14f, C_WARN,'), ctl)

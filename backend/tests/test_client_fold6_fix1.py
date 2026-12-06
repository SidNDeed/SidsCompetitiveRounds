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

import pytest

import _toast_census
from _cs_structure import CsParseError, mask_code, strip_comments_only

PLUGIN = Path(__file__).resolve().parents[2] / "plugin"
AC, CU, NU, NA, BA = "ApiClient.cs", "CompetitiveUI.cs", "NativeUI.cs", "NativeUI.Admin.cs", "BanAdminUI.cs"
TL, PC = "TitleLaddersUI.cs", "PlayerCardsUI.cs"
AM, PRU, PRR, NS = "AdminModel.cs", "PlayerReportUI.cs", "PlayerReportRules.cs", "NativeUI.Settings.cs"
COMMENT = "            /* control edit */\n"
_CACHE, _MASKED = {}, {}


def _tree():
    if not _CACHE:
        for f in (AC, CU, NU, NA, BA, TL, PC, AM, PRU, PRR, NS):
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


ASK_LIST = "private static Action<bool> AskList(AdminModel.ListState state, Action<bool> then)"


def claim_r1(src):
    """FIX 1B R1: the caller's callback reaches the list's state at the ask and is called only by the state's
    Answer: AskList hands it to Begin once, its wrapper calls Answer once, and nothing in AskList calls it."""
    body = strip_comments_only(_body(src[AC], ASK_LIST))
    assert body.count("int g = state.Begin(FlightHost.OfPlugin(), then);") == 1, body
    assert body.count("state.Answer(g, ok, DateTime.UtcNow);") == 1, body
    assert len(re.findall(r"\bthen\b", body)) == 1, "the callback is used in AskList beyond its hand-over: %r" % body
    ans = strip_comments_only(_body(src[AM],"internal bool Answer(int g, bool ok, DateTime now)"))
    assert ans.index("if (!End(g, ok, now)) return false;") < ans.index("_waiting.Clear();") < ans.index("cb(ok)"), ans


def test_r1_the_callback_reaches_the_state_and_only_the_newest_answer_calls_it():
    ctl = _comment_in(AC, "            int g = state.Begin(FlightHost.OfPlugin(), then);   // M3: host gone, bound and generation (InFlightMark)")
    _check(claim_r1, lambda s: _replace(s, AC, "                try { state.Answer(g, ok, DateTime.UtcNow); }\n",
                                        "                try { state.Answer(g, ok, DateTime.UtcNow); then?.Invoke(ok); }\n"), ctl)
    _check(claim_r1, lambda s: _replace(s, AC, "            int g = state.Begin(FlightHost.OfPlugin(), then);",
                                        "            int g = state.Begin(FlightHost.OfPlugin());"), ctl)


def test_m2_every_list_read_refuses_an_older_answer_before_it_keeps_anything():
    claim_m2(_tree())
    claim_r1(_tree())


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
         "private static void ShowModerationOk(int ticket,", "private static void ShowModerationLate(string late, bool ok)"),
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
    _check(claim_m1, lambda s: _replace(s, NU, "            if (due) CompetitiveUI.ShowAdminNotification(shown, color, duration);",
                                        "            if (due) CompetitiveUI.ShowNotification(shown, color, duration);"), ctl)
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
# FIX 1C: both openers ask OverlayRules.ModerationShown with SurfaceDue(ticket) (the harness runs its two arms for
# a ban's success and an unban's refusal, suite "overlay"); the late arm's text is the rule's, from the two
# translated formats, and ShowModerationLate only shows what it is handed.
MOD_SHOWN_FORMATS = 'I18n.Tr("{0} - done"), I18n.Tr("{0} - refused"));'


def claim_m3(src):
    nu = src[NU]
    ref = _body(nu, "private static void ShowModerationRefusal(int ticket, string surface, string raw)")
    assert ref.count("string late = OverlayRules.ModerationShown(SurfaceDue(ticket), false, surface, null, " + MOD_SHOWN_FORMATS) == 1
    assert ref.count("if (late == null) ShowInfoPopupRaw(") == 1 and ref.count("else ShowModerationLate(late, false);") == 1
    assert "IsOpen" not in ref, "the popup follows the overlay, not the page it was asked from"
    ok = _body(nu, "private static void ShowModerationOk(int ticket, string surface, string message, Color color, float duration)")
    assert ok.count("bool due = SurfaceDue(ticket);") == 1
    assert ok.count("string shown = OverlayRules.ModerationShown(due, true, surface, message, " + MOD_SHOWN_FORMATS) == 1
    assert ok.count("if (due) CompetitiveUI.ShowAdminNotification(shown, color, duration);") == 1
    assert ok.count("else ShowModerationLate(shown, true);") == 1
    late = re.sub(r"\s+", " ", strip_comments_only(_body(nu, "private static void ShowModerationLate(string late, bool ok)")))
    assert late == "{ CompetitiveUI.ShowAdminNotification(late, ok ? ModerationOkColor : new Color(1f, 0.45f, 0.35f), 6f); }", late
    rule = re.sub(r"\s+", "", strip_comments_only(_body(io.open(str(PLUGIN / "OverlayRules.cs"), encoding="utf-8").read(),
        "internal static string ModerationShown(bool due, bool ok, string surface, string message, string doneFormat, string refusedFormat)")))
    assert rule == "{if(due)returnok?message:null;returnstring.Format(ok?doneFormat:refusedFormat,surface);}", rule
    tk = _body(nu, "private static Action<bool, string> Ticketed(Action<int, bool, string> done)")
    assert tk.count("int ticket = SurfaceTicket();") == 1 and tk.count("done(ticket, ok, resp)") == 1
    # FIX 1B R5b: the ORDER. The ticket is taken when the request is SENT: the take stands before the return,
    # outside the lambda, and the lambda's body (the answer) takes none.
    tkc = strip_comments_only(tk)
    take, ret = tkc.index("int ticket = SurfaceTicket();"), tkc.index("return (ok, resp) =>")
    assert take < ret, "the ticket is taken after the answer's lambda is made"
    lam = tkc[ret:]
    assert "SurfaceTicket" not in lam, "the answer takes its own ticket"
    code = _mask(nu)
    # 10 since client fold 7 fix 1 P2-F1: the Records UI's admin removal answers under its page ticket too
    assert code.count("Ticketed((mtk, ok, resp) =>") == 10, code.count("Ticketed((mtk, ok, resp) =>")
    args = re.findall(r"(?<![\w])ShowModeration(?:Result|Refusal|Ok)\((?!int )(\w+)", code)
    assert args and set(args) <= {"mtk", "surfaceAt", "ticket"}, sorted(set(args))
    assert "Ticketed(" not in _body(nu, "private static void ShowModerationLate(string late, bool ok)")


def test_m3_a_moderation_answer_opens_its_popup_only_on_its_page_while_current():
    claim_m3(_tree())


def test_m3_a_popup_on_the_overlay_alone_or_a_send_without_a_ticket_is_red():
    ctl = _comment_in(NU, "            int ticket = SurfaceTicket();")
    _check(claim_m3, lambda s: _replace(s, NU, "            string late = OverlayRules.ModerationShown(SurfaceDue(ticket), false,",
                                        "            string late = OverlayRules.ModerationShown(IsOpen, false,"), ctl)
    # FIX 1C: the late arm shows the answer's own message (a ban's recorded length on another page)
    _check(claim_m3, lambda s: _replace(s, NU, "            else ShowModerationLate(shown, true);", "            else ShowModerationLate(message, true);"), ctl)
    _check(claim_m3, lambda s: _replace(s, NU, "Ticketed((mtk, ok, resp) => ShowModerationResult(mtk, ok, I18n.Tr(\"Delete message\")",
                                        "Ticketed((mtk, ok, resp) => ShowModerationResult(SurfaceTicket(), ok, I18n.Tr(\"Delete message\")"), ctl)
    _check(claim_m3, lambda s: _replace(s, NU, "            if (due) CompetitiveUI.ShowAdminNotification(shown, color, duration);",
                                        "            CompetitiveUI.ShowAdminNotification(shown, color, duration);"), ctl)
    # FIX 1B R5b: the take moved into the lambda (the answer takes the ticket of the page it lands on)
    _check(claim_m3, lambda s: _replace(s, NU, "            int ticket = SurfaceTicket();\n            return (ok, resp) => done(ticket, ok, resp);",
                                        "            return (ok, resp) => { int ticket = SurfaceTicket(); done(ticket, ok, resp); };"), ctl)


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


# == M5 (FIX 1, FIX 1B R4): every text colour of the title ladder and the binder, through the rule ================
#
# OPERATION: every text colour the two files draw: UIFactory.CreateText's colour, UIFactory.CreateButton's text
# colour (on its button), UIFactory.SetColor's colour, Say's colour (stored; drawn at its two sinks) and every colour
# tag in a string literal; the binder's two search hints (CompetitiveUI.DrawBinderSearch, DrawBinderPlayerSearch);
# and the Shop's status line, which shows the ladder's messages (NativeUI.SetShopStatus). RULE: every colour of the
# two files, a create colour as a paint colour, goes through NativeUI.OnSurface against a named model of the
# surface it stands on: on the ladder, the page (ReadableColorRules.Background), the shop's row, the dropdown, its
# tier row, or the paint functions' own back / pb (part A); in the binder, FaceDimModel on a card's face or picture,
# BadgeModel on the badge strip and NativeUI.SettingsRowModel on the Settings page (FIX 1C C4), and BinderModel (the
# binder's lightest surface, #173238, the harness case's literal) everywhere else; a button's
# text against its own button laid on that model (ReadableSurfaces.On, the same colour the button is made with).
# What a lifted colour reads is executed by the client rules harness on its own arithmetic (UiPassRulesSelfTest
# DropdownTexts and BinderTexts). Every colour tag in a literal goes through ReadableColorRules.Spans or reads at
# 4.5 to 1 on the page model (the ladder, the binder's settings painters, the search hints) or on BinderModel.

PAGE_MODEL = "#1A1F29"
# the binder's lightest text surface (PlayerCardsUI.BinderModel; FIX 1B R4): a tile's inner C_CARD at 0.97 over the
# Shard-selected frame; the harness case BinderTexts lays each surface a BinderModel text stands on (18, named in its
# summary; FIX 1C C4b added the trade row and the confirm view) and holds that none is lighter. A card's face, the
# badge strip and the Settings page have their own models (FaceDimModel, BADGE, SETTINGS_ROW)
PC_LIGHTEST = "#173238"
# FIX 1C C4: the Settings page's lightest text surface (an odd zebra row; NativeUI.SettingsRowModel) and the badge
# strip's (black at 0.90 on a white face pixel; PlayerCardsUI.BadgeModel), each laid with its own measured surfaces by
# the harness case SettingsAndBadgeTexts
SETTINGS_ROW, BADGE = "#3F4146", "#595959"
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
    # (B) every other text colour: through the rule against a named model of its surface (FIX 1B R4)
    models = {TL: re.compile(r"^(?:ReadableColorRules\.Background|ReadableSurfaces\.Model\(ReadableSurfaces\.(?:ShopRow|LadderDrop|LadderDropRow)\)"
                             r"|back|pb)$"),
              PC: re.compile(r"^(?:BinderModel|FaceDimModel|BadgeModel|NativeUI\.SettingsRowModel)$")}
    bad, lifted, said = [], {TL: 0, PC: 0}, 0
    for f in (TL, PC):
        for where, col, btn, parent in _colour_sites(f, src[f]):
            if where.endswith(" Say"):
                said += 1   # stored in lastMsgColor; drawn at its two sinks, held below
                continue
            if not col.startswith("NativeUI.OnSurface("):
                bad.append("%s: %s drawn plain" % (where, col))
                continue
            arg = _args(col, len("NativeUI.OnSurface"))
            assert len(arg) == 2, (where, col)
            model = arg[1]
            if btn is not None:
                mo = re.match(r"^ReadableSurfaces\.On\((.+), (\w+)\.r, \2\.g, \2\.b, \2\.a\)$", model)
                if not mo or mo.group(2) != btn:
                    bad.append("%s: a text on %s lifted against %s" % (where, btn, model))
                    continue
                model = mo.group(1)
            mo = re.match(r"^ReadableSurfaces\.On\((.+), (\w+)\.r, \2\.g, \2\.b, \2\.a\)$", model)
            if mo:
                model = mo.group(1)   # a SetColor on a button's text, laid on its button (the view tabs, the ladder's paints)
            if not models[f].match(model):
                bad.append("%s: lifted against %s, not a named model of the file" % (where, model))
                continue
            face = bool(re.search(r"\bface\b|\bimg\.transform", parent))
            if f == PC and face != (model == "FaceDimModel"):
                bad.append("%s: %s on %s" % (where, model, "a card's face" if face else "a binder surface"))
                continue
            lifted[f] += 1
    pcc = strip_comments_only(pc)
    # Say's colour: read only where it is drawn, and drawn only through the rule
    assert pcc.count("lastMsgColor") == 4 and pcc.count("{ status = lastMsg; sc = lastMsgColor; }") == 1, pcc.count("lastMsgColor")
    assert pcc.count("UIFactory.SetColor(txtStatus, NativeUI.OnSurface(sc, BinderModel));") == 1
    assert pcc.count("UIFactory.SetColor(confirmStatusTxt, NativeUI.OnSurface(said ? lastMsgColor : C_DIM, BinderModel));") == 1
    # the binder's model is the literal the harness case measures
    harness = io.open(str(PLUGIN.parent / "tools" / "client-rules-harness" / "UiPassRulesSelfTest.cs"), encoding="utf-8").read()
    assert pcc.count('private static readonly string BinderModel = "%s";' % PC_LIGHTEST) == 1
    assert strip_comments_only(harness).count('string binder = "%s", ownPage = "#1A1F29";' % PC_LIGHTEST) == 1
    # FIX 1C C4: the Settings page's one model and the badge strip's, each the literal its harness case measures;
    # the Player Cards section's four Settings texts on the Settings model, the badge's text alone on the badge's
    # model, and the Settings page's two row-word sinks lift their tags against the Settings model
    ns = strip_comments_only(src[NS])
    assert ns.count('internal static readonly string SettingsRowModel = "%s";' % SETTINGS_ROW) == 1
    assert pcc.count('private static readonly string BadgeModel = "%s";' % BADGE) == 1
    assert strip_comments_only(harness).count('string rowModel = "%s", badgeModel = "%s";' % (SETTINGS_ROW, BADGE)) == 1
    for sig in ("internal static void BuildSettingsRows(Transform parent)",
                "internal static GameObject BuildSettingsPaneExtras(Transform infoParent, Transform previewParent)"):
        b = strip_comments_only(_body(pc, sig))
        assert "BinderModel" not in b, (sig, "a Settings text lifted against the binder's model")
    assert len(re.findall(r'CreateText\("SPc\w+",[^;]*NativeUI\.OnSurface\(\w+, NativeUI\.SettingsRowModel\)', pcc)) == 4
    assert pcc.count("NativeUI.SettingsRowModel") == 4 and pcc.count("BadgeModel") == 2
    assert pcc.count('t.badge = UIFactory.CreateText(name + "_t", go.transform, "", fontSize, NativeUI.OnSurface(C_WARN, BadgeModel),') == 1
    assert pcc.count("var go = UIFactory.CreatePanel(name, t.root.transform, new Color(0f, 0f, 0f, 0.90f));") == 1
    assert ns.count('UIFactory.SetTextNoHook(rec.Word, ReadableColorRules.Spans(rec.LastValue ?? "", SettingsRowModel));') == 1
    assert ns.count('UIFactory.SetTextNoHook(rec.FaceTxt, ReadableColorRules.Spans(rec.LastValue ?? "", SettingsRowModel) + "  v");') == 1
    assert len(re.findall(r"SetTextNoHook\(rec\.(?:Word|FaceTxt),", ns)) == 2, "another sink of a row word"
    # the Shop's status line: the ladder's message, its tags through Spans on the page it stands on
    assert _body(src[NU], "internal static void SetShopStatus(string s)").count(
        'UIFactory.SetTextRaw(txtShopStatus, ReadableColorRules.Spans(s ?? "", ReadableColorRules.Background));') == 1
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
    assert lifted == {TL: 26, PC: 84} and said == 81 and tags >= 8, (lifted, said, tags)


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
    # FIX 1B R4: a binder text drawn plain again (the pool line)
    _check(claim_m5, lambda s: _replace(s, PC, '"PcPool", box2.transform, "", 13f, NativeUI.OnSurface(C_DIM, BinderModel),',
                                        '"PcPool", box2.transform, "", 13f, C_DIM,'), ctl)
    # FIX 1B R4: the ladder's head drawn plain again
    _check(claim_m5, lambda s: _replace(s, TL, 'I18n.Tr("Title Ladders"), 16f, NativeUI.OnSurface(C_GOLD, ReadableColorRules.Background),',
                                        'I18n.Tr("Title Ladders"), 16f, C_GOLD,'), ctl)
    # FIX 1B R4: a button's text lifted against another button than its own
    _check(claim_m5, lambda s: _replace(s, PC, '"PcBuyGold", r2.transform, "", 14f, NativeUI.OnSurface(C_WHITE, ReadableSurfaces.On(BinderModel, C_BUY.r, C_BUY.g, C_BUY.b, C_BUY.a)), C_BUY,',
                                        '"PcBuyGold", r2.transform, "", 14f, NativeUI.OnSurface(C_WHITE, ReadableSurfaces.On(BinderModel, C_BTN.r, C_BTN.g, C_BTN.b, C_BTN.a)), C_BUY,'), ctl)
    # FIX 1B R4: a tile text lifted against the page instead of the binder's model
    _check(claim_m5, lambda s: _replace(s, PC, 't.txtL4 = UIFactory.CreateText(name + "_4", tb, "", 11f, NativeUI.OnSurface(C_DIM, BinderModel),',
                                        't.txtL4 = UIFactory.CreateText(name + "_4", tb, "", 11f, NativeUI.OnSurface(C_DIM, ReadableColorRules.Background),'), ctl)
    # FIX 1B R4: Say's sink drawn plain
    _check(claim_m5, lambda s: _replace(s, PC, "UIFactory.SetColor(txtStatus, NativeUI.OnSurface(sc, BinderModel));", "UIFactory.SetColor(txtStatus, sc);"), ctl)
    # FIX 1B R4: the binder's model moved off the measured lightest
    _check(claim_m5, lambda s: _replace(s, PC, 'private static readonly string BinderModel = "#173238";', 'private static readonly string BinderModel = "#352D21";'), ctl)
    # FIX 1B R4: the Shop's status line without Spans
    _check(claim_m5, lambda s: _replace(s, NU, 'UIFactory.SetTextRaw(txtShopStatus, ReadableColorRules.Spans(s ?? "", ReadableColorRules.Background));',
                                        "UIFactory.SetTextRaw(txtShopStatus, s);"), ctl)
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
    # FIX 1C C4a: a Settings text lifted against the binder's model again
    _check(claim_m5, lambda s: _replace(s, PC, '"SPcPicN", previewParent, "", 12f, NativeUI.OnSurface(C_DIM, NativeUI.SettingsRowModel),',
                                        '"SPcPicN", previewParent, "", 12f, NativeUI.OnSurface(C_DIM, BinderModel),'), ctl)
    # FIX 1C C4: the badge's text on the binder's model, and the badge strip at its old 0.80
    _check(claim_m5, lambda s: _replace(s, PC, 'fontSize, NativeUI.OnSurface(C_WARN, BadgeModel),', 'fontSize, NativeUI.OnSurface(C_WARN, BinderModel),'), ctl)
    _check(claim_m5, lambda s: _replace(s, PC, "new Color(0f, 0f, 0f, 0.90f));", "new Color(0f, 0f, 0f, 0.80f));"), ctl)
    # FIX 1C C4: the Settings model moved off the measured literal; a row word drawn without the rule
    _check(claim_m5, lambda s: _replace(s, NS, 'internal static readonly string SettingsRowModel = "#3F4146";',
                                        'internal static readonly string SettingsRowModel = "#1A1F29";'), ctl)
    _check(claim_m5, lambda s: _replace(s, NS, 'UIFactory.SetTextNoHook(rec.Word, ReadableColorRules.Spans(rec.LastValue ?? "", SettingsRowModel));',
                                        "UIFactory.SetTextNoHook(rec.Word, rec.LastValue);"), ctl)


# CLIENT-FOLD-6 FIX 1B R2: every toast call site in plugin/ (backend/tests/_toast_census.py), in exactly one
# of two lists: an admin page's, routed through ShowAdminNotification; or plain, with its reason. A new site, a
# moved one or a changed count is red until it is classified here.
TOAST_ADMIN = {
    ("CompetitiveUI.cs", "DrawCosmeticReview"): 5,
    ("CompetitiveUI.cs", "SubmitFlagEvidenceVerdict"): 2,
    ("CompetitiveUI.cs", "SubmitFlagRestorationComplete"): 2,
    ("NativeUI.cs", "BuildCompareRecordsPanel"): 2,
    ("NativeUI.cs", "OnAdminQuarantineAction"): 2,
    ("NativeUI.cs", "PickBanLength"): 2,
    ("NativeUI.cs", "ShowArtistResult"): 1,
    ("NativeUI.cs", "ShowModerationLate"): 1,
    ("NativeUI.cs", "ShowModerationOk"): 1,
}
TOAST_PLAIN_FILE_REASON = {
    "ApiClient.cs": "a player's own request, queue, lobby, update, link or match answer",
    "AvatarDefaults.cs": "the player's own avatar defaults",
    "BanState.cs": "the player's own ban ending",
    "CompetitiveUI.cs": "a player's chat, dance wheel, quick chat or bug report",
    "EscLeaveRow.cs": "the player's own leave",
    "EscMenuLeaveGuard.cs": "the player's own leave",
    "FfaAssembly.cs": "an FFA game's event",
    "FfaLateEntry.cs": "an FFA game's event",
    "FfaMode.cs": "an FFA game's event",
    "FfaReadmit.cs": "an FFA game's event",
    "GameStateWatcher.cs": "a room or match event, or the player's own ban",
    "Keybinds.cs": "the player's own keybinds",
    "MailUI.cs": "the player's own mail",
    "MusicEngine.cs": "the music player",
    "NativeUI.cs": "a player's page: bets, tabs, settings, compare, tournaments, export, the shop",
    "PlayerCardsUI.cs": "the player's own cards",
    "PlayerReportUI.cs": "the player's own report",
    "Plugin.cs": "the mod's own life: rooms, region, update",
    "RoomRules.cs": "a room's rules at a game start",
    "SpectatorJoiner.cs": "a spectator's own join",
    "SpectatorSync.cs": "a spectator's own view",
    "VanillaFixes.cs": "the game's room code",
}
TOAST_PLAIN_MEMBER_REASON = {
    ("ApiClient.cs", "FinishPortalPress"): "the translator's own portal (a role of its own, no admin page)",
    ("ApiClient.cs", "MintPortalSessionAndOpen"): "the translator's own portal (a role of its own, no admin page)",
    ("ApiClient.cs", "OpenTranslatePortal"): "the translator's own portal (a role of its own, no admin page)",
    ("CompetitiveUI.cs", "OpenCosmeticAnimTestPreview"): "a preview the artist's own tab opens",
    ("CompetitiveUI.cs", "OpenCosmeticBodyPreview"): "a preview a player's shop row opens",
    ("CompetitiveUI.cs", "OpenCosmeticTestPreview"): "a preview a player's shop row and the artist's own tab open",
    ("CompetitiveUI.cs", "ShowAdminNotification"): "the admin router's own call into the one slot (it marks what it placed)",
    ("NativeUI.cs", "StartCosmeticPlacementAdjustment"): "the artist's own tab (a role of its own, no admin page)",
    ("NativeUI.cs", "StartCosmeticUpload"): "the artist's own tab (a role of its own, no admin page)",
    ("NativeUI.cs", "ValidateAndNameCosmetic"): "the artist's own tab (a role of its own, no admin page)",
}
TOAST_PLAIN = {
    ("ApiClient.cs", "ActionPreflight"): 3,
    ("ApiClient.cs", "ArmFfaLock"): 4,
    ("ApiClient.cs", "BlocksOnPendingLeave"): 1,
    ("ApiClient.cs", "CheckOpponentRanked"): 1,
    ("ApiClient.cs", "DoAutoUpdate"): 9,
    ("ApiClient.cs", "EnqueueFailedReport"): 1,
    ("ApiClient.cs", "EnrollGateBegin"): 1,
    ("ApiClient.cs", "EnrollResult"): 6,
    ("ApiClient.cs", "FfaCreateLobby"): 1,
    ("ApiClient.cs", "FfaEnrollResult"): 5,
    ("ApiClient.cs", "FfaJoinLobby"): 1,
    ("ApiClient.cs", "FfaJoinQueue"): 2,
    ("ApiClient.cs", "FfaKickFromLobby"): 2,
    ("ApiClient.cs", "FfaLeaveQueue"): 1,
    ("ApiClient.cs", "FfaLobbyActionPreflight"): 3,
    ("ApiClient.cs", "FfaSetLobbySetting"): 1,
    ("ApiClient.cs", "FfaStartLobby"): 1,
    ("ApiClient.cs", "FinishPortalPress"): 2,
    ("ApiClient.cs", "GenerateLinkCode"): 4,
    ("ApiClient.cs", "HandleResolveProbe"): 4,
    ("ApiClient.cs", "HandleSeatExpired"): 1,
    ("ApiClient.cs", "HandleState"): 1,
    ("ApiClient.cs", "JoinQueue"): 3,
    # CLIENT-FOLD-7 FIX 1 (ROUND-T2 R4, measured at the tip): LEAVE-FREE-1 (7a47576a) adds two notices here
    ("ApiClient.cs", "JoinTeamQueue"): 6,
    ("ApiClient.cs", "Kick"): 2,
    ("ApiClient.cs", "LeaveLobby"): 1,
    ("ApiClient.cs", "LeaveQueue"): 1,
    ("ApiClient.cs", "LeaveTeamQueue"): 1,
    ("ApiClient.cs", "MintPortalSessionAndOpen"): 2,
    ("ApiClient.cs", "NoteReadGateFallback"): 1,
    ("ApiClient.cs", "NoteTicketExchangeRefused"): 1,
    ("ApiClient.cs", "OpenTranslatePortal"): 2,
    ("ApiClient.cs", "OutboxPass"): 1,
    ("ApiClient.cs", "OvtJoinQueue"): 4,
    ("ApiClient.cs", "OvtLeaveQueue"): 1,
    ("ApiClient.cs", "ParseTeamQueuePoll"): 3,
    ("ApiClient.cs", "PasswordTooLong"): 1,
    ("ApiClient.cs", "ReadyUp"): 3,
    ("ApiClient.cs", "ReadyUpTeam"): 1,
    ("ApiClient.cs", "ReportFfaMatch"): 1,
    ("ApiClient.cs", "ReportMatch"): 2,
    ("ApiClient.cs", "ReportOvtMatch"): 2,
    ("ApiClient.cs", "ReportTeamMatch"): 3,
    # CLIENT-FOLD-7 FIX 1 (R4): LEAVE-FREE-1's one server-detail notice of each continuation's failure
    ("ApiClient.cs", "RequestContinuationSeries"): 1,
    ("ApiClient.cs", "RequestOvtContinuationSeries"): 1,
    ("ApiClient.cs", "RequestSpectateGrantCore"): 7,
    ("ApiClient.cs", "SendEscapeRequest"): 2,
    ("ApiClient.cs", "SendLfpPing"): 6,
    ("ApiClient.cs", "SetRules"): 2,
    # CLIENT-FOLD-7 FIX 1 (R2, R4): the room-exit send shows RoomExitAttempts.Notice, null for every answer
    ("ApiClient.cs", "RoomExitSendRun"): 1,
    ("ApiClient.cs", "SpectatorBlocksQueue"): 1,
    ("ApiClient.cs", "StartLobby"): 1,
    # CLIENT-FOLD-7 FIX 1 (R4): T2's 2v2 room-exit leave failure notice
    ("ApiClient.cs", "TeamRoomExitLeave"): 1,
    ("ApiClient.cs", "ToggleRanked"): 1,
    ("ApiClient.cs", "TournamentForfeit"): 2,
    ("ApiClient.cs", "TournamentPlayNow"): 2,
    ("ApiClient.cs", "TournamentSignup"): 2,
    ("ApiClient.cs", "TournamentUnsignup"): 2,
    ("ApiClient.cs", "UnlockAchievement"): 1,
    ("ApiClient.cs", "UpdateFfaQueuePoll"): 5,
    ("ApiClient.cs", "UpdateOvtQueuePoll"): 4,
    ("ApiClient.cs", "UpdateQueuePoll"): 5,
    ("AvatarDefaults.cs", "Announce"): 1,
    ("BanState.cs", "Act"): 1,
    ("CompetitiveUI.cs", "DrawDanceWheel"): 2,
    ("CompetitiveUI.cs", "DropChatOnAccountChange"): 1,
    ("CompetitiveUI.cs", "DwSend"): 1,
    ("CompetitiveUI.cs", "OnBugReportAnswer"): 1,
    ("CompetitiveUI.cs", "OpenCosmeticAnimTestPreview"): 1,
    ("CompetitiveUI.cs", "OpenCosmeticBodyPreview"): 1,
    ("CompetitiveUI.cs", "OpenCosmeticTestPreview"): 2,
    ("CompetitiveUI.cs", "QcSend"): 2,
    ("CompetitiveUI.cs", "SetChatOverlayMode"): 3,
    ("CompetitiveUI.cs", "ShowAdminNotification"): 1,
    ("EscLeaveRow.cs", "OnRowClicked"): 1,
    ("EscMenuLeaveGuard.cs", "OnGatedClick"): 1,
    ("FfaAssembly.cs", "Banner"): 1,
    ("FfaAssembly.cs", "ExitToast"): 5,
    ("FfaAssembly.cs", "OnNotice"): 2,
    ("FfaAssembly.cs", "ShortStart"): 2,
    ("FfaLateEntry.cs", "AdmittedLateRun"): 1,
    ("FfaLateEntry.cs", "AfterPair"): 2,
    ("FfaLateEntry.cs", "OnSelfKept"): 2,
    ("FfaMode.cs", "CheckRoundAfterLeave"): 1,
    ("FfaMode.cs", "EndSittingBelowMinimum"): 1,
    ("FfaMode.cs", "FfaDoStartGame"): 2,
    ("FfaMode.cs", "FfaLocalPickUI"): 2,
    ("FfaMode.cs", "FfaPickPhase"): 2,
    ("FfaMode.cs", "HandleNextRound"): 1,
    ("FfaMode.cs", "LeaveBelowMinimum"): 1,
    ("FfaMode.cs", "SpectatorCheckGameOver"): 1,
    ("FfaMode.cs", "SpectatorObserveRound"): 1,
    ("FfaReadmit.cs", "Act"): 1,
    ("FfaReadmit.cs", "OnHoldsAnswer"): 2,
    ("FfaReadmit.cs", "Refusal"): 7,
    ("GameStateWatcher.cs", "FireRequeue"): 3,
    ("GameStateWatcher.cs", "LeaveRoomForBan"): 1,
    ("GameStateWatcher.cs", "OnFfaGameOver"): 1,
    # CLIENT-FOLD-7 FIX 1 (R4): T2's held-seat notice of the 2v2 exit (no cell of today's table reaches it)
    ("GameStateWatcher.cs", "PollRoomState"): 10,
    ("GameStateWatcher.cs", "TickBanSweep"): 2,
    ("GameStateWatcher.cs", "TickRequeueMachine"): 3,
    ("Keybinds.cs", "CommitRows"): 3,
    ("MailUI.cs", "AddRecipient"): 2,
    ("MailUI.cs", "BlockCurrentSender"): 2,
    ("MailUI.cs", "CopyCurrent"): 1,
    ("MailUI.cs", "DeleteCurrent"): 1,
    ("MailUI.cs", "FetchBlocks"): 1,
    ("MailUI.cs", "SendCurrent"): 1,
    ("MailUI.cs", "SetMailFrom"): 1,
    ("MailUI.cs", "SetMailRelay"): 3,
    ("MailUI.cs", "SubmitReport"): 2,
    ("MailUI.cs", "TickPending"): 1,
    ("MailUI.cs", "Unblock"): 2,
    ("MusicEngine.cs", "PlayPrevious"): 1,
    ("MusicEngine.cs", "TogglePreview"): 1,
    ("NativeUI.cs", "AddBetButton"): 1,
    ("NativeUI.cs", "AddTeamBetButton"): 1,
    ("NativeUI.cs", "BuildCardStatsTab"): 1,
    ("NativeUI.cs", "BuildFfaTab"): 2,
    ("NativeUI.cs", "BuildLeaderboardTab"): 1,
    ("NativeUI.cs", "BuildOneVTwoTab"): 1,
    ("NativeUI.cs", "BuildPage"): 1,
    ("NativeUI.cs", "BuildSettingsTab"): 5,
    ("NativeUI.cs", "BuildTeamTab"): 1,
    ("NativeUI.cs", "BuildTournamentsTab"): 2,
    ("NativeUI.cs", "ClickLobbyBet"): 1,
    ("NativeUI.cs", "CopyGameCode"): 1,
    ("NativeUI.cs", "ExportCardTierList"): 1,
    ("NativeUI.cs", "ExportTierListCoroutine"): 2,
    # LFP-CASUAL-1 (main, 080195ee, joined at ecc5ab00): the ranked-off notice left OnLfpButton for SubmitLfpPing
    ("NativeUI.cs", "OnLfpButton"): 3,
    ("NativeUI.cs", "RefreshTournaments"): 1,
    ("NativeUI.cs", "StartCosmeticPlacementAdjustment"): 2,
    ("NativeUI.cs", "StartCosmeticUpload"): 1,
    ("NativeUI.cs", "SubmitCustomBet"): 7,
    # LFP-CASUAL-1: the player's own ranked-off refusal inside the LFP prompt (a player's page, the file's reason)
    ("NativeUI.cs", "SubmitLfpPing"): 1,
    ("NativeUI.cs", "TFencedTournament"): 1,
    ("NativeUI.cs", "TickRankedHint"): 1,
    ("NativeUI.cs", "ToggleCompareCard"): 1,
    ("NativeUI.cs", "ToggleCompareSelect"): 1,
    ("NativeUI.cs", "ValidateAndNameCosmetic"): 1,
    ("NativeUI.cs", "_EnsureRankedEnabledForTournamentMatch"): 1,
    ("PlayerCardsUI.cs", "DanceOptionIds"): 2,
    ("PlayerCardsUI.cs", "FinishShard"): 1,
    ("PlayerCardsUI.cs", "HandleAnswer"): 1,
    ("PlayerCardsUI.cs", "MaybeSendDance"): 1,
    ("PlayerCardsUI.cs", "NotifyNew"): 1,
    ("PlayerCardsUI.cs", "SetDance"): 1,
    ("PlayerCardsUI.cs", "SetSetting"): 2,
    ("PlayerReportUI.cs", "Finish"): 1,
    ("Plugin.cs", "GateTournamentRegion"): 2,
    ("Plugin.cs", "OnJoinedRankedRoom"): 2,
    ("Plugin.cs", "PollAssemblyStateLoop"): 1,
    ("Plugin.cs", "Prefix"): 1,
    ("Plugin.cs", "ShowGuardToast"): 1,
    ("Plugin.cs", "Update"): 5,
    ("RoomRules.cs", "OnGameStart"): 1,
    ("SpectatorJoiner.cs", "Fail"): 1,
    ("SpectatorSync.cs", "BoundaryAttempt"): 1,
    ("SpectatorSync.cs", "OnHeartbeatRejected"): 1,
    ("SpectatorSync.cs", "OnJoinedSpectatorRoom"): 1,
    ("SpectatorSync.cs", "PlayPointSequence"): 1,
    ("VanillaFixes.cs", "AfterSetRoomCode"): 1,
}
TOAST_COUNTS = (9, 18, 162, 313)   # admin members, admin sites, plain members, plain sites (counted at fix 1's tip)


def claim_r2(texts):
    got = _toast_census.census(texts)
    admin = {(f, m): n for (k, f, m), n in got.items() if k == "admin"}
    plain = {(f, m): n for (k, f, m), n in got.items() if k == "plain"}
    assert admin == TOAST_ADMIN, ("admin toasts", sorted(set(admin.items()) ^ set(TOAST_ADMIN.items())))
    assert plain == TOAST_PLAIN, ("plain toasts", sorted(set(plain.items()) ^ set(TOAST_PLAIN.items())))
    assert not set(admin) & set(plain), sorted(set(admin) & set(plain))
    for f, m in plain:
        assert (f, m) in TOAST_PLAIN_MEMBER_REASON or f in TOAST_PLAIN_FILE_REASON, (f, m)
    assert (len(admin), sum(admin.values()), len(plain), sum(plain.values())) == TOAST_COUNTS


def test_r2_every_toast_site_is_an_admin_pages_routed_one_or_a_plain_one_with_its_reason():
    texts = _toast_census.plugin_texts()
    claim_r2(texts)
    # the scan finds what it is asked for: a planted file with one of each kind
    plant = _toast_census.census({"zz.cs": "class P { static void Planted() { CompetitiveUI.ShowNotification(\"a\", c); ShowAdminNotification(\"b\", c); } }"})
    assert plant == {("admin", "zz.cs", "Planted"): 1, ("plain", "zz.cs", "Planted"): 1}, plant


def test_r2_a_new_plain_toast_or_a_routed_one_made_plain_is_red():
    texts = _toast_census.plugin_texts()
    nu = texts["NativeUI.cs"]
    nl = "\r\n" if "\r\n" in nu else "\n"
    # a plain toast added in NativeUI.cs, in a member the lists do not name
    a = "        private static void PickBanLength(string who, string targetSteamId, Action<int> onPicked)" + nl + "        {" + nl
    assert nu.count(a) == 1
    planted = dict(texts); planted["NativeUI.cs"] = nu.replace(a, "        private static void PlantToast() { CompetitiveUI.ShowNotification(\"x\", Color.red, 1f); }" + nl + a)
    with pytest.raises(AssertionError):
        claim_r2(planted)
    # the record removal's toast made plain again
    b = "CompetitiveUI.ShowAdminNotification(I18n.Tr(\"Record removed.\"), Color.green, 4f);"
    assert nu.count(b) == 1
    plain = dict(texts); plain["NativeUI.cs"] = nu.replace(b, b.replace("ShowAdminNotification", "ShowNotification"))
    with pytest.raises(AssertionError):
        claim_r2(plain)
    # control: a comment line added in the same place stays green
    ctl = dict(texts); ctl["NativeUI.cs"] = nu.replace(a, "        // control" + nl + a)
    claim_r2(ctl)


# == R3 (FIX 1B): a read with its own request number checks it before its first write ======================
#
# OPERATION: the answers of the report viewer's four admin reads (PlayerReportUI LoadAdmin, CloseReport, ViewLog and
# RefreshOpenCount) and of the report form's games read (Open, FIX 1C C1), the reads of plugin/ that carry their own
# request number outside AskList and whose order changed (the census of every such read, with its check and its
# first write, stands in the hand-backs). RULE: in each answer the request's check is the first statement after the
# releases of the request's own marks (an OnHost End and a FlightFlag Release by the request's own generation, which
# release nothing of a later request) and, in Open, the local that names the GET's own mark; nothing else stands
# before it. FlightFlag.IsCurrent is the mark's own generation test. Open's late branch writes only through
# PlayerReportRules.ApplyLateList, which closes the sign-in keyed by that mark after a 401 and nothing else.
R3_ANSWERS = (
    ("private static void LoadAdmin(string said","(status, code, reports, openTotal) =>",
     ("_adminLoadOnHost.End();", "_adminLoadFlight.Release(alG);"), "if (mine != _adminLoad) return;"),
    ("private static void CloseReport(PlayerReportRules.Report r, string verdict)", "(status, code) =>",
     ("_closeOnHost.End();",), "if (!_closeFlight.IsCurrent(clG)) return;"),
    ("private static void ViewLog(PlayerReportRules.Report r)", "(status, code, text) =>",
     ("_logOnHost.End();",), "if (!_logFlight.IsCurrent(lgG) || _logFor != id) { _logFlight.Release(lgG); return; }"),
    ("internal static void RefreshOpenCount()", "(status, code, reports, openTotal) =>",
     (), "if (load != _adminLoad) return;"),
    ("internal static void Open()", "(status, code, games, remaining, carried) =>",
     ("string mark = carried == null ? key : MarkOf(carried);",),
     "if (mine != _opening) { PlayerReportRules.ApplyLateList(_state, status, mark); return; }"),
)
LATE_LIST = "internal static void ApplyLateList(FormState st, int status, string sessionKey)"


def claim_r3(src):
    for sig, head, releases, check in R3_ANSWERS:
        b = strip_comments_only(_body(src[PRU], sig))
        assert b.count(head) == 1, (sig, head)
        lam = b[b.index(head) + len(head):]
        stmts = [ln.strip() for ln in lam.split("\n") if ln.strip() and ln.strip() != "{"]
        assert check in stmts, (sig, "the check is gone", stmts[:4])
        before = stmts[:stmts.index(check)]
        assert before == list(releases), (sig, "written before the check", before)
    rc = strip_comments_only(_body(src[PRU], "internal static void RefreshOpenCount()"))
    assert rc.count("int load = _adminLoad;") == 1 and rc.index("int load = _adminLoad;") < rc.index("ApiClient.FetchPlayerReports(")
    late = re.sub(r"\s+", "", _body(src[PRR], LATE_LIST))
    assert late == "{if(status==401)CloseSignIn(st,sessionKey);}", ("the late answer writes more than its own mark's close", late)
    fl = strip_comments_only(io.open(str(PLUGIN / "InFlightRules.cs"), encoding="utf-8").read())
    assert fl.count("internal bool IsCurrent(int g) { return _mark.IsCurrent(g); }") == 1


def test_r3_the_report_viewers_answers_check_their_request_before_they_write():
    claim_r3(_tree())


def test_r3_a_check_after_a_write_or_a_check_removed_is_red():
    ctl = _comment_in(PRU, "                if (mine != _adminLoad) return;   // FIX 1B R3: an older read's answer writes nothing")
    # LoadAdmin's order as it stood: the answer written before the check
    _check(claim_r3, lambda s: _replace(s, PRU, "                if (mine != _adminLoad) return;   // FIX 1B R3: an older read's answer writes nothing\n"
                                        "                AdminAnswered(status, code);\n                if (status != 200) return;\n",
                                        "                AdminAnswered(status, code);\n                if (status != 200 || mine != _adminLoad) return;\n"), ctl)
    # CloseReport's check after its first write
    _check(claim_r3, lambda s: _replace(s, PRU, "                if (!_closeFlight.IsCurrent(clG)) return;   // FIX 1B R3: an answer from before a drop writes nothing\n"
                                        "                _closeFlight.Release(clG);\n                _confirm = \"\";\n",
                                        "                _closeFlight.Release(clG);\n                _confirm = \"\";\n"
                                        "                if (!_closeFlight.IsCurrent(clG)) return;\n"), ctl)
    # ViewLog's check removed
    _check(claim_r3, lambda s: _replace(s, PRU, "                if (!_logFlight.IsCurrent(lgG) || _logFor != id) { _logFlight.Release(lgG); return; }\n", ""), ctl)
    # the count's check removed
    _check(claim_r3, lambda s: _replace(s, PRU, "                if (load != _adminLoad) return;\n", ""), ctl)
    # FIX 1C C1: Open's order as it stood, ApplyList (whose run close is not keyed) before the opening's check
    late = "                if (mine != _opening) { PlayerReportRules.ApplyLateList(_state, status, mark); return; }\n"
    apply = "                PlayerReportRules.ListState answered = PlayerReportRules.ApplyList(_state, status, code, mark);\n"
    _check(claim_r3, lambda s: _replace(s, PRU, late + apply, apply + late), ctl)
    # FIX 1C C1: the late answer closing the run too
    _check(claim_r3, lambda s: _replace(s, PRR, "            if (status == 401) CloseSignIn(st, sessionKey);\n        }\n\n        internal static string ListText(",
                                        "            if (status == 401) CloseSignIn(st, sessionKey);\n            else if (status >= 400) CloseRun(st, Outcome.Unavailable);\n"
                                        "        }\n\n        internal static string ListText("), ctl)


# == R6c (FIX 1B): the binder views close only when the authority changed ====================================
#
# FollowAuthority (NativeUI.Admin) closes every window over a page (ClosePageWindows, the binder's card and confirm
# views among them) while no moderation flag is held. Its callers: DropAuthorityData (an identity change, a flag's
# loss) and SetAuthority (the status answer, once per authority epoch). RULE: SetAuthority follows only a change of
# the flags: the status answer of an ordinary player, the same two false flags again, follows nothing.
def claim_r6c(src):
    st = strip_comments_only(_body(src[AC], "private static void SetAuthority(bool admin, bool chatModerator)"))
    ch = st.index("bool changed = IsAdmin != admin || IsChatModerator != chatModerator;")
    assert ch < st.index("IsAdmin = admin;"), "the change is measured after the flags were written"
    assert st.count("else if (changed) NativeUI.FollowAuthority();") == 1 and st.count("FollowAuthority") == 1
    code = _mask(src[AC])
    assert len(re.findall(r"(?<![\w.])SetAuthority\(", code)) == 3, "a new caller of SetAuthority"
    assert len(re.findall(r"NativeUI\.FollowAuthority\(", code)) == 2, "a new caller of FollowAuthority"


def test_r6c_the_same_flags_again_close_no_window_over_a_page():
    claim_r6c(_tree())


def test_r6c_a_follow_of_unchanged_flags_or_a_change_measured_late_is_red():
    ctl = _comment_in(AC, "            bool changed = IsAdmin != admin || IsChatModerator != chatModerator;")
    _check(claim_r6c, lambda s: _replace(s, AC, "            else if (changed) NativeUI.FollowAuthority();\n            else NativeUI.MarkDirty();\n",
                                         "            else NativeUI.FollowAuthority();\n"), ctl)
    _check(claim_r6c, lambda s: _replace(_replace(s, AC, "            bool changed = IsAdmin != admin || IsChatModerator != chatModerator;\n", ""),
                                         AC, "            IsChatModerator = chatModerator;\n            if (lost) DropAuthorityData();\n",
                                         "            IsChatModerator = chatModerator;\n            bool changed = IsAdmin != admin || IsChatModerator != chatModerator;\n"
                                         "            if (lost) DropAuthorityData();\n"), ctl)


# == C2 (FIX 1C): the bans list read takes no callback ===============================================================
#
# FetchBannedUsers' generation refusal (`if (!BannedUsersMark.End(gen)) return;`) returns before anything of the answer;
# a callback there would be dropped, as AskList's was before FIX 1B R1. RULE: the read has no callback parameter, its
# body names none, and every call passes the admin's id alone (the compiler refuses a second argument).
def claim_c2(src):
    code = _mask(src[AC])
    decl = re.findall(r"static void FetchBannedUsers\(([^)]*)\)", code)
    assert decl == ["string adminSteamId"], decl
    assert "callback" not in strip_comments_only(_body(src[AC], "public static void FetchBannedUsers(string adminSteamId)"))
    for f, text in src.items():
        for mo in re.finditer(r"(?<![\w.])(?:ApiClient\.)?FetchBannedUsers\(", _mask(text)):
            if re.search(r"void\s+$", text[max(0, mo.start() - 30):mo.start()]):
                continue
            a = _args(_mask(text), mo.end() - 1)
            assert len(a) == 1, (f, "FetchBannedUsers called with", a)


def test_c2_the_bans_read_takes_no_callback():
    claim_c2(_tree())


def test_c2_a_callback_parameter_back_is_red():
    ctl = _comment_in(AC, "                if (!BannedUsersMark.End(gen)) return;   // F4: a replaced read's answer changes nothing")
    _check(claim_c2, lambda s: _replace(s, AC, "public static void FetchBannedUsers(string adminSteamId)",
                                        "public static void FetchBannedUsers(string adminSteamId, Action<bool> callback = null)"), ctl)


# == C3 (FIX 1C): the Shop's status line has one writer ==============================================================
#
# OPERATION: every write of NativeUI.txtShopStatus's text (UIFactory.SetText / SetTextRaw / SetTextNoHook with the
# handle as the first argument). RULE: the only one is SetShopStatus's own, which lifts the text's tags against the
# page it stands on; the handle's creation is its one other assignment.
_SHOP_WRITE = re.compile(r"UIFactory\.SetText(?:Raw|NoHook)?\(\s*txtShopStatus\s*,")


def claim_c3(src):
    nu = _mask(src[NU])
    writes = [mo.start() for mo in _SHOP_WRITE.finditer(nu)]
    inside = [w for w in writes if _enclosing(src[NU], w)[0] == "SetShopStatus"]
    assert len(inside) == 1 and len(writes) == 1, ("writes of the status line outside SetShopStatus", len(writes) - len(inside))
    assert len(re.findall(r"(?<![\w.])txtShopStatus\s*=(?!=)", nu)) == 1
    for f, text in src.items():
        if f != NU:
            assert "txtShopStatus" not in _mask(text), (f, "another file names the status line")


def test_c3_every_shop_status_write_goes_through_set_shop_status():
    claim_c3(_tree())


def test_c3_a_raw_status_write_put_back_is_red():
    ctl = _comment_in(NU, '                        SetShopStatus(I18n.TrF("Buying {0}...", r.sku));')
    _check(claim_c3, lambda s: _replace(s, NU, '                        SetShopStatus(I18n.TrF("Buying {0}...", r.sku));',
                                        '                        UIFactory.SetTextRaw(txtShopStatus, I18n.TrF("Buying {0}...", r.sku));'), ctl)


# == C8 (FIX 1C): a busy flag is settled by its own request before the page or lifecycle check =======================
#
# The two flags of the busy-flag census (F6 work/busy-flags-table.txt) whose only reset stood after an early return:
# the lobby prefs' single-flight slot (HostLobbyClient.PumpPrefs) and the cosmetic placement's load (NativeUI). RULE,
# prefs: the answer's first statement releases the slot keyed by the request's own generation, before `g != gen`.
# RULE, placement: the completion keeps M4's page check first (CLIENT-FOLD-4 FIX2), so the flag is settled where it is
# read: StartCosmeticPlacementAdjustment refuses with the loading notice only while the flag stands AND the load's own
# surface ticket is still due, and past that guard clears the flag (an answer that would be dropped holds nothing).
# The read stays inside the notice-and-return guard, the one place G19 lets a release read a static its responses write.
PREFS_HEAD = "(ok, resp) =>"   # the prefs POST's answer, PumpPrefs' one completion


def claim_c8(src):
    pp = strip_comments_only(_body(src[AC], "private void PumpPrefs()"))
    assert pp.count(PREFS_HEAD) == 1
    lam = [ln.strip() for ln in pp[pp.index(PREFS_HEAD) + len(PREFS_HEAD):].split("\n") if ln.strip() and ln.strip() != "{"]
    assert lam[:3] == ["if (pg == prefsGen) prefsInFlight = false;", "if (g != gen) return;", "if (pg != prefsGen) return;"], lam[:3]
    # the seat gone, the queue empty, and the answer's own release: no release left after the lobby check
    assert pp.count("prefsInFlight = false;") == 3, pp.count("prefsInFlight = false;")
    st = strip_comments_only(_body(src[NU], "private static void StartCosmeticPlacementAdjustment()"))
    first = [ln.strip() for ln in st.split("\n") if ln.strip() and ln.strip() != "{"][:7]
    assert first == ["if (cosmeticPlacementLoading && SurfaceDue(cosmeticPlacementSurfaceAt))",
                     "CompetitiveUI.ShowNotification(", '"The selected cosmetic is still loading.",',
                     "new Color(0.55f, 0.75f, 1f), 3f);", "return;", "}",
                     "cosmeticPlacementLoading = false;"], first
    nu = strip_comments_only(src[NU])
    assert nu.count("cosmeticPlacementSurfaceAt = surfaceAt;") == 1
    at = nu.index("cosmeticPlacementSurfaceAt = surfaceAt;")
    assert nu.rfind("int surfaceAt = SurfaceTicket();", 0, at) > nu.rfind("cosmeticPlacementLoading = true;", 0, at) > 0
    assert len(re.findall(r"(?<![\w.])cosmeticPlacementSurfaceAt\s*=(?!=)", nu)) == 1


def test_c8_each_busy_flag_is_settled_by_its_own_request():
    claim_c8(_tree())


def test_c8_a_flag_reset_left_after_the_check_is_red():
    ctl = _comment_in(AC, "                    if (g != gen) return;\n                    if (pg != prefsGen) return;")
    _check(claim_c8, lambda s: _replace(s, AC, "                    if (pg == prefsGen) prefsInFlight = false;\n                    if (g != gen) return;\n"
                                        "                    if (pg != prefsGen) return;   // stale generation — newest request owns the state\n",
                                        "                    if (g != gen) return;\n"
                                        "                    if (pg != prefsGen) return;   // stale generation — newest request owns the state\n"
                                        "                    prefsInFlight = false;\n"), ctl)
    _check(claim_c8, lambda s: _replace(s, NU, "            }\n            cosmeticPlacementLoading = false;\n", "            }\n"), ctl)
    _check(claim_c8, lambda s: _replace(s, NU, "            if (cosmeticPlacementLoading && SurfaceDue(cosmeticPlacementSurfaceAt))\n",
                                        "            if (cosmeticPlacementLoading)\n"), ctl)


# == D1 to D4 (FIX 1D): the UI's base font is picked by name ==========================================================
#
# OPERATION: every assignment of NativeUI's tmpFont, and the source of the heavy material's base. RULE: tmpFont is
# assigned only inside InitFont: at the first pick from PickBaseFont, which asks BaseFontRules.Pick over every font
# asset in memory, and at the second look of a provisional pick only on BaseFontRules.Again's Replace; the first live
# label's font is read into `first` alone. A provisional pick keeps Ready false; `built` is read from the label list and
# the two materials. The heavy material's base is the picked asset's own material, no label's. What the rules decide
# (Pick and Again) is executed by the client rules harness (BaseFontRules, suite "uipass").
_TMPFONT_SET = re.compile(r"(?<![\w.])tmpFont\s*=(?!=)\s*(\w+)\s*;")
_FIRST_LOOP = "foreach(var tmp in UnityEngine.Object.FindObjectsOfType(tTMP)){try{var f=pTmpFont?.GetValue(tmp);if(f!=null){first=f;break;}}catch{}}"


def _plugin_text(f):
    with io.open(str(PLUGIN / f), encoding="utf-8") as fh:
        return fh.read()


def claim_d1d4(src):
    nu = src[NU]
    code = _mask(nu)
    sets = [(mo.group(1), _enclosing(nu, mo.start())[0]) for mo in _TMPFONT_SET.finditer(code)]
    assert sorted(sets) == [("picked", "InitFont"), ("to", "InitFont")], sets
    assert len(_TMPFONT_SET.findall(code)) == len(re.findall(r"(?<![\w.])tmpFont\s*=(?!=)", code)), "a tmpFont write of another form"
    init = _body(nu, "public static bool InitFont()")
    assert init.count(_FIRST_LOOP) == 1, "the first live label's font is read into `first` alone"
    assert init.count("object picked=PickBaseFont(first,out arm,out firstName);") == 1
    assert init.count("bool built=weightLabels.Count>0||weightMat!=null||baseFontMat!=null;") == 1
    assert init.count("string outcome=BaseFontRules.Again(provisional,built,names2,FontName(first),out now,out arm2);") == 1
    assert init.count("if(outcome==BaseFontRules.Replace){var to=AssetNamed(now,arm2,first,assets2);if(to!=null)tmpFont=to;}") == 1
    assert init.count("BaseFontRules.AgainLine(outcome,provisional,now,arm2)") == 2
    assert init.count("fontPickProvisional=arm!=BaseFontRules.Preferred;") == 1
    assert init.count("BaseFontRules.ProbeLine(") == 1 and code.count("BaseFontRules.ProbeLine(") == 1
    assert "public static bool Ready => typesReady && fontReady && !fontPickProvisional;" in code
    pick = _body(nu, "private static object PickBaseFont(object first,out string arm,out string firstName)")
    assert pick.count("FontCandidates(first,out names,out assets);") == 1
    assert pick.count("string want=BaseFontRules.Pick(names,firstName,out arm);") == 1
    cand = _body(nu, "private static void FontCandidates(object first,out List<string> names,out List<UnityEngine.Object> assets)")
    assert cand.count("Resources.FindObjectsOfTypeAll(tFont)") == 1
    gw = _body(nu, "private static Material GetWeightMaterial()")
    assert gw.count("Material baseMat = FontDefaultMaterial();") == 1
    assert len(re.findall(r"(?<![\w.])baseMat\s*=(?!=)", _mask(gw))) == 1, "the base material has one source"
    assert "FindObjectsOfType" not in gw, "a label donates the base material again"
    rules = _plugin_text("ReadableColorRules.cs")
    assert rules.count('internal static readonly string[] Preference = { "Gravity-Light SDF", "Gravity-UltraLight SDF" };') == 1
    assert "base font picked: " in rules and all("base font picked" not in t for f, t in src.items()), "the probe has one home"
    uf = _body(_plugin_text("UnicodeFallback.cs"), "private static object FindGameFont()")
    assert uf.count("BaseFontRules.Pick(names, asBefore == null ? null : asBefore.name, out arm);") == 1


def test_d1d4_the_ui_font_is_picked_by_name_and_the_heavy_base_is_its_own_material():
    claim_d1d4(_tree())


def test_d1d4_the_first_found_pick_put_back_or_a_label_donating_again_is_red():
    ctl = _comment_in(NU, "            if(first==null)return false;\n")
    # the first-found pick put back
    _check(claim_d1d4, lambda s: _replace(s, NU, "object picked=PickBaseFont(first,out arm,out firstName);",
                                          "object picked=first;arm=BaseFontRules.Preferred;firstName=FontName(first);"), ctl)
    _check(claim_d1d4, lambda s: _replace(s, NU, "if(f!=null){first=f;break;}", "if(f!=null){first=f;tmpFont=f;break;}"), ctl)
    # a label donates the base material again
    _check(claim_d1d4, lambda s: _replace(s, NU, "                Material baseMat = FontDefaultMaterial();\n",
                                          "                Material baseMat = null;\n"
                                          "                foreach (var live in UnityEngine.Object.FindObjectsOfType(tTMP)) { baseMat = pTmpFontSharedMat?.GetValue(live) as Material; break; }\n"
                                          "                if (baseMat == null) baseMat = FontDefaultMaterial();\n"), ctl)
    # the second look replaces a pick something was already built from; a provisional pick reads Ready
    _check(claim_d1d4, lambda s: _replace(s, NU, "bool built=weightLabels.Count>0||weightMat!=null||baseFontMat!=null;",
                                          "bool built=weightMat!=null||baseFontMat!=null;"), ctl)
    _check(claim_d1d4, lambda s: _replace(s, NU, "if(outcome==BaseFontRules.Replace){var to=",
                                          "if(outcome!=BaseFontRules.Keep){var to="), ctl)
    _check(claim_d1d4, lambda s: _replace(s, NU, "public static bool Ready => typesReady && fontReady && !fontPickProvisional;",
                                          "public static bool Ready => typesReady && fontReady;"), ctl)

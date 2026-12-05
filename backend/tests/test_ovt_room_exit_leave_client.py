"""OVT-LEAVE-1 turn 1: what the client's sources must say for the leave a seat
sends when it leaves an ovt_ (1v2) room. Each claim runs three ways (the tree,
a mutation that must red, a control edit that must stay green) by
_source_claims.py's machinery; every scope is a brace-balanced span. What the
rule decides is executed by the client rules harness (suite "roomexitleave").
"""
import io
import os

from _cs_structure import mask_code
from _source_claims import REPO, _body, _check, _code, _replace, _replace_within, _span  # noqa: F401

GSW, ESC, AC, CAT, KEYS = "GameStateWatcher.cs", "EscLeaveRow.cs", "ApiClient.cs", "I18nCatalogues.cs", "I18nSourceKeys.g.cs"
POLL = "private static void PollRoomState()"
EXIT = "if (!inRoom && wasInRoom)"
JOIN = "if (inRoom && !wasInRoom)"
OVT = 'if ((photonRoomId ?? "").StartsWith("ovt_"))'
REQUEST = "internal static void Request(string context)"
STARTED = "private static void OnMatchStarted()"
GAMEOVER = "private static void OnGameOver(int winnerTeam)"
RESET = "private static void ResetMatchState()"
LEAVE = "public static void OvtLeaveQueue(string cause ="
GUARDED_CLEAR = ("if (string.Equals(ActiveOvt1v2SeriesId, fenceSeriesId, StringComparison.Ordinal))\n"
                 "                        ActiveOvt1v2SeriesId = null;")
COMMENT = "                    // control edit\n"

NEW_TEXT = "Couldn't confirm your 1v2 leave with the server — your seat frees itself within 15 minutes (later if the next series was being opened as you left)."
OLD_TEXT = "Couldn't confirm 1v2 queue leave — the server will clear you shortly."
# fix 1's form, before fix 2 named the next series' opening (G2)
PRIOR_TEXT = "Couldn't confirm your 1v2 leave with the server — your seat frees itself within 15 minutes."
OLD_TEXTS = (OLD_TEXT, PRIOR_TEXT)
CAT_SIGS = tuple("private static readonly Dictionary<string, string> %s = " % c for c in ("ES", "RU", "UK", "SV"))


def _ovt_branch(src):
    """The ovt_ branch of the polled room exit, inside PollRoomState's exit block."""
    t = src[GSW]
    pa, pb = _span(t, POLL)
    ea, eb = _span(t[pa:pb], EXIT)
    ea, eb = pa + ea, pa + eb
    # The branch's condition holds a string literal, which the span helper
    # masks (every prefix branch then looks alike), so the condition is found
    # in the comment-stripped text, once inside the exit block, and its block
    # is brace-matched over the masked text: both keep offsets.
    block = t[ea:eb]
    code = _code(block)
    assert code.count(OVT) == 1, "the ovt_ branch stands %d times in the exit block" % code.count(OVT)
    at = code.index(OVT)
    masked = mask_code(block)
    ob = masked.index("{", at + len(OVT))
    depth = 0
    for i in range(ob, len(masked)):
        if masked[i] == "{":
            depth += 1
        elif masked[i] == "}":
            depth -= 1
            if depth == 0:
                return code[ob:i + 1]
    raise AssertionError("the ovt_ branch's braces do not balance")


def _order(text, *needles):
    at = -1
    for n in needles:
        i = text.find(n, at + 1)
        assert i > at, "missing or out of order: " + n
        at = i


def _plugin_count(src, needle):
    return sum(_code(t).count(needle) for f, t in src.items() if f.endswith(".cs") and "/" not in f)


def _ctl_in_ovt(src):
    s = dict(src)
    t = s[GSW]
    anchor = "                    string ovtFence = ovtPlan.Fence;\n"
    assert t.count(anchor) == 1
    s[GSW] = t.replace(anchor, COMMENT + anchor, 1)
    return s


# -- T2: the call stands inside the ovt_ exit branch, before the clear --------

def test_t2_the_leave_is_decided_and_sent_inside_the_ovt_exit_branch_before_the_series_id_is_cleared():
    def claim(src):
        br = _ovt_branch(src)
        for op in ("ApiClient.OvtLeaveQueue(", "RoomExitLeaveRule.PlanExit(",
                   "RoomExitLeaveRule.ClearsOvtBelief(ApiClient.ActiveOvt1v2SeriesId, ovtFence)",
                   "ApiClient.ActiveOvt1v2SeriesId = null;", "RoomExitLeaveRule.LogLine(\"1v2-EXIT\", ovtLeave)"):
            assert br.count(op) == 1, (op, br.count(op))
        # ROUND-T2 R1: the fence and the in-flight marker are the departing
        # room's record's (PlanExit), never the process-wide id or status
        _order(br, "TransportExit.TryGetFreshInvoluntary(",
               "RoomExitLeaveRule.PlanExit(RoomExitLeaveRule.LeaveTable.Ovt1v2, RoomExitMarks.Ovt1v2,",
               "photonRoomId, Time.realtimeSinceStartup, ovtTransport)",
               "string ovtFence = ovtPlan.Fence;",
               "var ovtLeave = ovtPlan.Leave;",
               "Plugin.Log.LogInfo(RoomExitLeaveRule.LogLine(\"1v2-EXIT\", ovtLeave))",
               "if (ovtLeave.Send)",
               "ApiClient.OvtLeaveQueue(ovtLeave.Cause, ovtFence)",
               "if (RoomExitLeaveRule.ClearsOvtBelief(ApiClient.ActiveOvt1v2SeriesId, ovtFence))",
               "ApiClient.ActiveOvt1v2SeriesId = null;",
               "Plugin.ClearPendingOvtSlot()")
        # the one leave call of the whole exit block is this one
        t = src[GSW]
        pa, pb = _span(t, POLL)
        assert _body(t[pa:pb], EXIT).count("OvtLeaveQueue(") == 1

    def call_after_clear(src):
        s = _replace(src, GSW, "                        try { ApiClient.OvtLeaveQueue(ovtLeave.Cause, ovtFence); } catch { }\n", "")
        return _replace(s, GSW, "                    try { Plugin.ClearPendingOvtSlot(); } catch { }\n                }\n                if ((photonRoomId ?? \"\").StartsWith(\"team_\"))",
                        "                    try { Plugin.ClearPendingOvtSlot(); } catch { }\n                    if (ovtLeave.Send) { try { ApiClient.OvtLeaveQueue(ovtLeave.Cause, ovtFence); } catch { } }\n                }\n                if ((photonRoomId ?? \"\").StartsWith(\"team_\"))")
    _check(claim, call_after_clear, _ctl_in_ovt)


def test_t2_the_leave_copies_its_fence_at_entry_and_clears_the_id_in_its_response():
    def claim(src):
        body = _body(src[AC], LEAVE)
        # ROUND-T2 R1: a room exit's leave is held only by a leave of its own
        # room's series in flight; the menu's (no room fence) by any
        _order(body, "if (OvtQueueStatus == \"leaving\"\n                && (roomFence == null || string.Equals(_ovtLeavingFence, roomFence, StringComparison.Ordinal))) return;",
               "string fenceSeriesId = roomFence ?? ActiveOvt1v2SeriesId;",
               "OvtQueueStatus = \"leaving\";",
               "_ovtLeavingFence = fenceSeriesId;",
               "RoomExitMarks.Ovt1v2.NoteLeaveSent(fenceSeriesId, Time.realtimeSinceStartup);",
               "&expected_series_id=",
               "PostRequestWithRetry(")
        head = body[:body.index("PostRequestWithRetry(")]
        assert head.count("ActiveOvt1v2SeriesId = null;") == 1, "only the no-session reset may clear before the request"
        _order(head, "if (string.IsNullOrEmpty(sid) || sid == \"unknown\")", "ActiveOvt1v2SeriesId = null;", "return;")
        # fix 2, G4: the response callback clears the id, guarded by the fence it
        # copied, once, after both outcomes' branches and before the status reset
        cb = body[body.index("PostRequestWithRetry("):]
        cb = cb[cb.index("(ok, resp) =>"):cb.index("maxRetries:")]
        assert cb.count("ActiveOvt1v2SeriesId = null;") == 1, "the callback clears the id exactly once"
        assert cb.count(GUARDED_CLEAR) == 1, "the callback's clear is the guarded one"
        _order(cb, "RoomExitMarks.Ovt1v2.NoteLeaveEnded(fenceSeriesId);", "if (gen != ovtGen) return;", "if (ok)", "else",
               "CompetitiveUI.ShowNotification(", GUARDED_CLEAR, "if (OvtQueueStatus == \"leaving\") OvtQueueStatus = \"\";")
        tail = cb[cb.index("CompetitiveUI.ShowNotification("):cb.index(GUARDED_CLEAR)]
        assert tail.count("}") == 1 and tail.count("{") == 0, "the clear stands after the else branch closes, outside both outcomes"

    def eager_clear(src):
        return _replace_within(src, AC, LEAVE, "            string fenceSeriesId = roomFence ?? ActiveOvt1v2SeriesId;\n",
                               "            ActiveOvt1v2SeriesId = null;\n            string fenceSeriesId = roomFence ?? ActiveOvt1v2SeriesId;\n")

    def callback_clear_removed(src):
        return _replace_within(src, AC, LEAVE, "                    " + GUARDED_CLEAR + "\n", "")

    def callback_clear_unguarded(src):
        return _replace_within(src, AC, LEAVE, "                    " + GUARDED_CLEAR + "\n",
                               "                    ActiveOvt1v2SeriesId = null;\n")

    def callback_clear_in_the_failure_branch_only(src):
        s = _replace_within(src, AC, LEAVE, "                    " + GUARDED_CLEAR + "\n", "")
        return _replace_within(s, AC, LEAVE, "new Color(1f, 0.6f, 0.2f), 5f);\n                    }\n",
                               "new Color(1f, 0.6f, 0.2f), 5f);\n                        " + GUARDED_CLEAR.replace("\n", "\n    ") + "\n                    }\n")

    control = lambda s: _replace_within(s, AC, LEAVE, "            IsOvtQueuePolling = false; OvtQueueCount = 0;\n",
                                        "            // control edit\n            IsOvtQueuePolling = false; OvtQueueCount = 0;\n")
    def room_fence_ignored(src):
        return _replace_within(src, AC, LEAVE, "            string fenceSeriesId = roomFence ?? ActiveOvt1v2SeriesId;\n",
                               "            string fenceSeriesId = ActiveOvt1v2SeriesId;\n")

    def held_by_any_leave(src):
        return _replace_within(src, AC, LEAVE, "\n                && (roomFence == null || string.Equals(_ovtLeavingFence, roomFence, StringComparison.Ordinal))) return;",
                               ") return;")

    def answer_ends_nothing(src):
        return _replace_within(src, AC, LEAVE, "                    try { RoomExitMarks.Ovt1v2.NoteLeaveEnded(fenceSeriesId); } catch { }\n", "")

    for mutant in (eager_clear, callback_clear_removed, callback_clear_unguarded, callback_clear_in_the_failure_branch_only,
                   room_fence_ignored, held_by_any_leave, answer_ends_nothing):
        _check(claim, mutant, control)


# -- T3: the sticky flag is set at a battle's start and no game-over path resets it

def test_t3_the_battle_fact_is_set_where_a_battle_starts_and_only_a_join_of_another_room_clears_it():
    def claim(src):
        assert _plugin_count(src, "RoomExitMarks.EveryBattleStarted(") == 1
        started = _body(src[GSW], STARTED)
        _order(started, "if (RoomActors.LocalIsSpectator) return;", "isTracking = true;",
               "RoomExitMarks.EveryBattleStarted(photonRoomId)")
        # the exit reads it (it consumes only the confirmed leave, fix 1) and the
        # join is the one operation that can drop it: each once, where the rule says
        exit_read = "RoomExitLeaveRule.PlanExit(RoomExitLeaveRule.LeaveTable.Ovt1v2, RoomExitMarks.Ovt1v2,"
        assert _plugin_count(src, exit_read) == 1
        plan = _body(src["RoomExitLeaveRule.cs"], "internal static ExitPlan PlanExit(")
        _order(plan, "marks.TakeAtExit(room, now, out battleStarted, out confirmedLeave, out fence, out inFlight)",
               "Decide(table, fence, inFlight, battleStarted, confirmedLeave, transportCause)")
        assert _plugin_count(src, "RoomExitMarks.EveryRoomJoined(") == 1
        assert _ovt_branch(src).count(exit_read) == 1
        t = src[GSW]
        pa, pb = _span(t, POLL)
        assert _body(t[pa:pb], JOIN).count("RoomExitMarks.EveryRoomJoined(photonRoomId, RoomActors.LocalIsSpectator)") == 1
        for sig in (GAMEOVER, RESET):
            assert "RoomExitMarks" not in _body(t, sig), sig
        # the rule reads the sticky fact, never isTracking
        assert "isTracking" not in _ovt_branch(src)

    def is_tracking_for_the_flag(src):
        return _replace(src, GSW, "var ovtLeave = ovtPlan.Leave;",
                        "var ovtLeave = RoomExitLeaveRule.Decide(RoomExitLeaveRule.LeaveTable.Ovt1v2, ovtFence, false, isTracking, false, ovtTransport);")

    def plan_drops_the_battle_fact(src):
        return _replace(src, "RoomExitLeaveRule.cs", "Decide(table, fence, inFlight, battleStarted, confirmedLeave, transportCause)",
                        "Decide(table, fence, inFlight, false, confirmedLeave, transportCause)")

    def cleared_at_game_over(src):
        return _replace_within(src, GSW, GAMEOVER, "\n            isTracking = false;\n",
                               "\n            isTracking = false; RoomExitMarks.Ovt1v2.NoteRoomJoined(null);\n")

    def set_nowhere(src):
        return _replace(src, GSW, "            try { RoomExitMarks.EveryBattleStarted(photonRoomId); } catch { }\n", "")
    for mutation in (is_tracking_for_the_flag, plan_drops_the_battle_fact, cleared_at_game_over, set_nowhere):
        _check(claim, mutation, _ctl_in_ovt)


# -- T4: the confirmed-leave mark: set by CompetitiveExit.Request alone ---------

def test_t4_the_confirmed_leave_mark_is_set_by_competitive_exit_request_alone():
    def claim(src):
        assert _plugin_count(src, "RoomExitMarks.EveryConfirmedLeave(") == 1
        assert _plugin_count(src, "RoomExitMarks.Ovt1v2.NoteConfirmedLeave(") == 0
        body = _body(src[ESC], REQUEST)
        assert body.count("RoomExitMarks.EveryConfirmedLeave(PhotonNetwork.CurrentRoom?.Name)") == 1
        _order(body, "RoomExitMarks.EveryConfirmedLeave(", "NetworkRestart()")

    def set_at_every_exit(src):
        return _replace(src, GSW, "                    string ovtFence = ovtPlan.Fence;\n",
                        "                    RoomExitMarks.EveryConfirmedLeave(photonRoomId);\n"
                        "                    string ovtFence = ovtPlan.Fence;\n")

    def set_after_restart(src):
        s = _replace(src, ESC, "            try { RoomExitMarks.EveryConfirmedLeave(PhotonNetwork.CurrentRoom?.Name); } catch { }\n", "")
        return _replace(s, ESC, "            try { NetworkConnectionHandler.instance.NetworkRestart(); } catch { }\n",
                        "            try { NetworkConnectionHandler.instance.NetworkRestart(); } catch { }\n"
                        "            try { RoomExitMarks.EveryConfirmedLeave(PhotonNetwork.CurrentRoom?.Name); } catch { }\n")
    for mutation in (set_at_every_exit, set_after_restart):
        _check(claim, mutation, lambda s: _replace(s, ESC, "            try { EscMenuLeaveGuard.Disarm(); } catch { }\n",
                                                   "            // control edit\n            try { EscMenuLeaveGuard.Disarm(); } catch { }\n"))


def test_q2a_competitive_exit_request_writes_the_deliberate_exit_property_before_its_restart():
    def claim(src):
        body = _body(src[ESC], REQUEST)
        assert body.count("TeamHoldRules.KEY_VLEAVE") == 1
        assert body.count("PhotonNetwork.SendAllOutgoingCommands()") == 1
        assert body.count("NetworkRestart()") == 1
        _order(body, "SetCustomProperties(", "TeamHoldRules.KEY_VLEAVE", "PhotonNetwork.SendAllOutgoingCommands()",
               "NetworkRestart()")

    def restart_first(src):
        s = _replace(src, ESC, "            try { NetworkConnectionHandler.instance.NetworkRestart(); } catch { }\n", "")
        return _replace(s, ESC, "            // RJ Stage 2 (S1 step 4): a deliberate exit is never held. The\n",
                        "            try { NetworkConnectionHandler.instance.NetworkRestart(); } catch { }\n"
                        "            // RJ Stage 2 (S1 step 4): a deliberate exit is never held. The\n")
    _check(claim, restart_first, lambda s: _replace(s, ESC, "            try { EscMenuLeaveGuard.Disarm(); } catch { }\n",
                                                    "            // control edit\n            try { EscMenuLeaveGuard.Disarm(); } catch { }\n"))


# -- T6: the failure text -------------------------------------------------------

def _locale_values(cat_text, key):
    """The value of every catalogue row of `key` (one per locale)."""
    out = []
    lead = '["' + key + '"] = "'
    at = cat_text.find(lead)
    while at != -1:
        start = at + len(lead)
        out.append(cat_text[start:cat_text.index('",', start)])
        at = cat_text.find(lead, start)
    return out


def _rows_per_catalogue(cat_text, key):
    """The rows of `key` in each catalogue (es, ru, uk, sv), each judged alone."""
    return [_locale_values(cat_text[a:b], key) for a, b in (_span(cat_text, sig) for sig in CAT_SIGS)]


def test_t6_the_failure_text_says_the_leave_was_not_confirmed_and_the_seat_frees_itself_within_15_minutes():
    def claim(src):
        body = _body(src[AC], LEAVE)
        assert body.count('CompetitiveUI.ShowNotification("' + NEW_TEXT + '"') == 1
        assert "will clear you" not in body and "will prune" not in body
        for f, t in src.items():
            if f.endswith(".cs") and "/" not in f:
                for old in OLD_TEXTS:
                    assert old not in t, (f, old)
        rows = _rows_per_catalogue(src[CAT], NEW_TEXT)
        assert [len(r) for r in rows] == [1, 1, 1, 1], [len(r) for r in rows]
        assert all(r[0] and r[0] != NEW_TEXT and "15" in r[0] and "(" in r[0] and ")" in r[0] for r in rows), rows
        for old in OLD_TEXTS:
            assert [len(r) for r in _rows_per_catalogue(src[CAT], old)] == [0, 0, 0, 0], old
        assert src[KEYS].count('"' + NEW_TEXT + '",') == 1

    def old_text_back(src):
        return _replace_within(src, AC, LEAVE, NEW_TEXT, OLD_TEXT)

    def one_locale_left_out(src):
        vals = _locale_values(src[CAT], NEW_TEXT)
        return _replace(src, CAT, '["' + NEW_TEXT + '"] = "' + vals[-1] + '",', '["' + OLD_TEXT + '"] = "' + vals[-1] + '",')
    def es_row_moved_to_ru(src):
        s = dict(src)
        c = s[CAT]
        (ea, eb), (ra, rb) = _span(c, CAT_SIGS[0]), _span(c, CAT_SIGS[1])
        lead = '["' + NEW_TEXT + '"] = "'
        es_at = c.index(lead, ea, eb)
        es_end = c.index('",', es_at) + 2
        ru_at = c.index(lead, ra, rb)
        ru_row = c[ru_at:c.index('",', ru_at) + 2]
        c = c[:ru_at] + ru_row + "\n            " + c[ru_at:]
        s[CAT] = c[:es_at] + c[es_end:]
        assert len(_locale_values(s[CAT], NEW_TEXT)) == 4, "the mutation keeps the global count"
        return s
    def prior_form_back(src):
        return _replace_within(src, AC, LEAVE, NEW_TEXT, PRIOR_TEXT)

    def one_catalogue_keeps_the_prior_form(src):
        vals = _locale_values(src[CAT], NEW_TEXT)
        return _replace(src, CAT, '["' + NEW_TEXT + '"] = "' + vals[1] + '",', '["' + PRIOR_TEXT + '"] = "' + vals[1] + '",')
    for mutation in (old_text_back, one_locale_left_out, es_row_moved_to_ru, prior_form_back, one_catalogue_keeps_the_prior_form):
        _check(claim, mutation, lambda s: _replace_within(s, AC, LEAVE, "            IsOvtQueuePolling = false; OvtQueueCount = 0;\n",
                                                           "            // control edit\n            IsOvtQueuePolling = false; OvtQueueCount = 0;\n"))


def _source_list_claim(js_text):
    """The list's own `strings` members: the new text exactly once, the old not
    at all; a copy in `contexts` does not count."""
    import json
    strings = json.loads(js_text)["strings"]
    assert strings.count(NEW_TEXT) == 1, strings.count(NEW_TEXT)
    for old in OLD_TEXTS:
        assert old not in strings, old


def test_t6_the_source_list_carries_the_new_text_and_not_the_old():
    import json
    with io.open(os.path.join(REPO, "tools", "i18n_source.json"), encoding="utf-8") as fh:
        js = fh.read()
    _source_list_claim(js)
    # mutation: the member goes while its context entry stays (the old reading counted 2 -> 1 and
    # would have caught this only by its total; the member reading names what is missing)
    data = json.loads(js)
    data["strings"] = [s for s in data["strings"] if s != NEW_TEXT]
    data["contexts"][NEW_TEXT] = data["contexts"].get(NEW_TEXT, "a copy outside strings")
    data["contexts"]["a second copy"] = NEW_TEXT
    mutant = json.dumps(data, ensure_ascii=False)
    try:
        _source_list_claim(mutant)
    except AssertionError:
        pass
    else:
        raise AssertionError("the mutation STAYED GREEN")
    # control: an unrelated member added
    data = json.loads(js)
    data["strings"].append("control edit, an unrelated member")
    _source_list_claim(json.dumps(data, ensure_ascii=False))

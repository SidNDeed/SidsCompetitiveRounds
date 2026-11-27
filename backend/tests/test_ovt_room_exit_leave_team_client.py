"""OVT-LEAVE-1 turn 2: what the client's sources must say for the leave a seat
sends when it leaves a team_ (2v2) room, for the three places that feed every
mode's room-exit marks, for the force-exit button, and for the three sister
failure sentences. Each claim runs three ways (the tree, a mutation that must
red, a control edit that must stay green) by _source_claims.py's machinery;
every scope is a brace-balanced span. What the rule decides is executed by the
client rules harness (suite "roomexitleave2v2").
"""
import io
import os

from _cs_structure import mask_code
from _source_claims import REPO, _body, _check, _code, _replace, _replace_within, _span  # noqa: F401

GSW, ESC, AC, CAT, KEYS = "GameStateWatcher.cs", "EscLeaveRow.cs", "ApiClient.cs", "I18nCatalogues.cs", "I18nSourceKeys.g.cs"
RR, UI, PLG = "RoomExitLeaveRule.cs", "CompetitiveUI.cs", "Plugin.cs"
POLL = "private static void PollRoomState()"
EXIT = "if (!inRoom && wasInRoom)"
JOIN = "if (inRoom && !wasInRoom)"
TEAM = 'if ((photonRoomId ?? "").StartsWith("team_"))'
REQUEST = "internal static void Request(string context)"
STARTED = "private static void OnMatchStarted()"
SEND = "public static void TeamRoomExitLeave(string steamId)"
ABANDON = "public static void AbandonTeamAssembly(string steamId)"
INFLIGHT = "internal static bool TeamLeaveInFlight"
CLEARS = "internal static bool ClearsBelief(Decision d)"
RANKED = "public static void LeaveQueue(string steamId, bool showFailureNotice = true)"
TEAMLEAVE = "public static void LeaveTeamQueue(string steamId)"
FFALEAVE = "public static void FfaLeaveQueue(string cause"
COMMENT = "                    // control edit\n"

# (the function that shows it, the sentence) -- the ruled form (RULING-OVT-LEAVE-T2-S-Q1-Q4)
S1 = "Couldn't confirm your queue leave with the server — your queue place frees itself in about 2 minutes (up to 17 if a match was already forming)."
S2 = "Couldn't confirm your 2v2 leave with the server — your place frees itself in about 2 minutes (up to 18 if a match was already forming)."
S2R = "Couldn't confirm your 2v2 leave with the server — your seat frees itself within 15 minutes."
S3A = "Couldn't confirm your FFA leave with the server — still retrying. If you close the game, your seat frees itself within 15 minutes."
S3B = "Couldn't confirm your FFA leave with the server — your seat frees itself within 15 minutes."
NEW = [(RANKED, S1, "17"), (TEAMLEAVE, S2, "18"), (SEND, S2R, "15"), (FFALEAVE, S3A, "15"), (FFALEAVE, S3B, "15")]
OLD = ["Couldn't confirm queue leave — the server will clear you shortly.",
       "Couldn't confirm 2v2 queue leave — the server will clear you shortly.",
       "Couldn't confirm FFA leave — the server will clear you shortly."]


def _exit_block(src):
    t = src[GSW]
    pa, pb = _span(t, POLL)
    ea, eb = _span(t[pa:pb], EXIT)
    return t[pa + ea:pa + eb]


def _team_branch(src):
    """The team_ branch of the polled room exit, inside PollRoomState's exit block
    (found as turn 1's _ovt_branch finds the ovt_ one: the condition in the
    comment-stripped text, its braces matched over the masked text)."""
    block = _exit_block(src)
    code = _code(block)
    assert code.count(TEAM) == 1, "the team_ branch stands %d times in the exit block" % code.count(TEAM)
    at = code.index(TEAM)
    masked = mask_code(block)
    ob = masked.index("{", at + len(TEAM))
    depth = 0
    for i in range(ob, len(masked)):
        if masked[i] == "{":
            depth += 1
        elif masked[i] == "}":
            depth -= 1
            if depth == 0:
                return code[ob:i + 1]
    raise AssertionError("the team_ branch's braces do not balance")


def _order(text, *needles):
    at = -1
    for n in needles:
        i = text.find(n, at + 1)
        assert i > at, "missing or out of order: " + n
        at = i


def _plugin_count(src, needle, skip=()):
    return sum(_code(t).count(needle) for f, t in src.items()
               if f.endswith(".cs") and "/" not in f and f not in skip)


def _ctl_in_team(src):
    s = dict(src)
    t = s[GSW]
    anchor = "                    string teamFence = ApiClient.ActiveTeamSeriesId;\n"
    assert t.count(anchor) == 1
    s[GSW] = t.replace(anchor, COMMENT + anchor, 1)
    return s


def _ctl_in_send(src):
    return _replace_within(src, AC, SEND, "            teamRoomExitLeaveAt = Time.realtimeSinceStartup;\n",
                           "            // control edit\n            teamRoomExitLeaveAt = Time.realtimeSinceStartup;\n")


# -- U2: the call stands inside the team exit branch, before any clear ---------

def test_u2_the_team_leave_is_decided_and_sent_inside_the_team_exit_branch_before_any_clear():
    def claim(src):
        br = _team_branch(src)
        for op in ("ApiClient.TeamRoomExitLeave(", "RoomExitLeaveRule.Decide(", "RoomExitMarks.Team2v2.TakeAtExit(",
                   "ApiClient.ActiveTeamSeriesId = null;", "RoomExitLeaveRule.LogLine(\"2v2-EXIT\", teamLeave)",
                   "RoomExitLeaveRule.ClearsBelief(teamLeave)"):
            assert br.count(op) == 1, (op, br.count(op))
        _order(br, "string teamFence = ApiClient.ActiveTeamSeriesId;",
               "bool teamInFlight = ApiClient.TeamLeaveInFlight;",
               "RoomExitMarks.Team2v2.TakeAtExit(photonRoomId, out teamBattle, out teamConfirmed)",
               "TransportExit.TryGetFreshInvoluntary(",
               "RoomExitLeaveRule.Decide(RoomExitLeaveRule.LeaveTable.Team2v2,",
               "teamFence, teamInFlight, teamBattle, teamConfirmed, teamTransport)",
               "Plugin.Log.LogInfo(RoomExitLeaveRule.LogLine(\"2v2-EXIT\", teamLeave))",
               "if (teamLeave.Send)",
               "ApiClient.TeamRoomExitLeave(MatchTracker.LocalSteamId)",
               "if (RoomExitLeaveRule.ClearsBelief(teamLeave))",
               "ApiClient.ActiveTeamSeriesId = null;")
        # the whole exit block holds one team leave call and one clear of the
        # team belief, both in this branch, and never the gated menu leave
        block = _code(_exit_block(src))
        assert block.count("TeamRoomExitLeave(") == 1
        assert block.count("ActiveTeamSeriesId = null") == 1
        assert "LeaveTeamQueue(" not in block and "AbandonTeamAssembly(" not in block
        assert "isTracking" not in br

    def call_after_clear(src):
        s = _replace(src, GSW, "                        try { ApiClient.TeamRoomExitLeave(MatchTracker.LocalSteamId); } catch { }\n", "")
        return _replace(s, GSW, "                        ApiClient.ActiveTeamSeriesId = null;\n                }\n",
                        "                        ApiClient.ActiveTeamSeriesId = null;\n"
                        "                    if (teamLeave.Send) { try { ApiClient.TeamRoomExitLeave(MatchTracker.LocalSteamId); } catch { } }\n"
                        "                }\n")

    def eager_clear(src):
        return _replace(src, GSW, "                    string teamFence = ApiClient.ActiveTeamSeriesId;\n",
                        "                    string teamFence = ApiClient.ActiveTeamSeriesId;\n"
                        "                    ApiClient.ActiveTeamSeriesId = null;\n")
    for mutation in (call_after_clear, eager_clear):
        _check(claim, mutation, _ctl_in_team)


# -- the ruling's Q1: the belief clears in the confirmed cells only ------------

def test_q1_the_team_belief_clears_after_the_copies_in_the_confirmed_cells_only():
    def claim(src):
        body = _body(src[RR], CLEARS)
        assert body.count("return string.Equals(d.Why, WhyConfirmed, StringComparison.Ordinal);") == 1
        assert "WhyTransport" not in body and "WhyUnclassified" not in body
        br = _team_branch(src)
        assert br.count("if (RoomExitLeaveRule.ClearsBelief(teamLeave))\n                        ApiClient.ActiveTeamSeriesId = null;") == 1

    def clears_in_a_transport_cell(src):
        return _replace_within(src, RR, CLEARS, "return string.Equals(d.Why, WhyConfirmed, StringComparison.Ordinal);",
                               "return string.Equals(d.Why, WhyConfirmed, StringComparison.Ordinal) || string.Equals(d.Why, WhyTransport, StringComparison.Ordinal);")

    def clears_on_the_transport_cause(src):
        return _replace(src, GSW, "if (RoomExitLeaveRule.ClearsBelief(teamLeave))\n",
                        "if (RoomExitLeaveRule.ClearsBelief(teamLeave) || teamTransport)\n")
    for mutation in (clears_in_a_transport_cell, clears_on_the_transport_cause):
        _check(claim, mutation, _ctl_in_team)


# -- U2: the send copies its fence at entry and clears in its response ----------

def test_u2_the_team_send_copies_its_fence_at_entry_refuses_an_empty_fence_and_a_leave_in_flight():
    def claim(src):
        body = _body(src[AC], SEND)
        _order(body, "string fenceSeriesId = ActiveTeamSeriesId;",
               "if (string.IsNullOrEmpty(fenceSeriesId)) return;",
               "if (TeamLeaveInFlight) return;",
               "teamRoomExitLeaveAt = Time.realtimeSinceStartup;",
               "&expected_series_id={UnityWebRequest.EscapeURL(fenceSeriesId)}",
               "PostRequestWithRetry(",
               "teamRoomExitLeaveAt = -999f;",
               "if (string.Equals(ActiveTeamSeriesId, fenceSeriesId, StringComparison.Ordinal))",
               "ActiveTeamSeriesId = null;")
        assert body.index("string fenceSeriesId = ActiveTeamSeriesId;") < body.index("if (")
        head = body[:body.index("PostRequestWithRetry(")]
        assert "ActiveTeamSeriesId =" not in head, "nothing clears the belief before the request"
        assert "cause=" not in body, "the team route takes no cause"
        # the in-flight belief covers the menu's leave, the watchdog's and this one's
        ib = _body(src[AC], INFLIGHT)
        for term in ("CurrentTeamQueueState == TeamQueueState.Leaving",
                     "now - teamAbandonAt < LEAVE_STUCK_TIMEOUT", "now - teamRoomExitLeaveAt < LEAVE_STUCK_TIMEOUT"):
            assert ib.count(term) == 1, term
        ab = _body(src[AC], ABANDON)
        _order(ab, "string fenceSeriesId = ActiveTeamSeriesId;", "teamAbandonAt = Time.realtimeSinceStartup;",
               "PostRequestWithRetry(", "teamAbandonAt = -999f;")

    def empty_fence_sent(src):
        return _replace_within(src, AC, SEND, "            if (string.IsNullOrEmpty(fenceSeriesId)) return;\n", "")

    def in_flight_sent(src):
        return _replace_within(src, AC, SEND, "            if (TeamLeaveInFlight) return;\n", "")

    def eager_clear(src):
        return _replace_within(src, AC, SEND, "            teamRoomExitLeaveAt = Time.realtimeSinceStartup;\n",
                               "            teamRoomExitLeaveAt = Time.realtimeSinceStartup;\n            ActiveTeamSeriesId = null;\n")

    def abandon_not_noted(src):
        return _replace_within(src, AC, ABANDON, "            teamAbandonAt = Time.realtimeSinceStartup;\n", "")
    for mutation in (empty_fence_sent, in_flight_sent, eager_clear, abandon_not_noted):
        _check(claim, mutation, _ctl_in_send)


# -- U3: the three feeding places reach every mode's marks --------------------

def test_u3_each_feeding_place_reaches_every_modes_marks_through_one_helper():
    def claim(src):
        rr = _code(src[RR])
        assert rr.count("private static readonly RoomExitMarks[] Every = { Ovt1v2, Team2v2 };") == 1
        # the list is declared after both marks, so it holds both
        _order(rr, "internal static readonly RoomExitMarks Ovt1v2 = new RoomExitMarks(\"ovt_\");",
               "internal static readonly RoomExitMarks Team2v2 = new RoomExitMarks(\"team_\");",
               "private static readonly RoomExitMarks[] Every = { Ovt1v2, Team2v2 };")
        for helper, note in (("internal static void EveryConfirmedLeave(string room)", "m.NoteConfirmedLeave(room);"),
                             ("internal static void EveryBattleStarted(string room)", "m.NoteBattleStarted(room);"),
                             ("internal static void EveryRoomJoined(string room)", "m.NoteRoomJoined(room);")):
            hb = _body(src[RR], helper)
            assert hb.count("foreach (var m in Every) " + note) == 1, helper
        req = _body(src[ESC], REQUEST)
        assert req.count("RoomExitMarks.EveryConfirmedLeave(PhotonNetwork.CurrentRoom?.Name)") == 1
        _order(req, "RoomExitMarks.EveryConfirmedLeave(", "NetworkRestart()")
        started = _body(src[GSW], STARTED)
        _order(started, "isTracking = true;", "RoomExitMarks.EveryBattleStarted(photonRoomId)")
        t = src[GSW]
        pa, pb = _span(t, POLL)
        assert _body(t[pa:pb], JOIN).count("RoomExitMarks.EveryRoomJoined(photonRoomId)") == 1
        for helper in ("RoomExitMarks.EveryConfirmedLeave(", "RoomExitMarks.EveryBattleStarted(", "RoomExitMarks.EveryRoomJoined("):
            assert _plugin_count(src, helper) == 1, helper
        # no feeding place reaches one mode's marks directly
        for mode in ("Ovt1v2", "Team2v2"):
            for note in ("NoteConfirmedLeave(", "NoteBattleStarted(", "NoteRoomJoined("):
                assert _plugin_count(src, "RoomExitMarks." + mode + "." + note) == 0, (mode, note)

    def team_left_out_of_the_battle_start(src):
        return _replace(src, GSW, "            try { RoomExitMarks.EveryBattleStarted(photonRoomId); } catch { }\n",
                        "            try { RoomExitMarks.Ovt1v2.NoteBattleStarted(photonRoomId); } catch { }\n")

    def team_left_out_of_the_list(src):
        return _replace(src, RR, "private static readonly RoomExitMarks[] Every = { Ovt1v2, Team2v2 };",
                        "private static readonly RoomExitMarks[] Every = { Ovt1v2 };")

    def team_left_out_of_the_confirmed_leave(src):
        return _replace(src, ESC, "            try { RoomExitMarks.EveryConfirmedLeave(PhotonNetwork.CurrentRoom?.Name); } catch { }\n",
                        "            try { RoomExitMarks.Ovt1v2.NoteConfirmedLeave(PhotonNetwork.CurrentRoom?.Name); } catch { }\n")
    for mutation in (team_left_out_of_the_battle_start, team_left_out_of_the_list, team_left_out_of_the_confirmed_leave):
        _check(claim, mutation, _ctl_in_team)


# -- U4: the force-exit button shows in no room --------------------------------

def test_u4_the_force_exit_button_is_drawn_nowhere_and_its_flag_needs_a_room_the_mod_did_not_issue():
    def claim(src):
        ui = _code(src[UI])
        assert ui.count("DrawMatchFoundStuckOverlay()") == 1, "only its definition; no call"
        assert ui.count("private static void DrawMatchFoundStuckOverlay()") == 1
        g = _code(src[GSW])
        assert g.count("ShouldShowMatchFoundStuckOverlay =\n                    !isModIssued && ") == 1
        for prefix in ('rname.StartsWith("ranked_")', 'rname.StartsWith("team_")', 'rname.StartsWith("ovt_")'):
            assert g.count("|| " + prefix) >= 1, prefix

    def drawn_again(src):
        return _replace(src, UI, "            // DrawMatchFoundStuckOverlay();  // intentionally not called — kept for reference\n",
                        "            DrawMatchFoundStuckOverlay();\n")
    _check(claim, drawn_again, _ctl_in_team)


# -- the ruling's Q3: the ranked clean-up call shows no failure notice ---------

def test_q3_the_ranked_clean_up_call_on_a_landed_join_shows_no_failure_notice():
    def claim(src):
        assert _code(src[PLG]).count("ApiClient.LeaveQueue(steamId, showFailureNotice: false);") == 1
        assert _plugin_count(src, "showFailureNotice: false") == 1
        body = _body(src[AC], RANKED)
        assert body.count("if (showFailureNotice)\n                            CompetitiveUI.ShowNotification(\"" + S1 + "\"") == 1
        assert body.count("Plugin.Log.LogWarning($\"[QUEUE] Leave failed after retries:") == 1

    def notice_unguarded(src):
        return _replace_within(src, AC, RANKED, "                        if (showFailureNotice)\n", "")

    def clean_up_shows_it(src):
        return _replace(src, PLG, "ApiClient.LeaveQueue(steamId, showFailureNotice: false);", "ApiClient.LeaveQueue(steamId);")
    for mutation in (notice_unguarded, clean_up_shows_it):
        _check(claim, mutation, _ctl_in_team)


# -- U5: the three sister sentences ---------------------------------------------

def _locale_values(cat_text, key):
    out = []
    lead = '["' + key + '"] = "'
    at = cat_text.find(lead)
    while at != -1:
        start = at + len(lead)
        out.append(cat_text[start:cat_text.index('",', start)])
        at = cat_text.find(lead, start)
    return out


def test_u5_the_sister_sentences_say_the_leave_was_not_confirmed_and_their_real_bound_in_every_catalogue():
    def claim(src):
        for sig, text, n in NEW:
            body = _body(src[AC], sig)
            assert body.count('"' + text + '"') == 1, (sig, text)
            vals = _locale_values(src[CAT], text)
            assert len(vals) == 4 and all(v and v != text and n in v for v in vals), (text, vals)
            assert src[KEYS].count('"' + text + '",') == 1, text
        for sig in (RANKED, TEAMLEAVE, SEND, FFALEAVE):
            body = _body(src[AC], sig)
            assert "will clear you" not in body and "will prune" not in body and "2 hours" not in body, sig
        for old in OLD:
            for f, t in src.items():
                if f.endswith(".cs") and "/" not in f:
                    assert old not in t, (f, old)
        # the FFA branch shows the retrying sentence only while the poll is re-armed
        fb = _body(src[AC], FFALEAVE)
        _order(fb, "IsFfaQueuePolling = !string.IsNullOrEmpty(OpenFfaLobbyId);",
               "CompetitiveUI.ShowNotification(IsFfaQueuePolling", '"' + S3A + '"', '"' + S3B + '"')

    def old_text_back(src):
        return _replace_within(src, AC, TEAMLEAVE, S2, OLD[1])

    def one_locale_left_out(src):
        vals = _locale_values(src[CAT], S3A)
        return _replace(src, CAT, '["' + S3A + '"] = "' + vals[-1] + '",', '["' + OLD[2] + '"] = "' + vals[-1] + '",')

    def ceiling_back(src):
        return _replace_within(src, AC, FFALEAVE, S3B, "Couldn't confirm your FFA leave with the server — your seat frees itself within 2 hours.")
    for mutation in (old_text_back, one_locale_left_out, ceiling_back):
        _check(claim, mutation, _ctl_in_send)


def test_u5_the_source_list_carries_the_new_sentences_and_not_the_old():
    with io.open(os.path.join(REPO, "tools", "i18n_source.json"), encoding="utf-8") as fh:
        js = fh.read()
    for _sig, text, _n in NEW:
        assert js.count('"' + text + '"') >= 1, text
    for old in OLD:
        assert old not in js, old

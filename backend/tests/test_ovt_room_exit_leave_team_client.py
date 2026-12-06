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
from _source_claims import REPO, _body, _check, _code, _control_comment, _replace, _replace_within, _span  # noqa: F401

GSW, ESC, AC, CAT, KEYS = "GameStateWatcher.cs", "EscLeaveRow.cs", "ApiClient.cs", "I18nCatalogues.cs", "I18nSourceKeys.g.cs"
RR, UI, PLG = "RoomExitLeaveRule.cs", "CompetitiveUI.cs", "Plugin.cs"
POLL = "private static void PollRoomState()"
EXIT = "if (!inRoom && wasInRoom)"
JOIN = "if (inRoom && !wasInRoom)"
TEAM = 'if ((photonRoomId ?? "").StartsWith("team_"))'
REQUEST = "internal static void Request(string context)"
STARTED = "private static void OnMatchStarted()"
SEND = "public static void TeamRoomExitLeave(string steamId, string fenceSeriesId)"
ABANDON = "public static void AbandonTeamAssembly(string steamId)"
CLEARS = "internal static bool ClearsBelief(Decision d)"
RANKED = "public static void LeaveQueue(string steamId, bool showFailureNotice = true)"
TEAMLEAVE = "public static void LeaveTeamQueue(string steamId)"
FFALEAVE = "public static void FfaLeaveQueue(string cause"
COMMENT = "                    // control edit\n"

# (the function that shows it, the sentence) -- the ruled form (RULING-OVT-LEAVE-T2-S-Q1-Q4)
S1 = "Couldn't confirm your queue leave with the server — your queue place frees itself in about 2 minutes (up to 17 if a match was already forming)."
S2 = "Couldn't confirm your 2v2 leave with the server — your place frees itself in about 2 minutes (up to 18 if a match was already forming)."
S2R = "Couldn't confirm your 2v2 leave with the server — your seat frees itself within 15 minutes."
S3A = "Couldn't confirm your FFA leave with the server — still retrying. If you close the game, your seat frees itself within 15 minutes (up to 17 if the lobby was starting)."
S3B = "Couldn't confirm your FFA leave with the server — your seat frees itself within 15 minutes (up to 17 if the lobby was starting)."
# fix 1, F3: the confirmed 2v2 exit after a battle sends nothing; this tells the player the seat is held
S4 = "You left the 2v2 game — your seat frees itself within 15 minutes (later if the next series was being opened as you left); until then no new game can start for you."
NEW = [(RANKED, S1, "17"), (TEAMLEAVE, S2, "18"), (SEND, S2R, "15"), (FFALEAVE, S3A, "17"), (FFALEAVE, S3B, "17")]
TEXTS = [(text, n) for _sig, text, n in NEW] + [(S4, "15")]
OLD = ["Couldn't confirm queue leave — the server will clear you shortly.",
       "Couldn't confirm 2v2 queue leave — the server will clear you shortly.",
       "Couldn't confirm FFA leave — the server will clear you shortly.",
       # turn 2's FFA forms, before fix 1 gave them the lobby start's longer bound
       "Couldn't confirm your FFA leave with the server — still retrying. If you close the game, your seat frees itself within 15 minutes.",
       "Couldn't confirm your FFA leave with the server — your seat frees itself within 15 minutes.",
       # fix 1's seat-held form, before fix 2 named the next series' opening (G2)
       "You left the 2v2 game — your seat frees itself within 15 minutes; until then no new game can start for you."]
CAT_SIGS = tuple("private static readonly Dictionary<string, string> %s = " % c for c in ("ES", "RU", "UK", "SV"))
TEAMPOLL = "private static void ParseTeamQueuePoll("
OVTPOLL = "public static void UpdateOvtQueuePoll(bool force)"
TAKE = "internal void TakeAtExit(string room, float now, out bool battleStarted, out bool confirmedLeave,"
JOINED = "internal void NoteRoomJoined(string room)"
HELD = "internal static bool TellsSeatHeld(Decision d)"
FFACAUSE = "internal static string FfaExitCause(bool gameStartedInRoom, bool readmittedIntoRoom, Func<string> inRoomCause)"
RDM, THR = "FfaReadmit.cs", "TeamHoldReturn.cs"
RDMACT = "private static void Act(string step, FfaReadmitEntryRules.RdmNext next, FfaReadmitEntryRules.RdmAnswer a)"
FFA = 'if ((photonRoomId ?? "").StartsWith("ffa_"))'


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
    anchor = "                    string teamFence = teamPlan.Fence;\n"
    assert t.count(anchor) == 1
    s[GSW] = t.replace(anchor, COMMENT + anchor, 1)
    return s


def _ctl_in_send(src):
    return _replace_within(src, AC, SEND, "            if (string.IsNullOrEmpty(steamId) || steamId == \"unknown\") return;\n",
                           "            // control edit\n            if (string.IsNullOrEmpty(steamId) || steamId == \"unknown\") return;\n")


# -- U2: the call stands inside the team exit branch, before any clear ---------

def test_u2_the_team_leave_is_decided_and_sent_inside_the_team_exit_branch_before_any_clear():
    def claim(src):
        br = _team_branch(src)
        for op in ("ApiClient.TeamRoomExitLeave(", "ApiClient.TeamRoomExit(", "RoomExitLeaveRule.PlanExit(",
                   "ApiClient.ActiveTeamSeriesId = null;", "RoomExitLeaveRule.LogLine(\"2v2-EXIT\", teamLeave)",
                   "RoomExitLeaveRule.ClearsBelief(teamLeave, ApiClient.ActiveTeamSeriesId, teamFence)"):
            assert br.count(op) == 1, (op, br.count(op))
        # ROUND-T2 R1: the fence and the in-flight marker are the departing
        # room's record's (PlanExit), never the process-wide id or flag
        _order(br, "TransportExit.TryGetFreshInvoluntary(",
               "RoomExitLeaveRule.PlanExit(RoomExitLeaveRule.LeaveTable.Team2v2, RoomExitMarks.Team2v2,",
               "photonRoomId, Time.realtimeSinceStartup, teamTransport)",
               "string teamFence = teamPlan.Fence;",
               "var teamLeave = teamPlan.Leave;",
               "Plugin.Log.LogInfo(RoomExitLeaveRule.LogLine(\"2v2-EXIT\", teamLeave))",
               "if (teamLeave.Send)",
               "if (teamLeave.Cause == RoomExitLeaveRule.RoomExitRoute)",
               "ApiClient.TeamRoomExit(MatchTracker.LocalSteamId, teamFence)",
               "else",
               "ApiClient.TeamRoomExitLeave(MatchTracker.LocalSteamId, teamFence)",
               "if (RoomExitLeaveRule.ClearsBelief(teamLeave, ApiClient.ActiveTeamSeriesId, teamFence))",
               "ApiClient.ActiveTeamSeriesId = null;")
        # the whole exit block holds one team leave call and one clear of the
        # team belief, both in this branch, and never the gated menu leave
        block = _code(_exit_block(src))
        assert block.count("TeamRoomExitLeave(") == 1
        assert block.count("TeamRoomExit(") == 1, "one room-exit call in the exit block (LEAVE-FREE-1's 2v2 cell)"
        assert block.count("ActiveTeamSeriesId = null") == 1
        assert "LeaveTeamQueue(" not in block and "AbandonTeamAssembly(" not in block
        assert "isTracking" not in br

    def call_after_clear(src):
        s = _replace(src, GSW, "                            try { ApiClient.TeamRoomExitLeave(MatchTracker.LocalSteamId, teamFence); } catch { }\n", "")
        return _replace(s, GSW, "                        ApiClient.ActiveTeamSeriesId = null;\n                    if (RoomExitLeaveRule.TellsSeatHeld(teamLeave))\n",
                        "                        ApiClient.ActiveTeamSeriesId = null;\n"
                        "                    if (teamLeave.Send) { try { ApiClient.TeamRoomExitLeave(MatchTracker.LocalSteamId, teamFence); } catch { } }\n"
                        "                    if (RoomExitLeaveRule.TellsSeatHeld(teamLeave))\n")

    def eager_clear(src):
        return _replace(src, GSW, "                    string teamFence = teamPlan.Fence;\n",
                        "                    string teamFence = teamPlan.Fence;\n"
                        "                    ApiClient.ActiveTeamSeriesId = null;\n")
    def room_exit_after_clear(src):
        s = _replace(src, GSW, "                            try { ApiClient.TeamRoomExit(MatchTracker.LocalSteamId, teamFence); } catch { }\n", "")
        return _replace(s, GSW, "                        ApiClient.ActiveTeamSeriesId = null;\n                    if (RoomExitLeaveRule.TellsSeatHeld(teamLeave))\n",
                        "                        ApiClient.ActiveTeamSeriesId = null;\n"
                        "                    if (teamLeave.Send) { try { ApiClient.TeamRoomExit(MatchTracker.LocalSteamId, ApiClient.ActiveTeamSeriesId); } catch { } }\n"
                        "                    if (RoomExitLeaveRule.TellsSeatHeld(teamLeave))\n")
    for mutation in (call_after_clear, eager_clear, room_exit_after_clear):
        _check(claim, mutation, _ctl_in_team)


# -- the ruling's Q1: the belief clears in the confirmed cells only ------------

def test_q1_the_team_belief_clears_after_the_copies_in_the_confirmed_cells_only():
    def claim(src):
        body = _body(src[RR], CLEARS)
        assert body.count("return string.Equals(d.Why, WhyConfirmed, StringComparison.Ordinal);") == 1
        assert "WhyTransport" not in body and "WhyUnclassified" not in body
        br = _team_branch(src)
        assert br.count("if (RoomExitLeaveRule.ClearsBelief(teamLeave, ApiClient.ActiveTeamSeriesId, teamFence))\n                        ApiClient.ActiveTeamSeriesId = null;") == 1

    def clears_in_a_transport_cell(src):
        return _replace_within(src, RR, CLEARS, "return string.Equals(d.Why, WhyConfirmed, StringComparison.Ordinal);",
                               "return string.Equals(d.Why, WhyConfirmed, StringComparison.Ordinal) || string.Equals(d.Why, WhyTransport, StringComparison.Ordinal);")

    def clears_on_the_transport_cause(src):
        return _replace(src, GSW, "if (RoomExitLeaveRule.ClearsBelief(teamLeave, ApiClient.ActiveTeamSeriesId, teamFence))\n",
                        "if (RoomExitLeaveRule.ClearsBelief(teamLeave, ApiClient.ActiveTeamSeriesId, teamFence) || teamTransport)\n")
    for mutation in (clears_in_a_transport_cell, clears_on_the_transport_cause):
        _check(claim, mutation, _ctl_in_team)


# -- U2: the send copies its fence at entry and clears in its response ----------

def test_u2_the_team_send_takes_the_rooms_fence_refuses_an_empty_one_and_marks_its_rooms_in_flight():
    """ROUND-T2 R1: the untagged 2v2 leave takes its fence from the exit (the
    departing room's record), refuses an empty one, and notes the leave in
    flight on the rooms naming that series until its answer; the exit's own
    PlanExit reads that marker (no process-wide in-flight flag remains)."""
    def claim(src):
        body = _body(src[AC], SEND)
        _order(body, "if (string.IsNullOrEmpty(fenceSeriesId)) return;",
               "RoomExitMarks.Team2v2.NoteLeaveSent(fenceSeriesId, Time.realtimeSinceStartup);",
               "&expected_series_id={UnityWebRequest.EscapeURL(fenceSeriesId)}",
               "PostRequestWithRetry(",
               "RoomExitMarks.Team2v2.NoteLeaveEnded(fenceSeriesId);",
               "if (string.Equals(ActiveTeamSeriesId, fenceSeriesId, StringComparison.Ordinal))",
               "ActiveTeamSeriesId = null;")
        head = body[:body.index("PostRequestWithRetry(")]
        assert "ActiveTeamSeriesId" not in head, "the send neither reads nor clears the belief before the request"
        assert "cause=" not in body, "the team route takes no cause"
        assert "TeamLeaveInFlight" not in _code(src[AC]), "no process-wide in-flight flag"
        ab = _body(src[AC], ABANDON)
        _order(ab, "string fenceSeriesId = ActiveTeamSeriesId;",
               "RoomExitMarks.Team2v2.NoteLeaveSent(fenceSeriesId, Time.realtimeSinceStartup);",
               "PostRequestWithRetry(", "RoomExitMarks.Team2v2.NoteLeaveEnded(fenceSeriesId);")

    def empty_fence_sent(src):
        return _replace_within(src, AC, SEND, "            if (string.IsNullOrEmpty(fenceSeriesId)) return;\n", "")

    def own_fence_read(src):
        return _replace_within(src, AC, SEND, "            if (string.IsNullOrEmpty(fenceSeriesId)) return;\n",
                               "            fenceSeriesId = ActiveTeamSeriesId;\n            if (string.IsNullOrEmpty(fenceSeriesId)) return;\n")

    def not_marked(src):
        return _replace_within(src, AC, SEND, "            try { RoomExitMarks.Team2v2.NoteLeaveSent(fenceSeriesId, Time.realtimeSinceStartup); } catch { }\n", "")

    def eager_clear(src):
        return _replace_within(src, AC, SEND, "            try { RoomExitMarks.Team2v2.NoteLeaveSent(fenceSeriesId, Time.realtimeSinceStartup); } catch { }\n",
                               "            try { RoomExitMarks.Team2v2.NoteLeaveSent(fenceSeriesId, Time.realtimeSinceStartup); } catch { }\n"
                               "            ActiveTeamSeriesId = null;\n")

    def abandon_not_noted(src):
        return _replace_within(src, AC, ABANDON, "            try { RoomExitMarks.Team2v2.NoteLeaveSent(fenceSeriesId, Time.realtimeSinceStartup); } catch { }\n", "")
    for mutation in (empty_fence_sent, own_fence_read, not_marked, eager_clear, abandon_not_noted):
        _check(claim, mutation, _ctl_in_send)


# -- U3: the three feeding places reach every mode's marks --------------------

def test_u3_each_feeding_place_reaches_every_modes_marks_through_one_helper():
    def claim(src):
        rr = _code(src[RR])
        assert rr.count("private static readonly RoomExitMarks[] Every = { Ovt1v2, Team2v2 };") == 1
        # the list is declared after both marks, so it holds both
        _order(rr, "internal static readonly RoomExitMarks Ovt1v2 = new RoomExitMarks(\"ovt_\", null);",
               "internal static readonly RoomExitMarks Team2v2 = new RoomExitMarks(\"team_\", null);",
               "private static readonly RoomExitMarks[] Every = { Ovt1v2, Team2v2 };")
        for helper, note in (("internal static void EveryConfirmedLeave(string room)", "m.NoteConfirmedLeave(room);"),
                             ("internal static void EveryBattleStarted(string room)", "m.NoteBattleStarted(room);"),
                             ("internal static void EveryRoomJoined(string room, bool spectator)", "m.NoteRoomJoined(room);")):
            hb = _body(src[RR], helper)
            assert hb.count("foreach (var m in Every) " + note) == 1, helper
        req = _body(src[ESC], REQUEST)
        assert req.count("RoomExitMarks.EveryConfirmedLeave(PhotonNetwork.CurrentRoom?.Name)") == 1
        _order(req, "RoomExitMarks.EveryConfirmedLeave(", "NetworkRestart()")
        started = _body(src[GSW], STARTED)
        _order(started, "isTracking = true;", "RoomExitMarks.EveryBattleStarted(photonRoomId)")
        t = src[GSW]
        pa, pb = _span(t, POLL)
        assert _body(t[pa:pb], JOIN).count("RoomExitMarks.EveryRoomJoined(photonRoomId, RoomActors.LocalIsSpectator)") == 1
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


# -- fix 2, G1: the record of landings is read when the marks are built and written at the landing

ATTACH = "internal static void AttachRecord(RoomLandingRecord record)"
LOAD = "internal void Load()"
NOTE = "internal void Note(string room)"
FIRST = "internal bool IsFirstAssembledLanding(string room)"
EVERYJOIN = "internal static void EveryRoomJoined(string room, bool spectator)"
ONDISK = "internal static RoomLandingRecord OnDisk(string path, Action<string> log)"
PARSE = "internal static bool TryParse(string text, out Dictionary<string, DateTime> rooms)"
INIT = "public static void Initialize("


def test_g1_the_record_is_read_once_when_attached_and_written_at_the_landing_before_its_rule_returns():
    def claim(src):
        rr = src[RR]
        att = _body(rr, ATTACH)
        assert att.count("record.Load();") == 1
        _order(att, "if (record == null) return;", "record.Load();", "_installation = record;")
        load = _body(rr, LOAD)
        assert load.count("_read()") == 1, "the read, once, inside Load"
        # ADD 1, A1: the parse fails toward empty, a refusal or an exception alike
        _order(load, "try { parsed = TryParse(text, out rooms); }", "catch (Exception) { parsed = false; }",
               "if (text == null || !parsed || rooms == null)", "_rooms = rooms;")
        assert _body(rr, PARSE).count("|| s > MaxUnixSeconds)") == 1, "the parse refuses seconds a DateTime cannot hold"
        _order(att, "try { record.Load(); } catch { }", "_installation = record;")
        _order(load, "if (_rooms != null) return;", "text = _read();", "TryParse(text, out rooms)", "_rooms = rooms;")
        first = _body(rr, FIRST)
        assert first.count("!Record.Holds(room)") == 1, "the fresh case consults the record"
        joined = _body(rr, JOINED)
        assert joined.count("Record.Note(room);") == 1, "the write, once, inside the landing's rule"
        _order(joined, "bool fresh = IsFirstAssembledLanding(room);", "if (!Covers(room)) return;",
               "if (!fresh) _battleRoom = room;", "Record.Note(room);")
        assert ";" not in joined[joined.index("Record.Note(room);") + len("Record.Note(room);"):], \
            "the write is the rule's last statement, before its return"
        assert "Record." not in _body(rr, TAKE), "the exit writes nothing"
        note = _body(rr, NOTE)
        assert note.count("_write(Format(_rooms))") == 1
        # ADD 1, A2: the writer writes only what the parser reads back
        _order(note, "if (room.IndexOfAny(Unwritable) >= 0)", "Load();", "_rooms[room] = now;")
        assert _code(rr).count("private static readonly char[] Unwritable = { '\\t', '\\r', '\\n' };") == 1
        _order(note, "_rooms[room] = now;", "Prune(_rooms, now, room);", "_write(Format(_rooms))")
        disk = _body(rr, ONDISK)
        assert disk.count("File.ReadAllText(path)") == 1 and disk.count("File.WriteAllText(tmp, text)") == 1
        ej = _body(rr, EVERYJOIN)
        _order(ej, "if (spectator) return;", "foreach (var m in Every) m.NoteRoomJoined(room);")
        assert _plugin_count(src, "RoomExitMarks.AttachRecord(") == 1
        init = _body(src[AC], INIT)
        _order(init, "LoadOutbox();", "RoomExitMarks.AttachRecord(RoomLandingRecord.OnDisk(",
               "Path.Combine(BepInEx.Paths.ConfigPath, RoomLandingRecord.FileName)")

    def not_read(src):
        return _replace(src, RR, "            try { text = _read(); }\n", "            try { text = null; }\n")

    def not_consulted(src):
        return _replace(src, RR, "                   && !_joined.Contains(room)\n                   && !Record.Holds(room);\n",
                        "                   && !_joined.Contains(room);\n")

    def not_written(src):
        return _replace(src, RR, "            _joined.Add(room);\n            Record.Note(room);\n", "            _joined.Add(room);\n")

    def written_at_the_exit(src):
        # the exit's working body (ROUND-T2 R1: the room's record, its own
        # confirmed mark consumed in one line)
        s = not_written(src)
        return _replace(s, RR, "            if (confirmedLeave) _confirmedRoom = null;\n",
                        "            if (confirmedLeave) _confirmedRoom = null;\n            Record.Note(room);\n")

    def never_attached(src):
        return _replace(src, AC, "                RoomExitMarks.AttachRecord(RoomLandingRecord.OnDisk(\n",
                        "                RoomExitMarks.Holds(null); (RoomLandingRecord.OnDisk(\n")

    def spectator_recorded(src):
        return _replace(src, RR, "            if (spectator) return;\n", "")

    def range_check_removed(src):
        return _replace(src, RR, "out s)\n                    || s > MaxUnixSeconds)\n", "out s))\n")

    def parse_catch_removed(src):
        return _replace(src, RR, "                try { parsed = TryParse(text, out rooms); }\n                catch (Exception) { parsed = false; }\n",
                        "                parsed = TryParse(text, out rooms);\n")

    def name_gate_removed(src):
        return _replace(src, RR, "            if (room.IndexOfAny(Unwritable) >= 0) { Once(ref _nameLogged, \"[ROOM-LANDINGS] a room name the record cannot hold was left out\"); return; }\n", "")

    for mutation in (not_read, not_consulted, not_written, written_at_the_exit, never_attached, spectator_recorded,
                     range_check_removed, parse_catch_removed, name_gate_removed):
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


_CAT_SPANS = {}


def _catalogue_spans(cat_text):
    """Each catalogue's own brace-balanced initializer (es, ru, uk, sv), found
    once per catalogue text."""
    key = hash(cat_text)
    if key not in _CAT_SPANS:
        _CAT_SPANS[key] = [_span(cat_text, sig) for sig in CAT_SIGS]
    return _CAT_SPANS[key]


def _rows_per_catalogue(cat_text, key):
    """The rows of `key` in each catalogue, each catalogue judged alone."""
    return [_locale_values(cat_text[a:b], key) for a, b in _catalogue_spans(cat_text)]


def _one_row_each(cat_text, key, n):
    rows = _rows_per_catalogue(cat_text, key)
    assert [len(r) for r in rows] == [1, 1, 1, 1], (key, [len(r) for r in rows])
    assert all(r[0] and r[0] != key and n in r[0] for r in rows), (key, rows)


def _moved_row(src, key):
    """Mutation: the es row of `key` goes, and the ru row stands twice (four rows in all)."""
    s = dict(src)
    t = s[CAT]
    (ea, eb), (ra, rb) = _catalogue_spans(t)[:2]
    lead = '["' + key + '"] = "'
    es_at = t.index(lead, ea, eb)
    es_end = t.index('",', es_at) + 2
    ru_at = t.index(lead, ra, rb)
    ru_row = t[ru_at:t.index('",', ru_at) + 2]
    t = t[:ru_at] + ru_row + "\n            " + t[ru_at:]
    t = t[:es_at] + t[es_end:]
    s[CAT] = t
    assert sum(len(r) for r in _rows_per_catalogue(t, key)) == 4, "the mutation keeps the global count"
    return s


def test_u5_the_sister_sentences_say_the_leave_was_not_confirmed_and_their_real_bound_in_every_catalogue():
    def claim(src):
        for sig, text, n in NEW:
            body = _body(src[AC], sig)
            assert body.count('"' + text + '"') == 1, (sig, text)
        for text, n in TEXTS:
            _one_row_each(src[CAT], text, n)
            assert src[KEYS].count('"' + text + '",') == 1, text
        for old in OLD:
            assert sum(len(r) for r in _rows_per_catalogue(src[CAT], old)) == 0, old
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

    def es_row_moved_to_ru(src):
        return _moved_row(src, S4)

    def s3a_es_row_moved_to_ru(src):
        return _moved_row(src, S3A)

    # fix 2, G2: the seat-held sentence's fix 1 form back, in the source and in one catalogue
    def s4_prior_form_back(src):
        return _replace(src, GSW, '"' + S4 + '"', '"' + OLD[-1] + '"')

    def s4_one_catalogue_keeps_the_prior_form(src):
        vals = _locale_values(src[CAT], S4)
        return _replace(src, CAT, '["' + S4 + '"] = "' + vals[2] + '",', '["' + OLD[-1] + '"] = "' + vals[2] + '",')
    for mutation in (old_text_back, one_locale_left_out, ceiling_back, es_row_moved_to_ru, s3a_es_row_moved_to_ru,
                     s4_prior_form_back, s4_one_catalogue_keeps_the_prior_form):
        _check(claim, mutation, _ctl_in_send)


def _source_list_claim(js_text, texts, olds):
    """The source list's own `strings` members: each text exactly once, no old
    text; a copy in `contexts` or anywhere else in the file does not count."""
    import json
    strings = json.loads(js_text)["strings"]
    for text in texts:
        assert strings.count(text) == 1, (text, strings.count(text))
    for old in olds:
        assert old not in strings, old


def _source_list_check(texts, olds, drop):
    """The three-way run on the list: the tree, `drop` taken out of `strings`
    while its other copies stay (must red), an unrelated member added (green)."""
    import json
    with io.open(os.path.join(REPO, "tools", "i18n_source.json"), encoding="utf-8") as fh:
        js = fh.read()
    _source_list_claim(js, texts, olds)
    data = json.loads(js)
    data["strings"] = [s for s in data["strings"] if s != drop]
    data.setdefault("contexts", {})[drop] = data.get("contexts", {}).get(drop, "a copy outside strings")
    mutant = json.dumps(data, ensure_ascii=False)
    assert drop in mutant
    try:
        _source_list_claim(mutant, texts, olds)
    except AssertionError:
        pass
    else:
        raise AssertionError("the mutation STAYED GREEN")
    data = json.loads(js)
    data["strings"].append("control edit, an unrelated member")
    _source_list_claim(json.dumps(data, ensure_ascii=False), texts, olds)


def test_u5_the_source_list_carries_the_new_sentences_and_not_the_old():
    texts = [text for text, _n in TEXTS]
    for drop in (S4, S3A):
        _source_list_check(texts, OLD, drop)


# -- fix 1, F1: one assembly feed; the exit keeps the battle fact ----------------

def test_f1_the_two_polls_feed_the_assembly_and_no_way_back_does():
    def claim(src):
        hb = _body(src[RR], "internal static void EveryRoomAssembled(string room)")
        assert hb.count("foreach (var m in Every) m.NoteRoomAssembled(room);") == 1
        tp = _body(src[AC], TEAMPOLL)
        assert tp.count("RoomExitMarks.EveryRoomAssembled(data.room_name);") == 1
        _order(tp, "RoomExitMarks.EveryRoomAssembled(data.room_name);", "Plugin.SetPendingRoom(data.room_name,")
        op = _body(src[AC], OVTPOLL)
        assert op.count("RoomExitMarks.EveryRoomAssembled(room);") == 1
        _order(op, "RoomExitMarks.EveryRoomAssembled(room);", "Plugin.SetPendingRoom(room, region,")
        assert _plugin_count(src, "RoomExitMarks.EveryRoomAssembled(") == 2
        assert _plugin_count(src, "NoteRoomAssembled(", skip=(RR,)) == 0
        thr = _code(src[THR])
        assert "EveryRoomAssembled" not in thr and "NoteRoomAssembled" not in thr, \
            "the hold return feeds nothing: its landing reads a battle"
        # ROUND-T2 R1: its one use of the marks writes the admitted room's series, no assembly fact
        assert thr.count("RoomExitMarks.") == 1 and thr.count("RoomExitMarks.BindEverySeries(a.Room, a.SeriesId);") == 1

    def team_feed_removed(src):
        return _replace(src, AC, "                    try { RoomExitMarks.EveryRoomAssembled(data.room_name); } catch { }\n", "")

    def ovt_feed_removed(src):
        return _replace(src, AC, "                        try { RoomExitMarks.EveryRoomAssembled(room); } catch { }\n", "")

    def hold_return_fed(src):
        return _replace(src, THR, "            Plugin.SetPendingRoom(a.Room, a.Region);\n",
                        "            try { RoomExitMarks.EveryRoomAssembled(a.Room); } catch { }\n"
                        "            Plugin.SetPendingRoom(a.Room, a.Region);\n")
    for mutation in (team_feed_removed, ovt_feed_removed, hold_return_fed):
        _check(claim, mutation, _ctl_in_team)


def test_f1_the_exit_consumes_the_confirmed_leave_and_keeps_the_battle_fact():
    def claim(src):
        tb = _body(src[RR], TAKE)
        assert tb.count("_confirmedRoom = null;") == 1
        assert "_battleRoom =" not in tb, "the exit never writes the battle fact"
        jb = _body(src[RR], JOINED)
        _order(jb, "bool fresh = IsFirstAssembledLanding(room);", "_assembledRoom = null;",
               "if (!string.Equals(_battleRoom, room, StringComparison.Ordinal)) _battleRoom = null;",
               "if (!Covers(room)) return;", "if (!fresh) _battleRoom = room;", "_joined.Add(room);")
        assert jb.count("_battleRoom = null;") == 1 and jb.count("_battleRoom = room;") == 1

    def erase_back(src):
        return _replace_within(src, RR, TAKE, "            if (confirmedLeave) _confirmedRoom = null;\n",
                               "            _battleRoom = null;\n            if (confirmedLeave) _confirmedRoom = null;\n")

    def default_fresh(src):
        return _replace_within(src, RR, JOINED, "            if (!fresh) _battleRoom = room;\n", "")

    def same_room_dropped(src):
        return _replace_within(src, RR, JOINED,
                               "            if (!string.Equals(_battleRoom, room, StringComparison.Ordinal)) _battleRoom = null;\n",
                               "            _battleRoom = null;\n")
    for mutation in (erase_back, default_fresh, same_room_dropped):
        _check(claim, mutation, _control_comment(RR, TAKE))


# -- fix 1, F3: the confirmed 2v2 exit after a battle tells the player -----------

def test_f3_the_confirmed_team_exit_that_sends_nothing_tells_the_player_the_seat_is_held():
    def claim(src):
        assert _body(src[RR], HELD).count("return ClearsBelief(d) && !d.Send;") == 1
        br = _team_branch(src)
        _order(br, "if (RoomExitLeaveRule.ClearsBelief(teamLeave, ApiClient.ActiveTeamSeriesId, teamFence))\n                        ApiClient.ActiveTeamSeriesId = null;",
               "if (RoomExitLeaveRule.TellsSeatHeld(teamLeave))", 'CompetitiveUI.ShowNotification("' + S4 + '"')
        assert br.count('"' + S4 + '"') == 1
        assert _plugin_count(src, '"' + S4 + '"', skip=(CAT, KEYS)) == 1

    def told_when_sent(src):
        return _replace_within(src, RR, HELD, "return ClearsBelief(d) && !d.Send;", "return ClearsBelief(d);")

    def told_never(src):
        return _replace(src, GSW, "if (RoomExitLeaveRule.TellsSeatHeld(teamLeave))", "if (false && RoomExitLeaveRule.TellsSeatHeld(teamLeave))")
    for mutation in (told_when_sent, told_never):
        _check(claim, mutation, _ctl_in_team)


# -- fix 1, F2: the FFA failure comment holds in every state ----------------------

def test_f2_the_ffa_failure_comment_names_the_lease_taken_again_after_the_close():
    def claim(src):
        fb = src[AC][slice(*_span(src[AC], FFALEAVE))]
        assert "no lease\n                        // outlives" not in fb and "no lease outlives" not in fb
        for term in ("counts as present for 75 s after its last poll", "15-minute assembly lease",
                     "(main.py 61910, 62115,", '17 if the lobby was starting".'):
            assert fb.count(term) == 1, term

    def old_comment_back(src):
        return _replace_within(src, AC, FFALEAVE, "                        // 15-minute assembly lease (main.py 61910, 62115,\n",
                               "                        // no lease outlives 15 minutes (main.py 61910, 62115,\n")
    _check(claim, old_comment_back, _ctl_in_send)


# -- fix 1, FQ2: the FFA exit reads the readmission's own state -------------------

def _ffa_branch(src):
    block = _exit_block(src)
    code = _code(block)
    assert code.count(FFA) == 1
    at = code.index(FFA)
    masked = mask_code(block)
    ob = masked.index("{", at + len(FFA))
    depth = 0
    for i in range(ob, len(masked)):
        if masked[i] == "{":
            depth += 1
        elif masked[i] == "}":
            depth -= 1
            if depth == 0:
                return code[ob:i + 1]
    raise AssertionError("the ffa_ branch's braces do not balance")


def test_fq2_the_ffa_exit_reads_the_game_start_or_the_readmission_claim_of_this_room():
    def claim(src):
        br = _ffa_branch(src)
        _order(br, "rdmRoom = FfaReadmit.ClaimedRoomIs(photonRoomId);",
               "ApiClient.FfaLeaveQueue(RoomExitLeaveRule.FfaExitCause(FfaMode.GameStartedInRoom, rdmRoom, ApiClient.FfaInRoomExitCause), label: \"room_exit\")",
               "FfaMode.OnRoomLeft();")
        assert _body(src[RR], FFACAUSE).count('return gameStartedInRoom || readmittedIntoRoom ? inRoomCause() : "";') == 1
        rdm = _code(src[RDM])
        assert rdm.count("_lastClaimedRoom =") == 1, "set once, never cleared"
        act = _body(src[RDM], RDMACT)
        _order(act, "case FfaReadmitEntryRules.RdmNext.JoinRoom:", "_lastClaimedRoom = State.Room;",
               "case FfaReadmitEntryRules.RdmNext.BindAgain:")

    def readmission_unread(src):
        return _replace(src, GSW, "try { rdmRoom = FfaReadmit.ClaimedRoomIs(photonRoomId); } catch { }",
                        "try { rdmRoom = false && FfaReadmit.ClaimedRoomIs(photonRoomId); } catch { }")

    def or_dropped(src):
        return _replace_within(src, RR, FFACAUSE, 'return gameStartedInRoom || readmittedIntoRoom ? inRoomCause() : "";',
                               'return gameStartedInRoom ? inRoomCause() : "";')

    def cleared_on_release(src):
        return _replace(src, RDM, "            return FfaReadmitEntryRules.Abandon(State, identity, byRoom, all);\n",
                        "            _lastClaimedRoom = null;\n            return FfaReadmitEntryRules.Abandon(State, identity, byRoom, all);\n")
    for mutation in (readmission_unread, or_dropped, cleared_on_release):
        _check(claim, mutation, _ctl_in_team)

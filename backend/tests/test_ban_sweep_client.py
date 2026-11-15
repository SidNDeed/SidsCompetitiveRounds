"""The ban lane's client call sites around BanRules (the room sweep, the
opponent check, the admin length step, the ban page).

BanRules' rules run in tools/client-rules-harness (suite `ban`). This file
reads the plugin source where those rules meet ROUNDS, Photon and the
screens, which the harness cannot compile:

  - no room flag and no held-back report: the fold's room-flag names are gone
    from the plugin, and the outbox's send-and-retire coroutine is main
    36e027bd's once comments and spacing are set aside;
  - a sweep stay begins at every room join and ends at every leave, every
    disconnect and every exit the poll finds; an answer for a stay that has
    ended is dropped where it lands;
  - the free moment is read from the client's own game state, never the
    room's name, and the leave is the exit the client already makes;
  - the sweep, the opponent check and the admin length step ask through the
    one shared /mod/check request, and the opponent check's handler is
    main's;
  - the sweep runs before the poll's spectator branch returns;
  - the ban page reads a whole answer, the length step asks before it
    offers, the success notices show what the server recorded, and the
    appeal draft is cleared only while it holds what was sent.

Every check has a control here: the same check run on a copy with the fix
taken out, which must fail. A pattern that finds nothing fails.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from _cs_structure import code_of, mask_code

PLUGIN = Path(__file__).resolve().parents[2] / "plugin"

# main 36e027bd, measured with _flat(code_of(...)) on that commit's
# ApiClient.cs: the outbox coroutine, and the opponent check's answer handler
# (the body of its `(success, response) =>` lambda).
MAIN_OUTBOX_SHA = "54c2af65057cf6bde6cfcc64c327e98fc41d4dd60e8901444a9d2c35a440516b"
MAIN_OPPONENT_HANDLER_SHA = "2a2e84451d9adcf2d040bc3327f408f85d628b4ac3ffd3815309bbc0ffc264ea"

# Names the fold's room flag and report hold used (fold tip 3279544c).
FOLD_NAMES = ("FlagRoom", "RoomFlagged", "BanFlaggedRoom", "LeavingForBan", "BanRefusesDcReport",
              "SweepCache", "BanKnownBanned", "NoteBanAnswer", "ModCheckBanned",
              "SweepRetrySeconds", "RouteRetrySeconds", "EndKnown")


def _src(name: str) -> str:
    return (PLUGIN / name).read_text(encoding="utf-8")


def _flat(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _once(text: str, needle: str) -> int:
    """The one place `needle` stands in `text`; none or several fail."""
    n = text.count(needle)
    assert n == 1, f"{needle!r} stands {n} times, not once"
    return text.index(needle)


def _swap(src: str, old: str, new: str) -> str:
    assert src.count(old) == 1, f"control anchor stands {src.count(old)} times: {old!r}"
    return src.replace(old, new, 1)


def _block_after(text: str, needle: str) -> str:
    masked = mask_code(text)
    at = _once(masked, needle)
    open_brace = masked.index("{", at + len(needle))
    depth = 0
    for i in range(open_brace, len(masked)):
        if masked[i] == "{":
            depth += 1
        elif masked[i] == "}":
            depth -= 1
            if depth == 0:
                return text[open_brace:i + 1]
    raise AssertionError(f"unbalanced block after {needle!r}")


# ── A1: no room flag, no held-back report ───────────────────────────────────

def _fold_names_in(masked_by_file: dict) -> list:
    found = []
    for name, masked in masked_by_file.items():
        for n in FOLD_NAMES:
            for m in re.finditer(r"\b" + n + r"\b", masked):
                found.append(f"{name}:{masked.count(chr(10), 0, m.start()) + 1}: {n}")
    return found


def test_room_flag_and_report_hold_names_are_gone():
    masked = {p.name: mask_code(p.read_text(encoding="utf-8")) for p in sorted(PLUGIN.glob("*.cs"))}
    assert len(masked) > 50
    assert _fold_names_in(masked) == []
    planted = dict(masked)
    planted["GameStateWatcher.cs"] = mask_code(_src("GameStateWatcher.cs") + "\nclass P { static bool LeavingForBan; }\n")
    assert [f for f in _fold_names_in(planted) if f.endswith(": LeavingForBan")], "control: a planted name is found"


def _outbox_sha(api: str) -> str:
    return _sha(_flat(code_of(api, "private static IEnumerator OutboxPass()")))


def test_outbox_pass_is_mains():
    """A report the server refuses with a 4xx (but 401 and 429) is final for
    the outbox exactly as in main: OutboxPass, permanence rule included."""
    api = _src("ApiClient.cs")
    assert _outbox_sha(api) == MAIN_OUTBOX_SHA
    held = _swap(api, "bool permanent =\n                        !retryableMacroResponse",
                 "bool permanent =\n                        !BanState.Locked && !retryableMacroResponse")
    assert _outbox_sha(held) != MAIN_OUTBOX_SHA, "control: a changed permanence rule is caught"


# ── A2: one stay per room join ──────────────────────────────────────────────

def _stay_hook_problems(plugin: str, gsw: str) -> list:
    out = []
    joined = _flat(code_of(plugin, "public void OnJoinedRoom()"))
    if "GameStateWatcher.BeginBanStay();" not in joined:
        out.append("OnJoinedRoom does not begin a stay")
    for sig in ("public void OnLeftRoom()", "public void OnDisconnected(Photon.Realtime.DisconnectCause cause)"):
        if "GameStateWatcher.EndBanStay();" not in _flat(code_of(plugin, sig)):
            out.append(sig + " does not end the stay")
    room = code_of(gsw, "private static void PollRoomState()")
    if "EndBanStay();" not in _flat(_block_after(room, "if (!inRoom && wasInRoom)")):
        out.append("the poll's room-exit edge does not end the stay")
    tick = _flat(code_of(gsw, "private static void TickBanSweep()"))
    if "if(!inRoom||room==null){EndBanStay();return;}" not in tick:
        out.append("the tick does not end the stay out of a room")
    if "if(banStay==null||banStay.Ended||!ReferenceEquals(banStayRoom,room))BeginBanStay();" not in tick:
        out.append("the tick does not begin a stay for a room object no callback reported")
    begin = _flat(code_of(gsw, "internal static void BeginBanStay()"))
    if not begin.startswith("{EndBanStay();"):
        out.append("a new stay does not end the last one first")
    end = _flat(code_of(gsw, "internal static void EndBanStay()"))
    if "banStay=null;" not in end or "if(s!=null&&!s.Ended)s.End();" not in end:
        out.append("EndBanStay does not clear and end the stay once")
    return out


def test_stay_begins_and_ends_at_every_room_edge():
    plugin, gsw = _src("Plugin.cs"), _src("GameStateWatcher.cs")
    assert _stay_hook_problems(plugin, gsw) == []
    left = _swap(plugin, "// The ban sweep's stay ends with the room (A2).\n            try { GameStateWatcher.EndBanStay(); } catch { }\n", "\n")
    assert _stay_hook_problems(left, gsw) == ["public void OnLeftRoom() does not end the stay"]
    edge = _swap(gsw, "                try { EndBanStay(); } catch { }\n", "\n")
    assert _stay_hook_problems(plugin, edge) == ["the poll's room-exit edge does not end the stay"]


def _late_answer_problems(gsw: str) -> list:
    ask = _flat(code_of(gsw, "private static void AskForBanStay(BanRules.SweepStay stay, string id, double now)"))
    guard = "vars=banStay;if(s==null||s.Id!=stayId)return;"
    if guard not in ask or "s.Land(a)" not in ask:
        return ["the waiter does not compare the stay id before Land"]
    return [] if ask.index(guard) < ask.index("s.Land(a)") else ["Land runs before the stay id is compared"]


def test_answer_of_an_ended_stay_is_dropped_where_it_lands():
    gsw = _src("GameStateWatcher.cs")
    assert _late_answer_problems(gsw) == []
    no_guard = _swap(gsw, "if (s == null || s.Id != stayId) return;", "if (s == null) return;")
    assert _late_answer_problems(no_guard), "control: a waiter without the stay id is caught"


# ── A5: one shared request per id ───────────────────────────────────────────

def _request_sharing_problems(srcs: dict) -> list:
    out = []
    if "ApiClient.ModCheckAsk(id," not in _flat(code_of(srcs["GameStateWatcher.cs"], "private static void AskForBanStay(BanRules.SweepStay stay, string id, double now)")):
        out.append("the sweep does not ask through ModCheckAsk")
    if "ModCheckAsk(steamId,answer=>" not in _flat(code_of(srcs["ApiClient.cs"], "public static void CheckOpponentRanked(string steamId, Action<bool> callback)")):
        out.append("the opponent check does not ask through ModCheckAsk")
    if "ApiClient.ModCheckAsk(targetSteamId,answer=>" not in _flat(code_of(srcs["NativeUI.cs"], "private static void PickBanLength(string who, string targetSteamId, Action<int> onPicked)")):
        out.append("the length step does not ask through ModCheckAsk")
    for name, src in srcs.items():
        # An interpolated string holding the path is a request being built;
        # BanRules' plain route template for the lock's allow list is not.
        n = len(re.findall(r'\$"[^"\n]*/api/v1/mod/check/\{', code_of(src)))
        want = {"ApiClient.cs": 2}.get(name, 0)   # ModCheckAsk, and the lock's own-id fallback
        if n != want:
            out.append(f"{name}: /api/v1/mod/check/ built {n} times, want {want}")
    return out


def test_every_asker_shares_the_one_request():
    srcs = {p.name: p.read_text(encoding="utf-8") for p in sorted(PLUGIN.glob("*.cs"))}
    assert _request_sharing_problems(srcs) == []
    own = dict(srcs)
    own["GameStateWatcher.cs"] = srcs["GameStateWatcher.cs"].replace(
        "        public static string LocalSteamId => localSteamId;",
        "        static void P(string id) { Plugin.Instance.StartCoroutine(ApiClient.GetRequestPublic($\"{x}/api/v1/mod/check/{id}\", null)); }\n"
        "        public static string LocalSteamId => localSteamId;", 1)
    assert own["GameStateWatcher.cs"] != srcs["GameStateWatcher.cs"]
    assert _request_sharing_problems(own) == ["GameStateWatcher.cs: /api/v1/mod/check/ built 1 times, want 0"]


def _opponent_handler_sha(api: str) -> str:
    check = code_of(api, "public static void CheckOpponentRanked(string steamId, Action<bool> callback)")
    handler = _flat(_block_after(check, "ModCheckAsk(steamId, answer =>"))
    adapter = "{boolsuccess=answer.Ok;stringresponse=answer.Body;"
    assert handler.startswith(adapter), "the handler does not read the shared answer as main's (success, response)"
    return _sha("{" + handler[len(adapter):])


def test_opponent_check_handler_is_mains():
    """The opponent check (A5) keeps main's handler: a banned opponent is
    told, the room is left, and the check answers not-ranked."""
    api = _src("ApiClient.cs")
    assert _opponent_handler_sha(api) == MAIN_OPPONENT_HANDLER_SHA
    stays = _swap(api, "try { if (Photon.Pun.PhotonNetwork.InRoom) Photon.Pun.PhotonNetwork.LeaveRoom(); }",
                  "try { }")
    assert _opponent_handler_sha(stays) != MAIN_OPPONENT_HANDLER_SHA, "control: a changed handler is caught"


# ── A6: the sweep runs for spectators ───────────────────────────────────────

def _spectator_order_problems(gsw: str) -> list:
    poll = mask_code(code_of(gsw, "public static void Poll()"))
    tick = poll.find("TickBanSweep()")
    spectator = poll.find("if (RoomActors.LocalIsSpectator)")
    if tick < 0 or spectator < 0:
        return ["the tick or the spectator branch is not in Poll"]
    return [] if tick < spectator else ["the tick runs after the spectator branch returns"]


def test_sweep_runs_before_the_spectator_return():
    gsw = _src("GameStateWatcher.cs")
    assert _spectator_order_problems(gsw) == []
    line = '            try { TickBanSweep(); } catch (Exception e) { SafeAchLog("TickBanSweep threw: " + e.Message); }\n'
    moved = _swap(gsw, line, "")
    moved = _swap(moved, "            if (RoomActors.LocalIsSpectator)\n            {\n                if (!spectatorQuiesced)",
                  "            if (RoomActors.LocalIsSpectator)\n            {\n" + line + "                if (!spectatorQuiesced)")
    assert _spectator_order_problems(moved) == ["the tick runs after the spectator branch returns"]


# ── A4: the free moment's inputs and the leave ──────────────────────────────

SWEEP_SIGS = ("internal static void BeginBanStay()", "internal static void EndBanStay()",
              "private static void TickBanSweep()",
              "private static void AskForBanStay(BanRules.SweepStay stay, string id, double now)",
              "private static bool BanGameRunning()", "private static bool BanGameSceneLoaded()",
              "private static bool BanOwnPickOn()", "private static bool LeaveRoomForBan(bool spectator)")


def _free_input_problems(gsw: str) -> list:
    out = []
    tick = _flat(code_of(gsw, "private static void TickBanSweep()"))
    call = ("BanRules.FreeNow(spectator,BanFfaRoom(),IsTournamentMatch,BanGameRunning(),"
            "BanGameSceneLoaded(),BanOwnPickOn(),stay,now)")
    if call not in tick:
        out.append("the tick's FreeNow call does not pass the client's own state")
    if "boolspectator=RoomActors.LocalIsSpectator;" not in tick:
        out.append("the spectator input is not the client's own seat")
    pick = _flat(code_of(gsw, "private static bool BanOwnPickOn()"))
    for need in ("if(cc==null||!cc.IsPicking||cc.pickrID<0)returnfalse;",
                 "p.data.view.IsMine)returncc.pickrID==p.PlayerID;"):
        if need not in pick:
            out.append("BanOwnPickOn lacks " + need)
    running = _flat(code_of(gsw, "private static bool BanGameRunning()"))
    if "if(isTracking&&!gameOverReported)returntrue;" not in running or "gm.battleOngoing" not in running:
        out.append("BanGameRunning does not read the tracked game and the battle flag")
    for sig in SWEEP_SIGS:
        if re.search(r"\.Name\b|RoomName|CurrentRoomName", mask_code(code_of(gsw, sig))):
            out.append(sig + " reads a room name")
    ffa = _flat(code_of(gsw, "private static bool BanFfaRoom()"))
    if ffa.count(".Name") != 1 or 'return(PhotonNetwork.CurrentRoom?.Name??"").StartsWith("ffa_",StringComparison.Ordinal);' not in ffa:
        out.append("BanFfaRoom's room-name test is not the one ffa_ mirror")
    return out


def test_free_moment_reads_the_clients_own_state():
    gsw = _src("GameStateWatcher.cs")
    assert _free_input_problems(gsw) == []
    named = _swap(gsw, "            stay.ObserveGameOver(gameOverReported, now);",
                  "            stay.ObserveGameOver(gameOverReported || (PhotonNetwork.CurrentRoom?.Name ?? \"\").Length > 0, now);")
    assert _free_input_problems(named) == ["private static void TickBanSweep() reads a room name"]
    anyone = _swap(gsw, "return cc.pickrID == p.PlayerID;", "return true;")
    assert _free_input_problems(anyone), "control: a pick that is not the own one is caught"


def _leave_problems(gsw: str) -> list:
    out = []
    leave = mask_code(code_of(gsw, "private static bool LeaveRoomForBan(bool spectator)"))
    flat = _flat(leave)
    if "if(spectator)SpectatorSync.LeaveToMenu(" not in flat:
        out.append("a spectator does not leave through SpectatorSync.LeaveToMenu")
    if "elseif(PhotonNetwork.InRoom)PhotonNetwork.LeaveRoom();" not in flat:
        out.append("a fighter does not leave the Photon room")
    if "ApiClient." in flat:
        out.append("the leave calls ApiClient")
    tick = _flat(code_of(gsw, "private static void TickBanSweep()"))
    if "if(plan.LeaveFor!=null){if(LeaveRoomForBan(spectator))stay.MarkLeft();return;}" not in tick:
        out.append("the leave is not taken only on the plan's LeaveFor")
    if _flat(mask_code(gsw)).count("LeaveRoomForBan(") != 2:
        out.append("LeaveRoomForBan has a caller besides the tick")
    return out


def test_the_leave_is_the_exit_the_client_already_makes():
    gsw = _src("GameStateWatcher.cs")
    assert _leave_problems(gsw) == []
    extra = _swap(gsw, "                if (spectator) SpectatorSync.LeaveToMenu(\"banned player in the room\");",
                  "                ApiClient.OnRoomExitPolled();\n"
                  "                if (spectator) SpectatorSync.LeaveToMenu(\"banned player in the room\");")
    assert _leave_problems(extra) == ["the leave calls ApiClient"]


# ── B4, C1, C2, D1: the ban page and the admin length step ──────────────────

def test_ban_page_reads_the_whole_answer():
    ui = mask_code(_src("BanUI.cs"))
    assert ui.count("BanRules.ShowEnd(BanState.Answered, BanState.End)") == 2
    assert not re.search(r"\bEndKnown\b", ui)
    planted = mask_code(_src("BanUI.cs") + "\nclass P { bool EndKnown; }\n")
    assert re.search(r"\bEndKnown\b", planted), "control: a planted EndKnown is found"


def _length_step_problems(ui: str) -> list:
    out = []
    step = _flat(code_of(ui, "private static void PickBanLength(string who, string targetSteamId, Action<int> onPicked)"))
    order = ["ApiClient.ModCheckAsk(targetSteamId,answer=>", "varoffer=BanRules.LengthOfferFor(answer);",
             "CompetitiveUI.OpenArtistPicker(", "offer.Labels,offer.Ids,"]
    at = [step.find(x) for x in order]
    if min(at) < 0 or at != sorted(at):
        out.append("the length step does not ask, then offer LengthOfferFor's choices")
    for sig in ("private static void StartAdminBanFlow()", "private static void StartBanLengthChange(ApiClient.BannedUserEntry e)"):
        if "PickBanLength(" not in _flat(code_of(ui, sig)):
            out.append(sig + " skips the length step")
    masked = mask_code(ui)
    if re.search(r"BanRules\.Length(Labels|Ids)\b", masked):
        out.append("a picker reads the full length list instead of the offer")
    return out


def test_length_step_asks_before_it_offers():
    ui = _src("NativeUI.cs")
    assert _length_step_problems(ui) == []
    full = _swap(ui, "offer.Labels, offer.Ids,", "BanRules.LengthLabels, BanRules.LengthIds,")
    assert _length_step_problems(full), "control: a picker offering every length is caught"


def _recorded_line_problems(ui: str) -> list:
    out = []
    ban = _flat(code_of(ui, "private static void ConfirmAdminBan(string sid, string targetSteamId, string reason, int minutes)"))
    if "if(ok){CompetitiveUI.ShowNotification(BanRules.RecordedLengthLine(resp,false)," not in ban:
        out.append("a new ban's notice is not the server's recorded length")
    change = _flat(code_of(ui, "private static void StartBanLengthChange(ApiClient.BannedUserEntry e)"))
    if "if(ok){CompetitiveUI.ShowNotification(BanRules.RecordedLengthLine(resp,true)," not in change:
        out.append("a length change's notice is not the server's recorded length")
    if "ban_expiry_build" in code_of(ui):
        out.append("the admin screens read the health route's ban_expiry_build")
    return out


def test_success_notices_show_what_the_server_recorded():
    ui = _src("NativeUI.cs")
    assert _recorded_line_problems(ui) == []
    asked = _swap(ui, "CompetitiveUI.ShowNotification(BanRules.RecordedLengthLine(resp, true), new Color(0.4f, 1f, 0.5f), 8f);",
                  "CompetitiveUI.ShowNotification(\"Ban length changed: \" + BanRules.LengthText(minutes), new Color(0.4f, 1f, 0.5f), 8f);")
    assert _recorded_line_problems(asked) == ["a length change's notice is not the server's recorded length"]


def _draft_problems(ui: str) -> list:
    flat = _flat(code_of(ui))
    gate = "if(BanRules.DraftStillSent(subject,body,_subject,_body)){_subject=\"\";_body=\"\";_idem=null;}"
    if flat.count(gate) != 1:
        return ["the sent draft is not cleared under DraftStillSent"]
    # The one other empty-draft write is OnUnlocked's reset, when the lock
    # ends and the page goes.
    n = flat.count("_subject=\"\";")
    return [] if n == 2 else [f"the subject is cleared in {n} places, want 2"]


# ── the texts: literal translate calls, extracted, in the four catalogues ───

SWEEP_NOTICES = (
    "A banned player is in this room. You will leave when this game is over.",
    "A banned player is in this room. Leaving it can count against you here, so the mod will not leave it for you.",
    "A player in this room is banned from the mod - leaving.",
)
LENGTH_LINES = (
    'I18n.Tr("This server does not record ban lengths yet - only Permanent is offered.")',
    'I18n.Tr("Ban lengths could not be checked - only Permanent is offered.")',
    'I18n.TrF("Ban length recorded by the server: {0}", length)',
    'I18n.TrF("Ban recorded by the server: {0}", length)',
)


def _text_problems(gsw: str, rules: str, keys: str, cats: str) -> list:
    out = []
    texts = list(SWEEP_NOTICES)
    for t in SWEEP_NOTICES:
        if gsw.count('CompetitiveUI.ShowNotification("' + t + '"') != 1:
            out.append("not one literal notice: " + t)
    for call in LENGTH_LINES:
        if rules.count(call) != 1:
            out.append("not one literal translate call: " + call)
        texts.append(call.split('"')[1])
    for t in texts:
        if keys.count('"' + t + '"') != 1:
            out.append("not one source key: " + t)
        n = cats.count('["' + t + '"] = "')
        if n != 4:
            out.append(f"{n} catalogue rows, want 4: {t}")
    return out


def test_sweep_and_length_texts_are_translated():
    gsw, rules = code_of(_src("GameStateWatcher.cs")), code_of(_src("BanRules.cs"))
    keys, cats = _src("I18nSourceKeys.g.cs"), _src("I18nCatalogues.cs")
    assert _text_problems(gsw, rules, keys, cats) == []
    row = '["Ban recorded by the server: {0}"] = "'
    first = cats.index(row)
    dropped = cats[:first] + cats[first:].replace(row, '["Ban recorded by the server: {1}"] = "', 1)
    assert _text_problems(gsw, rules, keys, dropped) == ["3 catalogue rows, want 4: Ban recorded by the server: {0}"]


def test_appeal_draft_is_cleared_only_while_it_holds_what_was_sent():
    ui = _src("BanUI.cs")
    assert _draft_problems(ui) == []
    always = _swap(ui, "if (BanRules.DraftStillSent(subject, body, _subject, _body)) { _subject = \"\"; _body = \"\"; _idem = null; }",
                   "_subject = \"\"; _body = \"\"; _idem = null;")
    assert _draft_problems(always) == ["the sent draft is not cleared under DraftStillSent"]

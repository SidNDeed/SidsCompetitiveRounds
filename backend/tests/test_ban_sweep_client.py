"""The ban lane's client call sites around BanRules (the room sweep, the
opponent check, the admin length step, the ban page).

BanRules' rules run in tools/client-rules-harness (suite `ban`). This file
reads the plugin source where those rules meet ROUNDS, Photon and the
screens, which the harness cannot compile:

  - no room flag and no held-back report: the fold's room-flag names are gone
    from the plugin, and the outbox's send-and-retire coroutine is main
    36e027bd's once comments and spacing are set aside;
  - a sweep stay begins at every room join and ends at every leave, every
    disconnect and every exit the poll finds, each call under exactly the
    `if` chain it has; the tick keeps the stay on every poll, above its rate
    limit and before the poll's room state asks; an answer for a stay that
    has ended is dropped where it lands;
  - the free moment's inputs are the client's own state and the room's
    cr_ff marker and cr_tgid; the room's name is read only as the key of
    this client's own team-hold pin, toward Unknown and toward FFA
    (tools/ban_sweep/FREE-NOW.md); the leave is the exit the client already
    makes;
  - the sweep, the opponent check and the admin length step ask through the
    one shared /mod/check request; the opponent check's handler is main's,
    with its leave and its notice bound to the stay that asked;
  - the sweep runs before the poll's spectator branch returns;
  - the ban page reads a whole answer, the length step offers only what
    LengthOfferFor made of its own check, the success notices show what the
    server recorded, and the appeal draft is cleared only while it holds
    what was sent.

Every check has a control here: the same check run on a copy with the fix
taken out, or with the call it guards planted under `if (false)`, commented
out, or under a negated guard, which must fail. A pattern that finds
nothing fails.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from _cs_structure import CsParseError, code_of, guard_chain, mask_code

PLUGIN = Path(__file__).resolve().parents[2] / "plugin"

# main 36e027bd, measured with _flat(code_of(...)) on that commit's
# ApiClient.cs: the outbox coroutine, and the opponent check's answer handler
# (the body of its `(success, response) =>` lambda).
MAIN_OUTBOX_SHA = "54c2af65057cf6bde6cfcc64c327e98fc41d4dd60e8901444a9d2c35a440516b"
# The raw handler of main measured 2a2e84451d9adcf2d040bc3327f408f85d628b4ac3ffd3815309bbc0ffc264ea;
# with each log call read as one mark (_LOG_MARKS, F3 of CLIENT-FOLD-4-FIX1) the same handler
# measures the sha below, on the tree before F3 and on the tree after it alike.
MAIN_OPPONENT_HANDLER_SHA = "291b14005acbde9cecc4b3285f518adbc9ded26b0ecf1d7e0eb32492ec10f6d3"

# Names the fold's room flag and report hold used (fold tip 3279544c).
FOLD_NAMES = ("FlagRoom", "RoomFlagged", "BanFlaggedRoom", "LeavingForBan", "BanRefusesDcReport",
              "SweepCache", "BanKnownBanned", "NoteBanAnswer", "ModCheckBanned",
              "SweepRetrySeconds", "RouteRetrySeconds", "EndKnown")

TICK = "private static void TickBanSweep()"
POLL = "public static void Poll()"
ASK = "private static void AskForBanStay(BanRules.SweepStay stay, string id, double now)"
OPPONENT = "public static void CheckOpponentRanked(string steamId, Action<bool> callback)"
PICK = "private static void PickBanLength(string who, string targetSteamId, Action<int> onPicked)"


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


def _call_problems(what: str, src: str, sig: str, needles, want: list) -> list:
    """Each needle (a statement, or the call in it) stands once in the code
    of `sig`, and exactly the `if` conditions in `want` dominate it
    (guard_chain: enclosing blocks, and an `if` right before the needle). A
    call under `if (false)`, under a negated guard, or commented out fails."""
    out = []
    for needle in needles:
        try:
            chain = guard_chain(src, sig, needle)
        except CsParseError:
            out.append(f"{what}: {needle} does not stand once in the code")
            continue
        if chain != want:
            out.append(f"{what}: {needle} runs under {chain}, want {want}")
    return out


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
    # D7's plant: a call of the pass under `if (false)`.
    planted = _swap(api, "if (candidate.nextAt <= now) due.Add(candidate);",
                    "if (candidate.nextAt <= now) if (false) due.Add(candidate);")
    assert _outbox_sha(planted) != MAIN_OUTBOX_SHA, "control: a call under if (false) is caught"


# ── A2: one stay per room join ──────────────────────────────────────────────

# Where a stay begins and ends: the statement and the call in it, each under
# exactly the `if` chain it has (D1).
STAY_EDGES = (
    ("the join", "Plugin.cs", "public void OnJoinedRoom()",
     ("try { GameStateWatcher.BeginBanStay(true); } catch { }", "GameStateWatcher.BeginBanStay(true);"), []),
    ("the left room", "Plugin.cs", "public void OnLeftRoom()",
     ("try { GameStateWatcher.EndBanStay(); } catch { }", "GameStateWatcher.EndBanStay();"), []),
    ("the disconnect", "Plugin.cs", "public void OnDisconnected(Photon.Realtime.DisconnectCause cause)",
     ("try { GameStateWatcher.EndBanStay(); } catch { }", "GameStateWatcher.EndBanStay();"), []),
    ("the poll's exit edge", "GameStateWatcher.cs", "private static void PollRoomState()",
     ("try { EndBanStay(); } catch { }", "EndBanStay();"), ["!inRoom && wasInRoom"]),
)


def _stay_hook_problems(plugin: str, gsw: str) -> list:
    srcs = {"Plugin.cs": plugin, "GameStateWatcher.cs": gsw}
    out = []
    for what, name, sig, needles, want in STAY_EDGES:
        out += _call_problems(what, srcs[name], sig, needles, want)
    begin = _flat(code_of(gsw, "internal static void BeginBanStay(bool byJoin)"))
    if not begin.startswith("{EndBanStay();"):
        out.append("a new stay does not end the last one first")
    end = _flat(code_of(gsw, "internal static void EndBanStay()"))
    if "banStay=null;" not in end or "if(s!=null&&!s.Ended)s.End();" not in end:
        out.append("EndBanStay does not clear and end the stay once")
    return out


def test_stay_begins_and_ends_at_every_room_edge():
    plugin, gsw = _src("Plugin.cs"), _src("GameStateWatcher.cs")
    assert _stay_hook_problems(plugin, gsw) == []
    # D1: each edge's call under `if (false)`.
    joined = _swap(plugin, "            try { GameStateWatcher.BeginBanStay(true); } catch { }",
                   "            if (false) try { GameStateWatcher.BeginBanStay(true); } catch { }")
    assert _stay_hook_problems(joined, gsw) == [
        "the join: try { GameStateWatcher.BeginBanStay(true); } catch { } runs under ['false'], want []"]
    inside = _swap(plugin, "try { GameStateWatcher.BeginBanStay(true); } catch { }",
                   "try { if (false) GameStateWatcher.BeginBanStay(true); } catch { }")
    assert _stay_hook_problems(inside, gsw) == [
        "the join: try { GameStateWatcher.BeginBanStay(true); } catch { } does not stand once in the code",
        "the join: GameStateWatcher.BeginBanStay(true); runs under ['false'], want []"]
    left = _swap(plugin, "// The ban sweep's stay ends with the room (A2).\n            try { GameStateWatcher.EndBanStay(); } catch { }",
                 "// The ban sweep's stay ends with the room (A2).\n            if (false) try { GameStateWatcher.EndBanStay(); } catch { }")
    assert _stay_hook_problems(left, gsw) == [
        "the left room: try { GameStateWatcher.EndBanStay(); } catch { } runs under ['false'], want []"]
    gone = _swap(plugin, "// The ban sweep's stay ends with the connection (A2).\n            try { GameStateWatcher.EndBanStay(); } catch { }",
                 "// The ban sweep's stay ends with the connection (A2).\n            if (false) try { GameStateWatcher.EndBanStay(); } catch { }")
    assert _stay_hook_problems(gone, gsw) == [
        "the disconnect: try { GameStateWatcher.EndBanStay(); } catch { } runs under ['false'], want []"]
    edge = _swap(gsw, "                try { EndBanStay(); } catch { }\n", "                if (false) try { EndBanStay(); } catch { }\n")
    assert _stay_hook_problems(plugin, edge) == [
        "the poll's exit edge: try { EndBanStay(); } catch { } runs under ['!inRoom && wasInRoom', 'false'], "
        "want ['!inRoom && wasInRoom']"]
    # The exit edge's guard negated, and the disconnect's call commented out.
    negated = _swap(gsw, "            if (!inRoom && wasInRoom)\n", "            if (!(!inRoom && wasInRoom))\n")
    assert _stay_hook_problems(plugin, negated) == [
        "the poll's exit edge: try { EndBanStay(); } catch { } runs under ['!(!inRoom && wasInRoom)'], want ['!inRoom && wasInRoom']",
        "the poll's exit edge: EndBanStay(); runs under ['!(!inRoom && wasInRoom)'], want ['!inRoom && wasInRoom']"]
    dropped = _swap(plugin, "// The ban sweep's stay ends with the connection (A2).\n            try { GameStateWatcher.EndBanStay(); } catch { }",
                    "// The ban sweep's stay ends with the connection (A2).\n            // try { GameStateWatcher.EndBanStay(); } catch { }")
    assert _stay_hook_problems(dropped, gsw) == [
        "the disconnect: try { GameStateWatcher.EndBanStay(); } catch { } does not stand once in the code",
        "the disconnect: GameStateWatcher.EndBanStay(); does not stand once in the code"]


# The tick's keeping of the stay (A4's begin step): one reading of the room,
# then end or begin, above the rate limit; Poll runs the tick before
# PollRoomState, whose opponent check reads the stay at its ask.
KEEPING = ("            var keep = BanRules.KeepStay(inRoom, room != null, banStay != null, banStay != null && banStay.Ended,\n"
           "                                         ReferenceEquals(banStayRoom, room));\n"
           "            if (keep == BanRules.StayKeep.End) { EndBanStay(); return; }\n"
           "            if (keep == BanRules.StayKeep.Begin) BeginBanStay(false);\n")
LIMIT = "            if (nowF - lastBanSweepAt < every) return;\n            lastBanSweepAt = nowF;\n"
KEEPING_STEPS = ("inRoom=PhotonNetwork.InRoom&&!PhotonNetwork.OfflineMode;room=PhotonNetwork.CurrentRoom;",
                 "varkeep=BanRules.KeepStay(inRoom,room!=null,banStay!=null,banStay!=null&&banStay.Ended,"
                 "ReferenceEquals(banStayRoom,room));",
                 "if(keep==BanRules.StayKeep.End){EndBanStay();return;}",
                 "if(keep==BanRules.StayKeep.Begin)BeginBanStay(false);",
                 "if(nowF-lastBanSweepAt<every)return;")


def _tick_keeping_problems(gsw: str) -> list:
    out = []
    tick = _flat(code_of(gsw, TICK))
    at = [tick.find(s) if tick.count(s) == 1 else -1 for s in KEEPING_STEPS]
    if min(at) < 0 or at != sorted(at):
        out.append("the stay's keeping is not one reading of the room above the tick's rate limit")
    out += _call_problems("the tick's end", gsw, TICK, ("EndBanStay();",), ["keep == BanRules.StayKeep.End"])
    out += _call_problems("the tick's begin", gsw, TICK, ("BeginBanStay(false);",), ["keep == BanRules.StayKeep.Begin"])
    poll = mask_code(code_of(gsw, POLL))
    if poll.count("TickBanSweep();") != 1 or poll.count("PollRoomState();") != 1 \
            or poll.find("TickBanSweep();") > poll.find("PollRoomState();"):
        out.append("Poll does not run the tick before PollRoomState")
    return out


def test_the_tick_keeps_the_stay_on_every_poll_before_the_rooms_asks():
    gsw = _src("GameStateWatcher.cs")
    assert _tick_keeping_problems(gsw) == []
    # The mutant of the move: the keeping back under the rate limit.
    under = _swap(_swap(gsw, KEEPING, ""), LIMIT, LIMIT + KEEPING)
    assert _tick_keeping_problems(under) == ["the stay's keeping is not one reading of the room above the tick's rate limit"]
    # The tick after PollRoomState in Poll.
    line = '            try { TickBanSweep(); } catch (Exception e) { SafeAchLog("TickBanSweep threw: " + e.Message); }\n'
    room = '            try { PollRoomState(); } catch (Exception e) { SafeAchLog("PollRoomState threw: " + e.Message); }\n'
    late = _swap(_swap(gsw, line, ""), room, room + line)
    assert _tick_keeping_problems(late) == ["Poll does not run the tick before PollRoomState"]
    # The begin under `if (false)`.
    never = _swap(gsw, "if (keep == BanRules.StayKeep.Begin) BeginBanStay(false);",
                  "if (keep == BanRules.StayKeep.Begin) if (false) BeginBanStay(false);")
    assert _tick_keeping_problems(never) == [
        "the stay's keeping is not one reading of the room above the tick's rate limit",
        "the tick's begin: BeginBanStay(false); runs under ['false'], want ['keep == BanRules.StayKeep.Begin']"]


def _late_answer_problems(gsw: str) -> list:
    ask = _flat(code_of(gsw, ASK))
    guard = "vars=banStay;if(s==null||s.Id!=stayId)return;"
    if ask.count(guard) != 1 or "s.Land(a)" not in ask:
        return ["the waiter does not compare the stay id before Land"]
    if ask.index(guard) > ask.index("s.Land(a)"):
        return ["Land runs before the stay id is compared"]
    return _call_problems("the waiter", gsw, ASK, ("if (s.Land(a))",), [])


def test_answer_of_an_ended_stay_is_dropped_where_it_lands():
    gsw = _src("GameStateWatcher.cs")
    assert _late_answer_problems(gsw) == []
    no_guard = _swap(gsw, "if (s == null || s.Id != stayId) return;", "if (s == null) return;")
    assert _late_answer_problems(no_guard), "control: a waiter without the stay id is caught"
    # D7's plant: the guard's condition negated.
    negated = _swap(gsw, "if (s == null || s.Id != stayId) return;", "if (!(s == null || s.Id != stayId)) return;")
    assert _late_answer_problems(negated) == ["the waiter does not compare the stay id before Land"]
    planted = _swap(gsw, "if (s.Land(a)) lastBanSweepAt = -999f;", "if (false) if (s.Land(a)) lastBanSweepAt = -999f;")
    assert _late_answer_problems(planted) == ["the waiter: if (s.Land(a)) runs under ['false'], want []"]


# ── A5: one shared request per id ───────────────────────────────────────────

def _request_sharing_problems(srcs: dict) -> list:
    out = []
    if "ApiClient.ModCheckAsk(id," not in _flat(code_of(srcs["GameStateWatcher.cs"], ASK)):
        out.append("the sweep does not ask through ModCheckAsk")
    if "ModCheckAsk(steamId,answer=>" not in _flat(code_of(srcs["ApiClient.cs"], OPPONENT)):
        out.append("the opponent check does not ask through ModCheckAsk")
    if "ApiClient.ModCheckAsk(targetSteamId,answer=>" not in _flat(code_of(srcs["NativeUI.cs"], PICK)):
        out.append("the length step does not ask through ModCheckAsk")
    out += _call_problems("the sweep's ask", srcs["GameStateWatcher.cs"], ASK, ("ApiClient.ModCheckAsk(id,",), [])
    out += _call_problems("the opponent check's ask", srcs["ApiClient.cs"], OPPONENT, ("ModCheckAsk(steamId,",), [])
    out += _call_problems("the length step's ask", srcs["NativeUI.cs"], PICK, ("ApiClient.ModCheckAsk(targetSteamId,",), [])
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
    # D7's plant: the sweep's ask under `if (false)`.
    never = dict(srcs)
    never["GameStateWatcher.cs"] = _swap(srcs["GameStateWatcher.cs"], "            ApiClient.ModCheckAsk(id, a =>",
                                         "            if (false) ApiClient.ModCheckAsk(id, a =>")
    assert _request_sharing_problems(never) == ["the sweep's ask: ApiClient.ModCheckAsk(id, runs under ['false'], want []"]


GET_REQUEST = "private static IEnumerator GetRequest(string url, Action<bool, string> callback,"
MOD_CHECK_ASK = "internal static void ModCheckAsk(string steamId, Action<BanRules.ModCheckAnswer> callback)"


def _request_life_problems(api: str, rules: str) -> list:
    """A2: the book's longest life of a request (BanRules.
    ModCheckLongestLifeSeconds, held against the slot's expiry in the
    harness) counts each send at ModCheckSendTimeoutSeconds: that is the
    timeout of the request ModCheckAsk sends."""
    out = []
    m = re.search(r"internal const double ModCheckSendTimeoutSeconds = (\d+)\.0;", code_of(rules))
    sets = re.findall(r"\brequest\.timeout\s*=\s*([^;]+);", mask_code(code_of(api, GET_REQUEST)))
    if m is None or sets != [m.group(1)]:
        out.append(f"GetRequest's timeout {sets} is not ModCheckSendTimeoutSeconds")
    if _flat(code_of(api, MOD_CHECK_ASK)).count("host.StartCoroutine(GetRequest($\"{baseUrl}/api/v1/mod/check/{steamId}\",") != 1:
        out.append("ModCheckAsk does not send through GetRequest")
    return out


def test_the_longest_life_counts_the_requests_own_timeout():
    api, rules = _src("ApiClient.cs"), _src("BanRules.cs")
    assert _request_life_problems(api, rules) == []
    longer = _swap(api, "                    request.timeout = 20;\n", "                    request.timeout = 30;\n")
    assert _request_life_problems(longer, rules) == ["GetRequest's timeout ['30'] is not ModCheckSendTimeoutSeconds"]


# The opponent check's banned branch at 36e027bd, with its leave, its notice
# and its log line now under the stay gate (A4): the gate opens as the
# branch's first statement and closes, with its else line, right before the
# branch's own `callback(false); return;`.
OPPONENT_GATE = ("BanRules.OpponentCheckActs(askStay, askBegan, GameStateWatcher.BanStaySeqNow, answer, "
                 "GameStateWatcher.BanIdInRoomNow(steamId), Time.realtimeSinceStartup)")
OPPONENT_GATE_OPEN = ("if(data.banned){if(BanRules.OpponentCheckActs(askStay,askBegan,GameStateWatcher.BanStaySeqNow,answer,"
                      "GameStateWatcher.BanIdInRoomNow(steamId),Time.realtimeSinceStartup)){")
OPPONENT_GATE_CLOSE = ('}elsePlugin.Log.LogInfo("[BAN]theopponentismod-banned;'
                       'notafreshanswerofthestaythatasked,ortheopponenthasleft-noleave");'
                       'callback(false);return;}')
# F3 (CLIENT-FOLD-4-FIX1): the log lines carry no account id and no answer body, so the
# handler is compared to main's with each log call read as one mark (LOG;): every other
# statement is main's. _LOG_MARKS off measures the raw handler.
_LOG_CALL = re.compile(r'Plugin\.Log\.Log\w+\((?:\$?"(?:[^"\\]|\\.)*"|[^;"])*\);')
_LOG_MARKS = True


def _opponent_handler_sha(api: str) -> str:
    check = code_of(api, OPPONENT)
    handler = _flat(_block_after(check, "ModCheckAsk(steamId, answer =>"))
    adapter = "{boolsuccess=answer.Ok;stringresponse=answer.Body;"
    assert handler.startswith(adapter), "the handler does not read the shared answer as main's (success, response)"
    body = handler[len(adapter):]
    assert body.count(OPPONENT_GATE_OPEN) == 1 and body.count(OPPONENT_GATE_CLOSE) == 1, \
        "the stay gate does not hold exactly the banned branch's leave, notice and log line"
    main = body.replace(OPPONENT_GATE_OPEN, "if(data.banned){", 1).replace(OPPONENT_GATE_CLOSE, "callback(false);return;}", 1)
    if _LOG_MARKS:
        main = _LOG_CALL.sub("LOG;", main)
    return _sha("{" + main)


def test_opponent_check_handler_is_mains():
    """The opponent check keeps main's handler: a banned opponent is told,
    the room is left, and the check answers not-ranked; the stay gate (A4)
    is the one change, and what the caller is handed is main's either way."""
    api = _src("ApiClient.cs")
    assert _opponent_handler_sha(api) == MAIN_OPPONENT_HANDLER_SHA
    # D7's plant: the leave commented out.
    stays = _swap(api, "try { if (Photon.Pun.PhotonNetwork.InRoom) Photon.Pun.PhotonNetwork.LeaveRoom(); }",
                  "try { /* if (Photon.Pun.PhotonNetwork.InRoom) Photon.Pun.PhotonNetwork.LeaveRoom(); */ }")
    assert _opponent_handler_sha(stays) != MAIN_OPPONENT_HANDLER_SHA, "control: a changed handler is caught"
    # What the caller is handed changed: the banned branch's callback
    # dropped after the gate's else line.
    wide = _swap(api, 'or the opponent has left - no leave");\n                                callback(false);\n',
                 'or the opponent has left - no leave");\n')
    try:
        _opponent_handler_sha(wide)
    except AssertionError:
        pass
    else:
        raise AssertionError("control: a gate that changes what the caller is handed is caught")


STAY_BEGAN_AT = "{get{vars=banStay;returns!=null&&!s.Ended?s.BeganAt:double.PositiveInfinity;}}"
OPPONENT_IN_ROOM = ("{try{varothers=PhotonNetwork.PlayerListOthers;if(others==null||!BanRules.IsSteamId(steamId))returnfalse;"
                    "foreach(varactorinothers)if(string.Equals(RoomActors.SteamIdOf(actor),steamId,StringComparison.Ordinal))"
                    "returntrue;}catch{}returnfalse;}")


def _opponent_input_problems(gsw: str) -> list:
    """The two readings the opponent check takes from GameStateWatcher: the
    begin of the stay on now, and whether the opponent is among the room's
    others, read as the tick reads them."""
    out = []
    if _flat(code_of(gsw, "internal static double BanStayBeganAtNow")) != STAY_BEGAN_AT:
        out.append("BanStayBeganAtNow is not the begin of the stay on now")
    if _flat(code_of(gsw, "internal static bool BanIdInRoomNow(string steamId)")) != OPPONENT_IN_ROOM:
        out.append("BanIdInRoomNow does not read the room's others as the tick does")
    return out


def _opponent_gate_problems(api: str) -> list:
    out = []
    if _flat(code_of(api, OPPONENT)).count("longaskStay=GameStateWatcher.BanStaySeqNow;"
                                           "doubleaskBegan=GameStateWatcher.BanStayBeganAtNow;"
                                           "ModCheckAsk(steamId,answer=>") != 1:
        out.append("the stay on at the ask is not read right before the ask")
    out += _call_problems("the opponent check's leave", api, OPPONENT, ("Photon.Pun.PhotonNetwork.LeaveRoom();",),
                          ["success", "data.banned", OPPONENT_GATE, "Photon.Pun.PhotonNetwork.InRoom"])
    out += _call_problems("the opponent check's notice", api, OPPONENT, ("CompetitiveUI.ShowNotification(",),
                          ["success", "data.banned", OPPONENT_GATE])
    return out


def test_the_opponent_checks_leave_belongs_to_the_stay_that_asked():
    """A4 and A3: the closure decides by BanRules.OpponentCheckActs, with the
    stay's sequence number and its begin read at the ask, and at the landing
    the sequence number, the answer, the opponent's presence and the clock,
    before it leaves or shows its notice."""
    api = _src("ApiClient.cs")
    assert _opponent_gate_problems(api) == []
    gsw = _src("GameStateWatcher.cs")
    assert _opponent_input_problems(gsw) == []
    # The two readings switched off: the begin read as 0, the presence true.
    zero = _swap(gsw, "? s.BeganAt : double.PositiveInfinity;", "? 0 : double.PositiveInfinity;")
    assert _opponent_input_problems(zero) == ["BanStayBeganAtNow is not the begin of the stay on now"]
    always = _swap(gsw, "if (string.Equals(RoomActors.SteamIdOf(actor), steamId, StringComparison.Ordinal)) return true;",
                   "return true;")
    assert _opponent_input_problems(always) == ["BanIdInRoomNow does not read the room's others as the tick does"]
    for planted in (_swap(api, "if (" + OPPONENT_GATE + ")", "if (true)"),
                    _swap(api, "if (" + OPPONENT_GATE + ")", "if (!" + OPPONENT_GATE + ")"),
                    _swap(api, "if (" + OPPONENT_GATE + ")", "if (false || " + OPPONENT_GATE + ")")):
        assert [p.split(":")[0] for p in _opponent_gate_problems(planted)] == [
            "the opponent check's leave", "the opponent check's notice"]
    landing = _swap(api, "            long askStay = GameStateWatcher.BanStaySeqNow;\n", "")
    assert _opponent_gate_problems(landing) == ["the stay on at the ask is not read right before the ask"]
    began = _swap(api, "            double askBegan = GameStateWatcher.BanStayBeganAtNow;\n", "")
    assert _opponent_gate_problems(began) == ["the stay on at the ask is not read right before the ask"]
    # The opponent's presence not read at the landing.
    present = _swap(api, "GameStateWatcher.BanIdInRoomNow(steamId), Time.realtimeSinceStartup))",
                    "true, Time.realtimeSinceStartup))")
    assert [p.split(":")[0] for p in _opponent_gate_problems(present)] == [
        "the opponent check's leave", "the opponent check's notice"]
    out = _swap(api, "                                    try { if (Photon.Pun.PhotonNetwork.InRoom) Photon.Pun.PhotonNetwork.LeaveRoom(); }\n",
                "")
    out = _swap(out, "                                callback(false);\n                                return;\n                            }\n"
                     "                            bool isRanked",
                "                                try { if (Photon.Pun.PhotonNetwork.InRoom) Photon.Pun.PhotonNetwork.LeaveRoom(); }\n"
                "                                callback(false);\n                                return;\n                            }\n"
                "                            bool isRanked")
    assert _opponent_gate_problems(out) == [
        "the opponent check's leave: Photon.Pun.PhotonNetwork.LeaveRoom(); runs under "
        "['success', 'data.banned', 'Photon.Pun.PhotonNetwork.InRoom'], "
        "want ['success', 'data.banned', '" + OPPONENT_GATE + "', 'Photon.Pun.PhotonNetwork.InRoom']"]


# ── A6: the sweep runs for spectators ───────────────────────────────────────

def _spectator_order_problems(gsw: str) -> list:
    poll = mask_code(code_of(gsw, POLL))
    tick = poll.find("TickBanSweep()")
    spectator = poll.find("if (RoomActors.LocalIsSpectator)")
    if tick < 0 or spectator < 0:
        return ["the tick or the spectator branch is not in Poll"]
    if tick > spectator:
        return ["the tick runs after the spectator branch returns"]
    return _call_problems("the poll's tick", gsw, POLL, ("try { TickBanSweep(); }", "TickBanSweep();"), [])


def test_sweep_runs_before_the_spectator_return():
    gsw = _src("GameStateWatcher.cs")
    assert _spectator_order_problems(gsw) == []
    line = '            try { TickBanSweep(); } catch (Exception e) { SafeAchLog("TickBanSweep threw: " + e.Message); }\n'
    moved = _swap(gsw, line, "")
    moved = _swap(moved, "            if (RoomActors.LocalIsSpectator)\n            {\n                if (!spectatorQuiesced)",
                  "            if (RoomActors.LocalIsSpectator)\n            {\n" + line + "                if (!spectatorQuiesced)")
    assert _spectator_order_problems(moved) == ["the tick runs after the spectator branch returns"]
    # D7's plant: the tick under `if (false)`.
    never = _swap(gsw, "            try { TickBanSweep(); }", "            if (false) try { TickBanSweep(); }")
    assert _spectator_order_problems(never) == ["the poll's tick: try { TickBanSweep(); } runs under ['false'], want []"]


# ── B: the free moment's inputs and the leave ───────────────────────────────

# The sweep's own methods, none of which reads a room name. BanFfaRoom and
# BanRoomKindNow read it, each held to its one stated use below.
SWEEP_SIGS = ("internal static void BeginBanStay(bool byJoin)", "internal static void EndBanStay()", TICK, ASK,
              "private static bool BanGameRunning()", "private static bool BanGameSceneLoaded()",
              "private static bool BanOwnPickOn()", "private static BanRules.RoomGame BanRoomGameNow()",
              "private static bool LeaveRoomForBan(bool spectator)")

# Whole bodies, whitespace dropped: a guard switched off, a call under
# `if (false)`, a condition negated or a line commented out each change them.
GAME_RUNNING = ("{if(isTracking&&!gameOverReported)returntrue;"
                "try{vargm=GameManager.instance;if(gm!=null&&gm.battleOngoing)returntrue;}catch{}returnfalse;}")
SCENE_LOADED = "{try{returnGM_ArmsRace.instance!=null;}catch{returntrue;}}"
ROOM_GAME = ("{try{varprops=PhotonNetwork.CurrentRoom?.CustomProperties;"
             "if(props==null)returnBanRules.ReadRoomGame(false,false,null);"
             "boolpresent=props.ContainsKey(TeamHoldRules.KEY_TGID);"
             "returnBanRules.ReadRoomGame(true,present,present?props[TeamHoldRules.KEY_TGID]:null);}"
             "catch{returnBanRules.RoomGame.Unreadable;}}")
# The room's name: the key of this client's own team-hold pin (written only
# from the server's answers for this client's match), and the team_/ovt_
# test, which RoomKindOf reads only toward Unknown.
ROOM_KIND = ('{try{varroom=PhotonNetwork.CurrentRoom;if(room==null)returnBanRules.BanRoomKind.Unknown;'
             'stringname=room.Name??"";varpin=TeamHoldRules.PinFor(name);'
             'boolpinTeam=pin!=null&&(pin.Mode==TeamHoldRules.MODE_TEAM||pin.Mode==TeamHoldRules.MODE_OVT);'
             'varprops=room.CustomProperties;boolffMarker=props!=null&&props.ContainsKey("cr_ff");'
             'boolteamName=name.StartsWith("team_",StringComparison.Ordinal)||name.StartsWith("ovt_",StringComparison.Ordinal);'
             'intneed=GM_ArmsRace.instance!=null?GM_ArmsRace.instance.playersNeededToStart:0;'
             'returnBanRules.RoomKindOf(pinTeam,ffMarker,teamName,need);}catch{returnBanRules.BanRoomKind.Unknown;}}')
STAY_BEGUN = ("try{returning=TeamHoldReturn.Returning;}catch{returning=true;}"
              "banStay=newBanRules.SweepStay(++banStaySeq,Time.realtimeSinceStartup,gameOverReported,byJoin,returning);")


def _free_input_problems(gsw: str) -> list:
    out = []
    tick = _flat(code_of(gsw, TICK))
    call = ("BanRules.FreeNow(spectator,BanFfaRoom(),IsTournamentMatch,BanRoomKindNow(),BanRoomGameNow(),"
            "BanGameRunning(),BanGameSceneLoaded(),BanOwnPickOn(),stay,now)")
    if call not in tick:
        out.append("the tick's FreeNow call does not pass the client's own state")
    if "boolspectator=RoomActors.LocalIsSpectator;" not in tick:
        out.append("the spectator input is not the client's own seat")
    if ("BanRules.PlanSweep(stay,ApiClient.ModCheckRequests,ids,MatchTracker.LocalSteamId,"
            "BanRules.NoticeVerdict(free,BanRoomKindNow(),BanRoomGameNow(),stay,BanGameSceneLoaded()),now);") not in tick:
        out.append("the stay's notice is not planned with NoticeVerdict over the same readings")
    if "stay.ObserveGameOver(gameOverReported,now);stay.ObserveScene(BanGameSceneLoaded());" not in tick:
        out.append("the stay does not take the game over and the game scene at every sweep")
    pick = _flat(code_of(gsw, "private static bool BanOwnPickOn()"))
    for need in ("if(cc==null||!cc.IsPicking||cc.pickrID<0)returnfalse;",
                 "p.data.view.IsMine)returncc.pickrID==p.PlayerID;"):
        if need not in pick:
            out.append("BanOwnPickOn lacks " + need)
    if _flat(code_of(gsw, "private static bool BanGameRunning()")) != GAME_RUNNING:
        out.append("BanGameRunning is not the tracked game and the battle flag")
    if _flat(code_of(gsw, "private static bool BanGameSceneLoaded()")) != SCENE_LOADED:
        out.append("BanGameSceneLoaded is not the game scene's own test")
    if _flat(code_of(gsw, "private static BanRules.RoomGame BanRoomGameNow()")) != ROOM_GAME:
        out.append("BanRoomGameNow is not cr_tgid as the room publishes it")
    if _flat(code_of(gsw, "private static BanRules.BanRoomKind BanRoomKindNow()")) != ROOM_KIND:
        out.append("BanRoomKindNow reads more than the pin, cr_ff, the team name toward Unknown and the game's count")
    if STAY_BEGUN not in _flat(code_of(gsw, "internal static void BeginBanStay(bool byJoin)")):
        out.append("a stay does not keep how it began")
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
    plan = "            var plan = BanRules.PlanSweep(stay, ApiClient.ModCheckRequests, ids, MatchTracker.LocalSteamId,\n"
    named = _swap(gsw, plan, "            if ((PhotonNetwork.CurrentRoom?.Name ?? \"\").StartsWith(\"x\")) return;\n" + plan)
    assert _free_input_problems(named) == ["private static void TickBanSweep() reads a room name"]
    # B6's notice: the plan given FreeNow's verdict straight.
    straight = _swap(gsw, "BanRules.NoticeVerdict(free, BanRoomKindNow(), BanRoomGameNow(), stay, BanGameSceneLoaded()), now);",
                     "free, now);")
    assert _free_input_problems(straight) == ["the stay's notice is not planned with NoticeVerdict over the same readings"]
    anyone = _swap(gsw, "return cc.pickrID == p.PlayerID;", "return true;")
    assert _free_input_problems(anyone), "control: a pick that is not the own one is caught"
    # D2: the tracking guard switched off, under `if (false)` and negated.
    running = "            if (isTracking && !gameOverReported) return true;\n"
    for off in ("            if (false) if (isTracking && !gameOverReported) return true;\n",
                "            if (false && isTracking && !gameOverReported) return true;\n",
                "            if (!(isTracking && !gameOverReported)) return true;\n",
                "            // if (isTracking && !gameOverReported) return true;\n"):
        assert _free_input_problems(_swap(gsw, running, off)) == ["BanGameRunning is not the tracked game and the battle flag"]
    # B4: a stay that does not keep whether it came back to a held game.
    blind = _swap(gsw, "try { returning = TeamHoldReturn.Returning; } catch { returning = true; }",
                  "try { returning = false; } catch { returning = true; }")
    assert _free_input_problems(blind) == ["a stay does not keep how it began"]
    unread = _swap(gsw, "catch { return BanRules.RoomGame.Unreadable; }", "catch { return BanRules.RoomGame.None; }")
    assert _free_input_problems(unread) == ["BanRoomGameNow is not cr_tgid as the room publishes it"]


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
    tick = _flat(code_of(gsw, TICK))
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
    # D7's plant: the fighter's leave under `if (false)`.
    never = _swap(gsw, "else if (PhotonNetwork.InRoom) PhotonNetwork.LeaveRoom();",
                  "else if (PhotonNetwork.InRoom) if (false) PhotonNetwork.LeaveRoom();")
    assert _leave_problems(never) == ["a fighter does not leave the Photon room"]


# ── B4, C1, C2, D1: the ban page and the admin length step ──────────────────

SHOW_END = "switch (BanRules.ShowEnd(BanState.Answered, BanState.End))"


def _ban_page_problems(ui: str) -> list:
    out = []
    masked = mask_code(ui)
    if masked.count("BanRules.ShowEnd(BanState.Answered, BanState.End)") != 2:
        out.append("the band and the page do not both read ShowEnd")
    if re.search(r"\bEndKnown\b", masked):
        out.append("EndKnown is back")
    out += _call_problems("the band's title", ui, "private static string BandTitle()", (SHOW_END,), [])
    out += _call_problems("the page", ui, "internal static void DrawPage()", (SHOW_END,), [])
    return out


def test_ban_page_reads_the_whole_answer():
    ui = _src("BanUI.cs")
    assert _ban_page_problems(ui) == []
    assert _ban_page_problems(ui + "\nclass P { bool EndKnown; }\n") == ["EndKnown is back"]
    # D7's plant: the page's read under `if (false)`.
    never = _swap(ui, "            string timeLine;\n            switch (", "            string timeLine;\n            if (false) switch (")
    assert _ban_page_problems(never) == ["the page: " + SHOW_END + " runs under ['false'], want []"]


def _length_step_problems(ui: str) -> list:
    out = []
    code = code_of(ui, PICK)
    step = _flat(code)
    order = ["ApiClient.ModCheckAsk(targetSteamId,answer=>", "varoffer=BanRules.LengthOfferFor(answer);",
             "CompetitiveUI.OpenArtistPicker(", "offer.Labels,offer.Ids,"]
    at = [step.find(x) for x in order]
    if min(at) < 0 or at != sorted(at):
        out.append("the length step does not ask, then offer LengthOfferFor's choices")
    masked = mask_code(code)
    # D3: the offer is LengthOfferFor's answer to this step's own check, and
    # nothing else: written once, never rebuilt, its choices read once.
    writes = len(re.findall(r"\boffer\s*(?:\.\s*\w+\s*)?=(?!=)", masked))
    if writes != 1:
        out.append(f"the offer is written {writes} times, want 1 (LengthOfferFor's answer)")
    if re.search(r"\bnew\s+(?:BanRules\s*\.\s*)?LengthOffer\b", mask_code(ui)):
        out.append("an offer is built outside LengthOfferFor")
    if step.count("offer.Labels") != 1 or step.count("offer.Ids") != 1:
        out.append("the picker does not read the offer's choices once")
    if sorted(re.findall(r"\bonPicked\s*\(\s*(\w+)\s*\)", masked)) != ["m", "minutes"] \
            or "intminutes=BanRules.LengthIdMinutes(id);" not in step:
        out.append("a pick reaches onPicked other than as the picked id's minutes or the custom days")
    for sig in ("private static void StartAdminBanFlow()", "private static void StartBanLengthChange(ApiClient.BannedUserEntry e)"):
        if "PickBanLength(" not in _flat(code_of(ui, sig)):
            out.append(sig + " skips the length step")
    if re.search(r"BanRules\.Length(Labels|Ids)\b", mask_code(ui)):
        out.append("a picker reads the full length list instead of the offer")
    return out


def test_length_step_asks_before_it_offers():
    ui = _src("NativeUI.cs")
    assert _length_step_problems(ui) == []
    full = _swap(ui, "offer.Labels, offer.Ids,", "BanRules.LengthLabels, BanRules.LengthIds,")
    assert _length_step_problems(full), "control: a picker offering every length is caught"
    # D3: the checked offer replaced by a fixed offer of one day.
    one_day = _swap(ui, "var offer = BanRules.LengthOfferFor(answer);",
                    "var offer = BanRules.LengthOfferFor(answer);\n"
                    "                offer = new BanRules.LengthOffer { Labels = new[] { \"1 day\" }, Ids = new[] { \"1440\" } };")
    assert _length_step_problems(one_day) == ["the offer is written 2 times, want 1 (LengthOfferFor's answer)",
                                              "an offer is built outside LengthOfferFor"]
    fields = _swap(ui, "var offer = BanRules.LengthOfferFor(answer);",
                   "var offer = BanRules.LengthOfferFor(answer);\n"
                   "                offer.Labels = new[] { \"1 day\" }; offer.Ids = new[] { \"1440\" };")
    assert _length_step_problems(fields) == ["the offer is written 3 times, want 1 (LengthOfferFor's answer)",
                                             "the picker does not read the offer's choices once"]


def _recorded_line_problems(ui: str) -> list:
    out = []
    ban = _flat(code_of(ui, "private static void ConfirmAdminBan(string sid, string targetSteamId, string reason, int minutes)"))
    # CLIENT-FOLD-6 FIX 1 M3: the notice goes through the ticketed opener, which shows it only over its page
    if 'if(ok){ShowModerationOk(mtk,I18n.Tr("Ban"),BanRules.RecordedLengthLine(resp,false),' not in ban:
        out.append("a new ban's notice is not the server's recorded length")
    change = _flat(code_of(ui, "private static void StartBanLengthChange(ApiClient.BannedUserEntry e)"))
    if 'if(ok){ShowModerationOk(mtk,I18n.Tr("Timeleft"),BanRules.RecordedLengthLine(resp,true),' not in change:
        out.append("a length change's notice is not the server's recorded length")
    if "ban_expiry_build" in code_of(ui):
        out.append("the admin screens read the health route's ban_expiry_build")
    return out


def test_success_notices_show_what_the_server_recorded():
    ui = _src("NativeUI.cs")
    assert _recorded_line_problems(ui) == []
    # D6: the guarantee's own mutant, each notice showing the length that
    # was asked for instead of what the server recorded.
    asked = _swap(ui, "ShowModerationOk(mtk, I18n.Tr(\"Time left\"), BanRules.RecordedLengthLine(resp, true), new Color(0.4f, 1f, 0.5f), 8f);",
                  "ShowModerationOk(mtk, I18n.Tr(\"Time left\"), \"Ban length changed: \" + BanRules.LengthText(minutes), new Color(0.4f, 1f, 0.5f), 8f);")
    assert _recorded_line_problems(asked) == ["a length change's notice is not the server's recorded length"]
    asked_new = _swap(ui, "ShowModerationOk(mtk, I18n.Tr(\"Ban\"), BanRules.RecordedLengthLine(resp, false), new Color(0.4f, 1f, 0.5f), 8f);",
                      "ShowModerationOk(mtk, I18n.Tr(\"Ban\"), \"Ban recorded: \" + BanRules.LengthText(minutes), new Color(0.4f, 1f, 0.5f), 8f);")
    assert _recorded_line_problems(asked_new) == ["a new ban's notice is not the server's recorded length"]


def _draft_problems(ui: str) -> list:
    flat = _flat(code_of(ui))
    gate = "if(BanRules.DraftStillSent(subject,body,_subject,_body)){_subject=\"\";_body=\"\";_idem=null;}"
    if flat.count(gate) != 1:
        return ["the sent draft is not cleared under DraftStillSent"]
    # The one other empty-draft write is OnUnlocked's reset, when the lock
    # ends and the page goes.
    n = flat.count("_subject=\"\";")
    if n != 2:
        return [f"the subject is cleared in {n} places, want 2"]
    send = "private static void Send()"
    return (_call_problems("the draft's clear", ui, send, ("if (BanRules.DraftStillSent(subject, body, _subject, _body))",), ["ok"])
            + _call_problems("the draft's clear", ui, send, ("_idem = null;",),
                             ["ok", "BanRules.DraftStillSent(subject, body, _subject, _body)"]))


# ── the texts: literal translate calls, extracted, in the four catalogues ───

SWEEP_NOTICES = (
    "A banned player is in this room. You will leave when this game is over.",
    "A banned player is in this room. Leaving it can count against you here, so the mod will not leave it for you.",
    "A player in this room is banned from the mod - leaving.",
)
LENGTH_LINES = (
    'I18n.TrF("This server does not record ban lengths yet - only the longest length, {0} days, is offered.", BanMaxDays)',
    'I18n.TrF("Ban lengths could not be checked - only the longest length, {0} days, is offered.", BanMaxDays)',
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
    # D7's plant: one notice's call commented out.
    notice = 'CompetitiveUI.ShowNotification("' + SWEEP_NOTICES[0] + '"'
    silent = code_of(_swap(_src("GameStateWatcher.cs"), notice, "// " + notice))
    assert _text_problems(silent, rules, keys, cats) == ["not one literal notice: " + SWEEP_NOTICES[0]]


def test_appeal_draft_is_cleared_only_while_it_holds_what_was_sent():
    ui = _src("BanUI.cs")
    assert _draft_problems(ui) == []
    always = _swap(ui, "if (BanRules.DraftStillSent(subject, body, _subject, _body)) { _subject = \"\"; _body = \"\"; _idem = null; }",
                   "_subject = \"\"; _body = \"\"; _idem = null;")
    assert _draft_problems(always) == ["the sent draft is not cleared under DraftStillSent"]
    # D7's plant: the clear under `if (false)`.
    never = _swap(ui, "if (BanRules.DraftStillSent(subject, body, _subject, _body)) {",
                  "if (false) if (BanRules.DraftStillSent(subject, body, _subject, _body)) {")
    assert _draft_problems(never) == [
        "the draft's clear: if (BanRules.DraftStillSent(subject, body, _subject, _body)) runs under ['ok', 'false'], want ['ok']"]


# -- client fold fix 1 (M5): what a ban request carries for its length -------------------------

FRAGMENT = "internal static string DurationFragment(int minutes, bool change)"
# The fragment's whole body, flat: the longest choice (or more) and none chosen send nothing on a
# new ban and null on a length change; a shorter length is its minutes. Its behaviour is the
# harness's (suite `ban`, the "fragment:" and "cap:" cases); this holds the text those cases ran on.
FRAGMENT_BODY = ('{if(minutes<=0||minutes>=DurationMinutesMax)returnchange?",\\"duration_minutes\\":null":"";'
                 'return",\\"duration_minutes\\":"+CappedMinutes(minutes).ToString(CultureInfo.InvariantCulture);}')


def _length_problems(rules: str, ui: str) -> list:
    out = []
    body = _flat(code_of(rules, FRAGMENT))
    if not body.endswith(FRAGMENT_BODY):
        out.append("DurationFragment's body is not the M5 rule: " + body[-260:])
    flat_ui = _flat(code_of(ui))
    new = flat_ui.count("ApiClient.AdminBan(sid,targetSteamId,reason,")
    # FIX 1 M3: each AdminBan's completion is a Ticketed(...) lambda, so its argument list closes "})"
    change = flat_ui.count("}),minutes,lengthChange:true));")
    plain = flat_ui.count("}),minutes));")
    if (new, change, plain) != (1, 1, 1):
        out.append("AdminBan sites: new %d, length change %d, plain minutes %d; want 1, 1, 1" % (new, change, plain))
    return out


def test_m5_a_new_ban_with_the_longest_choice_sends_no_length():
    rules, ui = _src("BanRules.cs"), _src("NativeUI.cs")
    assert _length_problems(rules, ui) == []
    # The fold's form (4020477d): a new ban with the longest choice sent its minutes.
    old = _swap(rules, "            if (minutes <= 0 || minutes >= DurationMinutesMax)\n"
                       "                return change ? \",\\\"duration_minutes\\\":null\" : \"\";\n",
                "            if (change && (minutes <= 0 || minutes >= DurationMinutesMax))\n"
                "                return \",\\\"duration_minutes\\\":null\";\n"
                "            if (minutes <= 0) return \"\";\n")
    assert _length_problems(old, ui)[0].startswith("DurationFragment's body is not the M5 rule")

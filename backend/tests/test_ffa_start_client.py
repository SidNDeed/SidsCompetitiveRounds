"""Report 483 (FFA, game 3 of a sitting: the other seats were never placed and
died at full health). The rules run in the harness suite "ffastart"; these checks
say that the game's code uses them. Each check is a function from source text to
a list of problems, and test_mutants_fail requires the named check to report one
for every mutation.
"""
import pathlib
import re

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "plugin"


def _read(p):
    return p.read_text(encoding="utf-8-sig").replace("\r\n", "\n")


def _src(name):
    return _read(PLUGIN / name)


def _code(src):
    """Source without comments, each run of blanks one blank."""
    kept = re.sub(r'(@?\$?"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])\')|//[^\n]*|/\*.*?\*/',
                  lambda m: m.group(1) or "", src, flags=re.S)
    return " ".join(kept.split())


def _body(src, header):
    code = _code(src)
    assert code.count(header) == 1, (header, code.count(header))
    i = code.index("{", code.index(header))
    depth = 0
    for j in range(i, len(code)):
        depth += {"{": 1, "}": -1}.get(code[j], 0)
        if depth == 0:
            return code[i:j + 1]
    raise AssertionError("no end of " + header)


def _need(body, *wanted):
    return ["missing: " + w for w in wanted if w not in body]


def check_every_run_drops(src):
    """A load that RAN, by whichever way through the gate, drops what waits."""
    patch = _body(src, "internal static class FfaAssembly_LoadGate_Patch")
    ran = _body(src, "internal static void LoadRan(")
    return (_need(patch, "private static void Postfix(string sceneName, bool __runOriginal)",
                  "if (!__runOriginal) return;", "FfaAssembly.LoadRan(sceneName);")
            + _need(ran, "string was = _count.Drop();", "_heldScene = null; _heldRoom = null; _holdPrinted = null;",
                    "if (was != null) LoadSkipped(was, scene);"))


def check_token(src):
    """A load left out still counts as the level before the next map."""
    return (_need(_body(src, "private static void LoadSkipped("),
                  "if (mm.levels[i] == scene) mm.currentLevelID = i;", 'StartLine("load_dropped"')
            + _need(_body(src, "private static bool CountHold("), "if (replaced != null) LoadSkipped(replaced, sceneName);")
            + _need(_body(src, "private static void HoldScene("),
                    "if (!fresh && _heldRoom == room) LoadSkipped(_heldScene, sceneName); _heldScene = sceneName;"))


def check_count_hold(src):
    hold = _body(src, "private static bool CountHold(")
    tick = _body(src, "private static void CountHoldTick(")
    at = "_count.At(FfaMode.GameNumber, FfaLateEntry.PointK, Time.realtimeSinceStartup); "
    return (_need(hold, "if (FfaLateEntry.HasLoadRecord()) return true;", at + "string replaced;",
                  "bool runs = _count.Arrive(sceneName, false, Time.realtimeSinceStartup, StampWaitS, out replaced);", "return runs;")
            + _need(tick, at + "string s = _count.Due(FfaLateEntry.HasLoadRecord(), Time.realtimeSinceStartup);",
                    "if (s != null) LoadNow(s);")
            + _need(_body(src, "private static void DropHeld("), "_count.Drop();"))


def check_lag_end(src):
    code = _code(src)
    probs = _need(code, 'if (_lagOut && FfaLateRules.LagOutEnds("callin", FfaStartRules.LagLoadStands(_lagAtLoad, _lagLoad, _loadSeq)))')
    probs += _need(_body(src, "internal static void LagOutStart("), "_lagLoad = _loadSeq;")
    for judged in ("internal static int ConsumeLoadCount(", "internal static void NoteAppliedScale("):
        probs += _need(_body(src, judged), "_loadSeq++;")
    if code.count("_loadSeq++;") != 2:
        probs.append("the load counter moves at other places too")
    return probs


def check_lag_carried_line(src):
    body = _code(src)
    i = body.index("internal static void OnGameStart()")
    return _need(body[i:i + 1500], 'FfaAssembly.StartLine("lag_carried"')


def check_beat(src):
    ans = _body(src, "private static void CensusAnswered(")
    probs = _need(_body(src, "private static bool SendCensus("),
                  "_lastCensusRt = Time.realtimeSinceStartup;", "CensusAnswered(ok, code, resp);")
    probs += _need(_body(src, "private static IEnumerator AssemblyLoop("), "_lastCensusRt = Time.realtimeSinceStartup;")
    probs += _need(_body(src, "private static IEnumerator PresenceLoop("), 'if (CensusDue()) SendCensus(lobby, "presence");')
    probs += _need(_body(src, "internal static bool CensusDue("), "return Time.realtimeSinceStartup - _lastCensusRt >= _censusWaitS;")
    probs += _need(ans, "if (ok || code != 429)", "_censusWaitS = FfaStartRules.CensusWaitS(_censusRefused, FfaStartRules.RetryAfterS(resp));")
    return probs


def check_callin_census(src):
    """A call-in's census waits for the beat where a beat runs."""
    return _need(_body(src, "internal static void AfterCallIn("),
                 "if (!FfaStartRules.CallInSends(ReadmitLobby && FfaLateEntry.HoldsGrant, CensusDue())) return; bool any = false;")


def check_lost_post(src):
    """A census that never calls back, and a loop whose host is gone, end by themselves."""
    probs = _need(_body(src, "private static bool CensusInFlight("),
                  "return FfaStartRules.InFlight(_censusInFlight, Time.realtimeSinceStartup - _lastCensusRt);")
    probs += _need(_body(src, "private static bool SendCensus("), "if (CensusInFlight()) return false;")
    probs += _need(_body(src, "private static IEnumerator AssemblyLoop("), "if (now >= next && !CensusInFlight())",
                   "_loopHost = Plugin.Instance;", "finally { _loopHost = null; }")
    probs += _need(_body(src, "internal static void OnArrived("), "if (!FfaStartRules.LoopRuns(_loopHost, Plugin.Instance))")
    probs += _need(_body(src, "private static IEnumerator PresenceLoop("),
                   "if (FfaStartRules.LoopRuns(_presenceHost, Plugin.Instance)) yield break; _presenceHost = Plugin.Instance;",
                   "finally { _presenceHost = null; }")
    probs += _need(_body(src, "internal IEnumerator Run("),
                   "if (!FfaStartRules.InFlight(_startInFlight, now - _startSentRt) && now - _startSentRt >= period) SendStart();")
    probs += _need(_body(src, "private static bool ReleaseInFlight("),
                   "return FfaStartRules.InFlight(_releaseInFlight, Time.realtimeSinceStartup - _releaseSentRt);")
    probs += _need(_body(src, "private static void SendRelease("), "if (ReleaseInFlight() || string.IsNullOrEmpty(_releaseLobby)) return;",
                   "_releaseInFlight = true; _releaseSentRt = Time.realtimeSinceStartup;")
    probs += _need(_body(src, "internal static bool ResendRelease("), "if (!ReleaseInFlight()) SendRelease();")
    return probs


def check_readmit_beat(src):
    return _need(_code(src), "FfaReadmitEntryRules.PresenceDue(readmit, room != null, granted, FfaAssembly.CensusDue())")


def check_receipt(src):
    probs = []
    for loop in ("private static IEnumerator ReceiptRun(", "private static IEnumerator ArriveRun("):
        run = _body(src, loop)
        probs += _need(run, "stop = FfaStartRules.ReceiptFinal(code);",
                       "wait = FfaStartRules.ReceiptWaitS(code, FfaStartRules.RetryAfterS(resp));",
                       "if (t < 3) yield return new WaitForSecondsRealtime(wait);")
        if "code < 500" in run:
            probs.append("a receipt judges the code itself")
    return probs


def check_next_count(src):
    body = _body(src, "internal static class FfaNextCount_Patch")
    probs = _need(_code(src), '[HarmonyPatch(typeof(GM_ArmsRace), "GameOverRematch")] internal static class FfaNextCount_Patch')
    probs += _need(body, "private static void Prefix()",
                   "if (!FfaMode.EngineActive() || !FfaAssembly.SittingGated() || !FfaLateEntry.MasterMaySend()) return;",
                   "if (!FfaStartRules.EarlyCountDue(FfaMode.GameNumber)) return;",
                   "n = FfaLateEntry.FirstMapCount(FfaMode.GameNumber + 1, n); if (FfaLateEntry.RaiseNextCount(n))")
    return probs


def check_start_count(src):
    """The start's count is the number named early: it is taken before the host sends it and
    before it arms its own ticket with it."""
    body = _body(src, "public static void MasterPublishCount(int k)")
    probs = _need(body, "n = Math.Max(2, n); if (gatedRoom && k == 0) n = FfaLateEntry.FirstMapCount(FfaMode.GameNumber, n);")
    if not probs and not body.index("FirstMapCount(") < body.index("RaiseScale(k, n)") < body.index("ticketCount = n;"):
        probs.append("the count is sent before it is settled")
    return probs


def check_named(src):
    """The first number named in a room for a game stands, whoever named it, and goes with the room."""
    code = _code(src)
    return (_need(_body(src, "internal static bool RaiseNextCount(int count)"), "NameFirstMap(g, count);")
            + _need(_body(src, "private static void NameFirstMap("), "if (_namedGame == game) return; _namedGame = game; _namedCount = count;")
            + _need(_body(src, "internal static int FirstMapCount("),
                    "return FfaStartRules.FirstMapCount(_namedGame, _namedCount, game, counted);")
            + _need(_body(src, "private static void OnScale("), "NameFirstMap(game, count);")
            + _need(code[code.index("internal static void OnRoomLeft(string room)"):], "_scale.Clear(); _namedGame = 0;"))


def check_lag_at_load(src):
    """A call-in that was paired while its map still loaded: a good load ends the state."""
    return (_need(_body(src, "internal static int ConsumeLoadCount("), "EndLagAtLoad(g, k); return d.Count;")
            + _need(_body(src, "private static void EndLagAtLoad("),
                    "h.Done && h.Paired != null && h.G == g && h.K == k && mm != null && mm.currentLevelID != h.MapId;",
                    "if (!_lagOut || !FfaStartRules.LagEndsAtLoad(_lagAtLoad, waits)) return;",
                    'LagOutEnd("callin"); if (_lagG == g && _lagK == k) PublishLag(FfaStartRules.LagGameSaid(g, k), 0);'))


def check_count_message(src):
    """The count of a load keeps its four fields. The early one, of the next game, has a fifth
    (1.41.0 reads the first four). A load neither runs on an early count nor finds two of them,
    and a load without any uses the one that the load before it used for the same point."""
    return (_need(_body(src, "internal static bool RaiseScale(int k, int count)"), "int g = FfaMode.GameNumber;",
                  "return Raise(EVT_SCALE, new object[] { Lobby8, g, k, count },")
            + _need(_body(src, "internal static bool RaiseNextCount(int count)"), "int g = FfaMode.GameNumber + 1;",
                    "return Raise(EVT_SCALE, new object[] { Lobby8, g, 0, count, 1 },")
            + _need(_body(src, "private static void OnScale("), "Early = N(a, 4, 0) != 0 };",
                    "if (!FfaStartRules.EarlyCountKept(_scale.Exists(x => x.Game == game && x.K == k && !x.Early), "
                    "ap != null && ap.Game == game && ap.K == k)) return;",
                    "_scale.RemoveAll(x => x.Game == game && x.K == k && (r.Confirmed || x.Early || x.From == e.Sender)); _scale.Add(r);",
                    "if (ap != null && FfaStartRules.OtherCountSitsOut(k) && FfaLateRules.ScaleLate(ap.Game, ap.K, ap.Count, r))")
            + _need(_body(src, "internal static bool HasLoadRecord("), "if (r.Confirmed && !r.Early && r.Game == g")
            + _need(_body(src, "internal static int ConsumeLoadCount("),
                    "FfaLateRules.ConsumeScale(_scale, g, kKnown ? k : int.MaxValue - 1); var used = AppliedScale; "
                    'bool refusedHere = d.Why == "conflict" || d.Why == "unconfirmed"; if (d.Count < 0 && used != null '
                    "&& FfaStartRules.UsedCountServes(refusedHere, used.Game, used.K, g, k)) return used.Count;"))


def check_lag_said(src):
    """A state that ends at the call-in of the point cr_lag names: the others stop reading it as
    sitting out there, and read the game again (the reporter election) from point 1 on."""
    return (_need(_body(src, "private static void ApplyPair("),
                  'LagOutEnd("callin"); if (_lagG == h.G && _lagK == h.K) PublishLag(FfaStartRules.LagGameSaid(h.G, h.K), 0);')
            + _need(_body(src, "internal static void OnNextRound("),
                    "PointK++; _bdDirty = true; if (PointK == 1 && LagGame > 0) PublishLag(LagGame, 0);"))


def check_counts_confirmed(src):
    """The counts from before the first grant list: judged by it, and the newest of two stays."""
    return _need(_body(src, "private static void ConfirmProvisionalScale("),
                 "FfaStartRules.ConfirmCounts(_scale, from => FfaLateRules.IsKindS(from, FfaAssembly.Granted));")


def check_death_at_load(src):
    """A load without a count whose point's call-in is through: the own player dies behind it."""
    return (_need(_body(src, "internal static int ConsumeLoadCount("),
                  'LagOutStart("scale", true); if (CallInThrough(g, k)) ScheduleOwnDeath();')
            + _need(_body(src, "private static bool CallInThrough("),
                    "FfaStartRules.CallInThrough(_callInG, _callInK, g, k, _lastCallInLevel, mm.currentLevelID);")
            + _need(_body(src, "internal static void OnCallInObserved("),
                    "_lastCallInLevel = mapId; _callInG = FfaMode.GameNumber; _callInK = PointK;")
            + _need(_body(src, "internal static void OnRoomLeft("), "_lastCallInLevel = -1;"))


def check_named_twice(src):
    """Two loads in a row that name one map: its level is not the current one before it has loaded."""
    return (_need(_body(src, "private static void LoadSkipped("), "bool now = _leftOut.Skip(scene, by);",
                  "if (now && mm != null && mm.levels != null)")
            + _need(_body(src, "internal static void MapLoaded("),
                    "{ if (!_mapLoadedSaid) { _mapLoadedSaid = true; Plugin.Log.LogInfo(",
                    "mm.currentMap == null || mm.currentMap.Scene != scene) return; "
                    "if (_leftOut.OwnLevelBefore(scene.name)) mm.currentMap.Map.levelID = mm.currentLevelID;")
            + _need(_code(src), "[HarmonyPatch(typeof(MapManager), \"OnLevelFinishedLoading\")] internal static class FfaAssembly_MapLoaded_Patch")
            + _need(_body(src, "internal static class FfaAssembly_MapLoaded_Patch"),
                    "private static void Postfix(UnityEngine.SceneManagement.Scene scene)", "FfaAssembly.MapLoaded(scene);")
            + _need(_body(src, "private static void DropHeld("), "_leftOut.Clear();"))


def check_settle(src):
    return _need(_body(src, "internal string Due("),
                 "if (countHere && now + SettleS < _until) _until = now + SettleS; return now < _until ? null : Drop();")


CHECKS = {
    "every_run_drops": (check_every_run_drops, "FfaAssembly.cs"),
    "token": (check_token, "FfaAssembly.cs"),
    "count_hold": (check_count_hold, "FfaAssembly.cs"),
    "lag_end": (check_lag_end, "FfaLateEntry.cs"),
    "lag_carried_line": (check_lag_carried_line, "FfaLateEntry.cs"),
    "beat": (check_beat, "FfaAssembly.cs"),
    "callin_census": (check_callin_census, "FfaAssembly.cs"),
    "lost_post": (check_lost_post, "FfaAssembly.cs"),
    "readmit_beat": (check_readmit_beat, "FfaReadmit.cs"),
    "receipt": (check_receipt, "FfaAssembly.cs"),
    "next_count": (check_next_count, "FfaNextCount.cs"),
    "count_message": (check_count_message, "FfaLateEntry.cs"),
    "lag_said": (check_lag_said, "FfaLateEntry.cs"),
    "settle": (check_settle, "FfaStartRules.cs"),
    "start_count": (check_start_count, "FfaMapScale.cs"),
    "named": (check_named, "FfaLateEntry.cs"),
    "lag_at_load": (check_lag_at_load, "FfaLateEntry.cs"),
    "counts_confirmed": (check_counts_confirmed, "FfaLateEntry.cs"),
    "death_at_load": (check_death_at_load, "FfaLateEntry.cs"),
    "named_twice": (check_named_twice, "FfaAssembly.cs"),
}

MUTANTS = [
    ("every_run_drops", "FfaAssembly.LoadRan(sceneName);", ""),
    ("every_run_drops", "string was = _count.Drop();", "string was = _count.Scene;"),
    ("token", "if (mm.levels[i] == scene) mm.currentLevelID = i;", ""),
    ("token", "if (!fresh && _heldRoom == room) LoadSkipped(_heldScene, sceneName);", ""),
    ("token", "if (!fresh && _heldRoom == room)", "if (!fresh && _heldRoom == room && _heldScene != sceneName)"),
    ("count_hold", "if (s != null) LoadNow(s);", ""),
    ("count_hold", "_count.At(FfaMode.GameNumber, FfaLateEntry.PointK, Time.realtimeSinceStartup);\n            string s", "string s"),
    ("count_hold", "_count.At(FfaMode.GameNumber, FfaLateEntry.PointK, Time.realtimeSinceStartup);\n            string replaced", "string replaced"),
    ("lag_end", "_lagLoad = _loadSeq;", ""),
    ("lag_end", "FfaStartRules.LagLoadStands(_lagAtLoad, _lagLoad, _loadSeq)", "_lagAtLoad"),
    ("lag_carried_line", 'FfaAssembly.StartLine("lag_carried"', 'NoLine("lag_carried"'),
    ("beat", 'if (CensusDue()) SendCensus(lobby, "presence");', 'SendCensus(lobby, "presence");'),
    ("beat", "CensusAnswered(ok, code, resp);", ""),
    ("callin_census", "if (!FfaStartRules.CallInSends(ReadmitLobby && FfaLateEntry.HoldsGrant, CensusDue())) return;", ""),
    ("callin_census", "ReadmitLobby && FfaLateEntry.HoldsGrant, CensusDue()", "true, CensusDue()"),
    ("lost_post", "if (CensusInFlight()) return false;", "if (_censusInFlight) return false;"),
    ("lost_post", "now >= next && !CensusInFlight()", "now >= next && !_censusInFlight"),
    ("lost_post", "if (!FfaStartRules.LoopRuns(_loopHost, Plugin.Instance))", "if (_loopHost == null)"),
    ("lost_post", "if (FfaStartRules.LoopRuns(_presenceHost, Plugin.Instance)) yield break;", "if (_presenceHost != null) yield break;"),
    ("lost_post", "!FfaStartRules.InFlight(_startInFlight, now - _startSentRt)", "!_startInFlight"),
    ("lost_post", "if (ReleaseInFlight() ||", "if (_releaseInFlight ||"),
    ("lost_post", "if (!ReleaseInFlight()) SendRelease();", "if (!_releaseInFlight) SendRelease();"),
    ("lost_post", "_releaseSentRt = Time.realtimeSinceStartup;", ""),
    ("readmit_beat", "granted, FfaAssembly.CensusDue()", "granted, true"),
    ("receipt", "stop = FfaStartRules.ReceiptFinal(code);", "stop = code >= 400 && code < 500;"),
    ("next_count", "FfaLateEntry.RaiseNextCount(n)", "FfaLateEntry.RaiseScale(0, n)"),
    ("next_count", " || !FfaLateEntry.MasterMaySend()", ""),
    ("count_message", "FfaMode.GameNumber + 1;", "FfaMode.GameNumber;"),
    ("count_message", "{ Lobby8, g, 0, count, 1 }", "{ Lobby8, g, 0, count }"),
    ("count_message", "(r.Confirmed || x.Early || x.From == e.Sender)", "x.From == e.Sender"),
    ("count_message", " && !r.Early", ""),
    ("count_message", "UsedCountServes(refusedHere,", "UsedCountServes(_scale.Count > 0,"),
    ("count_message", "FfaStartRules.OtherCountSitsOut(k) && ", ""),
    ("count_message", "ap != null && ap.Game == game && ap.K == k)) return;", "false)) return;"),
    ("next_count", "if (!FfaStartRules.EarlyCountDue(FfaMode.GameNumber)) return;", ""),
    ("next_count", "n = FfaLateEntry.FirstMapCount(FfaMode.GameNumber + 1, n);", ""),
    ("start_count", "if (gatedRoom && k == 0) n = FfaLateEntry.FirstMapCount(FfaMode.GameNumber, n);", ""),
    ("named", "NameFirstMap(g, count);", ""),
    ("named", "NameFirstMap(game, count);", ""),
    ("named", "if (_namedGame == game) return;", ""),
    ("named", "_namedGame = 0;", ""),
    ("counts_confirmed", "FfaStartRules.ConfirmCounts(_scale, from => FfaLateRules.IsKindS(from, FfaAssembly.Granted));",
     "foreach (var r in _scale) if (FfaLateRules.IsKindS(r.From, FfaAssembly.Granted)) r.Confirmed = true;"),
    ("death_at_load", "if (CallInThrough(g, k)) ScheduleOwnDeath();", ""),
    ("death_at_load", "_lastCallInLevel, mm.currentLevelID);", "_lastCallInLevel, -1);"),
    ("death_at_load", "_callInK = PointK;", ""),
    ("named_twice", "if (now && mm != null", "if (mm != null"),
    ("named_twice", "if (_leftOut.OwnLevelBefore(scene.name)) mm.currentMap.Map.levelID = mm.currentLevelID;", ""),
    ("named_twice", "_leftOut.Clear();", ""),
    ("named_twice", "if (!_mapLoadedSaid)", "if (_mapLoadedSaid)"),
    ("lag_at_load", "EndLagAtLoad(g, k);", ""),
    ("lag_at_load", " && mm.currentLevelID != h.MapId", ""),
    ("lag_said", "if (_lagG == h.G && _lagK == h.K) PublishLag(FfaStartRules.LagGameSaid(h.G, h.K), 0);", ""),
    ("lag_said", "if (PointK == 1 && LagGame > 0) PublishLag(LagGame, 0);", ""),
    ("settle", "if (countHere && now + SettleS < _until) _until = now + SettleS;", "if (countHere) _until = now;"),
]


@pytest.mark.parametrize("name", sorted(CHECKS))
def test_holds(name):
    check, path = CHECKS[name]
    assert check(_src(path)) == []


@pytest.mark.parametrize("name,old,new", MUTANTS)
def test_mutants_fail(name, old, new):
    check, path = CHECKS[name]
    src = _src(path)
    assert old in src, "the mutation has nothing to change"
    assert check(src.replace(old, new)), "the check does not see it"


def test_the_harness_runs_the_suite():
    main = _read(ROOT / "tools" / "client-rules-harness" / "Main.cs")
    proj = _read(ROOT / "tools" / "client-rules-harness" / "client-rules-harness.csproj")
    assert main.count('RunSuite("ffastart"') == 1
    assert proj.count('Include="../../plugin/FfaStartRules.cs"') == 1
    assert proj.count('Include="FfaStartRulesSelfTest.cs"') == 1

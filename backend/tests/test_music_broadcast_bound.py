"""Album files are reachable only under the broadcast condition (lane MUSIC-2B,
fix F1 of review round music2b-r1).

The requirement: no code path reads under the music root, or starts playback
of an album file, unless the broadcast condition holds at that moment - the
broadcast identity AND the BroadcastCustomMusic setting, stated once, in
MusicEngine.BroadcastPredicate(). It holds for every caller, the diagnostics
included. It is built as a bound, and each part of the bound is a rule here:

R1. THE ACCESSOR. MusicAssets hands out the root through one member,
    `Root() => MusicEngine.BroadcastPredicate() ? _musicRoot : null`.
R2. THE READERS. `_musicRoot` is named only in its declaration, in Root(), in
    Initialize and in ClearRoot; every member that reads under the root takes
    it from Root(): TierDir starts from it, TierReady, PathFor and
    TreeEntriesExact return first when it is null, ValidateTierTree takes its
    folder from TierDir.
R3. THE FALL. The `else` of `if (now)` in TickBroadcastEdges (the falling
    edge) calls MusicAssets.ClearRoot (which forgets the root, the resolved
    flag and both readiness caches) and DropPendingAlbumLoads (which ends
    every album request whose open has not run). The `now` it branches on is
    BroadcastPredicate() alone, assigned once.
R4. THE PROBE. MusicStreamProbe.Start refuses first when the condition does
    not hold, and Tick ends a run whose condition has fallen before it pumps
    the request or the playback.
R5. THE TEST SCRIPT. Every step that names album files is in TsAlbumVerbs (the
    multi-tick steps TsBegin lists, openall among them, and album, preview,
    fail, reset); a script holding one is refused at admission and stopped on
    any tick, and each such step at its begin, when the condition does not
    hold; and EnsureClipLoading, the one place an album request is made,
    returns first when it does not. The flag the two TickTestScript guards
    read is shown set (review round music2b-r2, G3): before the admission
    guard it is reset, then a loop over the script's steps sets it true for a
    step TsStepNamesAlbumFiles names, and nothing else writes it; the verb
    that member judges is the step's own, and TsBegin judges the step it
    begins.
R6. ONE DEFINITION. No plugin code names the BroadcastCustomMusic setting
    outside BroadcastPredicate(), but for its declaration and its binding.
R7. THE ENGINE'S PLAYBACK STARTS. An album clip opened earlier stays in memory
    (design D1), so the engine's starts are bound too: ResolveReadyClip (the
    clip EnsureMainPlaying starts) hands out an album clip only under the
    condition; EnterWaiting starts an album current only under it;
    TogglePreview refuses an album preview, StartPreviewOwnership returns
    first, and the preview start in the tick ends the preview, off it.
R8. NO READ IN FLIGHT ONCE IT IS LET GO (review round music2b-r2, G1). Every
    place where a request that reads an album file leaves the variable or the
    list a tick watches is in a site table: of the cancel-first form (the
    request is cancelled, then handed on, then let go) or a named exemption
    whose reason the rule checks (the read is shown finished there). The
    probe's CloseObjects, which every end of a run passes, is the bound for the
    probe; RootFailed, through which every rooted request passes, for the
    engine. The rule counts the places: a new one outside the table is red.
R9. AN EDGE LEAVES NO PENDING PREVIEW (review round music2b-r2, G2).
    RepairAfterBroadcastEdge ends a pending preview as it ends a live one, on
    both edges, and StopPreviewAndRestoreInternal steps the generation and
    clears the pending intent before it returns with no preview live.

Each rule has a planted mutant that must be red for its stated reason alone,
and the tree as it stands is the control. Counts are taken inside a member's
span, never over a whole file.
"""
from __future__ import annotations

import re
import sys
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _cs_structure import cs_block, mask_code, strip_comments_only  # noqa: E402
from test_music_no_network_path import _holder, _members, _norm, _sources  # noqa: E402

# The rules re-read the same large files for every mutant: each pure helper is
# memoised on its (text, signature) arguments, which changes no answer.
mask_code = lru_cache(maxsize=64)(mask_code)
strip_comments_only = lru_cache(maxsize=64)(strip_comments_only)
cs_block = lru_cache(maxsize=512)(cs_block)
_members = lru_cache(maxsize=64)(_members)


def _span_body(masked: str, members, name: str):
    spans = [(o, c) for (n, o, c) in members if n == name]
    return masked[spans[0][0]:spans[0][1]] if len(spans) == 1 else None


def _block_after(text: str, at: int):
    """(open, close_exclusive) of the brace block opening at or after `at`."""
    brace = text.find("{", at)
    if brace < 0:
        return None
    depth = 0
    for i in range(brace, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return brace, i + 1
    return None


# -- R1. the accessor -----------------------------------------------------------

ACCESSOR = "private static string Root()=>MusicEngine.BroadcastPredicate()?_musicRoot:null;"


def r1_problems(src: dict) -> list:
    ma = _norm(mask_code(src.get("MusicAssets.cs", "")))
    got = re.findall(r"private static string Root\(\)=>[^;]*;", ma)
    if got != [ACCESSOR]:
        return ["Root() is not the root under the broadcast condition: %s" % got]
    return []


# -- R2. the readers ------------------------------------------------------------

ROOT_HOLDERS = {"Initialize", "ClearRoot"}
GUARD_FIRST = {"TierReady", "PathFor", "TreeEntriesExact"}


def _first_if_terms(body: str):
    m = re.match(r"\{if\((.*?)\)return[^;]*;", _norm(body))
    return m.group(1).split("||") if m else []


def r2_problems(src: dict) -> list:
    masked = mask_code(src.get("MusicAssets.cs", ""))
    members = _members(masked)
    out = []
    for m in re.finditer(r"\b_musicRoot\b", masked):
        h = _holder(members, m.start())
        if h in ROOT_HOLDERS:
            continue
        ls = masked.rfind("\n", 0, m.start()) + 1
        le = masked.find("\n", m.start())
        line = _norm(masked[ls:le if le >= 0 else len(masked)])
        # The declaration, and the accessor's own line (R1 judges what it says).
        if h is None and (line == "private static string _musicRoot;"
                          or line.startswith("private static string Root()=>")):
            continue
        out.append("_musicRoot is named in %s" % (h or line))
    for r in sorted(GUARD_FIRST):
        body = _span_body(masked, members, r)
        if body is None or "Root()==null" not in _first_if_terms(body):
            out.append("%s does not return first when Root() is null" % r)
    tierdir = _span_body(masked, members, "TierDir")
    if tierdir is None or not _norm(tierdir).startswith("{string root=Root();"):
        out.append("TierDir does not start from Root()")
    vtt = _span_body(masked, members, "ValidateTierTree")
    if vtt is None or "string dir=TierDir(t);" not in _norm(vtt):
        out.append("ValidateTierTree does not take its folder from TierDir")
    return out


# -- R3. the fall ---------------------------------------------------------------

CLEAR_TERMS = ("_musicRoot=null;", "_initialized=false;", "_previews.ReadyCacheValid=false;",
               "_full.ReadyCacheValid=false;")


def r3_problems(src: dict) -> list:
    out = []
    tick = _norm(mask_code(cs_block(src["MusicEngine.cs"], "private static bool TickBroadcastEdges()")))
    at = tick.find("if(now){")
    rising = _block_after(tick, at) if at >= 0 else None
    fall = None
    if rising and tick.startswith("else{", rising[1]):
        fall = _block_after(tick, rising[1])
    if fall is None:
        return ["TickBroadcastEdges has no `else` after `if (now)`"]
    # The `now` the edge branches on is the condition itself (review music2b-r2,
    # G3's sweep: a guard read as text must be shown set from the right source).
    if not tick.startswith("{bool now=BroadcastPredicate();") or len(re.findall(r"\bnow=(?!=)", tick)) != 1:
        out.append("TickBroadcastEdges' `now` is not BroadcastPredicate() alone")
    body = tick[fall[0]:fall[1]]
    if "MusicAssets.ClearRoot();" not in body:
        out.append("the fall does not clear the root")
    if "DropPendingAlbumLoads();" not in body:
        out.append("the fall does not end pending album loads")
    if tick.count("MusicAssets.ClearRoot();") != 1:
        out.append("ClearRoot is called %d times in TickBroadcastEdges" % tick.count("MusicAssets.ClearRoot();"))
    clear = _norm(mask_code(cs_block(src["MusicAssets.cs"], "internal static void ClearRoot()")))
    for t in CLEAR_TERMS:
        if t not in clear:
            out.append("ClearRoot does not set %s" % t)
    drop = _norm(mask_code(cs_block(src["MusicEngine.cs"], "private static void DropPendingAlbumLoads()")))
    for t in ("if(e.Req==null||e.Clip!=null||e.Failed||e.GetContentInvoked)continue;", "req.Abort();",
              "req.Dispose();", "Clips.Remove(e.Key);"):
        if t not in drop:
            out.append("DropPendingAlbumLoads lacks %s" % t)
    return out


# -- R4. the probe --------------------------------------------------------------

def r4_problems(src: dict) -> list:
    out = []
    probe = src["MusicStreamProbe.cs"]
    start = _norm(mask_code(cs_block(probe, "private static void Start(string raw, float now)")))
    head = "{if(!MusicEngine.BroadcastPredicate()){"
    if not start.startswith(head):
        out.append("Start does not refuse first off the broadcast condition")
    else:
        blk = _block_after(start, len(head) - 1)
        if blk is None or not start[blk[0]:blk[1]].endswith("return;}"):
            out.append("Start's refusal does not return")
    tick = _norm(mask_code(cs_block(probe, "internal static void Tick()")))
    g = tick.find("if(!MusicEngine.BroadcastPredicate()){")
    pumps = [tick.find("PumpRequest(now)"), tick.find("PumpPlayback(now)")]
    if g < 0 or any(p < 0 or p < g for p in pumps):
        out.append("Tick pumps a run without the broadcast condition")
    else:
        blk = _block_after(tick, g)
        if blk is None or "Stop(" not in tick[blk[0]:blk[1]] or not tick[blk[0]:blk[1]].endswith("return;}"):
            out.append("Tick does not end the run when the condition falls")
    return out


# -- R5. the test script --------------------------------------------------------

SINGLE_ALBUM_VERBS = {"album", "preview", "fail", "reset"}
TS_FLAG_RESET = "_tsAlbumScript=false;"
TS_FLAG_LOOP = "for(int i=0;i<_tsSteps.Count;i++)"
TS_FLAG_TRUE = "if(TsStepNamesAlbumFiles(_tsSteps[i])){_tsAlbumScript=true;break;}"
# The literals are masked: `(step ?? "")` and `IndexOf(':')` read `(step??)`, `IndexOf()`.
STEP_VERB = ("{string s=(step??).Trim();int colon=s.IndexOf();"
             "string name=(colon<0?s:s.Substring(0,colon)).Trim().ToLowerInvariant();")


def r5_problems(src: dict) -> list:
    out = []
    eng = src["MusicEngine.cs"]
    kept = strip_comments_only(eng)
    m = re.search(r"TsAlbumVerbs\s*=\s*new\s+HashSet<string>\([^)]*\)\s*\{([^}]*)\}", kept)
    verbs = set(re.findall(r'"([\w-]+)"', m.group(1))) if m else set()
    begin = strip_comments_only(cs_block(eng, "private static void TsBegin()"))
    multi = set()
    for g in re.finditer(r'((?:case\s+"[\w-]+"\s*:\s*)+)return\s*;', begin):
        multi |= set(re.findall(r'"([\w-]+)"', g.group(1)))
    if "openall" not in multi:
        out.append("TsBegin lists no multi-tick openall step")
    for v in sorted((multi | SINGLE_ALBUM_VERBS) - verbs):
        out.append("%s is not an album verb" % v)
    names = _norm(mask_code(cs_block(eng, "private static bool TsStepNamesAlbumFiles(string step)")))
    if "if(TsAlbumVerbs.Contains(name))return true;" not in names:
        out.append("TsStepNamesAlbumFiles does not read TsAlbumVerbs")
    sn = _norm(mask_code(cs_block(eng, "private static bool TsStepNamesAlbumFiles(string step)")))
    if (not sn.startswith(STEP_VERB) or len(re.findall(r"\bname=(?!=)", sn)) != 1
            or len(re.findall(r"(?<![\w.])s=(?!=)", sn)) != 1):
        out.append("TsStepNamesAlbumFiles' `name` is not the verb of the step it is given")
    tick = _norm(mask_code(cs_block(eng, "internal static void TickTestScript()")))
    adm = tick.find("if(_tsAlbumScript&&!BroadcastPredicate()){")
    if adm < 0 or adm > tick.find("TsBegin();"):
        out.append("TickTestScript admits an album script off the condition")
    # The flag the two guards read is set, from the script's own steps, before
    # the admission guard (review music2b-r2, G3): reset, loop, true.
    reset, loop = tick.find(TS_FLAG_RESET), tick.find(TS_FLAG_LOOP)
    if reset < 0 or (loop >= 0 and reset > loop):
        out.append("TickTestScript does not reset the album-script flag before the loop over the steps")
    if loop < 0 or loop > adm:
        out.append("TickTestScript does not loop over the script's steps before the admission guard")
    if TS_FLAG_TRUE not in tick or (loop >= 0 and not tick.startswith(TS_FLAG_TRUE, loop + len(TS_FLAG_LOOP))):
        out.append("TickTestScript's loop does not set the album-script flag for a step that names album files")
    masked = mask_code(eng)
    members = _members(masked)
    writers = sorted(_holder(members, m.start()) or "" for m in re.finditer(r"\b_tsAlbumScript\s*=(?!=)", masked))
    if writers != ["TickTestScript", "TickTestScript"]:
        out.append("_tsAlbumScript is written other than by TickTestScript's reset and loop: %s" % writers)
    run = tick.find("if(_tsAlbumScript&&!BroadcastPredicate()){TsStopForPredicate();return;}")
    if run < 0 or run > tick.find("TsRun();"):
        out.append("TickTestScript runs an album step off the condition")
    tb = _norm(mask_code(cs_block(eng, "private static void TsBegin()")))
    g = tb.find("if(TsStepNamesAlbumFiles(step)&&!BroadcastPredicate()){TsStopForPredicate();return;}")
    if g < 0 or g > tb.find("switch("):
        out.append("TsBegin starts an album step off the condition")
    if not tb.startswith("{string step=_tsSteps[_tsIdx];") or len(re.findall(r"\bstep=(?!=)", tb)) != 1:
        out.append("TsBegin's guard does not judge the step it begins")
    ecl = _norm(mask_code(cs_block(eng, "private static void EnsureClipLoading(string key, string path, bool selfTest = false)")))
    if not ecl.startswith("{if(!BroadcastPredicate())return;"):
        out.append("EnsureClipLoading does not return first off the condition")
    return out


# -- R6. one definition ---------------------------------------------------------

PREDICATE = ("{try{return BroadcastMode.IsBroadcastIdentity&&Plugin.BroadcastCustomMusic!=null"
             "&&Plugin.BroadcastCustomMusic.Value;}catch{return false;}}")


def r6_problems(src: dict) -> list:
    out = []
    for name in sorted(src):
        masked = mask_code(src[name])
        if "BroadcastCustomMusic" not in masked:
            continue
        members = _members(masked)
        for m in re.finditer(r"\bBroadcastCustomMusic\b", masked):
            h = _holder(members, m.start())
            if name == "MusicEngine.cs" and h == "BroadcastPredicate":
                continue
            # Client fold 2: the settings-row drive (ask item 10) lifts the option for a
            # scenario and puts it back (a write and its read-back). It takes the
            # condition from BroadcastPredicate; a line here that restates the
            # identity is still a second statement of the condition.
            if name == "NativeUI.SettingsDrive.cs" and h in ("DrvLiftBroadcastMusic", "DrvRestoreBroadcastMusic"):
                ls = masked.rfind("\n", 0, m.start()) + 1
                if "IsBroadcastIdentity" not in masked[ls:masked.find("\n", m.start())]:
                    continue
            if name == "Plugin.cs":
                ls = masked.rfind("\n", 0, m.start()) + 1
                line = _norm(masked[ls:masked.find("\n", m.start())])
                if h is None and line.startswith("internal static ConfigEntry<bool>BroadcastCustomMusic;"):
                    continue
                if re.match(r"\s*=\s*Config\s*\.\s*Bind\s*\(", masked[m.end():m.end() + 40]):
                    continue
            out.append("%s.%s names BroadcastCustomMusic" % (name, h))
    pred = _norm(mask_code(cs_block(src["MusicEngine.cs"], "internal static bool BroadcastPredicate()")))
    if pred != PREDICATE:
        out.append("BroadcastPredicate is not the broadcast identity AND BroadcastCustomMusic: %s" % pred)
    return out


# -- R7. the engine's playback starts -------------------------------------------

def r7_problems(src: dict) -> list:
    out = []
    eng = src["MusicEngine.cs"]
    rrc = _norm(mask_code(cs_block(eng, "private static AudioClip ResolveReadyClip(TrackRef t)")))
    g, use = rrc.find("if(!BroadcastPredicate())return null;"), rrc.find("Clips.TryGetValue(")
    if g < 0 or use < 0 or g > use:
        out.append("ResolveReadyClip hands out an album clip off the condition")
    ew = _norm(mask_code(cs_block(eng, "private static void EnterWaiting(string why)")))
    g = ew.find("if(!IsVanillaSku(s.current.Value.Sku)&&!BroadcastPredicate())return;")
    if g < 0 or g > ew.find(".Play();"):
        out.append("EnterWaiting starts an album current off the condition")
    spo = _norm(mask_code(cs_block(eng, "private static void StartPreviewOwnership(TrackRef t)")))
    if not spo.startswith("{if(!BroadcastPredicate())return;"):
        out.append("StartPreviewOwnership does not return first off the condition")
    tp = _norm(mask_code(cs_block(eng, "internal static void TogglePreview(string albumSku, int trackIdx)")))
    g = tp.find("if(!BroadcastPredicate()){")
    if g < 0 or g > tp.find("Clips.TryGetValue("):
        out.append("TogglePreview admits an album preview off the condition")
    tick = _norm(mask_code(cs_block(eng, "private static void TickPlayback(float rt)")))
    g = tick.find("if(!BroadcastPredicate()){StopPreviewAndRestoreInternal(")
    if g < 0 or g > tick.find("p.clip=e.Clip;"):
        out.append("the tick starts a preview off the condition")
    return out


# -- R8. no album read stays in flight once it is let go -------------------------

# The stream probe's tick watches `_req`. Every place that clears it, by the
# member that holds it, with its form: "cancel-first" (the request is cancelled,
# then handed on to the retained store, then cleared) or "done" (an exemption:
# the read is shown finished before the place, so nothing is in flight).
PROBE_REQ_SITES = {
    "CloseObjects": "cancel-first",   # every end of a run passes here: the bound
    "BeginOpen": "cancel-first",      # an allocation or a send that threw: retained on the key's record
    "PumpRequest": "done",            # the member returns above while !_req.isDone
}

# The engine's ticks watch the ClipEntry list (Clips). Every place where a
# request leaves its entry ("leaves": `.Req = null;`) or joins the rooted list
# ("rooted": RootedFailed.Add), by member and kind.
ENGINE_REQ_SITES = {
    ("RootFailed", "leaves"): "cancel-first",             # cancelled before it is rooted
    ("RootFailed", "rooted"): "cancel-first",
    ("DropPendingAlbumLoads", "leaves"): "cancel-first",  # cancelled before its dispose
    ("FailBeforeOpen", "leaves"): "done",                 # called only for a finished read (a transport or HTTP result)
}

ROOT_CANCEL = "if(req!=null&&!e.GetContentInvoked){try{req.Abort();}catch{}}"
DROP_CANCEL = "var req=e.Req;e.Req=null;e.Downloaded=false;try{req.Abort();}catch{}try{req.Dispose();}"
FAIL_BEFORE_OPEN_CALL = ("if(!e.ReadThrew&&!e.GetContentInvoked&&(result==UnityWebRequest.Result.ConnectionError"
                         "||result==UnityWebRequest.Result.ProtocolError))FailBeforeOpen(e);")


def _enclosing_open(text: str, at: int) -> int:
    depth = 0
    for i in range(at - 1, -1, -1):
        if text[i] == "}":
            depth += 1
        elif text[i] == "{":
            if depth == 0:
                return i
            depth -= 1
    return 0


def _sites(masked: str, members, raw: str, normed: str):
    """[(holder, normalised body or None, position in it)] for every match of
    `raw` in the masked file; the positions are those of `normed` in the
    holder's normalised body, in order."""
    by = {}
    for m in re.finditer(raw, masked):
        h = _holder(members, m.start())
        by[h] = by.get(h, 0) + 1
    out = []
    for h in sorted(by, key=lambda x: x or ""):
        body = _span_body(masked, members, h) if h else None
        if body is None:
            out.extend((h, None, -1) for _ in range(by[h]))
            continue
        body = _norm(body)
        out.extend((h, body, m.start()) for m in re.finditer(normed, body))
    return out


def _probe_cancel_first(body: str, at: int):
    seg = body[_enclosing_open(body, at):at]
    hands = [m.start() for m in re.finditer(r"RetainOpen\(_req,|=_req;", seg)]
    if not hands:
        return "the request leaves `_req` without being retained"
    a = seg.rfind("_req.Abort();")
    if a < 0:
        return "no cancellation before the request is handed on"
    if a > hands[-1]:
        return "the request is cancelled after it is handed on"
    return None


def _probe_done(body: str, at: int):
    g = body.find("if(!_req.isDone){")
    blk = _block_after(body, g) if g >= 0 else None
    if blk is None or not body[blk[0]:blk[1]].endswith("return;}") or blk[1] > at:
        return "the read is not shown finished: no `if (!_req.isDone) {... return;}` before the place"
    return None


def r8_problems(src: dict) -> list:
    out = []
    # The probe.
    masked = mask_code(src["MusicStreamProbe.cs"])
    members = _members(masked)
    seen = {}
    for h, body, at in _sites(masked, members, r"\b_req\s*=\s*null\s*;", r"\b_req=null;"):
        seen[h] = seen.get(h, 0) + 1
        if body is None:
            out.append("MusicStreamProbe.%s: clears `_req` where no single member span holds it" % h)
            continue
        kind = PROBE_REQ_SITES.get(h)
        why = _probe_done(body, at) if kind == "done" else _probe_cancel_first(body, at)
        if kind is None:
            out.append("MusicStreamProbe.%s: clears `_req` outside the site table: %s"
                       % (h, why or "cancel-first; the table needs its row"))
        elif why:
            out.append("MusicStreamProbe.%s: %s" % (h, why))
    for h in sorted(PROBE_REQ_SITES):
        if seen.get(h, 0) != 1:
            out.append("MusicStreamProbe.%s: the site table's place is found %d times" % (h, seen.get(h, 0)))
    # The engine.
    eng = src["MusicEngine.cs"]
    masked = mask_code(eng)
    members = _members(masked)
    seen = {}
    for kind, raw, normed in (("leaves", r"\.\s*Req\s*=\s*null\s*;", r"\.Req=null;"),
                              ("rooted", r"\bRootedFailed\s*\.\s*Add\s*\(", r"\bRootedFailed\.Add\(")):
        for h, body, at in _sites(masked, members, raw, normed):
            seen[(h, kind)] = seen.get((h, kind), 0) + 1
            if (h, kind) not in ENGINE_REQ_SITES:
                out.append("MusicEngine.%s: a request %s outside the site table"
                           % (h, "leaves its entry" if kind == "leaves" else "is rooted"))
    for key in sorted(ENGINE_REQ_SITES):
        if seen.get(key, 0) != 1:
            out.append("MusicEngine.%s: the site table's %s place is found %d times" % (key[0], key[1], seen.get(key, 0)))
    rf = _span_body(masked, members, "RootFailed")
    rf = _norm(rf) if rf else ""
    c, add, clr = rf.find(ROOT_CANCEL), rf.find("RootedFailed.Add("), rf.find("e.Req=null;")
    if c < 0:
        out.append("MusicEngine.RootFailed: a request whose open never ran is rooted without being cancelled first")
    elif c > add or c > clr:
        out.append("MusicEngine.RootFailed: the request is cancelled after it leaves its entry")
    dp = _span_body(masked, members, "DropPendingAlbumLoads")
    dp = _norm(dp) if dp else ""
    if DROP_CANCEL not in dp or "if(e.ReadThrew){RootFailed(e,e.Req,null," not in dp:
        out.append("MusicEngine.DropPendingAlbumLoads: a pending request is not cancelled before its dispose,"
                   " or not rooted through RootFailed")
    # Its declaration lies in no member span (""); its one call is PollClipLoads'.
    calls = sorted(_holder(members, m.start()) or "" for m in re.finditer(r"\bFailBeforeOpen\s*\(", masked))
    poll = _span_body(masked, members, "PollClipLoads")
    poll = _norm(poll) if poll else ""
    done, failed = poll.find("if(!done)continue;"), poll.find("(failed??(failed=new List<ClipEntry>())).Add(e);")
    fbo = _span_body(masked, members, "FailBeforeOpen")
    if (calls != ["", "PollClipLoads"] or FAIL_BEFORE_OPEN_CALL not in poll or done < 0 or failed < done
            or not _norm(fbo or "").startswith("{if(e.ReadThrew||e.GetContentInvoked){RootFailed(")):
        out.append("MusicEngine.FailBeforeOpen: its exemption does not hold (called other than for a finished"
                   " read with a transport or HTTP result): %s" % calls)
    return out


# -- R9. an edge leaves no pending preview --------------------------------------

EDGE_PREVIEW = ("if(s.previewTrack.HasValue||s.previewPending.HasValue)StopPreviewAndRestoreInternal(rising?:);"
                "else s.previewGen++;")


def r9_problems(src: dict) -> list:
    out = []
    eng = src["MusicEngine.cs"]
    rep = _norm(mask_code(cs_block(eng, "private static void RepairAfterBroadcastEdge(bool rising)")))
    at = rep.find(EDGE_PREVIEW)
    if rep.count(EDGE_PREVIEW) != 1 or at > rep.find("EnsureQueueCurrent();"):
        out.append("RepairAfterBroadcastEdge leaves a pending preview standing at an edge")
    spr = _norm(mask_code(cs_block(eng, "private static void StopPreviewAndRestoreInternal(string why)")))
    early = spr.find("if(!s.previewTrack.HasValue)return;")
    gen = spr.find("s.previewGen++;")
    clr = spr.find("if(s.previewPending.HasValue){s.previewPending=null;")
    if min(early, gen, clr) < 0 or gen > early or clr > early:
        out.append("StopPreviewAndRestoreInternal does not step the generation and clear a pending preview"
                   " before it returns with none live")
    return out


def _all(src):
    return {"R1": r1_problems(src), "R2": r2_problems(src), "R3": r3_problems(src),
            "R4": r4_problems(src), "R5": r5_problems(src), "R6": r6_problems(src),
            "R7": r7_problems(src), "R8": r8_problems(src), "R9": r9_problems(src)}


# -- the rules on the tree ------------------------------------------------------

def test_r1_the_root_is_handed_out_only_under_the_condition():
    assert r1_problems(_sources()) == []


def test_r2_every_reader_takes_the_root_from_the_accessor():
    assert r2_problems(_sources()) == []


def test_r3_the_fall_clears_the_root_and_ends_pending_loads():
    assert r3_problems(_sources()) == []


def test_r4_the_probe_starts_and_runs_only_under_the_condition():
    assert r4_problems(_sources()) == []


def test_r5_album_script_steps_start_only_under_the_condition():
    assert r5_problems(_sources()) == []


def test_r6_the_condition_is_stated_once():
    assert r6_problems(_sources()) == []


def test_r7_the_engine_starts_album_playback_only_under_the_condition():
    assert r7_problems(_sources()) == []


def test_r8_no_album_read_stays_in_flight_once_it_is_let_go():
    assert r8_problems(_sources()) == []


def test_r9_an_edge_leaves_no_pending_preview():
    assert r9_problems(_sources()) == []


# -- mutants: each red for its stated reason alone ------------------------------

def _plant(name, old, new, src=None):
    src = dict(src or _sources())
    text = src[name]
    nl = "\r\n" if "\r\n" in text else "\n"
    old, new = old.replace("\n", nl), new.replace("\n", nl)
    assert text.count(old) == 1, (name, old)
    src[name] = text.replace(old, new, 1)
    return src


def _only(src, rule, expected):
    got = _all(src)
    assert got[rule] == expected, got[rule]
    assert all(v == [] for k, v in got.items() if k != rule), got


def test_mutant_1_the_accessor_without_the_condition_is_red():
    src = _plant("MusicAssets.cs",
                 "private static string Root() => MusicEngine.BroadcastPredicate() ? _musicRoot : null;",
                 "private static string Root() => _musicRoot;")
    _only(src, "R1", ["Root() is not the root under the broadcast condition: "
                      "['private static string Root()=>_musicRoot;']"])


def test_mutant_2_a_reader_naming_the_root_directly_is_red():
    src = _plant("MusicAssets.cs", "if (Root() == null) return false;\n            var s = St(t);",
                 "if (_musicRoot == null) return false;\n            var s = St(t);")
    _only(src, "R2", ["_musicRoot is named in TierReady", "TierReady does not return first when Root() is null"])


def test_mutant_2b_the_drive_restating_the_condition_is_red():
    """Control of the client fold's admission of the settings drive: its lift
    restating the identity instead of asking BroadcastPredicate is red."""
    src = _plant("NativeUI.SettingsDrive.cs", "if (!MusicEngine.BroadcastPredicate()) return false;",
                 "if (!(BroadcastMode.IsBroadcastIdentity && Plugin.BroadcastCustomMusic != null"
                 " && Plugin.BroadcastCustomMusic.Value)) return false;")
    _only(src, "R6", ["NativeUI.SettingsDrive.cs.DrvLiftBroadcastMusic names BroadcastCustomMusic"] * 2)


def test_mutant_3_the_fall_without_the_clear_is_red():
    src = _plant("MusicEngine.cs", "try { MusicAssets.ClearRoot(); } catch { }\n", "")
    _only(src, "R3", ["the fall does not clear the root", "ClearRoot is called 0 times in TickBroadcastEdges"])


def test_mutant_4_the_probe_start_without_the_condition_is_red():
    src = _plant("MusicStreamProbe.cs",
                 "            if (!MusicEngine.BroadcastPredicate())\n            {\n"
                 "                MusicEngine.SafeLog(BepInEx.Logging.LogLevel.Info, \"[MUSIC-PROBE] refused: the stream probe plays album files,"
                 " which are read only on the broadcast seat with BroadcastCustomMusic on\");\n"
                 "                return;\n            }\n", "")
    _only(src, "R4", ["Start does not refuse first off the broadcast condition"])


def test_mutant_5_openall_without_the_condition_is_red():
    src = _plant("MusicEngine.cs", '"s6", "s6neg", "openall",', '"s6", "s6neg",')
    _only(src, "R5", ["openall is not an album verb"])


_TS_LOOP = ("                for (int i = 0; i < _tsSteps.Count; i++)\n"
            "                    if (TsStepNamesAlbumFiles(_tsSteps[i])) { _tsAlbumScript = true; break; }\n")


def test_mutant_5a_the_album_script_flag_never_set_true_is_red():
    src = _plant("MusicEngine.cs", "{ _tsAlbumScript = true; break; }", "{ _tsAlbumScript = false; break; }")
    _only(src, "R5", ["TickTestScript's loop does not set the album-script flag for a step that names album files"])


def test_mutant_5b_the_loop_over_the_steps_negated_is_red():
    src = _plant("MusicEngine.cs", _TS_LOOP, _TS_LOOP.replace("i < _tsSteps.Count", "!(i < _tsSteps.Count)"))
    _only(src, "R5", ["TickTestScript does not loop over the script's steps before the admission guard"])


def test_mutant_5c_the_reset_moved_behind_the_loop_is_red():
    src = _plant("MusicEngine.cs", "                _tsAlbumScript = false;\n" + _TS_LOOP,
                 _TS_LOOP + "                _tsAlbumScript = false;\n")
    _only(src, "R5", ["TickTestScript does not reset the album-script flag before the loop over the steps"])


def test_mutant_5d_the_step_verb_from_another_source_is_red():
    src = _plant("MusicEngine.cs", "string name = (colon < 0 ? s : s.Substring(0, colon)).Trim().ToLowerInvariant();",
                 "string name = \"\";")
    _only(src, "R5", ["TsStepNamesAlbumFiles' `name` is not the verb of the step it is given"])


def test_mutant_5e_tsbegin_judging_another_step_is_red():
    src = _plant("MusicEngine.cs", "string step = _tsSteps[_tsIdx];", "string step = _tsArg;")
    _only(src, "R5", ["TsBegin's guard does not judge the step it begins"])


def test_mutant_3a_the_edge_reading_another_source_is_red():
    src = _plant("MusicEngine.cs", "bool now = BroadcastPredicate();", "bool now = BroadcastMode.IsBroadcastIdentity;")
    _only(src, "R3", ["TickBroadcastEdges' `now` is not BroadcastPredicate() alone"])


def test_mutant_6_a_second_statement_of_the_condition_is_red():
    src = _plant("MusicEntitlements.cs",
                 "if (MusicEngine.BroadcastPredicate() && MusicCatalog.Get(albumSku) != null)",
                 "if (BroadcastMode.IsBroadcastIdentity && Plugin.BroadcastCustomMusic != null"
                 " && Plugin.BroadcastCustomMusic.Value && MusicCatalog.Get(albumSku) != null)")
    _only(src, "R6", ["MusicEntitlements.cs.Owns names BroadcastCustomMusic",
                      "MusicEntitlements.cs.Owns names BroadcastCustomMusic"])


def test_mutant_7_a_resident_album_clip_handed_out_off_the_condition_is_red():
    src = _plant("MusicEngine.cs", "            if (!BroadcastPredicate()) return null;\n"
                 "            return Clips.TryGetValue(t.ToString(), out var e) ? e.Clip : null;",
                 "            return Clips.TryGetValue(t.ToString(), out var e) ? e.Clip : null;")
    _only(src, "R7", ["ResolveReadyClip hands out an album clip off the condition"])


_CLOSE_CANCEL = "if (_req != null) { try { _req.Abort(); } catch { } RetainOpen(_req, null); _req = null; }"


def test_mutant_8a_closeobjects_without_the_cancellation_is_red():
    src = _plant("MusicStreamProbe.cs", _CLOSE_CANCEL, "if (_req != null) { RetainOpen(_req, null); _req = null; }")
    _only(src, "R8", ["MusicStreamProbe.CloseObjects: no cancellation before the request is handed on"])


def test_mutant_8b_closeobjects_cancelling_behind_the_retain_is_red():
    src = _plant("MusicStreamProbe.cs", _CLOSE_CANCEL,
                 "if (_req != null) { RetainOpen(_req, null); try { _req.Abort(); } catch { } _req = null; }")
    _only(src, "R8", ["MusicStreamProbe.CloseObjects: the request is cancelled after it is handed on"])


def test_mutant_8c_a_new_place_clearing_req_without_cancelling_is_red():
    src = _plant("MusicStreamProbe.cs", "                    Stop(\"broadcast-predicate-off\");\n",
                 "                    RetainOpen(_req, null); _req = null;\n"
                 "                    Stop(\"broadcast-predicate-off\");\n")
    _only(src, "R8", ["MusicStreamProbe.Tick: clears `_req` outside the site table: "
                      "no cancellation before the request is handed on"])


def test_mutant_8d_rootfailed_without_the_cancellation_is_red():
    src = _plant("MusicEngine.cs", "            if (req != null && !e.GetContentInvoked) { try { req.Abort(); } catch { } }\n", "")
    _only(src, "R8", ["MusicEngine.RootFailed: a request whose open never ran is rooted without being cancelled first"])


def test_mutant_8e_a_new_engine_place_letting_a_request_go_is_red():
    src = _plant("MusicEngine.cs", "if (e.GetContentInvoked || e.Req != null || e.Clip != null) return;",
                 "if (e.GetContentInvoked || e.Clip != null) return; e.Req = null;")
    _only(src, "R8", ["MusicEngine.ClearTombstone: a request leaves its entry outside the site table"])


def test_mutant_9_the_edge_ending_a_live_preview_alone_is_red():
    src = _plant("MusicEngine.cs", "if (s.previewTrack.HasValue || s.previewPending.HasValue) StopPreviewAndRestoreInternal(",
                 "if (s.previewTrack.HasValue) StopPreviewAndRestoreInternal(")
    _only(src, "R9", ["RepairAfterBroadcastEdge leaves a pending preview standing at an edge"])


def test_control_the_tree_as_it_stands_is_green():
    assert _all(_sources()) == {"R1": [], "R2": [], "R3": [], "R4": [], "R5": [], "R6": [], "R7": [], "R8": [],
                                "R9": []}

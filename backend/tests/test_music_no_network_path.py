"""The client holds no network path for music, and its local album folder is
read only on the broadcast seat and never changed (lane MUSIC-2B).

The custom albums were withdrawn after community feedback; every purchase
was refunded in full. The public release that held the album files is gone.
What stays: the broadcast seat (its identity with BroadcastCustomMusic on)
plays album files ALREADY on its disk, validated against the compiled
manifest; every other client never resolves or reads that folder.

The rules, each a function over the plugin's C# source so that a planted
violation of each kind is shown to fail it (the controls at the end):

A. NO REQUEST FOR A MUSIC FILE.
   A0. No plugin source holds the music release's address, the retired build
       marker, or the album archives' names (code and string literals;
       comments do not count), and MusicAssets.cs names no network type.
   A1. Every network-request construction in the plugin, in both builds, is
       the set test_ban_lock_census.py derives (its own census refuses every
       hiding place: aliases, reflection, interpolations). A construction is
       a MUSIC construction when its file is a Music*.cs file or its method
       names a music source (MusicAssets, MusicCatalog, MusicTier,
       MusicTrackDef, OggFile, PreviewFile, OGGVORBIS, ".ogg"). Every music
       construction stands in LOCAL_FILE_LOADS, and nowhere else.
   A2. Each LOCAL_FILE_LOADS method builds only
       UnityWebRequestMultimedia.GetAudioClip(url, ...), assigns `url` only as
       `new Uri(path).AbsoluteUri` or `"file:///" + path...`, holds no
       "http" literal, and its `path` is the method's parameter
       (EnsureClipLoading) or the result of MusicAssets.PathFor (BeginOpen).
   A3. Every value passed as EnsureClipLoading's path is assigned only from
       MusicAssets.PathFor (or null), directly or through the one list the
       self-test fills; and PathFor returns only null or
       Path.Combine(TierDir(...), name) under the root Initialize builds from
       the plugin DLL's own folder, which TierDir reaches only through Root(). So every audio request is a file: URL of a
       file beside the plugin.

B. THE FOLDER IS RESOLVED ONLY ON THE BROADCAST'S PATH.
   B1. `_musicRoot` is written only in MusicAssets.Initialize, and set to null
       in MusicAssets.ClearRoot (the predicate's fall).
   B2. MusicAssets.Initialize is called exactly once in the plugin: inside the
       `if (now)` block of MusicEngine.TickBroadcastEdges, where
       `now = BroadcastPredicate()`, and BroadcastPredicate is exactly the
       broadcast identity AND BroadcastCustomMusic on. By span: the edge guard
       is exactly `if (now == _lastBroadcastPredicate)` and returns, the one
       `if (now)` block lies after it, and every Initialize and TierReady call
       in that member lies inside the block.
   B3. In MusicAssets.cs every member that touches the file system is private
       and reachable only from TierReady or PathFor, each of which returns
       before anything else while Root() is null; Initialize touches no file.
       So off the broadcast predicate (Root() answers null; the bound itself
       is test_music_broadcast_bound.py) no reader of PathFor, TierReady or
       the manifest reads disk.

C. NOTHING UNDER THE FOLDER IS WRITTEN, MOVED OR DELETED.
   C1. MusicAssets.cs calls only the file-system READS in READ_CALLS; any
       other File/Directory/FileInfo/stream member is a finding.
   C2. No other plugin file builds a path with a "music" segment: the folder's
       name appears in a Path.Combine only in MusicAssets.Initialize.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _cs_structure import cs_block, mask_code, strip_comments_only  # noqa: E402
from test_ban_lock_census import census  # noqa: E402

PLUGIN = Path(__file__).resolve().parents[2] / "plugin"
BUILDS = (frozenset(), frozenset({"THUNDERSTORE"}))


def _sources():
    return {p.name: p.read_text(encoding="utf-8") for p in sorted(PLUGIN.glob("*.cs"))}


def _norm(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return re.sub(r" ?([^\w ]) ?", r"\1", text)


_DECL = re.compile(
    r"(?:(?:private|internal|public|protected|static|override|sealed)\s+)+"
    r"[\w<>\[\],.?\s]+?\s+(\w+)\s*\([^;{}]*\)\s*\{")


def _members(masked: str):
    """(name, open_brace, close_exclusive) for every block-bodied method."""
    out = []
    for m in _DECL.finditer(masked):
        brace = m.end() - 1
        depth = 0
        for i in range(brace, len(masked)):
            if masked[i] == "{":
                depth += 1
            elif masked[i] == "}":
                depth -= 1
                if depth == 0:
                    out.append((m.group(1), brace, i + 1))
                    break
    return out


def _holder(members, at):
    inner = [(n, o, c) for (n, o, c) in members if o < at < c]
    return max(inner, key=lambda t: t[1])[0] if inner else None


# -- A. no request for a music file -------------------------------------------

FORBIDDEN_TEXT = ("releases/download/music-", "SCR_MUSIC_REVISION", "music-previews.zip", "music.zip")
NET_TYPE = re.compile(r"\bSystem\.Net\b|\b(?:Http|Ftp|File)?WebRequest\b|\bWebClient\b|\bHttpClient\b"
                      r"|\bUnityWebRequest\w*\b|\bWebResponse\b|\bHttpWebResponse\b")
MUSIC_SOURCE = re.compile(r"\bMusicAssets\b|\bMusicCatalog\b|\bMusicTier\b|\bMusicTrackDef\b"
                          r"|\bOggFile\b|\bPreviewFile\b|\bOGGVORBIS\b|\.ogg\b", re.I)
LOCAL_FILE_LOADS = {
    ("MusicEngine.cs", "EnsureClipLoading"): "path",        # the method's parameter
    ("MusicStreamProbe.cs", "BeginOpen"): "MusicAssets.PathFor",
}
GET_AUDIO_CLIP = re.compile(r"\bUnityWebRequestMultimedia\s*\.\s*GetAudioClip\s*\(\s*(\w+)\s*,")
CONSTRUCTION_ANY = re.compile(
    r"\bUnityWebRequest(?:Texture|Multimedia|AssetBundle)?\s*\.\s*\w+\s*\(|\bnew\s+(?:\w+\s*\.\s*)*"
    r"(?:UnityWebRequest|WebClient|HttpClient|WWW)\s*\(|\bWebRequest\s*\.\s*Create")


def a0_problems(sources: dict) -> list:
    out = []
    for name, src in sources.items():
        for defined in BUILDS:
            kept, _ = _view(src, defined, members=False)
            for needle in FORBIDDEN_TEXT:
                if needle in kept:
                    out.append("%s holds %r" % (name, needle))
    assets = sources.get("MusicAssets.cs")
    if assets is None:
        return out + ["MusicAssets.cs is missing"]
    for defined in BUILDS:
        m = NET_TYPE.search(strip_comments_only(assets, defined))
        if m:
            out.append("MusicAssets.cs names a network type: %s" % m.group(0))
    return sorted(set(out))


_KEPT, _MEMBERS, _CENSUS = {}, {}, {}


def _cached(cache, key, src, make):
    got = cache.get(key)
    if got is None or got[0] != src:
        got = (src, make())
        cache[key] = got
    return got[1]


def _view(src: str, defined: frozenset, members: bool = True):
    """(kept, members) once per (text, symbols); the same text gives the same
    answer, so the planted controls only pay for the file they change."""
    key = (hash(src), len(src), defined)
    kept = _cached(_KEPT, key, src, lambda: strip_comments_only(src, defined))
    if not members:
        return kept, None
    return kept, _cached(_MEMBERS, key, src, lambda: _members(mask_code(src, defined)))


def _census(sources: dict, defined: frozenset):
    key = (defined, tuple(sorted((n, hash(s), len(s)) for n, s in sources.items())))
    got = _CENSUS.get(key)
    if got is None or got[0] != sources:
        got = (dict(sources), census(sources, defined))
        _CENSUS[key] = got
    return got[1]


def _music_constructions(sources: dict):
    """{(file, method)} of every census construction that touches music."""
    hits = set()
    for defined in BUILDS:
        found, _ = _census(sources, defined)
        for (name, meth) in found:
            src = sources[name]
            kept, members = _view(src, defined)
            spans = [(o, c) for (n, o, c) in members if n == meth]
            body = "".join(kept[o:c] for (o, c) in spans)
            if name.startswith("Music") or MUSIC_SOURCE.search(body):
                hits.add((name, meth))
    return hits


def a1_problems(sources: dict) -> list:
    return ["a music request is built in %s.%s, which is not a local file load" % k
            for k in sorted(_music_constructions(sources) - set(LOCAL_FILE_LOADS))]


def a2_problems(sources: dict) -> list:
    out = []
    for (name, meth), path_src in LOCAL_FILE_LOADS.items():
        src = sources.get(name)
        if src is None:
            out.append("%s is missing" % name)
            continue
        masked = mask_code(src)
        kept = strip_comments_only(src)
        spans = [(o, c) for (n, o, c) in _members(masked) if n == meth]
        if len(spans) != 1:
            out.append("%s.%s: %d bodies" % (name, meth, len(spans)))
            continue
        o, c = spans[0]
        body, lits = masked[o:c], kept[o:c]
        builds = list(CONSTRUCTION_ANY.finditer(body))
        clips = list(GET_AUDIO_CLIP.finditer(body))
        if len(builds) != 1 or len(clips) != 1 or builds[0].start() != clips[0].start():
            out.append("%s.%s: builds something other than one GetAudioClip" % (name, meth))
            continue
        var = clips[0].group(1)
        assigns = [_norm(a) for a in re.findall(r"\b%s\s*=(?!=)\s*([^;]*);" % re.escape(var), lits)]
        allowed = {'new Uri(path).AbsoluteUri','"file:///"+path.Replace(\'\\\\\',\'/\')'}
        if not assigns or any(a not in allowed for a in assigns):
            out.append("%s.%s: the url is assigned other than from the local path: %s" % (name, meth, assigns))
        if re.search(r'"https?:', lits, re.I):
            out.append("%s.%s: holds an http literal" % (name, meth))
        if path_src == "path":
            if not re.search(r"\b%s\s*\(\s*string\s+key\s*,\s*string\s+path\b" % re.escape(meth), masked):
                out.append("%s.%s: path is not its parameter" % (name, meth))
            if re.search(r"\bpath\s*=(?!=)", body):
                out.append("%s.%s: reassigns its path" % (name, meth))
        else:
            got = [_norm(a) for a in re.findall(r"\bpath\s*=(?!=)\s*([^;]*);", body)]
            if not got or any(not a.startswith("MusicAssets.PathFor(") for a in got):
                out.append("%s.%s: path is not MusicAssets.PathFor: %s" % (name, meth, got))
    return out


def _assigned_from_pathfor(body: str, var: str) -> bool:
    """Every assignment of `var` in `body` is MusicAssets.PathFor(...), a
    conditional whose path arm is MusicAssets.PathFor(...) and other arm null,
    or null."""
    # A declaration list (`string full = null, prev = null;`) ends an
    # initialiser at its comma; the allowed forms hold no comma of their own.
    got = [_norm(a) for a in re.findall(r"\b%s\s*=(?!=)\s*([^;,]*?)(?:;|,|\)\s*;)" % re.escape(var), body)]
    if not got:
        return False
    for a in got:
        a = a.rstrip(")") if a.count("(") < a.count(")") else a
        if a == "null" or a.startswith("MusicAssets.PathFor("):
            continue
        m = re.fullmatch(r"[^?]+\?(MusicAssets\.PathFor\(.*\)):null", a)
        if m:
            continue
        return False
    return True


def a3_problems(sources: dict) -> list:
    out = []
    eng = sources.get("MusicEngine.cs", "")
    masked = mask_code(eng)
    members = _members(masked)
    for m in re.finditer(r"\bEnsureClipLoading\s*\(", masked):
        holder = _holder(members, m.start())
        if holder == "EnsureClipLoading" or re.search(r"\bvoid\s+$", masked[max(0, m.start() - 40):m.start()]):
            continue   # its own body, or its declaration
        args = masked[m.end():masked.find(")", m.end())]
        parts = [p.strip() for p in args.split(",")]
        if len(parts) < 2:
            out.append("EnsureClipLoading call in %s: unreadable arguments" % holder)
            continue
        arg = parts[1]
        spans = [(o, c) for (n, o, c) in members if n == holder]
        body = "".join(masked[o:c] for (o, c) in spans)
        if re.fullmatch(r"\w+", arg):
            if not _assigned_from_pathfor(body, arg):
                out.append("EnsureClipLoading in %s passes %s, not from MusicAssets.PathFor" % (holder, arg))
        elif re.fullmatch(r"(\w+)\.Value", arg):
            kv = arg.split(".")[0]
            fe = re.search(r"foreach\s*\(\s*var\s+%s\s+in\s+(\w+)\s*\)" % re.escape(kv), body)
            if not fe:
                out.append("EnsureClipLoading in %s passes %s from no list it can read" % (holder, arg))
                continue
            lst = fe.group(1)
            adds = list(re.finditer(r"\b%s\s*\.\s*Add\s*\(\s*new\s+KeyValuePair<string,\s*string>\s*\(([^;]*)\)\s*\)\s*;"
                                    % re.escape(lst), masked))
            if not adds:
                out.append("list %s: no Add of a path" % lst)
            for a in adds:
                val = a.group(1).rsplit(",", 1)[1].strip()
                adder = [(o, c) for (n, o, c) in members if n == _holder(members, a.start())]
                abody = "".join(masked[o:c] for (o, c) in adder)
                if not _assigned_from_pathfor(abody, val):
                    out.append("list %s gets %s, not from MusicAssets.PathFor" % (lst, val))
            if re.search(r"\b%s\s*(?:\[[^\]]*\]\s*=|\.\s*(?:Insert|AddRange)\b)" % re.escape(lst), masked):
                out.append("list %s is filled other than by Add" % lst)
        else:
            out.append("EnsureClipLoading in %s passes an expression: %s" % (holder, arg))
    assets = sources.get("MusicAssets.cs", "")
    try:
        pf = _norm(mask_code(cs_block(assets, "internal static string PathFor(string fileName)")))
    except Exception as ex:   # noqa: BLE001
        return out + ["PathFor: %s" % ex]
    rets = [r.strip() for r in re.findall(r"\breturn\b([^;]*);", pf)]
    if (sorted(set(rets)) != sorted({"null", "dir==null?null:Path.Combine(dir,fileName)"})
            or "string dir=TierDir(e.Tier);" not in pf):
        out.append("PathFor returns %s" % rets)
    ma = _norm(mask_code(assets))
    if ("private static string TierDir(MusicTier t){string root=Root();"
            "return root==null?null:Path.Combine(root,ASSET_REVISION,TierDirName(t));}") not in ma:
        out.append("TierDir is not Path.Combine(Root(), ...)")
    init = _norm(strip_comments_only(cs_block(assets, "internal static void Initialize()")))
    if ('_musicRoot=Path.Combine(dllDir,"music");' not in init
            or "string dllDir=Path.GetDirectoryName(System.Reflection.Assembly.GetExecutingAssembly().Location);" not in init):
        out.append("Initialize does not root the folder beside the plugin DLL")
    return out


# -- B. resolved only on the broadcast's path ---------------------------------

PREDICATE = ("{try{return BroadcastMode.IsBroadcastIdentity&&Plugin.BroadcastCustomMusic!=null"
             "&&Plugin.BroadcastCustomMusic.Value;}catch{return false;}}")
IO = re.compile(r"\b(?:File|Directory|FileInfo|DirectoryInfo|FileStream|StreamReader|StreamWriter|FileSystemInfo)\b")
GUARDED = {"TierReady", "PathFor"}


def b1_problems(sources: dict) -> list:
    assets = mask_code(sources.get("MusicAssets.cs", ""))
    members = _members(assets)
    out = []
    for m in re.finditer(r"\b_musicRoot\s*=(?!=)", assets):
        h = _holder(members, m.start())
        if h == "ClearRoot" and re.match(r"=\s*null\s*;", assets[m.end() - 1:]):
            continue
        if h != "Initialize":
            out.append("_musicRoot is written in %s" % (h or "a field initialiser"))
    return out


def b2_problems(sources: dict) -> list:
    out = []
    calls = []
    for name, src in sources.items():
        if "MusicAssets" not in src:
            continue
        masked = mask_code(src)
        members = _members(masked)
        for m in re.finditer(r"\bMusicAssets\s*\.\s*Initialize\s*\(", masked):
            calls.append((name, _holder(members, m.start()), m.start(), masked))
    if len(calls) != 1:
        return ["MusicAssets.Initialize is called %d times: %s" % (len(calls), [(n, h) for n, h, _, _ in calls])]
    name, holder, at, masked = calls[0]
    if (name, holder) != ("MusicEngine.cs", "TickBroadcastEdges"):
        return ["MusicAssets.Initialize is called from %s.%s" % (name, holder)]
    eng = sources["MusicEngine.cs"]
    tick = mask_code(cs_block(eng, "private static bool TickBroadcastEdges()"))
    if "bool now = BroadcastPredicate();" not in tick or len(re.findall(r"\bnow\s*=(?!=)", tick)) != 1:
        out.append("TickBroadcastEdges' `now` is not BroadcastPredicate() alone")
    # Containment by span (review music2b-r1 M1): the edge guard is exactly
    # `if (now == _lastBroadcastPredicate)` and its block returns; the one
    # `if (now)` block lies after it; and every call of Initialize and TierReady
    # in the member lies inside that block.
    t = _norm(tick)
    guards = [m.start() for m in re.finditer(r"\bif\(now==_lastBroadcastPredicate\)\{", t)]
    gblk = _brace_block(t, guards[0]) if len(guards) == 1 else None
    if gblk is None or not t[gblk[0]:gblk[1]].endswith("return false;}"):
        out.append("TickBroadcastEdges' edge guard is not `if (now == _lastBroadcastPredicate) {... return false;}`")
    ifs = [m.start() for m in re.finditer(r"\bif\(now\)\{", t)]
    rising = _brace_block(t, ifs[0]) if len(ifs) == 1 else None
    if rising is None or gblk is None or ifs[0] < gblk[1]:
        out.append("TickBroadcastEdges has no single `if (now)` block after the edge guard")
    for name in ("Initialize", "TierReady"):
        for m in re.finditer(r"\bMusicAssets\.%s\(" % name, t):
            if rising is None or not rising[0] < m.start() < rising[1]:
                out.append("MusicAssets.%s is not inside `if (now)` in TickBroadcastEdges" % name)
    pred = _norm(mask_code(cs_block(eng, "internal static bool BroadcastPredicate()")))
    if pred != _norm(PREDICATE):
        out.append("BroadcastPredicate is not the broadcast identity AND BroadcastCustomMusic: %s" % pred)
    return out


def _brace_block(text: str, at: int):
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


def _first_statement_guards(block: str) -> bool:
    """The block's first statement is `if (<terms incl. Root() == null>) return ...;`."""
    b = _norm(block)
    m = re.match(r"\{if\(([^)]*(?:\([^)]*\)[^)]*)*)\)return[^;]*;", b)
    return bool(m) and "Root()==null" in m.group(1).split("||")


def b3_problems(sources: dict) -> list:
    src = sources.get("MusicAssets.cs", "")
    masked = mask_code(src)
    members = _members(masked)
    out = []
    io_members = set()
    for m in IO.finditer(masked):
        h = _holder(members, m.start())
        if h is None:
            out.append("MusicAssets.cs touches the file system outside a method: %s" % m.group(0))
        else:
            io_members.add(h)
    if "Initialize" in io_members:
        out.append("Initialize touches the file system")
    names = {n for n, _, _ in members}
    for g in GUARDED:
        spans = [(o, c) for (n, o, c) in members if n == g]
        if len(spans) != 1 or not _first_statement_guards(masked[spans[0][0]:spans[0][1]]):
            out.append("%s does not return first while Root() is null" % g)
    # Every IO member reaches the outside only through TierReady/PathFor.
    callers = {n: set() for n in names}
    for n in names:
        for m in re.finditer(r"\b%s\s*\(" % re.escape(n), masked):
            h = _holder(members, m.start())
            if h and h != n:
                callers[n].add(h)
    decl = {n: masked[max(0, o - 200):o] for n, o, _ in members}
    for n in sorted(io_members - GUARDED - {"Initialize"}):
        seen, todo = set(), [n]
        while todo:
            x = todo.pop()
            if x in seen:
                continue
            seen.add(x)
            if x in GUARDED:
                continue
            head = decl.get(x, "")
            if re.search(r"\b(?:internal|public)\s+static\b[^;{}]*\b%s\s*\(" % re.escape(x), head):
                out.append("%s touches the file system and is reachable from outside without the null-root guard (via %s)" % (n, x))
            if not callers.get(x) and x not in GUARDED:
                out.append("%s touches the file system and is reached from no guarded member" % n)
            todo.extend(callers.get(x, ()))
    return sorted(set(out))


# -- C. nothing written, moved or deleted -------------------------------------

READ_CALLS = {"Directory.Exists", "Directory.GetFileSystemEntries", "File.Exists",
              "File.GetAttributes", "File.ReadAllText", "new FileInfo"}
FILEINFO_READS = {"Exists", "Length"}


def c1_problems(sources: dict) -> list:
    masked = mask_code(sources.get("MusicAssets.cs", ""))
    out = []
    # FileAttributes.Directory is an enum value, not the Directory class.
    for m in re.finditer(r"(?<!FileAttributes\.)\b(?:new\s+)?(?:File|Directory|FileInfo|DirectoryInfo|FileStream"
                         r"|StreamReader|StreamWriter|FileSystemInfo|BinaryWriter|TextWriter)\b(?:\s*\.\s*\w+)?",
                         masked):
        tok = _norm(m.group(0))
        if tok not in READ_CALLS:
            out.append("MusicAssets.cs calls %s" % tok)
    # A FileInfo is only read: every member access on a FileInfo local is a read.
    for v in re.findall(r"\bvar\s+(\w+)\s*=\s*new\s+FileInfo\b", masked):
        for acc in re.findall(r"\b%s\s*\.\s*(\w+)" % re.escape(v), masked):
            if acc not in FILEINFO_READS:
                out.append("MusicAssets.cs calls FileInfo.%s" % acc)
    return out


def c2_problems(sources: dict) -> list:
    out = []
    for name, src in sources.items():
        if "Path" not in src:
            continue
        kept, members = _view(src, frozenset())
        for m in re.finditer(r"\bPath\s*\.\s*Combine\s*\(", kept):
            depth, i = 0, m.end() - 1
            for i in range(m.end() - 1, len(kept)):
                if kept[i] == "(":
                    depth += 1
                elif kept[i] == ")":
                    depth -= 1
                    if depth == 0:
                        break
            if re.search(r'"(?:[^"]*[/\\\\])?music(?:[/\\\\][^"]*)?"', kept[m.end():i], re.I):
                where = (name, _holder(members, m.start()))
                if where != ("MusicAssets.cs", "Initialize"):
                    out.append("%s.%s builds a path with a music segment" % where)
    return out


# -- the tree as it stands ----------------------------------------------------

def _all(sources):
    return {"A0": a0_problems(sources), "A1": a1_problems(sources), "A2": a2_problems(sources),
            "A3": a3_problems(sources), "B1": b1_problems(sources), "B2": b2_problems(sources),
            "B3": b3_problems(sources), "C1": c1_problems(sources), "C2": c2_problems(sources)}


def test_the_plugin_holds_no_music_release_address_marker_or_network_type():
    assert a0_problems(_sources()) == []


def test_every_music_request_is_a_local_file_load():
    src = _sources()
    assert a1_problems(src) == []
    # The census does see the two local loads: the rule is not reading nothing.
    assert _music_constructions(src) == set(LOCAL_FILE_LOADS)


def test_the_local_file_loads_build_a_file_url_from_the_local_path():
    assert a2_problems(_sources()) == []


def test_every_audio_path_comes_from_the_folder_beside_the_plugin():
    assert a3_problems(_sources()) == []


def test_the_music_root_is_written_only_by_initialize():
    assert b1_problems(_sources()) == []


def test_initialize_runs_only_on_the_broadcast_predicate_rising_edge():
    assert b2_problems(_sources()) == []


def test_no_reader_touches_disk_while_the_root_is_null():
    assert b3_problems(_sources()) == []


def test_musicassets_only_reads_the_file_system():
    assert c1_problems(_sources()) == []


def test_no_other_code_builds_a_path_into_the_music_folder():
    assert c2_problems(_sources()) == []


# -- controls: a planted violation of each kind is red ------------------------

def _plant(name, old, new):
    src = _sources()
    assert src[name].count(old) == 1, (name, old)
    src[name] = src[name].replace(old, new, 1)
    return src


ASSETS_INIT = "internal static void Initialize()\n        {"
ASSETS_INIT_CRLF = "internal static void Initialize()\r\n        {"


def _assets_anchor(src):
    return ASSETS_INIT_CRLF if ASSETS_INIT_CRLF in src["MusicAssets.cs"] else ASSETS_INIT


def _plant_in_assets(old_suffix, code):
    base = _sources()
    anchor = _assets_anchor(base)
    nl = "\r\n" if "\r\n" in anchor else "\n"
    return _plant("MusicAssets.cs", "private static bool ValidateTierTree(MusicTier t)",
                  code.replace("\n", nl) + nl + "        private static bool ValidateTierTree(MusicTier t)")


def test_control_a_planted_release_address_is_red():
    src = _plant("MusicCatalog.cs", "internal const string VANILLA_SKU = \"vanilla_ost\";",
                 "internal const string VANILLA_SKU = \"vanilla_ost\"; internal const string U ="
                 " \"https://github.com/x/y/releases/download/music-ar3/\";")
    assert any("releases/download/music-" in p for p in a0_problems(src))


def test_control_a_planted_marker_is_red():
    src = _plant("MusicCatalog.cs", "internal const string VANILLA_SKU = \"vanilla_ost\";",
                 "internal const string VANILLA_SKU = \"vanilla_ost\"; internal const string M = \"SCR_MUSIC_REVISION=ar3\";")
    assert any("SCR_MUSIC_REVISION" in p for p in a0_problems(src))


def test_control_a_planted_network_type_in_musicassets_is_red():
    src = _plant_in_assets("", "        private static void Planted() { var r = System.Net.WebRequest.Create(\"x\"); }")
    assert a0_problems(src)
    assert any("Planted" in p for p in a1_problems(src))


def test_control_a_planted_music_request_in_another_file_is_red():
    src = _sources()
    api = src["ApiClient.cs"]
    anchor = "public static class ApiClient"
    assert api.count(anchor) == 1
    i = api.find("{", api.find(anchor)) + 1
    src["ApiClient.cs"] = (api[:i] + "\n        private static void PlantedMusicFetch() { var p = MusicCatalog.Albums[0].Tracks[0].OggFile;"
                           " var r = UnityWebRequest.Get(\"https://example.invalid/\" + p); }\n" + api[i:])
    assert a1_problems(src) == ["a music request is built in ApiClient.cs.PlantedMusicFetch, which is not a local file load"]


def test_control_an_http_url_in_a_local_load_is_red():
    src = _plant("MusicEngine.cs", "try { url = new Uri(path).AbsoluteUri; }",
                 "try { url = \"https://example.invalid/\" + path; }")
    assert any("EnsureClipLoading" in p for p in a2_problems(src))


def test_control_a_path_not_from_pathfor_is_red():
    src = _plant("MusicStreamProbe.cs", "string path = MusicAssets.PathFor(track.OggFile);",
                 "string path = \"https://example.invalid/\" + track.OggFile;")
    assert any("BeginOpen" in p for p in a2_problems(src))


def test_control_a_caller_passing_another_path_is_red():
    src = _plant("MusicEngine.cs", "EnsureClipLoading(\"p:\" + t, path);",
                 "path = \"https://example.invalid/x.ogg\"; EnsureClipLoading(\"p:\" + t, path);")
    assert any("KickPreviewLoad" in p for p in a3_problems(src))


def test_control_a_root_written_elsewhere_is_red():
    src = _plant_in_assets("", "        private static void Planted() { _musicRoot = \"C:/x\"; }")
    assert b1_problems(src) == ["_musicRoot is written in Planted"]


def test_control_initialize_called_at_start_up_is_red():
    src = _plant("Plugin.cs", "try { MusicEngine.Initialize(); }",
                 "try { MusicAssets.Initialize(); } catch { }\n            try { MusicEngine.Initialize(); }")
    assert b2_problems(src) and "2 times" in b2_problems(src)[0]


def test_control_initialize_moved_out_of_the_rising_edge_is_red():
    src = _sources()
    eng = src["MusicEngine.cs"]
    call = "try { MusicAssets.Initialize(); } catch { }"
    assert eng.count(call) == 1
    eng = eng.replace(call, "", 1)
    anchor = "bool now = BroadcastPredicate();"
    assert eng.count(anchor) == 1
    src["MusicEngine.cs"] = eng.replace(anchor, anchor + " " + call, 1)
    assert b2_problems(src) == ["MusicAssets.Initialize is not inside `if (now)` in TickBroadcastEdges"]


def test_control_tierready_moved_in_front_of_the_rising_edge_is_red():
    src = _sources()
    eng = src["MusicEngine.cs"]
    call = "try { fullOnDisk = MusicAssets.TierReady(MusicTier.Full); } catch { }"
    assert eng.count(call) == 1
    eng = eng.replace(call, "", 1)
    anchor = "bool now = BroadcastPredicate();"
    assert eng.count(anchor) == 1
    src["MusicEngine.cs"] = eng.replace(anchor, anchor + " " + call, 1)
    assert b2_problems(src) == ["MusicAssets.TierReady is not inside `if (now)` in TickBroadcastEdges"]


def test_control_the_edge_guard_replaced_by_false_is_red():
    src = _plant("MusicEngine.cs", "if (now == _lastBroadcastPredicate)", "if (false)")
    assert b2_problems(src) == [
        "TickBroadcastEdges' edge guard is not `if (now == _lastBroadcastPredicate) {... return false;}`",
        "TickBroadcastEdges has no single `if (now)` block after the edge guard",
    ]


def test_control_a_widened_predicate_is_red():
    src = _plant("MusicEngine.cs",
                 "try { return BroadcastMode.IsBroadcastIdentity && Plugin.BroadcastCustomMusic != null",
                 "try { return true || BroadcastMode.IsBroadcastIdentity && Plugin.BroadcastCustomMusic != null")
    assert any("BroadcastPredicate" in p for p in b2_problems(src))


def test_control_a_reader_without_the_null_root_guard_is_red():
    src = _plant_in_assets("", "        internal static bool PlantedReader() { return File.Exists(\"x\"); }")
    assert any("PlantedReader" in p for p in b3_problems(src))


def test_control_the_guard_taken_out_of_tierready_is_red():
    src = _plant("MusicAssets.cs", "if (Root() == null) return false;\r\n            var s = St(t);"
                 if "\r\n" in _sources()["MusicAssets.cs"] else
                 "if (Root() == null) return false;\n            var s = St(t);",
                 "var s = St(t);")
    assert "TierReady does not return first while Root() is null" in b3_problems(src)


def test_control_a_planted_delete_is_red():
    src = _plant_in_assets("", "        private static void Planted() { File.Delete(\"x\"); }")
    assert "MusicAssets.cs calls File.Delete" in c1_problems(src)


def test_control_a_planted_move_and_write_are_red():
    src = _plant_in_assets("", "        private static void Planted() { Directory.Move(\"a\", \"b\"); File.WriteAllText(\"a\", \"b\"); }")
    got = c1_problems(src)
    assert "MusicAssets.cs calls Directory.Move" in got and "MusicAssets.cs calls File.WriteAllText" in got


def test_control_a_fileinfo_delete_is_red():
    src = _plant_in_assets("", "        private static void Planted() { var fz = new FileInfo(\"x\"); fz.Delete(); }")
    assert "MusicAssets.cs calls FileInfo.Delete" in c1_problems(src)


def test_control_a_music_path_built_elsewhere_is_red():
    src = _plant("MusicEngine.cs", "private static bool TickBroadcastEdges()",
                 "private static string PlantedDir() { return System.IO.Path.Combine(\"x\", \"music\"); }\n"
                 "        private static bool TickBroadcastEdges()")
    assert c2_problems(src) == ["MusicEngine.cs.PlantedDir builds a path with a music segment"]


def test_control_the_tree_as_it_stands_is_clean():
    assert {k: v for k, v in _all(_sources()).items() if v} == {}

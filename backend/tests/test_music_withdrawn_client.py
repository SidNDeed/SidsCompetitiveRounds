"""The music delist, step 2 (client): no custom music is listed, fetched or
packaged.

The music albums were withdrawn after community feedback and every purchase
was refunded in full. The album engine, the entitlement set and the asset
code stay in the plugin, dormant for every player; what this file pins is that
only the broadcast seat, with its own setting on, still reaches them:

1. No construction of an album asset fetch is reachable from a UI entry
   point. The one request the asset code builds (MusicAssets.DownloadWithCap)
   is reached only through MusicAssets.EnsureTier, which returns before any
   work while the music root is unset; the root is set only by
   MusicAssets.Initialize, and the one call of Initialize stands under the
   setting BroadcastCustomMusic AND the broadcast account
   (Plugin.InitStreamAlbumAssets). Outside the dormant music files, no source
   calls another asset, preview, rating or entitlement entry point at all.
   What stays: the setting is bound as in v1.41.0, and the stream's files are
   prepared before the engine starts and again when the account is known.
2. The Shop's category list holds no music entry, the eleven other
   categories keep their order, and a music row a server still lists is
   dropped rather than bucketed.
3. The package template holds no file under plugins/music, tracked or on
   disk.

Each check is a function over source text or a directory, so a planted entry
of each kind is shown to fail it (the negative controls below).
"""
import io
import os
import re
import shutil
import subprocess
import tempfile

from _cs_structure import code_of, cs_block, guard_chain, mask_code

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
PLUGIN = os.path.join(REPO, "plugin")
THUNDERSTORE = os.path.join(REPO, "thunderstore")


def _read(path):
    with io.open(path, encoding="utf-8") as fh:
        return fh.read()


def _plugin_sources():
    out = {}
    for name in sorted(os.listdir(PLUGIN)):
        if name.endswith(".cs"):
            out[name] = _read(os.path.join(PLUGIN, name))
    return out


# -- 1. the asset fetch ---------------------------------------------------------

# The files that keep the dormant album code. Calls between them are the
# album system's own wiring and stay; nothing else may enter it.
DORMANT = {"MusicAssets.cs", "MusicEngine.cs", "MusicEntitlements.cs",
           "MusicRatings.cs", "MusicStreamProbe.cs"}

# The calls that start an album request or hand the client an album: the
# asset tiers, the manual retry, the shop preview, the ownership grant, and
# the rating reads and writes.
ENTRY_CALLS = (
    "MusicAssets.Initialize",
    "MusicAssets.EnsureTier",
    "MusicAssets.RetryFailedTier",
    "MusicEngine.TogglePreview",
    "MusicEntitlements.ApplyShopSnapshot",
    "MusicRatings.FetchIfStale",
    "MusicRatings.Rate",
    "ApiClient.FetchMusicRatingAggregates",
    "ApiClient.FetchMusicRatingsOwn",
    "ApiClient.PostMusicRating",
)

# Each hop of the one request the asset code builds, callee -> its only caller.
FETCH_CHAIN = (("DownloadWithCap", "InstallWorkerCore"),
               ("InstallWorkerCore", "InstallWorker"),
               ("InstallWorker", "RunTierInstall"),
               ("RunTierInstall", "EnsureTier"))
NET_CONSTRUCTORS = ("WebRequest.Create", "new WebClient", "UnityWebRequest", "HttpClient")

_DECL = re.compile(r"(?:private|internal|public)\s+static\s+[\w<>\[\],.\s]+?\s+(\w+)\s*\(")


def _members(masked):
    """(name, start, end) for every static method body in masked source."""
    out = []
    for m in _DECL.finditer(masked):
        brace = masked.find("{", m.end())
        arrow = masked.find("=>", m.end())
        semi = masked.find(";", m.end())
        if brace == -1 or (arrow != -1 and arrow < brace) or (semi != -1 and semi < brace):
            continue   # expression-bodied or abstract: no block of its own
        depth = 0
        for i in range(brace, len(masked)):
            if masked[i] == "{":
                depth += 1
            elif masked[i] == "}":
                depth -= 1
                if depth == 0:
                    out.append((m.group(1), m.start(), i + 1))
                    break
    return out


def _callers(masked, members, name):
    """The methods whose bodies call `name` (its own declaration and any
    recursion fall inside its own span and are not counted)."""
    found = set()
    for m in re.finditer(r"\b%s\s*\(" % re.escape(name), masked):
        holders = [n for n, s, e in members if s <= m.start() < e]
        if not holders:
            found.add("<outside every method>")
        found.update(n for n in holders if n != name)
    return found


def _guard_returns_first(ensure):
    """True when EnsureTier's block opens with `if (_musicRoot == null) { ...
    return; }` ahead of the request launch (brace-balanced, so the warning's
    interpolation holes cannot end the block early)."""
    at = ensure.find("if (_musicRoot == null)")
    launch = ensure.find("RunTierInstall(")
    if at == -1 or launch == -1 or at > launch:
        return False
    brace = ensure.find("{", at)
    depth = 0
    for i in range(brace, len(ensure)):
        if ensure[i] == "{":
            depth += 1
        elif ensure[i] == "}":
            depth -= 1
            if depth == 0:
                return ensure[brace + 1:i].rstrip().endswith("return;") and i < launch
    return False


def fetch_problems(sources):
    problems = []
    masked = {name: mask_code(src) for name, src in sources.items()}

    # (a) Outside the dormant files, nothing calls an album entry point.
    for name, code in masked.items():
        for call in ENTRY_CALLS:
            if name in DORMANT and call != "MusicAssets.Initialize":
                continue
            calls = len(re.findall(r"\b%s\s*\(" % re.escape(call), code))
            if name == "Plugin.cs" and call == "MusicAssets.Initialize":
                calls -= 1   # the stream's one call, held by (f)
            if calls:
                problems.append("%s calls %s" % (name, call))

    assets = masked.get("MusicAssets.cs")
    if assets is None:
        return problems + ["MusicAssets.cs is missing"]
    members = _members(assets)
    names = {n for n, _, _ in members}

    # (b) The one request: built once, in DownloadWithCap.
    for ctor in NET_CONSTRUCTORS:
        for m in re.finditer(re.escape(ctor), assets):
            holder = [n for n, s, e in members if s <= m.start() < e]
            if ctor != "WebRequest.Create" or holder != ["DownloadWithCap"]:
                problems.append("MusicAssets.cs builds a request (%s) in %s" % (ctor, holder or "no method"))
    if len(re.findall(r"WebRequest\.Create", assets)) != 1:
        problems.append("MusicAssets.cs no longer builds exactly one request")

    # (c) It is reached only through EnsureTier.
    for callee, caller in FETCH_CHAIN:
        if callee not in names:
            problems.append("MusicAssets.cs has no %s" % callee)
            continue
        got = _callers(assets, members, callee)
        if got != {caller}:
            problems.append("%s is called from %s, not only from %s" % (callee, sorted(got), caller))

    # (d) EnsureTier returns before any work while the music root is unset.
    try:
        ensure = mask_code(cs_block(sources["MusicAssets.cs"], "internal static void EnsureTier(MusicTier t, string reason)"))
    except AssertionError as ex:
        return problems + ["EnsureTier: %s" % ex]
    if not _guard_returns_first(ensure):
        problems.append("EnsureTier no longer returns before the request while the music root is unset")

    # (e) Only Initialize sets the root, and only the stream's call reaches
    #     Initialize ((a) above, which applies to every file for that one call).
    for m in re.finditer(r"\b_musicRoot\s*=(?!=)", assets):
        holder = [n for n, s, e in members if s <= m.start() < e]
        if holder != ["Initialize"]:
            problems.append("_musicRoot is written in %s" % (holder or "a field initialiser"))

    # (f) The stream's call: under the setting and the broadcast account, both.
    try:
        under = guard_chain(sources["Plugin.cs"], STREAM, "MusicAssets.Initialize();")
    except AssertionError as ex:
        return problems + ["the stream's album: %s" % ex]
    if under != [STREAM_ONLY]:
        problems.append("the album files are prepared under %s" % (under or "no condition"))
    return problems


# What stays (one consumer: the stream, which plays an album from its own disk).
STREAM = "private static void InitStreamAlbumAssets()"
STREAM_ONLY = "Plugin.BroadcastCustomMusic.Value && BroadcastMode.IsBroadcastIdentity"


def stream_problems(sources):
    problems = []
    plugin = strip_ws(code_of(sources["Plugin.cs"]))
    # The setting: bound once, under its released section, key and default.
    if plugin.count('BroadcastCustomMusic=Config.Bind("Broadcast","BroadcastCustomMusic",true,') != 1:
        problems.append("the setting BroadcastCustomMusic is not bound as released")
    # At the start: after the account is read, before the engine.
    init = code_of(sources["Plugin.cs"], "private void DoInitialize()")
    order = [init.find(s) for s in ("GameStateWatcher.Initialize();", "InitStreamAlbumAssets();", "MusicEngine.Initialize();")]
    if -1 in order or order != sorted(order):
        problems.append("the stream's files are not prepared before the engine starts: %s" % order)
    # Where Steam answered late: again, and then the engine is told.
    late = code_of(sources["Plugin.cs"], "private System.Collections.IEnumerator InitWhenSteamReady()")
    order = [late.find(s) for s in ("InitStreamAlbumAssets();", 'MusicEngine.Reconcile("broadcast-identity");')]
    if -1 in order or order != sorted(order):
        problems.append("a late account does not start the stream's album: %s" % order)
    # The engine's and the store's own readers of the setting.
    for name, sig in (("MusicEngine.cs", "private static bool BroadcastPredicate()"),
                      ("MusicEntitlements.cs", "internal static bool Owns(string albumSku)")):
        body = strip_ws(code_of(sources[name], sig))
        if "BroadcastMode.IsBroadcastIdentity&&Plugin.BroadcastCustomMusic!=null&&Plugin.BroadcastCustomMusic.Value" not in body:
            problems.append("%s no longer reads the stream's setting" % name)
    return problems


def strip_ws(code):
    return re.sub(r"\s+", "", code)


def test_no_album_fetch_is_reachable_from_a_ui_entry_point():
    assert fetch_problems(_plugin_sources()) == []


def test_the_stream_keeps_its_album_under_its_own_setting():
    assert stream_problems(_plugin_sources()) == []


def test_a_stream_without_its_setting_fails_the_check():
    src = _plugin_sources()
    code = src["Plugin.cs"]
    cases = {
        # the setting no longer bound: the engine would read null, which is off
        "unbound": (stream_problems, code.replace("BroadcastCustomMusic = Config.Bind(", "var unused = Config.Bind(", 1)),
        "not told": (stream_problems, code.replace('MusicEngine.Reconcile("broadcast-identity");', "", 1)),
        "not prepared": (stream_problems, code.replace("            InitStreamAlbumAssets();\n            try { MusicEngine.Initialize();", "            try { MusicEngine.Initialize();", 1)),
        # an album fetched with the setting off, and on a player's account
        "setting off": (fetch_problems, code.replace(STREAM_ONLY, "BroadcastMode.IsBroadcastIdentity", 1)),
        "a player": (fetch_problems, code.replace(STREAM_ONLY, "Plugin.BroadcastCustomMusic.Value", 1)),
        "no condition": (fetch_problems, code.replace("if (%s) " % STREAM_ONLY, "", 1)),
    }
    for label, (check, text) in cases.items():
        assert text != code, ("the plant did not land", label)
        planted = dict(src)
        planted["Plugin.cs"] = text
        assert check(planted), "a planted fault passed the check: %s" % label


def test_a_planted_fetch_entry_fails_the_check():
    src = _plugin_sources()
    native = src["NativeUI.cs"]
    anchor = "private static void RefreshMusicTab()\n        {"
    assert native.count(anchor) == 1
    cases = {
        # the bootstrap call this lane removed, back in the plugin's init
        "init": ("Plugin.cs", src["Plugin.cs"].replace(
            "private void DoInitialize()\n        {",
            "private void DoInitialize()\n        {\n            MusicAssets.Initialize();", 1)),
        # a UI site asking for the previews tier
        "ui": ("NativeUI.cs", native.replace(
            anchor, anchor + "\n            MusicAssets.EnsureTier(MusicTier.Previews, \"shop\");", 1)),
        # the shop snapshot granting albums again
        "grant": ("ApiClient.cs", src["ApiClient.cs"] + "\nclass P { static void G() { MusicEntitlements.ApplyShopSnapshot(null, 0, null); } }\n"),
        # a second request built outside DownloadWithCap
        "ctor": ("MusicAssets.cs", src["MusicAssets.cs"].replace(
            "internal static string TierStatusLine()\n        {",
            "internal static string TierStatusLine()\n        {\n            var q = System.Net.WebRequest.Create(RELEASE_BASE);", 1)),
        # the guard taken out of EnsureTier
        "guard": ("MusicAssets.cs", src["MusicAssets.cs"].replace(
            "if (_musicRoot == null)\n            {", "if (false)\n            {", 1)),
    }
    for label, (name, text) in cases.items():
        assert text != src[name], ("the plant did not land", label)
        planted = dict(src)
        planted[name] = text
        assert fetch_problems(planted), ("a planted %s entry passed the check" % label)


# -- 2. the Shop's category list -------------------------------------------------

KEPT_CATEGORIES = ["All", "Cosmetics", "Name Styles", "Maps", "Titles", "Trails",
                   "Body/Team Color", "Cursor", "Effects", "Other", "Dances"]
MUSIC_WORD = re.compile(r"(?i)music|album|soundtrack|track")


def shop_problems(native):
    problems = []
    code = code_of(native)
    names = re.search(r"SHOP_TAB_NAMES\s*=>\s*new\[\]\s*\{(.*?)\};", code, re.S)
    descs = re.search(r"SHOP_TAB_DESCS\s*=\s*\{(.*?)\};", code, re.S)
    if names is None or descs is None:
        return ["the Shop category tables were not found"]
    tabs = re.findall(r'I18n\.Tr\("([^"]*)"\)', names.group(1))
    texts = re.findall(r'"((?:[^"\\]|\\.)*)"', descs.group(1))
    if tabs != KEPT_CATEGORIES:
        problems.append("the Shop categories are %s" % tabs)
    if len(texts) != len(tabs):
        problems.append("%d category names but %d descriptions" % (len(tabs), len(texts)))
    for t in tabs + texts:
        if MUSIC_WORD.search(t):
            problems.append("a Shop category names music: %r" % t[:60])
    if re.search(r"\bshopMusic\w*", mask_code(native)):
        problems.append("a Shop music section is still built")
    try:
        refresh = code_of(native, "private static void RefreshShop()")
    except AssertionError as ex:
        return problems + ["RefreshShop: %s" % ex]
    if len(re.findall(r'if \(it\.kind == "music_album"\)\s*\{\s*\}', refresh)) != 1:
        problems.append("RefreshShop no longer drops a listed music row")
    return problems


def test_the_shop_lists_no_music_category():
    assert shop_problems(_read(os.path.join(PLUGIN, "NativeUI.cs"))) == []


def test_a_planted_music_category_fails_the_check():
    native = _read(os.path.join(PLUGIN, "NativeUI.cs"))
    plants = {
        "name": native.replace('I18n.Tr("Dances") };', 'I18n.Tr("Dances"), I18n.Tr("Music") };', 1),
        "desc": native.replace('            "Utility unlocks', '            "Full music albums for you.",\n            "Utility unlocks', 1),
        "bucket": native.replace('else if (it.kind == "music_album") { }', 'else if (it.kind == "music_album") { others.Add(it); }', 1),
        "section": native.replace("private static GameObject shopCursorHeader,", "private static GameObject shopMusicHeader, shopCursorHeader,", 1),
    }
    for label, text in plants.items():
        assert text != native, ("the plant did not land", label)
        assert shop_problems(text), "a planted music %s passed the check" % label


# -- 3. the package template -------------------------------------------------------

def _templates():
    return sorted(os.path.join(THUNDERSTORE, d) for d in os.listdir(THUNDERSTORE)
                  if os.path.isfile(os.path.join(THUNDERSTORE, d, "manifest.json")))


def template_music_files(template_dirs, tracked):
    found = []
    for root in template_dirs:
        music = os.path.join(root, "plugins", "music")
        if os.path.lexists(music):
            if os.path.isdir(music):
                for dirpath, _, files in os.walk(music):
                    found += [os.path.join(dirpath, f) for f in files]
            found.append(music)
    found += [p for p in tracked if re.search(r"(?i)^thunderstore/[^/]+/plugins/music(/|$)", p)]
    return found


def _tracked():
    try:
        out = subprocess.run(["git", "ls-files", "--", "thunderstore"], cwd=REPO,
                             capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.splitlines() if out.returncode == 0 else None


def test_the_package_template_holds_no_music():
    templates = _templates()
    assert templates, "no package template found under thunderstore/"
    tracked = _tracked()
    if tracked is not None:
        assert any(p.endswith("plugins/CompetitiveRounds.dll") for p in tracked), "the listing cannot see the template"
    assert template_music_files(templates, tracked or []) == []


def test_a_planted_template_music_file_fails_the_check():
    tmp = tempfile.mkdtemp(prefix="scr-music-tpl-")
    try:
        tpl = os.path.join(tmp, "Pkg")
        os.makedirs(os.path.join(tpl, "plugins", "music", "ar3", "full"))
        with open(os.path.join(tpl, "manifest.json"), "w") as fh:
            fh.write("{}")
        with open(os.path.join(tpl, "plugins", "music", "ar3", "full", "t.ogg"), "wb") as fh:
            fh.write(b"OggS")
        assert template_music_files([tpl], []), "a planted file on disk passed the check"
        assert template_music_files([], ["thunderstore/Pkg/plugins/music/ar3/previews/a.ogg"]), \
            "a planted tracked file passed the check"
        # Control: the same template without the music tree is clean.
        assert template_music_files([os.path.join(tmp, "Pkg2")], ["thunderstore/Pkg/plugins/cosmetics/a.png"]) == []
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

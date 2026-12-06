"""The music delist, step 2 (client): no custom music is listed, fetched or
packaged.

The music albums were withdrawn after community feedback and every purchase
was refunded in full. The album engine, the entitlement set and the asset
code stay in the plugin, dormant; what this file pins is that nothing reaches
them any more:

1. Outside the dormant music files, no source calls a preview, rating or
   entitlement entry point, and only the engine resolves the local album
   folder (MusicAssets.Initialize). The download path itself is gone (lane
   MUSIC-2B): test_music_no_network_path.py pins that no music request can be
   built, that the folder is resolved only on the broadcast predicate's
   rising edge, and that nothing under it is written, moved or deleted.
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

from _cs_structure import code_of, mask_code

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


# -- 1. the album entry points --------------------------------------------------

# The files that keep the dormant album code. Calls between them are the
# album system's own wiring and stay; nothing else may enter it.
DORMANT = {"MusicAssets.cs", "MusicEngine.cs", "MusicEntitlements.cs",
           "MusicRatings.cs", "MusicStreamProbe.cs"}

# The calls that hand the client an album or start an album request: the
# shop preview, the ownership grant, and the rating reads and writes. (The
# asset tiers' EnsureTier and RetryFailedTier no longer exist: lane MUSIC-2B
# removed the download path; test_music_no_network_path.py pins that no music
# request can be built at all.)
ENTRY_CALLS = (
    "MusicEngine.TogglePreview",
    "MusicEntitlements.ApplyShopSnapshot",
    "MusicRatings.FetchIfStale",
    "MusicRatings.Rate",
    "ApiClient.FetchMusicRatingAggregates",
    "ApiClient.FetchMusicRatingsOwn",
    "ApiClient.PostMusicRating",
)

# MusicAssets.Initialize resolves the local album folder. Only the engine may
# call it (test_music_no_network_path.py pins the one call to the broadcast
# predicate's rising edge).
INIT_CALL = "MusicAssets.Initialize"
INIT_HOME = "MusicEngine.cs"


def fetch_problems(sources):
    problems = []
    masked = {name: mask_code(src) for name, src in sources.items()}

    # (a) Outside the dormant files, nothing calls an album entry point.
    for name, code in masked.items():
        for call in ENTRY_CALLS:
            if name in DORMANT:
                continue
            if re.search(r"\b%s\s*\(" % re.escape(call), code):
                problems.append("%s calls %s" % (name, call))
        # (b) Only the engine resolves the local album folder.
        if name != INIT_HOME and re.search(r"\b%s\s*\(" % re.escape(INIT_CALL), code):
            problems.append("%s calls %s" % (name, INIT_CALL))
    if "MusicAssets.cs" not in masked:
        problems.append("MusicAssets.cs is missing")
    return problems


def test_no_album_entry_point_is_called_outside_the_album_code():
    assert fetch_problems(_plugin_sources()) == []


def test_a_planted_fetch_entry_fails_the_check():
    src = _plugin_sources()
    native = src["NativeUI.cs"]
    anchor = "private static void RefreshMusicTab()\n        {"
    assert native.count(anchor) == 1
    cases = {
        # the folder resolved at start-up again
        "init": ("Plugin.cs", src["Plugin.cs"].replace(
            "private void DoInitialize()\n        {",
            "private void DoInitialize()\n        {\n            MusicAssets.Initialize();", 1)),
        # a UI site starting an album preview
        "ui": ("NativeUI.cs", native.replace(
            anchor, anchor + "\n            MusicEngine.TogglePreview(\"x\", 0);", 1)),
        # the shop snapshot granting albums again
        "grant": ("ApiClient.cs", src["ApiClient.cs"] + "\nclass P { static void G() { MusicEntitlements.ApplyShopSnapshot(null, 0, null); } }\n"),
        # a rating read from a UI site
        "rating": ("NativeUI.cs", native.replace(
            anchor, anchor + "\n            MusicRatings.FetchIfStale();", 1)),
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


def shop_problems(native, rules=None):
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
    # SHOP-REDESIGN-1: the drop moved from RefreshShop's buckets into
    # ShopRules.SectionOfKind (the plan's section of a kind; -1 drops it), and
    # RefreshShop reads that plan.
    if rules is None:
        rules = _read(os.path.join(PLUGIN, "ShopRules.cs"))
    try:
        kinds = code_of(rules, "internal static int SectionOfKind(string kind)")
    except AssertionError as ex:
        return problems + ["SectionOfKind: %s" % ex]
    if len(re.findall(r'case "music_album": return -1;', kinds)) != 1:
        problems.append("the shop's plan no longer drops a listed music row")
    try:
        refresh = code_of(native, "private static void RefreshShop()")
    except AssertionError as ex:
        return problems + ["RefreshShop: %s" % ex]
    if refresh.count("ShopRules.Build(") != 1:
        problems.append("RefreshShop no longer paints the shop's plan")
    return problems


def test_the_shop_lists_no_music_category():
    assert shop_problems(_read(os.path.join(PLUGIN, "NativeUI.cs"))) == []


def test_a_planted_music_category_fails_the_check():
    native = _read(os.path.join(PLUGIN, "NativeUI.cs"))
    rules = _read(os.path.join(PLUGIN, "ShopRules.cs"))
    plants = {
        "name": (native.replace('I18n.Tr("Dances") };', 'I18n.Tr("Dances"), I18n.Tr("Music") };', 1), rules),
        "desc": (native.replace('            "Utility unlocks', '            "Full music albums for you.",\n            "Utility unlocks', 1), rules),
        "bucket": (native, rules.replace('case "music_album": return -1;', 'case "music_album": return (int)Sec.Others;', 1)),
        "section": (native.replace("private static GameObject shopCursorHeader,", "private static GameObject shopMusicHeader, shopCursorHeader,", 1), rules),
    }
    for label, (text, kinds) in plants.items():
        assert (text, kinds) != (native, rules), ("the plant did not land", label)
        assert shop_problems(text, kinds), "a planted music %s passed the check" % label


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

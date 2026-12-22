"""Client source checks for bug 427's log-only step (lane fix422-1211): a
bounded per-sender tally of the views this seat lacked in a game, printed as
the last field of both game lines (NET-GAME and NET-GAME-TAIL) with the
unattributed remainder, with view ids and actor numbers only.

Each check is a function from source text to a list of problems, and
test_mutants_fail applies mutations and requires the named check to report
a problem for every one.
"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
DIAG = ROOT / "plugin" / "NetworkReplicaDiagnostics.cs"


def _read(p):
    return p.read_text(encoding="utf-8-sig").replace("\r\n", "\n")


def _body(code, header_rx):
    m = re.search(header_rx, code)
    if not m:
        return None
    i = code.find("{", m.end())
    if i < 0:
        return None
    depth = 0
    for j in range(i, len(code)):
        if code[j] == "{":
            depth += 1
        elif code[j] == "}":
            depth -= 1
            if depth == 0:
                return code[i:j + 1]
    return None


def _squash(s):
    return re.sub(r"\s+", " ", s).strip()


def check_bounds(src):
    probs = []
    if "private const int MaxOrphanByActors = 8;" not in src:
        probs.append("actor cap is not 8")
    if "private const int OrphanByFirstIds = 4;" not in src:
        probs.append("first-ids cap is not 4")
    body = _body(src, r"private\s+static\s+void\s+TrackOrphanBy\s*\(\s*int\s+actor\s*,\s*int\s+viewId\s*\)")
    if body is None:
        return probs + ["TrackOrphanBy missing"]
    flat = _squash(body)
    if not flat.startswith("{ _gameOrphanByAttributed++; OrphanBy o;"):
        probs.append("every fed orphan is not counted as attributed before the cap")
    if "if (GameOrphanBy.Count >= MaxOrphanByActors) { _gameOrphanByOther++; return; }" not in flat:
        probs.append("a sender past the cap is not counted as other")
    if "if (o.First.Count < OrphanByFirstIds && !o.First.Contains(viewId)) o.First.Add(viewId);" not in flat:
        probs.append("the first-ids list is not bounded and distinct")
    return probs


def check_feed(src):
    probs = []
    body = _body(src, r"private\s+static\s+void\s+CommitOrphanCounts\s*\(\s*\)")
    if body is None:
        return ["CommitOrphanCounts missing"]
    game = _body(body, r"if\s*\(\s*_gameActive\s*\)")
    if game is None:
        return ["CommitOrphanCounts has no game branch"]
    flat = _squash(game)
    add = "if (_warningCandidate && _warningCandidateActor > 0) TrackOrphanBy(_warningCandidateActor, _warningCandidateViewId);"
    track = flat.find("TrackDistinct(GameOrphanViews")
    if flat.count(add) != 1:
        probs.append("the tally is not fed once, guarded, inside the game branch")
    elif track < 0:
        probs.append("the game branch has no distinct track of the view")
    elif flat.find(add) < track:
        probs.append("the tally is fed before the distinct track")
    if _squash(src).count("TrackOrphanBy(") != 2:
        probs.append("TrackOrphanBy has a caller other than CommitOrphanCounts")
    return probs


def check_clears(src):
    probs = []
    flat = _squash(src)
    pair = "GameOrphanViews.Clear(); GameOrphanBy.Clear(); _gameOrphanByOther = 0; _gameOrphanByAttributed = 0;"
    if flat.count(pair) != 2:
        probs.append("the tally is not cleared at both GameOrphanViews clears (found %d)" % flat.count(pair))
    if flat.count("GameOrphanViews.Clear();") != 2:
        probs.append("GameOrphanViews clears changed")
    return probs


# Every line that prints the game's orphan totals prints the breakdown, LAST
# (round C MEDIUM: the tail line printed the final totals without it, and the
# tally of what arrived after the score was cleared unprinted).
EMITTERS = (
    ("LogGameLine", r"private\s+static\s+void\s+LogGameLine\s*\(",
     'ActorSummary(game: true) + " orphanBy=" + OrphanByText(), GameSummaryLogMaximumPerRoom);'),
    ("EmitGameTailSummary", r"private\s+static\s+void\s+EmitGameTailSummary\s*\(",
     'ActorSummary(game: true) + " orphanByFinal=" + OrphanByText(), GameSummaryLogMaximumPerRoom);'),
)


def check_print(src):
    probs = []
    flat = _squash(src)
    if flat.count("OrphanByText()") != 1 + len(EMITTERS):   # the definition and one use per emitter
        probs.append("OrphanByText is not used once per game-total emitter")
    for name, rx, tail in EMITTERS:
        body = _body(src, rx)
        if body is None:
            probs.append(name + " missing")
            continue
        sq = _squash(body)
        if "_gameOrphans" not in sq:
            probs.append(name + " no longer prints the game's orphan total")
        if not sq.endswith(tail + " }"):
            probs.append("the field is not the last one printed in " + name)
    text = _body(src, r"private\s+static\s+string\s+OrphanByText\s*\(")
    if text is None:
        return probs + ["OrphanByText missing"]
    tf = _squash(text)
    if not tf.startswith("{ long rest = _gameOrphans - _gameOrphanByAttributed; if (rest < 0) rest = 0;"):
        probs.append("the remainder is not the game total less the attributed count")
    if tf.count("rest=") != 2:
        probs.append("the remainder is not printed on both the empty and the filled form")
    return probs


def check_no_identity(src):
    probs = []
    for name in ("TrackOrphanBy", "OrphanByText"):
        body = _body(src, r"private\s+static\s+\w+\s+" + name + r"\s*\(")
        if body is None:
            probs.append(name + " missing")
            continue
        for word in ("PlayerList", "NickName", "UserId", "Steam", "Owner", "CustomProperties"):
            if word in body:
                probs.append("%s reads %s" % (name, word))
    return probs


CHECKS = {
    "bounds": ((DIAG,), check_bounds),
    "feed": ((DIAG,), check_feed),
    "clears": ((DIAG,), check_clears),
    "print": ((DIAG,), check_print),
    "no_identity": ((DIAG,), check_no_identity),
}

MUTANTS = [
    ("bounds", DIAG, "private const int MaxOrphanByActors = 8;", "private const int MaxOrphanByActors = 64;"),
    ("bounds", DIAG, "private const int OrphanByFirstIds = 4;", "private const int OrphanByFirstIds = 40;"),
    ("bounds", DIAG, "{ _gameOrphanByOther++; return; }", "{ }"),
    ("feed", DIAG, "if (_warningCandidate && _warningCandidateActor > 0)\n                    TrackOrphanBy(",
     "if (_warningCandidate)\n                    TrackOrphanBy("),
    ("clears", DIAG, "            _gameOrphanViewsOverflowed = false;\n            GameOrphanViews.Clear();\n            GameOrphanBy.Clear();\n",
     "            _gameOrphanViewsOverflowed = false;\n            GameOrphanViews.Clear();\n"),
    ("clears", DIAG, "            RoomOrphanViews.Clear();\n            GameOrphanViews.Clear();\n            GameOrphanBy.Clear();\n",
     "            RoomOrphanViews.Clear();\n            GameOrphanViews.Clear();\n"),
    ("bounds", DIAG, "            _gameOrphanByAttributed++;\n", ""),
    ("feed", DIAG, "                    TrackDistinct(GameOrphanViews, _warningCandidateViewId,\n                        ref _gameOrphanViewsOverflowed);\n                if (_warningCandidate && _warningCandidateActor > 0)",
     "                    _warningCandidate = _warningCandidate;\n                if (_warningCandidate && _warningCandidateActor > 0)"),
    ("clears", DIAG, "            _gameOrphanByOther = 0;\n            _gameOrphanByAttributed = 0;\n            foreach",
     "            _gameOrphanByOther = 0;\n            foreach"),
    # one mutant per emitter
    ("print", DIAG, 'ActorSummary(game: true) +\n                " orphanBy=" + OrphanByText(),', "ActorSummary(game: true),"),
    ("print", DIAG, 'ActorSummary(game: true) +\n                " orphanByFinal=" + OrphanByText(),', "ActorSummary(game: true),"),
    ("print", DIAG, '            if (rest > 0) sb.Append(",rest=").Append(rest.ToString(CultureInfo.InvariantCulture));\n', ""),
    ("no_identity", DIAG, "            o.Count++;\n", "            o.Count++; var nm = PhotonNetwork.CurrentRoom.GetPlayer(actor).NickName;\n"),
]


def _run(key, override=None):
    paths, fn = CHECKS[key]
    srcs = []
    for p in paths:
        srcs.append(override[1] if override and override[0] == p else _read(p))
    return fn(*srcs)


def test_checks_pass_on_the_tree():
    for key in CHECKS:
        probs = _run(key)
        assert probs == [], "%s: %s" % (key, probs)


def test_mutants_fail():
    assert {k for k, _, _, _ in MUTANTS} == set(CHECKS)
    for key, path, old, new in MUTANTS:
        assert path in CHECKS[key][0], "mutant %s edits a file its check does not read" % key
        src = _read(path)
        assert src.count(old) == 1, "mutant %s: its anchor occurs %d times: %r" % (key, src.count(old), old[:50])
        assert _run(key, (path, src.replace(old, new))) != [], "mutant %s survived its check: %r" % (key, old[:50])

"""CLIENT-FOLD-6 FIX 1 N1: the Dev switches that product code reads are written by their look levers (behind the
broadcast identity gate, Plugin.cs) and, outside the gate, only by the resets named here, each a write of the
switch's off value and nothing else. Each switch's writes over plugin/*.cs are counted (comments and strings
blanked) and every one is placed: a lever writer, or one of the named resets with its off value. A claim runs
three ways: on the tree (green), on a mutation (red) and on a control edit (green).

The switches and where product code reads them:
- PlayerCardsUI.devTradesHold, read by the trades poll (TickTrades: `if (devTradesHold) return;`); lever writer
  DevTradesStandIn; reset OnIdentityChanged (false).
- DanceEmotes.DevTeardownClearsFirst, read by EndPortraitPose; lever writers in PortraitRender.DanceProbeFrames
  (the probe) and in PortraitRenderDance.DanceRun only under the lever's faultFrame option; resets in the
  finally blocks after EndPortraitPose of both (false).
- SessionReportView.devPage, read by Draw; lever writer DevDirective; resets Close and Draw's own use (-1).
"""
import io
import re
from pathlib import Path

from _cs_structure import CsParseError, mask_code, strip_comments_only

PLUGIN = Path(__file__).resolve().parents[2] / "plugin"
COMMENT = "            /* control edit */\n"

# switch: (field file, [(file, method signature, statement, kind)]); kind "lever" or "reset"
SWITCHES = {
    "devTradesHold": [
        ("PlayerCardsUI.cs", "private static void DevTradesStandIn()", "devTradesHold = true;", "lever"),
        ("PlayerCardsUI.cs", "internal static void OnIdentityChanged()", "devTradesHold = false;", "reset"),
    ],
    "DevTeardownClearsFirst": [
        ("PortraitRender.cs", "private static IEnumerator DanceProbeFrames(", "DanceEmotes.DevTeardownClearsFirst = tdMutant;", "lever"),
        ("PortraitRender.cs", "private static IEnumerator DanceProbeFrames(", "finally { DanceEmotes.DevTeardownClearsFirst = false; }", "reset"),
        ("PortraitRenderDance.cs", "private static IEnumerator DanceRun(", "DanceEmotes.DevTeardownClearsFirst = opt.teardownMutant;", "lever"),
        ("PortraitRenderDance.cs", "private static IEnumerator DanceRun(", "finally { DanceEmotes.DevTeardownClearsFirst = false; }", "reset"),
    ],
    "devPage": [
        ("SessionReportView.cs", None, "private static int devPage = -1;", "reset"),   # the field's own initializer
        ("SessionReportView.cs", "internal static void DevDirective(string raw)", "devPage = want - 1;", "lever"),
        ("SessionReportView.cs", "public static void Close()", "devPage = -1;", "reset"),
        ("SessionReportView.cs", "public static void Draw()", "devPage = -1;", "reset"),
    ],
}
# the number of times each statement stands in its method (the probe sets and resets twice, in two arms)
TIMES = {("PortraitRender.cs", "DanceEmotes.DevTeardownClearsFirst = tdMutant;"): 2,
         ("PortraitRender.cs", "finally { DanceEmotes.DevTeardownClearsFirst = false; }"): 2}
OFF = {"devTradesHold": "false", "DevTeardownClearsFirst": "false", "devPage": "-1"}

_CACHE = {}
_MASKED = {}


def _mask(text):
    """mask_code, once per distinct text (a mutation changes one file; the rest stay cached)."""
    m = _MASKED.get(text)
    if m is None:
        m = _MASKED[text] = mask_code(text)
    return m


def _tree():
    if not _CACHE:
        for f in ("PlayerCardsUI.cs", "PortraitRender.cs", "PortraitRenderDance.cs", "SessionReportView.cs", "DanceEmotes.cs"):
            with io.open(str(PLUGIN / f), encoding="utf-8") as fh:
                _CACHE[f] = fh.read()
        for p in sorted(PLUGIN.glob("*.cs")):
            if p.name not in _CACHE:
                with io.open(str(p), encoding="utf-8") as fh:
                    _CACHE[p.name] = fh.read()
    return dict(_CACHE)


def _body(text, sig):
    masked = _mask(text)
    starts = [m.start() for m in re.finditer(re.escape(sig), masked)]
    assert len(starts) == 1, "%d blocks match %r" % (len(starts), sig)
    ob = masked.find("{", starts[0] + len(sig))
    depth = 0
    for i in range(ob, len(masked)):
        if masked[i] == "{":
            depth += 1
        elif masked[i] == "}":
            depth -= 1
            if depth == 0:
                return strip_comments_only(text[ob:i + 1])
    raise CsParseError("unbalanced braces after %r" % sig)


def _writes(code, name):
    return re.findall(r"(?<![\w])%s\s*(?:=(?!=)\s*([^;]*);|\+=|-=|\+\+|--)" % re.escape(name), code)


def claim(src):
    for name, rows in SWITCHES.items():
        # a file that never names the switch holds no write of it (the text test is a superset of the masked one)
        total = sum(len(_writes(_mask(t), name)) for f, t in src.items() if f.endswith(".cs") and name in t)
        want = sum(TIMES.get((f, st), 1) for (f, sig, st, kind) in rows)
        assert total == want, "%s: %d writes over plugin, %d placed" % (name, total, want)
        for (f, sig, st, kind) in rows:
            body = _body(src[f], sig) if sig else strip_comments_only(src[f])
            assert body.count(st) == TIMES.get((f, st), 1), "%s: %r in %s" % (name, st, sig)
            if kind == "reset":
                vals = [v.strip() for v in _writes(st, name.split(".")[-1])]
                assert vals == [OFF[name]], "%s: a reset writes %r, not its off value" % (name, vals)


def _replace(src, f, old, new):
    s = dict(src)
    assert s[f].count(old) >= 1, (f, old)
    s[f] = s[f].replace(old, new, 1)
    return s


def _check(mutation, control):
    src = _tree()
    claim(src)
    m = mutation(src)
    assert m != src, "the mutation changed nothing"
    try:
        claim(m)
    except CsParseError as e:
        raise AssertionError("the mutation broke parsing instead of the claim: %s" % e)
    except AssertionError:
        pass
    else:
        raise AssertionError("the mutation STAYED GREEN")
    c = control(src)
    assert c != src
    claim(c)


def _control(src):
    return _replace(src, "PlayerCardsUI.cs", "            devTradesHold = false;", COMMENT + "            devTradesHold = false;")


def test_n1_the_dev_switches_are_written_by_their_levers_and_reset_only_to_off():
    claim(_tree())


def test_n1_a_reset_that_writes_on_is_red():
    _check(lambda s: _replace(s, "PlayerCardsUI.cs", "devTradesHold = false;   // a look lever", "devTradesHold = true;   // a look lever"), _control)
    _check(lambda s: _replace(s, "PortraitRenderDance.cs", "finally { DanceEmotes.DevTeardownClearsFirst = false; }",
                              "finally { DanceEmotes.DevTeardownClearsFirst = true; }"), _control)
    _check(lambda s: _replace(s, "SessionReportView.cs", "            devPage = -1;\n            model = null;",
                              "            devPage = 0;\n            model = null;"), _control)


def test_n1_a_new_writer_outside_the_named_ones_is_red():
    _check(lambda s: _replace(s, "PlayerCardsUI.cs", "            if (devTradesHold) return;",
                              "            if (devTradesHold) return; devTradesHold = ApiClient.CachedPcTrades != null;"), _control)

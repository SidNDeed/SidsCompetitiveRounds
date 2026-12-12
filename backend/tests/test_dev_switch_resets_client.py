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
# CLIENT-FOLD-7 FIX 1, P2-N1: why each reset stands outside the broadcast identity gate. A reset writes only the
# switch's off value (the claim holds it), so running for every player changes nothing a player sees.
REASONS = {
    ("PlayerCardsUI.cs", "devTradesHold = false;"):
        "OnIdentityChanged runs for every identity change; the lever's stand-in trades answer must not outlive the "
        "identity it was shown to, and for a player who never pulled the lever it writes the value already held",
    ("PortraitRender.cs", "finally { DanceEmotes.DevTeardownClearsFirst = false; }"):
        "the probe's own finally: the probe runs only from its lever, and the finally returns the switch to off on "
        "every way out of it, a throw included",
    ("PortraitRenderDance.cs", "finally { DanceEmotes.DevTeardownClearsFirst = false; }"):
        "DanceRun's finally runs for every dance; the switch is set only under the lever's faultFrame option, and "
        "the finally returns it to off on every way out, so an ordinary dance never ends with it on",
    ("SessionReportView.cs", "private static int devPage = -1;"):
        "the field's initializer: the off value before any lever",
    ("SessionReportView.cs", "devPage = -1;"):
        "Close and Draw: the lever asks for one page once; Draw spends the request when it shows that page and "
        "Close drops an unspent one, for every viewer, so a later report never opens on a page a lever chose",
}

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
                assert (f, st) in REASONS and REASONS[(f, st)].strip(), "%s: the reset %r in %s has no written reason" % (name, st, f)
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


def test_p2n1_every_off_only_reset_carries_its_reason_and_an_unreasoned_one_is_red():
    # P2-N1: the four resets the review named (PlayerCardsUI OnIdentityChanged, PortraitRenderDance DanceRun's
    # finally, SessionReportView Close and Draw) are rows of the table, each with its reason
    for f, st in (("PlayerCardsUI.cs", "devTradesHold = false;"),
                  ("PortraitRenderDance.cs", "finally { DanceEmotes.DevTeardownClearsFirst = false; }"),
                  ("SessionReportView.cs", "devPage = -1;")):
        assert any(r[0] == f and r[2] == st and r[3] == "reset" for rows in SWITCHES.values() for r in rows), (f, st)
        assert (f, st) in REASONS
    saved = dict(REASONS)
    try:
        del REASONS[("PortraitRenderDance.cs", "finally { DanceEmotes.DevTeardownClearsFirst = false; }")]
        try:
            claim(_tree())
        except AssertionError:
            pass
        else:
            raise AssertionError("a reset with no reason STAYED GREEN")
    finally:
        REASONS.clear()
        REASONS.update(saved)
    claim(_tree())


def test_n1_a_new_writer_outside_the_named_ones_is_red():
    _check(lambda s: _replace(s, "PlayerCardsUI.cs", "            if (devTradesHold) return;",
                              "            if (devTradesHold) return; devTradesHold = ApiClient.CachedPcTrades != null;"), _control)

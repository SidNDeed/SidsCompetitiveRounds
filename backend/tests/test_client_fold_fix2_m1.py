"""CLIENT-FOLD-4-FIX2 M1: no name, id, reason, message or server error text in any log
write reachable from an admin or moderator completion, through any helper.

OPERATION. The roots are the methods every completion of H2's census
(test_client_fold_fix2._completions) calls, and every method of the admin files
(NativeUI.Admin.cs, BanAdminUI.cs: the pages that show admin data). The census is
their callee closure over plugin/'s static methods (_surface_graph.Graph), and the
completions' own text. It stops at:
- I18n and UIFactory: they make text and children, never a log of data;
- NativeUI.FollowAuthority: it takes no value (the check-status answer reaches it only
  as the two flags) and re-renders the shown page under the new flags. The admin pages
  it can build are roots on their own (the admin files above), so the stop drops only
  the player's own pages (leaderboard, shop, music, ...), which show their own requests'
  data and hold no admin answer.
Each log write (Plugin.Log.Log*, Log.Log*, Debug.Log*) has its argument split into
values: the holes of its interpolated strings and the operands of its `+` chains, with
string literals and named constants set aside and a ternary read as its two branches.
RULE: each value is an outcome form (OUTCOME: ok, a status or HTTP code, a count, an
exception's type name, ApiClient.AnswerNote(...), BanRules.StatusOf(...)), or a
parameter of its own method; then that method is a log helper and the rule moves to
the matching argument at every call of it anywhere in plugin/'s static methods,
transitively. Two values outside OUTCOME stand in VETTED, each with its reason; a
vetted value that no longer stands in its method is red.
"""
import re

import _admin_routes as ar
import _surface_graph as sg
import test_client_fold_fix2 as fx2
from _source_claims import _check, _replace, _tree
from test_client_fold_fix1 import _comment_in, _m, _masked_of

AC, NU, NA, CU, PRU = "ApiClient.cs", "NativeUI.cs", "NativeUI.Admin.cs", "CompetitiveUI.cs", "PlayerReportUI.cs"
LOG = re.compile(r"(?<![\w.])(?:Plugin\.)?(?:Log\??\.Log(?:Info|Warning|Error|Debug|Message)|(?:UnityEngine\.)?Debug\.Log(?:Warning|Error)?)\s*\(")
STOP = {"I18n", "UIFactory"}
STOP_METHODS = {("NativeUI", "FollowAuthority")}
ADMIN_FILES = ("NativeUI.Admin.cs", "BanAdminUI.cs")

# The outcome forms a value may take (string literals already replaced by L).
_BAL = r"\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*\)"
OUTCOME = [re.compile(p + r"$") for p in (
    r"L", r"!?\s*ok", r"true|false", r"-?\d+",
    r"(?:\w+\.)?(?:status|statusCode|responseCode|httpCode|code|StatusCode)(?:\.ToString\(\))?",
    r"\(\s*(?:int|long)\s*\)\s*(?:\w+\.)?(?:status|statusCode|responseCode|httpCode|code|StatusCode)",
    r"[\w.]+\??\.(?:Count|Length)(?:\.ToString\(\))?",
    r"\(\s*[\w.]+\s*\?\?\s*L\s*\)\.Length",
    r"\w+\.GetType\(\)\.Name",
    r"(?:ApiClient\.)?AnswerNote" + _BAL,
    r"(?:BanRules\.)?StatusOf" + _BAL,
)]


def _lex(text):
    """(code with every string or char literal replaced by L, [holes of its interpolated strings])."""
    code, holes, i, n = [], [], 0, len(text)
    while i < n:
        ch = text[i]
        pre = re.match(r'\$@"|@\$"|\$"|@"|"', text[i:i + 3])
        if pre:
            p = pre.group(0)
            interp, verbatim = "$" in p, "@" in p
            i += len(p)
            while i < n:
                c = text[i]
                if verbatim and c == '"' and text[i + 1:i + 2] == '"':
                    i += 2
                    continue
                if not verbatim and c == "\\":
                    i += 2
                    continue
                if c == '"':
                    i += 1
                    break
                if interp and c == "{":
                    if text[i + 1:i + 2] == "{":
                        i += 2
                        continue
                    d, j = 0, i
                    while j < n:
                        cj = text[j]
                        if cj == '"':
                            k = j + 1
                            while k < n and text[k] != '"':
                                k += 2 if text[k] == "\\" else 1
                            j = k + 1
                            continue
                        if cj in "([{":
                            d += 1
                        elif cj in ")]}":
                            d -= 1
                            if d == 0:
                                break
                        j += 1
                    holes.append(text[i + 1:j])
                    i = j + 1
                    continue
                i += 1
            code.append(" L ")
            continue
        if ch == "'":
            j = i + 1
            while j < n and text[j] != "'":
                j += 2 if text[j] == "\\" else 1
            code.append(" L ")
            i = j + 1
            continue
        code.append(ch)
        i += 1
    return "".join(code), holes


def _top_split(code, sep, opens="([{", closes=")]}"):
    out, d, start = [], 0, 0
    for j, ch in enumerate(code):
        if ch in opens:
            d += 1
        elif ch in closes:
            d -= 1
        elif ch == sep and d == 0:
            out.append(code[start:j])
            start = j + 1
    out.append(code[start:])
    return out


def _strip(e):
    e = e.strip()
    while e.startswith("(") and e.endswith(")") and fx2._close(e, 0, "(", ")") == len(e):
        e = e[1:-1].strip()
    return e


def _ternary(e):
    """(then, else) of a top-level `c ? a : b`, or None."""
    d, q = 0, -1
    for j, ch in enumerate(e):
        if ch in "([{":
            d += 1
        elif ch in ")]}":
            d -= 1
        elif ch == "?" and d == 0 and e[j + 1:j + 2] not in ("?", ".") and e[j - 1:j] != "?":
            q = j
            break
    if q == -1:
        return None
    d = 0
    for j in range(q + 1, len(e)):
        ch = e[j]
        if ch in "([{":
            d += 1
        elif ch in ")]}":
            d -= 1
        elif ch == ":" and d == 0:
            return e[q + 1:j], e[j + 1:]
    return None


def _values(text):
    """Every value a log argument writes, as code with literals replaced by L."""
    code, holes = _lex(text)
    out = []
    for h in holes:
        hc = _top_split(_lex(h)[0], ":")[0]
        out += _values_of_code(hc, _lex(h)[1])
    out += _values_of_code(code, [])
    return out


def _values_of_code(code, holes):
    out = []
    for h in holes:
        out += _values(h)
    for op in _top_split(code, "+"):
        e = _strip(op)
        if not e:
            continue
        t = _ternary(e)
        if t:
            for part in t:
                out += _values_of_code(part, [])
            continue
        out.append(re.sub(r"\s+", " ", e))
    return out


def _outcome(v):
    return any(p.match(v) for p in OUTCOME)


def _params(masked, ob):
    """The parameter names of the method whose body opens at ob."""
    e = masked.rfind(")", 0, ob)
    if e == -1:
        return []
    d, j = 0, e
    while j >= 0:
        if masked[j] == ")":
            d += 1
        elif masked[j] == "(":
            d -= 1
            if d == 0:
                break
        j -= 1
    names = []
    for p in _top_split(masked[j + 1:e], ",", "([{<", ")]}>"):
        p = p.split("=")[0].strip()
        mo = re.search(r"(\w+)\s*$", p)
        if mo:
            names.append(mo.group(1))
    return names


CONST = re.compile(r"\bconst\s+[\w<>\[\]?]+\s+(\w+)\s*=")


def _consts(src):
    """Named constants (literals by the language) of plugin/."""
    out = set()
    for f, t in fx2._plugin(src):
        out |= set(CONST.findall(_masked_of(t)))
    return out


def _closure(src):
    g = sg.Graph(src)
    roots = set()
    comps = fx2._completions(src)
    for f, where, text in comps:
        cls = "NativeUI" if f.startswith("NativeUI") else f[:-3]
        for mo in sg.CALLX.finditer(_masked_of(text)):
            q, n = mo.group(1), mo.group(2)
            c = cls if q is None else q
            if c in g.cf:
                g.methods_of(c)
                if (c, n) in g.idx:
                    roots.add((c, n))
    for f in ADMIN_FILES:
        for c, n, _, _ in sg.file_methods(f, src[f]):
            g.methods_of(c)
            roots.add((c, n))
    roots -= STOP_METHODS
    seen, todo = set(roots), list(roots)
    while todo:
        k = todo.pop()
        for c in g.callees(k):
            if c not in seen and c[0] not in STOP and c not in STOP_METHODS:
                seen.add(c)
                todo.append(c)
    return g, comps, seen


def _spans(src):
    """(label, class, file, text as written, text masked, offset, parameters): every method
    of the closure and every completion's own text, which takes the parameters of the
    method it is written in (a value it writes may be handed in by that method's callers)."""
    g, comps, seen = _closure(src)
    out = []
    for k in sorted(seen):
        for f, body, a in g.bodies(k):
            out.append(("%s.%s" % k, k[0], f, src[f][a:a + len(body)], body, a, _params(_masked_of(src[f]), a)))
    for f, where, text in comps:
        a = max(src[f].find(text), 0)
        inner = [(e - ob, c, n, ob) for c, n, ob, e in sg.file_methods(f, src[f]) if ob < a < e]
        if inner:
            _, c, n, ob = min(inner)
            out.append(("%s.%s" % (c, n), c, f, text, _masked_of(text), a, _params(_masked_of(src[f]), ob)))
        else:
            cls = "NativeUI" if f.startswith("NativeUI") else f[:-3]
            out.append(("completion %s" % where, cls, f, text, _masked_of(text), a, []))
    return seen, out


def _census(src):
    """(methods, writes, offending, helpers): every log write of the closure and of the
    completions, and each value that is no outcome form, followed through log helpers to
    every call of them inside the closure."""
    seen, spans = _spans(src)
    consts = _consts(src)

    chain, vetted_seen = {}, set()

    def judge(vals, params, owner, at, bad, why):
        for v in vals:
            if _outcome(v) or re.sub(r"^(?:\w+\.)+", "", v) in consts:
                continue
            if (owner[1], v) in VETTED:
                vetted_seen.add((owner[1], v))
                continue
            if v in params and not owner[1].startswith("completion "):
                i = params.index(v)
                helpers.setdefault(owner, set()).add(i)
                chain.setdefault((owner, i), "%s.%s(%s) <- %s" % (owner[0], owner[1], v, why) if why != "log" else "%s.%s(%s) logs it" % (owner[0], owner[1], v))
                continue
            bad.add("%s %s writes %r" % (why, at, v))

    writes, bad, helpers = set(), set(), {}
    for label, cls, f, orig, masked, a, params in spans:
        for lo in LOG.finditer(masked):
            args = ar._args(masked, lo.end() - 1)
            if not args:
                continue
            line = src[f].count("\n", 0, a + lo.start()) + 1
            writes.add((f, line))
            judge(_values(orig[args[0][0]:args[0][1]]), params, (cls, label.split(".", 1)[-1]),
                  "%s:%d (%s)" % (f, line, label), bad, "log")
    # A log helper's argument is judged at every call of it in plugin/, inside the
    # census or not: a caller anywhere hands it its value.
    callers = []
    for f, t in fx2._plugin(src):
        mt = _masked_of(t)
        for c, n, ob, e in sg.file_methods(f, t):
            callers.append(("%s.%s" % (c, n), c, f, t[ob:e], mt[ob:e], ob, _params(mt, ob)))
    done = set()
    while True:
        new = {(h, i) for h, ix in helpers.items() for i in ix} - done
        if not new:
            break
        done |= new
        for hk, i in sorted(new):
            for label, cls, f, orig, masked, a, params in callers:
                for mo in sg.CALLX.finditer(masked):
                    q, n = mo.group(1), mo.group(2)
                    if n != hk[1] or (q or cls) != hk[0]:
                        continue
                    args = ar._args(masked, mo.end() - 1)
                    if i >= len(args):
                        continue
                    text = orig[args[i][0]:args[i][1]]
                    code, holes = _lex(text)
                    line = src[f].count("\n", 0, a + mo.start()) + 1
                    judge(_values_of_code(code, holes), params, (cls, label.split(".", 1)[-1]),
                          "%s:%d (%s)" % (f, line, label), bad, "via [%s] argument %d:" % (chain[(hk, i)], i))
    stale = sorted(set(VETTED) - vetted_seen)
    if stale:
        bad.add("a vetted value no longer stands in its method: %r" % stale)
    return seen, writes, sorted(bad), helpers


# Two values outside OUTCOME, each read and pinned by its own lane's test:
VETTED = {
    # a count: ParsePlayerReports counts each row it leaves out (leftOut++); the line is
    # pinned whole by test_player_report_client R16 (LIST_LINE).
    ("FetchPlayerReports", "leftOut"): "count",
    # ReadGateRules.VerdictLine: literals, the gate's refusal word (GateRefusal401 answers
    # only its own fixed words), a retry count and a delay; test_player_report_client pins
    # that ReadGateVerdict writes that one line and no other.
    ("ReadGateVerdict", "line"): "rules line",
}
METHODS_FLOOR, WRITES_FLOOR = 500, 90


def _m1(src):
    seen, writes, bad, _ = _census(src)
    assert len(seen) >= METHODS_FLOOR, "the closure reads %d methods, fewer than the tree holds" % len(seen)
    assert len(writes) >= WRITES_FLOOR, "the closure reads %d log writes, fewer than the tree holds" % len(writes)
    assert not bad, "%d log values reachable from an admin completion are no outcome form: %s" % (len(bad), "; ".join(bad[:6]))


M1_REFUSAL_NOW = 'Plugin.Log.LogWarning("[CHAT-MOD] a moderation action was refused: " + ApiClient.AnswerNote(false, raw));'
M1_OK_NOW = 'Plugin.Log.LogInfo("[CHAT-MOD] a moderation action succeeded");'
# CLIENT-FOLD-6 FIX 1 M3: the moderation completions carry the page ticket (Ticketed)
M1_UNMUTE_NOW = '(mtk, ok, resp) => ShowModerationResult(mtk, ok, I18n.Tr("Unmute"), I18n.TrF("Unmuted {0} in [{1}].", who, chan), resp))));'
M1_STATUS_NOW = 'Plugin.Log.LogInfo("[ADMIN] check-status: " + (admin ? "admin" : "not admin") + (IsChatModerator ? ", chat moderator" : ""));'
CTL = "        private static void ShowModerationResult(int ticket, bool ok, string surface, string okText, string resp)\n"
PLANT_AT = "        private static void ShowModerationResult(int ticket, bool ok, string surface, string okText, string resp)\n        {\n"


def test_m1_no_log_write_reachable_from_an_admin_completion_writes_a_value_that_is_no_outcome_form():
    ctl = _comment_in(NU, CTL)
    _check(_m1, _m("M-M1-refusal ShowModerationRefusal writes the server's text again",
                   lambda s: _replace(s, NU, M1_REFUSAL_NOW, 'Plugin.Log.LogWarning($"[CHAT-MOD] {surface} refused: {text}");')), ctl)
    _check(_m1, _m("M-M1-result the text ShowModerationResult is given is written again (ShowModerationOk)",
                   lambda s: _replace(s, NU, M1_OK_NOW, 'Plugin.Log.LogInfo($"[CHAT-MOD] {message}");')), ctl)
    _check(_m1, _m("M-M1-unmute ConfirmChatUnmute's completion writes the target's name",
                   lambda s: _replace(s, NU, M1_UNMUTE_NOW, M1_UNMUTE_NOW.replace("(mtk, ok, resp) => ShowModerationResult(", '(mtk, ok, resp) => { Plugin.Log.LogInfo("[CHAT-MOD] unmute " + who); ShowModerationResult(', 1).replace(", resp))));", ", resp); })));", 1))), ctl)
    _check(_m1, _m("M-M1-status the check-status completion writes the Steam id again",
                   lambda s: _replace(s, AC, M1_STATUS_NOW, 'Plugin.Log.LogInfo($"[ADMIN] check-status for {steamId}: is_admin={admin} chat_moderator={IsChatModerator}");')), ctl)


def test_m1_the_census_is_red_for_a_name_written_through_a_helper_the_closure_reaches():
    ctl = _comment_in(NU, CTL)
    helper = ("        private static void PlantNoteTarget(string label)\n        {\n"
              "            Plugin.Log.LogInfo(\"[PLANT] \" + label);\n        }\n\n")
    plant = _m("M-M1-plant a helper of a helper writes the name it is handed",
               lambda s: _replace(s, NU, PLANT_AT, helper + PLANT_AT + "            PlantNoteTarget(okText);\n"))
    _check(_m1, plant, ctl)
    try:
        _m1(plant(_tree()))
    except AssertionError as e:
        assert "PlantNoteTarget" in str(e), "the plant's red line does not name the helper: %s" % e

"""ROSTER-OWNER-1, the client half: the admin roster readers moved out of
ApiClient into plugin/AdminRosterRules.cs (ruling Q4, form A).

Required behaviour:
  * Each moved member's body is byte-equal to its body in plugin/ApiClient.cs
    at the lane's base (BASE), and to its body at the tag v1.41.0 (TAG). At
    the base every moved body is already equal to the tag's, so no member is
    held to the base alone.
  * ApiClient keeps a one-line forwarder for each, under the old name,
    signature and access, so no call site changes.
  * AdminUserEntry is copied, not moved: callers name ApiClient.AdminUserEntry.
    The copy's declaration equals ApiClient's (now and at BASE and TAG), and
    ApiClient's ParseAdminUsers forwarder copies every field it declares.

  * ParseViewerIsOwner is new in the lane (no body at BASE or TAG); it lives
    in AdminRosterRules with a one-line forwarder in ApiClient.
  * T10 executes the shipped readers in tools/client-rules-harness (suite
    `adminroster`), with a mutant flag reader that must fail.
  * ro-r1 item 4 (B9): each confirmation the owner rows open passes
    OpenConfirm an I18n.TrF call on one plain literal, the form of the
    file's translated confirm, so the generator makes its key. One mutant
    per statement puts the tip's text, built in place, back into a copy.

The source rows read the files and git; each comparison has a control that
changes one byte and must be seen (#391). The T10 row needs the harness build
(dotnet opt-in) and skips where that is not opted into.
"""

import re
import subprocess
from pathlib import Path

import pytest

from _cs_structure import mask_code
from release_commits import COMMITS

REPO = Path(__file__).resolve().parents[2]
PLUGIN = REPO / "plugin"
BASE = "ff3766cdc711c3c90cc8b333cbe502b3634f7137"
TAG = COMMITS["v1.41.0"]
RULES = "AdminRosterRules"

# (name, the signature in ApiClient.cs at BASE). In AdminRosterRules.cs the
# access word is `internal`; the rest of the signature is the same.
MOVED = [
    ("ParseAdminUsers", "private static List<AdminUserEntry> ParseAdminUsers(string json)"),
    ("LocateArray", "private static bool LocateArray(string json, string key, out int open, out int close)"),
    ("FindKeyOutsideStrings", "private static int FindKeyOutsideStrings(string json, string key)"),
    ("ExtractJsonString", "private static string ExtractJsonString(string json, string key)"),
    ("FindMatchingBracketStringAware", "internal static int FindMatchingBracketStringAware(string s, int openPos)"),
    ("SliceTopLevelObjects", "private static List<string> SliceTopLevelObjects(string json)"),
]
ENTRY = "public class AdminUserEntry"


def _norm(text):
    return text.lstrip("﻿").replace("\r\n", "\n")


def _plugin(name):
    return _norm((PLUGIN / name).read_text(encoding="utf-8"))


def _at(ref, rel="plugin/ApiClient.cs"):
    proc = subprocess.run(["git", "-C", str(REPO), "show", ref + ":" + rel], capture_output=True)
    assert proc.returncode == 0, ("git show failed; this test needs the lane's base and the tag",
                                  ref, proc.stderr.decode("utf-8", "replace")[-400:])
    return _norm(proc.stdout.decode("utf-8"))


def _internal(signature):
    return "internal " + signature.split(" ", 1)[1]


def _member(src, signature, masked=None):
    """(start, body_start, end) of the one member that begins with
    `signature`: through its closing brace, or through the `;` of an
    expression body. Read over the masked source, so a brace or `;` inside a
    literal or a comment does not count."""
    masked = mask_code(src) if masked is None else masked
    assert masked.count(signature) == 1, ("member start not unique", signature, masked.count(signature))
    start = masked.index(signature)
    k = start + len(signature)
    while masked[k] in " \t\n\r":
        k += 1
    if masked.startswith("=>", k):
        return start, start + len(signature), masked.index(";", k) + 1
    assert masked[k] == "{", ("no body after", signature, masked[k:k + 40])
    depth = 0
    for i in range(k, len(masked)):
        if masked[i] == "{":
            depth += 1
        elif masked[i] == "}":
            depth -= 1
            if depth == 0:
                return start, start + len(signature), i + 1
    raise AssertionError(("member not closed", signature))


def _body(src, signature, masked=None):
    _s, b, e = _member(src, signature, masked)
    return src[b:e]


def _differences(rules_src, ref_src):
    """The moved members whose body in `rules_src` is not byte-equal to the
    one in `ref_src` (an ApiClient.cs text), and the entry declaration."""
    rm, am = mask_code(rules_src), mask_code(ref_src)
    out = [name for name, sig in MOVED
           if _body(rules_src, _internal(sig), rm) != _body(ref_src, sig, am)]
    if _body(rules_src, ENTRY, rm) != _body(ref_src, ENTRY, am):
        out.append("AdminUserEntry")
    return out


def test_each_moved_body_is_byte_equal_to_the_base_and_to_the_tag():
    rules = _plugin(RULES + ".cs")
    assert _differences(rules, _at(BASE)) == []
    assert _differences(rules, _at(TAG)) == []


def test_at_the_base_no_moved_body_differs_from_the_tag():
    """So the hand-in names no member that is held to the base alone."""
    base, tag = _at(BASE), _at(TAG)
    bm, tm = mask_code(base), mask_code(tag)
    differ = [name for name, sig in MOVED if _body(base, sig, bm) != _body(tag, sig, tm)]
    assert differ == []


def test_the_compare_sees_a_one_byte_change():
    """The control: one byte changed in one moved body is named, and only it."""
    rules = _plugin(RULES + ".cs")
    needle = "                                        i += 6;\n"
    assert rules.count(needle) == 1, "the control's needle moved"
    mutant = rules.replace(needle, needle.replace("6", "5"))
    assert _differences(mutant, _at(BASE)) == ["ExtractJsonString"]
    entry_mutant = rules.replace("granted_at, notes;", "granted_at, note;", 1)
    assert entry_mutant != rules
    assert _differences(entry_mutant, _at(BASE)) == ["AdminUserEntry"]


def _purity_problems(rules):
    """(where, what) for each way the rules file's text is not pure: its
    usings, a Unity/Photon/BepInEx/state word, the entry declaration, a
    member-level field, a member that is not static. Empty when pure."""
    code = mask_code(rules)
    out = []
    usings = re.findall(r"^using ([\w.]+);", code, re.M)
    if usings != ["System.Collections.Generic"]:
        out.append(("usings", usings))
    words = [w for w in ("UnityEngine", "Photon", "BepInEx", "Plugin.", "static readonly", "Coroutine")
             if w in code]
    if words:
        out.append(("words", words))
    decls = [d.strip() for d in re.findall(
        r"^        (?:internal|private|public|protected|static|readonly|const)\b[^\n]*", code, re.M)]
    if ENTRY not in decls:
        out.append(("entry", decls))
    # A field unless a parenthesis stands before its first `=`: an
    # initializer's call (`= new List<string>()`) does not make a method.
    fields = [d for d in decls if d != ENTRY and "(" not in d.split("=", 1)[0]]
    if fields:
        out.append(("fields", fields))
    unstatic = [d for d in decls if d != ENTRY and " static " not in " " + d]
    if unstatic:
        out.append(("static", unstatic))
    return out


def _inserted(text, anchor, insert):
    """`text` with `insert` put just before `anchor`, which stands exactly once."""
    assert text.count(anchor) == 1, ("insertion point not unique", anchor, text.count(anchor))
    return text.replace(anchor, insert + anchor)


def test_the_rules_file_is_pure():
    """No Unity type, no field: nothing but the entry's fields and the
    static members, under `using System.Collections.Generic` alone."""
    assert _purity_problems(_plugin(RULES + ".cs")) == []


def test_the_purity_check_goes_red_on_a_using_and_on_a_field():
    """The control: the same check on the real file (no problem), on a copy
    with `using UnityEngine;` added (red at the usings), on a copy with one
    member-level field added and on a copy with one member-level field with
    a constructor initializer added (each red at the fields, and only
    there)."""
    rules = _plugin(RULES + ".cs")
    assert _purity_problems(rules) == []
    with_using = _inserted(rules, "namespace CompetitiveRounds\n", "using UnityEngine;\n\n")
    assert [w for w, _ in _purity_problems(with_using)] == ["usings", "words"], _purity_problems(with_using)
    with_field = _inserted(rules, "        internal static List<AdminUserEntry> ParseAdminUsers(string json)\n",
                           "        private static int probeCount;\n\n")
    assert _purity_problems(with_field) == [("fields", ["private static int probeCount;"])], \
        _purity_problems(with_field)
    with_init = _inserted(rules, "        internal static List<AdminUserEntry> ParseAdminUsers(string json)\n",
                          "        private static List<string> probeList = new List<string>();\n\n")
    assert _purity_problems(with_init) == [
        ("fields", ["private static List<string> probeList = new List<string>();"])], _purity_problems(with_init)


def test_apiclient_keeps_a_one_line_forwarder_under_each_old_signature():
    client = _plugin("ApiClient.cs")
    cm = mask_code(client)
    for name, sig in MOVED:
        s, _b, e = _member(client, sig, cm)
        line = client[s:e]
        assert "\n" not in line, (name, line)
        assert line.startswith(sig + " => " + RULES + "." + name + "("), (name, line)
    # The entry stays ApiClient's own, equal to the copy.
    assert _body(client, ENTRY, cm) == _body(_plugin(RULES + ".cs"), ENTRY)


def test_the_parse_forwarder_copies_every_field_the_entry_declares():
    client = _plugin("ApiClient.cs")
    decl = _body(client, ENTRY)
    fields = re.findall(r"\w+", decl.split("public string", 1)[1].split(";", 1)[0])
    assert len(fields) == 6, fields
    s, _b, e = _member(client, MOVED[0][1])
    line = client[s:e]
    copied = re.findall(r"(\w+) = e\.(\w+)", line)
    assert sorted(copied) == sorted((f, f) for f in fields), copied


# -- ParseViewerIsOwner: new in the lane -------------------------------------

VIEWER = "internal static bool ParseViewerIsOwner(string json)"
VIEWER_FORWARDER = ("private static bool ParseViewerIsOwner(string json)"
                    " => " + RULES + ".ParseViewerIsOwner(json);")


def test_parse_viewer_is_owner_is_new_and_lives_in_the_rules_file():
    """New in the lane: no member of the name at BASE or TAG, so there is no
    body to hold it equal to. It lives in AdminRosterRules beside the readers
    it uses; ApiClient carries the one-line forwarder its fetch calls."""
    for ref in (BASE, TAG):
        assert "ParseViewerIsOwner" not in _at(ref), ref
    rules = _plugin(RULES + ".cs")
    body = _body(rules, VIEWER)
    assert "FindKeyOutsideStrings(json, key)" in mask_code(body), body
    client = _plugin("ApiClient.cs")
    s, _b, e = _member(client, "private static bool ParseViewerIsOwner(string json)")
    assert client[s:e] == VIEWER_FORWARDER, client[s:e]


# -- T10: the shipped readers, executed in the client rules harness ----------

from test_client_rules_harness import _suites, harness_run  # noqa: E402,F401  (the module fixture)

ADMIN_ROSTER_CASES = tuple("real: " + n for n in (
    "no key: the list holds both admins, every field",
    "no key: the flag reads false",
    "key true: the list equals the list without the key",
    "key true: the flag reads true",
    "key true after a space before its colon: the list is unchanged",
    "key false: the list is unchanged",
    "key false: the flag reads false",
    'key holding the string "true": the flag reads false',
    "a name holding the key's text: the list carries the name as text",
    "a name holding the key's text, no key: the flag reads false",
    "a name holding the key's text, then a real false: the flag reads false",
    "a name holding the key's text, then a real true: the flag reads true",
    "a name holding the key's text, then a real true: the list is unchanged",
    "a note holding the key's text: the list carries the note as text",
    "a note holding the key's text, no key: the flag reads false",
    "an empty body: an empty list and false",
)) + ("mutant (a reader that takes the key's text inside a name) fails exactly its cases",)


def test_t10_the_roster_list_and_owner_flag_on_the_shipped_readers(harness_run):
    """The suite `adminroster` (tools/client-rules-harness/
    AdminRosterRulesCases.cs) on AdminRosterRules as shipped: the list is
    the same with and without viewer_is_owner, the flag reads true only at a
    real key, and a name or a note holding the key's text reads as text. The
    mutant flag reader, which finds the key's text anywhere, fails exactly
    the three cases where that text sits in a name or a note with no real
    true. Each named case printed PASS, and the suite ran exactly these."""
    suites = _suites(harness_run)
    assert "adminroster" in suites, harness_run.stdout[-4000:]
    run, fail, verdict = suites["adminroster"]
    assert (run, fail, verdict) == (len(ADMIN_ROSTER_CASES), 0, "PASS"), harness_run.stdout[-4000:]
    printed = re.findall(r"^\[adminroster\] (PASS|FAIL) \| case=([^|]+?) \|", harness_run.stdout, re.M)
    assert sorted(name for _, name in printed) == sorted(ADMIN_ROSTER_CASES), printed
    assert {v for v, _ in printed} == {"PASS"}, printed


# -- ro-r1 item 4 (B9): the owner rows' two confirmation texts ----------------
#
# Each confirmation the owner rows open passes OpenConfirm an I18n.TrF call
# whose text is one plain literal, the form of the file's translated confirm
# (the broadcast's, NativeUI.Admin.cs:1740-1741). tools/i18n_extract.py harvests
# argument 0 of every I18n.TrF call, so the generator makes the key; no text
# is built in place ($"..." or a + of literals).

CONFIRM_METHODS = ("StartAdminRosterAddFlow", "ConfirmAdminRosterRemove")
_TRF_ON_ONE_LITERAL = re.compile(r'I18n\.TrF\(\s*"(?:[^"\\\n]|\\.)*"\s*[,)]')
# {method: (its text as the lane writes it, the text the tip built in place)}
CONFIRM_TEXTS = {
    "StartAdminRosterAddFlow": (
        '                    I18n.TrF("Add this Steam ID to the admin list?\\n\\n{0}\\n\\n'
        'They can use every admin control at once.",\n'
        '                             AdminDisplay(target, 40)),\n',
        '                    $"Add this Steam ID to the admin list?\\n\\n{AdminDisplay(target, 40)}\\n\\n"\n'
        '                    + "They can use every admin control at once.",\n'),
    "ConfirmAdminRosterRemove": (
        '                I18n.TrF("Remove from the admin list?\\n\\n{0}\\n{1}\\n\\n'
        'Their admin controls stop at once.", who, targetSteamId),\n',
        '                $"Remove from the admin list?\\n\\n{who}\\n{targetSteamId}\\n\\n'
        'Their admin controls stop at once.",\n'),
}


def _confirm_text(src, method):
    """The text argument of the one OpenConfirm call in `method`: from just
    after `CompetitiveUI.OpenConfirm(` up to its callback's `() =>`."""
    head = "private static void %s(" % method
    assert src.count(head) == 1, (method, "method start not unique", src.count(head))
    start = src.index(head)
    body = src[start:src.index("\n        }\n", start)]
    assert body.count("CompetitiveUI.OpenConfirm(") == 1, (method, body.count("CompetitiveUI.OpenConfirm("))
    return body.split("CompetitiveUI.OpenConfirm(", 1)[1].split("() =>", 1)[0].strip()


def check_confirm_texts(src):
    """Each owner-row confirmation's text is an I18n.TrF call on one plain
    literal; a text built in place is named with its method. Both checks
    raise their tuple (method, why, text) explicitly: pytest rewrites a bare
    assert in a test module, and args[0] would reach the caller as one string."""
    for method in CONFIRM_METHODS:
        text = _confirm_text(src, method)
        if not _TRF_ON_ONE_LITERAL.match(text):
            raise AssertionError((method, "not an I18n.TrF call on one literal", text[:120]))
        if '$"' in text or '" +' in text or '+ "' in text:
            raise AssertionError((method, "a text built in place", text[:120]))


# CLIENT-FOLD-7: the client fold draws the admin roster as rows on the admin
# Server page, so the two owner flows live in plugin/NativeUI.Admin.cs (the
# port after merge 2, ruling Q1); the texts are the lane's, unchanged.
def test_the_owner_rows_confirmation_texts_go_through_trf():
    check_confirm_texts(_plugin("NativeUI.Admin.cs"))


@pytest.mark.parametrize("method", CONFIRM_METHODS)
def test_the_confirmation_check_names_a_text_built_in_place(method, capsys):
    """One mutant per statement: the method's text as the tip built it, put
    back into the check's own copy of NativeUI.cs (the lane's text standing
    once), turns the check red and names that method. No file is changed."""
    src = _plugin("NativeUI.Admin.cs")
    check_confirm_texts(src)                                                 # control before
    now, tip = CONFIRM_TEXTS[method]
    assert src.count(now) == 1, (method, "the lane's text stands %d times" % src.count(now))
    with pytest.raises(AssertionError) as e:
        check_confirm_texts(src.replace(now, tip))
    assert e.value.args and e.value.args[0][0] == method, e.value.args
    with capsys.disabled():
        print("\nRED check_confirm_texts [%s]: %s" % (method, " ".join(str(e.value).split())[:110]))
    check_confirm_texts(src)                                                 # control after

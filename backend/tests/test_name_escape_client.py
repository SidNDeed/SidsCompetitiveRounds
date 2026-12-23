"""A name with a TAB or another control character does not make the server refuse the
request it stands in: the match reports, the queues and the lobbies write it with
Escape, which leaves nothing in the text that JSON forbids.

Nothing here compiles C#. The writer is read out of ApiClient.cs (its `case` lines and
its default, or a chain of Replace calls) and run in Python on every control character.
"""
import ast
import json
import pathlib
import re

from _cs_structure import code_of

API = pathlib.Path(__file__).resolve().parents[2] / "plugin" / "ApiClient.cs"
SIMPLE = "private static string Escape(string s)"
FULL = "private static string JsonEscapeFull(string s)"
LITERAL = r'("(?:\\.|[^"\\])*")'
# The names of the four match reports, 1v1 (two), 2v2, 1v2 and FFA.
NAMES = ("{Escape(p1Name)}", "{Escape(p2Name)}", "{Escape(name)}", "{Escape(nm)}",
         '{Escape(p.displayName ?? "Player")}')
MEND = "return JsonEscapeFull(s);"
BEFORE = r'return s.Replace("\\", "\\\\").Replace("\"", "\\\"").Replace("\n", "\\n").Replace("\r", "\\r");'


def _src():
    return API.read_text(encoding="utf-8-sig").replace("\r\n", "\n")


def _writer(src, signature=SIMPLE):
    """The C# method as a Python function."""
    body = code_of(src, signature)
    if signature != FULL and MEND in body:
        return _writer(src, FULL)
    pairs = [(ast.literal_eval(a), ast.literal_eval(b))
             for a, b in re.findall(r"\.Replace\(" + LITERAL + ", " + LITERAL + r"\)", body)]
    if pairs:
        def chain(text):
            for old, new in pairs:
                text = text.replace(old, new)
            return text
        return chain
    cases = {ast.literal_eval(c): ast.literal_eval(t) for c, t in
             re.findall(r"case ('(?:\\.|[^'\\])'):\s*sb\.Append\(" + LITERAL + r"\); break;", body)}
    assert cases, body
    rest = r'if (c < 0x20 || c == 0x7F) sb.Append($"\\u{(int)c:x4}"); else sb.Append(c);' in " ".join(body.split())

    def full(text):
        return "".join(cases.get(c, "\\u%04x" % ord(c) if rest and (ord(c) < 0x20 or ord(c) == 0x7F) else c)
                       for c in text)
    return full


def _refused(src):
    """The characters that make a body with them in a name no JSON, or another name."""
    write, bad = _writer(src), []
    for code in list(range(0x20)) + [0x22, 0x5C, 0x7F]:
        name = "a" + chr(code) + "b"
        try:
            ok = json.loads('{"display_name":"' + write(name) + '"}') == {"display_name": name}
        except ValueError:
            ok = False
        if not ok:
            bad.append(code)
    return bad


def test_no_character_of_a_name_breaks_the_request():
    src = _src()
    assert _refused(src) == []
    assert src.count(MEND) == 1
    before = _refused(src.replace(MEND, BEFORE))
    assert 0x09 in before and 0x1B in before, "the check does not see the writer of before"


def test_an_ordinary_name_gives_the_same_bytes_as_before():
    src = _src()
    now, before = _writer(src), _writer(src.replace(MEND, BEFORE))
    for name in ("Player", "a b-c_d.e", 'say "hi"', "back\\slash", "\u00c5sa \u0416\u0435\u043d\u044f \u4e2d\u6587", "\U0001f600 <b>", ""):
        assert now(name) == before(name)


def test_the_match_reports_write_their_names_with_it():
    src = _src()
    for name in NAMES:
        assert '\\"display_name\\":\\"' + name + '\\"' in src, name

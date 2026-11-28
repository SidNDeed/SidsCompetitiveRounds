"""CLIENT-FOLD-6 FIX 1B R2: the census of every toast call site in plugin/ (the top folder's .cs files).

A site is a call of ShowNotification, ShowNotificationCritical or ShowAdminNotification (the name not preceded by
a word character, so `CompetitiveUI.ShowNotification(` counts) in code with comments and strings blanked
(mask_code), a declaration excluded. Each site is keyed by (kind, file, member): kind "admin" for
ShowAdminNotification (an admin page's toast, routed through the admin mark), "plain" for the two others; member
is the innermost method whose block holds the call ("-" for a call outside any method head this reads, such as a
field initialiser's lambda)."""
import re
from pathlib import Path

from _cs_structure import mask_code

PLUGIN = Path(__file__).resolve().parents[2] / "plugin"
TOAST = re.compile(r"(?<![\w])(ShowNotification|ShowNotificationCritical|ShowAdminNotification)\s*\(")
DECL = re.compile(r"(?:void|bool|string|int|static)\s+$")
HEAD = re.compile(r"(?:(?:public|private|internal|protected|static|override|virtual|async|unsafe|extern|sealed)\s+)+"
                  r"[\w<>\[\],.?\s]+?\s+(\w+)\s*\([^;{}]*\)\s*(?:where[^{]*)?\{")


def _members(m):
    out = []
    for h in HEAD.finditer(m):
        ob, depth = h.end() - 1, 0
        for i in range(ob, len(m)):
            if m[i] == "{":
                depth += 1
            elif m[i] == "}":
                depth -= 1
                if depth == 0:
                    out.append((h.group(1), h.start(), i + 1))
                    break
    return out


def plugin_texts():
    return {p.name: p.read_text(encoding="utf-8-sig") for p in sorted(PLUGIN.glob("*.cs"))}


def census(texts):
    """{(kind, file, member): count} over the given {file name: source text}."""
    rows = {}
    for f, t in texts.items():
        m = mask_code(t)
        spans = None
        for mo in TOAST.finditer(m):
            if DECL.search(m[max(0, mo.start() - 40):mo.start()]):
                continue
            if spans is None:
                spans = _members(m)
            enc = [x for x in spans if x[1] <= mo.start() < x[2]]
            meth = min(enc, key=lambda x: x[2] - x[1])[0] if enc else "-"
            key = ("admin" if mo.group(1) == "ShowAdminNotification" else "plain", f, meth)
            rows[key] = rows.get(key, 0) + 1
    return rows

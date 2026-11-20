"""No reader shows a not-recorded observation as a measured zero (client fold fix 1, R2-M1).

An observation the report's declaration refuses is stored as NULL beside the
recorded fields of the same blob (test_observation_not_recorded.py). Each
reader below was found by the census of every reader of the blob columns and
the two point fields; the ones that turned a NULL into a measured 0 or a ratio
are held here:

* the bot's game stats line (discord_bot.cmd_game): a ratio only when both
  operands were recorded, "not recorded" beside a recorded one, never "0%";
* the server's 2v2 history telemetry map (team all-series-paged): the five
  counters are served as null, not `value or 0` (a census over every dict
  literal of main.py that serves one of those keys);
* the fold client: the 2v2 and FFA parses read the five counters as nullable
  (RECORD_NONE), and the three rows that print a hit or block ratio print it
  only when both of its operands were recorded.

The released client reads a JSON null for these keys as 0 with its own
ExtractJsonInt (no exception), so it keeps showing 0 there until the next
client: display only.
"""
import ast
import inspect
import re
import textwrap
from pathlib import Path

import pytest

import discord_bot as bot
import main

ROOT = Path(main.__file__).resolve().parents[2]
PLUGIN = ROOT / "plugin"
COUNTERS = ("ping_avg", "bullets_fired", "bullets_hit", "blocks_activated", "blocks_successful")


def _read(name):
    return (PLUGIN / name).read_text(encoding="utf-8").replace("\r\n", "\n")


# ── the bot ────────────────────────────────────────────────────────────────────

def _ratio_problems(ratio_part):
    out = []
    for args, want in ((("Hit", None, 10), "Hit not recorded"), (("Hit", 4, None), "Hit not recorded"),
                       (("Block", None, None), ""), (("Hit", 4, 10), "Hit 40% (4/10)"),
                       (("Block", 0, 0), "Block 0% (0/0)"), (("Block", 3, 5), "Block 60% (3/5)")):
        got = ratio_part(*args)
        if got != want:
            out.append("%r -> %r, want %r" % (args, got, want))
    return out


def _line_problems(src):
    out = []
    if '_ratio_part("Hit", bh, bf)' not in src or '_ratio_part("Block", bs, ba)' not in src:
        out.append("cmd_game does not build the ratios through _ratio_part")
    if re.search(r"\{b[hfsa] or 0\}", src):
        out.append("cmd_game prints an operand that was not recorded as 0")
    return out


def _mutated(fn, old, new):
    src = textwrap.dedent(inspect.getsource(fn))
    assert src.count(old) == 1, old
    ns = dict(vars(bot))
    exec(compile(src.replace(old, new), "<mutant>", "exec"), ns)
    return ns[fn.__name__]


def test_the_bot_prints_a_ratio_only_when_both_operands_were_recorded():
    assert _ratio_problems(bot._ratio_part) == []
    assert _line_problems(inspect.getsource(getattr(bot.cmd_game, 'callback', bot.cmd_game))) == []


def test_a_bot_ratio_with_a_not_recorded_operand_read_as_0_reds():
    mutant = _mutated(bot._ratio_part, '    if num is None or den is None:\n        return f"{label} not recorded"\n', "")
    assert _ratio_problems(mutant), "the mutant (None read as 0) passed"


def test_the_old_stats_line_reds():
    old = ('lines.append(f"Hit {_pct(bh, bf):.0f}% ({bh or 0}/{bf or 0}) · '
           'Block {_pct(bs, ba):.0f}% ({bs or 0}/{ba or 0})")')
    src = inspect.getsource(getattr(bot.cmd_game, 'callback', bot.cmd_game))
    assert _line_problems(src.replace('_ratio_part("Hit", bh, bf)', "").replace("lines.append(\" · \".join(_ratios))", old))


# ── the server's transports ───────────────────────────────────────────────────

def _or_zero(node):
    return isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or) and \
        isinstance(node.values[-1], ast.Constant) and node.values[-1].value == 0


def _transport_problems(text):
    """Every dict literal of main.py that serves one of the five counters under its own
    key serves the stored value as it is: never `value or 0`."""
    out, seen = [], 0
    for node in ast.walk(ast.parse(text)):
        if not isinstance(node, ast.Dict):
            continue
        for k, v in zip(node.keys, node.values):
            if isinstance(k, ast.Constant) and k.value in COUNTERS:
                seen += 1
                if _or_zero(v):
                    out.append("line %d serves %s as %s" % (v.lineno, k.value, ast.unparse(v)))
    if seen < 10:
        out.append("the census found %d serving sites (the 2v2 map and the FFA recent list hold 10)" % seen)
    return out


def test_no_transport_serves_a_not_recorded_counter_as_0():
    assert _transport_problems(Path(main.__file__).read_text(encoding="utf-8")) == []


def test_the_2v2_history_map_serving_or_0_reds():
    text = Path(main.__file__).read_text(encoding="utf-8")
    old = '"bullets_hit": t["bullets_hit"],'
    assert text.count(old) == 1
    probs = _transport_problems(text.replace(old, '"bullets_hit": t["bullets_hit"] or 0,'))
    assert any("bullets_hit" in p for p in probs), probs


# ── the fold client ───────────────────────────────────────────────────────────

def _block(text, opener):
    at = text.index(opener)
    return text[at:text.index("};", at)]


def _client_problems(api, ui, psr):
    out = []
    for opener in ("new TeamPlayerTele", "new FfaRecentPlayer"):
        blk = _block(api, opener)
        for key in COUNTERS:
            if not re.search(r"\b%s = ExtractNullableInt\(\w+, \"%s\"\)" % (key, key), blk):
                out.append("%s does not read %s as nullable" % (opener, key))
    tele = _block(api, "public class TeamPlayerTele")
    for want in ("public bool HitRecorded() { return bullets_fired >= 0 && bullets_hit >= 0; }",
                 "public bool BlockRecorded() { return blocks_activated >= 0 && blocks_successful >= 0; }"):
        if want not in tele:
            out.append("TeamPlayerTele lacks %s" % want)
    if '(tele.HitRecorded() ? $"Hit {hp:F0}% " : "") + (tele.BlockRecorded() ? $"Blk {bp:F0}%" : "")' not in ui:
        out.append("the 2v2 history row prints a ratio without both operands")
    if "Hit {hp:F0}% Blk {bp:F0}%" in ui:
        out.append("the 2v2 history row keeps the ungated ratio pair")
    if "if(player.bullets_fired>0&&player.bullets_hit>=0)" not in ui \
            or "if(player.blocks_activated>0&&player.blocks_successful>=0)" not in ui:
        out.append("the FFA row prints a ratio without both operands")
    if "string ratios = tele.HitRecorded() && tele.BlockRecorded()" not in psr \
            or ": tele.HitRecorded() ? " not in psr or ": tele.BlockRecorded() ? " not in psr:
        out.append("the session report's 2v2 row prints a ratio without both operands")
    return out


def _client():
    return _read("ApiClient.cs"), _read("NativeUI.cs"), _read("PostSessionReport.cs")


def test_the_fold_client_reads_the_counters_as_nullable_and_gates_each_ratio():
    assert _client_problems(*_client()) == []


_CLIENT_MUTANTS = [
    ("team-parse", 0, 'bullets_hit = ExtractNullableInt(ob, "bullets_hit")', 'bullets_hit = ExtractJsonInt(ob, "bullets_hit")',
     "new TeamPlayerTele does not read bullets_hit"),
    ("ffa-parse", 0, 'blocks_successful = ExtractNullableInt(pObj, "blocks_successful")',
     'blocks_successful = ExtractJsonInt(pObj, "blocks_successful")', "new FfaRecentPlayer does not read blocks_successful"),
    ("team-row", 1, '(tele.HitRecorded() ? $"Hit {hp:F0}% " : "")', '$"Hit {hp:F0}% "', "the 2v2 history row"),
    ("ffa-row", 1, "if(player.bullets_fired>0&&player.bullets_hit>=0)", "if(player.bullets_fired>0)", "the FFA row"),
    ("report-row", 2, "string ratios = tele.HitRecorded() && tele.BlockRecorded()", "string ratios = true",
     "the session report's 2v2 row"),
]


@pytest.mark.parametrize("case", _CLIENT_MUTANTS, ids=[c[0] for c in _CLIENT_MUTANTS])
def test_each_client_reader_reds_on_its_mutant(case):
    _cid, which, old, new, want = case
    files = list(_client())
    assert files[which].count(old) == 1, old
    files[which] = files[which].replace(old, new)
    probs = _client_problems(*files)
    assert any(p.startswith(want) for p in probs), probs


def test_control_a_comment_changes_no_reader():
    api, ui, psr = _client()
    assert _client_problems(api + "\n// control\n", ui, psr) == []

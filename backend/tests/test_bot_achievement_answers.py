"""The two answers about achievements that the bot gives on Discord (`answer`)
and in the game's chat (`short`), against the table that pays them.

Both said "40 achievements" while main.py had 55, and named two trophies as the
only ones above 100 gold while 26 were. So neither gives a count: a new
achievement makes it wrong, and the list under the Discord answer is not the
whole one. The full list is the game's own. Both files are read as text; no
import of either.
"""

import ast
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.join(HERE, "..")


def _assigned(rel):
    """name -> value node of a file's assignments at module level."""
    with open(os.path.join(BACKEND, rel), encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    return {t.id: n.value for n in tree.body if isinstance(n, ast.Assign)
            for t in n.targets if isinstance(t, ast.Name)}


def pays():
    """The amounts that the achievements of today pay, sorted."""
    main = _assigned(os.path.join("api", "main.py"))
    default, over, defs = (ast.literal_eval(main[name]) for name in (
        "ACHIEVEMENT_GOLD", "ACHIEVEMENT_GOLD_OVERRIDES", "ACHIEVEMENT_DEFS"))
    assert set(over) <= set(defs), sorted(set(over) - set(defs))
    return sorted({over.get(key, default) for key in defs})


def texts():
    """key -> {"answer", "short"} of the entries whose texts are plain strings."""
    bot, out = _assigned("discord_bot.py"), {}
    for entry in bot["FAQ_ENTRIES"].elts:
        fields = {k.value: v for k, v in zip(entry.keys, entry.values) if isinstance(k, ast.Constant)}
        out[fields["key"].value] = {
            name: (bot[v.id] if isinstance(v, ast.Name) and v.id in bot else v).value
            for name, v in fields.items() if name in ("answer", "short")
            and isinstance(bot.get(v.id) if isinstance(v, ast.Name) else v, ast.Constant)}
    return out


def both():
    ours = texts()["achievements"]
    assert sorted(ours) == ["answer", "short"]
    return ours["answer"].partition("\n")[0], ours["short"]


def test_each_answer_names_every_amount_and_no_other():
    for said in both():
        assert sorted({int(g) for g in re.findall(r"(\d+)g\b", said)}) == pays(), said


def test_no_answer_gives_a_count():
    for name, said in texts()["achievements"].items():
        assert re.findall(r"\b\d+\**\s+(?:[\w-]+\s+)?(?:achievements|challenges)\b", said, re.I) == [], name


def test_each_answer_sends_the_player_to_the_games_own_list():
    first, short = both()
    assert "full list and your progress are in-game: **F5 → Achievements**" in first
    assert first.endswith("Some of them:")
    assert "Full list + your progress: F5 -> Achievements." in short


def test_both_answers_fit_where_they_are_sent():
    ours = texts()["achievements"]
    assert len(ours["answer"]) <= 4096 and len(ours["short"]) <= 460

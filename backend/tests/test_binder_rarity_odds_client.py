"""Bug 459: the binder's Rarity sort orders prints by the chance of pulling
them, rarest first (plugin/BinderSortRules.cs, PrintChance). The order itself
is EXECUTED by BinderSortRules.SelfTest under tools/client-rules-harness and
gated by test_client_rules_harness.py.

What this file holds is the one thing the harness cannot see: that the
client's copy of the pack odds equals the server's, which is what makes the
sort "true". The server rolls with backend/api/player_cards.py PC_ECONOMY
(tier_pct, foil_pct, signed_pct); the client's TierPct is indexed by
RarityOrder, legendary first (BinderSortRules.RarityOrder, which
PlayerCardsUI.RarityOrder delegates to). A change to either
side alone fails here. test_constants_mutant_fails changes one client number
and requires the check to fail.

It also holds SelfTest case (a)'s hand-written order of the twenty kinds of
print (band x foil x signed) equal to the order the server's numbers give, so
that literal is an independent expectation rather than a copy of PrintChance.
"""
import ast
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
SERVER = ROOT / "backend" / "api" / "player_cards.py"
CLIENT = ROOT / "plugin" / "BinderSortRules.cs"
BANDS = ("legendary", "epic", "rare", "uncommon", "common")


def _server_odds():
    tree = ast.parse(SERVER.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(t, ast.Name) and t.id == "PC_ECONOMY" for t in targets):
                eco = ast.literal_eval(node.value)
                return [float(eco["tier_pct"][b]) for b in BANDS], float(eco["foil_pct"]), float(eco["signed_pct"])
    raise AssertionError("PC_ECONOMY not found as a literal in player_cards.py")


def _client_odds(src):
    m = re.search(r"static readonly double\[\] TierPct = \{([^}]*)\};", src)
    f = re.search(r"const double FoilPct = ([0-9.]+);", src)
    s = re.search(r"const double SignedPct = ([0-9.]+);", src)
    if not (m and f and s):
        return None
    return [float(x) for x in m.group(1).split(",")], float(f.group(1)), float(s.group(1))


def _problems(src):
    client = _client_odds(src)
    if client is None:
        return ["BinderSortRules.cs no longer declares TierPct, FoilPct and SignedPct"]
    server = _server_odds()
    probs = []
    if client[0] != server[0]:
        probs.append("tier odds differ: client %s, server %s (legendary first)" % (client[0], server[0]))
    if client[1] != server[1]:
        probs.append("foil odds differ: client %s, server %s" % (client[1], server[1]))
    if client[2] != server[2]:
        probs.append("signed odds differ: client %s, server %s" % (client[2], server[2]))
    return probs


def _client_src():
    return CLIENT.read_text(encoding="utf-8-sig").replace("\r\n", "\n")


def test_client_odds_equal_the_server_odds():
    assert _problems(_client_src()) == []


def test_constants_mutant_fails():
    # The mutant is derived from the value the client declares today, so a
    # change made to both sides at once still has a mutant to fail on.
    src = _client_src()
    m = re.search(r"internal const double SignedPct = ([0-9.]+);", src)
    assert m, "SignedPct is not declared"
    old = m.group(0)
    assert src.count(old) == 1
    mutant = "internal const double SignedPct = %r;" % (float(m.group(1)) * 10.0)
    assert mutant != old
    assert _problems(src.replace(old, mutant)) != []


def _rarity_case_body(src):
    m = re.search(r"case Mode\.Rarity:(.*?)break;", src, re.S)
    assert m, "no Rarity case"
    # comments removed, so a call named only in a comment does not count
    return re.sub(r"//[^\n]*", "", m.group(1))


def test_rarity_mode_reads_the_chance_first():
    # The comparator's Rarity case must separate known from unknown bands
    # first, then read PrintChance before any band key.
    body = _rarity_case_body(_client_src())
    assert body.find("BandKnown(") >= 0
    assert body.find("PrintChance(") >= 0
    assert body.find("BandKnown(") < body.find("PrintChance(")
    assert body.find("PrintChance(") < body.find("RarityOrder")


LETTERS = ("L", "E", "R", "U", "C")   # BANDS order, legendary first


def _hand_order(src):
    """SelfTest case (a)'s literal: the twenty kinds, rarest first."""
    m = re.search(r"string\[\] rarestFirst = \{([^}]*)\};", src)
    assert m, "case (a)'s rarestFirst literal is not in BinderSortRules.cs"
    return re.findall(r'"([^"]*)"', m.group(1))


def _server_order():
    """The twenty kinds sorted by the chance the server's own numbers give:
    band odds times the two independent finish rolls (roll_flags)."""
    tiers, foil_pct, signed_pct = _server_odds()
    f, g = foil_pct / 100.0, signed_pct / 100.0
    kinds = []
    for letter, tier in zip(LETTERS, tiers):
        for foil in (False, True):
            for signed in (False, True):
                flags = ("f" if foil else "") + ("s" if signed else "")
                label = letter + (" " + flags if flags else "")
                chance = tier * (f if foil else 1.0 - f) * (g if signed else 1.0 - g)
                kinds.append((chance, label))
    chances = [c for c, _ in kinds]
    assert len(set(chances)) == len(chances), "two kinds share a chance; the order is not defined by the odds"
    return [label for _, label in sorted(kinds)]


def _order_problems(hand):
    """THE check of case (a)'s literal, used by the real test and by its
    control, so the control runs the same comparison the real test relies on.
    Empty when the literal is twenty distinct kinds in the server's order."""
    probs = []
    if len(hand) != 20 or len(set(hand)) != 20:
        probs.append("the literal is not twenty distinct kinds: %r" % (hand,))
    if hand != _server_order():
        probs.append("the literal is not the server's order: %r" % (hand,))
    return probs


def _swapped(hand):
    """The literal with two neighbours swapped: still twenty distinct kinds,
    no longer the server's order."""
    swapped = list(hand)
    swapped[2], swapped[3] = swapped[3], swapped[2]
    return swapped


def test_the_hand_written_order_is_the_servers_order():
    hand = _hand_order(_client_src())
    assert _order_problems(hand) == []


def test_the_hand_written_order_check_can_fail():
    # The control: the same check refuses the literal with two neighbours
    # swapped. This is the test that reds if the comparison in
    # _order_problems is deleted (mutant 4, below).
    swapped = _swapped(_hand_order(_client_src()))
    assert len(set(swapped)) == 20
    assert _order_problems(swapped) != []


def test_mutant_4_the_order_checks_comparison_deleted_is_caught_by_the_control():
    # MUTANT 4: _order_problems with its comparison against the server's
    # order deleted, rebuilt from this file's own text. It still passes the
    # real literal, so only the control can catch it: the mutant must accept
    # the swapped copy the real check refuses.
    import inspect
    src = inspect.getsource(_order_problems)
    old = ("    if hand != _server_order():\n"
           "        probs.append(\"the literal is not the server's order: %r\" % (hand,))\n")
    assert src.count(old) == 1, "the comparison is no longer in _order_problems"
    ns = dict(globals())
    exec(src.replace(old, ""), ns)
    mutant = ns["_order_problems"]
    hand = _hand_order(_client_src())
    swapped = _swapped(hand)
    assert mutant(hand) == []                 # the real test alone stays green
    assert _order_problems(swapped) != []     # the control, on the real check
    assert mutant(swapped) == []              # ...goes red on the mutant

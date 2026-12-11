"""Bug 459: the binder's Rarity sort orders prints by the chance of pulling
them, rarest first (plugin/BinderSortRules.cs, PrintChance). The order itself
is EXECUTED by BinderSortRules.SelfTest under tools/client-rules-harness and
gated by test_client_rules_harness.py.

What this file holds is the one thing the harness cannot see: that the
client's copy of the pack odds equals the server's, which is what makes the
sort "true". The server rolls with backend/api/player_cards.py PC_ECONOMY
(tier_pct, foil_pct, signed_pct); the client's TierPct is indexed by
RarityOrder, legendary first (PlayerCardsUI.RarityOrder). A change to either
side alone fails here. test_constants_mutant_fails changes one client number
and requires the check to fail.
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
    src = _client_src()
    old = "internal const double SignedPct = 0.05;"
    assert src.count(old) == 1
    assert _problems(src.replace(old, "internal const double SignedPct = 0.5;")) != []


def test_rarity_mode_reads_the_chance_first():
    # The comparator's Rarity case must read PrintChance before any band key.
    src = _client_src()
    m = re.search(r"case Mode\.Rarity:(.*?)break;", src, re.S)
    assert m, "no Rarity case"
    body = m.group(1)
    assert body.find("PrintChance(") >= 0
    assert body.find("PrintChance(") < body.find("RarityOrder")

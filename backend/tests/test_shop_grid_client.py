"""SHOP-REDESIGN-1 S1 (Sid's ask 13 of 4 Nov 2026), the client half: the shop
as a card grid with search, and the shop's refresh made cheap.

Required behaviour:
  * plugin/ShopRules.cs makes the shop's PLAN (per section, the ordered cards
    with each card's state) from the raw items, the category, the artist set,
    the settled search text and the player's state, and the DIFFERENCE between
    two plans: only a card whose place or state changed is painted again, a
    hidden section keeps its cards, the slots past a new count are released
    (bar B2). The search makes at most one plan per burst of keys, 0.25 s
    after the last key (B2). Cards are made when first needed and the pool's
    top is the catalogue (B3). A press acts only on a shown card whose
    binding names the sku it acts on (B5).
  * The rules file builds without Unity and without the catalogue, and is
    EXECUTED in tools/client-rules-harness (suite `shop`,
    ShopRulesSelfTest.cs): each claim runs on the real rule and on a mutant
    that must fail (B9). The fixture never ships in the plugin.

The harness rows need the harness build (dotnet opt-in) and skip where that
is not opted into; the source rows read the files.
"""

import re
from pathlib import Path

from test_client_rules_harness import HARNESS, MAIN_CS, _suites, harness_run  # noqa: F401  (the module fixture)

REPO = Path(__file__).resolve().parents[2]
PLUGIN = REPO / "plugin"
RULES = PLUGIN / "ShopRules.cs"
SELFTEST = REPO / "tools" / "client-rules-harness" / "ShopRulesSelfTest.cs"

# Every case of the suite, by name: the suite must run exactly these.
SHOP_CASES = (
    "plan: a music row is dropped, never a title",
    "plan: an unknown kind is a title",
    "plan: All shows every section in the tab order",
    "plan: a category keeps only its own sections",
    "plan: the Titles category keeps both title grids",
    "plan: cheapest first, equal prices keep their order",
    "plan: colors put the vanilla presets first, then price, then name",
    "plan: nametags by rank, then price",
    "plan: free titles owned first",
    "plan: titles for gold cheapest first",
    "plan: ladder rungs leave the list while the ladders show",
    "plan: a search hides the ladders and shows their rungs as cards",
    "plan: a category without titles shows no ladders",
    "plan: the Titles header stands for ladders alone",
    "plan: no title and no ladder, no Titles header",
    "plan: the total counts every card",
    "plan: the card cap is above the total",
    "search: matches the name, case ignored",
    "search: matches the description",
    "search: matches the artist",
    "search: matches the sku",
    "search: matches the words the player sees",
    "search: a miss is a miss",
    "search: an empty or blank search keeps all",
    "search: nothing matching shows no section",
    "search: the kept text is cut at the maximum",
    "search: the kept text has no line break",
    "search: a sku search finds its card in its section",
    "artists: the picker shows when a face is credited",
    "artists: roster sorted, House last",
    "artists: two ticked artists show both, nobody else",
    "artists: New shows the newest faces",
    "artists: New with no newest faces is dropped",
    "artists: a ticked name gone from the roster is dropped",
    "artists: a choice that shows nothing goes back to all",
    "artists: the roster does not change while typing",
    "artists: no credited face, no picker",
    "artists: another category, no picker",
    "hint: the equip line stands while faces show",
    "hint: no faces shown, no equip line",
    "state: owning changes it",
    "state: affording changes it",
    "state: equipping changes it",
    "state: selecting changes it",
    "state: another card selected leaves it",
    "state: a preview changes it",
    "state: the picture arriving changes it",
    "state: the generation changes it",
    "state: a new price changes it",
    "state: the stock changes it",
    "state: the same item and context give the same state",
    "diff: the first plan binds every shown card, once",
    "diff: the first plan is exact",
    "diff: an answer that changes nothing applies nothing",
    "diff: a buy rebinds only the cards whose state changed",
    "diff: a category click applies only that category's cards",
    "diff: a narrowed search releases the trailing slots",
    "diff: a search key applies only cards whose place or state changed",
    "diff: a select click rebinds the two cards it moves between",
    "diff: a hidden section keeps its cards as painted",
    "diff: one picture arriving rebinds its card only",
    "diff: a new generation repaints every shown card",
    "clock: a burst of five keys makes one plan",
    "clock: no plan before the settle time",
    "clock: a plan at the settle time",
    "clock: only once",
    "clock: the settle time is 0.25 s",
    "clock: nothing typed, nothing due",
    "pool: nothing is made before a plan is applied",
    "pool: one category makes only its own cards",
    "pool: after each category once, the cards made equal All's cards",
    "pool: searches and filters never make a card beyond the catalogue",
    "press: a shown card bound to the sku acts",
    "press: a released card refuses",
    "press: a hidden card refuses",
    "press: a card bound to another sku refuses",
    "press: a sku that is a prefix of the bound one refuses",
    "press: an empty sku refuses",
    "press: the binding names the sku first",
    "mutant diff-all: binding every shown card reds the nothing-changed claim",
    "mutant diff-key-only: comparing keys only reds the buy claim",
    "mutant diff-hidden: painting hidden sections reds the category claim",
    "mutant diff-no-release: keeping the trailing slots reds the narrowed-search claim",
    "mutant diff-all: binding every shown card reds the search-key claim",
    "mutant clock-no-reset: a clock that stays due reds the one-plan claim",
    "mutant clock-every-key: a plan per key reds the one-plan claim",
    "mutant pool-no-reuse: a new card per bind reds the pool claim",
    "mutant press-no-sku: ignoring the binding's sku reds the press claim",
    "mutant search-name-only: a name-only search reds the fields claim",
)
_CASE_LINE = re.compile(r"^\[shop\] (PASS|FAIL) \| case=([^|]+?) \|", re.M)


def test_the_shop_suite_ran_exactly_its_cases_and_none_failed(harness_run):
    """Suite `shop` on ShopRules as shipped: every named case printed PASS,
    the suite ran exactly these (a case that stopped running is a red, not a
    silence), and the summary line agrees with the lines printed."""
    suites = _suites(harness_run)
    assert "shop" in suites, harness_run.stdout[-4000:]
    run, fail, verdict = suites["shop"]
    printed = _CASE_LINE.findall(harness_run.stdout)
    assert sorted(name for _, name in printed) == sorted(SHOP_CASES), printed
    assert (run, fail, verdict) == (len(SHOP_CASES), 0, "PASS"), harness_run.stdout[-4000:]
    assert {v for v, _ in printed} == {"PASS"}, [p for p in printed if p[0] != "PASS"]


def test_the_case_list_names_each_case_once():
    assert len(set(SHOP_CASES)) == len(SHOP_CASES)
    written = re.findall(r'(?:Eq|Check|Mutant)\(r, "([^"]+)"', SELFTEST.read_text(encoding="utf-8"))
    assert sorted(written) == sorted(SHOP_CASES), "the self-test's cases and this list differ"


def test_every_bar_claim_has_its_mutant():
    """B9: the claims of B2 (nothing changed, a buy, a category click, a
    narrowed search, a search key, one plan per burst), B3 (the pool) and B5
    (the press), and T2's fields, each run against a mutant of the rule."""
    mutants = [c for c in SHOP_CASES if c.startswith("mutant ")]
    for claim in ("nothing-changed", "buy claim", "category claim", "narrowed-search claim",
                  "search-key claim", "one-plan claim", "pool claim", "press claim", "fields claim"):
        assert any(claim in m for m in mutants), claim


def test_the_shop_rules_build_without_unity_and_their_cases_never_ship():
    csproj = HARNESS.read_text(encoding="utf-8")
    included = re.findall(r'<Compile Include="([^"]+)"', csproj)
    assert any(p.endswith("plugin/ShopRules.cs") for p in included), included
    assert "ShopRulesSelfTest.cs" in included
    plugin_proj = (PLUGIN / "CompetitiveRounds.csproj").read_text(encoding="utf-8")
    assert "ShopRulesSelfTest" not in plugin_proj
    assert not (PLUGIN / "ShopRulesSelfTest.cs").exists()
    rules = RULES.read_text(encoding="utf-8")
    assert "using UnityEngine" not in rules and "UnityEngine." not in rules, "the rules file must build without Unity"
    assert "I18n." not in rules, "the rules file must build without the catalogue"
    assert "JsonUtility" not in rules
    main = MAIN_CS.read_text(encoding="utf-8")
    assert 'RunSuite("shop"' in main and "ShopRules.SelfTest()" in main


def test_the_settle_time_and_the_cap_are_the_stated_numbers():
    """B2 states the settle time (0.25 s); B3 pins the pool's guard."""
    rules = RULES.read_text(encoding="utf-8")
    assert re.search(r"internal const float SearchSettleSeconds = 0\.25f;", rules)
    assert re.search(r"internal const int CardCap = 400;", rules)

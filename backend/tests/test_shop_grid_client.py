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


# ── step 3: the page reads the plan (readers, each with its mutant) ─────────

from collections import Counter  # noqa: E402

from _cs_structure import code_of  # noqa: E402

NATIVE = PLUGIN / "NativeUI.cs"
COMPUI = PLUGIN / "CompetitiveUI.cs"
SHOP_MEMBERS = (
    "private static GameObject BuildShopTab(Transform parent)",
    "private static ShopRow CreateShopRow(Transform parent, int idx)",
    "private static void RefreshShop()",
    "private static void ApplyShopRow(ShopRow r, ApiClient.ShopItemData it, int balance, ApiClient.PlayerStatsData s)",
    "private static List<ShopRules.Item> MapShopItems(List<ApiClient.ShopItemData> src)",
    "private static HashSet<string> ShopNewestFaceSkus()",
    "private static string ShopGeneration(ApiClient.PlayerStatsData s)",
    "private static void ReleaseShopCard(ShopRow r)",
    "private static void ShopPoolReset()",
    "private static GameObject CreateShopGrid(Transform parent, string name)",
    "private static void SizeShopGrid(GameObject grid, int count)",
    "private static void TickShopSearch()",
    "private static void OpenShopArtistPicker()",
    "private static void ToggleShopArtist(string name)",
)
# B1: the shop's request sites before this change (fe8d04e8) and after: the same
# eleven, each once (the buy, the equips, the toggles, the admin's artist set and
# its roster read). The grid, the search and the picker add none.
SHOP_REQUESTS = Counter({
    "AdminSetItemArtist": 1, "FetchArtistsList": 1, "PurchaseItem": 1, "SetActiveCursorColor": 1,
    "SetActivePlayerColor": 1, "SetActivePlayerEffect": 1, "SetActiveTitle": 1, "SetActiveTrail": 1,
    "SetHideGold": 1, "ToggleMapColor": 1, "ToggleNametagStyle": 1,
})
_REQUEST = re.compile(r"\bApiClient\.([A-Z]\w*)\s*\(")


def _shop_code(native, compui):
    return "\n".join([code_of(native, m) for m in SHOP_MEMBERS]
                     + [code_of(compui, "private static void DrawShopSearch()")])


def _requests(native, compui):
    return Counter(_REQUEST.findall(_shop_code(native, compui)))


def test_b1_the_shop_makes_the_same_requests_as_before():
    native, compui = NATIVE.read_text(encoding="utf-8"), COMPUI.read_text(encoding="utf-8")
    assert _requests(native, compui) == SHOP_REQUESTS
    rules = RULES.read_text(encoding="utf-8")
    assert not _REQUEST.search(rules), "the rules make no request"
    # mutant: a refetch planted in the refresh is a new request site
    planted = native.replace("var plan = ShopRules.Build(inp);", "var plan = ShopRules.Build(inp); ApiClient.FetchShopItems(null);", 1)
    assert planted != native and _requests(planted, compui) != SHOP_REQUESTS


def _b2_problems(native):
    out = []
    body = code_of(native, "private static void RefreshShop()")
    flat = " ".join(body.split())
    if flat.count("ShopRules.Build(inp)") != 1:
        out.append("RefreshShop makes its plan other than once")
    if flat.count("var d = ShopRules.Difference(shopHeld, plan); shopHeld = d.Applied;") != 1:
        out.append("RefreshShop paints other than the difference from the plan it holds")
    if "foreach (var op in d.Ops)" not in flat:
        out.append("RefreshShop does not apply the difference's ops")
    if flat.count("ApplyShopRow(") != 1 or flat.index("ApplyShopRow(") < flat.index("foreach (var op in d.Ops)"):
        out.append("a card is painted outside the difference's ops")
    if re.search(r"foreach \(var \w+ in (?:ApiClient\.CachedShopItems|plan\.Sections|plan\[)", flat):
        out.append("RefreshShop walks the items or the plan's cards itself")
    setter = " ".join(code_of(native, "public static string ShopSearch").split())
    if "dirty" in setter or "MarkDirty" in setter:
        out.append("a key marks the page (the settle clock makes the one plan)")
    if "shopSearchClock.Typed(Time.realtimeSinceStartup);" not in setter:
        out.append("a key does not stamp the settle clock")
    tick = " ".join(code_of(native, "private static void TickShopSearch()").split())
    if not tick.startswith("{ if (!shopSearchClock.Due(Time.realtimeSinceStartup)) return;"):
        out.append("the search's plan is not gated by the settle clock")
    if len(re.findall(r"^\s*shopSearchApplied\s*=(?!=)", code_of(native), re.M)) != 1:
        out.append("the applied search has a writer besides the settle tick")
    return out


def test_b2_the_refresh_paints_the_difference_only():
    native = NATIVE.read_text(encoding="utf-8")
    assert _b2_problems(native) == []
    mutants = {
        "whole page": native.replace("var d = ShopRules.Difference(shopHeld, plan);", "var d = ShopRules.Difference(null, plan);", 1),
        "key marks": native.replace("shopSearchClock.Typed(Time.realtimeSinceStartup);",
                                    "shopSearchClock.Typed(Time.realtimeSinceStartup); dirty = true;", 1),
        "no clock": native.replace("if (!shopSearchClock.Due(Time.realtimeSinceStartup)) return;", "", 1),
    }
    for label, text in mutants.items():
        assert text != native, label
        assert _b2_problems(text), "mutant %s passed" % label


PRESS_GUARDS = (
    ('"[SHOP] onClick ENTRY', "if (!ShopRules.PressAllowed(r.shown, r.binding, r.sku))"),
    ('$"spv{idx}"', "if (!ShopRules.PressAllowed(rr.shown, rr.binding, rr.sku)) return;"),
    ('$"sab{idx}"', "if (!ShopRules.PressAllowed(rr.shown, rr.binding, rr.sku)) return;"),
    ('$"sa{idx}"', "if (r == null || !ShopRules.PressAllowed(r.shown, r.binding, r.sku)) return;"),
)


def _b5_problems(native):
    out = []
    card = code_of(native, "private static ShopRow CreateShopRow(Transform parent, int idx)")
    for anchor, guard in PRESS_GUARDS:
        at = card.find(anchor)
        if at < 0:
            out.append("no handler at %s" % anchor)
            continue
        nxt = card.find("UIFactory.CreateButton(", at + len(anchor))
        span = card[at: nxt if nxt > 0 else len(card)]
        if guard not in span:
            out.append("the press at %s is not checked against its sku" % anchor)
    buy = card[card.find('"[SHOP] onClick ENTRY'):]
    if buy.count("ApiClient.PurchaseItem(id, r.sku, pcb)") != 1:
        out.append("the buy no longer posts (id, sku, callback) as today")
    elif buy.find("ShopRules.PressAllowed(") > buy.find("ApiClient.PurchaseItem("):
        out.append("the buy posts before the binding is checked")
    apply = code_of(native, "private static void ApplyShopRow(ShopRow r, ApiClient.ShopItemData it, int balance, ApiClient.PlayerStatsData s)")
    if "r.shown = true;" not in apply or "r.binding = it.sku + " not in apply:
        out.append("a painted card does not record its binding")
    release = code_of(native, "private static void ReleaseShopCard(ShopRow r)")
    for line in ("r.shown = false;", "r.binding = null;", "r.sku = null;"):
        if line not in release:
            out.append("a released card keeps a binding: %s" % line)
    return out


def test_b5_every_card_press_checks_the_bound_sku_and_the_buy_is_unchanged():
    native = NATIVE.read_text(encoding="utf-8")
    assert _b5_problems(native) == []
    # ClickGuard (0.2 s) is applied by CreateButton itself, so every new button has it
    factory = code_of(native, "public static GameObject CreateButton(string name,Transform parent,string label,")
    assert "ClickGuard.Claim" in factory
    for label, text in {
        "buy unguarded": native.replace("if (!ShopRules.PressAllowed(r.shown, r.binding, r.sku)) { ", "if (false) { ", 1),
        "release keeps": native.replace("            r.binding = null;\n", "", 1),
    }.items():
        assert text != native, label
        assert _b5_problems(text), "mutant %s passed" % label


def _b6_problems(native, compui):
    out = []
    shop = _shop_code(native, compui)
    for word in ("EventSystem", "mainMenuGroup.SetActive", "JsonUtility"):
        if word in shop:
            out.append("the shop's code uses %s" % word)
    draw = " ".join(code_of(compui, "private static void DrawShopSearch()").split())
    gate = ("if (!SessionReportRules.PageElementMayDraw(NativeUI.IsOpen, NativeUI.CurrentTab == 4, "
            "SessionReportView.Active) || PageImguiHidden) return;")
    if gate not in draw:
        out.append("the shop's search is not gated like the page's other fields")
    if "NativeUI.MarkDirty" in draw or "dirty" in draw:
        out.append("the search field marks the page itself")
    if len(re.findall(r"^\s*\|\| shopSearchFocused\s*$", compui, re.M)) != 3:
        out.append("the search's focus is not in the three chat mutexes")
    if "tGLG=asm.GetType(\"UnityEngine.UI.GridLayoutGroup\")" not in native:
        out.append("the grid is not resolved by reflection")
    return out


def test_b6_the_house_rules_hold():
    native, compui = NATIVE.read_text(encoding="utf-8"), COMPUI.read_text(encoding="utf-8")
    assert _b6_problems(native, compui) == []
    one = "                || shopSearchFocused\n"
    assert compui.count(one) == 3
    for label, (n, c) in {
        "mutex gone": (native, compui.replace(one, "", 1)),
        "ungated": (native, compui.replace("NativeUI.CurrentTab == 4, SessionReportView.Active) || PageImguiHidden) return;\n                Rect r = NativeUI.GetShopSearchScreenRect();",
                                            "true, false) || false) return;\n                Rect r = NativeUI.GetShopSearchScreenRect();", 1)),
    }.items():
        assert (n, c) != (native, compui), label
        assert _b6_problems(n, c), "mutant %s passed" % label

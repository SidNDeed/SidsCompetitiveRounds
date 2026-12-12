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

  * Shop fix 7 (Sid, 12 Dec: the grid keeps every option the shop had): the
    artist picker leads with a one-click "All" that clears the filter (F1);
    an item name keeps the old 52-character budget in a two-line name block,
    the card one name line taller and every other row as in S1 (F2); the
    card's buttons hold their longest label in every catalogue (F3); the
    stock, SOLD OUT and length notes stand under the price, never in the
    description, and a cut description ends in three dots (F4).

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
    "private static string FitShopDesc(object label, string desc, string rowModel)",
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


# ── shop fix 7: the grid keeps every option the shop had at fe8d04e8 ─────────

APPLY_SIG = "private static void ApplyShopRow(ShopRow r, ApiClient.ShopItemData it, int balance, ApiClient.PlayerStatsData s)"
CARD_SIG = "private static ShopRow CreateShopRow(Transform parent, int idx)"
FIT_SIG = "private static string FitShopDesc(object label, string desc, string rowModel)"


def _flat(native, sig):
    return " ".join(code_of(native, sig).split())


def _j1_problems(native):
    """F1: the old button row's first button, "All" (fe8d04e8: names[0] = "",
    painted SetText(.., "All"), a click set the filter to null), is the
    picker's first entry: the same "All" key, ticked while no artist is, and
    a pick of it clears the filter. "New" and the roster follow it."""
    out = []
    if r'private const string SHOP_ALL_FILTER = "\u0001all";' not in native:
        out.append("the All entry is not a control-char sentinel no artist name can take")
    picker = _flat(native, "private static void OpenShopArtistPicker()")
    order = ("var list = new List<string> { SHOP_ALL_FILTER };",
             "if (shopArtistNewOffered) list.Add(SHOP_NEW_FILTER);",
             "list.AddRange(shopArtistRoster);")
    at = [picker.find(p) for p in order]
    if min(at) < 0 or at != sorted(at):
        out.append("the picker does not list All, then New, then the roster")
    if 'k => k == SHOP_ALL_FILTER ? I18n.Tr("All") : k == SHOP_NEW_FILTER ? I18n.Tr("New") : k,' not in picker:
        out.append("All is not labelled with the old row's \"All\" key")
    if "k => k == SHOP_ALL_FILTER ? shopArtistFilters.Count == 0 : shopArtistFilters.Contains(k)," not in picker:
        out.append("All does not read as ticked while no artist is")
    if "k => ToggleShopArtist(k), multiSelect: true);" not in picker:
        out.append("the pick is not the one toggle, or the picker is no longer multi-select")
    toggle = _flat(native, "private static void ToggleShopArtist(string name)")
    if "if (name == SHOP_ALL_FILTER) { shopArtistFilters.Clear(); dirty = true; return; }" not in toggle:
        out.append("a pick of All does not clear the filter")
    elif toggle.find("SHOP_ALL_FILTER") > toggle.find("shopArtistFilters.Remove(name)"):
        out.append("All is ticked like a name before it clears")
    return out


def test_f1_the_artist_picker_leads_with_all_which_clears_the_filter():
    native = NATIVE.read_text(encoding="utf-8")
    assert _j1_problems(native) == []
    for label, text in {
        "no All": native.replace("var list = new List<string> { SHOP_ALL_FILTER };", "var list = new List<string>();", 1),
        "All clears nothing": native.replace("{ shopArtistFilters.Clear(); dirty = true; return; }", "{ dirty = true; return; }", 1),
        "All never ticked": native.replace("k => k == SHOP_ALL_FILTER ? shopArtistFilters.Count == 0 : shopArtistFilters.Contains(k),",
                                           "k => shopArtistFilters.Contains(k),", 1),
        "All raw": native.replace('k => k == SHOP_ALL_FILTER ? I18n.Tr("All") :', 'k => k == SHOP_ALL_FILTER ? "All" :', 1),
    }.items():
        assert text != native, label
        assert _j1_problems(text), "mutant %s passed" % label


_CELL = re.compile(r"private const float SHOP_CELL_W = (\d+)f, SHOP_CELL_H = (\d+)f, SHOP_CELL_SP = 8f;")
_ROWS = re.compile(r"private const float SHOP_NAME_H = (\d+)f, SHOP_ART_H = (\d+)f, SHOP_ARTIST_H = (\d+)f, SHOP_BTN_H = (\d+)f;")
DESC_H = "private const float SHOP_DESC_H = SHOP_CELL_H - 12f - SHOP_NAME_H - SHOP_ART_H - SHOP_ARTIST_H - SHOP_BTN_H - 4f * 3f;"
CARD_ROWS = (
    "UIFactory.AddVLG(row.root, spacing: 3, padL: 8, padR: 8, padT: 6, padB: 6);",
    "UIFactory.AddLE(row.root, prefW: SHOP_CELL_W, prefH: SHOP_CELL_H, flexW: 0, flexH: 0);",
    'row.txtName = UIFactory.CreateText($"sn{idx}", row.root.transform, "", 15f, C_WHITE, '
    "UIFactory.AlignMidLeft, sizeDelta: new Vector2(SHOP_DESC_W, SHOP_NAME_H));",
    "UIFactory.SetWordWrap(row.txtName, true);",
    "UIFactory.AddLE(artBox, prefH: SHOP_ART_H, minH: SHOP_ART_H, flexH: 0);",
    "UIFactory.AddLE(row.artImgGO, prefW: 112, minW: 112, prefH: 112, flexW: 0, flexH: 0);",
    "sizeDelta: new Vector2(280, SHOP_ARTIST_H));",
    "UIFactory.SetFlexH(row.txtDescGO, 1f);",
    "UIFactory.AddLE(btnRow, prefH: SHOP_BTN_H, minH: SHOP_BTN_H, flexH: 0);",
)


def _j2_problems(native):
    """F2: an item name is never cut shorter than at fe8d04e8, where the
    name, its rarity and the artist shared SHOP_NAME_BUDGET = 52 (structural
    4 + rarity, + 5 with an artist). The card keeps 52 for the name and its
    rarity (the artist has its own line), the name block wraps to two lines,
    and the card grows by exactly one name line over S1's 300: the picture
    (116), the author line (18), the button row (28) and the description's
    room (90) stay as S1 made them."""
    out = []
    if "private const int SHOP_NAME_BUDGET = 52;" not in native:
        out.append("the name budget is not the old 52")
    apply = _flat(native, APPLY_SIG)
    if apply.count('FitTwoParts(nameRaw, "", SHOP_NAME_BUDGET, 4 + rarityDisp.Length, 0, out nameDisp, out unusedB);') != 1:
        out.append("the name's pool is not the budget less the rarity's structure alone")
    card = _flat(native, CARD_SIG)
    for line in CARD_ROWS:
        if line not in card:
            out.append("the card row is not as stated: " + line)
    if "FitOneLine(row.txtName)" in card:
        out.append("the name is held to one line")
    cell, rows = _CELL.search(native), _ROWS.search(native)
    if not cell or not rows or DESC_H not in native:
        out.append("the card's sizes are not stated")
        return out
    width, height = int(cell.group(1)), int(cell.group(2))
    name_h, art_h, artist_h, btn_h = (int(g) for g in rows.groups())
    if width != 300 or (art_h, artist_h, btn_h) != (116, 18, 28):
        out.append("a fixed row other than the name changed size")
    if name_h != 2 * 22 or height - 300 != name_h - 24:
        out.append("the card did not grow by exactly the name's second line")
    if height - 12 - name_h - art_h - artist_h - btn_h - 4 * 3 != 90:
        out.append("the description lost room")
    return out


def test_f2_the_name_keeps_the_old_budget_on_two_lines_and_nothing_else_shrinks():
    native = NATIVE.read_text(encoding="utf-8")
    assert _j2_problems(native) == []
    for label, text in {
        "S1 budget": native.replace("private const int SHOP_NAME_BUDGET = 52;", "private const int SHOP_NAME_BUDGET = 22;", 1),
        "one line": native.replace("UIFactory.SetWordWrap(row.txtName, true);", "UIFactory.FitOneLine(row.txtName);", 1),
        "not grown": native.replace("SHOP_CELL_H = 320f", "SHOP_CELL_H = 300f", 1),
        "picture paid": native.replace("SHOP_ART_H = 116f", "SHOP_ART_H = 96f", 1),
        "artist charged": native.replace('SHOP_NAME_BUDGET, 4 + rarityDisp.Length, 0,', 'SHOP_NAME_BUDGET, 9 + rarityDisp.Length, 0,', 1),
    }.items():
        assert text != native, label
        assert _j2_problems(text), "mutant %s passed" % label


BUTTON_HOLDS = (
    ("r.buyBtnTxt", 'UIFactory.HoldLongest(row.buyBtn, row.buyBtnTxt, 8f, "Buy", "Sold out");'),
    ("r.previewBtnTxt", 'UIFactory.HoldLongest(row.previewBtn, row.previewBtnTxt, 8f, "Preview", "Stop");'),
    ("txtComp", 'UIFactory.HoldLongest(row.setActiveBtn, UIFactory.GetButtonText(row.setActiveBtn), 8f, '
                '"Set Active", "Unequip", "Equip", "Remove", "Show Gold", "Hide Gold");'),
)
ARTIST_HOLD = 'UIFactory.HoldLongest(row.artistBtn, UIFactory.GetButtonText(row.artistBtn), 8f, "Artist");'


def _j3_problems(native):
    """F3: each card button holds its longest label of the catalogues
    (UIFactory.HoldLongest measures every I18n.AllForms form): every label
    ApplyShopRow paints on a button, and the one it is made with, is among
    the English sources its hold names."""
    out = []
    card, apply = _flat(native, CARD_SIG), _flat(native, APPLY_SIG)
    for target, hold in BUTTON_HOLDS:
        if card.count(hold) != 1:
            out.append("no hold: " + hold)
            continue
        held = set(re.findall(r'"([^"]*)"', hold))
        painted = re.findall(r"UIFactory\.SetText\(%s, ([^;]*)\);" % re.escape(target), apply)
        if not painted:
            out.append("no label painted on " + target)
        for lit in re.findall(r'"([^"]*)"', " ".join(painted)):
            if lit not in held:
                out.append("%s is painted %r, which its hold does not name" % (target, lit))
    if card.count(ARTIST_HOLD) != 1:
        out.append("no hold: " + ARTIST_HOLD)
    for made, hold in (('"Buy", 14f', BUTTON_HOLDS[0][1]), ('"Preview", 13f', BUTTON_HOLDS[1][1]),
                       ('"Set Active", 13f', BUTTON_HOLDS[2][1]), ('"Artist", 12f', ARTIST_HOLD)):
        if made not in card or made.split(",")[0] not in hold:
            out.append("the label %s is made but not held" % made)
    return out


def test_f3_every_card_button_holds_its_longest_translated_label():
    native = NATIVE.read_text(encoding="utf-8")
    assert _j3_problems(native) == []
    for label, text in {
        "buy unheld": native.replace('            UIFactory.HoldLongest(row.buyBtn, row.buyBtnTxt, 8f, "Buy", "Sold out");\n', "", 1),
        "a label unheld": native.replace('"Show Gold", "Hide Gold");', '"Show Gold");', 1),
        "a new label": native.replace('isActiveUtility ? "Show Gold" : "Hide Gold"', 'isActiveUtility ? "Gold On" : "Hide Gold"', 1),
        "artist unheld": native.replace("            " + ARTIST_HOLD + "\n", "", 1),
    }.items():
        assert text != native, label
        assert _j3_problems(text), "mutant %s passed" % label


NOTE_WRITES = (
    'note = I18n.Tr("<color=#FF6666>(OUT OF STOCK - artist hasn\'t opened sales yet)</color>");',
    'note = left > 0 ? I18n.TrF("<color=#FFD94D>({0} of {1} left)</color>", left, it.stock_limit) '
    ': I18n.Tr("<color=#FF6666>(SOLD OUT)</color>");',
    'note += (note.Length > 0 ? "  " : "") + I18n.TrF("<color=#E0C8D8>({0} s)</color>", dur.ToString("0.#", _INV));',
)
NOTE_CELL = (
    "priceCol.transform.SetParent(artBox.transform, false);",
    'row.txtPrice = UIFactory.CreateText($"sp{idx}", priceCol.transform,',
    'row.txtNote = UIFactory.CreateText($"sno{idx}", priceCol.transform,',
    "UIFactory.SetWordWrap(row.txtNote, true);",
    "UIFactory.SetOverflowMode(row.txtNote, 0);",
)


def _j4_problems(native):
    """F4: the stock-left, SOLD OUT, out-of-stock and dance-length notes are
    written to their own text under the price (never cut: wrapped, Overflow),
    never appended to the description; a description longer than the card's
    box is cut by measure and ends in TextFitRules' three dots (TMP's
    Ellipsis mode stays unused, #47)."""
    out = []
    apply, card, fit = _flat(native, APPLY_SIG), _flat(native, CARD_SIG), _flat(native, FIT_SIG)
    if "desc +=" in apply:
        out.append("something is appended to the description")
    for w in NOTE_WRITES:
        if apply.count(" ".join(w.split())) != 1:   # _flat folds the "  " separator too
            out.append("the note is not written as stated: " + w)
    if apply.count("UIFactory.SetTextRaw(r.txtNote, note.Length > 0 ? ReadableColorRules.Spans(note, rowModel) : \"\");") != 1:
        out.append("the note is not painted on every fill")
    seq = ('NametagFontRenderer.ApplyFontToLabel(r.txtDesc, "", shopPreviewOriginalFonts);',
           "desc = FitShopDesc(r.txtDesc, desc, rowModel);",
           "UIFactory.SetTextRaw(r.txtDesc, ReadableColorRules.Spans(desc, rowModel));")
    at = [apply.find(p) for p in seq]
    if min(at) < 0 or at != sorted(at):
        out.append("the description is not cut, in its plain font, before it is set")
    for line in NOTE_CELL:
        if line not in card:
            out.append("the note's cell is not as stated: " + line)
    for need in ('TextFitRules.CutAtEnd(desc ?? "", SHOP_DESC_H,', "SHOP_DESC_W), out cut);",
                 "if (!cut) return fit;", "return body + TextFitRules.Dots;"):
        if need not in fit:
            out.append("the cut is not as stated: " + need)
    if re.search(r"SetOverflowMode\([^;]*,\s*1\)", card + apply + fit):
        out.append("a card text uses TMP's Ellipsis mode")
    return out


def test_f4_the_notes_stand_under_the_price_and_a_cut_description_ends_in_dots():
    native = NATIVE.read_text(encoding="utf-8")
    assert _j4_problems(native) == []
    for label, text in {
        "length on desc": native.replace('note += (note.Length > 0 ? "  " : "") + I18n.TrF("<color=#E0C8D8>',
                                         'desc += "  " + I18n.TrF("<color=#E0C8D8>', 1),
        "uncut": native.replace("                desc = FitShopDesc(r.txtDesc, desc, rowModel);\n", "", 1),
        "ellipsis": native.replace("UIFactory.SetWordWrap(row.txtDesc, true);",
                                   "UIFactory.SetWordWrap(row.txtDesc, true); UIFactory.SetOverflowMode(row.txtDesc, 1);", 1),
        "note truncated": native.replace("UIFactory.SetOverflowMode(row.txtNote, 0);", "UIFactory.SetOverflowMode(row.txtNote, 3);", 1),
        "no dots": native.replace("return body + TextFitRules.Dots;", "return body;", 1),
    }.items():
        assert text != native, label
        assert _j4_problems(text), "mutant %s passed" % label

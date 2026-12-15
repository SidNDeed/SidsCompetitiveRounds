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
    # shop fix 9 (rule 1): a press counts on a card that stood still for 150 ms; a Submit is its own press
    "dwell: the time is 150 ms",
    "dwell: a move under 2 px is a still card",
    "dwell: no card, nothing is armed and nothing fires",
    "submit: the click guard's time is 0.2 s",
    "mutant dwell-short: a dwell of 149 ms that arms reds the dwell claim",
    "mutant dwell-binding: an eye blind to a new binding reds the binding claim",
    "mutant dwell-showing: an eye blind to a hide reds the showing claim",
    "mutant dwell-scroll: an eye blind to a scroll reds the scroll claim",
    "mutant dwell-layout: an eye blind to the layout reds the layout claim",
    "mutant dwell-buttons: an eye blind to the button row reds the button-row claim",
    "mutant dwell-last-tick: a press that takes the last look's card reds the pointer-moved claim",
    "mutant dwell-keeps: a look at no card that keeps the dwell reds the leaving claim",
    "mutant dwell-early: a clock that starts before the picture is out reds the slow-frame claim",
    "mutant dwell-per-point: a dwell that ends when the pointer moves reds the children claim",
    "mutant dwell-repaint: a repaint that counts as a rebind reds the identical-repaint claim",
    "mutant release-rebound: a release blind to a rebind reds the held claim",
    "mutant release-hidden: a release blind to a hide reds the hidden-while-held claim",
    "mutant release-twice: a press that fires twice reds the once claim",
    "mutant submit-dwells: a Submit that needs the dwell reds the Submit claim",
    "mutant submit-no-fresh: a Submit blind to a fresh rebind reds the fresh-Submit claim",
    # shop fix 8 (HIGH 2): every visible card gets a slot when the visible plan fits
    "reclaim: a plan that fits leaves nothing unslotted",
    "mutant pool-no-reclaim: hidden sections keeping their slots reds the reclaim claim",
    "mutant pool-holds-unslotted: holding a card with no slot as painted reds the unslotted claim",
    # shop fix 8 (MEDIUM 1), shop fix 9 (rules 4, 9 and 13): an open picker follows a refresh
    "picker: a refresh that changes nothing paints nothing",
    "picker: names ticked in another order are the same rows",
    "mutant picker-no-new: rows blind to New red the new-arrives claim",
    "mutant picker-stale-roster: rows blind to the roster and the ticks red the artist-leaves claim",
    "mutant picker-click-unseen: a click's paint that is not recorded reds the one-paint claim",
    "mutant picker-tick-stays: a click's paint that is not recorded reds the rejected-pick claim",
    # shop fix 9 (rules 3 and 12): the look does shop work on the Shop page only, and leaving it ends the dwell
    "mutant watch-no-gate: a look that works on every page reds the off-tab claim",
    "mutant dwell-stays: a dwell that outlives its visit reds the exit claim",
    # shop fix 9 (rules 2, 10 and 11): what the player wears stands first and always has a place
    "pins: a worn item leads its section and the rest keep their order",
    "mutant pin-none: a plan that only sorts reds the many-cheaper claim",
    "mutant pin-after-filters: pins taken after the filters red the filtered-out claim",
    "mutant pin-every-category: pins of another category red the category claim",
    "mutant pin-not-worn: ownership, preview, selection or Hide Gold as a pin reds the not-worn claim",
    "mutant pin-first-only: one pin of several reds the multi-equip claim",
    "mutant pin-any-slot: a face part matched by its id alone reds the face claim",
    "mutant pin-name-twice: a legacy name that two titles carry reds the legacy-name claim",
    "mutant pin-rung-twice: a worn rung as a card beside its ladder entry reds the folded-rung claim",
    "mutant slots-in-order: places given in section order red the later-section claim",
    "mutant slots-hard-cap: a pool that never passes 400 reds the many-worn claim",
    "mutant slots-grown-for-all: ordinary cards in the grown places red the shrink claim",
    "mutant slots-any-order: ordinary cards in the grown places red the any-order claim",
    # shop fix 9 (rules 1 and 2): a press on the page moves no card, and a worn item has a card all the same
    "mutant press-moves: first places taken anew at a press red the pressed-card claim",
    "mutant press-each: first places taken anew at a second press red the second-press claim",
    "mutant press-keeps-on: an order that outlives its view reds the next-view claim",
    "mutant press-live-lists: an order read from the lists that the equip changes reds the in-place claim",
    "mutant worn-hidden: a worn item that the search or the artists hide reds the hidden-worn claim",
    "mutant worn-past-the-cap: a worn item without a place in the pool reds the past-the-cap claim",
    "mutant press-forgets-joined: a card that joined and goes when it is taken off reds the joined-card claim",
    "mutant press-hidden-section: first cards of a hidden section that come back red the hidden-section claim",
    "mutant press-any: either fault among chance presses, equips and views reds the any-press claim",
    # shop fix 9 (rules 7 and 15): a page with nothing to list says why
    "feed: loading, then empty, then populated",
    "mutant feed-null-is-empty: a missing list read as an empty one reds the loading claim",
    "mutant feed-no-failure: a failed request that stays open reds the unavailable claim",
    "mutant feed-refresh-drops: a refresh that hides the rows reds the retained claim",
    "mutant feed-newest-only: the newest request alone reds the two-requests claim",
    "mutant feed-late-end: an end from before the list was dropped reds the dropped claim",
    "mutant feed-host-ended: requests that outlive the object that ran them red the host claim",
    "mutant feed-host-drops: a held list that goes with that object reds the host claim",
    "mutant line-ladders-ignored: the no-match line over ladder content reds the ladder claim",
    "mutant line-worn-is-a-match: worn cards counted as matches red the worn claim",
    "lines: each word that ends the request before it leaves has its own line, and none of them names Refresh",
    "mutant line-refresh-without-a-request: the refresh hint where the client sends nothing reds the word claim",
    "mutant line-no-consent: the refresh hint without consent reds the word claim",
    "mutant line-no-secure-route: the refresh hint without the secure connection reds the word claim",
    "mutant line-no-session: the refresh hint without a session reds the word claim",
    "mutant line-banned: the refresh hint for a banned account reds the word claim",
    "mutant line-unknown-word: the refresh hint for a word outside the table reds the word claim",
    # shop fix 9 (rules 8 and 17): the overflow notice stands whole in its box, in every language
    "notice: each locale's text with 9999 in it fits its box at the panel's width",
    "mutant notice-one-line: a box of one line reds the locale claim",
    "mutant lines-count-tags: markup counted as characters reds the tag claim",
    "mutant lines-no-breaks: a text with its own line breaks counted as one line reds the break claim",
    # shop fix 9 (rules 5 and 16): texts that fit their boxes (the fit itself runs in suite `textfit`)
    "mutant fit-never-again: an estimated card that is never painted again, or at every tick, reds the second-fit claim",
    "mutant price-fixed: 15 pt at every width reds the price claim",
    "mutant field-widened: a field wider than its anchor reds the field claim",
    # shop fix 9 (rules 6 and 14): the trail preview goes on behind the shop's own artist picker
    "trail: the shop's own picker keeps the same trail, between the page and the picker, and above again when it closes",
    "mutant trail-stops: any open picker stopping the trail reds the kept claim",
    "mutant trail-any-picker: another picker that keeps the trail reds the other-cover claim",
    "mutant trail-popup-over: a popup over the shop's picker that keeps the trail reds the same claim",
    "mutant trail-above: a trail that stays above the picker reds the place claim",
    "mutant trail-under-the-page: a trail drawn below the page reds the place claim",
    "mutant trail-off-page: a trail that goes on when the page is not the Shop reds the page claim",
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
                  "search-key claim", "one-plan claim", "pool claim", "press claim", "fields claim",
                  "reclaim claim", "unslotted claim", "new-arrives claim", "artist-leaves claim",
                  "one-paint claim", "rejected-pick claim",
                  "the dwell claim", "the binding claim", "the showing claim", "the scroll claim",
                  "the layout claim", "button-row claim", "pointer-moved claim", "the leaving claim",
                  "slow-frame claim", "the children claim", "identical-repaint claim", "the held claim",
                  "hidden-while-held claim", "the once claim", "the Submit claim", "fresh-Submit claim",
                  "off-tab claim", "the exit claim",
                  "many-cheaper claim", "filtered-out claim", "pins of another category red the category claim",
                  "not-worn claim", "multi-equip claim", "the face claim", "legacy-name claim", "folded-rung claim",
                  "later-section claim", "many-worn claim", "shrink claim", "any-order claim",
                  "pressed-card claim", "second-press claim", "next-view claim", "in-place claim", "hidden-worn claim",
                  "past-the-cap claim", "joined-card claim", "hidden-section claim", "any-press claim",
                  "the loading claim", "the unavailable claim", "the retained claim", "two-requests claim",
                  "the dropped claim", "the host claim", "the ladder claim", "the worn claim", "the word claim",
                  "the locale claim", "the tag claim", "the break claim",
                  "second-fit claim", "the price claim", "the field claim",
                  "the kept claim", "other-cover claim", "the place claim", "the page claim"):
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
    """B2 states the settle time (0.25 s); B3 pins the pool's guard; shop fix 9
    (rule 1) states how long a card stands still before a press counts."""
    rules = RULES.read_text(encoding="utf-8")
    assert re.search(r"internal const float SearchSettleSeconds = 0\.25f;", rules)
    assert re.search(r"internal const int CardCap = 400;", rules)
    assert re.search(r"internal const int PressDwellMs = 150;", rules)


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
    "private static ShopRules.Worn ShopWorn(ApiClient.PlayerStatsData s)",
    "private static HashSet<string> ShopWornFaces()",
    "private static string ShopGeneration(ApiClient.PlayerStatsData s)",
    "private static void ShowShopCapNote(int unslotted)",
    "private static bool ShowShopLine(ShopRules.PageLine line)",
    "private static string ShopLineWords(ShopRules.PageLine line)",
    "private static void ReleaseShopCard(ShopRow r)",
    "private static void ShopPoolReset()",
    "private static GameObject CreateShopGrid(Transform parent, string name)",
    "private static void SizeShopGrid(GameObject grid, int count)",
    "private static void TickShopSearch()",
    "private static void OpenShopArtistPicker()",
    "private static void ToggleShopArtist(string name)",
    "private static string FitShopDesc(object label, string desc, string rowModel, ref bool estimated)",
    "private static string FitShopName(object label, string name, string col, string rarityDisp, string rowModel, ref bool estimated)",
    "private static void RepaintShopCard(object c)", "private static void RefitShopCards()",
    "private static float ShopCapWidthNow()",
    "private static float ShopLineWidthNow()",
    "private static void RefitShopLines()",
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
# Calls that send nothing: ShopRefusedNow says whether a request would be sent now
# (test_fix9_slice6_the_question_whether_it_would_be_sent_only_reads).
NO_REQUEST = {"ShopRefusedNow"}


def _shop_code(native, compui):
    return "\n".join([code_of(native, m) for m in SHOP_MEMBERS]
                     + [code_of(compui, "private static void DrawShopSearch()")])


def _requests(native, compui):
    return Counter(n for n in _REQUEST.findall(_shop_code(native, compui)) if n not in NO_REQUEST)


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
    if flat.count("var d = ShopRules.Difference(shopHeld, plan, ShopSlotCounts(), ShopRules.CardCap); shopHeld = d.Applied;") != 1:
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
        "whole page": native.replace("var d = ShopRules.Difference(shopHeld, plan,", "var d = ShopRules.Difference(null, plan,", 1),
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
FIT_SIG = "private static string FitShopDesc(object label, string desc, string rowModel, ref bool estimated)"
NAME_FIT_SIG = ("private static string FitShopName(object label, string name, string col, string rarityDisp, "
                "string rowModel, ref bool estimated)")
NAME_FITTED = "string nameDisp = FitShopName(r.txtName, nameRaw, col, rarityDisp, rowModel, ref estimated);"


def _flat(native, sig):
    return " ".join(code_of(native, sig).split())


def _j1_problems(native, rules):
    """F1: the old button row's first button, "All" (fe8d04e8: names[0] = "",
    painted SetText(.., "All"), a click set the filter to null), is the
    picker's first entry: the same "All" key, ticked while no artist is, and
    a pick of it clears the filter. "New" and the roster follow it. Shop fix 9:
    the choices, the ticks and the pick are ShopRules.ArtistFilter's, and the
    page asks it for each."""
    out = []
    # shop fix 8: read from code with comments stripped, so a value standing only in a comment fails
    if r'internal const string AllFilter = "\u0001all";' not in code_of(rules):
        out.append("the All entry is not a control-char sentinel no artist name can take")
    choices = _flat(rules, "internal List<string> Choices()")
    order = ("var keys = new List<string> { AllFilter };",
             "if (offersNew) keys.Add(NewFilter);",
             "keys.AddRange(roster);")
    at = [choices.find(p) for p in order]
    if min(at) < 0 or at != sorted(at):
        out.append("the picker does not list All, then New, then the roster")
    if "return key == AllFilter ? Ticked.Count == 0 : Ticked.Contains(key);" not in _flat(rules, "internal bool IsTicked(string key)"):
        out.append("All does not read as ticked while no artist is")
    pick = _flat(rules, "internal void Pick(string key)")
    if "if (key == AllFilter) { Ticked.Clear(); return; }" not in pick:
        out.append("a pick of All does not clear the filter")
    elif pick.find("AllFilter") > pick.find("Ticked.Remove(key)"):
        out.append("All is ticked like a name before it clears")
    picker = _flat(native, "private static void OpenShopArtistPicker()")
    if "() => shopArtists.Choices()," not in picker or "k => shopArtists.IsTicked(k)," not in picker:
        out.append("the picker does not show the filter's own choices and ticks")
    if 'k => k == ShopRules.AllFilter ? I18n.Tr("All") : k == SHOP_NEW_FILTER ? I18n.Tr("New") : k,' not in picker:
        out.append("All is not labelled with the old row's \"All\" key")
    if "k => ToggleShopArtist(k), multiSelect: true);" not in picker:
        out.append("the pick is not the one toggle, or the picker is no longer multi-select")
    if "shopArtists.Pick(name); dirty = true;" not in _flat(native, "private static void ToggleShopArtist(string name)"):
        out.append("a pick does not reach the filter and mark the page")
    return out


def test_f1_the_artist_picker_leads_with_all_which_clears_the_filter():
    native = NATIVE.read_text(encoding="utf-8")
    rules = RULES.read_text(encoding="utf-8")
    assert _j1_problems(native, rules) == []
    for label, text in {
        "no All": rules.replace("var keys = new List<string> { AllFilter };", "var keys = new List<string>();", 1),
        "All clears nothing": rules.replace("{ Ticked.Clear(); return; }", "{ return; }", 1),
        "All never ticked": rules.replace("return key == AllFilter ? Ticked.Count == 0 : Ticked.Contains(key);",
                                          "return Ticked.Contains(key);", 1),
        "sentinel in a comment only": rules.replace(
            r'internal const string AllFilter = "\u0001all";',
            '// internal const string AllFilter = "\\u0001all";\n        internal const string AllFilter = "all";', 1),
    }.items():
        assert text != rules, label
        assert _j1_problems(native, text), "mutant %s passed" % label
    for label, text in {
        "All raw": native.replace('k => k == ShopRules.AllFilter ? I18n.Tr("All") :', 'k => k == ShopRules.AllFilter ? "All" :', 1),
        "ticks of its own": native.replace("k => shopArtists.IsTicked(k),", "k => false,", 1),
        "a pick that stays unseen": native.replace("shopArtists.Pick(name);\n            dirty = true;", "shopArtists.Pick(name);", 1),
    }.items():
        assert text != native, label
        assert _j1_problems(text, rules), "mutant %s passed" % label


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
    # shop fix 8: the declarations are read from code with comments stripped,
    # so a right value standing only in a comment fails
    code = code_of(native)
    if "private const int SHOP_NAME_BUDGET = 52;" not in code:
        out.append("the name budget is not the old 52")
    apply = _flat(native, APPLY_SIG)
    # shop fix 9: one fit of the name as it came; its budget serves a label that cannot be measured.
    # _flat folds the literal's "  " separator to one space
    name = _flat(native, NAME_FIT_SIG)
    if ('string behind = $" ({rarityDisp})";' not in name
            or "Budget = SHOP_NAME_BUDGET - TextFitRules.Visible(behind), After = behind," not in name):
        out.append("the name's pool is not the budget less the rarity's structure alone")
    if apply.count(NAME_FITTED) != 1 or "FitTwoParts(nameRaw" in apply:
        out.append("the name is not fitted once, as it came")
    card = _flat(native, CARD_SIG)
    for line in CARD_ROWS:
        if line not in card:
            out.append("the card row is not as stated: " + line)
    if "FitOneLine(row.txtName)" in card:
        out.append("the name is held to one line")
    cell, rows = _CELL.search(code), _ROWS.search(code)
    if not cell or not rows or DESC_H not in code:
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
        "artist charged": native.replace("SHOP_NAME_BUDGET - TextFitRules.Visible(behind)", "SHOP_NAME_BUDGET - 5 - TextFitRules.Visible(behind)", 1),
        "cut twice": native.replace("            " + NAME_FITTED,
                                    '            FitTwoParts(nameRaw, "", SHOP_NAME_BUDGET, 4 + rarityDisp.Length, 0, out nameRaw, out unusedB);\n'
                                    "            " + NAME_FITTED, 1),
        "budget in a comment only": native.replace(
            "private const int SHOP_NAME_BUDGET = 52;",
            "// private const int SHOP_NAME_BUDGET = 52;\n        private const int SHOP_NAME_BUDGET = 22;", 1),
        "cell in a comment only": native.replace(
            "private const float SHOP_CELL_W = 300f, SHOP_CELL_H = 320f, SHOP_CELL_SP = 8f;",
            "/* private const float SHOP_CELL_W = 300f, SHOP_CELL_H = 320f, SHOP_CELL_SP = 8f; */\n"
            "        private const float SHOP_CELL_W = 300f, SHOP_CELL_H = 300f, SHOP_CELL_SP = 8f;", 1),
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
HOLD_SIG = "public static float HoldLongest(GameObject box,object label,float pad,params string[] english)"
HOLD_WORK = (
    "foreach(var e in english)foreach(var f in I18n.AllForms(e))w=Mathf.Max(w,MeasureTextWidth(label,bold?_BoldWrap(f):f));",
    "if(les.Length>0&&w>built)foreach(var le in les){pLEPrefW.SetValue(le,w);pLEMinW?.SetValue(le,w);}",
)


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
    # shop fix 8: the helper itself measures every catalogue form and widens its
    # box, so a hold that does nothing fails here
    hold = _flat(native, HOLD_SIG)
    for need in HOLD_WORK:
        if need not in hold:
            out.append("the hold helper does not do its work: " + need)
    if hold.count("return 0f;") != 2:
        out.append("the hold helper returns before it measures")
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
        "helper no-op": native.replace(HOLD_SIG + "\n        {\n", HOLD_SIG + "\n        {\n            return 0f;\n", 1),
        "helper widens nothing": native.replace(HOLD_WORK[1], "", 1),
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
    box is cut by TextFitRules.FitBox, which ends it in three dots (TMP's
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
           "desc = FitShopDesc(r.txtDesc, desc, rowModel, ref estimated);",
           "UIFactory.SetTextRaw(r.txtDesc, ReadableColorRules.Spans(desc, rowModel));")
    at = [apply.find(p) for p in seq]
    if min(at) < 0 or at != sorted(at):
        out.append("the description is not cut, in its plain font, before it is set")
    for line in NOTE_CELL:
        if line not in card:
            out.append("the note's cell is not as stated: " + line)
    for need in ("Width = SHOP_DESC_W, Height = SHOP_DESC_H, FontSize = 13f, LineHeight = 13f * 1.25f, Budget = SHOP_DESC_BUDGET,",
                 "string fit = TextFitRules.FitBox(desc, box,", "return fit;"):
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
        "uncut": native.replace("                desc = FitShopDesc(r.txtDesc, desc, rowModel, ref estimated);\n", "", 1),
        "ellipsis": native.replace("UIFactory.SetWordWrap(row.txtDesc, true);",
                                   "UIFactory.SetWordWrap(row.txtDesc, true); UIFactory.SetOverflowMode(row.txtDesc, 1);", 1),
        "note truncated": native.replace("UIFactory.SetOverflowMode(row.txtNote, 0);", "UIFactory.SetOverflowMode(row.txtNote, 3);", 1),
        "no dots": native.replace("string fit = TextFitRules.FitBox(desc, box,", "string fit = desc; TextFitRules.FitBox(desc, box,", 1),
        "a box without its height": native.replace("Width = SHOP_DESC_W, Height = SHOP_DESC_H,", "Width = SHOP_DESC_W, Height = 900f,", 1),
    }.items():
        assert text != native, label
        assert _j4_problems(text), "mutant %s passed" % label


# ── shop fix 8: the round's findings (the rules run in suite `shop` and `textfit`) ─

TEXTFIT = PLUGIN / "TextFitRules.cs"
REFRESH_SIG = "private static void RefreshShop()"
RELEASE_SIG = "private static void ReleaseShopCard(ShopRow r)"
LOOK_SIG = "private static void LookAtShopCard()"
FRESH_SIG = "private static bool ShopSubmitFresh(ShopRow r)"
BIND_SIG = "private static void StampShopBind(ShopRow r, string binding)"
TICK_SIG = "public static void Tick()"
# The page's one look a frame, and how it finds the card under the pointer.
LOOK = "shopDwell.Look(ShopPanelActive(), shopSightUnderPointer, Time.frameCount, ShopNow());"
UNDER = ("private static readonly Func<ShopRules.Sight> shopSightUnderPointer = "
         "() => ShopSightOf(ShopCardAt(Input.mousePosition));")
# What the click handler asks of a control's rule, in the order it must ask.
PRESS_ASKS = ("if (!Eligible(mp)) return; if (pressRule != null && !pressRule.Arms()) return; "
              "pressed = true; pressPos = mp;")
RELEASE_ASKS = ("bool click = pressed && !dragged && SameTarget() && SameDisplay(); "
                'if (click && pressRule != null && !pressRule.Fires()) { click = false; LastRefusal = "rebound"; }')
# The four buttons that carry the rule; the card's own click is not among them.
RULED = ("row.face = row.root.GetComponent<ClickHandler>(); "
         "foreach (var btn in new[] { row.buyBtn, row.previewBtn, row.artistBtn, row.setActiveBtn }) "
         "{ var press = btn.GetComponent<ClickHandler>(); if (press != null) press.pressRule = row; }")
SIGHT = (
    "Rect at = PagePlace(r.root.transform as RectTransform);",
    "s.Card = r;",
    "s.Binds = r.bindStamp.Binds;",
    "s.Hidden = r.face.HiddenIn;",
    "s.Buttons = (r.buyBtn.activeSelf ? 1 : 0) | (r.previewBtn.activeSelf ? 2 : 0) "
    "| (r.artistBtn.activeSelf ? 4 : 0) | (r.setActiveBtn.activeSelf ? 8 : 0);",
    "s.X = at.x; s.Y = at.y; s.W = at.width; s.H = at.height;",
)
# A card's place is read on the page itself, which fills its canvas and the
# screen: no camera is asked.
PLACE = ("rt.GetWorldCorners(placeCorners); Vector3 low = page.InverseTransformPoint(placeCorners[0]), "
         "high = page.InverseTransformPoint(placeCorners[2]);")
# The small bodies that the rule's suite cannot run: the dwell's clock, the frame
# of a control's last hide, and the walk to the card under the pointer.
CLOCK = "private static long ShopNow() { return (long)(Time.unscaledTime * 1000.0); }"
HIDE_FRAME = "internal int HiddenIn { get { return disabledFrame; } }"
WALK_SIG = "private static ShopRow ShopCardAt(Vector3 mp)"
WALK = ("{ var last = shopDwell.Card as ShopRow; if (last != null && last.face != null && last.face.Takes(mp)) return last; "
        "if (shopScrollGO == null || !ClickHandler.SurfaceOwns(shopScrollGO.transform)) return null; "
        "var eye = shopRows.Count > 0 ? shopRows[0].face : null; "
        "if (eye == null || !eye.Covers(shopScrollGO.transform as RectTransform, mp)) return null; "
        "for (int i = 0; i < shopGrids.Length; i++) { var grid = shopGrids[i]; "
        "if (grid == null || !grid.activeInHierarchy || !eye.Covers(grid.transform as RectTransform, mp)) continue; "
        "foreach (var r in shopSlots[i]) { "
        "if (r == null || !r.shown || r.face == null || !eye.Covers(r.face.transform as RectTransform, mp)) continue; "
        "return r.face.Takes(mp) ? r : null; } } return null; }")


def _part(native, first, last):
    """The text from one declaration to a later one. Each _flat walks all the
    text it is given, and NativeUI.cs has thirty thousand lines: a check with
    many readings and many mutants reads the parts."""
    at = native.index(first)
    return native[at:native.index(last, at)]


def _press_problems(native):
    """Shop fix 9, rule 1: a pointer's press on a shop card acts only on a card
    that stood still under it. The behaviour runs in suite `shop` (the `dwell`,
    `release` and `submit` cases); this holds the page to it: the press asks the
    rule after the gate and before it records, the release asks it before it
    fires, the four buttons carry it and the card's own click does not, the
    sight reads everything that can put another thing under the pointer, every
    rebind is stamped, and Buy and Set Active ask the Submit's check before
    they post."""
    out = []
    handler = _part(native, "public class ClickHandler : MonoBehaviour", "public class PoolBinding : MonoBehaviour")
    page = _part(native, "private class ShopRow : IPressRule", APPLY_SIG)
    paint = _part(native, APPLY_SIG, "private static object txtMusicMode")
    if PRESS_ASKS not in _flat(handler, "private void GesturePress(Vector3 mp)"):
        out.append("the press does not ask the rule after the gate and before it records")
    release = _flat(handler, "private void GestureRelease(Vector3 mp)")
    if RELEASE_ASKS not in release or release.find(RELEASE_ASKS) > release.find("onClick.Invoke();"):
        out.append("the release does not ask the rule before it fires")
    if "if (shopDwell.Arms(ShopSightOf(this), Time.frameCount, ShopNow())) return true;" not in _flat(page, "public bool Arms()"):
        out.append("a press is not decided on what stands under the pointer now")
    if "if (shopDwell.Fires(ShopSightOf(this))) return true;" not in _flat(page, "public bool Fires()"):
        out.append("a release is not decided on the pressed card as it is now")
    card = _flat(page, CARD_SIG)
    if RULED not in card or native.count("pressRule = ") != 1:
        out.append("not exactly the four buttons carry the rule")
    sight = _flat(page, "private static ShopRules.Sight ShopSightOf(ShopRow r)")
    for part in SIGHT:
        if part not in sight:
            out.append("the sight does not read: " + part)
    place = _flat(page, "private static Rect PagePlace(RectTransform rt)")
    if PLACE not in place or "WorldToScreenPoint" in place or "DriveScreenPoint" in place:
        out.append("a card's place is not measured on the page, or it is projected through the camera")
    if CLOCK not in page or HIDE_FRAME not in handler:
        out.append("the dwell's clock is not unscaled time, or a control does not tell the frame of its last hide")
    if _flat(page, WALK_SIG) != WALK:
        out.append("the walk does not ask every shown section for the card whose own handler takes the point")
    if "r.bindStamp.Rebound(Time.frameCount, Time.unscaledTime);" not in _flat(page, BIND_SIG):
        out.append("a rebind is not stamped")
    if "StampShopBind(r, it.sku + " not in _flat(paint, APPLY_SIG) or "StampShopBind(r, null);" not in _flat(page, RELEASE_SIG):
        out.append("a paint or a release of a card does not stamp it")
    buy = card[card.find('"[SHOP] onClick ENTRY'):]
    fresh_at = buy.find('if (!ShopSubmitFresh(r)) { Plugin.Log.LogWarning("[SHOP] card rebound at the press - abort"); return; }')
    if fresh_at < 0 or fresh_at > buy.find("ApiClient.PurchaseItem("):
        out.append("the buy does not ask the Submit's check before it posts")
    equip = card[card.find('$"sa{idx}"'):]
    asked_at = equip.find("if (!ShopSubmitFresh(r)) return;")
    if asked_at < 0 or asked_at > equip.find("ShopApplyOptimisticEquip("):
        out.append("the equip does not ask the Submit's check before it acts")
    if ("return r != null && (Input.GetMouseButtonUp(0) || "
            "r.bindStamp.Submits(Time.frameCount, Time.unscaledTime, ShopRules.ClickGuardSeconds));" not in _flat(page, FRESH_SIG)):
        out.append("the Submit's check is not the rule's")
    if "LookAtShopCard();" not in _flat(native, TICK_SIG):
        out.append("the page does not look each frame")
    return out


def test_fix9_slice2_a_press_acts_on_a_card_that_stood_still():
    native = NATIVE.read_text(encoding="utf-8")
    assert _press_problems(native) == []
    asks = "            if (pressRule != null && !pressRule.Arms()) return;\n"
    records = "            pressed = true; pressPos = mp;\n"
    for label, text in {
        "press unasked": native.replace(asks, "", 1),
        "asked after it records": native.replace(asks + records, records + asks, 1),
        "release unasked": native.replace(
            '            if (click && pressRule != null && !pressRule.Fires()) { click = false; LastRefusal = "rebound"; }\n', "", 1),
        "the last look's card": native.replace("shopDwell.Arms(ShopSightOf(this), ", "shopDwell.Arms(ShopSightOf(shopDwell.Card as ShopRow), ", 1),
        "Artist unruled": native.replace("row.previewBtn, row.artistBtn, row.setActiveBtn })", "row.previewBtn, row.setActiveBtn })", 1),
        "the root ruled": native.replace("            row.face = row.root.GetComponent<ClickHandler>();\n",
                                         "            row.face = row.root.GetComponent<ClickHandler>();\n            row.face.pressRule = row;\n", 1),
        "blind to a rebind": native.replace("s.Binds = r.bindStamp.Binds;", "s.Binds = 0;", 1),
        "blind to a hide": native.replace("s.Hidden = r.face.HiddenIn;", "s.Hidden = 0;", 1),
        "blind to Set Active": native.replace(" | (r.setActiveBtn.activeSelf ? 8 : 0);", ";", 1),
        "blind to the place": native.replace("s.X = at.x; s.Y = at.y;", "s.X = at.x;", 1),
        "a projected place": native.replace(
            "Vector3 low = page.InverseTransformPoint(placeCorners[0]), high = page.InverseTransformPoint(placeCorners[2]);",
            "Vector3 low = Camera.main.WorldToScreenPoint(placeCorners[0]), high = Camera.main.WorldToScreenPoint(placeCorners[2]);", 1),
        "the game's time": native.replace("return (long)(Time.unscaledTime * 1000.0);", "return (long)(Time.time * 1000.0);", 1),
        "never hidden": native.replace(HIDE_FRAME, "internal int HiddenIn { get { return -1; } }", 1),
        "a section left out": native.replace("for (int i = 0; i < shopGrids.Length; i++)", "for (int i = 1; i < shopGrids.Length; i++)", 1),
        "a card behind a popup": native.replace("|| !ClickHandler.SurfaceOwns(shopScrollGO.transform)) return null;", ") return null;", 1),
        "a card that does not take the point": native.replace("return r.face.Takes(mp) ? r : null;", "return r;", 1),
        "no bind stamp": native.replace("            r.bindStamp.Rebound(Time.frameCount, Time.unscaledTime);\n", "", 1),
        "buy unchecked": native.replace('if (!ShopSubmitFresh(r)) { Plugin.Log.LogWarning("[SHOP] card rebound at the press - abort"); return; }', "", 1),
        "equip unchecked": native.replace("                        if (!ShopSubmitFresh(r)) return;   //", "                        //", 1),
        "no look": native.replace("            LookAtShopCard();   //", "            //", 1),
    }.items():
        assert text != native, label
        assert _press_problems(text), "mutant %s passed" % label


# ── shop fix 9, slice 1 (rules 3 and 12): a press does shop work on the Shop page only ─

def _gate_problems(native):
    """Rules 3 and 12. The behaviour runs in suite `shop` (the off-tab and exit
    claims); this holds the page to it: the one look a frame asks for the active
    Shop panel, nothing else looks for the card under the pointer, and the
    search's settle tick stands outside the gate."""
    out = []
    if ("var shopPanel = tabPanels != null ? tabPanels[4] : null; return shopPanel != null && shopPanel.activeInHierarchy;"
            not in _flat(native, "private static bool ShopPanelActive()")):
        out.append("the gate is not the active Shop panel")
    if _flat(native, LOOK_SIG) != "{ " + LOOK + " }":
        out.append("the page does more than the one gated look")
    # the walk over the cards has one caller, the look's own delegate
    if native.count("shopDwell.Look(") != 1 or UNDER not in native or native.count("ShopCardAt(") != 2:
        out.append("a second place does the look's shop work")
    # the brace before it ends another statement, so no condition stands before the settle tick
    if "} TickShopSearch(); LookAtShopCard();" not in _flat(native, TICK_SIG):
        out.append("the search's settle tick does not stand beside the look, outside its gate")
    return out


def test_fix9_slice1_a_press_does_shop_work_on_the_shop_page_only():
    native = NATIVE.read_text(encoding="utf-8")
    assert _gate_problems(native) == []
    for label, text in {
        "any page": native.replace("shopDwell.Look(ShopPanelActive(), ", "shopDwell.Look(true, ", 1),
        "a panel that is built, shown or not": native.replace(
            "return shopPanel != null && shopPanel.activeInHierarchy;", "return shopPanel != null;", 1),
        "a walk beside the look": native.replace(
            "            shopDwell.Look(ShopPanelActive(), ", "            ShopCardAt(Input.mousePosition);\n            shopDwell.Look(ShopPanelActive(), ", 1),
        "a second walk": native.replace(
            "            TickShopSearch();\n", "            ShopCardAt(Input.mousePosition);\n            TickShopSearch();\n", 1),
        "the settle tick behind the gate": native.replace(
            "            TickShopSearch();\n", "            if (ShopPanelActive()) TickShopSearch();\n", 1),
    }.items():
        assert text != native, label
        assert _gate_problems(text), "mutant %s passed" % label


def _h2_problems(native):
    """HIGH 2: the refresh diffs over the pool (ShopRules.Difference with the
    slot counts and the cap), hands slots over before the ops, and a visible
    plan over the cap says so in the log and on the screen."""
    out = []
    flat = _flat(native, REFRESH_SIG)
    if "ShopRules.Difference(shopHeld, plan, ShopSlotCounts(), ShopRules.CardCap)" not in flat:
        out.append("the refresh does not diff over the pool")
    mv, op = flat.find("foreach (var mv in d.Moves) MoveShopSlots(mv);"), flat.find("foreach (var op in d.Ops)")
    if mv < 0 or mv > op:
        out.append("the slots are not handed over before the ops")
    if "if (d.Unslotted > 0) Plugin.Log.LogWarning(" not in flat or "ShowShopCapNote(d.Unslotted);" not in flat:
        out.append("a plan over the cap is not logged and shown")
    if "plan.Total > ShopRules.CardCap" in flat:
        out.append("the cap warning still reads the whole plan, not the visible cards")
    note = _flat(native, "private static void ShowShopCapNote(int unslotted)")
    if 'I18n.TrF("<color=#FFCC66>{0} more items match than the shop can show' not in note or "go.SetActive(on)" not in note:
        out.append("the screen does not say the plan is over the cap")
    move = _flat(native, "private static void MoveShopSlots(ShopRules.Move mv)")
    for need in ("from.RemoveAt(from.Count - 1);", "ReleaseShopCard(row);",
                 "row.root.transform.SetParent(grid.transform, false);", "to.Add(row);"):
        if need not in move:
            out.append("a moved slot is not handed over: " + need)
    if "n[i] = shopSlots[i].Count;" not in _flat(native, "private static int[] ShopSlotCounts()"):
        out.append("the pool is not read from the slot lists")
    return out


def test_fix8_high2_every_visible_card_gets_a_slot_and_an_over_cap_plan_says_so():
    native = NATIVE.read_text(encoding="utf-8")
    assert _h2_problems(native) == []
    for label, text in {
        "no moves": native.replace("            foreach (var mv in d.Moves) MoveShopSlots(mv);\n", "", 1),
        "silent cap": native.replace("            ShowShopCapNote(d.Unslotted);\n", "", 1),
        "pool ignored": native.replace("ShopRules.Difference(shopHeld, plan, ShopSlotCounts(), ShopRules.CardCap)",
                                       "ShopRules.Difference(shopHeld, plan)", 1),
    }.items():
        assert text != native, label
        assert _h2_problems(text), "mutant %s passed" % label


COSMETICS = PLUGIN / "CustomCosmetics.cs"
# What the page tells the plan the player wears: the skus that the Set Active
# button reads, and the face's four parts with the slot of each.
WORN_STATS = (
    "w.TitleSku = s.active_title_sku;", "w.TitleName = s.active_title;", "w.Trail = s.active_trail_sku;",
    "w.MapColors = s.active_color_skus;", "w.Nametags = s.active_nametag_skus;",
    "w.PlayerColor = s.active_player_color_sku;", "w.CursorColor = s.active_cursor_color_sku;",
    "w.PlayerEffect = s.active_player_effect_sku;",
)
WORN_FACE = " ".join(
    "new ShopRules.FacePart { Slot = (int)CharacterItemType.%s, Id = face.%s }," % part
    for part in (("Eyes", "eyeID"), ("Mouth", "mouthID"), ("Detail", "detailID"), ("Detail", "detail2ID")))


def _worn_problems(native, cosmetics):
    """Shop fix 9, rules 2, 10 and 11: the cards of what the player wears. The
    behaviour runs in suite `shop` (the `pin` and `slots` cases); this holds the
    page to it: the plan is told what is worn, the face is read by slot and id
    and may be missing, cards are made up to the difference's room, a grid is as
    high as the cards that stand in it, and the cards without a place are still
    told on the screen and in the log."""
    out = []
    flat = _flat(native, REFRESH_SIG)
    if not 0 <= flat.find("Worn = ShopWorn(s),") < flat.find("var plan = ShopRules.Build(inp);"):
        out.append("the plan is not told what the player wears")
    worn = _flat(native, "private static ShopRules.Worn ShopWorn(ApiClient.PlayerStatsData s)")
    for part in ("new ShopRules.Worn { Faces = ShopWornFaces() }; if (s == null) return w;",) + WORN_STATS:
        if part not in worn:
            out.append("the reader of what is worn lacks: " + part)
    face = _flat(native, "private static HashSet<string> ShopWornFaces()")
    if ("bool listed = cch != null && cch.selectedPlayerFaces != null && cch.selectedPlayerFaces.Length > 0; "
            "var face = listed ? cch.selectedPlayerFaces[0] : null; if (face == null) return new HashSet<string>();") not in face:
        out.append("a missing face is not read as no face")
    if "return ShopRules.WornFaces(new[] { " + WORN_FACE + " }, CustomCosmetics.FaceParts());" not in face:
        out.append("the face's parts are not matched by slot and id")
    parts = _flat(cosmetics, "internal static List<ShopRules.FacePart> FaceParts()")
    if ("for (int i = 0; i < Catalog.Length; i++) parts.Add(new ShopRules.FacePart "
            "{ Sku = Catalog[i].Sku, Slot = (int)Catalog[i].Slot, Id = CUSTOM_ID_BASE + i });") not in parts:
        out.append("the catalog's parts are not listed with their sku, slot and id")
    if "def.Id = CUSTOM_ID_BASE + i;" not in _flat(cosmetics, "private static int BuildFromDisk()"):
        out.append("the listed id is not the one that a part gets")
    if ("while (slots.Count <= op.Index && shopRows.Count < d.Room && shopGrids[sec] != null)" not in flat
            or "shopRows.Count < ShopRules.CardCap" in flat):
        out.append("the cards are not made up to the difference's room")
    if "SizeShopGrid(grid, Math.Min(d.Applied.Sections[sec].Cards.Count, shopSlots[sec].Count));" not in flat:
        out.append("a grid is not as high as the cards that stand in it")
    if ("{d.Unslotted} shown items have no card of {ShopRules.CardCap}" not in flat
            or flat.count("ShowShopCapNote(d.Unslotted);") != 1):
        out.append("the cards without a place are not told")
    return out


EQUIP_SIG = ("private static void ShopApplyOptimisticEquip(string kind, string itemSku, string itemName, "
             "string itemColor, bool painted)")
VIEW = ('{ return PageGeneration + "\\n" + shopCategoryFilter + "\\n" + shopSearchApplied + "\\n" '
        '+ MatchTracker.LocalSteamId + "\\n" + string.Join("\\n", shopArtists.Ticked.ToArray()); }')
TOLD = "inp.First = shopPins.First(ShopView(), shopHeld);"


def _refresh_body(native):
    return _flat(_part(native, REFRESH_SIG, "private static List<ShopRules.Item> MapShopItems("), REFRESH_SIG)


def _hold_problems(native):
    """Shop fix 9, rules 1 and 2: a press on the page moves no card. The
    behaviour runs in suite `shop` (the `press` and `worn` cases); this holds
    the page to it: each plan is told which cards stand first, by the view that
    the page shows and the plan that it holds as painted, and the equip tells
    the hold."""
    out = []
    worn = _part(native, "private static ShopRules.Worn ShopWorn(", FIT_SIG)
    if TOLD + " var plan = ShopRules.Build(inp);" not in _refresh_body(native):
        out.append("the plan is not told which cards stand first")
    if _flat(worn, "private static string ShopView()") != VIEW:
        out.append("the view is not the visit, the category, the search, the player and the artists")
    if "if (cached != null) { shopPins.Pressed(); " not in _flat(worn, EQUIP_SIG):
        out.append("the equip does not tell the hold")
    if native.count("shopPins.") != 2:
        out.append("a second place moves the first cards")
    return out


def test_fix9_slice4_a_press_on_the_page_moves_no_card():
    native = NATIVE.read_text(encoding="utf-8")
    assert _hold_problems(native) == []
    for label, text in {
        "a plan that is not told": native.replace("            " + TOLD, "            ", 1),
        "no painted plan": native.replace("shopPins.First(ShopView(), shopHeld)", "shopPins.First(ShopView(), null)", 1),
        "a visit unseen": native.replace('return PageGeneration + "\\n" + shopCategoryFilter', "return shopCategoryFilter", 1),
        "a search unseen": native.replace('shopSearchApplied + "\\n" + MatchTracker.LocalSteamId', "MatchTracker.LocalSteamId", 1),
        "an equip that does not tell": native.replace("                shopPins.Pressed();", "                ", 1),
    }.items():
        assert text != native, label
        assert _hold_problems(text), "mutant %s passed" % label


def test_fix9_slice4_what_the_player_wears_has_a_card():
    native, cosmetics = NATIVE.read_text(encoding="utf-8"), COSMETICS.read_text(encoding="utf-8")
    assert _worn_problems(native, cosmetics) == []
    for label, text in {
        "untold": native.replace("                Worn = ShopWorn(s),\n", "", 1),
        "no name styles": native.replace("            w.Nametags = s.active_nametag_skus;\n", "", 1),
        "one detail only": native.replace(
            "                new ShopRules.FacePart { Slot = (int)CharacterItemType.Detail, Id = face.detail2ID },\n", "", 1),
        "a detail as a mouth": native.replace("CharacterItemType.Detail, Id = face.detailID", "CharacterItemType.Mouth, Id = face.detailID", 1),
        "a face that must be there": native.replace("            if (face == null) return new HashSet<string>();\n", "", 1),
        "a hard cap": native.replace("shopRows.Count < d.Room", "shopRows.Count < ShopRules.CardCap", 1),
        "room for cards that are not there": native.replace(
            "Math.Min(d.Applied.Sections[sec].Cards.Count, shopSlots[sec].Count)",
            "Math.Min(plan.Sections[sec].Cards.Count, shopSlots[sec].Count)", 1),
        "untold on the screen": native.replace("            ShowShopCapNote(d.Unslotted);\n", "", 1),
    }.items():
        assert text != native, label
        assert _worn_problems(text, cosmetics), "mutant %s passed" % label
    for label, text in {
        "no slot": cosmetics.replace("Slot = (int)Catalog[i].Slot, Id = CUSTOM_ID_BASE + i", "Id = CUSTOM_ID_BASE + i", 1),
        "an id of its own": cosmetics.replace("(int)Catalog[i].Slot, Id = CUSTOM_ID_BASE + i", "(int)Catalog[i].Slot, Id = i", 1),
    }.items():
        assert text != cosmetics, label
        assert _worn_problems(native, text), "mutant %s passed" % label


API = PLUGIN / "ApiClient.cs"
CATALOGUES = PLUGIN / "I18nCatalogues.cs"
BUILD_SIG = "private static GameObject BuildShopTab(Transform parent)"
FETCH_SIG = "public static void FetchShopItems(string steamId = null)"
IDENTITY_SIG = "internal static void OnLocalIdentityChanged()"
CONSENT_SIG = "public static void OnConsentChanged()"
LINE_WORDS = {
    "Loading": "Loading...",
    "Unavailable": "The shop could not be loaded. Press Refresh to try again.",
    "NoConsent": "Grant data consent first (Settings)",
    "NoSecureRoute": "Secure connection unavailable - signed-in features are off until it is back.",
    "NoSession": "Steam sign-in still pending - try again in a moment.",
    "NotSent": "The shop could not be loaded.",
    "NoMatch": "Nothing in the shop matches. Change the search, the artists or the category.",
}
# The lines of a page whose next request the client would not send.
NOT_SENT_LINES = ("NoConsent", "NoSecureRoute", "NoSession", "NotSent")
ASKS = ("string refused = feed == ShopRules.FeedState.Unavailable ? ApiClient.ShopRefusedNow() : null;",
        "ShowShopLine(ShopRules.LineOf(feed, plan, inp.LadderRows, refused))")


def _feed_problems(api):
    """The shop list's requests are told to the feed where they leave, land, fail
    and are dropped, and where the list itself is dropped."""
    out = []
    fetch = _flat(_part(api, FETCH_SIG, "public static void FetchInventory(string steamId)"), FETCH_SIG)
    for part, what in (
        ("ShopFeed.Sent(gen); if (CachedShopItems == null) NativeUI.MarkDirty(); Plugin.Instance.StartCoroutine(",
         "a request is not told before it leaves, or the page without a list is not marked"),
        ('if (!success) { Plugin.Log.LogWarning("[SHOP] list " + AnswerNote(false, response)); '
         "ShopFeed.Ended(gen); NativeUI.MarkDirty(); return; }",
         "a failure does not end its request and mark the page"),
        ("CachedShopItems = items; ShopFeed.Landed(gen);", "the list is kept without a word to the feed"),
        ("else { ShopFeed.Ended(gen);", "a dropped answer does not end its request"),
    ):
        if part not in fetch:
            out.append(what)
    for last, sig in ((FETCH_SIG, IDENTITY_SIG), ("private static IEnumerator GetRequest(string url", CONSENT_SIG)):
        if "CachedShopItems = null; ShopFeed.Emptied();" not in _flat(_part(api, sig, last), sig):
            out.append("the list is dropped without a word to the feed in " + sig)
    if api.count("CachedShopItems = ") != 3 or api.count("ShopFeed.") != 6:
        out.append("the list is written, or the feed told, at another place")
    return out


def _line_problems(native):
    """The page asks the rule which line it shows, as the first child of the
    list, above the sections; the words are those of LINE_WORDS."""
    out = []
    page = _part(native, BUILD_SIG, APPLY_SIG)
    build = _flat(page, BUILD_SIG)
    made = build.find('txtShopLine = UIFactory.CreateText("SHLine", shopRowsContainer.transform, ')
    if made < 0 or not made < build.find("shopRowsContainer.transform") < build.find("shopTitlesHeader = "):
        out.append("the line is not the list's first child")
    if "UIFactory.SetWordWrap(txtShopLine, true); (txtShopLine as Component)?.gameObject.SetActive(false);" not in build:
        out.append("the line does not wrap, or does not start hidden")
    refresh = _flat(page, REFRESH_SIG)
    asked = refresh.find("var feed = ApiClient.ShopFeed.State; %s bool lineOn = %s;" % ASKS)
    if not 0 <= refresh.find("var plan = ShopRules.Build(inp);") < asked:
        out.append("the page does not ask the rule for its line after the plan, with the word that only a list that could not be had asks for")
    if refresh.count("ShopRefusedNow") != 1:
        out.append("the page asks whether a request would be sent at another place too")
    if "int sibling = lineOn ? 1 : 0;" not in refresh:
        out.append("the sections do not stand below the line")
    show = _flat(page, "private static bool ShowShopLine(ShopRules.PageLine line)")
    if "string words = ShopLineWords(line);" not in show:
        out.append("the line does not say the state's words")
    words = _flat(page, "private static string ShopLineWords(ShopRules.PageLine line)")
    for state, text in LINE_WORDS.items():
        label = "default" if state == "NoMatch" else "case ShopRules.PageLine." + state
        if '%s: return I18n.Tr("%s");' % (label, text) not in words:
            out.append("the line does not say its own words for " + state)
    if "go.transform.SetSiblingIndex(0);" not in show:
        out.append("the line does not stand first while it shows")
    if "bool same = words == shopLineText;" not in show or "if (!same) UIFactory.SetTextRaw(txtShopLine, words);" not in show:
        out.append("the words are written though they did not change")
    if ('float high = UIFactory.MeasureTextHeight(txtShopLine, "<b>" + words + "</b>", width); '
            "UIFactory.SetPrefH(go, high > 0f ? Mathf.Ceil(high) : SHOP_LINE_FONT * 1.25f * 2f);") not in show:
        out.append("the line's box does not take the measured height")
    if ('txtShopLine = null; shopLineText = ""; shopLineWidth = 0f; shopLineShown = ShopRules.PageLine.None;'
            not in _flat(page, "private static void ShopPoolReset()")):
        out.append("a rebuilt page keeps the old line")
    return out


REFIT_LINES = (
    "{ if (!ShopPanelActive()) return; "
    "if (shopLineShown != ShopRules.PageLine.None && Mathf.Abs(ShopLineWidthNow() - shopLineWidth) >= 0.5f) ShowShopLine(shopLineShown); "
    "if (shopCapCount > 0 && Mathf.Abs(ShopCapWidthNow() - shopCapWidth) >= 0.5f) ShowShopCapNote(shopCapCount); }")


def _refit_lines_problems(native):
    """The page's line and the overflow notice are measured again when they show and
    the page has another width than at their measure, once a tick after the refresh."""
    out = []
    page = _part(native, BUILD_SIG, APPLY_SIG)
    if _flat(page, "private static void RefitShopLines()").strip() != REFIT_LINES:
        out.append("the two lines are not measured again at another width alone")
    if "{ return shopContentRT != null ? shopContentRT.rect.width : 0f; }" not in _flat(page, "private static float ShopLineWidthNow()"):
        out.append("the line's width is not the content's")
    line = _flat(page, "private static bool ShowShopLine(ShopRules.PageLine line)")
    if ("bool on = line != ShopRules.PageLine.None; shopLineShown = line;" not in line
            or "float width = ShopLineWidthNow(); bool same = words == shopLineText;" not in line or "shopLineWidth = width;" not in line):
        out.append("the line does not keep what it shows and the width it was measured at")
    if "bool on = unslotted > 0; shopCapCount = unslotted;" not in _flat(page, "private static void ShowShopCapNote(int unslotted)"):
        out.append("the notice does not keep the number it shows")
    tick = native.find("            RefitShopCards();   //")
    if tick < 0 or native.count("            RefitShopLines();   //") != 1 or native.find("\n", tick) + 1 != native.find("            RefitShopLines();   //"):
        out.append("the tick does not measure the lines again after the refresh")
    return out


def test_fix9_a_line_is_measured_again_when_the_page_gets_its_width():
    """Shop fix 9, rules 7, 8, 15 and 17: at its first paint no layout has touched the page."""
    native = NATIVE.read_text(encoding="utf-8")
    assert _refit_lines_problems(native) == []
    for label, text in {
        "measured once": native.replace("            RefitShopLines();   //", "            //", 1),
        "every tick": native.replace(" && Mathf.Abs(ShopLineWidthNow() - shopLineWidth) >= 0.5f) ShowShopLine(shopLineShown);",
                                     ") ShowShopLine(shopLineShown);", 1),
        "the notice alone": native.replace(
            "            if (shopLineShown != ShopRules.PageLine.None && Mathf.Abs(ShopLineWidthNow() - shopLineWidth) >= 0.5f) ShowShopLine(shopLineShown);\n", "", 1),
        "every page": native.replace("            if (!ShopPanelActive()) return;\n            if (shopLineShown", "            if (shopLineShown", 1),
        "the line forgotten": native.replace("            shopLineShown = line;\n", "", 1),
        "the number forgotten": native.replace("            shopCapCount = unslotted;\n", "", 1),
    }.items():
        assert text != native, label
        assert _refit_lines_problems(text), "mutant %s passed" % label


HOST_SIG = "private void OnDestroy()"
HOST_TELLS = "try { ApiClient.ShopFeed.HostEnded(); NativeUI.MarkDirty(); } catch { }"


def _host_problems(plugin):
    """The plugin's object runs the requests. When it goes it says so to the feed,
    before its successor can send one, and the page is marked."""
    body = _flat(plugin, HOST_SIG)
    told, made = body.find(HOST_TELLS), body.find('new GameObject("CompetitiveRounds_Respawn")')
    return [] if 0 <= told < made and plugin.count("ShopFeed.") == 1 else ["the feed is not told that its requests ended with their object"]


def test_fix9_the_feed_hears_when_the_object_that_runs_its_requests_goes():
    plugin = (PLUGIN / "Plugin.cs").read_text(encoding="utf-8")
    assert _host_problems(plugin) == []
    line = "            " + HOST_TELLS + "\n"
    for label, text in {
        "untold": plugin.replace(line, "", 1),
        "the page unmarked": plugin.replace(" NativeUI.MarkDirty(); } catch { }\n            // The same fact", " } catch { }\n            // The same fact", 1),
        "told after its successor": plugin.replace(line, "", 1).replace(
            "                Plugin.Instance = newInstance;\n", "                Plugin.Instance = newInstance;\n    " + line, 1),
    }.items():
        assert text != plugin, label
        assert _host_problems(text), "mutant %s passed" % label


def _catalogue_parts(catalogues):
    """Each language with the text of its catalogue."""
    starts = [catalogues.index("Dictionary<string, string> %s = " % lang) for lang in ("ES", "RU", "UK", "SV")]
    return [(lang, catalogues[at:end])
            for lang, at, end in zip(("ES", "RU", "UK", "SV"), starts, starts[1:] + [len(catalogues)])]


def _rows_of(part, key):
    """The values that one catalogue gives a key, with their \\u escapes read."""
    rows = re.findall(r'^\s*\["%s"\] = "([^"]+)",$' % re.escape(key), part, re.M)
    return [re.sub(r"\\u([0-9A-Fa-f]{4})", lambda m: chr(int(m.group(1), 16)), row) for row in rows]


def _line_row_problems(catalogues, keys=tuple(LINE_WORDS.values())):
    """Each of these keys has one row in each catalogue, with the key's tags."""
    out = []
    marks = re.compile(r"<[^>]+>|\{\d+\}")
    for lang, part in _catalogue_parts(catalogues):
        for key in keys:
            rows = _rows_of(part, key)
            if len(rows) != 1 or rows[0] == key or marks.findall(rows[0]) != marks.findall(key):
                out.append("%s has no row of its own for: %s" % (lang, key))
    return out


def _hint_problems(catalogues):
    """Where the client would send nothing, no sentence names the Refresh button;
    where it would, the sentence does. Read with the button's name in each language."""
    sentences = [("EN", "Refresh", {state: [text] for state, text in LINE_WORDS.items()})]
    for lang, part in _catalogue_parts(catalogues):
        name = _rows_of(part, "Refresh")
        sentences.append((lang, name[0] if name else "", {s: _rows_of(part, t) for s, t in LINE_WORDS.items()}))
    out = []
    for lang, name, rows in sentences:
        for state in NOT_SENT_LINES + ("Unavailable",):
            named = [bool(name) and name.lower() in row.lower() for row in rows[state]]
            if named != [state == "Unavailable"]:
                out.append("%s: the sentence for %s is wrong about Refresh" % (lang, state))
    return out


def test_fix9_slice5_a_page_with_nothing_to_list_says_why():
    """Shop fix 9, rules 7 and 15. The behaviour runs in suite `shop` (the `feed`
    and `line` cases); this holds the client, the page and the catalogues to it."""
    api, native = API.read_text(encoding="utf-8"), NATIVE.read_text(encoding="utf-8")
    catalogues = CATALOGUES.read_text(encoding="utf-8")
    assert _feed_problems(api) == []
    assert _line_problems(native) == []
    assert _line_row_problems(catalogues) == []
    for label, text in {
        "untold": api.replace("            ShopFeed.Sent(gen);\n", "", 1),
        "a failure stays open": api.replace(
            "                    ShopFeed.Ended(gen);\n                    NativeUI.MarkDirty();\n", "                    NativeUI.MarkDirty();\n", 1),
        "a failure unseen": api.replace(
            "                    ShopFeed.Ended(gen);\n                    NativeUI.MarkDirty();\n", "                    ShopFeed.Ended(gen);\n", 1),
        "landed untold": api.replace("                    ShopFeed.Landed(gen);\n", "", 1),
        "a dropped answer stays open": api.replace(
            "                {\n                    ShopFeed.Ended(gen);\n", "                {\n", 1),
        "another account untold": api.replace("            CachedShopItems = null;\n            ShopFeed.Emptied();\n",
                                              "            CachedShopItems = null;\n", 1),
        "consent untold": api.replace("                CachedShopItems = null;\n                ShopFeed.Emptied();\n",
                                      "                CachedShopItems = null;\n", 1),
    }.items():
        assert text != api, label
        assert _feed_problems(text), "mutant %s passed" % label
    asks = ASKS[1]
    for label, text in {
        "a header before it": native.replace(
            "            txtShopLine = UIFactory.CreateText(",
            '            CreateSectionHeader(shopRowsContainer.transform, "SHX", "");\n            txtShopLine = UIFactory.CreateText(', 1),
        "no rule": native.replace(asks, "ShowShopLine(plan.Total == 0 ? ShopRules.PageLine.NoMatch : ShopRules.PageLine.None)", 1),
        "the ladders unread": native.replace(asks, asks.replace("inp.LadderRows", "0"), 1),
        "a section first": native.replace("int sibling = lineOn ? 1 : 0;", "int sibling = 0;", 1),
        "the words of the games' search": native.replace('I18n.Tr("%s")' % LINE_WORDS["NoMatch"], 'I18n.Tr("No matches.")', 1),
        "written each time": native.replace("if (!same) UIFactory.SetTextRaw(txtShopLine, words);",
                                            "UIFactory.SetTextRaw(txtShopLine, words);", 1),
        "one fixed height": native.replace("high > 0f ? Mathf.Ceil(high) : SHOP_LINE_FONT * 1.25f * 2f", "22f", 1),
    }.items():
        assert text != native, label
        assert _line_problems(text), "mutant %s passed" % label
    for key in (LINE_WORDS["Unavailable"], LINE_WORDS["NoMatch"]):
        at = catalogues.rindex('            ["%s"] = ' % key)
        gone = catalogues[:at] + catalogues[catalogues.index("\n", at) + 1:]
        assert _line_row_problems(gone), "a missing row passed: " + key


URL_SIG = "private static string ShopItemsUrl(string steamId)"
REFUSED_SIG = "internal static string ShopRefusedNow()"
RESTORED_SIG = "private static void OnSecureRouteRestored(SecureRouteRules.Route route, SecureRouteRules.Conclusion c)"
READ_HOLD_SIG = "private static IEnumerator ReadGateHold(string url, Action<string> failed)"
LOCAL_SIG = "private static string LocalRefusal(string url)"
LINE_OF_SIG = "internal static PageLine LineOf(FeedState feed, Plan plan, int ladderRows, string refused)"
REFUSED_BODY = (
    "{ string url = ShopItemsUrl(null); string word = LocalRefusal(url); if (word != null) return word; "
    "switch (ReadGateRules.Current.ShouldHold(url, CredentialedTransportAllowed(url), SteamAuth.HasFreshToken, 0)) "
    "{ case ReadGateRules.Hold.FailSecureRoute: return ReadGateRules.FailSecureRouteWord; "
    "case ReadGateRules.Hold.Wait: case ReadGateRules.Hold.FailPending: return ReadGateRules.FailPendingWord; "
    "default: return null; } }")
# The rule's line for each word: the words are the gate's constants and LocalRefusal's literal.
WORD_LINES = (
    "if (refused == null) return PageLine.Unavailable;",
    'if (refused == "no-consent") return PageLine.NoConsent;',
    "if (refused == ReadGateRules.FailSecureRouteWord) return PageLine.NoSecureRoute;",
    "if (refused == ReadGateRules.FailPendingWord) return PageLine.NoSession;",
    "return PageLine.NotSent;",
)


def _refused_problems(api, rules):
    """The client says whether it would send the shop's request by the same address
    and the same two gates that the request itself passes, and each answer has its
    line. The page is marked when the secure connection is back."""
    out = []
    if not _flat(_part(api, FETCH_SIG, "public static void FetchInventory(string steamId)"), FETCH_SIG).startswith(
            "{ string url = ShopItemsUrl(steamId); int gen = "):
        out.append("the request builds an address of its own")
    if api.count("/api/v1/shop/items") != 1 or "/api/v1/shop/items" not in _flat(_part(api, URL_SIG, REFUSED_SIG), URL_SIG):
        out.append("the shop's address is built at more than one place")
    if _flat(_part(api, REFUSED_SIG, FETCH_SIG), REFUSED_SIG) != REFUSED_BODY:
        out.append("the question does not ask the local refusal, then the read gate, and nothing else")
    hold = _flat(_part(api, READ_HOLD_SIG, "private static ReadGateRules.Verdict ReadGateVerdict("), READ_HOLD_SIG)
    if ("var rules = ReadGateRules.Current;" not in hold
            or "rules.ShouldHold(url, CredentialedTransportAllowed(url), credentialed, w)" not in hold):
        out.append("the request's own hold asks the gate something else")
    if 'return "no-consent";' not in _flat(_part(api, LOCAL_SIG, "private static UnityWebRequest BuildRequest("), LOCAL_SIG):
        out.append("the local refusal has another word for missing consent")
    if "if (feed == FeedState.Unavailable) { " + " ".join(WORD_LINES) + " }" not in _flat(rules, LINE_OF_SIG):
        out.append("a word does not have its own line")
    restored = _flat(_part(api, RESTORED_SIG, "private static void FinishPortalPress("), RESTORED_SIG)
    if not restored.endswith("NativeUI.MarkDirty(); }") or "FetchShopItems" in restored:
        out.append("the secure connection's return does not mark the page, or asks for the list")
    return out


def test_fix9_slice6_the_line_names_refresh_only_where_refresh_sends_a_request():
    """Shop fix 9, rule 7. The lines run in suite `shop` (the `lines` case and its
    mutant for each word); this holds the client, the page and the catalogues to it."""
    api, native = API.read_text(encoding="utf-8"), NATIVE.read_text(encoding="utf-8")
    rules, catalogues = RULES.read_text(encoding="utf-8"), CATALOGUES.read_text(encoding="utf-8")
    assert _refused_problems(api, rules) == []
    assert _hint_problems(catalogues) == []
    marks = "            NativeUI.MarkDirty();\n        }\n\n        /// <summary>The answer to a portal press"
    for label, text in {
        "an address of its own": api.replace("string url = ShopItemsUrl(steamId);", 'string url = $"{baseUrl}/api/v1/shop/items";', 1),
        "another address": api.replace("string url = ShopItemsUrl(null);", 'string url = $"{baseUrl}/api/v1/mod-version";', 1),
        "consent and the ban unasked": api.replace(
            "            string word = LocalRefusal(url);\n            if (word != null) return word;\n            switch", "            switch", 1),
        "no secure route, and the hint": api.replace(
            "case ReadGateRules.Hold.FailSecureRoute: return ReadGateRules.FailSecureRouteWord;",
            "case ReadGateRules.Hold.FailSecureRoute: return null;", 1),
        "a wait, and the hint": api.replace("                case ReadGateRules.Hold.Wait:\n", "", 1),
        "no session, and the hint": api.replace(
            "case ReadGateRules.Hold.FailPending: return ReadGateRules.FailPendingWord;",
            "case ReadGateRules.Hold.FailPending: return null;", 1),
        "a session that is not there": api.replace("SteamAuth.HasFreshToken, 0))", "true, 0))", 1),
        "a restore unseen": api.replace(marks, marks.replace("            NativeUI.MarkDirty();\n", ""), 1),
        "a restore that sends": api.replace(marks, "            FetchShopItems();\n" + marks, 1),
    }.items():
        assert text != api, label
        assert _refused_problems(text, rules), "mutant %s passed" % label
    for line in WORD_LINES[1:]:
        text = rules.replace(line, re.sub(r"PageLine\.\w+;$", "PageLine.Unavailable;", line), 1)
        assert text != rules, line
        assert _refused_problems(api, text), "a word with the refresh hint passed: " + line
    for label, text in {
        "asked at every refresh": native.replace(ASKS[0], "string refused = ApiClient.ShopRefusedNow();", 1),
        "never asked": native.replace(ASKS[0], "string refused = null;", 1),
        "the word unheard": native.replace(ASKS[1], ASKS[1].replace("refused", "null"), 1),
    }.items():
        assert text != native, label
        assert _line_problems(text), "mutant %s passed" % label
    for state in NOT_SENT_LINES:
        own = 'PageLine.%s: return I18n.Tr("%s");' % (state, LINE_WORDS[state])
        text = native.replace(own, own.replace(LINE_WORDS[state], LINE_WORDS["Unavailable"]), 1)
        assert text != native, state
        assert _line_problems(text), "the refresh hint passed for " + state
    at = catalogues.index('            ["%s"] = ' % LINE_WORDS["NotSent"])
    end = catalogues.index("\n", at)
    hinted = catalogues[:at] + '            ["%s"] = "Pulsa Recargar.",' % LINE_WORDS["NotSent"] + catalogues[end:]
    assert _hint_problems(hinted), "a translation that names Refresh passed"
    assert _line_row_problems(catalogues[:at] + catalogues[end + 1:]), "a missing row passed"


def _reads_only_problems(api):
    """What ShopRefusedNow and the address under it call and write."""
    out = []
    calls = {"ShopItemsUrl", "LocalRefusal", "ReadGateRules.Current.ShouldHold", "CredentialedTransportAllowed",
             "string.IsNullOrEmpty", "Escape", "if", "switch"}
    part = _part(api, URL_SIG, FETCH_SIG)
    for sig in (URL_SIG, REFUSED_SIG):
        body = _flat(part, sig)
        for name in re.findall(r"([A-Za-z_][\w.]*)\s*\(", body):
            if name not in calls:
                out.append("%s calls %s" % (sig, name))
        for name in re.findall(r"([A-Za-z_][\w.]*)\s*(?:\+|-|\?\?)?=(?![=>])", re.sub(r'\$?"[^"]*"', '""', body)):
            if name not in ("url", "word"):
                out.append("%s writes %s" % (sig, name))
        if re.search(r"\+\+|--|ShopFeed|CachedShopItems|_shop", body):
            out.append("%s touches the list, its feed or its counters" % sig)
    return out


def test_fix9_slice6_the_question_whether_it_would_be_sent_only_reads():
    """ShopRefusedNow leaves the feed and the cache as they were: it sends nothing,
    tells the feed nothing and writes no field."""
    api = API.read_text(encoding="utf-8")
    assert _reads_only_problems(api) == []
    first = "            string url = ShopItemsUrl(null);\n"
    for label, planted in {
        "the feed emptied": "ShopFeed.Emptied();",
        "the feed told of a request": "ShopFeed.Sent(_shopSnapshotGen);",
        "the list dropped": "CachedShopItems = null;",
        "a request sent": "FetchShopItems();",
        "a counter moved": "_shopSnapshotGen++;",
        "the page marked": "NativeUI.MarkDirty();",
    }.items():
        text = api.replace(first, first + "            " + planted + "\n", 1)
        assert text != api, label
        assert _reads_only_problems(text), "mutant %s passed" % label


NOTICE = "<color=#FFCC66>{0} more items match than the shop can show - narrow the search or pick a category.</color>"
NOTICE_SIG = "private static void ShowShopCapNote(int unslotted)"
CAP_WIDTH = ("var panel = (txtShopCap as Component)?.transform.parent as RectTransform; "
             "float width = panel != null ? panel.rect.width - 2f * SHOP_PANEL_PAD : 0f; return width > 0f ? width : SHOP_CAP_W;")


def _notice_problems(native, selftest):
    """The overflow notice wraps at the panel's inner width, is written only when its
    words change, and its box has the height of the text it shows. The case in suite
    `shop` runs on the page's own text, font and width."""
    out = []
    page = _part(native, BUILD_SIG, APPLY_SIG)
    build = _flat(page, BUILD_SIG)
    if ('txtShopCap = UIFactory.CreateText("SHCap", panel.transform, "", SHOP_CAP_FONT, ' not in build
            or "UIFactory.SetWordWrap(txtShopCap, true);" not in build or "FitOneLine(txtShopCap)" in build):
        out.append("the notice does not wrap")
    note = _flat(page, NOTICE_SIG)
    for part, what in (
        ('string words = I18n.TrF("%s", unslotted);' % NOTICE, "the notice does not say its words"),
        ("float width = ShopCapWidthNow(); bool same = words == shopCapText; if (same && Mathf.Abs(width - shopCapWidth) < 0.5f) return; "
         "if (!same) UIFactory.SetTextRaw(txtShopCap, words); shopCapText = words; shopCapWidth = width;",
         "the notice is written though its words did not change"),
        ('float high = UIFactory.MeasureTextHeight(txtShopCap, "<b>" + words + "</b>", width); '
         "if (!(high > 0f)) high = TextFitRules.LinesAt(words, width, SHOP_CAP_FONT) * SHOP_CAP_FONT * 1.25f;",
         "the height is not the measured one, or the estimate where nothing is measured"),
        ("UIFactory.SetPrefH(go, Mathf.Ceil(high)); UIFactory.SetMinH(go, Mathf.Ceil(high));",
         "the box does not take the text's height"),
    ):
        if part not in note:
            out.append(what)
    if CAP_WIDTH not in _flat(page, "private static float ShopCapWidthNow()"):
        out.append("the notice is not measured at the panel's inner width")
    if 'txtShopCap = null; shopCapText = ""; shopCapWidth = 0f; shopCapCount = 0;' not in _flat(page, "private static void ShopPoolReset()"):
        out.append("a rebuilt page keeps the old notice")
    # the page is 1920 wide, 30 + 8 in from each side, and the panel 20 more
    for part in ("new Vector2(1920,1080)",
                 "crt.offsetMin=new Vector2(30,10);crt.offsetMax=new Vector2(-30,-10);UIFactory.AddVLG(content,spacing:4,padL:8,padR:8,",
                 "private const float SHOP_CAP_FONT = 13f, SHOP_CAP_W = 900f, SHOP_PANEL_PAD = 20f;"):
        if part not in native:
            out.append("the page's numbers are not the case's: " + part)
    if "UIFactory.AddVLG(panel, spacing: 6, padL: 20, padR: 20," not in build:
        out.append("the panel's padding is not the notice's")
    if "NoticeFont = 13f, PanelWidth = %df, " % (1920 - 2 * (30 + 8 + 20)) not in selftest or '"%s";' % NOTICE not in selftest:
        out.append("the case runs on another text, font or width")
    return out


def test_fix9_slice6_the_overflow_notice_stands_whole_in_its_box():
    """Shop fix 9, rules 8 and 17. The estimate and the texts run in suite `shop`
    (the `notice` and `lines` cases)."""
    native, selftest = NATIVE.read_text(encoding="utf-8"), SELFTEST.read_text(encoding="utf-8")
    catalogues = CATALOGUES.read_text(encoding="utf-8")
    assert _notice_problems(native, selftest) == []
    assert _line_row_problems(catalogues, (NOTICE,)) == []
    for label, text in {
        "one line": native.replace("UIFactory.SetWordWrap(txtShopCap, true);", "UIFactory.FitOneLine(txtShopCap);", 1),
        "the built width": native.replace("panel.rect.width - 2f * SHOP_PANEL_PAD : 0f", "SHOP_CAP_W : 0f", 1),
        "written each time": native.replace("if (!same) UIFactory.SetTextRaw(txtShopCap, words);",
                                            "UIFactory.SetTextRaw(txtShopCap, words);", 1),
        "no estimate": native.replace("TextFitRules.LinesAt(words, width, SHOP_CAP_FONT) * SHOP_CAP_FONT * 1.25f", "18f", 1),
        "one fixed height": native.replace("            UIFactory.SetPrefH(go, Mathf.Ceil(high));\n", "", 1),
        "a box that gives way": native.replace("            UIFactory.SetMinH(go, Mathf.Ceil(high));\n", "", 1),
        "kept over a rebuild": native.replace('            txtShopCap = null; shopCapText = ""; shopCapWidth = 0f; shopCapCount = 0;\n', "", 1),
    }.items():
        assert text != native, label
        assert _notice_problems(text, selftest), "mutant %s passed" % label
    other = selftest.replace("narrow the search or pick a category", "narrow the search", 1)
    assert other != selftest and _notice_problems(native, other), "a case on another text passed"
    for lang, part in _catalogue_parts(catalogues):
        row = re.search(r'^ *\["%s"\] = ".*\n' % re.escape(NOTICE), part, re.M).group(0)
        key, value = row.split("] = ", 1)
        for label, changed in {"no row": "", "no number": key + "] = " + value.replace("{0}", ""),
                               "no colour": key + "] = " + value.replace("</color>", "")}.items():
            text = catalogues.replace(part, part.replace(row, changed, 1), 1)
            assert text != catalogues, (lang, label)
            assert _line_row_problems(text, (NOTICE,)), "mutant %s passed in %s" % (label, lang)


def _m1_problems(native):
    """MEDIUM 1, and shop fix 9 (rules 4, 9 and 13): an open artist picker
    follows a refresh, as the old chips did. The behaviour runs in suite `shop`
    (the `picker` cases); this holds the page to it: each refresh settles the
    filter right after the plan, whether a picker is open or not, and rebuilds
    the rows only when they differ from the painted ones and the open picker is
    the shop's; every paint of that picker is recorded where its items are
    pulled, also one that matches nothing, and the opener records the first."""
    out = []
    flat = _flat(native, REFRESH_SIG)
    settle = ("var plan = ShopRules.Build(inp); bool artistRowsMoved = "
              "shopArtists.Settle(newestFaces.Count > 0, plan.ArtistRoster, plan.ArtistsKept);")
    rebuild = "if (artistRowsMoved && pickerGO != null && pickerPickFn == shopArtistPickFn) RebuildPickerList();"
    if settle not in flat:
        out.append("a refresh does not settle the filter right after its plan")
    if rebuild not in flat or flat.count("RebuildPickerList(") != 1:
        out.append("a refresh does not rebuild exactly the shop's open picker when its rows differ")
    rows = _flat(native, "private static void RebuildPickerList()")
    paint = ("if (fresh != null) pickerItems.AddRange(fresh); } "
             "if (pickerPickFn == shopArtistPickFn) shopArtists.NotePaint();")
    if paint not in rows or rows.find(paint) > rows.find("if (shown.Count == 0)"):
        out.append("a paint of the shop's picker, and of no other, is not recorded")
    opener = _flat(native, "private static void OpenShopArtistPicker()")
    if "multiSelect: true); pickerPickFn = shopArtistPickFn; shopArtists.NotePaint();" not in opener:
        out.append("the open picker is not marked as the shop's with its first paint recorded")
    return out


def test_fix8_medium1_an_open_picker_follows_a_refresh():
    native = NATIVE.read_text(encoding="utf-8")
    assert _m1_problems(native) == []
    rebuilt = "if (artistRowsMoved && pickerGO != null && pickerPickFn == shopArtistPickFn) RebuildPickerList();"
    recorded = "                if (pickerPickFn == shopArtistPickFn) shopArtists.NotePaint();\n"
    for label, text in {
        "never rebuilt": native.replace("            " + rebuilt + "\n", "", 1),
        "rebuilt at every refresh": native.replace(rebuilt, rebuilt.replace("artistRowsMoved && ", ""), 1),
        "another page's picker rebuilt": native.replace(rebuilt, rebuilt.replace(" && pickerPickFn == shopArtistPickFn", ""), 1),
        "settled while open only": native.replace("bool artistRowsMoved = shopArtists.Settle(",
                                                  "bool artistRowsMoved = pickerGO != null && shopArtists.Settle(", 1),
        "a click's paint unseen": native.replace(recorded, "", 1),
        "any picker's paint taken": native.replace(recorded, "                shopArtists.NotePaint();\n", 1),
        "not marked": native.replace("            pickerPickFn = shopArtistPickFn;\n", "", 1),
        "the first paint unseen": native.replace("            pickerPickFn = shopArtistPickFn;\n            shopArtists.NotePaint();\n",
                                                 "            pickerPickFn = shopArtistPickFn;\n", 1),
    }.items():
        assert text != native, label
        assert _m1_problems(text), "mutant %s passed" % label


def _m2_problems(native, textfit):
    """MEDIUM 2: every cut card text ends in the dots on each path: the name and
    its rarity never wrap to a cut third line, the styled nametag preview is cut
    like a description, and a measurement of 0 falls back to an estimate
    (TextFitRules.FitBox: the visible characters and the lines)."""
    out = []
    apply = _flat(native, APPLY_SIG)
    order = (NAME_FITTED, "UIFactory.SetTextRaw(r.txtName,")
    at = [apply.find(p) for p in order]
    if min(at) < 0 or at != sorted(at):
        out.append("the name is not fitted to its two lines before it is set")
    # what is measured is the whole line, the rarity too; _flat folds the literal's "  " separator to one space
    name = _flat(native, NAME_FIT_SIG)
    for need in ("float width = SHOP_DESC_W - 2f;",
                 "Width = width, Height = SHOP_NAME_H + 1f, FontSize = 15f, LineHeight = SHOP_NAME_H / 2f,",
                 'string fit = TextFitRules.FitBox(name, box, t => UIFactory.MeasureTextHeight(label, "<b>" + '
                 'ReadableColorRules.Spans($"<color={col}>{t}</color> <color=#888>({rarityDisp})</color>", rowModel) + "</b>", width), '
                 "out cut, out blind); estimated |= blind; return fit;"):
        if need not in name:
            out.append("the name is not fitted with its rarity to its block: " + need)
    if ('string previewLine = FitShopDesc(r.txtDesc, I18n.TrF("Preview: {0} <color=#888>({1})</color>", previewWrap, hint), rowModel, ref estimated);' not in apply
            or "UIFactory.SetTextRaw(r.txtDesc, ReadableColorRules.Spans(previewLine, rowModel));" not in apply):
        out.append("the styled nametag preview skips the cut")
    desc = _flat(native, FIT_SIG)
    if ('t => UIFactory.MeasureTextHeight(label, "<b>" + ReadableColorRules.Spans(t, rowModel) + "</b>", SHOP_DESC_W), '
            "out cut, out blind); estimated |= blind;" not in desc or "Budget = SHOP_DESC_BUDGET," not in desc
            or "private const int SHOP_DESC_BUDGET = 140;" not in code_of(native)):
        out.append("the description is not measured as it is drawn, or has no character budget behind a blind measure")
    fit = " ".join(code_of(textfit).split())
    for need in ("if (high > 0f) return high <= box.Height; estimated = true;",
                 "return Visible(text) <= box.Budget && LinesAt(text + box.After, box.Width, box.FontSize) * box.LineHeight <= box.Height;"):
        if need not in fit:
            out.append("a blind measure does not fall back to the estimate: " + need)
    return out


def test_fix8_medium2_every_cut_card_text_ends_in_the_dots():
    native, textfit = NATIVE.read_text(encoding="utf-8"), TEXTFIT.read_text(encoding="utf-8")
    assert _m2_problems(native, textfit) == []
    for label, (n, t) in {
        "name uncut": (native.replace(NAME_FITTED, "string nameDisp = nameRaw;", 1), textfit),
        "rarity unmeasured": (native.replace('Spans($"<color={col}>{t}</color>  <color=#888>({rarityDisp})</color>", rowModel) + "</b>", width)',
                                             'Spans($"<color={col}>{t}</color>", rowModel) + "</b>", width)', 1), textfit),
        "preview raw": (native.replace("ReadableColorRules.Spans(previewLine, rowModel)",
                                       'ReadableColorRules.Spans(I18n.TrF("Preview: {0}  <color=#888>({1})</color>", previewWrap, hint), rowModel)', 1), textfit),
        "desc no budget": (native.replace("Budget = SHOP_DESC_BUDGET,", "Budget = int.MaxValue,", 1), textfit),
        "blind uncut": (native, textfit.replace("return Visible(text) <= box.Budget && LinesAt(", "return true || LinesAt(", 1)),
    }.items():
        assert (n, t) != (native, textfit), label
        assert _m2_problems(n, t), "mutant %s passed" % label


FIELD_MADE = ('            shopSearchField = UIFactory.CreateText("SHSearch", filterRow.transform, "", 13f, C_WHITE,\n'
              "                UIFactory.AlignMidLeft, sizeDelta: new Vector2(260, 22));\n")
CLEAR_MADE = ('            UIFactory.CreateButton("SHSClr", filterRow.transform, "Clear", 12f, C_LABEL,\n'
              '                new Color(0.25f, 0.3f, 0.4f, 0.9f), () => { ShopSearch = ""; }, sizeDelta: new Vector2(60, 22));\n')
# One child of the row: its name, its parent and its width, from the statement that makes it.
ROW_CHILD = re.compile(r'UIFactory\.Create(?:Text|Button)\("(SH\w+)", ([^,]+?)\.transform, .*?sizeDelta: new Vector2\((\d+), \d+\)\)', re.S)
FIELD_RULE = re.compile(r"return new Box \{ X = anchor\.X, Y = anchor\.Y, W = anchor\.W(?: ([*+]) ([\d.]+)f)?, H = anchor\.H \};")


def _search_row(native, rules, lines):
    """The search field's and Clear's left and right edge, in pixels of a screen of
    so many lines. The filter row lays its children out in the order in which
    they are made, each as wide as its own statement says, with the row's spacing
    between them. The field is drawn on its anchor, whose width is the last one
    written to it, and as wide as ShopRules.FieldRect makes it. A child of another
    parent starts where that parent does. None for what is not stated."""
    build = code_of(_part(native, BUILD_SIG, CARD_SIG))
    row = build[build.index('new GameObject("SHFilter")'):build.index('UIFactory.CreateScrollView("SHSV"')]
    spacing = re.search(r"UIFactory\.AddHLG\(filterRow, spacing: (-?\d+), forceExpandH: true\);", row)
    rule = FIELD_RULE.search(" ".join(code_of(rules, "internal static Box FieldRect(Box anchor)").split()))
    if not spacing or not rule:
        return None
    left, places = 0, {}
    for name, parent, width in ROW_CHILD.findall(row):
        if parent == "filterRow":
            places[name] = (left, left + int(width))
            left += int(width) + int(spacing.group(1))
        else:
            at = places.get("SHSearch", (0, 0))[0]
            places[name] = (at, at + int(width))
    if "SHSearch" not in places or "SHSClr" not in places:
        return None
    start, end = places["SHSearch"]
    written = re.findall(r"shopSearchField[^;]*\.sizeDelta = new Vector2\((\d+), \d+\);", row)
    wide = float(written[-1]) if written else float(end - start)
    if rule.group(1):
        wide = wide * float(rule.group(2)) if rule.group(1) == "*" else wide + float(rule.group(2))
    scale = lines / 1080
    return (start * scale, (start + wide) * scale), tuple(edge * scale for edge in places["SHSClr"])


def _m3_problems(native, compui, rules):
    """MEDIUM 3, shop fix 9 (rules 5 and 16): the shop's search field is its
    anchor's rect at every scale and never lies over Clear, which stands behind
    it in the row; its text is bold. The rect and the text's size are
    ShopRules', which suite `shop` runs (the field claim)."""
    out = []
    draw = " ".join(code_of(compui, "private static void DrawShopSearch()").split())
    if "var fieldRect = ShopSearchFieldRect(r);" not in draw or "GUI.TextField(fieldRect, cur, shopSearchStyle);" not in draw:
        out.append("the field is not drawn in its anchor's rect")
    if "Mathf.Max(r.width" in draw:
        out.append("the field is widened past its anchor")
    if draw.count("fontStyle = FontStyle.Bold") != 2:
        out.append("the search text and its hint are not bold")
    rect = " ".join(code_of(compui, "internal static Rect ShopSearchFieldRect(Rect anchor)").split())
    if rect != ("{ var f = ShopRules.FieldRect(new ShopRules.Box { X = anchor.x, Y = anchor.y, W = anchor.width, H = anchor.height }); "
                "return new Rect(f.X, f.Y, f.W, f.H); }"):
        out.append("the field's rect is not the rule's")
    size = " ".join(code_of(compui, "internal static int ShopSearchFontSize(float height, int full)").split())
    if size != "{ return ShopRules.FieldFont(height, full); }":
        out.append("the field's text size is not the rule's")
    for lines in (720, 1080, 2160):
        edges = _search_row(native, rules, lines)
        if edges is None:
            out.append("the field, Clear and their row are not as stated")
            break
        field, clear = edges
        if not field[1] <= clear[0]:
            out.append("at %d lines the field ends at %.1f and Clear stands from %.1f to %.1f" % (lines, field[1], clear[0], clear[1]))
    return out


def test_fix8_medium3_the_search_field_fits_its_anchor_and_covers_nothing():
    native, compui, rules = (p.read_text(encoding="utf-8") for p in (NATIVE, COMPUI, RULES))
    assert _m3_problems(native, compui, rules) == []
    assert _search_row(native, rules, 1080) == ((0, 260), (266, 326))
    for label, (n, c, u) in {
        "widened": (native, compui.replace("return new Rect(f.X, f.Y, f.W, f.H);",
                                           "return new Rect(f.X, f.Y, Mathf.Max(f.W, 200f), f.H);", 1), rules),
        "old rect": (native, compui.replace("var fieldRect = ShopSearchFieldRect(r);",
                                            "var fieldRect = new Rect(r.x, r.y, Mathf.Max(r.width, 200f), r.height);", 1), rules),
        "a size of its own": (native, compui.replace("return ShopRules.FieldFont(height, full);", "return full;", 1), rules),
    }.items():
        assert (n, c, u) != (native, compui, rules), label
        assert _m3_problems(n, c, u), "mutant %s passed" % label
    # the rectangles alone find these: each changes one statement of the layout
    for label, (n, u) in {
        "Clear made before the field": (native.replace(FIELD_MADE + CLEAR_MADE, CLEAR_MADE + FIELD_MADE, 1), rules),
        "Clear a child of the field": (native.replace(CLEAR_MADE, CLEAR_MADE.replace(
            "filterRow.transform", "(shopSearchField as Component).transform"), 1), rules),
        "a negative spacing": (native.replace("UIFactory.AddHLG(filterRow, spacing: 6,", "UIFactory.AddHLG(filterRow, spacing: -6,", 1), rules),
        "an anchor wider than its place": (native.replace(
            FIELD_MADE, FIELD_MADE + "            (shopSearchField as Component).GetComponent<RectTransform>().sizeDelta = new Vector2(300, 22);\n", 1), rules),
        "a field wider than its anchor": (native, rules.replace("W = anchor.W, H = anchor.H };", "W = anchor.W * 1.25f, H = anchor.H };", 1)),
    }.items():
        assert (n, u) != (native, rules), label
        assert any("Clear stands from" in p for p in _m3_problems(n, compui, u)), "mutant %s passed" % label


# ── shop fix 9, slice 7 (rules 5 and 16): texts that fit their boxes ─────────

PRICE = ('string amount = $"{it.price}g"; '
         "float amountSize = TextFitRules.PriceSize(amount, ShopRules.PriceColumn(showArt, showSwatches), size => "
         "{ UIFactory.SetFontSize(r.txtPrice, size); "
         'float wide = UIFactory.MeasureTextWidth(r.txtPrice, "<b>" + amount + "</b>"); '
         "if (!(wide > 0f)) estimated = true; return wide; }); "
         "UIFactory.SetFontSize(r.txtPrice, amountSize); "
         'UIFactory.SetText(r.txtPrice, $"{it.price}g"); '
         "shopSecondFits.Note(r, estimated);")
PRICE_PLACE = (
    "UIFactory.AddHLG(artBox, spacing: 6, forceExpandH: false);",
    "UIFactory.AddLE(row.artImgGO, prefW: 112, minW: 112,",
    "UIFactory.AddLE(row.swatchGO, prefW: 168, minW: 168,",
    "UIFactory.FitOneLine(row.txtPrice);",
)
COLUMN_PARTS = "internal const float CardInnerW = 284f, PictureW = 112f, SwatchesW = 168f, PictureGap = 6f;"
SECOND_FIT = (
    "return r.shown && r.item != null && r.root != null && r.root.activeInHierarchy;",
    'shopCardMeasures = c => UIFactory.MeasureTextHeight(((ShopRow)c).txtName, "<b>0</b>", SHOP_DESC_W) > 0f;',
    "ApplyShopRow(r, r.item, s != null ? s.gold_earned - s.gold_spent : 0, s);",
    "if (ShopPanelActive()) shopSecondFits.Repaint(shopCardStands, shopCardMeasures, c => RepaintShopCard(c));",
)
REFIT_TICK = "            if(dirty){dirty=false;RefreshCurrentTab();}\n            RefitShopCards();"
# A label measures right only after it was shown once, so a section is shown before a card is made in it.
SECTION_FIRST = ("            for (int sec = 0; sec < ShopRules.SectionCount; sec++)\n"
                 "                if (d.Shown[sec] && shopGrids[sec] != null && !shopGrids[sec].activeSelf) shopGrids[sec].SetActive(true);\n")


def _fit_problems(native, rules):
    """Rules 5 and 16 on the page: the price takes its size and its column from the
    rules on every fill, the numbers of the rule are the card's own, and a card
    fitted by an estimate is painted once more by the Shop page's tick. The
    rules run in suites `textfit` and `shop`."""
    out = []
    paint = _part(native, "private static string FitShopDesc(", "private static object txtMusicMode")
    apply, page = _flat(paint, APPLY_SIG), " ".join(code_of(paint).split())
    card = _flat(_part(native, CARD_SIG, REFRESH_SIG), CARD_SIG)
    if apply.count(PRICE) != 1 or apply.find(PRICE) < apply.find("r.swatchGO.SetActive(showSwatches);"):
        out.append("the price is not fitted to its column on every fill")
    for line in PRICE_PLACE:
        if line not in card:
            out.append("the price's place is not as stated: " + line)
    if COLUMN_PARTS not in code_of(rules):
        out.append("the price's column is not counted in the card's own widths")
    if "r.item = it;" not in apply:
        out.append("a card does not keep the item it was painted from")
    for line in SECOND_FIT:
        if line not in page:
            out.append("the second fit is not as stated: " + line)
    if native.count("shopSecondFits.Repaint(") != 1 or native.count(REFIT_TICK) != 1:
        out.append("the second fit does not run once a tick, after the refresh")
    if " ".join(SECTION_FIRST.split()) + " foreach (var op in d.Ops)" not in _refresh_body(native):
        out.append("a card is made in a section that was not shown")
    pool = _part(native, RELEASE_SIG, "private static GameObject CreateShopGrid(")
    if "r.item = null; shopSecondFits.Note(r, false);" not in _flat(pool, RELEASE_SIG):
        out.append("a released card waits for a second fit")
    if "shopSecondFits.Clear();" not in _flat(pool, "private static void ShopPoolReset()"):
        out.append("a page that is built again keeps the old cards")
    return out


def test_fix9_slice7_the_price_and_the_second_fit_follow_the_rules():
    native, rules = NATIVE.read_text(encoding="utf-8"), RULES.read_text(encoding="utf-8")
    assert _fit_problems(native, rules) == []
    for label, (n, u) in {
        "15 pt": (native.replace("UIFactory.SetFontSize(r.txtPrice, amountSize);", "", 1), rules),
        "the whole card's column": (native.replace("ShopRules.PriceColumn(showArt, showSwatches)", "ShopRules.PriceColumn(false, false)", 1), rules),
        "a price that wraps": (native.replace("            UIFactory.FitOneLine(row.txtPrice);", "            ", 1), rules),
        "a wider picture": (native.replace("UIFactory.AddLE(row.artImgGO, prefW: 112, minW: 112,", "UIFactory.AddLE(row.artImgGO, prefW: 140, minW: 140,", 1), rules),
        "a column of other numbers": (native, rules.replace("SwatchesW = 168f", "SwatchesW = 120f", 1)),
        "estimates forgotten": (native.replace("shopSecondFits.Note(r, estimated);", "", 1), rules),
        "every page": (native.replace("if (ShopPanelActive()) shopSecondFits.Repaint(", "shopSecondFits.Repaint(", 1), rules),
        "no tick": (native.replace(REFIT_TICK, "            if(dirty){dirty=false;RefreshCurrentTab();}\n", 1), rules),
        "a card made before its section shows": (native.replace(SECTION_FIRST, "", 1), rules),
        "a released card": (native.replace("r.item = null; shopSecondFits.Note(r, false);", "r.item = null;", 1), rules),
        "a built page": (native.replace("            shopSecondFits.Clear();\n", "", 1), rules),
    }.items():
        assert (n, u) != (native, rules), label
        assert _fit_problems(n, u), "mutant %s passed" % label


# ── shop fix 9, slice 8 (rules 6 and 14): the trail goes on behind the shop's picker ─

TRAIL = PLUGIN / "TrailRenderer.cs"
TRAIL_ASKS = (
    "if (TrailPreview.IsActive) { var shopPicker = NativeUI.ShopPickerCover; "
    "var place = ShopRules.TrailUnder(PageImguiHidden, NativeUI.IsOpen && NativeUI.CurrentTab == 4, shopPicker != null, "
    "PopupCoversPage || BanAdminUI.AnyOpen || PlayerReportUI.AnyOpen); "
    "if (place == ShopRules.TrailPlace.Stop) TrailPreview.Stop(); "
    "else TrailPreview.Under(place == ShopRules.TrailPlace.Behind ? shopPicker : null); }"
)
PICKER_COVER = ("\n        internal static Transform ShopPickerCover => pickerGO != null && pickerPickFn == shopArtistPickFn "
                "? pickerGO.transform : null;\n")
TRAIL_CLOSER = '\n            .Add("trail preview", TrailPreview.Stop)\n'
UNDER_SIG = "public static void Under(Transform cover)"
UNDER_BODY = (
    "{ if (previewGO == null || canvasGO == null) return; "
    "var home = cover != null ? cover.parent : canvasGO.transform; "
    "if (home == null || previewGO.transform.parent == home) return; "
    "previewGO.transform.SetParent(home, true); "
    "if (cover != null) previewGO.transform.SetSiblingIndex(cover.GetSiblingIndex()); }"
)
START_SIG = "public static void Start(string sku, string hexColor, int price)"
NESTED = "if (UIFactory.tCanvas != null) previewGO.AddComponent(UIFactory.tCanvas);"


def _trail_problems(native, compui, trail):
    """Rules 6 and 14. Where the trail stands is ShopRules.TrailUnder's answer and
    runs in suite `shop` (the kept, other-cover, place and page claims). This
    holds the client to it: the one statement of DrawUI asks the rule with the
    page's own facts, the trail is put right below the picker among its siblings
    at the size it has, no canvas order is used for that, and leaving the page
    still ends it."""
    out = []
    draw = _flat(_part(compui, "public static void DrawUI()", "private static void DrawShopSearch()"), "public static void DrawUI()")
    if draw.count(TRAIL_ASKS) != 1 or draw.count("TrailPreview.") != 3:
        out.append("DrawUI does not ask the rule where the trail stands, or it touches the trail elsewhere")
    if native.count(PICKER_COVER) != 1:
        out.append("the cover is not the shop's own picker alone")
    preview = _part(trail, "internal static class TrailPreview", "internal class CursorTrailUI : MonoBehaviour")
    if _flat(preview, UNDER_SIG) != UNDER_BODY:
        out.append("the trail is not put right below its cover, as large as it is")
    if code_of(preview).count('"sortingOrder"') != 1 or "overrideSorting" in code_of(preview):
        out.append("the trail's place is a canvas order")
    start = _flat(preview, START_SIG)
    made, nested, dots = (start.find(p) for p in ("previewGO.AddComponent<RectTransform>();", NESTED, "previewGO.AddComponent<CursorTrailUI>();"))
    if not 0 <= made < nested < dots:
        out.append("the preview has no canvas of its own for its dots")
    if native.count(TRAIL_CLOSER) != 1:
        out.append("leaving the page does not end the trail")
    return out


def test_fix9_slice8_the_trail_goes_on_behind_the_shops_own_picker_only():
    native, compui, trail = (p.read_text(encoding="utf-8") for p in (NATIVE, COMPUI, TRAIL))
    assert _trail_problems(native, compui, trail) == []
    for label, (n, c, t) in {
        "stopped by every cover": (native, compui.replace(
            "                if (place == ShopRules.TrailPlace.Stop) TrailPreview.Stop();",
            "                if (PageImguiHidden) TrailPreview.Stop();", 1), trail),
        "any page": (native, compui.replace("ShopRules.TrailUnder(PageImguiHidden, NativeUI.IsOpen && NativeUI.CurrentTab == 4,",
                                            "ShopRules.TrailUnder(PageImguiHidden, NativeUI.IsOpen,", 1), trail),
        "any picker": (native.replace(PICKER_COVER, PICKER_COVER.replace(" && pickerPickFn == shopArtistPickFn", ""), 1), compui, trail),
        "a report window is no cover": (native, compui.replace(
            "                    PopupCoversPage || BanAdminUI.AnyOpen || PlayerReportUI.AnyOpen);",
            "                    PopupCoversPage || BanAdminUI.AnyOpen);", 1), trail),
        "always above": (native, compui.replace("TrailPreview.Under(place == ShopRules.TrailPlace.Behind ? shopPicker : null);",
                                                "TrailPreview.Under(null);", 1), trail),
        "a canvas order below the page": (native, compui, trail.replace(
            "            previewGO.transform.SetParent(home, true);\n",
            '            UIFactory.tCanvas.GetProperty("sortingOrder")?.SetValue(canvasGO.GetComponent(UIFactory.tCanvas), cover != null ? 29999 : 30001);\n', 1)),
        "the overlay's scale taken over": (native, compui, trail.replace(
            "previewGO.transform.SetParent(home, true);", "previewGO.transform.SetParent(home, false);", 1)),
        "above the picker in its canvas": (native, compui, trail.replace(
            "            if (cover != null) previewGO.transform.SetSiblingIndex(cover.GetSiblingIndex());\n", "", 1)),
        "no canvas of its own": (native, compui, trail.replace(NESTED, "", 1)),
        "left running off the page": (native.replace(TRAIL_CLOSER, "\n", 1), compui, trail),
    }.items():
        assert (n, c, t) != (native, compui, trail), label
        assert _trail_problems(n, c, t), "mutant %s passed" % label

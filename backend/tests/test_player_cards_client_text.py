"""The Collection tab's "Get packs" text quotes the economy (odds, bands,
shard values). Those numbers live in backend/api/player_cards.py's PC_ECONOMY;
the client cannot fetch them today, so this test pins the client text to the
server constants — a retune of either side without the other fails here, for
every fragment _expected_fragments quotes verbatim.
The earned-pack odds are held by a judge rather than by a verbatim pin: both
client sites are read for the rates they STATE and for naming no sweep, so the
sentences stay the client's to word while the numbers stay the server's. The
transitional pin that stood while the client half of v4.13 was unmerged (review
r15; Sid, 2026-09-14: the server's flat odds rode the backend deploy, the client
text shipped on the Sept 14 branch) was replaced by that parity assert when this
merge landed the corrected text, exactly as its docstring required.
Prices are NOT pinned: the client renders them from /pc/me."""
import importlib.util
import pathlib
import re

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
CLIENT = ROOT / "plugin" / "PlayerCardsUI.cs"
API = ROOT / "plugin" / "ApiClient.cs"
INFO = ROOT / "plugin" / "InfoLibrary.cs"
NATIVE = ROOT / "plugin" / "NativeUI.cs"
PORTRAIT = ROOT / "plugin" / "PortraitRender.cs"
DANCE = ROOT / "plugin" / "PortraitRenderDance.cs"   # dance cards: the refresh's dance decision
FACES = ROOT / "plugin" / "PlayerCardFaces.cs"
RULES = ROOT / "backend" / "api" / "player_cards.py"


def _economy():
    spec = importlib.util.spec_from_file_location("player_cards_rules", RULES)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.PC_ECONOMY


def _pct(v):
    return f"{v:g}%"


def _span(src, start, end):
    """The source between two anchors, so a pin is asserted inside the
    function it belongs to and not anywhere in the file."""
    a = src.index(start)
    return src[a:src.index(end, a)]


def _expected_fragments(eco):
    """The economy fragments quoted verbatim. The earned-pack texts are judged
    on their rates only (_earned_odds_problems): their sentences are the client's."""
    t = eco["tier_pct"]
    s = eco["shards"]
    b = eco["band_max_rank"]
    return [
        f"Odds per card: Common {_pct(t['common'])}, Uncommon {_pct(t['uncommon'])}, Rare {_pct(t['rare'])}, "
        f"Epic {_pct(t['epic'])}, Legendary {_pct(t['legendary'])}.",
        f"Foil (1 in {round(100 / eco['foil_pct'])}) and Signed (1 in {round(100 / eco['signed_pct'])})",
        f"Common {s['common']}, Uncommon {s['uncommon']}, Rare {s['rare']}, Epic {s['epic']}, Legendary {s['legendary']}.",
        f"Legendary = #1-{b['legendary']}, Epic #{b['legendary'] + 1}-{b['epic']}, Rare #{b['epic'] + 1}-{b['rare']}, "
        f"Uncommon #{b['rare'] + 1}-{b['uncommon']}, Common #{b['uncommon'] + 1} and below",
    ]


def test_client_get_packs_text_matches_pc_economy():
    src = CLIENT.read_text(encoding="utf-8")
    for frag in _expected_fragments(_economy()):
        assert frag in src, f"client text no longer states the server's economy: {frag!r}"


def test_client_text_pin_can_fail():
    """Negative control (#391): a retuned tier percentage must be caught."""
    eco = _economy()
    mutated = {**eco, "tier_pct": {**eco["tier_pct"], "common": eco["tier_pct"]["common"] + 1}}
    src = CLIENT.read_text(encoding="utf-8")
    assert any(frag not in src for frag in _expected_fragments(mutated))


# The earned-pack odds as the client states them. The server's rule (v4.13,
# 2026-09-14): every won ranked series, in every mode, and every won ranked FFA
# match rolls one flat percentage; there is no sweep roll. Two client sites
# state it: the Get-packs line and the Info article's earned-packs bullet. Only
# the rates they state, and that they name no sweep, are judged; the sentences
# are the client's to word.
RANKED_WINS_PREFIX = 'I18n.Tr("- Ranked wins:'
EARNED_BULLET = "- <b>Earned packs</b>"
_NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
                 "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}


def _ranked_wins_line(src):
    """The English literal RefreshInfo passes for the earned-pack line."""
    body = _span(src, "private static void RefreshInfo", "// ── actions")
    at = body.index(RANKED_WINS_PREFIX) + len('I18n.Tr("')
    return body[at:body.index('")', at)]


def _earned_bullet(src):
    """The earned-packs bullet of the Info article's GETTING PACKS literal."""
    body = _span(src, 'private static string CardsPacks => I18n.Tr(@"', '");')
    at = body.index(EARNED_BULLET)
    return body[at:body.index("\n", at)]


def _stated_rates(text):
    """Every rate a sentence states, as _pct renders it: "20%", "one time in
    five" and "1 in 5" alike. A "one in <word>" it cannot read is kept as
    written, so it never equals a rate."""
    rates = {_pct(float(p)) for p in re.findall(r"(\d+(?:\.\d+)?)%", text)}
    for n in re.findall(r"\b(?:one time|one|1) in (\w+)", text, flags=re.I):
        k = _NUMBER_WORDS.get(n.lower()) or (int(n) if n.isdigit() else 0)
        rates.add(_pct(100 / k) if k else f"one in {n}")
    return rates


def _earned_odds_problems(text, eco):
    """Why a client sentence fails to state the server's earned-pack odds; [] when it does."""
    rates = set(eco["earned_pct"].values())
    if len(rates) != 1:
        return [f"the server's earned odds are not one flat rate: {eco['earned_pct']}"]
    want = _pct(next(iter(rates)))
    stated = sorted(_stated_rates(text))
    problems = [] if stated == [want] else [f"the text states {stated}, the server rolls {want}"]
    if "sweep" in text.lower():
        problems.append("the text still names a sweep")
    return problems


def test_the_client_texts_state_the_servers_earned_pack_odds():
    """The parity assert the transitional pin's docstring specified, put in its place by the Sept 14 client
    text merge (2026-09-15): both client sites are judged on the rates they state and on naming no sweep.
    Until this merge they said 20% / 100% for 1v1 and 10% / 50% for 2v2, 1v2 and FFA, while the server had
    rolled one flat 20% in every mode with no sweep roll since v4.13 -- a false statement about reward rates
    that the transitional test deliberately held, and that would have shipped as seeded server data in five
    languages.

    Both texts also say the chance is the SAME in every ranked mode and name the four, so the mode set is
    part of what they claim: a mode added or dropped server-side makes them wrong even if the surviving
    rates stay flat, and fails here."""
    eco = _economy()
    assert set(eco["earned_pct"]) == {"1v1", "team", "ovt", "ffa"}, eco["earned_pct"]
    line = _ranked_wins_line(CLIENT.read_text(encoding="utf-8"))
    bullet = _earned_bullet(INFO.read_text(encoding="utf-8"))
    assert _earned_odds_problems(line, eco) == [], line
    assert _earned_odds_problems(bullet, eco) == [], bullet
    # the four modes the server rolls for, named in the text that claims they are alike
    for label in ("1v1", "2v2", "1v2", "FFA"):
        assert label in bullet, label


def test_the_earned_odds_judge_refuses_the_old_texts_and_a_split_rate():
    """Negative controls (#391) for the judge both earned-pack texts are held to."""
    assert _stated_rates("rolls a 20% chance (a sweep: 100%)") == {"20%", "100%"}
    assert _stated_rates("one time in five, One time in ten, 1 in 2, one in many") == {"20%", "10%", "50%", "one in many"}
    eco = _economy()
    rate = _pct(eco["earned_pct"]["1v1"])
    old_line = ("- Ranked wins: every ranked 1v1 series you win rolls a 20% chance of a pack (a 2-0 sweep: 100%). "
                "2v2, 1v2 and FFA wins roll 10% (a sweep: 50%). Earned packs wait here until you open them.")
    old_bullet = ("- <b>Earned packs</b>: winning a ranked 1v1 series grants a pack one time in five, and a 2-0 "
                  "sweep always does. 2v2, 1v2 and FFA wins grant one time in ten, a sweep one time in two (an FFA "
                  "sweep is every round won and nobody else scoring).")
    assert _earned_odds_problems(old_line, eco) and _earned_odds_problems(old_bullet, eco)
    # each half of the judge on its own: stale rates with no sweep named, a sweep named with no rate
    assert _earned_odds_problems("- <b>Earned packs</b>: a ranked 1v1 win grants a pack one time in five; "
                                 "2v2, 1v2 and FFA wins one time in ten.", eco)
    assert _earned_odds_problems(f"- Ranked wins: any ranked win rolls a {rate} chance of a pack, "
                                 "and a 2-0 sweep always does.", eco)
    flat_line = f"- Ranked wins: any ranked series you win rolls a {rate} chance of a pack."
    flat_bullet = f"- <b>Earned packs</b>: each ranked series or ranked FFA match you win grants a pack {rate} of the time."
    assert _earned_odds_problems(flat_line, eco) == [] and _earned_odds_problems(flat_bullet, eco) == []
    split = {**eco, "earned_pct": {**eco["earned_pct"], "team": eco["earned_pct"]["1v1"] / 2}}
    assert _earned_odds_problems(flat_line, split) and _earned_odds_problems(flat_bullet, split)


def test_client_prints_per_pack_and_prices_come_from_the_server():
    """The numbers the server can change at runtime are rendered from the
    /pc/me answer, never typed into the text."""
    src = CLIENT.read_text(encoding="utf-8")
    body = src[src.index("private static void RefreshInfo"):src.index("// ── actions")]
    assert re.search(r"TrF\(\"- Buy one for \{0\} gold or \{1\} shards, up to \{2\} paid packs a day\.\", gold, shards, cap\)", body)
    assert re.search(r"TrF\(\"Each pack holds \{0\} cards\.", body)


def test_the_pre_answer_fallbacks_are_the_servers_economy():
    """Before /pc/me answers, RefreshInfo renders fixed fallbacks; they must
    equal PC_ECONOMY too, or a retune shows stale numbers on a failed fetch
    (c4 LOW)."""
    eco = _economy()
    src = CLIENT.read_text(encoding="utf-8")
    body = src[src.index("private static void RefreshInfo"):src.index("// ── actions")]
    m = re.search(r"me\.price_gold : (\d+), shards = me != null \? me\.price_shards : (\d+);", body)
    assert m and (int(m.group(1)), int(m.group(2))) == (int(eco["pack_price_gold"]), int(eco["pack_price_shards"]))
    m = re.search(r"me\.paid_packs_per_day : (\d+), per = me != null \? me\.prints_per_pack : (\d+);", body)
    assert m and (int(m.group(1)), int(m.group(2))) == (int(eco["paid_packs_per_day"]), int(eco["prints_per_pack"]))


def test_the_intent_and_answer_rules_are_pinned_in_the_client():
    """Source-shape pins for the c4/c5/c6 client rules (a repair without a
    reverting test is decoration)."""
    src = CLIENT.read_text(encoding="utf-8")
    api = API.read_text(encoding="utf-8")
    # a verified, owner-keyed journal entry gates every purchase and pack open
    assert "private const char INTENT_SEP = '~';" in src and "INTENT_MAX_ENTRIES = 8" in src
    assert "if (string.IsNullOrEmpty(owner)) return false;" in src
    assert "return Plugin.PcOpenIntent.Value == v;" in src
    assert src.count("if (!WriteIntent(") == 2
    # one entry per owner: another account's entry is neither read, cleared nor overwritten
    assert "list.RemoveAll(p => p[5] == owner);" in src and "if (p[5] != owner) continue;" in src
    assert "int n = list.RemoveAll(p => owner != null && p[5] == owner);" in src
    assert "HasForeignIntent" not in src and "ForeignIntentText" not in src and "INTENT_FOREIGN_EXPIRE_S" not in src
    # a malformed or unowned entry (bad timestamp included) is nobody's
    assert "long.TryParse(parts[4], out unix)" in src and "malformed or unowned intent discarded" in src
    assert "INTENT_HARD_RETIRE_S" not in src
    # only a committed answer, the not-found rule, the deleted account or three
    # unreadable 2xx answers retire it
    assert 'PcErrorStr(resp, "status")' in src and "if (http == 404)" in src and "if (http == 410)" in src
    assert "UNPARSEABLE_RETIRE_STRIKES = 3" in src and "unparseableStrikes >= UNPARSEABLE_RETIRE_STRIKES" in src
    assert "if (a != null) unparseableStrikes = 0;" in src and "meRefreshAt = 0f; unparseableStrikes = 0;" in src
    assert 'return "http";   // a plain-string detail' in api
    # the price gate keys on when the /pc/me that produced the cache LEFT
    assert "ApiClient.PcMeDispatchedAt <= priceChangedAt" in src
    assert "PcMeDispatchedAt = dispatched;" in api and "PcMeDispatchedAt = -1f;" in api
    # + FetchPcPacks, the pack history pager (Sept 12); + the five card
    # trading calls (PcTradeSummary, PcTrades, PcTradePropose, PcTradeAct,
    # FetchPcCollectionOf), each fenced on the epoch it was dispatched under;
    # + PcDiscardBatch, whose balance write into the cache is fenced the same
    # way (board row 25); + PcDanceSelect (dance cards)
    assert api.count("int epoch = _pcCacheEpoch;") == 12
    # dance cards: the dance pick writes the cached /pc/me only under the epoch it read
    pick = api[api.index("public static void PcDanceSelect("):]
    pick = pick[:pick.index("\n        }\n")]
    assert "int epoch = _pcCacheEpoch;" in pick and "if (ok && epoch == _pcCacheEpoch && CachedPcMe != null)" in pick
    # an empty binder after an identity edge is refetched
    assert "if (view == View.Binder && ApiClient.CachedPcCollection == null && ApiClient.PcCollectionError == null)" in src
    # the title line is the translated rank tier plus the SEPARATELY translated
    # shop title (Sept 12: the RANK slot never shows the shop title, a rank
    # name is never a subtitle, and a shop title goes through the same runtime
    # lookup the Shop list uses for catalogue names)
    assert "string title = TitleLine(p);" in src and "if (title.Length > 0) lines.Add(title);" in src
    assert "UIFactory.SetTextRaw(t.txtTitle, TitleLine(p));" in src
    assert 'string tier = string.IsNullOrEmpty(p.rank_name) ? "" : I18n.Tr(p.rank_name);' in src
    assert 'string shop = string.IsNullOrEmpty(p.title) ? "" : I18n.Tr(p.title);' in src
    assert 'string shop = p.title ?? "";' not in src
    assert 'return tier.Length > 0 ? tier + "  ·  " + shop : shop;' in src
    # the i18n source follows the client text (c6 L)
    blob = (ROOT / "tools" / "i18n_source.json").read_text(encoding="utf-8")
    for key in ("The pack answer could not be read - checking again shortly",
                "Your pack was opened but its answer could not be read - check your binder",
                "This account was deleted - there is no pack to recover"):
        assert key in blob, key
    assert "Another account's pack is still being resolved" not in blob
    assert '"kind|ref|pay|price|unix|owner"' in (ROOT / "plugin" / "Plugin.cs").read_text(encoding="utf-8")


def test_the_compose_freezes_and_the_busy_retry_is_fenced_while_an_attempt_is_pending():
    """Card trading round 2, TC-M1. The freeze: from Send's commit through
    its answer, or through the busy retry's answer, Back, the pickers and a
    new compose are ignored by the `if (tradeActInFlight)` rule the accept
    and close clicks already follow. The fence: the busy retry asks
    PcTradeRules.RetryCheck (executed by the rules harness) BEFORE it runs,
    and a dropped proposal retry releases the attempt and shows busy. Each
    pin is asserted inside its own method, so a gate moved or removed reds
    it (a repair without a reverting test is decoration)."""
    src = CLIENT.read_text(encoding="utf-8")
    end = "\n        }\n"
    gate = 'if (tradeActInFlight) { FrozenInput("%s"); return; }'

    def body(sig):
        return _span(src, sig, end)

    back = body("private static void OnComposeBack()")
    assert gate % "back" in back and back.index(gate % "back") < back.index("EndCompose();")
    pick = body("private static void ToggleComposeCard(Tile t, bool mine)")
    assert "if (p == null || !composing" in pick
    assert pick.index("if (p == null || !composing") < pick.index(gate % "pick") < pick.index("var side = ")
    # BINDER-UI-1 B4/B5: a new proposal starts at Trade on a binder card (the
    # compose screen and its player search left the Trades sub tab); Trade is
    # frozen by the same gate before it touches the proposal
    trade = body("private static void OnTradeClick(Tile t)")
    assert trade.index(gate % "trade") < trade.index("BinderViewRules.Tray(") < trade.index("BeginTray(id);")
    # the tray's Cancel and the lever's "back" are the one frozen Back handler
    assert "private static void OnTrayCancel() { OnComposeBack(); }" in src
    # CLIENT-FOLD-6 FIX 1B R4: the label is lifted against its own button laid on the binder's model
    assert '"Cancel", 14f, NativeUI.OnSurface(C_WHITE, ReadableSurfaces.On(BinderModel, C_BTN.r, C_BTN.g, C_BTN.b, C_BTN.a)), C_BTN, OnTrayCancel, sizeDelta' in src
    assert 'case "back": OnComposeBack(); break;' in src
    assert "() => { EndCompose(); NativeUI.MarkDirty(); }" not in src
    # the fence runs before the retry does
    co = body("private static IEnumerator RetryCo(int ep, int seq, string terms, Action a, Action dropped)")
    check = "PcTradeRules.RetryCheck(ep, uiEpoch, seq, composeSeq, terms, termsNow)"
    assert check in co and co.index(check) < co.index("try { a(); }")
    assert "PcTradeRules.TermsKey(composeTo, composeGive, composeGet)" in co
    assert co.index("PcTradeRules.RetryVerdict.ComposeChanged") < co.index("try { a(); }")
    # three retry sites: the proposal (fenced on its compose and terms), the
    # trade actions (identity only) and the binder read (its compose only)
    assert src.count("RetryLater(ep") == 3
    propose = body("private static void ProposeNow(")
    assert "RetryLater(ep, seq, PcTradeRules.TermsKey(to, give, get)," in propose
    assert "ProposeNow(id, to, give, get, nonce, seq, true), ProposeRetryDropped);" in propose
    act = body("private static void TradeAct(")
    assert "RetryLater(ep, PcTradeRules.NoComposeFence, null, () => TradeAct(action, id, t, true), null);" in act
    assert "RetryLater(ep, seq, null, () => FetchTheirBinder(id, seq), null);" in src
    dropped = body("private static void ProposeRetryDropped()")
    assert "tradeActInFlight = false;" in dropped and 'Say(ReasonText("busy"), C_WARN);' in dropped
    # the nonce stays bound to the same key the retry compares
    assert "string key = PcTradeRules.TermsKey(composeTo, give, get);" in src


def test_the_trades_cache_takes_an_answer_only_through_the_ordering_fence():
    """Card trading round 2, TC-L1. Both trades reads take a dispatch number
    when they are SENT (after the throttle and in-flight returns, which send
    nothing), and each cache slot is written only when
    PcTradeRules.TradeCacheFence (executed by the rules harness) takes the
    answer, so a late full answer cannot put a newer summary back. An answer
    kept out moves no FetchedAt stamp, and one kept-out full answer is asked
    again, never a chain of them."""
    api = API.read_text(encoding="utf-8")
    end = "\n        }\n"
    summary = _span(api, "public static void PcTradeSummary(", end)
    full = _span(api, "public static void PcTrades(string steamId, bool force, Action<bool, string> callback)", end)
    dispatch = "int order = pcTradeFence.Dispatch();"
    assert summary.index("pcTradeSummaryInFlight = true;") < summary.index(dispatch)
    assert full.index("pcTradesInFlight = true;") < full.index(dispatch)
    # round 3 re-pin (TC-L5): each slot is written only where the landing
    # (LandSummary / LandFull, which reach TakeSummary / TakeFull) let the
    # answer through; the properties pinned here are unchanged
    assert ("else if (ok) { CachedPcTradeSummary = s; "
            "PcTradeSummaryFetchedAt = Time.realtimeSinceStartup; PcTradeSummaryError = null; }") in summary
    assert summary.index("bool keptOut = !pcTradeFence.LandSummary(order,") < summary.index("CachedPcTradeSummary = s;")
    fenced = _span(full, "bool keptOut = !pcTradeFence.LandFull(order,", "else { PcTradesError = resp;")
    assert fenced.index("if (keptOut)") < fenced.index("else if (ok)")
    fenced = fenced[fenced.index("else if (ok)"):]
    for write in ("CachedPcTrades = f;", "PcTradesFetchedAt = Time.realtimeSinceStartup;",
                  "CachedPcTradeSummary = f;", "PcTradeSummaryFetchedAt = PcTradesFetchedAt;"):
        assert write in fenced, write
    # the two slots are written nowhere else but the clear (BINDER-UI-1 B7: and
    # the look lever's stand-in setter, which writes each slot once and is
    # called from the stand-in alone, which only a lever reaches)
    dev = _span(api, "internal static void DevSetTrades(PcTradeFull full)", end)
    assert dev.count("CachedPcTradeSummary = ") == 1 and dev.count("CachedPcTrades = ") == 1
    rest = api.replace(dev, "")
    assert rest.count("CachedPcTradeSummary = ") == 3 and rest.count("CachedPcTrades = ") == 2
    client = CLIENT.read_text(encoding="utf-8")
    assert client.count("ApiClient.DevSetTrades(") == 1
    assert "ApiClient.DevSetTrades(" in _span(client, "private static void DevTradesStandIn()", end)
    assert api.count("DevSetTrades(") == 1
    assert "CachedPcTradeSummary = null; CachedPcTrades = null;" in api
    clear = _span(api, "private static void ClearPcTradeCaches()", end)
    assert "pcTradeFence.Clear(); pcTradesStaleReask = false;" in clear
    # one re-ask per kept-out success: the re-ask's own answer is marked
    assert "bool reask = pcTradesStaleReask; pcTradesStaleReask = false;" in full
    assert "bool reaskNow = keptOut && ok && !reask;" in full and "if (again || reaskNow)" in full
    assert "pcTradesStaleReask = reaskNow;" in full


def test_the_trades_entry_edge_is_re_armed_by_the_close_and_by_every_frame_off_the_view():
    """Card trading round 2, TC-L2. Every entry to the Trades view forces the
    full read (C12). The edge (PcTradeRules.TradesEntryEdge, executed by the
    rules harness) is re-armed by the overlay closing and by a frame off the
    view - tracked on every MaybeTick call, ahead of its two-second throttle,
    as the Settings edge is - and the read it owes goes through
    PcTradeRules.FullReadDue and is marked issued."""
    src = CLIENT.read_text(encoding="utf-8")
    end = "\n        }\n"
    closed = _span(src, "internal static void OnOverlayClosed()", end)
    assert "tradesEdge.OverlayClosed();" in closed
    tick = _span(src, "internal static void MaybeTick(bool onTab, bool onSettings)", end)
    frame = "tradesEdge.Frame(onTab && view == View.Trades);"
    assert frame in tick and tick.index(frame) < tick.index("if (Time.unscaledTime < tickAt) return;")
    trades = _span(src, "private static void TickTrades(string id, bool onTab)", end)
    assert "bool owed = tradesEdge.Tick(onTrades, Now);" in trades
    due = "PcTradeRules.FullReadDue(onTrades, PcTradeRules.ReadsAllowed(tradeDiscovery), owed, Now, tradesFullAt)"
    assert trades.index(due) < trades.index("ReadTrades(id, owed);") < trades.index("tradesEdge.ReadIssued();")
    reset = _span(src, "private static void ResetTrades()", end)
    assert "tradesEdge.Reset();" in reset
    # the proxy's own fields are gone: the edge has one owner
    assert "lastOnTrades" not in src and "lastTradesTickAt" not in src


def test_every_deferred_trades_and_binder_re_read_is_bound_to_its_identity_generation():
    """Card trading round 3, TC-M2. The trades re-ask and the binder re-read
    are sent one frame after the answer that scheduled them. Each carries the
    Player Cards generation captured when it was scheduled - the dispatch
    epoch, which the epoch check above the scheduling line has just proved
    current - and after the yield asks PcTradeRules.GenerationCurrent
    (executed by the rules harness) before it sends anything; a mismatch drops
    it with its decisive line. The sweep's other half: an answer from before an
    edge releases no latch and consumes no remembered demand (both edges
    release them), so it cannot free a read or swallow a demand that belongs
    to the new generation. Item 18 fix pass 4 (finding 7) adds the balance
    demand's re-read, bound the same way."""
    api = API.read_text(encoding="utf-8")
    end = "\n        }\n"
    check = "if (!PcTradeRules.GenerationCurrent(genAtSchedule, _pcCacheEpoch))"
    # (a) and (b): each deferred re-read checks the generation after its one
    # yield and before its one send, and logs the drop in its own family
    for sig, line, send in (
            ("private static IEnumerator RefetchTradesNextFrame(string steamId, int genAtSchedule)",
             '"[PC-TRADE-SENTINEL] stale-generation dropped kind=trades gen_at_schedule="',
             "PcTrades(steamId, true, null);"),
            ("private static IEnumerator RefetchCollectionNextFrame(string steamId, int genAtSchedule)",
             '"[PC] collection deferred re-read dropped: identity changed gen_at_schedule="',
             "FetchPcCollection(steamId, true);")):
        co = _span(api, sig, end)
        for piece in ("yield return null;", check, line, "yield break;", send):
            assert co.count(piece) == 1, (sig, piece)
        assert (co.index("yield return null;") < co.index(check) < co.index(line)
                < co.index("yield break;") < co.index(send)), sig
    # Item 18 fix pass 4, finding 7: the balance demand's re-read
    # (RefetchPcMeNextFrame) is bound the same way: its one yield, then the
    # generation check and its own drop line, before its one send. It also
    # sends nothing while a /pc/me read is on the wire: that latch is
    # released by a landing, stale or not, never by an edge, so a read on the
    # wire by then was sent after the landing that scheduled this one, and it
    # answers the demand. The scheduling line binds the generation current at
    # that landing, the one PcReadDemand.Landed has just matched the demand
    # to; gate q5 (test_pc_quick_shard.py) pins its two callers.
    me_drop = '"[PC] me deferred re-read dropped: identity changed gen_at_schedule="'
    co = _span(api, "private static IEnumerator RefetchPcMeNextFrame(string steamId, int genAtSchedule)", end)
    for piece in ("yield return null;", check, me_drop, "if (pcMeInFlight)", "FetchPcMe(steamId, true);"):
        assert co.count(piece) == 1, piece
    assert co.count("yield break;") == 2
    assert (co.index("yield return null;") < co.index(check) < co.index(me_drop) < co.index("yield break;")
            < co.index("if (pcMeInFlight)") < co.index("FetchPcMe(steamId, true);"))
    assert api.count("StartCoroutine(RefetchPcMeNextFrame(steamId, _pcCacheEpoch));") == 1
    # three definitions and three scheduling lines, nothing else
    assert api.count("NextFrame(") == 6
    # (c): each scheduling line passes the callback's own dispatch epoch, below
    # the epoch check that proved it current; the latch and the remembered
    # demand are released only below that check too
    for sig, drop, latch, sched in (
            ("public static void FetchPcCollection(string steamId, bool force = false, Action<bool, string> callback = null)",
             '"[PC] collection answer dropped: identity changed"',
             "pcCollInFlight = false;\n                bool again = pcCollForceAgain; pcCollForceAgain = false;",
             "Plugin.Instance.StartCoroutine(RefetchCollectionNextFrame(who, epoch));"),
            ("public static void PcTrades(string steamId, bool force, Action<bool, string> callback)",
             '"[PC] trades answer dropped: identity changed"',
             "pcTradesInFlight = false;\n                bool again = pcTradesForceAgain; pcTradesForceAgain = false;",
             "Plugin.Instance.StartCoroutine(RefetchTradesNextFrame(who, epoch));")):
        body = _span(api, sig, end)
        assert body.count(latch) == 1 and body.count(sched) == 1, sig
        assert body.index("if (epoch != _pcCacheEpoch)") < body.index(drop) < body.index(latch) < body.index(sched), sig
    for sig, latch in (
            ("public static void PcTradeSummary(", "pcTradeSummaryInFlight = false;"),
            ("public static void FetchPcCollectionOf(string steamId, string subjectSteamId, Action<bool, string> callback)",
             "pcCollOfInFlight = false;")):
        body = _span(api, sig, end)
        assert body.count(latch) == 1, sig
        assert body.index("if (epoch != _pcCacheEpoch)") < body.index(latch), sig
    # both edges advance the generation, clear, and then release every latch
    release = _span(api, "private static void ReleasePcReadLatches()", end)
    for latch in ("pcTradeSummaryInFlight = false;", "pcTradesInFlight = false;", "pcCollInFlight = false;",
                  "pcCollForceAgain = false;", "pcCollOfInFlight = false;"):
        assert latch in release, latch
    assert "pcTradesForceAgain = false;" in _span(api, "private static void ClearPcTradeCaches()", end)
    assert api.count("_pcCacheEpoch++;") == 2 and api.count("ReleasePcReadLatches();") == 2
    ident = _span(api, "internal static void OnLocalIdentityChanged()", end)
    assert ident.index("_pcCacheEpoch++;") < ident.index("ClearPcTradeCaches();") < ident.index("ReleasePcReadLatches();")
    assert ("                _pcCacheEpoch++;\n                CachedPcMe = null; CachedPcCollection = null;\n"
            "                ClearPcTradeCaches();\n                ReleasePcReadLatches();\n") in api


def test_the_trades_reads_land_state_bearing_failures_through_the_same_fence():
    """Card trading round 3, TC-L5. Each trades answer, success or failure,
    lands through PcTradeRules.TradeCacheFence exactly once (LandSummary /
    LandFull, executed by the rules harness), after the parse and before any
    write. An answer the fence keeps out writes no cache and no error string,
    and its callback hears ApiClient.PcStaleOrder, which TradeReadLanded
    ignores before it classifies anything, so a stale 404 or 503 behind a
    newer answer can neither eject the view nor move the recheck. Only a
    success kept out is asked again."""
    api = API.read_text(encoding="utf-8")
    src = CLIENT.read_text(encoding="utf-8")
    end = "\n        }\n"
    assert 'internal const string PcStaleOrder = "stale-order";' in api
    # TakeSummary / TakeFull are reached only through the two landings
    assert api.count("pcTradeFence.Take") == 0
    tail = "(order, ok, ok ? 200 : PcHttpCode(resp), ok ? null : PcTradeErrorCode(resp));"
    for sig, land, parse, cache, error in (
            ("public static void PcTradeSummary(",
             "bool keptOut = !pcTradeFence.LandSummary" + tail,
             'if (ok) { s = ParsePcTradeSummary(resp); if (s == null) { ok = false; resp = "parse"; } }',
             "else if (ok) { CachedPcTradeSummary = s;", "PcTradeSummaryError = resp;"),
            ("public static void PcTrades(string steamId, bool force, Action<bool, string> callback)",
             "bool keptOut = !pcTradeFence.LandFull" + tail,
             'if (ok) { f = ParsePcTradeFull(resp); if (f == null) { ok = false; resp = "parse"; } }',
             "CachedPcTrades = f;", "PcTradesError = resp;")):
        body = _span(api, sig, end)
        assert body.count(land) == 1 and body.count("pcTradeFence.Land") == 1, sig
        assert body.count(error) == 1, sig
        assert (body.index("if (epoch != _pcCacheEpoch)") < body.index(parse) < body.index(land)
                < body.index("if (keptOut)") < body.index(cache) < body.index(error)), sig
        assert body.count("callback?.Invoke(!keptOut && ok, keptOut ? PcStaleOrder : resp);") == 1, sig
        assert 'stale answer kept out kind=' in body and ' outcome=" + (ok ? "ok" : "fail")' in body, sig
    full = _span(api, "public static void PcTrades(string steamId, bool force, Action<bool, string> callback)", end)
    assert "bool reaskNow = keptOut && ok && !reask;" in full and "if (again || reaskNow)" in full
    assert "pcTradesStaleReask = reaskNow;" in full
    # the landing handler ignores the sentinel before it classifies anything
    landed = _span(src, "private static void TradeReadLanded(string kind, bool ok, string resp)", end)
    ignore = 'resp == "stale-identity" || resp == ApiClient.PcStaleOrder)) return;'
    assert landed.count(ignore) == 1
    assert landed.index(ignore) < landed.index("PcTradeRules.Classify(")


def test_the_binder_tile_layout_repairs_are_pinned_one_by_one():
    """The three repairs behind the 2026-09-12 binder screenshot, each on its
    own so deleting any one of them fails here: the face slot asks for no
    preferred size (a 375x525 sprite used to claim 525 px and crush the
    action row), the action row keeps a minimum height, and the action
    labels clip (TMP Masking) rather than blank under Truncate. Since
    2026-09-13 there is no View button: the face and the text block open the
    card on click (through the same-frame guard), and a hint line under the
    grid says so."""
    src = CLIENT.read_text(encoding="utf-8")
    tile = _span(src, 't.face = UIFactory.CreatePanel(name + "_f"', "private static string RatingLine")
    assert "UIFactory.AddLE(t.face, prefW: 0, prefH: 0, flexH: 1, flexW: 1);" in tile
    # BINDER-UI-1 B1: the row's height is the view rule's RowH (22, held by the
    # rules harness's same-box cases), so both views keep one tile box
    assert "UIFactory.AddLE(t.actions, prefH: BinderViewRules.RowH, minH: BinderViewRules.RowH, flexH: 0);" in tile
    rules = (ROOT / "plugin" / "BinderViewRules.cs").read_text(encoding="utf-8")
    assert "InnerPadY = 4f, RowH = 22f;" in rules
    assert "foreach (var o in new[] { t.btnDiscardTxt, t.btnDupesTxt })" in tile
    assert "if (o != null) { UIFactory.SetOverflowMode(o, 2); UIFactory.SetWordWrap(o, false); }" in tile
    assert "btnView" not in src
    assert "foreach (var go in new[] { t.face, t.textBlock })" in tile
    assert "ch.onClick = () => OnTileClick(tile);" in tile
    assert "if (t == null || t.print == null || Time.frameCount == cardPopupFrame) return;" in src
    assert 'UIFactory.CreateText("PcBHint", binderRoot.transform, "Click a card to view it"' in src
    # the guard's WRITE side (r5): the frame is stamped where the popup opens and where it
    # closes, and the backdrop's own handler reads it; the info popup captures its frame too
    show = _span(src, "private static void ShowCard(Tile t)", "private static void OnTileClick")
    assert show.count("cardPopupFrame = Time.frameCount;") == 1
    hide = _span(src, "internal static void HideCardPopup()", "private static")
    assert hide.count("cardPopupFrame = Time.frameCount;") == 1
    assert src.count("cardPopupFrame = Time.frameCount;") == 2
    assert "bdClick.onClick = () => { if (Time.frameCount != cardPopupFrame && ClickGuard.Claim(bd)) HideCardPopup(); };" in show
    nat = NATIVE.read_text(encoding="utf-8")
    assert "int opened = Time.frameCount;" in nat
    assert "bdClick.onClick = () => { if (Time.frameCount != opened && ClickGuard.Claim(bd)) HideInfoPopup(); };" in nat


def test_the_pack_history_keeps_the_servers_order_and_follows_its_signals():
    """Sept 12 review items 2-4 and the second round's findings on them: the
    strip's pager keeps the server's (opened_at, id) DESC order on EVERY
    insertion path, keeps its first page's total for the life of the anchored
    chain and counts a head insert once against that page's head, drops its
    pages on a language change, and asks a page again when a face it holds
    answers 404 -- spending the key only once the page came back carrying
    the print, dropping the chain when it did not. Signals, never a timer."""
    src = CLIENT.read_text(encoding="utf-8")
    api = API.read_text(encoding="utf-8")
    hist = _span(src, "// ── pack history (the strip's pager)", "private static void HistoryMarkDiscarded")
    notfound = _span(hist, "private static void OnHistoryFaceNotFound", "private static bool FaceRefetchWaiting")
    refetch = _span(hist, "private static void RefetchHistoryPage", "private static void SettleFaceRefetches")
    settle = _span(hist, "private static void SettleFaceRefetches", "private static bool AnswerHoldsPrint")
    merge = _span(hist, "private static void MergeHistoryPage", "private static void HistoryInsertHead")
    head = _span(hist, "private static void HistoryInsertHead(", "private static void HistoryReset()")
    reset = _span(hist, "private static void HistoryReset()", "private static void EnsureHistory")
    # item 3: the server's keyset pair, never the timestamp alone, on BOTH
    # insertion paths -- a merged page is sorted, a head insert walks past
    # every pack that sorts before it instead of taking index 0
    assert 'int c = string.CompareOrdinal(y.opened_at ?? "", x.opened_at ?? "");' in hist
    assert 'return c != 0 ? c : string.CompareOrdinal(y.pack_id ?? "", x.pack_id ?? "");' in hist
    assert merge.count("packHistory.Sort(ServerOrder);") == 1
    assert "packHistory.Sort((x, y) =>" not in src
    assert "while (at < packHistory.Count && ServerOrder(packHistory[at], a) < 0) at++;" in head
    assert "packHistory.Insert(at, a);" in head and "historyIndex = at;" in head
    assert "packHistory.Insert(0, a);" not in hist and "historyIndex = 0;" not in head
    # the total: the first page's is the chain's, adopted exactly once and
    # never replaced by a later page's (a pack opened elsewhere since is one
    # the anchored chain cannot reach)
    assert merge.count("historyTotal = h.total;") == 1
    assert _span(merge, "if (!historyAnchored)", "lastPack =").count("historyTotal = h.total;") == 1
    assert "historyTotal = Math.Max(h.total, packHistory.Count);" not in src
    assert "historyAnchored = false; historyAnchor = null;" in reset
    # item 4: a head insert is one more only when the list did not hold it
    # AND it is newer than the anchored page's head -- a delayed answer for a
    # pack older than that head was already in the first page's total
    assert "bool absent = packHistory.RemoveAll(x => x.pack_id == a.pack_id) == 0;" in head
    assert "if (absent && historyAnchored && (historyAnchor == null || ServerOrder(a, historyAnchor) < 0)) historyTotal++;" in head
    assert head.count("historyTotal++") == 1 and hist.count("historyTotal++") == 1
    assert "if (absent && historyTotal > 0) historyTotal++;" not in hist
    # item 2a: a language change drops the loaded pages (the server keys face
    # revisions under the answer's locale); an answer from before the reset
    # is dropped on landing
    assert "HookHistorySignals();" in _span(src, "internal static void BuildInto(Transform parent)", 'var header = new GameObject("PcHdr");')
    assert "I18n.LocaleChanged += OnHistoryLocaleChanged;" in hist
    assert _span(hist, "private static void OnHistoryLocaleChanged()", "private static string FaceRefetchKey").count("HistoryReset();") == 1
    assert "historyGen++;" in reset
    assert "if (ep != uiEpoch || gen != historyGen) return;" in refetch
    # item 2b: a 404 for a face the history holds asks that page again, older
    # pages included -- the cursor of the page that brought each pack is
    # remembered for exactly this
    assert "internal static event Action<string, string, string> PcFaceNotFound;" in api
    assert "if (!ok && code == 404) NotePcFaceNotFound(url);" in api
    assert 'private const string PC_FACE_ROUTE = "/api/v1/pc-face/";' in api
    assert "ApiClient.PcFaceNotFound += OnHistoryFaceNotFound;" in hist
    assert "if (!historyRefetching.Add(cursor)) return;" in refetch
    assert 'historyPageOf[a.pack_id] = cursor ?? "";' in merge
    assert 'historyPageOf.TryGetValue(a.pack_id ?? "", out cursor);' in notfound
    # Sept 14 batch C1/S3: a discarded print KEEPS its face for its owner --
    # the tile and the card view draw it stamped, and the public face route
    # (/api/v1/pc-face/, the only route this signal fires on) serves it like a
    # live one. So a 404 for a discarded print's face asks its page again like
    # any other. The `|| p.discarded` skip that stood here was the earlier rule,
    # where such a face was only ever shown out of the client's own cache;
    # leaving it in would have made exactly those prints the ones that never
    # recover a face. The second line pins the decision, not just the spelling.
    assert "if (p.print_id != printId || p.face_rev != faceRev) continue;" in notfound
    assert "p.discarded" not in notfound
    assert "if (at >= 0) packHistory[at] = a; else packHistory.Add(a);" in merge
    # ...and the key is spent by the ANSWER, never at the ask: the ask records
    # the wait (a key already waiting is not asked twice); the answer spends
    # the key when the page carries the print, and drops the chain -- the
    # reset clears the key with the rest -- when the print moved past the
    # page's end, so the fresh chain refreshes it
    assert "if (faceRefetched.Contains(key) || FaceRefetchWaiting(key)) return;" in notfound
    assert 'faceRefetchPending.Add(new FaceRefetch { key = key, printId = printId, cursor = cursor ?? "" });' in notfound
    assert notfound.count("faceRefetched.Add(") == 0 and hist.count("faceRefetched.Add(") == 1
    assert "if (AnswerHoldsPrint(h, r.printId)) faceRefetched.Add(r.key); else moved = true;" in settle
    assert settle.count("HistoryReset();") == 1 and "SettleFaceRefetches(h, cursor);" in refetch
    assert "faceRefetchPending.Clear();" in reset
    # a failed refetch leaves its keys unspent and the next ask waits out the
    # pager's own 30 s
    assert "historyFailedAt = Now;" in refetch and "faceRefetchPending.RemoveAll(r => r.cursor == cursor);" in refetch
    assert "if (Now - historyFailedAt < 30f) return;" in notfound
    # no polling: the block reads no clock beyond the paint-time retry throttle
    assert "Time.unscaledTime" not in hist and "Time.realtimeSinceStartup" not in hist


def test_the_dev_face_cache_writer_disposes_of_what_it_replaces():
    """The broadcast lever seeds binder-faces again and again in one process.
    Each seeding overwrote the same ten cache entries and left every earlier
    Sprite/Texture2D alive on the GPU until teardown. The writer now puts the
    replacement in place first, moves any tile still showing the old sprite
    onto it, and only then destroys the old sprite and its texture -- never a
    texture the new sprite shares."""
    faces = FACES.read_text(encoding="utf-8")
    put = _span(faces, "internal static void DevPut(", "internal static Sprite Cached(")
    replace = put.index("cache[key] = new Entry { tex = spr.texture, spr = spr, bytes = bytes, lastUse = Time.realtimeSinceStartup };")
    rebind = put.index("foreach (var go in showing) SetFace(go, spr);")
    destroy = put.index("UnityEngine.Object.Destroy(old.spr)")
    assert replace < rebind < destroy
    assert put.count("UnityEngine.Object.Destroy(old.spr)") == 1
    assert put.count("if (old.tex != null && old.tex != spr.texture) UnityEngine.Object.Destroy(old.tex);") == 1
    assert "if (old.spr == spr) return;" in put
    assert "if (bindings[i].spr == old.spr && bindings[i].go != null) showing.Add(bindings[i].go);" in put
    # the byte ledger still moves exactly once each way per replacement
    assert put.count("cacheBytes -= old.bytes;") == 1 and put.count("cacheBytes += bytes;") == 1


def test_the_paid_cap_copy_is_not_universal():
    """Five paid packs a day holds for most accounts; the server exempts one.
    The Get packs text reads /pc/me's paid_cap_exempt (absent = false) and
    says so for that account; the Info library qualifies its own sentence."""
    src = CLIENT.read_text(encoding="utf-8")
    api = API.read_text(encoding="utf-8")
    info = INFO.read_text(encoding="utf-8")
    assert 'me.paid_cap_exempt = PcBool(PcTopLevel(json, "paid_cap_exempt"));' in api
    assert 'internal static bool PcBool(string raw) => raw == "true";' in api   # absent reads false
    body = _span(src, "private static void RefreshInfo", "// ── actions")
    assert "me != null && me.paid_cap_exempt" in body
    assert 'I18n.TrF("- Buy one for {0} gold or {1} shards. No daily limit on this account.", gold, shards)' in body
    assert "Up to 5 paid packs a day for most accounts" in info
    assert "Up to 5 paid packs a day." not in info


def test_the_info_library_states_what_the_cards_settings_actually_do():
    """The Player Cards category registers its three articles, and their text
    states the server's behaviour: there is no opt-out and the pool is the
    players the merged pool word admits (run the mod, from a Steam account,
    unbanned); Public collection is what hides a binder; deletion is what
    removes cards; a card's stats, tier and title are frozen while its name and
    picture stay live; self, Foil and Signed pulls are announced at any rarity.

    (The opt-out this docstring described -- it stopped new cards and plated
    existing ones -- was removed on 2026-09-13; the asserts below have refused
    its wording since, and this sentence had not caught up.)"""
    src = INFO.read_text(encoding="utf-8")
    start = src.index("Color = CAT_CARDS, Articles")
    nxt = src.find("new Category {", start + 1)
    cat = src[start:nxt if nxt >= 0 else len(src)]
    assert re.search(r'Key = "cards",\s+Title = \(\) => I18n\.Tr\("Player Cards"\),\s+Body = \(\) => CardsIntro \+ "\\n\\n" \+ CardsPacks', cat)
    # Since item 20 the page is COMPOSED: the binder-sort block is its own key
    # beside CardsFace rather than three more lines inside it, so the page's
    # four shipped translations survive the addition. See
    # test_the_reading_a_card_page_keeps_its_translated_body below.
    assert re.search(r'Key = "cards-face",\s+Title = \(\) => I18n\.Tr\("Reading a card"\),\s+Body = \(\) => CardsFace \+ "\\n\\n" \+ CardsBinderSort', cat)
    assert re.search(r'Key = "cards-pictures",\s+Title = \(\) => I18n\.Tr\("Card pictures & settings"\),\s+Body = \(\) => CardsPictures', cat)
    # frozen vs live
    assert "rating, record, rank tier, top card and title as they were that day" in src
    assert "Two things on a card stay live: the player's name (a rename follows) and their picture" in src
    assert "A card's rating, record, rank tier and shop title are frozen at the snapshot it was minted from." in src
    assert "The name and the picture are live: a card of a renamed player shows the new name" in src
    assert "The player's current name - a rename follows onto every card of them" in src
    assert "and it never changes afterwards" not in src and "Everything on a card is frozen" not in src
    # no opt-out and no picture setting (2026-09-13) vs Public collection vs deletion
    # ...and it states the pool word this build carries (_PC_POOL_RULE = 3), not the one before it:
    # the article said "every registered player" two paragraphs below the intro's own corrected
    # sentence, so the tab header's member count and the article disagreed by an order of magnitude
    assert "There is no opt-out: every player who has run the mod from a Steam account and is not banned is in the pool, and cards of you stay in the binders that hold them." in src
    assert "every registered player" not in src
    assert "The picture is not a setting: every card of you shows your Steam picture until your PC has sent the character, then the character - including cards pulled before it was sent." in src
    assert "<b>Public collection</b> is the setting that shows or hides your binder from others" in src
    assert "Deleting your data is what removes cards: your binder is emptied, and every card of you is removed from every other player's binder." in src
    assert "If the player deletes their data, every card of them is removed from every binder." in src
    assert "Click a binder tile to see the card full size." in src
    assert "Opt out</b>" not in src and "If the player opts out" not in src and "Deleting your account" not in src
    assert "and hides your binder" not in src
    # announcements: Epic-or-better, plus self / Foil / Signed at any rarity
    assert "and so is a pull of your own card, a Foil or a Signed print at any rarity" in src
    assert "A Rare or lower pull that is none of those is not announced." in src
    assert "Rares and below are never announced." not in src
    # the cap
    assert "Up to 5 paid packs a day for most accounts" in src


def test_the_renderer_fences_its_pixel_inputs_and_keeps_a_refused_request_armed():
    """r6 M4/M5/L7/L8 + L12 (2026-09-13): the state key ends with the live
    face/colour/effect inputs and an abandoned run asks for a refresh when
    those moved; Start says whether it started and a refused request stays
    armed (a five-second retry); a face copy that fails refuses the capture;
    a face that cannot be equipped aborts the run before any upload; leaving
    Settings re-arms its one check."""
    pr = PORTRAIT.read_text(encoding="utf-8")
    assert '+ "|" + LiveInputsKey();' in pr
    assert "return (face + \"~\" + gear).Replace('|', '_');" in pr
    assert 'if (i >= 0 && key.Substring(i + 1) != LiveInputsKey()) RequestRefresh("inputs changed");' in pr
    assert pr.count("{ Abandon(key); yield break; }") == 5 and pr.count("{ Abandon(key); return; }") == 1   # 3 render yields, the matte gate, the upload retry; the upload's own
    assert "if (Rendering || UploadInFlight || Stale(key)) yield break;" not in pr
    assert 'LastResult = "aborted"; yield break;' not in pr
    assert "private static bool Start(string why, bool upload)" in pr
    # dance cards: a matured refresh goes through the dance decision (RefreshStart),
    # which keeps a deferred one armed and otherwise falls through to Start
    assert 'if (Rendering || UploadInFlight || !RefreshStart(_refreshWhy ?? "preset")) { _refreshAt = Time.realtimeSinceStartup + 5f; return; }' in pr
    dance = DANCE.read_text(encoding="utf-8")
    rs = dance[dance.index("private static bool RefreshStart(string why)"):]
    rs = rs[:rs.index("\n        }\n")]
    assert "if (defer) return false;" in rs and rs.rstrip().endswith("return Start(why, true);")
    assert 'if (!Start("visit", true)) { _refreshAt = Time.realtimeSinceStartup + 5f; _refreshWhy = "visit"; }' in pr
    assert 'catch { inp.refusal = "the face could not be copied"; return inp; }' in pr and "inp.face = f;" not in pr
    assert "private static bool AfterActivate(" in pr and "return faceOk;" in pr and "if (face != null) faceOk = false;" in pr
    assert 'if (!AfterActivate(rep, clone, data, inp.face, null)) { LastResult = "render failed: the captured face could not be equipped"; yield break; }' in pr
    # the animated setting is a term of the live-input segment, not a segment of its own (r7 M1): Stale and
    # Abandon see the same thing; non-finite offsets are their own values, never "0" (r7 L2)
    assert '+ "|" + (AnimatedOn() ? 1 : 0)' not in pr
    assert 'string gear = (AnimatedOn() ? "1" : "0") + ":"' in pr
    assert 'float.IsNaN(x) ? "nan" : float.IsPositiveInfinity(x) ? "inf" : float.IsNegativeInfinity(x) ? "-inf" :' in pr
    assert '? "0" :' not in pr
    ui = CLIENT.read_text(encoding="utf-8")
    assert "if (!onSettings) settingsVisited = false;" in ui
    # the Settings edge is tracked AHEAD of the two-second throttle (r7 L3), inside MaybeTick
    tick = ui[ui.index("internal static void MaybeTick("):]
    tick = tick[:tick.index("\n        }\n")]
    assert tick.index("if (!onSettings) settingsVisited = false;") < tick.index("if (Time.unscaledTime < tickAt) return;")


def test_a_partial_preset_row_is_derived_again_not_kept_for_the_process():
    """v1.41.0 beta round 3 finding 10. PresetSlotCount cached any bounded
    count for good, so a row first seen half-built (three of eight
    portraits) answered three for the rest of the process and kept
    PresetCountIsCredible false until a restart. A count below the shipped
    one is now provisional: derived again at most once a second, kept rather
    than traded for the fallback when a sweep finds no row, and only a count
    at or above the shipped one is final. A shape pin only: the round-3
    harness runs the method, and [PRESET-SLOT-SENTINEL] runs it in game.

    MUTATION: put round 2's `if (_presetSlots > 0) return _presetSlots;`
    back at the top, or drop the retry window. Must fail."""
    pr = PORTRAIT.read_text(encoding="utf-8")
    body = _span(pr, "internal static int PresetSlotCount()",
                 "internal static bool PresetCountIsCredible()")
    code = "\n".join(ln for ln in body.splitlines() if not ln.strip().startswith("//"))
    assert "if (_presetSlots >= PresetSlotsFallback) return _presetSlots;" in code, (
        "a count below the shipped one is final again")
    assert "if (_presetSlots > 0) return _presetSlots;" not in code, (
        "any cached count answers for the rest of the process again")
    assert "if (now < _presetSlotsRetryAt) return _presetSlots;" in code, (
        "a provisional count is no longer answered from the cache inside its window")
    assert code.count("_presetSlotsRetryAt = now + PresetSlotsRetrySeconds;") == 2, (
        "the retry window is not stamped both when a sweep runs and when a count is cached")
    assert "if (slots <= 0) return _presetSlots > 0 ? _presetSlots : PresetSlotsFallback;" in code, (
        "a sweep that finds no row trades a provisional count for the fallback")
    assert "private const float PresetSlotsRetrySeconds = 1f;" in pr
    assert ("internal static bool PresetCountIsCredible() "
            "{ return _presetSlots >= PresetSlotsFallback; }") in pr


# ── item 20: the wiki page's translations are an asset, not a comment ────────

CATALOGUES = ROOT / "plugin" / "I18nCatalogues.cs"


def _verbatim_literal(src, marker):
    """The @"..." literal that follows `marker`, with "" unescaped.

    Read with universal newlines, which is what the catalogue keys are: the
    working tree is CRLF, so a verbatim literal carries carriage returns at
    runtime and I18n normalizes them away before the dictionary lookup (see
    I18n.NormalizeLf and the comment above it).
    """
    i = src.index(marker)
    j = src.index('@"', i) + 2
    out, k = [], j
    while k < len(src):
        c = src[k]
        if c == '"':
            if k + 1 < len(src) and src[k + 1] == '"':
                out.append('"')
                k += 2
                continue
            break
        out.append(c)
        k += 1
    return "".join(out)


def _unescape_cs(s):
    out, i = [], 0
    while i < len(s):
        if s[i] == "\\":
            out.append({"n": "\n", "r": "\r", "t": "\t", '"': '"', "\\": "\\"}
                       .get(s[i + 1], s[i + 1]))
            i += 2
        else:
            out.append(s[i])
            i += 1
    return "".join(out)


# One catalogue entry: ["<escaped key>"] = "<escaped value>".
_ENTRY = r'\s*\["((?:[^"\\]|\\.)*)"\]\s*=\s*"((?:[^"\\]|\\.)*)"'


def _catalogue_rows(cat_src):
    """(line, key, value) for every catalogue entry, keys unescaped."""
    rows = []
    for n, line in enumerate(cat_src.split("\n"), 1):
        m = re.match(_ENTRY, line)
        if m:
            rows.append((n, _unescape_cs(m.group(1)), _unescape_cs(m.group(2))))
    return rows


def _assert_page_keeps_its_translations(info, cat):
    """The gate itself, over the two sources, so the control below can feed it
    a mutated COPY and require it to raise."""
    face = _verbatim_literal(info, "private static string CardsFace")
    rows = _catalogue_rows(cat)

    live = [n for n, key, _ in rows if key == face]
    assert len(live) == 4, (
        "the 'Reading a card' body is keyed in %d catalogues, not 4 -- an edit "
        "to the CardsFace literal has stranded its translations. Lines still "
        "matching: %s" % (len(live), live))
    # every one of them is actually translated, not a copy of the English
    for n, key, value in rows:
        if key == face:
            assert value != face, "line %d left the page as the English source" % n

    # the composed block is its own key, in four locales, and is NOT part of
    # the page's key -- which is the whole mechanism this test protects
    binder = _verbatim_literal(info, "private static string CardsBinderSort")
    assert binder not in face and face not in binder
    assert len([n for n, key, _ in rows if key == binder]) == 4, (
        "the binder-sort block is not drafted in all four locales")


def test_the_reading_a_card_page_keeps_its_translated_body():
    """The "Reading a card" body must still be the string four locales are
    keyed on.

    A translation key IS the English source string, so ONE editorial tweak
    inside this 1,786-character literal retires four long-form translations at
    once and hands the whole page back to English -- and there is proof it has
    happened here before: four keys for an older wording of this same page sit
    stranded in the catalogues beside the live ones, matching no current
    source. That is why the match is BY VALUE and not by line number.

    Item 20's own addition is the shape that does not do this: its block is a
    separate key composed into the article, so adding a bullet THERE leaves
    all four of these alone. Adding one inside CardsFace reds this test and
    names the locales it would have cost.
    """
    _assert_page_keeps_its_translations(
        INFO.read_text(encoding="utf-8"),
        CATALOGUES.read_text(encoding="utf-8"))


def test_a_bullet_inside_the_page_body_reds_it_and_the_same_bullet_elsewhere_does_not():
    """The control pair, both halves run against COPIES (#391).

    Without the first half the gate could be passing because its needle
    drifted rather than because the page is intact. Without the second it
    would not show that item 20's composed block is the shape that costs
    nothing -- which is the reason the block exists.
    """
    info = INFO.read_text(encoding="utf-8")
    cat = CATALOGUES.read_text(encoding="utf-8")
    bullet = "\r\n- A line added by a later editor."

    face_decl = "private static string CardsFace"
    face = _verbatim_literal(info, face_decl)
    inside_page = info.replace(face + '");', face + bullet + '");', 1)
    assert inside_page != info, "the mutation did not apply"
    with pytest.raises(AssertionError):
        _assert_page_keeps_its_translations(inside_page, cat)

    binder = _verbatim_literal(info, "private static string CardsBinderSort")
    inside_block = info.replace(binder + '");', binder + bullet + '");', 1)
    assert inside_block != info, "the control mutation did not apply"
    # the page's four keys are untouched, so the gate's page half still passes;
    # only the new block's own four drafts are now stale, which is what the
    # one-key churn of composing a block costs.
    face_after = _verbatim_literal(inside_block, face_decl)
    assert face_after == face, (
        "adding a bullet to the binder-sort block changed the PAGE's key")

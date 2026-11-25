"""BINDER-UI-1 (Sid's asks of 25 Nov 2026 on the Collection tab): what the
client's sources must say for the clean binder, its two searches, another
player's binder, the trade tray and the Trades sub tab. Each claim runs three
ways: against the tree (must pass), against an in-memory MUTATION (must red)
and against an in-memory CONTROL edit (must stay green), so a claim that
cannot fail is caught rather than trusted. What the pure rules decide is
executed by the client rules harness (suite "binderview").
"""
import io
import os
import re
from pathlib import Path

from _cs_structure import CsParseError, mask_code, strip_comments_only

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
PLUGIN = Path(REPO) / "plugin"

PC, CU, NU, RU = "PlayerCardsUI.cs", "CompetitiveUI.cs", "NativeUI.cs", "BinderViewRules.cs"
GUARD_TEST = "backend/tests/test_session_report_overlay_guard.py"
COMMENT = "            /* control edit */\n"

_CACHE = {}


def _tree():
    if not _CACHE:
        for name in (PC, CU, NU, RU, "ApiClient.cs", "PcTradeRules.cs", "Plugin.cs"):
            with io.open(str(PLUGIN / name), encoding="utf-8") as fh:
                _CACHE[name] = fh.read()
        with io.open(os.path.join(REPO, GUARD_TEST), encoding="utf-8") as fh:
            _CACHE[GUARD_TEST] = fh.read()
    return dict(_CACHE)


def _span(text, sig):
    masked = mask_code(text)
    starts = [m.start() for m in re.finditer(re.escape(sig), masked)]
    assert len(starts) == 1, "%d blocks match %r" % (len(starts), sig)
    ob = masked.find("{", starts[0] + len(sig))
    if ob == -1:
        raise CsParseError("no block opens after %r" % sig)
    depth = 0
    for i in range(ob, len(masked)):
        if masked[i] == "{":
            depth += 1
        elif masked[i] == "}":
            depth -= 1
            if depth == 0:
                return ob, i + 1
    raise CsParseError("unbalanced braces after %r" % sig)


def _body(text, sig):
    a, b = _span(text, sig)
    return strip_comments_only(text[a:b])


def _code(text):
    return strip_comments_only(text)


def _flat(text):
    return re.sub(r"\s+", "", text)


def _in(text, *needles):
    for n in needles:
        assert n in text, "missing: " + n


def _order(text, *needles):
    at = -1
    for n in needles:
        i = text.find(n, at + 1)
        assert i > at, "missing or out of order: " + n
        at = i


def _replace(src, fname, old, new):
    s = dict(src)
    t = s[fname]
    assert t.count(old) == 1, "edit anchor %r occurs %d times in %s" % (old, t.count(old), fname)
    s[fname] = t.replace(old, new, 1)
    return s


def _comment_in(fname, anchor):
    return lambda src: _replace(src, fname, anchor, COMMENT + anchor)


def _check(claim, mutation, control):
    """The three-way run. A parse failure never counts as the mutation's red."""
    src = _tree()
    claim(src)
    m = mutation(src)
    assert m != src, "the mutation changed nothing"
    try:
        claim(m)
    except CsParseError as e:
        raise AssertionError("the mutation broke parsing instead of the claim: %s" % e)
    except AssertionError:
        pass
    else:
        raise AssertionError("the mutation STAYED GREEN")
    c = control(src)
    assert c != src, "the control changed nothing"
    claim(c)


# -- B1: the clean default view -------------------------------------------------

OPTIONS_CLICK = "private static void OnOptionsClick()"
TILE_CLICK = "private static void OnTileClick(Tile t)"
FILL_TILE = "private static void FillTile(Tile t, ApiClient.PcPrint p, int dupes, string[] dupeIds)"
CREATE_TILE = "private static Tile CreateTile(Transform parent, string name, bool withActions, bool quickSurface = false)"
REFRESH_BINDER = "private static void RefreshBinder(ApiClient.PcMe me)"
APPLY_VIEW = "private static void ApplyBinderView()"
BUILD_INTO = "internal static void BuildInto(Transform parent)"
BADGE = "private static void PaintTileBadge(Tile t, ApiClient.PcPrint p)"


def test_b1_the_options_start_hidden_every_run_and_are_stored_nowhere():
    def claim(src):
        code = _code(src[PC])
        decl = re.findall(r"private static bool binderOptions\s*(=[^;]*)?;", code)
        assert decl == [""], "binderOptions is not declared once without a start value: %r" % decl
        writes = re.findall(r"\bbinderOptions\s*=(?!=)", code)
        assert len(writes) == 1, "binderOptions is written %d times (only the button writes it)" % len(writes)
        assert "binderOptions = !binderOptions;" in _body(src[PC], OPTIONS_CLICK)
        for store in ("PlayerPrefs", "Config.Bind", "Plugin.Cfg", "SaveSetting"):
            for line in code.splitlines():
                assert not ("binderOptions" in line and store in line), "the choice is stored: " + line.strip()
    _check(claim,
           lambda s: _replace(s, PC, "        private static bool binderOptions;", "        private static bool binderOptions = true;"),
           _comment_in(PC, "            binderOptions = !binderOptions;"))


def test_b1_hiding_the_options_ends_select_and_drops_every_arm():
    def claim(src):
        body = _body(src[PC], OPTIONS_CLICK)
        _order(body, "binderOptions = !binderOptions;", "if (!BinderViewRules.KeepsHiddenState(binderOptions))",
               "selecting = false; selectedIds.Clear(); armedShard = null;",
               "armedPrintId = null; armedDupes = false; armedOpKey = null;", "NativeUI.MarkDirty();")
    _check(claim,
           lambda s: _replace(s, PC, "armedPrintId = null; armedDupes = false; armedOpKey = null;\n            }",
                              "armedDupes = false; armedOpKey = null;\n            }"),
           _comment_in(PC, "            Plugin.Log.LogInfo(\"[PC] binder options \""))


def test_b1_a_click_in_the_clean_view_opens_the_card():
    def claim(src):
        body = _body(src[PC], TILE_CLICK)
        _in(body, "BinderViewRules.ClickPicks(selecting, binderOptions, ViewingTheirs)) { ToggleSelected(t.print); return; }")
        assert body.count("ToggleSelected(") == 1
        _order(body, "BinderViewRules.ClickPicks(", "ShowCard(t);")
    _check(claim,
           lambda s: _replace(s, PC, "BinderViewRules.ClickPicks(selecting, binderOptions, ViewingTheirs)) { ToggleSelected",
                              "BinderViewRules.ClickPicks(selecting, true, ViewingTheirs)) { ToggleSelected"),
           _comment_in(PC, "            if (t.click != null) { t.click(t); return; }"))


def test_b1_each_card_hides_its_buttons_badge_and_frame_colour_by_the_rule():
    def claim(src):
        fill = _body(src[PC], FILL_TILE)
        _in(fill, "BinderViewRules.TileButtons(binderOptions, ViewingTheirs, t.quickSurface, out vDiscard, out vDupes, out vTrade);",
            "if (!vDiscard && t.btnDiscard.activeSelf) t.btnDiscard.SetActive(false);",
            "if (!vDupes && t.btnDupes.activeSelf) t.btnDupes.SetActive(false);",
            "BinderViewRules.FrameAlpha(binderOptions, fc.a)")
        # the frame's colour is set by the rule AFTER the paint that sets it
        _order(fill, "UIFactory.SetImageColor(t.root, FrameColor(p.rarity, p.foil));",
               "if (picked) { UIFactory.SetImageColor(t.root, C_SELECT);", "BinderViewRules.FrameAlpha(")
        badge = _body(src[PC], BADGE)
        _in(badge, "BinderViewRules.Shows(BinderViewRules.Part.Badge, binderOptions, ViewingTheirs)")
    _check(claim,
           lambda s: _replace(s, PC, "if (!vDupes && t.btnDupes.activeSelf) t.btnDupes.SetActive(false);", ""),
           _comment_in(PC, "                bool vDiscard, vDupes, vTrade;"))


def test_b1_a_card_keeps_its_place_and_size_in_both_views():
    """The tile's box, the frame's padding, the inner padding and the button
    row's height come from BinderViewRules (whose Box the harness proves equal
    for both views), and the clean view never deactivates the frame, the inner
    card or the button row: it only hides buttons and takes colour away."""
    def claim(src):
        code = _code(src[PC])
        _in(code, "private const float TILE_W = BinderViewRules.TileW, TILE_H = BinderViewRules.TileH;")
        create = _body(src[PC], CREATE_TILE)
        _in(create, "UIFactory.AddVLG(t.root, spacing: 0, padL: fp, padR: fp, padT: fp, padB: fp);",
            "UIFactory.AddLE(t.root, prefW: TILE_W, minW: TILE_W, prefH: TILE_H, minH: TILE_H, flexW: 0, flexH: 0);",
            "UIFactory.AddVLG(inner, spacing: 1, padL: ipx, padR: ipx, padT: ipy, padB: ipy);",
            "UIFactory.AddLE(t.actions, prefH: BinderViewRules.RowH, minH: BinderViewRules.RowH, flexH: 0);")
        for sig in (FILL_TILE, APPLY_VIEW):
            body = _body(src[PC], sig)
            assert "t.actions.SetActive(" not in body, "%s hides the button row (the card would move)" % sig
        view = _body(src[PC], APPLY_VIEW)
        assert "txtBinderHint" in view and "txtBinderHint.SetActive" not in view, "the hint line must keep its line"
    _check(claim,
           lambda s: _replace(s, PC, "UIFactory.AddLE(t.actions, prefH: BinderViewRules.RowH, minH: BinderViewRules.RowH, flexH: 0);",
                              "UIFactory.AddLE(t.actions, prefH: binderOptions ? 22 : 0, minH: 0, flexH: 0);"),
           _comment_in(PC, "            UIFactory.AddLE(t.root, prefW: TILE_W, minW: TILE_W"))


def test_b1_the_page_parts_follow_the_rule_after_the_paint_that_sets_them():
    def claim(src):
        rb = _body(src[PC], REFRESH_BINDER)
        _order(rb, "RefreshSelectRow(col);", "ApplyBinderView();")
        view = _body(src[PC], APPLY_VIEW)
        for part in ("Sort", "Select", "ShardSelected", "Hints"):
            _in(view, "BinderViewRules.Part.%s, binderOptions, theirs" % part)
        _in(view, 'binderOptions ? "Hide Options" : "Show Options"')
    _check(claim,
           lambda s: _replace(s, PC, "            RefreshSelectRow(col);\n            ApplyBinderView();", "            ApplyBinderView();\n            RefreshSelectRow(col);"),
           _comment_in(PC, "            UIFactory.SetTextRaw(txtBinderHdr, hdr);\n            RefreshSelectRow(col);"))


# -- B2: the card search ---------------------------------------------------------

DRAW_SEARCH = "private static void DrawBinderSearch()"


def test_b2_the_search_narrows_by_face_before_the_sort_and_the_pages():
    def claim(src):
        rb = _body(src[PC], REFRESH_BINDER)
        _order(rb, "binderPage = BinderViewRules.PageAfterQuery(binderQueryApplied, binderSearch, binderPage);",
               "var keep = BinderViewRules.Narrow(narrowKeys, narrowNames, binderSearch);",
               "sorted.Sort(CompareForBinder);", "int total = sorted.Count;",
               "int pages = BinderViewRules.Pages(total, perPage);", "int start = binderPage * perPage;")
        # the face lists hold the face key and the shown name, nothing else
        _in(rb, 'narrowKeys.Add(p != null ? FaceKey(p) : ""); narrowNames.Add(p != null ? SafeName(p) : "");')
        # the copy counts read the whole collection, not the narrowed list
        _order(rb, "sorted.Sort(CompareForBinder);", "foreach (var p in col.prints)", "faceCounts[k] = n + 1;")
        _in(rb, 'hdr = I18n.Tr("No card matches the search");')
    _check(claim,
           lambda s: _replace(s, PC, "var keep = BinderViewRules.Narrow(narrowKeys, narrowNames, binderSearch);",
                              "var keep = BinderViewRules.Narrow(narrowKeys, narrowNames, \"\");"),
           _comment_in(PC, "                sorted.Sort(CompareForBinder);\n                foreach (var p in col.prints)"))


def test_b2_the_field_is_the_mods_imgui_field_and_owns_the_keys_while_focused():
    def claim(src):
        cu = src[CU]
        body = _body(cu, DRAW_SEARCH)
        _order(body, "binderSearchFocused = false;",
               "PlayerCardsUI.BinderFieldsShown, SessionReportView.Active) || PageImguiHidden) return;",
               "GUI.TextField(fieldRect, cur, BinderViewRules.QueryMax, compareSearchStyle);",
               "binderSearchFocused = GUI.GetNameOfFocusedControl() == BINDER_SEARCH_CTRL;",
               "PlayerCardsUI.BinderSearch = next;")
        # the chat box, the dance wheel and the quick chat each stand down for it
        assert _code(cu).count("|| binderSearchFocused") == 3, _code(cu).count("|| binderSearchFocused")
        _in(_body(cu, "public static void DrawUI()"), "DrawBinderSearch();")
        guard = src[GUARD_TEST]
        _in(guard, '"DrawBinderSearch": "binderSearchFocused"', '"DrawBinderSearch",')
    _check(claim,
           lambda s: _replace(s, CU, "                || pickerSearchFocused || cardStatsSearchFocused\n                || binderSearchFocused || binderPlayerSearchFocused\n",
                              "                || pickerSearchFocused || cardStatsSearchFocused\n                || binderPlayerSearchFocused\n"),
           _comment_in(CU, "            binderSearchFocused = false;\n            try"))


def test_b2_the_search_text_is_kept_whole_up_to_its_cap_and_repaints():
    def claim(src):
        body = _body(src[PC], "internal static string BinderSearch")
        _in(body, "if (v.Length > BinderViewRules.QueryMax) v = v.Substring(0, BinderViewRules.QueryMax);",
            "binderSearch = v;", "NativeUI.MarkDirty();")
    _check(claim,
           lambda s: _replace(s, PC, "                binderSearch = v;\n                NativeUI.MarkDirty();", "                binderSearch = v;"),
           _comment_in(PC, "                string v = value ?? \"\";"))


# -- B3: the player search and another player's binder ---------------------------

TYPED = "internal static void PlayerSearchTyped(string text)"
OPEN_THEIRS = "internal static void OpenTheirBinder(string steamId, string name)"
FETCH_VIEWED = "private static void FetchViewed(string id, int seq)"
DRAW_PLAYERS = "private static void DrawBinderPlayerSearch()"
MODAL = "internal static bool ModalOwnsInputBesidesAvatarPicker =>"


def test_b3_the_player_search_asks_once_per_rest_and_shows_only_the_latest_answer():
    def claim(src):
        body = _body(src[PC], TYPED)
        _order(body, "playerClock.Type(text, Time.unscaledTime);",
               "if (!playerClock.Due(Time.unscaledTime, out q, out ask)) return;",
               "ApiClient.SearchPlayers(q, (ok, list) =>",
               "if (!playerClock.Accept(ask)) {", "playerMatches.Clear();")
        assert _code(src[PC]).count("ApiClient.SearchPlayers(") == 1, "the binder asks the search from one place only"
        draw = _body(src[CU], DRAW_PLAYERS)
        _order(draw, "binderPlayerSearchFocused = false;", "|| PageImguiHidden) return;",
               "GUI.TextField(fieldRect, cur, BinderViewRules.QueryMax, compareSearchStyle);",
               "PlayerCardsUI.PlayerSearchTyped(next);", "PlayerCardsUI.OpenTheirBinder(m.steam_id, m.display_name);")
        assert "ApiClient." not in draw, "the field asks nothing itself: the clock asks"
    _check(claim,
           lambda s: _replace(s, PC, "if (!playerClock.Accept(ask)) {", "if (!playerClock.Accept(ask) && false) {"),
           _comment_in(PC, "            playerClock.Type(text, Time.unscaledTime);"))


def test_b3_the_match_list_owns_the_clicks_only_while_it_is_drawn():
    def claim(src):
        _in(_flat(_body(src[CU], DRAW_PLAYERS)), "PlayerCardsUI.PlayerListDrawn();")
        code = _flat(_code(src[PC]))
        _in(code, "internalstaticboolPlayerListOwnsInput{get{returnplayerListOpen&&Time.frameCount-playerListFrame<=1;}}")
        modal = _code(src[CU])
        a = modal.index(MODAL)
        assert "|| PlayerCardsUI.PlayerListOwnsInput" in modal[a:modal.index(";", a)], "the list is not a term of the modal gate"
        assert _code(src[CU]).count("binderPlayerSearchFocused") >= 6
    _check(claim,
           lambda s: _replace(s, PC, "playerListOpen && Time.frameCount - playerListFrame <= 1", "playerListOpen"),
           _comment_in(CU, "            || PlayerCardsUI.PlayerListOwnsInput"))


def test_b3_their_binder_is_read_by_the_trade_read_and_painted_by_the_same_code():
    def claim(src):
        fetch = _body(src[PC], FETCH_VIEWED)
        _order(fetch, "ApiClient.FetchPcCollectionOf(id, subject, (ok, resp) =>",
               "if (ep != uiEpoch || seq != viewSeq) return;", "ApiClient.ParsePcCollection(resp);",
               "viewTheirsError = BinderViewRules.ViewedError(resp, ApiClient.PcTradeErrorCode(resp));")
        rb = _body(src[PC], REFRESH_BINDER)
        _in(rb, "var col = theirs ? viewTheirs : ApiClient.CachedPcCollection;",
            'if (viewTheirsError == "private") hdr =', 'else if (viewTheirsError == "not_found") hdr = I18n.Tr("That player was not found");',
            "if (selectedIds.Count > 0 && !theirs)", "btnOwnBinder.SetActive(theirs);")
        opened = _body(src[PC], OPEN_THEIRS)
        _order(opened, "if (steamId == id) { BackToOwnBinder(); return; }", "viewSubject = steamId;",
               "selecting = false; selectedIds.Clear(); armedShard = null;",
               "armedPrintId = null; armedDupes = false; armedOpKey = null;", "FetchViewed(id, viewSeq);")
    _check(claim,
           lambda s: _replace(s, PC, "var col = theirs ? viewTheirs : ApiClient.CachedPcCollection;", "var col = ApiClient.CachedPcCollection;"),
           _comment_in(PC, "            bool theirs = ViewingTheirs;\n            var col = theirs"))


def test_b3_their_binder_offers_no_discard_dupes_or_select():
    """Every reader of the view's buttons passes ViewingTheirs to the rule
    (BinderViewRules.TileButtons / Shows / ClickPicks), whose cases for
    another player's binder the harness runs."""
    def claim(src):
        code = _code(src[PC])
        for call in ("BinderViewRules.TileButtons(", "BinderViewRules.ClickPicks(", "BinderViewRules.Shows("):
            for m in re.finditer(re.escape(call), code):
                args = code[m.end():code.index(")", m.end())]
                assert "ViewingTheirs" in args or "theirs" in args, "%s without whose binder: %s" % (call, args)
        view = _body(src[PC], APPLY_VIEW)
        _in(view, "bool theirs = ViewingTheirs;")
    _check(claim,
           lambda s: _replace(s, PC, "BinderViewRules.TileButtons(binderOptions, ViewingTheirs, t.quickSurface,",
                              "BinderViewRules.TileButtons(binderOptions, false, t.quickSurface,"),
           _comment_in(PC, "            bool theirs = ViewingTheirs;\n            if (btnSort != null)"))


# -- B4: Trade in both binders, and the tray ------------------------------------

TRADE_CLICK = "private static void OnTradeClick(Tile t)"
BUILD_TRAY = "private static void BuildTray(Transform parent)"
REFRESH_TRAY = "private static void RefreshTray()"
SEND = "private static void SendProposal()"


def test_b4_trade_fills_the_compose_state_through_its_own_rules():
    def claim(src):
        body = _body(src[PC], TRADE_CLICK)
        _order(body, 'if (tradeActInFlight) { FrozenInput("trade"); return; }',
               "var step = BinderViewRules.Tray(theirs ? viewSubject : null, composing ? composeTo : null, composing ? composeGet.Count : 0, inTray, id);",
               "case BinderViewRules.TrayStep.Remove:", "ToggleComposeCard(t, !theirs);",
               'case BinderViewRules.TrayStep.RefusedSelf:', 'Say(ReasonText("self_trade"), C_WARN);',
               "case BinderViewRules.TrayStep.RefusedOtherPlayer:", "return;",
               "if (!PcTradeRules.ProposeAllowed(tradeDiscovery)) { Say(TradeState(), C_WARN); return; }",
               'if (OwnTradingClosed()) { Say(ReasonText("trading_closed"), C_WARN); return; }',
               "if (p.discarded || (!theirs && !OfferAllowed(p))) return;",
               "if (!composing) BeginTray(id);",
               "composeTo = viewSubject;", "composeTheirs = viewTheirs;", "ToggleComposeCard(t, !theirs);")
        # the other player's card is refused before anything is added
        refused = body[body.index("case BinderViewRules.TrayStep.RefusedOtherPlayer:"):]
        assert refused.index("return;") < refused.index("ToggleComposeCard(")
        # the side cap is the compose's (one function adds to a side)
        assert _code(src[PC]).count("side.Add(p.print_id);") == 1
    _check(claim,
           lambda s: _replace(s, PC, "if (p.discarded || (!theirs && !OfferAllowed(p))) return;", "if (p.discarded) return;"),
           _comment_in(PC, "                case BinderViewRules.TrayStep.RefusedSelf:"))


def test_b4_the_tray_sends_what_the_compose_sent():
    """Send in the tray is SendProposal itself, and SendProposal is the one
    caller of ProposeNow's first attempt, which is the one caller of
    ApiClient.PcTradePropose: the same route, body and signed digest."""
    def claim(src):
        tray = _body(src[PC], BUILD_TRAY)
        _in(tray, '"Send proposal", 14f, C_WHITE, C_BUY, SendProposal, sizeDelta')
        send = _body(src[PC], SEND)
        _order(send, "if (tradeActInFlight || composeGive.Count == 0 || composeGet.Count == 0) return;",
               "give.Sort(StringComparer.Ordinal);", "get.Sort(StringComparer.Ordinal);",
               "PcTradeRules.TermsKey(composeTo, give, get);", "ProposeNow(id, composeTo, give, get, composeNonce, composeSeq, false);")
        code = _code(src[PC])
        assert code.count("ApiClient.PcTradePropose(") == 1
        assert code.count(", SendProposal, sizeDelta") == 1, "one Send button"
        assert 'case "send": SendProposal(); break;' in code
    _check(claim,
           lambda s: _replace(s, PC, "ProposeNow(id, composeTo, give, get, composeNonce, composeSeq, false);",
                              "ProposeNow(id, composeTo, get, give, composeNonce, composeSeq, false);"),
           _comment_in(PC, "            var give = new List<string>(composeGive); give.Sort(StringComparer.Ordinal);"))


def test_b4_the_tray_shows_both_sides_the_name_the_warning_and_the_expiry():
    def claim(src):
        tray = _body(src[PC], REFRESH_TRAY)
        _order(tray, "if (composing) PruneCompose();",
               "trayView = BinderViewRules.TrayViewOf(composing, composeGive.Count, composeGet.Count, composeTo, viewSubject);",
               "FillChosen(trayGiveTiles, trayGiveMore, composeGive,", "FillChosen(trayGetTiles, trayGetMore, composeGet,",
               'I18n.Tr("Pick the other player with the player search")', "OnlyCopyGiven(own)",
               "PcTradeRules.TimeLeftText(full.bounds.ttl_hours * 3600.0)",
               "BinderViewRules.TrayMaySend(composeGive.Count, composeGet.Count, composeTo)")
        built = _body(src[PC], BUILD_TRAY)
        # small cards whose click opens the card (no click of their own)
        assert built.count("SIDE_TILES, null, false);") == 2
        rb = _body(src[PC], REFRESH_BINDER)
        _order(rb, "RefreshTray();", "FillTile(binderTiles[i], p, d, others);")
    _check(claim,
           lambda s: _replace(s, PC, '"PcBTrGt", I18n.Tr("You get"), out trayGetMore, SIDE_TILES, null, false);',
                              '"PcBTrGt", I18n.Tr("You get"), out trayGetMore, SIDE_TILES, t => OnTradeClick(t), false);'),
           _comment_in(PC, "            if (composing) PruneCompose();"))


# -- B5: the Trades sub tab ------------------------------------------------------

TRADES_VIEW = "private static void BuildTradesView(Transform parent)"
REFRESH_TRADES = "private static void RefreshTrades(string id)"
MINI = "private static Tile CreateMiniTile(Transform parent, string name, Action<Tile> click, bool withBadge)"


def test_b5_every_small_card_on_the_trades_sub_tab_opens_the_card():
    """The trade rows' small cards carry no click of their own, so a click
    reaches OnTileClick's ShowCard; nothing on the sub tab sets a picking
    click any more (the compose screen, whose cards picked, is gone)."""
    def claim(src):
        code = _code(src[PC])
        for m in re.finditer(r"SideStrip\(([^;]*)\);", code):
            args = m.group(1)
            if code[max(0, m.start() - 7):m.start()] == "Tile[] ":
                continue   # the declaration itself
            assert ", null, false" in args, "a small card strip with a click of its own: " + args
        assert "t => ToggleComposeCard" not in code
        mini = _body(src[PC], MINI)
        _in(mini, "ch.onClick = () => OnTileClick(tile);")
        click = _body(src[PC], TILE_CLICK)
        _order(click, "if (t.click != null) { t.click(t); return; }", "ShowCard(t);")
        for gone in ("BuildCompose", "RefreshCompose", "PickerSection", "StartCompose(", "StartTradeSearch(", '"New trade"', "btnNewTrade"):
            assert gone not in code, gone + " is still in the client"
        assert "CompetitiveUI.OpenPlayerSearch(" not in code, "the old player search modal still opens a trade"
    _check(claim,
           lambda s: _replace(s, PC, '"PcBTrGv", I18n.Tr("You give"), out trayGiveMore, SIDE_TILES, null, false);',
                              '"PcBTrGv", I18n.Tr("You give"), out trayGiveMore, SIDE_TILES, t => ToggleComposeCard(t, true), false);'),
           _comment_in(PC, '            if (withBadge) AddBadge(t, name + "_bd", MINI_W - 6f, 12f, 4f);'))


def test_b5_the_sub_tab_keeps_its_lists_and_says_where_a_trade_starts():
    def claim(src):
        built = _body(src[PC], TRADES_VIEW)
        _in(built, '"To start a trade, click Trade on a card in the Binder"')
        rt = _body(src[PC], REFRESH_TRADES)
        _in(rt, "bool showLists = reads;", "if (reads) RefreshTradeLists(full, out inc, out snt);")
        assert "composing" not in rt.split("string sig")[0].replace("if (composing && !propose) EndCompose();", "")
        code = _code(src[PC])
        _in(code, "() => { hide(); OfferFromCard(pid); NativeUI.MarkDirty(); }",
            'case "pick": if (a.Length > 1) OpenTradeWith(a[1], null, null); break;', "OpenTradeWith(a[1], null, pid);")
    _check(claim,
           lambda s: _replace(s, PC, "bool showLists = reads;", "bool showLists = reads && !composing;"),
           _comment_in(PC, "            bool showLists = reads;"))


FILL_ROW = "private static void FillTradeRow(TradeRow r, ApiClient.PcTrade t, bool incoming, ApiClient.PcTradeFull full)"


def test_b5_a_small_cards_press_is_judged_on_its_own_tile():
    """RowDigest judges a press on the OUTERMOST bound object above the
    handler. The trade's identity is bound on the row's buttons, never on the
    row, so the outermost bound object above a small card is the small card
    (FillMiniTile binds it by its print)."""
    def claim(src):
        row = _body(src[PC], FILL_ROW)
        _in(row, "if (r.btnA != null) PoolBinding.Bind(r.btnA, tid);", "if (r.btnB != null) PoolBinding.Bind(r.btnB, tid);")
        code = _code(src[PC])
        assert "PoolBinding.Bind(r.root" not in code, "the trade row is bound as a whole again"
        _in(_body(src[PC], "private static void FillMiniTile("), "PoolBinding.Bind(t.root, p != null ? p.print_id : null);")
    _check(claim,
           lambda s: _replace(s, PC, "            if (r.btnA != null) PoolBinding.Bind(r.btnA, tid);",
                              "            PoolBinding.Bind(r.root, tid);\n            if (r.btnA != null) PoolBinding.Bind(r.btnA, tid);"),
           _comment_in(PC, "            r.trade = t;\n            if (r.btnA != null)"))


def test_add1_the_match_list_shows_no_row_whose_id_is_not_a_steam_id():
    def claim(src):
        body = _body(src[PC], TYPED)
        _order(body, "if (!playerClock.Accept(ask))", "playerMatches.Clear();",
               "if (ok && list != null) foreach (var m in list) if (m != null && BinderViewRules.IsSteamId(m.steam_id)) playerMatches.Add(m);")
        assert _code(src[PC]).count("playerMatches.Add") == 1 and "playerMatches.AddRange" not in _code(src[PC])
    _check(claim,
           lambda s: _replace(s, PC, "if (m != null && BinderViewRules.IsSteamId(m.steam_id)) playerMatches.Add(m);", "if (m != null) playerMatches.Add(m);"),
           _comment_in(PC, "                    playerMatches.Clear();"))


FILL_SIDE = "private static void FillSide(Tile[] tiles, object more, List<ApiClient.PcPrint> prints)"
FILL_CHOSEN = "private static void FillChosen(Tile[] tiles, object more, List<string> ids, List<ApiClient.PcPrint> pool)"


def test_b4_b5_every_card_of_a_side_is_reached_by_the_sides_pager():
    """Sid, 2026-11-25 10:41Z: up to 15 cards a side. A side draws SIDE_TILES
    small cards at a time from the pager's page (BinderViewRules.SideOffset,
    executed by the harness), on a trade row and in the tray alike, and the
    pager's press moves to the next page; no "+n" leaves cards out of reach."""
    def claim(src):
        side = _body(src[PC], FILL_SIDE)
        _order(side, "int o = SidePage(more, tiles.Length, n);", "FillMiniTile(tiles[i], o + i < n ? prints[o + i] : null, false);")
        chosen = _body(src[PC], FILL_CHOSEN)
        _order(chosen, "int o = SidePage(more, tiles.Length, ids.Count);", "string want = ids[o + i];")
        page = _body(src[PC], "private static int SidePage(object more, int perPage, int n)")
        _order(page, "pg.offset = BinderViewRules.SideOffset(n, perPage, pg.offset);", "BinderViewRules.SideLabel(n, perPage, pg.offset);")
        strip = _body(src[PC], "private static Tile[] SideStrip(")
        _in(strip, "() => { pg.offset = BinderViewRules.SideNext(pg.count, count, pg.offset); NativeUI.MarkDirty(); }", "sidePagers[more] = pg;")
        assert '"+" + (' not in _code(src[PC]), "a side counts the cards it leaves out again"
    _check(claim,
           lambda s: _replace(s, PC, "FillMiniTile(tiles[i], o + i < n ? prints[o + i] : null, false);", "FillMiniTile(tiles[i], i < n ? prints[i] : null, false);"),
           _comment_in(PC, "            int o = SidePage(more, tiles.Length, n);"))
    _check(claim,
           lambda s: _replace(s, PC, "string want = ids[o + i];", "string want = ids[i];"),
           _comment_in(PC, "            int o = SidePage(more, tiles.Length, ids.Count);"))


def test_add2_e3_no_card_stands_under_the_tray():
    """ADD2 E3: while the tray stands a binder page draws one row
    (BinderViewRules.PageRows, executed by the harness); the tray is decided
    before the page size, and the cards and rows follow that size."""
    def claim(src):
        rb = _body(src[PC], REFRESH_BINDER)
        _order(rb, "int total = sorted.Count;", "RefreshTray();",
               "int perPage = TILES_PER_ROW * BinderViewRules.PageRows(BINDER_ROWS, trayView);",
               "int pages = BinderViewRules.Pages(total, perPage);", "int start = binderPage * perPage;",
               "var p = i < perPage && idx < total ? sorted[idx] : null;",
               "binderRows[r].SetActive(r * TILES_PER_ROW < perPage && start + r * TILES_PER_ROW < total);")
        assert rb.count("RefreshTray();") == 1
    _check(claim,
           lambda s: _replace(s, PC, "BinderViewRules.PageRows(BINDER_ROWS, trayView);", "BINDER_ROWS;"),
           _comment_in(PC, "            int perPage = TILES_PER_ROW"))


def test_add2_e4_the_tray_never_stands_whole_under_a_third_players_binder():
    """ADD2 E4: the tray's place is BinderViewRules.TrayViewOf(.., composeTo,
    viewSubject): whole under one's own binder or its player's, folded to the
    asking line under a third player's (sides and Send hidden, Open it shown)."""
    def claim(src):
        rt = _body(src[PC], REFRESH_TRAY)
        _order(rt, "trayView = BinderViewRules.TrayViewOf(composing, composeGive.Count, composeGet.Count, composeTo, viewSubject);",
               "bool shows = trayView != BinderViewRules.TrayView.Hidden;",
               "bool whole = trayView == BinderViewRules.TrayView.Full;",
               "foreach (var go in new[] { traySides, btnTraySend }) if (go != null && go.activeSelf != whole) go.SetActive(whole);",
               'UIFactory.SetTextRaw(txtTrayTo, I18n.TrF("Your proposal to {0} is waiting", TrayName()));',
               "FillChosen(trayGiveTiles")
    _check(claim,
           lambda s: _replace(s, PC, "composeGet.Count, composeTo, viewSubject);", "composeGet.Count, composeTo, null);"),
           _comment_in(PC, "            bool whole = trayView"))


def test_add2_e5_the_stand_in_open_proposals_carry_the_open_state_word():
    """ADD2 E5: Incoming and Sent are PcTradeRules.BucketOf(role, state),
    open = "proposed" (the server's word); the stand-in's two open rows carry
    it, so they paint as open proposals with their small cards."""
    def claim(src):
        dev = _body(src[PC], "private static void DevTradesStandIn()")
        assert dev.count('state = "proposed"') == 2, "the stand-in's open rows lost the open state word"
        rules = (PLUGIN / "PcTradeRules.cs").read_text(encoding="utf-8")
        assert 'if (state == "proposed")' in rules
    _check(claim,
           lambda s: _replace(s, PC, 'role = "sent", state = "proposed"', 'role = "sent", state = "open"'),
           _comment_in(PC, "            s.offers.Add(inc); s.offers.Add(snt);"))

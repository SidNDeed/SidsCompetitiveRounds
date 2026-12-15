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
        for name in (PC, CU, NU, RU, "ApiClient.cs", "PcTradeRules.cs", "Plugin.cs", "I18nCatalogues.cs", "OverlayRules.cs"):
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
               "var refreshed = BinderSortRules.Refresh(binderSort, pendingBinderSort, CurrentStandings(), keyed);",
               "sorted.AddRange(refreshed.Order);", "int total = sorted.Count;",
               "int pages = BinderViewRules.Pages(total, perPage);", "int start = binderPage * perPage;")
        # the face lists hold the face key and the whole name the face draws, nothing else
        _in(rb, 'narrowKeys.Add(p != null ? FaceKey(p) : ""); narrowNames.Add(p != null ? SearchName(p) : "");')
        # CLIENT-FOLD-6 FIX 1 L1: the search name is not cut (the tile's SafeName cuts at 24)
        sn = _body(src[PC], "private static string SearchName(ApiClient.PcPrint p)")
        _in(sn, "return n.Length == 0 ? SafeName(p) : n;")
        assert "Substring" not in sn and sn.count("SafeName(") == 1
        # a card that the search hides gets no key, so no order can bring it back
        _in(_flat(rb), "if(keep[i]&&col.prints[i]!=null)keyed.Add(")
        # the copy counts read the whole collection, not the narrowed list
        _order(rb, "sorted.AddRange(refreshed.Order);", "foreach (var p in col.prints)", "faceCounts[k] = n + 1;")
        _in(rb, 'hdr = I18n.Tr("No card matches the search");')
    _check(claim,
           lambda s: _replace(s, PC, "var keep = BinderViewRules.Narrow(narrowKeys, narrowNames, binderSearch);",
                              "var keep = BinderViewRules.Narrow(narrowKeys, narrowNames, \"\");"),
           _comment_in(PC, "                sorted.AddRange(refreshed.Order);\n                foreach (var p in col.prints)"))
    # the merge with the keyed sort: every card gets a key, whatever the search kept
    _check(claim,
           lambda s: _replace(s, PC, "                    if (keep[i] && col.prints[i] != null)\n", "                    if (col.prints[i] != null)\n"),
           _comment_in(PC, "                sorted.AddRange(refreshed.Order);\n                foreach (var p in col.prints)"))
    # L1: the search reads the tile's cut name again
    _check(claim,
           lambda s: _replace(s, PC, 'narrowNames.Add(p != null ? SearchName(p) : "");', 'narrowNames.Add(p != null ? SafeName(p) : "");'),
           _comment_in(PC, "                sorted.AddRange(refreshed.Order);\n                foreach (var p in col.prints)"))
    # L1: the search name is cut at 24 as the tile's is
    _check(claim,
           lambda s: _replace(s, PC, "            return n.Length == 0 ? SafeName(p) : n;",
                              "            return n.Length == 0 ? SafeName(p) : (n.Length > 24 ? n.Substring(0, 24) : n);"),
           _comment_in(PC, "                sorted.AddRange(refreshed.Order);\n                foreach (var p in col.prints)"))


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
MODAL = "internal static bool OtherModalOwnsInput =>"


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
    """Send in the tray opens the confirm view (turn 2, OnTraySendClick), whose
    yes is SendProposal; SendProposal is the one caller of ProposeNow's first
    attempt, which is the one caller of ApiClient.PcTradePropose: the same
    route, body and signed digest."""
    def claim(src):
        tray = _body(src[PC], BUILD_TRAY)
        # FIX 1B R4: the label is lifted against its own button laid on the binder model
        _in(tray, '"Send proposal", 14f, NativeUI.OnSurface(C_WHITE, ReadableSurfaces.On(BinderModel, C_BUY.r, C_BUY.g, C_BUY.b, C_BUY.a)), C_BUY, OnTraySendClick, sizeDelta')
        send = _body(src[PC], SEND)
        _order(send, "if (tradeActInFlight || composeGive.Count == 0 || composeGet.Count == 0) return;",
               "give.Sort(StringComparer.Ordinal);", "get.Sort(StringComparer.Ordinal);",
               "PcTradeRules.TermsKey(composeTo, give, get);", "ProposeNow(id, composeTo, give, get, composeNonce, composeSeq, false);")
        code = _code(src[PC])
        assert code.count("ApiClient.PcTradePropose(") == 1
        assert code.count(", OnTraySendClick, sizeDelta") == 1, "one Send button"
        assert 'case "send": OnTraySendClick(); break;' in code
    _check(claim,
           lambda s: _replace(s, PC, "ProposeNow(id, composeTo, give, get, composeNonce, composeSeq, false);",
                              "ProposeNow(id, composeTo, get, give, composeNonce, composeSeq, false);"),
           _comment_in(PC, "            string key = PcTradeRules.TermsKey(composeTo, give, get);"))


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
        assert built.count("SIDE_TILES, null, false, BinderViewRules.CardFrom.Tray);") == 2
        rb = _body(src[PC], REFRESH_BINDER)
        _order(rb, "RefreshTray();", "FillTile(binderTiles[i], p, d, others);")
    _check(claim,
           lambda s: _replace(s, PC, '"PcBTrGt", I18n.Tr("You get"), out trayGetMore, SIDE_TILES, null, false, BinderViewRules.CardFrom.Tray);',
                              '"PcBTrGt", I18n.Tr("You get"), out trayGetMore, SIDE_TILES, t => OnTradeClick(t), false, BinderViewRules.CardFrom.Tray);'),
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
           lambda s: _replace(s, PC, '"PcBTrGv", I18n.Tr("You give"), out trayGiveMore, SIDE_TILES, null, false, BinderViewRules.CardFrom.Tray);',
                              '"PcBTrGv", I18n.Tr("You give"), out trayGiveMore, SIDE_TILES, t => ToggleComposeCard(t, true), false, BinderViewRules.CardFrom.Tray);'),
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


FILL_SIDE = "private static void FillSide(Tile[] tiles, object more, List<ApiClient.PcPrint> prints, object owner)"
FILL_CHOSEN = "private static void FillChosen(Tile[] tiles, object more, List<string> ids, List<ApiClient.PcPrint> pool, object owner)"


def test_b4_b5_every_card_of_a_side_is_reached_by_the_sides_pager():
    """Sid, 2026-11-25 10:41Z: up to 15 cards a side. A side draws SIDE_TILES
    small cards at a time from the pager's page (BinderViewRules.SideOffset,
    executed by the harness), on a trade row and in the tray alike, and the
    pager's press moves to the next page; no "+n" leaves cards out of reach."""
    def claim(src):
        side = _body(src[PC], FILL_SIDE)
        _order(side, "int o = SidePage(more, tiles.Length, n, owner);", "FillMiniTile(tiles[i], o + i < n ? prints[o + i] : null, false);")
        chosen = _body(src[PC], FILL_CHOSEN)
        _order(chosen, "int o = SidePage(more, tiles.Length, ids.Count, owner);", "string want = ids[o + i];")
        page = _body(src[PC], "private static int SidePage(object more, int perPage, int n, object owner)")
        _order(page, "pg.sideFirst = BinderViewRules.SideOffset(n, perPage, pg.sideFirst);", "BinderViewRules.SideLabel(n, perPage, pg.sideFirst);")
        strip = _body(src[PC], "private static Tile[] SideStrip(")
        _in(strip, "() => { pg.sideFirst = BinderViewRules.SideNext(pg.sideHeld, count, pg.sideFirst); NativeUI.MarkDirty(); }", "sidePagers[more] = pg;")
        assert '"+" + (' not in _code(src[PC]), "a side counts the cards it leaves out again"
    _check(claim,
           lambda s: _replace(s, PC, "FillMiniTile(tiles[i], o + i < n ? prints[o + i] : null, false);", "FillMiniTile(tiles[i], i < n ? prints[i] : null, false);"),
           _comment_in(PC, "            int o = SidePage(more, tiles.Length, n, owner);"))
    _check(claim,
           lambda s: _replace(s, PC, "string want = ids[o + i];", "string want = ids[i];"),
           _comment_in(PC, "            int o = SidePage(more, tiles.Length, ids.Count, owner);"))


def test_g13_the_sides_pager_is_bound_to_what_its_press_pages():
    """CLIENT-FOLD-6 (the row-click contract's G13-bind and G18-target): a
    side's pager is a row of its own (root, sideFirst, sideHeld) and is bound,
    after the writes its press reads, to the side's owner with the side's count
    and first card: a trade's id and its side on a trade row, a fixed word per
    side in the tray. A press made over another trade's side, or over a side
    whose cards moved, does nothing at its release."""
    def claim(src):
        code = _code(src[PC])
        _in(code, "private sealed class SidePager { public GameObject root; public int sideFirst, sideHeld; }")
        page = _body(src[PC], "private static int SidePage(object more, int perPage, int n, object owner)")
        _order(page, "pg.sideHeld = n;", "pg.sideFirst = BinderViewRules.SideOffset(n, perPage, pg.sideFirst);",
               'PoolBinding.Bind(pg.root, owner + "|" + pg.sideHeld + "|" + pg.sideFirst);')
        reset = _body(src[PC], "private static void SidePageReset(object more, object owner)")
        _order(reset, "pg.sideFirst = 0;", 'PoolBinding.Bind(pg.root, owner + "|" + pg.sideHeld + "|" + pg.sideFirst);')
        _in(code, "FillSide(r.give, r.txtGiveMore, t.give, TradeSideOwner(tid, true));",
            "FillSide(r.get, r.txtGetMore, t.get, TradeSideOwner(tid, false));",
            "SidePageReset(r.txtGiveMore, TradeSideOwner(tid, true)); SidePageReset(r.txtGetMore, TradeSideOwner(tid, false));",
            '"tray|give");', ', "tray|get");')
        assert code.count("TradeSideOwner(tid, true)") == 2 and code.count("TradeSideOwner(tid, false)") == 2
    ctl = _comment_in(PC, "            pg.sideHeld = n;")
    _check(claim,
           lambda s: _replace(s, PC, '            PoolBinding.Bind(pg.root, owner + "|" + pg.sideHeld + "|" + pg.sideFirst);\n', ""),
           ctl)
    _check(claim,
           lambda s: _replace(s, PC, "FillSide(r.get, r.txtGetMore, t.get, TradeSideOwner(tid, false));",
                              "FillSide(r.get, r.txtGetMore, t.get, TradeSideOwner(tid, true));"),
           ctl)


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


# -- TURN 2 ---------------------------------------------------------------------
# T2-1 (ADD2 D1): the confirm view before Send and Accept. The rule itself
# (BinderViewRules.ConfirmMayAct, ConfirmLayout, ConfirmWhole) is executed by
# the harness (suite binderview); these claims hold that no path reaches the
# send call or the accept call around it.

CONFIRM_YES = "private static void OnConfirmYes()"
ACCEPT_CLICK = "private static void OnAcceptClick(TradeRow r)"
ACCEPT_CONFIRMED = "private static void AcceptFromConfirm()"
OPEN_CONFIRM = ("private static void OpenConfirm(BinderViewRules.ConfirmKind kind, string nameLine, "
                "List<ApiClient.PcPrint> give, List<ApiClient.PcPrint> get, string key, string tradeId)")
CONFIRM_SIDE = ("private static void ConfirmSide(string name, List<ApiClient.PcPrint> prints, "
                "BinderViewRules.Box4[] cells, bool whole, List<Tile> tiles, List<string> drawn)")
CONFIRM_TILE = "private static void ConfirmTileClick(Tile t)"
HIDE_CONFIRM = "private static void HideConfirm()"
HIDE_CARD = "internal static void HideCardPopup()"
REFRESH_CONFIRM = "private static void RefreshConfirm()"


def test_t2_1_no_path_sends_without_the_confirm_view():
    """The send call (ProposeNow's first attempt, the one caller of
    ApiClient.PcTradePropose) is reached from SendProposal alone, SendProposal
    from the confirm view's yes alone, and SendProposal asks the view's rule
    for the very terms it signs before anything is sent."""
    def claim(src):
        code = _code(src[PC])
        assert len(re.findall(r"\bSendProposal\b", code)) == 2, "SendProposal is reached from somewhere but the confirm view's yes"
        _in(_body(src[PC], CONFIRM_YES), "if (confirmKind == BinderViewRules.ConfirmKind.Send) SendProposal();")
        send = _body(src[PC], SEND)
        _order(send, "string key = PcTradeRules.TermsKey(composeTo, give, get);",
               "if (!ConfirmPasses(BinderViewRules.ConfirmKind.Send, key, give, get))", "return;",
               "HideConfirm();", "ProposeNow(id, composeTo, give, get, composeNonce, composeSeq, false);")
        assert len(re.findall(r"\bProposeNow\(", code)) == 3, "a new caller of the send call"
        assert code.count("ApiClient.PcTradePropose(") == 1
        passes = _body(src[PC], "private static bool ConfirmPasses(BinderViewRules.ConfirmKind kind, string keyNow, List<string> give, List<string> get)")
        _in(passes, "BinderViewRules.ConfirmMayAct(confirmGO != null ? confirmKind : BinderViewRules.ConfirmKind.None, kind,",
            "confirmKey, keyNow, give, get, confirmDrawnGive, confirmDrawnGet);")
    # the mutant that sends from the tray
    _check(claim,
           lambda s: _replace(s, PC, "C_BUY, OnTraySendClick, sizeDelta", "C_BUY, SendProposal, sizeDelta"),
           _comment_in(PC, "            string key = PcTradeRules.TermsKey(composeTo, give, get);"))
    # the mutant that sends without asking the view
    _check(claim,
           lambda s: _replace(s, PC, "if (!ConfirmPasses(BinderViewRules.ConfirmKind.Send, key, give, get))\n", "if (key == null)\n"),
           _comment_in(PC, "            string key = PcTradeRules.TermsKey(composeTo, give, get);"))


TRAY_SEND = "private static void OnTraySendClick()"


def test_g19_the_confirm_view_sends_the_key_it_was_opened_with():
    """CLIENT-FOLD-6 (the G19 rule's G19_DISPLAY_ARGS row for OpenConfirm):
    the tray's Send opens the view with the key of the compose terms as they
    stand at the release (argument 4); the stores the view's cards are drawn
    from are arguments 1-3 only. (i) Yes sends only terms whose key, made
    again from the same state, is the key the view was opened with
    (SendProposal, ConfirmPasses: BinderViewRules.ConfirmMayAct, executed by
    the harness). (ii) terms that move under the open view close it
    (RefreshConfirm's Send branch)."""
    def claim(src):
        tray = _body(src[PC], TRAY_SEND)
        _order(tray, "var give = new List<string>(composeGive); give.Sort(StringComparer.Ordinal);",
               "var get = new List<string>(composeGet); get.Sort(StringComparer.Ordinal);",
               "OpenConfirm(BinderViewRules.ConfirmKind.Send, I18n.TrF(\"To {0}\", TrayName()),",
               "PcTradeRules.TermsKey(composeTo, give, get), null);")
        assert "Cached" not in tray.split("PcTradeRules.TermsKey(composeTo, give, get), null);")[1], "a store read after the view's key"
        send = _body(src[PC], SEND)
        _order(send, "var give = new List<string>(composeGive); give.Sort(StringComparer.Ordinal);",
               "var get = new List<string>(composeGet); get.Sort(StringComparer.Ordinal);",
               "string key = PcTradeRules.TermsKey(composeTo, give, get);",
               "if (!ConfirmPasses(BinderViewRules.ConfirmKind.Send, key, give, get))")
        rc = _body(src[PC], REFRESH_CONFIRM)
        _order(rc, "if (confirmKind == BinderViewRules.ConfirmKind.Send)",
               "var give = new List<string>(composeGive); give.Sort(StringComparer.Ordinal);",
               "var get = new List<string>(composeGet); get.Sort(StringComparer.Ordinal);",
               "if (!composing || PcTradeRules.TermsKey(composeTo, give, get) != confirmKey) { HideConfirm();",
               "may = ConfirmPasses(BinderViewRules.ConfirmKind.Send, confirmKey, give, get);")
    ctl = _comment_in(PC, "            var own = ApiClient.CachedPcCollection;\n            var full = ApiClient.CachedPcTrades;")
    # (ii) the view stays open over terms that moved
    _check(claim,
           lambda s: _replace(s, PC, "PcTradeRules.TermsKey(composeTo, give, get) != confirmKey) { HideConfirm();",
                              "PcTradeRules.TermsKey(composeTo, give, get) != confirmKey) {"),
           ctl)
    # (i) Yes signs the key the view holds, not the terms as they stand
    _check(claim,
           lambda s: _replace(s, PC, "            string key = PcTradeRules.TermsKey(composeTo, give, get);\n            // T2-1",
                              "            string key = confirmKey;\n            // T2-1"),
           ctl)
    # the view opened with a key of something other than the terms
    _check(claim,
           lambda s: _replace(s, PC, "composeTheirs.prints : null),\n                        PcTradeRules.TermsKey(composeTo, give, get), null);",
                              "composeTheirs.prints : null),\n                        PcTradeRules.TermsKey(composeTo, get, give), null);"),
           ctl)


def test_t2_1_no_path_accepts_without_the_confirm_view():
    """The accept call TradeAct("accept", ...) has ONE caller, AcceptFromConfirm,
    reached from the confirm view's yes alone; a row's Accept opens the view
    after the checks it always made; AcceptFromConfirm makes them again, then
    the row's own, then the view's rule, then Accept's arm, in that order."""
    def claim(src):
        code = _code(src[PC])
        assert code.count('TradeAct("accept"') == 1, "the accept call is reached from somewhere else"
        assert len(re.findall(r"\bAcceptFromConfirm\b", code)) == 2
        _in(_body(src[PC], CONFIRM_YES), "else if (confirmKind == BinderViewRules.ConfirmKind.Accept) AcceptFromConfirm();")
        click = _body(src[PC], ACCEPT_CLICK)
        _order(click, "if (t == null || id == null) return;", 'if (!SessionReady) { Say(ReasonText("session_required"), C_WARN); return; }',
               "if (tradeActInFlight) return;", "if (!PcTradeRules.ProposeAllowed(tradeDiscovery)) { Say(TradeState(), C_WARN); return; }",
               "OpenConfirmAccept(t);")
        assert "TradeAct(" not in click
        acc = _body(src[PC], ACCEPT_CONFIRMED)
        _order(acc, "var t = OpenIncoming(confirmTradeId); var id = LocalId();", "if (t == null || id == null) { HideConfirm(); return; }",
               'if (!SessionReady) { Say(ReasonText("session_required"), C_WARN); return; }', "if (tradeActInFlight) return;",
               "if (!PcTradeRules.ProposeAllowed(tradeDiscovery)) { Say(TradeState(), C_WARN); return; }",
               "if (!t.possible)",
               "if (!ConfirmPasses(BinderViewRules.ConfirmKind.Accept, BinderViewRules.AcceptKey(t.trade_id, t.digest), PrintIdsOf(t.give), PrintIdsOf(t.get)))",
               "if (!PcTradeRules.ConfirmsArmed(armedTradeId, armedTradeAt, t.trade_id, Now))", "armedTradeId = t.trade_id; armedTradeAt = Now;",
               "armedTradeId = null;", "HideConfirm();", 'TradeAct("accept", id, t, false);')
    # the mutant that accepts from the row
    _check(claim,
           lambda s: _replace(s, PC, "            armedTradeId = null;\n            OpenConfirmAccept(t);",
                              '            armedTradeId = null;\n            TradeAct("accept", id, t, false);'),
           _comment_in(PC, "            var t = OpenIncoming(confirmTradeId); var id = LocalId();"))
    # the mutant that accepts without the arm
    _check(claim,
           lambda s: _replace(s, PC, "if (!PcTradeRules.ConfirmsArmed(armedTradeId, armedTradeAt, t.trade_id, Now))\n            {\n                armedTradeId = t.trade_id;",
                              "if (false)\n            {\n                armedTradeId = t.trade_id;"),
           _comment_in(PC, "            var t = OpenIncoming(confirmTradeId); var id = LocalId();"))


def test_t2_1_the_view_draws_every_card_of_both_sides_and_logs_it():
    """Every card of each side gets its own cell of ConfirmLayout (no pager:
    the cell count is the side's count) and counts as drawn only when the
    layout holds every card whole; the log line gives the view's edges and the
    count drawn a side."""
    def claim(src):
        oc = _body(src[PC], OPEN_CONFIRM)
        _order(oc, "var g = BinderViewRules.ConfirmLayout(give.Count, get.Count, cw, ch, yesW, backW);",
               "bool whole = BinderViewRules.ConfirmWhole(g, cw, ch);",
               'ConfirmSide("PcCfG", give, g.Give, whole, tiles, confirmDrawnGive);',
               'ConfirmSide("PcCfT", get, g.Get, whole, tiles, confirmDrawnGet);',
               "confirmKind = kind; confirmKey = key;", '" edges left="', '" drawn give="')
        _in(oc, 'I18n.Tr("You give") + " (" + give.Count + ")"', 'I18n.Tr("You get") + " (" + get.Count + ")"', "nameLine")
        side = _body(src[PC], CONFIRM_SIDE)
        _order(side, "drawn.Clear();", "for (int i = 0; i < cells.Length; i++)", "CreateMiniTile(confirmGO.transform, name + i, ConfirmTileClick, false);",
               "Place(t.root, cells[i]);", "FillMiniTile(t, p, false);",
               "if (whole && p != null && !string.IsNullOrEmpty(p.print_id) && t.root.activeSelf) drawn.Add(p.print_id);")
        assert _code(src[PC]).count("drawn.Add(") == 1
    _check(claim,
           lambda s: _replace(s, PC, "for (int i = 0; i < cells.Length; i++)", "for (int i = 0; i < Math.Min(cells.Length, SIDE_TILES); i++)"),
           _comment_in(PC, "            drawn.Clear();"))
    _check(claim,
           lambda s: _replace(s, PC, "if (whole && p != null && !string.IsNullOrEmpty(p.print_id) && t.root.activeSelf) drawn.Add(p.print_id);",
                              "if (p != null && !string.IsNullOrEmpty(p.print_id)) drawn.Add(p.print_id);"),
           _comment_in(PC, "            drawn.Clear();"))


def test_t2_1_the_view_owns_the_clicks_and_closes_with_the_page():
    """The view is a modal term of the one input gate and hides the page's
    IMGUI; its own controls act under that term; every close path of the page
    and an identity edge close it, inactive before it is destroyed (#369)."""
    def claim(src):
        cu = _code(src[CU])
        modal = cu[cu.index("internal static bool OtherModalOwnsInput =>"):]
        modal = modal[:modal.index(";")]
        assert "PlayerCardsUI.ConfirmOpen" in modal
        cover = cu[cu.index("internal static bool PopupCoversPage =>"):]
        cover = cover[:cover.index(";")]
        assert "PlayerCardsUI.ConfirmOpen" in cover
        _in(_body(src[PC], "internal static void OnOverlayClosed()"), "HideConfirm();")
        _in(_body(src[PC], "private static void ResetTrades()"), "HideConfirm();")
        oc = _body(src[PC], OPEN_CONFIRM)
        _in(oc, "UIFactory.ActUnderModalBlock(back); UIFactory.ActUnderModalBlock(confirmYesBtn);", "confirmGO.transform.SetAsLastSibling();")
        _in(_body(src[PC], CONFIRM_SIDE), "if (h != null) h.bypassModalBlock = true;")
        _order(_body(src[PC], HIDE_CONFIRM), "confirmGO.SetActive(false);", "UnityEngine.Object.Destroy(confirmGO);")
        for sig in (CONFIRM_YES, "private static void OnConfirmBack()"):
            _in(_body(src[PC], sig), "if (confirmGO == null || ConfirmCovered()) return;")
    _check(claim,
           lambda s: _replace(s, CU, "            || PlayerCardsUI.ConfirmOpen\n            // BINDER-UI-1 B3", "            // BINDER-UI-1 B3"),
           _comment_in(PC, "            try { HideConfirm(); } catch { }"))


# T2-2 (ADD2 D2): every small card opens the large card by a click; the large
# card closes back to where it was opened. One claim per place.

def _closes_back(src):
    hide = _body(src[PC], HIDE_CARD)
    for gone in ("EndCompose", "OnTrayCancel", "HideConfirm", "view =", "composeGive", "composeGet", "SetActive"):
        assert gone not in hide, "closing the large card touches " + gone


def test_t2_2_the_trays_small_cards_open_the_large_card_and_close_back_to_the_tray():
    def claim(src):
        built = _body(src[PC], BUILD_TRAY)
        assert built.count("SIDE_TILES, null, false, BinderViewRules.CardFrom.Tray);") == 2, "a tray card with a click of its own"
        _order(_body(src[PC], TILE_CLICK), "if (t.click != null) { t.click(t); return; }", "ShowCard(t);")
        _closes_back(src)
    _check(claim,
           lambda s: _replace(s, PC, "            cardPopupSeq++;\n            cardPopupImg = null;",
                              "            cardPopupSeq++;\n            OnTrayCancel();\n            cardPopupImg = null;"),
           _comment_in(PC, "            cardPopupSeq++;\n            cardPopupImg = null;"))


def test_t2_2_a_trade_rows_small_cards_open_the_large_card_and_close_back_to_the_row():
    def claim(src):
        row = _body(src[PC], "private static TradeRow CreateTradeRow(Transform parent, string name, bool incoming)")
        _in(row, 'r.give = SideStrip(r.root.transform, name + "_g", I18n.Tr("You give"), out r.txtGiveMore, SIDE_TILES, null, false, BinderViewRules.CardFrom.TradeRow);',
            'r.get = SideStrip(r.root.transform, name + "_t", I18n.Tr("You get"), out r.txtGetMore, SIDE_TILES, null, false, BinderViewRules.CardFrom.TradeRow);')
        _order(_body(src[PC], TILE_CLICK), "if (t.click != null) { t.click(t); return; }", "ShowCard(t);")
        _closes_back(src)
    _check(claim,
           lambda s: _replace(s, PC, "            cardPopupSeq++;\n            cardPopupImg = null;",
                              "            cardPopupSeq++;\n            view = View.Binder;\n            cardPopupImg = null;"),
           _comment_in(PC, "            cardPopupSeq++;\n            cardPopupImg = null;"))


def test_t2_2_the_confirm_views_cards_open_the_large_card_and_close_back_to_the_view():
    def claim(src):
        _in(_body(src[PC], CONFIRM_SIDE), "CreateMiniTile(confirmGO.transform, name + i, ConfirmTileClick, false);")
        tile = _body(src[PC], CONFIRM_TILE)
        _order(tile, "if (ConfirmCovered()) return;", "ShowCard(t);")
        assert "HideConfirm" not in tile
        _closes_back(src)
        # the large card stands over the view: it is made later on the same canvas
        _in(_body(src[PC], "private static void ShowCard(Tile t)"), "cardPopupGO.transform.SetParent(overlay, false);")
    _check(claim,
           lambda s: _replace(s, PC, "            if (ConfirmCovered()) return;\n            ShowCard(t);",
                              "            if (ConfirmCovered()) return;\n            HideConfirm();\n            ShowCard(t);"),
           _comment_in(PC, "            if (ConfirmCovered()) return;\n            ShowCard(t);"))


def test_t2_3_no_text_states_three_the_full_side_names_the_reads_bound():
    """The words a player reads when a side is full take the number from the
    read's bound (SideMax: bounds.prints_per_side_max), in five languages."""
    def claim(src):
        tog = _body(src[PC], "private static void ToggleComposeCard(Tile t, bool mine)")
        _order(tog, "int max = SideMax();", "if (!PcTradeRules.CanAddToSide(side.Count, max))",
               'Say(I18n.TrF("Choose up to {0} of your cards", max), C_WARN);', 'Say(I18n.TrF("Choose up to {0} of their cards", max), C_WARN);')
        _in(_body(src[PC], "private static int SideMax()"), "return f != null ? f.bounds.prints_per_side_max : 0;")
        cat = src["I18nCatalogues.cs"]
        for key in ("Choose up to {0} of your cards", "Choose up to {0} of their cards"):
            rows = re.findall(r'\["' + re.escape(key) + r'"\] = "([^"]*)"', cat)
            assert len(rows) == 4, "%s: %d rows" % (key, len(rows))
            for r in rows:
                assert "{0}" in r and "3" not in r, r
        code = _code(src[PC])
        for lit in re.findall(r'"([^"\\]*(?:\\.[^"\\]*)*)"', code):
            assert not re.search(r"\b(up to|max(imum)?)\s+3\b|\b3 cards\b", lit, re.I), lit
    _check(claim,
           lambda s: _replace(s, PC, 'Say(I18n.TrF("Choose up to {0} of your cards", max), C_WARN);', 'Say(I18n.TrF("Choose up to {0} of your cards", 3), C_WARN);'),
           _comment_in(PC, "                int max = SideMax();"))
    _check(claim,
           lambda s: _replace(s, "I18nCatalogues.cs", '["Choose up to {0} of their cards"] = "Välj upp till {0} av deras kort"',
                              '["Choose up to {0} of their cards"] = "Välj upp till 3 av deras kort"'),
           _comment_in(PC, "                int max = SideMax();"))


def test_t2_4_the_binders_rows_fit_the_page_by_the_rule_in_both_views():
    """ADD2 E1: the binder's box fitted to the page's height for the rows it
    draws (BinderViewRules.FitTile, executed by the harness): shape kept, at
    most 5 per cent smaller, else the full box and the scroll; one size for
    every binder card whatever the view (it reads no view state)."""
    def claim(src):
        rb = _body(src[PC], REFRESH_BINDER)
        _order(rb, "int perPage = TILES_PER_ROW * BinderViewRules.PageRows(BINDER_ROWS, trayView);",
               "FitBinderTiles(BinderViewRules.PageRows(BINDER_ROWS, trayView));")
        fit = _body(src[PC], "private static void FitBinderTiles(int rows)")
        _order(fit, "BinderViewRules.FitTile(vh, rows, BINDER_ROW_GAP, 0f, 0.95f, out w, out h, out fits);", '"[PC] binder fit viewport_h="',
               "foreach (var t in binderTiles)", "UIFactory.SetPrefW(t.root, w); UIFactory.SetMinW(t.root, w); UIFactory.SetPrefH(t.root, h); UIFactory.SetMinH(t.root, h);",
               "UIFactory.SetPrefH(row, h); UIFactory.SetMinH(row, h);")
        for state in ("binderOptions", "ViewingTheirs", "selecting"):
            assert state not in fit, "the fit reads " + state
        _in(_body(src[PC], "private static void BuildBinderView(Transform parent)"), 'UIFactory.CreateScrollView("PcBSV", binderRoot.transform, spacing: BINDER_ROW_GAP);')
    _check(claim,
           lambda s: _replace(s, PC, "BINDER_ROW_GAP, 0f, 0.95f, out w", "BINDER_ROW_GAP, 0f, 0.5f, out w"),
           _comment_in(PC, "            binderFitH = vh; binderFitRows = rows;"))


def test_t2_b5_nothing_new_goes_to_the_server():
    """B5 of the bar: no capability word, no new action word, no new field.
    The three trade requests carry today's query words exactly, and neither
    the client's trade code nor its requests name the next generation."""
    def claim(src):
        api = src["ApiClient.cs"]
        _in(_body(api, "public static void PcTrades(string steamId, bool force, Action<bool, string> callback)"),
            'PcTradeRules.CanonRead(steamId, "trades", "full"), "view=full");')
        _in(_body(api, "public static void PcTradePropose(string steamId, string nonce, string toSteamId, List<string> give, List<string> get, Action<bool, string> callback)"),
            '$"nonce={nonce}&to={toSteamId}&give={string.Join(",", g.ToArray())}&get={string.Join(",", t.ToArray())}&digest={digest}");')
        act = _body(api, "public static void PcTradeAct(string action, string steamId, string nonce, string tradeId, string digest, Action<bool, string> callback)")
        _in(act, '$"nonce={nonce}&trade_id={tradeId}&digest={digest}");', '(action != "accept" && action != "decline" && action != "cancel")')
        for body in (act, _code(src[PC]), _body(api, "public static void PcTrades(string steamId, bool force, Action<bool, string> callback)")):
            for word in ("trade2", "accept2", "caps=", "gold="):
                assert word not in body, word
    _check(claim,
           lambda s: _replace(s, "ApiClient.cs", 'PcTradeRules.CanonRead(steamId, "trades", "full"), "view=full");',
                              'PcTradeRules.CanonRead(steamId, "trades", "full"), "view=full&caps=trade2");'),
           _comment_in(PC, "            string key = PcTradeRules.TermsKey(composeTo, give, get);"))


# -- TURN 2, ADD1 -------------------------------------------------------------
# L1: the large card opened from a trade's card is a viewer. ONE rule
# (BinderViewRules.CardOffers, executed by the harness) decides Offer in a
# trade beside the large card; every opener reaches it through its tile's
# `from`, and every place that makes a small card names its place.

SHOW_CARD = "private static void ShowCard(Tile t)"
SIDE_STRIP = ("private static Tile[] SideStrip(Transform parent, string name, string label, out object more, int count, "
              "Action<Tile> click, bool withBadge, BinderViewRules.CardFrom from)")
OPENER_CONTROL = "            if (p == null) return;\n            // T2 ADD1 L1:"


def test_add1_l1_the_large_card_offers_by_one_rule_from_every_opener():
    def claim(src):
        code = _code(src[PC])
        show = _body(src[PC], SHOW_CARD)
        _order(show, "bool offers = BinderViewRules.CardOffers(t.from, ViewingTheirs, view == View.Trades || ConfirmOpen);",
               "ShowCardText(p, offers);", "MaybeAddOfferButton(p, h, offers);")
        assert len(re.findall(r"\bShowCardText\(", code)) == 5, "a caller of the text card that does not pass the rule"
        assert len(re.findall(r"\bShowCardText\([^()]*, offers\)", code)) == 4
        assert len(re.findall(r"\bMaybeAddOfferButton\(", code)) == 2 and len(re.findall(r"\bMaybeAddTextOfferButton\(", code)) == 2
        _in(_body(src[PC], "private static void MaybeAddOfferButton(ApiClient.PcPrint p, float h, bool offers)"),
            "if (cardPopupGO == null || !offers || !OfferAllowed(p)) return;")
        _in(_body(src[PC], "private static void MaybeAddTextOfferButton(ApiClient.PcPrint p, bool offers)"),
            "if (!offers || !OfferAllowed(p)) return;")
        assert len(re.findall(r"\bAddOfferButton\(", code)) == 3, "Offer in a trade is added somewhere else"
        # every opener of the large card, and the place each names
        assert len(re.findall(r"\bShowCard\(", code)) == 6, "an opener of the large card that no claim holds"
        _order(_body(src[PC], TILE_CLICK), "if (t.click != null) { t.click(t); return; }", "ShowCard(t);")
        _in(_body(src[PC], CONFIRM_TILE), "ShowCard(t);")
        news = re.findall(r"ShowCard\(new Tile \{[^}]*\}\)", code)
        assert len(news) == 2
        for m in news:
            assert "from = BinderViewRules.CardFrom.Binder" in m, m
        assert len(re.findall(r"\bCreateTile\(", code)) == 3 and len(re.findall(r"\bCreateMiniTile\(", code)) == 3
        _in(code, 'revealTiles[i] = CreateTile(lastStrip.transform, "PcRv" + i, true, true); revealTiles[i].from = BinderViewRules.CardFrom.Reveal;',
            "binderTiles[r * TILES_PER_ROW + k].from = BinderViewRules.CardFrom.Binder;")
        _in(_body(src[PC], SIDE_STRIP), "tiles[i] = CreateMiniTile(strip.transform, name + i, click, withBadge); tiles[i].from = from;")
        _in(_body(src[PC], BUILD_TRAY), 'out trayGiveMore, SIDE_TILES, null, false, BinderViewRules.CardFrom.Tray);',
            'out trayGetMore, SIDE_TILES, null, false, BinderViewRules.CardFrom.Tray);')
        _in(_body(src[PC], "private static TradeRow CreateTradeRow(Transform parent, string name, bool incoming)"),
            'out r.txtGiveMore, SIDE_TILES, null, false, BinderViewRules.CardFrom.TradeRow);',
            'out r.txtGetMore, SIDE_TILES, null, false, BinderViewRules.CardFrom.TradeRow);')
        _in(_body(src[PC], CONFIRM_SIDE), "t.from = BinderViewRules.CardFrom.Confirm;")
        rule = _body(src[RU], "internal static bool CardOffers(CardFrom from, bool theirs, bool tradeView)")
        _in(rule, "if (theirs || tradeView) return false;", "return from == CardFrom.Binder || from == CardFrom.Reveal;")
    ctl = _comment_in(PC, OPENER_CONTROL)
    # one mutant per opener: each place named as the binder's own (the Offer button would come back there)
    _check(claim, lambda s: _replace(s, PC, 'out trayGiveMore, SIDE_TILES, null, false, BinderViewRules.CardFrom.Tray);',
                                     'out trayGiveMore, SIDE_TILES, null, false, BinderViewRules.CardFrom.Binder);'), ctl)
    _check(claim, lambda s: _replace(s, PC, 'out r.txtGiveMore, SIDE_TILES, null, false, BinderViewRules.CardFrom.TradeRow);',
                                     'out r.txtGiveMore, SIDE_TILES, null, false, BinderViewRules.CardFrom.Binder);'), ctl)
    _check(claim, lambda s: _replace(s, PC, "t.from = BinderViewRules.CardFrom.Confirm;", "t.from = BinderViewRules.CardFrom.Binder;"), ctl)
    _check(claim, lambda s: _replace(s, PC, " revealTiles[i].from = BinderViewRules.CardFrom.Reveal;", ""), ctl)
    _check(claim, lambda s: _replace(s, PC, "                    binderTiles[r * TILES_PER_ROW + k].from = BinderViewRules.CardFrom.Binder;\n", ""), ctl)
    _check(claim, lambda s: _replace(s, PC, "ShowCard(new Tile { print = p, from = BinderViewRules.CardFrom.Binder });",
                                     "ShowCard(new Tile { print = p });"), ctl)
    # the rule's own inputs at the opener, and the offer button without the rule
    _check(claim, lambda s: _replace(s, PC, "CardOffers(t.from, ViewingTheirs, view == View.Trades || ConfirmOpen);",
                                     "CardOffers(t.from, ViewingTheirs, ConfirmOpen);"), ctl)
    _check(claim, lambda s: _replace(s, PC, "if (cardPopupGO == null || !offers || !OfferAllowed(p)) return;",
                                     "if (cardPopupGO == null || !OfferAllowed(p)) return;"), ctl)


# L2: every label this lane adds or changes is bold (the game's font drops
# thin glyphs otherwise, #14): each is made through Bold(...) or BoldBtn(...),
# which set the style, and none asks for less than the 12 pt floor; the
# sides' pager (its hyphen) asks for 13.

LANE_BUTTONS = ('"PcBOwn"', '"PcBOpts"', '"PcBPrev"', '"PcBNext"', '"PcBSort"', 'name + "_tr"', 'name + "_m"',
                '"PcBTrSend"', '"PcBTrOpen"', '"PcBTrCancel"', '"PcCfBack"', '"PcCfYes"')
LANE_TEXTS = ('"PcBPage"', '"PcTStart"', 'name + "_h", col.transform', '"PcBTrTo"', '"PcBTrWarn"', '"PcBTrExp"',
              "name, confirmGO.transform")


def test_add1_l2_every_label_of_the_lane_is_bold():
    def claim(src):
        code = _code(src[PC])
        for n in LANE_BUTTONS:
            assert code.count("BoldBtn(UIFactory.CreateButton(" + n) == 1, "not bold: " + n
        for n in LANE_TEXTS:
            assert code.count("Bold(UIFactory.CreateText(" + n) == 1, "not bold: " + n
        assert code.count("BoldBtn(UIFactory.CreateButton(") == len(LANE_BUTTONS)
        assert code.count("Bold(UIFactory.CreateText(") == len(LANE_TEXTS)
        _in(code, "private static object Bold(object label) { UIFactory.SetBold(label, true); return label; }",
            "private static GameObject BoldBtn(GameObject btn) { if (btn != null) UIFactory.SetBold(UIFactory.GetButtonText(btn), true); return btn; }")
        for m in re.finditer(r"Bold(?:Btn)?\(UIFactory\.Create(?:Button|Text)\(([^;]*)", code):
            sizes = re.findall(r",\s*(\d+(?:\.\d+)?)f\s*,", m.group(1))
            assert not sizes or float(sizes[0]) >= 12, m.group(0)[:120]
        _in(_body(src[PC], SIDE_STRIP), 'BoldBtn(UIFactory.CreateButton(name + "_m", strip.transform, "", 13f,')
    ctl = _comment_in(PC, OPENER_CONTROL)
    _check(claim, lambda s: _replace(s, PC, 'pg.root = BoldBtn(UIFactory.CreateButton(name + "_m", strip.transform, "", 13f, NativeUI.OnSurface(C_WHITE,',
                                     'pg.root = (UIFactory.CreateButton(name + "_m", strip.transform, "", 13f, NativeUI.OnSurface(C_WHITE,'), ctl)
    _check(claim, lambda s: _replace(s, PC, 'UIFactory.CreateButton(name + "_m", strip.transform, "", 13f,',
                                     'UIFactory.CreateButton(name + "_m", strip.transform, "", 12f,'), ctl)
    _check(claim, lambda s: _replace(s, PC, "private static object Bold(object label) { UIFactory.SetBold(label, true); return label; }",
                                     "private static object Bold(object label) { return label; }"), ctl)


# -- FIX 1 M4 (and M3's card view): the binder's surfaces own Escape and close at a departure --
#
# OPERATION: each input surface the binder raises over the Collection page. RULE: it is an owner of
# the shared Escape dispatcher (a row of CompetitiveUI.EscapeOpen, a case of ConsumePromptEscape
# calling its closer, a row of OverlayRules.EscapeCloses, the card above the confirm), and its closer
# stands in NativeUI.PageSurfaces, so a departure closes it; the card view's closer moves the request
# number its face completion checks.

OR = "OverlayRules.cs"
BINDER_SURFACES = (
    ("BinderCard", "PlayerCardsUI.CardPopupOpen", "PlayerCardsUI.HideCardPopup", "binder card view"),
    ("BinderConfirm", "PlayerCardsUI.ConfirmOpen", "PlayerCardsUI.CloseConfirmView", "binder confirm view"),
    ("BinderPlayerList", "PlayerCardsUI.PlayerListOwnsInput", "PlayerCardsUI.ClosePlayerList", "binder player list"),
)


def _flat(t):
    return re.sub(r"\s+", "", t)


def claim_m4_binder_surfaces(src):
    esc_open = _flat(_body(src[CU], "private static EscapeTarget EscapeOpen()"))
    consume = _flat(_body(src[CU], "public static bool ConsumePromptEscape()"))
    rule = _flat(_body(src[OR], "internal static EscapeTarget EscapeCloses(EscapeTarget open)"))
    m = re.search(r"PageSurfaces\s*=\s*new SurfaceSet\(\)(.*?);", strip_comments_only(src[NU]), re.S)
    assert m, "NativeUI.PageSurfaces is gone"
    reg = _flat(m.group(1))
    for target, flag, closer, row in BINDER_SURFACES:
        assert esc_open.count("Esc(%s,EscapeTarget.%s)" % (flag, target)) == 1, "no Escape owner row for " + target
        assert consume.count("caseEscapeTarget.%s:%s();returntrue;" % (target, closer)) == 1, "no dispatcher case for " + target
        assert rule.count("if(On(open,EscapeTarget.%s))returnEscapeTarget.%s;" % (target, target)) == 1, "the rule skips " + target
        assert reg.count('.Add("%s",%s)' % (_flat(row), closer)) == 1, "no departure closer for " + target
    assert rule.index("EscapeTarget.BinderCard)") < rule.index("EscapeTarget.BinderConfirm)"), "the card under its confirm"
    assert _body(src[PC], "internal static void HideCardPopup()").count("cardPopupSeq++;") == 1
    assert "seq != cardPopupSeq" in _body(src[PC], "private static void ShowCard(Tile t)")


def test_m4_the_binders_surfaces_own_escape_and_close_at_a_departure():
    ctl = _comment_in(CU, "                case EscapeTarget.BinderCard: PlayerCardsUI.HideCardPopup(); return true;")
    claim = claim_m4_binder_surfaces
    # the finding: the confirm view and the match list were no owners, so Escape closed the page
    _check(claim, lambda s: _replace(s, CU, "                 | Esc(PlayerCardsUI.ConfirmOpen, EscapeTarget.BinderConfirm)\n", ""), ctl)
    _check(claim, lambda s: _replace(s, CU, "                 | Esc(PlayerCardsUI.PlayerListOwnsInput, EscapeTarget.BinderPlayerList)\n", ""), ctl)
    _check(claim, lambda s: _replace(s, CU, "case EscapeTarget.BinderPlayerList: PlayerCardsUI.ClosePlayerList(); return true;",
                                     "case EscapeTarget.BinderPlayerList: return true;"), ctl)
    _check(claim, lambda s: _replace(s, OR, "            if (On(open, EscapeTarget.BinderConfirm)) return EscapeTarget.BinderConfirm;\n", ""), ctl)
    _check(claim, lambda s: _replace(s, NU, "\n            .Add(\"binder card view\", PlayerCardsUI.HideCardPopup)", ""), ctl)
    _check(claim, lambda s: _replace(s, NU, "\n            .Add(\"binder confirm view\", PlayerCardsUI.CloseConfirmView)", ""), ctl)
    _check(claim, lambda s: _replace(_replace(s, OR, "            if (On(open, EscapeTarget.BinderCard)) return EscapeTarget.BinderCard;\n", ""),
                                     OR, "            if (On(open, EscapeTarget.BinderPlayerList)) return EscapeTarget.BinderPlayerList;\n",
                                     "            if (On(open, EscapeTarget.BinderPlayerList)) return EscapeTarget.BinderPlayerList;\n"
                                     "            if (On(open, EscapeTarget.BinderCard)) return EscapeTarget.BinderCard;\n"), ctl)

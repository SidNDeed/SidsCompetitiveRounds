using System;
using System.Collections.Generic;
using System.Text;

namespace CompetitiveRounds
{
    /// <summary>
    /// The harness's half of BinderViewRules (BINDER-UI-1, Sid's asks of 25 Nov
    /// 2026), suite `binderview`. It lives here, not in plugin/, so the shipped
    /// DLL carries no fixture. Every case prints its name whatever its verdict.
    /// Names, ids and cards are made up.
    /// </summary>
    internal static partial class BinderViewRules
    {
        internal sealed class SelfTestResult
        {
            internal int Passed;
            internal int Failed;
            internal readonly StringBuilder Report = new StringBuilder();
        }

        internal static SelfTestResult SelfTest()
        {
            var r = new SelfTestResult();
            CleanView(r);
            OptionsView(r);
            TheirView(r);
            SameBox(r);
            ClickInClean(r);
            Search(r);
            Clock(r);
            TrayRule(r);
            SidePages(r);
            TrayPlace(r);
            ConfirmGeometryCases(r);
            ConfirmGate(r);
            FitCases(r);
            OfferCases(r);
            return r;
        }

        // ── T2 ADD1 L1: the large card offers only from one's own binder or the reveal ─
        private static void OfferCases(SelfTestResult r)
        {
            Eq(r, "offer: one's own binder card outside a trade view offers", CardOffers(CardFrom.Binder, false, false), true);
            Eq(r, "offer: a reveal card offers", CardOffers(CardFrom.Reveal, false, false), true);
            Eq(r, "offer: another player's binder card never offers", CardOffers(CardFrom.Binder, true, false), false);
            Eq(r, "offer: a binder card inside a trade view never offers", CardOffers(CardFrom.Binder, false, true), false);
            Eq(r, "offer: a card from the tray is only viewed", CardOffers(CardFrom.Tray, false, false), false);
            Eq(r, "offer: a card from a trade row is only viewed", CardOffers(CardFrom.TradeRow, false, false), false);
            Eq(r, "offer: a card from a trade row on the Trades sub tab is only viewed", CardOffers(CardFrom.TradeRow, false, true), false);
            Eq(r, "offer: a card from the confirm view is only viewed", CardOffers(CardFrom.Confirm, false, false), false);
            Eq(r, "offer: a card nobody named is only viewed", CardOffers(CardFrom.Unknown, false, false), false);
        }

        // ── T2-1 (B2 of the bar): 15 a side, whole, at 1920x1080 and 2560x1440 ─
        private static void ConfirmGeometryCases(SelfTestResult r)
        {
            foreach (var screen in new[] { new[] { 1920f, 1080f }, new[] { 2560f, 1440f } })
            {
                float cw = 1920f, ch = CanvasHeight(screen[0], screen[1], 1920f);
                string at = (int)screen[0] + "x" + (int)screen[1];
                var g = ConfirmLayout(15, 15, cw, ch, 300f, 200f);
                Eq(r, "confirm " + at + ": the canvas is 1920 x 1080 units", ch, 1080f);
                Eq(r, "confirm " + at + ": fifteen cards a side are laid out", g.Give.Length == 15 && g.Get.Length == 15, true);
                Eq(r, "confirm " + at + ": thirty cards whole, none over another or over a part, all inside the view", ConfirmWhole(g, cw, ch), true);
                bool same = true, shape = true, inside = true;
                foreach (var b in g.Give) { same &= b.W == g.CardW && b.H == g.CardH; inside &= b.Inside(g.View); }
                foreach (var b in g.Get) { same &= b.W == g.CardW && b.H == g.CardH; inside &= b.Inside(g.View); }
                shape = Math.Abs(g.CardW / g.CardH - CardAspect) < 0.01f;
                Eq(r, "confirm " + at + ": every card at one size", same, true);
                Eq(r, "confirm " + at + ": every card keeps the face's shape", shape, true);
                Eq(r, "confirm " + at + ": no card outside the view", inside, true);
                Eq(r, "confirm " + at + ": a card near twice as wide as a trade row's small card (90)", g.CardW >= 170f, true);
                bool apart = true;
                foreach (var a in g.Give) foreach (var b in g.Get) apart &= a.Right <= b.X;
                Eq(r, "confirm " + at + ": every card given stands left of every card got", apart, true);
                Eq(r, "confirm " + at + ": the gold line stands under each head, above the cards", g.GiveGold.Y >= g.GiveHead.Bottom && g.Give[0].Y >= g.GiveGold.Bottom && g.Get[0].Y >= g.GetGold.Bottom, true);
                Eq(r, "confirm " + at + ": the buttons stand below every card", g.Yes.Y >= g.Give[14].Bottom && g.Back.Y >= g.Get[14].Bottom, true);
            }
            // other counts and a wider window keep the rule
            Eq(r, "confirm: one for one stands whole", ConfirmWhole(ConfirmLayout(1, 1, 1920f, 1080f, 300f, 200f), 1920f, 1080f), true);
            Eq(r, "confirm: one for one stays at most 220 wide", ConfirmLayout(1, 1, 1920f, 1080f, 300f, 200f).CardW <= ConfirmCardMaxW, true);
            Eq(r, "confirm: fifteen for one stands whole", ConfirmWhole(ConfirmLayout(15, 1, 1920f, 1080f, 300f, 200f), 1920f, 1080f), true);
            Eq(r, "confirm: three for fifteen stands whole", ConfirmWhole(ConfirmLayout(3, 15, 1920f, 1080f, 300f, 200f), 1920f, 1080f), true);
            float wide = CanvasHeight(2560f, 1080f, 1920f);
            Eq(r, "confirm 2560x1080: fifteen a side stand whole on the shorter canvas", ConfirmWhole(ConfirmLayout(15, 15, 1920f, wide, 300f, 200f), 1920f, wide), true);
            Eq(r, "confirm: wide buttons still do not meet", ConfirmWhole(ConfirmLayout(15, 15, 1920f, 1080f, 900f, 900f), 1920f, 1080f), true);
            var none = ConfirmLayout(15, 15, 1920f, 120f, 300f, 200f);
            Eq(r, "confirm: a canvas with no room for a card is never whole", ConfirmWhole(none, 1920f, 120f), false);
            // the whole-check itself, on a laid-out view with one part moved
            var over = ConfirmLayout(15, 15, 1920f, 1080f, 300f, 200f);
            over.Give[7] = over.Give[6];
            Eq(r, "confirm: a card drawn over another is not whole", ConfirmWhole(over, 1920f, 1080f), false);
            var outside = ConfirmLayout(15, 15, 1920f, 1080f, 300f, 200f);
            outside.Get[14] = new Box4(outside.View.Right - 10f, outside.Get[14].Y, outside.CardW, outside.CardH);
            Eq(r, "confirm: a card over the view's edge is not whole", ConfirmWhole(outside, 1920f, 1080f), false);
            var onButton = ConfirmLayout(15, 15, 1920f, 1080f, 300f, 200f);
            onButton.Yes = onButton.Get[14];
            Eq(r, "confirm: the yes button over a card is not whole", ConfirmWhole(onButton, 1920f, 1080f), false);
            Eq(r, "box: two boxes side by side do not overlap", new Box4(0, 0, 10, 10).Overlaps(new Box4(10, 0, 10, 10)), false);
            Eq(r, "box: two boxes sharing area overlap", new Box4(0, 0, 10, 10).Overlaps(new Box4(9, 9, 10, 10)), true);
            Eq(r, "box: a box over the edge is not inside", new Box4(5, 5, 10, 10).Inside(new Box4(0, 0, 12, 20)), false);
        }

        // ── T2-1 (B1 of the bar): the yes acts only on what the view drew ───
        private static void ConfirmGate(SelfTestResult r)
        {
            var give = new List<string> { "p1", "p2" }; var get = new List<string> { "q1" };
            var dGive = new List<string> { "p2", "p1" }; var dGet = new List<string> { "q1" };
            Eq(r, "gate: the view open for Send, every card drawn, the same terms: Send acts", ConfirmMayAct(ConfirmKind.Send, ConfirmKind.Send, "k", "k", give, get, dGive, dGet), true);
            Eq(r, "gate: no view open: nothing acts (Send from the tray)", ConfirmMayAct(ConfirmKind.None, ConfirmKind.Send, "k", "k", give, get, dGive, dGet), false);
            Eq(r, "gate: no view open: nothing acts (Accept from the row)", ConfirmMayAct(ConfirmKind.None, ConfirmKind.Accept, "k", "k", give, get, dGive, dGet), false);
            Eq(r, "gate: a Send view never accepts", ConfirmMayAct(ConfirmKind.Send, ConfirmKind.Accept, "k", "k", give, get, dGive, dGet), false);
            Eq(r, "gate: terms that moved under the view do not act", ConfirmMayAct(ConfirmKind.Send, ConfirmKind.Send, "k", "k2", give, get, dGive, dGet), false);
            Eq(r, "gate: a card of the give side not drawn: no act", ConfirmMayAct(ConfirmKind.Send, ConfirmKind.Send, "k", "k", give, get, new List<string> { "p1" }, dGet), false);
            Eq(r, "gate: a card of the get side not drawn: no act", ConfirmMayAct(ConfirmKind.Accept, ConfirmKind.Accept, "k", "k", give, get, dGive, new List<string>()), false);
            Eq(r, "gate: a drawn card that is not in the terms: no act", ConfirmMayAct(ConfirmKind.Send, ConfirmKind.Send, "k", "k", give, get, new List<string> { "p1", "p3" }, dGet), false);
            Eq(r, "gate: a side with no card: no act", ConfirmMayAct(ConfirmKind.Send, ConfirmKind.Send, "k", "k", give, new List<string>(), dGive, new List<string>()), false);
            Eq(r, "gate: no key drawn: no act", ConfirmMayAct(ConfirmKind.Accept, ConfirmKind.Accept, null, null, give, get, dGive, dGet), false);
            var fifteen = new List<string>(); for (int i = 0; i < 15; i++) fifteen.Add("x" + i);
            var drawn14 = new List<string>(fifteen); drawn14.RemoveAt(7);
            Eq(r, "gate: fifteen a side, all drawn: acts", ConfirmMayAct(ConfirmKind.Accept, ConfirmKind.Accept, "t|d", "t|d", fifteen, fifteen, fifteen, fifteen), true);
            Eq(r, "gate: fifteen a side, the eighth not drawn: no act", ConfirmMayAct(ConfirmKind.Accept, ConfirmKind.Accept, "t|d", "t|d", fifteen, fifteen, drawn14, fifteen), false);
            Eq(r, "gate: a copy drawn twice for two cards is not both", SameIds(new List<string> { "a", "b" }, new List<string> { "a", "a" }), false);
            Eq(r, "accept key: the trade and its digest", AcceptKey("t1", "d1"), "t1|d1");
            Eq(r, "accept key: another digest is another key", AcceptKey("t1", "d1") == AcceptKey("t1", "d2"), false);
            Eq(r, "accept key: no trade, no key", AcceptKey(null, "d1") == null, true);
        }

        // ── T2-4 (ADD2 E1): the tile fitted to the page, shape kept ─────────
        private static void FitCases(SelfTestResult r)
        {
            float w, h; bool fits;
            FitTile(700f, 2, 8f, 0f, 0.95f, out w, out h, out fits);
            Eq(r, "fit: room for two whole rows keeps the full box", fits && w == TileW && h == TileH, true);
            FitTile(640f, 2, 8f, 0f, 0.95f, out w, out h, out fits);
            Eq(r, "fit: a little short shrinks the box to fit", fits && h == 316f && 2f * h + 8f <= 640f, true);
            Eq(r, "fit: the shrunk box keeps the card's shape", Math.Abs(w / h - TileW / TileH) < 0.01f, true);
            Eq(r, "fit: the shrunk box is at most 5 per cent smaller", h >= TileH * 0.95f, true);
            FitTile(560f, 2, 8f, 0f, 0.95f, out w, out h, out fits);
            Eq(r, "fit: more than 5 per cent short keeps the full box and the scroll", !fits && w == TileW && h == TileH, true);
            FitTile(0f, 2, 8f, 0f, 0.95f, out w, out h, out fits);
            Eq(r, "fit: an unknown height changes nothing", !fits && h == TileH, true);
        }

        // ── ADD2 E3/E4: the tray belongs to one player; no card under it ─────
        private static void TrayPlace(SelfTestResult r)
        {
            const string X = "22222222222222222", Y = "33333333333333333";
            Eq(r, "tray place: nothing chosen, no tray", TrayViewOf(true, 0, 0, X, null).ToString(), "Hidden");
            Eq(r, "tray place: not composing, no tray", TrayViewOf(false, 1, 1, X, null).ToString(), "Hidden");
            Eq(r, "tray place: under one's own binder it stands whole", TrayViewOf(true, 1, 1, X, null).ToString(), "Full");
            Eq(r, "tray place: under its player's binder it stands whole", TrayViewOf(true, 1, 1, X, X).ToString(), "Full");
            Eq(r, "tray place: under a third player's binder it folds and asks", TrayViewOf(true, 1, 1, X, Y).ToString(), "Waiting");
            Eq(r, "tray place: own cards only, no player yet, stands under any binder", TrayViewOf(true, 2, 0, null, Y).ToString(), "Full");
            Eq(r, "page rows: two with no tray", PageRows(2, TrayView.Hidden), 2);
            Eq(r, "page rows: one while the tray stands", PageRows(2, TrayView.Full), 1);
            Eq(r, "page rows: one while the folded tray stands", PageRows(2, TrayView.Waiting), 1);
            Eq(r, "page keep: page 2 of ten becomes page 4 of five", PageKeepingFirst(2, 10, 5), 4);
            Eq(r, "page keep: page 3 of five becomes page 1 of ten", PageKeepingFirst(3, 5, 10), 1);
        }

        // ── B4/B5 (Sid, 10:41Z): up to 15 a side, every card reached by clicks ─
        private static void SidePages(SelfTestResult r)
        {
            Eq(r, "side: three of three fit, no pager", SideLabel(3, 3, 0), "");
            Eq(r, "side: none, no pager", SideLabel(0, 3, 0), "");
            Eq(r, "side: fifteen start at the first page", SideLabel(15, 3, 0), "1-3/15 >");
            Eq(r, "side: four show the last one alone on page two", SideLabel(4, 3, SideNext(4, 3, 0)), "4-4/4 >");
            Eq(r, "side: after page two of four, page one again", SideNext(4, 3, 3), 0);
            Eq(r, "side: an offset past a shrunk side falls back to the first page", SideOffset(3, 3, 6), 0);
            Eq(r, "side: an offset inside a page snaps to its start", SideOffset(15, 3, 7), 6);
            // every card of fifteen is drawn on exactly one page, and the pages
            // come round to the first again in five clicks
            var seen = new int[15]; int o = 0, clicks = 0;
            do
            {
                int s = SideOffset(15, 3, o);
                for (int i = 0; i < 3 && s + i < 15; i++) seen[s + i]++;
                o = SideNext(15, 3, o); clicks++;
            } while (o != 0 && clicks < 40);
            bool once = true; foreach (int n in seen) if (n != 1) once = false;
            Eq(r, "side: fifteen cards, each drawn on exactly one page", once, true);
            Eq(r, "side: fifteen cards, five pages round", clicks, 5);
            Eq(r, "side: the last page of fifteen", SideLabel(15, 3, 12), "13-15/15 >");
        }

        // ── B3: one request per rest, never per key; a stale answer is dropped ─
        private static void Clock(SelfTestResult r)
        {
            var c = new SearchClock();
            string q; int ask;
            c.Type("q", 0f);
            Eq(r, "clock: one character never asks", c.Due(5f, out q, out ask), false);
            int asks = 0;
            float t = 10f;
            foreach (string s in new[] { "qu", "qui", "quil", "quill" }) { c.Type(s, t); if (c.Due(t + 0.1f, out q, out ask)) asks++; t += 0.2f; }
            Eq(r, "clock: typing faster than the rest asks nothing", asks, 0);
            Eq(r, "clock: the rest not yet over asks nothing", c.Due(t - 0.2f + 0.39f, out q, out ask), false);
            Eq(r, "clock: the rest over asks once", c.Due(t - 0.2f + 0.41f, out q, out ask) && q == "quill" && ask == 1, true);
            Eq(r, "clock: the same text never asks twice", c.Due(t + 5f, out q, out ask), false);
            // a second ask, then the FIRST answer arrives late
            c.Type("quillo", 20f);
            Eq(r, "clock: a new text asks again after its rest", c.Due(20.5f, out q, out ask) && ask == 2, true);
            Eq(r, "clock: the older answer is dropped", c.Accept(1), false);
            Eq(r, "clock: the latest answer is shown", c.Accept(2), true);
            Eq(r, "clock: results stand", c.ResultsStand, true);
            Eq(r, "clock: a repeated answer is not shown twice", c.Accept(2), false);
            // a newer ask's answer first, then the older one
            c.Type("quillon", 30f); c.Due(30.5f, out q, out ask);
            c.Type("quillons", 31f); c.Due(31.5f, out q, out ask);
            Eq(r, "clock: the newer answer first is shown", c.Accept(4), true);
            Eq(r, "clock: the older answer after it never replaces it", c.Accept(3), false);
            c.Type("q", 40f);
            Eq(r, "clock: below two characters no result stands", c.ResultsStand, false);
            Eq(r, "clock: a late answer after clearing is dropped", c.Accept(4), false);
            c.Type("quillons", 41f);
            Eq(r, "clock: the same text typed again asks again", c.Due(41.5f, out q, out ask), true);
            Eq(r, "clock: spaces round the text are not a new text", Trimmed(c), true);
            var c2 = new SearchClock();
            c2.Type("ab", 0f); c2.Due(1f, out q, out ask);
            c2.Type("a", 1.1f);
            Eq(r, "clock: an answer still out when the text is cleared is dropped", c2.Accept(ask), false);
            Eq(r, "match: a Steam id stands", IsSteamId("70000000000000001"), true);
            Eq(r, "match: a deleted account's id form is left out", IsSteamId("deleted-4f2a"), false);
            Eq(r, "match: an empty id is left out", IsSteamId(""), false);
            Eq(r, "match: digits with a letter are left out", IsSteamId("7000000000000000x"), false);
            Eq(r, "viewed: a 404 reads not found", ViewedError("HTTP 404: {\"detail\":\"Player not found\"}", "http"), "not_found");
            Eq(r, "viewed: private reads private", ViewedError("HTTP 403: {}", "private"), "private");
        }

        private static bool Trimmed(SearchClock c)
        {
            string q; int ask;
            c.Type("  quillons ", 50f);
            return !c.Due(50.5f, out q, out ask);
        }

        // ── B4: one other player per tray ───────────────────────────────────
        private static void TrayRule(SelfTestResult r)
        {
            const string Me = "11111111111111111", X = "22222222222222222", Y = "33333333333333333";
            Eq(r, "tray: an own card is added with no player yet", Tray(null, null, 0, false, Me).ToString(), "Add");
            Eq(r, "tray: X's first card makes X the player", Tray(X, null, 0, false, Me).ToString(), "SetPlayerAndAdd");
            Eq(r, "tray: X's second card is added", Tray(X, X, 1, false, Me).ToString(), "Add");
            Eq(r, "tray: Y's card while X's card is held changes nothing", Tray(Y, X, 1, false, Me).ToString(), "RefusedOtherPlayer");
            Eq(r, "tray: Y's card when none of X's is held makes Y the player", Tray(Y, X, 0, false, Me).ToString(), "SetPlayerAndAdd");
            Eq(r, "tray: a card in the tray is taken out by a second press", Tray(X, X, 1, true, Me).ToString(), "Remove");
            Eq(r, "tray: an own card in the tray is taken out too", Tray(null, X, 1, true, Me).ToString(), "Remove");
            Eq(r, "tray: one's own id as the owner is refused", Tray(Me, null, 0, false, Me).ToString(), "RefusedSelf");
            Eq(r, "tray: stands with one card", TrayShows(1, 0) && TrayShows(0, 1) && !TrayShows(0, 0), true);
            Eq(r, "tray: own cards only wait for a player", TrayMaySend(2, 0, null), false);
            Eq(r, "tray: a card a side and a player may send", TrayMaySend(1, 1, X), true);
            Eq(r, "tray: no card of theirs may not send", TrayMaySend(1, 0, X), false);
        }

        // ── B2: the card search narrows by face, case-blind, trimmed ────────
        private static void Search(SelfTestResult r)
        {
            Eq(r, "search: trimmed and case-blind", NormalizeQuery("  aRo  "), "ARO");
            Eq(r, "search: null is no narrowing", NormalizeQuery(null), "");
            Eq(r, "search: cut at 32", NormalizeQuery(new string('x', 40)).Length, 32);
            Eq(r, "search: a name holds the text", NameMatches("Marlowe Tensing", NormalizeQuery("tens")), true);
            Eq(r, "search: a Cyrillic name, case-blind", NameMatches("Тестовик Пробный", NormalizeQuery("ТЕСТ")), true);
            Eq(r, "search: a name without it", NameMatches("Marlowe Tensing", NormalizeQuery("zz")), false);
            Eq(r, "search: empty matches every name", NameMatches("Anyone", NormalizeQuery("   ")), true);
            // three faces: A (two copies whose names read differently), B, A again, C
            var keys = new List<string> { "c1|rare|0|0", "c2|common|0|0", "c1|rare|0|0", "c3|common|1|0" };
            var names = new List<string> { "Quillon Ashby", "Pella Ruark", "Somebody Else", "Quillon Ashby" };
            bool[] k = Narrow(keys, names, "quill");
            Eq(r, "search: the first copy of a face stays", k[0], true);
            Eq(r, "search: another face without the text goes", k[1], false);
            Eq(r, "search: every copy of a kept face stays with it", k[2], true);
            Eq(r, "search: another face with the text stays", k[3], true);
            k = Narrow(keys, names, "somebody");
            Eq(r, "search: a copy's own name does not split its face", k[0] || k[2], false);
            k = Narrow(keys, names, "");
            Eq(r, "search: empty keeps all", k[0] && k[1] && k[2] && k[3], true);
            Eq(r, "search: a changed search goes back to page 1", PageAfterQuery("quill", "quillo", 3), 0);
            Eq(r, "search: a change of case or spaces is the same search", PageAfterQuery("quill", " QUILL ", 3), 3);
            Eq(r, "search: clearing it goes back to page 1", PageAfterQuery("quill", "", 2), 0);
            Eq(r, "pages: 11 narrowed cards make 2 pages", Pages(11, 10), 2);
            Eq(r, "pages: none make 1", Pages(0, 10), 1);
        }

        private static readonly Part[] CleanKeeps = { Part.Cards, Part.Arrows, Part.PageLine, Part.CardSearch, Part.PlayerSearch, Part.OptionsButton, Part.HeaderLine };
        private static readonly Part[] CleanHides = { Part.Frame, Part.ActionButtons, Part.Badge, Part.Sort, Part.Select, Part.ShardSelected, Part.Hints };

        // ── B1: the clean view is the default and hides each named part ─────
        private static void CleanView(SelfTestResult r)
        {
            foreach (var p in CleanKeeps) Eq(r, "clean: " + p + " stands", Shows(p, false, false), true);
            foreach (var p in CleanHides) Eq(r, "clean: " + p + " goes", Shows(p, false, false), false);
            bool d, dd, t;
            TileButtons(false, false, false, out d, out dd, out t);
            Eq(r, "clean: an own card carries no button", d || dd || t, false);
            TileButtons(false, true, false, out d, out dd, out t);
            Eq(r, "clean: their card carries no button", d || dd || t, false);
            Eq(r, "clean: the frame shows no colour", FrameAlpha(false, 0.9f), 0f);
            // the pull strip is not the binder: its row keeps its own rule
            TileButtons(false, false, true, out d, out dd, out t);
            Eq(r, "pull strip: Discard and Dupes keep their own rule, no Trade", d && dd && !t, true);
        }

        // ── B1: with the options shown every part stands as today, plus Trade ─
        private static void OptionsView(SelfTestResult r)
        {
            foreach (var p in CleanKeeps) Eq(r, "options: " + p + " stands", Shows(p, true, false), true);
            foreach (var p in CleanHides) Eq(r, "options: " + p + " stands", Shows(p, true, false), true);
            bool d, dd, t;
            TileButtons(true, false, false, out d, out dd, out t);
            Eq(r, "options: an own card carries Discard, Dupes and Trade", d && dd && t, true);
            Eq(r, "options: the frame keeps its colour", FrameAlpha(true, 0.9f), 0.9f);
        }

        // ── B3's rule here too: their binder offers Trade alone ─────────────
        private static void TheirView(SelfTestResult r)
        {
            bool d, dd, t;
            TileButtons(true, true, false, out d, out dd, out t);
            Eq(r, "theirs, options: no Discard", d, false);
            Eq(r, "theirs, options: no Dupes", dd, false);
            Eq(r, "theirs, options: Trade", t, true);
            Eq(r, "theirs, options: no Select", Shows(Part.Select, true, true), false);
            Eq(r, "theirs, options: no Shard selected", Shows(Part.ShardSelected, true, true), false);
            Eq(r, "theirs, clean: no Select", Shows(Part.Select, false, true), false);
            Eq(r, "theirs, options: Sort stands", Shows(Part.Sort, true, true), true);
            Eq(r, "theirs: a click never picks", ClickPicks(true, true, true), false);
        }

        // ── B1: a card stands at the same place and size in both views ──────
        private static void SameBox(SelfTestResult r)
        {
            TileBox a = Box(true), b = Box(false);
            Eq(r, "box: the tile's width in both views", a.W == b.W && a.W == 236f, true);
            Eq(r, "box: the tile's height in both views", a.H == b.H && a.H == 330f, true);
            Eq(r, "box: the frame's padding in both views", a.FramePad == b.FramePad, true);
            Eq(r, "box: the button row's height in both views", a.RowH == b.RowH && a.RowH == 22f, true);
            Eq(r, "box: the face's height in both views", a.FaceH == b.FaceH && a.FaceH > 0f, true);
            Eq(r, "box: the face's width in both views", a.FaceW == b.FaceW && a.FaceW > 0f, true);
        }

        // ── B1: in the clean view a click opens, Select ends, no arm stays ──
        private static void ClickInClean(SelfTestResult r)
        {
            Eq(r, "clean: a click in Select mode opens the card", ClickPicks(true, false, false), false);
            Eq(r, "options: a click in Select mode picks", ClickPicks(true, true, false), true);
            Eq(r, "options: a click outside Select mode opens", ClickPicks(false, true, false), false);
            Eq(r, "hiding the options ends Select and drops an arm", KeepsHiddenState(false), false);
            Eq(r, "showing the options keeps what stands", KeepsHiddenState(true), true);
        }

        private static void Eq(SelfTestResult r, string name, bool got, bool want) { Eq(r, name, got ? "true" : "false", want ? "true" : "false"); }
        private static void Eq(SelfTestResult r, string name, float got, float want) { Eq(r, name, got.ToString("R"), want.ToString("R")); }
        private static void Eq(SelfTestResult r, string name, int got, int want) { Eq(r, name, got.ToString(), want.ToString()); }

        private static void Eq(SelfTestResult r, string name, string got, string want)
        {
            bool ok = string.Equals(got, want, StringComparison.Ordinal);
            if (ok) r.Passed++; else r.Failed++;
            r.Report.Append(ok ? "PASS" : "FAIL").Append(" | case=").Append(name)
                    .Append(" | got=").Append(got ?? "(null)");
            if (!ok) r.Report.Append(" | want=").Append(want ?? "(null)");
            r.Report.Append('\n');
        }
    }
}

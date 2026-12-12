using System;
using System.Collections.Generic;

namespace CompetitiveRounds
{
    /// <summary>
    /// BINDER-UI-1 (Sid's asks of 25 Nov 2026 on the Collection tab): the
    /// binder's view decisions, kept free of Unity, Photon, BepInEx and I18n
    /// so they run under a plain compiler. PlayerCardsUI hands them plain
    /// values and acts on what comes back; the harness's half of this partial
    /// class (tools/client-rules-harness/BinderViewRulesSelfTest.cs, suite
    /// "binderview") EXECUTES them, so the rules are run rather than asserted
    /// about as source text (#391).
    /// </summary>
    internal static partial class BinderViewRules
    {
        // ── B1: the clean default view ("Show Options") ──────────────────────

        /// <summary>The parts of the binder page a view decides.</summary>
        internal enum Part
        {
            Cards, Arrows, PageLine, CardSearch, PlayerSearch, OptionsButton, HeaderLine,
            Frame, ActionButtons, Badge, Sort, Select, ShardSelected, Hints,
        }

        /// <summary>Whether a part of the binder page stands. With the options
        /// hidden (the default at every game start) the page keeps the cards,
        /// the page arrows with the page line, the two search boxes, the Show
        /// Options button and the header line; the coloured square around each
        /// card, each card's buttons, the badge, Sort, Select, Shard selected
        /// and the hint lines go. With the options shown every part stands as
        /// before, but another player's binder never offers Select or Shard
        /// selected.</summary>
        internal static bool Shows(Part part, bool options, bool theirs)
        {
            switch (part)
            {
                case Part.Cards:
                case Part.Arrows:
                case Part.PageLine:
                case Part.CardSearch:
                case Part.PlayerSearch:
                case Part.OptionsButton:
                case Part.HeaderLine:
                    return true;
                case Part.Select:
                case Part.ShardSelected:
                    return options && !theirs;
                default:
                    return options;
            }
        }

        /// <summary>The buttons a binder card carries in its row. The pull
        /// strip's cards (quickSurface) keep their own rule and never carry
        /// Trade. A binder card carries none with the options hidden; with them
        /// shown, one's own card keeps Discard and Dupes (each still under its
        /// own rule) and gains Trade, and another player's card carries Trade
        /// alone.</summary>
        internal static void TileButtons(bool options, bool theirs, bool quickSurface,
                                         out bool discard, out bool dupes, out bool trade)
        {
            if (quickSurface) { discard = true; dupes = true; trade = false; return; }
            discard = options && !theirs;
            dupes = options && !theirs;
            trade = options;
        }

        /// <summary>A click on a binder card picks it (Select mode) only in
        /// one's own binder with the options shown; every other click opens
        /// the card.</summary>
        internal static bool ClickPicks(bool selecting, bool options, bool theirs)
        {
            return selecting && options && !theirs;
        }

        /// <summary>Hiding the options ends Select mode and drops an armed
        /// Discard or Dupes, so no hidden state acts on a click; showing them
        /// keeps what stands.</summary>
        internal static bool KeepsHiddenState(bool optionsAfter)
        {
            return optionsAfter;
        }

        /// <summary>The binder card's layout, in pixels: the tile, its frame's
        /// padding, the card's own inner padding and the button row's height.
        /// None of them depends on the view: the button row keeps its height
        /// with its buttons hidden and the frame keeps its padding with its
        /// colour gone, so a card stands at the same place and size in both
        /// views.</summary>
        internal struct TileBox
        {
            internal float W, H, FramePad, InnerPadX, InnerPadY, RowH;
            internal float FaceH { get { return H - 2f * FramePad - 2f * InnerPadY - RowH - 1f; } }
            internal float FaceW { get { return W - 2f * FramePad - 2f * InnerPadX; } }
        }

        internal const float TileW = 236f, TileH = 330f, FramePad = 3f, InnerPadX = 6f, InnerPadY = 4f, RowH = 22f;

        internal static TileBox Box(bool options)
        {
            return new TileBox { W = TileW, H = TileH, FramePad = FramePad, InnerPadX = InnerPadX, InnerPadY = InnerPadY, RowH = RowH };
        }

        /// <summary>The frame's alpha: the rarity colour's own with the options
        /// shown, none in the clean view (the frame stays, unpainted).</summary>
        internal static float FrameAlpha(bool options, float alpha)
        {
            return options ? alpha : 0f;
        }

        // ── B2: the card search ─────────────────────────────────────────────

        /// <summary>The longest search the box keeps.</summary>
        internal const int QueryMax = 32;

        /// <summary>The search as it is compared: trimmed, at most QueryMax
        /// characters, upper-cased by the invariant culture (case-blind in every
        /// language the catalogue ships). Empty means no narrowing.</summary>
        internal static string NormalizeQuery(string raw)
        {
            if (raw == null) return "";
            string q = raw.Trim();
            if (q.Length > QueryMax) q = q.Substring(0, QueryMax).Trim();
            return q.ToUpperInvariant();
        }

        /// <summary>Whether a card's shown name holds the normalized search.</summary>
        internal static bool NameMatches(string shownName, string normalizedQuery)
        {
            if (string.IsNullOrEmpty(normalizedQuery)) return true;
            if (string.IsNullOrEmpty(shownName)) return false;
            return shownName.ToUpperInvariant().IndexOf(normalizedQuery, StringComparison.Ordinal) >= 0;
        }

        /// <summary>Which cards stay under the search, by index. It reads only
        /// the face (its key and its shown name), and the FIRST card of each
        /// face decides for every copy of it, so the copies of one face always
        /// stay or go together, whatever the others' names read.</summary>
        internal static bool[] Narrow(IList<string> faceKeys, IList<string> shownNames, string rawQuery)
        {
            int n = faceKeys == null ? 0 : faceKeys.Count;
            var keep = new bool[n];
            string q = NormalizeQuery(rawQuery);
            var decided = new Dictionary<string, bool>(StringComparer.Ordinal);
            for (int i = 0; i < n; i++)
            {
                string k = faceKeys[i] ?? "";
                bool v;
                if (!decided.TryGetValue(k, out v))
                {
                    v = NameMatches(shownNames != null && i < shownNames.Count ? shownNames[i] : null, q);
                    decided[k] = v;
                }
                keep[i] = v;
            }
            return keep;
        }

        /// <summary>The page after the search changes: a changed search (as
        /// compared) starts again at the first page; the same one keeps it.</summary>
        internal static int PageAfterQuery(string appliedBefore, string rawNow, int page)
        {
            return string.Equals(NormalizeQuery(appliedBefore), NormalizeQuery(rawNow), StringComparison.Ordinal) ? page : 0;
        }

        // ── B3: the player search's clock ───────────────────────────────────

        /// <summary>The fewest characters the player search asks for, and how
        /// long typing must rest before it asks.</summary>
        internal const int PlayerQueryMin = 2;
        internal const float PlayerQueryRest = 0.4f;

        /// <summary>The player search's clock: it asks once typing has rested
        /// PlayerQueryRest seconds on a text of at least PlayerQueryMin
        /// characters (trimmed) that it has not asked already, so keys typed closer than the rest
        /// ask once (keys typed slower each ask, L5 FIX 1); each ask takes a serial, and an answer is shown only when it is
        /// the answer to the LATEST ask, so an older answer never replaces a
        /// newer one. A text shorter than the minimum shows nothing and forgets
        /// the last ask, so typing the same text again asks again.</summary>
        internal sealed class SearchClock
        {
            private string typed = "";
            private float typedAt;
            private string asked;
            private int serial, shown;

            internal string Typed { get { return typed; } }
            internal int LastSerial { get { return serial; } }
            internal int ShownSerial { get { return shown; } }

            /// <summary>The field's text this frame; only a change restarts the rest.</summary>
            internal void Type(string text, float now)
            {
                text = text ?? "";
                if (text == typed) return;
                typed = text;
                typedAt = now;
                if (text.Trim().Length < PlayerQueryMin) { asked = null; shown = serial; }
            }

            /// <summary>Whether the results stand: the text is long enough and
            /// an answer to its latest ask has been shown.</summary>
            internal bool ResultsStand { get { return typed.Trim().Length >= PlayerQueryMin && shown == serial && serial > 0 && asked != null; } }

            /// <summary>True once per rested, new text: the caller asks the
            /// server with `query` and hands the answer back with `ask`.</summary>
            internal bool Due(float now, out string query, out int ask)
            {
                query = null; ask = 0;
                string q = typed.Trim();
                if (q.Length < PlayerQueryMin) return false;
                if (now - typedAt < PlayerQueryRest) return false;
                if (asked != null && string.Equals(asked, q, StringComparison.Ordinal)) return false;
                asked = q;
                serial++;
                query = q; ask = serial;
                return true;
            }

            /// <summary>Whether the answer to `ask` may be shown.</summary>
            internal bool Accept(int ask)
            {
                if (ask != serial || ask <= shown) return false;
                shown = ask;
                return true;
            }
        }

        // ── ADD2 E3/E4: the tray and the binder page ─────────────────────────

        internal enum TrayView { Hidden, Full, Waiting }

        /// <summary>The tray belongs to ONE other player (`to`, once a card of
        /// theirs is in it). Under one's own binder or that player's binder it
        /// stands whole; under a THIRD player's binder it never stands: it
        /// folds to one line that names whose proposal it is and asks (back to
        /// that player's binder, or Cancel). Nothing in it is dropped by a
        /// change of view.</summary>
        internal static TrayView TrayViewOf(bool composing, int give, int get, string to, string viewed)
        {
            if (!composing || !TrayShows(give, get)) return TrayView.Hidden;
            if (viewed != null && !string.IsNullOrEmpty(to) && !string.Equals(viewed, to, StringComparison.Ordinal)) return TrayView.Waiting;
            return TrayView.Full;
        }

        /// <summary>The rows of cards a binder page draws: while the tray
        /// stands, one row, so no card stands half under it.</summary>
        internal static int PageRows(int rows, TrayView tray)
        {
            return tray == TrayView.Hidden ? rows : 1;
        }

        /// <summary>The page that keeps the first card shown when the page
        /// size changes (the tray opening or closing).</summary>
        internal static int PageKeepingFirst(int page, int perBefore, int perNow)
        {
            if (page <= 0 || perBefore <= 0 || perNow <= 0) return 0;
            return page * perBefore / perNow;
        }

        /// <summary>A side of a tray or a trade row draws `perPage` small cards
        /// at a time; a side holding more pages through them (the side's bound
        /// is the server's, never a number here: up to 15 a side by Sid's word
        /// of 2026-11-25). The first card shown: a page start inside the side,
        /// 0 when the side fits or the offset fell outside it.</summary>
        internal static int SideOffset(int count, int perPage, int offset)
        {
            if (perPage <= 0 || count <= perPage || offset < 0 || offset >= count) return 0;
            return offset - offset % perPage;
        }

        /// <summary>The page after this one; after the last, the first again.</summary>
        internal static int SideNext(int held, int perPage, int offset)
        {
            if (perPage <= 0 || held <= perPage) return 0;
            int o = SideOffset(held, perPage, offset) + perPage;
            return o >= held ? 0 : o;
        }

        /// <summary>The pager's label: "4-6/15 >" (numbers only, nothing to
        /// translate), empty when the side fits.</summary>
        internal static string SideLabel(int count, int perPage, int offset)
        {
            if (perPage <= 0 || count <= perPage) return "";
            int o = SideOffset(count, perPage, offset);
            return (o + 1) + "-" + Math.Min(count, o + perPage) + "/" + count + " >";
        }

        /// <summary>Whether a player search row's id is a Steam id: digits alone
        /// (the route answers a deleted account under another id form, and the
        /// binder's match list shows no such row).</summary>
        internal static bool IsSteamId(string id)
        {
            if (string.IsNullOrEmpty(id)) return false;
            foreach (char c in id) if (c < '0' || c > '9') return false;
            return true;
        }

        /// <summary>What another player's binder read answered, as the line it
        /// shows: "not_found" for an unknown or deleted player (the route
        /// answers 404), "private" for a binder its holder keeps private (403
        /// private), else the trade code the client already words.</summary>
        internal static string ViewedError(string resp, string code)
        {
            if (resp != null && resp.StartsWith("HTTP 404", StringComparison.Ordinal)) return "not_found";
            if (code == "private") return "private";
            return string.IsNullOrEmpty(code) ? "http" : code;
        }

        // ── B4: the tray's one other player ─────────────────────────────────

        internal enum TrayStep { Add, Remove, SetPlayerAndAdd, RefusedOtherPlayer, RefusedSelf }

        /// <summary>What a Trade press does to the tray. `owner` is the card's
        /// holder (null: one's own card), `to` the tray's player (null: none
        /// yet), `theirHeld` how many of the tray's player's cards it holds,
        /// `inTray` whether this card is in it already (a second press takes it
        /// out). The first card of another player makes that player the tray's
        /// player; while the tray holds a card of one player, a card of another
        /// changes nothing (the caller says why in one line); with none of the
        /// player's cards held, another player's card makes them the player.</summary>
        internal static TrayStep Tray(string owner, string to, int theirHeld, bool inTray, string self)
        {
            if (inTray) return TrayStep.Remove;
            if (owner == null) return TrayStep.Add;
            if (self != null && string.Equals(owner, self, StringComparison.Ordinal)) return TrayStep.RefusedSelf;
            if (to == null) return TrayStep.SetPlayerAndAdd;
            if (string.Equals(owner, to, StringComparison.Ordinal)) return TrayStep.Add;
            return theirHeld > 0 ? TrayStep.RefusedOtherPlayer : TrayStep.SetPlayerAndAdd;
        }

        /// <summary>Whether the tray stands: it holds a card on either side.</summary>
        internal static bool TrayShows(int give, int get) { return give > 0 || get > 0; }

        /// <summary>Whether Send may go: a card on each side and a player (a
        /// card of theirs implies one; own cards alone wait for one).</summary>
        internal static bool TrayMaySend(int give, int get, string to) { return give > 0 && get > 0 && !string.IsNullOrEmpty(to); }

        /// <summary>The page count of a narrowed list of n cards.</summary>
        internal static int Pages(int n, int perPage)
        {
            return Math.Max(1, (n + perPage - 1) / perPage);
        }

        // ── T2-1 (ADD2 D1): the confirm view before Send and Accept ─────────

        /// <summary>A rectangle on the overlay canvas, measured from the
        /// canvas's top-left corner with y growing downwards.</summary>
        internal struct Box4
        {
            internal float X, Y, W, H;
            internal Box4(float x, float y, float w, float h) { X = x; Y = y; W = w; H = h; }
            internal float Right { get { return X + W; } }
            internal float Bottom { get { return Y + H; } }
            /// <summary>Whole inside `o` (edges may touch).</summary>
            internal bool Inside(Box4 o) { return W > 0f && H > 0f && X >= o.X - 0.01f && Y >= o.Y - 0.01f && Right <= o.Right + 0.01f && Bottom <= o.Bottom + 0.01f; }
            /// <summary>The two share area (touching edges share none).</summary>
            internal bool Overlaps(Box4 o) { return X < o.Right - 0.01f && o.X < Right - 0.01f && Y < o.Bottom - 0.01f && o.Y < Bottom - 0.01f; }
            public override string ToString() { return Math.Round(X) + "," + Math.Round(Y) + "," + Math.Round(W) + "x" + Math.Round(H); }
        }

        /// <summary>Where the confirm view draws each of its parts.</summary>
        internal sealed class ConfirmGeometry
        {
            internal Box4 View, Title, Name, GiveHead, GetHead, GiveGold, GetGold, Status, Yes, Back;
            internal Box4[] Give = new Box4[0], Get = new Box4[0];
            internal int Cols, Rows;
            internal float CardW, CardH;
        }

        internal const float ConfirmMargin = 24f, ConfirmPad = 18f, ConfirmGap = 8f, ConfirmSideGap = 36f;
        internal const float ConfirmLineH = 28f, ConfirmBtnH = 40f, ConfirmCardMaxW = 220f;
        /// <summary>A card face's width over its height (750 x 1050, the
        /// tile's and the small card's 5:7).</summary>
        internal const float CardAspect = 5f / 7f;

        /// <summary>The overlay canvas's height in its own units: the canvas is
        /// width-matched to a 1920-wide reference (lesson 199), so 1920 x 1080
        /// and 2560 x 1440 both give 1920 x 1080, and a wider window gives
        /// fewer rows of units.</summary>
        internal static float CanvasHeight(float screenW, float screenH, float refW)
        {
            return screenW > 0f ? refW * screenH / screenW : 0f;
        }

        /// <summary>The confirm view's layout for `give` and `get` cards on a
        /// canvas of canvasW x canvasH units: every card of both sides at
        /// once, whole, with no pager and no scroll. The view fills the canvas
        /// less a margin; the title, the other player's line, each side's head
        /// (its count in digits) and ONE spare line under each head (the gold
        /// line of the client's trade turn, empty now) stand above the cards;
        /// a status line and the two buttons (Back at the left, the yes button
        /// at the right) stand below them. Both sides draw one grid: the
        /// number of columns that gives the largest card for the longer side
        /// (at most ConfirmCardMaxW wide), the card keeping CardAspect.
        /// yesW and backW are the buttons' widths as measured (each holds the
        /// longest form of its labels).</summary>
        internal static ConfirmGeometry ConfirmLayout(int give, int get, float canvasW, float canvasH, float yesW, float backW)
        {
            var g = new ConfirmGeometry();
            give = Math.Max(0, give); get = Math.Max(0, get);
            g.View = new Box4(ConfirmMargin, ConfirmMargin, Math.Max(0f, canvasW - 2f * ConfirmMargin), Math.Max(0f, canvasH - 2f * ConfirmMargin));
            float x0 = g.View.X + ConfirmPad, inner = g.View.W - 2f * ConfirmPad, y = g.View.Y + ConfirmPad;
            g.Title = new Box4(x0, y, inner, ConfirmLineH); y += ConfirmLineH + 2f;
            g.Name = new Box4(x0, y, inner, ConfirmLineH); y += ConfirmLineH + 10f;
            float sideW = Math.Max(0f, (inner - ConfirmSideGap) / 2f);
            float gx = x0, tx = x0 + sideW + ConfirmSideGap;
            g.GiveHead = new Box4(gx, y, sideW, ConfirmLineH); g.GetHead = new Box4(tx, y, sideW, ConfirmLineH); y += ConfirmLineH + 2f;
            g.GiveGold = new Box4(gx, y, sideW, ConfirmLineH); g.GetGold = new Box4(tx, y, sideW, ConfirmLineH); y += ConfirmLineH + 8f;
            float btnY = g.View.Bottom - ConfirmPad - ConfirmBtnH;
            yesW = Math.Min(Math.Max(yesW, 1f), inner / 2f - 8f); backW = Math.Min(Math.Max(backW, 1f), inner / 2f - 8f);
            g.Back = new Box4(x0, btnY, backW, ConfirmBtnH);
            g.Yes = new Box4(g.View.Right - ConfirmPad - yesW, btnY, yesW, ConfirmBtnH);
            g.Status = new Box4(x0, btnY - 8f - ConfirmLineH, inner, ConfirmLineH);
            float areaTop = y, areaH = Math.Max(0f, g.Status.Y - 8f - areaTop);
            int n = Math.Max(1, Math.Max(give, get));
            float best = 0f; int bestC = 1;
            for (int c = 1; c <= n; c++)
            {
                int r = (n + c - 1) / c;
                float byW = (sideW - (c - 1) * ConfirmGap) / c;
                float byH = (areaH - (r - 1) * ConfirmGap) / r * CardAspect;
                float w = Math.Min(Math.Min(byW, byH), ConfirmCardMaxW);
                if (w > best + 0.01f) { best = w; bestC = c; }
            }
            g.Cols = bestC; g.Rows = (n + bestC - 1) / bestC;
            g.CardW = (float)Math.Floor(Math.Max(0f, best));
            g.CardH = (float)Math.Floor(g.CardW / CardAspect);
            float gridW = g.Cols * g.CardW + (g.Cols - 1) * ConfirmGap;
            g.Give = Grid(give, gx + (sideW - gridW) / 2f, areaTop, g);
            g.Get = Grid(get, tx + (sideW - gridW) / 2f, areaTop, g);
            return g;
        }

        private static Box4[] Grid(int count, float left, float top, ConfirmGeometry g)
        {
            var cells = new Box4[count];
            for (int i = 0; i < count; i++)
            {
                int col = i % g.Cols, row = i / g.Cols;
                cells[i] = new Box4(left + col * (g.CardW + ConfirmGap), top + row * (g.CardH + ConfirmGap), g.CardW, g.CardH);
            }
            return cells;
        }

        /// <summary>Every card of both sides stands whole inside the view, no
        /// card over another or over any other part of the view, and every
        /// part inside the view: what "drawn" means for a card of the confirm
        /// view (the yes button acts only on cards drawn so).</summary>
        internal static bool ConfirmWhole(ConfirmGeometry g, float canvasW, float canvasH)
        {
            if (g == null || g.CardW <= 0f || g.CardH <= 0f) return false;
            var canvas = new Box4(0f, 0f, canvasW, canvasH);
            if (!g.View.Inside(canvas)) return false;
            var parts = new List<Box4> { g.Title, g.Name, g.GiveHead, g.GetHead, g.GiveGold, g.GetGold, g.Status, g.Yes, g.Back };
            parts.AddRange(g.Give); parts.AddRange(g.Get);
            for (int i = 0; i < parts.Count; i++)
            {
                if (!parts[i].Inside(g.View)) return false;
                for (int k = i + 1; k < parts.Count; k++) if (parts[i].Overlaps(parts[k])) return false;
            }
            return true;
        }

        internal enum ConfirmKind { None, Send, Accept }

        /// <summary>Whether the confirm view's yes may reach the send call or
        /// the accept call: a view is open for this kind, it drew the terms
        /// asked now (its key is the key now: the proposal's terms for Send,
        /// the trade and its digest for Accept), each side holds a card, and
        /// the cards the view drew are exactly the cards of each side. Beside
        /// the view's yes, only a busy answer's retry of the same terms (RetryLater) reaches either call (L5, FIX 1).</summary>
        internal static bool ConfirmMayAct(ConfirmKind open, ConfirmKind asked, string drawnKey, string keyNow,
                                           IList<string> give, IList<string> get, IList<string> drawnGive, IList<string> drawnGet)
        {
            if (open == ConfirmKind.None || open != asked) return false;
            if (string.IsNullOrEmpty(drawnKey) || !string.Equals(drawnKey, keyNow, StringComparison.Ordinal)) return false;
            if (give == null || get == null || give.Count == 0 || get.Count == 0) return false;
            return SameIds(give, drawnGive) && SameIds(get, drawnGet);
        }

        /// <summary>The same ids, the same number of times each, in any order.</summary>
        internal static bool SameIds(IList<string> a, IList<string> b)
        {
            if (a == null || b == null || a.Count != b.Count) return false;
            var x = new List<string>(a); var y = new List<string>(b);
            x.Sort(StringComparer.Ordinal); y.Sort(StringComparer.Ordinal);
            for (int i = 0; i < x.Count; i++) if (!string.Equals(x[i], y[i], StringComparison.Ordinal)) return false;
            return true;
        }

        /// <summary>The key an Accept's confirm view draws: the trade and the
        /// digest of its terms, so a trade whose terms moved under the view
        /// is never accepted from it.</summary>
        internal static string AcceptKey(string tradeId, string digest)
        {
            return string.IsNullOrEmpty(tradeId) ? null : tradeId + "|" + (digest ?? "");
        }

        // ── T2 ADD1 L1: where the large card may offer its card ───────────

        /// <summary>Where a small card stands, which its large card is opened
        /// from. Unknown is a card nobody named: it never offers.</summary>
        internal enum CardFrom { Unknown, Binder, Reveal, Tray, TradeRow, Confirm }

        /// <summary>Whether the large card shows "Offer in a trade": only for
        /// one's own card opened from one's own binder or from the reveal
        /// strip, and never inside a trade view (the Trades sub tab, the
        /// confirm view). A card opened from the tray, a trade row or the
        /// confirm view, of either side, is only viewed. Whether the card is
        /// one's own, live and free to offer is OfferAllowed's, after this.</summary>
        internal static bool CardOffers(CardFrom from, bool theirs, bool tradeView)
        {
            if (theirs || tradeView) return false;
            return from == CardFrom.Binder || from == CardFrom.Reveal;
        }

        // ── T2-4 (ADD2 E1): both rows of the binder whole at 1920 x 1080 ───

        /// <summary>The binder card's box fitted to the height its page has
        /// for `rows` rows (rows apart by `spacing`, `pad` above and below):
        /// the box shrinks with its shape kept (TileW over TileH), never grows,
        /// and is used only when it keeps at least `keep` of the full height
        /// (0.95: at most 5 per cent smaller); otherwise the full box stands
        /// and the page scrolls, as in 1.41.0. `fits` says which.</summary>
        internal static void FitTile(float viewportH, int rows, float spacing, float pad, float keep, out float w, out float h, out bool fits)
        {
            w = TileW; h = TileH; fits = false;
            if (rows <= 0 || viewportH <= 0f) return;
            float avail = (float)Math.Floor((viewportH - 2f * pad - (rows - 1) * spacing) / rows);
            if (avail >= TileH) { fits = true; return; }
            if (avail < TileH * keep) return;
            h = avail; w = (float)Math.Floor(TileW * avail / TileH); fits = true;
        }
    }
}

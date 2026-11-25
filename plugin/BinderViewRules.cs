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
        /// characters (trimmed) that it has not asked already, never on every
        /// key; each ask takes a serial, and an answer is shown only when it is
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
        internal static int SideNext(int count, int perPage, int offset)
        {
            if (perPage <= 0 || count <= perPage) return 0;
            int o = SideOffset(count, perPage, offset) + perPage;
            return o >= count ? 0 : o;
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
    }
}

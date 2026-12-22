using System;
using System.Collections;
using System.Collections.Generic;
using System.Text;

namespace CompetitiveRounds
{
    /// <summary>
    /// SHOP-REDESIGN-1 (Sid's ask 13 of 4 Nov 2026): the shop's decisions, kept
    /// free of Unity, Photon, BepInEx and I18n so they run under a plain
    /// compiler. From the raw items, the category, the artist set, the search
    /// text and the player's state it makes a PLAN (per section, the ordered
    /// cards with each card's state), and from two plans the DIFFERENCE the page
    /// applies: only a card whose place or state changed is painted again
    /// (bar B2). NativeUI hands it plain values and acts on what comes back;
    /// the harness's half of this partial class
    /// (tools/client-rules-harness/ShopRulesSelfTest.cs, suite "shop")
    /// EXECUTES it, so the rules are run rather than asserted about as source
    /// text (#391).
    /// </summary>
    internal static partial class ShopRules
    {
        // ── The categories (SHOP_TAB_NAMES' order) and the sections ─────────

        internal const int CatAll = 0, CatCosmetics = 1, CatNameStyles = 2, CatMaps = 3, CatTitles = 4,
                           CatTrails = 5, CatBody = 6, CatCursor = 7, CatEffects = 8, CatOther = 9, CatDances = 10;

        /// <summary>The sections in render order (the tab order, v1.32 item 9).
        /// The Titles section is two grids: the titles that cost nothing, then
        /// the title ladders' entries (not cards; TitleLaddersUI paints them),
        /// then the titles for gold.</summary>
        internal enum Sec { Faces, Nametags, Colors, TitlesFree, TitlesPaid, Trails, Dances, PColors, Cursors, Effects, Others }
        internal const int SectionCount = 11;

        /// <summary>The artist picker's "New" choice: a control character, so an
        /// artist who calls himself New cannot take it (Aug 7 item 10).</summary>
        internal const string NewFilter = "\u0001new";
        /// <summary>The artist picker's "All", the one-click way back to every
        /// artist: a control character like New, and never kept among the ticks (a
        /// pick of it clears them).</summary>
        internal const string AllFilter = "\u0001all";
        /// <summary>The artist name of a cosmetic with no credited artist.</summary>
        internal const string HouseArtist = "House";
        /// <summary>The search waits this long after the last key before it
        /// makes a plan (bar B2: one key, at most one plan).</summary>
        internal const float SearchSettleSeconds = 0.25f;
        /// <summary>The most cards the page makes. A plan that wants more logs
        /// the "pool exhausted" warning (#98: no silent cap); cards are made
        /// when first needed, so the cap is a guard, not a pre-build. Only items
        /// that the player wears may take the page past it (Diff.Room).</summary>
        internal const int CardCap = 400;
        /// <summary>The longest search text kept.</summary>
        internal const int SearchMax = 40;

        /// <summary>One shop item as the rules read it. NativeUI fills it from
        /// ApiClient.ShopItemData; VanillaStyled and NametagRank carry the two
        /// sort keys that live in Unity-side classes.</summary>
        internal sealed class Item
        {
            public long Id;
            public string Sku, Kind, Name, Description, Rarity, PreviewColor, ArtistName;
            public int Price, StockLimit, StockSold;
            public bool Owned;
            /// <summary>Colors: a preset that reproduces a vanilla art (CustomMapColors.IsVanillaStyled).</summary>
            public bool VanillaStyled;
            /// <summary>Nametags: 0 stackable, 1 colour, 2 neon, 3 glow, 4 size, 5 font (RefreshShop's old rank).</summary>
            public int NametagRank;
            /// <summary>The caller's own row (ApiClient.ShopItemData), untouched here.</summary>
            public object Source;
        }

        /// <summary>Everything a plan is made from.</summary>
        internal sealed class PlanInput
        {
            public List<Item> Items;
            public int Category;
            /// <summary>The artist names ticked in the picker (NewFilter included).</summary>
            public ICollection<string> Artists;
            /// <summary>The face skus of the newest cosmetics answer.</summary>
            public ICollection<string> NewestFaceSkus;
            /// <summary>The SETTLED search text (never the text being typed).</summary>
            public string Search;
            /// <summary>The title skus the ladder entries hold while they show (TitleLaddersUI.PlanShopSection).</summary>
            public ICollection<string> LadderFolded;
            /// <summary>How many ladder entries the Titles section carries (TitleLaddersUI.ShopSectionRows).</summary>
            public int LadderRows;
            public int Balance;
            public string SelectedSku;
            /// <summary>What every card's text depends on beyond its item: the language,
            /// the name the nametag previews show, the admin flag, the dance key.</summary>
            public string Generation;
            /// <summary>Whether the stats show the item equipped (NativeUI.ShopItemActive).</summary>
            public Func<Item, bool> Active;
            /// <summary>Whether the item's preview runs (trail, effect, dance).</summary>
            public Func<Item, bool> Previewing;
            /// <summary>Whether the item's picture is in hand (a face's art arrives late).</summary>
            public Func<Item, bool> ArtReady;
            /// <summary>The words a player sees for the item, searched beside the raw
            /// name, description, artist and sku (the translated name and text).</summary>
            public Func<Item, string> ShownText;
            /// <summary>What the player wears now; null: nothing.</summary>
            public Worn Worn;
            /// <summary>Asked once, with the artist names that the plan keeps: the plan whose
            /// order this one keeps, because a press was made in this view (PinHold); null:
            /// what is worn leads.</summary>
            public Func<ICollection<string>, Plan> Painted;
        }

        /// <summary>One card of a plan: the item, its key (kind and sku) and its
        /// state, the signature of everything the card shows.</summary>
        internal sealed class Card
        {
            public Item It;
            public string Key;
            public string State;
            /// <summary>The player wears the item: the card always has a place, past the cap
            /// if it needs one.</summary>
            public bool Worn;
            /// <summary>The card stands whatever the filters say: the item is worn, or it was
            /// in a plan since a press took the order, the painted one included (PinHold).</summary>
            public bool Pinned;
            /// <summary>The card has a place in the pool (Places).</summary>
            public bool Placed;
        }

        internal sealed class Section
        {
            public Sec Id;
            public bool Shown;
            public readonly List<Card> Cards = new List<Card>();
        }

        internal sealed class Plan
        {
            public readonly Section[] Sections = new Section[SectionCount];
            /// <summary>The Titles header stands (a title card or a ladder entry).</summary>
            public bool TitlesHeader;
            public bool LaddersShown;
            public bool ArtistPickerShown;
            /// <summary>The picker's roster: credited names sorted, House last.</summary>
            public readonly List<string> ArtistRoster = new List<string>();
            /// <summary>The ticked names after the roster and the result were checked.</summary>
            public readonly List<string> ArtistsKept = new List<string>();
            /// <summary>The one equip line at the top (bar T4): while character cosmetics show.</summary>
            public bool EquipHintShown;
            public int Total;

            public Plan()
            {
                for (int i = 0; i < SectionCount; i++) Sections[i] = new Section { Id = (Sec)i };
            }
            public Section this[Sec s] { get { return Sections[(int)s]; } }
        }

        /// <summary>One thing the page does to a card slot: bind slot Index of the
        /// section to Card, or release the slot (Card null).</summary>
        internal struct Op
        {
            public Sec Section;
            public int Index;
            public Card Card;
        }

        internal sealed class Diff
        {
            public readonly List<Op> Ops = new List<Op>();
            /// <summary>Whether each section's grid (and header) stands after the diff.</summary>
            public readonly bool[] Shown = new bool[SectionCount];
            /// <summary>What the page holds after the ops: a shown section holds the new
            /// plan's cards; a hidden one keeps the cards it was last painted with.</summary>
            public Plan Applied;
            public int Binds { get { int n = 0; foreach (var o in Ops) if (o.Card != null) n++; return n; } }
            public int Releases { get { int n = 0; foreach (var o in Ops) if (o.Card == null) n++; return n; } }
            /// <summary>Shop fix 8 (HIGH 2): the cards handed from one section's slot
            /// list to another's, taken from the giver's end, applied in order before
            /// the ops. Empty without a pool.</summary>
            public readonly List<Move> Moves = new List<Move>();
            /// <summary>Each section's slot count after the moves and the ops; null
            /// without a pool.</summary>
            public int[] Slots;
            /// <summary>The shown cards that got no slot: only a visible plan over
            /// the cap has any, and the page says so on the screen and in the log.
            /// No worn card is ever among them.</summary>
            public int Unslotted;
            /// <summary>How many cards may exist on the page: the cap, or the worn
            /// cards of the shown sections when they are more. 0 without a pool.</summary>
            public int Room;
        }

        /// <summary>Shop fix 8 (HIGH 2): Count cards leave the end of From's slot
        /// list for the end of To's.</summary>
        internal struct Move
        {
            public Sec From;
            public Sec To;
            public int Count;
        }

        // ── The plan ────────────────────────────────────────────────────────

        /// <summary>Which section an item kind belongs to; -1 drops it. A music
        /// row is dropped, never bucketed (the albums were withdrawn; bug #55's
        /// catch-all must not put one under Titles). An unknown kind is a title,
        /// as before. Titles are split by price later.</summary>
        internal static int SectionOfKind(string kind)
        {
            switch (kind ?? "")
            {
                case "trail": return (int)Sec.Trails;
                case "color": return (int)Sec.Colors;
                case "nametag": return (int)Sec.Nametags;
                case "player_color": return (int)Sec.PColors;
                case "cursor_color": return (int)Sec.Cursors;
                case "player_effect": return (int)Sec.Effects;
                case "face": return (int)Sec.Faces;
                case "dance": return (int)Sec.Dances;
                case "music_album": return -1;
                case "utility": return (int)Sec.Others;
                default: return (int)Sec.TitlesFree;
            }
        }

        /// <summary>The category that keeps a section (All keeps every one).</summary>
        internal static int CategoryOf(Sec s)
        {
            switch (s)
            {
                case Sec.Faces: return CatCosmetics;
                case Sec.Nametags: return CatNameStyles;
                case Sec.Colors: return CatMaps;
                case Sec.TitlesFree: case Sec.TitlesPaid: return CatTitles;
                case Sec.Trails: return CatTrails;
                case Sec.Dances: return CatDances;
                case Sec.PColors: return CatBody;
                case Sec.Cursors: return CatCursor;
                case Sec.Effects: return CatEffects;
                default: return CatOther;
            }
        }

        /// <summary>The search over an item: name, description, artist and sku, and
        /// the words the player sees, case ignored. An empty search keeps all.</summary>
        internal static bool Matches(Item it, string q, Func<Item, string> shownText)
        {
            q = (q ?? "").Trim();
            if (q.Length == 0) return true;
            if (Has(it.Name, q) || Has(it.Description, q) || Has(it.ArtistName, q) || Has(it.Sku, q)) return true;
            if (shownText != null)
            {
                string w = null;
                try { w = shownText(it); } catch { }
                if (Has(w, q)) return true;
            }
            return false;
        }
        private static bool Has(string s, string q) { return !string.IsNullOrEmpty(s) && s.IndexOf(q, StringComparison.OrdinalIgnoreCase) >= 0; }

        /// <summary>The search text as kept: at most SearchMax characters, no line breaks.</summary>
        internal static string CleanSearch(string s)
        {
            s = (s ?? "").Replace("\r", "").Replace("\n", "");
            return s.Length > SearchMax ? s.Substring(0, SearchMax) : s;
        }

        internal static string ArtistOf(Item it) { return string.IsNullOrEmpty(it.ArtistName) ? HouseArtist : it.ArtistName; }

        /// <summary>The order inside a section, as RefreshShop had it: cheapest first;
        /// colors vanilla presets first, then price, then name; nametags by their
        /// rank, then price, then name. Stable: equal items keep the order they
        /// came in, so a search that removes one card never reorders the rest.</summary>
        internal static int Compare(Sec s, Item a, Item b)
        {
            if (s == Sec.Colors)
            {
                if (a.VanillaStyled != b.VanillaStyled) return a.VanillaStyled ? -1 : 1;
                int p = a.Price.CompareTo(b.Price);
                if (p != 0) return p;
                return string.Compare(a.Name, b.Name, StringComparison.OrdinalIgnoreCase);
            }
            if (s == Sec.Nametags)
            {
                int r = a.NametagRank.CompareTo(b.NametagRank);
                if (r != 0) return r;
                int p = a.Price.CompareTo(b.Price);
                if (p != 0) return p;
                return string.Compare(a.Name, b.Name, StringComparison.OrdinalIgnoreCase);
            }
            return a.Price.CompareTo(b.Price);
        }

        private static List<Item> StableSort(Sec s, List<Item> items)
        {
            var idx = new List<KeyValuePair<int, Item>>(items.Count);
            for (int i = 0; i < items.Count; i++) idx.Add(new KeyValuePair<int, Item>(i, items[i]));
            idx.Sort((x, y) => { int c = Compare(s, x.Value, y.Value); return c != 0 ? c : x.Key.CompareTo(y.Key); });
            var outp = new List<Item>(items.Count);
            foreach (var kv in idx) outp.Add(kv.Value);
            return outp;
        }

        /// <summary>A card's key: its kind and sku.</summary>
        internal static string KeyOf(Item it) { return (it.Kind ?? "") + ":" + (it.Sku ?? ""); }

        /// <summary>A card's state: everything the card shows, so two equal states
        /// paint the same card. The item's own fields, whether it is owned,
        /// affordable, equipped, selected, previewing, whether its picture is in
        /// hand, and the generation (language, preview name, admin, dance key).</summary>
        internal static string StateOf(Item it, PlanInput inp)
        {
            bool afford = inp.Balance >= it.Price;
            bool active = Ask(inp.Active, it), prev = Ask(inp.Previewing, it), art = Ask(inp.ArtReady, it);
            bool sel = !string.IsNullOrEmpty(inp.SelectedSku) && inp.SelectedSku == it.Sku;
            var sb = new StringBuilder(96);
            sb.Append(it.Id).Append('|').Append(it.Name).Append('|').Append(it.Description).Append('|')
              .Append(it.Price).Append('|').Append(it.Rarity).Append('|').Append(it.PreviewColor).Append('|')
              .Append(it.ArtistName).Append('|').Append(it.StockLimit).Append('|').Append(it.StockSold).Append('|')
              .Append(it.Owned ? '1' : '0').Append(afford ? '1' : '0').Append(active ? '1' : '0')
              .Append(sel ? '1' : '0').Append(prev ? '1' : '0').Append(art ? '1' : '0').Append('|')
              .Append(inp.Generation);
            return sb.ToString();
        }
        private static bool Ask(Func<Item, bool> f, Item it) { if (f == null) return false; try { return f(it); } catch { return false; } }

        // ── What the player wears (shop fix 9, rules 2, 10 and 11) ──────────

        /// <summary>What the player wears, as the page knows it now. Owning an
        /// item, its preview, the selected card and Hide Gold say nothing here.</summary>
        internal sealed class Worn
        {
            internal string TitleSku, TitleName;   // the name serves only an answer that carries no sku
            internal string Trail, PlayerColor, CursorColor, PlayerEffect;
            internal ICollection<string> MapColors, Nametags;   // several at once
            internal ICollection<string> Faces;   // the skus of the selected face parts (WornFaces)
        }

        /// <summary>Shop fix 9 (rules 1 and 2): a press on the page moves no card. What the
        /// player wears leads its section, and the free titles that they own lead the others,
        /// so an equip or a purchase would take the pressed card away and put another one
        /// under the pointer, and a second press there could buy that one. From a press on,
        /// every card keeps the place where it stands painted while the page shows the same
        /// view. The next view (a visit, a category, a search, an artist choice, another
        /// player) is ordered anew. A worn item has a card in every view (Build).</summary>
        internal sealed class PinHold
        {
            private string view;
            private bool pressed;

            /// <summary>The plan whose order the next one keeps (PlanInput.Painted): the one
            /// that the page holds as painted, after a press in this view; null without one.</summary>
            internal Plan Order(string now, Plan held)
            {
                if (view != now) pressed = false;
                view = now;
                return pressed ? held : null;
            }

            /// <summary>An accepted press is about to change what is worn or owned.</summary>
            internal void Pressed() { pressed = true; }
        }

        /// <summary>Shop fix 9 (rule 2): an equip shows at once. It writes into the stats that
        /// the page holds, each kind of item into fields of its own, before its answer comes.
        /// When it fails, its kind gets back what was confirmed before, if no newer press of
        /// that kind has followed; otherwise the stats are read again. A press of another kind
        /// is never undone.</summary>
        internal sealed class Equips
        {
            private sealed class Press
            {
                internal string Kind;
                internal object Stats;   // that it wrote into; null: none had come
                internal Action Undo;    // gives its kind's fields there back
                internal bool Clean;     // what they held before it was confirmed
                internal bool Sure;      // what they hold after its answer is confirmed
            }

            private readonly Dictionary<int, Press> open = new Dictionary<int, Press>();   // by number, until the answer
            private readonly Dictionary<string, Press> newest = new Dictionary<string, Press>();   // of each kind
            private int last;

            /// <summary>An accepted press that is about to write into these stats. Stats that
            /// came since the kind's last press are confirmed. Returns its number.</summary>
            internal int Pressed(string kind, object stats, Action undo)
            {
                Press p;
                bool clean = !newest.TryGetValue(kind, out p) || p.Sure || !ReferenceEquals(p.Stats, stats);
                open[++last] = newest[kind] = new Press { Kind = kind, Stats = stats, Undo = undo, Clean = clean };
                return last;
            }

            /// <summary>Its answer. True: the page cannot know what is worn, so the stats are to
            /// be read again.</summary>
            internal bool Answered(int press, bool ok)
            {
                Press p;
                if (!open.TryGetValue(press, out p)) return false;
                open.Remove(press);
                bool back = !ok && p.Clean && newest[p.Kind] == p;
                if (back) p.Undo();
                p.Sure = p.Clean && (ok || back);
                return !ok && !back;
            }
        }

        /// <summary>One part of a face: its slot (Eyes, Mouth, Detail as the page
        /// numbers them) and its id there. Sku only for a part of the catalogue.</summary>
        internal struct FacePart
        {
            internal string Sku;
            internal int Slot, Id;
        }

        /// <summary>Whether the player wears the item now; title: the sku of the worn one
        /// (TitleWorn). Dances and utilities are never worn.</summary>
        internal static bool IsWorn(Item it, Worn w, string title)
        {
            if (it == null || w == null || string.IsNullOrEmpty(it.Sku)) return false;
            switch (it.Kind ?? "")
            {
                case "title": return title == it.Sku;
                case "trail": return w.Trail == it.Sku;
                case "color": return w.MapColors != null && w.MapColors.Contains(it.Sku);
                case "nametag": return w.Nametags != null && w.Nametags.Contains(it.Sku);
                case "player_color": return w.PlayerColor == it.Sku;
                case "cursor_color": return w.CursorColor == it.Sku;
                case "player_effect": return w.PlayerEffect == it.Sku;
                case "face": return w.Faces != null && w.Faces.Contains(it.Sku);
                default: return false;
            }
        }

        /// <summary>The sku of the worn title. An answer without one has only its name: then
        /// the one title of the catalogue that carries the name, and none when two do.</summary>
        internal static string TitleWorn(Worn w, IEnumerable<Item> catalogue)
        {
            if (w == null || !string.IsNullOrEmpty(w.TitleSku)) return w == null ? null : w.TitleSku;
            if (string.IsNullOrEmpty(w.TitleName) || catalogue == null) return null;
            string sku = null;
            int named = 0;
            foreach (var t in catalogue)
                if (t != null && t.Kind == "title" && t.Name == w.TitleName) { named++; sku = t.Sku; }
            return named == 1 ? sku : null;
        }

        /// <summary>The skus of the selected face parts: a part of the catalogue is
        /// selected when both its slot and its id are.</summary>
        internal static HashSet<string> WornFaces(IEnumerable<FacePart> selected, IEnumerable<FacePart> parts)
        {
            var skus = new HashSet<string>();
            if (selected == null || parts == null) return skus;
            foreach (var p in parts)
                foreach (var s in selected)
                    if (p.Slot == s.Slot && p.Id == s.Id && !string.IsNullOrEmpty(p.Sku)) skus.Add(p.Sku);
            return skus;
        }

        /// <summary>The plan for one input. Nothing here touches the page. A card stands for
        /// each item that passes the artist choice and the search, and for each one that the
        /// player wears, whatever those say (shop fix 9, rules 2 and 11). What is worn leads
        /// its section. After a press the order is the painted one (PinHold): a card stays at
        /// its place there, whatever is worn or owned now; a worn item that had none leads,
        /// and any other that had none stands last.</summary>
        internal static Plan Build(PlanInput inp)
        {
            var plan = new Plan();
            var lists = new List<Item>[SectionCount];
            for (int i = 0; i < SectionCount; i++) lists[i] = new List<Item>();
            int cat = inp.Category;
            if (inp.Items != null)
                foreach (var it in inp.Items)
                {
                    if (it == null) continue;
                    int s = SectionOfKind(it.Kind);
                    if (s < 0) continue;
                    if (s == (int)Sec.TitlesFree && it.Price > 0) s = (int)Sec.TitlesPaid;
                    if (cat != CatAll && CategoryOf((Sec)s) != cat) continue;
                    lists[s].Add(it);
                }
            string q = (inp.Search ?? "").Trim();

            // The ladders show on All and Titles with no search; while they show,
            // the rungs they hold leave the ordinary list (each rung once).
            plan.LaddersShown = (cat == CatAll || cat == CatTitles) && q.Length == 0;
            if (plan.LaddersShown && inp.LadderFolded != null && inp.LadderFolded.Count > 0)
                foreach (int s in new[] { (int)Sec.TitlesFree, (int)Sec.TitlesPaid })
                    lists[s].RemoveAll(t => t.Sku != null && inp.LadderFolded.Contains(t.Sku));

            // The artist picker: its roster comes from the category's faces before
            // the search, so typing never changes the list it offers.
            var faces = lists[(int)Sec.Faces];
            bool anyCredited = false;
            foreach (var f in faces)
            {
                if (!string.IsNullOrEmpty(f.ArtistName)) anyCredited = true;
                string an = ArtistOf(f);
                if (!plan.ArtistRoster.Contains(an)) plan.ArtistRoster.Add(an);
            }
            plan.ArtistRoster.Sort(StringComparer.OrdinalIgnoreCase);
            if (plan.ArtistRoster.Remove(HouseArtist)) plan.ArtistRoster.Add(HouseArtist);
            plan.ArtistPickerShown = faces.Count > 0 && anyCredited;
            bool newOffered = inp.NewestFaceSkus != null && inp.NewestFaceSkus.Count > 0;
            if (plan.ArtistPickerShown && inp.Artists != null)
                foreach (var a in inp.Artists)
                    if ((a == NewFilter && newOffered) || (a != NewFilter && plan.ArtistRoster.Contains(a)))
                        if (!plan.ArtistsKept.Contains(a)) plan.ArtistsKept.Add(a);
            HashSet<Item> chosen = null;   // the faces that the artist choice keeps; null: every one
            if (plan.ArtistsKept.Count > 0)
            {
                chosen = new HashSet<Item>(faces.FindAll(f => plan.ArtistsKept.Contains(ArtistOf(f))
                    || (plan.ArtistsKept.Contains(NewFilter) && inp.NewestFaceSkus.Contains(f.Sku))));
                // A choice that shows nothing goes back to all (RefreshShop's old rule);
                // a worn face that the choice itself leaves out is nothing shown for it.
                if (chosen.Count == 0) { chosen = null; plan.ArtistsKept.Clear(); }
            }
            Func<Sec, Item, bool> passes = (s, it) =>
                (s != Sec.Faces || chosen == null || chosen.Contains(it)) && Matches(it, q, inp.ShownText);

            // The cards in their order. The ladders took their rungs from the lists above, so
            // a worn rung that its entry shows is no card too. The painted order is asked for
            // the view that the settled choice gives.
            var painted = inp.Painted == null ? null : inp.Painted(plan.ArtistsKept);
            string title = TitleWorn(inp.Worn, inp.Items);
            foreach (var sec in plan.Sections)
            {
                // a section that the painted view hides keeps the cards of an earlier one
                var old = painted != null && painted[sec.Id].Shown ? painted[sec.Id].Cards : new List<Card>();
                var placeOf = new Dictionary<string, int>();
                for (int i = 0; i < old.Count; i++) placeOf[old[i].Key] = i;
                var stood = new Card[old.Count];
                var last = new List<Card>();
                foreach (var it in InOrder(sec.Id, lists[(int)sec.Id]))
                {
                    string key = KeyOf(it);
                    int at = placeOf.ContainsKey(key) ? placeOf[key] : -1;
                    bool worn = IsWorn(it, inp.Worn, title), pinned = worn || (at >= 0 && old[at].Pinned);
                    if (!pinned && !passes(sec.Id, it)) continue;
                    var card = new Card { It = it, Key = key, State = StateOf(it, inp), Worn = worn, Pinned = pinned };
                    if (at >= 0 && stood[at] == null) stood[at] = card;
                    else if (worn) sec.Cards.Add(card);
                    else last.Add(card);
                }
                foreach (var c in stood) if (c != null) sec.Cards.Add(c);
                sec.Cards.AddRange(last);
            }

            // Over the cap: the cards without a place stand at the end of their section, where
            // the notice counts them. One that matches nothing and is no longer worn goes.
            Places(plan, CardCap);
            foreach (var sec in plan.Sections)
            {
                var without = sec.Cards.FindAll(c => !c.Placed && (!c.Pinned || passes(sec.Id, c.It)));
                sec.Cards.RemoveAll(c => !c.Placed);
                sec.Cards.AddRange(without);
                sec.Shown = sec.Cards.Count > 0;
                plan.Total += sec.Cards.Count;
            }
            plan.TitlesHeader = plan[Sec.TitlesFree].Shown || plan[Sec.TitlesPaid].Shown
                                || (plan.LaddersShown && inp.LadderRows > 0);
            plan.EquipHintShown = plan[Sec.Faces].Shown;
            return plan;
        }

        /// <summary>A section's items in its order. The free titles: owned first,
        /// each part in the price order.</summary>
        private static List<Item> InOrder(Sec s, List<Item> items)
        {
            var sorted = StableSort(s, items);
            if (s != Sec.TitlesFree) return sorted;
            var own = sorted.FindAll(t => t.Owned);
            own.AddRange(sorted.FindAll(t => !t.Owned));
            return own;
        }

        // ── The difference ──────────────────────────────────────────────────

        /// <summary>What the page does to go from the plan it holds to the next one.
        /// A shown section binds slot i only where the card at i changed its key
        /// or its state, and releases the slots past its new count. A hidden
        /// section does nothing to its cards and keeps them as painted, so
        /// showing it again costs only what changed meanwhile (a category click
        /// applies only that category's cards).</summary>
        internal static Diff Difference(Plan held, Plan next)
        {
            var d = new Diff { Applied = new Plan() };
            d.Applied.TitlesHeader = next.TitlesHeader;
            d.Applied.LaddersShown = next.LaddersShown;
            d.Applied.ArtistPickerShown = next.ArtistPickerShown;
            d.Applied.ArtistRoster.AddRange(next.ArtistRoster);
            d.Applied.ArtistsKept.AddRange(next.ArtistsKept);
            d.Applied.EquipHintShown = next.EquipHintShown;
            d.Applied.Total = next.Total;
            for (int s = 0; s < SectionCount; s++)
            {
                var nx = next.Sections[s];
                var old = held != null ? held.Sections[s] : null;
                var keep = d.Applied.Sections[s];
                d.Shown[s] = nx.Shown;
                if (!nx.Shown)
                {
                    keep.Shown = false;
                    if (old != null) keep.Cards.AddRange(old.Cards);
                    continue;
                }
                keep.Shown = true;
                keep.Cards.AddRange(nx.Cards);
                int oldCount = old != null ? old.Cards.Count : 0;
                for (int i = 0; i < nx.Cards.Count; i++)
                {
                    var c = nx.Cards[i];
                    if (i < oldCount && old.Cards[i].Key == c.Key && old.Cards[i].State == c.State) continue;
                    d.Ops.Add(new Op { Section = (Sec)s, Index = i, Card = c });
                }
                for (int i = nx.Cards.Count; i < oldCount; i++)
                    d.Ops.Add(new Op { Section = (Sec)s, Index = i, Card = null });
            }
            return d;
        }

        /// <summary>Which cards of a plan have a place in a pool of cap cards (Card.Placed):
        /// every worn one, past the cap if they need it; then, inside it, those that only a
        /// press keeps; then the rest; each of the three in section order. Returns how many
        /// each section has.</summary>
        private static int[] Places(Plan plan, int cap)
        {
            var share = new int[SectionCount];
            int given = 0;
            for (int turn = 0; turn < 3; turn++)
                foreach (var sec in plan.Sections)
                    foreach (var c in sec.Cards)
                    {
                        if ((c.Worn ? 0 : c.Pinned ? 1 : 2) != turn) continue;
                        c.Placed = turn == 0 || given < cap;
                        if (!c.Placed) continue;
                        given++;
                        share[(int)sec.Id]++;
                    }
            return share;
        }

        /// <summary>Shop fix 8 (HIGH 2): the difference over a pool of at most cap
        /// cards, slots holding each section's slot count now. Every card of the
        /// visible plan gets a slot whenever the visible plan fits the cap. Shop
        /// fix 9 (rule 10): when it does not, the worn cards of all shown
        /// sections get their places first, past the cap if they need it (Room),
        /// and what they leave of the cap goes to the other cards (Places);
        /// so a pool that once grew never shows more of those. A section short of
        /// slots takes new cards while the pool has room, then the slots of hidden
        /// sections, then those past a shown section's share (Moves). A section
        /// never holds more cards than its share, so a card that got no slot is
        /// never recorded as painted, and a hidden section that gave slots away
        /// paints those cards again when it shows. Unslotted counts the shown cards
        /// left over.</summary>
        internal static Diff Difference(Plan held, Plan next, int[] slots, int cap)
        {
            var d = Difference(held, next);
            if (slots == null || slots.Length != SectionCount) return d;
            var have = (int[])slots.Clone();
            int total = 0, placed = 0;
            foreach (int n in have) total += n;
            var share = Places(next, cap);
            foreach (int n in share) placed += n;
            d.Room = Math.Max(cap, placed);   // more than the cap: worn cards alone
            for (int s = 0; s < SectionCount; s++)
            {
                int want = share[s] - have[s];
                if (want <= 0) continue;
                int fresh = Math.Min(want, Math.Max(0, d.Room - total));
                have[s] += fresh; total += fresh; want -= fresh;
                // pass 0: hidden sections give their slots; pass 1: shown sections
                // give the slots past their share
                for (int pass = 0; pass < 2 && want > 0; pass++)
                    for (int t = SectionCount - 1; t >= 0 && want > 0; t--)
                    {
                        if (t == s) continue;
                        bool hidden = !next.Sections[t].Shown;
                        int spare = pass == 0 ? (hidden ? have[t] : 0) : (hidden ? 0 : have[t] - share[t]);
                        int take = Math.Min(spare, want);
                        if (take <= 0) continue;
                        d.Moves.Add(new Move { From = (Sec)t, To = (Sec)s, Count = take });
                        have[t] -= take; have[s] += take; want -= take;
                    }
            }
            int unslotted = 0;
            // a card is bound inside its section's share only; a slot that is still there can be released past it
            d.Ops.RemoveAll(o => o.Index >= (o.Card != null ? share : have)[(int)o.Section]);
            for (int s = 0; s < SectionCount; s++)
            {
                var keep = d.Applied.Sections[s];
                bool shown = next.Sections[s].Shown;
                int wanted = keep.Cards.Count, most = shown ? share[s] : have[s];
                if (wanted <= most) continue;
                keep.Cards.RemoveRange(most, wanted - most);
                if (!shown) continue;
                unslotted += wanted - most;
                // the slots past the share that the section keeps: what they showed goes
                int painted = held != null ? held.Sections[s].Cards.Count : 0;
                for (int i = most; i < Math.Min(Math.Min(painted, wanted), have[s]); i++)
                    d.Ops.Add(new Op { Section = (Sec)s, Index = i, Card = null });
            }
            d.Slots = have;
            d.Unslotted = unslotted;
            return d;
        }

        // ── The pool ────────────────────────────────────────────────────────

        /// <summary>The card slots each section holds after a diff: a section's
        /// slots grow to the most cards it ever showed and never shrink; a
        /// released slot is kept for the next bind. Returns the total.</summary>
        internal static int GrowSlots(int[] slots, Diff d)
        {
            foreach (var o in d.Ops)
                if (o.Card != null && o.Index + 1 > slots[(int)o.Section]) slots[(int)o.Section] = o.Index + 1;
            int t = 0;
            foreach (int n in slots) t += n;
            return t;
        }

        // ── The press (bar B5) ──────────────────────────────────────────────

        /// <summary>The binding a card carries for its item: the PoolBinding
        /// identity, first field the sku. A released card carries "".</summary>
        internal static string BindingOf(Item it, bool paintedActive)
        {
            return (it.Sku ?? "") + "|" + it.Id + "|" + (it.Kind ?? "") + "|" + (it.Name ?? "") + "|"
                   + (it.PreviewColor ?? "") + "|" + it.Price + "|" + paintedActive;
        }

        /// <summary>A press on a card acts only when the card is shown and the
        /// binding it carries at the press names the sku the press acts on: a
        /// released card, a hidden one, or one being bound to another item
        /// refuses.</summary>
        internal static bool PressAllowed(bool shown, string binding, string sku)
        {
            if (!shown || string.IsNullOrEmpty(binding) || string.IsNullOrEmpty(sku)) return false;
            int bar = binding.IndexOf('|');
            string bound = bar < 0 ? binding : binding.Substring(0, bar);
            return bound == sku;
        }

        // ── The press's moment (shop fix 9, rules 1, 3 and 12) ──────────────

        /// <summary>The click guard's time (ClickGuard, 0.2 s).</summary>
        internal const float ClickGuardSeconds = 0.2f;
        /// <summary>How long a card must stand still under the pointer before a
        /// press on it counts: 150 ms after the first frame that saw it there, time to
        /// see what the press would act on.</summary>
        internal const int PressDwellMs = 150;
        /// <summary>A place that moved by less than this on the screen stands still:
        /// the tail of a glide, a float's noise.</summary>
        internal const float StillPx = 2f;

        /// <summary>When a card last came to show something else: one object a card.
        /// Every rebind is counted and stamped with its frame and time.</summary>
        internal sealed class BindStamp
        {
            private int frame = -1;
            private float at = -1000f;

            /// <summary>How often the card was bound anew.</summary>
            internal int Binds { get; private set; }

            /// <summary>The card's binding changed in this frame, at this time.</summary>
            internal void Rebound(int frameNow, float now) { Binds++; frame = frameNow; at = now; }

            /// <summary>Whether a call of a button that no release of the pointer made
            /// acts on the card: it is its own press, refused in the frame of the last
            /// rebind and for guard seconds after it. Today that is the broadcast seat's
            /// call alone: the overlay lets no keyboard's or gamepad's Submit through to
            /// the shop's buttons (OVERLAY-NAV-1).</summary>
            internal bool Submits(int frameNow, float now, float guard)
            {
                return frameNow != frame && now - at >= guard;
            }
        }

        /// <summary>What stands under the pointer: a card, how often it was bound
        /// anew, when it was last hidden, which buttons it shows, and its place on
        /// the screen.</summary>
        internal struct Sight
        {
            /// <summary>The card's own object; null: no card.</summary>
            internal object Card;
            internal int Binds, Hidden, Buttons;
            internal float X, Y, W, H;
        }

        /// <summary>A pointer's press on a card counts only when the card has stood
        /// still under the pointer for PressDwellMs after the first frame that saw it.
        /// It asks what the player could see, not what changed it: a new binding, a
        /// hide, a scroll and a change of layout each make another sight, and another
        /// sight starts the time over. Times are milliseconds of unscaled time.</summary>
        internal sealed class PressDwell
        {
            private Sight seen;       // the sight at the start of the dwell
            private int firstFrame;   // the frame that first saw it
            private bool ticking;     // its clock has started
            private long since;       // and when
            private Sight armed;      // the sight of the press that counts; no card: none

            /// <summary>The card of the dwell, or null.</summary>
            internal object Card { get { return seen.Card; } }

            /// <summary>One look a frame. under finds the sight under the pointer and
            /// is called only while the Shop panel is the active one; on any other
            /// page nothing is visited and the dwell ends, with a press that was
            /// armed.</summary>
            internal void Look(bool shopActive, Func<Sight> under, int frame, long now)
            {
                if (!shopActive) { End(); return; }
                Step(under(), frame, now);
            }

            /// <summary>The dwell ends, and a press that was armed with it. The overlay's
            /// teardown says so too: no look runs while the overlay is closed.</summary>
            internal void End()
            {
                seen = default(Sight);
                armed = default(Sight);
                ticking = false;
            }

            /// <summary>The press: hit is what it hits now, not what the last look
            /// saw. True when that sight has stood long enough; a false leaves no
            /// press armed.</summary>
            internal bool Arms(Sight hit, int frame, long now)
            {
                Step(hit, frame, now);
                bool counts = seen.Card != null && Stood(now) >= PressDwellMs;
                armed = counts ? hit : default(Sight);
                return counts;
            }

            /// <summary>The release: true once for an armed press, while its card is
            /// neither bound anew nor hidden since. A scroll or a change of layout
            /// between the two does not cancel: the click gate asks whether the
            /// pointer still stands on the button.</summary>
            internal bool Fires(Sight card)
            {
                bool fires = armed.Card != null && ReferenceEquals(armed.Card, card.Card)
                             && armed.Binds == card.Binds && armed.Hidden == card.Hidden;
                armed = default(Sight);
                return fires;
            }

            /// <summary>How long the sight has stood, in ms; 0 while its clock has
            /// not started.</summary>
            internal long Stood(long now) { return ticking ? now - since : 0L; }

            /// <summary>No card, or a sight other than before, starts the dwell over.
            /// The clock of a new sight waits for a later frame: its picture is out
            /// only when the frame that first saw it ends, so a slow frame right
            /// after a change is no time that the player saw the card.</summary>
            private void Step(Sight hit, int frame, long now)
            {
                if (hit.Card == null || !Same(hit, seen))
                {
                    seen = hit;
                    firstFrame = frame;
                    ticking = false;
                    return;
                }
                if (ticking || frame == firstFrame) return;
                ticking = true;
                since = now;
            }

            /// <summary>The same card, untouched, in its place. The place is compared
            /// with the one at the start of the dwell, so a slow creep adds up.</summary>
            private static bool Same(Sight a, Sight b)
            {
                return ReferenceEquals(a.Card, b.Card) && a.Binds == b.Binds && a.Hidden == b.Hidden
                       && a.Buttons == b.Buttons
                       && Math.Abs(a.X - b.X) < StillPx && Math.Abs(a.Y - b.Y) < StillPx
                       && Math.Abs(a.W - b.W) < StillPx && Math.Abs(a.H - b.H) < StillPx;
            }
        }

        // ── The open picker (shop fix 8, MEDIUM 1; shop fix 9, rules 4, 9 and 13) ─

        /// <summary>The shop's artist filter: the ticked names, what its picker
        /// offers, and what the open picker last painted. A click paints the picker
        /// at once and a refresh follows it; the refresh compares with what stands
        /// painted, so a tick that it keeps is not painted twice, and one that it
        /// takes back leaves the screen. A paint makes every row anew, also the one
        /// under the player's press, so a name that the picker's own search hides
        /// is no reason for one.</summary>
        internal sealed class ArtistFilter
        {
            /// <summary>The ticked names, NewFilter included; empty: every artist
            /// shows (All).</summary>
            internal readonly List<string> Ticked = new List<string>();
            private readonly List<string> roster = new List<string>();
            private readonly Func<string, bool> keeps;
            private bool offersNew;
            private string painted = "";

            /// <summary>keeps: whether the open picker's own search shows a name.</summary>
            internal ArtistFilter(Func<string, bool> keeps) { this.keeps = keeps; }

            /// <summary>The picker's keys in order: All, New when it is offered, the
            /// roster.</summary>
            internal List<string> Choices()
            {
                var keys = new List<string> { AllFilter };
                if (offersNew) keys.Add(NewFilter);
                keys.AddRange(roster);
                return keys;
            }

            /// <summary>Whether a row reads as ticked: All while no name is.</summary>
            internal bool IsTicked(string key) { return key == AllFilter ? Ticked.Count == 0 : Ticked.Contains(key); }

            /// <summary>A click on a row: All clears the ticks, any other key is ticked
            /// or unticked; no key does nothing.</summary>
            internal void Pick(string key)
            {
                if (string.IsNullOrEmpty(key)) return;
                if (key == AllFilter) { Ticked.Clear(); return; }
                if (!Ticked.Remove(key)) Ticked.Add(key);
            }

            /// <summary>The open picker painted what it shows now. Every paint of it
            /// says so, whatever asked for it.</summary>
            internal void NotePaint() { painted = Shown(); }

            /// <summary>Whether the open picker would paint something else now.</summary>
            internal bool Moved() { return Shown() != painted; }

            /// <summary>A refresh: what the picker offers now, and the ticks that the
            /// plan kept.</summary>
            internal void Settle(bool newOffered, IList<string> rosterNow, IList<string> kept)
            {
                offersNew = newOffered;
                roster.Clear();
                if (rosterNow != null) roster.AddRange(rosterNow);
                Ticked.Clear();
                if (kept != null) Ticked.AddRange(kept);
            }

            /// <summary>Each row that the search keeps, with its tick, in order, and the
            /// number of all, which stands above them. The order in which names were
            /// ticked is no row, so it makes no difference.</summary>
            private string Shown()
            {
                var sb = new StringBuilder();
                var keys = Choices();
                foreach (var key in keys) if (keeps(key)) sb.Append(IsTicked(key) ? 'X' : '-').Append(key).Append('\u0002');
                return sb.Append(keys.Count).ToString();
            }
        }

        // ── Loading, unavailable, no match (shop fix 9, rules 7 and 15) ─────

        internal enum FeedState { Loading, Unavailable, Ready }

        /// <summary>The shop list's requests, as ApiClient sends and ends them. While
        /// a list is held the page keeps its rows, whatever a later request does;
        /// without one it must know whether an answer can still come.</summary>
        internal sealed class Feed
        {
            private readonly HashSet<int> open = new HashSet<int>();   // the requests that can still bring the list
            private bool held;

            /// <summary>A request left, or was refused before it left (Ended follows).</summary>
            internal void Sent(int gen) { open.Add(gen); }
            /// <summary>Its answer became the cached list. A request from before the list
            /// was dropped can bring none.</summary>
            internal void Landed(int gen) { if (open.Remove(gen)) held = true; }
            /// <summary>It failed, or its answer was dropped.</summary>
            internal void Ended(int gen) { open.Remove(gen); }
            /// <summary>The cached list was dropped: consent taken back, or another
            /// account. What was asked for before that is forgotten with it.</summary>
            internal void Emptied() { open.Clear(); held = false; }
            /// <summary>The object that runs the requests is gone, and they ended with it
            /// without a word. One such object stands at a time: its end makes the next one
            /// (Plugin.OnDestroy). A held list stays.</summary>
            internal void HostEnded() { open.Clear(); }
            internal FeedState State { get { return held ? FeedState.Ready : open.Count > 0 ? FeedState.Loading : FeedState.Unavailable; } }
        }

        /// <summary>Runs a request's coroutine to its end, and the waits inside it with it.
        /// An exception that one of its steps lets out goes to broke: the engine would only
        /// log it, and a request that stops halfway tells nobody that it ended. A step that
        /// is no coroutine of its own (a send) goes to the engine as it is.</summary>
        internal static IEnumerator ToItsEnd(IEnumerator request, Action<Exception> broke)
        {
            var running = new Stack<IEnumerator>();
            running.Push(request);
            while (running.Count > 0)
            {
                object step;
                try
                {
                    if (!running.Peek().MoveNext()) { running.Pop(); continue; }
                    step = running.Peek().Current;
                }
                catch (Exception ex) { broke(ex); yield break; }
                var inner = step as IEnumerator;
                if (inner != null) running.Push(inner);
                else yield return step;
            }
        }

        /// <summary>The one line the page shows above its sections. Unavailable is the
        /// only one that names the Refresh button.</summary>
        internal enum PageLine { None, Loading, Unavailable, NoMatch, NoConsent, NoSecureRoute, NoSession, NotSent }

        /// <summary>Which line the page shows. Without a list: what its requests say,
        /// and when none is open, what stands in the way of the next one: refused is
        /// the word that the client would end it with instead of sending it, null when
        /// it would send it (ApiClient.ShopRefusedNow). Refresh helps only then.
        /// With a list: the no-match line when no card stands, a worn one included, and no
        /// ladder content does (an entry, or the ladders' own note). An empty answer is a
        /// list.</summary>
        internal static PageLine LineOf(FeedState feed, Plan plan, int ladderRows, string refused)
        {
            if (feed == FeedState.Loading) return PageLine.Loading;
            if (feed == FeedState.Unavailable)
            {
                if (refused == null) return PageLine.Unavailable;
                if (refused == "no-consent") return PageLine.NoConsent;
                if (refused == ReadGateRules.FailSecureRouteWord) return PageLine.NoSecureRoute;
                if (refused == ReadGateRules.FailPendingWord) return PageLine.NoSession;
                return PageLine.NotSent;
            }
            return plan.Total == 0 && !(plan.LaddersShown && ladderRows > 0) ? PageLine.NoMatch : PageLine.None;
        }

        // ── The search's settle clock (bar B2) ──────────────────────────────

        /// <summary>A key typed stamps the clock; the page asks Due each frame,
        /// and Due answers true ONCE, SearchSettleSeconds after the last key.
        /// So a burst of keys makes one plan.</summary>
        internal sealed class SettleClock
        {
            private float changedAt = -1f;
            internal void Typed(float now) { changedAt = now; }
            internal bool Pending { get { return changedAt >= 0f; } }
            internal bool Due(float now)
            {
                if (changedAt < 0f || now - changedAt < SearchSettleSeconds) return false;
                changedAt = -1f;
                return true;
            }
        }

        // ── Fields, the price's column, the second fit (shop fix 9, rules 5 and 16) ─

        /// <summary>A rectangle on the screen.</summary>
        internal struct Box { internal float X, Y, W, H; }

        /// <summary>The search field's rectangle: exactly its anchor's at every scale,
        /// never widened past it onto the Clear button beside it.</summary>
        internal static Box FieldRect(Box anchor)
        {
            return new Box { X = anchor.X, Y = anchor.Y, W = anchor.W, H = anchor.H };
        }

        /// <summary>The field's text size for its height: full at 22 px and over,
        /// smaller in a smaller anchor, never under 9.</summary>
        internal static int FieldFont(float height, int full)
        {
            return Math.Max(9, (int)Math.Floor(full * Math.Min(1f, height / 22f)));
        }

        /// <summary>A card's inner width, its picture, its three swatches and the gap
        /// behind either, in units of the page.</summary>
        internal const float CardInnerW = 284f, PictureW = 112f, SwatchesW = 168f, PictureGap = 6f;

        /// <summary>The width of the price's column: what the picture or the swatches
        /// beside it leave of the card.</summary>
        internal static float PriceColumn(bool picture, bool swatches)
        {
            return CardInnerW - (picture ? PictureW + PictureGap : 0f) - (swatches ? SwatchesW + PictureGap : 0f);
        }

        /// <summary>A price's size, and whether it stands on a line of its own.</summary>
        internal struct PriceFit { internal float Size; internal bool OwnLine; }

        /// <summary>The whole amount stands beside the picture or the swatches when it
        /// fits there, at 13 at the least; else it takes a line of its own, as wide as
        /// the card. A card that shows neither has no wider place.</summary>
        internal static PriceFit FitPrice(string amount, bool picture, bool swatches, Func<float, float> widthAt)
        {
            bool fits;
            float size = TextFitRules.PriceSize(amount, PriceColumn(picture, swatches), widthAt, out fits);
            if (fits || !(picture || swatches)) return new PriceFit { Size = size };
            return new PriceFit { Size = TextFitRules.PriceSize(amount, CardInnerW, widthAt, out fits), OwnLine = true };
        }

        /// <summary>The three texts of a card that are fitted to a box: its name, its
        /// price, and its description or a name style's preview.</summary>
        internal enum CardText { Name, Price, Words }

        /// <summary>The texts that were fitted by an estimate, because their label could
        /// not be measured. Each waits until its own label can be, however many looks
        /// that takes, and is then fitted again alone.</summary>
        internal sealed class SecondFits
        {
            /// <summary>The most texts that one look asks, whether they answer or not: a
            /// page of 400 cards costs a look no more than a page of 40.</summary>
            internal const int TextsALook = 12;

            private readonly LinkedList<(object card, CardText text)> order = new LinkedList<(object card, CardText text)>();
            private readonly Dictionary<(object card, CardText text), LinkedListNode<(object card, CardText text)>> waiting =
                new Dictionary<(object card, CardText text), LinkedListNode<(object card, CardText text)>>();

            /// <summary>A text was fitted, by an estimate or by measure. One that waits
            /// already keeps its place in the line.</summary>
            internal void Note(object card, CardText text, bool estimated)
            {
                LinkedListNode<(object card, CardText text)> node;
                if (waiting.TryGetValue((card, text), out node) == estimated) return;
                if (estimated) { waiting[(card, text)] = order.AddLast((card, text)); return; }
                order.Remove(node);
                waiting.Remove((card, text));
            }

            /// <summary>A card was released: none of its texts is to be fitted again.</summary>
            internal void Forget(object card)
            {
                Note(card, CardText.Name, false);
                Note(card, CardText.Price, false);
                Note(card, CardText.Words, false);
            }

            /// <summary>The page was built again: its cards are gone.</summary>
            internal void Clear() { order.Clear(); waiting.Clear(); }

            /// <summary>One look at the front of the line. A text goes behind the others
            /// before it is asked, so one whose label cannot be measured, or whose card
            /// does not stand on the page, holds up none. fit paints that text alone and
            /// notes it, which takes a measured one out of the line. Returns how many
            /// were fitted.</summary>
            internal int Look(Predicate<object> stands, Func<object, CardText, bool> measures, Action<object, CardText> fit)
            {
                int fitted = 0;
                for (int left = Math.Min(TextsALook, order.Count); left > 0 && order.Count > 0; left--)
                {
                    var node = order.First;
                    order.RemoveFirst();
                    order.AddLast(node);
                    if (!stands(node.Value.card) || !measures(node.Value.card, node.Value.text)) continue;
                    fit(node.Value.card, node.Value.text);
                    fitted++;
                }
                return fitted;
            }
        }

        /// <summary>What the box of one of the page's two lines was fitted for: the
        /// words, the width at which they wrap, and whether its height is an estimate,
        /// because nothing could be measured. An estimate is due again at the same
        /// width.</summary>
        internal sealed class LineFit
        {
            private string words = "";
            private float width;
            private bool estimated;

            internal bool Says(string text) { return text == words; }
            internal bool Due(float at) { return estimated || Math.Abs(at - width) >= 0.5f; }
            internal void Note(string text, float at, bool guessed) { words = text; width = at; estimated = guessed; }
            internal void Clear() { Note("", 0f, false); }
        }

        // ── The trail preview and what covers the page (shop fix 9, rules 6 and 14) ─

        internal enum TrailPlace { Above, Behind, Stop }

        /// <summary>Where a running trail preview stands now. Nothing covers the page:
        /// above it. The shop's own artist picker alone covers the Shop: the same trail
        /// goes on behind the picker. Any other cover ends it: a popup (also one over
        /// that picker), a report or a ban window, another picker (also the admins' picker
        /// of an artist over that one), or a picker over a page that is not the Shop.</summary>
        internal static TrailPlace TrailUnder(bool pageHidden, bool shopVisible, bool shopPickerOpen, bool otherCover)
        {
            if (!pageHidden) return TrailPlace.Above;
            return shopVisible && shopPickerOpen && !otherCover ? TrailPlace.Behind : TrailPlace.Stop;
        }
    }
}

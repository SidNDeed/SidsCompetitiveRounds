using System;
using System.Collections.Generic;
using System.Text;

namespace CompetitiveRounds
{
    /// <summary>
    /// The harness's half of ShopRules (SHOP-REDESIGN-1, Sid's ask 13 of 4 Nov
    /// 2026), suite `shop`. It lives here, not in plugin/, so the shipped DLL
    /// carries no fixture. Every case prints its name whatever its verdict.
    /// Items, skus, names and numbers are made up. Each claim of bar B2, B3 and
    /// B5 runs on the real rule (green) and on a mutant of the rule (red).
    /// </summary>
    internal static partial class ShopRules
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
            PlanCases(r);
            SearchCases(r);
            ArtistCases(r);
            StateCases(r);
            DiffCases(r);
            ClockCases(r);
            PoolCases(r);
            PressCases(r);
            MutantCases(r);
            MomentCases(r);
            WatchCases(r);
            ReclaimCases(r);
            PickerCases(r);
            return r;
        }

        // ── Shop fix 8 (HIGH 1): the press buys what the card showed at the press ─

        private delegate bool MomentFn(int pressFrame, float pressAt, int boundFrame, float boundAt,
                                       int bindsAtPress, int bindsNow, float guard);

        /// <summary>The page's frame order on one slot: bound to A at frame 1, then
        /// in frame 40 (t 2.0 s) a repaint binds B and the press lands; the
        /// release comes at frame 44.</summary>
        private static bool ClaimSameFrame(MomentFn fn, out string why)
        {
            // the repaint ran first: the press sees B's bind stamped in its own frame
            bool repaintFirst = fn(40, 2.0f, 40, 2.0f, 2, 2, ClickGuardSeconds);
            // the press ran first: the bind count moves before the release
            bool pressFirst = fn(40, 2.0f, 1, 0.1f, 1, 2, ClickGuardSeconds);
            // a rebind inside the click guard's time before the press
            bool justBefore = fn(40, 2.0f, 37, 1.9f, 2, 2, ClickGuardSeconds);
            why = "repaint first " + repaintFirst + " press first " + pressFirst + " guard " + justBefore;
            return !repaintFirst && !pressFirst && !justBefore;
        }

        /// <summary>Press on A at frame 40, a repaint binds B at frame 42, the
        /// release at frame 44 (B's bind is older than the guard by then).</summary>
        private static bool ClaimBetween(MomentFn fn, out string why)
        {
            bool buys = fn(40, 2.0f, 1, 0.1f, 1, 2, ClickGuardSeconds);
            why = "buys " + buys;
            return !buys;
        }

        /// <summary>A slot bound at frame 1 and untouched since: the press buys.</summary>
        private static bool ClaimUntouched(MomentFn fn, out string why)
        {
            bool buys = fn(40, 2.0f, 1, 0.1f, 1, 1, ClickGuardSeconds);
            why = "buys " + buys;
            return buys;
        }

        private static bool MutantMomentNoFresh(int pressFrame, float pressAt, int boundFrame, float boundAt,
                                                int bindsAtPress, int bindsNow, float guard)
        {
            return bindsNow == bindsAtPress;
        }

        private static bool MutantMomentNoRelease(int pressFrame, float pressAt, int boundFrame, float boundAt,
                                                  int bindsAtPress, int bindsNow, float guard)
        {
            return boundFrame != pressFrame && pressAt - boundAt >= guard;
        }

        private static bool MutantMomentRefuseAll(int pressFrame, float pressAt, int boundFrame, float boundAt,
                                                  int bindsAtPress, int bindsNow, float guard)
        {
            return false;
        }

        private static void MomentCases(SelfTestResult r)
        {
            string a, b;
            Eq(r, "moment: the click guard's time is 0.2 s", ClickGuardSeconds, 0.2f);
            Mutant(r, "mutant moment-no-fresh: ignoring when the slot was bound reds the same-frame claim",
                   ClaimSameFrame(SlotPressBuys, out a), a, ClaimSameFrame(MutantMomentNoFresh, out b), b);
            Mutant(r, "mutant moment-no-release: ignoring a rebind after the press reds the press-rebind-release claim",
                   ClaimBetween(SlotPressBuys, out a), a, ClaimBetween(MutantMomentNoRelease, out b), b);
            Mutant(r, "mutant moment-refuse-all: refusing every press reds the untouched-slot claim",
                   ClaimUntouched(SlotPressBuys, out a), a, ClaimUntouched(MutantMomentRefuseAll, out b), b);
        }

        // ── Shop fix 9 (rules 3 and 12): a press does shop work on the Shop page only ─

        /// <summary>A card slot as the press sees it, bound in frame 1.</summary>
        private sealed class WatchCard
        {
            internal readonly BindStamp Bind = new BindStamp();
            internal int Visits;
            internal WatchCard() { Bind.Rebound(1, 0.05f); }
        }

        /// <summary>The rule as shipped, or with one part of it taken out.</summary>
        private sealed class TestWatch
        {
            private readonly PressWatch w = new PressWatch();
            internal bool Stamps = true, Gated = true, PerVisit = true;
            internal bool? Held;   // a mutant's answer to "is the button held"; null for the real one

            internal void Look(bool shopActive, bool pressed, bool held, int visit, int frame, float now,
                               List<WatchCard> cards, Action<WatchCard> keep)
            {
                if (Stamps) w.Look(shopActive || !Gated, pressed, Held ?? held, PerVisit ? visit : 0, frame, now, cards, keep);
            }

            internal int FrameIn(int visit) { return w.FrameIn(PerVisit ? visit : 0); }
            internal float AtIn(int visit) { return w.AtIn(PerVisit ? visit : 0); }
            internal bool ReadsStamp(int visit, bool pressed, bool released)
            {
                return w.ReadsStamp(PerVisit ? visit : 0, pressed, released);
            }
        }

        /// <summary>The page's frames, 20 a second, as NativeUI runs them. Each Open
        /// is a visit, with the Shop panel active or not.</summary>
        private sealed class WatchPage
        {
            private readonly TestWatch watch;
            private readonly List<WatchCard> cards;
            private int visit, frame = 10;
            private bool shop, down;
            internal readonly WatchCard A = new WatchCard(), B = new WatchCard();

            internal WatchPage(TestWatch watch)
            {
                this.watch = watch;
                cards = new List<WatchCard> { A, null, B };
            }

            internal int Visits { get { return A.Visits + B.Visits; } }
            internal int StampIn(int v) { return watch.FrameIn(v); }
            internal void Open(bool shopPage) { visit++; shop = shopPage; }
            internal void Rebind(WatchCard c) { c.Bind.Rebound(frame, frame * 0.05f); }
            internal void Wait(int frames) { for (int i = 0; i < frames; i++) Frame(); }

            /// <summary>One frame: the card under the pointer decides first, as
            /// ShopPressFresh does, then comes the look. A press and a release in
            /// one frame leave the button as it was before. True when the card
            /// acts.</summary>
            internal bool Frame(bool pressed = false, bool released = false, WatchCard on = null)
            {
                frame++;
                float now = frame * 0.05f;
                bool acts = false;
                if (on != null)
                {
                    bool stamped = watch.ReadsStamp(visit, pressed, released);
                    acts = on.Bind.Buys(stamped, stamped ? watch.FrameIn(visit) : frame, stamped ? watch.AtIn(visit) : now,
                                        ClickGuardSeconds);
                }
                if (pressed != released) down = pressed;
                watch.Look(shop, pressed, down, visit, frame, now, cards, c => { c.Visits++; c.Bind.Seen(); });
                return acts;
            }
        }

        /// <summary>On the Shop page each press visits each card once. Its release
        /// acts on a card untouched since and refuses one rebound in between.</summary>
        private static bool ClaimOnPage(TestWatch watch, out string why)
        {
            var p = new WatchPage(watch);
            p.Open(true);
            p.Frame(pressed: true);
            bool untouched = p.Frame(released: true, on: p.A);
            p.Frame(pressed: true);
            p.Rebind(p.B);
            bool rebound = p.Frame(released: true, on: p.B);
            why = "visits " + p.Visits + " untouched " + untouched + " rebound " + rebound;
            return p.Visits == 4 && untouched && !rebound;
        }

        /// <summary>After a visit to the shop, five presses on another page visit no
        /// card and change no counter: not a card's, not the stamp.</summary>
        private static bool ClaimOffTab(TestWatch watch, out string why)
        {
            var p = new WatchPage(watch);
            p.Open(true);
            p.Frame(pressed: true);
            p.Frame(released: true);
            int visits = p.Visits, stamp = p.StampIn(1);
            p.Open(false);
            p.Rebind(p.A);   // a visit to the card would take this bind as seen
            for (int i = 0; i < 5; i++) { p.Frame(pressed: true); p.Frame(released: true); }
            bool seen = p.A.Bind.Buys(true, 1000, 50f, ClickGuardSeconds);
            why = "visits " + visits + " then " + p.Visits + ", stamp " + stamp + " then " + p.StampIn(1) + ", seen " + seen;
            return visits == 2 && p.Visits == 2 && stamp == 11 && p.StampIn(1) == 11 && !seen;
        }

        /// <summary>A press made before the page was left is no press after the
        /// return; a press in the new visit is one.</summary>
        private static bool ClaimExit(TestWatch watch, out string why)
        {
            var p = new WatchPage(watch);
            p.Open(true);
            p.Frame(pressed: true);
            p.Open(false);
            p.Wait(1);
            p.Open(true);
            bool old = p.Frame(released: true, on: p.A);
            p.Frame(pressed: true);
            bool fresh = p.Frame(released: true, on: p.A);
            why = "old press " + old + " new press " + fresh;
            return !old && fresh;
        }

        /// <summary>On a slow machine each click begins and ends in one frame, and
        /// each is its own press: the first of the visit acts, one 0.1 s after the
        /// card was bound anew is refused, and one 0.35 s after it acts.</summary>
        private static bool ClaimOneFrame(TestWatch watch, out string why)
        {
            var p = new WatchPage(watch);
            p.Open(false);
            p.Frame(pressed: true, released: true);
            p.Open(true);
            p.Wait(1);
            bool first = p.Frame(pressed: true, released: true, on: p.A);
            p.Rebind(p.A);
            p.Wait(1);
            bool early = p.Frame(pressed: true, released: true, on: p.A);
            p.Wait(4);
            bool later = p.Frame(pressed: true, released: true, on: p.A);
            why = "first " + first + " early " + early + " later " + later;
            return first && !early && later;
        }

        /// <summary>A card is bound anew while a press on it is held. The release
        /// comes 0.35 s after that bind and in the frame of the next press: it is
        /// still the held press's, and it refuses.</summary>
        private static bool ClaimHeld(TestWatch watch, out string why)
        {
            var p = new WatchPage(watch);
            p.Open(true);
            p.Frame(pressed: true);
            p.Rebind(p.A);
            p.Wait(6);
            bool acts = p.Frame(pressed: true, released: true, on: p.A);
            why = "acts " + acts;
            return !acts;
        }

        private static void WatchCases(SelfTestResult r)
        {
            string a, b;
            Eq(r, "watch: no press made, none is read", new PressWatch().FrameIn(0), -1);
            Eq(r, "watch: a release reads the stamped press", new PressWatch().ReadsStamp(0, false, true), true);
            Eq(r, "watch: a Submit is its own press", new PressWatch().ReadsStamp(0, false, false), false);
            Mutant(r, "mutant watch-never: a look that stamps nothing reds the on-page claim",
                   ClaimOnPage(new TestWatch(), out a), a, ClaimOnPage(new TestWatch { Stamps = false }, out b), b);
            Mutant(r, "mutant watch-no-gate: a look that works on every page reds the off-tab claim",
                   ClaimOffTab(new TestWatch(), out a), a, ClaimOffTab(new TestWatch { Gated = false }, out b), b);
            Mutant(r, "mutant watch-keeps-stamp: a stamp read in another visit reds the exit claim",
                   ClaimExit(new TestWatch(), out a), a, ClaimExit(new TestWatch { PerVisit = false }, out b), b);
            Mutant(r, "mutant watch-always-held: a press thought held after its release reds the one-frame claim",
                   ClaimOneFrame(new TestWatch(), out a), a, ClaimOneFrame(new TestWatch { Held = true }, out b), b);
            Mutant(r, "mutant watch-never-held: a press thought released while it is held reds the held claim",
                   ClaimHeld(new TestWatch(), out a), a, ClaimHeld(new TestWatch { Held = false }, out b), b);
        }

        // ── Shop fix 8 (HIGH 2): every visible card gets a slot when the plan fits ─

        private delegate Diff PoolDiffFn(Plan held, Plan next, int[] slots, int cap);

        /// <summary>200 faces, 200 name styles and one trail: All wants 401.</summary>
        private static List<Item> FullPools()
        {
            var l = new List<Item>();
            for (int i = 0; i < 200; i++) l.Add(I("face", "fc_p" + i.ToString("000"), 100 + i));
            for (int i = 0; i < 200; i++) l.Add(I("nametag", "nt_p" + i.ToString("000"), 100 + i, rank: i % 4));
            l.Add(I("trail", "tr_last", 50, name: "Last Trail"));
            return l;
        }

        /// <summary>The page's half (RefreshShop): the moves, then each op, a card
        /// made while the pool has room. Returns the (section, sku) cards painted.</summary>
        private static HashSet<string> PaintPool(int[] slots, Diff d, int cap)
        {
            var painted = new HashSet<string>();
            foreach (var m in d.Moves)
            {
                int n = Math.Min(m.Count, slots[(int)m.From]);
                slots[(int)m.From] -= n; slots[(int)m.To] += n;
            }
            foreach (var o in d.Ops)
            {
                if (o.Card == null) continue;
                int s = (int)o.Section, total = 0;
                foreach (int x in slots) total += x;
                while (slots[s] <= o.Index && total < cap) { slots[s]++; total++; }
                if (o.Index < slots[s]) painted.Add(s + ":" + o.Card.It.Sku);
            }
            return painted;
        }

        /// <summary>Both pools full under All, then Trails alone: the trail is
        /// painted, and the pool never passes the cap.</summary>
        private static bool ClaimReclaim(PoolDiffFn diff, out string why)
        {
            var fx = FullPools();
            var slots = new int[SectionCount];
            var d1 = diff(null, Build(In(fx)), (int[])slots.Clone(), CardCap);
            PaintPool(slots, d1, CardCap);
            int full = slots[(int)Sec.Faces] + slots[(int)Sec.Nametags];
            var d2 = diff(d1.Applied, Build(In(fx, CatTrails)), (int[])slots.Clone(), CardCap);
            var painted = PaintPool(slots, d2, CardCap);
            int total = 0;
            foreach (int x in slots) total += x;
            bool shown = painted.Contains((int)Sec.Trails + ":tr_last");
            why = "faces+styles " + full + " trail painted " + shown + " pool " + total;
            return full == CardCap && shown && total <= CardCap;
        }

        /// <summary>All over the cap: the card with no slot is not held as painted,
        /// and the diff counts it, which the page shows and logs.</summary>
        private static bool ClaimUnslotted(PoolDiffFn diff, out string why)
        {
            var d = diff(null, Build(In(FullPools())), new int[SectionCount], CardCap);
            int held = 0;
            for (int s = 0; s < SectionCount; s++) held += d.Applied.Sections[s].Cards.Count;
            why = "held " + held + " unslotted " + d.Unslotted;
            return held == CardCap && d.Unslotted == 1;
        }

        private static Diff MutantPoolNoReclaim(Plan held, Plan next, int[] slots, int cap)
        {
            return Difference(held, next);
        }

        private static Diff MutantPoolHoldsUnslotted(Plan held, Plan next, int[] slots, int cap)
        {
            var d = Difference(held, next, slots, cap);
            for (int s = 0; s < SectionCount; s++)
                if (next.Sections[s].Shown)
                {
                    d.Applied.Sections[s].Cards.Clear();
                    d.Applied.Sections[s].Cards.AddRange(next.Sections[s].Cards);
                }
            return d;
        }

        private static void ReclaimCases(SelfTestResult r)
        {
            string a, b;
            var one = Difference(null, Build(In(Fx(), CatTrails)), new int[SectionCount], CardCap);
            Eq(r, "reclaim: a plan that fits leaves nothing unslotted", one.Unslotted, 0);
            Mutant(r, "mutant pool-no-reclaim: hidden sections keeping their slots reds the reclaim claim",
                   ClaimReclaim(Difference, out a), a, ClaimReclaim(MutantPoolNoReclaim, out b), b);
            Mutant(r, "mutant pool-holds-unslotted: holding a card with no slot as painted reds the unslotted claim",
                   ClaimUnslotted(Difference, out a), a, ClaimUnslotted(MutantPoolHoldsUnslotted, out b), b);
        }

        // ── Shop fix 8 (MEDIUM 1): an open picker follows a refresh ─────────

        private delegate string StampFn(bool newOffered, IList<string> roster, IList<string> kept);

        /// <summary>New arrives after the picker opened: what it shows changes.</summary>
        private static bool ClaimNewArrives(StampFn fn, out string why)
        {
            var roster = new List<string> { "Nix", "Ola", HouseArtist };
            bool moved = fn(false, roster, new List<string>()) != fn(true, roster, new List<string>());
            why = "changed " + moved;
            return moved;
        }

        /// <summary>The ticked artist leaves the roster and the filter clears: what
        /// the picker shows changes (All is ticked again).</summary>
        private static bool ClaimArtistLeaves(StampFn fn, out string why)
        {
            bool moved = fn(false, new List<string> { "Nix", HouseArtist }, new List<string> { "Nix" })
                         != fn(false, new List<string> { HouseArtist }, new List<string>());
            bool still = fn(false, new List<string> { "Nix" }, new List<string> { "Nix" })
                         == fn(false, new List<string> { "Nix" }, new List<string> { "Nix" });
            why = "changed " + moved + " same when nothing changed " + still;
            return moved && still;
        }

        private static string MutantStampNoNew(bool newOffered, IList<string> roster, IList<string> kept)
        {
            return PickerStamp(false, roster, kept);
        }

        private static void PickerCases(SelfTestResult r)
        {
            string a, b;
            Mutant(r, "mutant picker-no-new: a stamp blind to New reds the new-arrives claim",
                   ClaimNewArrives(PickerStamp, out a), a, ClaimNewArrives(MutantStampNoNew, out b), b);
            Mutant(r, "mutant picker-stale-roster: a stamp blind to the roster and the ticks reds the artist-leaves claim",
                   ClaimArtistLeaves(PickerStamp, out a), a, ClaimArtistLeaves(MutantStampStale, out b), b);
        }

        private static string MutantStampStale(bool newOffered, IList<string> roster, IList<string> kept)
        {
            return PickerStamp(newOffered, null, null);
        }

        // ── The fixture ─────────────────────────────────────────────────────

        private static Item I(string kind, string sku, int price, string name = null, string artist = null,
                              bool owned = false, int rank = 0, bool vanilla = false, string desc = null, long id = 0)
        {
            return new Item
            {
                Id = id != 0 ? id : StableId(sku), Sku = sku, Kind = kind, Name = name ?? ("Name " + sku),
                Description = desc ?? ("Text of " + sku), Rarity = "common", PreviewColor = "#AABBCC",
                ArtistName = artist, Price = price, Owned = owned, NametagRank = rank, VanillaStyled = vanilla,
            };
        }

        /// <summary>An id from the sku that is the same in every run (string.GetHashCode is not).</summary>
        private static long StableId(string sku)
        {
            long h = 7;
            foreach (char ch in sku) h = (h * 31 + ch) & 0x7FFFFFFF;
            return h + 1;
        }

        private static List<Item> Fx()
        {
            return new List<Item>
            {
                I("face", "fc_one", 300, artist: "Nix"), I("face", "fc_two", 100), I("face", "fc_three", 200, artist: "Ola"),
                I("face", "fc_four", 500, artist: "Nix"),
                I("nametag", "nt_bold", 100, rank: 0), I("nametag", "nt_red", 150, rank: 1), I("nametag", "nt_neon", 400, rank: 2),
                I("nametag", "nt_glow", 300, rank: 3),
                I("color", "mc_sky", 200, name: "Sky", vanilla: true), I("color", "mc_custom", 100, name: "Custom"),
                I("color", "mc_gold", 100, name: "Gold", vanilla: true),
                I("title", "tt_free_owned", 0, owned: true), I("title", "tt_free", 0), I("title", "tt_rung", 100),
                I("title", "tt_paid", 250), I("title", "tt_paid_two", 50),
                I("trail", "tr_comet", 200, name: "Tail"), I("trail", "tr_mist", 100), I("trail", "tr_dust", 100),
                I("dance", "dn_spin", 300), I("player_color", "pc_ember", 150), I("cursor_color", "cu_ice", 50),
                I("player_effect", "pe_halo", 500), I("utility", "util_hide_gold", 0),
                I("music_album", "mu_album", 100), I("badge", "bd_odd", 75),
            };
        }

        private static PlanInput In(List<Item> items, int cat = CatAll, string search = "", ICollection<string> artists = null,
                                ICollection<string> newest = null, int balance = 300, string selected = null,
                                string gen = "en|Pat|0|E", Func<Item, bool> active = null, Func<Item, bool> prev = null,
                                Func<Item, bool> art = null, Func<Item, string> shown = null)
        {
            return new PlanInput
            {
                Items = items, Category = cat, Search = search, Artists = artists ?? new List<string>(),
                NewestFaceSkus = newest ?? new List<string>(), LadderFolded = new List<string> { "tt_rung" }, LadderRows = 1,
                Balance = balance, SelectedSku = selected, Generation = gen,
                Active = active, Previewing = prev, ArtReady = art, ShownText = shown,
            };
        }

        private static List<string> Skus(Section s) { var l = new List<string>(); foreach (var c in s.Cards) l.Add(c.It.Sku); return l; }
        private static string J(List<string> l) { return string.Join(",", l.ToArray()); }
        private static int CountNonMusic(List<Item> items) { int n = 0; foreach (var it in items) if (it.Kind != "music_album") n++; return n; }

        // ── The plan ────────────────────────────────────────────────────────

        private static void PlanCases(SelfTestResult r)
        {
            var fx = Fx();
            var all = Build(In(fx));
            bool music = false;
            foreach (var s in all.Sections) foreach (var c in s.Cards) if (c.It.Kind == "music_album") music = true;
            Eq(r, "plan: a music row is dropped, never a title", music, false);
            Eq(r, "plan: an unknown kind is a title", Skus(all[Sec.TitlesPaid]).Contains("bd_odd"), true);
            var order = new List<string>();
            foreach (var s in all.Sections) if (s.Shown) order.Add(s.Id.ToString());
            Eq(r, "plan: All shows every section in the tab order", J(order),
               "Faces,Nametags,Colors,TitlesFree,TitlesPaid,Trails,Dances,PColors,Cursors,Effects,Others");
            var trails = Build(In(fx, CatTrails));
            var shownT = new List<string>();
            foreach (var s in trails.Sections) if (s.Shown) shownT.Add(s.Id.ToString());
            Eq(r, "plan: a category keeps only its own sections", J(shownT), "Trails");
            var titles = Build(In(fx, CatTitles));
            Eq(r, "plan: the Titles category keeps both title grids", titles[Sec.TitlesFree].Shown && titles[Sec.TitlesPaid].Shown && !titles[Sec.Faces].Shown, true);
            Eq(r, "plan: cheapest first, equal prices keep their order", J(Skus(all[Sec.Trails])), "tr_mist,tr_dust,tr_comet");
            Eq(r, "plan: colors put the vanilla presets first, then price, then name", J(Skus(all[Sec.Colors])), "mc_gold,mc_sky,mc_custom");
            Eq(r, "plan: nametags by rank, then price", J(Skus(all[Sec.Nametags])), "nt_bold,nt_red,nt_neon,nt_glow");
            Eq(r, "plan: free titles owned first", J(Skus(all[Sec.TitlesFree])), "tt_free_owned,tt_free");
            Eq(r, "plan: titles for gold cheapest first", J(Skus(all[Sec.TitlesPaid])), "tt_paid_two,bd_odd,tt_paid");
            Eq(r, "plan: ladder rungs leave the list while the ladders show", all.LaddersShown && !Skus(all[Sec.TitlesPaid]).Contains("tt_rung"), true);
            var searched = Build(In(fx, search: "tt_"));
            Eq(r, "plan: a search hides the ladders and shows their rungs as cards",
               !searched.LaddersShown && Skus(searched[Sec.TitlesPaid]).Contains("tt_rung"), true);
            Eq(r, "plan: a category without titles shows no ladders", trails.LaddersShown, false);
            var onlyLadder = new List<Item> { I("title", "tt_rung", 100) };
            var ol = Build(In(onlyLadder));
            Eq(r, "plan: the Titles header stands for ladders alone", ol.TitlesHeader && !ol[Sec.TitlesFree].Shown && !ol[Sec.TitlesPaid].Shown, true);
            var noLadder = In(new List<Item>());
            noLadder.LadderRows = 0;
            Eq(r, "plan: no title and no ladder, no Titles header", Build(noLadder).TitlesHeader, false);
            Eq(r, "plan: the total counts every card", all.Total, CountNonMusic(fx) - 1);
            Eq(r, "plan: the card cap is above the total", CardCap > all.Total, true);
        }

        // ── The search (T2) ────────────────────────────────────────────────

        private static void SearchCases(SelfTestResult r)
        {
            var fx = Fx();
            Eq(r, "search: matches the name, case ignored", Matches(I("trail", "tr_x", 1, name: "Golden Tail"), "golden", null), true);
            Eq(r, "search: matches the description", Matches(I("trail", "tr_x", 1, desc: "sparkles behind you"), "SPARK", null), true);
            Eq(r, "search: matches the artist", Matches(I("face", "fc_x", 1, artist: "Nix"), "nix", null), true);
            Eq(r, "search: matches the sku", Matches(I("trail", "tr_comet", 1, name: "Tail"), "comet", null), true);
            Eq(r, "search: matches the words the player sees", Matches(I("trail", "tr_x", 1, name: "Tail"), "hvost", it => "Hvost"), true);
            Eq(r, "search: a miss is a miss", Matches(I("trail", "tr_x", 1, name: "Tail"), "zzz", it => "Hvost"), false);
            Eq(r, "search: an empty or blank search keeps all", Matches(I("trail", "tr_x", 1), "  ", null), true);
            var none = Build(In(fx, search: "no such thing"));
            bool any = false;
            foreach (var s in none.Sections) any |= s.Shown;
            Eq(r, "search: nothing matching shows no section", any || none.TitlesHeader || none.EquipHintShown, false);
            Eq(r, "search: the kept text is cut at the maximum", CleanSearch(new string('a', SearchMax + 9)).Length, SearchMax);
            Eq(r, "search: the kept text has no line break", CleanSearch("a\r\nb"), "ab");
            var t = Build(In(fx, search: "comet"));
            Eq(r, "search: a sku search finds its card in its section", J(Skus(t[Sec.Trails])), "tr_comet");
        }

        // ── The artist picker (T3) ──────────────────────────────────────────

        private static void ArtistCases(SelfTestResult r)
        {
            var fx = Fx();
            var all = Build(In(fx));
            Eq(r, "artists: the picker shows when a face is credited", all.ArtistPickerShown, true);
            Eq(r, "artists: roster sorted, House last", J(all.ArtistRoster), "Nix,Ola,House");
            var two = Build(In(fx, artists: new List<string> { "Ola", "House" }));
            Eq(r, "artists: two ticked artists show both, nobody else", J(Skus(two[Sec.Faces])), "fc_two,fc_three");
            var nw = Build(In(fx, artists: new List<string> { NewFilter }, newest: new List<string> { "fc_four" }));
            Eq(r, "artists: New shows the newest faces", J(Skus(nw[Sec.Faces])), "fc_four");
            var nwOff = Build(In(fx, artists: new List<string> { NewFilter }));
            Eq(r, "artists: New with no newest faces is dropped", nwOff.ArtistsKept.Count == 0 && nwOff[Sec.Faces].Cards.Count == 4, true);
            var gone = Build(In(fx, artists: new List<string> { "Somebody", "Nix" }));
            Eq(r, "artists: a ticked name gone from the roster is dropped", J(gone.ArtistsKept), "Nix");
            var empty = Build(In(fx, artists: new List<string> { NewFilter }, newest: new List<string> { "nt_bold" }));
            Eq(r, "artists: a choice that shows nothing goes back to all", empty.ArtistsKept.Count == 0 && empty[Sec.Faces].Cards.Count == 4, true);
            var typing = Build(In(fx, search: "fc_one"));
            Eq(r, "artists: the roster does not change while typing", J(typing.ArtistRoster), "Nix,Ola,House");
            var uncredited = new List<Item> { I("face", "fc_a", 1), I("face", "fc_b", 2) };
            Eq(r, "artists: no credited face, no picker", Build(In(uncredited)).ArtistPickerShown, false);
            Eq(r, "artists: another category, no picker", Build(In(fx, CatTrails)).ArtistPickerShown, false);
            Eq(r, "hint: the equip line stands while faces show", all.EquipHintShown, true);
            Eq(r, "hint: no faces shown, no equip line", Build(In(fx, CatTrails)).EquipHintShown, false);
        }

        // ── The state ───────────────────────────────────────────────────────

        private static void StateCases(SelfTestResult r)
        {
            var it = I("trail", "tr_x", 200);
            string baseS = StateOf(it, In(null));
            var own = I("trail", "tr_x", 200, owned: true); own.Id = it.Id;
            Eq(r, "state: owning changes it", StateOf(own, In(null)) != baseS, true);
            Eq(r, "state: affording changes it", StateOf(it, In(null, balance: 100)) != baseS, true);
            Eq(r, "state: equipping changes it", StateOf(it, In(null, active: x => true)) != baseS, true);
            Eq(r, "state: selecting changes it", StateOf(it, In(null, selected: "tr_x")) != baseS, true);
            Eq(r, "state: another card selected leaves it", StateOf(it, In(null, selected: "tr_other")) == baseS, true);
            Eq(r, "state: a preview changes it", StateOf(it, In(null, prev: x => true)) != baseS, true);
            Eq(r, "state: the picture arriving changes it", StateOf(it, In(null, art: x => true)) != baseS, true);
            Eq(r, "state: the generation changes it", StateOf(it, In(null, gen: "ru|Pat|0|E")) != baseS, true);
            var cheaper = I("trail", "tr_x", 150); cheaper.Id = it.Id;
            Eq(r, "state: a new price changes it", StateOf(cheaper, In(null)) != baseS, true);
            var sold = I("trail", "tr_x", 200); sold.Id = it.Id; sold.StockLimit = 10; sold.StockSold = 10;
            Eq(r, "state: the stock changes it", StateOf(sold, In(null)) != baseS, true);
            Eq(r, "state: the same item and context give the same state", StateOf(I("trail", "tr_x", 200), In(null)) == baseS, true);
        }

        // ── The difference (B2) ─────────────────────────────────────────────

        /// <summary>The diff's definition, checked op by op: every bound slot's card
        /// changed key or state, every changed slot of a shown section is bound,
        /// the slots past the new count are released, a hidden section has no op.</summary>
        private static bool Exact(Plan held, Plan next, Diff d, out string why)
        {
            var bound = new HashSet<string>();
            var released = new HashSet<string>();
            foreach (var o in d.Ops) (o.Card != null ? bound : released).Add((int)o.Section + ":" + o.Index);
            for (int s = 0; s < SectionCount; s++)
            {
                var nx = next.Sections[s];
                var old = held != null ? held.Sections[s] : null;
                int oc = old != null ? old.Cards.Count : 0;
                if (!nx.Shown)
                {
                    for (int i = 0; i < Math.Max(oc, 1); i++)
                        if (bound.Contains(s + ":" + i) || released.Contains(s + ":" + i)) { why = "an op in hidden section " + (Sec)s; return false; }
                    continue;
                }
                for (int i = 0; i < nx.Cards.Count; i++)
                {
                    bool changed = i >= oc || old.Cards[i].Key != nx.Cards[i].Key || old.Cards[i].State != nx.Cards[i].State;
                    if (changed != bound.Contains(s + ":" + i)) { why = (Sec)s + "[" + i + "] changed=" + changed + " bound=" + !changed; return false; }
                }
                for (int i = nx.Cards.Count; i < oc; i++)
                    if (!released.Contains(s + ":" + i)) { why = (Sec)s + "[" + i + "] not released"; return false; }
            }
            why = "ops " + d.Ops.Count;
            return true;
        }

        private static void DiffCases(SelfTestResult r)
        {
            var fx = Fx();
            var p1 = Build(In(fx));
            var d1 = Difference(null, p1);
            Eq(r, "diff: the first plan binds every shown card, once", d1.Binds == p1.Total && d1.Releases == 0, true);
            string why;
            Check(r, "diff: the first plan is exact", Exact(null, p1, d1, out why), why);
            Eq(r, "diff: an answer that changes nothing applies nothing", Difference(d1.Applied, Build(In(Fx()))).Ops.Count, 0);
            Check(r, "diff: a buy rebinds only the cards whose state changed", ClaimBuy(Difference, out why), why);
            Check(r, "diff: a category click applies only that category's cards", ClaimCategory(Difference, out why), why);
            Check(r, "diff: a narrowed search releases the trailing slots", ClaimNarrow(Difference, out why), why);
            Check(r, "diff: a search key applies only cards whose place or state changed", ClaimSearchKey(Difference, out why), why);
            // a select click: the old and the new selected card, nothing else
            var sa = Difference(null, Build(In(fx, selected: "tr_mist"))).Applied;
            var sb = Difference(sa, Build(In(fx, selected: "tr_comet")));
            Eq(r, "diff: a select click rebinds the two cards it moves between", sb.Binds, 2);
            // a hidden section keeps its cards as painted
            var hidden = Difference(d1.Applied, Build(In(fx, CatTrails)));
            Eq(r, "diff: a hidden section keeps its cards as painted", hidden.Applied[Sec.Faces].Cards.Count == p1[Sec.Faces].Cards.Count && !hidden.Shown[(int)Sec.Faces], true);
            // the picture arriving for one face rebinds that face only
            var artIn = Difference(d1.Applied, Build(In(fx, art: x => x.Sku == "fc_three")));
            Eq(r, "diff: one picture arriving rebinds its card only", artIn.Binds == 1 && artIn.Ops[0].Card.It.Sku == "fc_three", true);
            // a language switch repaints every shown card
            var lang = Difference(d1.Applied, Build(In(fx, gen: "ru|Pat|0|E")));
            Eq(r, "diff: a new generation repaints every shown card", lang.Binds, p1.Total);
        }

        private delegate Diff DiffFn(Plan held, Plan next);

        private static bool ClaimBuy(DiffFn diff, out string why)
        {
            var before = Fx();
            var held = diff(null, Build(In(before, balance: 300))).Applied;
            var after = Fx();
            foreach (var it in after) if (it.Sku == "nt_glow") it.Owned = true;
            var next = Build(In(after, balance: 0));
            var d = diff(held, next);
            var want = new HashSet<string>();
            for (int s = 0; s < SectionCount; s++)
                for (int i = 0; i < next.Sections[s].Cards.Count; i++)
                    if (held.Sections[s].Cards.Count <= i || held.Sections[s].Cards[i].State != next.Sections[s].Cards[i].State)
                        want.Add(next.Sections[s].Cards[i].It.Sku);
            var got = new HashSet<string>();
            foreach (var o in d.Ops) if (o.Card != null) got.Add(o.Card.It.Sku);
            bool bought = got.Contains("nt_glow"), free = !got.Contains("tt_free") && !got.Contains("util_hide_gold");
            bool dear = !got.Contains("fc_four") && !got.Contains("pe_halo");
            why = "got " + got.Count + " want " + want.Count + " bought " + bought + " free-untouched " + free + " dear-untouched " + dear;
            return got.SetEquals(want) && bought && free && dear && want.Count < next.Total;
        }

        private static bool ClaimCategory(DiffFn diff, out string why)
        {
            var fx = Fx();
            var held = diff(null, Build(In(fx, CatTrails))).Applied;
            var next = Build(In(fx, CatTitles));
            var d = diff(held, next);
            bool inside = true;
            foreach (var o in d.Ops) inside &= o.Section == Sec.TitlesFree || o.Section == Sec.TitlesPaid;
            int titles = next[Sec.TitlesFree].Cards.Count + next[Sec.TitlesPaid].Cards.Count;
            var back = diff(d.Applied, Build(In(fx, CatTrails)));
            why = "ops " + d.Ops.Count + " titles " + titles + " inside " + inside + " back " + back.Ops.Count;
            return inside && d.Binds == titles && back.Ops.Count == 0;
        }

        private static bool ClaimNarrow(DiffFn diff, out string why)
        {
            var fx = Fx();
            var held = diff(null, Build(In(fx))).Applied;
            var next = Build(In(fx, search: "nix"));
            var d = diff(held, next);
            var rel = new List<string>();
            foreach (var o in d.Ops) if (o.Card == null) rel.Add(o.Section + "[" + o.Index + "]");
            string e;
            bool exact = Exact(held, next, d, out e);
            why = "released " + J(rel) + "; " + e;
            return exact && J(rel) == "Faces[2],Faces[3]";
        }

        private static bool ClaimSearchKey(DiffFn diff, out string why)
        {
            var fx = Fx();
            var held = diff(null, Build(In(fx))).Applied;
            string all = "";
            foreach (var q in new[] { "t", "tr", "tr_", "tr_m", "tr_", "" })
            {
                var next = Build(In(fx, search: q));
                var d = diff(held, next);
                string e;
                if (!Exact(held, next, d, out e)) { why = "after '" + q + "': " + e; return false; }
                all += q + ":" + d.Ops.Count + " ";
                held = d.Applied;
            }
            // back at an empty search, the page holds the All plan again
            var last = diff(held, Build(In(fx)));
            why = all + "| last " + last.Ops.Count;
            return last.Ops.Count == 0;
        }

        // ── The settle clock (B2) ───────────────────────────────────────────

        private interface IClock { void Typed(float now); bool Due(float now); }
        private sealed class RealClock : IClock
        {
            private readonly SettleClock c = new SettleClock();
            public void Typed(float now) { c.Typed(now); }
            public bool Due(float now) { return c.Due(now); }
        }

        /// <summary>Five keys 80 ms apart, frames at 60 a second for two seconds:
        /// the plans made, and the first frame one was made at.</summary>
        private static int PlansFor(IClock clock, out float first)
        {
            float[] keys = { 0f, 0.08f, 0.16f, 0.24f, 0.32f };
            int k = 0, plans = 0;
            first = -1f;
            for (int f = 0; f <= 120; f++)
            {
                float now = f / 60f;
                while (k < keys.Length && keys[k] <= now) { clock.Typed(keys[k]); k++; }
                if (clock.Due(now)) { plans++; if (first < 0f) first = now; }
            }
            return plans;
        }

        private static bool ClaimOnePlan(Func<IClock> make, out string why)
        {
            float first;
            int plans = PlansFor(make(), out first);
            why = "plans " + plans + " first at " + first.ToString("0.000");
            return plans == 1 && first >= 0.32f + SearchSettleSeconds - 0.0001f && first < 0.32f + SearchSettleSeconds + 0.02f;
        }

        private static void ClockCases(SelfTestResult r)
        {
            string why;
            Check(r, "clock: a burst of five keys makes one plan", ClaimOnePlan(() => new RealClock(), out why), why);
            var c = new SettleClock();
            c.Typed(1f);
            Eq(r, "clock: no plan before the settle time", c.Due(1f + SearchSettleSeconds - 0.01f), false);
            Eq(r, "clock: a plan at the settle time", c.Due(1f + SearchSettleSeconds), true);
            Eq(r, "clock: only once", c.Due(5f), false);
            Eq(r, "clock: the settle time is 0.25 s", SearchSettleSeconds, 0.25f);
            Eq(r, "clock: nothing typed, nothing due", new SettleClock().Due(10f), false);
        }

        // ── The pool (B3) ───────────────────────────────────────────────────

        private delegate int GrowFn(int[] slots, Diff d);

        private static bool ClaimPool(DiffFn diff, GrowFn grow, out string why)
        {
            var fx = Fx();
            var slots = new int[SectionCount];
            Plan held = null;
            int made = 0;
            var steps = new List<PlanInput> { In(fx) };
            for (int cat = 1; cat <= 10; cat++) steps.Add(In(fx, cat));
            steps.Add(In(fx));
            foreach (var q in new[] { "nix", "", "tr_", "", "o", "" }) steps.Add(In(fx, search: q));
            steps.Add(In(fx, artists: new List<string> { "Ola" }));
            steps.Add(In(fx));
            foreach (var inp in steps)
            {
                var d = diff(held, Build(inp));
                made = grow(slots, d);
                held = d.Applied;
            }
            int allCards = Build(In(fx)).Total;
            why = "made " + made + " All cards " + allCards + " items " + CountNonMusic(fx);
            return made <= CountNonMusic(fx) && made >= allCards && made <= CardCap;
        }

        private static void PoolCases(SelfTestResult r)
        {
            var fx = Fx();
            var slots = new int[SectionCount];
            int none = 0;
            foreach (int n in slots) none += n;
            Eq(r, "pool: nothing is made before a plan is applied", none, 0);
            var slotsT = new int[SectionCount];
            int afterTrails = GrowSlots(slotsT, Difference(null, Build(In(fx, CatTrails))));
            Eq(r, "pool: one category makes only its own cards", afterTrails, 3);
            var slotsA = new int[SectionCount];
            Plan held = null;
            int made = 0;
            for (int cat = 0; cat <= 10; cat++) { var d = Difference(held, Build(In(fx, cat))); made = GrowSlots(slotsA, d); held = d.Applied; }
            Eq(r, "pool: after each category once, the cards made equal All's cards", made, Build(In(fx)).Total);
            string why;
            Check(r, "pool: searches and filters never make a card beyond the catalogue", ClaimPool(Difference, GrowSlots, out why), why);
        }

        // ── The press (B5) ──────────────────────────────────────────────────

        private delegate bool PressFn(bool shown, string binding, string sku);

        private static bool ClaimPressOther(PressFn press, out string why)
        {
            var a = I("trail", "tr_a", 100);
            var b = I("trail", "tr_b", 100);
            bool same = press(true, BindingOf(a, false), "tr_a");
            bool other = press(true, BindingOf(b, false), "tr_a");
            bool released = press(true, "", "tr_a");
            bool hidden = press(false, BindingOf(a, false), "tr_a");
            why = "same " + same + " other " + other + " released " + released + " hidden " + hidden;
            return same && !other && !released && !hidden;
        }

        private static void PressCases(SelfTestResult r)
        {
            var a = I("trail", "tr_a", 100);
            Eq(r, "press: a shown card bound to the sku acts", PressAllowed(true, BindingOf(a, false), "tr_a"), true);
            Eq(r, "press: a released card refuses", PressAllowed(true, "", "tr_a"), false);
            Eq(r, "press: a hidden card refuses", PressAllowed(false, BindingOf(a, false), "tr_a"), false);
            Eq(r, "press: a card bound to another sku refuses", PressAllowed(true, BindingOf(I("trail", "tr_b", 1), false), "tr_a"), false);
            Eq(r, "press: a sku that is a prefix of the bound one refuses", PressAllowed(true, BindingOf(I("trail", "tr_ab", 1), false), "tr_a"), false);
            Eq(r, "press: an empty sku refuses", PressAllowed(true, BindingOf(a, false), ""), false);
            Eq(r, "press: the binding names the sku first", BindingOf(a, true).StartsWith("tr_a|"), true);
        }

        // ── The mutants (B9): each claim green on the rule, red on its mutant ─

        private static Diff MutantDiffAll(Plan held, Plan next)
        {
            var d = Difference(held, next);
            d.Ops.Clear();
            for (int s = 0; s < SectionCount; s++)
                if (next.Sections[s].Shown)
                    for (int i = 0; i < next.Sections[s].Cards.Count; i++)
                        d.Ops.Add(new Op { Section = (Sec)s, Index = i, Card = next.Sections[s].Cards[i] });
            return d;
        }

        private static Diff MutantDiffKeyOnly(Plan held, Plan next)
        {
            var d = Difference(held, next);
            d.Ops.RemoveAll(o => o.Card != null && held != null && o.Index < held.Sections[(int)o.Section].Cards.Count
                                 && held.Sections[(int)o.Section].Cards[o.Index].Key == o.Card.Key);
            return d;
        }

        private static Diff MutantDiffHidden(Plan held, Plan next)
        {
            var d = Difference(held, next);
            if (held != null)
                for (int s = 0; s < SectionCount; s++)
                    if (!next.Sections[s].Shown)
                        for (int i = 0; i < held.Sections[s].Cards.Count; i++)
                            d.Ops.Add(new Op { Section = (Sec)s, Index = i, Card = held.Sections[s].Cards[i] });
            return d;
        }

        private static Diff MutantDiffNoRelease(Plan held, Plan next)
        {
            var d = Difference(held, next);
            d.Ops.RemoveAll(o => o.Card == null);
            return d;
        }

        private sealed class ClockNoReset : IClock
        {
            private float at = -1f;
            public void Typed(float now) { at = now; }
            public bool Due(float now) { return at >= 0f && now - at >= SearchSettleSeconds; }
        }
        private sealed class ClockEveryKey : IClock
        {
            private bool typed;
            public void Typed(float now) { typed = true; }
            public bool Due(float now) { bool t = typed; typed = false; return t; }
        }

        private static int MutantGrowNoReuse(int[] slots, Diff d)
        {
            foreach (var o in d.Ops) if (o.Card != null) slots[(int)o.Section]++;
            int t = 0;
            foreach (int n in slots) t += n;
            return t;
        }

        private static bool MutantPressNoSku(bool shown, string binding, string sku)
        {
            return shown && !string.IsNullOrEmpty(binding) && !string.IsNullOrEmpty(sku);
        }

        private static bool MutantMatchNameOnly(Item it, string q, Func<Item, string> shown)
        {
            q = (q ?? "").Trim();
            return q.Length == 0 || (it.Name ?? "").IndexOf(q, StringComparison.OrdinalIgnoreCase) >= 0;
        }

        private static bool ClaimSearchFields(Func<Item, string, Func<Item, string>, bool> match, out string why)
        {
            bool artist = match(I("face", "fc_x", 1, name: "Mask", artist: "Nix"), "nix", null);
            bool sku = match(I("trail", "tr_comet", 1, name: "Tail"), "comet", null);
            bool desc = match(I("trail", "tr_x", 1, name: "Tail", desc: "sparkles"), "spark", null);
            bool shown = match(I("trail", "tr_x", 1, name: "Tail"), "hvost", x => "Hvost");
            why = "artist " + artist + " sku " + sku + " desc " + desc + " shown " + shown;
            return artist && sku && desc && shown;
        }

        private static void Mutant(SelfTestResult r, string name, bool real, string realWhy, bool mutant, string mutWhy)
        {
            Check(r, name, real && !mutant, "real " + (real ? "green " : "RED ") + realWhy + " | mutant " + (mutant ? "STAYED GREEN " : "red as required ") + mutWhy);
        }

        private static void MutantCases(SelfTestResult r)
        {
            string a, b;
            var fx = Fx();
            var held = Difference(null, Build(In(fx))).Applied;
            Func<DiffFn, bool> nothing = fn => fn(held, Build(In(Fx()))).Ops.Count == 0;
            Mutant(r, "mutant diff-all: binding every shown card reds the nothing-changed claim",
                   nothing(Difference), "", nothing(MutantDiffAll), "");
            Mutant(r, "mutant diff-key-only: comparing keys only reds the buy claim",
                   ClaimBuy(Difference, out a), a, ClaimBuy(MutantDiffKeyOnly, out b), b);
            Mutant(r, "mutant diff-hidden: painting hidden sections reds the category claim",
                   ClaimCategory(Difference, out a), a, ClaimCategory(MutantDiffHidden, out b), b);
            Mutant(r, "mutant diff-no-release: keeping the trailing slots reds the narrowed-search claim",
                   ClaimNarrow(Difference, out a), a, ClaimNarrow(MutantDiffNoRelease, out b), b);
            Mutant(r, "mutant diff-all: binding every shown card reds the search-key claim",
                   ClaimSearchKey(Difference, out a), a, ClaimSearchKey(MutantDiffAll, out b), b);
            Mutant(r, "mutant clock-no-reset: a clock that stays due reds the one-plan claim",
                   ClaimOnePlan(() => new RealClock(), out a), a, ClaimOnePlan(() => new ClockNoReset(), out b), b);
            Mutant(r, "mutant clock-every-key: a plan per key reds the one-plan claim",
                   ClaimOnePlan(() => new RealClock(), out a), a, ClaimOnePlan(() => new ClockEveryKey(), out b), b);
            Mutant(r, "mutant pool-no-reuse: a new card per bind reds the pool claim",
                   ClaimPool(Difference, GrowSlots, out a), a, ClaimPool(Difference, MutantGrowNoReuse, out b), b);
            Mutant(r, "mutant press-no-sku: ignoring the binding's sku reds the press claim",
                   ClaimPressOther(PressAllowed, out a), a, ClaimPressOther(MutantPressNoSku, out b), b);
            Mutant(r, "mutant search-name-only: a name-only search reds the fields claim",
                   ClaimSearchFields(Matches, out a), a, ClaimSearchFields(MutantMatchNameOnly, out b), b);
        }

        // ── Helpers ─────────────────────────────────────────────────────────

        private static void Check(SelfTestResult r, string name, bool ok, string detail)
        {
            if (ok) r.Passed++; else r.Failed++;
            r.Report.Append(ok ? "PASS" : "FAIL").Append(" | case=").Append(name).Append(" | ")
                    .Append((detail ?? "").Replace('\n', ' ')).Append('\n');
        }
        private static void Eq(SelfTestResult r, string name, bool got, bool want) { Eq(r, name, got ? "true" : "false", want ? "true" : "false"); }
        private static void Eq(SelfTestResult r, string name, float got, float want) { Eq(r, name, got.ToString("R"), want.ToString("R")); }
        private static void Eq(SelfTestResult r, string name, int got, int want) { Eq(r, name, got.ToString(), want.ToString()); }
        private static void Eq(SelfTestResult r, string name, string got, string want)
        {
            Check(r, name, got == want, "got " + got + " want " + want);
        }
    }
}

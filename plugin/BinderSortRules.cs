using System;
using System.Collections.Generic;
using System.Text;

namespace CompetitiveRounds
{
    /// <summary>
    /// The binder's ordering rules, kept free of Unity, Photon, BepInEx and
    /// I18n so they run under a plain compiler: PlayerCardsUI hands them the
    /// keys it has already resolved and paints what comes back. The same
    /// SelfTest runs under tools/client-rules-harness, so the order is
    /// EXECUTED rather than asserted about as source text (#391) — the
    /// arrangement H2HRules.cs:1-16 states and RosterCensusRules.cs follows.
    ///
    /// No catalogue string lives here: the label strings stay at their
    /// I18n.Tr call sites in PlayerCardsUI, where the extractor reads them,
    /// so this file is deliberately NOT in tools/i18n_extract.py's FILES list
    /// (#464). If a string ever moves in here, that list gains this file in
    /// the same commit or the string is silently unharvestable.
    ///
    /// Item 20 (v1.41.0) added Mode.RatingPosition and moved the whole
    /// comparator in here. Two things are deliberate about that move:
    ///   - the member set is ONE enum, so the cycler can derive its length
    ///     from it instead of the "% 5" literal that a sixth member made
    ///     wrong (a flag names a line, the defect is a class — #432);
    ///   - the shared tail that makes the order total is one block of code
    ///     reached from every mode, so a mode added later cannot forget it.
    /// </summary>
    internal static class BinderSortRules
    {
        /// <summary>The front group is the board's first page. 100 is the
        /// number in the ask and the in-game board's own page size
        /// (NativeUI.RefreshLeaderboard pages at 100), so "front group" and
        /// "page one of the leaderboard" are the same set.</summary>
        internal const int TOP_N = 100;

        /// <summary>The binder orders, in cycle order. Position is the
        /// leaderboard position PRINTED on the card (its mint-time
        /// board_rank); RatingPosition is where the subject stands on that
        /// same board TODAY. The two can disagree, and that is the feature.
        /// </summary>
        internal enum Mode { Name, Rarity, Edition, Date, Position, RatingPosition }

        /// <summary>Whether this session has standings to sort by. Three
        /// values, because one boolean must never mean both "we have not
        /// asked yet" and "the server answered and carried none" (#430):
        /// the cycler may treat them alike, the restore may not.</summary>
        internal enum Standings
        {
            /// <summary>No collection answer has been read yet this session —
            /// the binder is painting its loading header.</summary>
            Unknown,
            /// <summary>An answer was read and it computed standings.</summary>
            Present,
            /// <summary>An answer was read and it carried none — an api that
            /// predates the server half of item 20.</summary>
            Absent,
        }

        /// <summary>What to do with a sort restored from the config file.
        /// There is deliberately no member that writes the config back: the
        /// config is written by an explicit player click and by nothing else,
        /// so refusing here costs one session's ordering and never the stored
        /// preference (#430 — a guard is judged by what its refusal costs).
        /// </summary>
        internal enum Restore
        {
            /// <summary>Still pending — try again on the next paint.</summary>
            Keep,
            /// <summary>Apply it now and stop pending.</summary>
            Apply,
            /// <summary>Not available from this api; give up for THIS session
            /// only. The stored value is untouched, so the choice returns by
            /// itself the day the api carries standings.</summary>
            DropForSession,
        }

        /// <summary>One print, reduced to the keys the order reads. The
        /// caller resolves everything locale- or Unity-dependent before it
        /// gets here: Name is the already-translated display name and
        /// RarityOrder is already a number.
        ///
        /// Rank/Inactive/Rated/Rating/SubjectId describe the SUBJECT as of
        /// the collection read. MintBoardRank is the different thing printed
        /// on the card face.</summary>
        internal struct Subject
        {
            // ── the print ──
            internal string PrintId;
            internal string CardId;
            internal string EditionId;
            internal string MintedAt;
            internal string Name;
            internal int RarityOrder;      // 0 legendary .. 4 common
            // Bug 459: true when the answer carried no band, or one that is
            // none of the five. RarityOrder then holds Common for display; the
            // Rarity sort places the print after every known one instead.
            // The default (false) is a known band.
            internal bool BandUnknown;
            internal bool Foil;
            internal bool Signed;
            internal int EditionNo;        // int.MaxValue when the edition id is not a number
            internal int PoolRank;
            internal int MintBoardRank;    // the number on the card face; 0 = off the board that day

            // ── the subject, today (item 20) ──
            internal string SubjectId;
            internal int Rank;             // 0 = not on the card's board today
            internal bool Inactive;        // the board's own activity window said so
            internal bool Rated;           // false = no rating row, or the subject deleted their data
            internal float Rating;         // only meaningful while Rated
        }

        // ── membership ──────────────────────────────────────────────────────

        /// <summary>Which modes need the server to have sent standings.
        /// Exactly one does; everything else sorts off the print row that has
        /// always been on the wire.</summary>
        internal static bool RequiresStandings(Mode m)
        {
            return m == Mode.RatingPosition;
        }

        /// <summary>Whether this mode can be chosen right now.</summary>
        internal static bool Offers(Mode m, Standings standings)
        {
            return !RequiresStandings(m) || standings == Standings.Present;
        }

        /// <summary>The next mode the header button lands on.
        ///
        /// The cycle length comes from the enum, never from a literal: the
        /// "% 5" this replaced was correct for exactly as long as there were
        /// five members. A mode the current standings cannot serve is stepped
        /// over rather than shown and then refused, so the button never
        /// offers an order every card would tie under.</summary>
        internal static Mode Next(Mode current, Standings standings)
        {
            var members = (Mode[])Enum.GetValues(typeof(Mode));
            if (members.Length == 0) return current;
            int at = Array.IndexOf(members, current);
            if (at < 0) at = 0;
            for (int step = 1; step <= members.Length; step++)
            {
                Mode candidate = members[(at + step) % members.Length];
                if (Offers(candidate, standings)) return candidate;
            }
            return current;   // unreachable while Mode.Name needs nothing
        }

        /// <summary>What to do with a sort read out of the config file, given
        /// what this session knows about standings.
        ///
        /// The binder's FIRST paint of a session always happens before the
        /// collection fetch has answered, so resolving the stored value there
        /// would coerce RatingPosition to Name every launch. Unknown is
        /// therefore held, not dropped — the whole reason Standings has three
        /// values.</summary>
        internal static Restore Resolve(Mode pending, Standings standings)
        {
            if (!RequiresStandings(pending)) return Restore.Apply;
            if (standings == Standings.Present) return Restore.Apply;
            if (standings == Standings.Absent) return Restore.DropForSession;
            return Restore.Keep;
        }

        /// <summary>The stored config value is the enum MEMBER NAME, never
        /// the ordinal — an ordinal changes meaning the next time a mode is
        /// inserted. An unrecognised name falls back.
        ///
        /// Enum.Parse is not the test, and neither is Enum.IsDefined after
        /// it: Enum.Parse reads a DECIMAL STRING as an ordinal, so "5" came
        /// back as RatingPosition and passed IsDefined — an old config file
        /// carrying a number would have been read as whichever mode happens
        /// to sit at that index today. The stored text is matched against the
        /// member NAMES and nothing else.</summary>
        internal static Mode Parse(string stored, Mode fallback)
        {
            if (string.IsNullOrEmpty(stored)) return fallback;
            var members = (Mode[])Enum.GetValues(typeof(Mode));
            for (int i = 0; i < members.Length; i++)
                if (string.Equals(NameOf(members[i]), stored, StringComparison.Ordinal))
                    return members[i];
            return fallback;
        }

        /// <summary>What Parse reads back.</summary>
        internal static string NameOf(Mode m)
        {
            return m.ToString();
        }

        // ── the order ───────────────────────────────────────────────────────

        /// <summary>Is this print's subject in the front group?
        ///
        /// FRONT ⟺ on the board (1..TOP_N) AND not inactive. The activity
        /// conjunct is belt and braces on purpose: the board the rank comes
        /// from already excludes inactive players, so today it never decides
        /// — but that exclusion lives in SQL on the server, and without this
        /// line a change there would silently promote a long-gone player to
        /// the front of every binder.</summary>
        internal static bool IsFront(Subject s)
        {
            return s.Rank >= 1 && s.Rank <= TOP_N && !s.Inactive;
        }

        private static int MintBoardKey(Subject s)
        {
            return s.MintBoardRank > 0 ? s.MintBoardRank : int.MaxValue;
        }

        /// <summary>The pack odds, in percent, as the server rolls them:
        /// backend/api/player_cards.py PC_ECONOMY tier_pct (indexed here by
        /// RarityOrder, legendary first), foil_pct and signed_pct. The band,
        /// the foil roll and the signed roll are independent, so a print's
        /// chance is their product. test_binder_rarity_odds_client.py holds
        /// these equal to the server's numbers.</summary>
        internal static readonly double[] TierPct = { 0.5, 3.5, 11.0, 25.0, 60.0 };
        internal const double FoilPct = 0.5;
        internal const double SignedPct = 0.05;

        /// <summary>The chance, in percent, that one pack slot yields a print
        /// of this band with these two flags. With today's odds every foil
        /// or signed print is rarer than a plain Legendary, and within the
        /// same flags a higher band is rarer. Compare asks this only of a
        /// print whose band is known (BandKnown); an unknown band has no
        /// chance here and sorts after every known print. The clamp below
        /// only keeps an out-of-table index from throwing.</summary>
        internal static double PrintChance(Subject s)
        {
            int i = s.RarityOrder >= 0 && s.RarityOrder < TierPct.Length ? s.RarityOrder : TierPct.Length - 1;
            double f = FoilPct / 100.0, g = SignedPct / 100.0;
            return TierPct[i] * (s.Foil ? f : 1.0 - f) * (s.Signed ? g : 1.0 - g);
        }

        /// <summary>Whether the Rarity sort may read this print's chance: the
        /// caller saw one of the five bands, and the index is in the table.
        /// </summary>
        internal static bool BandKnown(Subject s)
        {
            return !s.BandUnknown && s.RarityOrder >= 0 && s.RarityOrder < TierPct.Length;
        }

        /// <summary>The band's index into TierPct, legendary first. Anything
        /// that is none of the five maps to Common, as it always has; the
        /// Rarity sort tells that case apart through BandUnknown (BandKey).
        /// Moved verbatim from PlayerCardsUI, which delegates here.</summary>
        internal static int RarityOrder(string r)
        {
            switch (r) { case "legendary": return 0; case "epic": return 1; case "rare": return 2; case "uncommon": return 3; default: return 4; }
        }

        /// <summary>The band part of PlayerCardsUI.SortKey, from the print
        /// row's `rarity` and `rarity_absent` (PrintWireRules.ReadRarity).
        /// Bug 459: a rarity the answer did not carry, or one that is none of
        /// the five names, is marked unknown for the Rarity sort, which places
        /// it after every known print; RarityOrder still maps it to Common.
        /// </summary>
        internal static void BandKey(string rarity, bool rarityAbsent, out int rarityOrder, out bool bandUnknown)
        {
            bool bandKnown = !rarityAbsent
                && (rarity == "legendary" || rarity == "epic" || rarity == "rare"
                    || rarity == "uncommon" || rarity == "common");
            rarityOrder = RarityOrder(rarity);
            bandUnknown = !bandKnown;
        }

        /// <summary>The binder order: the chosen key first, then the shared
        /// tail (name, card, rarity, foil, signed, mint date, print id) under
        /// every mode, which is what makes the order total.</summary>
        internal static int Compare(Subject a, Subject b, Mode mode)
        {
            int c;
            switch (mode)
            {
                case Mode.Rarity:
                    // Bug 459: the chance of pulling this kind of print,
                    // rarest first, so a foil or signed card is placed by
                    // what it really costs to find, not under its band.
                    // Known bands first; two unknown bands have no chance to
                    // compare and go straight to the shared tail.
                    bool ka = BandKnown(a), kb = BandKnown(b);
                    c = (ka ? 0 : 1).CompareTo(kb ? 0 : 1); if (c != 0) return c;
                    if (ka)
                    {
                        c = PrintChance(a).CompareTo(PrintChance(b)); if (c != 0) return c;
                        c = a.RarityOrder.CompareTo(b.RarityOrder); if (c != 0) return c;
                        c = (b.Foil ? 1 : 0).CompareTo(a.Foil ? 1 : 0); if (c != 0) return c;
                        c = (b.Signed ? 1 : 0).CompareTo(a.Signed ? 1 : 0); if (c != 0) return c;
                    }
                    break;
                case Mode.Edition:
                    c = a.EditionNo.CompareTo(b.EditionNo); if (c != 0) return c;
                    c = string.CompareOrdinal(a.EditionId ?? "", b.EditionId ?? ""); if (c != 0) return c;
                    c = a.RarityOrder.CompareTo(b.RarityOrder); if (c != 0) return c;
                    break;
                case Mode.Date:
                    c = string.CompareOrdinal(b.MintedAt ?? "", a.MintedAt ?? ""); if (c != 0) return c;   // newest first
                    break;
                case Mode.Position:
                    c = MintBoardKey(a).CompareTo(MintBoardKey(b)); if (c != 0) return c;
                    c = a.PoolRank.CompareTo(b.PoolRank); if (c != 0) return c;
                    break;
                case Mode.RatingPosition:
                    // 1. the group, first and alone, so the two cannot interleave
                    c = (IsFront(a) ? 0 : 1).CompareTo(IsFront(b) ? 0 : 1); if (c != 0) return c;
                    if (IsFront(a))
                    {
                        // 2. front: board position ascending, #1 first
                        c = a.Rank.CompareTo(b.Rank); if (c != 0) return c;
                    }
                    else
                    {
                        // 3. back: rated before unrated, then rating descending;
                        //    between two UNRATED the subject id decides, because
                        //    there is no rating left to compare (the design's
                        //    step 3 — two RATED subjects on the same rating fall
                        //    through to the shared tail, which reads alphabetical)
                        c = (a.Rated ? 0 : 1).CompareTo(b.Rated ? 0 : 1); if (c != 0) return c;
                        if (a.Rated)
                        {
                            c = b.Rating.CompareTo(a.Rating); if (c != 0) return c;
                        }
                        else
                        {
                            c = string.CompareOrdinal(a.SubjectId ?? "", b.SubjectId ?? ""); if (c != 0) return c;
                        }
                    }
                    break;
            }
            // 4. the shared tail, under every mode
            c = string.Compare(a.Name ?? "", b.Name ?? "", StringComparison.OrdinalIgnoreCase); if (c != 0) return c;
            c = string.CompareOrdinal(a.CardId ?? "", b.CardId ?? ""); if (c != 0) return c;
            c = a.RarityOrder.CompareTo(b.RarityOrder); if (c != 0) return c;
            c = (b.Foil ? 1 : 0).CompareTo(a.Foil ? 1 : 0); if (c != 0) return c;
            c = (b.Signed ? 1 : 0).CompareTo(a.Signed ? 1 : 0); if (c != 0) return c;
            c = string.CompareOrdinal(a.MintedAt ?? "", b.MintedAt ?? "");
            return c != 0 ? c : string.CompareOrdinal(a.PrintId ?? "", b.PrintId ?? "");
        }

        // ── one refresh: the restore, then the order ────────────────────────

        /// <summary>What one binder refresh leaves: the restore's outcome,
        /// the mode and the pending restore after it, and the prints in order.
        /// The caller copies Mode and Pending back as they are (under Keep
        /// they are what it passed in) and returns the page to 0 on Apply.
        /// </summary>
        internal sealed class Refreshed<T>
        {
            /// <summary>Resolve's answer; null when nothing was pending, so
            /// Resolve did not run.</summary>
            internal Restore? Outcome;
            /// <summary>The mode after the restore step. Order is sorted under
            /// this mode and no other.</summary>
            internal Mode Mode;
            internal Mode? Pending;
            /// <summary>The keyed values in order; empty when there is no
            /// collection.</summary>
            internal List<T> Order;
        }

        /// <summary>What PlayerCardsUI.RefreshBinder does from the deferred
        /// restore to the sorted order (item 20, bug 459 fix pass). The restore
        /// is resolved ONCE per refresh and applied whether or not there is a
        /// collection (`keyed` null): Apply makes the pending mode the mode and
        /// clears it, DropForSession clears it, Keep changes nothing. The
        /// prints are then sorted under the mode that step leaves, so the
        /// first refresh after a restore paints in the restored order.
        /// `keyed` is sorted in place.</summary>
        internal static Refreshed<T> Refresh<T>(Mode current, Mode? pending, Standings standings,
                                                List<KeyValuePair<Subject, T>> keyed)
        {
            var r = new Refreshed<T> { Mode = current, Pending = pending };
            if (pending.HasValue)
            {
                Restore outcome = Resolve(pending.Value, standings);
                r.Outcome = outcome;
                switch (outcome)
                {
                    case Restore.Apply:
                        r.Mode = pending.Value;
                        r.Pending = null;
                        break;
                    case Restore.DropForSession:
                        r.Pending = null;
                        break;
                    // Keep: the fetch has not answered yet; try again next paint.
                }
            }
            r.Order = SortKeyed(keyed, r.Mode);
            return r;
        }

        private static List<T> SortKeyed<T>(List<KeyValuePair<Subject, T>> keyed, Mode mode)
        {
            var order = new List<T>(keyed == null ? 0 : keyed.Count);
            if (keyed == null) return order;
            keyed.Sort((x, y) => Compare(x.Key, y.Key, mode));
            foreach (var kv in keyed) order.Add(kv.Value);
            return order;
        }

        // ── self-test (EXECUTED by tools/client-rules-harness) ──────────────

        internal sealed class SelfTestResult
        {
            internal int Passed;
            internal int Failed;
            internal readonly StringBuilder Report = new StringBuilder();
        }

        /// <summary>A print of a top-100 active subject. Every field the tail
        /// reads is set, so a fixture only has to state what it is about.</summary>
        private static Subject P(string printId, string subjectId, int rank,
                                 bool inactive, bool rated, float rating)
        {
            return new Subject
            {
                PrintId = printId,
                CardId = "card-" + subjectId,
                EditionId = "1",
                MintedAt = "2026-09-01T00:00:00",
                Name = subjectId,
                RarityOrder = 4,
                Foil = false,
                Signed = false,
                EditionNo = 1,
                PoolRank = 1,
                MintBoardRank = 1,
                SubjectId = subjectId,
                Rank = rank,
                Inactive = inactive,
                Rated = rated,
                Rating = rating,
            };
        }

        private static int Sign(int n) { return n < 0 ? -1 : (n > 0 ? 1 : 0); }

        /// <summary>A print with a band and two flags; everything else the
        /// order reads comes from P.</summary>
        private static Subject K(string name, int rarityOrder, bool foil, bool signed)
        {
            var s = P("print-" + name, name, 1, false, true, 1000f);
            s.RarityOrder = rarityOrder;
            s.Foil = foil;
            s.Signed = signed;
            return s;
        }

        /// <summary>True when Rarity puts the first print before the second
        /// in both argument orders.</summary>
        private static bool RarerFirst(Subject rarer, Subject commoner)
        {
            return Compare(rarer, commoner, Mode.Rarity) < 0 && Compare(commoner, rarer, Mode.Rarity) > 0;
        }

        /// <summary>The Rarity key as it was before bug 459, kept only as the
        /// negative control of the 459 cases. Never called by anything that
        /// paints.</summary>
        private static int BandFirstBefore459(Subject a, Subject b)
        {
            int c = a.RarityOrder.CompareTo(b.RarityOrder); if (c != 0) return c;
            c = (b.Foil ? 1 : 0).CompareTo(a.Foil ? 1 : 0); if (c != 0) return c;
            return (b.Signed ? 1 : 0).CompareTo(a.Signed ? 1 : 0);
        }

        /// <summary>The cycler as it was before item 20: a hardcoded modulus
        /// over the first five members. Kept as the NEGATIVE CONTROL for the
        /// cycle cases — the measurement that shows the enum-derived length is
        /// doing work is that this one cannot reach the sixth mode (#391).
        /// Never called by anything that paints.</summary>
        private static Mode NextWithHardcodedFive(Mode current)
        {
            return (Mode)(((int)current + 1) % 5);
        }

        // ── the wire-to-order cases (bug 459 fix order 3) ───────────────────
        // Each case below runs the production path: PrintWireRules.ReadRarity
        // → BandKey → BandKnown → Compare, and Refresh. Each MUTANT is that
        // path with one named defect, kept only so a case can show it reds on
        // it. Never called by anything that paints.

        private delegate string RarityReader(string obj, out bool absent);
        private delegate void BandReader(string rarity, bool rarityAbsent, out int rarityOrder, out bool bandUnknown);
        private delegate Refreshed<string> RefreshFn(Mode current, Mode? pending, Standings standings,
                                                     List<KeyValuePair<Subject, string>> keyed);

        /// <summary>MUTANT 1: Rare and Uncommon swapped in RarityOrder.</summary>
        private static int RarityOrderRareUncommonSwapped(string r)
        {
            switch (r) { case "legendary": return 0; case "epic": return 1; case "rare": return 3; case "uncommon": return 2; default: return 4; }
        }

        /// <summary>MUTANT 2: `&amp;&amp; s.Rated` added to BandKnown.</summary>
        private static bool BandKnownRequiresRated(Subject s)
        {
            return !s.BandUnknown && s.Rated && s.RarityOrder >= 0 && s.RarityOrder < TierPct.Length;
        }

        /// <summary>MUTANT 3: the mode taken before the restore is resolved,
        /// so the old mode sorts the first refresh after a restore.</summary>
        private static Refreshed<T> RefreshModeBeforeResolve<T>(Mode current, Mode? pending, Standings standings,
                                                                List<KeyValuePair<Subject, T>> keyed)
        {
            var mode = current;                                   // the mutation
            var r = Refresh<T>(current, pending, standings, null);   // the restore step alone
            r.Order = SortKeyed(keyed, mode);
            return r;
        }

        /// <summary>The wire-to-order case's measurement: each wire object
        /// goes through `read` and `band` into a Subject (Rated is PcHas on
        /// subject_rating, as ParsePcPrint reads it), its key is printed as
        /// rarity|absent|order|unknown|known|rated, and the nine are sorted
        /// under Rarity. True when the keys (in input order) and the print
        /// ids (in sorted order) equal the hand-written expectations.</summary>
        private static bool WireCaseHolds(string[] wire, string[] wantKeys, string[] wantOrder,
                                          RarityReader read, BandReader band, Func<Subject, bool> known,
                                          out string got)
        {
            var subjects = new List<Subject>();
            var keys = new string[wire.Length];
            for (int i = 0; i < wire.Length; i++)
            {
                bool absent;
                string rarity = read(wire[i], out absent);
                int order; bool unknown;
                band(rarity, absent, out order, out unknown);
                string id = PrintWireRules.PcStr(PrintWireRules.PcTopLevel(wire[i], "print_id")) ?? "";
                bool rated = PrintWireRules.PcHas(wire[i], "subject_rating");
                string name = id.StartsWith("w-", StringComparison.Ordinal) ? id.Substring(2) : id;
                var s = P(id, name, 0, false, rated, rated ? 1500f : 0f);
                s.RarityOrder = order;
                s.BandUnknown = unknown;
                keys[i] = id + "=" + rarity + "|" + (absent ? 1 : 0) + "|" + order + "|" + (unknown ? 1 : 0)
                          + "|" + (known(s) ? 1 : 0) + "|" + (rated ? 1 : 0);
                subjects.Add(s);
            }
            subjects.Sort((x, y) => Compare(x, y, Mode.Rarity));
            var ids = new string[subjects.Count];
            for (int i = 0; i < subjects.Count; i++) ids[i] = subjects[i].PrintId;
            bool keysOk = keys.Length == wantKeys.Length;
            for (int i = 0; keysOk && i < keys.Length; i++) keysOk = keys[i] == wantKeys[i];
            bool orderOk = ids.Length == wantOrder.Length;
            for (int i = 0; orderOk && i < ids.Length; i++) orderOk = ids[i] == wantOrder[i];
            got = "keys-ok=" + keysOk + " order-ok=" + orderOk
                  + " keys=" + string.Join(",", keys) + " order=" + string.Join(",", ids);
            return keysOk && orderOk;
        }

        /// <summary>Three prints whose order under Name (aaa, bbb, ccc) and
        /// under RatingPosition (bbb at #1, aaa at #3, ccc off the board)
        /// differ, built fresh for each run because Refresh sorts in place.
        /// The input order is neither.</summary>
        private static List<KeyValuePair<Subject, string>> RefreshFixture()
        {
            var list = new List<KeyValuePair<Subject, string>>();
            foreach (var s in new[] {
                         P("p-ccc", "ccc", 0, false, true, 2000f),
                         P("p-aaa", "aaa", 3, false, true, 1500f),
                         P("p-bbb", "bbb", 1, false, true, 1400f) })
                list.Add(new KeyValuePair<Subject, string>(s, s.PrintId));
            return list;
        }

        /// <summary>One refresh through `fn` from current Name; true when the
        /// outcome, the mode and pending after it, and the emitted ids are
        /// the ones given.</summary>
        private static bool RefreshCaseHolds(RefreshFn fn, Mode? pending, Standings standings, bool withCollection,
                                             Restore? wantOutcome, Mode wantMode, Mode? wantPending, string wantIds,
                                             out string got)
        {
            var r = fn(Mode.Name, pending, standings, withCollection ? RefreshFixture() : null);
            string ids = string.Join(",", r.Order);
            got = "outcome=" + (r.Outcome.HasValue ? r.Outcome.Value.ToString() : "none")
                  + " mode=" + r.Mode + " pending=" + (r.Pending.HasValue ? r.Pending.Value.ToString() : "none")
                  + " ids=" + (ids.Length > 0 ? ids : "(none)");
            return r.Outcome == wantOutcome && r.Mode == wantMode && r.Pending == wantPending && ids == wantIds;
        }

        internal static SelfTestResult SelfTest()
        {
            var r = new SelfTestResult();

            // ── T1: the group key comes first ──────────────────────────────
            {
                var onBoard = P("p1", "aaa", 3, false, true, 1500f);
                var off = P("p2", "bbb", 0, false, true, 1900f);
                int before = Sign(Compare(onBoard, off, Mode.RatingPosition));
                // the mutation: the same subject, off the board
                var mutated = onBoard; mutated.Rank = 0;
                int after = Sign(Compare(mutated, off, Mode.RatingPosition));
                Check(r, "a ranked subject precedes an off-board subject",
                      before < 0, "cmp=" + before);
                Check(r, "off the board, the order flips (group key, not rating)",
                      after > 0, "cmp=" + after);
            }

            // ── T2: the boundary is inclusive at 100 ───────────────────────
            {
                var at100 = P("p1", "aaa", TOP_N, false, true, 1000f);
                var at101 = P("p2", "bbb", TOP_N + 1, false, true, 2500f);
                Check(r, "rank " + TOP_N + " is in the front group",
                      IsFront(at100), "front=" + IsFront(at100));
                Check(r, "rank " + (TOP_N + 1) + " is NOT in the front group",
                      !IsFront(at101), "front=" + IsFront(at101));
                Check(r, "the front card precedes the higher-rated card just outside",
                      Compare(at100, at101, Mode.RatingPosition) < 0,
                      "cmp=" + Compare(at100, at101, Mode.RatingPosition));
            }

            // ── T3: inactive is read even when a rank is present ───────────
            {
                var quiet = P("p1", "aaa", 5, true, true, 2000f);
                var active = P("p2", "bbb", 90, false, true, 1200f);
                Check(r, "rank 5 AND inactive sorts to the back",
                      Compare(quiet, active, Mode.RatingPosition) > 0,
                      "cmp=" + Compare(quiet, active, Mode.RatingPosition));
                // the mutation: clear the activity flag on the SAME fixture
                var woken = quiet; woken.Inactive = false;
                Check(r, "clearing inactive on the same fixture makes it front",
                      Compare(woken, active, Mode.RatingPosition) < 0,
                      "cmp=" + Compare(woken, active, Mode.RatingPosition));
            }

            // ── T4: the back group reads the CURRENT rating ────────────────
            {
                // both off the board. Their mint-time numbers (MintBoardRank,
                // here standing in for the frozen fields on the print row) run
                // the opposite way to their current ratings, so a comparator
                // reading the frozen field produces the reversed sequence.
                var decayed = P("p1", "aaa", 0, false, true, 900f);
                decayed.MintBoardRank = 1; decayed.PoolRank = 1;
                var risen = P("p2", "bbb", 0, false, true, 2100f);
                risen.MintBoardRank = 400; risen.PoolRank = 400;
                Check(r, "the back group orders by current rating, descending",
                      Compare(risen, decayed, Mode.RatingPosition) < 0,
                      "cmp=" + Compare(risen, decayed, Mode.RatingPosition));
                Check(r, "the frozen mint numbers order the SAME pair the other way",
                      Compare(risen, decayed, Mode.Position) > 0,
                      "cmp=" + Compare(risen, decayed, Mode.Position));
            }

            // ── T5: unrated is not rating 0 ────────────────────────────────
            {
                var unrated = P("p1", "aaa", 0, false, false, 0f);
                var zeroRated = P("p2", "bbb", 0, false, true, 0f);
                Check(r, "an unrated subject sorts behind a rated one on 0",
                      Compare(unrated, zeroRated, Mode.RatingPosition) > 0,
                      "cmp=" + Compare(unrated, zeroRated, Mode.RatingPosition));
                // the mutation: give the unrated subject a rating row at 0
                var nowRated = unrated; nowRated.Rated = true;
                Check(r, "the same subject, now rated at 0, ties on rating and falls to the tail",
                      Compare(nowRated, zeroRated, Mode.RatingPosition) < 0,
                      "cmp=" + Compare(nowRated, zeroRated, Mode.RatingPosition));
            }

            // ── T6: copies of one subject stay adjacent ────────────────────
            {
                var third = P("p3", "aaa", 0, false, true, 1400f);   // a different subject, between them by rating
                third.SubjectId = "mmm"; third.Name = "mmm"; third.CardId = "card-mmm"; third.Rating = 1400f;
                var copyA = P("p1", "aaa", 0, false, true, 1500f);
                var copyB = P("p2", "aaa", 0, false, true, 1500f);
                copyB.RarityOrder = 0;   // a rarer copy of the same card
                bool adjacent = Compare(copyA, third, Mode.RatingPosition) < 0
                                && Compare(copyB, third, Mode.RatingPosition) < 0;
                Check(r, "two copies of one subject sit together, not split by a third",
                      adjacent, "a<t=" + Compare(copyA, third, Mode.RatingPosition)
                                + " b<t=" + Compare(copyB, third, Mode.RatingPosition));
                int withRarity = Sign(Compare(copyA, copyB, Mode.RatingPosition));
                // the mutation: swap the rarities of the two copies
                var swapA = copyA; swapA.RarityOrder = 0;
                var swapB = copyB; swapB.RarityOrder = 4;
                int swapped = Sign(Compare(swapA, swapB, Mode.RatingPosition));
                Check(r, "copies order by the shared tail, and swapping rarity flips them",
                      withRarity > 0 && swapped < 0,
                      "before=" + withRarity + " after=" + swapped);
            }

            // ── T7: the order is total under every mode ────────────────────
            {
                var a = P("p1", "aaa", 7, false, true, 1500f);
                var b = P("p2", "aaa", 7, false, true, 1500f);   // equal in every key but the print id
                foreach (Mode m in (Mode[])Enum.GetValues(typeof(Mode)))
                {
                    Check(r, "the order is total under " + m + " (only the print id differs)",
                          Compare(a, b, m) < 0 && Compare(b, a, m) > 0,
                          "ab=" + Compare(a, b, m) + " ba=" + Compare(b, a, m));
                }
                var same = a;
                Check(r, "a print compares equal to itself",
                      Compare(a, same, Mode.RatingPosition) == 0,
                      "cmp=" + Compare(a, same, Mode.RatingPosition));
            }

            // ── T8: the cycler offers the sort only when standings are there ─
            {
                Check(r, "Next skips RatingPosition when the answer carried no standings",
                      Next(Mode.Position, Standings.Absent) == Mode.Name,
                      "next=" + Next(Mode.Position, Standings.Absent));
                Check(r, "Next skips RatingPosition before any answer has been read",
                      Next(Mode.Position, Standings.Unknown) == Mode.Name,
                      "next=" + Next(Mode.Position, Standings.Unknown));
                // the mutation: the same call with standings present
                Check(r, "the same call returns RatingPosition once standings are present",
                      Next(Mode.Position, Standings.Present) == Mode.RatingPosition,
                      "next=" + Next(Mode.Position, Standings.Present));
                Check(r, "Offers agrees with Next about what is available",
                      !Offers(Mode.RatingPosition, Standings.Absent)
                      && !Offers(Mode.RatingPosition, Standings.Unknown)
                      && Offers(Mode.RatingPosition, Standings.Present)
                      && Offers(Mode.Name, Standings.Absent),
                      "absent=" + Offers(Mode.RatingPosition, Standings.Absent)
                      + " present=" + Offers(Mode.RatingPosition, Standings.Present));
            }

            // ── T9: the cycle length comes from the enum ───────────────────
            {
                var members = (Mode[])Enum.GetValues(typeof(Mode));
                var seen = new List<Mode>();
                Mode at = Mode.Name;
                for (int i = 0; i < members.Length * 2; i++)
                {
                    at = Next(at, Standings.Present);
                    if (at == Mode.Name) break;
                    seen.Add(at);
                }
                Check(r, "the cycle visits every member and returns to Name",
                      at == Mode.Name && seen.Count == members.Length - 1,
                      "visited=" + seen.Count + " of " + (members.Length - 1) + " back-at=" + at);
                // the negative control: the "% 5" cycler this replaced, run
                // over the same enum. It can never reach the sixth member, so
                // a length taken from a literal is measurably different.
                var oldSeen = new List<Mode>();
                Mode oldAt = Mode.Name;
                for (int i = 0; i < members.Length * 2; i++)
                {
                    oldAt = NextWithHardcodedFive(oldAt);
                    if (oldAt == Mode.Name) break;
                    oldSeen.Add(oldAt);
                }
                Check(r, "a hardcoded modulus cannot reach the sixth mode (control)",
                      !oldSeen.Contains(Mode.RatingPosition) && seen.Contains(Mode.RatingPosition),
                      "old=" + oldSeen.Count + " new=" + seen.Count);
            }

            // ── T10: the deferred restore, all three standings ─────────────
            {
                Check(r, "a pending RatingPosition SURVIVES the pre-fetch paint",
                      Resolve(Mode.RatingPosition, Standings.Unknown) == Restore.Keep,
                      "resolve=" + Resolve(Mode.RatingPosition, Standings.Unknown));
                Check(r, "it applies once standings are present",
                      Resolve(Mode.RatingPosition, Standings.Present) == Restore.Apply,
                      "resolve=" + Resolve(Mode.RatingPosition, Standings.Present));
                Check(r, "it is dropped for the session when the answer carried none",
                      Resolve(Mode.RatingPosition, Standings.Absent) == Restore.DropForSession,
                      "resolve=" + Resolve(Mode.RatingPosition, Standings.Absent));
                // the negative control: a resolver that folds Unknown into
                // Absent passes the other two and reds only the first, which
                // is why all three are run.
                Check(r, "folding Unknown into Absent would change the first outcome (control)",
                      Resolve(Mode.RatingPosition, Standings.Unknown)
                      != Resolve(Mode.RatingPosition, Standings.Absent),
                      "unknown=" + Resolve(Mode.RatingPosition, Standings.Unknown)
                      + " absent=" + Resolve(Mode.RatingPosition, Standings.Absent));
                // an ungated mode never waits on an answer that may never come
                foreach (Mode m in (Mode[])Enum.GetValues(typeof(Mode)))
                {
                    if (RequiresStandings(m)) continue;
                    Check(r, "a stored " + m + " applies immediately under Unknown",
                          Resolve(m, Standings.Unknown) == Restore.Apply,
                          "resolve=" + Resolve(m, Standings.Unknown));
                }
                // no outcome writes the config: the enum has exactly the three
                // members, so a "persist the fallback" member cannot be added
                // without failing here.
                var outcomes = Enum.GetNames(typeof(Restore));
                Array.Sort(outcomes, StringComparer.Ordinal);
                Check(r, "Restore has exactly Keep/Apply/DropForSession and no write outcome",
                      outcomes.Length == 3 && outcomes[0] == "Apply"
                      && outcomes[1] == "DropForSession" && outcomes[2] == "Keep",
                      "outcomes={" + string.Join(",", outcomes) + "}");
            }

            // ── the stored name, and what an unreadable one falls back to ──
            {
                Check(r, "a stored member name round-trips",
                      Parse(NameOf(Mode.RatingPosition), Mode.Name) == Mode.RatingPosition,
                      "parsed=" + Parse(NameOf(Mode.RatingPosition), Mode.Name));
                Check(r, "an unknown name falls back",
                      Parse("Nonsense", Mode.Name) == Mode.Name
                      && Parse("", Mode.Name) == Mode.Name
                      && Parse(null, Mode.Name) == Mode.Name,
                      "nonsense=" + Parse("Nonsense", Mode.Name));
                // the mutation Enum.TryParse alone would pass: a decimal
                // string names no member, and must not become one.
                Check(r, "a numeric string is not a member name",
                      Parse("7", Mode.Name) == Mode.Name && Parse("5", Mode.Name) == Mode.Name,
                      "seven=" + Parse("7", Mode.Name) + " five=" + Parse("5", Mode.Name));
                Check(r, "the stored value is a name, never an ordinal",
                      NameOf(Mode.RatingPosition) == "RatingPosition",
                      "name=" + NameOf(Mode.RatingPosition));
            }

            // ── mixed-case subject ids only ever decide an unrated pair ────
            {
                var upper = P("p1", "AAA", 0, false, false, 0f);
                var lower = P("p2", "bbb", 0, false, false, 0f);
                Check(r, "two unrated subjects order by subject id, ordinally",
                      Sign(Compare(upper, lower, Mode.RatingPosition))
                      == Sign(string.CompareOrdinal("AAA", "bbb")),
                      "cmp=" + Compare(upper, lower, Mode.RatingPosition));
            }

            // ── bug 459: Rarity sorts by the true odds, rarest first ───────
            // Each pair is named so the alphabetical tail would put the
            // SECOND first: a pass means the odds decided, not the tail. Each
            // prints both comparisons as its measurement.
            {
                var x1 = K("zzz", 1, true, false); var y1 = K("aaa", 0, false, false);
                Check(r, "a foil Epic precedes a plain Legendary", RarerFirst(x1, y1),
                      "ab=" + Compare(x1, y1, Mode.Rarity) + " ba=" + Compare(y1, x1, Mode.Rarity));
                var x2 = K("zzz", 4, false, true); var y2 = K("aaa", 0, false, false);
                Check(r, "a signed Common precedes a plain Legendary", RarerFirst(x2, y2),
                      "ab=" + Compare(x2, y2, Mode.Rarity) + " ba=" + Compare(y2, x2, Mode.Rarity));
                var x3 = K("zzz", 2, true, false); var y3 = K("aaa", 4, true, false);
                Check(r, "a foil Rare precedes a foil Common", RarerFirst(x3, y3),
                      "ab=" + Compare(x3, y3, Mode.Rarity) + " ba=" + Compare(y3, x3, Mode.Rarity));
                var x4 = K("zzz", 0, false, false); var y4 = K("aaa", 1, false, false);
                Check(r, "a plain Legendary still precedes a plain Epic", RarerFirst(x4, y4),
                      "ab=" + Compare(x4, y4, Mode.Rarity) + " ba=" + Compare(y4, x4, Mode.Rarity));
                var x5 = K("zzz", 1, false, true); var y5 = K("aaa", 0, true, false);
                Check(r, "a signed Epic precedes a foil Legendary (1.75e-3 vs 2.5e-3 pct)", RarerFirst(x5, y5),
                      "ab=" + Compare(x5, y5, Mode.Rarity) + " ba=" + Compare(y5, x5, Mode.Rarity));
                var x6 = K("zzz", 4, true, true); var y6 = K("aaa", 0, false, true);
                Check(r, "a foil and signed Common precedes a signed Legendary", RarerFirst(x6, y6),
                      "ab=" + Compare(x6, y6, Mode.Rarity) + " ba=" + Compare(y6, x6, Mode.Rarity));

                // An unknown band sorts after every known print, whatever its
                // flags, and two unknown bands are ordered by the shared tail
                // alone. The foil-and-signed unknown is named so the tail puts
                // it SECOND to the plain unknown, which the chance would not.
                var unkFs = K("bbb", 4, true, true); unkFs.BandUnknown = true;
                var unkPlain = K("aaa", 4, false, false); unkPlain.BandUnknown = true;
                var outOfTable = K("ccc", 9, true, false);   // flag clear, index outside the table
                var plainCommon = K("zzz", 4, false, false);  // the commonest known kind
                // the control: the same foil-and-signed print with its band known
                // reads as a Common and leads the plain Common
                var knownFs = unkFs; knownFs.BandUnknown = false;
                int unkVsCommon = Compare(unkFs, plainCommon, Mode.Rarity);
                int commonVsUnk = Compare(plainCommon, unkFs, Mode.Rarity);
                int ootVsCommon = Compare(outOfTable, plainCommon, Mode.Rarity);
                int twoUnknown = Compare(unkPlain, unkFs, Mode.Rarity);
                int knownVsCommon = Compare(knownFs, plainCommon, Mode.Rarity);
                Check(r, "an unknown band sorts after every known print, and two unknown bands skip the chance",
                      unkVsCommon > 0 && commonVsUnk < 0 && ootVsCommon > 0 && twoUnknown < 0 && knownVsCommon < 0,
                      "unk-vs-common=" + unkVsCommon + " common-vs-unk=" + commonVsUnk
                      + " out-of-table-vs-common=" + ootVsCommon + " plain-unk-vs-fs-unk=" + twoUnknown
                      + " control-known=" + knownVsCommon);

                // The twenty kinds of print have twenty different chances, so
                // the odds alone order every pair of kinds.
                var seen = new HashSet<double>();
                for (int band = 0; band < TierPct.Length; band++)
                    for (int fl = 0; fl < 4; fl++)
                        seen.Add(PrintChance(K("k", band, (fl & 1) != 0, (fl & 2) != 0)));
                Check(r, "the twenty kinds of print have distinct chances",
                      seen.Count == TierPct.Length * 4, "distinct=" + seen.Count);

                // NEGATIVE CONTROL (#391): the order before 459 (band, then
                // foil, then signed) puts the plain Legendary first, so the
                // first case measures the change.
                var foilEpic = K("zzz", 1, true, false);
                var plainLeg = K("aaa", 0, false, false);
                Check(r, "control: the band-first order puts the Legendary first",
                      BandFirstBefore459(plainLeg, foilEpic) < 0 && Compare(foilEpic, plainLeg, Mode.Rarity) < 0,
                      "old=" + BandFirstBefore459(plainLeg, foilEpic));
            }

            // ── bug 459 (a): the twenty kinds against an order written by hand ─
            // The expected order is a literal, worked out from today's odds and
            // NOT computed by PrintChance, so a wrong lookup in PrintChance
            // cannot move it. test_binder_rarity_odds_client.py parses this
            // literal and requires it to equal the order the server's own
            // numbers give. L E R U C = the five bands, f = foil, s = signed.
            {
                string[] rarestFirst = {
                    "L fs", "E fs", "R fs", "U fs", "C fs", "L s", "E s", "L f", "R s", "U s",
                    "E f", "C s", "R f", "U f", "C f", "L", "E", "R", "U", "C" };
                const string bandLetters = "LERUC";
                var kinds = new List<Subject>();
                for (int band = 0; band < bandLetters.Length; band++)
                    for (int fl = 0; fl < 4; fl++)
                    {
                        bool foil = (fl & 1) != 0, signed = (fl & 2) != 0;
                        string flags = (foil ? "f" : "") + (signed ? "s" : "");
                        kinds.Add(K(bandLetters[band] + (flags.Length > 0 ? " " + flags : ""), band, foil, signed));
                    }
                kinds.Sort((x, y) => Compare(x, y, Mode.Rarity));
                var got = new string[kinds.Count];
                for (int i = 0; i < kinds.Count; i++) got[i] = kinds[i].Name;
                int firstDiff = got.Length == rarestFirst.Length ? -1 : 0;
                for (int i = 0; firstDiff < 0 && i < got.Length; i++)
                    if (got[i] != rarestFirst[i]) firstDiff = i;
                Check(r, "the twenty kinds sort in the order written out by hand",
                      got.Length == 20 && firstDiff < 0,
                      "first-diff=" + firstDiff + " order=" + string.Join(",", got));
            }

            // ── bug 459 (b): a seeded binder the size of a real snapshot ───
            // 240 prints: every band and every flag mix ten times, plus unknown
            // bands (some flagged unknown, some with an index outside the
            // table), names that collide so the tail runs deep, and a fixed
            // shuffle. A plain LCG, not System.Random, so the set is the same
            // on every runtime.
            {
                uint seed = 459u;
                var set = new List<Subject>();
                var mixes = new bool[6, 4];
                for (int i = 0; i < 240; i++)
                {
                    seed = seed * 1664525u + 1013904223u;
                    int band = i % 6;                   // 5 = an unknown band
                    int fl = (i / 6) % 4;
                    var s = K("n" + ((seed >> 16) % 9u), band == 5 ? 4 : band, (fl & 1) != 0, (fl & 2) != 0);
                    s.PrintId = "p" + i.ToString("D3");
                    s.MintedAt = "2026-09-" + (1u + (seed >> 8) % 28u).ToString("D2") + "T00:00:00";
                    if (band == 5)
                    {
                        if (((seed >> 4) & 1u) == 0u) s.BandUnknown = true;
                        else s.RarityOrder = 9;
                    }
                    mixes[band, fl] = true;
                    set.Add(s);
                }
                for (int i = set.Count - 1; i > 0; i--)
                {
                    seed = seed * 1664525u + 1013904223u;
                    int j = (int)((seed >> 8) % (uint)(i + 1));
                    var t = set[i]; set[i] = set[j]; set[j] = t;
                }
                set.Sort((x, y) => Compare(x, y, Mode.Rarity));

                int mixCount = 0;
                foreach (bool m in mixes) if (m) mixCount++;
                int known = 0, unknown = 0, drops = 0, unknownBeforeKnown = 0, nonStrict = 0;
                bool seenUnknown = false;
                for (int i = 0; i < set.Count; i++)
                {
                    bool k = BandKnown(set[i]);
                    if (k) { known++; if (seenUnknown) unknownBeforeKnown++; }
                    else { unknown++; seenUnknown = true; }
                    if (i > 0 && k && BandKnown(set[i - 1]) && PrintChance(set[i - 1]) > PrintChance(set[i])) drops++;
                }
                for (int i = 0; i < set.Count; i++)
                    for (int j = i + 1; j < set.Count; j++)
                        if (!(Compare(set[i], set[j], Mode.Rarity) < 0 && Compare(set[j], set[i], Mode.Rarity) > 0))
                            nonStrict++;
                Check(r, "a seeded binder of 240 prints: the chance never falls among known prints, unknown bands come last, and the order is total",
                      set.Count >= 200 && mixCount == 24 && known > 0 && unknown > 0
                      && drops == 0 && unknownBeforeKnown == 0 && nonStrict == 0,
                      "n=" + set.Count + " mixes=" + mixCount + " known=" + known + " unknown=" + unknown
                      + " drops=" + drops + " unknown-before-known=" + unknownBeforeKnown
                      + " non-strict-pairs=" + nonStrict);
            }

            // ── bug 459 (c): a genuine tie on the chance ───────────────────
            {
                var tieZ = K("zzz", 2, true, false);
                var tieA = K("aaa", 2, true, false);
                bool equalChance = PrintChance(tieZ) == PrintChance(tieA);
                int az = Compare(tieA, tieZ, Mode.Rarity), za = Compare(tieZ, tieA, Mode.Rarity);
                // the mutation: swap the two names, and the tail flips the pair
                var swapZ = tieZ; swapZ.Name = "aaa";
                var swapA = tieA; swapA.Name = "zzz";
                int swapped = Compare(swapA, swapZ, Mode.Rarity);
                Check(r, "two prints of one kind tie on the chance and are ordered by the tail",
                      equalChance && az < 0 && za > 0 && swapped > 0,
                      "equal-chance=" + equalChance + " az=" + az + " za=" + za + " swapped=" + swapped);
            }

            // ── bug 459 fix order 3 (M1, C5): wire value → key → order ──────
            // Nine print rows as the server writes them go through the
            // production parse (PrintWireRules.ReadRarity), the band key
            // (BandKey), BandKnown and Compare. The keys and the order are
            // written out by hand from the rule as it stands, NOT computed:
            // rarity|absent|order|unknown|known|rated. Names run against the
            // order (zz first), so a sort that fell to the tail would put
            // ss-mythic first. The unrated Rare sorts beside the rated Rare:
            // the Rarity sort never reads Rated.
            {
                string[] wire = {
                    "{\"print_id\":\"w-ss-mythic\",\"rarity\":\"mythic\",\"subject_rating\":1500}",
                    "{\"print_id\":\"w-vv-common\",\"rarity\":\"common\",\"subject_rating\":1500}",
                    "{\"print_id\":\"w-tt-null\",\"rarity\":null,\"subject_rating\":1500}",
                    "{\"print_id\":\"w-xx-rare-unrated\",\"rarity\":\"rare\"}",
                    "{\"print_id\":\"w-zz-legendary\",\"rarity\":\"legendary\",\"subject_rating\":1500}",
                    "{\"print_id\":\"w-uu-missing\",\"subject_rating\":1500}",
                    "{\"print_id\":\"w-ww-uncommon\",\"rarity\":\"uncommon\",\"subject_rating\":1500}",
                    "{\"print_id\":\"w-yy-epic\",\"rarity\":\"epic\",\"subject_rating\":1500}",
                    "{\"print_id\":\"w-xx-rare\",\"rarity\":\"rare\",\"subject_rating\":1500}" };
                string[] wantKeys = {
                    "w-ss-mythic=mythic|0|4|1|0|1",
                    "w-vv-common=common|0|4|0|1|1",
                    "w-tt-null=common|1|4|1|0|1",
                    "w-xx-rare-unrated=rare|0|2|0|1|0",
                    "w-zz-legendary=legendary|0|0|0|1|1",
                    "w-uu-missing=common|1|4|1|0|1",
                    "w-ww-uncommon=uncommon|0|3|0|1|1",
                    "w-yy-epic=epic|0|1|0|1|1",
                    "w-xx-rare=rare|0|2|0|1|1" };
                string[] wantOrder = {
                    "w-zz-legendary", "w-yy-epic", "w-xx-rare", "w-xx-rare-unrated", "w-ww-uncommon",
                    "w-vv-common", "w-ss-mythic", "w-tt-null", "w-uu-missing" };

                RarityReader prodRead = PrintWireRules.ReadRarity;
                BandReader prodBand = BandKey;
                Func<Subject, bool> prodKnown = BandKnown;
                string gotProd;
                bool prodOk = WireCaseHolds(wire, wantKeys, wantOrder, prodRead, prodBand, prodKnown, out gotProd);
                Check(r, "wire to order: the five bands, a missing key, JSON null, an unfamiliar band and an unrated Rare parse, key and sort as written by hand",
                      prodOk, gotProd);

                // MUTANT 1: Rare and Uncommon swapped in RarityOrder
                BandReader swappedBand = (string rw, bool ab, out int ord, out bool unk) =>
                {
                    BandKey(rw, ab, out ord, out unk);
                    ord = RarityOrderRareUncommonSwapped(rw);
                };
                string got1;
                bool mut1 = WireCaseHolds(wire, wantKeys, wantOrder, prodRead, swappedBand, prodKnown, out got1);
                Check(r, "mutant 1, Rare and Uncommon swapped in RarityOrder, reds the wire-to-order case",
                      prodOk && !mut1, "claim=" + (prodOk ? "green" : "red") + " mutant=" + (mut1 ? "green" : "red") + " " + got1);

                // MUTANT 2: `&& s.Rated` added to BandKnown
                string got2;
                bool mut2 = WireCaseHolds(wire, wantKeys, wantOrder, prodRead, prodBand, BandKnownRequiresRated, out got2);
                Check(r, "mutant 2, && s.Rated added to BandKnown, reds the wire-to-order case",
                      prodOk && !mut2, "claim=" + (prodOk ? "green" : "red") + " mutant=" + (mut2 ? "green" : "red") + " " + got2);

                // MUTANT 5: the parse's `absent` always false
                RarityReader neverAbsent = (string obj, out bool ab) =>
                {
                    string rw = PrintWireRules.ReadRarity(obj, out ab);
                    ab = false;
                    return rw;
                };
                string got5;
                bool mut5 = WireCaseHolds(wire, wantKeys, wantOrder, neverAbsent, prodBand, prodKnown, out got5);
                Check(r, "mutant 5, absent always false in ReadRarity, reds the wire-to-order case",
                      prodOk && !mut5, "claim=" + (prodOk ? "green" : "red") + " mutant=" + (mut5 ? "green" : "red") + " " + got5);
            }

            // ── bug 459 fix order 3 (M2): the refresh after a mode restore ──
            // Refresh from current Name with RatingPosition pending, under the
            // three standings that give the three outcomes, and once with no
            // collection. Name orders p-aaa,p-bbb,p-ccc; RatingPosition orders
            // p-bbb,p-aaa,p-ccc. Expectations written by hand.
            {
                RefreshFn prodRefresh = Refresh<string>;
                string gotA;
                bool applyOk = RefreshCaseHolds(prodRefresh, Mode.RatingPosition, Standings.Present, true,
                                                Restore.Apply, Mode.RatingPosition, null, "p-bbb,p-aaa,p-ccc", out gotA);
                Check(r, "refresh, Apply: the first refresh after a restore sorts under the restored mode and emits its ids",
                      applyOk, gotA);

                string gotK;
                bool keepOk = RefreshCaseHolds(prodRefresh, Mode.RatingPosition, Standings.Unknown, true,
                                               Restore.Keep, Mode.Name, Mode.RatingPosition, "p-aaa,p-bbb,p-ccc", out gotK);
                Check(r, "refresh, Keep: the restore stays pending and the current mode sorts",
                      keepOk, gotK);

                string gotD;
                bool dropOk = RefreshCaseHolds(prodRefresh, Mode.RatingPosition, Standings.Absent, true,
                                               Restore.DropForSession, Mode.Name, null, "p-aaa,p-bbb,p-ccc", out gotD);
                Check(r, "refresh, DropForSession: the restore is cleared and the current mode sorts",
                      dropOk, gotD);

                string gotN;
                bool noColOk = RefreshCaseHolds(prodRefresh, Mode.RatingPosition, Standings.Present, false,
                                                Restore.Apply, Mode.RatingPosition, null, "", out gotN);
                Check(r, "refresh with no collection yet: the restore still applies, and no ids are emitted",
                      noColOk, gotN);

                // MUTANT 3: the mode taken before Resolve
                RefreshFn modeFirst = RefreshModeBeforeResolve<string>;
                string got3;
                bool mut3 = RefreshCaseHolds(modeFirst, Mode.RatingPosition, Standings.Present, true,
                                             Restore.Apply, Mode.RatingPosition, null, "p-bbb,p-aaa,p-ccc", out got3);
                Check(r, "mutant 3, the mode taken before Resolve, reds the Apply refresh case",
                      applyOk && !mut3, "claim=" + (applyOk ? "green" : "red") + " mutant=" + (mut3 ? "green" : "red") + " " + got3);
            }

            return r;
        }

        private static void Check(SelfTestResult r, string name, bool ok, string got)
        {
            if (ok) r.Passed++; else r.Failed++;
            r.Report.Append(ok ? "PASS" : "FAIL").Append(" | case=").Append(name)
                    .Append(" | got=").Append(got ?? "(null)").Append('\n');
        }
    }
}

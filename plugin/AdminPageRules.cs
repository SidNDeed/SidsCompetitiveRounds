using System;
using System.Collections.Generic;
using System.Globalization;
using System.Text;

namespace CompetitiveRounds
{
    /// <summary>The words of the admin pages: what each tile, drawing and row
    /// says of an answer. Every number on the Overview is one key of the
    /// contract, unchanged but for its form; the sums and differences that are
    /// not are named in their methods. Unity-free; the client harness runs it
    /// over every language (suite "adminpages"), so a text that does not fit
    /// its place is red there.</summary>
    internal static partial class AdminPageRules
    {
        private static readonly CultureInfo Inv = CultureInfo.InvariantCulture;

        // ---- geometry the texts must fit (canvas units, 1920 wide) --------------

        /// <summary>One of the Overview's two columns, inside its block's padding.</summary>
        internal const int BlockWidth = 882;
        /// <summary>One of the Server page's three columns.</summary>
        internal const int ThirdWidth = 600;
        internal const int TitlePt = 15, TextPt = 12, ValuePt = 13, BigPt = 26;
        /// <summary>A tile's inside: five of them and four gaps of 8 in the row.</summary>
        internal const int TileWidth = 340;
        /// <summary>A tile's note may take two lines (the tiles' row is 102 high): the width two
        /// lines hold, less the widest word a wrap can leave at a line's end, and that word's bound.</summary>
        internal const int TileNoteWord = 120, TileNoteWidth = 2 * TileWidth - TileNoteWord;
        internal const int WaitLabelWidth = 200, WaitValueWidth = 260;
        internal const int VersionLabelWidth = 170, VersionValueWidth = 90;
        internal const int KindLabelWidth = 250, KindValueWidth = 60;
        internal const int LogTimeWidth = 130, LogWhoWidth = 190, LogWhatWidth = 250, LogWhomWidth = 230;
        internal const int LogPage = 50, LogSearchMax = 64;
        internal const double OverviewEverySeconds = 60.0;

        // ---- a number in words ---------------------------------------------------

        internal static string NotRecorded() { return I18n.Tr("not recorded yet"); }
        /// <summary>The word in the place of a number or a drawing that has none.
        /// "not recorded yet" is the word for a key or a route the server does not
        /// have: an answer stands and the key is absent, or the read was a 404. A
        /// read on its way, a failed read and a read that was never asked say so.</summary>
        internal static string NoneWord(bool answer, bool flight, bool failed, long code) { return NoneWord(ReadOf(answer, flight, failed, code)); }

        internal static string NoneWord(ReadSays s)
        {
            switch (s)
            {
                case ReadSays.Reading: return I18n.Tr("reading...");
                case ReadSays.Failed: return I18n.Tr("could not be read");
                case ReadSays.NotAsked: return I18n.Tr("not read yet");
                default: return NotRecorded();
            }
        }

        // ---- what a page shows of a read (RULING-ADMIN-UI-LOOK1 F1) ---------------------

        /// <summary>The state of one read as a page may show it. One rule for every
        /// answer that is not a good read: an earlier good answer stands WITH its
        /// time and the words say that the last read failed (Stale); with no good
        /// answer before, a 404 says the server has none ("not recorded yet",
        /// Missing) and any other failure that it could not be read. So an earlier
        /// number never stands under a sentence that says the server has none.</summary>
        internal enum ReadSays { NotAsked, Reading, Read, Stale, Missing, Failed }

        internal static ReadSays ReadOf(bool any, bool flight, bool failed, long code)
        {
            if (any) return failed ? ReadSays.Stale : ReadSays.Read;
            if (failed && code == 404) return ReadSays.Missing;
            if (flight) return ReadSays.Reading;
            return failed ? ReadSays.Failed : ReadSays.NotAsked;
        }

        internal static string NotMeasured() { return I18n.Tr("not measured on this server"); }

        internal static string N(int v) { return v.ToString(Inv); }
        internal static string N1(double v) { return v.ToString("0.#", Inv); }

        /// <summary>A number of the answer: the value as it stands, or the word
        /// that says why there is none.</summary>
        internal static string Num(AdminModel.Num v)
        {
            if (v.State == AdminModel.Have.Value) return v.Value == Math.Floor(v.Value) && Math.Abs(v.Value) <= AdminModel.MaxWhole ? ((long)v.Value).ToString(Inv) : N1(v.Value);
            return v.State == AdminModel.Have.Null ? NotMeasured() : NotRecorded();
        }

        /// <summary>How long ago, in words; "" for an unknown time.</summary>
        internal static string Age(DateTime? at, DateTime now)
        {
            if (!at.HasValue) return "";
            double s = (now - at.Value).TotalSeconds;
            if (s < 60) return I18n.Tr("just now");
            if (s < 3600) return I18n.TrF("{0} min ago", N((int)(s / 60)));
            if (s < 48 * 3600) return I18n.TrF("{0} h ago", N((int)(s / 3600)));
            return I18n.TrF("{0} days ago", N((int)(s / 86400)));
        }

        /// <summary>The time left until an end, in words.</summary>
        internal static string Left(DateTime until, DateTime now)
        {
            double s = (until - now).TotalSeconds;
            if (s <= 0) return I18n.Tr("ends now");
            if (s < 3600) return I18n.TrF("{0} min left", N(Math.Max(1, (int)(s / 60))));
            if (s < 48 * 3600) return I18n.TrF("{0} h left", N((int)(s / 3600)));
            return I18n.TrF("{0} days left", N((int)(s / 86400)));
        }

        /// <summary>How much of a span has passed, 0 to 1; null when its ends are
        /// not both known (or are no span).</summary>
        internal static float? Passed(DateTime? from, DateTime? until, DateTime now)
        {
            if (!from.HasValue || !until.HasValue || until.Value <= from.Value) return null;
            double f = (now - from.Value).TotalSeconds / (until.Value - from.Value).TotalSeconds;
            return (float)(f < 0 ? 0 : f > 1 ? 1 : f);
        }

        // ---- the five tiles --------------------------------------------------------

        internal const int Tiles = 5;

        internal static string TileTitle(int i)
        {
            switch (i)
            {
                case 0: return I18n.Tr("Online now");
                case 1: return I18n.Tr("Searching");
                case 2: return I18n.Tr("Games today");
                case 3: return I18n.Tr("Waiting for review");
                default: return I18n.Tr("Active bans");
            }
        }

        /// <summary>A tile's number. Searching is the sum of the four queues,
        /// Waiting the sum of the waiting pairs; the others are one key each.</summary>
        internal static string TileValue(int i, AdminModel.Overview o)
        {
            if (o == null) return NotRecorded();
            switch (i)
            {
                case 0: return Num(o.Online);
                case 1: return Num(QueueSum(o));
                case 2: return Num(o.GamesToday);
                case 3:
                    int? sum = AdminModel.WaitSum(o);
                    return sum.HasValue ? N(sum.Value) : NotRecorded();
                default: return Num(o.ActiveBans);
            }
        }

        /// <summary>Whether a tile's value is a number (TileValue gives one) or
        /// the words for a missing value.</summary>
        internal static bool TileIsNumber(int i, AdminModel.Overview o)
        {
            if (o == null) return false;
            switch (i)
            {
                case 0: return o.Online.Known;
                case 1: return QueueSum(o).Known;
                case 2: return o.GamesToday.Known;
                case 3: return AdminModel.WaitSum(o).HasValue;
                default: return o.ActiveBans.Known;
            }
        }

        /// <summary>F3: a tile's number stands in the big size on one line; the
        /// words for a missing value stand in the value size on at most two lines
        /// of the tile (TileWordLines), so they fit it in all five languages.</summary>
        internal static int TileValuePt(bool number) { return number ? BigPt : ValuePt; }
        internal const int TileWordLines = 2;
        /// <summary>The words' width in a tile: the tile less the words' insets (10 px left, 6 px right).</summary>
        internal const int TileWordWidth = TileWidth - 16;

        /// <summary>The four queues added up; unknown unless all four are known.</summary>
        internal static AdminModel.Num QueueSum(AdminModel.Overview o)
        {
            var q = new[] { o.Queue1v1, o.Queue2v2, o.Queue1v2, o.QueueFfa };
            double sum = 0;
            for (int i = 0; i < q.Length; i++)
            {
                if (!q[i].Known) return new AdminModel.Num { State = q[i].State };
                sum += q[i].Value;
            }
            return AdminModel.Num.Of(sum);
        }

        /// <summary>The small line under a tile's number; "" when there is nothing to say.</summary>
        internal static string TileNote(int i, AdminModel.Overview o, DateTime now)
        {
            if (o == null) return "";
            // M9 (CLIENT-FOLD-4-FIX2): each form is one template; the punctuation stands in it.
            switch (i)
            {
                case 0: return o.LiveGames.Known ? I18n.TrF("Games running now: {0}", Num(o.LiveGames)) : o.LiveGames.State == AdminModel.Have.Null ? I18n.Tr("running games: not measured on this server") : "";
                case 1: return QueueSum(o).Known ? I18n.TrF("1v1 {0}, 2v2 {1}, 1v2 {2}, FFA {3}", Num(o.Queue1v1), Num(o.Queue2v2), Num(o.Queue1v2), Num(o.QueueFfa)) : "";
                case 2:
                    if (!o.GamesToday.Known) return "";
                    return o.GamesAvg7.Known ? I18n.TrF("UTC day: {0}", Against(o.GamesToday, o.GamesAvg7)) : I18n.Tr("UTC day");
                case 3:
                    int? sum = AdminModel.WaitSum(o);
                    if (!sum.HasValue) return "";
                    string left = WaitLeftOut(o);
                    if (sum.Value == 0) return left.Length > 0 ? left : I18n.Tr("nothing waits");
                    string age = Age(AdminModel.WaitOldest(o), now);
                    if (age.Length == 0) return left;
                    return left.Length == 0 ? I18n.TrF("the oldest from {0}", age) : I18n.TrF("the oldest from {0}; {1}", age, left);
                default: return o.BansEnding.Known ? I18n.TrF("End within 7 days: {0}", Num(o.BansEnding)) : "";
            }
        }

        /// <summary>What the sum of the waiting things does not hold, by the
        /// bars' own words; "" when it holds every one of them.</summary>
        internal static string WaitLeftOut(AdminModel.Overview o)
        {
            var l = AdminModel.WaitLeftOut(o);
            if (l.Count == 0) return "";
            string words = WaitWord(l[0]);
            for (int i = 1; i < l.Count; i++) words = WordList(words, WaitWord(l[i]));
            return I18n.TrF("not counted: {0}", words);
        }

        /// <summary>A list of words, one more word at its end: the list's separator is
        /// the catalogue's (M9) where the locale has the entry; else, or when formatting fails, I18n.TrCF's
        /// own "{0}, {1}" (L5, FIX 1).</summary>
        internal static string WordList(string list, string word) { return I18n.TrCF("admin word list", "{0}, {1}", list, word); }

        /// <summary>Today against the mean of the seven full days before, with
        /// the difference in words.</summary>
        internal static string Against(AdminModel.Num today, AdminModel.Num mean)
        {
            if (!today.Known || !mean.Known) return "";
            double d = Math.Round(today.Value - mean.Value, 1);
            if (d > 0) return I18n.TrF("{0} more than the 7-day mean of {1}", N1(d), N1(mean.Value));
            if (d < 0) return I18n.TrF("{0} fewer than the 7-day mean of {1}", N1(-d), N1(mean.Value));
            return I18n.TrF("as many as the 7-day mean of {0}", N1(mean.Value));
        }

        // ---- the drawings ------------------------------------------------------------

        internal const int Blocks = 8;

        internal static string BlockTitle(int b)
        {
            switch (b)
            {
                case 0: return I18n.Tr("Games per day");
                case 1: return I18n.Tr("Online and searching by the hour");
                case 2: return I18n.Tr("What waits");
                case 3: return I18n.Tr("New players and disconnects per day");
                case 4: return I18n.Tr("Moderator actions per day");
                case 5: return I18n.Tr("Bans per month");
                case 6: return I18n.Tr("Players by version");
                default: return I18n.Tr("Last moderator actions");
            }
        }

        internal static string BlockUnit(int b)
        {
            switch (b)
            {
                case 0: return I18n.Tr("games, 30 UTC days");
                case 1: return I18n.Tr("players, 7 days");
                case 2: return I18n.Tr("a click opens the place");
                case 3: return I18n.Tr("per UTC day, 30 days");
                case 4: return I18n.Tr("actions, 30 UTC days");
                case 5: return I18n.Tr("bans written, 12 months");
                case 6: return I18n.Tr("signed in within 7 days");
                default: return I18n.Tr("a click opens the log");
            }
        }

        internal static string[] GameWords() { return new[] { I18n.Tr("1v1 ranked"), "2v2", "1v2", "FFA", I18n.Tr("Casual") }; }
        internal static string[] ModWords()
        {
            return new[] { I18n.Tr("Bans"), I18n.Tr("Mutes"), I18n.Tr("Deleted messages"), I18n.Tr("Results decided"), I18n.Tr("Reversed"), I18n.Tr("Other") };
        }
        /// <summary>Whether a row of the log is the record an Overview row names:
        /// the Overview gives the time and the action as the log shows it (its
        /// label; the stored word where a server has no label for it).</summary>
        internal static bool Sought(AdminModel.LogRow r, DateTime? at, string action)
        {
            return r != null && at.HasValue && r.At == at && !string.IsNullOrEmpty(action)
                && (string.Equals(r.Label, action, StringComparison.Ordinal) || string.Equals(r.Action, action, StringComparison.Ordinal));
        }

        /// <summary>The colour of one kind of moderator action: its group's, as of
        /// the contract of 24 Nov 2026 (the server's table is ACTION_GROUPS in
        /// admin_overview.py); grey for every other word.</summary>
        internal static int KindColour(string action)
        {
            switch (action)
            {
                case "ban": case "ban_length": case "ban_repeat": return AdminChartRules.Red;
                case "chat_mute": case "chat_automute": case "chat_mute_msg": return AdminChartRules.Gold;
                case "chat_delete": case "chat_purge_user": case "chat_purge_channel": return AdminChartRules.Blue;
                case "resolve_team_series": case "flag_review": case "flag_restoration_completed": case "record_exclude":
                case "quarantine_accept": case "quarantine_discard": case "quarantine_credit": return AdminChartRules.Orange;
                case "reverse_series": case "reverse_match": case "reverse_team_series": case "pc_trade_reverse": return AdminChartRules.Violet;
                default: return AdminChartRules.Grey;
            }
        }

        internal static string[] HourWords() { return new[] { I18n.Tr("Online"), I18n.Tr("Searching") }; }
        /// <summary>What the disconnect numbers do not hold (the contract's
        /// erratum 1, E3), beside the legend of their series.</summary>
        internal static string DisconnectNote() { return I18n.Tr("Disconnects do not include leaves from FFA games."); }

        internal static string[] NewWords() { return new[] { I18n.Tr("New players"), I18n.Tr("Disconnects") }; }

        /// <summary>One column in words: "11/24: 1v1 ranked 12, 2v2 3"; a part
        /// that was not read says so.</summary>
        internal static string Column(string when, string[] words, int?[][] series, int i)
        {
            // M9 (CLIENT-FOLD-4-FIX2): the column, each word with its number and the list are
            // templates of the catalogue.
            string list = "";
            for (int s = 0; s < words.Length; s++)
            {
                int? v = series != null && s < series.Length && series[s] != null && i >= 0 && i < series[s].Length ? series[s][i] : null;
                string item = I18n.TrCF("admin chart column item", "{0} {1}", words[s], v.HasValue ? N(v.Value) : I18n.Tr("no reading"));
                list = s == 0 ? item : WordList(list, item);
            }
            return I18n.TrCF("admin chart column", "{0}: {1}", when, list);
        }

        /// <summary>One column of one series: "2026-11: 14".</summary>
        internal static string One(string when, int?[] series, int i)
        {
            int? v = series != null && i >= 0 && i < series.Length ? series[i] : null;
            return I18n.TrCF("admin chart column", "{0}: {1}", when, v.HasValue ? N(v.Value) : I18n.Tr("no reading"));
        }

        // ---- what waits ------------------------------------------------------------

        internal static string WaitWord(int i)
        {
            switch (i)
            {
                case 0: return I18n.Tr("Player reports");
                case 1: return I18n.Tr("Bug reports");
                case 2: return I18n.Tr("Held results");
                case 3: return I18n.Tr("Flagged matches");
                case 4: return I18n.Tr("Mail reports (in Discord)");
                default: return I18n.Tr("Cosmetics");
            }
        }

        /// <summary>The waiting pairs with a place in the game to open: the mail
        /// reports are decided by the buttons of their Discord post.</summary>
        internal static bool WaitOpens(int i) { return i >= 0 && i < AdminModel.WaitKeys.Length && i != 4; }

        internal static string WaitValue(AdminModel.Wait w, DateTime now)
        {
            if (w == null) return NotRecorded();
            if (!w.Count.Known) return Num(w.Count);
            string age = w.Count.Int > 0 ? Age(w.At, now) : "";
            return age.Length > 0 ? I18n.TrF("{0}, the oldest from {1}", N(w.Count.Int), age) : N(w.Count.Int);
        }

        /// <summary>The Reviews page's line of what waits: the sum with what it
        /// does not hold, else the word that says why there is none. After a
        /// failed read the sum of the read before stands with its time (F1).</summary>
        internal static string ForReview(AdminModel.Overview o, string none, ReadSays read, string when)
        {
            int? sum = AdminModel.WaitSum(o);
            if (!sum.HasValue) return I18n.TrF("For review: {0}", none);
            string left = WaitLeftOut(o), n = N(sum.Value);
            if (read == ReadSays.Stale)
                return left.Length > 0 ? I18n.TrF("For review: {0}; {1} (as read at {2}; the last read failed)", n, left, when)
                                       : I18n.TrF("For review: {0} (as read at {1}; the last read failed)", n, when);
            return left.Length > 0 ? I18n.TrF("For review: {0}; {1}", n, left) : I18n.TrF("For review: {0}", n);
        }

        internal static string WaitLine(AdminModel.Overview o)
        {
            int? sum = AdminModel.WaitSum(o);
            if (!sum.HasValue) return "";
            string left = WaitLeftOut(o);
            if (left.Length > 0) return I18n.TrF("Waiting: {0}; {1}", N(sum.Value), left);
            return sum.Value == 0 ? I18n.Tr("nothing waits") : I18n.TrF("Waiting: {0}", N(sum.Value));
        }

        // ---- versions -----------------------------------------------------------------

        /// <summary>The index of the version that is current; -1 when it is not
        /// in the list.</summary>
        internal static int CurrentVersion(string[] versions, string current)
        {
            if (versions == null || string.IsNullOrEmpty(current)) return -1;
            for (int i = 0; i < versions.Length; i++) if (string.Equals(versions[i], current, StringComparison.Ordinal)) return i;
            return -1;
        }

        internal static string VersionWord(string version, bool current)
        {
            string v = version == "other" ? I18n.Tr("other") : version ?? "";
            return current ? I18n.TrF("{0} (current)", v) : v;   // F11: one template, no join
        }

        internal static int SumOf(int?[] values)
        {
            long s = 0;
            if (values != null) for (int i = 0; i < values.Length; i++) if (values[i].HasValue) s += values[i].Value;
            return (int)Math.Min(s, int.MaxValue);
        }

        // ---- server state in words ---------------------------------------------------

        internal static string Maintenance(AdminModel.Overview o, string none)
        {
            if (o == null || !o.Maintenance.Known) return I18n.TrF("Maintenance: {0}", o == null ? none : Num(o.Maintenance));
            return o.Maintenance.Int != 0 ? I18n.Tr("Maintenance: on, nobody can start a game") : I18n.Tr("Maintenance: off");
        }

        internal static string LockdownWord(bool locked) { return locked ? I18n.Tr("Chat is locked: nobody can write") : I18n.Tr("Chat is open"); }

        /// <summary>The lockdown's state with the time it was last changed and by
        /// whom: the newest lockdown record of the moderator log, read as every
        /// read is (F1: after a failed read the record of the read before stands
        /// and the words say the last read failed). Whole sentences, no glue (F4).</summary>
        internal static string Lockdown(bool locked, ReadSays read, string when, string who)
        {
            bool answered = read == ReadSays.Read || read == ReadSays.Stale;
            string since = !answered || string.IsNullOrEmpty(when) ? I18n.TrF("Last changed: {0}", NoneWord(read))
                : string.IsNullOrEmpty(who) ? I18n.TrF("Last changed {0}", when) : I18n.TrF("Last changed {0} by {1}", when, who);
            return LockdownWord(locked) + ". " + since + (read == ReadSays.Stale ? ". " + I18n.Tr("The last read failed.") : "");
        }

        /// <summary>The Server page's line under its state: whose read the
        /// maintenance and the versions are, and how old it is (F1).</summary>
        internal static string ServerLine(ReadSays read, string when)
        {
            switch (read)
            {
                case ReadSays.Read: return I18n.TrF("Maintenance and versions as the Overview read them, {0}", when);
                case ReadSays.Stale: return I18n.TrF("The last read failed; maintenance and versions are from {0}. Refresh below tries again.", when);
                case ReadSays.Missing: return I18n.Tr("This server has no overview yet: maintenance and versions read \"not recorded yet\".");
                case ReadSays.Failed: return I18n.Tr("Maintenance and versions could not be read. Refresh below tries again.");
                case ReadSays.Reading: return I18n.Tr("reading the overview...");
                default: return I18n.Tr("Maintenance and versions: not read yet. Refresh below reads them.");
            }
        }

        // ---- a list's state in words ------------------------------------------------------

        internal enum ListSays { NotAsked, Reading, Failed, Stale, None, Count }

        /// <summary>What a list may say. Before its own read answered it has no
        /// count and is not empty; a list whose newest read failed says so over
        /// the rows it has. M6 (CLIENT-FOLD-4-FIX2): after a failed read no number
        /// shows until a read succeeds, a retry in flight included; a read under
        /// way after a good one keeps the number. M3: a read given up (its host
        /// gone or its bound passed) counts as failed.</summary>
        internal static ListSays Says(bool read, bool failed, bool underWay, int count)
        {
            if (!read) return underWay ? ListSays.Reading : failed ? ListSays.Failed : ListSays.NotAsked;
            if (failed) return ListSays.Stale;
            return count == 0 ? ListSays.None : ListSays.Count;
        }
        internal static ListSays Says(AdminModel.ListState s, int count) { return Says(s.Read, s.Failed || s.GaveUp, s.UnderWay, count); }

        /// <summary>A list's caption: its name with its count, or with the words of
        /// its state. `none` is the list's own word for empty. A list whose newest
        /// read failed shows no number (F5): the rows of its last good read stand
        /// under its name with that read's time, `when`.</summary>
        internal static string ListHead(string name, ListSays s, int count, string none, string when)
        {
            // M9 (CLIENT-FOLD-4-FIX2): each form is one template with the name in its place.
            switch (s)
            {
                case ListSays.Count: return I18n.TrCF("admin list caption", "{0} ({1})", name, N(count));
                case ListSays.None: return I18n.TrCF("admin list caption", "{0}: {1}", name, none);
                case ListSays.Stale:
                    return count == 0 ? I18n.TrF("{0}: {1} (as read at {2}; the last read failed)", name, none, when)
                                      : I18n.TrF("{0} (as read at {1}; the last read failed)", name, when);
                default: return I18n.TrCF("admin list caption", "{0}: {1}", name, ListNone(s, none));
            }
        }

        /// <summary>The line that stands in an empty list's place.</summary>
        internal static string ListNone(ListSays s, string none)
        {
            switch (s)
            {
                case ListSays.None: return none;
                case ListSays.Reading: return I18n.Tr("reading the list...");
                case ListSays.Failed: case ListSays.Stale: return I18n.Tr("the list could not be read. Refresh below tries again.");
                case ListSays.NotAsked: return I18n.Tr("not read yet");
                default: return "";
            }
        }

        // ---- the older rows' words (RULING-ADMIN-UI-LOOK1 F4) ---------------------------

        /// <summary>A recent series' state in the viewer's language: the states the
        /// client knows by their words in the catalogue, any other as the server
        /// sent it.</summary>
        internal static string SeriesStatus(string status)
        {
            switch (status ?? "")
            {
                case "completed": return I18n.Tr("completed");
                case "active": return I18n.Tr("in progress");
                case "canceled":
                case "cancelled": return I18n.Tr("cancelled");
                case "abandoned": return I18n.Tr("abandoned");
                case "dc_incomplete": return I18n.Tr("incomplete after a disconnect");
                case "voided": return I18n.Tr("voided");
                default: return status ?? "";
            }
        }

        /// <summary>A chat mute picker's label in the viewer's language: the
        /// channel and length words the client writes; a language's own name
        /// (the channels' endonyms) stands as written.</summary>
        internal static string PickerWord(string w)
        {
            switch (w ?? "")
            {
                case "All channels": return I18n.Tr("All channels");
                case "Global": return I18n.Tr("Global");
                case "10 minutes": return I18n.Tr("10 minutes");
                case "1 hour": return I18n.Tr("1 hour");
                case "6 hours": return I18n.Tr("6 hours");
                case "1 day": return I18n.Tr("1 day");
                case "7 days": return I18n.Tr("7 days");
                case "30 days": return I18n.Tr("30 days");
                case "Permanent": return I18n.Tr("Permanent");
                default: return w ?? "";
            }
        }

        /// <summary>PickerWord of each label, in order (a picker's names and ids
        /// keep one length).</summary>
        internal static string[] PickerWords(string[] ws)
        {
            if (ws == null) return new string[0];
            var o = new string[ws.Length];
            for (int i = 0; i < ws.Length; i++) o[i] = PickerWord(ws[i]);
            return o;
        }

        // ---- a list's place on its page (RULING-ADMIN-UI-LOOK1 F6) ------------------------

        /// <summary>The least height a list with rows keeps when its page is full;
        /// past its place a list scrolls.</summary>
        internal const float ListMin = 80f;
        /// <summary>The share of its page a list may take at most (ORDER A1: each
        /// list of the Reviews page at most half the page; the same for the others).</summary>
        internal const float ListShare = 0.5f;

        /// <summary>The height of a list's rows as its scroll view stacks them:
        /// the rows and the space between each two.</summary>
        internal static float RowsHeight(IList<float> rows, float spacing)
        {
            float h = 0f; int n = 0;
            if (rows != null) for (int i = 0; i < rows.Count; i++) { if (rows[i] <= 0f) continue; h += rows[i]; n++; }
            return n == 0 ? 0f : h + spacing * (n - 1);
        }

        /// <summary>A list's place: exactly as high as its rows, so that the next
        /// list follows it with no band between them, and never higher than its
        /// share of the page (it scrolls past that, keeping ListMin at least).</summary>
        internal static float ListHeight(float rows, float page)
        {
            if (rows <= 0f) return 0f;
            return Math.Min(rows, Math.Max(ListMin, page * ListShare));
        }

        /// <summary>The least height of a list's place: its rows when they are
        /// fewer than ListMin, else ListMin.</summary>
        internal static float ListLeast(float rows) { return Math.Min(Math.Max(rows, 0f), ListMin); }

        // ---- the log -------------------------------------------------------------------

        internal static readonly int[] SpanHours = { 24, 7 * 24, 30 * 24, 0 };
        internal static string SpanWord(int i)
        {
            switch (i)
            {
                case 0: return I18n.Tr("24 hours");
                case 1: return I18n.Tr("7 days");
                case 2: return I18n.Tr("30 days");
                default: return I18n.Tr("All");
            }
        }

        /// <summary>The query of one page of the log, its credentials left out.
        /// Only the filters that are set are sent: the route refuses a parameter
        /// it does not know, and an empty one is none.</summary>
        internal static string LogQuery(string player, string action, string actor, string q, DateTime? since, string after, int limit, Func<string, string> escape)
        {
            var sb = new StringBuilder();
            sb.Append("limit=").Append(N(limit < 1 ? 1 : limit > 100 ? 100 : limit));
            Add(sb, "player", player, escape);
            Add(sb, "action", action, escape);
            Add(sb, "actor", actor, escape);
            string text = (q ?? "").Trim();
            if (text.Length > LogSearchMax) text = text.Substring(0, LogSearchMax);
            Add(sb, "q", text, escape);
            if (since.HasValue) Add(sb, "since", since.Value.ToUniversalTime().ToString("yyyy-MM-dd'T'HH:mm:ss'Z'", Inv), escape);
            Add(sb, "after", after, escape);
            return sb.ToString();
        }

        private static void Add(StringBuilder sb, string key, string value, Func<string, string> escape)
        {
            if (string.IsNullOrEmpty(value)) return;
            sb.Append('&').Append(key).Append('=').Append(escape == null ? value : escape(value));
        }

        /// <summary>Whom a record affects, in words: the names (the id where no
        /// name is known), else the thing it was done to.</summary>
        internal static string Whom(AdminModel.LogRow r)
        {
            if (r == null) return "";
            if (r.Players.Count > 0)
            {
                var sb = new StringBuilder();
                for (int i = 0; i < r.Players.Count; i++)
                {
                    if (i > 0) sb.Append(", ");
                    sb.Append(r.Players[i].Name.Length > 0 ? r.Players[i].Name : r.Players[i].SteamId);
                }
                return sb.ToString();
            }
            return r.TargetSteamId;
        }

        internal static string Who(AdminModel.LogRow r)
        {
            return r == null ? "" : r.ActorName.Length > 0 ? r.ActorName : r.Actor;
        }

        /// <summary>Why: the reason the record holds, else the server's plain sentence.</summary>
        internal static string Why(AdminModel.LogRow r)
        {
            return r == null ? "" : r.Reason.Length > 0 ? r.Reason : r.Sentence;
        }

        /// <summary>The whole record, one fact a line, for its details window.</summary>
        internal static string Details(AdminModel.LogRow r, string when)
        {
            if (r == null) return "";
            // M9 (CLIENT-FOLD-4-FIX2): each fact's line is one template, its label and colon in it.
            var sb = new StringBuilder();
            Line(sb, when, I18n.TrF("Time: {0}", when));
            string who = Who(r) + (r.Actor.Length > 0 && r.Actor != Who(r) ? " (" + r.Actor + ")" : "");
            Line(sb, who, I18n.TrF("Who: {0}", who));
            string what = r.Label.Length > 0 ? r.Label : r.Action;
            Line(sb, what, I18n.TrF("What: {0}", what));
            for (int i = 0; i < r.Players.Count; i++)
            {
                string whom = r.Players[i].Name.Length > 0 ? r.Players[i].Name + " (" + r.Players[i].SteamId + ")" : r.Players[i].SteamId;
                Line(sb, whom, i == 0 ? I18n.TrF("Whom: {0}", whom) : "    " + whom);
            }
            if (r.Players.Count == 0) Line(sb, r.TargetSteamId, I18n.TrF("Whom: {0}", r.TargetSteamId));
            Line(sb, r.TargetMatchId, I18n.TrF("Match: {0}", r.TargetMatchId));
            Line(sb, r.TargetSeriesId, I18n.TrF("Series: {0}", r.TargetSeriesId));
            Line(sb, r.Reason, I18n.TrF("Why: {0}", r.Reason));
            if (r.Sentence.Length > 0) sb.Append('\n').Append(r.Sentence).Append('\n');
            if (r.Details.Length > 0) sb.Append('\n').Append(r.Details).Append('\n');
            return sb.ToString().TrimEnd('\n');
        }

        /// <summary>One fact's whole line, when the fact has a value.</summary>
        private static void Line(StringBuilder sb, string value, string line)
        {
            if (string.IsNullOrEmpty(value)) return;
            sb.Append(line).Append('\n');
        }

        /// <summary>The caption of the table: which records of how many.</summary>
        internal static string LogCaption(AdminModel.Modlog m, int firstIndex)
        {
            if (m == null || !m.Read) return I18n.Tr("Moderator log");
            if (m.Rows.Count == 0) return I18n.Tr("Moderator log: no record matches");
            if (!m.Total.Known) return I18n.TrF("Moderator log: {0} to {1}", N(firstIndex + 1), N(firstIndex + m.Rows.Count));
            return I18n.TrF("Moderator log: {0} to {1} of {2}", N(firstIndex + 1), N(firstIndex + m.Rows.Count), Num(m.Total));
        }

        /// <summary>How many actions the counts hold in all.</summary>
        internal static int CountSum(List<AdminModel.Count> counts)
        {
            long s = 0;
            if (counts != null) for (int i = 0; i < counts.Count; i++) s += counts[i].N;
            return (int)Math.Min(s, int.MaxValue);
        }

        /// <summary>The line above the table when the table alone does not say
        /// what it is; "" when it does.</summary>
        internal static string LogNote(bool any, bool flight, bool failed, long code, int rows, string when)
        {
            switch (ReadOf(any, flight, failed, code))
            {
                case ReadSays.Missing: return I18n.Tr("This server has no moderator log read yet: not recorded yet.");
                case ReadSays.Failed: return I18n.Tr("The log could not be read. Refresh tries again.");
                case ReadSays.Stale: return I18n.TrF("The last read failed; these records are from {0}. Refresh tries again.", when);
                case ReadSays.Reading: return I18n.Tr("reading the log...");
                case ReadSays.NotAsked: return I18n.Tr("not read yet");
            }
            if (flight) return I18n.Tr("reading the log...");
            return rows == 0 ? I18n.Tr("No record matches these filters.") : "";
        }

        /// <summary>The line under the tiles: how old the answer is, or why there is none.</summary>
        internal static string OverviewLine(bool any, bool failed, bool flight, long code, string when) { return OverviewLine(ReadOf(any, flight, failed, code), when); }

        internal static string OverviewLine(ReadSays read, string when)
        {
            switch (read)
            {
                case ReadSays.Read: return I18n.TrF("Read at {0}; read again every minute while this page is open.", when);
                case ReadSays.Stale: return I18n.TrF("The last read failed; these numbers are from {0}. Refresh tries again.", when);
                case ReadSays.Missing: return I18n.Tr("This server has no overview yet: what it does not send reads \"not recorded yet\".");
                case ReadSays.Failed: return I18n.Tr("The overview could not be read. Refresh tries again.");
                case ReadSays.Reading: return I18n.Tr("reading the overview...");
                default: return "";
            }
        }

        /// <summary>The Overview's minute: due 60 seconds after it was last asked,
        /// never while an answer is awaited, and never before it was first asked
        /// (the page's opening asks that one).</summary>
        internal static bool OverviewDue(float asked, float now, bool flight)
        {
            return !flight && asked >= 0f && now - asked >= OverviewEverySeconds;
        }

        // ---- list captions and their empty words --------------------------------------

        internal static string NothingWaits() { return I18n.Tr("nothing waits"); }
    }
}

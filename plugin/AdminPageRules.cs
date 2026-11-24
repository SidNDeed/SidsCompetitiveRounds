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
        internal static string NoneWord(bool answer, bool flight, bool failed, long code)
        {
            if (answer || (failed && code == 404)) return NotRecorded();
            if (flight) return I18n.Tr("reading...");
            return failed ? I18n.Tr("could not be read") : I18n.Tr("not read yet");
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
            switch (i)
            {
                case 0: return o.LiveGames.Known ? I18n.TrF("Games running now: {0}", Num(o.LiveGames)) : o.LiveGames.State == AdminModel.Have.Null ? I18n.Tr("running games: not measured on this server") : "";
                case 1: return QueueSum(o).Known ? "1v1 " + Num(o.Queue1v1) + ", 2v2 " + Num(o.Queue2v2) + ", 1v2 " + Num(o.Queue1v2) + ", FFA " + Num(o.QueueFfa) : "";
                case 2: return o.GamesToday.Known ? I18n.Tr("UTC day") + (o.GamesAvg7.Known ? ": " + Against(o.GamesToday, o.GamesAvg7) : "") : "";
                case 3:
                    int? sum = AdminModel.WaitSum(o);
                    if (!sum.HasValue) return "";
                    string left = WaitLeftOut(o);
                    if (sum.Value == 0) return left.Length > 0 ? left : I18n.Tr("nothing waits");
                    string age = Age(AdminModel.WaitOldest(o), now);
                    age = age.Length > 0 ? I18n.TrF("the oldest from {0}", age) : "";
                    return left.Length == 0 ? age : age.Length == 0 ? left : age + "; " + left;
                default: return o.BansEnding.Known ? I18n.TrF("End within 7 days: {0}", Num(o.BansEnding)) : "";
            }
        }

        /// <summary>What the sum of the waiting things does not hold, by the
        /// bars' own words; "" when it holds every one of them.</summary>
        internal static string WaitLeftOut(AdminModel.Overview o)
        {
            var l = AdminModel.WaitLeftOut(o);
            if (l.Count == 0) return "";
            var sb = new StringBuilder();
            for (int i = 0; i < l.Count; i++) sb.Append(i == 0 ? "" : ", ").Append(WaitWord(l[i]));
            return I18n.TrF("not counted: {0}", sb.ToString());
        }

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
            var sb = new StringBuilder();
            sb.Append(when).Append(": ");
            for (int s = 0; s < words.Length; s++)
            {
                if (s > 0) sb.Append(", ");
                int? v = series != null && s < series.Length && series[s] != null && i >= 0 && i < series[s].Length ? series[s][i] : null;
                sb.Append(words[s]).Append(' ').Append(v.HasValue ? N(v.Value) : I18n.Tr("no reading"));
            }
            return sb.ToString();
        }

        /// <summary>One column of one series: "2026-11: 14".</summary>
        internal static string One(string when, int?[] series, int i)
        {
            int? v = series != null && i >= 0 && i < series.Length ? series[i] : null;
            return when + ": " + (v.HasValue ? N(v.Value) : I18n.Tr("no reading"));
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
        /// does not hold, else the word that says why there is none.</summary>
        internal static string ForReview(AdminModel.Overview o, string none)
        {
            int? sum = AdminModel.WaitSum(o);
            if (!sum.HasValue) return I18n.TrF("For review: {0}", none);
            string left = WaitLeftOut(o);
            return I18n.TrF("For review: {0}", N(sum.Value) + (left.Length > 0 ? "; " + left : ""));
        }

        internal static string WaitLine(AdminModel.Overview o)
        {
            int? sum = AdminModel.WaitSum(o);
            if (!sum.HasValue) return "";
            string left = WaitLeftOut(o);
            if (left.Length > 0) return I18n.TrF("Waiting: {0}", N(sum.Value)) + "; " + left;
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
            return current ? v + " " + I18n.Tr("(current)") : v;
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

        /// <summary>The lockdown's state with the time it was last changed; the
        /// time is the newest lockdown record of the moderator log.</summary>
        internal static string Lockdown(bool locked, string since)
        {
            return LockdownWord(locked) + ". " + (string.IsNullOrEmpty(since) ? I18n.Tr("Last changed: not recorded yet") : I18n.TrF("Last changed {0}", since));
        }

        // ---- a list's state in words ------------------------------------------------------

        internal enum ListSays { NotAsked, Reading, Failed, Stale, None, Count }

        /// <summary>What a list may say. Before its own read answered it has no
        /// count and is not empty; a list whose newest read failed says so over
        /// the rows it has.</summary>
        internal static ListSays Says(bool read, bool failed, bool underWay, int count)
        {
            if (!read) return underWay ? ListSays.Reading : failed ? ListSays.Failed : ListSays.NotAsked;
            if (failed && !underWay) return ListSays.Stale;
            return count == 0 ? ListSays.None : ListSays.Count;
        }
        internal static ListSays Says(AdminModel.ListState s, int count) { return Says(s.Read, s.Failed, s.UnderWay, count); }

        /// <summary>A list's caption: its name with its count, or with the words of
        /// its state. `none` is the list's own word for empty.</summary>
        internal static string ListHead(string name, ListSays s, int count, string none)
        {
            switch (s)
            {
                case ListSays.Count: return name + " (" + N(count) + ")";
                case ListSays.None: return name + ": " + none;
                case ListSays.Stale: return name + " (" + I18n.TrF("{0}, the refresh failed", N(count)) + ")";
                default: return name + ": " + ListNone(s, none);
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
            var sb = new StringBuilder();
            Line(sb, I18n.Tr("Time"), when);
            Line(sb, I18n.Tr("Who"), Who(r) + (r.Actor.Length > 0 && r.Actor != Who(r) ? " (" + r.Actor + ")" : ""));
            Line(sb, I18n.Tr("What"), r.Label.Length > 0 ? r.Label : r.Action);
            for (int i = 0; i < r.Players.Count; i++)
                Line(sb, i == 0 ? I18n.Tr("Whom") : "", r.Players[i].Name.Length > 0 ? r.Players[i].Name + " (" + r.Players[i].SteamId + ")" : r.Players[i].SteamId);
            if (r.Players.Count == 0) Line(sb, I18n.Tr("Whom"), r.TargetSteamId);
            Line(sb, I18n.Tr("Match"), r.TargetMatchId);
            Line(sb, I18n.Tr("Series"), r.TargetSeriesId);
            Line(sb, I18n.Tr("Why"), r.Reason);
            if (r.Sentence.Length > 0) sb.Append('\n').Append(r.Sentence).Append('\n');
            if (r.Details.Length > 0) sb.Append('\n').Append(r.Details).Append('\n');
            return sb.ToString().TrimEnd('\n');
        }

        private static void Line(StringBuilder sb, string word, string value)
        {
            if (string.IsNullOrEmpty(value)) return;
            if (word.Length > 0) sb.Append(word).Append(": "); else sb.Append("    ");
            sb.Append(value).Append('\n');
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
        internal static string LogNote(bool any, bool flight, bool failed, long code, int rows)
        {
            if (failed && code == 404) return I18n.Tr("This server has no moderator log read yet: not recorded yet.");
            if (failed) return I18n.Tr("The log could not be read. Refresh tries again.");
            if (flight) return I18n.Tr("reading the log...");
            if (!any) return I18n.Tr("not read yet");
            return rows == 0 ? I18n.Tr("No record matches these filters.") : "";
        }

        /// <summary>The line under the tiles: how old the answer is, or why there is none.</summary>
        internal static string OverviewLine(bool any, bool failed, bool flight, long code, string when)
        {
            if (failed && code == 404) return I18n.Tr("This server has no overview yet: what it does not send reads \"not recorded yet\".");
            if (failed) return any ? I18n.TrF("The last read failed; these numbers are from {0}. Refresh tries again.", when) : I18n.Tr("The overview could not be read. Refresh tries again.");
            if (any) return I18n.TrF("Read at {0}; read again every minute while this page is open.", when);
            return flight ? I18n.Tr("reading the overview...") : "";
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

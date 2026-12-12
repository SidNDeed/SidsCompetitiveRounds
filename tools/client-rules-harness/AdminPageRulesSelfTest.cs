using System;
using System.Collections.Generic;
using System.Globalization;
using System.Text;

namespace CompetitiveRounds
{
    /// <summary>ADMIN-UI-1: the words of the admin pages, as suite "adminpages":
    /// every number on the Overview is one key of the contract unchanged but for
    /// its form, an absent key says so, and every text fits its place in every
    /// language (the widths are AdminMenuRules' measure).</summary>
    internal static partial class AdminPageRules
    {
        internal sealed class SelfTestResult { internal int Passed, Failed; internal readonly StringBuilder Report = new StringBuilder(); }

        private static readonly string[] Locales = { "en", "es", "ru", "uk", "sv" };
        private static readonly DateTime Now = new DateTime(2026, 11, 24, 12, 0, 0, DateTimeKind.Utc);

        private static AdminModel.Overview Full() { return AdminModel.ParseOverview(AdminModel.Body(AdminModel.FullPairs())); }
        private static AdminModel.Overview With(string key, string value) { var p = AdminModel.FullPairs(); p[key] = value; return AdminModel.ParseOverview(AdminModel.Body(p)); }
        private static AdminModel.Overview None() { return AdminModel.ParseOverview("{}"); }

        /// <summary>M9: the templates the admin page's helpers read (a context's key with U+0004).</summary>
        private static readonly string[] M9Keys =
        {
            "1v1 {0}, 2v2 {1}, 1v2 {2}, FFA {3}", "UTC day: {0}", "the oldest from {0}; {1}", "For review: {0}; {1}",
            "For review: {0}; {1} (as read at {2}; the last read failed)", "Waiting: {0}; {1}",
            "{0} (as read at {1}; the last read failed)", "{0}: {1} (as read at {2}; the last read failed)",
            "Time: {0}", "Who: {0}", "What: {0}", "Whom: {0}", "Match: {0}", "Series: {0}", "Why: {0}",
            "{0} ({1})\u0004admin list caption", "{0}: {1}\u0004admin list caption", "{0}: {1}\u0004admin chart column",
            "{0}, {1}\u0004admin word list", "{0} {1}\u0004admin chart column item",
        };

        /// <summary>M9: a harness catalogue whose templates carry marks no code writes.</summary>
        private static Dictionary<string, string> M9Marks()
        {
            return new Dictionary<string, string>
            {
                ["1v1 {0}, 2v2 {1}, 1v2 {2}, FFA {3}"] = "1v1={0} 2v2={1} 1v2={2} FFA={3}",
                ["UTC day: {0}"] = "UTC day ~ {0}",
                ["the oldest from {0}; {1}"] = "the oldest from {0} ~ {1}",
                ["Waiting: {0}; {1}"] = "Waiting: {0} ~ {1}",
                ["For review: {0}; {1}"] = "For review: {0} ~ {1}",
                ["For review: {0}; {1} (as read at {2}; the last read failed)"] = "For review: {0} ~ {1} @ {2}",
                ["{0}, {1}\u0004admin word list"] = "{0} + {1}",
                ["{0} ({1})\u0004admin list caption"] = "{0} [{1}]",
                ["{0}: {1}\u0004admin list caption"] = "{0} = {1}",
                ["{0}: {1} (as read at {2}; the last read failed)"] = "{0} = {1} @ {2}",
                ["{0} (as read at {1}; the last read failed)"] = "{0} @ {1}",
                ["{0} {1}\u0004admin chart column item"] = "{0}={1}",
                ["{0}: {1}\u0004admin chart column"] = "{0} | {1}",
                ["Time: {0}"] = "Time = {0}",
                ["Who: {0}"] = "Who = {0}",
            };
        }

        internal static SelfTestResult SelfTest()
        {
            var r = new SelfTestResult();
            I18nCatalogues.Install();
            string saved = I18n.HarnessLocale;
            try
            {
                I18n.HarnessLocale = "en";
                var o = Full();
                var none = None();

                string tiles = ""; for (int i = 0; i < Tiles; i++) tiles += TileValue(i, o) + ";";
                Check(r, "tiles: online, the four queues added, games today, what waits added, active bans", tiles == "41;10;88;21;12;", tiles);
                string notes = ""; for (int i = 0; i < Tiles; i++) notes += TileNote(i, o, Now) + ";";
                Check(r, "tiles: the notes are live games, the four queues, today against the mean, the oldest's age and the bans that end",
                    notes == "Games running now: 7;1v1 3, 2v2 2, 1v2 1, FFA 4;UTC day: 3.4 fewer than the 7-day mean of 91.4;the oldest from 4 days ago;End within 7 days: 2;", notes);
                string today = TileNote(2, With("games_avg7", "null"), Now) + "|" + TileNote(2, With("games_today", "null"), Now);
                string units = ""; for (int b = 0; b < Blocks; b++) units += BlockUnit(b) + ";";
                Check(r, "days: the tile of today and every per-day drawing say whose day it is", today == "UTC day|" && units == "games, 30 UTC days;players, 7 days;a click opens the place;per UTC day, 30 days;actions, 30 UTC days;bans written, 12 months;signed in within 7 days;a click opens the log;", today + " " + units);
                var five = With("wait_player_reports", "null");
                string left5 = TileValue(3, five) + "|" + TileNote(3, five, Now) + "|" + WaitLine(five) + "|" + WaitLeftOut(o) + "|" + WaitLeftOut(null);
                Check(r, "waits: a sum of five of six says which one it does not hold", left5 == "20|the oldest from 3 days ago; not counted: Player reports|Waiting: 20; not counted: Player reports||", left5);
                string gone = ""; for (int i = 0; i < Tiles; i++) gone += TileValue(i, none) + "/" + TileNote(i, none, Now) + ";";
                for (int i = 0; i < Tiles; i++) gone += TileValue(i, null) + "/" + TileNote(i, null, Now) + ";";
                Check(r, "tiles: an answer without the keys (and no answer at all) says not recorded yet, never 0 or nothing",
                    gone == string.Concat(System.Linq.Enumerable.Repeat("not recorded yet/;", 10)), gone);
                string nw = NoneWord(true, true, true, 503) + "|" + NoneWord(false, true, true, 404) + "|" + NoneWord(false, false, false, 404) + "|" + NoneWord(false, true, false, 0) + "|" + NoneWord(false, true, true, 503) + "|" + NoneWord(false, false, true, 503);
                Check(r, "no answer: not recorded yet is for an absent key and for a 404 alone; a read on its way, a failed one and none asked say so",
                    nw == "not recorded yet|not recorded yet|not read yet|reading...|reading...|could not be read", nw);
                string fr = ForReview(o, "w", ReadSays.Read, "t") + "|" + ForReview(With("wait_player_reports", "null"), "w", ReadSays.Read, "t") + "|" + ForReview(none, "w", ReadSays.Read, "t") + "|" + ForReview(null, "w", ReadSays.NotAsked, "");
                Check(r, "waits: the Reviews page's line is the sum, what it leaves out, or why there is none", fr == "For review: 21|For review: 20; not counted: Player reports|For review: w|For review: w", fr);
                double clk = 0; Func<double> clock = () => clk;
                var ls = new AdminModel.ListState(clock); string st = Says(ls, 0) + ",";
                int g = ls.Begin(null); st += Says(ls, 0) + ","; ls.End(g, false, Now); st += Says(ls, 0) + ","; g = ls.Begin(null); st += Says(ls, 0) + ","; ls.End(g, true, Now); st += Says(ls, 0) + "," + Says(ls, 3) + ",";
                g = ls.Begin(null); st += Says(ls, 3) + ","; ls.End(g, false, Now); st += Says(ls, 3) + "," + Says(ls, 0) + ","; int g1 = ls.Begin(null); int g2 = ls.Begin(null); ls.End(g1, true, Now); st += ls.UnderWay + ","; ls.End(g2, true, Now); ls.End(g2, true, Now); st += ls.UnderWay + "," + Says(ls, 0);
                Check(r, "lists: being read, could not be read, or read: no count and no emptiness before the list's own read answered, and a failed refresh says so",
                    st == "NotAsked,Reading,Failed,Reading,None,Count,Count,Stale,Stale,True,False,None", st);
                string lw = ""; foreach (ListSays s in Enum.GetValues(typeof(ListSays))) lw += ListHead("L", s, 2, "none", "t") + "/" + ListNone(s, "none") + "|";
                Check(r, "lists: each state in its words", lw == "L: not read yet/not read yet|L: reading the list.../reading the list...|L: the list could not be read. Refresh below tries again./the list could not be read. Refresh below tries again.|L (as read at t; the last read failed)/the list could not be read. Refresh below tries again.|L: none/none|L (2)/|", lw);

                // F1 (RULING-ADMIN-UI-LOOK1): one rule for every answer that is not a good read.
                // (any read before, one under way, the newest failed, its code) for each of the nine cases
                string rd = ReadOf(true, false, true, 404) + "," + ReadOf(true, false, true, 503) + "," + ReadOf(true, false, false, 200) + "," + ReadOf(true, true, false, 200) + ","
                          + ReadOf(false, false, true, 404) + "," + ReadOf(false, true, true, 404) + "," + ReadOf(false, false, true, 503) + "," + ReadOf(false, true, false, 0) + "," + ReadOf(false, false, false, 0);
                string staleWords = OverviewLine(ReadSays.Stale, "T9") + "|" + ServerLine(ReadSays.Stale, "T9") + "|" + LogNote(true, false, true, 404, 3, "T9") + "|" + ForReview(o, "w", ReadSays.Stale, "T9") + "|" + Lockdown(true, ReadSays.Stale, "T9", "M");
                bool timed = true;
                foreach (var part in staleWords.Split('|'))
                    if (part.IndexOf("T9", StringComparison.Ordinal) < 0 || part.IndexOf("no overview", StringComparison.Ordinal) >= 0 || part.IndexOf("no moderator log", StringComparison.Ordinal) >= 0) timed = false;
                Check(r, "read: after a good read a failed one, a 404 as well, leaves its numbers with their time on every page, never under words that say the server has none",
                    rd == "Stale,Stale,Read,Read,Missing,Missing,Failed,Reading,NotAsked" && timed && staleWords == "The last read failed; these numbers are from T9. Refresh tries again.|The last read failed; maintenance and versions are from T9. Refresh below tries again.|The last read failed; these records are from T9. Refresh tries again.|For review: 21 (as read at T9; the last read failed)|Chat is locked: nobody can write. Last changed T9 by M. The last read failed.",
                    rd + " " + staleWords);
                // F5: a list whose newest read failed has no number; its earlier rows stand with their time.
                var l5 = new AdminModel.ListState(clock); int h5 = l5.Begin(null); l5.End(h5, true, Now); h5 = l5.Begin(null); l5.End(h5, false, Now.AddMinutes(5));
                string f5 = Says(l5, 2) + "," + (l5.At.HasValue ? l5.At.Value.ToString("HH:mm", Inv) : "none") + "," + ListHead("L", Says(l5, 2), 2, "none", "12:00") + "," + ListHead("L", ListSays.Stale, 0, "none", "12:00");
                Check(r, "lists: a list whose newest read failed shows no number; the rows of its last good read stand with that read's time",
                    f5 == "Stale,12:00,L (as read at 12:00; the last read failed),L: none (as read at 12:00; the last read failed)", f5);
                // M6 (FIX2): after a failed read that follows a good one no number shows until a read succeeds.
                var m6 = new AdminModel.ListState(clock); int k6 = m6.Begin(null); m6.End(k6, true, Now);
                k6 = m6.Begin(null); string m6a = Says(m6, 4) + "," + ListHead("L", Says(m6, 4), 4, "none", "12:00");
                Check(r, "lists: a good read then one under way keeps the number", m6a == "Count,L (4)", m6a);
                m6.End(k6, false, Now); k6 = m6.Begin(null); string m6b = Says(m6, 4) + "," + ListHead("L", Says(m6, 4), 4, "none", "12:00");
                Check(r, "lists: a failed read then one under way shows no number, and says the read failed and when the rows were read",
                    m6b == "Stale,L (as read at 12:00; the last read failed)", m6b);
                m6.End(k6, false, Now); string m6c = Says(m6, 4).ToString(); k6 = m6.Begin(null); m6c += "," + Says(m6, 4);
                Check(r, "lists: failed, under way, failed again: no number, and none while the next retry is under way", m6c == "Stale,Stale", m6c);
                m6.End(k6, true, Now.AddMinutes(2)); string m6d = Says(m6, 4) + "," + (m6.At.HasValue ? m6.At.Value.ToString("HH:mm", Inv) : "none");
                Check(r, "lists: failed, under way, good: the number shows again with the good read's time", m6d == "Count,12:02", m6d);
                // M3 (FIX2): a list says reading only for a read something still waits on.
                bool hostGone = false; var m3 = new AdminModel.ListState(clock); int k3 = m3.Begin(() => hostGone);
                string m3a = Says(m3, 0).ToString(); hostGone = true; m3a += "," + Says(m3, 0) + "," + m3.UnderWay;
                Check(r, "lists: a read whose host is gone is not under way and reads as failed, never as reading", m3a == "Reading,Failed,False", m3a);
                clk = 0; var m3b = new AdminModel.ListState(clock); int k3b = m3b.Begin(null); m3b.End(k3b, true, Now); k3b = m3b.Begin(null);
                clk = InFlightMark.AdminReadSeconds + 1.0; string m3c = Says(m3b, 2) + "," + m3b.UnderWay;
                Check(r, "lists: a read past its bound is not under way and shows the rows held as of their read, with no number", m3c == "Stale,False", m3c);
                clk = 0; var m3d = new AdminModel.ListState(clock); int k3d = m3d.Begin(null); m3d.Clear(); bool took = m3d.End(k3d, true, Now);
                string m3e = took + "," + m3d.Read + "," + Says(m3d, 0);
                Check(r, "lists: after a clear the answer still on the wire changes nothing", m3e == "False,False,NotAsked", m3e);
                // FIX 1 M2: the fetcher asks IsCurrent before it keeps anything of an answer: read A's
                // answer, arriving after read B was asked, is not current (its rows are never kept under
                // B's time); B's is; neither stays current after a clear; Gen is the latest read's
                clk = 0; var m2 = new AdminModel.ListState(clock); int a2 = m2.Begin(null); int ga = m2.Gen; int b2 = m2.Begin(null);
                string m2s = (ga == a2) + "," + (m2.Gen == b2) + "," + m2.IsCurrent(a2) + "," + m2.IsCurrent(b2);
                m2.End(b2, true, Now); m2s += "," + m2.IsCurrent(b2) + "," + m2.End(a2, true, Now.AddMinutes(1)) + "," + (m2.At.HasValue ? m2.At.Value.ToString("HH:mm", Inv) : "none");
                m2.Clear(); m2s += "," + m2.IsCurrent(b2);
                Check(r, "lists: an older read's answer is not current, so the fetcher keeps none of it; the newest read's is",
                    m2s == "True,True,False,True,True,False,12:00,False", m2s);
                // FIX 1B R1: a fetcher keeps an answer only when it is current, and the list's state calls every
                // callback handed to its reads once, at the newest read's answer, with that answer's result.
                // Two reads A then B: A's answer before B's keeps nothing and calls nothing; B's keeps its rows
                // and calls A's callback, then B's, each over B's rows; a third read C calls only C; A's answer
                // again, late, keeps nothing, and handed to the state calls nothing and is not taken. A Clear
                // between an ask and its answer drops the callback.
                {
                    clk = 0; var h = new AdminModel.ListState(clock); string cache = ""; var said = new StringBuilder();
                    Action<int, bool, string, DateTime> answer = (gen, ok, rows, at) =>
                    {
                        if (!h.IsCurrent(gen)) return;
                        if (ok) cache = rows;
                        h.Answer(gen, ok, at);
                    };
                    int r1a = h.Begin(null, ok => said.Append("A").Append(ok ? "+" : "-").Append(cache).Append(';'));
                    int r1b = h.Begin(null, ok => said.Append("B").Append(ok ? "+" : "-").Append(cache).Append(';'));
                    answer(r1a, true, "a", Now.AddMinutes(2));
                    string r1 = said + "|" + cache + "|";
                    answer(r1b, true, "b", Now.AddMinutes(1));
                    r1 += said + "|" + cache + "|" + (h.At.HasValue ? h.At.Value.ToString("HH:mm", Inv) : "none") + "|";
                    int r1c = h.Begin(null, ok => said.Append("C").Append(ok ? "+" : "-").Append(cache).Append(';'));
                    answer(r1c, false, "c", Now.AddMinutes(3));
                    answer(r1a, true, "a", Now.AddMinutes(4));
                    bool lateTook = h.Answer(r1a, true, Now.AddMinutes(5));   // the older read's answer, not refused by a fetcher
                    r1 += said + "|" + cache + "|" + (h.At.HasValue ? h.At.Value.ToString("HH:mm", Inv) : "none") + "|" + lateTook + "|";
                    var h2 = new AdminModel.ListState(clock); var said2 = new StringBuilder();
                    int r1d = h2.Begin(null, ok => said2.Append("D;"));
                    h2.Clear();
                    bool dTook = h2.IsCurrent(r1d) && h2.Answer(r1d, true, Now);
                    int r1e = h2.Begin(null, ok => said2.Append("E;"));
                    h2.Answer(r1e, true, Now);
                    r1 += dTook + "," + said2;
                    Check(r, "lists: a press whose read a newer read replaced is called once, at the newest answer, over its rows; a Clear drops it",
                        r1 == "||A+b;B+b;|b|12:01|A+b;B+b;C-b;|b|12:01|False|False,E;", r1);
                }
                // F6: a list's place is its rows; the next list follows it.
                string f6 = F(RowsHeight(new List<float> { 30f, 30f, 0f, 52f }, 3f)) + "," + F(RowsHeight(null, 3f)) + "," + F(ListHeight(118f, 760f)) + "," + F(ListHeight(1000f, 760f)) + "," + F(ListHeight(1000f, 100f)) + "," + F(ListHeight(0f, 760f)) + "," + F(ListLeast(50f)) + "," + F(ListLeast(118f)) + "," + F(ListLeast(-1f));
                Check(r, "lists: a list's place is as high as its rows (the next list follows with no band), at most its share of the page, at least its rows or 80 px",
                    f6 == "118,0,118,380,80,0,50,80,0", f6);
                // F3: every tile's words for a missing value are words of the value size and fit two lines of the tile in every language.
                var f3 = new StringBuilder(); int tileWords = 0;
                foreach (var loc in Locales)
                {
                    I18n.HarnessLocale = loc;
                    var missing = new[] { none, With("online", "null"), With("queue_2v2", "null"), With("games_today", "null"), With("active_bans", "null") };
                    for (int i = 0; i < Tiles; i++)
                    {
                        if (!TileIsNumber(i, o) || TileIsNumber(i, none)) f3.Append(loc).Append(":tile ").Append(i).Append(" number/words; ");
                        var tileTexts = new List<string>();
                        foreach (var mv in missing) if (!TileIsNumber(i, mv)) tileTexts.Add(TileValue(i, mv));
                        foreach (ReadSays rs in Enum.GetValues(typeof(ReadSays))) tileTexts.Add(NoneWord(rs));
                        foreach (var tt in tileTexts)
                        {
                            tileWords++;
                            if (TileValuePt(false) != ValuePt || Lines(tt, TileValuePt(false), TileWordWidth) > TileWordLines) f3.Append(loc).Append(":tile ").Append(i).Append(" \"").Append(tt).Append("\"; ");
                        }
                    }
                }
                I18n.HarnessLocale = "en";
                Check(r, "tiles: a tile's words for a missing value stand in the value size on at most two lines of the tile, every tile in every language",
                    f3.Length == 0, f3.Length == 0 ? tileWords + " words" : f3.ToString().TrimEnd());
                string q = Num(QueueSum(With("queue_2v2", "null"))) + "," + TileNote(1, With("queue_2v2", "null"), Now) + "," + TileNote(0, With("live_games", "null"), Now);
                Check(r, "tiles: a queue that is not measured makes the sum not measured, not a smaller number; a null says not measured",
                    q == "not measured on this server,,running games: not measured on this server", q);
                string ag = Against(AdminModel.Num.Of(5), AdminModel.Num.Of(4.5)) + "|" + Against(AdminModel.Num.Of(5), AdminModel.Num.Of(5)) + "|" + Against(AdminModel.Num.Of(0), AdminModel.Num.Of(0)) + "|" + Against(new AdminModel.Num(), AdminModel.Num.Of(1));
                Check(r, "tiles: more, as many, as many at 0, and nothing against an unknown", ag == "0.5 more than the 7-day mean of 4.5|as many as the 7-day mean of 5|as many as the 7-day mean of 0|", ag);
                string past = Num(AdminModel.Num.Of(1e19)) + "|" + Num(AdminModel.Num.Of(9007199254740992d)) + "|" + Num(AdminModel.Num.Of(2.5));
                Check(r, "numbers: a whole past 2^53 is written by its digits, never through a wrapped cast", past == "10000000000000000000|9007199254740992|2.5", past);
                string calm = TileNote(3, With("wait_held", "0"), Now).Length > 0 ? "some" : "none";
                var zero = AdminModel.FullPairs(); foreach (var k in AdminModel.WaitKeys) { zero[k] = "0"; zero[k + "_at"] = "null"; }
                calm += "," + TileNote(3, AdminModel.ParseOverview(AdminModel.Body(zero)), Now) + "," + TileValue(3, AdminModel.ParseOverview(AdminModel.Body(zero))) + "," + WaitLine(AdminModel.ParseOverview(AdminModel.Body(zero))) + "," + WaitLine(o) + "," + WaitLine(none).Length;
                Check(r, "waits: with nothing waiting it is said in words", calm == "some,nothing waits,0,nothing waits,Waiting: 21,0", calm);

                string ages = Age(Now.AddSeconds(-59), Now) + "," + Age(Now.AddSeconds(-60), Now) + "," + Age(Now.AddMinutes(-59), Now) + "," + Age(Now.AddHours(-1), Now) + "," + Age(Now.AddHours(-47), Now) + "," + Age(Now.AddHours(-48), Now) + "," + Age(Now.AddMinutes(5), Now) + "," + Age(null, Now);
                Check(r, "ages: minutes to the hour, hours to the second day, then days; a time ahead of the clock is just now; no time has no age",
                    ages == "just now,1 min ago,59 min ago,1 h ago,47 h ago,2 days ago,just now,", ages);
                string left = Left(Now.AddSeconds(-1), Now) + "," + Left(Now.AddSeconds(20), Now) + "," + Left(Now.AddMinutes(90), Now) + "," + Left(Now.AddDays(27), Now);
                Check(r, "time left: ends now, at least a minute, hours, days", left == "ends now,1 min left,1 h left,27 days left", left);
                string pass = Passed(Now.AddHours(-1), Now.AddHours(3), Now) + "," + Passed(Now.AddHours(1), Now.AddHours(3), Now) + "," + Passed(Now.AddHours(-3), Now.AddHours(-1), Now) + "," + Passed(null, Now, Now).HasValue + "," + Passed(Now, Now, Now).HasValue;
                Check(r, "time left: the passed share is within 0 and 1 and unknown without both ends", pass == "0.25,0,1,False,False", pass);

                var when = new DateTime(2026, 11, 24, 11, 0, 0, DateTimeKind.Utc);
                var rec = new AdminModel.LogRow { At = when, Action = "chat_mute", Label = "Chat mute" };
                string sought = Sought(rec, when, "Chat mute") + "," + Sought(rec, when, "chat_mute") + "," + Sought(rec, when, "Ban") + "," + Sought(rec, when.AddSeconds(1), "Chat mute") + "," + Sought(rec, null, "Chat mute") + "," + Sought(rec, when, "") + "," + Sought(null, when, "Ban");
                Check(r, "log: a record is found again by its time and its action, by the label or the stored word", sought == "True,True,False,False,False,False,False", sought);

                string kinds = KindColour("ban") + "," + KindColour("ban_length") + "," + KindColour("chat_mute_msg") + "," + KindColour("chat_purge_user") + "," + KindColour("quarantine_credit") + "," + KindColour("reverse_series") + "," + KindColour("unban") + "," + KindColour("") + "," + KindColour(null);
                Check(r, "log: a kind's bar has its group's colour, grey for every other word", kinds == "5,5,1,0,6,2,4,4,4", kinds);

                string[] days = { "11/23", "11/24" };
                string column = Column(days[1], GameWords(), o.Games, 1) + "|" + Column("11/24 10:00", HourWords(), new[] { o.HOnline, o.HQueue }, 1) + "|" + One("2026-11", o.BMonth, 1) + "|" + One("2026-11", null, 1) + "|" + Column("x", NewWords(), null, 0);
                Check(r, "drawings: a column's words are its numbers, and a reading that was not taken says so",
                    column == "11/24: 1v1 ranked 2, 2v2 2, 1v2 2, FFA 2, Casual 2|11/24 10:00: Online no reading, Searching 4|2026-11: 1|2026-11: no reading|x: New players no reading, Disconnects no reading", column);
                string words = GameWords().Length + "," + ModWords().Length + "," + HourWords().Length + "," + NewWords().Length;
                string note = DisconnectNote();
                foreach (var loc in new[] { "es", "ru", "uk", "sv" }) { I18n.HarnessLocale = loc; string n = DisconnectNote(); note += "|" + (n.Length > 0 && n != "Disconnects do not include leaves from FFA games." && n.Contains("FFA") ? "ok" : loc + ":" + n); }
                I18n.HarnessLocale = "en";
                Check(r, "drawings: the disconnects' sentence says in each language that a leave from an FFA game is not in them",
                    note == "Disconnects do not include leaves from FFA games.|ok|ok|ok|ok", note);
                Check(r, "drawings: a legend word for every series of the contract", words == "5,6,2,2", words);

                string waits = ""; for (int i = 0; i < AdminModel.WaitKeys.Length; i++) waits += WaitWord(i) + "=" + WaitValue(o.Waits[i], Now) + (WaitOpens(i) ? "+" : "-") + ";";
                Check(r, "waits: each pair with its number and the oldest's age; the mail reports alone open nothing in the game",
                    waits == "Player reports=1, the oldest from 4 days ago+;Bug reports=2, the oldest from 3 days ago+;Held results=3, the oldest from 2 days ago+;Flagged matches=4, the oldest from 36 h ago+;Mail reports (in Discord)=5, the oldest from 12 h ago-;Cosmetics=6, the oldest from just now+;", waits);
                string w0 = WaitValue(none.Waits[0], Now) + "|" + WaitValue(With("wait_held", "null").Waits[2], Now) + "|" + WaitValue(With("wait_held", "0").Waits[2], Now) + "|" + WaitValue(With("wait_held_at", "null").Waits[2], Now) + "|" + WaitOpens(-1) + WaitOpens(6);
                Check(r, "waits: absent, null, 0 and a count without a time each say what they are", w0 == "not recorded yet|not measured on this server|0|3|FalseFalse", w0);

                string ver = CurrentVersion(new[] { "1.44.2", "1.44.1", "other" }, "1.44.1") + "," + CurrentVersion(new[] { "1.44.2" }, "1.44.1") + "," + CurrentVersion(null, "x") + "," + CurrentVersion(new[] { "a" }, null) + "," + VersionWord("1.44.1", true) + "," + VersionWord("other", false) + "," + SumOf(o.VersionPlayers) + "," + SumOf(null);
                Check(r, "versions: the current one is marked by a word as well", ver == "1,-1,-1,-1,1.44.1 (current),other,103,0", ver);

                string server = Maintenance(o, "w") + "|" + Maintenance(With("maintenance", "1"), "w") + "|" + Maintenance(null, "w") + "|" + Maintenance(With("maintenance", "null"), "w") + "|" + Lockdown(true, ReadSays.Read, "", "") + "|" + Lockdown(false, ReadSays.Read, "11/24/26", "M");
                Check(r, "server: maintenance and lockdown in words, unknown said as unknown",
                    server == "Maintenance: off|Maintenance: on, nobody can start a game|Maintenance: w|Maintenance: not measured on this server|Chat is locked: nobody can write. Last changed: not recorded yet|Chat is open. Last changed 11/24/26 by M", server);

                string lq = LogQuery("", "", "", "", null, "", 50, null) + "|" + LogQuery("7", "ban", "9", " a b ", Now, "k&1", 500, s => s.Replace("&", "%26").Replace(" ", "+")) + "|" + LogQuery(null, null, null, new string('x', 80), null, null, 0, null).Length;
                Check(r, "log: only the filters that are set are sent, the search trimmed and cut at 64, the limit within 1 and 100, the time in UTC",
                    lq == "limit=50|limit=100&player=7&action=ban&actor=9&q=a+b&since=2026-11-24T12:00:00Z&after=k%261|" + ("limit=1&q=".Length + 64), lq);
                var row = new AdminModel.LogRow { Actor = "76500000000000001", ActorName = "Mod", Action = "ban", Label = "Ban", Sentence = "Banned.", TargetSteamId = "76500000000000002", TargetMatchId = "m1", Details = "{\"n\":1}" };
                string rw = Whom(row) + "|" + Who(row) + "|" + Why(row);
                row.Players.Add(new AdminModel.Player { SteamId = "76500000000000002", Name = "A" }); row.Players.Add(new AdminModel.Player { SteamId = "76500000000000003" }); row.Reason = "r";
                rw += "|" + Whom(row) + "|" + Why(row) + "|" + Details(row, "t").Replace("\n", "/") + "|" + Who(null) + Whom(null) + Why(null) + Details(null, "");
                Check(r, "log: whom by name, by id where no name is known, by the target where no player stands; why is the reason, else the sentence; the details hold every fact",
                    rw == "76500000000000002|Mod|Banned.|A, 76500000000000003|r|Time: t/Who: Mod (76500000000000001)/What: Ban/Whom: A (76500000000000002)/    76500000000000003/Match: m1/Why: r//Banned.//{\"n\":1}|", rw);
                var m = AdminModel.ParseModlog("{\"total\":120,\"rows\":[{\"id\":\"1\"},{\"id\":\"2\"}]}");
                string cap = LogCaption(m, 50) + "|" + LogCaption(null, 0) + "|" + LogCaption(AdminModel.ParseModlog("{\"rows\":[]}"), 0) + "|" + CountSum(null) + "|" + LogCaption(AdminModel.ParseModlog("{\"rows\":[{\"id\":\"1\"}]}"), 0);
                Check(r, "log: the caption names the records shown and their number, and no number where the answer has none", cap == "Moderator log: 51 to 52 of 120|Moderator log|Moderator log: no record matches|0|Moderator log: 1 to 1", cap);
                string ln = LogNote(false, false, true, 404, 0, "") + "|" + LogNote(false, false, true, 500, 0, "") + "|" + LogNote(true, true, false, 200, 3, "t") + "|" + LogNote(false, false, false, 0, 0, "") + "|" + LogNote(true, false, false, 200, 0, "t") + "|" + LogNote(true, false, false, 200, 1, "t");
                Check(r, "log: a server without the read, a failed read, a read on its way, none yet and no record each say so; a full table says nothing",
                    ln == "This server has no moderator log read yet: not recorded yet.|The log could not be read. Refresh tries again.|reading the log...|not read yet|No record matches these filters.|", ln);
                string ol = OverviewLine(false, true, false, 404, "") + "|" + OverviewLine(false, true, false, 503, "") + "|" + OverviewLine(true, true, false, 503, "t") + "|" + OverviewLine(true, false, false, 200, "t") + "|" + OverviewLine(false, false, true, 0, "");
                Check(r, "overview: how old the answer is, or why there is none",
                    ol == "This server has no overview yet: what it does not send reads \"not recorded yet\".|The overview could not be read. Refresh tries again.|The last read failed; these numbers are from t. Refresh tries again.|Read at t; read again every minute while this page is open.|reading the overview...", ol);
                string due = OverviewDue(-1f, 100f, false) + "," + OverviewDue(10f, 69.9f, false) + "," + OverviewDue(10f, 70f, false) + "," + OverviewDue(10f, 700f, true);
                Check(r, "overview: asked again 60 s after it was last asked, never while an answer is awaited, never before the first", due == "False,False,True,False", due);

                // ---- every language: nothing is wider than its place
                var over = new StringBuilder(); int measured = 0;
                foreach (var loc in Locales)
                {
                    I18n.HarnessLocale = loc;
                    for (int i = 0; i < Tiles; i++)
                    {
                        Fit(over, loc, TileTitle(i), TextPt, TileWidth, ref measured);
                        FitTwo(over, loc, TileNote(i, BigNumbers(), Now), ref measured);
                        FitTwo(over, loc, TileNote(i, With("live_games", "null"), Now), ref measured);
                        FitTwo(over, loc, TileNote(i, With("wait_player_reports", "null"), Now), ref measured);
                    }
                    Fit(over, loc, NotRecorded(), ValuePt, TileWidth, ref measured);
                    for (int b = 0; b < Blocks; b++)
                    {
                        double w = AdminMenuRules.TextWidth(BlockTitle(b), TitlePt) + AdminMenuRules.TextWidth(BlockUnit(b), TextPt) + 24;
                        measured++;
                        if (w > BlockWidth) over.Append(loc).Append(":block ").Append(b).Append('=').Append((int)w).Append(' ');
                    }
                    Legend(over, loc, GameWords(), ref measured); Legend(over, loc, ModWords(), ref measured); Legend(over, loc, HourWords(), ref measured); Legend(over, loc, NewWords(), ref measured, DisconnectNote());
                    var big = new int?[6][]; for (int s = 0; s < 6; s++) big[s] = new int?[] { 1234 };
                    var gaps = new int?[6][]; for (int s = 0; s < 6; s++) gaps[s] = new int?[] { null };
                    Fit(over, loc, Column("12/24", GameWords(), big, 0), ValuePt, BlockWidth - 16, ref measured);
                    Fit(over, loc, Column("12/24", ModWords(), big, 0), ValuePt, BlockWidth - 16, ref measured);
                    Fit(over, loc, Column("12/24 23:00", HourWords(), gaps, 0), ValuePt, BlockWidth - 16, ref measured);
                    Fit(over, loc, Column("12/24", NewWords(), gaps, 0), ValuePt, BlockWidth - 16, ref measured);
                    for (int i = 0; i < AdminModel.WaitKeys.Length; i++) Fit(over, loc, WaitWord(i), TextPt, WaitLabelWidth - 4, ref measured);
                    Fit(over, loc, WaitValue(new AdminModel.Wait { Count = AdminModel.Num.Of(1234), AtState = AdminModel.Have.Value, At = Now.AddDays(-123) }, Now), TextPt, WaitValueWidth, ref measured);
                    Fit(over, loc, NotMeasured(), TextPt, WaitValueWidth, ref measured);
                    Fit(over, loc, VersionWord("1.44.2", true), TextPt, VersionLabelWidth - 4, ref measured);
                    Fit(over, loc, I18n.Tr("no reading"), TextPt, VersionValueWidth, ref measured);
                    Fit(over, loc, I18n.Tr("Time"), TextPt, LogTimeWidth, ref measured); Fit(over, loc, I18n.Tr("Who"), TextPt, LogWhoWidth, ref measured);
                    Fit(over, loc, I18n.Tr("What"), TextPt, LogWhatWidth, ref measured); Fit(over, loc, I18n.Tr("Whom"), TextPt, LogWhomWidth, ref measured);
                    Fit(over, loc, "12/24/26 23:59", TextPt, LogTimeWidth - 2, ref measured);
                    int bar = 230 + 270 + 230 + 240 + AdminMenuRules.LauncherWidth(I18n.Tr("Clear filters")) + 8 * 6;
                    for (int i = 0; i < SpanHours.Length; i++) bar += AdminMenuRules.LauncherWidth(SpanWord(i));
                    measured++;
                    if (bar > AdminMenuRules.ContentWidth) over.Append(loc).Append(":log filters ").Append(bar).Append(' ');
                    Fit(over, loc, I18n.Tr("Player: anyone"), 13, 222, ref measured); Fit(over, loc, I18n.Tr("Kind: all"), 13, 262, ref measured); Fit(over, loc, I18n.Tr("By: anyone"), 13, 222, ref measured);
                    foreach (long code in new long[] { 404, 503 }) { Fit(over, loc, LogNote(false, false, true, code, 0, ""), 13, 1380, ref measured); Fit(over, loc, LogNote(true, false, true, code, 3, "12/24/26 23:59"), 13, 1380, ref measured); Fit(over, loc, OverviewLine(true, true, false, code, "12/24/26 23:59"), TextPt, 1800, ref measured); }
                    Fit(over, loc, I18n.Tr("Time served"), TextPt, 200, ref measured); Fit(over, loc, I18n.Tr("Time left"), TextPt, 200, ref measured);
                    // the Server page's state column: two lines of a third
                    foreach (var line in new[] { Maintenance(With("maintenance", "1"), ""), LockdownWord(true), LockdownWord(false) }) Fit(over, loc, line, 14, 2 * ThirdWidth - 120, ref measured);
                    foreach (ReadSays rs in Enum.GetValues(typeof(ReadSays))) Fit(over, loc, ServerLine(rs, "12/24/26 23:59"), TextPt, 2 * ThirdWidth - 120, ref measured);
                    Fit(over, loc, ForReview(Full(), "w", ReadSays.Stale, "12/24/26 23:59"), TextPt, 2 * ThirdWidth - 120, ref measured);
                    Fit(over, loc, ListHead(I18n.Tr("Flagged Matches"), ListSays.Stale, 0, NothingWaits(), "12/24/26 23:59"), TextPt, 2 * ThirdWidth - 120, ref measured);
                    Fit(over, loc, Lockdown(true, ReadSays.Stale, "12/24/26 23:59", new string('W', 32)), 14, 1800, ref measured);
                    Fit(over, loc, Maintenance(With("maintenance", "1"), ""), 14, 1800, ref measured);
                }
                Check(r, "fit: in every language each text of this list is within the width the rules give its place", over.Length == 0, over.Length == 0 ? measured + " texts" : over.ToString().TrimEnd());
                I18n.HarnessLocale = "en";
                var red = new StringBuilder(); int one = 0; Fit(red, "en", new string('W', 60), TextPt, TileWidth, ref one);
                Check(r, "fit: the measure says so of a text that is too wide", red.Length > 0, red.ToString());

                // M9 (CLIENT-FOLD-4-FIX2): every sentence a helper builds is one template of the
                // catalogue, its punctuation included: under a catalogue whose templates carry
                // marks of their own, each form shows those marks and no code punctuation.
                var m9 = new StringBuilder();
                foreach (var loc in new[] { "es", "ru", "uk", "sv" })
                    foreach (var key in M9Keys) if (!I18n.HasRow(loc, key)) m9.Append(loc).Append(':').Append(key.Replace("\u0004", "|")).Append("; ");
                Check(r, "catalogue (M9): every template of the admin page's helpers has a row in the four catalogues", m9.Length == 0, m9.Length == 0 ? (4 * M9Keys.Length) + " rows" : m9.ToString().TrimEnd());
                I18n.RegisterCatalogue("zz", M9Marks());
                I18n.HarnessLocale = "zz";
                var p9 = AdminModel.FullPairs(); p9[AdminModel.WaitKeys[0]] = "null"; p9[AdminModel.WaitKeys[1]] = "null";
                var two = AdminModel.ParseOverview(AdminModel.Body(p9));
                string z1 = TileNote(1, o, Now) + "|" + TileNote(2, o, Now) + "|" + TileNote(3, five, Now) + "|" + WaitLine(five) + "|" + WaitLeftOut(two)
                          + "|" + ForReview(five, "w", ReadSays.Read, "t") + "|" + ForReview(five, "w", ReadSays.Stale, "t");
                Check(r, "sentences (M9): the tiles' notes and the waiting lines are the catalogue's whole templates",
                    z1 == "1v1=3 2v2=2 1v2=1 FFA=4|UTC day ~ 3.4 fewer than the 7-day mean of 91.4|the oldest from 3 days ago ~ not counted: Player reports|Waiting: 20 ~ not counted: Player reports"
                        + "|not counted: Player reports + Bug reports|For review: 20 ~ not counted: Player reports|For review: 20 ~ not counted: Player reports @ t", z1);
                string z2 = ListHead("L", ListSays.Count, 2, "none", "t") + "|" + ListHead("L", ListSays.None, 0, "none", "t") + "|" + ListHead("L", ListSays.Reading, 0, "none", "t")
                          + "|" + ListHead("L", ListSays.Stale, 0, "none", "t") + "|" + ListHead("L", ListSays.Stale, 2, "none", "t");
                Check(r, "sentences (M9): a list's caption in each state is the catalogue's whole template", z2 == "L [2]|L = none|L = reading the list...|L = none @ t|L @ t", z2);
                var row9 = new AdminModel.LogRow { Actor = "765", ActorName = "Mod A", Reason = "r" };
                string z3 = Column("12/24", new[] { "a", "b" }, new[] { new int?[] { 1 }, new int?[] { null } }, 0) + "|" + One("2026-11", new int?[] { 14 }, 0) + "|" + Details(row9, "t").Replace("\n", "/");
                Check(r, "sentences (M9): a chart's column and a record's lines are the catalogue's whole templates",
                    z3 == "12/24 | a=1 + b=no reading|2026-11 | 14|Time = t/Who = Mod A (765)/Why: r", z3);
                I18n.HarnessLocale = "en";
            }
            finally { I18n.HarnessLocale = saved; }
            return r;
        }

        private static AdminModel.Overview BigNumbers()
        {
            var p = AdminModel.FullPairs();
            foreach (var k in new[] { "online", "queue_1v1", "queue_2v2", "queue_1v2", "queue_ffa", "live_games", "active_bans", "bans_ending_7d" }) p[k] = "1234";
            p["games_today"] = "12"; p["games_avg7"] = "1234.5";
            foreach (var k in AdminModel.WaitKeys) { p[k] = "1234"; p[k + "_at"] = "\"2026-01-01T00:00:00Z\""; }
            return AdminModel.ParseOverview(AdminModel.Body(p));
        }

        private static void Fit(StringBuilder over, string loc, string text, int pt, double width, ref int measured)
        {
            measured++;
            double w = AdminMenuRules.TextWidth(text, pt);
            if (w > width) over.Append(loc).Append(":\"").Append(text).Append("\" ").Append((int)Math.Ceiling(w)).Append('>').Append((int)width).Append("; ");
        }

        private static string F(double v) { return Math.Round(v, 3).ToString("0.###", CultureInfo.InvariantCulture); }

        /// <summary>F3: the lines a text takes wrapped at its spaces into lines `width`
        /// wide at pt; int.MaxValue when one word alone is wider than a line.</summary>
        private static int Lines(string text, int pt, double width)
        {
            int lines = 1; double x = 0, space = AdminMenuRules.TextWidth(" ", pt);
            foreach (var part in (text ?? "").Split(' '))
            {
                double pw = AdminMenuRules.TextWidth(part, pt);
                if (pw > width) return int.MaxValue;
                if (x > 0 && x + space + pw > width) { lines++; x = pw; }
                else x += (x > 0 ? space : 0) + pw;
            }
            return lines;
        }

        // A tile's note in two lines: the whole within TileNoteWidth, and no word wider than TileNoteWord.
        private static void FitTwo(StringBuilder over, string loc, string text, ref int measured)
        {
            Fit(over, loc, text, TextPt, TileNoteWidth, ref measured);
            foreach (var w in text.Split(' '))
                if (AdminMenuRules.TextWidth(w, TextPt) > TileNoteWord) over.Append(loc).Append(":word \"").Append(w).Append("\"; ");
        }

        private static void Legend(StringBuilder over, string loc, string[] words, ref int measured, string note = "")
        {
            double x = 0; measured++;
            for (int i = 0; i < words.Length; i++) x += 16 + AdminMenuRules.TextWidth(words[i], TextPt) + 18;
            if (note.Length > 0) x += AdminMenuRules.TextWidth(note, TextPt);
            if (x > BlockWidth - 16) over.Append(loc).Append(":legend ").Append(words[0]).Append(' ').Append((int)x).Append("; ");
        }

        private static void Check(SelfTestResult r, string name, bool ok, string got)
        {
            if (ok) r.Passed++; else r.Failed++;
            r.Report.Append(ok ? "PASS" : "FAIL").Append(" | case=").Append(name).Append(" | got=").Append(got.Replace("\n", "/n")).Append('\n');
        }
    }
}

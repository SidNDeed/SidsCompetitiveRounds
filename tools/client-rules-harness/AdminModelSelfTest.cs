using System;
using System.Collections.Generic;
using System.Globalization;
using System.Text;

namespace CompetitiveRounds
{
    /// <summary>ADMIN-UI-1 A5: the two answers' parser, as suite "adminmodel":
    /// an answer with every key, with none, with a null in each place, names
    /// holding quotes, brackets and the words of a key, and texts that are no
    /// answer at all. Nothing thrown comes out of it.</summary>
    internal static partial class AdminModel
    {
        internal sealed class SelfTestResult { internal int Passed, Failed; internal readonly StringBuilder Report = new StringBuilder(); }

        /// <summary>The whole answer of the contract, invented.</summary>
        internal static Dictionary<string, string> FullPairs()
        {
            var p = new Dictionary<string, string>(StringComparer.Ordinal);
            p["now"] = "\"2026-11-24T10:20:30Z\""; p["build"] = "1"; p["online"] = "41"; p["queue_1v1"] = "3"; p["queue_2v2"] = "2"; p["queue_1v2"] = "1"; p["queue_ffa"] = "4"; p["live_games"] = "7";
            p["active_bans"] = "12"; p["bans_ending_7d"] = "2"; p["active_mutes"] = "5"; p["games_today"] = "88"; p["games_avg7"] = "91.4"; p["dc_today"] = "3"; p["dc_avg7"] = "4.0";
            p["lockdown"] = "0"; p["alert"] = "\"\""; p["maintenance"] = "0";
            for (int i = 0; i < WaitKeys.Length; i++) { p[WaitKeys[i]] = (i + 1).ToString(CultureInfo.InvariantCulture); p[WaitKeys[i] + "_at"] = "\"2026-11-2" + i + "T00:00:00Z\""; }
            p["days"] = "[\"2026-11-23\",\"2026-11-24\"]";
            foreach (var k in GameKeys) p[k] = "[1,2]";
            foreach (var k in ModKeys) p[k] = "[0,3]";
            p["new_players"] = "[5,6]"; p["dcs"] = "[7,8]";
            p["hours"] = "[\"2026-11-24T09:00:00Z\",\"2026-11-24T10:00:00Z\"]"; p["h_online"] = "[20,null]"; p["h_queue"] = "[null,4]";
            p["months"] = "[\"2026-10\",\"2026-11\"]"; p["b_month"] = "[9,1]";
            p["versions"] = "[\"1.44.2\",\"other\"]"; p["version_players"] = "[100,3]";
            p["last"] = "[{\"at\":\"2026-11-24T10:00:00Z\",\"actor\":\"Mod One\",\"action\":\"chat_mute\",\"who\":\"Player A\",\"why\":\"spam\"}]";
            return p;
        }

        internal static string Body(Dictionary<string, string> p)
        {
            var sb = new StringBuilder("{");
            foreach (var kv in p) { if (sb.Length > 1) sb.Append(','); sb.Append('"').Append(kv.Key).Append("\":").Append(kv.Value); }
            return sb.Append('}').ToString();
        }

        private static string S(Num n) { return n.State == Have.Value ? n.Value.ToString("0.#", CultureInfo.InvariantCulture) : n.State.ToString(); }

        private static string Join(int?[] a)
        {
            if (a == null) return "none";
            var sb = new StringBuilder();
            foreach (var v in a) { if (sb.Length > 0) sb.Append(' '); sb.Append(v.HasValue ? v.Value.ToString(CultureInfo.InvariantCulture) : "null"); }
            return sb.ToString();
        }

        private static string Scalars(Overview o)
        {
            return S(o.Build) + "," + S(o.Online) + "," + S(o.Queue1v1) + "," + S(o.Queue2v2) + "," + S(o.Queue1v2) + "," + S(o.QueueFfa) + "," + S(o.LiveGames) + "," + S(o.ActiveBans) + "," + S(o.BansEnding) + ","
                + S(o.ActiveMutes) + "," + S(o.GamesToday) + "," + S(o.GamesAvg7) + "," + S(o.DcToday) + "," + S(o.DcAvg7) + "," + S(o.Lockdown) + "," + S(o.Maintenance) + "," + o.AlertState + "," + (o.Now.HasValue ? o.Now.Value.ToString("HH:mm:ss", CultureInfo.InvariantCulture) : "none");
        }

        private static string Waits(Overview o)
        {
            var sb = new StringBuilder();
            foreach (var w in o.Waits) sb.Append(S(w.Count)).Append('@').Append(w.At.HasValue ? w.At.Value.ToString("dd", CultureInfo.InvariantCulture) : w.AtState.ToString()).Append(' ');
            return sb.ToString().TrimEnd();
        }

        private static string Arrays(Overview o)
        {
            string g = ""; foreach (var a in o.Games) g += Join(a) + ";";
            string m = ""; foreach (var a in o.Mods) m += Join(a) + ";";
            return (o.Days == null ? "none" : string.Join(" ", o.Days)) + "|" + g + "|" + m + "|" + Join(o.NewPlayers) + "|" + Join(o.Dcs) + "|" + (o.Hours == null ? "none" : o.Hours.Length.ToString()) + "|" + Join(o.HOnline) + "|" + Join(o.HQueue)
                + "|" + (o.Months == null ? "none" : string.Join(" ", o.Months)) + "|" + Join(o.BMonth) + "|" + (o.Versions == null ? "none" : string.Join(" ", o.Versions)) + "|" + Join(o.VersionPlayers) + "|" + (o.LastRows == null ? "none" : o.LastRows.Count.ToString());
        }

        internal static SelfTestResult SelfTest()
        {
            var r = new SelfTestResult();

            var o = ParseOverview(Body(FullPairs()));
            Check(r, "overview: every scalar of the contract is read as it stands", Scalars(o) == "1,41,3,2,1,4,7,12,2,5,88,91.4,3,4,0,0,Value,10:20:30" && o.Read, Scalars(o));
            Check(r, "overview: every waiting pair is read, count and time", Waits(o) == "1@20 2@21 3@22 4@23 5@24 6@25", Waits(o));
            Check(r, "overview: every array is read, a null inside kept a null",
                Arrays(o) == "2026-11-23 2026-11-24|1 2;1 2;1 2;1 2;1 2;|0 3;0 3;0 3;0 3;0 3;0 3;|5 6|7 8|2|20 null|null 4|2026-10 2026-11|9 1|1.44.2 other|100 3|1", Arrays(o));
            Check(r, "overview: the last actions are read", o.LastRows.Count == 1 && o.LastRows[0].Actor == "Mod One" && o.LastRows[0].Action == "chat_mute" && o.LastRows[0].Who == "Player A" && o.LastRows[0].Why == "spam" && o.LastRows[0].At.HasValue, o.LastRows.Count == 1 ? o.LastRows[0].Actor : "no row");
            string sums = WaitSum(o) + "," + WaitOldest(o).Value.ToString("dd", CultureInfo.InvariantCulture);
            Check(r, "overview: what waits is the sum of the pairs, the oldest the earliest time of one that waits", sums == "21,20", sums);

            var e = ParseOverview("{}");
            string absent = Scalars(e) + "|" + Waits(e) + "|" + Arrays(e);
            Check(r, "overview: an answer with no key at all is read, and everything in it is absent (an older server)",
                e.Read && absent == "Absent,Absent,Absent,Absent,Absent,Absent,Absent,Absent,Absent,Absent,Absent,Absent,Absent,Absent,Absent,Absent,Absent,none|Absent@Absent Absent@Absent Absent@Absent Absent@Absent Absent@Absent Absent@Absent|none|none;none;none;none;none;|none;none;none;none;none;none;|none|none|none|none|none|none|none|none|none|none"
                && !WaitSum(e).HasValue && !WaitOldest(e).HasValue, absent);

            var bad = new StringBuilder();
            foreach (var key in FullPairs().Keys)
            {
                var p = FullPairs(); p[key] = "null";
                var n = ParseOverview(Body(p));
                if (!n.Read) bad.Append(key).Append(" unread; ");
                // one key alone changes: the others read as before
                int changed = 0;
                if (Scalars(n) != Scalars(o)) changed++;
                if (Waits(n) != Waits(o)) changed++;
                if (Arrays(n) != Arrays(o)) changed++;
                if (changed != 1) bad.Append(key).Append(" changed ").Append(changed).Append("; ");
            }
            Check(r, "overview: a null in any one place leaves the answer read and changes one group alone (scalars, waits or arrays)", bad.Length == 0, bad.Length == 0 ? FullPairs().Count + " places" : bad.ToString());

            var nulls = FullPairs(); nulls["live_games"] = "null"; nulls["wait_held"] = "null"; nulls["wait_held_at"] = "null";
            var nn = ParseOverview(Body(nulls));
            string nl = S(nn.LiveGames) + "," + S(nn.Waits[2].Count) + "," + WaitSum(nn);
            Check(r, "overview: a null is not an absent key, and the sum leaves it out", nl == "Null,Null,18", nl);

            var wrong = FullPairs(); wrong["online"] = "\"41\""; wrong["build"] = "true"; wrong["active_bans"] = "-1"; wrong["games_today"] = "1.5"; wrong["h_online"] = "[1,\"2\"]"; wrong["days"] = "[1,2]"; wrong["last"] = "{}"; wrong["alert"] = "7"; wrong["wait_held"] = "[]"; wrong["wait_held_at"] = "\"yesterday\"";
            var ww = ParseOverview(Body(wrong));
            string w2 = S(ww.Online) + "," + S(ww.Build) + "," + S(ww.ActiveBans) + "," + S(ww.GamesToday) + "," + Join(ww.HOnline) + "," + (ww.Days == null) + "," + (ww.LastRows == null) + "," + ww.AlertState + "," + S(ww.Waits[2].Count) + "@" + ww.Waits[2].AtState;
            Check(r, "overview: a value of another type than the contract's counts as absent, never as 0", w2 == "Absent,Absent,Absent,Absent,none,True,True,Absent,Absent@Absent", w2);

            var huge = FullPairs(); huge["online"] = "10000000000000000000"; huge["active_bans"] = "9007199254740992";
            var hg = ParseOverview(Body(huge));
            string hs = hg.Online.State + "," + hg.ActiveBans.State;
            Check(r, "overview: a number past 2^53 (no exact whole there) counts as absent; 2^53 itself is read", hs == "Absent,Value", hs);

            var names = FullPairs();
            names["last"] = "[{\"at\":\"2026-11-24T10:00:00Z\",\"actor\":\"a \\\"quoted\\\" ] } name\",\"action\":\"x\",\"who\":\"\\\"online\\\":999,\\\"last\\\":[\",\"why\":\"back\\\\slash \\u0416 \\n {\\\"build\\\":7}\"}]";
            names["alert"] = "\"\\\"maintenance\\\":1, } ] [ {\"";
            var nm = ParseOverview(Body(names));
            string nms = nm.LastRows.Count == 1 ? nm.LastRows[0].Actor + "~" + nm.LastRows[0].Who + "~" + nm.LastRows[0].Why.Replace("\n", "/n") : "no row";
            Check(r, "overview: names holding quotes, brackets and the words of a key are read whole and change no other key",
                nms == "a \"quoted\" ] } name~\"online\":999,\"last\":[~back\\slash \u0416 /n {\"build\":7}" && S(nm.Online) == "41" && S(nm.Maintenance) == "0" && nm.Alert == "\"maintenance\":1, } ] [ {", nms);

            var thrown = new StringBuilder(); int tried = 0;
            string full = Body(FullPairs());
            var texts = new List<string> { null, "", " ", "null", "[]", "7", "\"x\"", "{", "}", "{\"a\"}", "{\"a\":}", "{\"a\":1,}", "{\"online\":1}x", "\uFEFF{\"online\":1}", "<html>502</html>", "{\"a\":\"\\u12\"}", "{\"a\":\"\\q\"}", "{\"a\":1e999}", "{\"a\":--1}", new string('[', 5000), "{\"a\":" + new string('{', 200) };
            for (int cut = 0; cut < full.Length; cut += 3) texts.Add(full.Substring(0, cut));
            foreach (var t in texts)
            {
                tried++;
                try { var x = ParseOverview(t); var y = ParseModlog(t); if (x == null || y == null) thrown.Append("null result; "); }
                catch (Exception ex) { thrown.Append(ex.GetType().Name).Append(" for ").Append(t == null ? "null" : t.Substring(0, Math.Min(20, t.Length))).Append("; "); }
            }
            Check(r, "reader: no text throws out of it, a cut answer at every third character included", thrown.Length == 0, thrown.Length == 0 ? tried + " texts" : thrown.ToString());
            string unread = ParseOverview("{\"online\":1").Read + "," + ParseOverview("[]").Read + "," + ParseOverview("{\"online\":1}x").Read + "," + ParseOverview("\uFEFF{\"online\":1}").Read;
            Check(r, "reader: a cut text, a list and an answer with words after it are no answer; a byte order mark before it is nothing", unread == "False,False,False,True", unread);

            string log = "{\"total\":3,\"counts_by_action\":[{\"action\":\"ban\",\"label\":\"Ban\",\"count\":2},{\"action\":\"chat_mute\",\"label\":\"\",\"count\":1},{\"action\":\"\",\"count\":1},{\"action\":\"x\"}],\"limit\":50,\"sort\":\"time\",\"dir\":\"desc\",\"next\":\"k2\",\"rows\":["
                + "{\"id\":\"7\",\"key\":\"k1\",\"at\":\"2026-11-24T10:00:00+00:00\",\"action\":\"ban\",\"action_label\":\"Ban\",\"actor\":\"76500000000000001\",\"actor_name\":\"Mod \\\"One\\\"\",\"players\":[{\"steam_id\":\"76500000000000002\",\"name\":\"A ] }\"},{\"steam_id\":\"76500000000000003\",\"name\":null}],\"reason\":null,\"sentence\":\"Banned for 30 days.\",\"part\":null,\"target_steam_id\":\"76500000000000002\",\"target_match_id\":null,\"target_series_id\":null,\"details\":{\"reason\":\"x\",\"n\":[1,2]}},"
                + "7,{\"id\":\"8\",\"details\":{}}],\"player\":{\"steam_id\":\"76500000000000002\",\"name\":\"A\"}}";
            var ml = ParseModlog(log);
            string mls = ml.Read + "," + S(ml.Total) + "," + ml.Counts.Count + "," + ml.Counts[1].Label + "," + ml.Next + "," + ml.Rows.Count + "," + ml.Rows[0].ActorName + "," + ml.Rows[0].Players.Count + "," + ml.Rows[0].Players[0].Name + "," + ml.Rows[0].Players[1].Name + "," + ml.Rows[0].Reason + "," + ml.Rows[0].Sentence + "," + ml.Rows[0].Details + "," + ml.Rows[1].Id + "," + ml.Rows[1].Details + "," + (ml.Rows[1].At.HasValue) + "," + ml.Player.Name;
            Check(r, "log: rows, counts, the next page's key and the player are read; a row that is no row is left out; a count without a word or number is left out",
                mls == "True,3,2,chat_mute,k2,2,Mod \"One\",2,A ] },,,Banned for 30 days.,{\"reason\":\"x\",\"n\":[1,2]},8,,False,A", mls);
            var mn = ParseModlog("{\"total\":0,\"counts_by_action\":[],\"next\":null,\"rows\":[]}");
            string mns = mn.Read + "," + S(mn.Total) + "," + mn.Counts.Count + "," + mn.Next.Length + "," + mn.Rows.Count + "," + (mn.Player == null);
            Check(r, "log: the last page's next is no key, and an empty log is read as one", mns == "True,0,0,0,0,True", mns);
            Check(r, "log: an answer without counts has none, not an empty list", ParseModlog("{\"rows\":[]}").Counts == null, (ParseModlog("{\"rows\":[]}").Counts == null).ToString());

            string times = (ParseTime("2026-11-24T10:00:00Z").Value.Kind) + "," + ParseTime("2026-11-24T12:00:00+02:00").Value.ToString("HH", CultureInfo.InvariantCulture) + "," + ParseTime("2026-11-24").Value.ToString("HH", CultureInfo.InvariantCulture) + "," + ParseTime("").HasValue + "," + ParseTime("soon").HasValue;
            Check(r, "time: UTC, an offset followed, a day at its start, and no time for a text that is none", times == "Utc,10,00,False,False", times);
            return r;
        }

        private static void Check(SelfTestResult r, string name, bool ok, string got)
        {
            if (ok) r.Passed++; else r.Failed++;
            r.Report.Append(ok ? "PASS" : "FAIL").Append(" | case=").Append(name).Append(" | got=").Append(got.Replace("\n", "/n")).Append('\n');
        }
    }
}

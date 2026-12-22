using System;
using System.Collections.Generic;
using System.Globalization;
using System.Text;

namespace CompetitiveRounds
{
    /// <summary>The answers of the admin pages' reads, read by hand (no
    /// JsonUtility): GET /api/v1/admin/overview and GET /api/v1/admin/modlog.
    /// Every key may be absent (an older server) and every value may be null;
    /// the two are kept apart, because an absent key is "not recorded yet" and a
    /// null is "this server does not measure it". Nothing here throws: a text
    /// that is no JSON object gives an empty answer, and a value of another type
    /// than the contract's counts as absent. Unity-free; the client harness runs
    /// it (suite "adminmodel").</summary>
    internal static partial class AdminModel
    {
        // ---- the contract's literals ----------------------------------------

        internal const string OverviewAction = "overview", OverviewPath = "/api/v1/admin/overview";
        internal const string ModlogAction = "modlog_list", ModlogPath = "/api/v1/admin/modlog";

        internal static readonly string[] ScalarKeys =
        {
            "now", "build", "online", "queue_1v1", "queue_2v2", "queue_1v2", "queue_ffa", "live_games",
            "active_bans", "bans_ending_7d", "active_mutes", "games_today", "games_avg7", "dc_today", "dc_avg7",
            "lockdown", "alert", "maintenance",
        };

        /// <summary>The six waiting pairs, in the order the page draws them; the
        /// oldest one's time is under the same word with _at.</summary>
        internal static readonly string[] WaitKeys =
        {
            "wait_player_reports", "wait_bug_reports", "wait_held", "wait_flagged", "wait_mail_reports", "wait_cosmetics",
        };

        internal static readonly string[] GameKeys = { "g_ranked", "g_2v2", "g_1v2", "g_ffa", "g_casual" };
        internal static readonly string[] ModKeys = { "m_bans", "m_mutes", "m_deleted", "m_results", "m_reversed", "m_other" };
        internal static readonly string[] ArrayKeys =
        {
            "days", "new_players", "dcs", "hours", "h_online", "h_queue", "months", "b_month", "versions", "version_players", "last",
        };

        // ---- values -----------------------------------------------------------

        internal enum Have { Absent, Null, Value }

        /// <summary>One number of an answer: absent, null, or a value.</summary>
        internal struct Num
        {
            internal Have State;
            internal double Value;
            internal bool Known { get { return State == Have.Value; } }
            internal int Int { get { return State == Have.Value ? (int)Math.Min(Value, int.MaxValue) : 0; } }
            internal static Num Of(double v) { return new Num { State = Have.Value, Value = v }; }
        }

        internal sealed class Wait
        {
            internal string Key;
            internal Num Count;
            internal Have AtState;
            internal DateTime? At;
        }

        internal sealed class Last { internal DateTime? At; internal string Actor = "", Action = "", Who = "", Why = ""; }

        internal sealed class Overview
        {
            /// <summary>True when the body was a JSON object at all.</summary>
            internal bool Read;
            internal DateTime? Now;
            internal Num Build, Online, Queue1v1, Queue2v2, Queue1v2, QueueFfa, LiveGames, ActiveBans, BansEnding, ActiveMutes;
            internal Num GamesToday, GamesAvg7, DcToday, DcAvg7, Lockdown, Maintenance;
            /// <summary>The live alert's text, "" for none, null for an absent key or a null.</summary>
            internal string Alert;
            internal Have AlertState;
            internal readonly List<Wait> Waits = new List<Wait>();
            internal string[] Days, Hours, Months, Versions;
            internal int?[][] Games = new int?[GameKeys.Length][];
            internal int?[][] Mods = new int?[ModKeys.Length][];
            internal int?[] NewPlayers, Dcs, HOnline, HQueue, BMonth, VersionPlayers;
            /// <summary>Null when the key is absent or null.</summary>
            internal List<Last> LastRows;
        }

        internal sealed class Player { internal string SteamId = "", Name = ""; }
        internal sealed class Count { internal string Action = "", Label = ""; internal int N; }

        internal sealed class LogRow
        {
            internal string Id = "", Key = "", Action = "", Label = "", Actor = "", ActorName = "", Reason = "", Sentence = "", Part = "";
            internal string TargetSteamId = "", TargetMatchId = "", TargetSeriesId = "", Details = "";
            internal DateTime? At;
            internal readonly List<Player> Players = new List<Player>();
        }

        internal sealed class Modlog
        {
            internal bool Read;
            internal Num Total;
            /// <summary>Null when the key is absent.</summary>
            internal List<Count> Counts;
            /// <summary>The key of the next page; "" on the last one.</summary>
            internal string Next = "";
            internal readonly List<LogRow> Rows = new List<LogRow>();
            internal Player Player;
        }

        // ---- the two answers ------------------------------------------------

        internal static Overview ParseOverview(string body)
        {
            var o = new Overview();
            for (int i = 0; i < WaitKeys.Length; i++) o.Waits.Add(new Wait { Key = WaitKeys[i] });
            Node n = Parse(body);
            if (n == null || n.Obj == null) return o;
            o.Read = true;
            o.Now = Time(n, "now");
            o.Build = Whole(n, "build"); o.Online = Whole(n, "online");
            o.Queue1v1 = Whole(n, "queue_1v1"); o.Queue2v2 = Whole(n, "queue_2v2");
            o.Queue1v2 = Whole(n, "queue_1v2"); o.QueueFfa = Whole(n, "queue_ffa");
            o.LiveGames = Whole(n, "live_games"); o.ActiveBans = Whole(n, "active_bans");
            o.BansEnding = Whole(n, "bans_ending_7d"); o.ActiveMutes = Whole(n, "active_mutes");
            o.GamesToday = Whole(n, "games_today"); o.GamesAvg7 = Number(n, "games_avg7");
            o.DcToday = Whole(n, "dc_today"); o.DcAvg7 = Number(n, "dc_avg7");
            o.Lockdown = Whole(n, "lockdown"); o.Maintenance = Whole(n, "maintenance");
            Node alert = n.Get("alert");
            o.AlertState = alert == null ? Have.Absent : alert.Kind == NodeKind.Null ? Have.Null : alert.Kind == NodeKind.Str ? Have.Value : Have.Absent;
            o.Alert = o.AlertState == Have.Value ? alert.Str : null;
            for (int i = 0; i < WaitKeys.Length; i++)
            {
                o.Waits[i].Count = Whole(n, WaitKeys[i]);
                Node at = n.Get(WaitKeys[i] + "_at");
                o.Waits[i].AtState = at == null ? Have.Absent : at.Kind == NodeKind.Null ? Have.Null : Have.Value;
                o.Waits[i].At = Time(n, WaitKeys[i] + "_at");
                if (!o.Waits[i].At.HasValue && o.Waits[i].AtState == Have.Value) o.Waits[i].AtState = Have.Absent;
            }
            o.Days = Words(n, "days"); o.Hours = Words(n, "hours"); o.Months = Words(n, "months"); o.Versions = Words(n, "versions");
            for (int i = 0; i < GameKeys.Length; i++) o.Games[i] = Ints(n, GameKeys[i]);
            for (int i = 0; i < ModKeys.Length; i++) o.Mods[i] = Ints(n, ModKeys[i]);
            o.NewPlayers = Ints(n, "new_players"); o.Dcs = Ints(n, "dcs");
            o.HOnline = Ints(n, "h_online"); o.HQueue = Ints(n, "h_queue");
            o.BMonth = Ints(n, "b_month"); o.VersionPlayers = Ints(n, "version_players");
            Node last = n.Get("last");
            if (last != null && last.Arr != null)
            {
                o.LastRows = new List<Last>();
                for (int i = 0; i < last.Arr.Count; i++)
                {
                    Node r = last.Arr[i];
                    if (r == null || r.Obj == null) continue;
                    o.LastRows.Add(new Last { At = Time(r, "at"), Actor = Text(r, "actor"), Action = Text(r, "action"), Who = Text(r, "who"), Why = Text(r, "why") });
                }
            }
            return o;
        }

        internal static Modlog ParseModlog(string body)
        {
            var m = new Modlog();
            Node n = Parse(body);
            if (n == null || n.Obj == null) return m;
            m.Read = true;
            m.Total = Whole(n, "total");
            Node counts = n.Get("counts_by_action");
            if (counts != null && counts.Arr != null)
            {
                m.Counts = new List<Count>();
                for (int i = 0; i < counts.Arr.Count; i++)
                {
                    Node c = counts.Arr[i];
                    if (c == null || c.Obj == null) continue;
                    Num k = Whole(c, "count");
                    string word = Text(c, "action");
                    if (word.Length == 0 || !k.Known) continue;
                    string label = Text(c, "label");
                    m.Counts.Add(new Count { Action = word, Label = label.Length > 0 ? label : word, N = k.Int });
                }
            }
            m.Next = Text(n, "next");
            Node rows = n.Get("rows");
            if (rows != null && rows.Arr != null)
                for (int i = 0; i < rows.Arr.Count; i++)
                {
                    Node r = rows.Arr[i];
                    if (r == null || r.Obj == null) continue;
                    var row = new LogRow
                    {
                        Id = Text(r, "id"), Key = Text(r, "key"), At = Time(r, "at"),
                        Action = Text(r, "action"), Label = Text(r, "action_label"),
                        Actor = Text(r, "actor"), ActorName = Text(r, "actor_name"),
                        Reason = Text(r, "reason"), Sentence = Text(r, "sentence"), Part = Raw(r, "part"),
                        TargetSteamId = Text(r, "target_steam_id"), TargetMatchId = Text(r, "target_match_id"),
                        TargetSeriesId = Text(r, "target_series_id"), Details = Raw(r, "details"),
                    };
                    Node players = r.Get("players");
                    if (players != null && players.Arr != null)
                        for (int p = 0; p < players.Arr.Count; p++)
                            if (players.Arr[p] != null && players.Arr[p].Obj != null)
                                row.Players.Add(new Player { SteamId = Text(players.Arr[p], "steam_id"), Name = Text(players.Arr[p], "name") });
                    m.Rows.Add(row);
                }
            Node who = n.Get("player");
            if (who != null && who.Obj != null) m.Player = new Player { SteamId = Text(who, "steam_id"), Name = Text(who, "name") };
            return m;
        }

        // ---- what the page says of an answer -----------------------------------

        /// <summary>What waits, added up: the pairs whose count is a value. Null
        /// when not one is (an older server), never 0 for a thing not read.</summary>
        internal static int? WaitSum(Overview o)
        {
            if (o == null) return null;
            long sum = 0; bool any = false;
            for (int i = 0; i < o.Waits.Count; i++) if (o.Waits[i].Count.Known) { any = true; sum += o.Waits[i].Count.Int; }
            return any ? (int?)(int)Math.Min(sum, int.MaxValue) : null;
        }

        /// <summary>The places (of WaitKeys) whose count WaitSum does not hold,
        /// because the answer has none for them.</summary>
        internal static List<int> WaitLeftOut(Overview o)
        {
            var l = new List<int>();
            if (o != null) for (int i = 0; i < o.Waits.Count; i++) if (!o.Waits[i].Count.Known) l.Add(i);
            return l;
        }

        /// <summary>The oldest waiting thing's time; null when none stands.</summary>
        internal static DateTime? WaitOldest(Overview o)
        {
            DateTime? best = null;
            if (o == null) return best;
            for (int i = 0; i < o.Waits.Count; i++)
                if (o.Waits[i].Count.Known && o.Waits[i].Count.Int > 0 && o.Waits[i].At.HasValue && (!best.HasValue || o.Waits[i].At.Value < best.Value))
                    best = o.Waits[i].At;
            return best;
        }

        // ---- a list's read ---------------------------------------------------------

        /// <summary>What a page knows of one list's read: whether any read of it has
        /// answered, whether the last one failed, whether one is under way, and when
        /// the last good read answered (the rows it gave stand with that time after a
        /// failed one: RULING-ADMIN-UI-LOOK1 F5). The read itself reports both its
        /// ends (ApiClient.AskList).
        /// M3 (CLIENT-FOLD-4-FIX2): "under way" is the one in-flight helper's mark
        /// (InFlightMark, lesson 508): it reads false once the request's host is gone
        /// or its bound has passed, and an answer of an older read changes nothing.
        /// A read given up so counts as a failed one (Says), never as "reading".</summary>
        internal sealed class ListState
        {
            internal bool Read, Failed;
            internal DateTime? At;
            private readonly InFlightMark _mark = new InFlightMark(InFlightMark.AdminReadSeconds);
            private readonly Func<double> _clock;
            // FIX 1B R1: the callbacks handed to reads of this list that no newest answer has called yet
            private readonly List<Action<bool>> _waiting = new List<Action<bool>>();
            internal ListState(Func<double> clock) { _clock = clock; }
            internal bool UnderWay { get { return _mark.Busy(_clock()); } }
            internal bool GaveUp { get { return _mark.GaveUp(_clock()); } }
            /// <summary>A read starts, driven by the host hostGone reads; its generation.</summary>
            internal int Begin(Func<bool> hostGone) { return _mark.Begin(hostGone, _clock()); }
            /// <summary>FIX 1B R1: a read starts with the callback its caller handed it; the callback waits
            /// in the list's state until the answer of the newest read of this list (Answer).</summary>
            internal int Begin(Func<bool> hostGone, Action<bool> then)
            {
                if (then != null) _waiting.Add(then);
                return Begin(hostGone);
            }
            /// <summary>The latest read's generation (ApiClient takes it right after AskList).</summary>
            internal int Gen { get { return _mark.Gen; } }
            /// <summary>FIX 1 M2: whether read g is the latest; a fetcher asks it before it keeps
            /// anything of an answer, so an older read's rows never stand under a newer read's
            /// time or caption.</summary>
            internal bool IsCurrent(int g) { return _mark.IsCurrent(g); }
            /// <summary>The answer of read g; false, and nothing changed, for an older read.</summary>
            internal bool End(int g, bool ok, DateTime now)
            {
                if (!_mark.End(g)) return false;
                if (ok) { Read = true; At = now; }
                Failed = !ok;
                return true;
            }
            /// <summary>Back to never read, with no read under way (F1: the identity
            /// changed or a flag was lost; an answer still on the wire is an older
            /// generation and changes nothing).</summary>
            internal void Clear() { Read = false; Failed = false; At = null; _mark.Clear(); _waiting.Clear(); }
            /// <summary>FIX 1B R1: the answer of read g with its result. Only the newest read's answer
            /// ends the read (End) and then calls every waiting callback once, in the order they were
            /// handed, with this answer's result, so a press whose own read was replaced opens over the
            /// newest rows; an older read's answer calls none and changes nothing. A Clear drops the
            /// waiting callbacks uncalled. A throw in one callback does not keep the next one from its
            /// call; the first throw is raised again after all of them ran.</summary>
            internal bool Answer(int g, bool ok, DateTime now)
            {
                if (!End(g, ok, now)) return false;
                var run = _waiting.ToArray();
                _waiting.Clear();
                Exception first = null;
                foreach (var cb in run)
                {
                    try { cb(ok); } catch (Exception ex) { if (first == null) first = ex; }
                }
                if (first != null) throw first;
                return true;
            }
        }

        // ---- typed reads ----------------------------------------------------------

        /// <summary>2^53: above it a double holds no exact whole number, so no count of the
        /// contract stands there; such a value counts as absent, as a negative one does.</summary>
        internal const double MaxWhole = 9007199254740992d;

        private static Num Number(Node o, string key)
        {
            Node n = o.Get(key);
            if (n == null) return new Num();
            if (n.Kind == NodeKind.Null) return new Num { State = Have.Null };
            if (n.Kind != NodeKind.Num || n.Value < 0 || double.IsNaN(n.Value) || double.IsInfinity(n.Value) || n.Value > MaxWhole) return new Num();
            return Num.Of(n.Value);
        }

        private static Num Whole(Node o, string key)
        {
            Num v = Number(o, key);
            return v.Known && v.Value != Math.Floor(v.Value) ? new Num() : v;
        }

        /// <summary>A text; "" when the key is absent, null or of another type.</summary>
        private static string Text(Node o, string key)
        {
            Node n = o.Get(key);
            return n != null && n.Kind == NodeKind.Str ? n.Str : "";
        }

        /// <summary>A value's own JSON text, "" when absent, null or empty.</summary>
        private static string Raw(Node o, string key)
        {
            Node n = o.Get(key);
            if (n == null || n.Kind == NodeKind.Null) return "";
            if (n.Kind == NodeKind.Str) return n.Str;
            if (n.Obj != null && n.Obj.Count == 0) return "";
            return n.Raw ?? "";
        }

        internal static DateTime? ParseTime(string iso)
        {
            DateTime d;
            if (string.IsNullOrEmpty(iso)) return null;
            return DateTime.TryParse(iso, CultureInfo.InvariantCulture, DateTimeStyles.AssumeUniversal | DateTimeStyles.AdjustToUniversal, out d) ? (DateTime?)d : null;
        }

        private static DateTime? Time(Node o, string key) { return ParseTime(Text(o, key)); }

        /// <summary>An array of texts; null unless every one of its elements is a text.</summary>
        private static string[] Words(Node o, string key)
        {
            Node n = o.Get(key);
            if (n == null || n.Arr == null) return null;
            var a = new string[n.Arr.Count];
            for (int i = 0; i < a.Length; i++)
            {
                if (n.Arr[i] == null || n.Arr[i].Kind != NodeKind.Str) return null;
                a[i] = n.Arr[i].Str;
            }
            return a;
        }

        /// <summary>An array of whole numbers and nulls; null when an element is anything else.</summary>
        private static int?[] Ints(Node o, string key)
        {
            Node n = o.Get(key);
            if (n == null || n.Arr == null) return null;
            var a = new int?[n.Arr.Count];
            for (int i = 0; i < a.Length; i++)
            {
                Node e = n.Arr[i];
                if (e == null) return null;
                if (e.Kind == NodeKind.Null) { a[i] = null; continue; }
                if (e.Kind != NodeKind.Num || e.Value < 0 || e.Value > int.MaxValue || e.Value != Math.Floor(e.Value)) return null;
                a[i] = (int)e.Value;
            }
            return a;
        }

        // ---- the reader ---------------------------------------------------------------

        internal enum NodeKind { Null, Bool, Num, Str, Arr, Obj }

        internal sealed class Node
        {
            internal NodeKind Kind;
            internal bool Bool;
            internal double Value;
            internal string Str;
            internal List<Node> Arr;
            internal Dictionary<string, Node> Obj;
            internal string Raw;
            internal Node Get(string key)
            {
                Node n;
                return Obj != null && Obj.TryGetValue(key, out n) ? n : null;
            }
        }

        private const int MaxDepth = 32;

        /// <summary>The whole text as one JSON value; null when it is none.</summary>
        internal static Node Parse(string s)
        {
            if (string.IsNullOrEmpty(s)) return null;
            try
            {
                int i = 0;
                Node n = Value(s, ref i, 0);
                if (n == null) return null;
                Skip(s, ref i);
                return i == s.Length ? n : null;
            }
            catch (Exception) { return null; }
        }

        private static void Skip(string s, ref int i)
        {
            while (i < s.Length && (s[i] == ' ' || s[i] == '\t' || s[i] == '\r' || s[i] == '\n' || s[i] == '﻿')) i++;
        }

        private static Node Value(string s, ref int i, int depth)
        {
            Skip(s, ref i);
            if (i >= s.Length || depth > MaxDepth) return null;
            int from = i;
            Node n;
            char c = s[i];
            if (c == '{') n = ReadObject(s, ref i, depth);
            else if (c == '[') n = ReadArray(s, ref i, depth);
            else if (c == '"') { string t = ReadString(s, ref i); n = t == null ? null : new Node { Kind = NodeKind.Str, Str = t }; }
            else if (Word(s, ref i, "true")) n = new Node { Kind = NodeKind.Bool, Bool = true };
            else if (Word(s, ref i, "false")) n = new Node { Kind = NodeKind.Bool };
            else if (Word(s, ref i, "null")) n = new Node { Kind = NodeKind.Null };
            else n = ReadNumber(s, ref i);
            if (n != null) n.Raw = s.Substring(from, i - from);
            return n;
        }

        private static bool Word(string s, ref int i, string w)
        {
            if (string.CompareOrdinal(s, i, w, 0, w.Length) != 0) return false;
            i += w.Length;
            return true;
        }

        private static Node ReadNumber(string s, ref int i)
        {
            int from = i;
            while (i < s.Length && (char.IsDigit(s[i]) || s[i] == '-' || s[i] == '+' || s[i] == '.' || s[i] == 'e' || s[i] == 'E')) i++;
            double v;
            if (i == from || !double.TryParse(s.Substring(from, i - from), NumberStyles.Float, CultureInfo.InvariantCulture, out v)) return null;
            return new Node { Kind = NodeKind.Num, Value = v };
        }

        private static string ReadString(string s, ref int i)
        {
            var sb = new StringBuilder();
            i++;
            while (i < s.Length)
            {
                char c = s[i++];
                if (c == '"') return sb.ToString();
                if (c != '\\') { sb.Append(c); continue; }
                if (i >= s.Length) return null;
                char e = s[i++];
                switch (e)
                {
                    case 'n': sb.Append('\n'); break;
                    case 't': sb.Append('\t'); break;
                    case 'r': sb.Append('\r'); break;
                    case 'b': sb.Append('\b'); break;
                    case 'f': sb.Append('\f'); break;
                    case 'u':
                        int code;
                        if (i + 4 > s.Length || !int.TryParse(s.Substring(i, 4), NumberStyles.AllowHexSpecifier, CultureInfo.InvariantCulture, out code)) return null;
                        sb.Append((char)code);
                        i += 4;
                        break;
                    case '"': case '\\': case '/': sb.Append(e); break;
                    default: return null;
                }
            }
            return null;
        }

        private static Node ReadArray(string s, ref int i, int depth)
        {
            var n = new Node { Kind = NodeKind.Arr, Arr = new List<Node>() };
            i++;
            Skip(s, ref i);
            if (i < s.Length && s[i] == ']') { i++; return n; }
            while (true)
            {
                Node e = Value(s, ref i, depth + 1);
                if (e == null) return null;
                n.Arr.Add(e);
                Skip(s, ref i);
                if (i >= s.Length) return null;
                if (s[i] == ',') { i++; continue; }
                if (s[i] == ']') { i++; return n; }
                return null;
            }
        }

        private static Node ReadObject(string s, ref int i, int depth)
        {
            var n = new Node { Kind = NodeKind.Obj, Obj = new Dictionary<string, Node>(StringComparer.Ordinal) };
            i++;
            Skip(s, ref i);
            if (i < s.Length && s[i] == '}') { i++; return n; }
            while (true)
            {
                Skip(s, ref i);
                if (i >= s.Length || s[i] != '"') return null;
                string key = ReadString(s, ref i);
                if (key == null) return null;
                Skip(s, ref i);
                if (i >= s.Length || s[i] != ':') return null;
                i++;
                Node v = Value(s, ref i, depth + 1);
                if (v == null) return null;
                n.Obj[key] = v;
                Skip(s, ref i);
                if (i >= s.Length) return null;
                if (s[i] == ',') { i++; continue; }
                if (s[i] == '}') { i++; return n; }
                return null;
            }
        }
    }
}

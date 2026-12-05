using System;
using System.Collections.Generic;
using System.Text;

namespace CompetitiveRounds
{
    /// <summary>
    /// ROSTER-OWNER-1, T10: the admin roster answer read by the shipped
    /// readers (AdminRosterRules, moved verbatim out of ApiClient by ruling
    /// Q4), EXECUTED. The answer gains a top-level "viewer_is_owner"; the
    /// list ParseAdminUsers reads must not change with it, and the flag reads
    /// true only for the literal true at a real key position. A display name
    /// or a note holding the key's text is user-authored and never reads as
    /// the key (#156).
    ///
    /// The cases are written against a pair of functions, so the same cases
    /// run on the real readers and on a mutant flag reader that finds the
    /// key's text anywhere (a plain IndexOf). The mutant must fail exactly the
    /// cases where the key's text sits in a name or a note and no real key
    /// says true. Ids and times are invented placeholders.
    /// </summary>
    internal static class AdminRosterRulesCases
    {
        internal sealed class Result
        {
            internal int Run, Fail;
            internal readonly StringBuilder Report = new StringBuilder();
        }

        private const string A1 = "{\"steam_id\":\"00000000000000101\",\"display_name\":\"Ada\","
            + "\"granted_by_steam_id\":\"00000000000000100\",\"granted_by_name\":\"Root\","
            + "\"granted_at\":\"2026-01-02T03:04:05Z\",\"notes\":\"first\"}";
        private const string A2 = "{\"steam_id\":\"00000000000000102\",\"display_name\":\"Bo\","
            + "\"granted_by_steam_id\":\"00000000000000101\",\"granted_by_name\":\"Ada\","
            + "\"granted_at\":\"2026-01-03T04:05:06Z\",\"notes\":\"\"}";
        // A name holding the key's text, escaped as the server's JSON escapes it.
        private const string NameWithKey = "\\\"viewer_is_owner\\\":true";
        private const string A2Named = "{\"steam_id\":\"00000000000000102\",\"display_name\":\"" + NameWithKey + "\","
            + "\"granted_by_steam_id\":\"00000000000000101\",\"granted_by_name\":\"Ada\","
            + "\"granted_at\":\"2026-01-03T04:05:06Z\",\"notes\":\"\"}";
        private const string A2Noted = "{\"steam_id\":\"00000000000000102\",\"display_name\":\"Bo\","
            + "\"granted_by_steam_id\":\"00000000000000101\",\"granted_by_name\":\"Ada\","
            + "\"granted_at\":\"2026-01-03T04:05:06Z\",\"notes\":\"\\\"viewer_is_owner\\\": true\"}";

        private static string Answer(string second, string tail)
        {
            return "{\"admins\":[" + A1 + "," + second + "]" + tail + "}";
        }

        private sealed class Row
        {
            internal string Id, Name, ById, ByName, At, Notes;
            internal Row(string id, string name, string byId, string byName, string at, string notes)
            { Id = id; Name = name; ById = byId; ByName = byName; At = at; Notes = notes; }
        }

        private static readonly Row R1 = new Row("00000000000000101", "Ada", "00000000000000100", "Root", "2026-01-02T03:04:05Z", "first");
        private static readonly Row R2 = new Row("00000000000000102", "Bo", "00000000000000101", "Ada", "2026-01-03T04:05:06Z", "");
        private static readonly Row R2Named = new Row("00000000000000102", "\"viewer_is_owner\":true", "00000000000000101", "Ada", "2026-01-03T04:05:06Z", "");
        private static readonly Row R2Noted = new Row("00000000000000102", "Bo", "00000000000000101", "Ada", "2026-01-03T04:05:06Z", "\"viewer_is_owner\": true");

        private static bool Same(List<AdminRosterRules.AdminUserEntry> got, params Row[] want)
        {
            if (got == null || got.Count != want.Length) return false;
            for (int i = 0; i < want.Length; i++)
            {
                var g = got[i];
                var w = want[i];
                if (g.steam_id != w.Id || g.display_name != w.Name || g.granted_by_steam_id != w.ById
                    || g.granted_by_name != w.ByName || g.granted_at != w.At || g.notes != w.Notes)
                    return false;
            }
            return true;
        }

        /// <summary>The mutant flag reader: the key's text found anywhere,
        /// then the value after the next colon.</summary>
        private static bool AnywhereReader(string json)
        {
            int k = json.IndexOf("viewer_is_owner", StringComparison.Ordinal);
            if (k < 0) return false;
            int v = json.IndexOf(':', k);
            if (v < 0) return false;
            v++;
            while (v < json.Length && char.IsWhiteSpace(json[v])) v++;
            return v + 4 <= json.Length && string.CompareOrdinal(json, v, "true", 0, 4) == 0;
        }

        // The cases the mutant must fail, and only these.
        private static readonly string[] MutantCatches =
        {
            "a name holding the key's text, no key: the flag reads false",
            "a name holding the key's text, then a real false: the flag reads false",
            "a note holding the key's text, no key: the flag reads false",
        };

        /// <summary>(case name, passed) for every case, on the given pair.</summary>
        private static List<KeyValuePair<string, bool>> Cases(
            Func<string, List<AdminRosterRules.AdminUserEntry>> parse, Func<string, bool> owner)
        {
            var c = new List<KeyValuePair<string, bool>>();
            void Add(string name, bool ok) => c.Add(new KeyValuePair<string, bool>(name, ok));

            string plain = Answer(A2, "");
            string flagged = Answer(A2, ",\"viewer_is_owner\":true");
            string spaced = Answer(A2, ", \"viewer_is_owner\" :  true");
            string falsy = Answer(A2, ",\"viewer_is_owner\":false");
            string quoted = Answer(A2, ",\"viewer_is_owner\":\"true\"");
            string named = Answer(A2Named, "");
            string namedFalse = Answer(A2Named, ",\"viewer_is_owner\":false");
            string namedTrue = Answer(A2Named, ",\"viewer_is_owner\":true");
            string noted = Answer(A2Noted, "");

            Add("no key: the list holds both admins, every field", Same(parse(plain), R1, R2));
            Add("no key: the flag reads false", !owner(plain));
            Add("key true: the list equals the list without the key", Same(parse(flagged), R1, R2));
            Add("key true: the flag reads true", owner(flagged));
            Add("key true after a space before its colon: the list is unchanged", Same(parse(spaced), R1, R2));
            Add("key false: the list is unchanged", Same(parse(falsy), R1, R2));
            Add("key false: the flag reads false", !owner(falsy));
            Add("key holding the string \"true\": the flag reads false", !owner(quoted));
            Add("a name holding the key's text: the list carries the name as text", Same(parse(named), R1, R2Named));
            Add("a name holding the key's text, no key: the flag reads false", !owner(named));
            Add("a name holding the key's text, then a real false: the flag reads false", !owner(namedFalse));
            Add("a name holding the key's text, then a real true: the flag reads true", owner(namedTrue));
            Add("a name holding the key's text, then a real true: the list is unchanged", Same(parse(namedTrue), R1, R2Named));
            Add("a note holding the key's text: the list carries the note as text", Same(parse(noted), R1, R2Noted));
            Add("a note holding the key's text, no key: the flag reads false", !owner(noted));
            Add("an empty body: an empty list and false", parse("").Count == 0 && !owner(""));
            return c;
        }

        private static void Check(Result r, string name, bool ok, string got)
        {
            r.Run++;
            if (!ok) r.Fail++;
            r.Report.Append(ok ? "PASS" : "FAIL").Append(" | case=").Append(name)
                    .Append(" | got=").Append(got ?? "(null)").Append('\n');
        }

        internal static Result Run()
        {
            var r = new Result();
            Func<string, List<AdminRosterRules.AdminUserEntry>> parse = AdminRosterRules.ParseAdminUsers;
            Func<string, bool> owner = AdminRosterRules.ParseViewerIsOwner;

            // The shipped readers: every case holds.
            foreach (var kv in Cases(parse, owner))
                Check(r, "real: " + kv.Key, kv.Value, kv.Value ? "holds" : "broken");

            // The mutation control: the anywhere reader fails exactly its cases.
            var failed = new List<string>();
            foreach (var kv in Cases(parse, AnywhereReader))
                if (!kv.Value) failed.Add(kv.Key);
            failed.Sort(StringComparer.Ordinal);
            var want = new List<string>(MutantCatches);
            want.Sort(StringComparer.Ordinal);
            bool exact = failed.Count == want.Count;
            for (int i = 0; exact && i < want.Count; i++) exact = failed[i] == want[i];
            Check(r, "mutant (a reader that takes the key's text inside a name) fails exactly its cases",
                  exact, "failed=" + string.Join(" / ", failed));
            return r;
        }
    }
}

using System.Collections.Generic;

namespace CompetitiveRounds
{
    /// <summary>ROSTER-OWNER-1 (ruling Q4, form A): the admin roster answer's
    /// readers, moved out of ApiClient verbatim so tools/client-rules-harness
    /// compiles and EXECUTES them (T10, suite `adminroster`). Unity-free and
    /// stateless: no Unity type, no field. ApiClient keeps one-line forwarders
    /// under the old names, signatures and access, so no call site changes.
    /// Each moved body is byte-equal to ApiClient's at the lane's base, and to
    /// the tag v1.41.0's; backend/tests/test_admin_roster_owner_client.py holds
    /// that.
    ///
    /// AdminUserEntry is ApiClient.AdminUserEntry's declaration, copied, not
    /// moved: callers name ApiClient.AdminUserEntry, so ApiClient keeps its
    /// own, and its ParseAdminUsers forwarder copies each of the six fields
    /// across. The same test holds the two declarations equal.</summary>
    internal static class AdminRosterRules
    {
        public class AdminUserEntry
        {
            public string steam_id, display_name, granted_by_steam_id, granted_by_name, granted_at, notes;
        }

        internal static List<AdminUserEntry> ParseAdminUsers(string json)
        {
            var list = new List<AdminUserEntry>();
            if (string.IsNullOrEmpty(json)) return list;
            // display_name/notes are user-authored, so both the array boundary and
            // the entry slicing are string-aware (#156).
            if (!LocateArray(json, "admins", out int open, out int close)) return list;
            foreach (string chunk in SliceTopLevelObjects(json.Substring(open + 1, close - open - 1)))
            {
                var e = new AdminUserEntry
                {
                    steam_id = ExtractJsonString(chunk, "steam_id"),
                    display_name = ExtractJsonString(chunk, "display_name"),
                    granted_by_steam_id = ExtractJsonString(chunk, "granted_by_steam_id"),
                    granted_by_name = ExtractJsonString(chunk, "granted_by_name"),
                    granted_at = ExtractJsonString(chunk, "granted_at"),
                    notes = ExtractJsonString(chunk, "notes"),
                };
                if (!string.IsNullOrEmpty(e.steam_id)) list.Add(e);
            }
            return list;
        }

        /// <summary>The roster answer's top-level "viewer_is_owner" (ROSTER-OWNER-1):
        /// true only for the literal true at a REAL key position
        /// (FindKeyOutsideStrings), so a display name or a note holding the text
        /// never reads as the key (#156). Absent or any other value: false.</summary>
        internal static bool ParseViewerIsOwner(string json)
        {
            const string key = "viewer_is_owner";
            int k = FindKeyOutsideStrings(json, key);
            if (k < 0) return false;
            int v = k + key.Length + 3;                  // past "viewer_is_owner":
            while (v < json.Length && char.IsWhiteSpace(json[v])) v++;
            return v + 4 <= json.Length && string.CompareOrdinal(json, v, "true", 0, 4) == 0;
        }

        internal static bool LocateArray(string json, string key, out int open, out int close)
        {
            open = close = -1;
            /* Aug 6 review find 6: the bracket MATCHING below is string-aware,
             * but locating the key with a plain IndexOf was not — and every
             * one of these boards carries `display_names` straight from
             * players.display_name, i.e. adversarial user text (#156). A
             * player literally named  ", "values": [  serializes that exact
             * substring into the body, so IndexOf would find the fake key
             * BEFORE the real one and anchor the scan inside a string
             * literal. Best case the arrays mis-align and ArraysAligned drops
             * the board; worst case a crafted equal-length payload renders
             * fabricated names and values on a GLOBAL leaderboard.
             *
             * Fix: walk the body string-aware and only accept a key match that
             * begins OUTSIDE a string literal — i.e. at a real key position. */
            int k = FindKeyOutsideStrings(json, key);
            if (k < 0) return false;
            open = json.IndexOf('[', k);
            if (open < 0) return false;
            close = FindMatchingBracketStringAware(json, open);
            return close > open;
        }

        /// <summary>Index of `"key":` occurring as a REAL object key (not inside
        /// a string value), or -1. Mirrors the scanning discipline of
        /// FindMatchingBracketStringAware.</summary>
        internal static int FindKeyOutsideStrings(string json, string key)
        {
            if (string.IsNullOrEmpty(json) || string.IsNullOrEmpty(key)) return -1;
            string needle = "\"" + key + "\":";
            bool inStr = false;
            for (int i = 0; i < json.Length; i++)
            {
                char c = json[i];
                if (inStr)
                {
                    if (c == '\\') { i++; continue; }
                    if (c == '"') inStr = false;
                    continue;
                }
                if (c == '"')
                {
                    // A key starts HERE, outside any string value. Test the
                    // needle at this position before entering the literal.
                    if (i + needle.Length <= json.Length
                        && string.CompareOrdinal(json, i, needle, 0, needle.Length) == 0)
                        return i;
                    inStr = true;
                }
            }
            return -1;
        }

        internal static string ExtractJsonString(string json, string key)
        {
            try
            {
                // When key is empty, we're reading the value right after a split point
                // Chunk starts with :"value",... so search for :"
                // When key is set, search for "key":"
                string search = string.IsNullOrEmpty(key) ? ":\"" : $"\"{key}\":\"";
                int start = json.IndexOf(search);
                if (start < 0) return "";
                start += search.Length;
                // Scan forward, skipping escaped chars. Without this, any value
                // containing a literal " (encoded as \" in JSON) truncates the
                // parse — bug reports with quoted log text were losing the rest
                // of the field + bleeding into adjacent fields.
                int i = start;
                var sb = new System.Text.StringBuilder();
                while (i < json.Length)
                {
                    char c = json[i];
                    if (c == '\\' && i + 1 < json.Length)
                    {
                        char nx = json[i + 1];
                        switch (nx)
                        {
                            case '"':  sb.Append('"');  i += 2; continue;
                            case '\\': sb.Append('\\'); i += 2; continue;
                            case '/':  sb.Append('/');  i += 2; continue;
                            case 'n':  sb.Append('\n'); i += 2; continue;
                            case 'r':  sb.Append('\r'); i += 2; continue;
                            case 't':  sb.Append('\t'); i += 2; continue;
                            case 'b':  sb.Append('\b'); i += 2; continue;
                            case 'f':  sb.Append('\f'); i += 2; continue;
                            case 'u':
                                if (i + 5 < json.Length)
                                {
                                    string hex = json.Substring(i + 2, 4);
                                    if (int.TryParse(hex, System.Globalization.NumberStyles.HexNumber,
                                                     System.Globalization.CultureInfo.InvariantCulture, out int code))
                                    {
                                        sb.Append((char)code);
                                        i += 6;
                                        continue;
                                    }
                                }
                                sb.Append(nx); i += 2; continue;
                            default: sb.Append(nx); i += 2; continue;
                        }
                    }
                    if (c == '"') break;
                    sb.Append(c);
                    i++;
                }
                return sb.ToString();
            }
            catch { return ""; }
        }

        /// <summary>Find the ']' closing the '[' at openPos, tracking JSON string
        /// literals — brackets INSIDE values must not derail the count. The plain
        /// FindMatchingBracket is only safe when string values can't contain
        /// brackets; these arrays are mostly USER-CONTROLLED display names
        /// ("[TAG] Bob", ">:[") — learning #61 family.</summary>
        // Sept 28 (board row 30a): the implementation moved to the Unity-free
        // SessionReportRules so tools/client-rules-harness EXECUTES it; the one
        // behaviour change is a null string, which answers -1 instead of throwing.
        internal static int FindMatchingBracketStringAware(string s, int openPos)
            => SessionReportRules.MatchBracket(s, openPos);

        /// <summary>Split a top-level JSON array into its object slices. Unlike
        /// FindMatchingBrace this is STRING-AWARE — GitHub release bodies are
        /// markdown that can legally contain braces.</summary>
        internal static List<string> SliceTopLevelObjects(string json)
        {
            var outp = new List<string>();
            if (string.IsNullOrEmpty(json)) return outp;
            int depth = 0, objStart = -1;
            bool inStr = false;
            for (int i = 0; i < json.Length; i++)
            {
                char c = json[i];
                if (inStr)
                {
                    if (c == '\\') i++;           // skip escaped char
                    else if (c == '"') inStr = false;
                    continue;
                }
                if (c == '"') { inStr = true; continue; }
                if (c == '{')
                {
                    if (depth == 0) objStart = i;
                    depth++;
                }
                else if (c == '}')
                {
                    depth--;
                    if (depth == 0 && objStart >= 0)
                    {
                        outp.Add(json.Substring(objStart, i - objStart + 1));
                        objStart = -1;
                    }
                }
            }
            return outp;
        }
    }
}

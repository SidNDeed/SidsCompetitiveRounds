using System;
using System.Text;

namespace CompetitiveRounds
{
    /// <summary>
    /// The depth-aware readers of a player-card answer, and the band a print
    /// row carries, kept free of Unity so the harness runs them
    /// (tools/client-rules-harness compiles this file). PcTopLevel, PcRawValue,
    /// PcStr and PcHas were moved here verbatim from ApiClient, which keeps
    /// PcTopLevel, PcStr and PcHas as one-line delegates so no caller changed;
    /// the arrangement AdminRosterRules.cs follows. ReadRarity holds
    /// ApiClient.ParsePcPrint's two rarity lines, so the parse the binder's
    /// Rarity sort starts from is the code BinderSortRules.SelfTest executes
    /// (bug 459).
    /// </summary>
    internal static class PrintWireRules
    {
        /// <summary>Raw value of `key` at the TOP level of the first JSON
        /// object in `json` (depth 1), or null.</summary>
        internal static string PcTopLevel(string json, string key)
        {
            if (string.IsNullOrEmpty(json) || string.IsNullOrEmpty(key)) return null;
            int n = json.Length;
            int start = json.IndexOf('{');
            if (start < 0) return null;
            string needle = "\"" + key + "\"";
            int depth = 0; bool inStr = false;
            for (int i = start; i < n; i++)
            {
                char c = json[i];
                if (inStr) { if (c == '\\') i++; else if (c == '"') inStr = false; continue; }
                if (c == '"')
                {
                    if (depth == 1 && string.CompareOrdinal(json, i, needle, 0, needle.Length) == 0)
                    {
                        int j = i + needle.Length;
                        while (j < n && (json[j] == ' ' || json[j] == '\t' || json[j] == '\r' || json[j] == '\n')) j++;
                        if (j < n && json[j] == ':')
                        {
                            j++;
                            while (j < n && (json[j] == ' ' || json[j] == '\t' || json[j] == '\r' || json[j] == '\n')) j++;
                            return PcRawValue(json, j);
                        }
                    }
                    inStr = true; continue;
                }
                if (c == '{' || c == '[') depth++;
                else if (c == '}' || c == ']') { depth--; if (depth <= 0) return null; }
            }
            return null;
        }

        private static string PcRawValue(string json, int j)
        {
            int n = json.Length;
            if (j >= n) return null;
            char c = json[j];
            if (c == '"')
            {
                int k = j + 1;
                while (k < n) { if (json[k] == '\\') { k += 2; continue; } if (json[k] == '"') break; k++; }
                // An UNTERMINATED string token means a truncated body, not a value.
                // Returning the fragment let a cut-off `{"error":"outdated` read back
                // as the global version floor and gate the whole UI — precisely the
                // direction HandleVersionGate documents it must never take, and the
                // gate is sticky once set (r5 finding). Null here is what every caller
                // of this parser wants from a body it cannot fully read.
                if (k >= n) return null;
                return json.Substring(j, k + 1 - j);
            }
            if (c == '{' || c == '[')
            {
                int d = 0; bool s = false;
                for (int k = j; k < n; k++)
                {
                    char ch = json[k];
                    if (s) { if (ch == '\\') k++; else if (ch == '"') s = false; continue; }
                    if (ch == '"') { s = true; continue; }
                    if (ch == '{' || ch == '[') d++;
                    else if (ch == '}' || ch == ']') { d--; if (d == 0) return json.Substring(j, k + 1 - j); }
                }
                return null;
            }
            int e = j;
            while (e < n && json[e] != ',' && json[e] != '}' && json[e] != ']') e++;
            return json.Substring(j, e - j).Trim();
        }

        /// <summary>A raw JSON string token → its value (quotes stripped,
        /// escapes decoded); a non-string raw token comes back as-is; null /
        /// "null" → null.</summary>
        internal static string PcStr(string raw)
        {
            if (raw == null || raw == "null") return null;
            if (raw.Length < 2 || raw[0] != '"') return raw;
            var sb = new StringBuilder(raw.Length);
            for (int i = 1; i < raw.Length - 1; i++)
            {
                char c = raw[i];
                if (c != '\\' || i + 1 >= raw.Length - 1) { sb.Append(c); continue; }
                char e = raw[++i];
                switch (e)
                {
                    case 'n': sb.Append('\n'); break;
                    case 'r': sb.Append('\r'); break;
                    case 't': sb.Append('\t'); break;
                    case 'b': sb.Append('\b'); break;
                    case 'f': sb.Append('\f'); break;
                    case 'u':
                        if (i + 4 < raw.Length)
                        {
                            int cp;
                            if (int.TryParse(raw.Substring(i + 1, 4), System.Globalization.NumberStyles.HexNumber, System.Globalization.CultureInfo.InvariantCulture, out cp))
                            { sb.Append((char)cp); i += 4; }
                        }
                        break;
                    default: sb.Append(e); break;
                }
            }
            return sb.ToString();
        }

        /// <summary>`true` when the top-level key is present and not JSON null.</summary>
        internal static bool PcHas(string json, string key) { string r = PcTopLevel(json, key); return r != null && r != "null"; }

        /// <summary>The band a print row carries, as ParsePcPrint reads it:
        /// the string, or "common" when the answer carried none; `absent` is
        /// true when the key is missing or JSON null (bug 459), so the
        /// "common" default is never mistaken for a band the server sent.
        /// </summary>
        internal static string ReadRarity(string obj, out bool absent)
        {
            string rarity = PcStr(PcTopLevel(obj, "rarity")) ?? "common";
            absent = !PcHas(obj, "rarity");
            return rarity;
        }
    }
}

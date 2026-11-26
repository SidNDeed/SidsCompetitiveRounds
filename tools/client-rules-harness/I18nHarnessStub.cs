using System;
using System.Collections.Generic;
using System.Globalization;

namespace CompetitiveRounds
{
    /// <summary>
    /// HARNESS-ONLY stand-in for plugin/I18n.cs, which reads Unity and cannot
    /// compile here. It carries exactly what plugin/SecureRouteText.cs and
    /// plugin/I18nCatalogues.cs call: Tr, TrF and RegisterCatalogue (and TrC, TrCF:
    /// the rule files' contextual templates).
    ///
    /// Tr is the identity while HarnessLocale is "en", and otherwise looks the
    /// English up in the catalogue I18nCatalogues.Install registered for that
    /// locale, falling back to the English as the real Tr does. TrF formats
    /// the way the real one does: InvariantCulture over Tr(template), and the
    /// template itself when formatting throws. Nothing under plugin/ compiles
    /// this file; the plugin build has the real I18n.
    /// </summary>
    internal static class I18n
    {
        internal static string HarnessLocale = "en";

        private static readonly Dictionary<string, Dictionary<string, string>> _catalogues =
            new Dictionary<string, Dictionary<string, string>>(StringComparer.Ordinal);

        internal static void RegisterCatalogue(string locale, Dictionary<string, string> entries)
        {
            if (string.IsNullOrEmpty(locale) || entries == null) return;
            _catalogues[locale] = entries;
        }

        internal static bool HasCatalogue(string locale)
        {
            return locale != null && _catalogues.ContainsKey(locale);
        }

        /// <summary>True when the catalogue registered for this locale holds a
        /// row for this English text, whatever the row reads (a row may read
        /// as the English, as "VPN" does).</summary>
        internal static bool HasRow(string locale, string english)
        {
            Dictionary<string, string> cat;
            return locale != null && english != null && _catalogues.TryGetValue(locale, out cat) && cat.ContainsKey(english);
        }

        internal static string Tr(string english)
        {
            if (english == null || HarnessLocale == "en") return english;
            Dictionary<string, string> cat;
            string v;
            if (_catalogues.TryGetValue(HarnessLocale, out cat) && cat.TryGetValue(english, out v)
                && !string.IsNullOrEmpty(v))
                return v;
            return english;
        }

        internal static string TrF(string template, params object[] args)
        {
            try { return string.Format(CultureInfo.InvariantCulture, Tr(template), args); }
            catch { return template; }
        }

        /// <summary>The real TrC's catalogue half: the composite key (the English, U+0004,
        /// the context) first, then Tr of the English (M9: the admin and ban pages read
        /// their joining templates by context).</summary>
        internal static string TrC(string context, string english)
        {
            if (english == null || HarnessLocale == "en") return english;
            Dictionary<string, string> cat;
            string v;
            if (!string.IsNullOrEmpty(context) && _catalogues.TryGetValue(HarnessLocale, out cat)
                && cat.TryGetValue(english + "\u0004" + context, out v) && !string.IsNullOrEmpty(v))
                return v;
            return Tr(english);
        }

        internal static string TrCF(string context, string template, params object[] args)
        {
            try { return string.Format(CultureInfo.InvariantCulture, TrC(context, template), args); }
            catch { return template; }
        }
    }
}

using System;
using System.Text;

namespace CompetitiveRounds
{
    /// <summary>Suite "dates": when a short date names its year (the real
    /// DateRules), on both sides of midnight and on both clocks.</summary>
    internal static class DateRulesCases
    {
        internal sealed class SelfTestResult
        {
            internal int Passed;
            internal int Failed;
            internal readonly StringBuilder Report = new StringBuilder();
        }

        private static DateTime At(int y, int mo, int d, int h, int mi, DateTimeKind k)
        {
            return new DateTime(y, mo, d, h, mi, 0, k);
        }

        internal static SelfTestResult SelfTest()
        {
            var r = new SelfTestResult();
            const DateTimeKind L = DateTimeKind.Local, U = DateTimeKind.Utc, N = DateTimeKind.Unspecified;

            // 22 December 2026: every day of the year reads as before.
            DateTime now = At(2026, 12, 22, 12, 0, L), utc = At(2026, 12, 22, 20, 0, U);
            Check(r, "this year, no year", !DateRules.NamesYear(At(2026, 8, 3, 12, 0, L), now, utc));
            Check(r, "last year, its year", DateRules.NamesYear(At(2025, 12, 22, 12, 0, L), now, utc));
            Check(r, "next year, its year", DateRules.NamesYear(At(2027, 1, 2, 12, 0, L), now, utc));

            // Local midnight of 1 January 2027.
            now = At(2027, 1, 1, 0, 0, L); utc = At(2027, 1, 1, 8, 0, U);
            Check(r, "one minute before midnight is the old year", DateRules.NamesYear(At(2026, 12, 31, 23, 59, L), now, utc));
            Check(r, "midnight is the new year", !DateRules.NamesYear(At(2027, 1, 1, 0, 0, L), now, utc));

            // One moment, two years: 16:30 local on 31 December, 00:30 UTC on 1 January.
            now = At(2026, 12, 31, 16, 30, L); utc = At(2027, 1, 1, 0, 30, U);
            Check(r, "a local day is held against the local year", !DateRules.NamesYear(At(2026, 12, 31, 8, 0, L), now, utc));
            Check(r, "a day without a zone counts as local", !DateRules.NamesYear(At(2026, 12, 31, 8, 0, N), now, utc));
            Check(r, "a UTC day of the new UTC year has none", !DateRules.NamesYear(At(2027, 1, 1, 0, 10, U), now, utc));
            Check(r, "a UTC day of the old UTC year has it", DateRules.NamesYear(At(2026, 12, 31, 23, 50, U), now, utc));

            // The Records cell.
            Check(r, "12/22 fits the record cell", DateRules.RecordRoom("12/22") == 0f);
            Check(r, "12/22/26 asks for 18 px more", DateRules.RecordRoom("12/22/26") == 18f);
            Check(r, "26-12-22 asks for 18 px more", DateRules.RecordRoom("26-12-22") == 18f);
            Check(r, "no date asks for nothing", DateRules.RecordRoom(null) == 0f);
            return r;
        }

        private static void Check(SelfTestResult r, string what, bool ok)
        {
            if (ok) r.Passed++; else r.Failed++;
            r.Report.Append(ok ? "PASS | " : "FAIL | ").Append(what).Append('\n');
        }
    }
}

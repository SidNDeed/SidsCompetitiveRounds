using System;

namespace CompetitiveRounds
{
    /// <summary>When a short date names its year, without Unity, so that
    /// tools/client-rules-harness runs it. In January "12/22" reads like a day
    /// that has not come yet, so a day of another year carries its year.</summary>
    internal static class DateRules
    {
        /// <summary>A date held in UTC is compared with the year in UTC, every
        /// other one with the local year.</summary>
        internal static bool NamesYear(DateTime d, DateTime localNow, DateTime utcNow)
        {
            return d.Year != (d.Kind == DateTimeKind.Utc ? utcNow : localNow).Year;
        }

        /// <summary>The pixels a record's date needs beyond its 56 px cell. Five
        /// characters fit; the eight of a date with its year ask for about 74 at
        /// 14 pt (8.5 px a character at 13 pt).</summary>
        internal static float RecordRoom(string date)
        {
            return date != null && date.Length > 5 ? 18f : 0f;
        }
    }
}

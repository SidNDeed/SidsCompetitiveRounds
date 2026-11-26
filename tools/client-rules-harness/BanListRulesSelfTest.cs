using System;
using System.Collections.Generic;
using System.Linq;
using System.Text;

namespace CompetitiveRounds
{
    /// <summary>The Bans page's cases (ask 2026-11-24), suite `ban`: the list,
    /// the row's texts and heights, the copy, the details editor, the links
    /// window and the picker. Ids are made up; names and texts are made up.</summary>
    internal static partial class BanRules
    {
        private static void BansPage(SelfTestResult r)
        {
            BanListParse(r);
            BanRowTexts(r);
            BanRowHeights(r);
            BanCopy(r);
            BanDetails(r);
            BanEditors(r);
            BanFieldCaps(r);
            BanNameField(r);
            BanLinksWindow(r);
            BanSentenceForms(r);
            BanListCredit(r);
            BanPicker(r);
            BanTimeLeft(r);
            BanDeletionRefused(r);
            BanContract(r);
            BanCatalogues(r);
        }

        // Stand-ins of NativeUI.AdminDisplay (without its cut) and of the date
        // writer: the day of the stamp, "" for what is no date.
        private static string BFlat(string s)
        {
            var sb = new StringBuilder();
            foreach (char c in s ?? "") sb.Append(c == '<' ? '[' : c == '>' ? ']' : c < ' ' ? ' ' : c);
            return sb.ToString().Trim();
        }

        private static string BDate(string s)
        {
            DateTime d;
            return DateTime.TryParse(s, System.Globalization.CultureInfo.InvariantCulture,
                System.Globalization.DateTimeStyles.AssumeUniversal | System.Globalization.DateTimeStyles.AdjustToUniversal, out d)
                ? d.ToString("yyyy-MM-dd", System.Globalization.CultureInfo.InvariantCulture) : "";
        }

        private const string Eight = "\"id\":\"b1\",\"steam_id\":\"" + OtherId + "\",\"display_name\":\"Made Up\",\"reason\":\"made-up reason\",\"banned_by_steam_id\":\"" + OwnId
                                     + "\",\"banned_at\":\"2026-11-20T01:02:03Z\",\"expires_at\":\"2026-11-30T01:02:03Z\",\"seconds_left\":86400";

        private static BanEntry One(string members)
        {
            var l = ParseBanList("{\"bans\":[{" + members + "}]}");
            return l.Bans.Count == 1 ? l.Bans[0] : null;
        }

        private static string N(string s) { return s ?? "null"; }

        private static string NewKeys(BanEntry e)
        {
            return N(e.Account) + "|" + (e.NameKept.HasValue ? e.NameKept.Value.ToString() : "null") + "|" + N(e.BannedByName) + "|" + N(e.Details) + "|"
                   + N(e.DetailsAt) + "|" + N(e.DetailsBy) + "|" + N(e.Region) + "|" + N(e.RegionAt) + "|" + Show(e.Regions) + "|" + Show(e.Links);
        }

        private static string RowDump(BanEntry e, string left)
        {
            var t = RowText(e, left, BFlat, BDate);
            return "name=" + t.Name + ";word=" + t.Word + ";left=" + t.Left + ";id=" + t.Id + ";meta=" + t.Meta + ";reason=" + t.Reason
                   + ";details=" + t.Details + ";place=" + t.Place;
        }

        private static void BanListParse(SelfTestResult r)
        {
            var e = One(Eight);
            Eq(r, "list: today's eight keys are read", e == null ? "null" : e.Id + "|" + e.SteamId + "|" + e.Name + "|" + e.Reason + "|" + e.BannedBy + "|" + e.BannedAt + "|" + e.ExpiresAt + "|" + Show(e.SecondsLeft) + "|" + e.SecondsLeftKnown,
               "b1|" + OtherId + "|Made Up|made-up reason|" + OwnId + "|2026-11-20T01:02:03Z|2026-11-30T01:02:03Z|86400|True");
            Eq(r, "list: today's server leaves every new key unknown", NewKeys(e), "null|null|null|null|null|null|null|null|null|null");
            e = One(Eight + ",\"account\":null,\"name_kept\":null,\"banned_by_name\":null,\"details\":null,\"details_at\":null,\"details_by_name\":null,\"region\":null,\"region_at\":null,\"regions\":null,\"links\":null");
            Eq(r, "list: every new key null is unknown", NewKeys(e), "null|null|null|null|null|null|null|null|null|null");
            e = One(Eight + ",\"account\":\"live\",\"name_kept\":false,\"banned_by_name\":\"Admin A\",\"details\":\"line one\\nline two\",\"details_at\":\"2026-11-21T00:00:00Z\",\"details_by_name\":\"Admin B\",\"region\":\"Made Up Land\",\"region_at\":\"2026-11-22T00:00:00Z\",\"regions\":2,\"links\":3");
            Eq(r, "list: every new key present is read", NewKeys(e), "live|False|Admin A|line one\nline two|2026-11-21T00:00:00Z|Admin B|Made Up Land|2026-11-22T00:00:00Z|2|3");
            e = One(Eight.Replace(",\"seconds_left\":86400", ",\"seconds_left\":null"));
            Eq(r, "list: seconds_left null is known, with no value", e.SecondsLeftKnown + "|" + Show(e.SecondsLeft), "True|null");
            e = One(Eight.Replace(",\"seconds_left\":86400", ""));
            Eq(r, "list: seconds_left absent (an older server) is not known", e.SecondsLeftKnown + "|" + Show(e.SecondsLeft), "False|null");
            var l = ParseBanList("{\"bans\":[{" + Eight + ",\"details\":\"say \\\"id\\\":\\\"b9\\\", \\\"seconds_left\\\":5\"},{" + Eight.Replace("b1", "b2") + "}]}");
            Eq(r, "list: a text that looks like a key starts no row and no value", l.Bans.Count + "|" + l.Bans[0].Details + "|" + Show(l.Bans[0].SecondsLeft) + "|" + l.Bans[1].Id,
               "2|say \"id\":\"b9\", \"seconds_left\":5|86400|b2");
            l = ParseBanList("{\"bans\":[]}");
            Eq(r, "list: no bans is a list", l.Parsed + "|" + l.Bans.Count, "True|0");
            Eq(r, "list: no bans key is no list", ParseBanList("{\"detail\":\"x\"}").Parsed.ToString(), "False");
            Eq(r, "list: not JSON never throws and is no list", ParseBanList("<html>502</html>").Parsed + "|" + ParseBanList(null).Parsed, "False|False");
            l = ParseBanList("{\"bans\":[7,{\"id\":\"b3\"},{" + Eight + "}]}");
            Eq(r, "list: an element that is no object or names no account is skipped", l.Bans.Count + "|" + l.Bans[0].Id, "1|b1");
            e = One(Eight.Replace("\"Made Up\"", "null"));
            Eq(r, "list: a null name is no name", N(e.Name) + "|" + N(NameOf(e)), "null|null");
        }

        private static void BanRowTexts(SelfTestResult r)
        {
            var e = One(Eight);
            Eq(r, "V1 row: today's server gives a whole true row", RowDump(e, RowTimeLeft(true, 86400)),
               "name=Made Up;word=;left=1d 0h 0m left;id=Steam ID: " + OtherId + ";meta=Banned 2026-11-20 by admin " + OwnId
               + ";reason=made-up reason;details=;place=Region: not recorded yet     Linked accounts: not recorded yet");
            var parts = RowText(e, "", BFlat, BDate);
            Eq(r, "V1 row: the place and details parts of today's server hold no digit", (parts.Place + parts.Details).Any(char.IsDigit).ToString(), "False");
            var full = One(Eight + ",\"account\":\"live\",\"name_kept\":false,\"banned_by_name\":\"Admin A\",\"details\":\"line one\\nline two\",\"details_at\":\"2026-11-21T00:00:00Z\",\"details_by_name\":\"Admin B\",\"region\":\"Made Up Land\",\"region_at\":\"2026-11-22T00:00:00Z\",\"regions\":2,\"links\":3");
            Eq(r, "row: every key present", RowDump(full, "left"),
               "name=Made Up;word=;left=left;id=Steam ID: " + OtherId + ";meta=Banned 2026-11-20 by Admin A;reason=made-up reason;"
               + "details=Details (Admin B, 2026-11-21): line one line two;place=Region: Made Up Land, last seen 2026-11-22 (2 different regions)     Linked accounts: 3");
            Eq(r, "row: no details, no region and no links on a server that records",
               RowDump(One(Eight + ",\"account\":\"live\",\"name_kept\":false,\"banned_by_name\":\"\",\"details\":\"\",\"details_at\":null,\"details_by_name\":\"\",\"region\":\"\",\"region_at\":null,\"regions\":0,\"links\":0"), ""),
               "name=Made Up;word=;left=;id=Steam ID: " + OtherId + ";meta=Banned 2026-11-20 by admin " + OwnId
               + ";reason=made-up reason;details=;place=Region: none so far     Linked accounts: none so far");
            Eq(r, "V1 row: regions null beside an empty region is not recorded", RegionText(One(Eight + ",\"region\":\"\",\"regions\":null"), BFlat, BDate), "not recorded yet");
            Eq(r, "V1 row: a links key that is no number is not recorded", LinksText(One(Eight + ",\"links\":\"3\"")), "not recorded yet");
            string anon = Eight.Replace("\"Made Up\"", "null"), empty = Eight.Replace("\"Made Up\"", "\"  \""), asId = Eight.Replace("\"Made Up\"", "\"" + OtherId + "\"");
            foreach (var kv in new[] { new[] { "null", anon }, new[] { "blank", empty }, new[] { "the id", asId } })
            {
                var t = RowText(One(kv[1]), "left", BFlat, BDate);
                Eq(r, "V2 row: a name that is " + kv[0] + " shows the word and the id", t.Head() + "|" + t.Id, "name not known  left|Steam ID: " + OtherId);
                t = RowText(One(kv[1] + ",\"account\":\"deleted\",\"name_kept\":false"), "", BFlat, BDate);
                Eq(r, "V2 row: a deleted account whose name is " + kv[0] + " shows that word and the id", t.Head() + "|" + t.Id, "account deleted|Steam ID: " + OtherId);
            }
            Eq(r, "row: a name kept with the ban of a deleted account", RowText(One(Eight + ",\"account\":\"deleted\",\"name_kept\":true"), "", BFlat, BDate).Head(), "Made Up  account deleted");
            Eq(r, "row: a name kept with the ban, no account", RowText(One(Eight + ",\"account\":\"none\",\"name_kept\":true"), "", BFlat, BDate).Head(), "Made Up  name kept with the ban");
            Eq(r, "row: no name, no account", RowText(One(anon + ",\"account\":\"none\",\"name_kept\":false"), "", BFlat, BDate).Head(), "name not known");
            Eq(r, "row (control): a live account's name has no word", RowText(One(Eight + ",\"account\":\"live\",\"name_kept\":false"), "", BFlat, BDate).Head(), "Made Up");
            Eq(r, "row: no date and no admin leave that part out", RowText(One("\"id\":\"b1\",\"steam_id\":\"" + OtherId + "\""), "", BFlat, BDate).Meta, "");
            Eq(r, "row: an unreadable date is left out", RowText(One(Eight.Replace("2026-11-20T01:02:03Z", "soon")), "", BFlat, BDate).Meta, "Banned by admin " + OwnId);
            Eq(r, "row: no reason says so", RowText(One(Eight.Replace("made-up reason", "")), "", BFlat, BDate).Reason, "No reason was given.");
            Eq(r, "row: other people's text is flattened, never markup", RowText(One(Eight.Replace("made-up reason", "<b>x</b>\\ny")), "", BFlat, BDate).Reason, "[b]x[/b] y");
            Eq(r, "who: a name", Who(One(Eight), BFlat), "Made Up");
            Eq(r, "who: no name is the word and the id", Who(One(anon), BFlat), "name not known, " + OtherId);
            Eq(r, "left: a known time", RowTimeLeft(true, 3600), "1h 0m left");
            Eq(r, "left: a known key with no value", RowTimeLeft(true, null), "end not reported");
            Eq(r, "left: a server without the key shows no time", RowTimeLeft(false, null), "");
        }

        // ── V2: nothing is cut, at both screens ─────────────────────────────
        // The overlay canvas is width-matched to 1920, so a row's column is
        // the same at both screens of V2 and only the canvas's height differs.
        // Every expected number is worked out here by hand from
        // AdminMenuRules' advances (13 pt: '.' and ' ' 4.5, Cyrillic 9.5, any
        // other glyph 8.5; another size scales by pt / 13) and BanRules'
        // constants: a line is ceil(1.4 pt) high, 19 at 13 pt and 21 at 15 pt.
        private static void BanRowHeights(SelfTestResult r)
        {
            var inv = System.Globalization.CultureInfo.InvariantCulture;
            foreach (var size in new[] { new[] { 1280, 720 }, new[] { 2560, 1080 } })
                Eq(r, "V2 height: the canvas at " + size[0] + "x" + size[1], CanvasUnitsHigh(size[0], size[1]).ToString(inv), size[0] == 1280 ? "1080" : "810");
            // The four buttons at 12 pt, each its text plus 20 rounded up to 5,
            // never under 70: Details 7 x 7.846 + 20 = 74.9 -> 75; Time left
            // 8 x 7.846 + 4.15 + 20 = 86.9 -> 90; Links and Unban 59.2 -> 70.
            // The column: 1812 - 60 - (75+6) - (90+6) - (70+6) - (70+6) = 1423.
            double col = RowColumn();
            Eq(r, "V2 height: the column in English", col.ToString(inv), "1423");
            // The row's texts are at InkPt, 14 pt (L1): 'x' is 8.5 x 14 / 13 =
            // 9.154; 155 of them are 1418.8 <= 1423 and 156 are 1428, so a line
            // holds 155. The reason of 256: 155 + 101, 2 lines. The details
            // line is "Details: " and 2000 in one word: "Details:" alone on the
            // first line, then 2000 / 155 = 12.9, 13 lines: 14.
            var e = One(Eight.Replace("made-up reason", new string('x', ReasonMax)) + ",\"details\":\"" + new string('x', DetailsMax) + "\"");
            var t = RowText(e, "left", BFlat, BDate);
            Eq(r, "V2 height: the reason of 256 and the details of 2000 are whole", t.Reason.Length + "|" + t.Details.Length, "256|2009");
            Eq(r, "V2 height: the lines of the reason and of the details", WrappedLines(t.Reason, RowTextPt, col) + "|" + WrappedLines(t.Details, RowTextPt, col), "2|14");
            // X5: the date and the admin are a wrapped line of their own. With an
            // admin's name of 200 x: "Banned 2026-11-20 by" is 54.9 + 4.8 + 91.5 +
            // 4.8 + 18.3 = 174.4 on the first line; the name moves to the second
            // and is broken after 155: 3 lines.
            var m = RowText(One(Eight + ",\"banned_by_name\":\"" + new string('x', 200) + "\""), "left", BFlat, BDate);
            Eq(r, "row (X5): a long admin's name wraps the date line",
               WrappedLines(m.Meta, RowTextPt, col).ToString(), "3");
            Eq(r, "height: a text as wide as the line is one line", WrappedLines(new string('a', 10), 13, 85.0).ToString(), "1");
            Eq(r, "height: one more glyph is a second line", WrappedLines(new string('a', 11), 13, 85.0).ToString(), "2");
            Eq(r, "height: words wrap at the space", WrappedLines("aaaa aaaa aaaa", 13, 80.0).ToString(), "2");
            Eq(r, "height: a line break is a new line", WrappedLines("a\nb\nc", 13, 400.0).ToString(), "3");
            Eq(r, "height: wide scripts are measured at the full em", WrappedLines(new string('漢', 11), 13, 130.0).ToString(), "2");
            Eq(r, "height: no text is no line", WrappedLines("", 13, 100.0) + "|" + TextHeight(null, 13, 100.0).ToString(System.Globalization.CultureInfo.InvariantCulture), "0|0");
            Eq(r, "height: the column is what the buttons leave", RowColumnWidth(new[] { 70, 100 }).ToString(System.Globalization.CultureInfo.InvariantCulture),
               (AdminMenuRules.ContentWidth - RowSide - 70 - 100 - 12).ToString());
            Eq(r, "height: a short picker row keeps the fold's height", PickerRowHeight("Made Up").ToString(System.Globalization.CultureInfo.InvariantCulture), "26");
            string words = string.Join(" ", Enumerable.Repeat("seventeen-letters", 30).ToArray()).Substring(0, 400);
            Eq(r, "height: a long picker row grows", (PickerRowHeight(words) > 26 * 3).ToString(), "True");
            // L2 (the look's answer to Q1: cut): the picker's row of the longest
            // name (64 W at 14.25: 37 to the line), a reason of 256 and the id
            // wraps to 8 lines at 15 pt in 540; the id ends the eighth, and the
            // row's height holds the eight.
            var lg = One(Eight.Replace("Made Up", new string('W', NameMax)).Replace("made-up reason", new string('r', ReasonMax)));
            string lgRow = PickerLabel(lg, "364d 0h 0m left", BFlat, BDate);
            int lgLines = WrappedLines(lgRow, PickerPt, PickerRowWidth - 20);
            Eq(r, "picker (L2): the row of the longest name keeps its id last, on a line its height holds",
               lgRow.EndsWith("   " + lg.SteamId) + "|" + (PickerRowHeight(lgRow) >= lgLines * LineHeight(PickerPt)) + "|" + lgLines, "True|True|8");
        }

        // ── V3: the copy ────────────────────────────────────────────────────
        private static void BanCopy(SelfTestResult r)
        {
            var got = new List<string>();
            var mark = new CopyMark();
            bool pressed = mark.Press(OtherId, 10.0, got.Add);
            Eq(r, "V3 copy: one press writes exactly the id, one time", pressed + "|" + string.Join(",", got.ToArray()), "True|" + OtherId);
            Eq(r, "V3 copy: the copied text is the id and nothing around it", CopyText(OtherId), OtherId);
            mark.Press(OtherId, 11.0, got.Add);
            Eq(r, "V3 copy: a second click is a second write of the same id", got.Count + "|" + got[1], "2|" + OtherId);
            Eq(r, "V3 copy: asking for the label writes nothing", mark.Label(OtherId, 11.2) + "|" + mark.Label(OwnId, 11.2) + "|" + got.Count, "Copied|Copy|2");
            Eq(r, "copy: the answer lasts a moment", mark.Label(OtherId, 11.0 + CopyMark.ShownSeconds) + "|" + mark.Label(OtherId, 10.9), "Copy|Copy");
            Eq(r, "copy: no id writes nothing", mark.Press("", 12.0, got.Add) + "|" + mark.Press(null, 12.0, got.Add) + "|" + got.Count, "False|False|2");
            Eq(r, "copy (control): a fresh screen's button reads Copy", new CopyMark().Label(OtherId, 0.0), "Copy");
        }

        // ── V4: the details editor ──────────────────────────────────────────
        private static DetailsEdit Editor(string extra) { return new DetailsEdit(One(Eight + extra)); }

        private static string Sent(DetailsSave s) { return s == null ? "nothing" : "details=" + N(s.Details) + ";name=" + N(s.Name); }

        private static void BanDetails(SelfTestResult r)
        {
            var e = Editor(",\"account\":\"live\",\"details\":\"old\"");
            Eq(r, "details: the editor opens with the text that is there", e.Details + "|" + e.NameShown, "old|False");
            Eq(r, "details: nothing changed sends nothing", Sent(e.BeginSave()) + "|" + N(e.Closed()), "nothing|");
            e.Details = "new";
            var s = e.BeginSave();
            Eq(r, "details: a change is sent, the name left out", Sent(s) + "|" + e.InFlight, "details=new;name=null|True");
            Eq(r, "V4 details: a second click while one is in flight sends nothing", Sent(e.BeginSave()), "nothing");
            Eq(r, "V4 details: a refused save keeps the text and shows the server's word",
               e.Answer(false, "HTTP 403: {\"detail\":\"Admins only\"}", s) + "|" + e.Details + "|" + e.Status + "|" + e.Good + "|" + e.InFlight,
               "False|new|The server refused: 403 Admins only|False|False");
            s = e.BeginSave();
            Eq(r, "V4 details: after a refusal the next press sends the kept text", Sent(s), "details=new;name=null");
            Eq(r, "V4 details: no answer keeps the text", e.Answer(false, "", s) + "|" + e.Details + "|" + e.Status, "False|new|The server did not answer. Your text is still here.");
            s = e.BeginSave();
            Eq(r, "V4 details: 404 no_active_ban is the server's word", e.Answer(false, "HTTP 404: {\"detail\":\"no_active_ban\"}", s) + "|" + e.Status, "False|The server refused: 404 no_active_ban");
            s = e.BeginSave();
            Eq(r, "details: a server without the route", e.Answer(false, "HTTP 404: {\"detail\":\"Not Found\"}", s) + "|" + e.Status + "|" + e.Details, "False|This server does not record this yet.|new");
            s = e.BeginSave();
            Eq(r, "details: an answer that is not the save's keeps the text", e.Answer(true, "{\"status\":\"ok\"}", s) + "|" + e.Details + "|" + e.Good, "False|new|False");
            s = e.BeginSave();
            Eq(r, "details: saved", e.Answer(true, "{\"status\":\"details_saved\",\"steam_id\":\"" + OtherId + "\",\"details\":\"new (cleaned)\",\"details_at\":\"t\"}", s) + "|" + e.Details + "|" + e.Status + "|" + e.Good,
               "True|new (cleaned)|Saved.|True");
            Eq(r, "details: what is saved is the new starting text", Sent(e.BeginSave()), "nothing");
            e.Details = "";
            Eq(r, "details: an emptied text is sent as the empty text", Sent(e.BeginSave()), "details=;name=null");
            e = Editor("");
            e.Details = new string('x', DetailsMax);
            Eq(r, "details: 2000 characters are sent", (e.Closed() == null) + "|" + e.BeginSave().Details.Length, "True|2000");
            e = Editor("");
            e.Details = new string('x', DetailsMax + 1);
            Eq(r, "details: 2001 are said and not sent", N(e.Closed()) + "|" + Sent(e.BeginSave()), "Too long: 2001 of 2000 characters.|nothing");
            e.Details = string.Concat(Enumerable.Repeat("😀", DetailsMax).ToArray());
            Eq(r, "details: 2000 characters of two units each fit", (e.Closed() == null) + "|" + CodePoints(e.Details), "True|2000");
            e = Editor(",\"details\":\"a\\r\\nb\"");
            Eq(r, "details: a line break's kind is no change", Sent(e.BeginSave()) + "|" + e.Details, "nothing|a\nb");
            Eq(r, "details: the request", DetailsBody(OwnId, OtherId, new DetailsSave { Details = "a \"q\"\nb" }, "sig"),
               "{\"admin_steam_id\":\"" + OwnId + "\",\"target_steam_id\":\"" + OtherId + "\",\"details\":\"a \\\"q\\\"\\nb\",\"hmac_signature\":\"sig\"}");
            Eq(r, "details: the request with both texts, name after details", DetailsBody(OwnId, OtherId, new DetailsSave { Details = "", Name = "Made Up" }, "sig"),
               "{\"admin_steam_id\":\"" + OwnId + "\",\"target_steam_id\":\"" + OtherId + "\",\"details\":\"\",\"name\":\"Made Up\",\"hmac_signature\":\"sig\"}");
            Eq(r, "details: the request with the name alone", DetailsBody(OwnId, OtherId, new DetailsSave { Name = "" }, "sig"),
               "{\"admin_steam_id\":\"" + OwnId + "\",\"target_steam_id\":\"" + OtherId + "\",\"name\":\"\",\"hmac_signature\":\"sig\"}");
            var a = ParseDetailsAnswer("{\"status\":\"details_saved\",\"steam_id\":\"s\",\"details\":\"d\",\"details_at\":\"t\",\"display_name\":\"n\"}");
            Eq(r, "details answer: keys present", a.Saved + "|" + a.SteamId + "|" + a.Details + "|" + a.DetailsAt + "|" + a.Name, "True|s|d|t|n");
            a = ParseDetailsAnswer("{\"status\":\"details_saved\",\"steam_id\":null,\"details\":null,\"details_at\":null,\"display_name\":null}");
            Eq(r, "details answer: keys null", a.Saved + "|" + N(a.SteamId) + "|" + N(a.Details) + "|" + N(a.DetailsAt) + "|" + N(a.Name), "True|null|null|null|null");
            a = ParseDetailsAnswer("{\"status\":\"details_saved\"}");
            Eq(r, "details answer: keys absent", a.Saved + "|" + N(a.Details) + "|" + N(a.Name), "True|null|null");
            Eq(r, "details answer: not JSON", ParseDetailsAnswer("nope").Saved.ToString(), "False");
            // X4: a detail string is the server's word, whole; a body without one
            // is its status and at most its first 200 characters, "..." after.
            string longDetail = new string('d', 300);
            Eq(r, "word (X4): a detail of 300 characters is shown whole", ServerWord("HTTP 422: {\"detail\":\"" + longDetail + "\"}"), "422 " + longDetail);
            string list = "{\"detail\":[" + string.Join(",", Enumerable.Repeat("{\"loc\":[\"body\",\"details\"],\"msg\":\"too long\"}", 8).ToArray()) + "]}";
            Eq(r, "word (X4): a 422 list body of 364 characters shows its first 200 and ...", ServerWord("HTTP 422: " + list), "422 " + list.Substring(0, 200) + "...");
            Eq(r, "word (X4): a short list body is shown whole", ServerWord("HTTP 422: {\"detail\":[{\"msg\":\"too long\"}]}"), "422 {\"detail\":[{\"msg\":\"too long\"}]}");
            string page = "<html><head><title>502 Bad Gateway</title></head><body>" + new string('p', 400) + "</body></html>";
            Eq(r, "word (X4): a page body shows its first 200 characters and ...", ServerWord("HTTP 502: " + page), "502 " + page.Substring(0, 200) + "...");
            Eq(r, "word: a short body that is no JSON is shown whole", ServerWord("HTTP 502: <html>bad</html>"), "502 <html>bad</html>");
            Eq(r, "word (X4): the cut never splits a character", FirstCharacters(new string('a', 199) + "😀😀", ServerBodyShown), new string('a', 199) + "😀...");
        }

        // ── X2: the editors, kept by the banned id ──────────────────────────
        private static void BanEditors(SelfTestResult r)
        {
            const string ThirdId = "76561190000000003";
            var a = One(Eight + ",\"account\":\"live\",\"details\":\"old\"");
            var b = One(Eight.Replace(OtherId, ThirdId) + ",\"account\":\"live\"");
            var eds = new DetailsEditors();
            // (a) a close by Escape, by the page or by another window (Park)
            var fresh = eds.Open(a, 0);
            eds.Park(fresh);
            Eq(r, "editors (X2 a, control): an unchanged editor is not kept", eds.Kept + "|" + ReferenceEquals(eds.Open(a, 1), fresh), "0|False");
            var ed = eds.Open(a, 2);
            ed.Details = "typed";
            eds.Park(ed);
            eds.Park(eds.Open(b, 3));
            var again = eds.Open(a, 4);
            Eq(r, "editors (X2 a): a changed editor closed by Escape, then another ban's window, comes back with its text and says so",
               ReferenceEquals(again, ed) + "|" + again.Details + "|" + again.Status, "True|typed|Your unsaved text was kept.");
            // (b) the second button is the one close that drops typed text
            Eq(r, "editors (X2 b): the second button reads Close with nothing typed, Discard changes with text typed",
               new DetailsEdit(a).CancelWord() + "|" + again.CancelWord(), "Close|Discard changes");
            Eq(r, "editors (X2 b): the second button drops what was typed", eds.Discard(again) + "|" + eds.Open(a, 5).Details, "True|old");
            var f = eds.Open(a, 6);
            f.Details = "sent";
            var fs = f.BeginSave(12);
            Eq(r, "editors (X2 b): with a save in flight the second button reads Close, closes and keeps",
               f.CancelWord() + "|" + eds.Discard(f) + "|" + ReferenceEquals(eds.Open(a, 13), f), "Close|False|True");
            // (c) in flight, Save stays closed until the answer or LostSaveSeconds
            // after this editor's own send (12): at 71.5 it still waits.
            Eq(r, "editors (X2 c): in flight, Save sends nothing, 59.5 s after the send too", Sent(f.BeginSave(13)) + "|" + f.GiveUp(12 + LostSaveSeconds - 0.5) + "|" + f.InFlight, "nothing|False|True");
            eds.Park(f);
            var g = eds.Open(b, 30);
            g.Details = "other";
            g.BeginSave(30);
            eds.Park(g);
            var f2 = eds.Open(a, 12 + LostSaveSeconds);
            Eq(r, "editors (X2 c): no answer 60 s after its own send: it says so, the text stays and Save opens again",
               ReferenceEquals(f2, f) + "|" + f2.Status + "|" + f2.Details + "|" + Sent(f2.BeginSave(80)), "True|No answer came. Your text is still here.|sent|details=sent;name=null");
            Eq(r, "editors (X2 c): the answer of the save it gave up on moves nothing",
               f2.Answer(true, "{\"status\":\"details_saved\"}", fs) + "|" + f2.InFlight + "|" + f2.Takes(fs), "False|True|False");
            var g2 = eds.Open(b, 12 + LostSaveSeconds);
            Eq(r, "editors (X2 c): each editor counts from its own send (the other's, at 30, still waits at 72)",
               ReferenceEquals(g2, g) + "|" + g2.InFlight + "|" + g2.Status, "True|True|Saving...");
            // V4's second half: one ban has one editor, so a second save cannot
            // be sent beside the first.
            var eds2 = new DetailsEditors();
            var v = eds2.Open(a, 0);
            v.Details = "v4";
            v.BeginSave(0);
            eds2.Park(v);
            eds2.Park(eds2.Open(b, 1));
            var v2 = eds2.Open(a, 2);
            v2.Details = "v4 typed again";
            Eq(r, "V4 details: save, close, open another ban, open the first again: Save sends nothing", ReferenceEquals(v2, v) + "|" + Sent(v2.BeginSave(2)), "True|nothing");
            // (d) a saved answer is written into the row's entry
            var entry = One(Eight + ",\"account\":\"deleted\",\"details\":\"old\",\"details_at\":\"2026-11-21T00:00:00Z\",\"details_by_name\":\"Admin B\"");
            var w = new DetailsEdit(entry);
            w.Details = "saved text";
            w.Name = "Kept Name";
            var ws = w.BeginSave(0);
            string ans = "{\"status\":\"details_saved\",\"steam_id\":\"" + OtherId + "\",\"details\":\"saved text\",\"details_at\":\"2026-11-24T10:00:00Z\",\"display_name\":\"Kept Name\"}";
            w.Answer(true, ans, ws);
            Eq(r, "editors (X2 d): a saved answer is written into the row's entry: details, their time, the name",
               ApplySaved(entry, ws, ParseDetailsAnswer(ans)) + "|" + entry.Details + "|" + entry.DetailsAt + "|" + N(entry.DetailsBy) + "|" + entry.Name + "|" + entry.NameKept,
               "True|saved text|2026-11-24T10:00:00Z|null|Kept Name|True");
            Eq(r, "editors (X2 d): the next opening and the row show what was saved, reload or not",
               new DetailsEditors().Open(entry, 1).Details + "|" + RowText(entry, "", BFlat, BDate).Details, "saved text|Details (2026-11-24): saved text");
            Eq(r, "editors (X2 d, control): an answer that is no save, or another ban's, writes nothing",
               ApplySaved(entry, ws, ParseDetailsAnswer("{\"status\":\"ok\"}")) + "|" + ApplySaved(One(Eight.Replace(OtherId, ThirdId)), ws, ParseDetailsAnswer(ans)), "False|False");
            // (e) the viewer is no admin any more
            var k = new DetailsEditors();
            var ke = k.Open(a, 0);
            ke.Details = "typed";
            k.Park(ke);
            k.Clear();
            Eq(r, "editors (X2 e): when the viewer is no admin any more no kept editor comes back", k.Kept + "|" + ReferenceEquals(k.Open(a, 1), ke), "0|False");
        }

        // ── X3: the fields' caps ────────────────────────────────────────────
        // A character takes at most two UTF-16 units, so FieldCap(limit) =
        // 2 x limit + 2 units always count limit + 1 characters or more: what
        // IMGUI cuts at the cap reads over the limit. The worst shapes: all
        // pairs, a pair cut in two, line breaks of two units.
        private static void BanFieldCaps(SelfTestResult r)
        {
            Eq(r, "cap (X3): the two fields' caps", FieldCap(DetailsMax) + "|" + FieldCap(NameMax), "4002|130");
            var d = Editor("");
            d.Details = string.Concat(Enumerable.Repeat("😀", DetailsMax + 1).ToArray()).Substring(0, FieldCap(DetailsMax));
            Eq(r, "cap (X3): details cut at the cap, all pairs, read over the limit", N(d.Closed()) + "|" + d.Details.Length, "Too long: 2001 of 2000 characters.|4002");
            d.Details = ("a" + string.Concat(Enumerable.Repeat("😀", DetailsMax + 1).ToArray())).Substring(0, FieldCap(DetailsMax));
            Eq(r, "cap (X3): details cut inside a pair read over the limit", N(d.Closed()), "Too long: 2002 of 2000 characters.");
            d.Details = string.Concat(Enumerable.Repeat("\r\n", DetailsMax + 1).ToArray()).Substring(0, FieldCap(DetailsMax));
            Eq(r, "cap (X3): details of line breaks cut at the cap read over the limit", N(d.Closed()), "Too long: 2001 of 2000 characters.");
            var nm = new DetailsEdit(One(Eight.Replace("\"Made Up\"", "null") + ",\"account\":\"deleted\""));
            nm.Name = string.Concat(Enumerable.Repeat("😀", NameMax + 1).ToArray()).Substring(0, FieldCap(NameMax));
            Eq(r, "cap (X3): a name cut at the cap, all pairs, reads over the limit", N(nm.Closed()), "The name is too long: 65 of 64 characters.");
            nm.Name = ("  " + string.Concat(Enumerable.Repeat("😀", NameMax + 1).ToArray())).Substring(0, FieldCap(NameMax));
            Eq(r, "cap (X3): a name cut at the cap after two spaces reads over the limit (not trimmed there)", N(nm.Closed()), "The name is too long: 66 of 64 characters.");
            nm.Name = "  " + new string('n', NameMax) + "  ";
            Eq(r, "cap (X3, control): under the cap a name of 64 between spaces is trimmed and may be sent", (nm.Closed() == null).ToString(), "True");
        }

        // ── the name field (ADD1, point 3) ──────────────────────────────────
        private static void BanNameField(SelfTestResult r)
        {
            string anon = Eight.Replace("\"Made Up\"", "null");
            Eq(r, "name: not shown for a live account", ShowsNameField(One(anon + ",\"account\":\"live\"")).ToString(), "False");
            Eq(r, "name: shown for a deleted account, with or without a kept name", ShowsNameField(One(anon + ",\"account\":\"deleted\"")) + "|" + ShowsNameField(One(Eight + ",\"account\":\"deleted\"")), "True|True");
            Eq(r, "name: shown when no account stands under the id", ShowsNameField(One(anon + ",\"account\":\"none\"")).ToString(), "True");
            Eq(r, "name: an older server, no name: shown", ShowsNameField(One(anon)) + "|" + ShowsNameField(One(Eight.Replace("\"Made Up\"", "\"\""))), "True|True");
            Eq(r, "name: an older server with a name: not shown", ShowsNameField(One(Eight)).ToString(), "False");
            var e = new DetailsEdit(One(Eight + ",\"account\":\"deleted\",\"name_kept\":true"));
            Eq(r, "name: the field opens with the kept name", e.Name, "Made Up");
            e.Details = "d";
            Eq(r, "name: unchanged is not sent", Sent(e.BeginSave()), "details=d;name=null");
            e = new DetailsEdit(One(anon + ",\"account\":\"deleted\""));
            e.Name = "  Typed  ";
            var s = e.BeginSave();
            Eq(r, "name: a changed name is sent trimmed, the details left out", Sent(s), "details=null;name=Typed");
            Eq(r, "name: refused by the server keeps the text", e.Answer(false, "HTTP 422: {\"detail\":\"name too long\"}", s) + "|" + e.Name.Trim() + "|" + e.Status, "False|Typed|The server refused: 422 name too long");
            s = e.BeginSave();
            Eq(r, "name: saved, as the server now shows it", e.Answer(true, "{\"status\":\"details_saved\",\"display_name\":\"Typed\"}", s) + "|" + e.Name + "|" + e.Status + "|" + Sent(e.BeginSave()), "True|Typed|Saved.|nothing");
            e.Name = "";
            s = e.BeginSave();
            Eq(r, "name: cleared is sent as the empty name", Sent(s), "details=null;name=");
            Eq(r, "name: cleared and saved", e.Answer(true, "{\"status\":\"details_saved\",\"display_name\":null}", s) + "|" + e.Name + "|" + e.Status, "True||Saved.");
            e.Name = "Again";
            s = e.BeginSave();
            Eq(r, "name: a server that does not record names says so, and the name stays typed", e.Answer(true, "{\"status\":\"details_saved\"}", s) + "|" + e.Name + "|" + e.Status, "True|Again|The details are saved. This server does not record a name yet.");
            e.Name = new string('n', NameMax);
            Eq(r, "name: 64 characters may be sent", (e.Closed() == null).ToString(), "True");
            e.Name = new string('n', NameMax + 1);
            Eq(r, "name: 65 are said and not sent", N(e.Closed()) + "|" + Sent(e.BeginSave()), "The name is too long: 65 of 64 characters.|nothing");
            e = new DetailsEdit(One(Eight + ",\"account\":\"live\""));
            e.Name = "Other";
            e.Details = "d";
            Eq(r, "name: a hidden field is never sent", Sent(e.BeginSave()), "details=d;name=null");
        }

        // ── the links window ────────────────────────────────────────────────
        private static void BanLinksWindow(SelfTestResult r)
        {
            var a = ParseBanLinks("{\"steam_id\":\"" + OtherId + "\",\"recording\":\"on\",\"regions\":[{\"region\":\"Made Up Land\",\"conn_class\":\"vpn\",\"first_at\":\"2026-11-01T00:00:00Z\",\"last_at\":\"2026-11-02T00:00:00Z\"}],"
                                  + "\"links\":[{\"linked_steam_id\":\"" + OwnId + "\",\"linked_name\":\"Friend\",\"how\":\"address\",\"days\":3,\"last_day\":\"2026-11-03\",\"others\":2}],\"links_total\":60}");
            Eq(r, "links: keys present", a.Parsed + "|" + a.Recording + "|" + a.Regions.Count + "|" + a.Links.Count + "|" + Show(a.Total), "True|on|1|1|60");
            Eq(r, "links: a region's row", RegionRowText(a.Regions[0], BFlat, BDate), "Made Up Land - VPN, first seen 2026-11-01, last seen 2026-11-02");
            Eq(r, "links: an account's row", LinkName(a.Links[0], BFlat) + "|" + LinkRowText(a.Links[0], BFlat, BDate), "Friend|same internet address, on 3 days, last on 2026-11-03, also used by 2 other accounts");
            Eq(r, "links: more than are listed is said", LinksCountText(a), "1 of 60 entries are listed.");
            Eq(r, "links (ADD2): a region drawn has its credit", RegionCreditLine(a), "Region data: DB-IP.com (CC BY 4.0)");
            a = ParseBanLinks("{\"steam_id\":null,\"recording\":null,\"regions\":[{\"region\":null,\"conn_class\":null,\"first_at\":null,\"last_at\":null}],\"links\":[{\"linked_steam_id\":null,\"linked_name\":null,\"how\":null,\"days\":null,\"last_day\":null,\"others\":null}],\"links_total\":null}");
            Eq(r, "links: keys null leave their parts out", RegionRowText(a.Regions[0], BFlat, BDate) + "|" + LinkName(a.Links[0], BFlat) + "|" + LinkRowText(a.Links[0], BFlat, BDate) + "|" + LinksCountText(a),
               "region not known - connection type not known|name not known|how it is linked is not known|");
            Eq(r, "links (ADD2): no region drawn, no credit", RegionCreditLine(a) + "|" + RegionCreditLine(null) + "|" + RegionCreditLine(ParseBanLinks("{\"regions\":[],\"links\":[]}")), "||");
            a = ParseBanLinks("{\"regions\":[{}],\"links\":[{}]}");
            Eq(r, "links: keys absent leave their parts out", a.Parsed + "|" + RegionRowText(a.Regions[0], BFlat, BDate) + "|" + LinkRowText(a.Links[0], BFlat, BDate),
               "True|region not known - connection type not known|how it is linked is not known");
            a = ParseBanLinks("{\"steam_id\":\"x\",\"recording\":\"on\",\"regions\":[],\"links\":[],\"links_total\":0}");
            Eq(r, "links: none recorded on a server that records", EmptyLinksText(a) + "|" + RecordingOffLine(a) + "|" + LinksCountText(a), "none so far||");
            a = ParseBanLinks("{\"recording\":\"off\",\"regions\":[],\"links\":[]}");
            Eq(r, "links: recording off and nothing recorded", EmptyLinksText(a) + "|" + RecordingOffLine(a), "This server does not record this yet.|");
            a = ParseBanLinks("{\"recording\":\"off\",\"regions\":[{\"region\":\"x\"}],\"links\":[]}");
            Eq(r, "links: recording off, recorded before", RecordingOffLine(a), "Recording is off on this server now; what is listed was recorded before.");
            Eq(r, "links: not JSON, and another object, are no answer", ParseBanLinks("nope").Parsed + "|" + ParseBanLinks("{\"detail\":\"x\"}").Parsed, "False|False");
            Eq(r, "links: a server without the route", LinksRefusal("HTTP 404: {\"detail\":\"Not Found\"}"), "This server does not record this yet.");
            Eq(r, "links: a refusal is the server's word", LinksRefusal("HTTP 403: {\"detail\":\"Admins only\"}"), "The server refused: 403 Admins only");
            Eq(r, "links: no answer", LinksRefusal(""), "The server did not answer.");
            Eq(r, "links: no active ban is the server's word, not a missing route", LinksRefusal("HTTP 404: {\"detail\":\"no_active_ban\"}"), "The server refused: 404 no_active_ban");
            Eq(r, "links: one day, one other account, and none",
               LinkRowText(new BanLink { How = HowBlock, Days = 1, Others = 1 }, BFlat, BDate) + "|" + LinkRowText(new BanLink { How = HowShared, Others = 0 }, BFlat, BDate),
               "same network, on one day, also used by one other account|both borrow the same copy of the game, used by no other account");
            // ADD2: the family words carry days null; the order is the server's.
            string family = "";
            foreach (string how in new[] { "family_shared", "family_lender", "family_borrower" })
                family += (family.Length > 0 ? "," : "") + "{\"linked_steam_id\":\"" + OwnId + "\",\"linked_name\":\"Friend\",\"how\":\"" + how + "\",\"days\":null,\"last_day\":\"2026-11-03\",\"others\":0}";
            a = ParseBanLinks("{\"recording\":\"on\",\"regions\":[],\"links\":[" + family + ",{\"linked_steam_id\":\"" + OwnId + "\",\"how\":\"address\",\"last_day\":\"2026-11-03\"}],\"links_total\":4}");
            Eq(r, "links (ADD2): days null shows no number, for each family word", LinkRowText(a.Links[0], BFlat, BDate) + "|" + LinkRowText(a.Links[1], BFlat, BDate) + "|" + LinkRowText(a.Links[2], BFlat, BDate),
               "both borrow the same copy of the game, last on 2026-11-03, used by no other account|lends its copy of the game to the banned account, last on 2026-11-03, used by no other account|borrows the banned account's copy of the game, last on 2026-11-03, used by no other account");
            Eq(r, "links (ADD2): days absent shows no number", LinkRowText(a.Links[3], BFlat, BDate), "same internet address, last on 2026-11-03");
            Eq(r, "links (ADD2): the rows stand in the server's order", string.Join(",", a.Links.Select(l => l.How).ToArray()), "family_shared,family_lender,family_borrower,address");
            Eq(r, "links (ADD2): the window counts entries, the list counts accounts", LinksCountText(a) + "|" + RowText(One(Eight + ",\"region\":\"\",\"regions\":0,\"links\":1"), "", BFlat, BDate).Place, "Entries: 4|Region: none so far     Linked accounts: 1");
            Eq(r, "links (ADD2): a word this client does not know is shown as it is, its days too", LinkRowText(new BanLink { How = "new_word", Days = 2 }, BFlat, BDate), "new_word, on 2 days");
            Eq(r, "links: the note", LinkNote(), "A link is a hint, not proof: people in one house, school or VPN share an address.");
            Eq(r, "links: a word this client does not know is shown flattened", HowText("<new>", BFlat) + "|" + ConnText("sat", BFlat), "[new]|sat");
            Eq(r, "links: a name that is the id is no name", LinkName(new BanLink { SteamId = OwnId, Name = OwnId }, BFlat), "name not known");
        }

        // ── X9: the credit on the Banned sub-tab ────────────────────────────
        private static void BanListCredit(SelfTestResult r)
        {
            Eq(r, "credit (X9): the Banned tab shows the credit once a row draws a region",
               ListCreditLine(new[] { One(Eight), One(Eight + ",\"region\":\"Made Up Land\"") }), "Region data: DB-IP.com (CC BY 4.0)");
            Eq(r, "credit (X9): no row draws a region, no credit",
               ListCreditLine(new[] { One(Eight), One(Eight + ",\"region\":\"\",\"regions\":0") }) + "|" + ListCreditLine(new BanEntry[0]) + "|" + ListCreditLine(null), "||");
            // L3 (the look of 2026-11-24): a count only for a list that was
            // read, and the line under the heading tells the reads apart.
            // F7: the three states of the heading, by value: never read, read, a failed read after a good one
            Eq(r, "list (F7): the heading has no number before a read, the number after one, and none when the newest read failed",
               BansHead(false, false, false, 0, "") + "|" + BansHead(true, false, false, 12, "14:05") + "|" + BansHead(true, true, false, 12, "14:05"),
               "Banned Players: not read yet|Banned Players (12)|Banned Players (as read at 14:05; the last read failed)");
            Eq(r, "list (F7): a list being read again keeps its number; an empty read list says none; a first read that failed says so",
               BansHead(true, false, true, 12, "14:05") + "|" + BansHead(true, false, false, 0, "14:05") + "|" + BansHead(false, true, false, 0, ""),
               "Banned Players (12)|Banned Players: none|Banned Players: the list could not be read. Refresh below tries again.");
            Eq(r, "list (L3): being read, read, could not be read, each with the time of the list shown",
               ListReadText(true, false, "") + "|" + ListReadText(true, true, "14:05") + "|" + ListReadText(false, false, "14:05") + "|"
               + ListReadText(false, true, "14:05") + "|" + ListReadText(false, true, "") + "|" + ListReadText(false, false, ""),
               "Reading the list...|Reading the list again. The list shown was read at 14:05.|Read at 14:05.|"
               + "The list could not be read. The list shown was read at 14:05.|The list could not be read.|The list was not read yet.");
        }

        private static void BanPicker(SelfTestResult r)
        {
            var e = One(Eight + ",\"account\":\"deleted\",\"name_kept\":true,\"details\":\"hidden words\"");
            string label = PickerLabel(e, "1d left", BFlat, BDate);
            Eq(r, "picker: name, date, time left, reason and id in one row", label, "Made Up   account deleted   2026-11-20   1d left   made-up reason   " + OtherId);
            Eq(r, "picker: the kept name and the details are searched", PickerSearchText(e, label, BFlat), label + "   hidden words");
            e = One(Eight.Replace("\"Made Up\"", "null").Replace("made-up reason", ""));
            Eq(r, "picker: never a row that is an id alone", PickerLabel(e, "", BFlat, BDate), "name not known   2026-11-20   No reason was given.   " + OtherId);
            string whole = new string('x', ReasonMax);
            Eq(r, "picker: a reason of 256 is whole", PickerLabel(One(Eight.Replace("made-up reason", whole)), "", BFlat, BDate).Contains(whole).ToString(), "True");
        }

        private static void BanTimeLeft(SelfTestResult r)
        {
            Func<DateTime?, string> show = d => d.HasValue ? d.Value.ToString("yyyy-MM-dd HH:mm:ss", System.Globalization.CultureInfo.InvariantCulture) : "null";
            Func<DateTime, string> day = d => show(d);
            // The answer's end 2026-11-30 with a day left: the server's now is
            // 2026-11-29 00:00, and 60 minutes later is not the old end.
            Eq(r, "change: a shorter length counts from the server's now", show(EndAfterChange("2026-11-20T00:00:00Z", "2026-11-30T00:00:00Z", 86400, 60)), "2026-11-29 01:00:00");
            Eq(r, "change: the longest is the ban's start plus 365 days", show(EndAfterChange("2026-11-20T00:00:00Z", "2026-11-30T00:00:00Z", 86400, 525600)), "2027-11-20 00:00:00");
            Eq(r, "change: an end the answer does not hold is not guessed",
               show(EndAfterChange(null, "2026-11-30T00:00:00Z", 86400, 525600)) + "|" + show(EndAfterChange("x", null, 86400, 1440)) + "|" + show(EndAfterChange("x", "2026-11-30T00:00:00Z", null, 1440)), "null|null|null");
            Eq(r, "change: the line", EndAfterChangeLine(new DateTime(2026, 11, 30), new DateTime(2026, 12, 1), d => "D") + "|" + EndAfterChangeLine(null, null, d => "D"), "The ban ends after the change: D|");
            // X7: the server refuses an end later than the ban's start plus 365
            // days and takes one equal to it. Start 2025-11-30: the latest end is
            // 2026-11-30 00:00. The answer's end 2026-11-29 with 86400 s left: the
            // server's now is 2026-11-28 00:00; 2 days (2880 minutes) end exactly
            // at the latest, a minute more lies past it.
            string s0 = "2025-11-30T00:00:00Z", x0 = "2026-11-29T00:00:00Z";
            DateTime? latest = LatestEnd(s0);
            Eq(r, "change (X7): the latest end is the start plus 365 days", show(latest) + "|" + show(LatestEnd(null)), "2026-11-30 00:00:00|null");
            Eq(r, "change (X7): an end equal to the latest is said as the end", EndAfterChangeLine(EndAfterChange(s0, x0, 86400, 2880), latest, day), "The ban ends after the change: 2026-11-30 00:00:00");
            Eq(r, "change (X7): a minute past the latest is said as refused, in place of an end", EndAfterChangeLine(EndAfterChange(s0, x0, 86400, 2881), latest, day),
               "That is later than the latest end this ban can have (2026-11-30 00:00:00). The server will not take it.");
            Eq(r, "change (X7): the rule answers which of the two it is",
               EndTaken(EndAfterChange(s0, x0, 86400, 2880), latest) + "|" + EndTaken(EndAfterChange(s0, x0, 86400, 2881), latest) + "|" + EndTaken(null, latest) + "|" + EndTaken(latest, null), "True|False|True|True");
            Eq(r, "change (X7): the longest choice is the latest end itself", EndAfterChangeLine(EndAfterChange(s0, x0, 86400, DurationMinutesMax), latest, day), "The ban ends after the change: 2026-11-30 00:00:00");
            // T5: the time's edges.
            Eq(r, "time (T5): the row at 0, below 0, 86399, 86400 and a year",
               RowTimeLeft(true, 0) + "|" + RowTimeLeft(true, -5) + "|" + RowTimeLeft(true, 86399) + "|" + RowTimeLeft(true, 86400) + "|" + RowTimeLeft(true, 365L * 86400),
               "0m left|0m left|23h 59m left|1d 0h 0m left|365d 0h 0m left");
            Eq(r, "time (T5): minutes of 0 or less are the longest: the start plus 365 days, and the confirm says so",
               show(EndAfterChange("2026-11-20T00:00:00Z", "2026-11-30T00:00:00Z", 86400, 0)) + "|" + show(EndAfterChange("2026-11-20T00:00:00Z", "2026-11-30T00:00:00Z", 86400, -60)) + "|" + LengthChangeText(0) + "|" + LengthChangeText(-1),
               "2027-11-20 00:00:00|2027-11-20 00:00:00|New end: 365 days after the ban's start (the longest a ban lasts).|New end: 365 days after the ban's start (the longest a ban lasts).");
            // The server's now is its own end less its own seconds: an answer far
            // in this PC's past or future gives the same arithmetic, because no
            // clock of this PC is read.
            Eq(r, "time (T5): the end after a change reads the server's times, whatever this PC's clock says",
               show(EndAfterChange("2000-12-01T00:00:00Z", "2001-01-01T00:00:00Z", 60, 60)) + "|" + show(EndAfterChange("2090-12-01T00:00:00Z", "2091-01-01T00:00:00Z", 60, 60)),
               "2001-01-01 00:59:00|2091-01-01 00:59:00");
            // X8: the confirm reads in the admin's language; in English each
            // length is LengthText's word for word.
            var same = new List<string>();
            foreach (string id in LengthIds) { int mins = LengthIdMinutes(id); if (mins > 0) same.Add((LengthWords(mins) == LengthText(mins)).ToString()); }
            Eq(r, "length (X8): in English the confirm's lengths are LengthText's, every entry of the list, days and minutes",
               string.Join(",", same.ToArray()) + "|" + LengthWords(2 * 1440) + "|" + LengthWords(90), "True,True,True,True,True,True|2 days|90 minutes");
            Eq(r, "deletion: the line of the banned player's screens", DeletionLine(), "Deleting your data opens again when the ban has ended.");
        }

        // ── T3: V5's answer half ────────────────────────────────────────────
        // The census holds the shape of the deletion's gate; this holds its
        // answer: the deletion address of the own id has no reason on the
        // lock's list, while every row of the list still answers its own.
        private static void BanDeletionRefused(SelfTestResult r)
        {
            string deletion = Base + "/api/v1/players/" + OwnId + "/data?sig=made-up";
            bool rows = AllowList.All(row => AllowReason(Base + row[0].Replace("{locale}", "es"), OwnId) == row[1]);
            Eq(r, "allow (V5): the deletion address of the own id has no reason; every row of the list keeps its own",
               (AllowReason(deletion, OwnId) == null) + "|" + rows, "True|True");
        }

        // ── both sides' literals, as one table (CONTRACT-BAN-1124 and ADD1) ─
        private static void BanContract(SelfTestResult r)
        {
            var table = new[]
            {
                new[] { "list keys", string.Join(",", ListKeys), "id,steam_id,display_name,reason,banned_by_steam_id,banned_at,expires_at,seconds_left,account,name_kept,banned_by_name,details,details_at,details_by_name,region,region_at,regions,links" },
                new[] { "details route", PathDetails, "/api/v1/admin/ban/details" },
                new[] { "details action", ActionDetails, "ban_details" },
                new[] { "details status", DetailsSaved, "details_saved" },
                new[] { "details refusal", NoActiveBan, "no_active_ban" },
                new[] { "details limit", DetailsMax.ToString(), "2000" },
                new[] { "name limit", NameMax.ToString(), "64" },
                new[] { "links route", PathLinks, "/api/v1/admin/bans/links" },
                new[] { "links action", ActionLinks, "ban_links" },
                new[] { "recording", RecordingOff, "off" },
                new[] { "accounts", string.Join(",", new[] { AccountLive, AccountDeleted, AccountNone }), "live,deleted,none" },
                new[] { "how", string.Join(",", new[] { HowAddress, HowBlock, HowShared, HowLender, HowBorrower }), "address,block,family_shared,family_lender,family_borrower" },
                new[] { "region credit", RegionCredit, "Region data: DB-IP.com (CC BY 4.0)" },
            };
            foreach (var row in table) Eq(r, "contract: " + row[0], row[1], row[2]);
            // Each list key, alone beside the id, reaches its own field and no other.
            foreach (string key in ListKeys)
            {
                if (key == "steam_id") continue;
                bool number = key == "seconds_left" || key == "regions" || key == "links";
                string value = number ? "41" : key == "name_kept" ? "true" : "\"v-" + key + "\"";
                var e = One("\"steam_id\":\"" + OtherId + "\",\"" + key + "\":" + value);
                string all = string.Join("|", new[] { e.Id, N(e.Name), N(e.Reason), N(e.BannedBy), N(e.BannedAt), N(e.ExpiresAt), Show(e.SecondsLeft), NewKeys(e) });
                Eq(r, "contract: the list key " + key + " reaches its field", all.Split('|').Count(x => x.Length > 0 && x != "null") + "|" + (number ? all.Contains("41") : all.Contains(key == "name_kept" ? "True" : "v-" + key)), "1|True");
            }
            foreach (var kv in new[] { new[] { HowAddress, "same internet address" }, new[] { HowBlock, "same network" }, new[] { HowShared, "both borrow the same copy of the game" },
                                    new[] { HowLender, "lends its copy of the game to the banned account" }, new[] { HowBorrower, "borrows the banned account's copy of the game" } })
                Eq(r, "contract: how " + kv[0], HowText(kv[0], BFlat), kv[1]);
            foreach (var kv in new[] { new[] { "none", "ordinary connection" }, new[] { "lan", "local network" }, new[] { "hosting", "hosting provider" },
                                    new[] { "vpn", "VPN" }, new[] { "relay", "relay service" }, new[] { "tor", "Tor network" },
                                    new[] { "unknown", "connection type not known" }, new[] { "", "connection type not known" } })
                Eq(r, "contract: the connection class " + (kv[0].Length == 0 ? "(empty)" : kv[0]) + " reads " + kv[1], ConnText(kv[0], BFlat), kv[1]);
        }

        // ── F11: every sentence form of the rows and the links window, by value ──
        private static void BanSentenceForms(SelfTestResult r)
        {
            var links = new[]
            {
                new BanLink { How = HowBlock, Days = null, LastDay = null, Others = null },
                new BanLink { How = HowBlock, Days = null, LastDay = null, Others = 0 },
                new BanLink { How = HowBlock, Days = null, LastDay = null, Others = 1 },
                new BanLink { How = HowBlock, Days = null, LastDay = null, Others = 3 },
                new BanLink { How = HowBlock, Days = null, LastDay = "2026-11-03T08:00:00Z", Others = null },
                new BanLink { How = HowBlock, Days = null, LastDay = "2026-11-03T08:00:00Z", Others = 0 },
                new BanLink { How = HowBlock, Days = null, LastDay = "2026-11-03T08:00:00Z", Others = 1 },
                new BanLink { How = HowBlock, Days = null, LastDay = "2026-11-03T08:00:00Z", Others = 3 },
                new BanLink { How = HowBlock, Days = 1, LastDay = null, Others = null },
                new BanLink { How = HowBlock, Days = 1, LastDay = null, Others = 0 },
                new BanLink { How = HowBlock, Days = 1, LastDay = null, Others = 1 },
                new BanLink { How = HowBlock, Days = 1, LastDay = null, Others = 3 },
                new BanLink { How = HowBlock, Days = 1, LastDay = "2026-11-03T08:00:00Z", Others = null },
                new BanLink { How = HowBlock, Days = 1, LastDay = "2026-11-03T08:00:00Z", Others = 0 },
                new BanLink { How = HowBlock, Days = 1, LastDay = "2026-11-03T08:00:00Z", Others = 1 },
                new BanLink { How = HowBlock, Days = 1, LastDay = "2026-11-03T08:00:00Z", Others = 3 },
                new BanLink { How = HowBlock, Days = 4, LastDay = null, Others = null },
                new BanLink { How = HowBlock, Days = 4, LastDay = null, Others = 0 },
                new BanLink { How = HowBlock, Days = 4, LastDay = null, Others = 1 },
                new BanLink { How = HowBlock, Days = 4, LastDay = null, Others = 3 },
                new BanLink { How = HowBlock, Days = 4, LastDay = "2026-11-03T08:00:00Z", Others = null },
                new BanLink { How = HowBlock, Days = 4, LastDay = "2026-11-03T08:00:00Z", Others = 0 },
                new BanLink { How = HowBlock, Days = 4, LastDay = "2026-11-03T08:00:00Z", Others = 1 },
                new BanLink { How = HowBlock, Days = 4, LastDay = "2026-11-03T08:00:00Z", Others = 3 },
            };
            var got = new List<string>();
            foreach (var l in links) got.Add(LinkRowText(l, BFlat, BDate));
            Eq(r, "sentences (F11): an account's row for every number of days, a last day or none, and every number of other accounts",
               string.Join("|", got.ToArray()),
               "same network|same network, used by no other account|same network, also used by one other account|same network, also used by 3 other accounts|same network, last on 2026-11-03|same network, last on 2026-11-03, used by no other account|same network, last on 2026-11-03, also used by one other account|same network, last on 2026-11-03, also used by 3 other accounts|same network, on one day|same network, on one day, used by no other account|same network, on one day, also used by one other account|same network, on one day, also used by 3 other accounts|same network, on one day, last on 2026-11-03|same network, on one day, last on 2026-11-03, used by no other account|same network, on one day, last on 2026-11-03, also used by one other account|same network, on one day, last on 2026-11-03, also used by 3 other accounts|same network, on 4 days|same network, on 4 days, used by no other account|same network, on 4 days, also used by one other account|same network, on 4 days, also used by 3 other accounts|same network, on 4 days, last on 2026-11-03|same network, on 4 days, last on 2026-11-03, used by no other account|same network, on 4 days, last on 2026-11-03, also used by one other account|same network, on 4 days, last on 2026-11-03, also used by 3 other accounts");
            var regions = new[]
            {
                new BanRegion { Region = null, ConnClass = "vpn", FirstAt = null, LastAt = null },
                new BanRegion { Region = null, ConnClass = "vpn", FirstAt = "2026-11-01T08:00:00Z", LastAt = null },
                new BanRegion { Region = null, ConnClass = "vpn", FirstAt = null, LastAt = "2026-11-02T08:00:00Z" },
                new BanRegion { Region = null, ConnClass = "vpn", FirstAt = "2026-11-01T08:00:00Z", LastAt = "2026-11-02T08:00:00Z" },
                new BanRegion { Region = "Made Up Land", ConnClass = "vpn", FirstAt = null, LastAt = null },
                new BanRegion { Region = "Made Up Land", ConnClass = "vpn", FirstAt = "2026-11-01T08:00:00Z", LastAt = null },
                new BanRegion { Region = "Made Up Land", ConnClass = "vpn", FirstAt = null, LastAt = "2026-11-02T08:00:00Z" },
                new BanRegion { Region = "Made Up Land", ConnClass = "vpn", FirstAt = "2026-11-01T08:00:00Z", LastAt = "2026-11-02T08:00:00Z" },
            };
            got.Clear();
            foreach (var g in regions) got.Add(RegionRowText(g, BFlat, BDate));
            Eq(r, "sentences (F11): a region's row, known or not, with a first day, a last day, both or none",
               string.Join("|", got.ToArray()),
               "region not known - VPN|region not known - VPN, first seen 2026-11-01|region not known - VPN, last seen 2026-11-02|region not known - VPN, first seen 2026-11-01, last seen 2026-11-02|Made Up Land - VPN|Made Up Land - VPN, first seen 2026-11-01|Made Up Land - VPN, last seen 2026-11-02|Made Up Land - VPN, first seen 2026-11-01, last seen 2026-11-02");
            I18nCatalogues.Install();
            string was = I18n.HarnessLocale;
            try
            {
                I18n.HarnessLocale = "sv";
                string sv = LinkRowText(links[23], BFlat, BDate) + "|" + RegionRowText(regions[3], BFlat, BDate);
                Eq(r, "sentences (F11): a row in another language is that language's whole template",
                   sv, "samma nätverk, på 4 dagar, senast 2026-11-03, används också av 3 andra konton|region okänd - VPN, först sedd 2026-11-01, senast sedd 2026-11-02");
                // M9 (CLIENT-FOLD-4-FIX2): a known region with no day is a template too; under a
                // catalogue whose template carries a mark of its own, the row shows that mark.
                I18n.RegisterCatalogue("zz", new Dictionary<string, string> { ["{0} - {1}\u0004ban region row"] = "{0} ~ {1}" });
                I18n.HarnessLocale = "zz";
                Eq(r, "sentences (M9): a known region with no day is the catalogue's whole template", RegionRowText(regions[4], BFlat, BDate), "Made Up Land ~ VPN");
            }
            finally { I18n.HarnessLocale = was; }
        }

        // ── every text of this page has its row in the four catalogues ──────
        private static void BanCatalogues(SelfTestResult r)
        {
            I18nCatalogues.Install();
            string was = I18n.HarnessLocale;
            try
            {
                foreach (string locale in new[] { "es", "ru", "uk", "sv" })
                {
                    I18n.HarnessLocale = locale;
                    // A row is looked for by its key, so a row that reads as the
                    // English ("VPN") is held too, and none is excused.
                    var missing = new List<string>();
                    foreach (string key in PageKeys) if (!I18n.HasRow(locale, key)) missing.Add(key);
                    Eq(r, "catalogue " + locale + ": every text of the page has a row", string.Join("; ", missing.ToArray()), "");
                    double col = RowColumn();
                    Eq(r, "catalogue " + locale + ": the four buttons leave the texts most of the row", (col > AdminMenuRules.ContentWidth * 0.6).ToString(), "True");
                }
                I18n.HarnessLocale = "ru";
                Eq(r, "catalogue ru (X8): the length confirm's line reads in Russian", LengthChangeText(10080) + "|" + LengthChangeText(0),
                   "Новый срок: 1 неделя, считая с этого момента.|Новый конец: через 365 дней после начала бана (самый долгий срок бана).");
            }
            finally { I18n.HarnessLocale = was; }
            Eq(r, "catalogue (control): a key no catalogue holds has no row", I18n.HasRow("ru", "a text no catalogue holds") + "|" + I18n.HasRow("ru", "VPN"), "False|True");
        }

        private static readonly string[] PageKeys =
        {
            "account deleted", "name not known", "name kept with the ban", "{0} left", "admin {0}", "not recorded yet", "none so far",
            "Steam ID: {0}", "Banned {0} by {1}", "Banned {0}",
            "Banned by {0}", "Details ({0}): {1}", "Details: {0}", "Linked accounts", "Regions",
            "Links", "Time left", "Time left now: {0}", "The ban ends after the change: {0}", "Copy", "Copied",
            "Too long: {0} of {1} characters.", "The name is too long: {0} of {1} characters.", "{0} of {1} characters", "Save", "Saving...",
            "Saved.", "The server did not confirm the save. Your text is still here.",
            "Banned Players", "Reading the list...", "Reading the list again. The list shown was read at {0}.",
            "Read at {0}.", "The list could not be read.", "The list could not be read. The list shown was read at {0}.",
            "The list was not read yet.", "Refresh",
            "The details are saved. This server does not record a name yet.", "This server does not record this yet.",
            "The server did not answer. Your text is still here.", "The server did not answer.", "The server refused: {0}",
            "The server's answer could not be read.",
            "A link is a hint, not proof: people in one house, school or VPN share an address.", "ordinary connection", "local network",
            "hosting provider", "VPN", "relay service", "Tor network", "connection type not known", "same internet address", "same network",
            "both borrow the same copy of the game", "lends its copy of the game to the banned account", "borrows the banned account's copy of the game", "Entries: {0}", "how it is linked is not known", "Recording is off on this server now; what is listed was recorded before.", "{0} of {1} entries are listed.",
            "Deleting your data opens again when the ban has ended.", "Details of the ban: {0}", "Links of the banned account: {0}",
            "This account has no live name. Write the name it is known by; it is kept with the ban.",
            "While an account is banned its data cannot be deleted; deletion opens again when the ban has ended.",
            "Details", "Name", "Unban", "Cancel", "Close", "Loading...", "No reason was given.",
            // turn 2: the kept editors (X2), the end past the latest (X7) and the
            // length confirm in the admin's language (X8)
            "Your unsaved text was kept.", "No answer came. Your text is still here.", "Discard changes",
            "That is later than the latest end this ban can have ({0}). The server will not take it.",
            "Change the length of this ban?", "The reason stays as it is.",
            "New end: {0} days after the ban's start (the longest a ban lasts).", "New length: {0}, counted from now.",
            "1 day", "3 days", "1 week", "2 weeks", "1 month (30 days)", "1 year (365 days)", "{0} days", "{0} minutes",
            // F11: the whole templates of the rows and the links window
            "account deleted, {0}",
            "name not known, {0}",
            "{0}, last seen {1}",
            "{0} ({1} different regions)",
            "{0}, last seen {1} ({2} different regions)",
            "Region: {0}     Linked accounts: {1}",
            "region not known - {0}",
            "region not known - {0}, first seen {1}",
            "region not known - {0}, last seen {1}",
            "region not known - {0}, first seen {1}, last seen {2}",
            "{0} - {1}, first seen {2}",
            "{0} - {1}, last seen {2}",
            "{0} - {1}, first seen {2}, last seen {3}",
            "{0} - {1}\u0004ban region row",
            "{0}, used by no other account",
            "{0}, also used by one other account",
            "{0}, also used by {1} other accounts",
            "{0}, last on {1}",
            "{0}, last on {1}, used by no other account",
            "{0}, last on {1}, also used by one other account",
            "{0}, last on {1}, also used by {2} other accounts",
            "{0}, on one day",
            "{0}, on one day, used by no other account",
            "{0}, on one day, also used by one other account",
            "{0}, on one day, also used by {1} other accounts",
            "{0}, on one day, last on {1}",
            "{0}, on one day, last on {1}, used by no other account",
            "{0}, on one day, last on {1}, also used by one other account",
            "{0}, on one day, last on {1}, also used by {2} other accounts",
            "{0}, on {1} days",
            "{0}, on {1} days, used by no other account",
            "{0}, on {1} days, also used by one other account",
            "{0}, on {1} days, also used by {2} other accounts",
            "{0}, on {1} days, last on {2}",
            "{0}, on {1} days, last on {2}, used by no other account",
            "{0}, on {1} days, last on {2}, also used by one other account",
            "{0}, on {1} days, last on {2}, also used by {3} other accounts",
        };
    }
}

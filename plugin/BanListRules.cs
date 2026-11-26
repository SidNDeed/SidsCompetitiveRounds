using System;
using System.Collections.Generic;
using System.Globalization;
using System.Text;

namespace CompetitiveRounds
{
    /// <summary>
    /// The Bans page's rules (ask 2026-11-24): the second part of BanRules,
    /// free of Unity like the first, executed by tools/client-rules-harness
    /// (suite `ban`; cases in BanListRulesSelfTest.cs).
    ///
    ///   - the list, the details answer and the links answer, read with every
    ///     key of CONTRACT-BAN-1124 optional: an absent or null key is "not
    ///     recorded yet" or left out, never 0 and never an empty name;
    ///   - the texts of one row, of the links window and of the picker;
    ///   - the height a wrapped text needs, the floor of its box;
    ///   - the copy mark, the details editor's state and its request, and
    ///     the editors kept by the banned id (DetailsEditors).
    ///
    /// Names, reasons, details and regions are other people's or the server's
    /// text: shown as written, never translated. The screens pass the function
    /// that flattens them (NativeUI.AdminDisplay) and the one that writes a
    /// date (DateFmt).
    /// </summary>
    internal static partial class BanRules
    {
        // ── the contract's literals (one table; the harness reads it) ───────

        internal const string PathDetails = "/api/v1/admin/ban/details";
        internal const string PathLinks = "/api/v1/admin/bans/links";
        internal const string ActionDetails = "ban_details";
        internal const string ActionLinks = "ban_links";
        internal const string DetailsSaved = "details_saved";
        internal const string NoActiveBan = "no_active_ban";
        internal const string AccountLive = "live";
        internal const string AccountDeleted = "deleted";
        internal const string AccountNone = "none";
        internal const string HowAddress = "address";
        internal const string HowBlock = "block";
        internal const string HowShared = "family_shared";
        internal const string HowLender = "family_lender";
        internal const string HowBorrower = "family_borrower";
        /// <summary>The line the region file's licence asks for (ADD2, 4): never
        /// translated.</summary>
        internal const string RegionCredit = "Region data: DB-IP.com (CC BY 4.0)";
        internal const string RecordingOff = "off";
        internal const int DetailsMax = 2000;
        internal const int NameMax = 64;
        internal const int ReasonMax = 256;

        /// <summary>The list's keys, in the contract's order: the eight of
        /// today's server, then the ones a newer server adds.</summary>
        internal static readonly string[] ListKeys =
        {
            "id", "steam_id", "display_name", "reason", "banned_by_steam_id", "banned_at", "expires_at", "seconds_left",
            "account", "name_kept", "banned_by_name", "details", "details_at", "details_by_name",
            "region", "region_at", "regions", "links",
        };

        // ── the list ────────────────────────────────────────────────────────

        internal sealed class BanEntry
        {
            internal string Id, SteamId, Name, Reason, BannedBy, BannedAt, ExpiresAt;
            internal long? SecondsLeft;
            /// <summary>False on a server that does not send the key.</summary>
            internal bool SecondsLeftKnown;
            // A newer server's keys: null = absent (or null).
            internal string Account, BannedByName, Details, DetailsAt, DetailsBy, Region, RegionAt;
            internal bool? NameKept;
            internal long? Regions, Links;
        }

        internal sealed class BanList
        {
            internal bool Parsed;
            internal readonly List<BanEntry> Bans = new List<BanEntry>();
        }

        /// <summary>GET /api/v1/admin/banned-users. Parsed is false for
        /// anything but one object with a `bans` array; an element that is not
        /// an object, or names no account, is skipped.</summary>
        internal static BanList ParseBanList(string body)
        {
            var list = new BanList();
            Dictionary<string, string> m, b;
            List<string> items;
            string raw;
            if (!Object(body, out m) || !m.TryGetValue("bans", out raw) || !ServerTextRules.Elements(raw, out items))
                return list;
            list.Parsed = true;
            foreach (string item in items)
            {
                if (!ServerTextRules.Members(item, out b)) continue;
                var e = new BanEntry
                {
                    Id = Str(b, "id") ?? Raw(b, "id") ?? "",
                    SteamId = Str(b, "steam_id") ?? "",
                    Name = Str(b, "display_name"),
                    Reason = Str(b, "reason"),
                    BannedBy = Str(b, "banned_by_steam_id"),
                    BannedAt = Str(b, "banned_at"),
                    ExpiresAt = Str(b, "expires_at"),
                    SecondsLeft = Long(b, "seconds_left"),
                    SecondsLeftKnown = b.ContainsKey("seconds_left"),
                    Account = Str(b, "account"),
                    NameKept = Bool(b, "name_kept"),
                    BannedByName = Str(b, "banned_by_name"),
                    Details = Str(b, "details"),
                    DetailsAt = Str(b, "details_at"),
                    DetailsBy = Str(b, "details_by_name"),
                    Region = Str(b, "region"),
                    RegionAt = Str(b, "region_at"),
                    Regions = Long(b, "regions"),
                    Links = Long(b, "links"),
                };
                if (e.SteamId.Length > 0) list.Bans.Add(e);
            }
            return list;
        }

        private static bool Blank(string s) { return string.IsNullOrWhiteSpace(s); }

        // ── the row's texts ─────────────────────────────────────────────────

        internal static string NotRecorded() { return I18n.Tr("not recorded yet"); }
        internal static string NoneSoFar() { return I18n.Tr("none so far"); }

        /// <summary>The player's name, or null when there is none: an empty
        /// name, or the id in its place, is no name.</summary>
        internal static string NameOf(BanEntry e)
        {
            if (e == null || Blank(e.Name)) return null;
            string n = e.Name.Trim();
            return n == e.SteamId ? null : n;
        }

        /// <summary>The word that stands for a missing name, or after a name
        /// that was kept with the ban; "" for a live account's name.</summary>
        internal static string NameWord(BanEntry e)
        {
            if (e == null) return "";
            bool deleted = e.Account == AccountDeleted;
            if (NameOf(e) == null) return deleted ? I18n.Tr("account deleted") : I18n.Tr("name not known");
            if (deleted) return I18n.Tr("account deleted");
            return e.NameKept == true ? I18n.Tr("name kept with the ban") : "";
        }

        /// <summary>How a confirm or a window title calls the account: the
        /// name, else the word and the id.</summary>
        internal static string Who(BanEntry e, Func<string, string> flat)
        {
            if (e == null) return "";
            string n = NameOf(e);
            if (n != null) return flat(n);
            // F11: one template per form (CLIENT-FOLD-4-FIX1), the id in its place
            return e.Account == AccountDeleted ? I18n.TrF("account deleted, {0}", e.SteamId ?? "") : I18n.TrF("name not known, {0}", e.SteamId ?? "");
        }

        /// <summary>The time left now, with its word; "" when the server sends
        /// no end at all (a server without the key).</summary>
        internal static string RowTimeLeft(bool known, long? leftNow)
        {
            if (!known) return "";
            return leftNow.HasValue ? I18n.TrF("{0} left", TimeLeftText(leftNow)) : TimeLeftText(null);
        }

        /// <summary>The admin who set the ban: the name, else the id with the
        /// word, else "" (left out).</summary>
        internal static string AdminOf(BanEntry e, Func<string, string> flat)
        {
            if (e == null) return "";
            if (!Blank(e.BannedByName)) return flat(e.BannedByName);
            return Blank(e.BannedBy) ? "" : I18n.TrF("admin {0}", flat(e.BannedBy));
        }

        /// <summary>The regions' text of the row's last line.</summary>
        internal static string RegionText(BanEntry e, Func<string, string> flat, Func<string, string> date)
        {
            if (e == null) return "";
            if (Blank(e.Region))
                return e.Regions.HasValue && e.Regions.Value <= 0 ? NoneSoFar() : NotRecorded();
            string region = flat(e.Region);
            string at = Blank(e.RegionAt) ? "" : date(e.RegionAt);
            bool many = e.Regions.HasValue && e.Regions.Value > 1;
            // F11: one template per form (CLIENT-FOLD-4-FIX1)
            if (at.Length > 0 && many) return I18n.TrF("{0}, last seen {1} ({2} different regions)", region, at, e.Regions.Value);
            if (at.Length > 0) return I18n.TrF("{0}, last seen {1}", region, at);
            if (many) return I18n.TrF("{0} ({1} different regions)", region, e.Regions.Value);
            return region;
        }

        internal static string LinksText(BanEntry e)
        {
            if (e == null || !e.Links.HasValue) return NotRecorded();
            return e.Links.Value <= 0 ? NoneSoFar() : e.Links.Value.ToString(CultureInfo.InvariantCulture);
        }

        /// <summary>One row, plain text: the screen adds colour and weight.</summary>
        internal sealed class BanRowText
        {
            internal string Name, Word, Left, Id, Meta, Reason, Details, Place;

            /// <summary>The first line as it is measured.</summary>
            internal string Head()
            {
                string s = Name;
                if (Word.Length > 0) s = s.Length > 0 ? s + "  " + Word : Word;
                return Left.Length > 0 ? s + "  " + Left : s;
            }
        }

        /// <summary>Everything the Banned tab shows of one ban. Details is ""
        /// when there are none; every other line has a text.</summary>
        internal static BanRowText RowText(BanEntry e, string left, Func<string, string> flat, Func<string, string> date)
        {
            var t = new BanRowText();
            string name = NameOf(e);
            t.Name = name == null ? "" : flat(name);
            t.Word = NameWord(e);
            t.Left = left ?? "";
            t.Id = I18n.TrF("Steam ID: {0}", e.SteamId);
            string at = Blank(e.BannedAt) ? "" : date(e.BannedAt);
            string by = AdminOf(e, flat);
            t.Meta = at.Length > 0 && by.Length > 0 ? I18n.TrF("Banned {0} by {1}", at, by)
                   : at.Length > 0 ? I18n.TrF("Banned {0}", at)
                   : by.Length > 0 ? I18n.TrF("Banned by {0}", by) : "";
            t.Reason = Blank(e.Reason) ? I18n.Tr("No reason was given.") : flat(e.Reason);
            t.Details = "";
            if (!Blank(e.Details))
            {
                string dat = Blank(e.DetailsAt) ? "" : date(e.DetailsAt);
                string dby = Blank(e.DetailsBy) ? "" : flat(e.DetailsBy);
                string who = dby.Length > 0 && dat.Length > 0 ? dby + ", " + dat : dby + dat;
                t.Details = who.Length > 0 ? I18n.TrF("Details ({0}): {1}", who, flat(e.Details))
                                           : I18n.TrF("Details: {0}", flat(e.Details));
            }
            t.Place = I18n.TrF("Region: {0}     Linked accounts: {1}", RegionText(e, flat, date), LinksText(e));   // F11: one template
            return t;
        }

        // ── the picker ──────────────────────────────────────────────────────

        /// <summary>One picker row: name or word, date, time left, reason and
        /// the id; never an id alone.</summary>
        internal static string PickerLabel(BanEntry e, string left, Func<string, string> flat, Func<string, string> date)
        {
            if (e == null) return "";
            var t = RowText(e, left, flat, date);
            string at = Blank(e.BannedAt) ? "" : date(e.BannedAt);
            var parts = new List<string>();
            if (t.Name.Length > 0) parts.Add(t.Name);
            if (t.Word.Length > 0) parts.Add(t.Word);
            if (at.Length > 0) parts.Add(at);
            if (t.Left.Length > 0) parts.Add(t.Left);
            parts.Add(t.Reason);
            parts.Add(e.SteamId);
            return string.Join("   ", parts.ToArray());
        }

        /// <summary>What the picker's search reads: the row and the details.</summary>
        internal static string PickerSearchText(BanEntry e, string label, Func<string, string> flat)
        {
            return (label ?? "") + (e == null || Blank(e.Details) ? "" : "   " + flat(e.Details));
        }

        // ── the end after a change ──────────────────────────────────────────

        private static bool Utc(string iso, out DateTime utc)
        {
            utc = default(DateTime);
            return !Blank(iso) && DateTime.TryParse(iso, CultureInfo.InvariantCulture,
                DateTimeStyles.AssumeUniversal | DateTimeStyles.AdjustToUniversal, out utc);
        }

        /// <summary>When the ban ends after a length change: the longest
        /// choice is the ban's start plus the maximum, a shorter one counts
        /// from the server's now, read as the ban's end less the time left
        /// (never this PC's clock). Null when the answer holds too little.</summary>
        internal static DateTime? EndAfterChange(string bannedAt, string expiresAt, long? leftNow, int minutes)
        {
            DateTime t;
            if (minutes <= 0 || minutes >= DurationMinutesMax)
                return Utc(bannedAt, out t) ? t.AddDays(BanMaxDays) : (DateTime?)null;
            if (!leftNow.HasValue || !Utc(expiresAt, out t)) return null;
            return t.AddSeconds(-leftNow.Value).AddMinutes(minutes);
        }

        /// <summary>The latest end the server takes for this ban: its start
        /// plus the maximum. The server does not cap a length change; it
        /// refuses one whose end lies later (422 ban_length_past_maximum) and
        /// takes an end equal to it. Null when the start is not known.</summary>
        internal static DateTime? LatestEnd(string bannedAt)
        {
            DateTime t;
            return Utc(bannedAt, out t) ? t.AddDays(BanMaxDays) : (DateTime?)null;
        }

        /// <summary>Which of the two the confirm says: false when the end lies
        /// later than the latest end; true when it does not, or when either is
        /// not known (the server decides then).</summary>
        internal static bool EndTaken(DateTime? end, DateTime? latest)
        {
            return !end.HasValue || !latest.HasValue || end.Value <= latest.Value;
        }

        /// <summary>The confirm's last line: the end after the change, or in
        /// its place that the server will not take an end later than the
        /// latest one; "" when the end is not known.</summary>
        internal static string EndAfterChangeLine(DateTime? end, DateTime? latest, Func<DateTime, string> date)
        {
            if (!end.HasValue) return "";
            if (!EndTaken(end, latest))
                return I18n.TrF("That is later than the latest end this ban can have ({0}). The server will not take it.", date(latest.Value));
            return I18n.TrF("The ban ends after the change: {0}", date(end.Value));
        }

        // ── the height of a wrapped text ────────────────────────────────────

        /// <summary>The smallest size a text of the Banned tab is made at when
        /// it can carry a hyphen: a name, a reason, the details, a region, a
        /// date in the YMD order, the region credit, the id line in Swedish
        /// ("Steam-ID"). The look of 2026-11-24 (L1) saw the credit at 12 pt
        /// draw "DB IP.com". The game's SDF font draws a hyphen under a pixel
        /// tall at these sizes: on the broadcast seat's 1080p window, bold and
        /// with the heavy material, it drew no pixel at 12 pt and drew at 14
        /// (v1.41.0 item 23 round 2, NativeUI's MUSIC_NOTE_STYLE): an
        /// observation at that scale, not a property of the font. A text the
        /// tab makes under this size is a button whose label has no hyphen in
        /// any language (test_bans_page_client).</summary>
        internal const int InkPt = 14;
        internal const int RowHeadPt = 15;
        internal const int RowTextPt = InkPt;
        internal const int RowIdLine = 24;
        internal const int RowGap = 2;
        internal const int RowPad = 6;
        /// <summary>The scroll bar and the paddings between the page's width
        /// and the row's inner width.</summary>
        internal const int RowSide = 60;
        internal const int PickerRowWidth = 560;
        internal const int PickerPt = 15;

        /// <summary>The overlay canvas scales by the screen's width to a
        /// reference of 1920: the units a screen of this size is high.</summary>
        internal static double CanvasUnitsHigh(int width, int height)
        {
            return width <= 0 ? 0 : 1920.0 * height / width;
        }

        internal static double RowColumnWidth(IList<int> buttonWidths)
        {
            double w = AdminMenuRules.ContentWidth - RowSide;
            if (buttonWidths != null)
                foreach (int b in buttonWidths) w -= b + 6;
            return w < 200 ? 200 : w;
        }

        /// <summary>The width of a row's texts in the language shown: what its
        /// four buttons leave.</summary>
        internal static double RowColumn()
        {
            var w = new List<int>();
            foreach (string label in RowButtons) w.Add(AdminMenuRules.VerdictWidth(I18n.Tr(label)));
            return RowColumnWidth(w);
        }

        internal static readonly string[] RowButtons = { "Details", "Time left", "Links", "Unban" };

        /// <summary>The height of one wrapped picker row.</summary>
        internal static double PickerRowHeight(string label)
        {
            double h = TextHeight(label, PickerPt, PickerRowWidth - 20) + 5;
            return h < 26 ? 26 : h;
        }

        /// <summary>A glyph's advance in the bold face the mod draws
        /// (AdminMenuRules.Advance), the full em for the scripts wider than
        /// Cyrillic, so a row of them is measured as wide as it can be.</summary>
        private static double WideAdvance(char c, int pt)
        {
            if (c > 'ӿ') return pt;
            double a = AdminMenuRules.Advance(c, pt);
            bool wide = c == 'W' || c == 'M' || c == 'w' || c == 'm';
            return wide && a < pt * 0.95 ? pt * 0.95 : a;
        }

        /// <summary>How many lines a text takes at this width: wrapped at
        /// spaces, a longer word broken where the line ends.</summary>
        internal static int WrappedLines(string text, int pt, double width)
        {
            if (string.IsNullOrEmpty(text)) return 0;
            int lines = 1;
            double x = 0, space = WideAdvance(' ', pt), word = 0;
            bool pendingSpace = false;
            for (int i = 0; i <= text.Length; i++)
            {
                char c = i < text.Length ? text[i] : '\n';
                if (c != ' ' && c != '\n')
                {
                    double a = WideAdvance(c, pt);
                    if (word + a > width && word > 0)
                    {
                        // the word alone is wider than the line: it is broken here
                        if (x > 0) { lines++; x = 0; pendingSpace = false; }
                        lines++;
                        word = 0;
                    }
                    word += a;
                    continue;
                }
                if (word > 0)
                {
                    double lead = pendingSpace && x > 0 ? space : 0;
                    if (x > 0 && x + lead + word > width) { lines++; x = word; }
                    else x += lead + word;
                    word = 0;
                    pendingSpace = false;
                }
                if (c == ' ') { if (pendingSpace && x > 0) x += space; pendingSpace = true; }
                else if (i < text.Length) { lines++; x = 0; pendingSpace = false; }
            }
            return lines;
        }

        internal static double LineHeight(int pt) { return Math.Ceiling(pt * 1.4); }

        internal static double TextHeight(string text, int pt, double width)
        {
            return WrappedLines(text, pt, width) * LineHeight(pt);
        }

        // ── the copy button ─────────────────────────────────────────────────

        /// <summary>Exactly the id, nothing around it.</summary>
        internal static string CopyText(string id) { return id ?? ""; }

        /// <summary>The Copy buttons of one screen: a press writes once, and
        /// its button answers "Copied" for a moment.</summary>
        internal sealed class CopyMark
        {
            internal const double ShownSeconds = 1.5;
            private string _id;
            private double _at;

            internal bool Press(string id, double now, Action<string> clipboard)
            {
                string text = CopyText(id);
                if (text.Length == 0 || clipboard == null) return false;
                clipboard(text);
                _id = text;
                _at = now;
                return true;
            }

            internal bool Shows(string id, double now)
            {
                return _id != null && _id == CopyText(id) && now >= _at && now - _at < ShownSeconds;
            }

            internal string Label(string id, double now)
            {
                return Shows(id, now) ? I18n.Tr("Copied") : I18n.Tr("Copy");
            }
        }

        // ── the details editor ──────────────────────────────────────────────

        /// <summary>The Name field is for an account without a live name: the
        /// server says the account is not live, or (an older server) says
        /// nothing and knows no name.</summary>
        internal static bool ShowsNameField(BanEntry e)
        {
            if (e == null) return false;
            return e.Account != null ? e.Account != AccountLive : Blank(e.Name);
        }

        /// <summary>A text's length as the server counts it (code points).</summary>
        internal static int CodePoints(string s)
        {
            if (string.IsNullOrEmpty(s)) return 0;
            int n = 0;
            for (int i = 0; i < s.Length; i++)
            {
                n++;
                if (char.IsHighSurrogate(s[i]) && i + 1 < s.Length && char.IsLowSurrogate(s[i + 1])) i++;
            }
            return n;
        }

        /// <summary>The cap an IMGUI field gets for a limit of this many
        /// characters. IMGUI cuts a longer text without a word, in UTF-16
        /// units; a character takes at most two units, so a text of
        /// 2 * limit + 2 units counts at least limit + 1 characters, and a
        /// text IMGUI has cut still reads over the limit.</summary>
        internal static int FieldCap(int limit) { return 2 * limit + 2; }

        /// <summary>What one save sends: null = the key is left out (the text
        /// stays), "" clears it.</summary>
        internal sealed class DetailsSave
        {
            internal string Details, Name;
        }

        internal sealed class DetailsEdit
        {
            internal readonly string SteamId;
            internal readonly bool NameShown;
            internal string Details, Name;
            internal string Status = "";
            internal bool Good;
            internal bool InFlight;
            /// <summary>When this editor's save in flight was sent, on the
            /// screen's clock (seconds): each editor has its own.</summary>
            internal double SentAt;
            private DetailsSave _pending;        // the save in flight: the one answer this editor takes
            private string _details0, _name0;

            internal DetailsEdit(BanEntry e)
            {
                SteamId = e.SteamId ?? "";
                NameShown = ShowsNameField(e);
                Details = _details0 = Lf(e.Details);
                Name = _name0 = NameOf(e) ?? "";
            }

            private static string Lf(string s) { return (s ?? "").Replace("\r\n", "\n").Replace('\r', '\n'); }

            internal bool DetailsChanged { get { return !string.Equals(Lf(Details), _details0, StringComparison.Ordinal); } }
            internal bool NameChanged
            {
                get { return NameShown && !string.Equals((Name ?? "").Trim(), _name0, StringComparison.Ordinal); }
            }

            internal bool Changed { get { return DetailsChanged || NameChanged; } }

            /// <summary>Why Save is closed, or null: a text over its limit, or
            /// nothing changed ("" then: there is nothing to say). A name
            /// field at its cap may hold a cut paste, so its count is the
            /// untrimmed one there: trimming cannot make it read allowed.</summary>
            internal string Closed()
            {
                string name = Name ?? "";
                int d = CodePoints(Lf(Details)), n = CodePoints(name.Length >= FieldCap(NameMax) ? name : name.Trim());
                if (d > DetailsMax) return I18n.TrF("Too long: {0} of {1} characters.", d, DetailsMax);
                if (NameShown && n > NameMax) return I18n.TrF("The name is too long: {0} of {1} characters.", n, NameMax);
                return Changed ? null : "";
            }

            /// <summary>One press of Save at `now` (the screen's clock): what
            /// is sent, or null when nothing is (a save in flight, a text over
            /// its limit, nothing changed). The name goes only when it was
            /// changed.</summary>
            internal DetailsSave BeginSave(double now = 0)
            {
                if (InFlight || Closed() != null) return null;
                InFlight = true;
                Good = true;
                SentAt = now;
                Status = I18n.Tr("Saving...");
                _pending = new DetailsSave
                {
                    Details = DetailsChanged ? Lf(Details) : null,
                    Name = NameChanged ? Name.Trim() : null,
                };
                return _pending;
            }

            /// <summary>True for the answer of the save in flight; the answer of
            /// a save this editor gave up on, or of any other, moves nothing.</summary>
            internal bool Takes(DetailsSave sent)
            {
                return InFlight && sent != null && ReferenceEquals(sent, _pending);
            }

            /// <summary>A save without an answer LostSaveSeconds after its own
            /// send: Save opens again and the text stays. True when it gives up
            /// now.</summary>
            internal bool GiveUp(double now)
            {
                if (!InFlight || now - SentAt < LostSaveSeconds) return false;
                InFlight = false;
                _pending = null;
                Good = false;
                Status = I18n.Tr("No answer came. Your text is still here.");
                return true;
            }

            /// <summary>The window's second button. It is the one close that
            /// drops typed text, and then its word says so; with nothing typed,
            /// or with a save in flight (the editor is then kept), it is Close.</summary>
            internal string CancelWord()
            {
                return !InFlight && Changed ? I18n.Tr("Discard changes") : I18n.Tr("Close");
            }

            /// <summary>The server's answer. True when the text is saved (the
            /// list is then read again); a refusal keeps what was typed and
            /// shows the server's word. Only the answer of the save in flight
            /// is taken (Takes).</summary>
            internal bool Answer(bool ok, string resp, DetailsSave sent)
            {
                if (!Takes(sent)) return false;
                InFlight = false;
                _pending = null;
                DetailsAnswer a = ok ? ParseDetailsAnswer(resp) : null;
                Good = a != null && a.Saved;
                if (!Good)
                {
                    Status = ok ? I18n.Tr("The server did not confirm the save. Your text is still here.") : DetailsRefusal(resp);
                    return false;
                }
                Status = I18n.Tr("Saved.");
                if (sent != null && sent.Details != null) { _details0 = a.Details != null ? Lf(a.Details) : sent.Details; Details = _details0; }
                if (sent != null && !string.IsNullOrEmpty(sent.Name) && Blank(a.Name))
                    Status = I18n.Tr("The details are saved. This server does not record a name yet.");
                else if (sent != null && sent.Name != null) { _name0 = sent.Name.Length == 0 ? "" : a.Name.Trim(); Name = _name0; }
                return true;
            }
        }

        internal sealed class DetailsAnswer
        {
            internal bool Saved;
            internal string SteamId, Details, DetailsAt, Name;
        }

        /// <summary>The save's answer {status, steam_id, details, details_at,
        /// display_name}; every key but status may be absent.</summary>
        internal static DetailsAnswer ParseDetailsAnswer(string body)
        {
            var a = new DetailsAnswer();
            Dictionary<string, string> m;
            if (!Object(body, out m)) return a;
            a.Saved = Str(m, "status") == DetailsSaved;
            a.SteamId = Str(m, "steam_id");
            a.Details = Str(m, "details");
            a.DetailsAt = Str(m, "details_at");
            a.Name = Str(m, "display_name");
            return a;
        }

        /// <summary>A save that got no answer stops holding its editor's Save
        /// this long after that editor's own send (seconds).</summary>
        internal const double LostSaveSeconds = 60;

        /// <summary>A saved answer written into a list entry of that ban (the
        /// screen writes the entry its window opened from and the list's
        /// current one), so the next opening shows what was saved, reload or
        /// not: the details and their time when details were sent (whose name
        /// stands beside them comes with the next read of the list), the name
        /// when one was sent and the server shows it, or its clearing. False
        /// when nothing is written.</summary>
        internal static bool ApplySaved(BanEntry e, DetailsSave sent, DetailsAnswer a)
        {
            if (e == null || sent == null || a == null || !a.Saved) return false;
            if (!Blank(a.SteamId) && a.SteamId != e.SteamId) return false;
            bool wrote = false;
            if (sent.Details != null)
            {
                e.Details = a.Details ?? sent.Details;
                e.DetailsAt = a.DetailsAt;
                e.DetailsBy = null;
                wrote = true;
            }
            if (sent.Name != null && (sent.Name.Length == 0 || !Blank(a.Name)))
            {
                e.Name = sent.Name.Length == 0 ? null : a.Name.Trim();
                e.NameKept = sent.Name.Length > 0;
                wrote = true;
            }
            return wrote;
        }

        /// <summary>The Bans page's details editors, one a banned id. A window
        /// closed by Escape, by the page, by another window or by an error
        /// keeps an editor that is changed or has a save in flight (Park);
        /// Details of that ban opened again gives that editor back (Open), so
        /// one ban has one editor and a save in flight keeps Save closed until
        /// its answer or LostSaveSeconds. The window's second button is the
        /// one close that drops typed text (Discard); with a save in flight it
        /// keeps the editor too. When the viewer is no admin any more every
        /// kept editor goes (Clear).</summary>
        internal sealed class DetailsEditors
        {
            private readonly Dictionary<string, DetailsEdit> _kept = new Dictionary<string, DetailsEdit>(StringComparer.Ordinal);

            internal int Kept { get { return _kept.Count; } }

            /// <summary>The editor of this ban at `now` (the screen's clock): the
            /// kept one, saying what holds, else a new one from the entry.</summary>
            internal DetailsEdit Open(BanEntry e, double now)
            {
                if (e == null) return null;
                string id = e.SteamId ?? "";
                DetailsEdit k;
                if (_kept.TryGetValue(id, out k))
                {
                    _kept.Remove(id);
                    if (k.GiveUp(now) || k.InFlight) return k;
                    if (k.Changed)
                    {
                        k.Good = true;
                        k.Status = I18n.Tr("Your unsaved text was kept.");
                        return k;
                    }
                }
                return new DetailsEdit(e);
            }

            /// <summary>A close that is not the second button: the editor is kept
            /// when it is changed or has a save in flight.</summary>
            internal void Park(DetailsEdit d)
            {
                if (d == null) return;
                if (d.InFlight || d.Changed) _kept[d.SteamId] = d;
                else _kept.Remove(d.SteamId);
            }

            /// <summary>The second button: what was typed is dropped. With a save
            /// in flight the editor is kept (closed, not dropped). True when it
            /// is dropped.</summary>
            internal bool Discard(DetailsEdit d)
            {
                if (d == null) return false;
                if (d.InFlight) { _kept[d.SteamId] = d; return false; }
                _kept.Remove(d.SteamId);
                return true;
            }

            internal void Clear() { _kept.Clear(); }
        }

        /// <summary>POST /api/v1/admin/ban/details. details and name are each
        /// left out when they stay; the signature never covers them.</summary>
        internal static string DetailsBody(string adminSteamId, string targetSteamId, DetailsSave save, string sig)
        {
            var sb = new StringBuilder();
            sb.Append("{\"admin_steam_id\":").Append(PlayerReportRules.JsonText(adminSteamId));
            sb.Append(",\"target_steam_id\":").Append(PlayerReportRules.JsonText(targetSteamId));
            if (save.Details != null) sb.Append(",\"details\":").Append(PlayerReportRules.JsonText(save.Details));
            if (save.Name != null) sb.Append(",\"name\":").Append(PlayerReportRules.JsonText(save.Name));
            sb.Append(",\"hmac_signature\":").Append(PlayerReportRules.JsonText(sig)).Append('}');
            return sb.ToString();
        }

        /// <summary>A route this server does not have: 404 or 405 without the
        /// route's own word.</summary>
        internal static bool RouteMissing(string resp)
        {
            int st = StatusOf(resp);
            return st == 405 || (st == 404 && CodeOf(resp) != NoActiveBan);
        }

        internal static string RouteMissingText() { return I18n.Tr("This server does not record this yet."); }

        /// <summary>The characters of a body without a detail that the
        /// refusal line shows.</summary>
        internal const int ServerBodyShown = 200;

        /// <summary>The server's own word for a refusal: its status and its
        /// detail string whole; a body without one as its status and at most
        /// its first ServerBodyShown characters, with "..." after them when it
        /// is longer.</summary>
        internal static string ServerWord(string resp)
        {
            int st = StatusOf(resp);
            string body = resp ?? "";
            int cut = body.IndexOf(": ", StringComparison.Ordinal);
            if (st > 0 && cut >= 0) body = body.Substring(cut + 2);
            string word = CodeOf(resp) ?? FirstCharacters(body.Trim(), ServerBodyShown);
            return st > 0 ? st.ToString(CultureInfo.InvariantCulture) + " " + word : word;
        }

        /// <summary>At most the first `max` characters (code points) of a text,
        /// with "..." after them when the text is longer.</summary>
        internal static string FirstCharacters(string s, int max)
        {
            if (string.IsNullOrEmpty(s) || CodePoints(s) <= max) return s ?? "";
            int i = 0;
            for (int n = 0; n < max && i < s.Length; n++)
                i += char.IsHighSurrogate(s[i]) && i + 1 < s.Length && char.IsLowSurrogate(s[i + 1]) ? 2 : 1;
            return s.Substring(0, i) + "...";
        }

        internal static string DetailsRefusal(string resp)
        {
            if (RouteMissing(resp)) return RouteMissingText();
            if (StatusOf(resp) == 0) return I18n.Tr("The server did not answer. Your text is still here.");
            return I18n.TrF("The server refused: {0}", ServerWord(resp));
        }

        // ── the links window ────────────────────────────────────────────────

        internal sealed class BanRegion
        {
            internal string Region, ConnClass, FirstAt, LastAt;
        }

        internal sealed class BanLink
        {
            internal string SteamId, Name, How, LastDay;
            internal long? Days, Others;
        }

        internal sealed class BanLinks
        {
            internal bool Parsed;
            /// <summary>"on", "off", or null when the answer does not say.</summary>
            internal string Recording;
            internal readonly List<BanRegion> Regions = new List<BanRegion>();
            internal readonly List<BanLink> Links = new List<BanLink>();
            internal long? Total;
        }

        internal static BanLinks ParseBanLinks(string body)
        {
            var a = new BanLinks();
            Dictionary<string, string> m, x;
            List<string> items;
            string raw;
            if (!Object(body, out m)) return a;
            a.Parsed = m.ContainsKey("regions") || m.ContainsKey("links");
            a.Recording = Str(m, "recording");
            a.Total = Long(m, "links_total");
            if (m.TryGetValue("regions", out raw) && ServerTextRules.Elements(raw, out items))
                foreach (string it in items)
                    if (ServerTextRules.Members(it, out x))
                        a.Regions.Add(new BanRegion
                        {
                            Region = Str(x, "region"),
                            ConnClass = Str(x, "conn_class"),
                            FirstAt = Str(x, "first_at"),
                            LastAt = Str(x, "last_at"),
                        });
            if (m.TryGetValue("links", out raw) && ServerTextRules.Elements(raw, out items))
                foreach (string it in items)
                    if (ServerTextRules.Members(it, out x))
                        a.Links.Add(new BanLink
                        {
                            SteamId = Str(x, "linked_steam_id") ?? "",
                            Name = Str(x, "linked_name"),
                            How = Str(x, "how"),
                            LastDay = Str(x, "last_day"),
                            Days = Long(x, "days"),
                            Others = Long(x, "others"),
                        });
            return a;
        }

        internal static string LinkNote()
        {
            return I18n.Tr("A link is a hint, not proof: people in one house, school or VPN share an address.");
        }

        /// <summary>The connection type in plain words; a word this client
        /// does not know is shown as the server sent it.</summary>
        internal static string ConnText(string connClass, Func<string, string> flat)
        {
            switch (connClass ?? "")
            {
                case "none": return I18n.Tr("ordinary connection");
                case "lan": return I18n.Tr("local network");
                case "hosting": return I18n.Tr("hosting provider");
                case "vpn": return I18n.Tr("VPN");
                case "relay": return I18n.Tr("relay service");
                case "tor": return I18n.Tr("Tor network");
                case "":
                case "unknown": return I18n.Tr("connection type not known");
                default: return flat(connClass);
            }
        }

        /// <summary>How two accounts are linked: five words (ADD2, 1); another
        /// word is shown as the server sent it.</summary>
        internal static string HowText(string how, Func<string, string> flat)
        {
            switch (how ?? "")
            {
                case HowAddress: return I18n.Tr("same internet address");
                case HowBlock: return I18n.Tr("same network");
                case HowShared: return I18n.Tr("both borrow the same copy of the game");
                case HowLender: return I18n.Tr("lends its copy of the game to the banned account");
                case HowBorrower: return I18n.Tr("borrows the banned account's copy of the game");
                case "": return I18n.Tr("how it is linked is not known");
                default: return flat(how);
            }
        }

        internal static string RegionRowText(BanRegion g, Func<string, string> flat, Func<string, string> date)
        {
            // F11 (CLIENT-FOLD-4-FIX1): one template per form; the connection word and the days
            // stand in its places. M9 (CLIENT-FOLD-4-FIX2): a known region with no day is the
            // template "{0} - {1}" too.
            string conn = ConnText(g.ConnClass, flat);
            string first = Blank(g.FirstAt) ? "" : date(g.FirstAt);
            string last = Blank(g.LastAt) ? "" : date(g.LastAt);
            int f = (first.Length > 0 ? 1 : 0) + (last.Length > 0 ? 2 : 0);
            if (Blank(g.Region))
            {
                switch (f)
                {
                    case 1: return I18n.TrF("region not known - {0}, first seen {1}", conn, first);
                    case 2: return I18n.TrF("region not known - {0}, last seen {1}", conn, last);
                    case 3: return I18n.TrF("region not known - {0}, first seen {1}, last seen {2}", conn, first, last);
                    default: return I18n.TrF("region not known - {0}", conn);
                }
            }
            string region = flat(g.Region);
            switch (f)
            {
                case 1: return I18n.TrF("{0} - {1}, first seen {2}", region, conn, first);
                case 2: return I18n.TrF("{0} - {1}, last seen {2}", region, conn, last);
                case 3: return I18n.TrF("{0} - {1}, first seen {2}, last seen {3}", region, conn, first, last);
                default: return I18n.TrCF("ban region row", "{0} - {1}", region, conn);
            }
        }

        internal static string LinkName(BanLink l, Func<string, string> flat)
        {
            return Blank(l.Name) || l.Name.Trim() == l.SteamId ? I18n.Tr("name not known") : flat(l.Name);
        }

        /// <summary>How, on how many days, the last day, and who else was on
        /// the same line; a part the answer does not hold is left out (days is
        /// null for the three family words, ADD2, 2: no number is shown).</summary>
        internal static string LinkRowText(BanLink l, Func<string, string> flat, Func<string, string> date)
        {
            // F11 (CLIENT-FOLD-4-FIX1): one template per form: the days (none, one, several), a last
            // day or none, and the other accounts (not sent, none, one, several).
            string how = HowText(l.How, flat);
            string last = Blank(l.LastDay) ? "" : date(l.LastDay);
            int d = !l.Days.HasValue ? 0 : l.Days.Value == 1 ? 1 : 2;
            int o = !l.Others.HasValue ? 0 : l.Others.Value <= 0 ? 1 : l.Others.Value == 1 ? 2 : 3;
            switch (d * 8 + (last.Length > 0 ? 4 : 0) + o)
            {
                case 1: return I18n.TrF("{0}, used by no other account", how);
                case 2: return I18n.TrF("{0}, also used by one other account", how);
                case 3: return I18n.TrF("{0}, also used by {1} other accounts", how, l.Others.Value);
                case 4: return I18n.TrF("{0}, last on {1}", how, last);
                case 5: return I18n.TrF("{0}, last on {1}, used by no other account", how, last);
                case 6: return I18n.TrF("{0}, last on {1}, also used by one other account", how, last);
                case 7: return I18n.TrF("{0}, last on {1}, also used by {2} other accounts", how, last, l.Others.Value);
                case 8: return I18n.TrF("{0}, on one day", how);
                case 9: return I18n.TrF("{0}, on one day, used by no other account", how);
                case 10: return I18n.TrF("{0}, on one day, also used by one other account", how);
                case 11: return I18n.TrF("{0}, on one day, also used by {1} other accounts", how, l.Others.Value);
                case 12: return I18n.TrF("{0}, on one day, last on {1}", how, last);
                case 13: return I18n.TrF("{0}, on one day, last on {1}, used by no other account", how, last);
                case 14: return I18n.TrF("{0}, on one day, last on {1}, also used by one other account", how, last);
                case 15: return I18n.TrF("{0}, on one day, last on {1}, also used by {2} other accounts", how, last, l.Others.Value);
                case 16: return I18n.TrF("{0}, on {1} days", how, l.Days.Value);
                case 17: return I18n.TrF("{0}, on {1} days, used by no other account", how, l.Days.Value);
                case 18: return I18n.TrF("{0}, on {1} days, also used by one other account", how, l.Days.Value);
                case 19: return I18n.TrF("{0}, on {1} days, also used by {2} other accounts", how, l.Days.Value, l.Others.Value);
                case 20: return I18n.TrF("{0}, on {1} days, last on {2}", how, l.Days.Value, last);
                case 21: return I18n.TrF("{0}, on {1} days, last on {2}, used by no other account", how, l.Days.Value, last);
                case 22: return I18n.TrF("{0}, on {1} days, last on {2}, also used by one other account", how, l.Days.Value, last);
                case 23: return I18n.TrF("{0}, on {1} days, last on {2}, also used by {3} other accounts", how, l.Days.Value, last, l.Others.Value);
                default: return how;
            }
        }

        /// <summary>The line under an empty part of the window: "none so far"
        /// when the server records, else that it does not.</summary>
        internal static string EmptyLinksText(BanLinks a)
        {
            return a != null && a.Recording == RecordingOff ? RouteMissingText() : NoneSoFar();
        }

        /// <summary>The line above the links when recording is off and
        /// something recorded earlier is listed; "" otherwise.</summary>
        internal static string RecordingOffLine(BanLinks a)
        {
            return a != null && a.Recording == RecordingOff && (a.Regions.Count > 0 || a.Links.Count > 0)
                ? I18n.Tr("Recording is off on this server now; what is listed was recorded before.") : "";
        }

        /// <summary>links_total counts the rows before the server's cut to 50,
        /// and an account may stand in more than one row (ADD2, 3): "entries"
        /// here, "accounts" beside the list's own number.</summary>
        internal static string LinksCountText(BanLinks a)
        {
            if (a == null || !a.Total.HasValue || a.Total.Value <= 0) return "";
            return a.Total.Value > a.Links.Count
                 ? I18n.TrF("{0} of {1} entries are listed.", a.Links.Count, a.Total.Value)
                 : I18n.TrF("Entries: {0}", a.Total.Value);
        }

        /// <summary>The credit under the regions: only where a region is
        /// drawn.</summary>
        internal static string RegionCreditLine(BanLinks a)
        {
            if (a == null) return "";
            foreach (BanRegion g in a.Regions) if (!Blank(g.Region)) return RegionCredit;
            return "";
        }

        /// <summary>The credit on the Banned sub-tab: once, whenever at least
        /// one row of the list draws a region (RegionText shows the region
        /// itself only when it is not blank).</summary>
        internal static string ListCreditLine(IEnumerable<BanEntry> list)
        {
            if (list == null) return "";
            foreach (BanEntry e in list) if (e != null && !Blank(e.Region)) return RegionCredit;
            return "";
        }

        // ── the list's read (the look of 2026-11-24, L3) ────────────────────

        /// <summary>The Banned tab's heading (F7 of CLIENT-FOLD-4-FIX1): the
        /// caption every admin list carries, AdminPageRules.ListHead. A list
        /// never read has no number; a read list has its number; a list whose
        /// newest read failed after a good one has no number, and the rows of
        /// the good read stand below with its time, `when`.</summary>
        internal static string BansHead(bool read, bool failed, bool underWay, int count, string when)
        {
            return AdminPageRules.ListHead(I18n.Tr("Banned Players"), AdminPageRules.Says(read, failed, underWay, count),
                                           count, I18n.Tr("none"), when);
        }

        /// <summary>The line under the heading: the list is being read, was
        /// read (at its time), or could not be read (with the time of the
        /// list still shown, when one is). `readAt` is the time of the list
        /// shown, "" when no list was read.</summary>
        internal static string ListReadText(bool reading, bool failed, string readAt)
        {
            bool shown = !string.IsNullOrEmpty(readAt);
            if (reading)
                return shown ? I18n.TrF("Reading the list again. The list shown was read at {0}.", readAt) : I18n.Tr("Reading the list...");
            if (failed)
                return shown ? I18n.TrF("The list could not be read. The list shown was read at {0}.", readAt) : I18n.Tr("The list could not be read.");
            return shown ? I18n.TrF("Read at {0}.", readAt) : I18n.Tr("The list was not read yet.");
        }

        internal static string LinksRefusal(string resp)
        {
            if (RouteMissing(resp)) return RouteMissingText();
            if (StatusOf(resp) == 0) return I18n.Tr("The server did not answer.");
            return I18n.TrF("The server refused: {0}", ServerWord(resp));
        }

        // ── the banned player's own screens ─────────────────────────────────

        internal static string DeletionLine()
        {
            return I18n.Tr("Deleting your data opens again when the ban has ended.");
        }
    }
}

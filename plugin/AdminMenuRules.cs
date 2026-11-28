using System;
using System.Collections.Generic;

namespace CompetitiveRounds
{
    /// <summary>Ask 15: the admin menu's layout rules, Unity-free so the client
    /// harness can run them over every locale. What a button is for (its kind),
    /// where it sits (its group and page), who sees it, how wide its label makes
    /// it and how a group's buttons pack into rows are all decided here; NativeUI
    /// only draws the answer; the ask 15 design note states each rule.</summary>
    internal static partial class AdminMenuRules
    {
        /// <summary>What a click does. Colour follows the kind, never the thing
        /// (design section 4): a launcher opens a view, picker or prompt and
        /// commits nothing; a verdict commits in place after its confirm.</summary>
        internal enum Kind { Nav, Launcher, Positive, Negative }

        /// <summary>The colour slot a button wears; NativeUI maps each to one
        /// constant. Exactly four slots are button colours (Launcher, Positive,
        /// Negative, Disabled); Nav and NavActive are the sub-tabs'.</summary>
        internal enum Tone { Nav, NavActive, Launcher, Positive, Negative, Disabled }

        internal enum Group { Chat, Accounts, Server, Queues }   // Accounts holds the launchers that act on a player's account or role (Grant Achievement and Ban on the Players page, the artist and translator roles on the Server page); no caption draws a group's name since the pages replaced the captions; the kept-view census counts a member access named Players as a room-player consumer
        /// <summary>The one row of sub-tabs, in display order.</summary>
        internal enum Page { Overview, Players, Bans, Chat, Reviews, Log, Server }

        /// <summary>How an admin reaches what a launcher does: by its button, by
        /// the rows of a list in its page (each row holds the act), or by the
        /// page itself. A moderator who sees a launcher always has the button.</summary>
        internal enum Form { Button, List, PageItself }

        internal sealed class Launcher
        {
            internal readonly string Id;      // the GameObject name, unchanged from main
            internal readonly string Label;   // the I18n key, as CreateButton translates it
            internal readonly Group Group;
            internal readonly bool ModeratorVisible;
            internal readonly Page Page;
            internal readonly Form Form;
            internal readonly bool Destructive;   // takes something away: red, at the end of its row, and the flow behind it asks once
            internal Launcher(string id, string label, Group group, bool moderatorVisible, Page page, Form form = Form.Button, bool destructive = false)
            { Id = id; Label = label; Group = group; ModeratorVisible = moderatorVisible; Page = page; Form = form; Destructive = destructive; }
        }

        internal sealed class Verdict
        {
            internal readonly string Label;
            internal readonly Kind Kind;
            internal Verdict(string label, Kind kind) { Label = label; Kind = kind; }
        }

        // ---- geometry -----------------------------------------------------

        /// <summary>The Admin panel's row budget. At the 1920-unit canvas a row is 1828 units wide (the content
        /// rect's 30+30 inset, its 8+8 padding and the panel's 8+8); the rule packs into 1812 and keeps 16 as headroom.</summary>
        internal const int ContentWidth = 1812;
        internal const int RowSpacing = 8;
        internal const int LauncherPt = 13;
        internal const int VerdictPt = 12;     // the size DRAWN: the row builders ask for 11 pt and UIFactory.CreateText raises any size below 12 to 12
        internal const int LauncherFloor = 90;
        internal const int VerdictFloor = 70;
        internal const int HPad = 10;          // each side, inside the button
        internal const int VerdictColumnPad = 4;
        /// <summary>The seven sub-tabs of one row: 7 x 252 and six gaps of 6 are 1800, inside the budget.</summary>
        internal const int PageTabWidth = 252;
        internal const int PageTabSpacing = 6;
        internal const int PageTabPt = 14;

        /// <summary>A sub-tab's words: its label, and the number of what waits
        /// there when something does.</summary>
        internal static string TabLabel(string label, int? waiting)
        {
            if (!waiting.HasValue || waiting.Value <= 0) return label;
            return label + " (" + (waiting.Value > 999 ? "999+" : waiting.Value.ToString(System.Globalization.CultureInfo.InvariantCulture)) + ")";
        }

        /// <summary>A page label fits its fixed tab when its text and padding do.</summary>
        internal static bool PageLabelFits(string label) { return TextWidth(label, PageTabPt) + 2 * HPad <= PageTabWidth; }

        /// <summary>The launcher of a set whose translated label is widest, for the
        /// harness to name per locale and page; null for an empty set.</summary>
        internal static string WidestLabel(IList<string> labels, int pt, out double width)
        {
            width = 0; string best = null;
            if (labels == null) return null;
            for (int i = 0; i < labels.Count; i++)
            {
                double w = TextWidth(labels[i], pt);
                if (best == null || w > width) { best = labels[i]; width = w; }
            }
            return best;
        }

        /// <summary>A glyph's advance at 13 pt for the BOLD face, which every text
        /// this mod draws defaults to: the code's own ~8 px average for Gravity at
        /// that size plus headroom; Cyrillic wider, periods and spaces narrower.
        /// Scaled linearly for other sizes. A rule of thumb, not font metrics:
        /// the in-game check in every locale is the proof.</summary>
        internal static double Advance(char c, int pt)
        {
            double at13;
            if (c == '.' || c == ' ') at13 = 4.5;
            else if (c >= 'Ѐ' && c <= 'ӿ') at13 = 9.5;
            else at13 = 8.5;
            return at13 * pt / 13.0;
        }

        internal static double TextWidth(string label, int pt)
        {
            if (string.IsNullOrEmpty(label)) return 0;
            double w = 0;
            for (int i = 0; i < label.Length; i++) w += Advance(label[i], pt);
            return w;
        }

        /// <summary>The width a label needs: its text plus the padding, rounded up
        /// to 5 px, never below the floor.</summary>
        internal static int ButtonWidth(string label, int pt, int floor)
        {
            double need = TextWidth(label, pt) + 2 * HPad;
            int w = (int)Math.Ceiling(need / 5.0) * 5;
            return w < floor ? floor : w;
        }

        internal static int LauncherWidth(string label) { return ButtonWidth(label, LauncherPt, LauncherFloor); }
        internal static int VerdictWidth(string label) { return ButtonWidth(label, VerdictPt, VerdictFloor); }

        /// <summary>Verdicts that sit together share the widest of their widths,
        /// so a stacked or side-by-side pair stays even.</summary>
        internal static int SharedVerdictWidth(IList<string> labels)
        {
            int w = VerdictFloor;
            if (labels == null) return w;
            for (int i = 0; i < labels.Count; i++) { int v = VerdictWidth(labels[i]); if (v > w) w = v; }
            return w;
        }

        /// <summary>Greedy left-to-right packing: a button goes on the current row
        /// while the row, with the spacing, stays within the budget; otherwise it
        /// starts the next row. Returns each button's row index. A button wider
        /// than the budget gets a row of its own and Fits() reports it.</summary>
        internal static int[] PackRows(IList<int> widths, int spacing, int budget)
        {
            var rows = new int[widths == null ? 0 : widths.Count];
            int row = 0, used = 0;
            for (int i = 0; i < rows.Length; i++)
            {
                int w = widths[i];
                if (used > 0 && used + spacing + w > budget) { row++; used = 0; }
                used = used == 0 ? w : used + spacing + w;
                rows[i] = row;
            }
            return rows;
        }

        internal static int RowCount(int[] rows) { return rows == null || rows.Length == 0 ? 0 : rows[rows.Length - 1] + 1; }

        internal static int WidestRow(IList<int> widths, int[] rows, int spacing)
        {
            int best = 0, used = 0, cur = -1;
            for (int i = 0; i < rows.Length; i++)
            {
                if (rows[i] != cur) { cur = rows[i]; used = widths[i]; }
                else used += spacing + widths[i];
                if (used > best) best = used;
            }
            return best;
        }

        internal static bool Fits(IList<int> widths, int spacing, int budget)
        {
            return WidestRow(widths, PackRows(widths, spacing, budget), spacing) <= budget;
        }

        // ---- the table --------------------------------------------------------

        /// <summary>Every launcher, in display order within its page; each stands
        /// on exactly one page. Ids and the calls behind them are main's. The six
        /// buttons of header rows (HeaderLaunchers: Reverse Series, Find and Unban,
        /// Find Player, and the Log page's Clear filters, Newer and Older) are not here.</summary>
        internal static readonly Launcher[] Launchers = new[]
        {
            new Launcher("AMuteNew",  "Mute Player...",            Group.Chat,     true,  Page.Chat),
            new Launcher("AMuteMsg",  "Mute From Message...",      Group.Chat,     true,  Page.Chat),
            new Launcher("AMutes",    "Unmute Player...",          Group.Chat,     true,  Page.Chat, Form.List),
            new Launcher("AChatDel",  "Delete Chat Message...",    Group.Chat,     true,  Page.Chat, destructive: true),
            new Launcher("ALockdown", "Chat Lockdown...",          Group.Chat,     false, Page.Chat, destructive: true),
            new Launcher("AGrant",    "Grant Achievement...",      Group.Accounts, false, Page.Players),
            new Launcher("ABan",      "Ban Steam ID...",           Group.Accounts, false, Page.Players, destructive: true),
            new Launcher("ABugRpt",   "Bug Reports...",            Group.Queues,   false, Page.Reviews),
            new Launcher("APlrRpt",   "Player Reports...",         Group.Queues,   false, Page.Reviews),
            new Launcher("ACosR",     "Cosmetic Reviews...",       Group.Queues,   false, Page.Reviews),
            new Launcher("ACosQ",     "Approved Update Queue...",  Group.Queues,   false, Page.Reviews),
            new Launcher("AActions",  "Action Log...",             Group.Server,   false, Page.Log, Form.PageItself),
            new Launcher("AAlertNew", "Server Alert...",           Group.Server,   false, Page.Server),
            new Launcher("AAlertEnd", "End Alert...",              Group.Server,   false, Page.Server, Form.List),
            new Launcher("AAdmins",   "Admin Roster...",           Group.Server,   false, Page.Server, Form.List),
            new Launcher("AArtG",     "Grant Artist...",           Group.Accounts, false, Page.Server),
            new Launcher("AArtR",     "Revoke Artist...",          Group.Accounts, false, Page.Server, destructive: true),
            new Launcher("ATrG",      "Grant Translator...",       Group.Accounts, false, Page.Server),
            new Launcher("ATrR",      "Revoke Translator...",      Group.Accounts, false, Page.Server, destructive: true),
        };

        /// <summary>The header-row launchers: the same kind and width rule, placed
        /// by their headers rather than packed.</summary>
        internal static readonly string[] HeaderLaunchers = { "Reverse Series...", "Find and Unban...", "Find Player...", "Clear filters", "Newer", "Older" };

        /// <summary>The per-row verdict buttons and their kinds.</summary>
        internal static readonly Verdict[] Verdicts = new[]
        {
            new Verdict("Accept",  Kind.Positive),
            new Verdict("Discard", Kind.Negative),
            new Verdict("Details", Kind.Launcher),
            new Verdict("Unban",   Kind.Positive),
            new Verdict("Win T1",  Kind.Positive),
            new Verdict("Win T2",  Kind.Positive),
            new Verdict("Void Series", Kind.Negative),
            new Verdict("Reverse", Kind.Negative),
            new Verdict("Unmute",  Kind.Positive),
            new Verdict("End alert", Kind.Negative),
        };

        internal static readonly string[] QuarantineVerdicts = { "Accept", "Discard" };
        internal static readonly string[] SeriesVerdicts = { "Win T1", "Win T2", "Void Series", "Reverse" };

        internal static readonly string[] PageLabels = { "Overview", "Players", "Bans", "Chat", "Reviews", "Log", "Server" };
        internal const int PageCount = 7;

        // ---- who sees what ----------------------------------------------------

        /// <summary>A launcher is visible to an admin always and to a moderator
        /// only when the table says so: the moderator's set is main's four chat
        /// buttons, unchanged.</summary>
        internal static bool Visible(Launcher l, bool isAdmin) { return isAdmin || l.ModeratorVisible; }

        /// <summary>A chat moderator who is no admin has Chat alone; an admin has
        /// the seven pages.</summary>
        internal static bool PageVisible(Page p, bool isAdmin) { return isAdmin || p == Page.Chat; }

        internal static int VisiblePages(bool isAdmin)
        {
            int n = 0;
            for (int p = 0; p < PageCount; p++) if (PageVisible((Page)p, isAdmin)) n++;
            return n;
        }

        /// <summary>The row of sub-tabs shows only when there is a choice.</summary>
        internal static bool PageBarShown(bool isAdmin) { return VisiblePages(isAdmin) >= 2; }

        /// <summary>M7 (CLIENT-FOLD-4-FIX2): whether an opening asks the reads of its page.
        /// Only the last ask is remembered: within one opening of the overlay (`open`, its
        /// page generation) the paths that reach the same page again in a row (the build,
        /// the tab, the sub-tab, the rebuild after a change of language) ask its reads once;
        /// a move to another page and back asks again (A, B, A reads A twice), and a press
        /// of Refresh always asks.
        /// `askedOpen` and `askedPage` are the opening and page of the last ask.</summary>
        internal static bool AskOnOpen(bool press, int askedOpen, int askedPage, int open, int page)
        {
            return press || askedOpen != open || askedPage != page;
        }

        /// <summary>The page a role may be on: a moderator is always on Chat, an
        /// admin on the page asked for, or on the Overview for a number that is no
        /// page. The wish is kept apart by the caller, so a role that resolves
        /// late still lands on the page asked for.</summary>
        internal static Page ClampPage(int page, bool isAdmin)
        {
            if (!isAdmin) return Page.Chat;
            return page >= 0 && page < PageCount ? (Page)page : Page.Overview;
        }

        /// <summary>A launcher's button stands in its page for this role: never
        /// one its role does not see, and for an admin only when the button is
        /// its form (a list's rows or the page itself do its work otherwise).</summary>
        internal static bool HasButton(Launcher l, bool isAdmin)
        {
            return Visible(l, isAdmin) && (l.Form == Form.Button || !isAdmin);
        }

        /// <summary>The buttons of a page for a role, in the table's order.</summary>
        internal static Launcher[] PageButtons(Page p, bool isAdmin)
        {
            var list = new List<Launcher>();
            for (int i = 0; i < Launchers.Length; i++)
                if (Launchers[i].Page == p && HasButton(Launchers[i], isAdmin)) list.Add(Launchers[i]);
            return list.ToArray();
        }

        /// <summary>The table row NativeUI builds a button from, by the GameObject
        /// id main gave it; null for an id the table does not know.</summary>
        internal static Launcher LauncherById(string id)
        {
            for (int i = 0; i < Launchers.Length; i++) if (Launchers[i].Id == id) return Launchers[i];
            return null;
        }

        // ---- colour -----------------------------------------------------------

        /// <summary>Kind and state to colour slot: the shop's rule (one hue per
        /// kind, a state recolours it) applied to the admin menu.</summary>
        internal static Tone ToneFor(Kind kind, bool enabled)
        {
            if (!enabled) return Tone.Disabled;
            switch (kind)
            {
                case Kind.Positive: return Tone.Positive;
                case Kind.Negative: return Tone.Negative;
                case Kind.Nav: return Tone.Nav;
                default: return Tone.Launcher;
            }
        }

        internal static Tone ToneOf(Launcher l) { return l.Destructive ? Tone.Negative : Tone.Launcher; }

        internal static Tone NavTone(bool active) { return active ? Tone.NavActive : Tone.Nav; }

        internal static Kind KindOfVerdict(string label)
        {
            for (int i = 0; i < Verdicts.Length; i++) if (Verdicts[i].Label == label) return Verdicts[i].Kind;
            return Kind.Launcher;
        }
    }
}

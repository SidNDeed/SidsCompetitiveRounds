using System;
using System.Collections.Generic;
using System.Globalization;
using System.Text;

namespace CompetitiveRounds
{
    /// <summary>Ask 15: the admin menu's layout rules executed by the client
    /// harness as suite "adminmenu". Every case prints its measurement in got=,
    /// so a wrong width, a row over budget, a missing translation or a wrong
    /// colour slot is red by its value, not only by PASS/FAIL. The catalogues
    /// come from I18nCatalogues.cs through the harness's I18n stub, so the width
    /// and packing cases run over English and the four locales.</summary>
    internal static partial class AdminMenuRules
    {
        internal sealed class SelfTestResult
        {
            internal int Passed;
            internal int Failed;
            internal readonly StringBuilder Report = new StringBuilder();
        }

        private static readonly string[] Locales = { "en", "es", "ru", "uk", "sv" };

        /// <summary>Translations that legitimately equal the English key.</summary>
        private static bool SameAsEnglishAllowed(string locale, string key)
        {
            return (locale == "es" && key == "Chat") || (locale == "sv" && key == "Server");
        }

        internal static SelfTestResult SelfTest()
        {
            var r = new SelfTestResult();
            I18nCatalogues.Install();
            string savedLocale = I18n.HarnessLocale;
            try
            {
                I18n.HarnessLocale = "en";

                // 1. Advances: the rule of thumb and its scaling.
                string adv = F(Advance('A', 13)) + "," + F(Advance('Ж', 13)) + "," + F(Advance('.', 13)) + "," + F(Advance(' ', 13)) + "," + F(Advance('A', 11));
                Check(r, "width: a Latin glyph is 8.5 px at 13 pt, Cyrillic 9.5, a period or space 4.5, and 11 pt scales by 11/13",
                    adv == "8.5,9.5,4.5,4.5,7.19", adv);

                // 2. Button widths: text plus 2 x 10 px padding, rounded up to 5, floored.
                string widths = LauncherWidth("Refresh") + "," + LauncherWidth("Ban Steam ID...") + "," + LauncherWidth("Delete Chat Message...") + "," + VerdictWidth("Accept") + "," + VerdictWidth("Discard") + "," + VerdictWidth("Отклонить");
                Check(r, "width: Refresh floors at 90, Ban Steam ID... is 130, Delete Chat Message... 190; at the 12 pt a verdict is drawn at, Accept is 70, Discard 75, a nine-letter Cyrillic verdict 100",
                    widths == "90,130,190,70,75,100", widths);

                // 3. Shared verdict widths: the widest of the set, never below the floor.
                string shared = SharedVerdictWidth(new[] { "Accept", "Discard" }) + "," + SharedVerdictWidth(new[] { "Void" }) + "," + SharedVerdictWidth(new string[0]);
                Check(r, "width: verdicts that sit together share the widest width (Accept+Discard 75), a lone short one floors at 70, an empty set floors at 70",
                    shared == "75,70,70", shared);

                // 4. Packing: the budget boundary, inclusive.
                string pack = Rows(PackRows(new[] { 600, 600, 600, 100 }, 8, 1812)) + "|" + Rows(PackRows(new[] { 900, 904 }, 8, 1812)) + "|" + Rows(PackRows(new[] { 900, 905 }, 8, 1812)) + "|" + Rows(PackRows(new int[0], 8, 1812));
                Check(r, "pack: 600+8+600+8+600 overruns 1812 so the third starts row 2; 900+8+904 is exactly 1812 and stays; 900+8+905 wraps; an empty set has no rows",
                    pack == "0,0,1,1|0,0|0,1|", pack);

                // 5. Widest row and Fits.
                int[] w5 = { 600, 600, 600, 100 };
                string fit = WidestRow(w5, PackRows(w5, 8, 1812), 8) + "," + RowCount(PackRows(w5, 8, 1812)) + "," + Fits(w5, 8, 1812) + "," + Fits(new[] { 2000 }, 8, 1812) + "," + WidestRow(new[] { 2000 }, PackRows(new[] { 2000 }, 8, 1812), 8);
                Check(r, "pack: the widest packed row is 1208 over 2 rows and fits; a 2000 px button has its own row, is 2000 wide and does not fit",
                    fit == "1208,2,True,False,2000", fit);

                // 6. The table: ids are main's, each id once, labels end in the launcher's ellipsis.
                var ids = new HashSet<string>(StringComparer.Ordinal);
                bool dupId = false, badEllipsis = false;
                for (int i = 0; i < Launchers.Length; i++)
                {
                    if (!ids.Add(Launchers[i].Id)) dupId = true;
                    if (!Launchers[i].Label.EndsWith("...", StringComparison.Ordinal)) badEllipsis = true;
                }
                Check(r, "table: 19 launchers with distinct ids and every label ending in ..., plus 6 header launchers and 10 verdicts",
                    Launchers.Length == 19 && !dupId && !badEllipsis && HeaderLaunchers.Length == 6 && Verdicts.Length == 10,
                    "launchers=" + Launchers.Length + " dupId=" + dupId + " badEllipsis=" + badEllipsis + " header=" + HeaderLaunchers.Length + " verdicts=" + Verdicts.Length);

                // 6b. The lookup NativeUI builds from: a launcher by its id.
                var byId = LauncherById("AMutes");
                string lookups = (byId == null ? "null" : byId.Label) + "," + (LauncherById("nope") == null);
                Check(r, "table: AMutes looks up to Unmute Player... and an unknown id to null", lookups == "Unmute Player...,True", lookups);

                // 7. The seven pages in display order, and every launcher of main's on
                // exactly one of them, in one form.
                Check(r, "layout: one row of seven sub-tabs", string.Join(",", PageLabels) == "Overview,Players,Bans,Chat,Reviews,Log,Server" && PageCount == PageLabels.Length && Enum.GetValues(typeof(Page)).Length == PageCount,
                    string.Join(",", PageLabels));
                var where = new StringBuilder();
                foreach (Page p in Enum.GetValues(typeof(Page)))
                {
                    where.Append(p).Append(':');
                    for (int i = 0; i < Launchers.Length; i++)
                        if (Launchers[i].Page == p) where.Append(Launchers[i].Id).Append(Launchers[i].Form == Form.Button ? "" : Launchers[i].Form == Form.List ? "[list]" : "[page]").Append(Launchers[i].Destructive ? "! " : " ");
                    where.Append('|');
                }
                Check(r, "layout: every launcher stands on exactly one page (a list's rows hold Unmute, End and the roster's records; the Log page is the action log); ! takes something away",
                    where.ToString() == "Overview:|Players:AGrant ABan! |Bans:|Chat:AMuteNew AMuteMsg AMutes[list] AChatDel! ALockdown! |Reviews:ABugRpt APlrRpt ACosR ACosQ |Log:AActions[page] |Server:AAlertNew AAlertEnd[list] AAdmins[list] AArtG AArtR! ATrG ATrR! |",
                    where.ToString());
                string main = "AMuteNew AMuteMsg AChatDel AMutes ALockdown ABan AGrant AArtG AArtR ATrG ATrR AAlertNew AAlertEnd AAdmins AActions ABugRpt APlrRpt ACosR ACosQ";
                var missing0 = new StringBuilder();
                foreach (var id in main.Split(' ')) if (LauncherById(id) == null) missing0.Append(id).Append(' ');
                Check(r, "layout: every launcher of the menu before this one is in the table", missing0.Length == 0, missing0.Length == 0 ? main.Split(' ').Length + " ids" : missing0.ToString());

                // 8. Who sees what: a moderator keeps main's four chat buttons and no bar.
                string modChat = Labels(PageButtons(Page.Chat, false));
                int modOthers = 0;
                foreach (Page p in Enum.GetValues(typeof(Page))) if (p != Page.Chat) modOthers += PageButtons(p, false).Length;
                Check(r, "scope: a moderator sees Mute Player, Mute From Message, Unmute Player and Delete Chat Message, nothing else, one page and no row of sub-tabs; an admin sees seven",
                    modChat == "Mute Player...;Mute From Message...;Unmute Player...;Delete Chat Message..." && modOthers == 0
                    && VisiblePages(false) == 1 && !PageBarShown(false) && VisiblePages(true) == 7 && PageBarShown(true)
                    && PageVisible(Page.Chat, false) && !PageVisible(Page.Overview, false) && !PageVisible(Page.Server, false),
                    "moderator=" + modChat + " others=" + modOthers + " pages=" + VisiblePages(false) + "/" + VisiblePages(true) + " bar=" + PageBarShown(false) + "/" + PageBarShown(true));
                string admChat = Labels(PageButtons(Page.Chat, true)) + "|" + Labels(PageButtons(Page.Server, true)) + "|" + Labels(PageButtons(Page.Log, true)) + "|" + Labels(PageButtons(Page.Players, true));
                Check(r, "scope: an admin has the mute list, the alerts and the roster as lists, so no button opens them a second time; what takes something away stands last",
                    admChat == "Mute Player...;Mute From Message...;Delete Chat Message...;Chat Lockdown...|Server Alert...;Grant Artist...;Revoke Artist...;Grant Translator...;Revoke Translator...||Grant Achievement...;Ban Steam ID...", admChat);
                string clamp = ClampPage(1, false) + "," + ClampPage(6, false) + "," + ClampPage(0, true) + "," + ClampPage(5, true) + "," + ClampPage(7, true) + "," + ClampPage(-1, true);
                Check(r, "scope: a moderator is always on Chat; an admin keeps the page asked for, and a number that is no page is the Overview",
                    clamp == "Chat,Chat,Overview,Log,Overview,Overview", clamp);
                string tab = TabLabel("Reviews", 7) + "," + TabLabel("Reviews", 0) + "," + TabLabel("Reviews", null) + "," + TabLabel("Reviews", 1000) + "," + TabLabel("Reviews", 999) + "," + TabLabel("Reviews", -3);
                Check(r, "layout: a sub-tab carries the number of what waits, none for 0 or unknown, 999+ past 999", tab == "Reviews (7),Reviews,Reviews,Reviews (999+),Reviews (999),Reviews", tab);

                // 9. Colour slots: kind and state, four button colours.
                string tones = ToneFor(Kind.Launcher, true) + "," + ToneFor(Kind.Positive, true) + "," + ToneFor(Kind.Negative, true) + "," + ToneFor(Kind.Positive, false) + "," + ToneFor(Kind.Launcher, false) + "," + ToneFor(Kind.Nav, true) + "," + NavTone(true) + "," + NavTone(false);
                Check(r, "colour: a launcher is Launcher, a positive verdict Positive, a negative one Negative, any disabled button Disabled, navigation Nav or NavActive",
                    tones == "Launcher,Positive,Negative,Disabled,Disabled,Nav,NavActive,Nav", tones);
                string kinds = KindOfVerdict("Accept") + "," + KindOfVerdict("Discard") + "," + KindOfVerdict("Details") + "," + KindOfVerdict("Unban") + "," + KindOfVerdict("Win T1") + "," + KindOfVerdict("Win T2") + "," + KindOfVerdict("Void Series") + "," + KindOfVerdict("Reverse") + "," + KindOfVerdict("Unmute") + "," + KindOfVerdict("End alert") + "," + KindOfVerdict("nothing");
                Check(r, "colour: Accept, Unban, Win T1, Win T2 and Unmute are Positive; Discard, Void Series, Reverse and End alert Negative; Details and an unknown label Launcher",
                    kinds == "Positive,Negative,Launcher,Positive,Positive,Positive,Negative,Negative,Positive,Negative,Launcher", kinds);
                string red = ""; for (int i = 0; i < Launchers.Length; i++) if (ToneOf(Launchers[i]) == Tone.Negative) red += Launchers[i].Id + " ";
                Check(r, "colour: the launchers that take something away are red, the others plain", red == "AChatDel ALockdown ABan AArtR ATrR ", red);

                // 10. Every locale and role: each page's buttons pack within the budget in at most two rows.
                var over = new StringBuilder();
                var widest = new StringBuilder();
                foreach (var loc in Locales)
                {
                    I18n.HarnessLocale = loc;
                    foreach (Page p in Enum.GetValues(typeof(Page)))
                        foreach (bool admin in new[] { true, false })
                        {
                            var ls = PageButtons(p, admin);
                            var ws = new int[ls.Length];
                            for (int i = 0; i < ls.Length; i++) ws[i] = LauncherWidth(I18n.Tr(ls[i].Label));
                            var rows = PackRows(ws, RowSpacing, ContentWidth);
                            int wr = WidestRow(ws, rows, RowSpacing);
                            if (wr > ContentWidth || RowCount(rows) > 2) over.Append(loc).Append(':').Append(p).Append(' ');
                            if (p == Page.Chat && admin) widest.Append(loc).Append('=').Append(wr).Append(' ');
                        }
                }
                Check(r, "fit: in every locale and for both roles each page's buttons pack within 1812 px in at most two rows (the Chat page's row per locale printed)",
                    over.Length == 0, over.Length == 0 ? widest.ToString().TrimEnd() : "over: " + over.ToString().TrimEnd());

                // 10a. The Server page's role column, a third of the page: a count over its two buttons.
                var roles = new StringBuilder(); bool rolesOk = true;
                foreach (var loc in Locales)
                {
                    I18n.HarnessLocale = loc;
                    foreach (var pair in new[] { new[] { "Grant Artist...", "Revoke Artist...", "Artists: {0}" }, new[] { "Grant Translator...", "Revoke Translator...", "Translators: {0}" } })
                    {
                        double w = Math.Max(LauncherWidth(I18n.Tr(pair[0])) + LauncherWidth(I18n.Tr(pair[1])) + RowSpacing, TextWidth(I18n.TrF(pair[2], I18n.Tr("not recorded yet")), 16));
                        if (w > AdminPageRules.ThirdWidth) rolesOk = false;
                        roles.Append(loc).Append('=').Append((int)w).Append(' ');
                    }
                }
                Check(r, "fit: a role's count and its two buttons are within a third of the Server page in every locale", rolesOk, roles.ToString().TrimEnd());

                // 10b. Every locale and page: the widest translated label, named with its width.
                var longest = new StringBuilder();
                bool longOk = true;
                foreach (var loc in Locales)
                {
                    I18n.HarnessLocale = loc;
                    foreach (Page pg in Enum.GetValues(typeof(Page)))
                    {
                        var labels = new List<string>();
                        for (int i = 0; i < Launchers.Length; i++)
                            if (Launchers[i].Page == pg) labels.Add(I18n.Tr(Launchers[i].Label));
                        if (labels.Count == 0) continue;
                        double tw; string lab = WidestLabel(labels, LauncherPt, out tw);
                        int bw = LauncherWidth(lab);
                        if (bw < tw + 2 * HPad || bw > 400) longOk = false;
                        longest.Append(loc).Append('/').Append(pg).Append(": \"").Append(lab).Append("\" ").Append(F(tw)).Append("->").Append(bw).Append("; ");
                    }
                }
                Check(r, "fit: on each page in each locale the widest translated label gets a button at least its text plus padding and at most 400 px (each named with text width -> button width)",
                    longOk, longest.ToString().TrimEnd());

                // 10c. The page labels, with the widest number, fit their fixed tabs in every locale.
                var tabs = new StringBuilder();
                bool tabsOk = PageLabels.Length * PageTabWidth + (PageLabels.Length - 1) * PageTabSpacing <= ContentWidth;
                foreach (var loc in Locales)
                {
                    I18n.HarnessLocale = loc;
                    foreach (var pl in PageLabels)
                    {
                        string t = TabLabel(I18n.Tr(pl), 1000);
                        if (!PageLabelFits(t)) tabsOk = false;
                        tabs.Append(loc).Append(':').Append(t).Append('=').Append(F(TextWidth(t, PageTabPt) + 2 * HPad)).Append(' ');
                    }
                }
                Check(r, "fit: the seven sub-tabs stand in one row and each label with its number fits its tab at 14 pt in every locale (text plus padding per locale printed)",
                    tabsOk, tabs.ToString().TrimEnd());

                // 11. Every locale: the verdict columns stay narrow enough for their rows.
                var vw = new StringBuilder();
                bool vOk = true;
                foreach (var loc in Locales)
                {
                    I18n.HarnessLocale = loc;
                    var q = new List<string>(); foreach (var v in QuarantineVerdicts) q.Add(I18n.Tr(v));
                    var s = new List<string>(); foreach (var v in SeriesVerdicts) s.Add(I18n.Tr(v));
                    int qw = SharedVerdictWidth(q), sw = SharedVerdictWidth(s);
                    if (qw > 140 || sw > 140) vOk = false;
                    vw.Append(loc).Append('=').Append(qw).Append('/').Append(sw).Append(' ');
                }
                Check(r, "fit: in every locale the quarantine and series verdict widths stay at or under 140 px (quarantine/series per locale printed)",
                    vOk, vw.ToString().TrimEnd());

                // 12. Every key is in every catalogue.
                var missing = new StringBuilder();
                int sameCount = 0;
                foreach (var loc in Locales)
                {
                    if (loc == "en") continue;
                    I18n.HarnessLocale = loc;
                    foreach (var key in AllKeys())
                    {
                        string t = I18n.Tr(key);
                        if (string.IsNullOrEmpty(t) || (t == key && !SameAsEnglishAllowed(loc, key))) missing.Append(loc).Append(':').Append(key).Append("; ");
                        else if (t == key) sameCount++;
                    }
                }
                Check(r, "i18n: every launcher, header-launcher, verdict and page key has a translation in es, ru, uk and sv (allowed to equal English: es Chat, sv Server)",
                    missing.Length == 0, missing.Length == 0 ? "keys=" + AllKeys().Count + " sameAsEnglish=" + sameCount : missing.ToString().TrimEnd());

                // M7 (FIX2): one opening asks each page's reads once; a press always asks.
                int askedOpen = -1, askedPage = -1, sent = 0;
                Func<bool, int, int, bool> ask = (press, open, page) =>
                {
                    if (!AskOnOpen(press, askedOpen, askedPage, open, page)) return false;
                    askedOpen = open; askedPage = page; sent++; return true;
                };
                // opening 7: the build asks, then the tab's path and the rebuild's switch reach the same page
                string m7 = ask(false, 7, 1) + "," + ask(false, 7, 1) + "," + ask(false, 7, 1);
                Check(r, "reads: one opening sends one read of its page whichever paths reach it",
                    m7 == "True,False,False" && sent == 1, m7 + " sent=" + sent);
                string m7b = ask(true, 7, 1) + "," + ask(false, 7, 2) + "," + ask(false, 8, 2);
                Check(r, "reads: a press of Refresh asks again; another page or another opening asks once",
                    m7b == "True,True,True" && sent == 4, m7b + " sent=" + sent);
            }
            finally { I18n.HarnessLocale = savedLocale; }
            return r;
        }

        internal static List<string> AllKeys()
        {
            var keys = new List<string>();
            for (int i = 0; i < Launchers.Length; i++) keys.Add(Launchers[i].Label);
            keys.AddRange(HeaderLaunchers);
            for (int i = 0; i < Verdicts.Length; i++) keys.Add(Verdicts[i].Label);
            keys.AddRange(PageLabels);
            return keys;
        }

        private static string F(double v) { return Math.Round(v, 2).ToString(CultureInfo.InvariantCulture); }
        private static string Rows(int[] rows) { var sb = new StringBuilder(); for (int i = 0; i < rows.Length; i++) { if (i > 0) sb.Append(','); sb.Append(rows[i]); } return sb.ToString(); }
        private static string Labels(Launcher[] ls) { var sb = new StringBuilder(); for (int i = 0; i < ls.Length; i++) { if (i > 0) sb.Append(';'); sb.Append(ls[i].Label); } return sb.ToString(); }


        private static void Check(SelfTestResult r, string name, bool ok, string got)
        {
            if (ok) r.Passed++; else r.Failed++;
            r.Report.Append(ok ? "PASS" : "FAIL").Append(" | case=").Append(name).Append(" | got=").Append(got).Append('\n');
        }
    }
}

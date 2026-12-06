using System;

namespace CompetitiveRounds.Harness
{
    /// <summary>Runs the client rule self-tests and reports them in a shape a
    /// test can read: one line per case, one summary line per suite, then a
    /// combined summary and an exit code.
    ///
    /// Exit 0 only when every case passed AND at least one ran, per suite. A
    /// harness that runs nothing and exits 0 is the failure this is guarding
    /// against, so "run" is printed and the gate asserts on it.</summary>
    internal static class Program
    {
        private static int Main(string[] args)
        {
            bool quiet = Array.IndexOf(args, "--quiet") >= 0;
            int totalRun = 0, totalFail = 0, suites = 0;

            if (!RunSuite("logscrub", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = LogScrub.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            if (!RunSuite("topstrip", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = TopStripBand.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            if (!RunSuite("ffareport", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = FfaReportRules.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            if (!RunSuite("rostercensus", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = RosterCensusRules.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            if (!RunSuite("bindersort", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = BinderSortRules.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            if (!RunSuite("quickshard", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = PcQuickShardRules.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            if (!RunSuite("laddershop", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = TitleLadderRules.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            if (!RunSuite("settingsmodel", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = SettingsModelCases.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            if (!RunSuite("pctrade", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = PcTradeRules.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            if (!RunSuite("roomrules", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = RoomRulesStrip.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            if (!RunSuite("musiclevels", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = MusicLevels.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            if (!RunSuite("secureroute", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = SecureRouteRules.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            if (!RunSuite("nameglyphs", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = NameGlyphs.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            if (!RunSuite("sessionreport", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = SessionReportRules.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            if (!RunSuite("killcredit", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = KillCreditRules.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            if (!RunSuite("showcase", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = ShowcaseRules.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            if (!RunSuite("numbering", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = FfaNumberingRules.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            // Item 21: the floating damage numbers' coalescer, fence, ring
            // and visibility rules (plugin/DamageNumberRules.cs).
            if (!RunSuite("dmgnumbers", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = DamageNumberRules.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            if (!RunSuite("avatardefaults", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = AvatarDefaultRulesCases.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            // Ask 5 (the ask of 25 Nov): the numbers on the game's own preset
            // grid, the choices under it and the main menu's rows, Unity-free.
            if (!RunSuite("avatargrid", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = AvatarGridRulesCases.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            // Fold fix 1 (F5): which click handlers act while a surface owns
            // the input, Unity-free.
            if (!RunSuite("inputsurface", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = InputSurfaceRulesCases.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            // Fold fix 1 (F7): a one-line text that is too wide ends in three dots.
            if (!RunSuite("textfit", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = TextFitRulesCases.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            // v1.41.0 late i18n round 3: shop, ladder and artist refusals read
            // structurally, and the Recent Series FFA labels.
            if (!RunSuite("servertext", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = ServerTextRules.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            // Item 17: the keybind rules, every mutation with its control.
            if (!RunSuite("keybinds", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = KeybindRules.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            // Item 17 fix pass 2: the round-2 findings' controls - the same
            // instrument the controls run executes on the reviewed pin.
            if (!RunSuite("keybindfix2", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = KeybindFix2Controls.Run();
                              return new Suite(r.Run, r.Fail, r.Report.ToString());
                          }))
                return 2;

            // Item 17 fix pass 3: the round-3 findings' controls - the same
            // instrument the controls run executes on the reviewed pin.
            if (!RunSuite("keybindfix3", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = KeybindFix3Controls.Run();
                              return new Suite(r.Run, r.Fail, r.Report.ToString());
                          }))
                return 2;

            // Item 17 fix pass 4: the round-4 M2 controls - the same
            // instrument the controls run executes on the reviewed pin.
            if (!RunSuite("keybindfix4", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = KeybindFix4Controls.Run();
                              return new Suite(r.Run, r.Fail, r.Report.ToString());
                          }))
                return 2;

            if (!RunSuite("readgate", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = ReadGateRules.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            // The ban lane (ask 2026-11-13): the countdown formatter, the
            // three ban answers read with every new key optional, the lock's
            // allow-list, the room sweep's cache and the admin length step.
            if (!RunSuite("ban", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = BanRules.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            // FAQ-R2 M2: the leave-figure 422 is non-terminal in both
            // IsTerminalRefusal overloads, with a mutant per overload.
            if (!RunSuite("ffaleavefigure", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = FfaLeaveFigureRefusalCases.Run();
                              return new Suite(r.Run, r.Fail, r.Report.ToString());
                          }))
                return 2;

            // Ask 15 (the admin menu reorganised): button widths from translated
            // labels, row packing, pages, scope and colour slots, over every locale.
            if (!RunSuite("adminmenu", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = AdminMenuRules.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            // ADMIN-UI-1 (A3, A5, the pages' words): the drawings' arithmetic and
            // palette, the two answers' parser, the words over every locale.
            if (!RunSuite("admincharts", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = AdminChartRules.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            if (!RunSuite("adminmodel", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = AdminModel.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            if (!RunSuite("adminpages", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = AdminPageRules.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            // Ask 3: what each cosmetic carrier last wrote, and the pick
            // body's repaint on a colour change.
            if (!RunSuite("cosmeticcarrier", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = CosmeticCarrierLedgerCases.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            // Ask 14 (the player report form): what a press may send, what each
            // answer closes, the request's body, and the rows in every locale.
            if (!RunSuite("playerreport", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = PlayerReportRules.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            // UI pass 1: the page's alpha, the portrait, readable colours, a name's
            // room, the audit's judgement and the record lines.
            if (!RunSuite("uipass", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = UiPassRulesCases.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            // CLIENT-FOLD-4-FIX1: the overlay's pure decisions (what an Escape
            // closes, and the fix's other rules as OverlayRules.cs holds them).
            if (!RunSuite("overlay", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = OverlayRulesCases.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            // OVT-LEAVE-1: the room-exit leave rule (what a seat sends when it
            // leaves an ovt_ room), its 1v2 table and the room facts it reads.
            if (!RunSuite("roomexitleave", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = RoomExitLeaveRuleCases.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            // BINDER-UI-1 (the Collection tab's binder): the clean view and its
            // options, the card search, the player search's clock, their binder
            // and the trade tray's one-player rule.
            if (!RunSuite("binderview", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = BinderViewRules.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            // OVT-LEAVE-1 turn 2: the same rule with the 2v2 table, the team
            // room's marks and the helpers that feed every mode's marks.
            if (!RunSuite("roomexitleave2v2", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = RoomExitLeaveTeamCases.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            // The built mod DLL's bytes: the standalone variant marker in UTF-16LE,
            // no other variant's marker and no path text; the scanner is proven on
            // planted bytes first, and the case prints the hash of the file it read.
            if (!RunSuite("dllscan", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = BuiltDllScan.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            // ROSTER-OWNER-1 T10: the roster answer's list and its
            // viewer_is_owner flag on the shipped readers, with a mutant.
            if (!RunSuite("adminroster", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = AdminRosterRulesCases.Run();
                              return new Suite(r.Run, r.Fail, r.Report.ToString());
                          }))
                return 2;

            // SHOP-REDESIGN-1 (Sid's ask 13): the shop's plan and the difference
            // the page applies, the search's settle clock, the card pool and the
            // press rule, each claim with its mutant.
            if (!RunSuite("shop", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = ShopRules.SelfTest();
                              return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());
                          }))
                return 2;

            string verdict = suites > 0 && totalRun > 0 && totalFail == 0 ? "PASS" : "FAIL";
            Console.WriteLine("client-rules-harness suites=" + suites
                              + " run=" + totalRun + " fail=" + totalFail
                              + " verdict=" + verdict);
            return verdict == "PASS" ? 0 : 1;
        }

        private readonly struct Suite
        {
            internal Suite(int run, int fail, string report) { Run = run; Fail = fail; Report = report; }
            internal int Run { get; }
            internal int Fail { get; }
            internal string Report { get; }
        }

        /// <summary>False means the harness THREW, which is its own outcome:
        /// "no failures" and "never reached the assertions" must not print the
        /// same line.</summary>
        private static bool RunSuite(string name, bool quiet, ref int totalRun, ref int totalFail,
                                     ref int suites, Func<Suite> body)
        {
            Suite s;
            try { s = body(); }
            catch (Exception ex)
            {
                Console.WriteLine("[" + name + "] selftest THREW: " + ex);
                Console.WriteLine(name + " run=0 fail=1 verdict=THREW");
                Console.WriteLine("client-rules-harness suites=0 run=0 fail=1 verdict=THREW");
                return false;
            }
            if (!quiet && !string.IsNullOrEmpty(s.Report))
                foreach (string line in s.Report.Split('\n'))
                    if (line.Length > 0) Console.WriteLine("[" + name + "] " + line);
            Console.WriteLine(name + " run=" + s.Run + " fail=" + s.Fail
                              + " verdict=" + (s.Run > 0 && s.Fail == 0 ? "PASS" : "FAIL"));
            totalRun += s.Run;
            totalFail += s.Fail;
            suites++;
            return true;
        }
    }
}

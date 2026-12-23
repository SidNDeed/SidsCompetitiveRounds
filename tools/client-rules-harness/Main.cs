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

            // FAQ-R2 M2: the leave-figure 422 is non-terminal in both
            // IsTerminalRefusal overloads, with a mutant per overload.
            if (!RunSuite("ffaleavefigure", quiet, ref totalRun, ref totalFail, ref suites,
                          () =>
                          {
                              var r = FfaLeaveFigureRefusalCases.Run();
                              return new Suite(r.Run, r.Fail, r.Report.ToString());
                          }))
                return 2;

            if (!RunSuite("heldseries", quiet, ref totalRun, ref totalFail, ref suites, () => { var r = HeldSeriesRuleCases.SelfTest(); return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString()); })) return 2;
            if (!RunSuite("ovtexit", quiet, ref totalRun, ref totalFail, ref suites, () => { var r = OvtExitRuleCases.SelfTest(); return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString()); })) return 2;

            if (!RunSuite("seatsleft", quiet, ref totalRun, ref totalFail, ref suites, () => { var r = SeatsLeftCases.SelfTest(); return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString()); })) return 2;

            // Report 483: the start of an FFA game.
            if (!RunSuite("ffastart", quiet, ref totalRun, ref totalFail, ref suites, () => { var r = FfaStartRulesCases.SelfTest(); return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString()); })) return 2;
            // The stagers of the pre-join capabilities: one line per stay in a room.
            if (!RunSuite("stagerefusals", quiet, ref totalRun, ref totalFail, ref suites, () => { var r = StageRefusalsCases.SelfTest(); return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString()); })) return 2;
            if (!RunSuite("rankedroom", quiet, ref totalRun, ref totalFail, ref suites, () => { var r = RankedRoomRulesCases.SelfTest(); return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString()); })) return 2;
            if (!RunSuite("oneanswer", quiet, ref totalRun, ref totalFail, ref suites, () => { var r = OneAnswerCases.SelfTest(); return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString()); })) return 2;
            if (!RunSuite("steamid", quiet, ref totalRun, ref totalFail, ref suites, () => { var r = SteamIdRulesCases.SelfTest(); return new Suite(r.Run, r.Fail, r.Report.ToString()); })) return 2;
            // A fault in a pick phase does not stop the coroutine that waits for it.
            if (!RunSuite("guardedsteps", quiet, ref totalRun, ref totalFail, ref suites, () => { var r = GuardedStepsCases.SelfTest(); return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString()); })) return 2;
            if (!RunSuite("dates", quiet, ref totalRun, ref totalFail, ref suites, () => { var r = DateRulesCases.SelfTest(); return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString()); })) return 2;
            if (!RunSuite("rankedrepeat", quiet, ref totalRun, ref totalFail, ref suites, () => { var r = RankedRepeatCases.SelfTest(); return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString()); })) return 2;
            // The game's own ways into a room after offline mode: when its flag "connected"
            // is true, and what becomes of the code of a hosted room.
            if (!RunSuite("hostroom", quiet, ref totalRun, ref totalFail, ref suites, () => { var r = HostRoomCases.SelfTest(); return new Suite(r.Run, r.Fail, r.Report.ToString()); })) return 2;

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

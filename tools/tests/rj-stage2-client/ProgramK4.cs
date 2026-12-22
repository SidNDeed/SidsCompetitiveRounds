using System;
using System.Collections.Generic;
using System.Linq;

namespace CompetitiveRounds.Stage2Harness
{
    using R = TeamHoldRules;

    internal static partial class Program
    {
        // ── K4: S4 client, the absent picker and the grant ────────────────

        private static string LiveTh(int slot, char state = 'o')
        {
            return new R.HoldKey { HoldId = "h1", Slot = slot, Team = slot / 2, G = "g-7", State = state, Seq = 1, HoldS = 120, Writer = 2 }.Format();
        }

        /// <summary>Real picks of a slot, committed as the RPCA_Pick seam
        /// commits them (keyed by the card's view).</summary>
        private static void DeckOf(int slot, params string[] names)
        {
            SeatDeckLog.OnGameStart();
            for (int i = 0; i < names.Length; i++) SeatDeckLog.Commit(SeatDeckLog.ViewKey(100 + i), slot, names[i]);
        }

        private static void RegisterK4()
        {
            // T4.3: the drop comes before the phase: the held slot's deal is
            // skipped on every client, the others deal as today.
            Add("t43_before_phase", () =>
            {
                string th = LiveTh(1);
                var set = R.PickerSet(R.MODE_TEAM, false, 0, new[] { 0, 2, 3 }, new[] { 1 }, false);
                return All(Expect("pickers", string.Join(",", set.Select(e => e.Key + "x" + e.Value)), "0x1,1x1"),
                           Expect("skip held", R.SkipDeal(1, th, false), true),
                           Expect("present deals", R.SkipDeal(0, th, true), false));
            });
            // T4.3, M4.5: delayed delivery: the purge has not run yet, so the
            // body still resolves; cr_th decides, never the body.
            Add("t43_delayed_purge", () => All(
                Expect("skip with a body", R.SkipDeal(1, LiveTh(1), true), true),
                Expect("no hold, no body", R.SkipDeal(1, "", false), false),
                Expect("ended hold", R.SkipDeal(1, LiveTh(1, 'x'), false), false)));
            // T4.3: the drop comes during the own deal: every client ends the
            // pick locally on reading the hold.
            Add("t43_during_own_deal", () => All(
                Expect("picking the held slot", R.DonePickingLocally(true, 1, LiveTh(1)), true),
                Expect("picking another slot", R.DonePickingLocally(true, 0, LiveTh(1)), false),
                Expect("not picking", R.DonePickingLocally(false, 1, LiveTh(1)), false)));
            // T4.3, M4.6: the own pick was sent before the leave: received
            // first, it is kept and the grant for that deal is ignored.
            Add("t43_after_own_pick", () =>
            {
                DeckOf(1, "Barrage", "Leech", "Bomb");
                var o = R.ApplyGrant("g-7", "g-7", 1, 2, "Shield");
                SeatDeckLog.Seat seat; SeatDeckLog.TryGetSeat(1, out seat);
                return All(Expect("outcome", o, R.GrantOutcome.Superseded), Expect("deck", string.Join(",", seat.Names), "Barrage,Leech,Bomb"));
            });
            Add("t43_grant_applies", () =>
            {
                DeckOf(1, "Barrage", "Leech");
                var o = R.ApplyGrant("g-7", "g-7", 1, 2, "Shield");
                var again = R.ApplyGrant("g-7", "g-7", 1, 2, "Shield");
                var other = R.ApplyGrant("g-6", "g-7", 1, 3, "Bomb");
                SeatDeckLog.Seat seat; SeatDeckLog.TryGetSeat(1, out seat);
                return All(Expect("applied", o, R.GrantOutcome.Applied), Expect("repeat", again, R.GrantOutcome.Superseded),
                           Expect("another game", other, R.GrantOutcome.Refused), Expect("deck", string.Join(",", seat.Names), "Barrage,Leech,Shield"));
            });
            // No record, no card.
            Add("t43_no_record", () =>
            {
                R.RecordEntry0 = null;
                return All(Expect("entry", R.Entry0("g-7", 1, 2), null), Expect("late", R.RecordLate(0, 4.0, false), true),
                           Expect("in time", R.RecordLate(0, 3.9, false), false), Expect("arrived", R.RecordLate(0, 9, true), false));
            });
            // The request for the game's id failed and the master told it: a
            // deal starts at once, on every seat that reads the count. The
            // count of an earlier game says nothing about this one, and a
            // game that has its id waits for its record as ever.
            Add("t4_no_id_deal_at_once", () =>
            {
                string one = R.NoIdValue(null), two = R.NoIdValue(one);
                var got = Capture(() => R.DealGoes(1, false, R.NoIdTold(one, null, null), 0, 0));
                return All(Expect("counts", one + "," + two, "1,2"), Expect("told", R.NoIdTold(one, null, null), true),
                           Expect("starts at once", R.DealGoes(1, false, R.NoIdTold(one, null, null), 0, 0), true),
                           ExpectLines(got, "[HOLD] no record this game slot=1"),
                           Expect("told in the game after", R.NoIdTold(two, one, "g-7:g"), true));
            });
            Add("t4_no_id_other_game", () => All(
                Expect("nothing told", R.NoIdTold(null, null, null), false),
                Expect("the count of the last game", R.NoIdTold("1", "1", "g-7:g"), false),
                Expect("this game has its id", R.NoIdTold("1", null, "g-7:s"), false)));
            // The answer is still open: the deal waits 4 s, as before; the
            // record ends the wait as soon as it is there.
            Add("t4_id_open", () => All(
                Expect("at once", R.DealGoes(1, false, false, 0, 0), false), Expect("3.9 s", R.DealGoes(1, false, false, 0, 3.9), false),
                Expect("4 s", R.DealGoes(1, false, false, 0, 4.0), true), Expect("record at 2 s", R.DealGoes(1, true, false, 0, 2.0), true)));
            // The id comes 2 s into a pick: the master builds the record then,
            // once, and the waiting deal uses it. An id that comes too late
            // for its owner builds nothing.
            Add("t4_id_arrives", () =>
            {
                var b = new R.RecordBuild();
                b.NoId(1, 0);
                bool owing = b.Owing;
                int early = b.Owed(1.9, false), at = b.Owed(2.0, true), again = b.Owed(2.1, true);
                var late = new R.RecordBuild();
                late.NoId(1, 0);
                int tooLate = late.Owed(3.5, true);
                return All(Expect("owing", owing && !b.Owing, true), Expect("no id yet", early, -1), Expect("the id is there", at, 1), Expect("once", again, -1),
                           Expect("too late", tooLate, -1), Expect("nothing owed", new R.RecordBuild().Owed(0, true), -1));
            });
            // A build that failed is not a build: the phase stays due and the
            // ledger is as it was; the next try builds, and then it is done.
            Add("t4_failed_build", () =>
            {
                var b = new R.RecordBuild();
                var spend = new FfaReadmitRules.SpendState(); spend.Ledger.Add("A");
                string v1, v2;
                var none = R.TryMasterOff(null, "g-7", 0, () => { spend.Ledger.Add("B"); return null; }, spend, out v1);
                string after = string.Join(",", spend.Ledger);
                if (v1 != null) b.Built("g-7:0");
                bool due = b.Due("g-7:0");
                var rec = R.TryMasterOff(null, "g-7", 0, () =>
                {
                    spend.Ledger.Add("B");
                    var o = new FfaReadmitRules.FfaOfferRecord { Epoch = "g-7", Game = 0, Rule = 's' };
                    var e = new FfaReadmitRules.OfferEntry { K = 1 }; e.Names.Add("C"); o.Entries[1] = e;
                    return o;
                }, spend, out v2);
                if (v2 != null) b.Built("g-7:0");
                return All(Expect("no record", none, null), Expect("ledger after the failure", after, "A"), Expect("still due", due, true),
                           Expect("record", rec != null && v2 != null, true), Expect("ledger", string.Join(",", spend.Ledger), "A,B"),
                           Expect("done", b.Due("g-7:0"), false), Expect("next phase", b.Due("g-7:1"), true));
            });
            // Photon did not take the record: nobody has it, so it is not a
            // build either. The ledger is as it was and the next try sends it.
            Add("t4_refused_send", () =>
            {
                var spend = new FfaReadmitRules.SpendState(); spend.Ledger.Add("A");
                Func<FfaReadmitRules.FfaOfferRecord> build = () =>
                {
                    spend.Ledger.Add("B");
                    var o = new FfaReadmitRules.FfaOfferRecord { Epoch = "g-7", Game = 0, Rule = 's' };
                    var e = new FfaReadmitRules.OfferEntry { K = 1 }; e.Names.Add("C"); o.Entries[1] = e;
                    return o;
                };
                string v1, v2, sent = null;
                var none = R.TryMasterOff(null, "g-7", 0, build, spend, out v1, s => false);
                string after = string.Join(",", spend.Ledger);
                var rec = R.TryMasterOff(null, "g-7", 0, build, spend, out v2, s => { sent = s; return true; });
                return All(Expect("no record", none == null && v1 == null, true), Expect("ledger after the refusal", after, "A"),
                           Expect("record", rec != null && v2 != null, true), Expect("sent", sent, v2),
                           Expect("ledger", string.Join(",", spend.Ledger), "A,B"));
            });
            // The glue: the owner's wait asks the rule with the id of this
            // frame, the master marks a phase only after its value is there,
            // a frame of the pick builds an owed record, a failed request is
            // told under its own key.
            Add("t4_pick_wired", () => Expect("wired", Stage2Replay.TeamHoldLoop.PickWired, true));
            Add("t43_tap_codec", () =>
            {
                string g, card; int slot, k;
                bool ok = R.TryParseTap(R.TapFormat("g-7", 1, 2, "Shield"), out g, out slot, out k, out card);
                return All(Expect("parsed", ok, true), Expect("fields", g + "|" + slot + "|" + k + "|" + card, "g-7|1|2|Shield"),
                           Expect("malformed", R.TryParseTap("g-7:1:x:Shield", out g, out slot, out k, out card), false));
            });
            // T4.5: the 1v2 solo with two initial deals: both entries recorded
            // and granted in order.
            Add("t45_ovt_two_initial", () =>
            {
                var set = R.PickerSet(R.MODE_OVT, true, -1, new[] { 1, 2 }, new[] { 0 }, true);
                string pickers = string.Join(",", set.Select(e => e.Key + "x" + e.Value));
                SeatDeckLog.OnGameStart();
                var rec = new Dictionary<string, string> { { "g-7|0|0", "Barrage" }, { "g-7|0|1", "Leech" } };
                R.RecordEntry0 = (g, s, k) => { string c; return rec.TryGetValue(g + "|" + s + "|" + k, out c) ? c : null; };
                var outcomes = new List<R.GrantOutcome>();
                for (int k = 0; k < set.First(e => e.Key == 0).Value; k++) outcomes.Add(R.ApplyGrant("g-7", "g-7", 0, k, R.Entry0("g-7", 0, k)));
                R.RecordEntry0 = null;
                SeatDeckLog.Seat seat; SeatDeckLog.TryGetSeat(0, out seat);
                return All(Expect("pickers", pickers, "0x2,1x1,2x1"), Expect("outcomes", string.Join(",", outcomes), "Applied,Applied"),
                           Expect("deck", seat != null ? string.Join(",", seat.Names) : "", "Barrage,Leech"));
            });
        }
    }
}

using System;
using System.Collections;
using System.Collections.Generic;
using System.Text;

namespace CompetitiveRounds
{
    /// <summary>
    /// The harness's half of ShopRules (SHOP-REDESIGN-1, Sid's ask 13 of 4 Nov
    /// 2026), suite `shop`. It lives here, not in plugin/, so the shipped DLL
    /// carries no fixture. Every case prints its name whatever its verdict.
    /// Items, skus, names and numbers are made up. Each claim of bar B2, B3 and
    /// B5 runs on the real rule (green) and on a mutant of the rule (red).
    /// </summary>
    internal static partial class ShopRules
    {
        internal sealed class SelfTestResult
        {
            internal int Passed;
            internal int Failed;
            internal readonly StringBuilder Report = new StringBuilder();
        }

        internal static SelfTestResult SelfTest()
        {
            var r = new SelfTestResult();
            PlanCases(r);
            SearchCases(r);
            ArtistCases(r);
            StateCases(r);
            DiffCases(r);
            ClockCases(r);
            PoolCases(r);
            PressCases(r);
            MutantCases(r);
            DwellCases(r);
            ReclaimCases(r);
            PickerCases(r);
            PinCases(r);
            HoldCases(r);
            EquipCases(r);
            FeedCases(r);
            NoticeCases(r);
            FieldCases(r);
            TrailCases(r);
            return r;
        }

        // ── Shop fix 9 (rules 1, 3 and 12): a press counts on a card that stood still ─

        /// <summary>The one part that a mutant takes out of the rule.</summary>
        private enum Gone
        {
            Nothing, Time, Binding, Showing, Scroll, Layout, Buttons, Hit, Leaving, Picture, Children, Repaint,
            HeldBinding, HeldShowing, Once, Submit, Fresh, Gate, Exit, Teardown, FaceYields, EyeCounts
        }

        /// <summary>A card's four actions, in the order of its button row.</summary>
        private enum CardAct { Buy, Preview, Artist, SetActive }
        private static readonly CardAct[] CardActs = { CardAct.Buy, CardAct.Preview, CardAct.Artist, CardAct.SetActive };

        /// <summary>The shipped rule, or the shipped rule with one part of what goes
        /// into it taken out.</summary>
        private sealed class TestDwell
        {
            private readonly PressDwell d = new PressDwell();
            private readonly Gone gone;
            private Sight last;        // what the last look saw
            private Sight pressed;     // what the last press gave the rule, with its frame and time
            private int pressFrame;
            private long pressAt;
            internal float PointX;     // where the pointer stands, for a dwell per point

            internal TestDwell(Gone gone) { this.gone = gone; }
            internal object Card { get { return d.Card; } }
            internal long Stood(long now) { return d.Stood(now); }
            internal bool RepaintBinds { get { return gone == Gone.Repaint; } }

            /// <summary>The sight as the mutant's eye has it.</summary>
            private Sight See(Sight s)
            {
                if (gone == Gone.Binding) s.Binds = 0;
                if (gone == Gone.Showing) s.Hidden = 0;
                if (gone == Gone.Scroll) s.Y = 0f;
                if (gone == Gone.Layout) { s.X = 0f; s.W = 0f; s.H = 0f; }
                if (gone == Gone.Buttons) s.Buttons = 0;
                if (gone == Gone.Children) s.X += PointX;
                return s;
            }

            /// <summary>Twice the frame number leaves room for a second look in one
            /// frame: the clock that starts before the picture is out.</summary>
            private int FrameOf(int frame) { return gone == Gone.Picture ? 2 * frame : frame; }

            internal void Look(bool shop, Func<Sight> under, int frame, long now)
            {
                bool active = shop || gone == Gone.Gate;
                if (!active && gone == Gone.Exit) return;
                if (active && gone == Gone.Leaving && under().Card == null) return;
                Func<Sight> eye = () => last = See(under());
                d.Look(active, eye, FrameOf(frame), now);
                if (gone == Gone.Picture) d.Look(active, eye, FrameOf(frame) + 1, now);
            }

            internal void End() { if (gone != Gone.Teardown) d.End(); }

            internal bool Arms(Sight hit, int frame, long now)
            {
                pressed = gone == Gone.Hit ? last : See(hit);
                pressFrame = FrameOf(frame);
                pressAt = gone == Gone.Time ? now + 1 : now;
                return d.Arms(pressed, pressFrame, pressAt);
            }

            /// <summary>A press that took the last look's card knows no other card at
            /// its release.</summary>
            internal bool Fires(Sight card)
            {
                Sight s = gone == Gone.Hit ? pressed : See(card);
                if (gone == Gone.HeldBinding) s.Binds = pressed.Binds;
                if (gone == Gone.HeldShowing) s.Hidden = pressed.Hidden;
                bool fires = d.Fires(s);
                if (fires && gone == Gone.Once) d.Arms(pressed, pressFrame, pressAt);
                return fires;
            }

            /// <summary>A Submit, which stands here for every call of a button that no
            /// release of the pointer made, as the callbacks decide it: Buy and Set Active
            /// ask the card's stamp, Preview and Artist ask nothing. In the game the
            /// broadcast seat makes such calls; a keyboard's or gamepad's Submit does not
            /// reach the shop's buttons (OVERLAY-NAV-1).</summary>
            internal bool Submits(BindStamp bind, CardAct act, Sight card, int frame, long now)
            {
                if (gone == Gone.Submit && !Arms(card, frame, now)) return false;
                if (act == CardAct.Preview || act == CardAct.Artist) return true;
                return gone == Gone.Fresh ? bind.Submits(int.MinValue, now / 1000f, 0f)
                                          : bind.Submits(frame, now / 1000f, ClickGuardSeconds);
            }
        }

        /// <summary>A card slot: what it shows, its binding, its buttons and its place.
        /// The button row is the lowest 28 px, the shown buttons 60 px each from the
        /// left.</summary>
        private sealed class DwellCard
        {
            internal readonly BindStamp Bind = new BindStamp();
            internal string Item;
            internal bool Shown = true;
            internal int Hidden = -1, Buttons = 15;   // one bit an action
            internal float X, W = 300f, H = 320f;

            internal DwellCard(string item, float x) { Item = item; X = x; Bind.Rebound(1, 0.05f); }
            private bool Has(CardAct act) { return (Buttons & (1 << (int)act)) != 0; }

            internal CardAct? ActAt(float dx, float dy)
            {
                if (dx < 0f || dy < 0f || dy >= 28f) return null;
                int place = (int)(dx / 60f);
                foreach (var act in CardActs)
                {
                    if (!Has(act)) continue;
                    if (place == 0) return act;
                    place--;
                }
                return null;
            }

            internal float MiddleOf(CardAct act)
            {
                float x = 30f;
                foreach (var other in CardActs) if (other < act && Has(other)) x += 60f;
                return x;
            }
        }

        /// <summary>The page's frames as the game runs them, with two cards, a pointer
        /// and a scroll. A card has a click of its own, which marks it and gives way to its
        /// buttons; the look does not give way. A control's Update runs before the page's tick
        /// (controlsFirst) or after it; a held press's release is decided at the
        /// tick's start at the latest (ClickHandler.FlushRelease). The tick looks,
        /// then repaints.</summary>
        private sealed class DwellPage
        {
            private readonly TestDwell rule;
            private readonly Gone gone;
            private readonly bool controlsFirst;
            private int frame = 10;
            private long ms = 1000;
            private float pointX = -500f, pointY = -500f;
            private bool pressed;
            private DwellCard pressedCard;
            private CardAct pressedAct;
            private DwellCard face;   // the card whose own click holds the press

            internal string Marked = "";   // the item that a card's own click marked; empty: none
            internal readonly DwellCard A = new DwellCard("a", 0f), B = new DwellCard("b", 308f);
            internal readonly List<string> Calls = new List<string>();
            internal int Visits;        // cards that the looks tested
            internal bool Shop = true;  // the Shop panel is the active one
            internal float Scroll;
            internal Action Arrives;    // runs once, at the next frame's start
            internal Action Repaints;   // runs once, in the next tick's repaint

            internal DwellPage(Gone gone, bool controlsFirst) { rule = new TestDwell(gone); this.gone = gone; this.controlsFirst = controlsFirst; }

            internal string Called { get { return Calls.Count == 0 ? "nothing" : string.Join(" ", Calls); } }
            internal bool DwellEnded { get { return rule.Card == null && rule.Stood(ms) == 0; } }

            internal void PointAt(DwellCard c, CardAct act) { pointX = c.X + c.MiddleOf(act); pointY = Scroll + 14f; }
            internal void PointAtPicture(DwellCard c) { pointX = c.X + 150f; pointY = Scroll + 200f; }
            internal void PointAway() { pointX = -500f; pointY = -500f; }

            internal void Paint(DwellCard c, string item)
            {
                if (c.Item == item && !rule.RepaintBinds) return;
                c.Item = item;
                c.Bind.Rebound(frame, ms / 1000f);
            }
            internal void Hide(DwellCard c) { c.Shown = false; c.Hidden = frame; }
            internal void Show(DwellCard c) { c.Shown = true; }

            internal void Frame(long lasts, bool down = false, bool up = false, CardAct? submit = null)
            {
                frame++;
                ms += lasts;
                rule.PointX = pointX;
                Run(ref Arrives);
                if (controlsFirst) { Submit(submit); if (down) Press(); }
                if (up) Release();
                rule.Look(Shop, Under, frame, ms);
                Run(ref Repaints);
                if (!controlsFirst) { Submit(submit); if (down) Press(); if (up) Release(); }
            }

            /// <summary>The pointer rests for more than the dwell's time.</summary>
            internal void Rest() { Frame(16); Frame(16); Frame(200); }

            /// <summary>A click, pressed in a frame that comes lasts ms after the one
            /// before: in that one frame, or released two frames later.</summary>
            internal void Click(long lasts, bool oneFrame)
            {
                if (oneFrame) { Frame(lasts, down: true, up: true); return; }
                Frame(lasts, down: true);
                Frame(16);
                Frame(16, up: true);
            }

            /// <summary>The overlay closes: its teardown runs, and no look until it opens
            /// again.</summary>
            internal void Close() { rule.End(); }

            /// <summary>The last press's release reaches the rule a second time.</summary>
            internal void ReleaseAgain() { if (rule.Fires(SightOf(pressedCard))) Act(pressedCard, pressedAct); }

            private static void Run(ref Action once) { var todo = once; once = null; if (todo != null) todo(); }
            private void Act(DwellCard c, CardAct act) { Calls.Add(act + ":" + c.Item); }
            private Sight SightOf(DwellCard c)
            {
                return new Sight { Card = c, Binds = c.Bind.Binds, Hidden = c.Hidden, Buttons = c.Buttons, X = c.X, Y = Scroll, W = c.W, H = c.H };
            }
            private bool Covers(DwellCard c)
            {
                return Shop && c.Shown && pointX >= c.X && pointX <= c.X + c.W && pointY >= Scroll && pointY <= Scroll + c.H;
            }
            private CardAct? ActUnder(DwellCard c) { return Covers(c) ? c.ActAt(pointX - c.X, pointY - Scroll) : null; }

            /// <summary>The card whose own click takes a click here.</summary>
            private DwellCard FaceUnder()
            {
                foreach (var c in new[] { A, B }) if (Covers(c) && (gone == Gone.FaceYields || ActUnder(c) == null)) return c;
                return null;
            }

            private Sight Under()
            {
                foreach (var c in new[] { A, B })
                {
                    Visits++;
                    if (Covers(c)) return gone == Gone.EyeCounts && ActUnder(c) != null ? new Sight() : SightOf(c);
                }
                return new Sight();
            }

            private void Press()
            {
                face = FaceUnder();
                pressed = false;
                foreach (var c in new[] { A, B })
                {
                    CardAct? act = ActUnder(c);
                    if (act == null) continue;
                    if (!rule.Arms(SightOf(c), frame, ms)) return;
                    pressed = true;
                    pressedCard = c;
                    pressedAct = act.Value;
                    return;
                }
            }

            private void Release()
            {
                if (face != null && FaceUnder() == face) Marked = Marked == face.Item ? "" : face.Item;
                face = null;
                if (!pressed) return;
                pressed = false;
                if (rule.Fires(SightOf(pressedCard)) && ActUnder(pressedCard) == pressedAct) Act(pressedCard, pressedAct);
            }

            /// <summary>A call of A's button that no pointer made (TestDwell.Submits),
            /// wherever the pointer stands.</summary>
            private void Submit(CardAct? act)
            {
                if (act != null && Shop && A.Shown && rule.Submits(A.Bind, act.Value, SightOf(A), frame, ms)) Act(A, act.Value);
            }
        }

        private delegate bool DwellClaim(Gone gone, bool controlsFirst, out string why);

        /// <summary>A claim holds when it holds in both update orders.</summary>
        private static bool Both(DwellClaim claim, Gone gone, out string why)
        {
            string before, after;
            bool first = claim(gone, true, out before), second = claim(gone, false, out after);
            why = "(controls first: " + before + ") (tick first: " + after + ")";
            return first && second;
        }

        /// <summary>A page whose pointer has rested on A's Buy.</summary>
        private static DwellPage Rested(Gone gone, bool controlsFirst)
        {
            var p = new DwellPage(gone, controlsFirst);
            p.PointAt(p.A, CardAct.Buy);
            p.Rest();
            return p;
        }

        /// <summary>After this change a press in the next frame does nothing, and one
        /// after a new dwell does what the card shows then.</summary>
        private static bool StartsOver(DwellPage p, Action change, string then, string name, ref string why)
        {
            p.Repaints = change;
            p.Frame(16);
            p.Click(16, true);
            string soon = p.Called;
            p.Rest();
            p.Click(16, true);
            why += (why.Length > 0 ? ", " : "") + name + ": at once " + soon + ", after a new dwell " + p.Called;
            return soon == "nothing" && p.Called == then;
        }

        /// <summary>Each action, clicked in one frame and over three: nothing at 149 ms,
        /// and at 150 ms one call, the right action on the right item.</summary>
        private static bool ClaimStoodStill(Gone gone, bool controlsFirst, out string why)
        {
            int early = 0, right = 0;
            string wrong = "";
            foreach (var act in CardActs)
                foreach (bool oneFrame in new[] { true, false })
                {
                    var soon = new DwellPage(gone, controlsFirst);
                    soon.PointAt(soon.A, act);
                    soon.Frame(16);
                    soon.Frame(16);   // the clock starts here
                    soon.Click(149, oneFrame);
                    early += soon.Calls.Count;
                    var due = new DwellPage(gone, controlsFirst);
                    due.PointAt(due.A, act);
                    due.Frame(16);
                    due.Frame(16);
                    due.Click(150, oneFrame);
                    if (due.Called == act + ":a") right++; else wrong += " " + act + " gave " + due.Called;
                }
            why = "at 149 ms " + early + " calls, at 150 ms " + right + " of 8 right" + wrong;
            return early == 0 && right == 8;
        }

        private static bool ClaimNewBinding(Gone gone, bool controlsFirst, out string why)
        {
            why = "";
            var p = Rested(gone, controlsFirst);
            var q = Rested(gone, controlsFirst);
            bool other = StartsOver(p, () => p.Paint(p.A, "b"), "Buy:b", "A to B", ref why);
            bool back = StartsOver(q, () => { q.Paint(q.A, "b"); q.Paint(q.A, "a"); }, "Buy:a", "A to B to A", ref why);
            return other && back;
        }

        private static bool ClaimShownAgain(Gone gone, bool controlsFirst, out string why)
        {
            why = "";
            var p = Rested(gone, controlsFirst);
            p.Repaints = () => p.Hide(p.A);
            p.Frame(16);
            p.Frame(16);
            p.Frame(16);
            bool later = StartsOver(p, () => p.Show(p.A), "Buy:a", "hidden for frames", ref why);
            var q = Rested(gone, controlsFirst);
            bool between = StartsOver(q, () => { q.Hide(q.A); q.Show(q.A); }, "Buy:a", "hidden between two looks", ref why);
            return later && between;
        }

        private static bool ClaimScrolled(Gone gone, bool controlsFirst, out string why)
        {
            why = "";
            var p = Rested(gone, controlsFirst);
            return StartsOver(p, () => p.Scroll += 10f, "Buy:a", "scrolled 10 px", ref why);
        }

        private static bool ClaimMovedByLayout(Gone gone, bool controlsFirst, out string why)
        {
            why = "";
            var p = Rested(gone, controlsFirst);
            var q = Rested(gone, controlsFirst);
            bool aside = StartsOver(p, () => p.A.X += 10f, "Buy:a", "10 px aside", ref why);
            bool wider = StartsOver(q, () => q.A.W += 20f, "Buy:a", "20 px wider", ref why);
            return aside && wider;
        }

        /// <summary>After a purchase Set Active stands where Buy stood, on the same
        /// binding: the second click of a double click does nothing.</summary>
        private static bool ClaimButtonRow(Gone gone, bool controlsFirst, out string why)
        {
            var p = new DwellPage(gone, controlsFirst);
            p.A.Buttons = 1 << (int)CardAct.Buy;
            p.PointAt(p.A, CardAct.Buy);
            p.Rest();
            p.Click(16, true);
            bool bought = p.Called == "Buy:a";
            why = "first click " + p.Called;
            p.Calls.Clear();
            return StartsOver(p, () => p.A.Buttons = 1 << (int)CardAct.SetActive, "SetActive:a", "Set Active in its place", ref why) && bought;
        }

        /// <summary>The pointer jumps from a rested card to B between the tick and the
        /// press.</summary>
        private static bool ClaimPointerMoved(Gone gone, bool controlsFirst, out string why)
        {
            var p = Rested(gone, controlsFirst);
            p.PointAt(p.B, CardAct.Buy);
            p.Click(16, true);
            var q = Rested(gone, controlsFirst);
            q.PointAt(q.B, CardAct.Buy);
            q.Click(16, false);
            why = "in one frame " + p.Called + ", over three " + q.Called;
            return p.Calls.Count == 0 && q.Calls.Count == 0;
        }

        private static bool ClaimLeft(Gone gone, bool controlsFirst, out string why)
        {
            var p = Rested(gone, controlsFirst);
            p.PointAway();
            p.Frame(16);
            p.PointAt(p.A, CardAct.Buy);
            p.Click(16, true);
            why = "back after one look away " + p.Called;
            return p.Calls.Count == 0;
        }

        /// <summary>The time counts after the first frame that saw the card. When that
        /// frame lasts 300 ms, the player saw the card only at its end. When it lasts
        /// 50 ms, a press 150 ms after the first look is refused and one 200 ms after it
        /// counts.</summary>
        private static bool ClaimSlowFrame(Gone gone, bool controlsFirst, out string why)
        {
            var p = new DwellPage(gone, controlsFirst);
            p.Frame(16);
            p.PointAt(p.A, CardAct.Buy);
            p.Frame(16);
            p.Click(300, true);
            DwellPage soon = new DwellPage(gone, controlsFirst), due = new DwellPage(gone, controlsFirst);
            foreach (var page in new[] { soon, due })
            {
                page.PointAt(page.A, CardAct.Buy);
                page.Frame(16);
                page.Frame(50);
            }
            soon.Click(100, true);
            due.Click(150, true);
            why = "after one frame of 300 ms " + p.Called + "; after one of 50 ms, 150 ms from the first look " + soon.Called + ", 200 ms from it " + due.Called;
            return p.Calls.Count == 0 && soon.Calls.Count == 0 && due.Called == "Buy:a";
        }

        private static bool ClaimChildren(Gone gone, bool controlsFirst, out string why)
        {
            var p = new DwellPage(gone, controlsFirst);
            p.PointAtPicture(p.A);
            p.Rest();
            p.PointAt(p.A, CardAct.Preview);
            p.Click(16, true);
            why = "from the picture to the button " + p.Called;
            return p.Called == "Preview:a";
        }

        /// <summary>A press on Preview does not mark the card, and neither does one on Buy that
        /// the rule refuses. A click on the picture marks it, and another takes the mark off.</summary>
        private static bool ClaimOwnClick(Gone gone, bool controlsFirst, out string why)
        {
            var p = new DwellPage(gone, controlsFirst);
            p.PointAt(p.A, CardAct.Preview);
            p.Rest();
            p.Click(16, true);
            var q = new DwellPage(gone, controlsFirst);
            q.PointAt(q.A, CardAct.Buy);
            q.Frame(16);
            q.Click(16, false);
            var s = new DwellPage(gone, controlsFirst);
            s.PointAtPicture(s.A);
            s.Click(16, true);
            string once = s.Marked;
            s.Click(16, false);
            why = "Preview: called " + p.Called + ", marked '" + p.Marked + "'; Buy at once: called " + q.Called + ", marked '" + q.Marked
                  + "'; the picture: marked '" + once + "', then '" + s.Marked + "'";
            return p.Called == "Preview:a" && p.Marked == "" && q.Calls.Count == 0 && q.Marked == "" && once == "a" && s.Marked == "";
        }

        private static bool ClaimSamePaint(Gone gone, bool controlsFirst, out string why)
        {
            var p = new DwellPage(gone, controlsFirst);
            p.PointAt(p.A, CardAct.Buy);
            for (int i = 0; i < 20; i++) { p.Repaints = () => p.Paint(p.A, "a"); p.Frame(16); }
            p.Click(16, true);
            why = "after 20 identical repaints " + p.Called + ", binds " + p.A.Bind.Binds;
            return p.Called == "Buy:a" && p.A.Bind.Binds == 1;
        }

        /// <summary>A press held for frames: an untouched card, and one that only
        /// scrolled under the pointer, fires once; one bound anew fires nothing, also
        /// when it shows the first item again.</summary>
        private static bool ClaimHeld(Gone gone, bool controlsFirst, out string why)
        {
            string[] names = { "untouched", "scrolled", "bound to B", "bound to B and back" };
            bool ok = true;
            why = "";
            for (int i = 0; i < names.Length; i++)
            {
                var p = Rested(gone, controlsFirst);
                p.Frame(16, down: true);
                if (i == 1) p.Repaints = () => p.Scroll += 10f;
                if (i == 2) p.Repaints = () => p.Paint(p.A, "b");
                if (i == 3) p.Repaints = () => { p.Paint(p.A, "b"); p.Paint(p.A, "a"); };
                p.Frame(16);
                p.Frame(300);
                p.Frame(16, up: true);
                why += (i > 0 ? ", " : "") + names[i] + " " + p.Called;
                ok &= p.Called == (i < 2 ? "Buy:a" : "nothing");
            }
            return ok;
        }

        private static bool ClaimHiddenWhileHeld(Gone gone, bool controlsFirst, out string why)
        {
            var p = Rested(gone, controlsFirst);
            p.Frame(16, down: true);
            p.Repaints = () => { p.Hide(p.A); p.Show(p.A); };
            p.Frame(16);
            p.Frame(16, up: true);
            why = "hidden and shown while held " + p.Called;
            return p.Calls.Count == 0;
        }

        private static bool ClaimOnce(Gone gone, bool controlsFirst, out string why)
        {
            var p = Rested(gone, controlsFirst);
            p.Click(16, true);
            string one = p.Called;
            p.ReleaseAgain();
            why = "the release " + one + ", asked again " + p.Called;
            return one == "Buy:a" && p.Called == "Buy:a";
        }

        /// <summary>The pointer stands elsewhere: such a call of each action acts on a
        /// card that was bound long ago.</summary>
        private static bool ClaimSubmit(Gone gone, bool controlsFirst, out string why)
        {
            var p = new DwellPage(gone, controlsFirst);
            p.Rest();
            foreach (var act in CardActs) p.Frame(16, submit: act);
            why = "submitted " + p.Called;
            return p.Called == "Buy:a Preview:a Artist:a SetActive:a";
        }

        /// <summary>Submits in the frame of a rebind, 100 ms after it and 220 ms after
        /// it: Buy and Set Active act at the last only, Preview and Artist at each.</summary>
        private static bool ClaimFreshSubmit(Gone gone, bool controlsFirst, out string why)
        {
            bool ok = true;
            why = "calls at 0, 100 and 220 ms:";
            foreach (var act in CardActs)
            {
                var p = new DwellPage(gone, controlsFirst);
                p.Rest();
                p.Arrives = () => p.Paint(p.A, "b");
                p.Frame(16, submit: act);
                string counts = p.Calls.Count.ToString();
                p.Frame(100, submit: act);
                counts += "," + p.Calls.Count;
                p.Frame(120, submit: act);
                counts += "," + p.Calls.Count;
                why += " " + act + " " + counts;
                ok &= counts == (act == CardAct.Buy || act == CardAct.SetActive ? "0,0,1" : "1,2,3");
            }
            return ok;
        }

        /// <summary>After a visit to the shop, five presses on another page visit no
        /// card, and the dwell is empty.</summary>
        private static bool ClaimOffTab(Gone gone, bool controlsFirst, out string why)
        {
            var p = Rested(gone, controlsFirst);
            int visits = p.Visits;
            p.Shop = false;
            for (int i = 0; i < 5; i++) { p.Frame(16, down: true); p.Frame(16, up: true); }
            why = "visits " + visits + " then " + p.Visits + ", dwell ended " + p.DwellEnded + ", called " + p.Called;
            return visits > 0 && p.Visits == visits && p.DwellEnded && p.Calls.Count == 0;
        }

        /// <summary>The first look off the Shop page ends the dwell, and a press at once
        /// after the return is refused. The cards keep their last hide here, so the
        /// exit alone has to end it.</summary>
        private static bool ClaimExit(Gone gone, bool controlsFirst, out string why)
        {
            var p = Rested(gone, controlsFirst);
            p.Shop = false;
            p.Frame(16);
            bool ended = p.DwellEnded;
            p.Shop = true;
            p.Click(16, true);
            why = "dwell ended " + ended + ", a press at the return " + p.Called;
            return ended && p.Calls.Count == 0;
        }

        /// <summary>The overlay closes over a held press and opens again: the release does
        /// nothing, and neither does a press at once after the return. The cards keep
        /// their last hide here, so the teardown alone has to end the dwell.</summary>
        private static bool ClaimTeardown(Gone gone, bool controlsFirst, out string why)
        {
            var p = Rested(gone, controlsFirst);
            p.Frame(16, down: true);
            p.Close();
            bool ended = p.DwellEnded;
            p.Frame(16, up: true);
            string held = p.Called;
            p.Click(16, true);
            why = "dwell ended " + ended + ", the held press " + held + ", a press at the return " + p.Called;
            return ended && p.Calls.Count == 0;
        }

        /// <summary>1.9 px from the start of the dwell is still the same sight; 2 px is
        /// another one, and so are two moves of 1.9 px.</summary>
        private static bool SmallMoves(out string why)
        {
            var card = new object();
            Func<float, Sight> at = x => new Sight { Card = card, X = x, W = 300f, H = 320f };
            Func<PressDwell> stood = () =>
            {
                var d = new PressDwell();
                d.Look(true, () => at(100f), 1, 0);
                d.Look(true, () => at(100f), 2, 10);
                return d;
            };
            var creeps = stood();
            bool small = creeps.Arms(at(101.9f), 3, 200), creep = creeps.Arms(at(103.8f), 4, 220);
            bool whole = stood().Arms(at(102f), 3, 200);
            why = "1.9 px arms " + small + ", another 1.9 px " + creep + ", 2 px " + whole;
            return small && !creep && !whole;
        }

        private static bool NoCard(out string why)
        {
            var d = new PressDwell();
            d.Look(true, () => new Sight(), 1, 0);
            d.Look(true, () => new Sight(), 2, 10);
            bool arms = d.Arms(new Sight(), 3, 500);
            bool none = d.Fires(new Sight()), card = d.Fires(new Sight { Card = new object() });
            why = "arms " + arms + ", fires for no card " + none + ", for a card " + card + ", stood " + d.Stood(500);
            return !arms && !none && !card && d.Card == null && d.Stood(500) == 0;
        }

        private static void DwellCases(SelfTestResult r)
        {
            string a, b;
            Eq(r, "dwell: the time is 150 ms", PressDwellMs, 150);
            Check(r, "dwell: a move under 2 px is a still card", SmallMoves(out a), a);
            Check(r, "dwell: no card, nothing is armed and nothing fires", NoCard(out a), a);
            Eq(r, "submit: the click guard's time is 0.2 s", ClickGuardSeconds, 0.2f);
            Mutant(r, "mutant dwell-short: a dwell of 149 ms that arms reds the dwell claim",
                   Both(ClaimStoodStill, Gone.Nothing, out a), a, Both(ClaimStoodStill, Gone.Time, out b), b);
            Mutant(r, "mutant dwell-binding: an eye blind to a new binding reds the binding claim",
                   Both(ClaimNewBinding, Gone.Nothing, out a), a, Both(ClaimNewBinding, Gone.Binding, out b), b);
            Mutant(r, "mutant dwell-showing: an eye blind to a hide reds the showing claim",
                   Both(ClaimShownAgain, Gone.Nothing, out a), a, Both(ClaimShownAgain, Gone.Showing, out b), b);
            Mutant(r, "mutant dwell-scroll: an eye blind to a scroll reds the scroll claim",
                   Both(ClaimScrolled, Gone.Nothing, out a), a, Both(ClaimScrolled, Gone.Scroll, out b), b);
            Mutant(r, "mutant dwell-layout: an eye blind to the layout reds the layout claim",
                   Both(ClaimMovedByLayout, Gone.Nothing, out a), a, Both(ClaimMovedByLayout, Gone.Layout, out b), b);
            Mutant(r, "mutant dwell-buttons: an eye blind to the button row reds the button-row claim",
                   Both(ClaimButtonRow, Gone.Nothing, out a), a, Both(ClaimButtonRow, Gone.Buttons, out b), b);
            Mutant(r, "mutant dwell-last-tick: a press that takes the last look's card reds the pointer-moved claim",
                   Both(ClaimPointerMoved, Gone.Nothing, out a), a, Both(ClaimPointerMoved, Gone.Hit, out b), b);
            Mutant(r, "mutant dwell-keeps: a look at no card that keeps the dwell reds the leaving claim",
                   Both(ClaimLeft, Gone.Nothing, out a), a, Both(ClaimLeft, Gone.Leaving, out b), b);
            Mutant(r, "mutant dwell-early: a clock that starts before the picture is out reds the slow-frame claim",
                   Both(ClaimSlowFrame, Gone.Nothing, out a), a, Both(ClaimSlowFrame, Gone.Picture, out b), b);
            Mutant(r, "mutant dwell-per-point: a dwell that ends when the pointer moves reds the children claim",
                   Both(ClaimChildren, Gone.Nothing, out a), a, Both(ClaimChildren, Gone.Children, out b), b);
            Mutant(r, "mutant dwell-repaint: a repaint that counts as a rebind reds the identical-repaint claim",
                   Both(ClaimSamePaint, Gone.Nothing, out a), a, Both(ClaimSamePaint, Gone.Repaint, out b), b);
            Mutant(r, "mutant release-rebound: a release blind to a rebind reds the held claim",
                   Both(ClaimHeld, Gone.Nothing, out a), a, Both(ClaimHeld, Gone.HeldBinding, out b), b);
            Mutant(r, "mutant release-hidden: a release blind to a hide reds the hidden-while-held claim",
                   Both(ClaimHiddenWhileHeld, Gone.Nothing, out a), a, Both(ClaimHiddenWhileHeld, Gone.HeldShowing, out b), b);
            Mutant(r, "mutant release-twice: a press that fires twice reds the once claim",
                   Both(ClaimOnce, Gone.Nothing, out a), a, Both(ClaimOnce, Gone.Once, out b), b);
            Mutant(r, "mutant submit-dwells: a Submit that needs the dwell reds the Submit claim",
                   Both(ClaimSubmit, Gone.Nothing, out a), a, Both(ClaimSubmit, Gone.Submit, out b), b);
            Mutant(r, "mutant submit-no-fresh: a Submit blind to a fresh rebind reds the fresh-Submit claim",
                   Both(ClaimFreshSubmit, Gone.Nothing, out a), a, Both(ClaimFreshSubmit, Gone.Fresh, out b), b);
            Mutant(r, "mutant watch-no-gate: a look that works on every page reds the off-tab claim",
                   Both(ClaimOffTab, Gone.Nothing, out a), a, Both(ClaimOffTab, Gone.Gate, out b), b);
            Mutant(r, "mutant dwell-stays: a dwell that outlives its visit reds the exit claim",
                   Both(ClaimExit, Gone.Nothing, out a), a, Both(ClaimExit, Gone.Exit, out b), b);
            Mutant(r, "mutant dwell-teardown: a dwell that the overlay's teardown leaves reds the teardown claim",
                   Both(ClaimTeardown, Gone.Nothing, out a), a, Both(ClaimTeardown, Gone.Teardown, out b), b);
            Mutant(r, "mutant face-keeps: a card's own click that does not give way to its buttons reds the own-click claim",
                   Both(ClaimOwnClick, Gone.Nothing, out a), a, Both(ClaimOwnClick, Gone.FaceYields, out b), b);
            Mutant(r, "mutant dwell-yields: a look that gives way to the buttons too reds the own-click claim",
                   Both(ClaimOwnClick, Gone.Nothing, out a), a, Both(ClaimOwnClick, Gone.EyeCounts, out b), b);
        }

        // ── Shop fix 8 (HIGH 2): every visible card gets a slot when the plan fits ─

        private delegate Diff PoolDiffFn(Plan held, Plan next, int[] slots, int cap);

        /// <summary>200 faces, 200 name styles and one trail: All wants 401.</summary>
        private static List<Item> FullPools()
        {
            var l = new List<Item>();
            for (int i = 0; i < 200; i++) l.Add(I("face", "fc_p" + i.ToString("000"), 100 + i));
            for (int i = 0; i < 200; i++) l.Add(I("nametag", "nt_p" + i.ToString("000"), 100 + i, rank: i % 4));
            l.Add(I("trail", "tr_last", 50, name: "Last Trail"));
            return l;
        }

        /// <summary>The page's half (RefreshShop): the moves, then each op, a card
        /// made while the pool has room. Returns the (section, sku) cards painted.</summary>
        private static HashSet<string> PaintPool(int[] slots, Diff d, int cap)
        {
            var painted = new HashSet<string>();
            foreach (var m in d.Moves)
            {
                int n = Math.Min(m.Count, slots[(int)m.From]);
                slots[(int)m.From] -= n; slots[(int)m.To] += n;
            }
            foreach (var o in d.Ops)
            {
                if (o.Card == null) continue;
                int s = (int)o.Section, total = 0;
                foreach (int x in slots) total += x;
                while (slots[s] <= o.Index && total < cap) { slots[s]++; total++; }
                if (o.Index < slots[s]) painted.Add(s + ":" + o.Card.It.Sku);
            }
            return painted;
        }

        /// <summary>Both pools full under All, then Trails alone: the trail is
        /// painted, and the pool never passes the cap.</summary>
        private static bool ClaimReclaim(PoolDiffFn diff, out string why)
        {
            var fx = FullPools();
            var slots = new int[SectionCount];
            var d1 = diff(null, Build(In(fx)), (int[])slots.Clone(), CardCap);
            PaintPool(slots, d1, CardCap);
            int full = slots[(int)Sec.Faces] + slots[(int)Sec.Nametags];
            var d2 = diff(d1.Applied, Build(In(fx, CatTrails)), (int[])slots.Clone(), CardCap);
            var painted = PaintPool(slots, d2, CardCap);
            int total = 0;
            foreach (int x in slots) total += x;
            bool shown = painted.Contains((int)Sec.Trails + ":tr_last");
            why = "faces+styles " + full + " trail painted " + shown + " pool " + total;
            return full == CardCap && shown && total <= CardCap;
        }

        /// <summary>All over the cap: the card with no slot is not held as painted,
        /// and the diff counts it, which the page shows and logs.</summary>
        private static bool ClaimUnslotted(PoolDiffFn diff, out string why)
        {
            var d = diff(null, Build(In(FullPools())), new int[SectionCount], CardCap);
            int held = 0;
            for (int s = 0; s < SectionCount; s++) held += d.Applied.Sections[s].Cards.Count;
            why = "held " + held + " unslotted " + d.Unslotted;
            return held == CardCap && d.Unslotted == 1;
        }

        private static Diff MutantPoolNoReclaim(Plan held, Plan next, int[] slots, int cap)
        {
            return Difference(held, next);
        }

        private static Diff MutantPoolHoldsUnslotted(Plan held, Plan next, int[] slots, int cap)
        {
            var d = Difference(held, next, slots, cap);
            for (int s = 0; s < SectionCount; s++)
                if (next.Sections[s].Shown)
                {
                    d.Applied.Sections[s].Cards.Clear();
                    d.Applied.Sections[s].Cards.AddRange(next.Sections[s].Cards);
                }
            return d;
        }

        private static void ReclaimCases(SelfTestResult r)
        {
            string a, b;
            var one = Difference(null, Build(In(Fx(), CatTrails)), new int[SectionCount], CardCap);
            Eq(r, "reclaim: a plan that fits leaves nothing unslotted", one.Unslotted, 0);
            Mutant(r, "mutant pool-no-reclaim: hidden sections keeping their slots reds the reclaim claim",
                   ClaimReclaim(Difference, out a), a, ClaimReclaim(MutantPoolNoReclaim, out b), b);
            Mutant(r, "mutant pool-holds-unslotted: holding a card with no slot as painted reds the unslotted claim",
                   ClaimUnslotted(Difference, out a), a, ClaimUnslotted(MutantPoolHoldsUnslotted, out b), b);
        }

        // ── Shop fix 8 (MEDIUM 1), shop fix 9 (rules 4, 9 and 13): an open picker follows a refresh ─

        /// <summary>What a mutant of the picker does not see.</summary>
        private enum Unseen { Nothing, New, RosterAndTicks, ClickPaint, Search, Count }

        /// <summary>The page's half of the artist picker: a click picks and paints, a
        /// refresh plans from the ticks, settles, and paints only when what the picker
        /// shows has moved. The rows on the screen come from the real filter; on a mutant
        /// another filter, which misses a part, says whether to paint.</summary>
        private sealed class PickerPage
        {
            private readonly ArtistFilter filter, judge;
            private readonly Unseen unseen;
            private bool open;

            internal readonly List<Item> Items = Fx();
            internal List<string> Newest = new List<string>();
            internal string Search = "";   // typed into the picker
            internal string Rows = "";   // what the open picker shows
            internal string Count = "";
            internal int Paints;         // since it opened

            internal PickerPage(Unseen unseen)
            {
                this.unseen = unseen;
                filter = new ArtistFilter(k => unseen == Unseen.Search || Keeps(k));
                judge = unseen == Unseen.New || unseen == Unseen.RosterAndTicks || unseen == Unseen.Count ? new ArtistFilter(Keeps) : filter;
            }

            private bool Keeps(string key) { return key.IndexOf(Search, StringComparison.OrdinalIgnoreCase) >= 0; }

            internal void Open()
            {
                Refresh();
                open = true;
                Paint(true);
                Paints = 0;
            }

            internal void Click(string key)
            {
                filter.Pick(key);
                if (judge != filter && unseen != Unseen.RosterAndTicks) judge.Pick(key);
                Paint(unseen != Unseen.ClickPaint);
            }

            internal void Refresh()
            {
                var plan = Build(In(Items, artists: filter.Ticked, newest: Newest));
                filter.Settle(Newest.Count > 0, plan.ArtistRoster, plan.ArtistsKept);
                if (unseen == Unseen.New) judge.Settle(false, plan.ArtistRoster, plan.ArtistsKept);
                if (unseen == Unseen.RosterAndTicks) judge.Settle(Newest.Count > 0, null, null);
                if (unseen == Unseen.Count) judge.Settle(Newest.Count > 0, plan.ArtistRoster.FindAll(Keeps), plan.ArtistsKept);
                if (open && judge.Moved()) Paint(true);
            }

            private void Paint(bool recorded)
            {
                Paints++;
                var rows = new List<string>();
                var all = filter.Choices();
                foreach (var key in all.FindAll(Keeps))
                    rows.Add((filter.IsTicked(key) ? "[X] " : "[ ] ") + (key == AllFilter ? "All" : key == NewFilter ? "New" : key));
                Rows = string.Join(", ", rows);
                Count = rows.Count + " of " + all.Count;
                if (recorded) judge.NotePaint();
            }
        }

        /// <summary>New arrives after the picker opened: one paint shows it.</summary>
        private static bool ClaimNewArrives(Unseen unseen, out string why)
        {
            var p = new PickerPage(unseen);
            p.Open();
            p.Newest = new List<string> { "fc_four" };
            p.Refresh();
            why = "paints " + p.Paints + ", rows " + p.Rows;
            return p.Paints == 1 && p.Rows == "[X] All, [ ] New, [ ] Nix, [ ] Ola, [ ] House";
        }

        /// <summary>The ticked artist leaves the list and the filter clears: one paint
        /// shows the shorter roster with All ticked again.</summary>
        private static bool ClaimArtistLeaves(Unseen unseen, out string why)
        {
            var p = new PickerPage(unseen);
            p.Open();
            p.Click("Nix");
            p.Refresh();
            string before = p.Rows;
            int paints = p.Paints;
            p.Items.RemoveAll(it => it.ArtistName == "Nix");
            p.Refresh();
            why = "rows " + before + " then " + p.Rows + ", paints " + paints + " then " + p.Paints;
            return before == "[ ] All, [X] Nix, [ ] Ola, [ ] House" && p.Rows == "[X] All, [ ] Ola, [ ] House" && p.Paints == paints + 1;
        }

        /// <summary>An ordinary tick paints once over the click and its refresh.</summary>
        private static bool ClaimOnePaint(Unseen unseen, out string why)
        {
            var p = new PickerPage(unseen);
            p.Open();
            p.Click("Nix");
            p.Refresh();
            why = "paints " + p.Paints + ", rows " + p.Rows;
            return p.Paints == 1 && p.Rows == "[ ] All, [X] Nix, [ ] Ola, [ ] House";
        }

        /// <summary>New is picked while none of the newest faces stands in the list: the
        /// refresh takes the pick back, and a second paint shows All ticked.</summary>
        private static bool ClaimRejectedPick(Unseen unseen, out string why)
        {
            var p = new PickerPage(unseen) { Newest = new List<string> { "fc_not_here" } };
            p.Open();
            p.Click(NewFilter);
            string clicked = p.Rows;
            p.Refresh();
            why = "after the click " + clicked + ", after the refresh " + p.Rows + ", paints " + p.Paints;
            return clicked == "[ ] All, [X] New, [ ] Nix, [ ] Ola, [ ] House"
                   && p.Rows == "[X] All, [ ] New, [ ] Nix, [ ] Ola, [ ] House" && p.Paints == 2;
        }

        /// <summary>The picker's search keeps one name, and the player presses its row. A
        /// refresh that brings a new name for one that the search hides paints nothing.</summary>
        private static bool ClaimHiddenName(Unseen unseen, out string why)
        {
            var p = new PickerPage(unseen) { Search = "nix" };
            p.Open();
            p.Items.RemoveAll(it => it.ArtistName == "Ola");
            p.Items.Add(I("face", "fc_late", 200, artist: "Pia"));
            p.Refresh();
            why = "paints " + p.Paints + ", rows " + p.Rows + ", " + p.Count;
            return p.Paints == 0 && p.Rows == "[ ] Nix" && p.Count == "1 of 4";
        }

        /// <summary>A name that the search hides leaves the list: one paint shows the new
        /// count above the same row.</summary>
        private static bool ClaimHiddenCount(Unseen unseen, out string why)
        {
            var p = new PickerPage(unseen) { Search = "nix" };
            p.Open();
            string before = p.Count;
            p.Items.RemoveAll(it => it.ArtistName == "Ola");
            p.Refresh();
            why = "paints " + p.Paints + ", rows " + p.Rows + ", " + before + " then " + p.Count;
            return p.Paints == 1 && p.Rows == "[ ] Nix" && before == "1 of 4" && p.Count == "1 of 3";
        }

        /// <summary>Two refreshes of a page with a ticked name, and nothing new.</summary>
        private static bool NothingChanged(out string why)
        {
            var p = new PickerPage(Unseen.Nothing);
            p.Open();
            p.Click("Ola");
            p.Refresh();
            int paints = p.Paints;
            p.Refresh();
            p.Refresh();
            why = "paints " + paints + " then " + p.Paints + ", rows " + p.Rows;
            return p.Paints == paints;
        }

        /// <summary>The same ticks in another order say nothing new; a tick less does.</summary>
        private static bool TickOrder(out string why)
        {
            var roster = new List<string> { "Nix", "Ola", HouseArtist };
            var f = new ArtistFilter(k => true);
            f.Settle(false, roster, new List<string> { "Nix", "Ola" });
            f.NotePaint();
            f.Settle(false, roster, new List<string> { "Ola", "Nix" });
            bool order = f.Moved();
            f.Settle(false, roster, new List<string> { "Ola" });
            bool less = f.Moved();
            why = "another order differs " + order + ", a tick less differs " + less;
            return !order && less;
        }

        private static void PickerCases(SelfTestResult r)
        {
            string a, b;
            Check(r, "picker: a refresh that changes nothing paints nothing", NothingChanged(out a), a);
            Check(r, "picker: names ticked in another order are the same rows", TickOrder(out a), a);
            Mutant(r, "mutant picker-no-new: rows blind to New red the new-arrives claim",
                   ClaimNewArrives(Unseen.Nothing, out a), a, ClaimNewArrives(Unseen.New, out b), b);
            Mutant(r, "mutant picker-stale-roster: rows blind to the roster and the ticks red the artist-leaves claim",
                   ClaimArtistLeaves(Unseen.Nothing, out a), a, ClaimArtistLeaves(Unseen.RosterAndTicks, out b), b);
            Mutant(r, "mutant picker-click-unseen: a click's paint that is not recorded reds the one-paint claim",
                   ClaimOnePaint(Unseen.Nothing, out a), a, ClaimOnePaint(Unseen.ClickPaint, out b), b);
            Mutant(r, "mutant picker-tick-stays: a click's paint that is not recorded reds the rejected-pick claim",
                   ClaimRejectedPick(Unseen.Nothing, out a), a, ClaimRejectedPick(Unseen.ClickPaint, out b), b);
            Mutant(r, "mutant picker-whole-roster: a paint for a name that the search hides reds the hidden-name claim",
                   ClaimHiddenName(Unseen.Nothing, out a), a, ClaimHiddenName(Unseen.Search, out b), b);
            Mutant(r, "mutant picker-old-count: rows blind to the number of names red the hidden-count claim",
                   ClaimHiddenCount(Unseen.Nothing, out a), a, ClaimHiddenCount(Unseen.Count, out b), b);
        }

        // ── Shop fix 9 (rules 2, 10 and 11): what the player wears stands first and has a place ─

        private delegate Plan PlanFn(PlanInput inp);
        private delegate HashSet<string> FaceFn(IEnumerable<FacePart> selected, IEnumerable<FacePart> parts);

        /// <summary>The pool before the plan that a claim looks at.</summary>
        private enum Before { Empty, FullUnderAll, FullInAnother }
        private static readonly Before[] Histories = { Before.Empty, Before.FullUnderAll, Before.FullInAnother };

        private static PlanInput Wearing(Worn w, PlanInput inp) { inp.Worn = w; return inp; }
        private static List<string> L(params string[] skus) { return new List<string>(skus); }
        /// <summary>How many cards of a section the player wears. Without a press they lead it.</summary>
        private static int Pins(Section s) { return s.Cards.FindAll(c => c.Worn).Count; }

        /// <summary>The page's half (RefreshShop), slot by slot: the moves, then the
        /// ops, a card made while the pool has room. It keeps what every slot shows.</summary>
        private sealed class PoolPage
        {
            private readonly PoolDiffFn diff;
            private readonly List<string>[] slots = new List<string>[SectionCount];   // the sku that each slot shows; null: released
            private Plan held;
            private bool[] shown = new bool[SectionCount];
            internal int Unslotted;

            internal PoolPage(PoolDiffFn diff)
            {
                this.diff = diff;
                for (int s = 0; s < SectionCount; s++) slots[s] = new List<string>();
            }

            /// <summary>The cards that exist.</summary>
            internal int Made { get { int n = 0; foreach (var l in slots) n += l.Count; return n; } }

            /// <summary>The plan that the page holds as painted.</summary>
            internal Plan Held { get { return held; } }

            internal void Refresh(Plan next)
            {
                var counts = new int[SectionCount];
                for (int s = 0; s < SectionCount; s++) counts[s] = slots[s].Count;
                var d = diff(held, next, counts, CardCap);
                foreach (var m in d.Moves)
                    for (int i = 0; i < m.Count && slots[(int)m.From].Count > 0; i++)
                    {
                        slots[(int)m.From].RemoveAt(slots[(int)m.From].Count - 1);
                        slots[(int)m.To].Add(null);
                    }
                foreach (var o in d.Ops)
                {
                    var at = slots[(int)o.Section];
                    if (o.Card == null) { if (o.Index < at.Count) at[o.Index] = null; continue; }
                    while (at.Count <= o.Index && Made < d.Room) at.Add(null);
                    if (o.Index < at.Count) at[o.Index] = o.Card.It.Sku;
                }
                held = d.Applied;
                shown = d.Shown;
                Unslotted = d.Unslotted;
            }

            /// <summary>The cards that a shown section has on the screen, in order.</summary>
            internal List<string> On(Sec s) { return shown[(int)s] ? slots[(int)s].FindAll(x => x != null) : new List<string>(); }

            internal int OnScreen { get { int n = 0; for (int s = 0; s < SectionCount; s++) n += On((Sec)s).Count; return n; } }

            /// <summary>The plan that is held as painted is what the slots show, so the
            /// next difference starts from the truth.</summary>
            internal bool Honest()
            {
                for (int s = 0; s < SectionCount; s++)
                {
                    var cards = held.Sections[s].Cards;
                    if (cards.Count > slots[s].Count) return false;
                    for (int i = 0; i < slots[s].Count; i++)
                        if (slots[s][i] != (i < cards.Count ? cards[i].It.Sku : null)) return false;
                }
                return true;
            }
        }

        /// <summary>A page with one of the three histories, nothing worn yet.</summary>
        private static PoolPage After(Before history, PoolDiffFn diff, List<Item> items, int another)
        {
            var page = new PoolPage(diff);
            if (history == Before.FullUnderAll) page.Refresh(Build(In(items)));
            if (history == Before.FullInAnother) page.Refresh(Build(In(items, another)));
            return page;
        }

        /// <summary>420 faces, and n map colours that share one name, description and
        /// price; the first `dear` of them cost more than the rest.</summary>
        private static List<Item> ManyMaps(int n, int dear)
        {
            var l = new List<Item>();
            for (int i = 0; i < 420; i++) l.Add(I("face", "fc_p" + i.ToString("000"), 100));
            for (int i = 0; i < n; i++)
                l.Add(I("color", "mc_p" + i.ToString("000"), i < dear ? 900 : 100, name: "Same", desc: "The same text"));
            return l;
        }
        private static List<string> MapSkus(int n)
        {
            var l = new List<string>();
            for (int i = 0; i < n; i++) l.Add("mc_p" + i.ToString("000"));
            return l;
        }

        /// <summary>One map colour is worn and 450 cheaper ones read the same: it
        /// leads its section and is painted.</summary>
        private static bool ClaimManyCheaper(PlanFn build, out string why)
        {
            bool ok = true;
            why = "";
            foreach (var history in Histories)
                foreach (int cat in new[] { CatMaps, CatAll })
                {
                    var items = ManyMaps(451, 1);
                    var page = After(history, Difference, items, CatCosmetics);
                    bool full = history == Before.Empty || page.Made == CardCap;
                    page.Refresh(build(Wearing(new Worn { MapColors = L("mc_p000") }, In(items, cat))));
                    var maps = page.On(Sec.Colors);
                    string first = maps.Count > 0 ? maps[0] : "none";
                    why += history + "/" + cat + " first " + first + " on screen " + page.OnScreen + "; ";
                    ok &= full && first == "mc_p000" && page.OnScreen == CardCap && page.Honest();
                }
            return ok;
        }

        /// <summary>Worn items that a search, an artist tick or both leave out lead
        /// their section all the same; the tick's own rule does not count them.</summary>
        private static bool ClaimFilteredOut(PlanFn build, out string why)
        {
            Func<string, string, string> faces = (search, artist) => J(Skus(build(Wearing(new Worn { Faces = L("fc_four") },
                In(Fx(), search: search, artists: artist == null ? L() : L(artist), newest: L("nt_bold"))))[Sec.Faces]));
            string searched = faces("fc_three", null), ticked = faces("", "Ola"), both = faces("fc_three", "Ola"), none = faces("zzz", null);
            string back = faces("", NewFilter);   // the newest answer has no face of the list: all of them show
            why = "search " + searched + " tick " + ticked + " both " + both + " no match " + none + " empty tick " + back;
            return searched == "fc_four,fc_three" && ticked == "fc_four,fc_three" && both == "fc_four,fc_three" && none == "fc_four"
                   && back == "fc_four,fc_two,fc_three,fc_one";
        }

        /// <summary>A category shows the worn items of its own sections only.</summary>
        private static bool ClaimOwnCategory(PlanFn build, out string why)
        {
            var w = new Worn { Trail = "tr_comet", Faces = L("fc_four") };
            var maps = build(Wearing(w, In(Fx(), CatMaps)));
            var trails = build(Wearing(w, In(Fx(), CatTrails)));
            why = "";
            foreach (var s in maps.Sections) if (s.Shown) why += s.Id + " pins " + Pins(s) + "; ";
            bool mapsOnly = why == "Colors pins 0; ";
            why += "trails " + J(Skus(trails[Sec.Trails]));
            return mapsOnly && !trails[Sec.Faces].Shown && J(Skus(trails[Sec.Trails])) == "tr_comet,tr_mist,tr_dust";
        }

        /// <summary>Owned items, a running preview, the selected card and Hide Gold are
        /// not worn; a dance and a utility never are.</summary>
        private static bool ClaimNotWorn(PlanFn build, out string why)
        {
            var fx = Fx();
            foreach (var it in fx) if (it.Sku == "mc_custom") it.Owned = true;
            var w = new Worn { Trail = "dn_spin", PlayerEffect = "util_hide_gold", MapColors = L("dn_spin", "util_hide_gold") };
            var p = build(Wearing(w, In(fx, selected: "nt_glow", active: x => x.Sku == "util_hide_gold", prev: x => x.Sku == "tr_comet")));
            int pins = 0;
            foreach (var s in p.Sections) pins += Pins(s);
            why = "pins " + pins + " colours " + J(Skus(p[Sec.Colors])) + "; ";
            return pins == 0 && J(Skus(p[Sec.Colors])) == "mc_gold,mc_sky,mc_custom";
        }

        /// <summary>Several worn at once: each leads, in the section's order.</summary>
        private static bool ClaimMultiEquip(PlanFn build, out string why)
        {
            var p = build(Wearing(new Worn { MapColors = L("mc_custom", "mc_sky"), Nametags = L("nt_glow", "nt_red") }, In(Fx())));
            string maps = J(Skus(p[Sec.Colors])), styles = J(Skus(p[Sec.Nametags]));
            why = "colours " + maps + " styles " + styles;
            return maps == "mc_sky,mc_custom,mc_gold" && styles == "nt_red,nt_glow,nt_bold,nt_neon"
                   && Pins(p[Sec.Colors]) == 2 && Pins(p[Sec.Nametags]) == 2;
        }

        /// <summary>A face part is worn when its slot and its id are the selected ones;
        /// both details count.</summary>
        private static bool ClaimFace(FaceFn map, out string why)
        {
            var parts = new List<FacePart>
            {
                new FacePart { Sku = "fc_one", Slot = 0, Id = 1000 }, new FacePart { Sku = "fc_two", Slot = 1, Id = 1001 },
                new FacePart { Sku = "fc_three", Slot = 2, Id = 1002 }, new FacePart { Sku = "fc_four", Slot = 2, Id = 1003 },
            };
            // the mouth's id is a detail's: no mouth of the catalogue is selected
            var crossed = new List<FacePart> { new FacePart { Slot = 0, Id = 1000 }, new FacePart { Slot = 1, Id = 1002 }, new FacePart { Slot = 2, Id = 0 }, new FacePart { Slot = 2, Id = 1003 } };
            var details = new List<FacePart> { new FacePart { Slot = 0, Id = 3 }, new FacePart { Slot = 1, Id = 4 }, new FacePart { Slot = 2, Id = 1002 }, new FacePart { Slot = 2, Id = 1003 } };
            string one = J(Skus(Build(Wearing(new Worn { Faces = map(crossed, parts) }, In(Fx())))[Sec.Faces]));
            string two = J(Skus(Build(Wearing(new Worn { Faces = map(details, parts) }, In(Fx())))[Sec.Faces]));
            why = "crossed " + one + " details " + two;
            return one == "fc_one,fc_four,fc_two,fc_three" && two == "fc_three,fc_four,fc_two,fc_one";
        }

        /// <summary>An answer without a title sku: its name pins the one title that
        /// carries it, and none when two do. With a sku the name says nothing.</summary>
        private static bool ClaimLegacyName(PlanFn build, out string why)
        {
            var items = new List<Item>
            {
                I("title", "tt_a", 100, name: "Champion"), I("title", "tt_b", 200, name: "Champion"), I("title", "tt_c", 300, name: "Solo"),
                I("trail", "tr_a", 50, name: "Solo"),
            };
            Func<string, string, string> pinned = (sku, name) =>
            {
                var l = new List<string>();
                foreach (var s in build(Wearing(new Worn { TitleSku = sku, TitleName = name }, In(items))).Sections)
                    for (int i = 0; i < Pins(s); i++) l.Add(s.Cards[i].It.Sku);
                return J(l);
            };
            string one = pinned(null, "Solo"), two = pinned(null, "Champion"), bySku = pinned("tt_b", "Champion"), gone = pinned("tt_gone", "Solo");
            why = "one '" + one + "' two '" + two + "' sku '" + bySku + "' unknown sku '" + gone + "'";
            return one == "tt_c" && two == "" && bySku == "tt_b" && gone == "";
        }

        /// <summary>A worn rung stands in its ladder's entry alone while the ladders
        /// show; with a search they go, and it is a pinned card.</summary>
        private static bool ClaimFoldedRung(PlanFn build, out string why)
        {
            var w = new Worn { TitleSku = "tt_rung" };
            var all = build(Wearing(w, In(Fx())));
            var searched = build(Wearing(w, In(Fx(), search: "zzz")));
            string cards = J(Skus(all[Sec.TitlesPaid])), found = J(Skus(searched[Sec.TitlesPaid]));
            why = "with the ladders " + cards + " with a search " + found;
            return all.LaddersShown && cards == "tt_paid_two,bd_odd,tt_paid" && Pins(all[Sec.TitlesPaid]) == 0
                   && !searched.LaddersShown && found == "tt_rung" && Pins(searched[Sec.TitlesPaid]) == 1;
        }

        /// <summary>The first sections fill the pool; the worn trail and the worn cursor
        /// colour of later ones are painted all the same.</summary>
        private static bool ClaimLaterSection(PoolDiffFn diff, out string why)
        {
            var items = FullPools();
            items.Add(I("cursor_color", "cu_last", 50));
            for (int i = 0; i < 420; i++) items.Add(I("color", "mc_p" + i.ToString("000"), 100));
            bool ok = true;
            why = "";
            foreach (var history in Histories)
            {
                var page = After(history, diff, items, CatMaps);
                bool full = history == Before.Empty || page.Made == CardCap;
                page.Refresh(Build(Wearing(new Worn { Trail = "tr_last", CursorColor = "cu_last" }, In(items))));
                string trail = J(page.On(Sec.Trails)), cursor = J(page.On(Sec.Cursors));
                why += history + " trail '" + trail + "' cursor '" + cursor + "' on screen " + page.OnScreen + " without a place " + page.Unslotted + "; ";
                ok &= full && trail == "tr_last" && cursor == "cu_last" && page.OnScreen == CardCap && page.Made == CardCap
                      && page.On(Sec.Faces).Count == 200 && page.On(Sec.Nametags).Count == 198 && page.Unslotted == 422 && page.Honest();
            }
            return ok;
        }

        /// <summary>450 worn map colours: each is painted, and no other card is.</summary>
        private static bool ClaimManyWorn(PoolDiffFn diff, out string why)
        {
            bool ok = true;
            why = "";
            foreach (var history in Histories)
                foreach (int cat in new[] { CatMaps, CatAll })
                {
                    var items = ManyMaps(470, 450);
                    var page = After(history, diff, items, CatCosmetics);
                    bool full = history == Before.Empty || page.Made == CardCap;
                    page.Refresh(Build(Wearing(new Worn { MapColors = MapSkus(450) }, In(items, cat))));
                    bool each = J(page.On(Sec.Colors)) == J(MapSkus(450));
                    why += history + "/" + cat + " worn painted " + page.On(Sec.Colors).Count + " on screen " + page.OnScreen + "; ";
                    ok &= full && each && page.OnScreen == 450 && page.Made == 450 && page.Honest();
                }
            return ok;
        }

        /// <summary>The pool once grew to 450; the next plan has two pins, so the other
        /// cards get no more than the cap leaves.</summary>
        private static bool ClaimShrink(PoolDiffFn diff, out string why)
        {
            bool ok = true;
            why = "";
            foreach (var history in Histories)
                foreach (int cat in new[] { CatMaps, CatAll })
                {
                    var items = ManyMaps(470, 450);
                    var page = After(history, diff, items, CatCosmetics);
                    page.Refresh(Build(Wearing(new Worn { MapColors = MapSkus(450) }, In(items, cat))));
                    int grown = page.Made;
                    page.Refresh(Build(Wearing(new Worn { MapColors = L("mc_p007", "mc_p003") }, In(items, cat))));
                    var maps = page.On(Sec.Colors);
                    bool led = maps.Count >= 2 && maps[0] == "mc_p003" && maps[1] == "mc_p007";
                    why += history + "/" + cat + " made " + grown + " on screen " + page.OnScreen + " led " + led + "; ";
                    ok &= grown == 450 && led && page.OnScreen == CardCap && page.Honest();
                }
            return ok;
        }

        /// <summary>Plans in a chance order (a fixed seed), in one category or in all, with
        /// more worn cards than the cap or fewer. After each one the worn cards of the
        /// shown sections stand first, the others fill what those leave of the cap and
        /// take no place more, and what is held as painted is what the slots show.</summary>
        private static bool ClaimAnyOrder(PoolDiffFn diff, out string why)
        {
            var items = ManyMaps(470, 450);
            for (int i = 0; i < 90; i++) items.Add(I("trail", "tr_p" + i.ToString("000"), 100));
            var chance = new Random(14);
            var page = new PoolPage(diff);
            int[] cats = { CatAll, CatMaps, CatCosmetics, CatTrails }, worn = { 0, 2, 150, 399, 400, 401, 450 };
            int grown = 0;
            for (int step = 0; step < 60; step++)
            {
                int cat = cats[chance.Next(cats.Length)], n = worn[chance.Next(worn.Length)];
                var plan = Build(Wearing(new Worn { MapColors = MapSkus(n), Trail = "tr_p007" },
                                         In(items, cat, search: chance.Next(4) == 0 ? "Same" : "")));
                page.Refresh(plan);
                int pins = 0, cards = 0;
                bool led = true;
                foreach (var s in plan.Sections)
                {
                    if (!s.Shown) continue;
                    int first = Pins(s);
                    pins += first;
                    cards += s.Cards.Count;
                    var on = page.On(s.Id);
                    for (int i = 0; i < first; i++) led &= i < on.Count && on[i] == s.Cards[i].It.Sku;
                }
                int want = Math.Min(cards, Math.Max(CardCap, pins));
                grown = Math.Max(grown, page.Made);
                if (led && page.OnScreen == want && page.Honest()) continue;
                why = "plan " + step + " (category " + cat + ", " + n + " worn colours): on screen " + page.OnScreen + " of " + want
                      + ", led " + led + ", honest " + page.Honest();
                return false;
            }
            why = "60 plans, the pool grew to " + grown;
            return grown > CardCap;
        }

        /// <summary>The order of the rest, and which cards carry the mark.</summary>
        private static bool PinOrder(out string why)
        {
            var p = Build(Wearing(new Worn { Trail = "tr_comet", TitleSku = "tt_free", PlayerColor = "pc_ember", CursorColor = "cu_ice",
                                             PlayerEffect = "pe_halo", Nametags = L("nt_neon") }, In(Fx())));
            string trails = J(Skus(p[Sec.Trails])), free = J(Skus(p[Sec.TitlesFree])), styles = J(Skus(p[Sec.Nametags]));
            var marked = new List<string>();
            bool first = true;
            foreach (var s in p.Sections)
                for (int i = 0; i < s.Cards.Count; i++)
                {
                    if (s.Cards[i].Pinned) marked.Add(s.Cards[i].It.Sku);
                    first &= s.Cards[i].Worn == (i < Pins(s));
                }
            bool same = p.Total == Build(In(Fx())).Total;
            why = "trails " + trails + " free " + free + " styles " + styles + " marked " + J(marked) + " the first ones " + first + " none twice " + same;
            return trails == "tr_comet,tr_mist,tr_dust" && free == "tt_free,tt_free_owned" && styles == "nt_neon,nt_bold,nt_red,nt_glow"
                   && J(marked) == "nt_neon,tt_free,tr_comet,pc_ember,cu_ice,pe_halo" && first && same;
        }

        // The mutants: the shipped rule with one part of it undone.

        private static Plan MutantPinNone(PlanInput inp) { return Build(Wearing(null, inp)); }

        private static Plan MutantPinAfterFilters(PlanInput inp)
        {
            var p = Build(inp);
            var plain = Build(Wearing(null, inp));
            for (int s = 0; s < SectionCount; s++)
            {
                var sec = p.Sections[s];
                var passed = Skus(plain.Sections[s]);
                sec.Cards.RemoveAll(c => c.Worn && !passed.Contains(c.It.Sku));
                sec.Shown = sec.Cards.Count > 0;
            }
            return p;
        }

        /// <summary>Every worn item of the catalogue as a card, whatever took it out.</summary>
        private static Plan MutantPinWhatLeft(PlanInput inp)
        {
            var p = Build(inp);
            foreach (var it in inp.Items)
            {
                int s = SectionOfKind(it.Kind);
                if (s < 0 || !IsWorn(it, inp.Worn, TitleWorn(inp.Worn, inp.Items))) continue;
                if (s == (int)Sec.TitlesFree && it.Price > 0) s = (int)Sec.TitlesPaid;
                var sec = p.Sections[s];
                if (Skus(sec).Contains(it.Sku)) continue;
                sec.Cards.Insert(0, new Card { It = it, Key = KeyOf(it), State = StateOf(it, inp), Worn = true, Pinned = true });
                sec.Shown = true;
            }
            return p;
        }

        /// <summary>The plan with more cards pinned than the rule pins.</summary>
        private static Plan PinMore(PlanInput inp, Func<Item, bool> also)
        {
            var p = Build(inp);
            foreach (var sec in p.Sections)
                for (int i = Pins(sec), first = i; i < sec.Cards.Count; i++)
                {
                    var c = sec.Cards[i];
                    if (!also(c.It)) continue;
                    c.Worn = c.Pinned = true;
                    sec.Cards.RemoveAt(i);
                    sec.Cards.Insert(first++, c);
                }
            return p;
        }

        private static Plan MutantPinFirstOnly(PlanInput inp)
        {
            var w = new Worn { MapColors = new List<string>(), Nametags = new List<string>() };
            foreach (var sku in inp.Worn.MapColors) { w.MapColors.Add(sku); break; }
            foreach (var sku in inp.Worn.Nametags) { w.Nametags.Add(sku); break; }
            return Build(Wearing(w, inp));
        }

        private static Plan MutantPinNameTwice(PlanInput inp)
        {
            return PinMore(inp, it => it.Kind == "title" && string.IsNullOrEmpty(inp.Worn.TitleSku) && it.Name == inp.Worn.TitleName);
        }

        private static HashSet<string> MutantPinAnySlot(IEnumerable<FacePart> selected, IEnumerable<FacePart> parts)
        {
            var skus = new HashSet<string>();
            foreach (var p in parts) foreach (var s in selected) if (p.Id == s.Id) skus.Add(p.Sku);
            return skus;
        }

        private static Diff MutantSlotsInOrder(Plan held, Plan next, int[] slots, int cap)
        {
            foreach (var s in next.Sections) foreach (var c in s.Cards) c.Worn = c.Pinned = false;
            return Difference(held, next, slots, cap);
        }

        private static Diff MutantSlotsHardCap(Plan held, Plan next, int[] slots, int cap)
        {
            var d = Difference(held, next, slots, cap);
            d.Room = cap;
            return d;
        }

        private static Diff MutantSlotsGrownForAll(Plan held, Plan next, int[] slots, int cap)
        {
            int made = 0;
            foreach (int n in slots) made += n;
            return Difference(held, next, slots, Math.Max(cap, made));
        }

        private static void PinCases(SelfTestResult r)
        {
            string a, b;
            Check(r, "pins: a worn item leads its section and the rest keep their order", PinOrder(out a), a);
            Mutant(r, "mutant pin-none: a plan that only sorts reds the many-cheaper claim",
                   ClaimManyCheaper(Build, out a), a, ClaimManyCheaper(MutantPinNone, out b), b);
            Mutant(r, "mutant pin-after-filters: pins taken after the filters red the filtered-out claim",
                   ClaimFilteredOut(Build, out a), a, ClaimFilteredOut(MutantPinAfterFilters, out b), b);
            Mutant(r, "mutant pin-every-category: pins of another category red the category claim",
                   ClaimOwnCategory(Build, out a), a, ClaimOwnCategory(MutantPinWhatLeft, out b), b);
            // each of the four is a mutant of its own: one that stays green fails the case
            bool green = false;
            string all = "";
            foreach (var also in new Func<Item, bool>[]
                     { x => x.Owned, x => x.Sku == "tr_comet", x => x.Sku == "nt_glow", x => x.Sku == "util_hide_gold" })
            {
                green |= ClaimNotWorn(inp => PinMore(inp, also), out b);
                all += b;
            }
            Mutant(r, "mutant pin-not-worn: ownership, preview, selection or Hide Gold as a pin reds the not-worn claim",
                   ClaimNotWorn(Build, out a), a, green, all);
            Mutant(r, "mutant pin-first-only: one pin of several reds the multi-equip claim",
                   ClaimMultiEquip(Build, out a), a, ClaimMultiEquip(MutantPinFirstOnly, out b), b);
            Mutant(r, "mutant pin-any-slot: a face part matched by its id alone reds the face claim",
                   ClaimFace(WornFaces, out a), a, ClaimFace(MutantPinAnySlot, out b), b);
            Mutant(r, "mutant pin-name-twice: a legacy name that two titles carry reds the legacy-name claim",
                   ClaimLegacyName(Build, out a), a, ClaimLegacyName(MutantPinNameTwice, out b), b);
            Mutant(r, "mutant pin-rung-twice: a worn rung as a card beside its ladder entry reds the folded-rung claim",
                   ClaimFoldedRung(Build, out a), a, ClaimFoldedRung(MutantPinWhatLeft, out b), b);
            Mutant(r, "mutant slots-in-order: places given in section order red the later-section claim",
                   ClaimLaterSection(Difference, out a), a, ClaimLaterSection(MutantSlotsInOrder, out b), b);
            Mutant(r, "mutant slots-hard-cap: a pool that never passes 400 reds the many-worn claim",
                   ClaimManyWorn(Difference, out a), a, ClaimManyWorn(MutantSlotsHardCap, out b), b);
            Mutant(r, "mutant slots-grown-for-all: ordinary cards in the grown places red the shrink claim",
                   ClaimShrink(Difference, out a), a, ClaimShrink(MutantSlotsGrownForAll, out b), b);
            Mutant(r, "mutant slots-any-order: ordinary cards in the grown places red the any-order claim",
                   ClaimAnyOrder(Difference, out a), a, ClaimAnyOrder(MutantSlotsGrownForAll, out b), b);
        }

        // ── Shop fix 9 (rules 1 and 2): a press on the page moves no card ───

        /// <summary>What a mutant of the hold gets wrong.</summary>
        private enum HoldFault { None, NoHold, EachPress, KeepsOn, LiveLists, ForgetsJoined, HiddenToo, TicksOfBefore }

        /// <summary>The page with the shipped hold, or with it told one thing wrong, and
        /// what the player wears. An equip changes that set in place, as the page's does;
        /// one from elsewhere changes it without a press.</summary>
        private sealed class WearingPage
        {
            private readonly PinHold hold = new PinHold();
            private readonly PoolPage pool;
            private readonly HoldFault fault;
            private readonly PlanFn build;
            private Worn atPress;   // EachPress: what was worn at the last press; LiveLists: at the first, in the lists that the equip changes
            private Plan first;     // ForgetsJoined: the plan that was painted at the first press
            internal readonly Worn On = new Worn { MapColors = L(), Nametags = L(), Faces = L() };
            /// <summary>The artist ticks that the last plan left, as the page takes them over.</summary>
            internal List<string> Ticked;

            internal WearingPage(HoldFault fault, PlanFn build) : this(fault, build, Difference) { }
            internal WearingPage(HoldFault fault, PlanFn build, PoolDiffFn diff) { this.fault = fault; this.build = build; pool = new PoolPage(diff); }

            /// <summary>A refresh while the page shows this view. The artists that the plan
            /// keeps belong to the view.</summary>
            internal void Show(string view, PlanInput inp)
            {
                inp.Worn = On;
                inp.Painted = kept =>
                {
                    var artists = new List<string>(fault == HoldFault.TicksOfBefore ? inp.Artists : kept);
                    var painted = hold.Order(fault == HoldFault.KeepsOn ? "one" : view + " " + J(artists), pool.Held);
                    if (painted == null) { atPress = null; first = null; return null; }
                    if (fault == HoldFault.EachPress || fault == HoldFault.LiveLists) return Anew(inp);
                    if (fault == HoldFault.ForgetsJoined) return first;
                    return fault == HoldFault.HiddenToo ? WithHidden(painted) : painted;
                };
                var plan = build(inp);
                Ticked = new List<string>(plan.ArtistsKept);
                pool.Refresh(plan);
            }

            /// <summary>A press on a card: the page tells the hold, then equips.</summary>
            internal void Press(Action<Worn> equip)
            {
                if (fault == HoldFault.EachPress)
                    atPress = new Worn { Trail = On.Trail, MapColors = new List<string>(On.MapColors), Nametags = new List<string>(On.Nametags), Faces = new List<string>(On.Faces) };
                else if (atPress == null) atPress = new Worn { Trail = On.Trail, MapColors = On.MapColors, Nametags = On.Nametags, Faces = On.Faces };
                if (first == null) first = pool.Held;
                if (fault != HoldFault.NoHold) hold.Pressed();
                equip(On);
            }

            /// <summary>The order that a new view would have with what was worn at a press. The
            /// plan under way asks for its order before it reads what is worn.</summary>
            private Plan Anew(PlanInput inp)
            {
                inp.Worn = atPress;
                inp.Painted = null;
                var plan = Build(inp);
                inp.Worn = On;
                return plan;
            }

            private static Plan WithHidden(Plan painted)
            {
                var all = new Plan();
                for (int s = 0; s < SectionCount; s++)
                {
                    all.Sections[s].Shown = true;
                    all.Sections[s].Cards.AddRange(painted.Sections[s].Cards);
                }
                return all;
            }

            /// <summary>The skus of a section's cards on the screen, in order.</summary>
            internal List<string> Cards(Sec s) { return pool.On(s); }
            internal string Row(Sec s) { return J(pool.On(s)); }
            internal bool Honest { get { return pool.Honest(); } }
            internal int Unslotted { get { return pool.Unslotted; } }
        }

        /// <summary>A plan that keeps the order and leaves a worn item without a card.</summary>
        private static Plan MutantWornWithoutCard(PlanInput inp)
        {
            var painted = inp.Painted;
            inp.Painted = kept =>
            {
                var order = painted(kept);
                if (order != null) inp.Worn = null;
                return order;
            };
            return Build(inp);
        }

        /// <summary>After a press the free titles are sorted by what is owned all the same.</summary>
        private static Plan MutantOwnedFirst(PlanInput inp)
        {
            var p = Build(inp);
            var free = p[Sec.TitlesFree].Cards;
            var own = free.FindAll(c => c.It.Owned);
            free.RemoveAll(c => c.It.Owned);
            free.InsertRange(0, own);
            return p;
        }

        /// <summary>The cards that only a press keeps have places past the cap, as worn ones do.</summary>
        private static Diff MutantSlotsForKept(Plan held, Plan next, int[] slots, int cap)
        {
            foreach (var s in next.Sections) foreach (var c in s.Cards) c.Worn |= c.Pinned;
            return Difference(held, next, slots, cap);
        }

        /// <summary>The page's equip: a trail is worn alone, map colours are several at
        /// once, in one list.</summary>
        private static void Toggle(Worn w, string sku)
        {
            if (sku.StartsWith("tr_", StringComparison.Ordinal)) w.Trail = w.Trail == sku ? null : sku;
            else if (!w.MapColors.Remove(sku)) w.MapColors.Add(sku);
        }

        /// <summary>Presses on one view move no card, whatever they put on or take off;
        /// the next view puts first what is worn then.</summary>
        private static bool ClaimPressedCard(HoldFault fault, out string why)
        {
            var page = new WearingPage(fault, Build);
            page.On.Trail = "tr_comet";
            page.Show("one", In(Fx()));
            string painted = page.Row(Sec.Trails);
            page.Press(w => w.Trail = "tr_dust");
            page.Show("one", In(Fx()));
            string one = page.Row(Sec.Trails);
            page.Press(w => w.Trail = null);
            page.Show("one", In(Fx()));
            string two = page.Row(Sec.Trails);
            page.Press(w => w.Trail = "tr_mist");
            page.Show("two", In(Fx()));
            string next = page.Row(Sec.Trails);
            why = "painted " + painted + " pressed " + one + " pressed again " + two + " next view " + next;
            return painted == "tr_comet,tr_mist,tr_dust" && one == painted && two == painted && next == "tr_mist,tr_dust,tr_comet";
        }

        /// <summary>Map colours and name styles are worn several at once, in lists that the
        /// equip changes in place: a press on one moves no card either.</summary>
        private static bool ClaimEquipInPlace(HoldFault fault, out string why)
        {
            var page = new WearingPage(fault, Build);
            page.Show("one", In(Fx()));
            string maps = page.Row(Sec.Colors), styles = page.Row(Sec.Nametags);
            page.Press(w => w.MapColors.Add("mc_custom"));
            page.Show("one", In(Fx()));
            page.Press(w => w.Nametags.Add("nt_glow"));
            page.Show("one", In(Fx()));
            string mapsNow = page.Row(Sec.Colors), stylesNow = page.Row(Sec.Nametags);
            why = "map colours " + maps + " then " + mapsNow + "; name styles " + styles + " then " + stylesNow;
            return maps == "mc_gold,mc_sky,mc_custom" && mapsNow == maps
                   && styles == "nt_bold,nt_red,nt_neon,nt_glow" && stylesNow == styles;
        }

        /// <summary>While a press keeps the order, an item that becomes worn elsewhere and
        /// that the search or the artist choice hides stands first at once.</summary>
        private static bool ClaimHiddenWorn(PlanFn build, out string why)
        {
            var searched = new WearingPage(HoldFault.None, build);
            searched.Show("one", In(Fx(), search: "sky"));
            searched.Press(w => w.MapColors.Add("mc_sky"));
            searched.On.MapColors.Add("mc_custom");
            searched.On.Trail = "tr_comet";
            searched.Show("one", In(Fx(), search: "sky"));
            string maps = searched.Row(Sec.Colors), trails = searched.Row(Sec.Trails);
            var ticked = new WearingPage(HoldFault.None, build);
            ticked.Show("one", In(Fx(), artists: L("Ola")));
            ticked.Press(w => w.MapColors.Add("mc_sky"));
            ticked.On.Faces.Add("fc_four");
            ticked.Show("one", In(Fx(), artists: L("Ola")));
            string faces = ticked.Row(Sec.Faces);
            why = "search: map colours " + maps + " trails " + trails + "; artist: faces " + faces;
            return maps == "mc_custom,mc_sky" && trails == "tr_comet" && faces == "fc_four,fc_three";
        }

        /// <summary>Over the cap: the pressed card stays where it is. An item without a place
        /// that becomes worn elsewhere gets one and leads. The card at the last place becomes
        /// worn too: it keeps that place, and the one before it goes.</summary>
        private static bool ClaimWornPastTheCap(PlanFn build, out string why)
        {
            var items = ManyMaps(451, 1);   // mc_p000 costs more than the rest, so it stands last
            var page = new WearingPage(HoldFault.None, build);
            page.Show("one", In(items, CatMaps));
            int at = page.Cards(Sec.Colors).IndexOf("mc_p300");
            page.Press(w => w.MapColors.Add("mc_p300"));
            page.Show("one", In(items, CatMaps));
            int now = page.Cards(Sec.Colors).IndexOf("mc_p300");
            page.On.MapColors.Add("mc_p400");
            page.On.MapColors.Add("mc_p000");
            page.Show("one", In(items, CatMaps));
            var maps = page.Cards(Sec.Colors);
            why = "pressed at " + at + " then " + now + "; first " + maps[0] + ", last " + maps[maps.Count - 1] + ", " + maps.Count + " cards";
            return at == 299 && now == at && maps[0] == "mc_p000" && maps.IndexOf("mc_p300") == 300 && maps[maps.Count - 1] == "mc_p400"
                   && !maps.Contains("mc_p399") && maps.Count == CardCap && page.Honest;
        }

        /// <summary>401 worn map colours, and one of them taken off: it keeps no place past the
        /// cap. 400 cards stand, the others in their order. The notice counts the one that went
        /// among what matches, and not when the search leaves it out.</summary>
        private static bool ClaimTakenOff(PoolDiffFn diff, out string why)
        {
            bool ok = true;
            why = "";
            foreach (string search in new[] { "", "zzz" })
            {
                var items = ManyMaps(430, 0);
                var page = new WearingPage(HoldFault.None, Build, diff);
                foreach (var sku in MapSkus(401)) page.On.MapColors.Add(sku);
                page.Show("one", In(items, CatMaps, search: search));
                var before = page.Cards(Sec.Colors);
                int worn = before.Count;
                page.Press(w => w.MapColors.Remove("mc_p200"));
                page.Show("one", In(items, CatMaps, search: search));
                var after = page.Cards(Sec.Colors);
                before.Remove("mc_p200");
                bool order = J(after) == J(before);
                why += "search '" + search + "' worn " + worn + ", one taken off " + after.Count + ", the others in order " + order
                       + ", without a card " + page.Unslotted + "; ";
                ok &= worn == 401 && after.Count == CardCap && order && page.Unslotted == (search == "" ? 30 : 0) && page.Honest;
            }
            return ok;
        }

        /// <summary>The other presses that can change the order: a rung put on in the ladder's
        /// dropdown, which has no card here; an equip before the player's stats came, which
        /// then name what else is worn; the purchase of a free title that stands behind
        /// another. None moves a card before the next view.</summary>
        private static bool ClaimOtherPresses(HoldFault fault, PlanFn build, out string why)
        {
            var rung = new WearingPage(fault, build);
            rung.On.TitleSku = "tt_paid";
            rung.Show("one", In(Fx()));
            string titles = rung.Row(Sec.TitlesPaid);
            rung.Press(w => w.TitleSku = "tt_rung");
            rung.Show("one", In(Fx()));
            string titlesNow = rung.Row(Sec.TitlesPaid);
            var early = new WearingPage(fault, build);
            early.Show("one", In(Fx()));
            string cards = early.Row(Sec.Colors) + " " + early.Row(Sec.Trails);
            early.Press(w => { });
            early.On.Trail = "tr_comet";
            early.On.MapColors.Add("mc_custom");
            early.Show("one", In(Fx()));
            string cardsNow = early.Row(Sec.Colors) + " " + early.Row(Sec.Trails);
            var items = Fx();
            var two = I("title", "tt_free_two", 0);
            items.Add(two);
            var buy = new WearingPage(fault, build);
            buy.Show("one", In(items));
            string free = buy.Row(Sec.TitlesFree);
            buy.Press(w => { });
            two.Owned = true;
            buy.Show("one", In(items));
            string freeNow = buy.Row(Sec.TitlesFree);
            buy.Show("two", In(items));
            string freeNext = buy.Row(Sec.TitlesFree);
            why = "a rung: " + titles + " then " + titlesNow + "; before the stats: " + cards + " then " + cardsNow
                  + "; a purchase: " + free + " then " + freeNow + ", next view " + freeNext;
            return titles == "tt_paid,tt_paid_two,bd_odd" && titlesNow == titles
                   && cards == "mc_gold,mc_sky,mc_custom tr_mist,tr_dust,tr_comet" && cardsNow == cards
                   && free == "tt_free_owned,tt_free,tt_free_two" && freeNow == free && freeNext == "tt_free_owned,tt_free_two,tt_free";
        }

        /// <summary>The only face of the ticked artist leaves the list while a press keeps the
        /// order. The choice goes back to all, and that is another view: it is ordered anew at
        /// once, and the next refresh, with the ticks that the page took over, moves nothing.</summary>
        private static bool ClaimSettledChoice(HoldFault fault, out string why)
        {
            var page = new WearingPage(fault, Build);
            page.Show("one", In(Fx(), artists: L("Ola")));
            page.Press(w => w.MapColors.Add("mc_custom"));
            var without = Fx();
            without.RemoveAll(x => x.Sku == "fc_three");
            page.Show("one", In(without, artists: L("Ola")));
            string faces = page.Row(Sec.Faces), maps = page.Row(Sec.Colors);
            page.Show("one", In(without, artists: page.Ticked));
            string mapsNext = page.Row(Sec.Colors);
            why = "faces " + faces + "; map colours " + maps + ", at the next refresh " + mapsNext;
            return faces == "fc_two,fc_one,fc_four" && maps == "mc_custom,mc_gold,mc_sky" && mapsNext == maps;
        }

        /// <summary>A card that stood first only because it had no other place keeps that
        /// place when a press takes the item off.</summary>
        private static bool ClaimJoinedCard(HoldFault fault, out string why)
        {
            var page = new WearingPage(fault, Build);
            page.Show("one", In(Fx(), search: "sky"));
            page.Press(w => w.MapColors.Add("mc_sky"));
            page.On.MapColors.Add("mc_custom");
            page.Show("one", In(Fx(), search: "sky"));
            string joined = page.Row(Sec.Colors);
            page.Press(w => w.MapColors.Remove("mc_custom"));
            page.Show("one", In(Fx(), search: "sky"));
            string after = page.Row(Sec.Colors);
            why = "joined " + joined + " taken off " + after;
            return joined == "mc_custom,mc_sky" && after == joined;
        }

        /// <summary>A section that the view hides keeps the cards of an earlier view. None of
        /// them comes back when a press keeps this view's order.</summary>
        private static bool ClaimHiddenSection(HoldFault fault, out string why)
        {
            var page = new WearingPage(fault, Build);
            page.On.Trail = "tr_comet";
            page.Show("one", In(Fx()));
            page.Press(w => w.Trail = null);
            page.Show("two", In(Fx(), search: "sky"));
            page.Press(w => w.MapColors.Add("mc_sky"));
            page.Show("two", In(Fx(), search: "sky"));
            why = "trails '" + page.Row(Sec.Trails) + "'";
            return page.Row(Sec.Trails) == "";
        }

        /// <summary>Presses, equips from elsewhere and new views in a chance order (a fixed
        /// seed), under the cap and over it. A press moves no card. After every refresh each
        /// worn item of the category has a card, the worn ones lead a new view, and what is
        /// held as painted is what the slots show.</summary>
        private static bool ClaimAnyPress(HoldFault fault, PlanFn build, out string why)
        {
            var items = ManyMaps(430, 3);
            for (int i = 0; i < 60; i++) items.Add(I("trail", "tr_p" + i.ToString("000"), 100 + i % 7));
            int[] cats = { CatAll, CatMaps, CatTrails };
            string[] words = { "", "", "Same", "p00", "p01" };
            var chance = new Random(14);
            var page = new WearingPage(fault, build);
            int cat = CatAll, views = 0, presses = 0, others = 0;
            string search = "";
            page.Show("0", In(items, cat));
            for (int step = 1; step <= 300; step++)
            {
                int what = chance.Next(10);
                string before = page.Row(Sec.Faces) + "|" + page.Row(Sec.Colors) + "|" + page.Row(Sec.Trails);
                if (what < 5)
                {
                    var on = page.Cards(Sec.Colors);
                    on.AddRange(page.Cards(Sec.Trails));
                    if (on.Count == 0) continue;
                    string pressed = on[chance.Next(on.Count)];
                    page.Press(w => Toggle(w, pressed));
                    presses++;
                }
                else if (what < 8)
                {
                    int i = chance.Next(490);
                    Toggle(page.On, i < 430 ? "mc_p" + i.ToString("000") : "tr_p" + (i - 430).ToString("000"));
                    others++;
                }
                else
                {
                    cat = cats[chance.Next(cats.Length)];
                    search = words[chance.Next(words.Length)];
                    views++;
                }
                page.Show(views.ToString(), In(items, cat, search: search));
                var maps = page.Cards(Sec.Colors);
                string wrong = page.Honest ? "" : "what is held is not what the slots show";
                if (what < 5 && page.Row(Sec.Faces) + "|" + page.Row(Sec.Colors) + "|" + page.Row(Sec.Trails) != before) wrong = "a press moved a card";
                if (cat != CatTrails)
                    foreach (var sku in page.On.MapColors)
                        if (!maps.Contains(sku)) wrong = "worn " + sku + " has no card";
                if (cat != CatMaps && page.On.Trail != null && !page.Cards(Sec.Trails).Contains(page.On.Trail)) wrong = "worn " + page.On.Trail + " has no card";
                if (what >= 8 && cat != CatTrails)
                    for (int i = 0; i < page.On.MapColors.Count; i++)
                        if (i >= maps.Count || !page.On.MapColors.Contains(maps[i])) wrong = "the worn ones do not lead a new view";
                if (wrong == "") continue;
                why = "step " + step + " (category " + cat + ", '" + search + "'): " + wrong;
                return false;
            }
            why = presses + " presses, " + others + " equips from elsewhere, " + views + " views";
            return presses > 50 && others > 50 && views > 30;
        }

        private static void HoldCases(SelfTestResult r)
        {
            string a, b;
            Mutant(r, "mutant press-moves: first places taken anew at a press red the pressed-card claim",
                   ClaimPressedCard(HoldFault.None, out a), a, ClaimPressedCard(HoldFault.NoHold, out b), b);
            Mutant(r, "mutant press-each: first places taken anew at a second press red the second-press claim",
                   ClaimPressedCard(HoldFault.None, out a), a, ClaimPressedCard(HoldFault.EachPress, out b), b);
            Mutant(r, "mutant press-keeps-on: an order that outlives its view reds the next-view claim",
                   ClaimPressedCard(HoldFault.None, out a), a, ClaimPressedCard(HoldFault.KeepsOn, out b), b);
            Mutant(r, "mutant press-live-lists: an order read from the lists that the equip changes reds the in-place claim",
                   ClaimEquipInPlace(HoldFault.None, out a), a, ClaimEquipInPlace(HoldFault.LiveLists, out b), b);
            Mutant(r, "mutant worn-hidden: a worn item that the search or the artists hide reds the hidden-worn claim",
                   ClaimHiddenWorn(Build, out a), a, ClaimHiddenWorn(MutantWornWithoutCard, out b), b);
            Mutant(r, "mutant worn-past-the-cap: a worn item without a place in the pool reds the past-the-cap claim",
                   ClaimWornPastTheCap(Build, out a), a, ClaimWornPastTheCap(MutantWornWithoutCard, out b), b);
            Mutant(r, "mutant press-forgets-joined: a card that joined and goes when it is taken off reds the joined-card claim",
                   ClaimJoinedCard(HoldFault.None, out a), a, ClaimJoinedCard(HoldFault.ForgetsJoined, out b), b);
            Mutant(r, "mutant press-hidden-section: first cards of a hidden section that come back red the hidden-section claim",
                   ClaimHiddenSection(HoldFault.None, out a), a, ClaimHiddenSection(HoldFault.HiddenToo, out b), b);
            Mutant(r, "mutant slots-for-kept: a place past the cap for a card that is no longer worn reds the taken-off claim",
                   ClaimTakenOff(Difference, out a), a, ClaimTakenOff(MutantSlotsForKept, out b), b);
            Mutant(r, "mutant press-untold: a rung or an equip before the stats that the hold does not hear of reds the other-presses claim",
                   ClaimOtherPresses(HoldFault.None, Build, out a), a, ClaimOtherPresses(HoldFault.NoHold, Build, out b), b);
            Mutant(r, "mutant press-owned-first: free titles sorted by what is owned after a press red the other-presses claim",
                   ClaimOtherPresses(HoldFault.None, Build, out a), a, ClaimOtherPresses(HoldFault.None, MutantOwnedFirst, out b), b);
            Mutant(r, "mutant press-old-ticks: an order asked with the ticks of before reds the settled-choice claim",
                   ClaimSettledChoice(HoldFault.None, out a), a, ClaimSettledChoice(HoldFault.TicksOfBefore, out b), b);
            // both are mutants of their own: one that stays green fails the case
            bool green = ClaimAnyPress(HoldFault.NoHold, Build, out b);
            string c;
            green |= ClaimAnyPress(HoldFault.None, MutantWornWithoutCard, out c);
            Mutant(r, "mutant press-any: either fault among chance presses, equips and views reds the any-press claim",
                   ClaimAnyPress(HoldFault.None, Build, out a), a, green, b + "; " + c);
        }

        // ── Shop fix 9 (rule 2): an equip that fails ────────────────────────

        /// <summary>What a mutant of the page does wrong.</summary>
        private enum EquipFault { None, NeverBack, WholeBack, AlwaysBack, NoDoubt, IntoTheNew }

        /// <summary>The page's half: the stats that it holds, one value a kind. A press keeps
        /// what its kind shows and writes there at once. The server holds its own, and an
        /// answer of its stats brings them in another object.</summary>
        private sealed class EquipPage
        {
            private readonly Equips book = new Equips();
            private readonly EquipFault fault;
            private Dictionary<string, string> stats;
            internal readonly Dictionary<string, string> Server = new Dictionary<string, string> { { "color", "sky" }, { "title", "paid" } };
            internal int Reads;   // of the stats, asked for by an answer

            internal EquipPage(EquipFault fault) { this.fault = fault; StatsLand(); }
            internal string Shown { get { return stats["color"] + "," + stats["title"]; } }
            internal void StatsLand() { stats = new Dictionary<string, string>(Server); }

            /// <summary>An accepted press; what it returns is its answer.</summary>
            internal Action<bool> Press(string kind, string item)
            {
                var into = stats;
                var before = new Dictionary<string, string>(stats);
                Action undo = () =>
                {
                    var to = fault == EquipFault.IntoTheNew ? stats : into;
                    foreach (var k in before.Keys) if (k == kind || fault == EquipFault.WholeBack) to[k] = before[k];
                };
                int press = book.Pressed(kind, fault == EquipFault.NoDoubt ? new object() : stats,
                                         fault == EquipFault.NeverBack ? () => { } : undo);
                stats[kind] = item;
                return ok =>
                {
                    if (ok) Server[kind] = item;
                    if (book.Answered(press, ok)) Reads++;
                    if (!ok && fault == EquipFault.AlwaysBack) undo();
                };
            }
        }

        /// <summary>One that fails alone: what was worn comes back at once, and nothing is
        /// read. After one that the server took, that one comes back.</summary>
        private static bool ClaimFailedEquip(EquipFault fault, out string why)
        {
            var p = new EquipPage(fault);
            p.Press("color", "gold")(false);
            string alone = p.Shown;
            p.Press("color", "mint")(true);
            p.Press("color", "gold")(false);
            why = "alone " + alone + ", after one that was taken " + p.Shown + ", reads " + p.Reads;
            return alone == "sky,paid" && p.Shown == "mint,paid" && p.Reads == 0;
        }

        /// <summary>A map colour fails after a title was put on: the title stays.</summary>
        private static bool ClaimTwoKinds(EquipFault fault, out string why)
        {
            var p = new EquipPage(fault);
            var color = p.Press("color", "gold");
            var title = p.Press("title", "free");
            color(false);
            string shown = p.Shown;
            title(true);
            p.StatsLand();
            why = "the colour failed: " + shown + ", with the next stats " + p.Shown + ", reads " + p.Reads;
            return shown == "sky,free" && p.Shown == shown && p.Reads == 0;
        }

        /// <summary>The older of two presses of a kind fails: the newer one stays, and the
        /// stats are read.</summary>
        private static bool ClaimNewerPress(EquipFault fault, out string why)
        {
            var p = new EquipPage(fault);
            var older = p.Press("color", "gold");
            var newer = p.Press("color", "mint");
            older(false);
            string shown = p.Shown;
            int reads = p.Reads;
            newer(true);
            p.StatsLand();
            why = "the older failed: " + shown + ", reads " + reads + ", with the next stats " + p.Shown;
            return shown == "mint,paid" && reads == 1 && p.Shown == shown;
        }

        /// <summary>Two presses of a kind both fail, their answers in either order: the first
        /// one's item, which nobody confirmed, does not come back, and the stats are read.</summary>
        private static bool ClaimUnconfirmed(EquipFault fault, out string why)
        {
            bool ok = true;
            why = "";
            foreach (bool inOrder in new[] { true, false })
            {
                var p = new EquipPage(fault);
                var one = p.Press("color", "gold");
                var two = p.Press("color", "mint");
                (inOrder ? one : two)(false);
                (inOrder ? two : one)(false);
                string shown = p.Shown;
                int reads = p.Reads;
                p.StatsLand();
                why += (inOrder ? "the first answer first: " : "; the second first: ") + shown + ", reads " + reads + ", then " + p.Shown;
                ok &= shown == "mint,paid" && reads == 2 && p.Shown == "sky,paid";
            }
            return ok;
        }

        /// <summary>New stats came before the answer, with a colour put on elsewhere: nothing
        /// comes back over them. They are confirmed ones for the next press, also when the
        /// last one never got its answer.</summary>
        private static bool ClaimNewStats(EquipFault fault, out string why)
        {
            var p = new EquipPage(fault);
            var late = p.Press("color", "gold");
            p.Server["color"] = "mint";
            p.StatsLand();
            late(false);
            string shown = p.Shown;
            var q = new EquipPage(fault);
            q.Press("color", "gold");
            q.StatsLand();
            q.Press("color", "ash")(false);
            why = "a late failure: " + shown + ", reads " + p.Reads + "; after one without an answer: " + q.Shown + ", reads " + q.Reads;
            return shown == "mint,paid" && p.Reads == 0 && q.Shown == "sky,paid" && q.Reads == 0;
        }

        private static void EquipCases(SelfTestResult r)
        {
            string a, b;
            Mutant(r, "mutant equip-never-back: a failed equip that stays on the page reds the failed-equip claim",
                   ClaimFailedEquip(EquipFault.None, out a), a, ClaimFailedEquip(EquipFault.NeverBack, out b), b);
            Mutant(r, "mutant equip-whole-back: a failed equip that undoes another kind too reds the two-kinds claim",
                   ClaimTwoKinds(EquipFault.None, out a), a, ClaimTwoKinds(EquipFault.WholeBack, out b), b);
            Mutant(r, "mutant equip-always-back: a failed equip that undoes a newer press reds the newer-press claim",
                   ClaimNewerPress(EquipFault.None, out a), a, ClaimNewerPress(EquipFault.AlwaysBack, out b), b);
            Mutant(r, "mutant equip-no-doubt: an item that nobody confirmed and that comes back reds the unconfirmed claim",
                   ClaimUnconfirmed(EquipFault.None, out a), a, ClaimUnconfirmed(EquipFault.NoDoubt, out b), b);
            Mutant(r, "mutant equip-into-the-new: an old item that comes back into new stats reds the new-stats claim",
                   ClaimNewStats(EquipFault.None, out a), a, ClaimNewStats(EquipFault.IntoTheNew, out b), b);
        }

        // ── Shop fix 9 (rules 7 and 15): loading, unavailable, no match ─────

        /// <summary>What a mutant of the feed gets wrong.</summary>
        private enum FeedFault { None, NullIsEmpty, NoFailure, RefreshDrops, NewestOnly, LateEnd, HostKeeps, HostDrops }

        /// <summary>The shipped feed, or the shipped feed told one thing wrong.</summary>
        private sealed class TestFeed
        {
            private readonly Feed feed = new Feed();
            private readonly FeedFault fault;
            private int newest;

            internal TestFeed(FeedFault fault) { this.fault = fault; }

            internal void Sent(int gen)
            {
                if (fault == FeedFault.RefreshDrops) feed.Emptied();
                if (fault == FeedFault.NewestOnly) feed.Ended(newest);
                newest = gen;
                feed.Sent(gen);
            }
            internal void Landed(int gen) { feed.Landed(gen); }
            internal void Ended(int gen)
            {
                if (fault == FeedFault.NoFailure) return;
                feed.Ended(fault == FeedFault.LateEnd ? newest : gen);
            }
            internal void Emptied() { feed.Emptied(); }
            internal void HostEnded()
            {
                if (fault == FeedFault.HostKeeps) return;
                if (fault == FeedFault.HostDrops) feed.Emptied(); else feed.HostEnded();
            }
            internal FeedState State { get { return fault == FeedFault.NullIsEmpty ? FeedState.Ready : feed.State; } }

            /// <summary>The page's line over a list of these items, with no ladder content.</summary>
            internal PageLine Line(List<Item> items) { return LineOf(State, Build(In(items)), 0, null); }
        }

        private static List<Item> NoItems() { return new List<Item>(); }

        /// <summary>Each line in its turn, then a page with rows and no line.</summary>
        private static bool FeedInTurn(out string why)
        {
            var f = new TestFeed(FeedFault.None);
            f.Sent(1);
            var first = f.Line(NoItems());
            f.Ended(1);
            var failed = f.Line(NoItems());
            f.Sent(2);
            var again = f.Line(NoItems());
            f.Landed(2);
            var empty = f.Line(NoItems());
            f.Sent(3);
            f.Landed(3);
            var rows = f.Line(Fx());
            why = first + ", " + failed + ", " + again + ", " + empty + ", " + rows;
            return why == "Loading, Unavailable, Loading, NoMatch, None";
        }

        /// <summary>A list that was asked for and has not come is loading, not empty.</summary>
        private static bool ClaimLoading(FeedFault fault, out string why)
        {
            var f = new TestFeed(fault);
            f.Sent(1);
            var line = f.Line(NoItems());
            why = "line " + line;
            return line == PageLine.Loading;
        }

        private static bool ClaimUnavailable(FeedFault fault, out string why)
        {
            var f = new TestFeed(fault);
            f.Sent(1);
            f.Ended(1);
            var line = f.Line(NoItems());
            why = "line " + line;
            return line == PageLine.Unavailable;
        }

        /// <summary>A refresh keeps the rows while it is open and when it fails.</summary>
        private static bool ClaimRetained(FeedFault fault, out string why)
        {
            var f = new TestFeed(fault);
            f.Sent(1);
            f.Landed(1);
            var held = f.State;
            f.Sent(2);
            var open = f.State;
            f.Ended(2);
            var failed = f.State;
            why = "held " + held + " open " + open + " failed " + failed;
            return held == FeedState.Ready && open == FeedState.Ready && failed == FeedState.Ready;
        }

        /// <summary>Two requests are open; the newer one fails and the older one lands.</summary>
        private static bool ClaimTwoRequests(FeedFault fault, out string why)
        {
            var f = new TestFeed(fault);
            f.Sent(1);
            f.Sent(2);
            f.Ended(2);
            var one = f.State;
            f.Landed(1);
            var landed = f.State;
            why = "one open " + one + " landed " + landed;
            return one == FeedState.Loading && landed == FeedState.Ready;
        }

        /// <summary>The list is dropped while a request is open: its late end, and its
        /// late answer, change nothing for the request that follows.</summary>
        private static bool ClaimDropped(FeedFault fault, out string why)
        {
            var f = new TestFeed(fault);
            f.Sent(1);
            f.Emptied();
            f.Sent(2);
            f.Ended(1);
            var late = f.State;
            f.Ended(2);
            var ended = f.State;
            f.Landed(1);
            var dropped = f.State;
            why = "late end " + late + " own end " + ended + " late answer " + dropped;
            return late == FeedState.Loading && ended == FeedState.Unavailable && dropped == FeedState.Unavailable;
        }

        /// <summary>The object that runs the requests goes while one is open: the page
        /// waits for it no longer, the next request alone decides, and a held list stays.</summary>
        private static bool ClaimHostEnded(FeedFault fault, out string why)
        {
            var f = new TestFeed(fault);
            f.Sent(1);
            f.HostEnded();
            var gone = f.State;
            f.Sent(2);
            var again = f.State;
            f.Ended(2);
            var failed = f.State;
            f.Sent(3);
            f.Landed(3);
            f.Sent(4);
            f.HostEnded();
            var held = f.State;
            why = "gone " + gone + " asked again " + again + " failed " + failed + " with a list " + held;
            return gone == FeedState.Unavailable && again == FeedState.Loading && failed == FeedState.Unavailable && held == FeedState.Ready;
        }

        private delegate PageLine LineFn(FeedState feed, Plan plan, int ladderRows, string refused);

        /// <summary>A page without a card is no empty page while ladder content stands.</summary>
        private static bool ClaimLadders(LineFn line, out string why)
        {
            var entries = line(FeedState.Ready, Build(In(NoItems())), 3, null);
            var note = line(FeedState.Ready, Build(In(NoItems())), 1, null);
            var searched = line(FeedState.Ready, Build(In(NoItems(), search: "zzz")), 3, null);
            var elsewhere = line(FeedState.Ready, Build(In(NoItems(), CatTrails)), 3, null);
            why = "entries " + entries + " note " + note + " a search " + searched + " another category " + elsewhere;
            return entries == PageLine.None && note == PageLine.None && searched == PageLine.NoMatch && elsewhere == PageLine.NoMatch;
        }

        /// <summary>Worn cards stand though nothing passes the search: that is something to
        /// see, so no line stands over them. Without one the line says that nothing matches.</summary>
        private static bool ClaimWornNoMatch(LineFn line, out string why)
        {
            var worn = Build(Wearing(new Worn { Trail = "tr_comet", Faces = L("fc_three") }, In(Fx(), search: "zzz")));
            string cards = J(Skus(worn[Sec.Faces])) + " " + J(Skus(worn[Sec.Trails])) + " of " + worn.Total;
            var over = line(FeedState.Ready, worn, 0, null);
            var none = line(FeedState.Ready, Build(In(Fx(), search: "zzz")), 0, null);
            why = "over " + cards + " " + over + "; without a card " + none;
            return cards == "fc_three tr_comet of 2" && over == PageLine.None && none == PageLine.NoMatch;
        }

        /// <summary>The words that end the shop's request before it leaves, each with
        /// its line. The last is a word that nobody uses.</summary>
        private static readonly string[] RefusedWords =
            { "no-consent", ReadGateRules.FailSecureRouteWord, ReadGateRules.FailPendingWord, "banned", "a-word-that-nobody-uses" };
        private static readonly PageLine[] RefusedLines =
            { PageLine.NoConsent, PageLine.NoSecureRoute, PageLine.NoSession, PageLine.NotSent, PageLine.NotSent };

        /// <summary>Each word has its own line, and only without a list and with no
        /// request open. Unavailable, the one line that names Refresh, stands only
        /// where no word is given.</summary>
        private static bool ClaimWords(LineFn line, out string why)
        {
            var none = Build(In(NoItems()));
            var rows = Build(In(Fx()));
            var sent = line(FeedState.Unavailable, none, 0, null);
            bool ok = sent == PageLine.Unavailable;
            why = "no word " + sent;
            for (int i = 0; i < RefusedWords.Length; i++)
            {
                string w = RefusedWords[i];
                var got = line(FeedState.Unavailable, none, 0, w);
                var open = line(FeedState.Loading, none, 0, w);
                var empty = line(FeedState.Ready, none, 0, w);
                var full = line(FeedState.Ready, rows, 0, w);
                ok &= got == RefusedLines[i] && got != PageLine.Unavailable
                      && open == PageLine.Loading && empty == PageLine.NoMatch && full == PageLine.None;
                why += "; " + w + " " + got + " open " + open + " empty " + empty + " rows " + full;
            }
            return ok;
        }

        private delegate IEnumerator RunFn(IEnumerator request, Action<Exception> broke);

        /// <summary>Where a request breaks off.</summary>
        private enum BreakAt { Nowhere, TheFirstStep, TheNestedWait, AfterAWait, TheAnswer }

        private static void BreakOff(BreakAt here, BreakAt at) { if (here == at) throw new InvalidOperationException(here.ToString()); }

        private static IEnumerator NestedWait(BreakAt at)
        {
            yield return "the hold";
            BreakOff(BreakAt.TheNestedWait, at);
        }

        /// <summary>A request as ApiClient.GetRequest goes: a hold of its own, the send,
        /// and the answer, which is read inside its last step.</summary>
        private static IEnumerator RequestThatBreaks(BreakAt at, Action answer)
        {
            BreakOff(BreakAt.TheFirstStep, at);
            yield return NestedWait(at);
            yield return "the send";
            BreakOff(BreakAt.AfterAWait, at);
            answer();
        }

        /// <summary>The engine's side. It steps a coroutine, and one that it yields before
        /// it. A step that lets an exception out ends that coroutine, and what waits for it
        /// is never stepped again.</summary>
        private static bool EngineRuns(IEnumerator coroutine, List<string> waits)
        {
            try
            {
                while (coroutine.MoveNext())
                {
                    var inner = coroutine.Current as IEnumerator;
                    if (inner == null) waits.Add((string)coroutine.Current);
                    else if (!EngineRuns(inner, waits)) return false;
                }
                return true;
            }
            catch (InvalidOperationException) { return false; }
        }

        /// <summary>A request that was told to the feed ends, wherever it breaks off, and
        /// its failure is told once. A whole one brings its list and waits as it would alone.</summary>
        private static bool ClaimEnds(RunFn run, out string why)
        {
            bool ok = true;
            why = "";
            foreach (BreakAt at in Enum.GetValues(typeof(BreakAt)))
            {
                var feed = new Feed();
                var waits = new List<string>();
                int told = 0;
                feed.Sent(1);
                EngineRuns(run(RequestThatBreaks(at, () => { BreakOff(BreakAt.TheAnswer, at); feed.Landed(1); }),
                               ex => { told++; feed.Ended(1); }), waits);
                bool whole = at == BreakAt.Nowhere;
                ok &= feed.State == (whole ? FeedState.Ready : FeedState.Unavailable) && told == (whole ? 0 : 1);
                if (whole) ok &= string.Join(", ", waits.ToArray()) == "the hold, the send";
                why += at + ": " + feed.State + ", told " + told + ", waits " + waits.Count + "; ";
            }
            return ok;
        }

        private static IEnumerator MutantRunBare(IEnumerator request, Action<Exception> broke) { return request; }

        /// <summary>Its own steps are watched, and a nested wait is the engine's.</summary>
        private static IEnumerator MutantRunNestedBare(IEnumerator request, Action<Exception> broke)
        {
            while (true)
            {
                try { if (!request.MoveNext()) yield break; }
                catch (Exception ex) { broke(ex); yield break; }
                yield return request.Current;
            }
        }

        private static PageLine MutantLineNoLadders(FeedState feed, Plan plan, int ladderRows, string refused) { return LineOf(feed, plan, 0, refused); }

        private static PageLine MutantLineWornUnseen(FeedState feed, Plan plan, int ladderRows, string refused)
        {
            foreach (var s in plan.Sections) plan.Total -= Pins(s);
            return LineOf(feed, plan, ladderRows, refused);
        }

        private static PageLine MutantLineAlwaysHints(FeedState feed, Plan plan, int ladderRows, string refused) { return LineOf(feed, plan, ladderRows, null); }

        /// <summary>The refresh hint for this one word; every other word has its line.</summary>
        private static LineFn MutantLineHintsAt(string word)
        {
            return (feed, plan, ladderRows, refused) => LineOf(feed, plan, ladderRows, refused == word ? null : refused);
        }

        private static PageLine MutantLineUnknownHints(FeedState feed, Plan plan, int ladderRows, string refused)
        {
            var line = LineOf(feed, plan, ladderRows, refused);
            return line == PageLine.NotSent ? PageLine.Unavailable : line;
        }

        private static void FeedCases(SelfTestResult r)
        {
            string a, b;
            Check(r, "feed: loading, then empty, then populated", FeedInTurn(out a), a);
            Mutant(r, "mutant feed-null-is-empty: a missing list read as an empty one reds the loading claim",
                   ClaimLoading(FeedFault.None, out a), a, ClaimLoading(FeedFault.NullIsEmpty, out b), b);
            Mutant(r, "mutant feed-no-failure: a failed request that stays open reds the unavailable claim",
                   ClaimUnavailable(FeedFault.None, out a), a, ClaimUnavailable(FeedFault.NoFailure, out b), b);
            Mutant(r, "mutant feed-refresh-drops: a refresh that hides the rows reds the retained claim",
                   ClaimRetained(FeedFault.None, out a), a, ClaimRetained(FeedFault.RefreshDrops, out b), b);
            Mutant(r, "mutant feed-newest-only: the newest request alone reds the two-requests claim",
                   ClaimTwoRequests(FeedFault.None, out a), a, ClaimTwoRequests(FeedFault.NewestOnly, out b), b);
            Mutant(r, "mutant feed-late-end: an end from before the list was dropped reds the dropped claim",
                   ClaimDropped(FeedFault.None, out a), a, ClaimDropped(FeedFault.LateEnd, out b), b);
            Mutant(r, "mutant feed-host-ended: requests that outlive the object that ran them red the host claim",
                   ClaimHostEnded(FeedFault.None, out a), a, ClaimHostEnded(FeedFault.HostKeeps, out b), b);
            Mutant(r, "mutant feed-host-drops: a held list that goes with that object reds the host claim",
                   ClaimHostEnded(FeedFault.None, out a), a, ClaimHostEnded(FeedFault.HostDrops, out b), b);
            Mutant(r, "mutant request-breaks-off: a request whose exception nobody hears reds the ends claim",
                   ClaimEnds(ToItsEnd, out a), a, ClaimEnds(MutantRunBare, out b), b);
            Mutant(r, "mutant request-nested-wait: a nested wait whose exception nobody hears reds the ends claim",
                   ClaimEnds(ToItsEnd, out a), a, ClaimEnds(MutantRunNestedBare, out b), b);
            Mutant(r, "mutant line-ladders-ignored: the no-match line over ladder content reds the ladder claim",
                   ClaimLadders(LineOf, out a), a, ClaimLadders(MutantLineNoLadders, out b), b);
            Mutant(r, "mutant line-worn-unseen: the no-match line over worn cards reds the worn claim",
                   ClaimWornNoMatch(LineOf, out a), a, ClaimWornNoMatch(MutantLineWornUnseen, out b), b);
            Check(r, "lines: each word that ends the request before it leaves has its own line, and none of them names Refresh",
                  ClaimWords(LineOf, out a), a);
            Mutant(r, "mutant line-refresh-without-a-request: the refresh hint where the client sends nothing reds the word claim",
                   ClaimWords(LineOf, out a), a, ClaimWords(MutantLineAlwaysHints, out b), b);
            Mutant(r, "mutant line-no-consent: the refresh hint without consent reds the word claim",
                   ClaimWords(LineOf, out a), a, ClaimWords(MutantLineHintsAt("no-consent"), out b), b);
            Mutant(r, "mutant line-no-secure-route: the refresh hint without the secure connection reds the word claim",
                   ClaimWords(LineOf, out a), a, ClaimWords(MutantLineHintsAt(ReadGateRules.FailSecureRouteWord), out b), b);
            Mutant(r, "mutant line-no-session: the refresh hint without a session reds the word claim",
                   ClaimWords(LineOf, out a), a, ClaimWords(MutantLineHintsAt(ReadGateRules.FailPendingWord), out b), b);
            Mutant(r, "mutant line-banned: the refresh hint for a banned account reds the word claim",
                   ClaimWords(LineOf, out a), a, ClaimWords(MutantLineHintsAt("banned"), out b), b);
            Mutant(r, "mutant line-unknown-word: the refresh hint for a word outside the table reds the word claim",
                   ClaimWords(LineOf, out a), a, ClaimWords(MutantLineUnknownHints, out b), b);
        }

        // ── Shop fix 9 (rules 8 and 17): the overflow notice and its box ────

        /// <summary>The notice as NativeUI.ShowShopCapNote asks for it; the source test
        /// holds the two equal, and the panel's width to the page's numbers.</summary>
        private const string NoticeKey =
            "<color=#FFCC66>{0} more items match than the shop can show - narrow the search or pick a category.</color>";
        private const float NoticeFont = 13f, PanelWidth = 1804f, NoticeChar = 0.62f;
        /// <summary>At the panel's width every text stands in one line, so a third of
        /// it stands beside it: there the longer ones need two.</summary>
        private static readonly float[] NoticeWidths = { PanelWidth, PanelWidth / 3f };
        private static readonly string[] NoticeLocales = { "en", "es", "ru", "uk", "sv" };

        private delegate int LinesFn(string text, float width, float fontSize);

        /// <summary>The notice with 9999 in it, as the catalogues have it.</summary>
        private static string NoticeIn(string locale)
        {
            I18nCatalogues.Install();
            string before = I18n.HarnessLocale;
            try { I18n.HarnessLocale = locale; return I18n.TrF(NoticeKey, 9999); }
            finally { I18n.HarnessLocale = before; }
        }

        private static string NoticeShown(string text)
        {
            return System.Text.RegularExpressions.Regex.Replace(text, "<[^>]+>", "");
        }

        /// <summary>The text laid out word by word, each visible character as wide as
        /// the estimate takes it.</summary>
        private static List<string> NoticeLaidOut(string text, float width)
        {
            var lines = new List<string>();
            string line = null;
            foreach (string word in NoticeShown(text).Split(' '))
            {
                string longer = line == null ? word : line + " " + word;
                if (line != null && longer.Length * NoticeChar * NoticeFont > width) { lines.Add(line); line = word; }
                else line = longer;
            }
            lines.Add(line);
            return lines;
        }

        /// <summary>The box (the lines times the line height) holds every line of every
        /// locale's text, and no line is wider than the width it wraps at.</summary>
        private static bool ClaimNotice(LinesFn lines, out string why)
        {
            bool ok = true;
            why = "";
            foreach (string locale in NoticeLocales)
            {
                bool row = locale == "en" || NoticeIn(locale) != NoticeIn("en");
                string text = NoticeIn(locale);
                ok &= row && text.Contains("9999");
                why += locale + (row ? "" : " (no row)");
                foreach (float width in NoticeWidths)
                {
                    var laid = NoticeLaidOut(text, width);
                    float high = NoticeFont * 1.25f, box = lines(text, width, NoticeFont) * high, widest = 0f;
                    foreach (string l in laid) widest = Math.Max(widest, l.Length * NoticeChar * NoticeFont);
                    ok &= laid.Count * high <= box && widest <= width;
                    why += " " + laid.Count + " lines, " + (int)widest + " of " + (int)width + ", box " + box.ToString("R");
                }
                why += "; ";
            }
            return ok;
        }

        /// <summary>At ten characters a line a tag takes no room, and a bracket that
        /// opens no tag is a character.</summary>
        private static bool ClaimTags(LinesFn lines, out string why)
        {
            int tagged = lines("<b><color=#FFCC66>ten chars.</color></b>", 65f, 10f);
            int bare = lines("ten chars.", 65f, 10f);
            int bracket = lines("1 < 2 > 1 a", 65f, 10f);
            why = "with tags " + tagged + ", without " + bare + ", brackets " + bracket;
            return tagged == 1 && bare == 1 && bracket == 2;
        }

        /// <summary>A text's own breaks count at any width, an empty line too.</summary>
        private static bool ClaimBreaks(LinesFn lines, out string why)
        {
            int two = lines("one\ntwo", 1000f, 10f), gap = lines("one\r\n\r\ntwo", 1000f, 10f), tag = lines("one<br>two", 1000f, 10f);
            int unknown = lines("one\ntwo", 0f, 10f);
            why = "two " + two + ", a gap " + gap + ", a break tag " + tag + ", no width " + unknown;
            return two == 2 && gap == 3 && tag == 2 && unknown == 2;
        }

        private static int MutantOneLine(string text, float width, float fontSize) { return 1; }
        private static int MutantLinesCountTags(string text, float width, float fontSize)
        {
            return TextFitRules.LinesAt(text.Replace("<color", "[color").Replace("</color", "[/color"), width, fontSize);
        }
        private static int MutantLinesNoBreaks(string text, float width, float fontSize)
        {
            return TextFitRules.LinesAt(text.Replace("\n", " "), width, fontSize);
        }

        private static void NoticeCases(SelfTestResult r)
        {
            string a, b;
            Check(r, "notice: each locale's text with 9999 in it fits its box at the panel's width",
                  ClaimNotice(TextFitRules.LinesAt, out a), a);
            Mutant(r, "mutant notice-one-line: a box of one line reds the locale claim",
                   ClaimNotice(TextFitRules.LinesAt, out a), a, ClaimNotice(MutantOneLine, out b), b);
            Mutant(r, "mutant lines-count-tags: markup counted as characters reds the tag claim",
                   ClaimTags(TextFitRules.LinesAt, out a), a, ClaimTags(MutantLinesCountTags, out b), b);
            Mutant(r, "mutant lines-no-breaks: a text with its own line breaks counted as one line reds the break claim",
                   ClaimBreaks(TextFitRules.LinesAt, out a), a, ClaimBreaks(MutantLinesNoBreaks, out b), b);
        }

        // ── Shop fix 9 (rules 5 and 16): the field, the price, the second fit ─

        private delegate PriceFit PriceFn(string amount, bool picture, bool swatches, Func<float, float> widthAt);
        private delegate int LookFn(SecondFits fits, Predicate<object> stands, Func<object, CardText, bool> measures, Action<object, CardText> fit);

        /// <summary>At 720, 1080 and 2160 lines of screen the field stands exactly on
        /// its anchor, and its text is never larger than the anchor.</summary>
        private static bool ClaimField(Func<Box, Box> field, out string why)
        {
            bool ok = true;
            why = "";
            foreach (int lines in new[] { 720, 1080, 2160 })
            {
                float scale = lines / 1080f;
                var anchor = new Box { X = 40f * scale, Y = 100f * scale, W = 260f * scale, H = 22f * scale };
                var f = field(anchor);
                int font = FieldFont(f.H, 13);
                ok &= f.X == anchor.X && f.Y == anchor.Y && f.W == anchor.W && f.H == anchor.H
                      && font == (lines == 720 ? 9 : 13) && font < f.H;
                why += lines + ": " + f.W.ToString("R") + " of " + anchor.W.ToString("R") + " at " + font + "; ";
            }
            return ok;
        }

        private static Box MutantFieldWidened(Box anchor)
        {
            var f = FieldRect(anchor);
            f.W *= 1.25f;
            return f;
        }

        /// <summary>The sizes of an amount beside the picture, beside the swatches and on a
        /// card with neither, in glyphs that are this part of the size wide; a plus stands
        /// behind a size on a line of its own.</summary>
        private static string Prices(PriceFn fit, string amount, float glyph)
        {
            var got = new List<string>();
            foreach (var (picture, swatches) in new[] { (true, false), (false, true), (false, false) })
            {
                var f = fit(amount, picture, swatches, size => amount.Length * glyph * size);
                got.Add(f.Size + (f.OwnLine ? "+" : ""));
            }
            return string.Join(" ", got);
        }

        /// <summary>The largest amount an int holds stands beside the picture and beside
        /// the swatches: with wide glyphs (0.7 of the size) it is smaller beside the
        /// swatches alone, with wider ones it is at 13 there; without a measure it is
        /// estimated.</summary>
        private static bool ClaimPrice(PriceFn fit, out string why)
        {
            string most = int.MaxValue + "g";
            string wide = Prices(fit, most, 0.7f), wider = Prices(fit, most, 0.75f), blind = Prices(fit, most, 0f);
            var columns = new[] { PriceColumn(true, false), PriceColumn(false, true), PriceColumn(false, false) };
            why = "columns " + string.Join(" ", columns) + ", wide " + wide + ", wider " + wider + ", blind " + blind;
            return columns[0] == 166f && columns[1] == 110f && columns[2] == 284f
                   && wide == "15 14 15" && wider == "15 13 15" && blind == "15 15 15";
        }

        /// <summary>An amount that does not fit beside them at 13 either has a line of its
        /// own, at the size that fits the card; with neither on the card there is no wider
        /// place.</summary>
        private static bool ClaimOwnLine(PriceFn fit, out string why)
        {
            string most = int.MaxValue + "g";
            string wide = Prices(fit, most, 1.2f), wider = Prices(fit, most, 1.85f);
            why = "glyphs of 1.2 " + wide + ", of 1.85 " + wider;
            return wide == "15+ 15+ 15" && wider == "13+ 13+ 13";
        }

        private static PriceFit MutantPriceFixed(string amount, bool picture, bool swatches, Func<float, float> widthAt) { return new PriceFit { Size = 15f }; }

        /// <summary>15 and 14 are measured, and 13 is taken as it comes.</summary>
        private static PriceFit MutantPriceUnmeasured(string amount, bool picture, bool swatches, Func<float, float> widthAt)
        {
            var fit = new PriceFit { Size = 15f };
            while (fit.Size > 13f && widthAt(fit.Size) > PriceColumn(picture, swatches)) fit.Size -= 1f;
            return fit;
        }

        /// <summary>Card b's name is an estimate again at its first two fits. A text is
        /// fitted at the first look at which labels can be measured, and that name until it
        /// is measured too; no text after that, and none that was measured at once. A text
        /// of a hidden card waits until the card stands on the page. A released card and a
        /// page that was built again have nothing to fit.</summary>
        private static bool ClaimSecondFit(LookFn look, out string why)
        {
            var fits = new SecondFits();
            var fitted = new List<string>();
            bool known = false;
            string away = "c";
            int guesses = 2;
            Predicate<object> stands = card => !Equals(card, away);
            Func<object, CardText, bool> measures = (card, text) => known;
            Action<object, CardText> fit = (card, text) =>
            {
                fitted.Add(card + "." + text);
                fits.Note(card, text, Equals(card, "b") && guesses-- > 0);
            };
            Func<string> next = () => { fitted.Clear(); look(fits, stands, measures, fit); return string.Join(" ", fitted); };
            fits.Note("a", CardText.Price, true);
            fits.Note("a", CardText.Words, false);
            fits.Note("b", CardText.Name, true);
            fits.Note("c", CardText.Words, true);
            fits.Note("d", CardText.Name, true);
            fits.Forget("d");
            string blind = next();
            known = true;
            string looks = next() + ", " + next() + ", " + next() + ", " + next();
            away = null;
            string shown = next() + ", " + next();
            fits.Note("a", CardText.Name, true);
            fits.Clear();
            string built = next();
            why = "blind [" + blind + "], four looks [" + looks + "], the card shown [" + shown + "], built again [" + built + "]";
            return blind == "" && looks == "a.Price b.Name, b.Name, b.Name, " && shown == "c.Words, " && built == "";
        }

        /// <summary>The label at the front of the line can never be measured, and thirty
        /// texts wait behind it: they are all fitted after as many looks as 31 texts
        /// take.</summary>
        private static bool ClaimHeldUp(LookFn look, out string why)
        {
            var fits = new SecondFits();
            int fitted = 0, looks = (31 + SecondFits.TextsALook - 1) / SecondFits.TextsALook;
            for (int card = 0; card <= 30; card++) fits.Note(card, CardText.Name, true);
            for (int i = 0; i < looks; i++)
                look(fits, card => true, (card, text) => !Equals(card, 0), (card, text) => { fits.Note(card, text, false); fitted++; });
            why = fitted + " of 30 after " + looks + " looks";
            return fitted == 30;
        }

        /// <summary>The texts that one look asks, on a page whose labels cannot be measured
        /// and whose every second card is hidden.</summary>
        private static int Asked(LookFn look, int cards)
        {
            var fits = new SecondFits();
            int asked = 0;
            for (int card = 0; card < cards; card++)
                foreach (CardText text in new[] { CardText.Name, CardText.Price, CardText.Words }) fits.Note(card, text, true);
            look(fits, card => { asked++; return (int)card % 2 == 0; }, (card, text) => false, (card, text) => { });
            return asked;
        }

        private static bool ClaimBoundedLook(LookFn look, out string why)
        {
            int small = Asked(look, 40), large = Asked(look, 400);
            why = "a look asks " + small + " texts of 40 cards and " + large + " of 400";
            return small == SecondFits.TextsALook && large == small;
        }

        private static int RealLook(SecondFits fits, Predicate<object> stands, Func<object, CardText, bool> measures, Action<object, CardText> fit)
        {
            return fits.Look(stands, measures, fit);
        }

        /// <summary>A text is taken out of the line by its second fit, an estimate too.</summary>
        private static int MutantOnceMore(SecondFits fits, Predicate<object> stands, Func<object, CardText, bool> measures, Action<object, CardText> fit)
        {
            return fits.Look(stands, measures, (card, text) => { fit(card, text); fits.Note(card, text, false); });
        }

        /// <summary>Each fitted text waits again, so every look fits it.</summary>
        private static int MutantEachLook(SecondFits fits, Predicate<object> stands, Func<object, CardText, bool> measures, Action<object, CardText> fit)
        {
            return fits.Look(stands, measures, (card, text) => { fit(card, text); fits.Note(card, text, true); });
        }

        /// <summary>A look ends at the first label that cannot be measured.</summary>
        private static int MutantFirstAlone(SecondFits fits, Predicate<object> stands, Func<object, CardText, bool> measures, Action<object, CardText> fit)
        {
            bool known = true;
            return fits.Look(stands, (card, text) => known && (known = measures(card, text)), fit);
        }

        private static int MutantAsksAll(SecondFits fits, Predicate<object> stands, Func<object, CardText, bool> measures, Action<object, CardText> fit)
        {
            int n = 0;
            for (int asked = 0; asked < 1200; asked += SecondFits.TextsALook) n += fits.Look(stands, measures, fit);
            return n;
        }

        /// <summary>The box of one of the page's two lines is fitted again at another width,
        /// and at the same one while its height is an estimate.</summary>
        private static bool ClaimEstimatedLine(Action<LineFit, string, float, bool> note, out string why)
        {
            var line = new LineFit();
            bool empty = line.Says("") && !line.Says("words");
            note(line, "words", 300f, true);
            bool guessed = line.Says("words") && line.Due(300f);
            note(line, "words", 300f, false);
            bool stays = !line.Due(300.4f), moves = line.Due(301f);
            note(line, "words", 300f, true);
            line.Clear();
            bool cleared = line.Says("") && !line.Due(0f);
            why = "an estimate is due at its own width: " + guessed + "; a measured height stays: " + stays
                  + ", and is due at another width: " + moves + "; a page built again has no line: " + (empty && cleared);
            return guessed && stays && moves && empty && cleared;
        }

        private static void FieldCases(SelfTestResult r)
        {
            string a, b, c;
            bool once = ClaimSecondFit(MutantOnceMore, out b), each = ClaimSecondFit(MutantEachLook, out c);
            Mutant(r, "mutant fit-once-more: an estimate that its second fit forgets, or a text fitted at every look, reds the second-fit claim",
                   ClaimSecondFit(RealLook, out a), a, once || each, b + "; at every look: " + c);
            Mutant(r, "mutant fit-first-alone: a look that ends at a label it cannot measure reds the held-up claim",
                   ClaimHeldUp(RealLook, out a), a, ClaimHeldUp(MutantFirstAlone, out b), b);
            Mutant(r, "mutant fit-asks-all: a look that asks the whole line reds the bounded-look claim",
                   ClaimBoundedLook(RealLook, out a), a, ClaimBoundedLook(MutantAsksAll, out b), b);
            Mutant(r, "mutant line-guess-stays: an estimated height kept as a measured one reds the estimated-line claim",
                   ClaimEstimatedLine((line, words, width, guessed) => line.Note(words, width, guessed), out a), a,
                   ClaimEstimatedLine((line, words, width, guessed) => line.Note(words, width, false), out b), b);
            Mutant(r, "mutant price-fixed: 15 pt at every width reds the price claim",
                   ClaimPrice(FitPrice, out a), a, ClaimPrice(MutantPriceFixed, out b), b);
            Mutant(r, "mutant price-unmeasured: an amount at 13 that nobody measured reds the own-line claim",
                   ClaimOwnLine(FitPrice, out a), a, ClaimOwnLine(MutantPriceUnmeasured, out b), b);
            Mutant(r, "mutant field-widened: a field wider than its anchor reds the field claim",
                   ClaimField(FieldRect, out a), a, ClaimField(MutantFieldWidened, out b), b);
        }

        // ── Shop fix 9 (rules 6 and 14): the trail and what covers the page ──

        private delegate TrailPlace TrailFn(bool pageHidden, bool shopVisible, bool shopPickerOpen, bool otherCover);
        private enum Picker { None, Shops, Other }

        /// <summary>The screen as the order in which things are painted, the last one on
        /// top, and a preview that counts its starts.</summary>
        private sealed class TrailScreen
        {
            private readonly TrailFn rule;
            private readonly Action<List<string>, TrailPlace> put;
            internal readonly List<string> Order = new List<string>();
            internal int Starts;
            internal bool Running;

            internal TrailScreen(TrailFn rule, Action<List<string>, TrailPlace> put) { this.rule = rule; this.put = put; }

            internal void Start() { Starts++; Running = true; }

            /// <summary>One frame: what covers the page stands over it, and the rule's
            /// answer ends a running trail or puts it in the order. A window of the
            /// game's own drawing hides no page and is no part of the order.</summary>
            internal string Frame(bool shop, Picker picker, bool popup, bool window = false)
            {
                Order.Clear();
                Order.Add("page");
                if (picker != Picker.None) Order.Add("picker");
                if (popup) Order.Add("popup");
                if (Running)
                {
                    var place = rule(picker != Picker.None || popup, shop, picker == Picker.Shops, popup || window);
                    if (place == TrailPlace.Stop) Running = false; else put(Order, place);
                }
                return string.Join(" ", Order);
            }
        }

        /// <summary>As TrailPreview.Under places it: right below the picker, or on top.</summary>
        private static void PutTrail(List<string> order, TrailPlace place)
        {
            if (place == TrailPlace.Behind) order.Insert(order.IndexOf("picker"), "trail"); else order.Add("trail");
        }

        /// <summary>A canvas of a lower order than the page's is below all of it.</summary>
        private static void MutantPutUnderThePage(List<string> order, TrailPlace place)
        {
            if (place == TrailPlace.Behind) order.Insert(0, "trail"); else order.Add("trail");
        }

        /// <summary>The shop's picker opens and closes: a player who then finds no trail
        /// starts one again, so one start means that the same trail went on.</summary>
        private static bool ClaimTrailKept(TrailFn rule, out string why)
        {
            var screen = new TrailScreen(rule, PutTrail);
            screen.Start();
            screen.Frame(true, Picker.None, false);
            screen.Frame(true, Picker.Shops, false);
            bool during = screen.Running;
            screen.Frame(true, Picker.None, false);
            if (!screen.Running) screen.Start();
            why = "while it is open " + (during ? "running" : "stopped") + ", starts " + screen.Starts;
            return during && screen.Starts == 1;
        }

        private static bool ClaimTrailPlace(TrailFn rule, Action<List<string>, TrailPlace> put, out string why)
        {
            var screen = new TrailScreen(rule, put);
            screen.Start();
            string before = screen.Frame(true, Picker.None, false);
            string during = screen.Frame(true, Picker.Shops, false);
            string after = screen.Frame(true, Picker.None, false);
            why = "before [" + before + "], open [" + during + "], closed [" + after + "]";
            return before == "page trail" && during == "page trail picker" && after == "page trail";
        }

        /// <summary>Another picker, a popup, and a popup over the shop's own picker each
        /// end the trail.</summary>
        private static bool ClaimOtherCover(TrailFn rule, out string why)
        {
            bool other = TrailRunsUnder(rule, true, Picker.Other, false);
            bool popup = TrailRunsUnder(rule, true, Picker.None, true);
            bool over = TrailRunsUnder(rule, true, Picker.Shops, true);
            why = "runs under another picker " + other + ", a popup " + popup + ", a popup over the shop's picker " + over;
            return !other && !popup && !over;
        }

        private static bool ClaimTrailPage(TrailFn rule, out string why)
        {
            bool off = TrailRunsUnder(rule, false, Picker.Shops, false), on = TrailRunsUnder(rule, true, Picker.Shops, false);
            why = "runs on another page " + off + ", on the Shop " + on;
            return !off && on;
        }

        /// <summary>The admins' picker of an artist opens over the shop's own picker: the
        /// trail ends. Over the bare page it leaves the trail as it was.</summary>
        private static bool ClaimSecondPicker(bool told, out string why)
        {
            bool over = TrailRunsUnder(TrailUnder, true, Picker.Shops, false, told);
            bool bare = TrailRunsUnder(TrailUnder, true, Picker.None, false, told);
            why = "runs under it over the shop's picker " + over + ", over the bare page " + bare;
            return !over && bare;
        }

        private static bool TrailRunsUnder(TrailFn rule, bool shop, Picker picker, bool popup, bool window = false)
        {
            var screen = new TrailScreen(rule, PutTrail);
            screen.Start();
            screen.Frame(shop, picker, popup, window);
            return screen.Running;
        }

        private static TrailPlace MutantTrailStops(bool hidden, bool shop, bool own, bool other) { return hidden ? TrailPlace.Stop : TrailPlace.Above; }
        private static TrailPlace MutantTrailAnyPicker(bool hidden, bool shop, bool own, bool other) { return TrailUnder(hidden, shop, true, other); }
        private static TrailPlace MutantTrailPopupOver(bool hidden, bool shop, bool own, bool other) { return TrailUnder(hidden, shop, own, false); }
        private static TrailPlace MutantTrailOffPage(bool hidden, bool shop, bool own, bool other) { return TrailUnder(hidden, true, own, other); }
        private static TrailPlace MutantTrailAbove(bool hidden, bool shop, bool own, bool other)
        {
            var place = TrailUnder(hidden, shop, own, other);
            return place == TrailPlace.Behind ? TrailPlace.Above : place;
        }

        private static void TrailCases(SelfTestResult r)
        {
            string a, b;
            bool kept = ClaimTrailKept(TrailUnder, out a), placed = ClaimTrailPlace(TrailUnder, PutTrail, out b);
            Check(r, "trail: the shop's own picker keeps the same trail, between the page and the picker, and above again when it closes",
                  kept && placed, a + "; " + b);
            Mutant(r, "mutant trail-stops: any open picker stopping the trail reds the kept claim",
                   ClaimTrailKept(TrailUnder, out a), a, ClaimTrailKept(MutantTrailStops, out b), b);
            Mutant(r, "mutant trail-any-picker: another picker that keeps the trail reds the other-cover claim",
                   ClaimOtherCover(TrailUnder, out a), a, ClaimOtherCover(MutantTrailAnyPicker, out b), b);
            Mutant(r, "mutant trail-popup-over: a popup over the shop's picker that keeps the trail reds the same claim",
                   ClaimOtherCover(TrailUnder, out a), a, ClaimOtherCover(MutantTrailPopupOver, out b), b);
            Mutant(r, "mutant trail-second-picker: an artist picker of the admins that the rule is not told reds the second-picker claim",
                   ClaimSecondPicker(true, out a), a, ClaimSecondPicker(false, out b), b);
            Mutant(r, "mutant trail-above: a trail that stays above the picker reds the place claim",
                   ClaimTrailPlace(TrailUnder, PutTrail, out a), a, ClaimTrailPlace(MutantTrailAbove, PutTrail, out b), b);
            Mutant(r, "mutant trail-under-the-page: a trail drawn below the page reds the place claim",
                   ClaimTrailPlace(TrailUnder, PutTrail, out a), a, ClaimTrailPlace(TrailUnder, MutantPutUnderThePage, out b), b);
            Mutant(r, "mutant trail-off-page: a trail that goes on when the page is not the Shop reds the page claim",
                   ClaimTrailPage(TrailUnder, out a), a, ClaimTrailPage(MutantTrailOffPage, out b), b);
        }

        // ── The fixture ─────────────────────────────────────────────────────

        private static Item I(string kind, string sku, int price, string name = null, string artist = null,
                              bool owned = false, int rank = 0, bool vanilla = false, string desc = null, long id = 0)
        {
            return new Item
            {
                Id = id != 0 ? id : StableId(sku), Sku = sku, Kind = kind, Name = name ?? ("Name " + sku),
                Description = desc ?? ("Text of " + sku), Rarity = "common", PreviewColor = "#AABBCC",
                ArtistName = artist, Price = price, Owned = owned, NametagRank = rank, VanillaStyled = vanilla,
            };
        }

        /// <summary>An id from the sku that is the same in every run (string.GetHashCode is not).</summary>
        private static long StableId(string sku)
        {
            long h = 7;
            foreach (char ch in sku) h = (h * 31 + ch) & 0x7FFFFFFF;
            return h + 1;
        }

        private static List<Item> Fx()
        {
            return new List<Item>
            {
                I("face", "fc_one", 300, artist: "Nix"), I("face", "fc_two", 100), I("face", "fc_three", 200, artist: "Ola"),
                I("face", "fc_four", 500, artist: "Nix"),
                I("nametag", "nt_bold", 100, rank: 0), I("nametag", "nt_red", 150, rank: 1), I("nametag", "nt_neon", 400, rank: 2),
                I("nametag", "nt_glow", 300, rank: 3),
                I("color", "mc_sky", 200, name: "Sky", vanilla: true), I("color", "mc_custom", 100, name: "Custom"),
                I("color", "mc_gold", 100, name: "Gold", vanilla: true),
                I("title", "tt_free_owned", 0, owned: true), I("title", "tt_free", 0), I("title", "tt_rung", 100),
                I("title", "tt_paid", 250), I("title", "tt_paid_two", 50),
                I("trail", "tr_comet", 200, name: "Tail"), I("trail", "tr_mist", 100), I("trail", "tr_dust", 100),
                I("dance", "dn_spin", 300), I("player_color", "pc_ember", 150), I("cursor_color", "cu_ice", 50),
                I("player_effect", "pe_halo", 500), I("utility", "util_hide_gold", 0),
                I("music_album", "mu_album", 100), I("badge", "bd_odd", 75),
            };
        }

        private static PlanInput In(List<Item> items, int cat = CatAll, string search = "", ICollection<string> artists = null,
                                ICollection<string> newest = null, int balance = 300, string selected = null,
                                string gen = "en|Pat|0|E", Func<Item, bool> active = null, Func<Item, bool> prev = null,
                                Func<Item, bool> art = null, Func<Item, string> shown = null)
        {
            return new PlanInput
            {
                Items = items, Category = cat, Search = search, Artists = artists ?? new List<string>(),
                NewestFaceSkus = newest ?? new List<string>(), LadderFolded = new List<string> { "tt_rung" }, LadderRows = 1,
                Balance = balance, SelectedSku = selected, Generation = gen,
                Active = active, Previewing = prev, ArtReady = art, ShownText = shown,
            };
        }

        private static List<string> Skus(Section s) { var l = new List<string>(); foreach (var c in s.Cards) l.Add(c.It.Sku); return l; }
        private static string J(List<string> l) { return string.Join(",", l.ToArray()); }
        private static int CountNonMusic(List<Item> items) { int n = 0; foreach (var it in items) if (it.Kind != "music_album") n++; return n; }

        // ── The plan ────────────────────────────────────────────────────────

        private static void PlanCases(SelfTestResult r)
        {
            var fx = Fx();
            var all = Build(In(fx));
            bool music = false;
            foreach (var s in all.Sections) foreach (var c in s.Cards) if (c.It.Kind == "music_album") music = true;
            Eq(r, "plan: a music row is dropped, never a title", music, false);
            Eq(r, "plan: an unknown kind is a title", Skus(all[Sec.TitlesPaid]).Contains("bd_odd"), true);
            var order = new List<string>();
            foreach (var s in all.Sections) if (s.Shown) order.Add(s.Id.ToString());
            Eq(r, "plan: All shows every section in the tab order", J(order),
               "Faces,Nametags,Colors,TitlesFree,TitlesPaid,Trails,Dances,PColors,Cursors,Effects,Others");
            var trails = Build(In(fx, CatTrails));
            var shownT = new List<string>();
            foreach (var s in trails.Sections) if (s.Shown) shownT.Add(s.Id.ToString());
            Eq(r, "plan: a category keeps only its own sections", J(shownT), "Trails");
            var titles = Build(In(fx, CatTitles));
            Eq(r, "plan: the Titles category keeps both title grids", titles[Sec.TitlesFree].Shown && titles[Sec.TitlesPaid].Shown && !titles[Sec.Faces].Shown, true);
            Eq(r, "plan: cheapest first, equal prices keep their order", J(Skus(all[Sec.Trails])), "tr_mist,tr_dust,tr_comet");
            Eq(r, "plan: colors put the vanilla presets first, then price, then name", J(Skus(all[Sec.Colors])), "mc_gold,mc_sky,mc_custom");
            Eq(r, "plan: nametags by rank, then price", J(Skus(all[Sec.Nametags])), "nt_bold,nt_red,nt_neon,nt_glow");
            Eq(r, "plan: free titles owned first", J(Skus(all[Sec.TitlesFree])), "tt_free_owned,tt_free");
            Eq(r, "plan: titles for gold cheapest first", J(Skus(all[Sec.TitlesPaid])), "tt_paid_two,bd_odd,tt_paid");
            Eq(r, "plan: ladder rungs leave the list while the ladders show", all.LaddersShown && !Skus(all[Sec.TitlesPaid]).Contains("tt_rung"), true);
            var searched = Build(In(fx, search: "tt_"));
            Eq(r, "plan: a search hides the ladders and shows their rungs as cards",
               !searched.LaddersShown && Skus(searched[Sec.TitlesPaid]).Contains("tt_rung"), true);
            Eq(r, "plan: a category without titles shows no ladders", trails.LaddersShown, false);
            var onlyLadder = new List<Item> { I("title", "tt_rung", 100) };
            var ol = Build(In(onlyLadder));
            Eq(r, "plan: the Titles header stands for ladders alone", ol.TitlesHeader && !ol[Sec.TitlesFree].Shown && !ol[Sec.TitlesPaid].Shown, true);
            var noLadder = In(new List<Item>());
            noLadder.LadderRows = 0;
            Eq(r, "plan: no title and no ladder, no Titles header", Build(noLadder).TitlesHeader, false);
            Eq(r, "plan: the total counts every card", all.Total, CountNonMusic(fx) - 1);
            Eq(r, "plan: the card cap is above the total", CardCap > all.Total, true);
        }

        // ── The search (T2) ────────────────────────────────────────────────

        private static void SearchCases(SelfTestResult r)
        {
            var fx = Fx();
            Eq(r, "search: matches the name, case ignored", Matches(I("trail", "tr_x", 1, name: "Golden Tail"), "golden", null), true);
            Eq(r, "search: matches the description", Matches(I("trail", "tr_x", 1, desc: "sparkles behind you"), "SPARK", null), true);
            Eq(r, "search: matches the artist", Matches(I("face", "fc_x", 1, artist: "Nix"), "nix", null), true);
            Eq(r, "search: matches the sku", Matches(I("trail", "tr_comet", 1, name: "Tail"), "comet", null), true);
            Eq(r, "search: matches the words the player sees", Matches(I("trail", "tr_x", 1, name: "Tail"), "hvost", it => "Hvost"), true);
            Eq(r, "search: a miss is a miss", Matches(I("trail", "tr_x", 1, name: "Tail"), "zzz", it => "Hvost"), false);
            Eq(r, "search: an empty or blank search keeps all", Matches(I("trail", "tr_x", 1), "  ", null), true);
            var none = Build(In(fx, search: "no such thing"));
            bool any = false;
            foreach (var s in none.Sections) any |= s.Shown;
            Eq(r, "search: nothing matching shows no section", any || none.TitlesHeader || none.EquipHintShown, false);
            Eq(r, "search: the kept text is cut at the maximum", CleanSearch(new string('a', SearchMax + 9)).Length, SearchMax);
            Eq(r, "search: the kept text has no line break", CleanSearch("a\r\nb"), "ab");
            var t = Build(In(fx, search: "comet"));
            Eq(r, "search: a sku search finds its card in its section", J(Skus(t[Sec.Trails])), "tr_comet");
        }

        // ── The artist picker (T3) ──────────────────────────────────────────

        private static void ArtistCases(SelfTestResult r)
        {
            var fx = Fx();
            var all = Build(In(fx));
            Eq(r, "artists: the picker shows when a face is credited", all.ArtistPickerShown, true);
            Eq(r, "artists: roster sorted, House last", J(all.ArtistRoster), "Nix,Ola,House");
            var two = Build(In(fx, artists: new List<string> { "Ola", "House" }));
            Eq(r, "artists: two ticked artists show both, nobody else", J(Skus(two[Sec.Faces])), "fc_two,fc_three");
            var nw = Build(In(fx, artists: new List<string> { NewFilter }, newest: new List<string> { "fc_four" }));
            Eq(r, "artists: New shows the newest faces", J(Skus(nw[Sec.Faces])), "fc_four");
            var nwOff = Build(In(fx, artists: new List<string> { NewFilter }));
            Eq(r, "artists: New with no newest faces is dropped", nwOff.ArtistsKept.Count == 0 && nwOff[Sec.Faces].Cards.Count == 4, true);
            var gone = Build(In(fx, artists: new List<string> { "Somebody", "Nix" }));
            Eq(r, "artists: a ticked name gone from the roster is dropped", J(gone.ArtistsKept), "Nix");
            var empty = Build(In(fx, artists: new List<string> { NewFilter }, newest: new List<string> { "nt_bold" }));
            Eq(r, "artists: a choice that shows nothing goes back to all", empty.ArtistsKept.Count == 0 && empty[Sec.Faces].Cards.Count == 4, true);
            var typing = Build(In(fx, search: "fc_one"));
            Eq(r, "artists: the roster does not change while typing", J(typing.ArtistRoster), "Nix,Ola,House");
            var uncredited = new List<Item> { I("face", "fc_a", 1), I("face", "fc_b", 2) };
            Eq(r, "artists: no credited face, no picker", Build(In(uncredited)).ArtistPickerShown, false);
            Eq(r, "artists: another category, no picker", Build(In(fx, CatTrails)).ArtistPickerShown, false);
            Eq(r, "hint: the equip line stands while faces show", all.EquipHintShown, true);
            Eq(r, "hint: no faces shown, no equip line", Build(In(fx, CatTrails)).EquipHintShown, false);
        }

        // ── The state ───────────────────────────────────────────────────────

        private static void StateCases(SelfTestResult r)
        {
            var it = I("trail", "tr_x", 200);
            string baseS = StateOf(it, In(null));
            var own = I("trail", "tr_x", 200, owned: true); own.Id = it.Id;
            Eq(r, "state: owning changes it", StateOf(own, In(null)) != baseS, true);
            Eq(r, "state: affording changes it", StateOf(it, In(null, balance: 100)) != baseS, true);
            Eq(r, "state: equipping changes it", StateOf(it, In(null, active: x => true)) != baseS, true);
            Eq(r, "state: selecting changes it", StateOf(it, In(null, selected: "tr_x")) != baseS, true);
            Eq(r, "state: another card selected leaves it", StateOf(it, In(null, selected: "tr_other")) == baseS, true);
            Eq(r, "state: a preview changes it", StateOf(it, In(null, prev: x => true)) != baseS, true);
            Eq(r, "state: the picture arriving changes it", StateOf(it, In(null, art: x => true)) != baseS, true);
            Eq(r, "state: the generation changes it", StateOf(it, In(null, gen: "ru|Pat|0|E")) != baseS, true);
            var cheaper = I("trail", "tr_x", 150); cheaper.Id = it.Id;
            Eq(r, "state: a new price changes it", StateOf(cheaper, In(null)) != baseS, true);
            var sold = I("trail", "tr_x", 200); sold.Id = it.Id; sold.StockLimit = 10; sold.StockSold = 10;
            Eq(r, "state: the stock changes it", StateOf(sold, In(null)) != baseS, true);
            Eq(r, "state: the same item and context give the same state", StateOf(I("trail", "tr_x", 200), In(null)) == baseS, true);
        }

        // ── The difference (B2) ─────────────────────────────────────────────

        /// <summary>The diff's definition, checked op by op: every bound slot's card
        /// changed key or state, every changed slot of a shown section is bound,
        /// the slots past the new count are released, a hidden section has no op.</summary>
        private static bool Exact(Plan held, Plan next, Diff d, out string why)
        {
            var bound = new HashSet<string>();
            var released = new HashSet<string>();
            foreach (var o in d.Ops) (o.Card != null ? bound : released).Add((int)o.Section + ":" + o.Index);
            for (int s = 0; s < SectionCount; s++)
            {
                var nx = next.Sections[s];
                var old = held != null ? held.Sections[s] : null;
                int oc = old != null ? old.Cards.Count : 0;
                if (!nx.Shown)
                {
                    for (int i = 0; i < Math.Max(oc, 1); i++)
                        if (bound.Contains(s + ":" + i) || released.Contains(s + ":" + i)) { why = "an op in hidden section " + (Sec)s; return false; }
                    continue;
                }
                for (int i = 0; i < nx.Cards.Count; i++)
                {
                    bool changed = i >= oc || old.Cards[i].Key != nx.Cards[i].Key || old.Cards[i].State != nx.Cards[i].State;
                    if (changed != bound.Contains(s + ":" + i)) { why = (Sec)s + "[" + i + "] changed=" + changed + " bound=" + !changed; return false; }
                }
                for (int i = nx.Cards.Count; i < oc; i++)
                    if (!released.Contains(s + ":" + i)) { why = (Sec)s + "[" + i + "] not released"; return false; }
            }
            why = "ops " + d.Ops.Count;
            return true;
        }

        private static void DiffCases(SelfTestResult r)
        {
            var fx = Fx();
            var p1 = Build(In(fx));
            var d1 = Difference(null, p1);
            Eq(r, "diff: the first plan binds every shown card, once", d1.Binds == p1.Total && d1.Releases == 0, true);
            string why;
            Check(r, "diff: the first plan is exact", Exact(null, p1, d1, out why), why);
            Eq(r, "diff: an answer that changes nothing applies nothing", Difference(d1.Applied, Build(In(Fx()))).Ops.Count, 0);
            Check(r, "diff: a buy rebinds only the cards whose state changed", ClaimBuy(Difference, out why), why);
            Check(r, "diff: a category click applies only that category's cards", ClaimCategory(Difference, out why), why);
            Check(r, "diff: a narrowed search releases the trailing slots", ClaimNarrow(Difference, out why), why);
            Check(r, "diff: a search key applies only cards whose place or state changed", ClaimSearchKey(Difference, out why), why);
            // a select click: the old and the new selected card, nothing else
            var sa = Difference(null, Build(In(fx, selected: "tr_mist"))).Applied;
            var sb = Difference(sa, Build(In(fx, selected: "tr_comet")));
            Eq(r, "diff: a select click rebinds the two cards it moves between", sb.Binds, 2);
            // a hidden section keeps its cards as painted
            var hidden = Difference(d1.Applied, Build(In(fx, CatTrails)));
            Eq(r, "diff: a hidden section keeps its cards as painted", hidden.Applied[Sec.Faces].Cards.Count == p1[Sec.Faces].Cards.Count && !hidden.Shown[(int)Sec.Faces], true);
            // the picture arriving for one face rebinds that face only
            var artIn = Difference(d1.Applied, Build(In(fx, art: x => x.Sku == "fc_three")));
            Eq(r, "diff: one picture arriving rebinds its card only", artIn.Binds == 1 && artIn.Ops[0].Card.It.Sku == "fc_three", true);
            // a language switch repaints every shown card
            var lang = Difference(d1.Applied, Build(In(fx, gen: "ru|Pat|0|E")));
            Eq(r, "diff: a new generation repaints every shown card", lang.Binds, p1.Total);
        }

        private delegate Diff DiffFn(Plan held, Plan next);

        private static bool ClaimBuy(DiffFn diff, out string why)
        {
            var before = Fx();
            var held = diff(null, Build(In(before, balance: 300))).Applied;
            var after = Fx();
            foreach (var it in after) if (it.Sku == "nt_glow") it.Owned = true;
            var next = Build(In(after, balance: 0));
            var d = diff(held, next);
            var want = new HashSet<string>();
            for (int s = 0; s < SectionCount; s++)
                for (int i = 0; i < next.Sections[s].Cards.Count; i++)
                    if (held.Sections[s].Cards.Count <= i || held.Sections[s].Cards[i].State != next.Sections[s].Cards[i].State)
                        want.Add(next.Sections[s].Cards[i].It.Sku);
            var got = new HashSet<string>();
            foreach (var o in d.Ops) if (o.Card != null) got.Add(o.Card.It.Sku);
            bool bought = got.Contains("nt_glow"), free = !got.Contains("tt_free") && !got.Contains("util_hide_gold");
            bool dear = !got.Contains("fc_four") && !got.Contains("pe_halo");
            why = "got " + got.Count + " want " + want.Count + " bought " + bought + " free-untouched " + free + " dear-untouched " + dear;
            return got.SetEquals(want) && bought && free && dear && want.Count < next.Total;
        }

        private static bool ClaimCategory(DiffFn diff, out string why)
        {
            var fx = Fx();
            var held = diff(null, Build(In(fx, CatTrails))).Applied;
            var next = Build(In(fx, CatTitles));
            var d = diff(held, next);
            bool inside = true;
            foreach (var o in d.Ops) inside &= o.Section == Sec.TitlesFree || o.Section == Sec.TitlesPaid;
            int titles = next[Sec.TitlesFree].Cards.Count + next[Sec.TitlesPaid].Cards.Count;
            var back = diff(d.Applied, Build(In(fx, CatTrails)));
            why = "ops " + d.Ops.Count + " titles " + titles + " inside " + inside + " back " + back.Ops.Count;
            return inside && d.Binds == titles && back.Ops.Count == 0;
        }

        private static bool ClaimNarrow(DiffFn diff, out string why)
        {
            var fx = Fx();
            var held = diff(null, Build(In(fx))).Applied;
            var next = Build(In(fx, search: "nix"));
            var d = diff(held, next);
            var rel = new List<string>();
            foreach (var o in d.Ops) if (o.Card == null) rel.Add(o.Section + "[" + o.Index + "]");
            string e;
            bool exact = Exact(held, next, d, out e);
            why = "released " + J(rel) + "; " + e;
            return exact && J(rel) == "Faces[2],Faces[3]";
        }

        private static bool ClaimSearchKey(DiffFn diff, out string why)
        {
            var fx = Fx();
            var held = diff(null, Build(In(fx))).Applied;
            string all = "";
            foreach (var q in new[] { "t", "tr", "tr_", "tr_m", "tr_", "" })
            {
                var next = Build(In(fx, search: q));
                var d = diff(held, next);
                string e;
                if (!Exact(held, next, d, out e)) { why = "after '" + q + "': " + e; return false; }
                all += q + ":" + d.Ops.Count + " ";
                held = d.Applied;
            }
            // back at an empty search, the page holds the All plan again
            var last = diff(held, Build(In(fx)));
            why = all + "| last " + last.Ops.Count;
            return last.Ops.Count == 0;
        }

        // ── The settle clock (B2) ───────────────────────────────────────────

        private interface IClock { void Typed(float now); bool Due(float now); }
        private sealed class RealClock : IClock
        {
            private readonly SettleClock c = new SettleClock();
            public void Typed(float now) { c.Typed(now); }
            public bool Due(float now) { return c.Due(now); }
        }

        /// <summary>Five keys 80 ms apart, frames at 60 a second for two seconds:
        /// the plans made, and the first frame one was made at.</summary>
        private static int PlansFor(IClock clock, out float first)
        {
            float[] keys = { 0f, 0.08f, 0.16f, 0.24f, 0.32f };
            int k = 0, plans = 0;
            first = -1f;
            for (int f = 0; f <= 120; f++)
            {
                float now = f / 60f;
                while (k < keys.Length && keys[k] <= now) { clock.Typed(keys[k]); k++; }
                if (clock.Due(now)) { plans++; if (first < 0f) first = now; }
            }
            return plans;
        }

        private static bool ClaimOnePlan(Func<IClock> make, out string why)
        {
            float first;
            int plans = PlansFor(make(), out first);
            why = "plans " + plans + " first at " + first.ToString("0.000");
            return plans == 1 && first >= 0.32f + SearchSettleSeconds - 0.0001f && first < 0.32f + SearchSettleSeconds + 0.02f;
        }

        private static void ClockCases(SelfTestResult r)
        {
            string why;
            Check(r, "clock: a burst of five keys makes one plan", ClaimOnePlan(() => new RealClock(), out why), why);
            var c = new SettleClock();
            c.Typed(1f);
            Eq(r, "clock: no plan before the settle time", c.Due(1f + SearchSettleSeconds - 0.01f), false);
            Eq(r, "clock: a plan at the settle time", c.Due(1f + SearchSettleSeconds), true);
            Eq(r, "clock: only once", c.Due(5f), false);
            Eq(r, "clock: the settle time is 0.25 s", SearchSettleSeconds, 0.25f);
            Eq(r, "clock: nothing typed, nothing due", new SettleClock().Due(10f), false);
        }

        // ── The pool (B3) ───────────────────────────────────────────────────

        private delegate int GrowFn(int[] slots, Diff d);

        private static bool ClaimPool(DiffFn diff, GrowFn grow, out string why)
        {
            var fx = Fx();
            var slots = new int[SectionCount];
            Plan held = null;
            int made = 0;
            var steps = new List<PlanInput> { In(fx) };
            for (int cat = 1; cat <= 10; cat++) steps.Add(In(fx, cat));
            steps.Add(In(fx));
            foreach (var q in new[] { "nix", "", "tr_", "", "o", "" }) steps.Add(In(fx, search: q));
            steps.Add(In(fx, artists: new List<string> { "Ola" }));
            steps.Add(In(fx));
            foreach (var inp in steps)
            {
                var d = diff(held, Build(inp));
                made = grow(slots, d);
                held = d.Applied;
            }
            int allCards = Build(In(fx)).Total;
            why = "made " + made + " All cards " + allCards + " items " + CountNonMusic(fx);
            return made <= CountNonMusic(fx) && made >= allCards && made <= CardCap;
        }

        private static void PoolCases(SelfTestResult r)
        {
            var fx = Fx();
            var slots = new int[SectionCount];
            int none = 0;
            foreach (int n in slots) none += n;
            Eq(r, "pool: nothing is made before a plan is applied", none, 0);
            var slotsT = new int[SectionCount];
            int afterTrails = GrowSlots(slotsT, Difference(null, Build(In(fx, CatTrails))));
            Eq(r, "pool: one category makes only its own cards", afterTrails, 3);
            var slotsA = new int[SectionCount];
            Plan held = null;
            int made = 0;
            for (int cat = 0; cat <= 10; cat++) { var d = Difference(held, Build(In(fx, cat))); made = GrowSlots(slotsA, d); held = d.Applied; }
            Eq(r, "pool: after each category once, the cards made equal All's cards", made, Build(In(fx)).Total);
            string why;
            Check(r, "pool: searches and filters never make a card beyond the catalogue", ClaimPool(Difference, GrowSlots, out why), why);
        }

        // ── The press (B5) ──────────────────────────────────────────────────

        private delegate bool PressFn(bool shown, string binding, string sku);

        private static bool ClaimPressOther(PressFn press, out string why)
        {
            var a = I("trail", "tr_a", 100);
            var b = I("trail", "tr_b", 100);
            bool same = press(true, BindingOf(a, false), "tr_a");
            bool other = press(true, BindingOf(b, false), "tr_a");
            bool released = press(true, "", "tr_a");
            bool hidden = press(false, BindingOf(a, false), "tr_a");
            why = "same " + same + " other " + other + " released " + released + " hidden " + hidden;
            return same && !other && !released && !hidden;
        }

        private static void PressCases(SelfTestResult r)
        {
            var a = I("trail", "tr_a", 100);
            Eq(r, "press: a shown card bound to the sku acts", PressAllowed(true, BindingOf(a, false), "tr_a"), true);
            Eq(r, "press: a released card refuses", PressAllowed(true, "", "tr_a"), false);
            Eq(r, "press: a hidden card refuses", PressAllowed(false, BindingOf(a, false), "tr_a"), false);
            Eq(r, "press: a card bound to another sku refuses", PressAllowed(true, BindingOf(I("trail", "tr_b", 1), false), "tr_a"), false);
            Eq(r, "press: a sku that is a prefix of the bound one refuses", PressAllowed(true, BindingOf(I("trail", "tr_ab", 1), false), "tr_a"), false);
            Eq(r, "press: an empty sku refuses", PressAllowed(true, BindingOf(a, false), ""), false);
            Eq(r, "press: the binding names the sku first", BindingOf(a, true).StartsWith("tr_a|"), true);
        }

        // ── The mutants (B9): each claim green on the rule, red on its mutant ─

        private static Diff MutantDiffAll(Plan held, Plan next)
        {
            var d = Difference(held, next);
            d.Ops.Clear();
            for (int s = 0; s < SectionCount; s++)
                if (next.Sections[s].Shown)
                    for (int i = 0; i < next.Sections[s].Cards.Count; i++)
                        d.Ops.Add(new Op { Section = (Sec)s, Index = i, Card = next.Sections[s].Cards[i] });
            return d;
        }

        private static Diff MutantDiffKeyOnly(Plan held, Plan next)
        {
            var d = Difference(held, next);
            d.Ops.RemoveAll(o => o.Card != null && held != null && o.Index < held.Sections[(int)o.Section].Cards.Count
                                 && held.Sections[(int)o.Section].Cards[o.Index].Key == o.Card.Key);
            return d;
        }

        private static Diff MutantDiffHidden(Plan held, Plan next)
        {
            var d = Difference(held, next);
            if (held != null)
                for (int s = 0; s < SectionCount; s++)
                    if (!next.Sections[s].Shown)
                        for (int i = 0; i < held.Sections[s].Cards.Count; i++)
                            d.Ops.Add(new Op { Section = (Sec)s, Index = i, Card = held.Sections[s].Cards[i] });
            return d;
        }

        private static Diff MutantDiffNoRelease(Plan held, Plan next)
        {
            var d = Difference(held, next);
            d.Ops.RemoveAll(o => o.Card == null);
            return d;
        }

        private sealed class ClockNoReset : IClock
        {
            private float at = -1f;
            public void Typed(float now) { at = now; }
            public bool Due(float now) { return at >= 0f && now - at >= SearchSettleSeconds; }
        }
        private sealed class ClockEveryKey : IClock
        {
            private bool typed;
            public void Typed(float now) { typed = true; }
            public bool Due(float now) { bool t = typed; typed = false; return t; }
        }

        private static int MutantGrowNoReuse(int[] slots, Diff d)
        {
            foreach (var o in d.Ops) if (o.Card != null) slots[(int)o.Section]++;
            int t = 0;
            foreach (int n in slots) t += n;
            return t;
        }

        private static bool MutantPressNoSku(bool shown, string binding, string sku)
        {
            return shown && !string.IsNullOrEmpty(binding) && !string.IsNullOrEmpty(sku);
        }

        private static bool MutantMatchNameOnly(Item it, string q, Func<Item, string> shown)
        {
            q = (q ?? "").Trim();
            return q.Length == 0 || (it.Name ?? "").IndexOf(q, StringComparison.OrdinalIgnoreCase) >= 0;
        }

        private static bool ClaimSearchFields(Func<Item, string, Func<Item, string>, bool> match, out string why)
        {
            bool artist = match(I("face", "fc_x", 1, name: "Mask", artist: "Nix"), "nix", null);
            bool sku = match(I("trail", "tr_comet", 1, name: "Tail"), "comet", null);
            bool desc = match(I("trail", "tr_x", 1, name: "Tail", desc: "sparkles"), "spark", null);
            bool shown = match(I("trail", "tr_x", 1, name: "Tail"), "hvost", x => "Hvost");
            why = "artist " + artist + " sku " + sku + " desc " + desc + " shown " + shown;
            return artist && sku && desc && shown;
        }

        private static void Mutant(SelfTestResult r, string name, bool real, string realWhy, bool mutant, string mutWhy)
        {
            Check(r, name, real && !mutant, "real " + (real ? "green " : "RED ") + realWhy + " | mutant " + (mutant ? "STAYED GREEN " : "red as required ") + mutWhy);
        }

        private static void MutantCases(SelfTestResult r)
        {
            string a, b;
            var fx = Fx();
            var held = Difference(null, Build(In(fx))).Applied;
            Func<DiffFn, bool> nothing = fn => fn(held, Build(In(Fx()))).Ops.Count == 0;
            Mutant(r, "mutant diff-all: binding every shown card reds the nothing-changed claim",
                   nothing(Difference), "", nothing(MutantDiffAll), "");
            Mutant(r, "mutant diff-key-only: comparing keys only reds the buy claim",
                   ClaimBuy(Difference, out a), a, ClaimBuy(MutantDiffKeyOnly, out b), b);
            Mutant(r, "mutant diff-hidden: painting hidden sections reds the category claim",
                   ClaimCategory(Difference, out a), a, ClaimCategory(MutantDiffHidden, out b), b);
            Mutant(r, "mutant diff-no-release: keeping the trailing slots reds the narrowed-search claim",
                   ClaimNarrow(Difference, out a), a, ClaimNarrow(MutantDiffNoRelease, out b), b);
            Mutant(r, "mutant diff-all: binding every shown card reds the search-key claim",
                   ClaimSearchKey(Difference, out a), a, ClaimSearchKey(MutantDiffAll, out b), b);
            Mutant(r, "mutant clock-no-reset: a clock that stays due reds the one-plan claim",
                   ClaimOnePlan(() => new RealClock(), out a), a, ClaimOnePlan(() => new ClockNoReset(), out b), b);
            Mutant(r, "mutant clock-every-key: a plan per key reds the one-plan claim",
                   ClaimOnePlan(() => new RealClock(), out a), a, ClaimOnePlan(() => new ClockEveryKey(), out b), b);
            Mutant(r, "mutant pool-no-reuse: a new card per bind reds the pool claim",
                   ClaimPool(Difference, GrowSlots, out a), a, ClaimPool(Difference, MutantGrowNoReuse, out b), b);
            Mutant(r, "mutant press-no-sku: ignoring the binding's sku reds the press claim",
                   ClaimPressOther(PressAllowed, out a), a, ClaimPressOther(MutantPressNoSku, out b), b);
            Mutant(r, "mutant search-name-only: a name-only search reds the fields claim",
                   ClaimSearchFields(Matches, out a), a, ClaimSearchFields(MutantMatchNameOnly, out b), b);
        }

        // ── Helpers ─────────────────────────────────────────────────────────

        private static void Check(SelfTestResult r, string name, bool ok, string detail)
        {
            if (ok) r.Passed++; else r.Failed++;
            r.Report.Append(ok ? "PASS" : "FAIL").Append(" | case=").Append(name).Append(" | ")
                    .Append((detail ?? "").Replace('\n', ' ')).Append('\n');
        }
        private static void Eq(SelfTestResult r, string name, bool got, bool want) { Eq(r, name, got ? "true" : "false", want ? "true" : "false"); }
        private static void Eq(SelfTestResult r, string name, float got, float want) { Eq(r, name, got.ToString("R"), want.ToString("R")); }
        private static void Eq(SelfTestResult r, string name, int got, int want) { Eq(r, name, got.ToString(), want.ToString()); }
        private static void Eq(SelfTestResult r, string name, string got, string want)
        {
            Check(r, name, got == want, "got " + got + " want " + want);
        }
    }
}

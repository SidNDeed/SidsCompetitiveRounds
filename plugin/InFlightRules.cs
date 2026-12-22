using System;

namespace CompetitiveRounds
{
    /// <summary>F4 (CLIENT-FOLD-4-FIX1, the method of lesson 508): the one helper for an
    /// in-flight mark ("a read of this is under way, ask no second one"). A mark records
    /// the host object that drives its request and a generation, and it expires by a
    /// bound, not by a list of the ways a request can end:
    ///  - a mark whose host reads gone refuses no read;
    ///  - a mark older than its request's own time limit plus a margin refuses no read;
    ///  - a completion whose generation is not the current one changes nothing and
    ///    releases nothing of its successor.
    /// GaveUp says that a request held the mark and was given up by one of the first two;
    /// a page shows that as a failed read (or its own timer asks again), never as
    /// "reading". Unity-free: the host's liveness and the clock come in from the caller
    /// (FlightHost on the game side); executed by the client rules harness (suite
    /// "overlay").</summary>
    internal sealed class InFlightMark
    {
        /// <summary>An admin read's own limit, from GetRequest's: the read gate's hold
        /// (ReadGateRules.HoldLimitSeconds), up to seven attempts of 20 s each (the first,
        /// one new session, four replication retries, one unavailable retry) and 20 s of
        /// waits between them; plus a minute of margin.</summary>
        internal static readonly double AdminReadSeconds = ReadGateRules.HoldLimitSeconds + 7 * 20.0 + 20.0 + 60.0;

        internal readonly double Bound;
        private bool _on;
        private double _at;
        private int _gen;
        private Func<bool> _hostGone;

        internal InFlightMark(double bound) { Bound = bound; }

        /// <summary>A request starts, driven by the host that hostGone reads, at now.
        /// Returns the request's generation.</summary>
        internal int Begin(Func<bool> hostGone, double now)
        {
            _hostGone = hostGone;
            _on = true;
            _at = now;
            return ++_gen;
        }

        /// <summary>True while the mark refuses a second read: a request holds it, its
        /// host stands, and its bound has not passed.</summary>
        internal bool Busy(double now)
        {
            if (!_on) return false;
            if (_hostGone != null && _hostGone()) return false;
            return now - _at <= Bound;
        }

        /// <summary>True when a request held the mark and was given up (its host gone or
        /// its bound passed) with no answer.</summary>
        internal bool GaveUp(double now) { return _on && !Busy(now); }

        /// <summary>The answer of generation g: true, and the mark released, only when g
        /// is the current generation; an older answer changes nothing.</summary>
        internal bool End(int g)
        {
            if (g != _gen) return false;
            _on = false;
            _hostGone = null;
            return true;
        }

        /// <summary>The generation of the latest request (0 before any).</summary>
        internal int Gen { get { return _gen; } }

        /// <summary>Whether g is the latest request's generation: an answer of an older
        /// request, or one still on the wire at a Clear, is not.</summary>
        internal bool IsCurrent(int g) { return g == _gen; }

        /// <summary>No request holds the mark and every answer still on the wire is an
        /// older generation (F1's drop).</summary>
        internal void Clear()
        {
            _on = false;
            _hostGone = null;
            _gen++;
        }
    }

    /// <summary>M3 (CLIENT-FOLD-4-FIX2): a page's busy mark (a button held while its
    /// request is out, a list "reading") on the one helper above: On reads the mark at
    /// the clock's now; Set starts a request with the host it is handed and returns its
    /// generation; Release(g) ends that request alone; Clear forgets every request.</summary>
    internal sealed class FlightFlag
    {
        private readonly InFlightMark _mark;
        private readonly Func<double> _clock;
        private readonly Func<Func<bool>> _host;

        internal FlightFlag(double bound, Func<double> clock, Func<Func<bool>> host)
        {
            _mark = new InFlightMark(bound);
            _clock = clock;
            _host = host;
        }

        internal bool On { get { return _mark.Busy(_clock()); } }
        internal bool GaveUp { get { return _mark.GaveUp(_clock()); } }
        internal int Set() { return _mark.Begin(_host == null ? null : _host(), _clock()); }
        internal bool Release(int g) { return _mark.End(g); }
        /// <summary>FIX 1B R3: whether g is the latest request's generation (a Clear or a newer Set makes
        /// it older); an answer asks it before it writes anything.</summary>
        internal bool IsCurrent(int g) { return _mark.IsCurrent(g); }
        internal void Clear() { _mark.Clear(); }
    }
}

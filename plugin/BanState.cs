using System;
using System.Collections.Generic;
using UnityEngine;

namespace CompetitiveRounds
{
    /// <summary>
    /// The banned player's own game (ask 2026-11-13, B5 and B6's client half).
    ///
    /// Set from the sign-in answer: a 409 whose detail starts with "Banned"
    /// (ApiClient.PostSteamAuth). From then on the client is LOCKED:
    ///   - its next Steam ticket goes to POST /auth/steam/banned, whose answer
    ///     is a ban session (X-Ban-Token) plus the reason and the end time;
    ///   - GET /ban/me keeps that current every 60 s, and once more when the
    ///     countdown reaches 0;
    ///   - when the mint answers 404, 503 or 410 (a server without the ban
    ///     routes), the fallback is GET /mod/check/{own} every 60 s, mail stays
    ///     off, and one ticket at most every 300 s goes to the ordinary
    ///     sign-in and the mint in turn (B1): a sign-in that answers 200
    ///     unlocks, a 409 keeps the lock;
    ///   - every request path's local refusal check answers "banned" for
    ///     anything not on BanRules.AllowList (Refusal below; one
    ///     "[BAN-LOCK] refused" line per path, naming no path), chat does not
    ///     connect, and the mod menu opens the ban page (BanUI) instead of
    ///     its tabs.
    /// When an answer says the ban has ended (or sign-in succeeds again) the
    /// client unlocks by itself: the band and the page go, sign-in resumes,
    /// chat reconnects.
    ///
    /// The countdown is ban_seconds_left less the real time the answer has
    /// been held (Time.realtimeSinceStartup), never the PC's clock. The state
    /// and every decision are BanRules.Lock's (executed by the client-rules
    /// harness); this class holds one, starts the requests and does the Unity
    /// work each answer calls for.
    /// </summary>
    internal static class BanState
    {
        private static readonly BanRules.Lock _lock = new BanRules.Lock();
        private static volatile bool _locked;
        private static readonly HashSet<string> _refusedLogged = new HashSet<string>(StringComparer.Ordinal);
        private static readonly object _logLock = new object();

        private static double Now => Time.realtimeSinceStartup;

        /// <summary>True while this account is banned from the mod's online
        /// features. Read from the chat thread too, hence a volatile copy of
        /// the lock's own flag, written only here.</summary>
        internal static bool Locked => _locked;
        internal static BanRules.LockMode Current => _lock.Mode;
        internal static string Reason => _lock.Reason;
        internal static string AppealRev => _lock.AppealRev;
        /// <summary>An answer about the ban has been applied since the lock.</summary>
        internal static bool Answered => _lock.Answered;
        /// <summary>The end as the last answer gave it (BanRules.EndView).</summary>
        internal static BanRules.EndView End => _lock.End;
        /// <summary>Bumped on every lock, unlock and answer, so painters can
        /// cache what they draw.</summary>
        internal static int Generation => _lock.Generation;

        /// <summary>The ban session, for the two /ban/ routes only
        /// (ApiClient.StampVersionHeader asks BanRules.CarriesBanToken).</summary>
        internal static string Token => _lock.TokenAt(Now);

        /// <summary>Mail to the admins needs the ban session: false on the
        /// fallback and while a mint is pending.</summary>
        internal static bool MailAvailable => _lock.MailAvailableAt(Now);

        /// <summary>Seconds left now, or null for a permanent ban (or a
        /// server that sends no end time).</summary>
        internal static long? SecondsLeftNow() => _lock.SecondsLeftAt(Now);

        // ── entering and leaving the lock ───────────────────────────────────

        /// <summary>One answer of the ordinary sign-in, as ApiClient's
        /// callback hands it; BanRules.Lock.SignInAnswer decides what it does
        /// to the lock. A 409 "Banned..." locks; a success that set a session
        /// unlocks, and that session is kept. True when the answer was the
        /// banned refusal.</summary>
        internal static bool OnSignInAnswer(bool ok, string body, bool sessionSet)
        {
            bool bannedRefusal;
            var ev = _lock.SignInAnswer(ok, body, sessionSet, Now, out bannedRefusal);
            Act(ev, ok ? "sign-in succeeded" : "sign-in refused", signedIn: ok && sessionSet);
            return bannedRefusal;
        }

        /// <summary>The Unity work for each of the lock's events.</summary>
        private static void Act(BanRules.LockEvent ev, string why, bool signedIn = false)
        {
            switch (ev)
            {
                case BanRules.LockEvent.Locked:
                    _locked = true;
                    lock (_logLock) _refusedLogged.Clear();
                    Plugin.Log.LogWarning("[BAN] sign-in refused: this account is banned from the mod's online features - the client is locked");
                    try { if (NativeUI.IsOpen) NativeUI.Close(); } catch { }
                    try { ChatClient.Disconnect(); } catch { }
                    break;
                case BanRules.LockEvent.Unlocked:
                    _locked = false;
                    Plugin.Log.LogInfo("[BAN] the ban has ended (" + why + ") - unlocked");
                    try { CompetitiveUI.ShowNotification("Your ban has ended.", new Color(0.4f, 1f, 0.5f), 8f); } catch { }
                    try { BanUI.OnUnlocked(); } catch { }
                    // A sign-in that unlocked has just set its session; any
                    // other unlock signs in at once.
                    if (!signedIn) { try { SteamAuth.ResumeAfterBan(); } catch { } }
                    try { if (Plugin.DataConsentGranted) ChatClient.Connect(); } catch { }
                    break;
                case BanRules.LockEvent.SessionEstablished:
                    Plugin.Log.LogInfo("[BAN] ban session established - mail to the admins is on");
                    break;
                case BanRules.LockEvent.FallbackEntered:
                    Plugin.Log.LogInfo("[BAN] the ban routes are unavailable (" + why + ") - status by the fallback, mail off, sign-in retried");
                    break;
            }
        }

        // ── the ticket: SteamAuth asks, ApiClient posts ─────────────────────

        /// <summary>SteamAuth.MaybeRefresh, while locked: the ticket to
        /// request now (BanRules.Lock.WantsTicket), or None.</summary>
        internal static BanRules.TicketPurpose WantsTicket(float now) => _lock.WantsTicket(now);

        internal static void NoteTicketRequested(BanRules.TicketPurpose purpose, float now)
        {
            _lock.TicketRequested(purpose, now);
        }

        /// <summary>SteamAuth.EndTicket: the held ticket's exchange ended,
        /// whichever way (at most once per ticket; a ticket the latch abandons
        /// does not end there, and the lock frees its slot after
        /// BanRules.Lock.InFlightBoundSeconds).</summary>
        internal static void NoteExchangeEnded() { _lock.ExchangeEnded(); }

        /// <summary>The answer of POST /auth/steam/banned.</summary>
        internal static void OnMintAnswer(bool ok, string resp)
        {
            Act(_lock.MintAnswer(ok, resp, Now), "HTTP " + BanRules.StatusOf(resp));
        }

        // ── the status poll ─────────────────────────────────────────────────

        /// <summary>Ticked from ApiClient's SteamAuthLoop (every 3 s while no
        /// session is held, which is always while locked).</summary>
        internal static void Tick()
        {
            if (!_locked) return;
            string own = MatchTracker.LocalSteamId;
            switch (_lock.PollDue(Now, BanRules.IsSteamId(own)))
            {
                case BanRules.PollKind.BanMe:
                    ApiClient.BanMe((ok, resp) => Act(_lock.BanMeAnswer(ok, resp, Now), "/ban/me HTTP " + BanRules.StatusOf(resp)));
                    break;
                case BanRules.PollKind.OwnCheck:
                    ApiClient.BanOwnCheck(own, (ok, resp) => Act(_lock.OwnCheckAnswer(ok, resp, Now), "/mod/check answered banned=false"));
                    break;
            }
        }

        // ── the lock ────────────────────────────────────────────────────────

        /// <summary>The lock's half of ApiClient's local refusal check: null
        /// when `url` may be sent, else "banned". Each refused path is logged
        /// once while one lock stands (a new lock clears the record, L5 FIX 1); the line names no path (M1, FIX2: a log line reachable from an
        /// admin completion holds literals and outcome forms only).</summary>
        internal static string Refusal(string url)
        {
            if (!_locked) return null;
            string own = null;
            try { own = MatchTracker.LocalSteamId; } catch { }
            if (BanRules.AllowReason(url, own) != null) return null;
            string path = BanRules.LogPath(url);
            bool first;
            lock (_logLock) first = _refusedLogged.Add(path);
            if (first) Plugin.Log.LogInfo("[BAN-LOCK] refused a request (said once per route)");
            return "banned";
        }

        /// <summary>The same once-per-path line for a path that is not a URL
        /// (the chat socket).</summary>
        internal static void NoteRefused(string path)
        {
            bool first;
            lock (_logLock) first = _refusedLogged.Add(path);
            if (first) Plugin.Log.LogInfo("[BAN-LOCK] refused " + path);
        }
    }
}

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
    ///   - when the ban routes answer 404 or 503 (a server without them), the
    ///     fallback is GET /mod/check/{own} every 60 s, mail stays off, and
    ///     the ban route is asked again every 10 minutes;
    ///   - every request path's local refusal check answers "banned" for
    ///     anything not on BanRules.AllowList (Refusal below; one
    ///     "[BAN-LOCK] refused &lt;path&gt;" line per path), chat does not
    ///     connect, and the mod menu opens the ban page (BanUI) instead of
    ///     its tabs.
    /// When an answer says the ban has ended (or sign-in succeeds again) the
    /// client unlocks by itself: the band and the page go, sign-in resumes
    /// at once, chat reconnects.
    ///
    /// The countdown is ban_seconds_left less the real time the answer has
    /// been held (Time.realtimeSinceStartup), never the PC's clock. Every
    /// decision is BanRules' (executed by the client-rules harness); this
    /// class holds the state and starts the requests.
    /// </summary>
    internal static class BanState
    {
        internal enum Mode { None, Minting, Session, Fallback }

        private static volatile bool _locked;
        /// <summary>True while this account is banned from the mod's online
        /// features. Read from the chat thread too, hence volatile.</summary>
        internal static bool Locked => _locked;
        internal static Mode Current { get; private set; } = Mode.None;
        internal static string Reason { get; private set; }
        internal static string AppealRev { get; private set; }
        /// <summary>An answer about the ban (mint, /ban/me or the fallback)
        /// has been applied since the lock.</summary>
        internal static bool Answered { get; private set; }
        /// <summary>An answer carried ban_seconds_left (null there is a
        /// permanent ban). False on a server that does not send the key: the
        /// band and the page then show no time rather than "permanent".</summary>
        internal static bool EndKnown { get; private set; }
        /// <summary>Bumped on every lock, unlock and fresh answer, so painters
        /// can cache what they draw.</summary>
        internal static int Generation { get; private set; }

        private static long? _secondsLeftAtAnswer;
        private static float _answerAt;
        private static string _token;
        private static float _tokenExpiresAt = -1f;
        private static float _lastMintAt = -999f;
        private static float _lastRouteTryAt = -999f;
        private static float _lastPollAt = -999f;
        private static bool _mintInFlight, _pollInFlight, _zeroPollDone;
        private static readonly HashSet<string> _refusedLogged = new HashSet<string>(StringComparer.Ordinal);
        private static readonly object _logLock = new object();

        /// <summary>The ban session, for the two /ban/ routes only
        /// (ApiClient.StampVersionHeader asks BanRules.CarriesBanToken).</summary>
        internal static string Token => _locked && Time.realtimeSinceStartup < _tokenExpiresAt ? _token : null;

        /// <summary>Mail to the admins needs the ban session: false on the
        /// fallback and while a mint is pending.</summary>
        internal static bool MailAvailable => _locked && Current == Mode.Session && Token != null;

        /// <summary>Seconds left now, or null for a permanent ban (or a
        /// server that sends no end time).</summary>
        internal static long? SecondsLeftNow() =>
            BanRules.SecondsLeftNow(_secondsLeftAtAnswer, _answerAt, Time.realtimeSinceStartup);

        // ── entering and leaving the lock ───────────────────────────────────

        /// <summary>Sign-in answered 409 "Banned...". `reason` is the detail
        /// after the word, or null when the answer was cut.</summary>
        internal static void OnSignInRefused(string reason)
        {
            if (!_locked)
            {
                _locked = true;
                Current = Mode.Minting;
                Reason = reason;
                Answered = false;
                EndKnown = false;
                _secondsLeftAtAnswer = null;
                _answerAt = Time.realtimeSinceStartup;
                _token = null;
                _tokenExpiresAt = -1f;
                _lastMintAt = -999f;
                _lastRouteTryAt = -999f;
                // The first own-status poll waits one period: the mint that
                // follows within seconds carries the same answer.
                _lastPollAt = Time.realtimeSinceStartup;
                _zeroPollDone = false;
                Generation++;
                lock (_logLock) _refusedLogged.Clear();
                Plugin.Log.LogWarning("[BAN] sign-in refused: this account is banned from the mod's online features - the client is locked");
                try { if (NativeUI.IsOpen) NativeUI.Close(); } catch { }
                try { ChatClient.Disconnect(); } catch { }
            }
            else if (!string.IsNullOrEmpty(reason) && string.IsNullOrEmpty(Reason))
            {
                Reason = reason;
                Generation++;
            }
        }

        /// <summary>Sign-in succeeded: whatever the lock believed, the server
        /// has let this account in.</summary>
        internal static void OnSignedIn()
        {
            if (_locked) Unlock("sign-in succeeded");
        }

        private static void Unlock(string why)
        {
            if (!_locked) return;
            _locked = false;
            Current = Mode.None;
            Reason = null;
            AppealRev = null;
            Answered = false;
            EndKnown = false;
            _secondsLeftAtAnswer = null;
            _token = null;
            _tokenExpiresAt = -1f;
            _mintInFlight = false;
            _pollInFlight = false;
            Generation++;
            Plugin.Log.LogInfo("[BAN] the ban has ended (" + why + ") - unlocked, signing in");
            try { CompetitiveUI.ShowNotification("Your ban has ended.", new Color(0.4f, 1f, 0.5f), 8f); } catch { }
            try { BanUI.OnUnlocked(); } catch { }
            try { SteamAuth.ResumeAfterBan(); } catch { }
            try { if (Plugin.DataConsentGranted) ChatClient.Connect(); } catch { }
        }

        private static void Apply(BanRules.BanInfo b)
        {
            if (b == null) return;
            if (!string.IsNullOrEmpty(b.Reason)) Reason = b.Reason;
            Answered = true;
            if (b.EndKeyPresent) EndKnown = true;
            _secondsLeftAtAnswer = b.SecondsLeft;
            _answerAt = Time.realtimeSinceStartup;
            if (b.SecondsLeft.HasValue && b.SecondsLeft.Value > 0) _zeroPollDone = false;
            if (b.AppealRev != null) AppealRev = b.AppealRev;
            Generation++;
        }

        // ── the ticket: SteamAuth asks, ApiClient posts ─────────────────────

        /// <summary>SteamAuth.MaybeRefresh, while locked: request a ticket for
        /// the ban route now? Minting: at most once per MintSpacingSeconds.
        /// Fallback: the route is asked again every RouteRetrySeconds. A held
        /// session near its end mints its successor.</summary>
        internal static bool WantsTicket(float now)
        {
            if (!_locked || _mintInFlight) return false;
            if (now - _lastMintAt < BanRules.MintSpacingSeconds) return false;
            if (Current == Mode.Minting) return true;
            if (Current == Mode.Fallback) return now - _lastRouteTryAt >= BanRules.RouteRetrySeconds;
            if (Current == Mode.Session) return now >= _tokenExpiresAt - 120f;
            return false;
        }

        internal static void NoteTicketRequested(float now)
        {
            _lastMintAt = now;
            if (Current == Mode.Fallback) _lastRouteTryAt = now;
        }

        internal static void NoteMintStarted() { _mintInFlight = true; }

        /// <summary>The answer of POST /auth/steam/banned.</summary>
        internal static void OnMintAnswer(bool ok, string resp)
        {
            _mintInFlight = false;
            if (!_locked) return;
            switch (BanRules.ClassifyMint(ok, resp))
            {
                case BanRules.Outcome.Banned:
                    var b = BanRules.ParseBanSession(resp);
                    _token = b.Token;
                    long life = b.ExpiresIn > 0 ? b.ExpiresIn : 3600;
                    if (life > 86400) life = 86400;
                    _tokenExpiresAt = Time.realtimeSinceStartup + life;
                    if (Current != Mode.Session) Plugin.Log.LogInfo("[BAN] ban session established - mail to the admins is on");
                    Current = Mode.Session;
                    _lastPollAt = Time.realtimeSinceStartup;
                    Apply(b);
                    break;
                case BanRules.Outcome.NotBanned:
                    Unlock("the ban route answered not_banned");
                    break;
                case BanRules.Outcome.Unavailable:
                    if (Current != Mode.Fallback)
                        Plugin.Log.LogInfo("[BAN] the ban routes are unavailable (HTTP " + BanRules.StatusOf(resp) + ") - status by the fallback, mail off");
                    Current = Mode.Fallback;
                    _token = null;
                    _lastRouteTryAt = Time.realtimeSinceStartup;
                    _lastPollAt = -999f;   // the fallback's first poll at once
                    Generation++;
                    break;
                default:
                    // Asked again after the mint spacing (MaybeRefresh).
                    break;
            }
        }

        // ── the status poll ─────────────────────────────────────────────────

        /// <summary>Ticked from ApiClient's SteamAuthLoop (every 3 s while no
        /// session is held, which is always while locked).</summary>
        internal static void Tick()
        {
            if (!_locked || _pollInFlight) return;
            float now = Time.realtimeSinceStartup;
            bool due = now - _lastPollAt >= BanRules.PollSeconds;
            long? left = SecondsLeftNow();
            if (!due && left.HasValue && left.Value <= 0 && !_zeroPollDone)
            {
                _zeroPollDone = true;
                due = true;
            }
            if (!due) return;
            _lastPollAt = now;
            if (Current == Mode.Session && Token != null)
            {
                _pollInFlight = true;
                ApiClient.BanMe((ok, resp) =>
                {
                    _pollInFlight = false;
                    if (!_locked) return;
                    switch (BanRules.ClassifyBanMe(ok, resp))
                    {
                        case BanRules.Outcome.Banned: Apply(BanRules.ParseBanMe(resp)); break;
                        case BanRules.Outcome.NotBanned: Unlock("/ban/me answered banned=false"); break;
                        case BanRules.Outcome.NeedSession:
                            _token = null; _tokenExpiresAt = -1f; Current = Mode.Minting; Generation++;
                            break;
                        case BanRules.Outcome.Unavailable:
                            Current = Mode.Fallback; _token = null; _lastRouteTryAt = Time.realtimeSinceStartup; Generation++;
                            break;
                    }
                });
                return;
            }
            // Minting (no session yet) and the fallback: the own status.
            string own = MatchTracker.LocalSteamId;
            if (!BanRules.IsSteamId(own)) return;
            _pollInFlight = true;
            ApiClient.BanOwnCheck(own, (ok, resp) =>
            {
                _pollInFlight = false;
                if (!_locked) return;
                switch (BanRules.ClassifyOwnCheck(ok, resp))
                {
                    case BanRules.Outcome.Banned: Apply(BanRules.ParseModCheck(resp)); break;
                    case BanRules.Outcome.NotBanned: Unlock("/mod/check answered banned=false"); break;
                }
            });
        }

        // ── the lock ────────────────────────────────────────────────────────

        /// <summary>The lock's half of ApiClient's local refusal check: null
        /// when `url` may be sent, else "banned". Each refused path is logged
        /// once, as a template with no id in it.</summary>
        internal static string Refusal(string url)
        {
            if (!_locked) return null;
            string own = null;
            try { own = MatchTracker.LocalSteamId; } catch { }
            if (BanRules.AllowReason(url, own) != null) return null;
            string path = BanRules.LogPath(url);
            bool first;
            lock (_logLock) first = _refusedLogged.Add(path);
            if (first) Plugin.Log.LogInfo("[BAN-LOCK] refused " + path);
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

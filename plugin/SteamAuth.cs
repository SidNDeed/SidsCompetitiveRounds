using Steamworks;
using System;
using UnityEngine;

namespace CompetitiveRounds
{
    /// <summary>
    /// July 21 item 4 — Steam ownership proof. The HMAC shared secret ships in
    /// the DLL and is extractable, so on its own it only proves "a copy of the
    /// mod sent this", not "the owner of this Steam ID sent this". This class
    /// mints a Steam WEB-API auth ticket (SteamUser.GetAuthTicketForWebApi —
    /// present in the game's bundled Steamworks.NET, verified by decompile),
    /// posts it to the server, and holds the opaque session token the server
    /// returns after verifying the ticket with ISteamUserAuth/AuthenticateUserTicket.
    /// The token rides every API call as X-Session-Token. Failure is always
    /// soft on the client: no ticket -> no header -> the server's enforcement
    /// mode decides (log-only until the web key + version floor are live).
    /// The game's own SteamManager pumps SteamAPI.RunCallbacks every frame, so
    /// the ticket callback fires without any pumping here. The Callback object
    /// MUST stay referenced in a static or it gets GC'd and never fires.
    /// </summary>
    internal static class SteamAuth
    {
        public static string SessionToken { get; private set; }
        private static float _sessionExpiresAt = -1f;    // Time.realtimeSinceStartup
        private static Callback<GetTicketForWebApiResponse_t> _webTicketCb;
        private static float _lastAttemptAt = -999f;
        private static bool _loggedUnavailable;

        // One Steam web-API ticket at a time (board row 27 round 2, the
        // no-token residual). A ticket is HELD from the request until its
        // exchange ends, and every end cancels it with Steam: the answer
        // (a session or a refusal), a transport failure or timeout, a refusal
        // before the post, a failed ticket callback, or abandonment. Before
        // this the latch cleared at the ticket CALLBACK, so while exchanges
        // timed out (20 s) a new ticket was requested every 4 s and none was
        // ever cancelled; the 2026-09-28 note in MaybeRefresh records twenty
        // such tickets followed by no further ticket for the rest of the
        // session, and the round-2 witness S4 repeated it (20 tickets, then
        // none after the restore).
        //
        // Round 3 (Codex round 2 LOW 5): the latch is SecureRouteRules.TicketLatch
        // and is released only after the cancel returns. A cancel that throws
        // keeps the handle held-but-failed, and the refresh ticks retry it (the
        // next tick, then at most once every 30 s) until it returns. Round 4
        // (Codex round 3 LOW 4): the handle is never retired uncancelled, so no
        // successor ticket is requested beside it (harness MT6-MT9).
        private static readonly SecureRouteRules.TicketLatch _latch = new SecureRouteRules.TicketLatch();
        private static HAuthTicket _ticket;
        /// <summary>Where the held ticket goes (set with each request): the
        /// ban route for a mint, the ordinary sign-in otherwise.</summary>
        private static BanRules.TicketPurpose _ticketPurpose = BanRules.TicketPurpose.SignIn;

        /// <summary>The one-ticket latch, read (never driven) by the portal's
        /// session waits: whether a sign-in they depend on is still running.</summary>
        internal static SecureRouteRules.TicketLatch Latch => _latch;

        /// <summary>Set only by the seat-evidence compat sender on a seat the
        /// other-plug-in check disabled, where GameStateWatcher never resolves
        /// the local identity: this seat's own Steam id, read from Steam.</summary>
        internal static string FallbackIdentity;

        /// <summary>The identity a ticket is exchanged for: the resolved local
        /// Steam id, else FallbackIdentity when one is set.</summary>
        internal static string Identity()
        {
            string sid = MatchTracker.LocalSteamId;
            if ((string.IsNullOrEmpty(sid) || sid == "unknown") && !string.IsNullOrEmpty(FallbackIdentity)) return FallbackIdentity;
            return sid;
        }

        public static bool HasFreshToken =>
            !string.IsNullOrEmpty(SessionToken)
            && Time.realtimeSinceStartup < _sessionExpiresAt - 3600f;   // refresh 1h before expiry

        /// <summary>Ticked from ApiClient's loops (SteamAuthLoop every 3 s, the
        /// presence loop, the portal's session wait). Requests a ticket whenever
        /// no fresh session is held and the api would exchange it: 4 s apart
        /// while no session is held, 60 s apart while one nears expiry.</summary>
        public static void MaybeRefresh()
        {
            try
            {
                // A held ticket whose end never arrived (a lost callback, a
                // coroutine that died with its host) is abandoned and
                // cancelled here, and a cancel that failed is retried here until
                // it returns, so a next ticket only ever follows a cancelled one
                // and never stacks on it.
                string note = _latch.Tick(Time.realtimeSinceStartup, CancelHeldTicket, out bool tickFailed);
                if (note != null)
                {
                    if (tickFailed) Plugin.Log.LogWarning(note);
                    else Plugin.Log.LogInfo(note);
                }
                string sid = Identity();
                if (string.IsNullOrEmpty(sid) || sid == "unknown" || sid.StartsWith("photon_")) return;
                // No ticket while the api would refuse to exchange it (the
                // plaintext backup; PostSteamAuth asks the same question). On
                // the broadcast seat (2026-09-28) twenty unexchanged tickets
                // were followed by no further ticket for the rest of that
                // session, so a session back on the secure route (board row
                // 27) could not sign in again. Asked before the session
                // checks, so the refusal notice also reaches a player who
                // holds a session (the backup withholds its token, so
                // signed-in features are off either way); no attempt is spent
                // here, so the first tick after the route returns can request
                // one.
                if (!ApiClient.TicketExchangeAllowed())
                {
                    ApiClient.NoteTicketExchangeRefused();
                    return;
                }
                // The ban lane (B5, B1): while this account is banned the
                // lock's schedule (BanRules.Lock.WantsTicket) names the next
                // ticket's purpose: a mint for the ban route, or, on the
                // fallback, the ordinary sign-in in turn with the mint, one
                // ticket per 300 s at most. OnWebTicket sends the ticket where
                // its purpose says. Both branches only decide WHETHER to
                // request; the one request below is the same held, latched
                // ticket either way.
                if (BanState.Locked)
                {
                    if (!_latch.MayRequest) return;
                    float nowB = Time.realtimeSinceStartup;
                    var purpose = BanState.WantsTicket(nowB);
                    if (purpose == BanRules.TicketPurpose.None) return;
                    BanState.NoteTicketRequested(purpose, nowB);
                    _ticketPurpose = purpose;
                }
                else
                {
                    if (HasFreshToken || !_latch.MayRequest) return;
                    // Hammer until the FIRST session lands (enforced actions 401
                    // without one, so the startup window must be short); relax to
                    // a 60s pre-expiry refresh cadence once established.
                    float backoff = string.IsNullOrEmpty(SessionToken) ? 4f : 60f;
                    if (Time.realtimeSinceStartup - _lastAttemptAt < backoff) return;
                    _ticketPurpose = BanRules.TicketPurpose.SignIn;
                }
                _lastAttemptAt = Time.realtimeSinceStartup;
                if (_webTicketCb == null)
                    _webTicketCb = Callback<GetTicketForWebApiResponse_t>.Create(OnWebTicket);
                _ticket = SteamUser.GetAuthTicketForWebApi("competitive-rounds");
                _latch.Took(Time.realtimeSinceStartup);
            }
            catch (Exception ex)
            {
                if (!_loggedUnavailable)
                {
                    _loggedUnavailable = true;
                    Plugin.Log.LogWarning($"[STEAM-AUTH] ticket request unavailable: {ex.Message} — running without session auth");
                }
            }
        }

        private static void OnWebTicket(GetTicketForWebApiResponse_t cb)
        {
            // Only the held ticket's callback counts. A late callback for a
            // ticket already ended (abandoned, so already cancelled) is dropped:
            // exchanging it would put a second exchange beside the held one.
            if (!_latch.IsHeld || cb.m_hAuthTicket.m_HAuthTicket != _ticket.m_HAuthTicket) return;
            int serial = _latch.Serial;
            // The exchange's own timeout starts here, not at the request: a
            // portal wait keeps waiting for it (SecureRouteRules.KeepWaitingForSession).
            _latch.CallbackArrived(serial, Time.realtimeSinceStartup);
            try
            {
                if (cb.m_eResult != EResult.k_EResultOK || cb.m_cubTicket <= 0 || cb.m_rgubTicket == null)
                {
                    Plugin.Log.LogWarning($"[STEAM-AUTH] ticket callback failed: {cb.m_eResult}");
                    EndTicket(serial, "callback failed");
                    return;
                }
                string hex = BitConverter.ToString(cb.m_rgubTicket, 0, cb.m_cubTicket).Replace("-", "");
                Plugin.Log.LogInfo($"[STEAM-AUTH] web ticket minted ({cb.m_cubTicket} bytes) — exchanging for session");
                // A locked client exchanges a mint ticket for a ban session;
                // every other ticket (a sign-in ticket of the fallback, or one
                // requested before the lock) goes to the ordinary sign-in. A
                // ticket the sign-in refused was cancelled when its exchange
                // ended, so the ticket sent here is never that one.
                if (BanState.Locked && _ticketPurpose == BanRules.TicketPurpose.Mint)
                    ApiClient.PostSteamBanned(hex, outcome => EndTicket(serial, outcome));
                else
                    ApiClient.PostSteamAuth(hex, outcome => EndTicket(serial, outcome));
            }
            catch (Exception ex)
            {
                Plugin.Log.LogWarning($"[STEAM-AUTH] ticket handling error: {ex.Message}");
                EndTicket(serial, "handling error");
            }
        }

        /// <summary>The held ticket's exchange has ended (`outcome` names how):
        /// cancel the ticket with Steam, and only then release the one-ticket
        /// latch (a failed cancel keeps it; SecureRouteRules.TicketLatch). A
        /// serial that is no longer the held ticket's (already ended, or
        /// superseded) changes nothing, so an end reported twice, or late,
        /// can never release a newer ticket.</summary>
        internal static void EndTicket(int serial, string outcome)
        {
            string line = _latch.End(serial, outcome, CancelHeldTicket, out bool failed);
            if (line == null) return;
            // The lock's exchange slot (BanRules.Lock): freed when the held
            // ticket's exchange ends here. A ticket the latch abandons
            // without an end frees it after Lock.InFlightBoundSeconds.
            try { BanState.NoteExchangeEnded(); } catch { }
            if (failed) Plugin.Log.LogWarning(line);
            else Plugin.Log.LogInfo(line);
        }

        /// <summary>Cancel the held handle with Steam: false when there is no
        /// handle, and a failure THROWS, so the latch sees it and keeps the
        /// handle.</summary>
        private static bool CancelHeldTicket()
        {
            if (_ticket.m_HAuthTicket == 0) return false;
            SteamUser.CancelAuthTicket(_ticket);
            return true;
        }

        public static void SetSession(string token, int expiresInSeconds)
        {
            if (string.IsNullOrEmpty(token)) return;
            SessionToken = token;
            _sessionExpiresAt = Time.realtimeSinceStartup + Mathf.Max(600, expiresInSeconds);
            Plugin.Log.LogInfo($"[STEAM-AUTH] session established (expires in {expiresInSeconds}s)");
        }

        /// <summary>Witness lever only (board row 27 round 2, [Broadcast]
        /// TestStaleToken, broadcast identity): replace the held token with one
        /// the server has never issued, keeping the local expiry, so the seat
        /// holds exactly what a server-dropped session looks like from here: a
        /// nonempty, locally fresh token the server refuses. No-op without a
        /// session.</summary>
        internal static bool ReplaceTokenForWitness(string token)
        {
            if (string.IsNullOrEmpty(SessionToken) || string.IsNullOrEmpty(token)) return false;
            SessionToken = token;
            return true;
        }

        /// <summary>Server rejected our session (hard-enforce mode) — drop it so
        /// the next MaybeRefresh mints a fresh ticket immediately.</summary>
        public static void InvalidateSession()
        {
            SessionToken = null;
            _sessionExpiresAt = -1f;
            _lastAttemptAt = -999f;
        }

        /// <summary>The ban has ended (BanState.Unlock): the next tick requests
        /// a sign-in ticket at once instead of waiting out the backoff.</summary>
        internal static void ResumeAfterBan()
        {
            SessionToken = null;
            _sessionExpiresAt = -1f;
            _lastAttemptAt = -999f;
        }

        /// <summary>Invalidate only if the rejected token is STILL the current
        /// one — guards the race where a slow request's 401 lands after a
        /// newer session was already minted.</summary>
        public static void InvalidateSessionIf(string token)
        {
            if (!string.IsNullOrEmpty(token) && token == SessionToken) InvalidateSession();
        }
    }
}

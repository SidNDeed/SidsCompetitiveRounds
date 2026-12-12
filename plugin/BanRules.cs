using System;
using System.Collections.Generic;
using System.Globalization;
using System.Text;

namespace CompetitiveRounds
{
    /// <summary>
    /// The ban lane's rules (ask 2026-11-13, items B2 to B7), free of Unity,
    /// Photon and BepInEx so tools/client-rules-harness EXECUTES them (suite
    /// `ban`; the cases are the harness's own BanRulesSelfTest.cs, the other
    /// half of this partial class, so the shipped DLL carries no fixture).
    ///
    ///   - the three ban answers (sign-in's 409, /mod/check, the ban routes)
    ///     read with every new key optional: an absent or null key is "not
    ///     banned" / "no end time", and nothing here throws;
    ///   - the time left: ban_seconds_left less the real time the answer has
    ///     been held on this PC (never the PC's clock), and its one formatter;
    ///   - the lock's allow-list: what a banned account's client still sends;
    ///   - the lock's own state and ticket schedule (Lock);
    ///   - the room sweep: the shared /mod/check book, the stay, whether
    ///     leaving now is free (FreeNow), and each tick's plan;
    ///   - the admin length step's choices, the one request fragment that
    ///     carries a length, and what the server recorded.
    ///
    /// BanState (Unity side) acts on these and decides nothing itself.
    /// </summary>
    internal static partial class BanRules
    {
        /// <summary>The ban routes' status poll, and the fallback's.</summary>
        internal const double PollSeconds = 60.0;
        /// <summary>The least spacing of two ban-session mints (the server
        /// allows one a minute per account: each mint is an outbound Steam
        /// call).</summary>
        internal const double MintSpacingSeconds = 60.0;
        /// <summary>While on the fallback (the mint answered 404, 503 or
        /// 410), the least spacing of two tickets of any kind. The ordinary
        /// sign-in and the mint take turns (Lock.WantsTicket), so while the
        /// fallback lasts each is tried every 600 s, and the lock never names
        /// two sign-in tickets within 300 s.</summary>
        internal const double FallbackTicketSeconds = 300.0;
        /// <summary>How long the room sweep keeps a "not banned" answer, and
        /// the least spacing of its own asks for one id (A7).</summary>
        internal const double SweepCacheSeconds = 300.0;
        internal const int AppealSubjectMax = 120;
        internal const int AppealBodyMax = 2000;
        /// <summary>The longest ban, in days (the one-year rule of 16 Nov
        /// 2026; the server's models.BAN_MAX_DAYS): every ban ends at most
        /// this long after its start. Every length bound below reads it.</summary>
        internal const int BanMaxDays = 365;
        internal const int CustomDaysMin = 1;
        internal const int CustomDaysMax = BanMaxDays;
        /// <summary>The server's own bound on duration_minutes
        /// (models.BAN_MAX_MINUTES), and the length a ban gets when none is
        /// chosen.</summary>
        internal const int DurationMinutesMax = BanMaxDays * 1440;

        // ── the answers ─────────────────────────────────────────────────────

        /// <summary>One ban answer, whichever route gave it. Reason is an
        /// admin's free text and is shown as written, never translated.</summary>
        internal sealed class BanInfo
        {
            internal bool Parsed;          // the body was one JSON object
            internal bool Banned;
            internal bool BannedKeyPresent;
            internal string Reason;
            internal string BannedAt;
            internal string ExpiresAt;     // null: not known (no key, or no end the server holds)
            internal long? SecondsLeft;    // null: not known (no key, or no end the server holds)
            internal bool EndKeyPresent;   // ban_seconds_left is in the answer (null or a number)
            internal string AppealRev;
            internal string Token;         // the ban session (POST /auth/steam/banned only)
            internal long ExpiresIn;
        }

        /// <summary>GET /api/v1/mod/check/{id}: banned, ban_reason, and part
        /// 1's ban_expires_at and ban_seconds_left.</summary>
        internal static BanInfo ParseModCheck(string body)
        {
            var b = new BanInfo();
            Dictionary<string, string> m;
            if (!Object(body, out m)) return b;
            b.Parsed = true;
            bool? banned = Bool(m, "banned");
            b.BannedKeyPresent = banned.HasValue;
            b.Banned = banned == true;
            b.Reason = Str(m, "ban_reason");
            b.ExpiresAt = Str(m, "ban_expires_at");
            b.SecondsLeft = Long(m, "ban_seconds_left");
            b.EndKeyPresent = m.ContainsKey("ban_seconds_left");
            return b;
        }

        /// <summary>GET /api/v1/ban/me: banned, reason, banned_at,
        /// ban_expires_at, ban_seconds_left, appeal_rev.</summary>
        internal static BanInfo ParseBanMe(string body)
        {
            var b = new BanInfo();
            Dictionary<string, string> m;
            if (!Object(body, out m)) return b;
            b.Parsed = true;
            bool? banned = Bool(m, "banned");
            b.BannedKeyPresent = banned.HasValue;
            b.Banned = banned == true;
            b.Reason = Str(m, "reason");
            b.BannedAt = Str(m, "banned_at");
            b.ExpiresAt = Str(m, "ban_expires_at");
            b.SecondsLeft = Long(m, "ban_seconds_left");
            b.EndKeyPresent = m.ContainsKey("ban_seconds_left");
            b.AppealRev = Raw(m, "appeal_rev");
            return b;
        }

        /// <summary>POST /api/v1/auth/steam/banned: ban_token, expires_in,
        /// reason, banned_at, ban_expires_at, ban_seconds_left. Banned is true
        /// exactly when a token came back.</summary>
        internal static BanInfo ParseBanSession(string body)
        {
            var b = new BanInfo();
            Dictionary<string, string> m;
            if (!Object(body, out m)) return b;
            b.Parsed = true;
            b.Token = Str(m, "ban_token");
            if (string.IsNullOrEmpty(b.Token)) b.Token = null;
            b.ExpiresIn = Long(m, "expires_in") ?? 0;
            b.Banned = b.Token != null;
            b.BannedKeyPresent = b.Token != null;
            b.Reason = Str(m, "reason");
            b.BannedAt = Str(m, "banned_at");
            b.ExpiresAt = Str(m, "ban_expires_at");
            b.SecondsLeft = Long(m, "ban_seconds_left");
            b.EndKeyPresent = m.ContainsKey("ban_seconds_left");
            return b;
        }

        /// <summary>The sign-in refusal of a banned account: 409 whose detail
        /// starts with "Banned". The request error text carries the body cut
        /// to 300 characters, so a long reason can leave the JSON unparseable;
        /// the raw prefix still answers then, and the reason is left to the
        /// ban route. `reason` is the detail after "Banned" and its colon, or
        /// null.</summary>
        internal static bool IsBannedSignInRefusal(string resp, out string reason)
        {
            reason = null;
            var r = ServerTextRules.Read(resp);
            if (r == null || r.Status != 409) return false;
            if (r.Detail != null)
            {
                if (!r.Detail.StartsWith("Banned", StringComparison.Ordinal)) return false;
                string rest = r.Detail.Substring(6);
                if (rest.StartsWith(":", StringComparison.Ordinal)) rest = rest.Substring(1);
                rest = rest.Trim();
                reason = rest.Length > 0 ? rest : null;
                return true;
            }
            string body = resp.Length > 10 ? resp.Substring(10) : "";
            return body.StartsWith("{\"detail\":\"Banned", StringComparison.Ordinal)
                || body.StartsWith("{\"detail\": \"Banned", StringComparison.Ordinal);
        }

        // ── route outcomes ──────────────────────────────────────────────────

        internal enum Outcome { Banned, NotBanned, NeedSession, Unavailable, Retry }

        /// <summary>POST /auth/steam/banned. 200 with a token: a ban session.
        /// 409 not_banned: the ban has ended. 404 (a server without the
        /// route), 503 (no Steam key there) and 410 (account deleted): the
        /// fallback. Anything else (400, 401, 429, a transport failure):
        /// asked again after the mint spacing.</summary>
        internal static Outcome ClassifyMint(bool ok, string resp)
        {
            if (ok) return ParseBanSession(resp).Token != null ? Outcome.Banned : Outcome.Retry;
            int st = StatusOf(resp);
            if (st == 409 && CodeOf(resp) == "not_banned") return Outcome.NotBanned;
            if (st == 404 || st == 503 || st == 410) return Outcome.Unavailable;
            return Outcome.Retry;
        }

        /// <summary>GET /ban/me. 200: banned or not by its `banned` key (an
        /// answer that is not one JSON object is asked again). 401: the ban
        /// session is gone, mint another. 404 / 503: the fallback.</summary>
        internal static Outcome ClassifyBanMe(bool ok, string resp)
        {
            if (ok)
            {
                var b = ParseBanMe(resp);
                if (!b.Parsed) return Outcome.Retry;
                return b.Banned ? Outcome.Banned : Outcome.NotBanned;
            }
            int st = StatusOf(resp);
            if (st == 401) return Outcome.NeedSession;
            if (st == 409 && CodeOf(resp) == "not_banned") return Outcome.NotBanned;
            if (st == 404 || st == 503) return Outcome.Unavailable;
            return Outcome.Retry;
        }

        /// <summary>The fallback, GET /mod/check/{own}: 200 decides by
        /// `banned` (absent is not banned); anything else is asked again.</summary>
        internal static Outcome ClassifyOwnCheck(bool ok, string resp)
        {
            if (!ok) return Outcome.Retry;
            var b = ParseModCheck(resp);
            if (!b.Parsed) return Outcome.Retry;
            return b.Banned ? Outcome.Banned : Outcome.NotBanned;
        }

        /// <summary>FIX 1 L3: the status a note names: the answer's own "HTTP nnn:" when it carries
        /// one, else the status measured for it (a default GET's refusal is Unity's error line), else 0.</summary>
        internal static int NoteStatus(string resp, long measured)
        {
            int s = StatusOf(resp);
            if (s != 0) return s;
            return measured > 0 && measured < 1000 ? (int)measured : 0;
        }

        /// <summary>The HTTP status of an "HTTP nnn: body" answer, else 0.</summary>
        internal static int StatusOf(string resp)
        {
            var r = ServerTextRules.Read(resp);
            return r == null ? 0 : r.Status;
        }

        /// <summary>The server's code: a string detail, detail.error, or a
        /// top-level error; null when the answer carries none.</summary>
        internal static string CodeOf(string resp)
        {
            var r = ServerTextRules.Read(resp);
            if (r == null) return null;
            return r.Detail ?? r.DetailError ?? r.Error;
        }

        // ── the time left ───────────────────────────────────────────────────

        /// <summary>Seconds left now: the answer's ban_seconds_left less the
        /// real time held since it arrived (both on the same monotonic clock,
        /// never the PC's wall clock). Null stays null (not known). Never
        /// below zero.</summary>
        internal static long? SecondsLeftNow(long? atAnswer, double answerAt, double now)
        {
            if (!atAnswer.HasValue) return null;
            double held = now - answerAt;
            if (held < 0 || double.IsNaN(held)) held = 0;
            long left = atAnswer.Value - (long)Math.Floor(held);
            return left < 0 ? 0 : left;
        }

        /// <summary>The time left as the player reads it: "end not reported"
        /// for no end time (every ban ends, so a missing end is the server not
        /// saying, never a permanent ban); under a minute in seconds; then minutes, hours and
        /// minutes, or days, hours and minutes (each unit rounded down, so a
        /// fresh one-day ban reads "23h 59m" a second after it starts).
        /// `translate` false gives the English (the admin screens' bodies are
        /// English).</summary>
        internal static string TimeLeftText(long? seconds, bool translate = true)
        {
            if (!seconds.HasValue) return translate ? I18n.Tr("end not reported") : "end not reported";
            long s = seconds.Value < 0 ? 0 : seconds.Value;
            long d = s / 86400, h = (s % 86400) / 3600, m = (s % 3600) / 60;
            if (s > 0 && s < 60)
                return translate ? I18n.TrF("{0}s", s) : string.Format(CultureInfo.InvariantCulture, "{0}s", s);
            if (d > 0)
                return translate ? I18n.TrF("{0}d {1}h {2}m", d, h, m)
                                 : string.Format(CultureInfo.InvariantCulture, "{0}d {1}h {2}m", d, h, m);
            if (h > 0)
                return translate ? I18n.TrF("{0}h {1}m", h, m)
                                 : string.Format(CultureInfo.InvariantCulture, "{0}h {1}m", h, m);
            return translate ? I18n.TrF("{0}m", m) : string.Format(CultureInfo.InvariantCulture, "{0}m", m);
        }

        // ── the lock's allow-list ───────────────────────────────────────────

        /// <summary>What a locked client still sends, by path template, each
        /// with its reason. Everything else that goes through the local
        /// refusal check is refused with the word "banned". The own-status
        /// fallback is matched by OwnCheckTemplate against the local id only.
        /// Data deletion (ApiClient.DoDelete) reads the ban's half of the check
        /// alone and is refused: it opens again when the ban has ended. The
        /// update downloads from GitHub are outside it, on the construction
        /// census's own list.</summary>
        internal static readonly string[][] AllowList =
        {
            new[] { "/api/v1/mod-version", "the version check and the update decision" },
            new[] { "/api/v1/health", "health words only, no player data" },
            new[] { "/api/v1/alerts/active", "the read gate's OPEN boot alerts" },
            new[] { "/api/v1/release-notes/{locale}", "the release notes of the update path (OPEN)" },
            new[] { "/api/v1/release-notes/full/{locale}", "the release notes of the update path (OPEN)" },
            new[] { "/api/v1/releases/recent", "the release list of the update path (OPEN)" },
            new[] { "/api/v1/i18n/pack/{locale}", "the language pack: the game's own UI text (OPEN)" },
            new[] { "/api/v1/auth/steam/banned", "the ban session: the one credential a banned account gets" },
            new[] { "/api/v1/ban/me", "the ban's own status: reason, end time, appeal revision" },
            new[] { "/api/v1/ban/appeal", "mail to the admins, the one thing a banned account may do" },
            new[] { "/api/v1/auth/steam", "the ordinary sign-in, retried from the fallback (B1): a 200 unlocks, a 409 keeps the lock" },
            // BAN-R17: the caller's own leave and escape calls. Each was read
            // on main's backend: it removes the caller's own queue, lobby or
            // lease state; where a group cannot start without the caller the
            // group closes, and no rating, gold, XP, win, loss, disconnect
            // count or departure is written for anyone else. Not here: the
            // queue decline (it keeps the caller searching and adds a pair
            // block) and the tournament forfeit (it decides the match for the
            // opponent).
            new[] { "/api/v1/queues/escape", "the queue escape: deletes the caller's own queue leases" },
            new[] { "/api/v1/queue/leave", "the 1v1 queue leave: the caller's own lease and queue row" },
            new[] { "/api/v1/team/queue/leave", "the team queue leave, the assembly abandon and the team direct queue leave: the caller's own lease and row" },
            new[] { "/api/v1/ovt/queue/leave", "the 1v2 queue leave and the 1v2 direct queue leave: the caller's own lease and row" },
            new[] { "/api/v1/team/queue/room-exit", "the 2v2 exit from inside the room (LEAVE-FREE-1): the caller's own lease and row in that room, and its own leave record" },
            new[] { "/api/v1/ranked/queue/room-exit", "the 1v1 ranked exit (LEAVE-FREE-1): the caller's own ranked lease for that series" },
            new[] { "/api/v1/ffa/queue/leave", "the FFA queue leave: the caller's own row, and the caller's own departure when a game is live" },
            new[] { "/api/v1/team/lobby/leave", "the team lobby leave: the caller's own seat and lease; an empty lobby closes" },
            new[] { "/api/v1/ovt/lobby/leave", "the 1v2 lobby leave: the caller's own seat and lease; an empty lobby closes" },
            new[] { "/api/v1/spectate/leave", "the spectate leave: revokes the caller's own spectate lease" },
        };

        internal const string OwnCheckTemplate = "/api/v1/mod/check/{own}";
        internal const string OwnCheckReason = "the own-status fallback while the ban routes are missing";

        /// <summary>The reason `url` is still sent while the account is
        /// locked, or null when the lock refuses it. The own-status fallback
        /// is allowed for the local id exactly; another id's /mod/check is a
        /// room sweep and is refused.</summary>
        internal static string AllowReason(string url, string ownSteamId)
        {
            string path = ReadGateRules.PathOf(url);
            if (string.IsNullOrEmpty(path)) return null;
            string[] segs = path.Split('/');
            foreach (var row in AllowList)
                if (ReadGateRules.TemplateMatches(row[0].Split('/'), segs)) return row[1];
            if (!string.IsNullOrEmpty(ownSteamId) && IsSteamId(ownSteamId)
                && string.Equals(path, "/api/v1/mod/check/" + ownSteamId, StringComparison.Ordinal))
                return OwnCheckReason;
            return null;
        }

        /// <summary>True for a path the ban session's header belongs on (the
        /// two /ban/ routes). The token is never stamped on any other route.</summary>
        internal static bool CarriesBanToken(string url)
        {
            string path = ReadGateRules.PathOf(url);
            return path == "/api/v1/ban/me" || path == "/api/v1/ban/appeal";
        }

        /// <summary>The path a refusal is logged under: no query, and every
        /// segment that could name an account or a record (a run of digits,
        /// a hex or uuid token, anything long) replaced by a placeholder, so
        /// the [BAN-LOCK] line holds no id.</summary>
        internal static string LogPath(string url)
        {
            string path = ReadGateRules.PathOf(url);
            if (string.IsNullOrEmpty(path)) return "(none)";
            string[] segs = path.Split('/');
            var sb = new StringBuilder(path.Length);
            for (int i = 0; i < segs.Length; i++)
            {
                if (i > 0) sb.Append('/');
                string s = segs[i];
                if (s.Length == 0) continue;
                if (IsDigits(s) && s.Length >= 4) sb.Append("{n}");
                else if (s.Length >= 12 && IsHexish(s)) sb.Append("{id}");
                else if (s.Length > 40) sb.Append("{x}");
                else sb.Append(s);
            }
            return sb.ToString();
        }

        internal static bool IsSteamId(string id)
        {
            return !string.IsNullOrEmpty(id) && id.Length >= 15 && id.Length <= 20 && IsDigits(id);
        }

        private static bool IsDigits(string s)
        {
            if (string.IsNullOrEmpty(s)) return false;
            foreach (char c in s) if (c < '0' || c > '9') return false;
            return true;
        }

        private static bool IsHexish(string s)
        {
            foreach (char c in s)
                if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F') || c == '-')) return false;
            return true;
        }

        // ── the lock's state (B1, B4, B7) ───────────────────────────────────

        internal enum LockMode { None, Minting, Session, Fallback }
        internal enum TicketPurpose { None, Mint, SignIn }
        internal enum LockEvent { None, Locked, Unlocked, SessionEstablished, FallbackEntered, Answered }
        internal enum PollKind { None, BanMe, OwnCheck }

        /// <summary>What is known of the ban's end, from ONE answer (B4): the
        /// key ban_seconds_left present means known, with its value (null
        /// there: no end the server holds); absent means not known. Each
        /// answer replaces the whole view, so a timed answer followed by one
        /// without the key reads "not known".</summary>
        internal struct EndView
        {
            internal bool Known;
            internal long? SecondsLeft;

            internal static EndView Of(BanInfo b)
            {
                var v = new EndView();
                if (b != null && b.EndKeyPresent) { v.Known = true; v.SecondsLeft = b.SecondsLeft; }
                return v;
            }
        }

        internal enum EndShown { Asking, Unknown, Timed }

        /// <summary>What the band and the ban page say about the end: asking
        /// (no answer yet), not known, or the time left. Every ban ends (the
        /// one-year rule), so the key with null - a ban row the server holds
        /// no end for, which only a row written before migration 418 was, and
        /// that migration gave every such row an end - reads not known, never
        /// permanent.</summary>
        internal static EndShown ShowEnd(bool answered, EndView v)
        {
            if (!answered) return EndShown.Asking;
            if (!v.Known || !v.SecondsLeft.HasValue) return EndShown.Unknown;
            return EndShown.Timed;
        }

        /// <summary>The lock: its state and every decision it makes. BanState
        /// holds one and does the Unity work (requests, notices, the menu, the
        /// chat). Times are seconds on one monotonic clock.</summary>
        internal sealed class Lock
        {
            /// <summary>A session is replaced this long before its end.</summary>
            internal const double SessionRenewSeconds = 120.0;
            /// <summary>A ticket's exchange, or a status poll, that has not
            /// ended after this long no longer holds back the next one.</summary>
            internal const double InFlightBoundSeconds = 120.0;

            internal bool Locked { get; private set; }
            internal LockMode Mode { get; private set; }
            internal string Reason { get; private set; }
            internal string AppealRev { get; private set; }
            /// <summary>An answer about the ban (mint, /ban/me or the
            /// fallback) has been applied since the lock.</summary>
            internal bool Answered { get; private set; }
            internal EndView End { get; private set; }
            /// <summary>Bumped on every lock, unlock and answer.</summary>
            internal int Generation { get; private set; }

            private string _token;
            private double _tokenExpiresAt = double.NegativeInfinity;
            private double _answerAt;
            private double _lastMintTicketAt = double.NegativeInfinity;
            private double _lastSignInTicketAt = double.NegativeInfinity;
            private double _lastFallbackTicketAt = double.NegativeInfinity;
            private TicketPurpose _lastFallbackPurpose = TicketPurpose.Mint;
            private double _exchangeSince = double.NegativeInfinity;
            private double _lastPollAt = double.NegativeInfinity;
            private double _pollSince = double.NegativeInfinity;
            private bool _zeroPollDone;

            internal string TokenAt(double now) => Locked && now < _tokenExpiresAt ? _token : null;
            internal bool MailAvailableAt(double now) => Locked && Mode == LockMode.Session && TokenAt(now) != null;
            internal long? SecondsLeftAt(double now) => SecondsLeftNow(End.SecondsLeft, _answerAt, now);

            /// <summary>Sign-in answered 409 "Banned...": lock, or keep the
            /// lock (a reason the lock did not have yet is taken).</summary>
            internal LockEvent SignInRefused(string reason, double now)
            {
                if (Locked)
                {
                    if (!string.IsNullOrEmpty(reason) && string.IsNullOrEmpty(Reason)) { Reason = reason; Generation++; }
                    return LockEvent.None;
                }
                Locked = true;
                Mode = LockMode.Minting;
                Reason = reason;
                AppealRev = null;
                Answered = false;
                End = new EndView();
                _answerAt = now;
                _token = null;
                _tokenExpiresAt = double.NegativeInfinity;
                _lastMintTicketAt = double.NegativeInfinity;
                _lastFallbackTicketAt = double.NegativeInfinity;
                _lastFallbackPurpose = TicketPurpose.Mint;
                _exchangeSince = double.NegativeInfinity;
                // The first own-status poll waits one period: the mint that
                // follows within seconds carries the same answer.
                _lastPollAt = now;
                _pollSince = double.NegativeInfinity;
                _zeroPollDone = false;
                Generation++;
                return LockEvent.Locked;
            }

            /// <summary>One answer of the ordinary sign-in (POST /auth/steam)
            /// as ApiClient's callback hands it (D5): `ok`, the request
            /// succeeded; `body`, its body or the request's error text;
            /// `sessionSet`, a session token was in it and has been set. A 409
            /// "Banned..." refusal locks, or keeps the lock; a success that set
            /// a session unlocks; anything else changes nothing.
            /// `bannedRefusal` says whether it was that refusal.</summary>
            internal LockEvent SignInAnswer(bool ok, string body, bool sessionSet, double now, out bool bannedRefusal)
            {
                bannedRefusal = false;
                if (!ok)
                {
                    string reason;
                    if (!IsBannedSignInRefusal(body, out reason)) return LockEvent.None;
                    bannedRefusal = true;
                    return SignInRefused(reason, now);
                }
                return sessionSet ? Unlock() : LockEvent.None;
            }

            private LockEvent Unlock()
            {
                if (!Locked) return LockEvent.None;
                Locked = false;
                Mode = LockMode.None;
                Reason = null;
                AppealRev = null;
                Answered = false;
                End = new EndView();
                _token = null;
                _tokenExpiresAt = double.NegativeInfinity;
                _exchangeSince = double.NegativeInfinity;
                _pollSince = double.NegativeInfinity;
                Generation++;
                return LockEvent.Unlocked;
            }

            private void Apply(BanInfo b, double now)
            {
                if (b == null) return;
                if (!string.IsNullOrEmpty(b.Reason)) Reason = b.Reason;
                Answered = true;
                End = EndView.Of(b);
                _answerAt = now;
                if (End.SecondsLeft.HasValue && End.SecondsLeft.Value > 0) _zeroPollDone = false;
                if (b.AppealRev != null) AppealRev = b.AppealRev;
                Generation++;
            }

            /// <summary>The ticket to request now, or None; at most one
            /// exchange at a time.
            ///   Minting: a mint, at most once per MintSpacingSeconds.
            ///   Session: a mint SessionRenewSeconds before the session ends.
            ///   Fallback: at most one ticket per FallbackTicketSeconds, the
            ///   ordinary sign-in and the mint taking turns, the sign-in first
            ///   after the mint that found the ban routes missing.
            /// The lock never names a sign-in ticket within FallbackTicketSeconds
            /// of the last one it named.</summary>
            internal TicketPurpose WantsTicket(double now)
            {
                if (!Locked || now - _exchangeSince < InFlightBoundSeconds) return TicketPurpose.None;
                switch (Mode)
                {
                    case LockMode.Minting:
                        return now - _lastMintTicketAt >= MintSpacingSeconds ? TicketPurpose.Mint : TicketPurpose.None;
                    case LockMode.Session:
                        return now >= _tokenExpiresAt - SessionRenewSeconds && now - _lastMintTicketAt >= MintSpacingSeconds
                            ? TicketPurpose.Mint : TicketPurpose.None;
                    case LockMode.Fallback:
                        if (now - _lastFallbackTicketAt < FallbackTicketSeconds) return TicketPurpose.None;
                        if (_lastFallbackPurpose == TicketPurpose.Mint && now - _lastSignInTicketAt >= FallbackTicketSeconds)
                            return TicketPurpose.SignIn;
                        return TicketPurpose.Mint;
                }
                return TicketPurpose.None;
            }

            /// <summary>A ticket for `purpose` was requested now; its exchange
            /// runs until ExchangeEnded (or InFlightBoundSeconds).</summary>
            internal void TicketRequested(TicketPurpose purpose, double now)
            {
                if (purpose == TicketPurpose.None) return;
                if (purpose == TicketPurpose.Mint) _lastMintTicketAt = now;
                else _lastSignInTicketAt = now;
                if (Mode == LockMode.Fallback) { _lastFallbackTicketAt = now; _lastFallbackPurpose = purpose; }
                _exchangeSince = now;
            }

            /// <summary>The ticket's exchange ended, whichever way.</summary>
            internal void ExchangeEnded() { _exchangeSince = double.NegativeInfinity; }

            /// <summary>The answer of POST /auth/steam/banned.</summary>
            internal LockEvent MintAnswer(bool ok, string resp, double now)
            {
                if (!Locked) return LockEvent.None;
                switch (ClassifyMint(ok, resp))
                {
                    case Outcome.Banned:
                        var b = ParseBanSession(resp);
                        _token = b.Token;
                        long life = b.ExpiresIn > 0 ? b.ExpiresIn : 3600;
                        if (life > 86400) life = 86400;
                        _tokenExpiresAt = now + life;
                        bool fresh = Mode != LockMode.Session;
                        Mode = LockMode.Session;
                        _lastPollAt = now;
                        Apply(b, now);
                        return fresh ? LockEvent.SessionEstablished : LockEvent.Answered;
                    case Outcome.NotBanned:
                        return Unlock();
                    case Outcome.Unavailable:
                        return EnterFallback(now);
                }
                return LockEvent.None;   // asked again after the mint spacing
            }

            private LockEvent EnterFallback(double now)
            {
                bool fresh = Mode != LockMode.Fallback;
                Mode = LockMode.Fallback;
                _token = null;
                _tokenExpiresAt = double.NegativeInfinity;
                if (fresh)
                {
                    // The mint that found the routes missing is the
                    // fallback's first ticket: the sign-in comes next.
                    _lastFallbackTicketAt = _lastMintTicketAt > now ? now : _lastMintTicketAt;
                    _lastFallbackPurpose = TicketPurpose.Mint;
                }
                _lastPollAt = double.NegativeInfinity;   // the fallback's first poll at once
                Generation++;
                return fresh ? LockEvent.FallbackEntered : LockEvent.None;
            }

            /// <summary>The status poll due now, if any (it is then counted as
            /// started): /ban/me while a session is held, else the own
            /// /mod/check (which needs the own id); one more when the
            /// countdown reaches 0.</summary>
            internal PollKind PollDue(double now, bool ownIdKnown)
            {
                if (!Locked || now - _pollSince < InFlightBoundSeconds) return PollKind.None;
                bool due = now - _lastPollAt >= PollSeconds;
                long? left = SecondsLeftAt(now);
                if (!due && left.HasValue && left.Value <= 0 && !_zeroPollDone) { _zeroPollDone = true; due = true; }
                if (!due) return PollKind.None;
                if (Mode == LockMode.Session && TokenAt(now) != null) { _lastPollAt = now; _pollSince = now; return PollKind.BanMe; }
                if (!ownIdKnown) return PollKind.None;
                _lastPollAt = now;
                _pollSince = now;
                return PollKind.OwnCheck;
            }

            internal LockEvent BanMeAnswer(bool ok, string resp, double now)
            {
                _pollSince = double.NegativeInfinity;
                if (!Locked) return LockEvent.None;
                switch (ClassifyBanMe(ok, resp))
                {
                    case Outcome.Banned: Apply(ParseBanMe(resp), now); return LockEvent.Answered;
                    case Outcome.NotBanned: return Unlock();
                    case Outcome.NeedSession:
                        _token = null; _tokenExpiresAt = double.NegativeInfinity; Mode = LockMode.Minting; Generation++;
                        return LockEvent.None;
                    case Outcome.Unavailable: return EnterFallback(now);
                }
                return LockEvent.None;
            }

            internal LockEvent OwnCheckAnswer(bool ok, string resp, double now)
            {
                _pollSince = double.NegativeInfinity;
                if (!Locked) return LockEvent.None;
                switch (ClassifyOwnCheck(ok, resp))
                {
                    case Outcome.Banned: Apply(ParseModCheck(resp), now); return LockEvent.Answered;
                    case Outcome.NotBanned: return Unlock();
                }
                return LockEvent.None;
            }
        }

        // ── the room sweep (BAN-R8 as BAN-R15 narrows it) ───────────────────

        /// <summary>The oldest a "banned" answer may be and still cause a
        /// leave, counted from when it was asked (A3). 30 s: a request's send
        /// times out after 20 s (GetRequest) and the sweep looks every 2 s,
        /// so an answer asked at a free moment can still be acted on when it
        /// lands; and once the server stops saying banned (a lift, or a timed
        /// ban's end), the last "banned" answer stops counting within 30 s.</summary>
        internal const double FreshSeconds = 30.0;
        /// <summary>After a game of the stay is over, the least time before the
        /// room can count as free again (tools/ban_sweep/FREE-NOW.md): each
        /// other client closes its own disconnect paths when its watcher sees
        /// the same end, and this is a margin for that, counted from when this
        /// client's sweep saw the end.</summary>
        internal const double SettleSeconds = 3.0;
        /// <summary>ApiClient.GetRequest's own timeout for one send
        /// (`request.timeout = 20;`; test_ban_sweep_client holds the two
        /// equal).</summary>
        internal const double ModCheckSendTimeoutSeconds = 20.0;
        /// <summary>A /mod/check request's slot is freed by its landing, by
        /// the end of the host that runs it (ModCheckBook.HostEnded), or
        /// when this long has passed since it was sent. It is longer than the
        /// longest life the request's own constants allow
        /// (ModCheckLongestLifeSeconds; the harness drives the read gate's
        /// retry rules to count it and holds the relation), so a second
        /// request for an id is not sent while the first can still land,
        /// unless main-thread stalls add more than the difference to the
        /// first one's life.</summary>
        internal const double ModCheckSlotExpirySeconds = 600.0;

        /// <summary>The longest a GET through ApiClient.GetRequest can live
        /// with `sends` sends and `retryWaits` seconds of waits between them:
        /// before each send the read gate's hold (ApiClient.ReadGateHold
        /// sends or gives up at the first poll at or past HoldLimitSeconds,
        /// polling every HoldPollSeconds), then the send's own
        /// timeout.</summary>
        internal static double ModCheckLongestLifeSeconds(int sends, double retryWaits)
        {
            return sends * (ReadGateRules.HoldLimitSeconds + ReadGateRules.HoldPollSeconds + ModCheckSendTimeoutSeconds)
                   + retryWaits;
        }

        /// <summary>One /mod/check answer as the shared request landed it.
        /// Info is never null: a failed request reads as Parsed false.</summary>
        internal sealed class ModCheckAnswer
        {
            internal string Id;
            internal bool Ok;              // the request succeeded
            internal string Body;          // the body, or the request's error text
            internal BanInfo Info = new BanInfo();
            internal double RequestedAt;
            internal double LandedAt;

            internal bool SaysBanned => Ok && Info.Parsed && Info.Banned;
            internal bool SaysNotBanned => Ok && Info.Parsed && Info.BannedKeyPresent && !Info.Banned;

            internal static ModCheckAnswer Of(string id, bool ok, string body, double requestedAt, double landedAt)
            {
                return new ModCheckAnswer
                {
                    Id = id,
                    Ok = ok,
                    Body = body,
                    Info = ok ? ParseModCheck(body) : new BanInfo(),
                    RequestedAt = requestedAt,
                    LandedAt = landedAt,
                };
            }

            /// <summary>How long what this answer says may be kept: `limit`,
            /// cut to the ban_seconds_left it carries (A3).</summary>
            internal double KeepFor(double limit)
            {
                if (Info.EndKeyPresent && Info.SecondsLeft.HasValue)
                    return Math.Min(limit, Math.Max(0.0, (double)Info.SecondsLeft.Value));
                return limit;
            }
        }

        /// <summary>The client's one book of /mod/check requests (A5,
        /// BAN-R19), shared by every asker (the room sweep, the opponent
        /// check, the admin length step). An id has at most one request in
        /// flight: an asker joins it or, when there is none, makes one and
        /// sends it. A waiter belongs to the request it joined and is handed
        /// that request's answer once, or never: a request that is superseded
        /// (in flight ModCheckSlotExpirySeconds), abandoned, or ended with
        /// its host takes its waiters with it. Per id the book also keeps the
        /// last answer that parsed, when the last request failed, and when
        /// the room sweep last asked: that memory is about the account, it
        /// outlives a stay, and it decides only when the sweep asks again.
        /// Nothing in it is keyed by a room.</summary>
        internal sealed class ModCheckBook
        {
            private sealed class Request
            {
                internal long Seq;
                internal object Host;
                internal double SentAt;
                internal readonly List<Action<ModCheckAnswer>> Waiters = new List<Action<ModCheckAnswer>>();
            }

            private sealed class Entry
            {
                internal Request Outstanding;
                internal ModCheckAnswer LastOk;
                internal double FailedAt = double.NegativeInfinity;
                internal double SweepAskedAt = double.NegativeInfinity;
            }

            private readonly Dictionary<string, Entry> _ids = new Dictionary<string, Entry>(StringComparer.Ordinal);
            private long _seq;

            private Entry Get(string id)
            {
                Entry e;
                if (!_ids.TryGetValue(id, out e)) { e = new Entry(); _ids[id] = e; }
                return e;
            }

            /// <summary>The id's request in flight, or null. One sent
            /// ModCheckSlotExpirySeconds ago or more is superseded here: it
            /// and its waiters are dropped.</summary>
            private static Request OutstandingOf(Entry e, double now)
            {
                if (e.Outstanding != null && now - e.Outstanding.SentAt >= ModCheckSlotExpirySeconds) e.Outstanding = null;
                return e.Outstanding;
            }

            /// <summary>Joins `waiter` to the id's request in flight and
            /// returns false; when there is none, makes request `seq` with
            /// `waiter` as its first waiter and returns true: the caller sends
            /// it now, on `host`.</summary>
            internal bool Join(string id, double now, object host, Action<ModCheckAnswer> waiter, out long seq)
            {
                seq = 0;
                if (string.IsNullOrEmpty(id)) return false;
                Entry e = Get(id);
                Request live = OutstandingOf(e, now);
                if (live != null)
                {
                    if (waiter != null) live.Waiters.Add(waiter);
                    seq = live.Seq;
                    return false;
                }
                live = new Request { Seq = ++_seq, Host = host, SentAt = now };
                if (waiter != null) live.Waiters.Add(waiter);
                e.Outstanding = live;
                seq = live.Seq;
                return true;
            }

            internal bool InFlight(string id, double now)
            {
                Entry e;
                return id != null && _ids.TryGetValue(id, out e) && OutstandingOf(e, now) != null;
            }

            /// <summary>Request `seq` for `id` landed with `a`. When it is the
            /// id's request in flight, the answer is stored once (an answer
            /// that parsed as LastOk, else the failure time) and that
            /// request's waiters are returned for the caller to call. Any
            /// other request's answer (superseded, abandoned, or ended with
            /// its host) changes nothing and is handed to no one.</summary>
            internal List<Action<ModCheckAnswer>> Land(string id, long seq, ModCheckAnswer a)
            {
                var none = new List<Action<ModCheckAnswer>>();
                Entry e;
                if (a == null || string.IsNullOrEmpty(id) || !_ids.TryGetValue(id, out e)) return none;
                Request live = e.Outstanding;
                if (live == null || live.Seq != seq) return none;
                e.Outstanding = null;
                if (a.Ok && a.Info.Parsed) e.LastOk = a;
                else e.FailedAt = a.LandedAt;
                return new List<Action<ModCheckAnswer>>(live.Waiters);
            }

            /// <summary>The host that runs these requests has ended (the
            /// plugin's teardown): every request it was running ends here
            /// without an answer, and its waiters are never called.</summary>
            internal void HostEnded(object host)
            {
                foreach (var e in _ids.Values)
                    if (e.Outstanding != null && ReferenceEquals(e.Outstanding.Host, host)) e.Outstanding = null;
            }

            /// <summary>Request `seq` could not be started: it ends without
            /// an answer, and its waiters are never called.</summary>
            internal void Abandon(string id, long seq)
            {
                Entry e;
                if (id != null && _ids.TryGetValue(id, out e) && e.Outstanding != null && e.Outstanding.Seq == seq) e.Outstanding = null;
            }

            internal void NoteSweepAsk(string id, double now)
            {
                if (!string.IsNullOrEmpty(id)) Get(id).SweepAskedAt = now;
            }

            internal double SweepAskedAt(string id)
            {
                Entry e;
                return id != null && _ids.TryGetValue(id, out e) ? e.SweepAskedAt : double.NegativeInfinity;
            }

            /// <summary>A "banned" answer held, inside its own
            /// ban_seconds_left. It never causes a leave; it makes the id due a
            /// new request, at most once per FreshSeconds (A3, PlanSweep).</summary>
            internal bool RemembersBanned(string id, double now)
            {
                Entry e;
                if (id == null || !_ids.TryGetValue(id, out e) || e.LastOk == null || !e.LastOk.SaysBanned) return false;
                return now - e.LastOk.RequestedAt < e.LastOk.KeepFor(double.PositiveInfinity);
            }

            /// <summary>A "not banned" answer younger than SweepCacheSeconds,
            /// and inside its ban_seconds_left when it carries one.</summary>
            internal bool RemembersNotBanned(string id, double now)
            {
                Entry e;
                if (id == null || !_ids.TryGetValue(id, out e) || e.LastOk == null || !e.LastOk.SaysNotBanned) return false;
                double age = now - e.LastOk.RequestedAt;
                return age >= 0 && age < e.LastOk.KeepFor(SweepCacheSeconds);
            }

            internal bool FailedRecently(string id, double now)
            {
                Entry e;
                return id != null && _ids.TryGetValue(id, out e) && now - e.FailedAt < SweepCacheSeconds;
            }
        }

        internal enum FreeVerdict { Free, Wait, Never }

        /// <summary>The room's kind as far as the free table tells kinds
        /// apart. Duel: a 1v1 kind (ranked, or by room code) or a casual
        /// room. Team: a team 2v2 or a 1v2 room. Unknown: neither is
        /// shown.</summary>
        internal enum BanRoomKind { Unknown, Duel, Team }

        /// <summary>What the room's cr_tgid shows (TeamHoldRules.KEY_TGID:
        /// {G}:s from the master's game start, {G}:g from that game's game
        /// over; published only in a flagged team or 1v2 room).</summary>
        internal enum RoomGame { Unreadable, None, Started, Over }

        /// <summary>The room's kind from the client's own state. `pinTeam`:
        /// the team hold's pin for this room (written only from the team and
        /// 1v2 server answers that name the room) says team or 1v2.
        /// `ffMarker`: the room carries cr_ff, the 2v2 room's marker.
        /// `teamName`: the room's name starts team_ or ovt_. `engineNeed`:
        /// the game's GM_ArmsRace.playersNeededToStart, 0 while its scene is
        /// not loaded (2 unless the mod set 3, 4 or the FFA size). The name
        /// is read only toward Unknown: it never shows a kind.</summary>
        internal static BanRoomKind RoomKindOf(bool pinTeam, bool ffMarker, bool teamName, int engineNeed)
        {
            if (pinTeam || ffMarker) return BanRoomKind.Team;
            if (teamName) return BanRoomKind.Unknown;
            return engineNeed == 2 ? BanRoomKind.Duel : BanRoomKind.Unknown;
        }

        /// <summary>cr_tgid as read from the room's properties: `readable`,
        /// the properties could be read; `present`, the key is in them;
        /// `value`, its value. A value of another type or shape is
        /// Unreadable.</summary>
        internal static RoomGame ReadRoomGame(bool readable, bool present, object value)
        {
            if (!readable) return RoomGame.Unreadable;
            if (!present) return RoomGame.None;
            var s = value as string;
            if (s == null || s.Length < 3 || s[s.Length - 2] != ':') return RoomGame.Unreadable;
            char state = s[s.Length - 1];
            if (state == 's') return RoomGame.Started;
            if (state == 'g') return RoomGame.Over;
            return RoomGame.Unreadable;
        }

        /// <summary>Whether leaving now costs this client's player nothing on
        /// the live server (BAN-R15, BAN-R18): Free only on a row of
        /// tools/ban_sweep/FREE-NOW.md; Never in the rooms where that table
        /// shows a fighter no free state at all (an FFA room, a tournament
        /// match); Wait for every other state.
        ///   spectator: Free.
        ///   an FFA room, a tournament match: Never.
        ///   no stay, a stay the poll found without a join, a stay begun
        ///     while coming back to a held seat: Wait.
        ///   cr_tgid unreadable, or showing a game of the room: Wait.
        ///   a game running: Wait.
        ///   Duel: this client's own opening pick (`ownPickOn`) is Free; after
        ///     a game over seen in this stay, from SettleSeconds after it.
        ///     Every other state of a Duel room is Wait.
        ///   Team: the own opening pick is Wait (BAN-R18). No game yet is
        ///     Free: no game over seen in this stay, the game scene not loaded
        ///     at any tick of it nor now, and cr_tgid present in no form.
        ///   any other kind (Unknown, or one added later): Wait.</summary>
        internal static FreeVerdict FreeNow(bool spectator, bool ffa, bool tournament, BanRoomKind kind, RoomGame roomGame,
                                            bool gameRunning, bool gameSceneLoaded, bool ownPickOn, SweepStay stay, double now)
        {
            if (spectator) return FreeVerdict.Free;
            if (ffa || tournament) return FreeVerdict.Never;
            if (stay == null || !stay.BeganByJoin || stay.BeganReturning) return FreeVerdict.Wait;
            if (roomGame != RoomGame.None || gameRunning) return FreeVerdict.Wait;
            switch (kind)
            {
                case BanRoomKind.Duel:
                    if (!ownPickOn) return FreeVerdict.Wait;
                    return !stay.GameOverSeen || now - stay.GameOverAt >= SettleSeconds ? FreeVerdict.Free : FreeVerdict.Wait;
                case BanRoomKind.Team:
                    if (ownPickOn) return FreeVerdict.Wait;
                    return !stay.GameOverSeen && !stay.SceneSeen && !gameSceneLoaded ? FreeVerdict.Free : FreeVerdict.Wait;
                default:
                    return FreeVerdict.Wait;
            }
        }

        /// <summary>The verdict the stay's one notice is planned with
        /// (PlanSweep reads Never and Wait alike except for the notice):
        /// FreeNow's, except that a Wait is Never in the stays below, where
        /// no state of the stay can be free, so that the notice does not say
        /// the seat will leave when the game is over where it stays until the
        /// room ends (B6). A Wait is a fighter's (FreeNow calls a spectator
        /// Free), and a fighter does not become a spectator inside a room
        /// (SpectatorSession.BeginSession refuses there). The stays: one the
        /// poll found without a join, or begun while coming back to a held
        /// seat (both kept for the stay); a room whose cr_tgid shows a game,
        /// started or over (FreeNow needs the key absent, and TeamHoldWriter
        /// only ever replaces it); a team or 1v2 room once this stay has seen
        /// a game over or the game scene (FreeNow's Team row needs neither,
        /// and both stay seen; the pin and cr_ff come with a team_ or ovt_
        /// name, which reads Unknown, never Duel). Every other verdict is
        /// passed as it is, Unknown's Wait included: a team_ or ovt_ room
        /// showing neither pin nor cr_ff has a free state only if one of them
        /// appears.</summary>
        internal static FreeVerdict NoticeVerdict(FreeVerdict free, BanRoomKind kind, RoomGame roomGame, SweepStay stay,
                                                  bool gameSceneLoaded)
        {
            if (free != FreeVerdict.Wait || stay == null) return free;
            if (!stay.BeganByJoin || stay.BeganReturning) return FreeVerdict.Never;
            if (roomGame == RoomGame.Started || roomGame == RoomGame.Over) return FreeVerdict.Never;
            if (kind == BanRoomKind.Team && (stay.GameOverSeen || stay.SceneSeen || gameSceneLoaded)) return FreeVerdict.Never;
            return free;
        }

        internal enum StayKeep { Keep, Begin, End }

        /// <summary>The tick's keeping of the stay (A4), from one reading of
        /// the room on every poll: not in a room, or no room object, ends the
        /// stay; a room with no stay on, an ended stay, or another room object
        /// than the stay's begins one; anything else keeps it. It is the
        /// fallback: on the normal path Plugin's OnJoinedRoom begins the stay
        /// and OnLeftRoom and OnDisconnected end it.</summary>
        internal static StayKeep KeepStay(bool inRoom, bool roomPresent, bool stayOn, bool stayEnded, bool sameRoom)
        {
            if (!inRoom || !roomPresent) return StayKeep.End;
            if (!stayOn || stayEnded || !sameRoom) return StayKeep.Begin;
            return StayKeep.Keep;
        }

        /// <summary>The opponent check's leave and notice (A4, BAN-R19) run
        /// only when the stay on at the landing is the stay that was on at
        /// the ask, by the stay's sequence number (an ask made with no stay
        /// on, 0, never leaves); the answer was requested at or after that
        /// stay's begin (`stayBeganAt`), so a shared request sent in an
        /// earlier stay, which the check joined, moves nothing (A3); it is
        /// Fresh at the landing; and the opponent is still among the room's
        /// others. These are the sweep's terms for a leave without its free
        /// moment, except that whether the answer says banned is read by the
        /// caller, with the shipped check's reader. What the check hands its
        /// caller does not depend on this.</summary>
        internal static bool OpponentCheckActs(long stayAtAsk, double stayBeganAt, long stayAtLanding,
                                               ModCheckAnswer a, bool opponentInRoom, double now)
        {
            return stayAtAsk != 0 && stayAtAsk == stayAtLanding && a != null
                && a.RequestedAt >= stayBeganAt && Fresh(a, now) && opponentInRoom;
        }

        /// <summary>The room sweep's state for one stay in one room (A2): its
        /// answers, its deferred actors, its one notice and what it saw of the
        /// game. A stay begins at this client's join (Plugin.OnJoinedRoom), or
        /// where the poll finds a room object no callback reported
        /// (KeepStay), and ends at a leave, a disconnect, the poll's room-exit
        /// edge or a poll that finds no room. An answer counts only when this
        /// stay asked for it after it began; an ended stay takes no answer.
        /// What outlives a stay is the shared ModCheckBook's, keyed by the
        /// account id. Nothing in either names the room.</summary>
        internal sealed class SweepStay
        {
            internal readonly long Id;
            internal readonly double BeganAt;
            /// <summary>Begun by this client's own join of the room (Plugin's
            /// OnJoinedRoom); false for a stay the poll found (KeepStay's
            /// Begin), which FreeNow never calls free for a fighter
            /// (BAN-R18).</summary>
            internal readonly bool BeganByJoin;
            /// <summary>Begun while this client was coming back to a held seat
            /// (TeamHoldReturn.Returning), which FreeNow never calls free for
            /// a fighter (BAN-R18).</summary>
            internal readonly bool BeganReturning;
            internal bool Ended { get; private set; }
            internal bool Left { get; private set; }
            internal bool NoticeShown { get; private set; }
            /// <summary>When a game of this stay was last seen to be over;
            /// NegativeInfinity while none has been.</summary>
            internal double GameOverAt { get; private set; } = double.NegativeInfinity;
            internal bool GameOverSeen => !double.IsNegativeInfinity(GameOverAt);
            /// <summary>The game scene was loaded at a tick of this stay.</summary>
            internal bool SceneSeen { get; private set; }

            private bool _gameOverFlag;
            private readonly Dictionary<string, ModCheckAnswer> _answers = new Dictionary<string, ModCheckAnswer>(StringComparer.Ordinal);
            private readonly Dictionary<string, double> _deferredUntil = new Dictionary<string, double>(StringComparer.Ordinal);

            /// <summary>`gameOverNow` is the client's game-over flag at the
            /// start: a game over that happened before the stay is not this
            /// stay's.</summary>
            internal SweepStay(long id, double beganAt, bool gameOverNow, bool beganByJoin, bool beganReturning)
            {
                Id = id;
                BeganAt = beganAt;
                _gameOverFlag = gameOverNow;
                BeganByJoin = beganByJoin;
                BeganReturning = beganReturning;
            }

            internal void End()
            {
                Ended = true;
                _deferredUntil.Clear();
            }

            internal void MarkLeft() { Left = true; }

            /// <summary>The client's game-over flag now; its rise is the end
            /// of a game of this stay.</summary>
            internal void ObserveGameOver(bool gameOver, double now)
            {
                if (gameOver && !_gameOverFlag) GameOverAt = now;
                _gameOverFlag = gameOver;
            }

            /// <summary>Whether the game scene is loaded now; once seen in
            /// the stay it stays seen.</summary>
            internal void ObserveScene(bool sceneLoaded)
            {
                if (sceneLoaded) SceneSeen = true;
            }

            /// <summary>An answer this stay asked for has landed. Kept only
            /// while the stay lasts, when it was asked during the stay and
            /// parsed; true when kept.</summary>
            internal bool Land(ModCheckAnswer a)
            {
                if (a == null || string.IsNullOrEmpty(a.Id)) return false;
                if (Ended || a.RequestedAt < BeganAt || !a.Ok || !a.Info.Parsed) return false;
                _answers[a.Id] = a;
                return true;
            }

            internal ModCheckAnswer AnswerFor(string id)
            {
                ModCheckAnswer a;
                return id != null && _answers.TryGetValue(id, out a) ? a : null;
            }

            /// <summary>A leave for `id` is deferred now: until the end its
            /// deferral was given (DeferralEnd).</summary>
            internal bool Deferred(string id, double now)
            {
                double until;
                return id != null && _deferredUntil.TryGetValue(id, out until) && now < until;
            }
            internal int DeferredCount => _deferredUntil.Count;
            internal void Defer(string id, double until) { if (!Ended && id != null) _deferredUntil[id] = until; }
            internal void Undefer(string id) { if (id != null) _deferredUntil.Remove(id); }
            internal void ShowedNotice() { NoticeShown = true; }

            /// <summary>Drops the deferral of an actor no longer present, and
            /// a deferral whose end has come (C1).</summary>
            internal void KeepDeferredOnly(HashSet<string> present, double now)
            {
                if (_deferredUntil.Count == 0) return;
                var gone = new List<string>();
                foreach (var kv in _deferredUntil)
                    if (present == null || !present.Contains(kv.Key) || !(now < kv.Value)) gone.Add(kv.Key);
                foreach (string id in gone) _deferredUntil.Remove(id);
            }
        }

        /// <summary>A "banned" answer of the stay that may still cause a
        /// leave: asked at most FreshSeconds ago, and inside the
        /// ban_seconds_left it carries.</summary>
        internal static bool Fresh(ModCheckAnswer a, double now)
        {
            if (a == null) return false;
            double age = now - a.RequestedAt;
            return age >= 0 && age <= a.KeepFor(FreshSeconds);
        }

        /// <summary>When a leave deferred on `a` (a banned answer of the
        /// stay) stops being deferred (C1): the answer's landing plus its
        /// ban_seconds_left; an answer without a number there (no end the
        /// server holds, or a server that does not send the key) defers for as long
        /// as the stay lasts.</summary>
        internal static double DeferralEnd(ModCheckAnswer a)
        {
            if (a != null && a.Info.EndKeyPresent && a.Info.SecondsLeft.HasValue)
                return a.LandedAt + Math.Max(0.0, (double)a.Info.SecondsLeft.Value);
            return double.PositiveInfinity;
        }

        internal enum SweepNotice { None, Wait, Never }

        internal sealed class SweepPlan
        {
            internal readonly List<string> Ask = new List<string>();
            /// <summary>Non-null: leave now, for this actor.</summary>
            internal string LeaveFor;
            /// <summary>The stay's one notice, when it is due now.</summary>
            internal SweepNotice Notice;
        }

        /// <summary>One sweep tick (A3, A4, A7). `present` is the ids in the
        /// room now; the own id is skipped. Per actor:
        ///   - an answer of this stay that says banned and is Fresh: leave
        ///     when `free` is Free, else the actor is deferred until
        ///     DeferralEnd and the stay's one notice is shown (Never's notice
        ///     for a Never verdict, Wait's otherwise; the tick passes
        ///     NoticeVerdict's verdict);
        ///   - after a failed request, an actor is not asked for
        ///     SweepCacheSeconds, a deferred one too (C2);
        ///   - a deferred actor is asked again at a free moment (at most once
        ///     per FreshSeconds), and dropped when it has gone, when an answer
        ///     of this stay says not banned, or when its deferral ends (C1);
        ///   - otherwise: a "banned" answer the book remembers makes it due
        ///     at once (at most once per FreshSeconds); a remembered "not
        ///     banned" makes it not due; else it is asked when the sweep has
        ///     not asked for it in SweepCacheSeconds.
        /// Nothing is asked while the book's request for the id is in
        /// flight.</summary>
        internal static SweepPlan PlanSweep(SweepStay stay, ModCheckBook book, IEnumerable<string> present,
                                            string ownId, FreeVerdict free, double now)
        {
            var plan = new SweepPlan();
            if (stay == null || stay.Ended || stay.Left || book == null) return plan;
            var here = new HashSet<string>(StringComparer.Ordinal);
            var order = new List<string>();
            if (present != null)
                foreach (string id in present)
                    if (IsSteamId(id) && !string.Equals(id, ownId, StringComparison.Ordinal) && here.Add(id)) order.Add(id);
            stay.KeepDeferredOnly(here, now);
            foreach (string id in order)
            {
                ModCheckAnswer mine = stay.AnswerFor(id);
                if (mine != null && mine.SaysNotBanned) stay.Undefer(id);
                if (mine != null && mine.SaysBanned && Fresh(mine, now))
                {
                    if (free == FreeVerdict.Free)
                    {
                        plan.Ask.Clear();
                        plan.LeaveFor = id;
                        return plan;
                    }
                    stay.Defer(id, DeferralEnd(mine));
                    if (!stay.NoticeShown)
                    {
                        plan.Notice = free == FreeVerdict.Never ? SweepNotice.Never : SweepNotice.Wait;
                        stay.ShowedNotice();
                    }
                    continue;
                }
                if (book.InFlight(id, now)) continue;
                double sinceAsk = now - book.SweepAskedAt(id);
                bool due;
                if (book.FailedRecently(id, now)) due = false;
                else if (stay.Deferred(id, now)) due = free == FreeVerdict.Free && sinceAsk >= FreshSeconds;
                else if (book.RemembersBanned(id, now)) due = sinceAsk >= FreshSeconds;
                else if (book.RemembersNotBanned(id, now)) due = false;
                else due = sinceAsk >= SweepCacheSeconds;
                if (due) plan.Ask.Add(id);
            }
            return plan;
        }

        // ── the admin length step ───────────────────────────────────────────

        /// <summary>BAN-R14's choices, in order, under the one-year rule: no
        /// permanent entry, the longest is BanMaxDays. The ids are minutes as
        /// the server reads duration_minutes; "custom" asks for a number of
        /// days. Labels are English: the admin screens' bodies are, and the
        /// picker translates its own chrome only.</summary>
        /// The longest choice, as literals (a static field's initializer is
        /// kept free of calls); the harness holds both to BanMaxDays.
        internal const string LongestLabel = "1 year (365 days)";
        internal const string LongestId = "525600";
        internal static readonly string[] LengthLabels =
            { "1 day", "3 days", "1 week", "2 weeks", "1 month (30 days)", LongestLabel, "Custom number of days" };
        internal static readonly string[] LengthIds =
            { "1440", "4320", "10080", "20160", "43200", LongestId, "custom" };
        internal const string CustomLengthId = "custom";

        /// <summary>A picked id as minutes; -1 for "custom" or anything this
        /// list does not hold.</summary>
        internal static int LengthIdMinutes(string id)
        {
            if (string.IsNullOrEmpty(id) || id == CustomLengthId) return -1;
            for (int i = 0; i < LengthIds.Length; i++)
                if (LengthIds[i] == id)
                    return int.Parse(id, NumberStyles.None, CultureInfo.InvariantCulture);
            return -1;
        }

        /// <summary>The custom field: a whole number of days from
        /// CustomDaysMin to CustomDaysMax (BanMaxDays), surrounding spaces
        /// allowed; minutes out, or false (the menu then shows
        /// CustomDaysRefusal).</summary>
        internal static bool CustomDaysToMinutes(string raw, out int minutes)
        {
            minutes = 0;
            int days;
            string t = (raw ?? "").Trim();
            if (t.Length == 0 || t.Length > 4 || !IsDigits(t)) return false;
            if (!int.TryParse(t, NumberStyles.None, CultureInfo.InvariantCulture, out days)) return false;
            if (days < CustomDaysMin || days > CustomDaysMax) return false;
            minutes = days * 1440;
            return true;
        }

        /// <summary>The custom field's prompt, naming the bounds.</summary>
        internal static string CustomDaysPrompt()
        {
            return I18n.TrF("Number of days (1-{0})", CustomDaysMax);
        }

        /// <summary>The refusal of a custom length outside the bounds; it
        /// names the maximum.</summary>
        internal static string CustomDaysRefusal()
        {
            return I18n.TrF("A ban lasts at most {0} days. Type a whole number of days from 1 to {0}.", BanMaxDays);
        }

        /// <summary>The minutes a request carries: none chosen (0 or less) is
        /// the server's own default, the maximum; more than the maximum is
        /// the maximum.</summary>
        internal static int CappedMinutes(int minutes)
        {
            return minutes <= 0 || minutes > DurationMinutesMax ? DurationMinutesMax : minutes;
        }

        /// <summary>The length as the confirm states it (English): the minutes
        /// the request carries (CappedMinutes).</summary>
        internal static string LengthText(int minutes)
        {
            minutes = CappedMinutes(minutes);
            for (int i = 0; i < LengthIds.Length; i++)
                if (LengthIds[i] == minutes.ToString(CultureInfo.InvariantCulture)) return LengthLabels[i];
            if (minutes % 1440 == 0)
            {
                int d = minutes / 1440;
                return d == 1 ? "1 day" : d.ToString(CultureInfo.InvariantCulture) + " days";
            }
            return minutes.ToString(CultureInfo.InvariantCulture) + " minutes";
        }

        /// <summary>The request fragment that carries a length, appended after
        /// the reason member of POST /admin/ban; the signed string never
        /// includes it. Every value here is one the server reads as at most
        /// one year (BanMaxDays):
        /// - a NEW ban: a shorter length is its minutes; the longest choice
        ///   (or more) and none chosen are both absent, which the server
        ///   reads as its one year from the ban's start (and, on a target
        ///   already banned, as the repeat it always was, never a length
        ///   change, which a length sent would be);
        /// - a length CHANGE: a shorter length is its minutes, counted from
        ///   now; the longest choice (or none) is null, which the server reads
        ///   as the ban's start plus the maximum - the latest end the rule
        ///   allows, where now plus a year would lie past it and be refused.</summary>
        internal static string DurationFragment(int minutes, bool change)
        {
            if (minutes <= 0 || minutes >= DurationMinutesMax)
                return change ? ",\"duration_minutes\":null" : "";
            return ",\"duration_minutes\":" + CappedMinutes(minutes).ToString(CultureInfo.InvariantCulture);
        }

        /// <summary>The Time left button's confirm line for the new end, in
        /// the admin's language like the rest of that confirm: the longest
        /// choice is the ban's start plus a year, a shorter one counts from
        /// now.</summary>
        internal static string LengthChangeText(int minutes)
        {
            if (minutes <= 0 || minutes >= DurationMinutesMax)
                return I18n.TrF("New end: {0} days after the ban's start (the longest a ban lasts).", BanMaxDays);
            return I18n.TrF("New length: {0}, counted from now.", LengthWords(minutes));
        }

        /// <summary>LengthText in the admin's language: each label of the list
        /// by its own literal key, else whole days or minutes. In English it
        /// is LengthText word for word (the harness holds that for every
        /// entry); LengthText stays English for the new ban's confirm.</summary>
        internal static string LengthWords(int minutes)
        {
            minutes = CappedMinutes(minutes);
            if (minutes == 1440) return I18n.Tr("1 day");
            if (minutes == 4320) return I18n.Tr("3 days");
            if (minutes == 10080) return I18n.Tr("1 week");
            if (minutes == 20160) return I18n.Tr("2 weeks");
            if (minutes == 43200) return I18n.Tr("1 month (30 days)");
            if (minutes == DurationMinutesMax) return I18n.Tr("1 year (365 days)");
            if (minutes % 1440 == 0) return I18n.TrF("{0} days", minutes / 1440);
            return I18n.TrF("{0} minutes", minutes);
        }

        /// <summary>The length step's offer (BAN-R16, C1).</summary>
        internal sealed class LengthOffer
        {
            internal string[] Labels;
            internal string[] Ids;
            /// <summary>The one line that says why only the longest length is
            /// offered; null when the whole list is.</summary>
            internal string Note;
        }

        /// <summary>The timed lengths only when the target's /mod/check
        /// answer carries ban_seconds_left (ParseModCheck's EndKeyPresent: the
        /// server records ban lengths); otherwise the longest length alone
        /// (what such a server applies when it reads none is not this
        /// client's to choose; the one year is what the rule allows), with
        /// the line that says why (a server without the key, or no answer).</summary>
        internal static LengthOffer LengthOfferFor(ModCheckAnswer a)
        {
            bool parsed = a != null && a.Ok && a.Info.Parsed;
            if (parsed && a.Info.EndKeyPresent)
                return new LengthOffer { Labels = LengthLabels, Ids = LengthIds, Note = null };
            return new LengthOffer
            {
                Labels = new[] { LongestLabel },
                Ids = new[] { LongestId },
                Note = parsed
                    ? I18n.TrF("This server does not record ban lengths yet - only the longest length, {0} days, is offered.", BanMaxDays)
                    : I18n.TrF("Ban lengths could not be checked - only the longest length, {0} days, is offered.", BanMaxDays),
            };
        }

        /// <summary>What the server recorded, read from the answer of POST
        /// /admin/ban (BAN-R16, C2), never what was asked: an end time in the
        /// answer (seconds_left, else expires_at) is that length; neither is
        /// "end not reported". A body that is not one object reads as no end time.</summary>
        internal static string RecordedLengthLine(string body, bool lengthChange)
        {
            Dictionary<string, string> m;
            long? left = null;
            string expires = null;
            if (Object(body, out m))
            {
                left = Long(m, "seconds_left");
                expires = Str(m, "expires_at");
            }
            string length = left.HasValue ? TimeLeftText(left.Value < 0 ? 0 : left.Value)
                          : !string.IsNullOrEmpty(expires) ? expires
                          : TimeLeftText(null);
            return lengthChange ? I18n.TrF("Ban length recorded by the server: {0}", length)
                                : I18n.TrF("Ban recorded by the server: {0}", length);
        }

        // ── the appeal thread ───────────────────────────────────────────────

        internal sealed class AppealItem
        {
            internal string Id, From, Subject, Body, CreatedAt;
            internal bool FromAdmin => !string.Equals(From, "you", StringComparison.OrdinalIgnoreCase)
                                       && !string.Equals(From, "player", StringComparison.OrdinalIgnoreCase)
                                       && !string.Equals(From, "self", StringComparison.OrdinalIgnoreCase);
        }

        internal sealed class AppealPage
        {
            internal bool Parsed;
            internal readonly List<AppealItem> Items = new List<AppealItem>();
            internal string NextCursor;
        }

        /// <summary>GET /api/v1/ban/appeal: items[{id, from, subject, body,
        /// created_at}], next_cursor. An item that is not an object is skipped;
        /// absent keys read as empty.</summary>
        internal static AppealPage ParseAppealPage(string body)
        {
            var p = new AppealPage();
            Dictionary<string, string> m;
            if (!Object(body, out m)) return p;
            p.Parsed = true;
            p.NextCursor = Str(m, "next_cursor");
            if (string.IsNullOrEmpty(p.NextCursor)) p.NextCursor = null;
            string raw;
            List<string> items;
            if (!m.TryGetValue("items", out raw) || !ServerTextRules.Elements(raw, out items)) return p;
            foreach (string it in items)
            {
                Dictionary<string, string> im;
                if (!ServerTextRules.Members(it, out im)) continue;
                p.Items.Add(new AppealItem
                {
                    Id = Str(im, "id") ?? Raw(im, "id") ?? "",
                    From = Str(im, "from") ?? "",
                    Subject = Str(im, "subject") ?? "",
                    Body = Str(im, "body") ?? "",
                    CreatedAt = Str(im, "created_at") ?? "",
                });
            }
            return p;
        }

        /// <summary>After a send that succeeded (D1): true when the fields
        /// still hold the text that was sent (read the way Send reads them:
        /// trimmed and cut to the limits), so the draft may be cleared; an
        /// edit made while the send was in flight is kept.</summary>
        internal static bool DraftStillSent(string sentSubject, string sentBody, string nowSubject, string nowBody)
        {
            string s = (nowSubject ?? "").Trim(), b = (nowBody ?? "").Trim();
            if (s.Length > AppealSubjectMax) s = s.Substring(0, AppealSubjectMax);
            if (b.Length > AppealBodyMax) b = b.Substring(0, AppealBodyMax);
            return string.Equals(s, sentSubject ?? "", StringComparison.Ordinal)
                   && string.Equals(b, sentBody ?? "", StringComparison.Ordinal);
        }

        /// <summary>"You" or "Admin": never an admin's name or id (BAN-R7).</summary>
        internal static string SenderLabel(AppealItem it)
        {
            return it != null && !it.FromAdmin ? I18n.Tr("You") : I18n.Tr("Admin");
        }

        /// <summary>The seconds a refusal asks us to wait: the trailing
        /// "Retry-After: N" line the request error text carries, else the
        /// body's retry_after (top level or in detail); 0 when neither.</summary>
        internal static int RetryAfter(string resp)
        {
            if (string.IsNullOrEmpty(resp)) return 0;
            int i = resp.LastIndexOf("\nRetry-After:", StringComparison.Ordinal);
            int n;
            if (i >= 0 && int.TryParse(resp.Substring(i + 13).Trim(), NumberStyles.Integer, CultureInfo.InvariantCulture, out n) && n > 0)
                return n;
            string body = resp.StartsWith("HTTP ", StringComparison.Ordinal) && resp.Length > 10 ? resp.Substring(10) : resp;
            int ra = body.LastIndexOf("\nRetry-After:", StringComparison.Ordinal);
            if (ra >= 0) body = body.Substring(0, ra);
            Dictionary<string, string> m, d;
            if (!ServerTextRules.Members(body, out m)) return 0;
            long? v = Long(m, "retry_after");
            if (!v.HasValue && m.ContainsKey("detail") && ServerTextRules.Members(m["detail"], out d)) v = Long(d, "retry_after");
            return v.HasValue && v.Value > 0 ? (int)Math.Min(v.Value, int.MaxValue) : 0;
        }

        /// <summary>A refusal of the appeal routes in the player's language,
        /// or null when it is one of the shared mail text codes (the caller
        /// hands those to MailClient.ErrorDetail).</summary>
        internal static string AppealRefusalText(string resp)
        {
            if (resp == "banned") return I18n.Tr("Mail to the admins is unavailable right now.");
            int st = StatusOf(resp);
            string code = CodeOf(resp);
            if (st == 429 || code == "appeal_rate_limited")
            {
                int s = RetryAfter(resp);
                string wait = s >= 3600 ? I18n.TrF("Try again in {0} hours.", (s + 3599) / 3600)
                            : s >= 60 ? I18n.TrF("Try again in {0} minutes.", (s + 59) / 60)
                            : s > 0 ? I18n.TrF("Try again in {0} seconds.", s)
                            : I18n.Tr("Try again later.");
                return I18n.TrF("Too many messages to the admins. {0} Limits: one message every 10 minutes and five a day.", wait);   // F11: one template (CLIENT-FOLD-4-FIX1)
            }
            if (code == "ban_session_required" || st == 401)
                return I18n.Tr("Sign-in for mail to the admins is not ready yet - try again in a moment.");
            if (code == "not_banned" || st == 409) return I18n.Tr("Your ban has ended.");
            if (st == 404 || st == 503) return I18n.Tr("Mail to the admins is unavailable right now.");
            return null;
        }

        // ── the JSON edge ───────────────────────────────────────────────────

        private static bool Object(string body, out Dictionary<string, string> m)
        {
            m = null;
            if (string.IsNullOrEmpty(body)) return false;
            try { return ServerTextRules.Members(body.Trim(), out m); }
            catch { m = null; return false; }
        }

        private static string Raw(Dictionary<string, string> m, string key)
        {
            string raw;
            if (m == null || !m.TryGetValue(key, out raw) || raw == "null") return null;
            return raw;
        }

        private static string Str(Dictionary<string, string> m, string key)
        {
            string raw = Raw(m, key), s;
            return raw != null && ServerTextRules.JsonString(raw, out s) ? s : null;
        }

        private static bool? Bool(Dictionary<string, string> m, string key)
        {
            string raw = Raw(m, key);
            if (raw == "true") return true;
            if (raw == "false") return false;
            return null;
        }

        private static long? Long(Dictionary<string, string> m, string key)
        {
            string raw = Raw(m, key);
            if (raw == null) return null;
            long v;
            if (long.TryParse(raw, NumberStyles.AllowLeadingSign, CultureInfo.InvariantCulture, out v)) return v;
            double dv;
            if (double.TryParse(raw, NumberStyles.Float, CultureInfo.InvariantCulture, out dv)
                && !double.IsNaN(dv) && !double.IsInfinity(dv) && Math.Abs(dv) < 9.0e18)
                return (long)Math.Floor(dv);
            return null;
        }
    }
}

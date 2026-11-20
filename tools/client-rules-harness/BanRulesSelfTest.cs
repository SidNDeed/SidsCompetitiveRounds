using System;
using System.Collections.Generic;
using System.Text;

namespace CompetitiveRounds
{
    /// <summary>
    /// The harness's half of BanRules (the ban lane, ask 2026-11-13), suite
    /// `ban`. It lives here, not in plugin/, so the shipped DLL carries no
    /// fixture. Every case prints its name whatever its verdict. Ids are
    /// made up; reasons are made-up text.
    /// </summary>
    internal static partial class BanRules
    {
        internal sealed class SelfTestResult
        {
            internal int Passed;
            internal int Failed;
            internal readonly StringBuilder Report = new StringBuilder();
        }

        private const string OwnId = "76561190000000001";
        private const string OtherId = "76561190000000002";
        private const string Base = "https://example.test:8444";

        internal static SelfTestResult SelfTest()
        {
            var r = new SelfTestResult();
            Formatter(r);
            Countdown(r);
            Parsers(r);
            SignIn(r);
            Outcomes(r);
            Allow(r);
            LockFallback(r);
            LockEnd(r);
            Book(r);
            Stay(r);
            Keep(r);
            Opponent(r);
            Room(r);
            Free(r);
            Sweep(r);
            Late(r);
            Defer(r);
            Ruled(r);
            Notice(r);
            Lengths(r);
            LengthCap(r);
            Appeal(r);
            return r;
        }

        // ── the formatter: 0, 59 s, 1 h, 1 day, permanent ───────────────────
        private static void Formatter(SelfTestResult r)
        {
            Eq(r, "format: 0 s reads 0m", TimeLeftText(0), "0m");
            Eq(r, "format: 59 s reads 59s", TimeLeftText(59), "59s");
            Eq(r, "format: 60 s reads 1m", TimeLeftText(60), "1m");
            Eq(r, "format: 3599 s reads 59m", TimeLeftText(3599), "59m");
            Eq(r, "format: 1 h reads 1h 0m", TimeLeftText(3600), "1h 0m");
            Eq(r, "format: 1 day less a second reads 23h 59m", TimeLeftText(86399), "23h 59m");
            Eq(r, "format: 1 day reads 1d 0h 0m", TimeLeftText(86400), "1d 0h 0m");
            Eq(r, "format: 1d 1h 1m 1s reads 1d 1h 1m", TimeLeftText(90061), "1d 1h 1m");
            Eq(r, "format: no end time reads end not reported (every ban ends)", TimeLeftText(null), "end not reported");
            Eq(r, "format: below zero reads 0m", TimeLeftText(-5), "0m");
            Eq(r, "format: the English form for the admin rows", TimeLeftText(90061, false), "1d 1h 1m");
            Eq(r, "format: the English for no end time", TimeLeftText(null, false), "end not reported");
        }

        // ── the countdown: never the PC's clock ─────────────────────────────
        private static void Countdown(SelfTestResult r)
        {
            Eq(r, "countdown: 60.5 s held takes 60 s off", Show(SecondsLeftNow(86400, 100.0, 160.5)), "86340");
            Eq(r, "countdown: permanent stays permanent", Show(SecondsLeftNow(null, 0, 1e6)), "null");
            Eq(r, "countdown: past the end reads 0, never below", Show(SecondsLeftNow(30, 0, 100)), "0");
            Eq(r, "countdown: a clock behind the answer takes nothing off", Show(SecondsLeftNow(30, 100, 50)), "30");
            // control: the answer's own number with nothing held
            Eq(r, "countdown (control): nothing held, nothing taken", Show(SecondsLeftNow(86399, 5, 5)), "86399");
        }

        // ── each parser: keys present, null and absent ──────────────────────
        private static void Parsers(SelfTestResult r)
        {
            var mc = ParseModCheck("{\"registered\":true,\"ranked\":true,\"display_name\":\"x\",\"banned\":true,\"ban_reason\":\"made-up reason\",\"ban_expires_at\":\"2026-11-15T00:00:00Z\",\"ban_seconds_left\":86399}");
            Eq(r, "modcheck: keys present", Info(mc), "parsed banned key reason=made-up reason exp=2026-11-15T00:00:00Z left=86399");
            mc = ParseModCheck("{\"registered\":true,\"ranked\":false,\"display_name\":\"x\",\"banned\":true,\"ban_reason\":\"r\"}");
            Eq(r, "modcheck: a 1.41.0 server's answer (new keys absent) is banned with no end time", Info(mc), "parsed banned key reason=r exp=null left=null");
            mc = ParseModCheck("{\"registered\":true,\"ranked\":true,\"display_name\":\"x\",\"banned\":false,\"ban_reason\":null,\"ban_expires_at\":null,\"ban_seconds_left\":null}");
            Eq(r, "modcheck: keys null", Info(mc), "parsed free key reason=null exp=null left=null");
            mc = ParseModCheck("{\"registered\":false}");
            Eq(r, "modcheck: banned absent is not banned", Info(mc), "parsed free nokey reason=null exp=null left=null");
            Eq(r, "modcheck: not JSON never throws and is not banned", Info(ParseModCheck("<html>502</html>")), "unparsed free nokey reason=null exp=null left=null");
            Eq(r, "modcheck: null body never throws", Info(ParseModCheck(null)), "unparsed free nokey reason=null exp=null left=null");
            Eq(r, "modcheck: a string seconds value is not a number", Show(ParseModCheck("{\"banned\":true,\"ban_seconds_left\":\"12\"}").SecondsLeft), "null");

            var me = ParseBanMe("{\"banned\":true,\"reason\":\"why\",\"banned_at\":\"2026-11-14T06:19:49Z\",\"ban_expires_at\":\"2026-11-15T06:19:49Z\",\"ban_seconds_left\":3600,\"appeal_rev\":7}");
            Eq(r, "banme: keys present", Info(me) + " at=" + me.BannedAt + " rev=" + me.AppealRev, "parsed banned key reason=why exp=2026-11-15T06:19:49Z left=3600 at=2026-11-14T06:19:49Z rev=7");
            me = ParseBanMe("{\"banned\":true,\"reason\":null,\"banned_at\":null,\"ban_expires_at\":null,\"ban_seconds_left\":null,\"appeal_rev\":null}");
            Eq(r, "banme: keys null is a permanent ban", Info(me) + " rev=" + (me.AppealRev ?? "null"), "parsed banned key reason=null exp=null left=null rev=null");
            me = ParseBanMe("{\"banned\":false}");
            Eq(r, "banme: the ban has ended", Info(me), "parsed free key reason=null exp=null left=null");
            Eq(r, "banme: keys absent", Info(ParseBanMe("{}")), "parsed free nokey reason=null exp=null left=null");

            var bs = ParseBanSession("{\"ban_token\":\"tok-made-up\",\"expires_in\":86400,\"reason\":\"why\",\"banned_at\":\"t\",\"ban_expires_at\":null,\"ban_seconds_left\":null}");
            Eq(r, "bansession: keys present", Info(bs) + " tok=" + bs.Token + " in=" + bs.ExpiresIn, "parsed banned key reason=why exp=null left=null tok=tok-made-up in=86400");
            bs = ParseBanSession("{\"ban_token\":null,\"expires_in\":null}");
            Eq(r, "bansession: a null token is no session", Info(bs) + " tok=" + (bs.Token ?? "null") + " in=" + bs.ExpiresIn, "parsed free nokey reason=null exp=null left=null tok=null in=0");
            Eq(r, "bansession: keys absent is no session", Info(ParseBanSession("{\"ok\":true}")), "parsed free nokey reason=null exp=null left=null");

            // The end of the ban is known only when the key is in the answer:
            // null there is a permanent ban, absent is a server that does not
            // say (BanState shows no time rather than "permanent").
            Eq(r, "end key: modcheck present", End(ParseModCheck("{\"banned\":true,\"ban_seconds_left\":5}")), "end");
            Eq(r, "end key: modcheck null", End(ParseModCheck("{\"banned\":true,\"ban_seconds_left\":null}")), "end");
            Eq(r, "end key: modcheck absent", End(ParseModCheck("{\"banned\":true}")), "noend");
            Eq(r, "end key: banme present", End(ParseBanMe("{\"banned\":true,\"ban_seconds_left\":5}")), "end");
            Eq(r, "end key: banme null", End(ParseBanMe("{\"banned\":true,\"ban_seconds_left\":null}")), "end");
            Eq(r, "end key: banme absent", End(ParseBanMe("{\"banned\":true}")), "noend");
            Eq(r, "end key: bansession present", End(ParseBanSession("{\"ban_token\":\"t\",\"ban_seconds_left\":5}")), "end");
            Eq(r, "end key: bansession null", End(ParseBanSession("{\"ban_token\":\"t\",\"ban_seconds_left\":null}")), "end");
            Eq(r, "end key: bansession absent", End(ParseBanSession("{\"ban_token\":\"t\"}")), "noend");
            Eq(r, "end key: not JSON", End(ParseModCheck("nope")), "noend");

            Eq(r, "chunk: seconds_left present", Show(ChunkLong("x\",\"reason\":\"say \\\"seconds_left\\\":5\",\"expires_at\":\"t\",\"seconds_left\":120}", "seconds_left")), "120");
            Eq(r, "chunk: seconds_left null", Show(ChunkLong("x\",\"expires_at\":null,\"seconds_left\":null}", "seconds_left")), "null");
            Eq(r, "chunk key: present", ChunkHasKey("x\",\"seconds_left\":120}", "seconds_left") ? "yes" : "no", "yes");
            Eq(r, "chunk key: null is present", ChunkHasKey("x\",\"seconds_left\":null}", "seconds_left") ? "yes" : "no", "yes");
            Eq(r, "chunk key: absent", ChunkHasKey("x\",\"reason\":\"r\"}", "seconds_left") ? "yes" : "no", "no");
            Eq(r, "chunk key: only inside a reason is absent", ChunkHasKey("x\",\"reason\":\"say \\\"seconds_left\\\":5\"}", "seconds_left") ? "yes" : "no", "no");
            Eq(r, "chunk: seconds_left absent (a 1.41.0 server)", Show(ChunkLong("x\",\"reason\":\"r\"}", "seconds_left")), "null");
        }

        private static void SignIn(SelfTestResult r)
        {
            string why;
            bool b = IsBannedSignInRefusal("HTTP 409: {\"detail\":\"Banned: made-up reason\"}", out why);
            Eq(r, "signin: 409 Banned: reason", b + " " + (why ?? "null"), "True made-up reason");
            b = IsBannedSignInRefusal("HTTP 409: {\"detail\":\"Banned\"}", out why);
            Eq(r, "signin: 409 Banned with no reason", b + " " + (why ?? "null"), "True null");
            b = IsBannedSignInRefusal("HTTP 409: {\"detail\":\"Banned: " + new string('x', 289), out why);
            Eq(r, "signin: a body cut at 300 still reads as the ban refusal", b + " " + (why ?? "null"), "True null");
            b = IsBannedSignInRefusal("HTTP 409: {\"detail\":\"version_conflict\"}", out why);
            Eq(r, "signin (control): another 409 is not the ban", b.ToString(), "False");
            b = IsBannedSignInRefusal("HTTP 401: {\"detail\":\"Banned: x\"}", out why);
            Eq(r, "signin (control): the word under another status is not the ban", b.ToString(), "False");
            b = IsBannedSignInRefusal("request timed out", out why);
            Eq(r, "signin (control): a transport failure is not the ban", b.ToString(), "False");

            // D5: a sign-in answer as ApiClient's callback hands it to
            // BanState, decided by Lock.SignInAnswer.
            bool refused;
            var k = new Lock();
            Eq(r, "signin answer (D5): a 409 Banned locks and is the banned refusal",
               k.SignInAnswer(false, Banned409, false, 0, out refused) + " " + refused + " " + k.Locked, "Locked True True");
            Eq(r, "signin answer (D5): a second 409 Banned keeps the lock",
               k.SignInAnswer(false, Banned409, false, 1, out refused) + " " + refused + " " + k.Locked, "None True True");
            Eq(r, "signin answer (D5, control): a 200 that set no session changes nothing",
               k.SignInAnswer(true, "{\"expires_in\":86400}", false, 2, out refused) + " " + refused + " " + k.Locked, "None False True");
            Eq(r, "signin answer (D5, control): another failure changes nothing",
               k.SignInAnswer(false, "HTTP 500: {}", false, 3, out refused) + " " + refused + " " + k.Locked, "None False True");
            Eq(r, "signin answer (D5): a 200 that set a session unlocks",
               k.SignInAnswer(true, SessionBody, true, 4, out refused) + " " + refused + " " + k.Locked, "Unlocked False False");
            Eq(r, "signin answer (D5, control): a session on a client that is not locked changes nothing",
               new Lock().SignInAnswer(true, SessionBody, true, 5, out refused) + " " + refused, "None False");
        }

        private static void Outcomes(SelfTestResult r)
        {
            Eq(r, "mint: 200 with a token is a ban session", ClassifyMint(true, "{\"ban_token\":\"t\",\"expires_in\":60}").ToString(), "Banned");
            Eq(r, "mint: 200 without a token is asked again", ClassifyMint(true, "{\"ban_token\":null}").ToString(), "Retry");
            Eq(r, "mint: 409 not_banned ends the lock", ClassifyMint(false, "HTTP 409: {\"detail\":\"not_banned\"}").ToString(), "NotBanned");
            Eq(r, "mint: 404 (no such route yet) is the fallback", ClassifyMint(false, "HTTP 404: {\"detail\":\"Not Found\"}").ToString(), "Unavailable");
            Eq(r, "mint: 503 ban_session_unavailable is the fallback", ClassifyMint(false, "HTTP 503: {\"detail\":\"ban_session_unavailable\"}").ToString(), "Unavailable");
            Eq(r, "mint: 429 is asked again", ClassifyMint(false, "HTTP 429: {\"detail\":\"rate_limited\"}\nRetry-After: 60").ToString(), "Retry");
            Eq(r, "mint (control): a 409 with another code does not unlock", ClassifyMint(false, "HTTP 409: {\"detail\":\"Banned: x\"}").ToString(), "Retry");
            Eq(r, "banme: banned true", ClassifyBanMe(true, "{\"banned\":true,\"reason\":\"r\"}").ToString(), "Banned");
            Eq(r, "banme: banned false unlocks", ClassifyBanMe(true, "{\"banned\":false}").ToString(), "NotBanned");
            Eq(r, "banme: 401 mints a new ban session", ClassifyBanMe(false, "HTTP 401: {\"detail\":\"ban_session_required\"}").ToString(), "NeedSession");
            Eq(r, "banme: 404 is the fallback", ClassifyBanMe(false, "HTTP 404: {\"detail\":\"Not Found\"}").ToString(), "Unavailable");
            Eq(r, "banme (control): a 200 that is not JSON keeps the lock", ClassifyBanMe(true, "<html>").ToString(), "Retry");
            Eq(r, "owncheck: banned false unlocks", ClassifyOwnCheck(true, "{\"registered\":true,\"banned\":false}").ToString(), "NotBanned");
            Eq(r, "owncheck: banned true keeps the lock", ClassifyOwnCheck(true, "{\"banned\":true,\"ban_reason\":\"r\"}").ToString(), "Banned");
            Eq(r, "owncheck: a failure keeps the lock", ClassifyOwnCheck(false, "HTTP 500: {}").ToString(), "Retry");
        }

        // ── the allow-list classification ───────────────────────────────────
        private static void Allow(SelfTestResult r)
        {
            string[] allowed =
            {
                Base + "/api/v1/mod-version", Base + "/api/v1/mod-version?probe=1", Base + "/api/v1/health",
                Base + "/api/v1/alerts/active", Base + "/api/v1/release-notes/es", Base + "/api/v1/release-notes/full/en",
                Base + "/api/v1/releases/recent", Base + "/api/v1/i18n/pack/ru", Base + "/api/v1/auth/steam/banned",
                Base + "/api/v1/ban/me", Base + "/api/v1/ban/appeal?limit=20", Base + "/api/v1/mod/check/" + OwnId,
                // B1: the ordinary sign-in from the fallback. B2 (BAN-R17):
                // the caller's own leave and escape calls.
                Base + "/api/v1/auth/steam", Base + "/api/v1/queues/escape", Base + "/api/v1/queue/leave",
                Base + "/api/v1/team/queue/leave", Base + "/api/v1/ovt/queue/leave", Base + "/api/v1/ffa/queue/leave?steam_id=" + OwnId,
                Base + "/api/v1/team/lobby/leave", Base + "/api/v1/ovt/lobby/leave", Base + "/api/v1/spectate/leave",
            };
            foreach (string u in allowed)
                Eq(r, "allow: " + u.Replace(Base, "").Replace(OwnId, "{own}") + " is sent", (AllowReason(u, OwnId) != null).ToString(), "True");
            string[] refused =
            {
                Base + "/api/v1/mod/check/" + OtherId, Base + "/api/v1/players/" + OwnId + "/stats",
                Base + "/api/v1/queue/join", Base + "/api/v1/mail/send", Base + "/api/v1/presence/ping", Base + "/api/v1/ban/meX",
                Base + "/api/v1/release-notes", Base + "/api/v1/ws/chat", "",
                // B2: off the list. The decline keeps the caller searching and
                // adds a pair block; the forfeit decides a match for the
                // opponent. A longer path under an allowed one is not it.
                Base + "/api/v1/queue/decline", Base + "/api/v1/tournaments/7/matches/9/forfeit",
                Base + "/api/v1/auth/steam/session", Base + "/api/v1/queue/leave/all", Base + "/api/v1/team/lobby/join",
            };
            foreach (string u in refused)
                Eq(r, "allow: " + (u.Length == 0 ? "(empty)" : u.Replace(Base, "")).Replace(OwnId, "{own}").Replace(OtherId, "{other}") + " is refused",
                   (AllowReason(u, OwnId) != null).ToString(), "False");
            Eq(r, "allow (control): the own check without a known id is refused", (AllowReason(Base + "/api/v1/mod/check/" + OwnId, "") != null).ToString(), "False");
            Eq(r, "token: stamped on /ban/me", CarriesBanToken(Base + "/api/v1/ban/me").ToString(), "True");
            Eq(r, "token: stamped on /ban/appeal", CarriesBanToken(Base + "/api/v1/ban/appeal?cursor=x").ToString(), "True");
            Eq(r, "token: never on the mint route", CarriesBanToken(Base + "/api/v1/auth/steam/banned").ToString(), "False");
            Eq(r, "token: never on any other route", CarriesBanToken(Base + "/api/v1/mail/inbox").ToString(), "False");
            Eq(r, "logpath: an id in the path is a placeholder", LogPath(Base + "/api/v1/players/" + OwnId + "/stats?season=3"), "/api/v1/players/{n}/stats");
            Eq(r, "logpath: a uuid is a placeholder", LogPath(Base + "/api/v1/series/0f8fad5b-d9cb-469f-a165-70867728950e/state"), "/api/v1/series/{id}/state");
            Eq(r, "logpath (control): a plain path is kept", LogPath(Base + "/api/v1/queue/join"), "/api/v1/queue/join");
        }

        // ── the lock in the fallback (B1, B7) ───────────────────────────────
        private const string Mint404 = "HTTP 404: {\"detail\":\"Not Found\"}";
        private const string Banned409 = "HTTP 409: {\"detail\":\"Banned: made-up reason\"}";
        private const string SessionBody = "{\"session_token\":\"tok-made-up\",\"expires_in\":86400}";

        /// <summary>A lock that the mint at 0 put in the fallback.</summary>
        private static Lock InFallback()
        {
            var k = new Lock();
            k.SignInRefused("made-up reason", 0);
            k.TicketRequested(k.WantsTicket(0), 0);
            k.MintAnswer(false, Mint404, 0);
            k.ExchangeEnded();
            return k;
        }

        private static void LockFallback(SelfTestResult r)
        {
            var k = new Lock();
            Eq(r, "lock: a sign-in 409 locks, and the first ticket is a mint", k.SignInRefused("made-up reason", 0) + " " + k.WantsTicket(0), "Locked Mint");
            k.TicketRequested(TicketPurpose.Mint, 0);
            Eq(r, "lock: one ticket exchange at a time", k.WantsTicket(1).ToString(), "None");
            Eq(r, "lock: a mint 404 enters the fallback", k.MintAnswer(false, Mint404, 1) + " " + k.Mode, "FallbackEntered Fallback");
            k.ExchangeEnded();

            // B1's play: the fallback, every own-status read failing, the
            // ordinary sign-in refused twice with 409, then answered 200.
            var tickets = new List<string>();
            int signIns = 0, ownReads = 0;
            string last = "";
            for (int t = 1; t <= 3600 && k.Locked; t++)
            {
                if (k.PollDue(t, true) == PollKind.OwnCheck) { ownReads++; k.OwnCheckAnswer(false, "HTTP 500: {}", t); }
                var p = k.WantsTicket(t);
                if (p == TicketPurpose.None) continue;
                k.TicketRequested(p, t);
                tickets.Add(t + ":" + p);
                bool refused;
                if (p == TicketPurpose.Mint) k.MintAnswer(false, Mint404, t);
                else if (++signIns < 3) last = k.SignInAnswer(false, Banned409, false, t, out refused).ToString();
                else last = k.SignInAnswer(true, SessionBody, true, t, out refused).ToString();
                k.ExchangeEnded();
            }
            Eq(r, "lock (B1): the fallback signs in at 300 s and every 600 s after, the mint between",
               string.Join(",", tickets), "300:SignIn,600:Mint,900:SignIn,1200:Mint,1500:SignIn");
            Eq(r, "lock (B1): two sign-in 409s keep the lock, the 200 unlocks without a restart",
               last + " " + k.Locked + " " + k.Mode, "Unlocked False None");
            Eq(r, "lock (B1): the own-status reads ran, failing, all the while", (ownReads >= 25).ToString() + " " + (k.PollDue(1600, true) == PollKind.None), "True True");

            // Two hours refused every way: sign-ins answered 409 or failing
            // with no answer at all, mints answered 404 or 503, every third
            // exchange never ending (the in-flight bound frees it).
            var f = InFallback();
            int n = 0, all = 0, lastSignIn = -1, minGap = int.MaxValue, maxGap = 0, firstSignIn = -1;
            for (int t = 1; t <= 7200; t++)
            {
                var p = f.WantsTicket(t);
                if (p == TicketPurpose.None) continue;
                f.TicketRequested(p, t);
                all++;
                if (p == TicketPurpose.SignIn)
                {
                    if (lastSignIn >= 0) { minGap = Math.Min(minGap, t - lastSignIn); maxGap = Math.Max(maxGap, t - lastSignIn); }
                    else firstSignIn = t;
                    lastSignIn = t;
                    if (++n % 2 == 1) f.SignInRefused("made-up reason", t);
                }
                else f.MintAnswer(false, t % 1200 == 0 ? "HTTP 503: {\"detail\":\"ban_session_unavailable\"}" : Mint404, t);
                if (all % 3 != 0) f.ExchangeEnded();
            }
            Eq(r, "lock (B1): two hours refused: one sign-in per 600 s, never two within 300 s, the lock kept",
               n + " sign-ins from " + firstSignIn + ", gaps " + minGap + ".." + maxGap + ", " + all + " tickets, locked " + f.Locked + " " + f.Mode,
               "12 sign-ins from 300, gaps 600..600, 24 tickets, locked True Fallback");

            var m = new Lock();
            m.SignInRefused("r", 0);
            m.TicketRequested(TicketPurpose.Mint, 0);
            Eq(r, "lock: an exchange that never ends holds the next ticket back 120 s, no longer",
               m.WantsTicket(119) + " " + m.WantsTicket(120), "None Mint");
            m.TicketRequested(TicketPurpose.Mint, 120);
            m.MintAnswer(false, "HTTP 429: {\"detail\":\"rate_limited\"}", 121);
            m.ExchangeEnded();
            Eq(r, "lock: a mint asked again waits the mint spacing", m.WantsTicket(179) + " " + m.WantsTicket(180) + " " + m.Mode, "None Mint Minting");
            m.TicketRequested(TicketPurpose.Mint, 180);
            Eq(r, "lock: a session of 600 s", m.MintAnswer(true, "{\"ban_token\":\"tok-made-up\",\"expires_in\":600}", 181).ToString(), "SessionEstablished");
            m.ExchangeEnded();
            Eq(r, "lock: the session is renewed 120 s before its end, by a mint, never a sign-in",
               m.WantsTicket(660) + " " + m.WantsTicket(661) + " " + m.WantsTicket(5000), "None Mint Mint");
            Eq(r, "lock: the session polls /ban/me; the fallback the own check", m.PollDue(250, true) + " " + InFallback().PollDue(1, true), "BanMe OwnCheck");
            Eq(r, "lock (control): no own id, no own check", InFallback().PollDue(1, false).ToString(), "None");
            Eq(r, "lock (control): unlocked, no ticket and no poll", new Lock().WantsTicket(0) + " " + new Lock().PollDue(1000, true), "None None");
            var u = InFallback();
            Eq(r, "lock: a mint 409 not_banned in the fallback unlocks", u.MintAnswer(false, "HTTP 409: {\"detail\":\"not_banned\"}", 5).ToString(), "Unlocked");
        }

        // ── what the band says of the end (B4) ──────────────────────────────
        private static void LockEnd(SelfTestResult r)
        {
            Eq(r, "end: before any answer the band says asking", ShowEnd(false, new EndView()).ToString(), "Asking");
            var k = new Lock();
            k.SignInRefused("r", 0);
            k.TicketRequested(TicketPurpose.Mint, 0);
            k.MintAnswer(true, "{\"ban_token\":\"tok-made-up\",\"expires_in\":3600,\"ban_seconds_left\":86400}", 1);
            Eq(r, "end: a timed answer shows the time left", ShowEnd(k.Answered, k.End) + " " + Show(k.SecondsLeftAt(61)), "Timed 86340");
            k.BanMeAnswer(true, "{\"banned\":true,\"reason\":\"r\"}", 70);
            Eq(r, "end (B4): a timed answer then one without the key reads not known, never Permanent",
               ShowEnd(k.Answered, k.End) + " " + Show(k.SecondsLeftAt(70)), "Unknown null");
            k.BanMeAnswer(true, "{\"banned\":true,\"ban_seconds_left\":null}", 80);
            Eq(r, "end: the key null reads not known (every ban ends)", ShowEnd(k.Answered, k.End).ToString(), "Unknown");
            k.BanMeAnswer(true, "{\"banned\":true,\"ban_seconds_left\":500}", 90);
            Eq(r, "end: the key back with a value is timed again", ShowEnd(k.Answered, k.End) + " " + Show(k.SecondsLeftAt(90)), "Timed 500");
            var f = InFallback();
            f.OwnCheckAnswer(true, "{\"registered\":true,\"banned\":true,\"ban_seconds_left\":3600}", 1);
            string first = ShowEnd(f.Answered, f.End).ToString();
            f.OwnCheckAnswer(true, "{\"registered\":true,\"banned\":true}", 2);
            Eq(r, "end (B4): the fallback's timed answer then a keyless one", first + " then " + ShowEnd(f.Answered, f.End), "Timed then Unknown");
            Eq(r, "end: an answer with no end key at all reads not known", ShowEnd(true, EndView.Of(ParseBanMe("{\"banned\":true}"))) + " " + ShowEnd(true, EndView.Of(null)), "Unknown Unknown");
        }

        // ── the shared /mod/check book (A5, BAN-R19) ─────────────────────────
        private static void Book(SelfTestResult r)
        {
            var book = new ModCheckBook();
            var got = new List<string>();
            long s1, s2, s3;
            bool b1 = book.Join(OtherId, 0, null, a => got.Add("sweep " + a.SaysBanned), out s1);
            bool b2 = book.Join(OtherId, 1, null, a => got.Add("opponent " + a.SaysBanned), out s2);
            bool b3 = book.Join(OtherId, 2, null, a => got.Add("admin " + a.SaysBanned), out s3);
            Eq(r, "book (A5): the sweep, the opponent check and the length step share one request",
               b1 + " " + b2 + " " + b3 + " same=" + (s1 == s2 && s2 == s3) + " inflight=" + book.InFlight(OtherId, 3), "True False False same=True inflight=True");
            var ans = ModCheckAnswer.Of(OtherId, true, "{\"banned\":true}", 0, 4);
            foreach (var w in book.Land(OtherId, s1, ans)) w(ans);
            Eq(r, "book (A5): each asker gets the one answer, once", string.Join(",", got), "sweep True,opponent True,admin True");
            Eq(r, "book: landed, nothing in flight; a second landing of it is dropped", book.InFlight(OtherId, 5) + " " + book.Land(OtherId, s1, ans).Count, "False 0");

            var b = new ModCheckBook();
            long old, cur;
            b.Join(OtherId, 0, null, null, out old);
            Eq(r, "book (A2): a request holds the slot until ModCheckSlotExpirySeconds have passed, then it is superseded",
               b.Join(OtherId, ModCheckSlotExpirySeconds - 1, null, null, out cur) + " " + b.Join(OtherId, ModCheckSlotExpirySeconds, null, null, out cur) + " new=" + (cur != old),
               "False True new=True");
            Eq(r, "book: the superseded request's late answer is dropped",
               b.Land(OtherId, old, ModCheckAnswer.Of(OtherId, true, "{\"banned\":true}", 0, ModCheckSlotExpirySeconds + 1)).Count + " " + b.RemembersBanned(OtherId, ModCheckSlotExpirySeconds + 2), "0 False");

            // A1 (HIGH 1): a waiter belongs to the request it joined. Request
            // 1 never lands (its host went without telling the book); a join
            // after the slot's expiry sends request 2; request 2's answer
            // goes to its own waiter only, and request 1's late answer to no
            // one.
            var one = new ModCheckBook();
            var called = new List<string>();
            long q1, q2;
            bool sent1 = one.Join(OtherId, 0, null, a => called.Add("first"), out q1);
            double t2 = ModCheckSlotExpirySeconds + 1;
            bool sent2 = one.Join(OtherId, t2, null, a => called.Add("second"), out q2);
            var ans2 = ModCheckAnswer.Of(OtherId, true, BannedBody, t2, t2 + 1);
            foreach (var w in one.Land(OtherId, q2, ans2)) w(ans2);
            int late = one.Land(OtherId, q1, ModCheckAnswer.Of(OtherId, true, BannedBody, 0, t2 + 2)).Count;
            Eq(r, "book (A1): a waiter is called only with the answer of the request it joined",
               sent1 + " " + sent2 + " called=" + string.Join(",", called) + " late=" + late, "True True called=second late=0");

            // A2 (MEDIUM 3), the round's case: three replication-pending
            // answers of 19 s, each retried after the read gate's own delay;
            // the request still lives at 61 s, so a second asker joins it.
            var rg = new ReadGateRules();
            var att = new ReadGateRules.Attempts();
            double life = 0;
            for (int i = 0; i < 3; i++)
            {
                life += 19;
                var v = rg.OnRefusal(503, "{\"detail\":\"session_replication_pending\"}", null, att);
                if (v.Next != ReadGateRules.Next.DelayRetry) { life = -1; break; }
                life += v.Delay;
            }
            var two = new ModCheckBook();
            long r1, r2;
            two.Join(OtherId, 0, null, null, out r1);
            bool second = two.Join(OtherId, 61, null, null, out r2);
            Eq(r, "book (A2): a second asker at 61 s joins the request that still lives; no second request is sent",
               "fourth send due at " + life + " s; second asker sends " + second, "fourth send due at 64 s; second asker sends False");

            // A2: the longest life a request can have, counted from the read
            // gate's own retry rules: every answer is a refusal that still
            // earns a retry, until none does.
            var gate = new ReadGateRules();
            var tries = new ReadGateRules.Attempts();
            string[][] refusals =
            {
                new[] { "401", "{\"detail\":\"read_credential_required\"}" },
                new[] { "503", "{\"detail\":\"session_replication_pending\"}" },
                new[] { "503", "{\"detail\":\"read_gate_unavailable\"}" },
            };
            int sends = 1;
            double waits = 0;
            for (bool retried = true; retried && sends < 100; )
            {
                retried = false;
                foreach (var f in refusals)
                {
                    var v = gate.OnRefusal(long.Parse(f[0]), f[1], null, tries);
                    if (v.Next == ReadGateRules.Next.Deliver) continue;
                    sends++;
                    if (v.Next == ReadGateRules.Next.DelayRetry) waits += v.Delay;
                    retried = true;
                    break;
                }
            }
            double longest = ModCheckLongestLifeSeconds(sends, waits);
            Eq(r, "book (A2): the longest life of a request, from the read gate's retry rules",
               "sends=" + sends + " waits=" + waits.ToString(System.Globalization.CultureInfo.InvariantCulture)
               + " life=" + longest.ToString(System.Globalization.CultureInfo.InvariantCulture),
               "sends=7 waits=20 life=303.5");
            Eq(r, "book (A2): the slot's expiry is longer than that life", (ModCheckSlotExpirySeconds > longest).ToString(), "True");

            // A2: the host's end. Its request ends without an answer; a new
            // ask sends a new request, and no old waiter is ever called.
            var hostA = new object();
            var hostB = new object();
            var hb = new ModCheckBook();
            var heard = new List<string>();
            long h1, h2;
            bool hs1 = hb.Join(OtherId, 0, hostA, a => heard.Add("old"), out h1);
            hb.HostEnded(hostA);
            bool hs2 = hb.Join(OtherId, 1, hostB, a => heard.Add("new"), out h2);
            var hans = ModCheckAnswer.Of(OtherId, true, BannedBody, 1, 2);
            foreach (var w in hb.Land(OtherId, h2, hans)) w(hans);
            int hlate = hb.Land(OtherId, h1, ModCheckAnswer.Of(OtherId, true, BannedBody, 0, 3)).Count;
            Eq(r, "book (A2): after the host's end a new ask sends a new request; no old waiter is called",
               hs1 + " " + hs2 + " called=" + string.Join(",", heard) + " late=" + hlate, "True True called=new late=0");
            var hc = new ModCheckBook();
            hc.Join(OtherId, 0, hostA, null, out h1);
            hc.HostEnded(hostB);
            Eq(r, "book (A2, control): the end of another host leaves the request in flight", hc.InFlight(OtherId, 1).ToString(), "True");
            var ab = new ModCheckBook();
            long a1, a2;
            ab.Join(OtherId, 0, null, null, out a1);
            ab.Abandon(OtherId, a1 + 1);
            string kept = ab.InFlight(OtherId, 1).ToString();
            ab.Abandon(OtherId, a1);
            Eq(r, "book (A2): a request that could not start frees its slot; another seq frees nothing",
               kept + " " + ab.InFlight(OtherId, 2) + " " + ab.Join(OtherId, 3, null, null, out a2), "True False True");

            long q;
            var c = new ModCheckBook();
            c.Join(OtherId, 100, null, null, out q);
            c.Land(OtherId, q, ModCheckAnswer.Of(OtherId, true, "{\"banned\":false}", 100, 101));
            Eq(r, "book (A3): not banned is remembered for 300 s from the ask", c.RemembersNotBanned(OtherId, 399) + " " + c.RemembersNotBanned(OtherId, 400), "True False");
            c.Join(OtherId, 500, null, null, out q);
            c.Land(OtherId, q, ModCheckAnswer.Of(OtherId, true, "{\"banned\":true,\"ban_seconds_left\":100}", 500, 501));
            Eq(r, "book (A3): banned is remembered no longer than its ban_seconds_left", c.RemembersBanned(OtherId, 599) + " " + c.RemembersBanned(OtherId, 600), "True False");
            c.Join(OtherId, 700, null, null, out q);
            c.Land(OtherId, q, ModCheckAnswer.Of(OtherId, false, "request timed out", 700, 720));
            Eq(r, "book: a failed request counts for 300 s from its landing", c.FailedRecently(OtherId, 1019) + " " + c.FailedRecently(OtherId, 1020), "True False");
            c.Join(OtherId, 1100, null, null, out q);
            c.Land(OtherId, q, ModCheckAnswer.Of(OtherId, true, "<html>502</html>", 1100, 1101));
            Eq(r, "book: an unreadable 200 counts as a failure", c.FailedRecently(OtherId, 1102).ToString(), "True");
            long z;
            Eq(r, "book (control): an empty id is never sent", new ModCheckBook().Join("", 0, null, null, out z).ToString(), "False");
        }

        // ── one stay in one room (A2) ───────────────────────────────────────
        /// <summary>A stay begun by this client's own join, as Plugin's
        /// OnJoinedRoom begins one.</summary>
        private static SweepStay Joined(long id, double at, bool gameOverNow = false)
        {
            return new SweepStay(id, at, gameOverNow, true, false);
        }

        private static void Stay(SelfTestResult r)
        {
            string ban = "{\"banned\":true}";
            var st = Joined(1, 100);
            Eq(r, "stay (A2): an answer asked before the stay began is not taken", st.Land(ModCheckAnswer.Of(OtherId, true, ban, 99, 101)).ToString(), "False");
            Eq(r, "stay (A2): an answer asked during the stay is taken", st.Land(ModCheckAnswer.Of(OtherId, true, ban, 100, 101)).ToString(), "True");
            st.End();
            st.End();
            Eq(r, "stay (A2): ended twice is ended once; an ended stay takes no answer",
               st.Ended + " " + st.Land(ModCheckAnswer.Of(OtherId, true, ban, 102, 103)), "True False");
            var s2 = Joined(2, 0);
            Eq(r, "stay (A7): an unreadable or failed answer is not taken",
               s2.Land(ModCheckAnswer.Of(OtherId, true, "<html>", 1, 2)) + " " + s2.Land(ModCheckAnswer.Of(OtherId, false, "HTTP 500: {}", 1, 2)), "False False");
            var g = Joined(3, 0, true);
            g.ObserveGameOver(true, 5);
            string before = g.GameOverSeen + " " + (double.IsNegativeInfinity(g.GameOverAt) ? "none" : ((long)g.GameOverAt).ToString());
            g.ObserveGameOver(false, 6);
            g.ObserveGameOver(true, 7);
            Eq(r, "stay: a game over from before the stay is not this stay's; the flag's rise is",
               before + " " + g.GameOverSeen + " " + (long)g.GameOverAt, "False none True 7");
            var sc = Joined(4, 0);
            string seen = sc.SceneSeen.ToString();
            sc.ObserveScene(false);
            seen += " " + sc.SceneSeen;
            sc.ObserveScene(true);
            sc.ObserveScene(false);
            Eq(r, "stay (B4): the game scene once seen loaded in the stay stays seen", seen + " " + sc.SceneSeen, "False False True");
            var how = new SweepStay(5, 0, false, false, true);
            Eq(r, "stay (B4, B5): how the stay began is kept as given",
               how.BeganByJoin + " " + how.BeganReturning + " " + Joined(6, 0).BeganByJoin + " " + Joined(6, 0).BeganReturning, "False True True False");
        }

        // ── the stay's keeping on every poll (A4's begin step) ──────────────
        private static void Keep(SelfTestResult r)
        {
            Eq(r, "keep: out of a room the stay ends", KeepStay(false, true, true, false, true).ToString(), "End");
            Eq(r, "keep: in a room with no room object the stay ends", KeepStay(true, false, true, false, true).ToString(), "End");
            Eq(r, "keep: a room and no stay on: a stay begins", KeepStay(true, true, false, false, false).ToString(), "Begin");
            Eq(r, "keep: a room and an ended stay: a stay begins", KeepStay(true, true, true, true, true).ToString(), "Begin");
            Eq(r, "keep: another room object than the stay's: a stay begins", KeepStay(true, true, true, false, false).ToString(), "Begin");
            Eq(r, "keep (control): the stay's own room object: the stay is kept, no second begin", KeepStay(true, true, true, false, true).ToString(), "Keep");
            int keep = 0, end = 0;
            for (int bits = 0; bits < 32; bits++)
            {
                var k = KeepStay((bits & 1) != 0, (bits & 2) != 0, (bits & 4) != 0, (bits & 8) != 0, (bits & 16) != 0);
                if (k == StayKeep.Keep) keep++;
                if (k == StayKeep.End) end++;
            }
            Eq(r, "keep: of all 32 readings one keeps, and every reading out of a room or without a room object ends",
               keep + " keep, " + end + " end", "1 keep, 24 end");
        }

        // ── the opponent check's leave (A4) ─────────────────────────────────
        private static void Opponent(SelfTestResult r)
        {
            // Stay 7 began at 100; the check asked at 110 and its own request
            // landed at 111 with a banned answer.
            var mine = ModCheckAnswer.Of(OtherId, true, BannedBody, 110, 111);
            Eq(r, "opponent (A4): the stay on at the landing is the stay that asked: leave and notice run",
               OpponentCheckActs(7, 100, 7, mine, true, 111).ToString(), "True");
            Eq(r, "opponent (A4): another stay is on at the landing: nothing runs",
               OpponentCheckActs(7, 100, 8, mine, true, 111).ToString(), "False");
            Eq(r, "opponent (A4): no stay is on at the landing: nothing runs",
               OpponentCheckActs(7, 100, 0, mine, true, 111).ToString(), "False");
            Eq(r, "opponent (A4): an ask made with no stay on never leaves",
               OpponentCheckActs(0, double.PositiveInfinity, 0, mine, true, 111) + " "
               + OpponentCheckActs(0, double.PositiveInfinity, 7, mine, true, 111), "False False");
            // A3: the sweep of the stay before sent the request at 90; stay 7
            // began at 100 and its check joined that request, which landed at
            // 111. The control: the same answer where stay 7 began at 90.
            var shared = ModCheckAnswer.Of(OtherId, true, BannedBody, 90, 111);
            Eq(r, "opponent (A3): a shared request sent before the asking stay began moves nothing",
               OpponentCheckActs(7, 100, 7, shared, true, 111) + " " + OpponentCheckActs(7, 90, 7, shared, true, 111), "False True");
            Eq(r, "opponent (K1): an answer asked more than FreshSeconds before its landing moves nothing",
               OpponentCheckActs(7, 100, 7, mine, true, 110 + FreshSeconds) + " "
               + OpponentCheckActs(7, 100, 7, mine, true, 110 + FreshSeconds + 1), "True False");
            var shortBan = ModCheckAnswer.Of(OtherId, true, "{\"banned\":true,\"ban_seconds_left\":5}", 110, 111);
            Eq(r, "opponent (K1): a short ban's answer moves the seat only inside its ban_seconds_left",
               OpponentCheckActs(7, 100, 7, shortBan, true, 115) + " " + OpponentCheckActs(7, 100, 7, shortBan, true, 116), "True False");
            Eq(r, "opponent (K1): an opponent who has left the room moves nothing",
               OpponentCheckActs(7, 100, 7, mine, false, 111) + " " + OpponentCheckActs(7, 100, 7, mine, true, 111), "False True");
        }

        // ── the room's kind and its published game state (B4, B5) ───────────
        private static void Room(SelfTestResult r)
        {
            Eq(r, "kind: the team hold's pin for the room is a team room, whatever else is read",
               RoomKindOf(true, false, false, 2) + " " + RoomKindOf(true, false, true, 0), "Team Team");
            Eq(r, "kind: the cr_ff marker is a team room", RoomKindOf(false, true, false, 0) + " " + RoomKindOf(false, true, false, 2), "Team Team");
            Eq(r, "kind: the game's own count of 2 with no team signal is a 1v1 kind or a casual room", RoomKindOf(false, false, false, 2).ToString(), "Duel");
            Eq(r, "kind: a team_ or ovt_ name with no pin and no marker is not told apart",
               RoomKindOf(false, false, true, 2) + " " + RoomKindOf(false, false, true, 4), "Unknown Unknown");
            Eq(r, "kind: no game scene (count 0), a count of 3 or 4, an FFA size: not told apart",
               RoomKindOf(false, false, false, 0) + " " + RoomKindOf(false, false, false, 3) + " " + RoomKindOf(false, false, false, 4) + " " + RoomKindOf(false, false, false, 6),
               "Unknown Unknown Unknown Unknown");
            Eq(r, "cr_tgid: properties that cannot be read", ReadRoomGame(false, false, null) + " " + ReadRoomGame(false, true, "g1:s"), "Unreadable Unreadable");
            Eq(r, "cr_tgid: absent is no game published", ReadRoomGame(true, false, null).ToString(), "None");
            Eq(r, "cr_tgid: {G}:s is a started game, {G}:g one that is over",
               ReadRoomGame(true, true, "0f8fad5b-d9cb-469f-a165-70867728950e:s") + " " + ReadRoomGame(true, true, "0f8fad5b-d9cb-469f-a165-70867728950e:g"), "Started Over");
            Eq(r, "cr_tgid: any other value or type cannot be read",
               ReadRoomGame(true, true, "g1:x") + " " + ReadRoomGame(true, true, "s") + " " + ReadRoomGame(true, true, "") + " "
               + ReadRoomGame(true, true, 42) + " " + ReadRoomGame(true, true, null),
               "Unreadable Unreadable Unreadable Unreadable Unreadable");
        }

        // ── the free moment (B3-B5, BAN-R18; tools/ban_sweep/FREE-NOW.md) ───
        private static readonly BanRoomKind[] AllKinds = { BanRoomKind.Unknown, BanRoomKind.Duel, BanRoomKind.Team, (BanRoomKind)99 };
        private static readonly RoomGame[] AllGames = { RoomGame.Unreadable, RoomGame.None, RoomGame.Started, RoomGame.Over };

        private static void Free(SelfTestResult r)
        {
            var joined = Joined(1, 0);
            var polled = new SweepStay(2, 0, false, false, false);
            var back = new SweepStay(3, 0, false, true, true);
            var stays = new[] { joined, polled, back, null };

            // Row 1: a spectator.
            int spectatorFree = 0, all = 0;
            foreach (var kind in AllKinds)
                foreach (var game in AllGames)
                    foreach (var s in stays)
                        for (int bits = 0; bits < 32; bits++)
                        {
                            all++;
                            if (FreeNow(true, (bits & 1) != 0, (bits & 2) != 0, kind, game, (bits & 4) != 0, (bits & 8) != 0, (bits & 16) != 0, s, 0) == FreeVerdict.Free)
                                spectatorFree++;
                        }
            Eq(r, "free (row 1): a spectator is free in every state", spectatorFree + "/" + all, "2048/2048");

            // Rows 2 and 3: an FFA room, a tournament match.
            Eq(r, "free (rows 2, 3): an FFA room, a tournament match: never, the own pick too",
               FreeNow(false, true, false, BanRoomKind.Duel, RoomGame.None, false, true, true, joined, 0) + " "
               + FreeNow(false, false, true, BanRoomKind.Duel, RoomGame.None, false, true, true, joined, 0) + " "
               + FreeNow(false, false, true, BanRoomKind.Team, RoomGame.None, false, false, false, joined, 0), "Never Never Never");

            // Row 4: a 1v1 kind or a casual room, the own opening pick, no
            // game over seen in the stay. Row 6: any other state there.
            Eq(r, "free (row 4): a 1v1 kind or a casual room, the own opening pick: free",
               FreeNow(false, false, false, BanRoomKind.Duel, RoomGame.None, false, true, true, joined, 5).ToString(), "Free");
            Eq(r, "free (row 6): a 1v1 kind or a casual room without the own pick: wait, the game scene loaded or not",
               FreeNow(false, false, false, BanRoomKind.Duel, RoomGame.None, false, true, false, joined, 5) + " "
               + FreeNow(false, false, false, BanRoomKind.Duel, RoomGame.None, false, false, false, joined, 5), "Wait Wait");
            // Row 10: a game running.
            Eq(r, "free (row 10): a game running waits, through an own pick inside it",
               FreeNow(false, false, false, BanRoomKind.Duel, RoomGame.None, true, true, true, joined, 5) + " "
               + FreeNow(false, false, false, BanRoomKind.Team, RoomGame.None, true, false, false, joined, 5), "Wait Wait");

            // Row 8: a team 2v2 or 1v2 room with no game yet. Row 7 (B3):
            // its own opening pick. Row 9: any other state there.
            Eq(r, "free (row 8): a team 2v2 or 1v2 room with no game yet: free",
               FreeNow(false, false, false, BanRoomKind.Team, RoomGame.None, false, false, false, joined, 5).ToString(), "Free");
            Eq(r, "free (row 7, B3): a team 2v2 or 1v2 room's own opening pick of the first game: wait",
               FreeNow(false, false, false, BanRoomKind.Team, RoomGame.None, false, true, true, joined, 5) + " "
               + FreeNow(false, false, false, BanRoomKind.Team, RoomGame.Started, false, true, true, joined, 5), "Wait Wait");
            var sceneOnce = Joined(4, 0);
            sceneOnce.ObserveScene(true);
            Eq(r, "free (row 9): a team room with the game scene loaded now, or once in the stay: wait",
               FreeNow(false, false, false, BanRoomKind.Team, RoomGame.None, false, true, false, joined, 5) + " "
               + FreeNow(false, false, false, BanRoomKind.Team, RoomGame.None, false, false, false, sceneOnce, 5), "Wait Wait");

            var over = Joined(5, 0);
            over.ObserveGameOver(true, 100);
            // Row 5: the next game's own pick in a 1v1 kind or a casual room.
            Eq(r, "free (row 5): after a game over, a 1v1 kind's own pick is free from 3 s on",
               FreeNow(false, false, false, BanRoomKind.Duel, RoomGame.None, false, true, true, over, 102.9) + " "
               + FreeNow(false, false, false, BanRoomKind.Duel, RoomGame.None, false, true, true, over, 103), "Wait Free");
            Eq(r, "free (row 6): after a game over, without the own pick it waits however long",
               FreeNow(false, false, false, BanRoomKind.Duel, RoomGame.None, false, true, false, over, 1000) + " "
               + FreeNow(false, false, false, BanRoomKind.Duel, RoomGame.None, false, false, false, over, 1000), "Wait Wait");
            // Row 7 (B3): the own pick of every next game in a team room.
            Eq(r, "free (row 7, B3): after a game over, a team room's own pick of every next game: wait",
               FreeNow(false, false, false, BanRoomKind.Team, RoomGame.None, false, true, true, over, 103) + " "
               + FreeNow(false, false, false, BanRoomKind.Team, RoomGame.Over, false, true, true, over, 1000) + " "
               + FreeNow(false, false, false, BanRoomKind.Team, RoomGame.Started, false, true, true, over, 1000), "Wait Wait Wait");
            Eq(r, "free (row 9): after a game over a team room is never 'no game yet'",
               FreeNow(false, false, false, BanRoomKind.Team, RoomGame.None, false, false, false, over, 1000).ToString(), "Wait");

            // B4, B5: every case the table does not show free waits.
            Eq(r, "free (B5): a kind that cannot be told apart waits, in the states free for a known kind",
               FreeNow(false, false, false, BanRoomKind.Unknown, RoomGame.None, false, true, true, joined, 5) + " "
               + FreeNow(false, false, false, BanRoomKind.Unknown, RoomGame.None, false, false, false, joined, 5), "Wait Wait");
            Eq(r, "free (B5): a kind added later falls into Wait",
               FreeNow(false, false, false, (BanRoomKind)99, RoomGame.None, false, true, true, joined, 5) + " "
               + FreeNow(false, false, false, (BanRoomKind)99, RoomGame.None, false, false, false, joined, 5), "Wait Wait");
            Eq(r, "free (B4): cr_tgid that cannot be read waits",
               FreeNow(false, false, false, BanRoomKind.Team, RoomGame.Unreadable, false, false, false, joined, 5) + " "
               + FreeNow(false, false, false, BanRoomKind.Duel, RoomGame.Unreadable, false, true, true, joined, 5), "Wait Wait");
            Eq(r, "free (B4): cr_tgid showing a started game is never free for a fighter",
               FreeNow(false, false, false, BanRoomKind.Team, RoomGame.Started, false, false, false, joined, 5) + " "
               + FreeNow(false, false, false, BanRoomKind.Duel, RoomGame.Started, false, true, true, joined, 5), "Wait Wait");
            Eq(r, "free (B4): cr_tgid showing a game that is over waits",
               FreeNow(false, false, false, BanRoomKind.Team, RoomGame.Over, false, false, false, joined, 5) + " "
               + FreeNow(false, false, false, BanRoomKind.Duel, RoomGame.Over, false, true, true, joined, 5), "Wait Wait");
            Eq(r, "free (B4): a seat that came back into a held game waits, its scene not loaded and no game over seen",
               FreeNow(false, false, false, BanRoomKind.Team, RoomGame.None, false, false, false, back, 5) + " "
               + FreeNow(false, false, false, BanRoomKind.Team, RoomGame.Started, false, false, false, back, 5) + " "
               + FreeNow(false, false, false, BanRoomKind.Duel, RoomGame.None, false, true, true, back, 5), "Wait Wait Wait");
            Eq(r, "free (B5): a stay the poll found without a join waits",
               FreeNow(false, false, false, BanRoomKind.Team, RoomGame.None, false, false, false, polled, 5) + " "
               + FreeNow(false, false, false, BanRoomKind.Duel, RoomGame.None, false, true, true, polled, 5), "Wait Wait");
            Eq(r, "free (B5): no stay waits",
               FreeNow(false, false, false, BanRoomKind.Team, RoomGame.None, false, false, false, null, 5) + " "
               + FreeNow(false, false, false, BanRoomKind.Duel, RoomGame.None, false, true, true, null, 5), "Wait Wait");

            // The whole table for a fighter: Free on rows 4, 5 and 8 only. A
            // Free anywhere else adds 1000.
            int free = 0, cases = 0;
            var stayKinds = new[] { joined, polled, back, over, sceneOnce, null };
            foreach (var kind in AllKinds)
                foreach (var game in AllGames)
                    foreach (var s in stayKinds)
                        for (int bits = 0; bits < 32; bits++)
                        {
                            bool ffa = (bits & 1) != 0, tourn = (bits & 2) != 0, running = (bits & 4) != 0, scene = (bits & 8) != 0, pick = (bits & 16) != 0;
                            cases++;
                            var v = FreeNow(false, ffa, tourn, kind, game, running, scene, pick, s, 1000);
                            bool rows45 = !ffa && !tourn && kind == BanRoomKind.Duel && game == RoomGame.None && !running && pick
                                          && (s == joined || s == sceneOnce || s == over);
                            bool row8 = !ffa && !tourn && kind == BanRoomKind.Team && game == RoomGame.None && !running && !scene && !pick && s == joined;
                            if (v == FreeVerdict.Free) { free++; if (!rows45 && !row8) free += 1000; }
                        }
            Eq(r, "free (B5): a fighter is free only on rows 4, 5 and 8", free + " of " + cases, "7 of 3072");
        }

        // ── the sweep (A3, A4, A6, A7) ──────────────────────────────────────
        private const string BannedBody = "{\"registered\":true,\"banned\":true,\"ban_reason\":\"made-up reason\"}";
        private const string NotBannedBody = "{\"registered\":true,\"banned\":false}";

        /// <summary>The asks of `plan`, made as GameStateWatcher makes them
        /// (the book counts the sweep's ask, one shared request), each landed
        /// with `body` (null: the request failed). Returns the requests
        /// sent.</summary>
        private static int AskAndLand(SweepStay stay, ModCheckBook book, SweepPlan plan, double now, string body, double delay = 1)
        {
            int sent = 0;
            foreach (string id in plan.Ask)
            {
                book.NoteSweepAsk(id, now);
                long seq;
                if (!book.Join(id, now, null, null, out seq)) continue;
                sent++;
                var a = ModCheckAnswer.Of(id, body != null, body ?? "request timed out", now, now + delay);
                book.Land(id, seq, a);
                stay.Land(a);
            }
            return sent;
        }

        private static string Who(string id) => id == null ? "none" : id.Replace(OtherId, "{other}");

        private static void Sweep(SelfTestResult r)
        {
            string[] room = { OtherId, OwnId, "photon_12", "" };

            var book = new ModCheckBook();
            var st = Joined(1, 0);
            var p = PlanSweep(st, book, room, OwnId, FreeVerdict.Free, 0);
            Eq(r, "sweep: first sight asks once; the own id and ids that are not Steam ids never", string.Join(",", p.Ask).Replace(OtherId, "{other}") + " leave=" + Who(p.LeaveFor), "{other} leave=none");
            book.NoteSweepAsk(OtherId, 0);
            long seq;
            book.Join(OtherId, 0, null, null, out seq);
            Eq(r, "sweep (A7): one request in flight per actor", PlanSweep(st, book, room, OwnId, FreeVerdict.Free, 2).Ask.Count.ToString(), "0");
            var a = ModCheckAnswer.Of(OtherId, true, BannedBody, 0, 3);
            book.Land(OtherId, seq, a);
            st.Land(a);
            Eq(r, "sweep (A3): a fresh banned answer of the stay leaves at a free moment", Who(PlanSweep(st, book, room, OwnId, FreeVerdict.Free, 4).LeaveFor), "{other}");

            // A new stay with the banned answer only remembered: it never
            // leaves on it; it asks anew. Then the deferral (A4).
            var s2 = Joined(2, 10);
            p = PlanSweep(s2, book, room, OwnId, FreeVerdict.Free, 10);
            Eq(r, "sweep (A3): a remembered banned answer never leaves; it is asked anew 30 s after the last ask",
               Who(p.LeaveFor) + " ask=" + p.Ask.Count + " then " + PlanSweep(s2, book, room, OwnId, FreeVerdict.Wait, 30).Ask.Count, "none ask=0 then 1");
            p = PlanSweep(s2, book, room, OwnId, FreeVerdict.Wait, 30);
            AskAndLand(s2, book, p, 30, BannedBody);
            p = PlanSweep(s2, book, room, OwnId, FreeVerdict.Wait, 32);
            Eq(r, "sweep (A4): not free: stay, defer, and show the one notice", Who(p.LeaveFor) + " " + p.Notice + " deferred=" + s2.DeferredCount, "none Wait deferred=1");
            p = PlanSweep(s2, book, room, OwnId, FreeVerdict.Wait, 34);
            Eq(r, "sweep (A4): the notice shows once per stay", p.Notice + " ask=" + p.Ask.Count, "None ask=0");
            Eq(r, "sweep (A4): a deferred actor is not asked while it is not free", PlanSweep(s2, book, room, OwnId, FreeVerdict.Wait, 64).Ask.Count.ToString(), "0");
            p = PlanSweep(s2, book, room, OwnId, FreeVerdict.Free, 70);
            Eq(r, "sweep (A4): at the first free moment an answer over 30 s old never leaves; it is asked again", Who(p.LeaveFor) + " ask=" + p.Ask.Count, "none ask=1");
            AskAndLand(s2, book, p, 70, BannedBody);
            Eq(r, "sweep (A4): and the fresh answer leaves", Who(PlanSweep(s2, book, room, OwnId, FreeVerdict.Free, 72).LeaveFor), "{other}");

            // A banned answer that lands late never leaves (A7).
            var s3 = Joined(3, 0);
            var b3 = new ModCheckBook();
            AskAndLand(s3, b3, PlanSweep(s3, b3, room, OwnId, FreeVerdict.Free, 0), 0, BannedBody, 40);
            p = PlanSweep(s3, b3, room, OwnId, FreeVerdict.Free, 41);
            Eq(r, "sweep (A7): a banned answer that lands 40 s after its ask never leaves; it is asked again", Who(p.LeaveFor) + " ask=" + p.Ask.Count, "none ask=1");

            // An FFA or tournament room: the other notice, never a leave, no asks.
            var s4 = Joined(4, 100);
            var b4 = new ModCheckBook();
            AskAndLand(s4, b4, PlanSweep(s4, b4, room, OwnId, FreeVerdict.Never, 100), 100, BannedBody);
            p = PlanSweep(s4, b4, room, OwnId, FreeVerdict.Never, 102);
            string never = Who(p.LeaveFor) + " " + p.Notice;
            int leaves = 0, asks = 0;
            for (int t = 104; t < 1000; t += 2)
            {
                var pl = PlanSweep(s4, b4, room, OwnId, FreeVerdict.Never, t);
                if (pl.LeaveFor != null) leaves++;
                asks += AskAndLand(s4, b4, pl, t, BannedBody);
            }
            Eq(r, "sweep (A4): a room never free shows the other notice, never leaves, asks nothing more", never + " " + leaves + " " + asks, "none Never 0 0");

            // A spectator (A6).
            var s5 = Joined(5, 0);
            var b5 = new ModCheckBook();
            AskAndLand(s5, b5, PlanSweep(s5, b5, room, OwnId, FreeNow(true, false, false, BanRoomKind.Unknown, RoomGame.Unreadable, true, true, false, s5, 0), 0), 0, BannedBody);
            Eq(r, "sweep (A6): a spectator leaves on a fresh banned answer while the game runs",
               Who(PlanSweep(s5, b5, room, OwnId, FreeNow(true, false, false, BanRoomKind.Unknown, RoomGame.Unreadable, true, true, false, s5, 2), 2).LeaveFor), "{other}");

            // An actor who has gone; a not-banned answer at the free moment.
            var s6 = Joined(6, 0);
            var b6 = new ModCheckBook();
            AskAndLand(s6, b6, PlanSweep(s6, b6, room, OwnId, FreeVerdict.Wait, 0), 0, BannedBody);
            PlanSweep(s6, b6, room, OwnId, FreeVerdict.Wait, 2);
            p = PlanSweep(s6, b6, new[] { OwnId }, OwnId, FreeVerdict.Free, 4);
            Eq(r, "sweep (A3): an actor who has gone causes no leave and is no longer deferred", Who(p.LeaveFor) + " deferred=" + s6.DeferredCount, "none deferred=0");
            var s7 = Joined(7, 0);
            var b7 = new ModCheckBook();
            AskAndLand(s7, b7, PlanSweep(s7, b7, room, OwnId, FreeVerdict.Wait, 0), 0, BannedBody);
            PlanSweep(s7, b7, room, OwnId, FreeVerdict.Wait, 2);
            AskAndLand(s7, b7, PlanSweep(s7, b7, room, OwnId, FreeVerdict.Free, 40), 40, NotBannedBody);
            p = PlanSweep(s7, b7, room, OwnId, FreeVerdict.Free, 42);
            Eq(r, "sweep: a not-banned answer at the free moment ends the deferral; no leave", Who(p.LeaveFor) + " deferred=" + s7.DeferredCount + " ask=" + p.Ask.Count, "none deferred=0 ask=0");

            // A7: a room with no banned actor, each kind of answer, an hour
            // of ticks every 2 s through free, waiting and never-free moments.
            string[] three = { OtherId, "76561190000000003", "76561190000000004", OwnId };
            string[][] kinds =
            {
                new[] { "not banned", NotBannedBody }, new[] { "failed", null }, new[] { "unreadable", "<html>502</html>" },
                new[] { "without the banned key", "{\"registered\":false}" },
            };
            var verdicts = new[] { FreeVerdict.Free, FreeVerdict.Wait, FreeVerdict.Never };
            foreach (var kind in kinds)
            {
                var bk = new ModCheckBook();
                var sy = Joined(10, 0);
                int moved = 0, sent = 0, minGap = int.MaxValue;
                var lastAsk = new Dictionary<string, int>();
                for (int t = 0; t < 3600; t += 2)
                {
                    var pl = PlanSweep(sy, bk, three, OwnId, verdicts[(t / 50) % 3], t);
                    if (pl.LeaveFor != null || pl.Notice != SweepNotice.None) moved++;
                    foreach (string id in pl.Ask)
                    {
                        int l;
                        if (lastAsk.TryGetValue(id, out l)) minGap = Math.Min(minGap, t - l);
                        lastAsk[id] = t;
                    }
                    sent += AskAndLand(sy, bk, pl, t, kind[1]);
                }
                Eq(r, "sweep (A7): answers " + kind[0] + ": no leave, no notice, at most one ask per actor per 300 s",
                   moved + " moved, " + sent + " sent, gaps>=300 " + (minGap >= 300), "0 moved, 36 sent, gaps>=300 True");
            }
            // The first stay's banned answer is still fresh at 5 s; once the
            // stay has ended it moves nothing.
            st.End();
            p = PlanSweep(st, book, room, OwnId, FreeVerdict.Free, 5);
            Eq(r, "sweep (A2): an ended stay plans nothing, though its banned answer is fresh", Who(p.LeaveFor) + " ask=" + p.Ask.Count, "none ask=0");
        }

        // ── what a stay asked ends with the stay (A3) ───────────────────────
        private static void Late(SelfTestResult r)
        {
            string[] room = { OtherId, OwnId };
            var bk = new ModCheckBook();
            var one = Joined(1, 0);
            SweepStay on = one;
            // Stay 1 asks as GameStateWatcher.AskForBanStay does: the book
            // counts the sweep's ask, and the waiter lands the answer only in
            // the stay that asked, and only while that stay is the one on.
            long q = 0;
            foreach (string id in PlanSweep(one, bk, room, OwnId, FreeVerdict.Wait, 0).Ask)
            {
                bk.NoteSweepAsk(id, 0);
                long asked = one.Id;
                bk.Join(id, 0, null, a => { var s = on; if (s == null || s.Id != asked) return; s.Land(a); }, out q);
            }
            one.End();
            var two = Joined(2, 6);
            on = two;
            var late = ModCheckAnswer.Of(OtherId, true, BannedBody, 0, 25);
            int called = 0;
            foreach (var w in bk.Land(OtherId, q, late)) { w(late); called++; }
            string landed = "called " + called + ", taken by the later stay " + two.Land(late) + ", asked mark " + bk.SweepAskedAt(OtherId);
            int moved = 0, firstAsk = -1;
            SweepPlan p = null;
            for (int t = 26; t < 400; t += 2)
            {
                var pl = PlanSweep(two, bk, room, OwnId, (t / 10) % 2 == 0 ? FreeVerdict.Free : FreeVerdict.Wait, t);
                if (pl.LeaveFor != null || pl.Notice != SweepNotice.None || two.DeferredCount > 0) moved++;
                if (pl.Ask.Count > 0) { firstAsk = t; p = pl; break; }
            }
            string after = "none";
            if (p != null)
            {
                AskAndLand(two, bk, p, firstAsk, BannedBody);
                after = Who(PlanSweep(two, bk, room, OwnId, FreeVerdict.Free, firstAsk + 2).LeaveFor);
            }
            Eq(r, "late (A3): an answer that lands after its stay ended moves nothing in the later stay; that stay acts on its own answer",
               landed + "; moved " + moved + " before its first ask at " + firstAsk + ", then leave=" + after,
               "called 1, taken by the later stay False, asked mark 0; moved 0 before its first ask at 30, then leave={other}");
        }

        // ── a deferral ends with its ban; a failed check holds it back (C) ──
        private static string BanFor(int? left)
        {
            return "{\"registered\":true,\"banned\":true,\"ban_reason\":\"made-up reason\""
                   + (left.HasValue ? ",\"ban_seconds_left\":" + left.Value.ToString(System.Globalization.CultureInfo.InvariantCulture) : "") + "}";
        }

        private static void Defer(SelfTestResult r)
        {
            string[] room = { OtherId, OwnId };

            // The round's case (C1, C2): a one-second ban deferred in a game,
            // then failing checks at every later free moment.
            var bk = new ModCheckBook();
            var st = Joined(3, 0);
            AskAndLand(st, bk, PlanSweep(st, bk, room, OwnId, FreeVerdict.Wait, 0), 0, BanFor(1));
            var pd = PlanSweep(st, bk, room, OwnId, FreeVerdict.Wait, 1);
            string deferred = "deferred=" + st.DeferredCount + " notice=" + pd.Notice;
            int asks = 0, minGap = int.MaxValue, lastAsk = -1;
            for (int t = 2; t <= 1200; t += 2)
            {
                var pl = PlanSweep(st, bk, room, OwnId, FreeVerdict.Free, t);
                if (pl.Ask.Count > 0)
                {
                    asks++;
                    if (lastAsk >= 0) minGap = Math.Min(minGap, t - lastAsk);
                    lastAsk = t;
                }
                AskAndLand(st, bk, pl, t, null);
            }
            Eq(r, "defer (C1, C2): the round's case: a one-second ban deferred in a game, then failing checks: at most one ask per 300 s",
               deferred + " asks=" + asks + " gaps>=300 " + (minGap >= 300), "deferred=1 notice=Wait asks=3 gaps>=300 True");

            // C1: a deferral made from an answer with ban_seconds_left ends at
            // its landing plus those seconds; then the ordinary schedule.
            var be = new ModCheckBook();
            var se = Joined(4, 0);
            AskAndLand(se, be, PlanSweep(se, be, room, OwnId, FreeVerdict.Wait, 0), 0, BanFor(100));
            var first = PlanSweep(se, be, room, OwnId, FreeVerdict.Wait, 2);
            string atEnd = se.Deferred(OtherId, 100.9) + " " + se.Deferred(OtherId, 101);
            PlanSweep(se, be, room, OwnId, FreeVerdict.Wait, 101);
            int early = 0;
            for (int t = 102; t < 300; t += 2) early += PlanSweep(se, be, room, OwnId, FreeVerdict.Free, t).Ask.Count;
            Eq(r, "defer (C1): a deferral ends at its answer's landing plus ban_seconds_left; then the ordinary schedule",
               "notice " + first.Notice + ", deferred at 100.9 and 101: " + atEnd + ", kept after its end " + se.DeferredCount + ", asks before 300 " + early,
               "notice Wait, deferred at 100.9 and 101: True False, kept after its end 0, asks before 300 0");

            // C1: a deferral made from an answer without a number there (a
            // permanent ban, or a server that does not send the key) lasts as
            // long as the stay.
            var bp = new ModCheckBook();
            var sp = Joined(5, 0);
            AskAndLand(sp, bp, PlanSweep(sp, bp, room, OwnId, FreeVerdict.Wait, 0), 0, "{\"registered\":true,\"banned\":true,\"ban_seconds_left\":null}");
            PlanSweep(sp, bp, room, OwnId, FreeVerdict.Wait, 2);
            var bq = new ModCheckBook();
            var sq = Joined(6, 0);
            AskAndLand(sq, bq, PlanSweep(sq, bq, room, OwnId, FreeVerdict.Wait, 0), 0, BanFor(null));
            PlanSweep(sq, bq, room, OwnId, FreeVerdict.Wait, 2);
            PlanSweep(sp, bp, room, OwnId, FreeVerdict.Wait, 1e6);
            PlanSweep(sq, bq, room, OwnId, FreeVerdict.Wait, 1e6);
            Eq(r, "defer (C1): a deferral of a permanent ban, or from an answer without the key, outlives any number of seconds",
               sp.Deferred(OtherId, 1e6) + " " + sq.Deferred(OtherId, 1e6) + " " + sp.DeferredCount + " " + sq.DeferredCount
               + " end=" + DeferralEnd(ModCheckAnswer.Of(OtherId, true, BanFor(100), 0, 1)).ToString(System.Globalization.CultureInfo.InvariantCulture),
               "True True 1 1 end=101");

            // C2: a failed check counts for a deferred account as for any
            // other: no new ask before the failure bound is over.
            var bf = new ModCheckBook();
            var sf = Joined(7, 0);
            AskAndLand(sf, bf, PlanSweep(sf, bf, room, OwnId, FreeVerdict.Wait, 0), 0, BanFor(null));
            PlanSweep(sf, bf, room, OwnId, FreeVerdict.Wait, 2);
            int fasks = 0, fgap = int.MaxValue, flast = -1;
            for (int t = 32; t <= 1200; t += 2)
            {
                var pl = PlanSweep(sf, bf, room, OwnId, FreeVerdict.Free, t);
                if (pl.LeaveFor != null) { fasks = -1000; break; }
                if (pl.Ask.Count > 0)
                {
                    fasks++;
                    if (flast >= 0) fgap = Math.Min(fgap, t - flast);
                    flast = t;
                }
                AskAndLand(sf, bf, pl, t, null);
            }
            Eq(r, "defer (C2): a deferred account whose checks fail is asked at most once per 300 s at free moments",
               "deferred=" + sf.DeferredCount + " asks=" + fasks + " gaps>=300 " + (fgap >= 300), "deferred=1 asks=4 gaps>=300 True");

            // C1: a deferral whose ban ended does not put the stay's notice up
            // a second time.
            var bn = new ModCheckBook();
            var sn = Joined(8, 0);
            AskAndLand(sn, bn, PlanSweep(sn, bn, room, OwnId, FreeVerdict.Wait, 0), 0, BanFor(100));
            var n1 = PlanSweep(sn, bn, room, OwnId, FreeVerdict.Wait, 2);
            SweepPlan again = null;
            int againAt = -1;
            for (int t = 4; t <= 400; t += 2)
            {
                var pl = PlanSweep(sn, bn, room, OwnId, FreeVerdict.Wait, t);
                if (pl.Ask.Count > 0) { again = pl; againAt = t; break; }
            }
            string second = "none";
            if (again != null)
            {
                AskAndLand(sn, bn, again, againAt, BanFor(100));
                var n2 = PlanSweep(sn, bn, room, OwnId, FreeVerdict.Wait, againAt + 2);
                second = n2.Notice + " deferred=" + sn.DeferredCount;
            }
            Eq(r, "defer (C1): a deferral whose ban ended does not put the stay's notice up a second time",
               "first " + n1.Notice + ", asked again at " + againAt + ", then " + second, "first Wait, asked again at 300, then None deferred=1");
        }

        // ── the book's memory outlives a stay; a stay acts on its own answers (A6) ──
        private static void Ruled(SelfTestResult r)
        {
            string[] room = { OtherId, OwnId };
            foreach (var kind in new[] { new[] { "banned", BannedBody }, new[] { "not banned", NotBannedBody } })
            {
                var bm = new ModCheckBook();
                var before = Joined(4, 0);
                AskAndLand(before, bm, PlanSweep(before, bm, room, OwnId, FreeVerdict.Wait, 0), 0, kind[1]);
                PlanSweep(before, bm, room, OwnId, FreeVerdict.Wait, 2);
                before.End();
                var next = Joined(5, 10);
                int moved = 0, firstAsk = -1;
                SweepPlan asked = null;
                for (int t = 10; t < 400; t += 2)
                {
                    var pl = PlanSweep(next, bm, room, OwnId, (t / 10) % 2 == 0 ? FreeVerdict.Free : FreeVerdict.Wait, t);
                    if (pl.LeaveFor != null || pl.Notice != SweepNotice.None || next.DeferredCount > 0) moved++;
                    if (pl.Ask.Count > 0) { firstAsk = t; asked = pl; break; }
                }
                string after = "none";
                if (asked != null)
                {
                    AskAndLand(next, bm, asked, firstAsk, kind[1]);
                    after = Who(PlanSweep(next, bm, room, OwnId, FreeVerdict.Free, firstAsk + 2).LeaveFor);
                }
                Eq(r, "ruled (A6): a new stay with the account remembered as " + kind[0] + " asks when the cache says and acts only on its own answer",
                   "first ask at " + firstAsk + ", moved " + moved + ", then leave=" + after,
                   kind[0] == "banned" ? "first ask at 30, moved 0, then leave={other}" : "first ask at 300, moved 0, then leave=none");
            }
        }

        // ── the stay's notice where no state of it can be free (B6) ─────────
        private static void Notice(SelfTestResult r)
        {
            var scene = Joined(1, 0);
            scene.ObserveScene(true);
            Eq(r, "notice: a team room once this stay saw the game scene plans Never",
               NoticeVerdict(FreeVerdict.Wait, BanRoomKind.Team, RoomGame.None, scene, false).ToString(), "Never");
            var over = Joined(2, 0);
            over.ObserveGameOver(true, 5);
            Eq(r, "notice: a team room after a game over this stay saw plans Never",
               NoticeVerdict(FreeVerdict.Wait, BanRoomKind.Team, RoomGame.None, over, false).ToString(), "Never");
            Eq(r, "notice: a team room with the game scene loaded now plans Never",
               NoticeVerdict(FreeVerdict.Wait, BanRoomKind.Team, RoomGame.None, Joined(3, 0), true).ToString(), "Never");
            Eq(r, "notice: a team room before its first game keeps Wait",
               NoticeVerdict(FreeVerdict.Wait, BanRoomKind.Team, RoomGame.None, Joined(4, 0), false).ToString(), "Wait");
            Eq(r, "notice: a stay the poll found without a join plans Never",
               NoticeVerdict(FreeVerdict.Wait, BanRoomKind.Duel, RoomGame.None, new SweepStay(5, 0, false, false, false), false).ToString(), "Never");
            Eq(r, "notice: a stay begun while coming back to a held seat plans Never",
               NoticeVerdict(FreeVerdict.Wait, BanRoomKind.Team, RoomGame.None, new SweepStay(6, 0, false, true, true), false).ToString(), "Never");
            var duel = Joined(7, 0);
            duel.ObserveGameOver(true, 5);
            duel.ObserveScene(true);
            Eq(r, "notice: a 1v1 room after a game over keeps Wait (its next own pick is free)",
               NoticeVerdict(FreeVerdict.Wait, BanRoomKind.Duel, RoomGame.None, duel, true).ToString(), "Wait");
            Eq(r, "notice: a kind not shown keeps Wait",
               NoticeVerdict(FreeVerdict.Wait, BanRoomKind.Unknown, RoomGame.None, scene, true).ToString(), "Wait");
            Eq(r, "notice: Free and Never pass through",
               NoticeVerdict(FreeVerdict.Free, BanRoomKind.Team, RoomGame.None, scene, true) + " "
               + NoticeVerdict(FreeVerdict.Never, BanRoomKind.Duel, RoomGame.None, Joined(8, 0), false), "Free Never");
            Eq(r, "notice: no stay passes through",
               NoticeVerdict(FreeVerdict.Wait, BanRoomKind.Team, RoomGame.None, null, true).ToString(), "Wait");
            // cr_tgid, once published, is only ever replaced (TeamHoldWriter):
            // a room that shows a game, started or over, is never free again.
            // The control: cr_tgid that cannot be read keeps Wait.
            Eq(r, "notice: a room whose cr_tgid shows a game, started or over, plans Never",
               NoticeVerdict(FreeVerdict.Wait, BanRoomKind.Team, RoomGame.Started, Joined(10, 0), false) + " "
               + NoticeVerdict(FreeVerdict.Wait, BanRoomKind.Unknown, RoomGame.Over, Joined(11, 0), false) + " "
               + NoticeVerdict(FreeVerdict.Wait, BanRoomKind.Team, RoomGame.Unreadable, Joined(12, 0), false),
               "Never Never Wait");
            // The tick's order: FreeNow, the notice's verdict, then the plan.
            string[] room = { OtherId, OwnId };
            var bm = new ModCheckBook();
            var st = Joined(9, 0);
            st.ObserveScene(true);
            var free = FreeNow(false, false, false, BanRoomKind.Team, RoomGame.None, false, true, false, st, 1);
            var planned = NoticeVerdict(free, BanRoomKind.Team, RoomGame.None, st, true);
            AskAndLand(st, bm, PlanSweep(st, bm, room, OwnId, planned, 1), 1, BannedBody);
            var pl = PlanSweep(st, bm, room, OwnId, planned, 3);
            Eq(r, "notice (B6): a team room's banned answer after the game scene shows the notice that the mod will not leave",
               "free " + free + ", planned " + planned + ", notice " + pl.Notice + ", leave " + Who(pl.LeaveFor),
               "free Wait, planned Never, notice Never, leave none");
        }

        // ── the admin length step ───────────────────────────────────────────
        private static void Lengths(SelfTestResult r)
        {
            var sb = new StringBuilder();
            for (int i = 0; i < LengthIds.Length; i++) sb.Append(LengthIdMinutes(LengthIds[i])).Append(i + 1 < LengthIds.Length ? "," : "");
            Eq(r, "length: the seven choices in minutes (custom asks)", sb.ToString(), "1440,4320,10080,20160,43200,525600,-1");
            Eq(r, "length: the labels match the ids one to one", (LengthLabels.Length == LengthIds.Length).ToString(), "True");
            int m;
            Eq(r, "custom: 7 days", CustomDaysToMinutes("7", out m) + " " + m, "True 10080");
            Eq(r, "custom: 365 days is the server's one year", CustomDaysToMinutes(" 365 ", out m) + " " + m, "True 525600");
            Eq(r, "custom: 0 is refused", CustomDaysToMinutes("0", out m).ToString(), "False");
            Eq(r, "custom: 3651 is refused", CustomDaysToMinutes("3651", out m).ToString(), "False");
            Eq(r, "custom: 1.5 is refused", CustomDaysToMinutes("1.5", out m).ToString(), "False");
            Eq(r, "custom: -1 is refused", CustomDaysToMinutes("-1", out m).ToString(), "False");
            Eq(r, "custom: empty is refused", CustomDaysToMinutes("", out m).ToString(), "False");
            Eq(r, "fragment: a new timed ban sends its minutes", DurationFragment(1440, false), ",\"duration_minutes\":1440");
            Eq(r, "fragment: a new ban without a length sends nothing (the server's one year)", DurationFragment(0, false), "");
            Eq(r, "fragment: a length change without a length sends null (the ban's start plus a year)", DurationFragment(0, true), ",\"duration_minutes\":null");
            Eq(r, "fragment: a length change sends its minutes", DurationFragment(10080, true), ",\"duration_minutes\":10080");
            // Client fold fix 1 (M5): a NEW ban with the longest choice sends no length, as a new ban
            // without one does, so on a target already banned the server reads the repeat ban, never a
            // length change counted from now; one minute short of the year is still sent.
            Eq(r, "fragment: a new ban with the longest choice sends nothing (the server's one year)",
               DurationFragment(525600, false), "");
            Eq(r, "fragment: a new ban one minute short of the year sends its minutes",
               DurationFragment(525599, false), ",\"duration_minutes\":525599");
            Eq(r, "fragment: a length change with the longest choice sends null (the ban's start plus a year)",
               DurationFragment(525600, true), ",\"duration_minutes\":null");
            Eq(r, "lengthtext: the confirm names the choice", LengthText(10080) + "|" + LengthText(0) + "|" + LengthText(100 * 1440) + "|" + LengthText(1440),
               "1 week|1 year (365 days)|100 days|1 day");

            // C1 (BAN-R16): timed lengths only for a server that records them.
            var full = LengthOfferFor(ModCheckAnswer.Of(OtherId, true, "{\"registered\":true,\"banned\":false,\"ban_seconds_left\":null}", 0, 1));
            Eq(r, "offer (C1): an answer with ban_seconds_left offers every length", string.Join(",", full.Ids) + " note=" + (full.Note ?? "null"),
               string.Join(",", LengthIds) + " note=null");
            var perm = LengthOfferFor(ModCheckAnswer.Of(OtherId, true, "{\"registered\":true,\"ranked\":true,\"display_name\":\"x\",\"banned\":false}", 0, 1));
            Eq(r, "offer (C1): an answer without the key offers the longest length only, and says why",
               string.Join(",", perm.Labels) + "|" + string.Join(",", perm.Ids) + "|" + perm.Note,
               "1 year (365 days)|525600|This server does not record ban lengths yet - only the longest length, 365 days, is offered.");
            var none = LengthOfferFor(ModCheckAnswer.Of(OtherId, false, "HTTP 503: {}", 0, 1));
            Eq(r, "offer (C1): no answer offers the longest length only, and says why",
               string.Join(",", none.Ids) + "|" + none.Note, "525600|Ban lengths could not be checked - only the longest length, 365 days, is offered.");
            Eq(r, "offer (C1): an unreadable answer or none at all offers the longest length only",
               string.Join(",", LengthOfferFor(ModCheckAnswer.Of(OtherId, true, "<html>", 0, 1)).Ids) + " " + string.Join(",", LengthOfferFor(null).Ids), "525600 525600");

            // C2 (BAN-R16): what the server recorded, from its answer.
            Eq(r, "recorded (C2): an answer without an end time reads end not reported",
               RecordedLengthLine("{\"status\":\"banned\",\"steam_id\":\"" + OtherId + "\",\"reason\":\"r\"}", false), "Ban recorded by the server: end not reported");
            Eq(r, "recorded (C2): seconds_left is the length recorded",
               RecordedLengthLine("{\"status\":\"banned\",\"expires_at\":\"2026-11-16T00:00:00Z\",\"seconds_left\":86400}", false), "Ban recorded by the server: 1d 0h 0m");
            Eq(r, "recorded (C2): an end time without the seconds is shown as the server wrote it",
               RecordedLengthLine("{\"status\":\"updated\",\"expires_at\":\"2026-11-16T00:00:00Z\"}", true), "Ban length recorded by the server: 2026-11-16T00:00:00Z");
            Eq(r, "recorded (C2): a length change answered with a null end reads end not reported",
               RecordedLengthLine("{\"status\":\"updated\",\"expires_at\":null,\"seconds_left\":null}", true), "Ban length recorded by the server: end not reported");
            Eq(r, "recorded (C2): an answer that is not one object reads as no end time",
               RecordedLengthLine("ok", false) + "|" + RecordedLengthLine(null, true), "Ban recorded by the server: end not reported|Ban length recorded by the server: end not reported");
        }

        // ── the one-year rule (16 Nov 2026): every ban ends ───────────
        // The literals here are the rule's own numbers (365 days, 525600
        // minutes), not BanRules' constant, so a constant moved away from the
        // rule is red rather than followed.
        private const int RuleMaxDays = 365;
        private const int RuleMaxMinutes = RuleMaxDays * 1440;

        /// <summary>The census of a length list: every id but "custom" is a
        /// whole number of minutes from 1 to the rule's maximum. Returns the
        /// ids that are not, comma-joined; empty when the list holds.</summary>
        private static string CapCensus(string[] ids)
        {
            var bad = new List<string>();
            foreach (var id in ids ?? new string[0])
            {
                if (id == CustomLengthId) continue;
                int m;
                if (!int.TryParse(id, System.Globalization.NumberStyles.None, System.Globalization.CultureInfo.InvariantCulture, out m)
                    || m < 1 || m > RuleMaxMinutes)
                    bad.Add(id ?? "(null)");
            }
            return string.Join(",", bad);
        }

        private static void LengthCap(SelfTestResult r)
        {
            Eq(r, "cap: the length list holds no entry over 365 days and none without a length",
               "[" + CapCensus(LengthIds) + "]", "[]");
            var planted = new List<string>(LengthIds) { "0" };
            Eq(r, "cap (control): a planted permanent entry fails the census", "[" + CapCensus(planted.ToArray()) + "]", "[0]");
            var over = new List<string>(LengthIds) { (RuleMaxMinutes + 1440).ToString(System.Globalization.CultureInfo.InvariantCulture) };
            Eq(r, "cap (control): a planted 366-day entry fails the census", "[" + CapCensus(over.ToArray()) + "]", "[527040]");
            Eq(r, "cap: the longest choice is 1 year", LengthLabels[LengthLabels.Length - 2] + "=" + LengthIds[LengthIds.Length - 2],
               "1 year (365 days)=525600");
            int m0, m1, m365, m366;
            bool b0 = CustomDaysToMinutes("0", out m0), b1 = CustomDaysToMinutes("1", out m1);
            bool b365 = CustomDaysToMinutes("365", out m365), b366 = CustomDaysToMinutes("366", out m366);
            Eq(r, "cap: custom days at 0, 1, 365 and 366",
               b0 + "|" + b1 + " " + m1 + "|" + b365 + " " + m365 + "|" + b366, "False|True 1440|True 525600|False");
            Eq(r, "cap: no length or the longest sends what the server reads as one year (new: absent; change: null = start plus a year)",
               DurationFragment(0, false) + "|" + DurationFragment(525600, false) + "|" + DurationFragment(0, true) + "|" + DurationFragment(525600, true),
               "||,\"duration_minutes\":null|,\"duration_minutes\":null");
            var change = typeof(BanRules).GetMethod("LengthChangeText",
                System.Reflection.BindingFlags.Static | System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Public);
            string said2 = change == null ? "(no line)"
                : (string)change.Invoke(null, new object[] { 525600 }) + "|" + (string)change.Invoke(null, new object[] { 10080 });
            Eq(r, "cap: the Length confirm states the longest as the ban's start plus a year", said2,
               "New end: 365 days after the ban's start (the longest a ban lasts).|New length: 1 week, counted from now.");
            Eq(r, "cap: a length over the maximum is never sent",
               DurationFragment(RuleMaxMinutes + 1, false) + "|" + DurationFragment(RuleMaxMinutes + 1, true),
               "|,\"duration_minutes\":null");
            var refusal = typeof(BanRules).GetMethod("CustomDaysRefusal",
                System.Reflection.BindingFlags.Static | System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Public);
            string said = refusal == null ? "(no refusal)" : (string)refusal.Invoke(null, null);
            Eq(r, "cap: the custom refusal names the maximum", said,
               "A ban lasts at most 365 days. Type a whole number of days from 1 to 365.");
            Eq(r, "cap: no length reads as the year the server applies", LengthText(0), "1 year (365 days)");
            var maxDays = typeof(BanRules).GetField("BanMaxDays",
                System.Reflection.BindingFlags.Static | System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Public);
            string tied = maxDays == null ? "(no constant)"
                : (int)maxDays.GetValue(null) + "|" + ((int)maxDays.GetValue(null) * 1440).ToString(System.Globalization.CultureInfo.InvariantCulture)
                  + "|" + CustomDaysMax + "|" + DurationMinutesMax;
            Eq(r, "cap: one constant holds the maximum, and the bounds and the longest choice read it", tied
               + "|" + (LengthIds[LengthIds.Length - 2] == ((int)(maxDays == null ? 0 : maxDays.GetValue(null)) * 1440).ToString(System.Globalization.CultureInfo.InvariantCulture))
               + "|" + LengthLabels[LengthLabels.Length - 2].Contains("(" + (maxDays == null ? "?" : maxDays.GetValue(null).ToString()) + " days)"),
               "365|525600|365|525600|True|True");
        }

        // ── the appeal thread and its refusals ──────────────────────────────
        private static void Appeal(SelfTestResult r)
        {
            var p = ParseAppealPage("{\"items\":[{\"id\":\"a1\",\"from\":\"you\",\"subject\":\"s\",\"body\":\"b \\\"q\\\"\",\"created_at\":\"t1\"},{\"id\":\"a2\",\"from\":\"admin\",\"subject\":\"Re: s\",\"body\":\"ok\",\"created_at\":\"t2\"}],\"next_cursor\":null}");
            Eq(r, "appeal: items present", p.Parsed + " " + p.Items.Count + " " + SenderLabel(p.Items[0]) + "/" + SenderLabel(p.Items[1]) + " " + p.Items[0].Body + " next=" + (p.NextCursor ?? "null"),
               "True 2 You/Admin b \"q\" next=null");
            p = ParseAppealPage("{\"items\":[{\"id\":\"a3\",\"from\":\"Some Admin Name\",\"subject\":null}],\"next_cursor\":\"c2\"}");
            Eq(r, "appeal: a sender that is not the player reads Admin, never a name", SenderLabel(p.Items[0]) + " subj=[" + p.Items[0].Subject + "] next=" + p.NextCursor, "Admin subj=[] next=c2");
            p = ParseAppealPage("{\"next_cursor\":null}");
            Eq(r, "appeal: items absent", p.Parsed + " " + p.Items.Count, "True 0");
            p = ParseAppealPage("{\"items\":[1,{\"id\":\"a4\"}]}");
            Eq(r, "appeal: an item that is not an object is skipped", p.Items.Count + " " + p.Items[0].Id + " from=[" + p.Items[0].From + "]", "1 a4 from=[]");
            Eq(r, "appeal: not JSON never throws", ParseAppealPage("HTTP 500").Parsed.ToString(), "False");
            Eq(r, "retryafter: the header line", RetryAfter("HTTP 429: {\"error\":\"appeal_rate_limited\",\"retry_after\":30}\nRetry-After: 600").ToString(), "600");
            Eq(r, "retryafter: the body when there is no header", RetryAfter("HTTP 429: {\"error\":\"appeal_rate_limited\",\"retry_after\":30}").ToString(), "30");
            Eq(r, "retryafter: neither", RetryAfter("HTTP 429: {\"error\":\"x\"}").ToString(), "0");
            string t = AppealRefusalText("HTTP 429: {\"error\":\"appeal_rate_limited\",\"retry_after\":600}\nRetry-After: 600");
            Eq(r, "refusal: 429 shows the wait and the limits", (t != null && t.Contains("10 minutes") && t.Contains("five a day")).ToString(), "True");
            Eq(r, "refusal: 401 ban_session_required", AppealRefusalText("HTTP 401: {\"detail\":\"ban_session_required\"}") ?? "null",
               "Sign-in for mail to the admins is not ready yet - try again in a moment.");
            Eq(r, "refusal: 409 not_banned", AppealRefusalText("HTTP 409: {\"detail\":\"not_banned\"}") ?? "null", "Your ban has ended.");
            Eq(r, "refusal: 404 (no route yet)", AppealRefusalText("HTTP 404: {\"detail\":\"Not Found\"}") ?? "null", "Mail to the admins is unavailable right now.");
            Eq(r, "refusal (control): a mail text code goes to the shared mail texts", AppealRefusalText("HTTP 400: {\"detail\":\"subject_empty\"}") ?? "null", "null");

            // D1: a successful send clears the draft only if the fields still
            // hold what was sent (read as Send reads them).
            Eq(r, "draft (D1): fields unchanged since the send are cleared", DraftStillSent("s", "b", " s ", "b\n").ToString(), "True");
            Eq(r, "draft (D1): an edit made while the send was in flight is kept",
               DraftStillSent("s", "b", "s", "b and more") + " " + DraftStillSent("s", "b", "t", "b"), "False False");
            Eq(r, "draft (D1): text over the limits compares as it was sent (cut)",
               DraftStillSent(new string('x', AppealSubjectMax), "b", new string('x', AppealSubjectMax + 9), "b").ToString(), "True");
            Eq(r, "draft (control): null fields read as empty", DraftStillSent("", "", null, null).ToString(), "True");
        }

        // ── helpers ─────────────────────────────────────────────────────────
        private static string Show(long? v) => v.HasValue ? v.Value.ToString() : "null";
        private static string End(BanInfo b) => b.EndKeyPresent ? "end" : "noend";

        private static string Info(BanInfo b)
        {
            return (b.Parsed ? "parsed" : "unparsed") + " " + (b.Banned ? "banned" : "free") + " " + (b.BannedKeyPresent ? "key" : "nokey")
                   + " reason=" + (b.Reason ?? "null") + " exp=" + (b.ExpiresAt ?? "null") + " left=" + Show(b.SecondsLeft);
        }

        private static void Eq(SelfTestResult r, string name, string got, string want)
        {
            bool ok = string.Equals(got, want, StringComparison.Ordinal);
            if (ok) r.Passed++; else r.Failed++;
            r.Report.Append(ok ? "PASS" : "FAIL").Append(" | case=").Append(name)
                    .Append(" | got=").Append(got ?? "(null)");
            if (!ok) r.Report.Append(" | want=").Append(want ?? "(null)");
            r.Report.Append('\n');
        }
    }
}

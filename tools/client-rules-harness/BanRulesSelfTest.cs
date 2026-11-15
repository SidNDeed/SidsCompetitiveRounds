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
            Free(r);
            Sweep(r);
            Lengths(r);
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
            Eq(r, "format: no end time reads Permanent", TimeLeftText(null), "Permanent");
            Eq(r, "format: below zero reads 0m", TimeLeftText(-5), "0m");
            Eq(r, "format: the English form for the admin rows", TimeLeftText(90061, false), "1d 1h 1m");
            Eq(r, "format: the English Permanent", TimeLeftText(null, false), "Permanent");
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
                if (p == TicketPurpose.Mint) k.MintAnswer(false, Mint404, t);
                else if (++signIns < 3) last = k.SignInRefused("made-up reason", t).ToString();
                else last = k.SignedIn().ToString();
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
            Eq(r, "end: the key null is Permanent", ShowEnd(k.Answered, k.End).ToString(), "Permanent");
            k.BanMeAnswer(true, "{\"banned\":true,\"ban_seconds_left\":500}", 90);
            Eq(r, "end: the key back with a value is timed again", ShowEnd(k.Answered, k.End) + " " + Show(k.SecondsLeftAt(90)), "Timed 500");
            var f = InFallback();
            f.OwnCheckAnswer(true, "{\"registered\":true,\"banned\":true,\"ban_seconds_left\":3600}", 1);
            string first = ShowEnd(f.Answered, f.End).ToString();
            f.OwnCheckAnswer(true, "{\"registered\":true,\"banned\":true}", 2);
            Eq(r, "end (B4): the fallback's timed answer then a keyless one", first + " then " + ShowEnd(f.Answered, f.End), "Timed then Unknown");
            Eq(r, "end: an answer with no end key at all reads not known", ShowEnd(true, EndView.Of(ParseBanMe("{\"banned\":true}"))) + " " + ShowEnd(true, EndView.Of(null)), "Unknown Unknown");
        }

        // ── the shared /mod/check book (A5) ─────────────────────────────────
        private static void Book(SelfTestResult r)
        {
            var book = new ModCheckBook();
            var got = new List<string>();
            long s1, s2, s3;
            bool b1 = book.Join(OtherId, 0, a => got.Add("sweep " + a.SaysBanned), out s1);
            bool b2 = book.Join(OtherId, 1, a => got.Add("opponent " + a.SaysBanned), out s2);
            bool b3 = book.Join(OtherId, 2, a => got.Add("admin " + a.SaysBanned), out s3);
            Eq(r, "book (A5): the sweep, the opponent check and the length step share one request",
               b1 + " " + b2 + " " + b3 + " same=" + (s1 == s2 && s2 == s3) + " inflight=" + book.InFlight(OtherId, 3), "True False False same=True inflight=True");
            var ans = ModCheckAnswer.Of(OtherId, true, "{\"banned\":true}", 0, 4);
            foreach (var w in book.Land(OtherId, s1, ans)) w(ans);
            Eq(r, "book (A5): each asker gets the one answer, once", string.Join(",", got), "sweep True,opponent True,admin True");
            Eq(r, "book: landed, nothing in flight; a second landing of it is dropped", book.InFlight(OtherId, 5) + " " + book.Land(OtherId, s1, ans).Count, "False 0");

            var b = new ModCheckBook();
            long old, cur;
            b.Join(OtherId, 0, null, out old);
            Eq(r, "book: a request 60 s in flight no longer holds the slot", b.Join(OtherId, 59, null, out cur) + " " + b.Join(OtherId, 60, null, out cur) + " new=" + (cur != old), "False True new=True");
            Eq(r, "book: the superseded request's late answer is dropped",
               b.Land(OtherId, old, ModCheckAnswer.Of(OtherId, true, "{\"banned\":true}", 0, 61)).Count + " " + b.RemembersBanned(OtherId, 62), "0 False");

            long q;
            var c = new ModCheckBook();
            c.Join(OtherId, 100, null, out q);
            c.Land(OtherId, q, ModCheckAnswer.Of(OtherId, true, "{\"banned\":false}", 100, 101));
            Eq(r, "book (A3): not banned is remembered for 300 s from the ask", c.RemembersNotBanned(OtherId, 399) + " " + c.RemembersNotBanned(OtherId, 400), "True False");
            c.Join(OtherId, 500, null, out q);
            c.Land(OtherId, q, ModCheckAnswer.Of(OtherId, true, "{\"banned\":true,\"ban_seconds_left\":100}", 500, 501));
            Eq(r, "book (A3): banned is remembered no longer than its ban_seconds_left", c.RemembersBanned(OtherId, 599) + " " + c.RemembersBanned(OtherId, 600), "True False");
            c.Join(OtherId, 700, null, out q);
            c.Land(OtherId, q, ModCheckAnswer.Of(OtherId, false, "request timed out", 700, 720));
            Eq(r, "book: a failed request counts for 300 s from its landing", c.FailedRecently(OtherId, 1019) + " " + c.FailedRecently(OtherId, 1020), "True False");
            c.Join(OtherId, 1100, null, out q);
            c.Land(OtherId, q, ModCheckAnswer.Of(OtherId, true, "<html>502</html>", 1100, 1101));
            Eq(r, "book: an unreadable 200 counts as a failure", c.FailedRecently(OtherId, 1102).ToString(), "True");
            long z;
            Eq(r, "book (control): an empty id is never sent", new ModCheckBook().Join("", 0, null, out z).ToString(), "False");
        }

        // ── one stay in one room (A2) ───────────────────────────────────────
        private static void Stay(SelfTestResult r)
        {
            string ban = "{\"banned\":true}";
            var st = new SweepStay(1, 100, false);
            Eq(r, "stay (A2): an answer asked before the stay began is not taken", st.Land(ModCheckAnswer.Of(OtherId, true, ban, 99, 101)).ToString(), "False");
            Eq(r, "stay (A2): an answer asked during the stay is taken", st.Land(ModCheckAnswer.Of(OtherId, true, ban, 100, 101)).ToString(), "True");
            st.End();
            st.End();
            Eq(r, "stay (A2): ended twice is ended once; an ended stay takes no answer",
               st.Ended + " " + st.Land(ModCheckAnswer.Of(OtherId, true, ban, 102, 103)), "True False");
            var s2 = new SweepStay(2, 0, false);
            Eq(r, "stay (A7): an unreadable or failed answer is not taken",
               s2.Land(ModCheckAnswer.Of(OtherId, true, "<html>", 1, 2)) + " " + s2.Land(ModCheckAnswer.Of(OtherId, false, "HTTP 500: {}", 1, 2)), "False False");
            var g = new SweepStay(3, 0, true);
            g.ObserveGameOver(true, 5);
            string before = double.IsNegativeInfinity(g.GameOverAt) ? "none" : ((long)g.GameOverAt).ToString();
            g.ObserveGameOver(false, 6);
            g.ObserveGameOver(true, 7);
            Eq(r, "stay: a game over from before the stay is not this stay's; the flag's rise is", before + " " + (long)g.GameOverAt, "none 7");
            var a = new SweepStay(4, 0, false);
            a.NoteAsking(OtherId, 10);
            Eq(r, "stay: an ask is open until it lands or 60 s pass", a.Asking(OtherId, 69) + " " + a.Asking(OtherId, 70), "True False");
        }

        // ── the free moment (A4, A6; tools/ban_sweep/FREE-NOW.md) ───────────
        private static void Free(SelfTestResult r)
        {
            var s = new SweepStay(1, 0, false);
            int spectatorFree = 0;
            for (int bits = 0; bits < 32; bits++)
                if (FreeNow(true, (bits & 1) != 0, (bits & 2) != 0, (bits & 4) != 0, (bits & 8) != 0, (bits & 16) != 0, s, 0) == FreeVerdict.Free) spectatorFree++;
            Eq(r, "free (A6): a spectator is free in every state", spectatorFree + "/32", "32/32");
            Eq(r, "free: an FFA room, a tournament match: never, the own pick too",
               FreeNow(false, true, false, false, true, true, s, 0) + " " + FreeNow(false, false, true, false, true, true, s, 0), "Never Never");
            Eq(r, "free: a game running waits, through the own pick inside it", FreeNow(false, false, false, true, true, true, s, 0).ToString(), "Wait");
            Eq(r, "free: no game yet and the game scene not loaded: free", FreeNow(false, false, false, false, false, false, s, 0).ToString(), "Free");
            Eq(r, "free: no game yet, the game scene loaded, no own pick on: wait", FreeNow(false, false, false, false, true, false, s, 0).ToString(), "Wait");
            Eq(r, "free: no game yet and the own opening pick on: free", FreeNow(false, false, false, false, true, true, s, 0).ToString(), "Free");
            s.ObserveGameOver(true, 100);
            Eq(r, "free: after a game over, the own pick is free from 3 s on",
               FreeNow(false, false, false, false, true, true, s, 102.9) + " " + FreeNow(false, false, false, false, true, true, s, 103), "Wait Free");
            Eq(r, "free: after a game over, without the own pick it waits however long",
               FreeNow(false, false, false, false, true, false, s, 1000) + " " + FreeNow(false, false, false, false, false, false, s, 1000), "Wait Wait");
            Eq(r, "free: the next game running waits again", FreeNow(false, false, false, true, true, true, s, 200).ToString(), "Wait");
            Eq(r, "free (control): no stay waits", FreeNow(false, false, false, false, false, true, null, 0).ToString(), "Wait");
        }

        // ── the sweep (A3, A4, A6, A7) ──────────────────────────────────────
        private const string BannedBody = "{\"registered\":true,\"banned\":true,\"ban_reason\":\"made-up reason\"}";
        private const string NotBannedBody = "{\"registered\":true,\"banned\":false}";

        /// <summary>The asks of `plan`, made as GameStateWatcher makes them
        /// (the stay notes it, the book counts the sweep's ask, one shared
        /// request), each landed with `body` (null: the request failed).
        /// Returns the requests sent.</summary>
        private static int AskAndLand(SweepStay stay, ModCheckBook book, SweepPlan plan, double now, string body, double delay = 1)
        {
            int sent = 0;
            foreach (string id in plan.Ask)
            {
                stay.NoteAsking(id, now);
                book.NoteSweepAsk(id, now);
                long seq;
                if (!book.Join(id, now, null, out seq)) continue;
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
            var st = new SweepStay(1, 0, false);
            var p = PlanSweep(st, book, room, OwnId, FreeVerdict.Free, 0);
            Eq(r, "sweep: first sight asks once; the own id and ids that are not Steam ids never", string.Join(",", p.Ask).Replace(OtherId, "{other}") + " leave=" + Who(p.LeaveFor), "{other} leave=none");
            st.NoteAsking(OtherId, 0);
            book.NoteSweepAsk(OtherId, 0);
            long seq;
            book.Join(OtherId, 0, null, out seq);
            Eq(r, "sweep (A7): one request in flight per actor", PlanSweep(st, book, room, OwnId, FreeVerdict.Free, 2).Ask.Count.ToString(), "0");
            var a = ModCheckAnswer.Of(OtherId, true, BannedBody, 0, 3);
            book.Land(OtherId, seq, a);
            st.Land(a);
            Eq(r, "sweep (A3): a fresh banned answer of the stay leaves at a free moment", Who(PlanSweep(st, book, room, OwnId, FreeVerdict.Free, 4).LeaveFor), "{other}");

            // A new stay with the banned answer only remembered: it never
            // leaves on it; it asks anew. Then the deferral (A4).
            var s2 = new SweepStay(2, 10, false);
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
            var s3 = new SweepStay(3, 0, false);
            var b3 = new ModCheckBook();
            AskAndLand(s3, b3, PlanSweep(s3, b3, room, OwnId, FreeVerdict.Free, 0), 0, BannedBody, 40);
            p = PlanSweep(s3, b3, room, OwnId, FreeVerdict.Free, 41);
            Eq(r, "sweep (A7): a banned answer that lands 40 s after its ask never leaves; it is asked again", Who(p.LeaveFor) + " ask=" + p.Ask.Count, "none ask=1");

            // An FFA or tournament room: the other notice, never a leave, no asks.
            var s4 = new SweepStay(4, 100, false);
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
            var s5 = new SweepStay(5, 0, false);
            var b5 = new ModCheckBook();
            AskAndLand(s5, b5, PlanSweep(s5, b5, room, OwnId, FreeNow(true, false, false, true, true, false, s5, 0), 0), 0, BannedBody);
            Eq(r, "sweep (A6): a spectator leaves on a fresh banned answer while the game runs",
               Who(PlanSweep(s5, b5, room, OwnId, FreeNow(true, false, false, true, true, false, s5, 2), 2).LeaveFor), "{other}");

            // An actor who has gone; a not-banned answer at the free moment.
            var s6 = new SweepStay(6, 0, false);
            var b6 = new ModCheckBook();
            AskAndLand(s6, b6, PlanSweep(s6, b6, room, OwnId, FreeVerdict.Wait, 0), 0, BannedBody);
            PlanSweep(s6, b6, room, OwnId, FreeVerdict.Wait, 2);
            p = PlanSweep(s6, b6, new[] { OwnId }, OwnId, FreeVerdict.Free, 4);
            Eq(r, "sweep (A3): an actor who has gone causes no leave and is no longer deferred", Who(p.LeaveFor) + " deferred=" + s6.DeferredCount, "none deferred=0");
            var s7 = new SweepStay(7, 0, false);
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
                var sy = new SweepStay(10, 0, false);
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

        // ── the admin length step ───────────────────────────────────────────
        private static void Lengths(SelfTestResult r)
        {
            var sb = new StringBuilder();
            for (int i = 0; i < LengthIds.Length; i++) sb.Append(LengthIdMinutes(LengthIds[i])).Append(i + 1 < LengthIds.Length ? "," : "");
            Eq(r, "length: the seven choices in minutes (custom asks)", sb.ToString(), "1440,4320,10080,20160,43200,0,-1");
            Eq(r, "length: the labels match the ids one to one", (LengthLabels.Length == LengthIds.Length).ToString(), "True");
            int m;
            Eq(r, "custom: 7 days", CustomDaysToMinutes("7", out m) + " " + m, "True 10080");
            Eq(r, "custom: 3650 days is the server's ten years", CustomDaysToMinutes(" 3650 ", out m) + " " + m, "True 5256000");
            Eq(r, "custom: 0 is refused", CustomDaysToMinutes("0", out m).ToString(), "False");
            Eq(r, "custom: 3651 is refused", CustomDaysToMinutes("3651", out m).ToString(), "False");
            Eq(r, "custom: 1.5 is refused", CustomDaysToMinutes("1.5", out m).ToString(), "False");
            Eq(r, "custom: -1 is refused", CustomDaysToMinutes("-1", out m).ToString(), "False");
            Eq(r, "custom: empty is refused", CustomDaysToMinutes("", out m).ToString(), "False");
            Eq(r, "fragment: a new timed ban sends its minutes", DurationFragment(1440, false), ",\"duration_minutes\":1440");
            Eq(r, "fragment: a new permanent ban sends nothing", DurationFragment(0, false), "");
            Eq(r, "fragment: a length change to permanent sends null", DurationFragment(0, true), ",\"duration_minutes\":null");
            Eq(r, "fragment: a length change sends its minutes", DurationFragment(10080, true), ",\"duration_minutes\":10080");
            Eq(r, "lengthtext: the confirm names the choice", LengthText(10080) + "|" + LengthText(0) + "|" + LengthText(100 * 1440) + "|" + LengthText(1440),
               "1 week|Permanent|100 days|1 day");

            // C1 (BAN-R16): timed lengths only for a server that records them.
            var full = LengthOfferFor(ModCheckAnswer.Of(OtherId, true, "{\"registered\":true,\"banned\":false,\"ban_seconds_left\":null}", 0, 1));
            Eq(r, "offer (C1): an answer with ban_seconds_left offers every length", string.Join(",", full.Ids) + " note=" + (full.Note ?? "null"),
               string.Join(",", LengthIds) + " note=null");
            var perm = LengthOfferFor(ModCheckAnswer.Of(OtherId, true, "{\"registered\":true,\"ranked\":true,\"display_name\":\"x\",\"banned\":false}", 0, 1));
            Eq(r, "offer (C1): an answer without the key offers Permanent only, and says why",
               string.Join(",", perm.Labels) + "|" + string.Join(",", perm.Ids) + "|" + perm.Note,
               "Permanent|0|This server does not record ban lengths yet - only Permanent is offered.");
            var none = LengthOfferFor(ModCheckAnswer.Of(OtherId, false, "HTTP 503: {}", 0, 1));
            Eq(r, "offer (C1): no answer offers Permanent only, and says why",
               string.Join(",", none.Ids) + "|" + none.Note, "0|Ban lengths could not be checked - only Permanent is offered.");
            Eq(r, "offer (C1): an unreadable answer or none at all offers Permanent only",
               string.Join(",", LengthOfferFor(ModCheckAnswer.Of(OtherId, true, "<html>", 0, 1)).Ids) + " " + string.Join(",", LengthOfferFor(null).Ids), "0 0");

            // C2 (BAN-R16): what the server recorded, from its answer.
            Eq(r, "recorded (C2): the live server's answer (no end time) reads Permanent",
               RecordedLengthLine("{\"status\":\"banned\",\"steam_id\":\"" + OtherId + "\",\"reason\":\"r\"}", false), "Ban recorded by the server: Permanent");
            Eq(r, "recorded (C2): seconds_left is the length recorded",
               RecordedLengthLine("{\"status\":\"banned\",\"expires_at\":\"2026-11-16T00:00:00Z\",\"seconds_left\":86400}", false), "Ban recorded by the server: 1d 0h 0m");
            Eq(r, "recorded (C2): an end time without the seconds is shown as the server wrote it",
               RecordedLengthLine("{\"status\":\"updated\",\"expires_at\":\"2026-11-16T00:00:00Z\"}", true), "Ban length recorded by the server: 2026-11-16T00:00:00Z");
            Eq(r, "recorded (C2): a length change the server made permanent",
               RecordedLengthLine("{\"status\":\"updated\",\"expires_at\":null,\"seconds_left\":null}", true), "Ban length recorded by the server: Permanent");
            Eq(r, "recorded (C2): an answer that is not one object reads as no end time",
               RecordedLengthLine("ok", false) + "|" + RecordedLengthLine(null, true), "Ban recorded by the server: Permanent|Ban length recorded by the server: Permanent");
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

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
            };
            foreach (string u in allowed)
                Eq(r, "allow: " + u.Replace(Base, "").Replace(OwnId, "{own}") + " is sent", (AllowReason(u, OwnId) != null).ToString(), "True");
            string[] refused =
            {
                Base + "/api/v1/mod/check/" + OtherId, Base + "/api/v1/auth/steam", Base + "/api/v1/players/" + OwnId + "/stats",
                Base + "/api/v1/queue/join", Base + "/api/v1/mail/send", Base + "/api/v1/presence/ping", Base + "/api/v1/ban/meX",
                Base + "/api/v1/release-notes", Base + "/api/v1/ws/chat", "",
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

        // ── the sweep's cache ───────────────────────────────────────────────
        private static void Sweep(SelfTestResult r)
        {
            var c = new SweepCache();
            var ids = new[] { OtherId, OwnId, "photon_12", "unknown", "" };
            Eq(r, "sweep: first sight of an id in a room is due; own, photon and empty ids never", string.Join(",", c.Due("room-a", ids, OwnId, 0)).Replace(OtherId, "{other}"), "{other}");
            Eq(r, "sweep: one request per id at a time", c.Due("room-a", ids, OwnId, 1).Count.ToString(), "0");
            c.Answer(OtherId, false, 2);
            Eq(r, "sweep: an answer held is not asked again in the room", c.Due("room-a", ids, OwnId, 100).Count.ToString(), "0");
            Eq(r, "sweep: the next room within five minutes reuses it", c.Due("room-b", ids, OwnId, 200).Count.ToString(), "0");
            Eq(r, "sweep: after five minutes it is asked again", c.Due("room-b", ids, OwnId, 302).Count.ToString(), "1");
            c.Failed(OtherId, 303);
            Eq(r, "sweep: a failed ask waits 30 s", c.Due("room-b", ids, OwnId, 320).Count.ToString(), "0");
            Eq(r, "sweep: and is asked again after", c.Due("room-b", ids, OwnId, 334).Count.ToString(), "1");
            c.Answer(OtherId, true, 335);
            Eq(r, "sweep: a banned answer is known", c.KnownBanned(OtherId, 340).ToString(), "True");
            Eq(r, "sweep (control): it ages out with the cache", c.KnownBanned(OtherId, 336 + SweepCacheSeconds).ToString(), "False");
            c.FlagRoom("room-b");
            Eq(r, "sweep: a flagged room stays flagged", c.RoomFlagged("room-b").ToString(), "True");
            Eq(r, "sweep (control): another room is not flagged", c.RoomFlagged("room-a").ToString(), "False");
            var c2 = new SweepCache();
            c2.Due("room-a", new[] { OtherId }, OwnId, 0);
            Eq(r, "sweep: a request left in flight by the last room does not block the next room",
               c2.Due("room-c", new[] { OtherId }, OwnId, 5).Count.ToString(), "1");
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

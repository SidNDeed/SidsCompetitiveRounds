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
    ///   - the room sweep's cache: which ids are due a /mod/check;
    ///   - the admin length step's choices and the one request fragment that
    ///     carries a length.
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
        /// <summary>While on the fallback (the ban routes answered 404 or
        /// 503), how often the ban route is asked again.</summary>
        internal const double RouteRetrySeconds = 600.0;
        /// <summary>How long a room sweep's /mod/check answer is reused.</summary>
        internal const double SweepCacheSeconds = 300.0;
        /// <summary>After a /mod/check that failed, the wait before the same
        /// id is asked again.</summary>
        internal const double SweepRetrySeconds = 30.0;
        internal const int AppealSubjectMax = 120;
        internal const int AppealBodyMax = 2000;
        internal const int CustomDaysMin = 1;
        internal const int CustomDaysMax = 3650;
        /// <summary>The server's own bound on duration_minutes (ten years).</summary>
        internal const int DurationMinutesMax = 5256000;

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
            internal string ExpiresAt;     // null: permanent, or a server without the key
            internal long? SecondsLeft;    // null: permanent, or a server without the key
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
        /// never the PC's wall clock). Null stays null (permanent). Never
        /// below zero.</summary>
        internal static long? SecondsLeftNow(long? atAnswer, double answerAt, double now)
        {
            if (!atAnswer.HasValue) return null;
            double held = now - answerAt;
            if (held < 0 || double.IsNaN(held)) held = 0;
            long left = atAnswer.Value - (long)Math.Floor(held);
            return left < 0 ? 0 : left;
        }

        /// <summary>The time left as the player reads it: "Permanent" for no
        /// end time; under a minute in seconds; then minutes, hours and
        /// minutes, or days, hours and minutes (each unit rounded down, so a
        /// fresh one-day ban reads "23h 59m" a second after it starts).
        /// `translate` false gives the English (the admin screens' bodies are
        /// English).</summary>
        internal static string TimeLeftText(long? seconds, bool translate = true)
        {
            if (!seconds.HasValue) return translate ? I18n.Tr("Permanent") : "Permanent";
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
        /// Data deletion (ApiClient.DoDelete) never passes the check, by
        /// design, and the update downloads from GitHub are outside it; both
        /// are on the construction census's own list.</summary>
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

        // ── the room sweep's cache ──────────────────────────────────────────

        /// <summary>Which ids in a room are due a /mod/check, and which are
        /// known banned. An id is asked once when first seen in a room, unless
        /// an answer younger than SweepCacheSeconds is held (from this room or
        /// the last); while the room lasts it is asked again only when that
        /// answer ages out, so at most once per five minutes per id. A failed
        /// ask is retried after SweepRetrySeconds. One request per id at a
        /// time.</summary>
        internal sealed class SweepCache
        {
            private sealed class Entry { internal bool Banned; internal double At = double.NegativeInfinity; internal double FailedAt = double.NegativeInfinity; internal bool InFlight; }
            private readonly Dictionary<string, Entry> _ids = new Dictionary<string, Entry>(StringComparer.Ordinal);
            private string _room;
            private readonly HashSet<string> _flaggedRooms = new HashSet<string>(StringComparer.Ordinal);

            internal string Room => _room;

            /// <summary>The ids of this room that are due now (each is marked
            /// in flight; the caller asks them and reports each answer).</summary>
            internal List<string> Due(string room, IEnumerable<string> ids, string ownId, double now)
            {
                if (!string.Equals(room, _room, StringComparison.Ordinal))
                {
                    _room = room;
                    // A request from the last room may still land; it is kept
                    // as an answer (it is about the id, not the room) but
                    // stops counting as in flight here.
                    foreach (var e in _ids.Values) e.InFlight = false;
                }
                var due = new List<string>();
                if (ids == null) return due;
                foreach (string id in ids)
                {
                    if (!IsSteamId(id) || string.Equals(id, ownId, StringComparison.Ordinal)) continue;
                    Entry e;
                    if (!_ids.TryGetValue(id, out e)) { e = new Entry(); _ids[id] = e; }
                    if (e.InFlight) continue;
                    if (now - e.At < SweepCacheSeconds) continue;
                    if (now - e.FailedAt < SweepRetrySeconds) continue;
                    if (due.Contains(id)) continue;
                    e.InFlight = true;
                    due.Add(id);
                }
                return due;
            }

            internal void Answer(string id, bool banned, double now)
            {
                if (string.IsNullOrEmpty(id)) return;
                Entry e;
                if (!_ids.TryGetValue(id, out e)) { e = new Entry(); _ids[id] = e; }
                e.InFlight = false;
                e.Banned = banned;
                e.At = now;
            }

            internal void Failed(string id, double now)
            {
                Entry e;
                if (string.IsNullOrEmpty(id) || !_ids.TryGetValue(id, out e)) return;
                e.InFlight = false;
                e.FailedAt = now;
            }

            /// <summary>True when a held answer younger than the cache window
            /// says this id is banned.</summary>
            internal bool KnownBanned(string id, double now)
            {
                Entry e;
                return !string.IsNullOrEmpty(id) && _ids.TryGetValue(id, out e) && e.Banned
                       && now - e.At < SweepCacheSeconds;
            }

            /// <summary>Mark a room as holding a banned actor: from then on
            /// this client sends no disconnect report and no disconnect win
            /// for it. Kept for the rest of the process (a room name is not
            /// reused for another sitting), bounded to the last 64 rooms.</summary>
            internal void FlagRoom(string room)
            {
                if (string.IsNullOrEmpty(room)) return;
                if (_flaggedRooms.Count >= 64) _flaggedRooms.Clear();
                _flaggedRooms.Add(room);
            }

            internal bool RoomFlagged(string room)
            {
                return !string.IsNullOrEmpty(room) && _flaggedRooms.Contains(room);
            }
        }

        // ── the admin length step ───────────────────────────────────────────

        /// <summary>BAN-R14's choices, in order. The ids are minutes as the
        /// server reads duration_minutes; "0" is permanent and "custom" asks
        /// for a number of days. Labels are English: the admin screens'
        /// bodies are, and the picker translates its own chrome only.</summary>
        internal static readonly string[] LengthLabels =
            { "1 day", "3 days", "1 week", "2 weeks", "1 month (30 days)", "Permanent", "Custom number of days" };
        internal static readonly string[] LengthIds =
            { "1440", "4320", "10080", "20160", "43200", "0", "custom" };
        internal const string CustomLengthId = "custom";

        /// <summary>A picked id as minutes: 0 for permanent, -1 for "custom"
        /// or anything this list does not hold.</summary>
        internal static int LengthIdMinutes(string id)
        {
            if (string.IsNullOrEmpty(id) || id == CustomLengthId) return -1;
            for (int i = 0; i < LengthIds.Length; i++)
                if (LengthIds[i] == id)
                    return int.Parse(id, NumberStyles.None, CultureInfo.InvariantCulture);
            return -1;
        }

        /// <summary>The custom field: a whole number of days from 1 to 3650,
        /// surrounding spaces allowed; minutes out, or false.</summary>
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

        /// <summary>The length as the confirm states it (English).</summary>
        internal static string LengthText(int minutes)
        {
            if (minutes <= 0) return "Permanent";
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
        /// the reason member of POST /admin/ban. A NEW ban sends it only when
        /// timed (absent is permanent). A length CHANGE on an active ban always
        /// sends it: minutes, or an explicit null for permanent (the server
        /// tells null from absent). The signed string never includes it.</summary>
        internal static string DurationFragment(int minutes, bool change)
        {
            if (minutes > 0)
            {
                int m = minutes > DurationMinutesMax ? DurationMinutesMax : minutes;
                return ",\"duration_minutes\":" + m.ToString(CultureInfo.InvariantCulture);
            }
            return change ? ",\"duration_minutes\":null" : "";
        }

        /// <summary>The seconds_left member of one admin list row's chunk (an
        /// integer, or null / absent for permanent). The chunk is the row's
        /// text as ApiClient's row splitter cut it, not a whole object, so
        /// this reads the member by its quoted key: an escaped quote in a
        /// reason cannot form `"seconds_left":`.</summary>
        internal static bool ChunkHasKey(string chunk, string key)
        {
            // The quoted key followed by a colon: inside a string value every
            // quote is escaped, so `\"key\":` there never matches.
            return !string.IsNullOrEmpty(chunk) && !string.IsNullOrEmpty(key)
                   && chunk.IndexOf("\"" + key + "\":", StringComparison.Ordinal) >= 0;
        }

        internal static long? ChunkLong(string chunk, string key)
        {
            if (string.IsNullOrEmpty(chunk) || string.IsNullOrEmpty(key)) return null;
            string pat = "\"" + key + "\":";
            int i = chunk.IndexOf(pat, StringComparison.Ordinal);
            if (i < 0) return null;
            i += pat.Length;
            while (i < chunk.Length && (chunk[i] == ' ' || chunk[i] == '\t')) i++;
            int start = i;
            if (i < chunk.Length && chunk[i] == '-') i++;
            while (i < chunk.Length && chunk[i] >= '0' && chunk[i] <= '9') i++;
            if (i == start) return null;
            long v;
            return long.TryParse(chunk.Substring(start, i - start), NumberStyles.AllowLeadingSign,
                                 CultureInfo.InvariantCulture, out v) ? v : (long?)null;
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
                return I18n.Tr("Too many messages to the admins.") + " " + wait + " "
                       + I18n.Tr("Limits: one message every 10 minutes and five a day.");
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

"""Account deletion clears every identity-bearing column of the players row.

delete_player_data anonymises the players row in place (it never deletes it),
so every row elsewhere keyed by players.id -- gold_transactions, player_items,
music_album_refund_archive -- resolves to this row after a deletion. What the
row still holds is therefore what those rows can be tied back to.

The census: every column of players, as the full replayed schema has it, is
classed below as IDENTITY (it names, or links to, the person) or as one of the
other classes. A column that appears and is in no class fails
test_every_players_column_is_classed until someone classes it. Then the live
case fills every IDENTITY column with a distinct value, deletes the account
through the route's own function, and proves that no filled value survives
anywhere in the row.

Runs on the connect-failure lane's full schema (CF_TEST_PG_DSN, cf_pg.case).
"""
import asyncio
import hashlib
import hmac
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))
sys.path.insert(0, HERE)

import main  # noqa: E402

SECRET = "deletion-census-secret"

# Names, links to the person, or content they made that identifies them.
IDENTITY = {
    "steam_id", "display_name", "discord_id", "discord_username", "discord_display_name",
    # the player-card portrait units: the uploaded picture's hash and its
    # descriptor, the Steam picture's hash and the Steam avatar reference
    "pc_game_portrait_hash", "pc_game_portrait_descriptor",
    "pc_steam_portrait_hash", "pc_steam_avatar_ref",
}
# Not identity: the surrogate key, counters, totals, records, ratings flags.
STATS = {
    "id", "total_xp", "ranked_dc_count", "gold_earned", "gold_spent", "bullets_fired",
    "bullets_hit", "blocks_activated", "blocks_successful", "team_gold_earned",
    "team_xp_earned", "keys_pressed_total", "active_seconds_total", "consecutive_sweeps",
    "casual_win_streak", "ffa_gold_earned", "ffa_xp_earned", "record_max_single_hit",
    "record_max_health", "record_bounce_kill", "casual_dc_count", "pc_shards",
    "pc_settings_revision", "pc_trades_generation", "pc_steam_portrait_fail",
    "pc_steam_attempt", "pc_motion_day_count",
}
# Not identity: timestamps of activity and schedules (no value names anyone).
TIMES = {
    "first_seen", "last_seen", "deleted_at", "mod_seen_at", "steam_auth_seen_at",
    "presence_seen_at", "pc_opted_out_at", "pc_game_portrait_at",
    "pc_game_portrait_locked_until", "pc_steam_portrait_at", "pc_steam_portrait_next_at",
    "pc_motion_at", "pc_motion_day",
}
# Not identity: preferences and enumerated settings.
SETTINGS = {
    "ranked_enabled", "hide_gold", "appear_offline", "show_discord", "allow_spectators",
    "mail_from", "pref_same_cards", "pc_collection_public", "pc_announce",
    "pc_portrait_source", "pc_trades_open", "mail_discord_relay", "mod_version",
}
# Not identity: shop item ids of equipped cosmetics.
COSMETICS = {
    "active_title_id", "active_trail_id", "active_color_id", "nametag_style_ids",
    "active_color_ids", "active_player_color_id", "active_cursor_color_id",
    "active_player_effect_id", "active_dance_id",
}
CLASSES = (IDENTITY, STATS, TIMES, SETTINGS, COSMETICS)

STEAM = "413000000001"   # digits: the deletion acts only on ids main._mod_target_ok admits
FILL = {
    "display_name": "dc413 display",
    "discord_id": "dc413discordid",
    "discord_username": "dc413discorduser",
    "discord_display_name": "dc413discorddisplay",
    "pc_game_portrait_hash": "dc413" + "a" * 59,
    "pc_game_portrait_descriptor": "dc413descriptor",
    "pc_steam_portrait_hash": "dc413" + "b" * 59,
    "pc_steam_avatar_ref": "dc413avatarref",
}


def test_the_classes_are_disjoint():
    seen = set()
    for c in CLASSES:
        assert not (seen & c), sorted(seen & c)
        seen |= c


def _case(body):
    import cf_pg
    cf_pg.require_live_pg()

    async def inside():
        async with cf_pg.case("dc413") as (c, sm):
            return await body(c.conn, sm)
    return asyncio.run(inside())


def test_every_players_column_is_classed():
    async def body(conn, _sm):
        rows = await conn.fetch(
            "SELECT column_name FROM information_schema.columns"
            " WHERE table_schema = current_schema() AND table_name = 'players'")
        return {r["column_name"] for r in rows}
    cols = _case(body)
    classed = set().union(*CLASSES)
    assert cols - classed == set(), ("unclassed players columns", sorted(cols - classed))
    assert classed - cols == set(), ("classed columns the schema lacks", sorted(classed - cols))


def test_deletion_clears_every_identity_column(monkeypatch):
    import cf_asm
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", SECRET)
    monkeypatch.delenv("STEAM_WEB_API_KEY", raising=False)

    async def body(conn, sm):
        pid = await conn.fetchval(
            "INSERT INTO players (steam_id, display_name) VALUES ($1, $2) RETURNING id",
            STEAM, FILL["display_name"])
        for h in (FILL["pc_game_portrait_hash"], FILL["pc_steam_portrait_hash"]):
            await conn.execute(
                "INSERT INTO pc_portraits (hash, bytes, content_type, width, height)"
                " VALUES ($1, $2, 'image/png', 8, 8)", h, b"dc413")
        sets =", ".join("%s = $%d" % (c, i + 2) for i, c in enumerate(FILL))
        await conn.execute("UPDATE players SET %s WHERE id = $1" % sets, pid, *FILL.values())
        filled = await conn.fetchrow(
            "SELECT %s FROM players WHERE id = $1" % ", ".join(sorted(IDENTITY)), pid)
        sig = hmac.new(SECRET.encode(), ("delete:%s" % STEAM).encode(),
                       hashlib.sha256).hexdigest()
        async with sm() as db:
            await main.delete_player_data(STEAM, cf_asm.FakeRequest(), sig=sig, _slot=None, db=db)
        after = await conn.fetchrow(
            "SELECT %s, deleted_at FROM players WHERE id = $1" % ", ".join(sorted(IDENTITY)), pid)
        whole = await conn.fetchval("SELECT CAST(p AS text) FROM players p WHERE id = $1", pid)
        # the two pictures are released to the janitor, which deletes a blob
        # after its grace; the deletion path itself never deletes one
        released = await conn.fetchval(
            "SELECT count(*) FROM pc_portraits WHERE hash = ANY($1::text[])"
            " AND unreferenced_since IS NOT NULL",
            [FILL["pc_game_portrait_hash"], FILL["pc_steam_portrait_hash"]])
        return dict(filled), dict(after), whole, released

    filled, after, whole, released = _case(body)
    assert released == 2, released
    # the fixture really filled every identity column (a control: a column
    # left NULL here would pass the check below without proving anything)
    assert all(filled[c] is not None for c in IDENTITY), filled
    assert after["deleted_at"] is not None
    survived = {c: after[c] for c in IDENTITY if after[c] == filled[c]}
    assert survived == {}, survived
    leaked = [c for c in IDENTITY if str(filled[c]) in whole]
    assert leaked == [], leaked


# -- the display name in the other tables ---------------------------------------
#
# Every column that is made to hold a player's or a moderator's display name, and what the
# deletion does with it. Copies inside JSON or text have no column of their own; the case
# below fills those by hand (admin_actions.details, artist_actions.detail, the reason of a
# mute); tournament_notices.payload and pending_channel_posts.content have cases of their own. The report journals and the quarantine: test_series_deleted_left_pg.py and
# test_ffa_deleted_left_pg.py.
NAME_COLUMNS = {
    ("players", "display_name"), ("players", "discord_display_name"),       # IDENTITY above
    ("ranked_queue", "display_name"), ("team_queue", "display_name"),       # the row goes
    ("ovt_queue", "display_name"), ("ffa_queue", "display_name"),
    ("chat_messages", "display_name"), ("player_bans", "display_name_at_ban"),  # rewritten
    ("bug_reports", "display_name"), ("bug_report_events", "actor_name"),   # _DELETION_NAME_SQL
    ("artist_users", "display_name"), ("admin_alerts", "admin_name"),
    ("bridge_mutes", "display_name"),
}


def test_every_display_name_column_is_known():
    """A new column with a name in it fails here until the deletion takes care of it."""
    async def body(conn, _sm):
        rows = await conn.fetch(
            "SELECT c.table_name, c.column_name FROM information_schema.columns c"
            "  JOIN information_schema.tables t USING (table_schema, table_name)"
            " WHERE c.table_schema = current_schema() AND t.table_type = 'BASE TABLE'"
            "   AND (c.column_name LIKE '%display_name%' OR c.column_name IN"
            "        ('actor_name', 'admin_name', 'player_name', 'opponent_name', 'sender_name'))")
        return {(r["table_name"], r["column_name"]) for r in rows}
    found = _case(body)
    assert found - NAME_COLUMNS == set(), ("a name the deletion does not know of", sorted(found - NAME_COLUMNS))
    assert NAME_COLUMNS - found == set(), ("the schema has no such column", sorted(NAME_COLUMNS - found))


def test_deletion_takes_the_display_name_out_of_every_row_beside_an_id(monkeypatch):
    """One row of each kind for the account that goes and one for another account. After
    the deletion the first name is in no row of any of these tables and every row still
    stands; the second account's rows are as they were."""
    import cf_asm
    import json
    import uuid
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", SECRET)
    monkeypatch.delenv("STEAM_WEB_API_KEY", raising=False)
    who = {"gone": (STEAM, "413000000000000002", "dc413 goes away"),
           "stays": ("413000000003", "413000000000000004", "dc413 stays here")}
    tables = ("bug_reports", "bug_report_events", "artist_users", "admin_alerts",
              "bridge_mutes", "chat_mutes", "admin_actions", "tournament_notices", "artist_actions")

    async def seed(conn, pid, steam, discord, name):
        bug = await conn.fetchval(
            "INSERT INTO bug_reports (player_id, steam_id, display_name, description)"
            " VALUES ($1, $2, $3, 'text') RETURNING id", pid, steam, name)
        await conn.execute(
            "INSERT INTO bug_report_events (bug_report_id, actor_steam_id, actor_name, event_type)"
            " VALUES ($1, $2, $3, 'comment')", bug, steam, name)
        await conn.execute("INSERT INTO artist_users (steam_id, display_name) VALUES ($1, $2)", steam, name)
        await conn.execute(
            "INSERT INTO admin_alerts (admin_steam_id, admin_name, category, message)"
            " VALUES ($1, $2, 'info', 'text')", steam, name)
        await conn.execute(
            "INSERT INTO bridge_mutes (platform, platform_user_id, display_name, muted_by, reason)"
            " VALUES ('discord', $1, $2, 'system', 'text')", discord, name)
        await conn.execute(
            "INSERT INTO bridge_mutes (platform, platform_user_id, muted_by, reason)"
            " VALUES ('discord', '413000000000000009', $1, $2)", "discord:" + discord, "via Discord by " + name)
        await conn.execute(
            "INSERT INTO chat_mutes (steam_id, muted_by_steam_id, reason) VALUES ('413000000009', $1, $2)",
            "discord:" + discord, "via Discord by " + name)
        for admin, details in (
                ("413000000009", {"author_steam_id": steam, "author_display_name": name}),
                ("413000000009", {"author_discord_id": discord, "author_display_name": name}),
                ("discord:" + discord, {"actor": "discord:" + discord, "actor_name": name})):
            await conn.execute(
                "INSERT INTO admin_actions (admin_steam_id, action, details) VALUES ($1, 'x', $2::jsonb)",
                admin, json.dumps(details))
        await conn.execute(
            "INSERT INTO artist_actions (artist_steam_id, action, target, detail)"
            " VALUES ('413000000009', 'gift', 'sku', $1)", f"to {steam} ({name})")   # artist_gift's text

    async def dump(conn):
        return {t: sorted(r["x"] for r in await conn.fetch("SELECT CAST(t AS text) AS x FROM %s t" % t))
                for t in tables}

    async def body(conn, sm):
        ids = {}
        for key, (steam, discord, name) in who.items():
            ids[key] = await conn.fetchval(
                "INSERT INTO players (steam_id, display_name, discord_id) VALUES ($1, $2, $3) RETURNING id",
                steam, name, discord)
            await seed(conn, ids[key], steam, discord, name)
        # a match of the two: each is told the other's name; the other one's notice stays
        tid = uuid.uuid4()
        await conn.execute(
            "INSERT INTO tournaments (id, kind, status, default_start_ts, lock_at)"
            " VALUES ($1, 'async', 'completed', NOW(), NOW())", tid)
        signup = {}
        for key, pid in ids.items():
            signup[key] = uuid.uuid4()
            await conn.execute(
                "INSERT INTO tournament_signups (id, tournament_id, player_id, is_speculative)"
                " VALUES ($1, $2, $3, FALSE)", signup[key], tid, pid)
        mid = uuid.uuid4()
        await conn.execute(
            "INSERT INTO tournament_matches (id, tournament_id, round, bracket_side, slot_idx,"
            " p1_signup_id, p2_signup_id, status, prereq_match_ids, prereq_roles,"
            " early_ok_signup_ids, is_bye) VALUES ($1, $2, 1, 'W', 0, $3, $4, 'completed',"
            " '{}', '{}', '{}', FALSE)", mid, tid, signup["gone"], signup["stays"])
        await conn.execute(
            "INSERT INTO tournament_notices (tournament_id, player_id, notice_type, payload)"
            " VALUES ($1, $2, 'deadline_checkin', $3)", tid, ids["stays"], json.dumps(
                {"match_id": str(mid), "opponent_name": who["gone"][2], "n": 1}))
        before = await dump(conn)
        sig = hmac.new(SECRET.encode(), ("delete:%s" % STEAM).encode(), hashlib.sha256).hexdigest()
        async with sm() as db:
            await main.delete_player_data(STEAM, cf_asm.FakeRequest(), sig=sig, _slot=None, db=db)
        notice = await conn.fetchval("SELECT payload FROM tournament_notices WHERE player_id = $1", ids["stays"])
        return before, await dump(conn), notice

    before, after, notice = _case(body)
    gone, stays = who["gone"][2], who["stays"][2]
    for table in tables:
        assert any(gone in x for x in before[table]), ("fixture: no name in", table)
        assert [x for x in after[table] if gone in x] == [], ("RED BEFORE: the name stays in", table)
        assert len(after[table]) == len(before[table]), table
        # the other account's rows, word for word
        assert [x for x in after[table] if stays in x] == [x for x in before[table] if stays in x], table
    told = json.loads(notice)
    assert told["opponent_name"] == "[Deleted User]" and told["n"] == 1, told


# -- what the bot tells the others of a tournament ------------------------------

async def _bracket(conn, sm, signed, first, second, decided):
    """Two first-round matches and their final; first is over (its first player won) and
    second is over too when decided, else ready with a deadline. The notices are the
    writer's own (tournaments.py)."""
    import uuid
    import tournaments
    from models import Tournament, TournamentMatch
    tid, mids = uuid.uuid4(), [uuid.uuid4() for _ in range(3)]
    await conn.execute(
        "INSERT INTO tournaments (id, kind, status, default_start_ts, lock_at)"
        " VALUES ($1, 'async', 'running', NOW(), NOW())", tid)
    seat = {}
    for key in first + second:
        seat[key] = uuid.uuid4()
        await conn.execute(
            "INSERT INTO tournament_signups (id, tournament_id, player_id, is_speculative)"
            " VALUES ($1, $2, $3, FALSE)", seat[key], tid, signed[key])
    rows = [(mids[0], 1, 0, first, "completed", seat[first[0]], [], []),
            (mids[1], 1, 1, second, "completed" if decided else "ready",
             seat[second[0]] if decided else None, [], []),
            (mids[2], 2, 0, (None, None), "pending", None, mids[:2], ["W", "W"])]
    for mid, rnd, slot, pair, status, winner, feeders, roles in rows:
        await conn.execute(
            "INSERT INTO tournament_matches (id, tournament_id, round, bracket_side, slot_idx,"
            " p1_signup_id, p2_signup_id, status, winner_signup_id, prereq_match_ids, prereq_roles,"
            " early_ok_signup_ids, is_bye, deadline_at) VALUES ($1, $2, $3, 'W', $4, $5, $6, $7, $8,"
            " $9::uuid[], $10::text[], '{}', FALSE, NOW() + interval '10 hours')",
            mid, tid, rnd, slot, seat.get(pair[0]), seat.get(pair[1]), status, winner, feeders, roles)
    async with sm() as db:
        t = await db.get(Tournament, tid)
        await tournaments._enqueue_match_completion_notices(db, await db.get(TournamentMatch, mids[0]))
        if not decided:
            await tournaments._enqueue_match_ready_notices(db, t, await db.get(TournamentMatch, mids[1]))
            await tournaments._enqueue_deadline_checkin_notices(db, t)
        await db.commit()
    await conn.execute("UPDATE tournaments SET status = 'completed' WHERE id = $1", tid)
    return tid


def test_a_tournament_notice_loses_the_deleted_opponents_name_and_no_other(monkeypatch):
    """Four brackets of A, who deletes the account, and B, C, D. B won the first match of
    each. A notice names the NEXT opponent, and its match_id is the match that is over."""
    import cf_asm
    import json
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", SECRET)
    monkeypatch.delenv("STEAM_WEB_API_KEY", raising=False)
    names = {k: "dc413 player %s" % k for k in "ABCD"}

    async def body(conn, sm):
        ids = {}
        for n, k in enumerate("ABCD"):
            ids[k] = await conn.fetchval(
                "INSERT INTO players (steam_id, display_name) VALUES ($1, $2) RETURNING id",
                STEAM if k == "A" else "41300000001%d" % n, names[k])
        tids = {
            "beat_A_next_C": await _bracket(conn, sm, ids, "BA", "CD", True),
            "beat_D_next_A": await _bracket(conn, sm, ids, "BD", "AC", True),
            "beat_D_waits_for_A": await _bracket(conn, sm, ids, "BD", "AC", False),
            "beat_A_waits_for_others": await _bracket(conn, sm, ids, "BA", "CD", False)}
        who = {str(v): k for k, v in ids.items()}

        async def told():
            return {(label, who[str(r["player_id"])], r["notice_type"]): json.loads(r["payload"])
                    for label, tid in tids.items() for r in await conn.fetch(
                        "SELECT player_id, notice_type, payload FROM tournament_notices"
                        " WHERE tournament_id = $1", tid)}
        before = await told()
        sig = hmac.new(SECRET.encode(), ("delete:%s" % STEAM).encode(), hashlib.sha256).hexdigest()
        async with sm() as db:
            await main.delete_player_data(STEAM, cf_asm.FakeRequest(), sig=sig, _slot=None, db=db)
        tomb = await conn.fetchval("SELECT steam_id FROM players WHERE id = $1", ids["A"])
        return before, await told(), tomb

    before, after, tomb = _case(body)
    gone = {"opponent_name": "[Deleted User]", "opponent_steam_id": tomb}
    want = {
        ("beat_D_next_A", "B", "match_won_next_ready"): gone,
        ("beat_D_waits_for_A", "B", "match_won_waiting"): {"waiting_on": "TBD"},
        ("beat_D_waits_for_A", "C", "match_ready"): gone,
        ("beat_D_waits_for_A", "C", "deadline_checkin"): {"opponent_name": "[Deleted User]"},
    }
    # the fixture: the writer wrote the notices this is about, with the names in them
    for key in want:
        assert names["A"] in json.dumps(before.get(key)), ("fixture", key, sorted(before))
    assert before[("beat_A_next_C", "B", "match_won_next_ready")]["opponent_name"] == names["C"]
    assert before[("beat_A_waits_for_others", "B", "match_won_waiting")]["waiting_on"] == \
        "%s vs %s" % (names["C"], names["D"])
    assert set(after) == set(before)
    for key, payload in after.items():
        assert payload == {**before[key], **want.get(key, {})}, \
            ("RED BEFORE: A's name stays, or another opponent's is overwritten", key, before[key], payload)


# -- the posts for staff that are not sent yet ----------------------------------

def test_an_unsent_post_for_staff_loses_the_name_beside_the_id(monkeypatch):
    """The api's own post of a mail case, '**NAME** (`ID`)'. Not sent: the bot sends it
    without the name. Sent: the row stays, because the bot does not write a post again when
    it changes. A name with stars in it, and another sender's post, which stays as it is."""
    import cf_asm
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", SECRET)
    monkeypatch.delenv("STEAM_WEB_API_KEY", raising=False)
    name = "dc413 **goes* away*"

    async def body(conn, sm):
        posts, pids = {}, {}
        for steam, shown in ((STEAM, name), ("413000000003", "dc413 stays here")):
            pids[steam] = await conn.fetchval(
                "INSERT INTO players (steam_id, display_name) VALUES ($1, $2) RETURNING id", steam, shown)
            async with sm() as db:
                await main._mail_spam_case(
                    db, {"id": pids[steam], "steam_id": steam, "display_name": shown}, message_id=None,
                    subject="**a** subject", body="text", same_body=9, bulk_hour=0, censor_hits=0)
                await db.commit()
            posts[steam] = dict(await conn.fetchrow(
                "SELECT id, content FROM pending_channel_posts"
                " WHERE strpos(content, '(`' || $1::text || '`)') > 0", steam))
        sent = await conn.fetchval(
            "INSERT INTO pending_channel_posts (channel_id, content, posted_at)"
            " VALUES ('1', $1, NOW()) RETURNING id", posts[STEAM]["content"])
        sig = hmac.new(SECRET.encode(), ("delete:%s" % STEAM).encode(), hashlib.sha256).hexdigest()
        async with sm() as db:
            await main.delete_player_data(STEAM, cf_asm.FakeRequest(), sig=sig, _slot=None, db=db)
        tomb = await conn.fetchval("SELECT steam_id FROM players WHERE id = $1", pids[STEAM])
        now = {r["id"]: r["content"] for r in await conn.fetch("SELECT id, content FROM pending_channel_posts")}
        return posts, sent, tomb, now

    posts, sent, tomb, now = _case(body)
    mine, other = posts[STEAM], posts["413000000003"]
    shown = "**%s** (`%s`)" % (main._dtext.escape_name(name, 64), STEAM)
    assert shown in mine["content"], ("fixture: the post's form", mine["content"])
    assert now[mine["id"]] == mine["content"].replace(shown, "**[Deleted User]** (`%s`)" % tomb), \
        ("RED BEFORE: the post goes out with the name", now[mine["id"]])
    assert now[sent] == mine["content"] and now[other["id"]] == other["content"]

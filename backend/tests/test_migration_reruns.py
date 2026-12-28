"""Every migration this delta adds, APPLIED TWICE against a real PostgreSQL.

A migration that "is idempotent" is a claim about what happens on the SECOND
run, and nothing but a second run settles it (#313/#340: a migration is not
reviewed until its statements have RUN). Reading the file tells you the
statements are guarded; it does not tell you whether the guards fired, whether
a guarded statement still rewrote every row, or whether a DROP-then-ADD
quietly replaced an object that was already correct.

WHAT "A NO-OP" IS MEASURED AS HERE, and why it is not a row count:

  * VALUE + VERSION. Each table is fingerprinted as the multiset of
    ``row::text || '|' || row.xmin``. ``xmin`` is the transaction that last
    wrote the row, so an UPDATE that sets a column to the value it already
    held -- the exact shape of ``ON CONFLICT DO UPDATE SET x = EXCLUDED.x`` --
    changes the fingerprint even though every value is unchanged and every
    "expected N rows" assertion still passes. That is the defect these tests
    exist to catch, and a value-only hash cannot see it.
  * OBJECT IDENTITY. Constraints and indexes are fingerprinted by OID.
    ``DROP CONSTRAINT IF EXISTS`` followed by ``ADD CONSTRAINT`` ends in a
    state that reads as identical and is not: a new OID means the table was
    locked and revalidated. A re-run that takes an ACCESS EXCLUSIVE lock on a
    live table is not a no-op, whatever the final state says.

Each migration runs in its own throwaway SCHEMA, created and dropped by the
test, so the cluster this points at keeps nothing afterwards. The migrations
ask `current_schema()` rather than hardcoding `public`, which is what makes
that possible.

RUNNING IT
----------
    SCR_MIGRATION_TEST_PG_DSN="postgresql://postgres@127.0.0.1:55432/wavebctest" \\
        python -m pytest backend/tests/test_migration_reruns.py -q

Without the DSN these tests FAIL rather than skip. A skip here is a run that
proved nothing while reporting exit 0, which is how a whole gated module can
sit dead for releases (#342: a check that cannot fail). To waive the coverage
deliberately -- an ordinary unit run on a machine with no cluster -- set
SCR_MIGRATION_TEST_PG_OPTOUT=1 and the failures become named skips.
"""
import asyncio
import datetime as _dt
import hashlib
import os
import re
import sys
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import title_ladders_lane_schema as _lane  # noqa: E402
import d2_seed  # noqa: E402
import d2_seed_data  # noqa: E402
import finding_first_found as fff  # noqa: E402
import flag_unfound_pg as fuf  # noqa: E402
import release_module_id_pg as rmi  # noqa: E402

try:
    import asyncpg
except ImportError:                                    # pragma: no cover
    asyncpg = None

SQL_DIR = Path(__file__).resolve().parents[1] / "sql"

DSN_VAR = "SCR_MIGRATION_TEST_PG_DSN"
OPTOUT_VAR = "SCR_MIGRATION_TEST_PG_OPTOUT"
DSN = (os.environ.get(DSN_VAR) or "").replace("postgresql+asyncpg://", "postgresql://")
OPTOUT = os.environ.get(OPTOUT_VAR) == "1"


@pytest.fixture(autouse=True)
def _require_live_pg():
    """Fail, not skip, when the cluster is missing and nobody said to waive it.

    The default polarity is the whole point. `pytest.mark.skipif(not DSN)`
    reports "N skipped, exit 0", which every summary that counts pass/fail
    reads as a clean run -- and a near-miss variable name produces exactly
    that with the variable apparently set.
    """
    if DSN and asyncpg is not None:
        return
    if OPTOUT:
        pytest.skip(
            "%s is unset and %s=1: migration re-run coverage deliberately waived "
            "for this run." % (DSN_VAR, OPTOUT_VAR))
    if asyncpg is None:
        pytest.fail(
            "asyncpg is not installed, so the migration re-run coverage did not "
            "run. Install it, or set %s=1 to waive it deliberately." % OPTOUT_VAR)
    pytest.fail(
        "%s is unset, so no migration in this delta was applied even once -- "
        "let alone twice. Point it at a throwaway cluster (see this module's "
        "docstring), or set %s=1 to waive the coverage deliberately."
        % (DSN_VAR, OPTOUT_VAR))


def _run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


# ── Prerequisites, per migration ────────────────────────────────────────────
#
# Only what the file under test actually references. Kept minimal on purpose:
# a prerequisite block that drifts into being a copy of the whole schema is a
# second source of truth for it.

def _contrib_tables_prereq():
    """401's prerequisites: `players` and the two contribution tables exactly
    as 370 and 390 create them (their CREATE TABLE statements read out of
    those files, not retyped), with one stored row in each, so the second
    run is measured beside rows the first run's ADD COLUMN left NULL."""
    out = ["CREATE TABLE players (id UUID PRIMARY KEY);",
           "INSERT INTO players (id) VALUES ('00000000-0000-0000-0000-0000000004a1'), "
           "('00000000-0000-0000-0000-0000000004b2');"]
    for name, table in (("370_card_evidence.sql", "card_contrib"),
                        ("390_combat_evidence.sql", "combat_contrib")):
        text = (SQL_DIR / name).read_text(encoding="utf-8")
        found = re.search(r"CREATE TABLE IF NOT EXISTS %s \(.*?\n\);" % table, text, re.S)
        assert found, (name, table)
        out.append(found.group(0))
    out.append(
        "INSERT INTO card_contrib (stable_game_key, pair_lo, pair_hi, recorder_player_id, "
        "subject_player_id, source, coverage, deal_profile, rules_rev, utc_day, match_id) "
        "VALUES ('k401', '00000000-0000-0000-0000-0000000004a1', "
        "'00000000-0000-0000-0000-0000000004b2', '00000000-0000-0000-0000-0000000004a1', "
        "'00000000-0000-0000-0000-0000000004a1', 'self', 'one', 'prof', 'r1', "
        "DATE '2026-11-01', gen_random_uuid());")
    out.append(
        "INSERT INTO combat_contrib (stable_game_key, pair_lo, pair_hi, subject_player_id, "
        "source, utc_day) VALUES ('k401', '00000000-0000-0000-0000-0000000004a1', "
        "'00000000-0000-0000-0000-0000000004b2', '00000000-0000-0000-0000-0000000004a1', "
        "'self', DATE '2026-11-01');")
    return "\n".join(out)


def _one_statement(name, pattern):
    """The one statement of backend/sql/<name> that `pattern` matches, read
    out of the file rather than retyped."""
    found = re.findall(pattern, (SQL_DIR / name).read_text(encoding="utf-8"), re.S)
    assert len(found) == 1, (name, pattern, len(found))
    return found[0]


def _shop_items_table():
    """shop_items as the primary's catalogue held it on 2026-10-01: the
    statement in title_ladders_lane_schema.BASE. It has every column that
    398, 399 and their d2 seeds name, except the one 397 adds, and 147's
    catalog_ready DEFAULT TRUE."""
    found = re.findall(r"CREATE TABLE shop_items \(.*?\);", _lane.BASE, re.S)
    assert len(found) == 1, ("title_ladders_lane_schema.BASE: shop_items", len(found))
    return found[0]


_F148 = "148_cosmetic_placement_and_macro_evidence.sql"


def _shop_release_prereq():
    """What 398 and 399 read: shop_items (_shop_items_table); artist_users as
    109 creates it; cosmetic_submissions as 114 creates it, with the columns
    147, 148 and 204 add; and 148's two shop_items triggers, each statement
    read out of its file. The insert gate holds a new face unpublished: the
    d2 seeds' face rows rely on it, since 147's catalog_ready default is
    TRUE. The flip trigger, when a row's catalog_ready turns TRUE, stamps
    released_at where it is unset and, where the row has an approved
    submission, that submission's approved revision as the published one."""
    out = [_shop_items_table(),
           _one_statement("109_artists_and_channel_posts.sql",
                          r"CREATE TABLE IF NOT EXISTS artist_users \(.*?\n\);"),
           _one_statement("114_cosmetic_submissions_and_new_artists.sql",
                          r"CREATE TABLE IF NOT EXISTS cosmetic_submissions \(.*?\n\);"),
           _one_statement("147_cosmetic_scale_and_catalog_gate.sql",
                          r"ALTER TABLE cosmetic_submissions\s+ADD COLUMN IF NOT EXISTS render_scale .*?;"),
           _one_statement(_F148, r"ALTER TABLE cosmetic_submissions\s+ADD COLUMN IF NOT EXISTS "
                                 r"render_offset_x .*?submission_fingerprint VARCHAR\(64\);")]
    text = (SQL_DIR / "204_cosmetic_animation_frames.sql").read_text(encoding="utf-8")
    for line in ("ALTER TABLE cosmetic_submissions ADD COLUMN IF NOT EXISTS frame_count "
                 "INTEGER NOT NULL DEFAULT 1;",
                 "ALTER TABLE cosmetic_submissions ADD COLUMN IF NOT EXISTS anim_fps REAL;"):
        assert text.count(line) == 1, ("204_cosmetic_animation_frames.sql", line)
        out.append(line)
    for function, trigger in (("gate_new_face_shop_item", "trg_gate_new_face_shop_item"),
                              ("stamp_shop_item_catalog_release", "trg_shop_item_catalog_release")):
        out.append(_one_statement(_F148, r"CREATE OR REPLACE FUNCTION %s\(\).*?\n\$\$;" % function))
        out.append(_one_statement(_F148, r"CREATE TRIGGER %s\b.*?;" % trigger))
    return "\n".join(out)


def _398_prereq():
    """_shop_release_prereq, then 397 (the column and the provenance table
    398 writes), then the catalog chain's d2 seed for 398 with its art
    expanded from the repo's PNGs (d2_seed.expand): the five faces' shop
    rows, unpublished with the approval placeholder, and their approved
    submissions. 398's first run publishes all five."""
    return "\n".join((
        _shop_release_prereq(),
        (SQL_DIR / "397_shop_item_min_client_version.sql").read_text(encoding="utf-8"),
        d2_seed.expand(d2_seed_data.SEEDS["398_release_five_faces_v1410.sql"])))


def _399_prereq():
    """_shop_release_prereq, then the catalog chain's d2 seed for 399 (the 19
    faces' shop rows at their production ids, each with its placeholder,
    held unpublished by the insert gate), then their publication: the state
    399's header records on the primary, all 19 catalog_ready with a
    placeholder. The seed alone leaves them unpublished, and on such rows 399
    writes nothing on either run."""
    return "\n".join((
        _shop_release_prereq(),
        d2_seed.expand(d2_seed_data.SEEDS["399_shop_face_descriptions.sql"]),
        "UPDATE shop_items SET catalog_ready = TRUE WHERE kind = 'face' AND catalog_ready IS FALSE;"))


_F410 = "410_i18n_keys_v1410.sql"
_410_OUTSIDE_LIVE = "f410000000000001"
_410_OUTSIDE_RETIRED = "f410000000000002"


def _410_manifest():
    """key_id -> namespace for every row of 410's VALUES list, read out of the
    file rather than taken from its count check."""
    text = (SQL_DIR / _F410).read_text(encoding="utf-8")
    rows = re.findall(r"^  (?:, )?\('([0-9a-f]{16})', '(client|game)', ", text, re.M)
    manifest = dict(rows)
    namespaces = sorted(manifest.values())
    assert (len(rows), len(manifest), namespaces.count("client"), namespaces.count("game")) == (
        4021, 4021, 3779, 242), (len(rows), len(manifest))
    return manifest


def _410_prereq():
    """The i18n tables as 181 and 212 create them, and four keys, so that each
    step a second run must skip has done its work on the first: a manifest
    key whose source changed, with a pending proposal at the old source (the
    first supersede) and a machine entry; a retired manifest key, which 410
    brings back; a live client key outside the manifest, with a pending
    proposal and an approved translation (the retirement sweep and the second
    supersede; the translation stays); and a key retired earlier, outside the
    manifest, with an approved translation, which neither run may touch."""
    manifest = _410_manifest()
    client = sorted(k for k, ns in manifest.items() if ns == "client")
    assert _410_OUTSIDE_LIVE not in manifest and _410_OUTSIDE_RETIRED not in manifest
    rows = dict(changed=client[0], back=client[1], live=_410_OUTSIDE_LIVE,
                retired=_410_OUTSIDE_RETIRED, old="0" * 40, outside="1" * 40)
    return "\n".join((
        (SQL_DIR / "181_i18n_infrastructure.sql").read_text(encoding="utf-8"),
        (SQL_DIR / "212_i18n_key_context.sql").read_text(encoding="utf-8"),
        """
        INSERT INTO i18n_keys (key_id, namespace, msgctxt, source_hash, retired_at) VALUES
          ('%(changed)s', 'client', 'the text before 1.41.0', '%(old)s', NULL),
          ('%(back)s', 'client', 'a key 1.41.0 brings back', '%(old)s',
           TIMESTAMPTZ '2026-09-01 10:00+00'),
          ('%(live)s', 'client', 'a string 1.41.0 replaced', '%(outside)s', NULL),
          ('%(retired)s', 'game', 'a string retired earlier', '%(outside)s',
           TIMESTAMPTZ '2026-08-01 10:00+00');
        INSERT INTO i18n_proposals (key_id, language_code, source_hash, proposed_target,
                                    proposer_steam_id) VALUES
          ('%(changed)s', 'es', '%(old)s', 'una propuesta', '76561190000000002'),
          ('%(live)s', 'ru', '%(outside)s', 'a proposal', '76561190000000003');
        INSERT INTO i18n_entries (key_id, language_code, target, state, approved_source_hash) VALUES
          ('%(changed)s', 'ru', 'a machine entry', 'machine', NULL),
          ('%(live)s', 'uk', 'an approved translation', 'approved', '%(outside)s'),
          ('%(retired)s', 'sv', 'an approved translation', 'approved', '%(outside)s');
        """ % rows))


def _mail_tables_prereq():
    """415's prerequisites: `players`, and mail_messages and mail_recipients
    exactly as 297 creates them (their CREATE TABLE statements read out of
    that file, not retyped) with 300's recipient_count, and three messages:
    a direct one and two broadcasts with their counts (the second with two
    delivered envelopes and one suppressed; 415 refuses a broadcast without
    a count). The second run is measured beside the receipts the first
    run's backfill wrote, and beside the dropped foreign key."""
    p = "00000000-0000-0000-0000-000000000%s"
    out = ["CREATE TABLE players (id UUID PRIMARY KEY);",
           "INSERT INTO players (id) VALUES ('%s'), ('%s'), ('%s'), ('%s');"
           % (p % "4a1", p % "4b2", p % "4c3", p % "4d4")]
    text = (SQL_DIR / "297_mail.sql").read_text(encoding="utf-8")
    for table in ("mail_messages", "mail_recipients"):
        found = re.search(r"CREATE TABLE IF NOT EXISTS %s \(.*?\n\);" % table, text, re.S)
        assert found, ("297_mail.sql", table)
        out.append(found.group(0))
    column = "ALTER TABLE mail_messages ADD COLUMN IF NOT EXISTS recipient_count INTEGER NULL;"
    assert column in (SQL_DIR / "300_mail_inbox_rev.sql").read_text(encoding="utf-8")
    out.append(column)
    out.append(
        "INSERT INTO mail_messages (id, sender_id, kind, thread_id, subject, body, idempotency_key, "
        "created_at, recipient_count) VALUES "
        "('%s', '%s', 'direct', '%s', 's', 'b', '%s', TIMESTAMPTZ '2026-11-01 10:00+00', NULL), "
        "('%s', '%s', 'system_broadcast', '%s', 's', 'b', '%s', TIMESTAMPTZ '2026-11-02 10:00+00', 3), "
        "('%s', '%s', 'system_broadcast', '%s', 's', 'b', '%s', TIMESTAMPTZ '2026-11-03 10:00+00', 2);"
        % (p % "4e1", p % "4a1", p % "4e1", p % "4f1",
           p % "4e2", p % "4a1", p % "4e2", p % "4f2",
           p % "4e3", p % "4a1", p % "4e3", p % "4f3"))
    out.append(
        "INSERT INTO mail_recipients (message_id, recipient_id, kind, delivery) VALUES "
        "('%s', '%s', 'to', 'delivered'), "
        "('%s', '%s', 'to', 'delivered'), ('%s', '%s', 'to', 'delivered'), "
        "('%s', '%s', 'to', 'suppressed');"
        % (p % "4e1", p % "4b2",
           p % "4e3", p % "4b2", p % "4e3", p % "4c3", p % "4e3", p % "4d4"))
    return "\n".join(out)


def _427_prereq():
    """pending_channel_posts in 109's shape with 338's two revision columns,
    holding FAQ message 1 as 338 wrote it (read from 338, never typed here)
    and message 2, which 427 does not touch."""
    s338 = (SQL_DIR / "338_faq_channel_post_revisions.sql").read_text(encoding="utf-8")
    was = re.findall(r"\$faq1\$(.*?)\$faq1\$", s338, re.S)
    channel = re.findall(r"WHERE p\.channel_id = '(\d+)'", s338)
    assert len(was) == 1 and len(channel) == 1 and "$p427$" not in was[0]
    return (
        "CREATE TABLE pending_channel_posts ("
        " id BIGSERIAL PRIMARY KEY, channel_id TEXT NOT NULL, content TEXT NOT NULL,"
        " sort_order INTEGER NOT NULL DEFAULT 0, created_at TIMESTAMPTZ NOT NULL DEFAULT now(),"
        " posted_at TIMESTAMPTZ, revision INTEGER NOT NULL DEFAULT 1, posted_revision INTEGER);\n"
        "INSERT INTO pending_channel_posts (channel_id, content, sort_order, revision, posted_revision)"
        " VALUES ('%s', $p427$%s$p427$, 1, 2, 2), ('%s', 'message two', 2, 2, 2);"
        % (channel[0], was[0], channel[0]))


def _431_prereq():
    """pending_channel_posts in 109's shape with 338's two revision columns,
    holding FAQ message 1 as 427 wrote it (read from 427, never typed here)
    and message 2, which 431 does not touch."""
    s338 = (SQL_DIR / "338_faq_channel_post_revisions.sql").read_text(encoding="utf-8")
    s427 = (SQL_DIR / "427_alt_signals.sql").read_text(encoding="utf-8")
    was = re.findall(r"\$faq1\$(.*?)\$faq1\$", s427, re.S)
    channel = re.findall(r"WHERE p\.channel_id = '(\d+)'", s338)
    assert len(was) == 1 and len(channel) == 1 and "$p431$" not in was[0]
    return (
        "CREATE TABLE pending_channel_posts ("
        " id BIGSERIAL PRIMARY KEY, channel_id TEXT NOT NULL, content TEXT NOT NULL,"
        " sort_order INTEGER NOT NULL DEFAULT 0, created_at TIMESTAMPTZ NOT NULL DEFAULT now(),"
        " posted_at TIMESTAMPTZ, revision INTEGER NOT NULL DEFAULT 1, posted_revision INTEGER);\n"
        "INSERT INTO pending_channel_posts (channel_id, content, sort_order, revision, posted_revision)"
        " VALUES ('%s', $p431$%s$p431$, 1, 3, 3), ('%s', 'message two', 2, 2, 2);"
        % (channel[0], was[0], channel[0]))


def _435_prereq():
    """admin_users and players as the primary carries them, with ONE players
    row whose id is the internal id 435 names (read from 435, never typed
    here) and an invented account, so the first run writes its roster row."""
    s435 = (SQL_DIR / "435_admin_roster_grant.sql").read_text(encoding="utf-8")
    ids = set(re.findall(r"'([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})'::uuid", s435))
    assert len(ids) == 1, ids
    return (
        "CREATE TABLE admin_users (steam_id TEXT PRIMARY KEY, granted_by_steam_id TEXT,"
        " granted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), notes TEXT);\n"
        "CREATE TABLE players (id UUID PRIMARY KEY, steam_id VARCHAR(20) NOT NULL UNIQUE,"
        " display_name VARCHAR(64) NOT NULL, deleted_at TIMESTAMPTZ);\n"
        "INSERT INTO players (id, steam_id, display_name)"
        " VALUES ('%s', '76561199000000435', 'Seat');" % ids.pop())


def _448_prereq():
    """admin_users, admin_actions (with 420's two columns) and players, with one
    players row of the account 448 enters (read from 448, never typed here)."""
    s448 = (SQL_DIR / "448_admin_roster_test_account.sql").read_text(encoding="utf-8")
    sids = set(re.findall(r"p\.steam_id = '(\d{17})'", s448))
    assert len(sids) == 1, sids
    return (
        "CREATE TABLE admin_users (steam_id TEXT PRIMARY KEY, granted_by_steam_id TEXT,"
        " granted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), notes TEXT);\n"
        "CREATE TABLE admin_actions (id UUID PRIMARY KEY DEFAULT gen_random_uuid(), admin_steam_id TEXT NOT NULL,"
        " action TEXT NOT NULL, target_steam_id TEXT, target_match_id UUID, target_series_id UUID, details JSONB,"
        " created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), affected_steam_ids TEXT[], reason TEXT);\n"
        "CREATE TABLE players (id UUID PRIMARY KEY DEFAULT gen_random_uuid(), steam_id VARCHAR(20) NOT NULL UNIQUE,"
        " display_name VARCHAR(64) NOT NULL, deleted_at TIMESTAMPTZ);\n"
        "INSERT INTO players (steam_id, display_name) VALUES ('%s', 'Seat');" % sids.pop())


# Three stored findings of three domains, each with the times of a different
# history: (domain, dedup key, computed_at, changed_at). The third holds the
# two the other way round, which two overlapped transactions can leave.
_FFF_ROWS = (("seat", "a|b|2026-11-20", "2026-12-20 10:00:00+00", "2026-11-21 09:00:00+00"),
             ("card", "card k", "2026-12-20 10:00:00+00", "2026-12-20 10:00:00+00"),
             ("combat", "combat k", "2026-12-01 08:00:00+00", "2026-12-01 08:00:05+00"))


def _fff_prereq():
    """368's findings table as 368 writes it (read out of the file), with 370's
    domain column, over the rows of _FFF_ROWS."""
    return "\n".join([
        _one_statement("368_seat_evidence.sql", r"CREATE TABLE IF NOT EXISTS seat_evidence_findings \(.*?\n\);"),
        _one_statement("370_card_evidence.sql",
                       r"ALTER TABLE seat_evidence_findings\s+ADD COLUMN IF NOT EXISTS domain [^;]*;"),
        "INSERT INTO seat_evidence_findings (scope, domain, dedup_key, rule_id, rules_rev, computed_at, changed_at) "
        "VALUES " + ", ".join("('game', '%s', '%s', 'R1', 'r', '%s', '%s')" % r for r in _FFF_ROWS) + ";"])


def _472_prereq():
    """The tables 472 alters, as 027, 368, 370 and 390 write them (their
    statements read out of those files, not retyped), over the tables they
    refer to; a seat finding, a card finding and a flag stand, so the second
    run and every check are measured against rows that exist."""
    m, f = "00000000-0000-4000-8000-000000000472", "00000000-0000-4000-8000-000000004720"
    return "\n".join([
        "CREATE TABLE players (id UUID PRIMARY KEY);",
        "CREATE TABLE matches (id UUID PRIMARY KEY);",
        "CREATE TABLE ranked_series (id UUID PRIMARY KEY);",
        "CREATE TABLE team_matches (id UUID PRIMARY KEY);",
        "CREATE TABLE ffa_matches (id UUID PRIMARY KEY);",
        _one_statement("027_anticheat.sql", r"CREATE TABLE IF NOT EXISTS flagged_matches \(.*?\n\);"),
        _one_statement("368_seat_evidence.sql", r"CREATE TABLE IF NOT EXISTS seat_evidence_findings \(.*?\n\);"),
        _one_statement("370_card_evidence.sql",
                       r"ALTER TABLE seat_evidence_findings\s+ADD COLUMN IF NOT EXISTS domain [^;]*;"),
        _one_statement("390_combat_evidence.sql",
                       r"ALTER TABLE seat_evidence_findings\s+ADD CONSTRAINT seat_evidence_findings_domain [^;]*;"),
        _one_statement("370_card_evidence.sql",
                       r"CREATE UNIQUE INDEX IF NOT EXISTS ux_seat_evidence_findings_domain[^;]*;"),
        "INSERT INTO matches (id) VALUES ('%s');" % m,
        "INSERT INTO flagged_matches (id, match_id, player_steam_ids, flag_reason) "
        "VALUES ('%s', '%s', ARRAY['76561199000000472'], 'review');" % (f, m),
        "INSERT INTO seat_evidence_findings (scope, domain, dedup_key, rule_id, rules_rev, match_id) VALUES "
        "('sitting', 'seat', 'a|b|2026-12-01', 'R1', 'r', '%s'), ('game', 'card', 'card k', 'R2', 'r', NULL);" % m])


def _491_prereq():
    """runtime_settings as 242 makes it, with the two rows that 407 writes (read
    from 407, never typed here) and one row of another key beside them."""
    s407 = (SQL_DIR / "407_player_reports.sql").read_text(encoding="utf-8")
    rows = re.findall(r"INSERT INTO runtime_settings \(key, value\) VALUES \(('[^']+', '[^']+')\)", s407)
    assert rows == ["'player_reports_accept', '1'",
                    "'player_reports_accept.made_by', 'migration 407'"], rows
    return (
        (SQL_DIR / "242_runtime_settings.sql").read_text(encoding="utf-8")
        + "\nINSERT INTO runtime_settings (key, value) VALUES (%s), ('another_key', '1');" % "), (".join(rows))


def _492_prereq():
    """What 491 leaves: its own prerequisite with the row closed."""
    return _491_prereq() + "\nUPDATE runtime_settings SET value = '0' WHERE key = 'player_reports_accept';"


def _497_prereq():
    """The six tables that 497 alters or indexes, each as the file that made it
    has it (players and mail_messages: _mail_tables_prereq), with a row in
    each, so that a second run which wrote a row of any of them is seen."""
    def made(name, table):
        return _one_statement(name, r"CREATE TABLE IF NOT EXISTS %s \(.*?\n\);" % table)
    return "\n".join((
        _mail_tables_prereq(), _shop_items_table(),
        made("018_deleted_steam_ids.sql", "deleted_steam_ids"),
        made("021_shop.sql", "player_items"),
        # 083 takes its id from an extension that this schema's search path does not reach.
        made("083_bug_reports.sql", "bug_reports").replace("uuid_generate_v4()", "gen_random_uuid()"),
        made("169_match_report_quarantine.sql", "match_report_quarantine"),
        made("297_mail.sql", "mail_censor_hits"),
        """
        INSERT INTO deleted_steam_ids (steam_id_hash) VALUES (repeat('4', 64));
        INSERT INTO bug_reports (description, log_filename) VALUES ('a report', 'a_report.log.gz');
        INSERT INTO match_report_quarantine (mode, reason, http_status, payload)
             VALUES ('ffa', 'lobby_completed', 409, '{}'::jsonb);
        INSERT INTO mail_censor_hits (sender_id) VALUES ('00000000-0000-0000-0000-0000000004a1');
        INSERT INTO shop_items (sku, kind, name, price) VALUES ('rerun_497', 'title', 'a title', 0);
        INSERT INTO player_items (player_id, item_id, purchase_price)
             SELECT '00000000-0000-0000-0000-0000000004a1', id, 0 FROM shop_items;
        """))


def _499_prereq():
    """_427_prereq's table, whose messages 1 and 2 499 does not touch, and FAQ
    message 4 as 338 wrote it (read from 338, never typed here)."""
    s338 = (SQL_DIR / "338_faq_channel_post_revisions.sql").read_text(encoding="utf-8")
    was = re.findall(r"\$faq4\$(.*?)\$faq4\$", s338, re.S)
    assert len(was) == 1 and "$p499$" not in was[0]
    return _427_prereq() + (
        "\nINSERT INTO pending_channel_posts (channel_id, content, sort_order, revision, posted_revision)"
        " SELECT channel_id, $p499$%s$p499$, 4, 2, 2 FROM pending_channel_posts WHERE sort_order = 2;" % was[0])


def _507_prereq():
    """runtime_settings as 242 makes it, with one row of another key and no row
    of 507's: no migration and no route of the api writes 507's key."""
    return ((SQL_DIR / "242_runtime_settings.sql").read_text(encoding="utf-8")
            + "\nINSERT INTO runtime_settings (key, value) VALUES ('another_key', '1');")


def _team_switch_prereq():
    """runtime_settings with another key's row and the row that 440 writes, read
    from 440: the switch of the team records, off."""
    s440 = (SQL_DIR / "440_team_evidence.sql").read_text(encoding="utf-8")
    rows = re.findall(r"INSERT INTO runtime_settings \(key, value\) VALUES \(('[^']+', '[^']+')\)", s440)
    assert rows == ["'team_evidence_accept', '0'"], rows
    return _507_prereq() + "\nINSERT INTO runtime_settings (key, value) VALUES (%s);" % rows[0]


def _release_digests_prereq():
    """mod_release_digests as 368 creates it, the statement read out of the file,
    with no row in it."""
    return _one_statement("368_seat_evidence.sql",
                          r"CREATE TABLE IF NOT EXISTS mod_release_digests \(.*?\n\);")


_501_PREREQ = """
    CREATE TABLE ffa_lobbies (id UUID PRIMARY KEY DEFAULT gen_random_uuid(), region_why VARCHAR(16), region_detail JSONB);
    INSERT INTO ffa_lobbies (region_why, region_detail) VALUES
      ('bounded', '{"v": 1, "baseline": "us", "tie": null, "n": 1, "sum_b": 60, "sum_pick": 40, "worst_b": 60,
                    "worst_pick": 40, "gain": 1, "max_regret": 0,
                    "seats": [{"slot": 0, "state": "fresh", "cost_b": 60, "cost_pick": 40}],
                    "candidates": [{"region": "eu", "sum": 40, "worst": 40, "gain": 1, "max_regret": 0,
                                    "admitted_by": "majority"}]}'),
      ('error', '{"v": 1, "error": true}'),
      (NULL, NULL);
"""


PREREQ = {
    # 448 enters one more, by its account number, and appends its log row: the
    # account is read from 448, so the first run writes both rows.
    "448": _448_prereq(),
    # The first-found column on 368's findings table (_fff_prereq).
    fff.NUMBER: _fff_prereq(),
    # The two unfound columns and the index on flag_id, on the same table and rows.
    fuf.NUMBER: _fff_prereq(),
    "331": """
        CREATE TABLE players (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            steam_id VARCHAR(32) UNIQUE,
            display_name VARCHAR(64));
        CREATE TABLE shop_items (
            id              BIGSERIAL PRIMARY KEY,
            sku             VARCHAR(64) UNIQUE NOT NULL,
            kind            VARCHAR(16) NOT NULL,
            name            VARCHAR(128) NOT NULL,
            description     VARCHAR(256),
            price           INTEGER NOT NULL CHECK (price >= 0),
            rarity          VARCHAR(16) NOT NULL DEFAULT 'common',
            rotation_pool   VARCHAR(32),
            preview_color   VARCHAR(16),
            catalog_ready   BOOLEAN NOT NULL DEFAULT TRUE,
            released_at     TIMESTAMPTZ,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW());
    """,
    "332": """
        CREATE TABLE pc_editions (
            id          SERIAL PRIMARY KEY,
            name        TEXT NOT NULL,
            started_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
            ended_at    TIMESTAMPTZ NULL);
        CREATE UNIQUE INDEX pc_editions_one_active
            ON pc_editions ((1)) WHERE ended_at IS NULL;
        INSERT INTO pc_editions (name) VALUES ('Edition 1');
    """,
    # 333 creates its own table and guards its only foreign reference.
    "333": "",
    # 377 indexes `matches` only; the columns its four indexes name, plus one
    # existing order index so the re-run is measured beside it.
    "377": """
        CREATE TABLE matches (
            id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            player1_id  UUID NOT NULL,
            player2_id  UUID NOT NULL,
            series_id   UUID,
            ended_at    TIMESTAMPTZ NOT NULL DEFAULT now());
        CREATE INDEX idx_matches_player1 ON matches (player1_id, ended_at DESC);
        INSERT INTO matches (player1_id, player2_id, series_id, ended_at)
             VALUES (gen_random_uuid(), gen_random_uuid(), NULL, now()),
                    (gen_random_uuid(), gen_random_uuid(), gen_random_uuid(),
                     now() - interval '1 day');
    """,
    "336": """
        CREATE TABLE bug_reports (
            id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            player_id       UUID,
            steam_id        VARCHAR(32),
            display_name    VARCHAR(64),
            mod_version     VARCHAR(32),
            game_version    VARCHAR(32),
            severity        VARCHAR(16) NOT NULL DEFAULT 'medium',
            category        VARCHAR(16) NOT NULL DEFAULT 'other',
            description     TEXT NOT NULL,
            repro_steps     TEXT,
            log_filename    VARCHAR(96),
            log_bytes       INTEGER,
            status          VARCHAR(16) NOT NULL DEFAULT 'open',
            triage_notes    TEXT,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW());
        INSERT INTO bug_reports (steam_id, description)
             VALUES ('76561190000000001', 'a pre-existing player-filed report');
    """,
    # 337 is a plain data row into an EXISTING table; the columns it reads in
    # its own post-check (artist_steam_id, stock_limit) were added by 109, not
    # by 337 itself, so they belong in the prerequisite, not the migration.
    "337": """
        CREATE TABLE shop_items (
            id              BIGSERIAL PRIMARY KEY,
            sku             VARCHAR(64) UNIQUE NOT NULL,
            kind            VARCHAR(16) NOT NULL,
            name            VARCHAR(128) NOT NULL,
            description     VARCHAR(256),
            price           INTEGER NOT NULL CHECK (price >= 0),
            rarity          VARCHAR(16) NOT NULL DEFAULT 'common',
            rotation_pool   VARCHAR(32),
            preview_color   VARCHAR(16),
            catalog_ready   BOOLEAN NOT NULL DEFAULT TRUE,
            artist_steam_id VARCHAR(20),
            stock_limit     INTEGER,
            released_at     TIMESTAMPTZ,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW());
    """,
    # 365 and 366 run on the production-faithful schema the title ladders
    # lane built from the primary's catalogue (title_ladders_lane_schema):
    # 331 applied, the reused shop titles seeded with their live values; for
    # 366 also 365, and the census 366 refunds.
    "365": _lane.prereq_sql(),
    "366": (_lane.prereq_sql() + "\n" + _lane.migration_text("365_title_ladders_five_tiers.sql")
            + "\n" + _lane.CENSUS_SEED),
    # 391 adds one column to `dc_events`: the table as migration 101 creates
    # it, with two accepted reports, so a second run is measured against rows
    # that exist.
    "391": """
        CREATE TABLE dc_events (
            id                      BIGSERIAL PRIMARY KEY,
            series_id               UUID NOT NULL,
            disconnected_player_id  UUID NOT NULL,
            reporter_player_id      UUID NOT NULL,
            created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CONSTRAINT uq_dc_event_series_player UNIQUE (series_id, disconnected_player_id));
        CREATE INDEX idx_dc_events_series ON dc_events (series_id);
        INSERT INTO dc_events (series_id, disconnected_player_id, reporter_player_id)
             VALUES (gen_random_uuid(), gen_random_uuid(), gen_random_uuid()),
                    (gen_random_uuid(), gen_random_uuid(), gen_random_uuid());
    """,
    # 396 writes the three i18n tables, built here by 181's and 212's own
    # files; 386 itself (its column comment needs ffa_match_players, which is
    # all of that table 386 reads); then a translator's pending proposal on
    # one 386 key, which 396 supersedes, and a machine entry on another, which
    # 396 locks and must leave exactly as it found it.
    "396": ((SQL_DIR / "181_i18n_infrastructure.sql").read_text(encoding="utf-8") + "\n"
            + (SQL_DIR / "212_i18n_key_context.sql").read_text(encoding="utf-8") + """
        CREATE TABLE ffa_match_players (game_points_at_leave INTEGER);
    """ + (SQL_DIR / "386_ffa_leave_grace_texts.sql").read_text(encoding="utf-8") + """
        INSERT INTO i18n_proposals
               (key_id, language_code, source_hash, proposed_target, proposer_steam_id)
        SELECT key_id, 'es', source_hash, 'una propuesta pendiente', '76561190000000002'
          FROM i18n_keys WHERE key_id = '79023ff50ab9d08e';
        INSERT INTO i18n_entries (key_id, language_code, target, state)
        VALUES ('3bb08fc59139b367', 'ru', 'a machine entry', 'machine');
    """),
    # 397 adds one column (with its CHECK and comment) to shop_items and
    # creates shop_item_release_provenance: shop_items as the primary's
    # catalogue holds it, with two rows, so the CHECK's validating scan and
    # the second run are measured against rows that exist.
    "397": _shop_items_table() + """
        INSERT INTO shop_items (sku, kind, name, price)
             VALUES ('title_r397', 'title', 'R397', 100),
                    ('face_detail_r397', 'face', 'R397', 750);
    """,
    # 398 publishes five faces and records what it wrote (_398_prereq).
    "398": _398_prereq(),
    # 399 rewrites the placeholder on 19 published faces (_399_prereq).
    "399": _399_prereq(),
    # 401 adds a column to combat_contrib and indexes both contribution
    # tables on match_id (_contrib_tables_prereq).
    "401": _contrib_tables_prereq(),
    # 410 syncs the 1.41.0 keys into the i18n tables (_410_prereq).
    "410": _410_prereq(),
    # 415 creates mail_send_receipts and its index, the trigger on
    # mail_messages and its function, backfills the receipts and drops 297's
    # foreign key on in_reply_to (_mail_tables_prereq).
    "415": _mail_tables_prereq(),
    # 416 creates lobby_invites and invite_receipts with their indexes, and
    # replaces 297's check on mail_messages.kind (_mail_tables_prereq: the
    # check as 297 declares it, over a direct message and two broadcasts).
    "416": _mail_tables_prereq(),
    # 419 adds digest_posted_at and digest_reminded_at to
    # match_report_quarantine and comments its status column: 169 itself,
    # over a pending row and a filed one.
    "419": ("CREATE TABLE players (id UUID PRIMARY KEY);\n"
            + (SQL_DIR / "169_match_report_quarantine.sql").read_text(encoding="utf-8") + """
        INSERT INTO match_report_quarantine (mode, reason, http_status, payload, status)
             VALUES ('ffa', 'lobby_completed', 409, '{}'::jsonb, 'pending'),
                    ('ffa', 'ffa_game_contradiction', 409, '{}'::jsonb, 'filed');
    """),
    # 421 credits two held FFA reports named by id; in a database that holds
    # neither it writes nothing (its NOTICE path), which is every rerun here:
    # the tables it reads and writes, as the primary carries them, over a
    # player, a ledger row, an audit row and a held row of another id.
    "421": ("""
        CREATE TABLE players (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(), steam_id VARCHAR NOT NULL UNIQUE,
            display_name VARCHAR NOT NULL, deleted_at TIMESTAMPTZ,
            total_xp INTEGER NOT NULL DEFAULT 0, ffa_xp_earned INTEGER NOT NULL DEFAULT 0,
            gold_earned INTEGER NOT NULL DEFAULT 0, ffa_gold_earned INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE gold_transactions (
            id BIGSERIAL PRIMARY KEY, player_id UUID NOT NULL REFERENCES players(id) ON DELETE CASCADE,
            amount INTEGER NOT NULL, reason VARCHAR(64) NOT NULL, reference_id TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW());
        CREATE TABLE admin_actions (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(), admin_steam_id TEXT NOT NULL,
            action TEXT NOT NULL, target_steam_id TEXT, target_match_id UUID, target_series_id UUID,
            details JSONB, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW());
        CREATE TABLE ffa_lobbies (id UUID PRIMARY KEY, member_ids UUID[] NOT NULL);
    """ + (SQL_DIR / "169_match_report_quarantine.sql").read_text(encoding="utf-8")
            + (SQL_DIR / "419_quarantine_digest_posted.sql").read_text(encoding="utf-8") + """
        INSERT INTO players (steam_id, display_name, total_xp, gold_earned) VALUES ('76561199000000421', 'Seat', 120, 7);
        INSERT INTO gold_transactions (player_id, amount, reason, reference_id)
             SELECT id, 7, 'ffa_placement', 'earlier' FROM players;
        INSERT INTO admin_actions (admin_steam_id, action, details) VALUES ('system', 'note', '{}'::jsonb);
        INSERT INTO match_report_quarantine (mode, reason, http_status, payload, status)
             VALUES ('ffa', 'lobby_completed', 409, '{}'::jsonb, 'pending');
    """),
    # 426 creates ffa_game_claims (one claim per game applied or credited
    # from a held report) and seeds a claim for every credited FFA held row
    # (F5): 169 and 419, over one credited row whose body names game 2 of a
    # lobby, so the first run seeds one claim and the second finds it held,
    # beside a pending row and a filed one, which it does not cover.
    "426": ("CREATE TABLE players (id UUID PRIMARY KEY);\n"
            + (SQL_DIR / "169_match_report_quarantine.sql").read_text(encoding="utf-8")
            + (SQL_DIR / "419_quarantine_digest_posted.sql").read_text(encoding="utf-8") + """
        INSERT INTO match_report_quarantine (mode, reason, http_status, group_id, payload, status)
             VALUES ('ffa', 'lobby_completed', 409, '00000000-0000-4000-8000-000000000426',
                     '{"photon_room_id": "ffa_0426aa_000000_r2"}'::jsonb, 'credited'),
                    ('ffa', 'lobby_completed', 409, NULL, '{}'::jsonb, 'pending'),
                    ('ffa', 'ffa_game_contradiction', 409, NULL, '{}'::jsonb, 'filed');
    """),
    # 427 creates steam_signin_facts, steam_family_shares and conn_markers
    # and revises FAQ message 1 once (_427_prereq: the row as 338 wrote it).
    "427": _427_prereq(),
    # 431 creates ban_regions, ban_link_notices and ban_notice_days and revises FAQ message 1
    # once more (_431_prereq: the row as 427 wrote it).
    "431": _431_prereq(),
    # 432 creates its own table (activity_hourly) and reads no other.
    "432": "",
    # 434 adds the gold columns, CHECKs and tables to 353's pc_trades and
    # replaces its guard: 353 whole, over the three tables it names, with
    # one proposed cards-only trade, so the first run adds the columns over
    # a row and the second finds every step done.
    "434": ("CREATE TABLE players (id UUID PRIMARY KEY);\n"
            "CREATE TABLE pc_cards (id UUID PRIMARY KEY);\n"
            "CREATE TABLE pc_prints (id UUID PRIMARY KEY);\n"
            + (SQL_DIR / "353_pc_trades.sql").read_text(encoding="utf-8") + """
        INSERT INTO players (id) VALUES ('00000000-0000-4000-8000-000000000431'),
                                        ('00000000-0000-4000-8000-000000000432');
        INSERT INTO pc_trades (pair_lo, pair_hi, proposer, a_prints, b_prints, digest, propose_nonce,
                               proposer_generation, counterparty_generation, expires_at)
             VALUES ('00000000-0000-4000-8000-000000000431', '00000000-0000-4000-8000-000000000432',
                     '00000000-0000-4000-8000-000000000431',
                     ARRAY['00000000-0000-4000-8000-0000000004a1']::uuid[],
                     ARRAY['00000000-0000-4000-8000-0000000004b1']::uuid[],
                     'd434', 'n434_rerun', 0, 0, now() + interval '1 day');
    """),
    # 435 enters one account on the admin roster by its players row: the two
    # tables over that row, so the first run writes the roster row and the second finds it.
    "435": _435_prereq(),
    # 440 creates its two tables with keys to players and seeds one runtime_settings row (242's form).
    "440": ("CREATE TABLE players (id UUID PRIMARY KEY);\n"
            "CREATE TABLE runtime_settings (key VARCHAR(64) PRIMARY KEY, value TEXT NOT NULL,"
            " updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW());"),
    # 441 adds two columns to each of the three two-sided match tables and puts
    # comments on them and on the old *_points_total columns: the three tables
    # with those columns, one game each, so that a second run that wrote a row
    # would move it.
    "441": """
        CREATE TABLE matches (id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            p1_points_total SMALLINT NOT NULL, p2_points_total SMALLINT NOT NULL);
        CREATE TABLE team_matches (id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            t1_points_total SMALLINT NOT NULL, t2_points_total SMALLINT NOT NULL);
        CREATE TABLE ovt_matches (id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            solo_points_total SMALLINT NOT NULL, duo_points_total SMALLINT NOT NULL);
        INSERT INTO matches (p1_points_total, p2_points_total) VALUES (2, 1);
        INSERT INTO team_matches (t1_points_total, t2_points_total) VALUES (2, 0);
        INSERT INTO ovt_matches (solo_points_total, duo_points_total) VALUES (1, 2);
    """,
    # 447 creates its own table (rule_cheat) and reads no other.
    "447": "",
    # 449 adds ten columns to `matches`: two games stand, so the second run is
    # measured against rows the first run left NULL.
    "449": """
        CREATE TABLE matches (
            id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            player1_id  UUID NOT NULL,
            player2_id  UUID NOT NULL,
            ended_at    TIMESTAMPTZ NOT NULL DEFAULT now());
        INSERT INTO matches (player1_id, player2_id)
             VALUES (gen_random_uuid(), gen_random_uuid()),
                    (gen_random_uuid(), gen_random_uuid());
    """,
    # 520 adds columns to three tables, one transaction a table: a row stands
    # in each, so the second run is measured against rows the first left NULL.
    "520": """
        CREATE TABLE matches (id UUID PRIMARY KEY DEFAULT gen_random_uuid(), p1_blocks_successful INTEGER);
        CREATE TABLE team_match_telemetry (id UUID PRIMARY KEY DEFAULT gen_random_uuid(), blocks_successful INTEGER);
        CREATE TABLE ffa_match_players (match_id UUID, player_id UUID, blocks_successful INTEGER);
        INSERT INTO matches (p1_blocks_successful) VALUES (4);
        INSERT INTO team_match_telemetry (blocks_successful) VALUES (4);
        INSERT INTO ffa_match_players (match_id, player_id, blocks_successful)
             VALUES (gen_random_uuid(), gen_random_uuid(), 4);
    """,
    # 472 gives seat_evidence_findings and flagged_matches the two modes'
    # columns and checks (_472_prereq).
    "472": _472_prereq(),
    # 473 indexes three tables: the columns its four indexes name, one row each.
    "473": """
        CREATE TABLE seat_evidence_games (match_id UUID NULL);
        CREATE TABLE identity_clock_games (match_id UUID NULL);
        CREATE TABLE seat_evidence_findings (rule_id VARCHAR(16) NOT NULL, match_id UUID NULL);
        INSERT INTO seat_evidence_games (match_id) VALUES (gen_random_uuid());
        INSERT INTO identity_clock_games (match_id) VALUES (gen_random_uuid());
        INSERT INTO seat_evidence_findings (rule_id, match_id) VALUES ('R1', gen_random_uuid());
    """,
    # 475 adds a column and three indexes to 440's table and makes two tables of
    # its own: 440 whole (it seeds one runtime_settings row), with one stored record.
    "475": ("CREATE TABLE players (id UUID PRIMARY KEY);\n"
            "CREATE TABLE runtime_settings (key VARCHAR(64) PRIMARY KEY, value TEXT NOT NULL,"
            " updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW());\n"
            + (SQL_DIR / "440_team_evidence.sql").read_text(encoding="utf-8") + """
        INSERT INTO players (id) VALUES ('00000000-0000-4000-8000-000000000475');
        INSERT INTO team_evidence (kind, mode, evidence_key, seat_player_id, n_others, payload, digest,
                                   canon_digest, n_bytes)
             VALUES ('seat', 'ffa', 'room_000001', '00000000-0000-4000-8000-000000000475', 1, '{}'::jsonb,
                     repeat('a', 64), repeat('b', 64), 2);
    """),
    # 477 makes one table of its own over players and writes no row.
    "477": "CREATE TABLE players (id UUID PRIMARY KEY);",
    # 479 makes 259's table where it is missing and writes one row: the first
    # run writes the row, and the second must leave its moment as it stands.
    "479": "",
    # 485 creates its own table (own_test_builds) and reads no other.
    "485": "",
    # 483 adds one column to tournaments and one table that refers to four
    # others: the four, with only what 483 names, over one tournament, so that
    # a second run that wrote the column again would move that row.
    "483": """
        CREATE TABLE tournaments (id UUID PRIMARY KEY DEFAULT gen_random_uuid(), name TEXT);
        CREATE TABLE players (id UUID PRIMARY KEY DEFAULT gen_random_uuid());
        CREATE TABLE tournament_signups (id UUID PRIMARY KEY DEFAULT gen_random_uuid());
        CREATE TABLE tournament_matches (id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            status VARCHAR(16) NOT NULL DEFAULT 'pending');
        INSERT INTO tournaments (name) VALUES ('Seat');
    """,
    # 487 adds nullable columns to two tables: each over one row.
    "487": """
        CREATE TABLE tournament_signups (id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            forfeited BOOLEAN NOT NULL DEFAULT FALSE);
        INSERT INTO tournament_signups (forfeited) VALUES (TRUE);
        CREATE TABLE ranked_series (id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            status VARCHAR(16) NOT NULL DEFAULT 'active');
        INSERT INTO ranked_series (status) VALUES ('active');
    """,
    # 489 indexes `matches` only: the three columns its index names, one ranked
    # game without a series (the index's one entry), one with a series and one
    # casual game.
    "489": """
        CREATE TABLE matches (
            id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            is_ranked   BOOLEAN NOT NULL,
            series_id   UUID);
        INSERT INTO matches (is_ranked, series_id)
             VALUES (true, NULL), (true, gen_random_uuid()), (false, NULL);
    """,
    # 491 sets one row of runtime_settings from 1 to 0: the table over 407's two
    # rows, so the first run writes the row and the second finds it closed.
    "491": _491_prereq(),
    # 492 sets the row from 0 to 1: the first run writes the row and the second
    # finds it open.
    "492": _492_prereq(),
    # The release registry of 368 with one release in it; the file writes no row.
    rmi.NUMBER: rmi.prereq(),
    # 496 adds one nullable column to one table: over one match.
    "496": """
        CREATE TABLE tournament_matches (id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            status VARCHAR(16) NOT NULL DEFAULT 'pending');
        INSERT INTO tournament_matches (status) VALUES ('ready');
    """,
    # 497 adds four columns and three indexes to six tables that hold rows. It is
    # not among _LOCK_CASES: ADD COLUMN IF NOT EXISTS asks for its lock before it
    # looks, and the file says so (STOPPED HALF WAY).
    "497": _497_prereq(),
    # 499 revises FAQ message 4 once (_499_prereq: the row as 338 wrote it).
    "499": _499_prereq(),
    # 501 rewrites the ffa_lobbies rows of the old region_detail form: one such
    # row, one error form and one NULL, so the first run writes one row and the
    # second finds none.
    "501": _501_PREREQ,
    # 507 makes one row: the first run writes it and the second finds it.
    "507": _507_prereq(),
    # 533 and 534 enter one row each in mod_release_digests: the first run writes
    # it and the second finds it.
    "533": _release_digests_prereq(),
    "534": _release_digests_prereq(),
    # 521 sets one row to 1. No migration writes that row, so it stands on the
    # table without it: the first run makes the row and the second finds it.
    "521": _507_prereq(),
    # 522 sets the row of 440 from 0 to 1: the first run writes it and the second
    # finds it at 1.
    "522": _team_switch_prereq(),
}

# 442 adds one nullable column to 331's title_ladder_credits: the table as 331
# makes it, with one claim, so the first run adds the column over a row.
PREREQ["442"] = """
    CREATE TABLE title_ladder_credits (
        player_id UUID NOT NULL, reference_id VARCHAR(64) NOT NULL,
        line VARCHAR(32) NOT NULL, mode VARCHAR(16) NOT NULL,
        credited_at TIMESTAMPTZ NOT NULL DEFAULT now(), PRIMARY KEY (player_id, reference_id));
    INSERT INTO title_ladder_credits (player_id, reference_id, line, mode)
         VALUES (gen_random_uuid(), 'a series', 'rat', '1v1');
"""
# 493 adds reversed_at to rating_history: the table as 001 and 299 leave it,
# with one point, so the first run adds the column over a row.
PREREQ["493"] = """
    CREATE TABLE rating_history (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(), player_id UUID NOT NULL,
        rating DOUBLE PRECISION NOT NULL, rating_deviation DOUBLE PRECISION NOT NULL,
        volatility DOUBLE PRECISION NOT NULL, period_end TIMESTAMPTZ NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(), series_id UUID);
    INSERT INTO rating_history (player_id, rating, rating_deviation, volatility, period_end)
         VALUES (gen_random_uuid(), 1520.0, 90.0, 0.06, now());
"""
# 494 adds marked_prints to 434's pc_trades and replaces 353's print
# trigger function, over 434's row.
PREREQ["494"] = PREREQ["434"]

# The tables whose CONTENT this file is responsible for. Fingerprinted
# value-and-version after each run.
TABLES = {
    "365": ("shop_items", "title_ladders", "title_ladder_progress",
            "title_ladder_credits"),
    "366": ("shop_items", "players", "player_items", "gold_transactions"),
    "331": ("shop_items", "title_ladders", "title_ladder_progress",
            "title_ladder_credits"),
    "332": ("pc_editions",),
    "333": ("pc_card_themes",),
    "336": ("bug_reports",),
    "337": ("shop_items",),
    "377": ("matches",),
    "391": ("dc_events",),
    "396": ("i18n_keys", "i18n_entries", "i18n_proposals"),
    "397": ("shop_items", "shop_item_release_provenance"),
    "398": ("shop_items", "cosmetic_submissions", "shop_item_release_provenance"),
    "399": ("shop_items",),
    "401": ("card_contrib", "combat_contrib"),
    "410": ("i18n_keys", "i18n_entries", "i18n_proposals", "i18n_review_events"),
    "415": ("mail_send_receipts", "mail_messages"),
    "416": ("lobby_invites", "invite_receipts", "mail_messages"),
    "419": ("match_report_quarantine",),
    "421": ("players", "gold_transactions", "admin_actions", "match_report_quarantine", "ffa_lobbies"),
    "426": ("ffa_game_claims", "match_report_quarantine"),
    "427": ("steam_signin_facts", "steam_family_shares", "conn_markers", "pending_channel_posts"),
    "431": ("ban_regions", "ban_link_notices", "pending_channel_posts"),
    "432": ("activity_hourly",),
    "434": ("pc_trades", "pc_trade_gold_pauses", "pc_trade_review_marks", "pc_trade_review_params"),
    "435": ("admin_users", "players"),
    "440": ("team_evidence", "team_evidence_others", "runtime_settings"),
    "441": ("matches", "team_matches", "ovt_matches"),
    "442": ("title_ladder_credits",),
    "447": ("rule_cheat",),
    "448": ("admin_users", "admin_actions", "players"),
    "449": ("matches",),
    "520": ("matches", "team_match_telemetry", "ffa_match_players"),
    "472": ("seat_evidence_findings", "flagged_matches", "team_matches", "ffa_matches"),
    "473": ("seat_evidence_games", "identity_clock_games", "seat_evidence_findings"),
    "475": ("team_evidence", "team_evidence_games", "rule_pair"),
    "477": ("movement_evidence", "players"),
    fff.NUMBER: (fff.TABLE,),
    fuf.NUMBER: (fff.TABLE,),
    "479": ("stats_epoch_resets",),
    "485": ("own_test_builds",),
    "483": ("tournaments", "tournament_noshow_asks"),
    "487": ("tournament_signups", "ranked_series"),
    "489": ("matches",),
    "491": ("runtime_settings",),
    "492": ("runtime_settings",),
    rmi.NUMBER: (rmi.TABLE,),
    "496": ("tournament_matches",),
    "497": ("mail_messages", "mail_censor_hits", "deleted_steam_ids", "match_report_quarantine",
            "bug_reports", "player_items"),
    "499": ("pending_channel_posts",),
    "501": ("ffa_lobbies",),
    "493": ("rating_history",),
    "494": ("pc_trades", "pc_prints"),
    "507": ("runtime_settings",),
    "533": ("mod_release_digests",),
    "534": ("mod_release_digests",),
    "521": ("runtime_settings",),
    "522": ("runtime_settings",),
}

MIGRATION_FILES = {
    "331": "331_animal_title_ladders.sql",
    "332": "332_pc_edition_schedule.sql",
    "333": "333_pc_card_themes.sql",
    "336": "336_bug_reports_kind.sql",
    "337": "337_demon_body_color.sql",
    "365": "365_title_ladders_five_tiers.sql",
    "366": "366_title_refunds_voidshot_kingslayer.sql",
    "377": "377_admin_evidence_indexes.sql",
    "391": "391_dc_events_leave_anchor.sql",
    "396": "396_faq_early_leave_keys.sql",
    "397": "397_shop_item_min_client_version.sql",
    "398": "398_release_five_faces_v1410.sql",
    "399": "399_shop_face_descriptions.sql",
    "401": "401_contrib_match_provenance.sql",
    "410": _F410,
    "415": "415_mail_send_receipts.sql",
    "416": "416_lobby_invites.sql",
    "419": "419_quarantine_digest_posted.sql",
    "421": "421_oct3b_credit_held_ffa_games.sql",
    "426": "426_ffa_game_claims.sql",
    "427": "427_alt_signals.sql",
    "431": "431_ban_links.sql",
    "432": "432_activity_hourly.sql",
    "434": "434_pc_trade_gold.sql",
    "435": "435_admin_roster_grant.sql",
    "440": "440_team_evidence.sql",
    "441": "441_game_points.sql",
    "442": "442_void_counters_credit_delta.sql",
    "447": "447_rule_cheat.sql",
    "448": "448_admin_roster_test_account.sql",
    "449": "449_matches_seen_play.sql",
    "520": "520_blocks_strict.sql",
    "472": "472_cheat_modes.sql",
    "473": "473_cheat_read_indexes.sql",
    "475": "475_team_evidence_games.sql",
    "477": "477_movement_evidence.sql",
    fff.NUMBER: fff.NAME,
    fuf.NUMBER: fuf.NAME,
    "479": "479_lifetime_other_seat_from.sql",
    "485": "485_own_test_builds.sql",
    "483": "483_tournament_noshow_ask.sql",
    "487": "487_tournament_signups_disqualified_at.sql",
    "489": "489_matches_ranked_no_series_index.sql",
    "491": "491_player_reports_closed.sql",
    "492": "492_player_reports_open.sql",
    rmi.NUMBER: rmi.NAME,
    "496": "496_tournament_matches_stuck_posted_at.sql",
    "497": "497_mail_log_and_held_marks.sql",
    "499": "499_faq_leave_queue_once.sql",
    "501": "501_region_detail_without_pings.sql",
    "493": "493_rating_history_reversed.sql",
    "494": "494_pc_trade_marks.sql",
    "507": "507_min_version_hold.sql",
    "533": "533_release_digests_v1411.sql",
    "534": "534_release_digests_v1411_ts.sql",
    "521": "521_movement_evidence_on.sql",
    "522": "522_team_evidence_on.sql",
}

# The files from 440 on, for the four second-run cases below. A new file is
# entered here once; test_migration_headers.py holds the cases against the folder.
_SINCE_440 = ("440", "441", "447", "448", "449", "472", "473", "475",
              fff.NUMBER, "477", fuf.NUMBER, "479", "483", "485", "487", "489", "491", "492", "496",
              "497", "499", "501", "507", "520", "521", "522", rmi.NUMBER, "533", "534",
              "442", "493", "494")


def migration_text(number: str) -> str:
    return (SQL_DIR / MIGRATION_FILES[number]).read_text(encoding="utf-8")


async def _fingerprint(conn, tables) -> dict:
    """Value AND row version, per table.

    `xmin` is what makes this able to see a rewrite-to-the-same-value. Ordered
    inside the aggregate so the result does not depend on physical order,
    which an UPDATE changes even when nothing else does.
    """
    out = {}
    for t in tables:
        if not await conn.fetchval("SELECT to_regclass($1) IS NOT NULL", t):
            out[t] = None
            continue
        out[t] = await conn.fetch(
            "SELECT r::text AS row_text, r.xmin::text AS version "
            "  FROM %s r ORDER BY r::text" % t)
    return out


async def _objects(conn) -> dict:
    """Constraint, index and extended-statistics OIDs in this schema.

    A DROP-then-ADD ends in the same textual definition and a different OID.
    The OID is how "it did nothing" is told apart from "it did the same thing
    again", and the second one took a table lock. Statistics objects are
    listed beside indexes because 377 creates one (`stx_matches_pair`); a
    re-run that dropped and re-created it would also re-sample the table.
    """
    rows = await conn.fetch("""
        SELECT c.conname AS name, c.oid::text AS oid, 'constraint' AS what
          FROM pg_constraint c JOIN pg_class t ON t.oid = c.conrelid
          JOIN pg_namespace n ON n.oid = t.relnamespace
         WHERE n.nspname = current_schema()
        UNION ALL
        SELECT ci.relname, ci.oid::text, 'index'
          FROM pg_index i JOIN pg_class ci ON ci.oid = i.indexrelid
          JOIN pg_namespace n ON n.oid = ci.relnamespace
         WHERE n.nspname = current_schema()
        UNION ALL
        SELECT s.stxname, s.oid::text, 'statistics'
          FROM pg_statistic_ext s JOIN pg_namespace n ON n.oid = s.stxnamespace
         WHERE n.nspname = current_schema()
         ORDER BY 3, 1""")
    return {(r["what"], r["name"]): r["oid"] for r in rows}


async def _relations(conn) -> set:
    """Every relation in the database, by (schema, name, kind).

    NOT scoped to `current_schema()`, and that is the whole point of it. The
    two measurements beside this one -- a fingerprint of the tables the
    migration owns and an OID map of constraints and indexes -- both report
    NOTHING when an ordinary table simply ceases to exist: a plain table has
    no constraint OID to change and no rows anyone is counting. A migration
    that names a relation without qualifying it resolves whatever the search
    path offers, so what has to be inventoried is the database rather than
    the migration's own corner of it.

    System schemas are excluded by prefix rather than by name, so a temporary
    schema (`pg_temp_7`) and a toast schema go with them. A relation that
    lives in one of those is not something a re-run can be accused of losing.
    """
    rows = await conn.fetch("""
        SELECT n.nspname AS schema, c.relname AS name, c.relkind::text AS kind
          FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f', 'S')
           AND n.nspname !~ '^pg_'
           AND n.nspname <> 'information_schema'
         ORDER BY 1, 2""")
    return {(r["schema"], r["name"], r["kind"]) for r in rows}


def _changed(before, after) -> int:
    """Rows present in `after` with a (value, version) pair `before` did not
    have: inserts plus rewrites, which is exactly "rows this run wrote"."""
    total = 0
    for table, rows_after in after.items():
        rows_before = before.get(table)
        if rows_after is None:
            continue
        seen = {}
        for r in (rows_before or []):
            key = (r["row_text"], r["version"])
            seen[key] = seen.get(key, 0) + 1
        for r in rows_after:
            key = (r["row_text"], r["version"])
            if seen.get(key):
                seen[key] -= 1
            else:
                total += 1
    return total


class Applied:
    """Result of applying one migration twice in a private schema."""

    def __init__(self, first, second, objects_first, objects_second, schema,
                 relations_first=frozenset(), relations_second=frozenset()):
        self.first = first
        self.second = second
        self.objects_first = objects_first
        self.objects_second = objects_second
        self.schema = schema
        self.relations_first = relations_first
        self.relations_second = relations_second

    @property
    def rows_changed_on_second_run(self):
        return _changed(self.first, self.second)


async def _run_file(conn, sql):
    """The file as psql runs it. One execute() of the whole text is one
    implicit transaction, which CREATE INDEX CONCURRENTLY refuses, so a file
    that holds such a statement (489, 497) goes statement by statement; every
    other file goes whole, as before (336 only names the word in a comment)."""
    concurrent = re.search(r"^(CREATE|DROP) INDEX CONCURRENTLY\b", sql, re.M)
    for statement in _top_level_statements(sql) if concurrent else [sql]:
        await conn.execute(statement)


async def _apply_twice(number, *, between=None, prereq_extra="", cleanup=None):
    """Prerequisites, migration, optional operator edit, migration again.

    `cleanup` runs before the private schema is dropped, for the one case
    that has to put a relation OUTSIDE that schema: dropping the schema does
    not reach it, and a test that leaves a table behind is a test that fails
    the second time it runs.
    """
    schema = "m%s_%s" % (number, uuid.uuid4().hex[:10])
    conn = await asyncpg.connect(DSN)
    try:
        await conn.execute('CREATE SCHEMA "%s"' % schema)
        await conn.execute('SET search_path TO "%s"' % schema)
        if PREREQ[number].strip():
            await conn.execute(PREREQ[number])
        if prereq_extra.strip():
            await conn.execute(prereq_extra)

        sql = migration_text(number)
        await _run_file(conn, sql)
        first = await _fingerprint(conn, TABLES[number])
        objects_first = await _objects(conn)
        relations_first = await _relations(conn)

        if between:
            await conn.execute(between)
            first = await _fingerprint(conn, TABLES[number])
            objects_first = await _objects(conn)
            relations_first = await _relations(conn)

        await _run_file(conn, sql)
        second = await _fingerprint(conn, TABLES[number])
        objects_second = await _objects(conn)
        relations_second = await _relations(conn)
        return Applied(first, second, objects_first, objects_second, schema,
                       relations_first, relations_second)
    finally:
        try:
            if cleanup:
                await conn.execute(cleanup)
            await conn.execute('DROP SCHEMA IF EXISTS "%s" CASCADE' % schema)
        finally:
            await conn.close()


# ── The bar: a second run changes nothing ───────────────────────────────────

@pytest.mark.parametrize("number", ["331", "332", "333", "336", "337", "365", "366", "377", "391", "396",
                                    "397", "398", "399", "401", "415", "416", "419", "421", "426", "427", "431", "432",
                                    "434", "435", *_SINCE_440])
def test_a_second_run_writes_no_row(number):
    """Applied twice, back to back, on the state the first run left."""
    applied = _run(_apply_twice(number))
    assert applied.rows_changed_on_second_run == 0, (
        "migration %s rewrote %d row(s) on its second run. Re-running a "
        "migration must change nothing; a guarded statement that still writes "
        "the same values back takes the same locks and produces the same WAL "
        "as one that changed something."
        % (number, applied.rows_changed_on_second_run))


@pytest.mark.parametrize("number", ["331", "332", "333", "336", "337", "365", "366", "377", "391", "396",
                                    "397", "398", "399", "401", "415", "416", "419", "421", "426", "427", "431", "432",
                                    "434", "435", *_SINCE_440])
def test_a_second_run_leaves_every_row_byte_identical(number):
    """The value half of the bar, stated separately so a failure says which
    of the two properties broke."""
    applied = _run(_apply_twice(number))
    for table in TABLES[number]:
        before = [r["row_text"] for r in (applied.first.get(table) or [])]
        after = [r["row_text"] for r in (applied.second.get(table) or [])]
        assert before == after, (
            "migration %s changed the contents of %s on its second run"
            % (number, table))


@pytest.mark.parametrize("number", ["331", "332", "333", "336", "337", "365", "366", "377", "391", "396",
                                    "397", "398", "399", "401", "410", "415", "416", "419", "421", "426", "427", "431", "432",
                                    "434", "435", *_SINCE_440])
def test_a_second_run_replaces_no_constraint_or_index(number):
    """OIDs, not definitions. A dropped-and-recreated constraint has the same
    definition, a new OID, and cost an ACCESS EXCLUSIVE lock plus a validating
    scan to arrive at the state it was already in."""
    applied = _run(_apply_twice(number))
    replaced = sorted(
        "%s %s" % (what, name)
        for (what, name), oid in applied.objects_second.items()
        if applied.objects_first.get((what, name)) not in (None, oid))
    assert not replaced, (
        "migration %s dropped and recreated %s on its second run" % (number, replaced))
    vanished = sorted(
        "%s %s" % (what, name) for (what, name) in applied.objects_first
        if (what, name) not in applied.objects_second)
    assert not vanished, (
        "migration %s removed %s on its second run" % (number, vanished))


@pytest.mark.parametrize("number", ["331", "332", "333", "336", "337", "365", "366", "377", "391", "396",
                                    "397", "398", "399", "401", "410", "415", "416", "419", "421", "426", "427", "431", "432",
                                    "434", "435", *_SINCE_440])
def test_a_second_run_removes_no_relation_from_the_database(number):
    """THE THIRD MEASUREMENT, AND THE ONE THE OTHER TWO CANNOT MAKE.

    The row fingerprint watches the tables the migration owns and the OID map
    watches constraints and indexes. An ordinary table that disappears has
    neither: it contributes no row to a table anyone is counting and no OID to
    compare, so both measurements report a clean no-op while a relation is
    gone. That is not hypothetical here -- 336's post-check drops a probe
    table by name before creating it, and an unqualified name resolves against
    whatever the search path offers.

    So the inventory is of the database, and the arm is one-sided: a relation
    that APPEARS on a second run is a different defect, reported by the rows
    and objects above; a relation that VANISHES is this one.
    """
    applied = _run(_apply_twice(number))
    gone = sorted("%s.%s (%s)" % row
                  for row in applied.relations_first - applied.relations_second)
    assert not gone, (
        "migration %s removed %s from the database on its second run. A "
        "re-run may not delete a relation it did not create."
        % (number, gone))


# Each one a second-run defect that one of the four measurements above exists
# to see, appended after 415's COMMIT. 415's trigger fires on an INSERT and on
# an UPDATE OF recipient_count only, so none of them reaches it.
_PLANTS_415 = (
    (test_a_second_run_writes_no_row, "rewrote",
     "UPDATE mail_messages SET subject = subject;"),
    (test_a_second_run_leaves_every_row_byte_identical, "changed the contents of",
     "UPDATE mail_messages SET subject = subject || '.';"),
    (test_a_second_run_replaces_no_constraint_or_index, "dropped and recreated",
     "DROP INDEX IF EXISTS planted_idx; CREATE INDEX planted_idx ON mail_messages (subject);"),
    (test_a_second_run_removes_no_relation_from_the_database, "from the database on its second run",
     "DO $$ BEGIN IF to_regclass('planted_probe') IS NULL THEN CREATE TABLE planted_probe (x int);"
     " ELSE DROP TABLE planted_probe; END IF; END $$;"),
)


def test_426_seeds_the_credited_row_once_and_its_second_run_finds_it_held():
    """426's rerun cases run on a state the seed writes to: the first run
    seeds one claim, for the one credited FFA row, and the second run, whose
    fingerprint the cases above compare, finds that claim held."""
    applied = _run(_apply_twice("426"))
    claims = applied.first["ffa_game_claims"]
    assert len(claims) == 1 and "00000000-0000-4000-8000-000000000426,2,credit," in claims[0]["row_text"], claims
    assert applied.second["ffa_game_claims"] == claims


def test_497_adds_four_empty_columns_and_three_indexes_beside_rows():
    """497's rerun cases run on a state the file writes to: after the first run
    each of the four tables has the new column, last and empty in every row,
    and the three indexes stand."""
    applied = _run(_apply_twice("497"))
    for table in ("mail_messages", "mail_censor_hits", "deleted_steam_ids", "match_report_quarantine"):
        rows = [r["row_text"] for r in applied.first[table]]
        assert rows and all(row.endswith(",)") for row in rows), (table, rows)
    assert all(applied.first[table] for table in TABLES["497"]), "a table without a row"
    indexes = {name for what, name in applied.objects_first if what == "index"}
    assert {"ix_mail_messages_relay_owed", "ix_bug_reports_log_filename", "idx_player_items_item"} <= indexes


def test_499_revises_message_4_once_and_no_other():
    """499's rerun cases run on a state the file writes to: the first run sets
    message 4's text and moves its revision from 2 to 3, so that the bot is
    handed it again, and leaves messages 1 and 2."""
    applied = _run(_apply_twice("499"))
    one, two, four = [r["row_text"] for r in applied.first["pending_channel_posts"]]
    assert [row[-5:] for row in (one, two, four)] == [",2,2)", ",2,2)", ",3,2)"], (one, two, four)
    assert ["**Leave Queue** once" in row for row in (one, two, four)] == [False, False, True]


def test_432_run_again_over_held_readings_changes_no_row():
    """432 run again over a table that HOLDS readings changes no row. Three
    readings are written between the two runs, the shape the activity loop
    writes, and every row's value and its xmin after the second run equal
    those before it, row for row. The four 432 cases above run over the
    table the first run leaves, which holds no row, so a statement of the
    DO block that writes the table's rows is seen by this case alone."""
    applied = _run(_apply_twice("432", between="""
        INSERT INTO activity_hourly (hour, online, queue, updated_at) VALUES
            ('2026-11-28 10:00:00+00', 4, 1, '2026-11-28 10:59:00+00'),
            ('2026-11-28 11:00:00+00', 0, 0, '2026-11-28 11:01:00+00'),
            ('2026-11-28 12:00:00+00', 17, 3, '2026-11-28 12:30:00+00');
    """))
    before = [(r["row_text"], r["version"]) for r in applied.first["activity_hourly"]]
    after = [(r["row_text"], r["version"]) for r in applied.second["activity_hourly"]]
    assert len(before) == 3 and all(version for _text, version in before), before
    assert after == before, (
        "migration 432 changed the held readings of activity_hourly on its "
        "second run: %s -> %s" % (before, after))
    assert applied.rows_changed_on_second_run == 0, applied.rows_changed_on_second_run


def test_415s_four_rerun_cases_fail_a_planted_second_run_defect(monkeypatch):
    """The negative control of the four measurements' 415 cases, which joined
    their parametrize lists with migration 415's change: each fails on a copy
    of 415 that carries the one defect it measures, while 415 itself passes
    all four (the parametrized runs above)."""
    real = migration_text
    for test, message, plant in _PLANTS_415:
        monkeypatch.setitem(globals(), "migration_text",
                            lambda number, plant=plant: real(number) + "\n" + plant + "\n")
        with pytest.raises(AssertionError, match=message):
            test("415")


# 416 owns mail_messages too (it replaces the kind check), so the same four
# plants, each acting on mail_messages, carry one defect apiece for 416's
# cases. Its prerequisite has no 415 trigger, so none fires on them.
_PLANTS_416 = _PLANTS_415


def test_416s_four_rerun_cases_fail_a_planted_second_run_defect(monkeypatch):
    """The negative control of the four measurements' 416 cases, which joined
    their parametrize lists with the lobby invites change: each fails on a
    copy of 416 that carries the one defect it measures, while 416 itself
    passes all four (the parametrized runs above)."""
    real = migration_text
    for test, message, plant in _PLANTS_416:
        monkeypatch.setitem(globals(), "migration_text",
                            lambda number, plant=plant: real(number) + "\n" + plant + "\n")
        with pytest.raises(AssertionError, match=message):
            test("416")


# 497 owns mail_messages too, without 415's trigger, so 415's plants fit it.
# 499 owns the channel's posts; its second run refuses another text of message
# 4, so the plant that changes a text changes message 2's.
_PLANTS_499 = (
    (test_a_second_run_writes_no_row, "rewrote",
     "UPDATE pending_channel_posts SET content = content;"),
    (test_a_second_run_leaves_every_row_byte_identical, "changed the contents of",
     "UPDATE pending_channel_posts SET content = content || '.' WHERE sort_order = 2;"),
    (test_a_second_run_replaces_no_constraint_or_index, "dropped and recreated",
     "DROP INDEX IF EXISTS planted_idx; CREATE INDEX planted_idx ON pending_channel_posts (sort_order);"),
    _PLANTS_415[3],
)


@pytest.mark.parametrize("number,plants", [("497", _PLANTS_415), ("499", _PLANTS_499)], ids=["497", "499"])
def test_497s_and_499s_four_rerun_cases_fail_a_planted_second_run_defect(number, plants, monkeypatch):
    """The negative control of the four measurements' 497 and 499 cases: each
    fails on a copy of the file that carries the one defect it measures, while
    the file itself passes all four (the parametrized runs above)."""
    real = migration_text
    for test, message, plant in plants:
        monkeypatch.setitem(globals(), "migration_text",
                            lambda number, plant=plant: real(number) + "\n" + plant + "\n")
        with pytest.raises(AssertionError, match=message):
            test(number)


# 416 creates lobby_invites and invite_receipts and marks both, or finds both
# marked, or refuses with nothing changed (its CREATE OR REFUSE section). The
# mark is a table comment holding the SHA-256 of the statements between the
# file's DDL START and DDL END lines, comment and blank lines dropped and
# each line trimmed.
_416_MARK = re.compile(r"'lobby invites, DDL sha256 ([0-9a-f]{64})'")


def _416_ddl_lines(text):
    """The lines strictly between 416's DDL START and DDL END lines."""
    lines = text.replace("\r\n", "\n").split("\n")
    starts = [i for i, s in enumerate(lines) if s.strip() == "-- DDL START"]
    ends = [i for i, s in enumerate(lines) if s.strip() == "-- DDL END"]
    assert len(starts) == 1 and len(ends) == 1 and starts[0] < ends[0], (starts, ends)
    return lines[starts[0] + 1:ends[0]]


def _416_ddl_digest(text):
    """The SHA-256 416's mark must hold, recomputed from a text of the file."""
    keep = [s.strip() for s in _416_ddl_lines(text)]
    body = "\n".join(s for s in keep if s and not s.startswith("--"))
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def _416_mark_defects(text):
    """What is wrong with a text's mark: [] when the text holds exactly one
    mark and that mark is the digest of its own DDL block."""
    marks = _416_MARK.findall(text)
    if len(marks) != 1:
        return ["%d marks, not 1" % len(marks)]
    want = _416_ddl_digest(text)
    return [] if marks[0] == want else ["the mark is %s, the DDL's digest is %s" % (marks[0], want)]


def test_416s_mark_is_the_digest_of_its_own_ddl():
    """416's mark is recomputed from its own text, so the statements that
    create the two tables cannot change without it, and tables an older text
    made are refused. The negative control: a copy with one DDL token changed
    (a column type, an index's columns, a check's values, a NOT NULL) fails,
    each still holding the old mark; a comment line or an indent inside the
    block does not. The block holds no migration number, so the renumbering
    leaves the mark as it is: 405 became 416 with the same mark."""
    real = migration_text("416")
    assert _416_mark_defects(real) == []
    mutants = {
        "a column type": ("      route              TEXT        NOT NULL,",
                          "      route              VARCHAR     NOT NULL,"),
        "an index's columns": ("ON lobby_invites (expires_at);", "ON lobby_invites (expires_at, id);"),
        "a check's values": ("CHECK (mode IN ('team', 'ovt', 'ffa'))", "CHECK (mode IN ('team', 'ovt'))"),
        "a NOT NULL": ("      lobby_id           UUID        NOT NULL,",
                       "      lobby_id           UUID        NULL,"),
    }
    for name, (old, new) in mutants.items():
        assert real.count(old) == 1, name
        assert _416_mark_defects(real.replace(old, new)), "%s left the mark matching" % name
    inert = real.replace("    -- DDL END", "    -- a comment line inside the block\n    -- DDL END")
    inert = inert.replace("    CREATE INDEX ix_lobby_invites_expires", "        CREATE INDEX ix_lobby_invites_expires")
    assert inert != real and _416_mark_defects(inert) == []
    number = MIGRATION_FILES["416"].split("_")[0]
    assert number not in "\n".join(_416_ddl_lines(real))


# The schema's state a refused run must leave as it found it: every relation
# with its kind and comment, and every constraint with its definition
# (mail_messages' kind check among them). The schema is named ($1), so a
# state that changes search_path is still read.
_416_STATE = (
    "SELECT string_agg(x, '; ' ORDER BY x) FROM ("
    " SELECT format('%s %s %s', c.relname, c.relkind, coalesce(obj_description(c.oid, 'pg_class'), '-')) AS x"
    "   FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace"
    "  WHERE n.nspname = $1"
    " UNION ALL"
    " SELECT format('%s.%s %s', t.relname, k.conname, pg_get_constraintdef(k.oid))"
    "   FROM pg_constraint k JOIN pg_class t ON t.oid = k.conrelid"
    "   JOIN pg_namespace n ON n.oid = t.relnamespace"
    "  WHERE n.nspname = $1) s")


async def _416_over(setup, probes, sql=None):
    """416 applied once (or `sql`, a text standing in for it) in a fresh
    schema holding its prerequisite and then `setup` (SQL, which may itself
    apply 416): (the run's error or None, whether the schema's state read the
    same after the run as before it, each probe's value). The schema is
    dropped whatever happened."""
    schema = "m416c_%s" % uuid.uuid4().hex[:10]
    conn = await asyncpg.connect(DSN)
    try:
        await conn.execute('CREATE SCHEMA "%s"' % schema)
        await conn.execute('SET search_path TO "%s"' % schema)
        await conn.execute(PREREQ["416"])
        if setup:
            await conn.execute(setup)
        before = await conn.fetchval(_416_STATE, schema)
        try:
            await conn.execute(migration_text("416") if sql is None else sql)
            verdict = None
        except Exception as ex:
            verdict = "%s: %s" % (type(ex).__name__, ex)
            await conn.execute("ROLLBACK")        # the file's own BEGIN, aborted
        after = await conn.fetchval(_416_STATE, schema)
        return verdict, before == after, tuple([await conn.fetchval(p) for p in probes])
    finally:
        try:
            await conn.execute("ROLLBACK")
        except Exception:
            pass
        try:
            await conn.execute('DROP SCHEMA IF EXISTS "%s" CASCADE' % schema)
        finally:
            await conn.close()


_416_MARKS = ("SELECT string_agg(c.relname || ' ' || coalesce(obj_description(c.oid, 'pg_class'), '-'), '; '"
              " ORDER BY c.relname) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace"
              " WHERE n.nspname = current_schema() AND c.relname IN ('lobby_invites', 'invite_receipts')")
_416_INDEXES = ("SELECT string_agg(ci.relname, ', ' ORDER BY ci.relname) FROM pg_index i"
                " JOIN pg_class ci ON ci.oid = i.indexrelid"
                " WHERE i.indrelid IN (to_regclass(format('%I.lobby_invites', current_schema())),"
                "                      to_regclass(format('%I.invite_receipts', current_schema())))")


def test_416_creates_and_marks_both_tables_and_a_second_run_finds_them_its_own():
    """A fresh apply creates both tables with all eight indexes and marks each
    with the file's mark. A second apply over that finds both marked: it
    succeeds and leaves the schema's state exactly as it found it. What a
    second run writes, replaces and locks is measured by the rerun cases and
    the lock cases above, 416 among them."""
    mark = "lobby invites, DDL sha256 %s" % _416_MARK.findall(migration_text("416"))[0]
    marks = "invite_receipts %s; lobby_invites %s" % (mark, mark)
    indexes = ("invite_receipts_pkey, ix_invite_receipts_invite, ix_lobby_invites_expires, "
               "ix_lobby_invites_invitee_pending, ix_lobby_invites_lobby, ix_lobby_invites_sender_created, "
               "lobby_invites_pkey, uq_lobby_invites_pending")
    verdict, same, got = _run(_416_over("", (_416_MARKS, _416_INDEXES)))
    assert verdict is None and not same and got == (marks, indexes), (verdict, same, got)
    verdict, same, got = _run(_416_over(migration_text("416"), (_416_MARKS, _416_INDEXES)))
    assert verdict is None and same and got == (marks, indexes), (verdict, same, got)


# The session's temporary invite_receipts: its indexes, then its comment, '-'
# for none of either; NULL when there is no such table.
_416_TEMP = ("SELECT coalesce((SELECT string_agg(ci.relname, ', ' ORDER BY ci.relname) FROM pg_index i"
             "                  JOIN pg_class ci ON ci.oid = i.indexrelid WHERE i.indrelid = c.oid), '-')"
             "       || ' / ' || coalesce(obj_description(c.oid, 'pg_class'), '-')"
             "  FROM pg_class c WHERE c.relnamespace = pg_my_temp_schema() AND c.relname = 'invite_receipts'")
_416_PATH_BLOCK = re.compile(r"^DO \$m416path\$\n.*?^END \$m416path\$;\n", re.S | re.M)


def test_416_creates_its_tables_past_a_temporary_table_of_the_same_name():
    """A temporary invite_receipts in the applying session takes neither the
    create path's index nor its mark: for its transaction 416 puts the
    session's temporary schema last in search_path, so every unqualified
    name after CREATE TABLE reaches the table just created. Negative
    control: the file without that block indexes and marks the temporary
    table, and the schema's invite_receipts has neither."""
    temp = "CREATE TEMP TABLE invite_receipts (invite_id UUID);\n"
    mark = _416_real_mark()
    probes = (_416_MARKS, _416_INDEXES, _416_TEMP)
    indexes = ("invite_receipts_pkey, ix_invite_receipts_invite, ix_lobby_invites_expires, "
               "ix_lobby_invites_invitee_pending, ix_lobby_invites_lobby, ix_lobby_invites_sender_created, "
               "lobby_invites_pkey, uq_lobby_invites_pending")
    verdict, _, got = _run(_416_over(temp, probes))
    assert verdict is None and got == ("invite_receipts %s; lobby_invites %s" % (mark, mark), indexes,
                                       "- / -"), (verdict, got)
    bare, n = _416_PATH_BLOCK.subn("", migration_text("416"))
    assert n == 1, "416's search-path block was not found"
    verdict, _, got = _run(_416_over(temp, probes, sql=bare))
    assert verdict is None and got == ("invite_receipts -; lobby_invites %s" % mark,
                                       indexes.replace("ix_invite_receipts_invite, ", ""),
                                       "ix_invite_receipts_invite / %s" % mark), (
        "the file without its search-path block did not reach the temporary table", verdict, got)


_R416_PATH_BLOCK = re.compile(r"^DO \$r416path\$\n.*?^END \$r416path\$;\n", re.S | re.M)
# The two tables standing in the schema, and in the session's temporary schema.
_416_HERE = ("SELECT string_agg(c.relname, ', ' ORDER BY c.relname) FROM pg_class c"
             " JOIN pg_namespace n ON n.oid = c.relnamespace"
             " WHERE n.nspname = current_schema() AND c.relname IN ('lobby_invites', 'invite_receipts')")
_416_TEMP_HERE = ("SELECT string_agg(c.relname, ', ' ORDER BY c.relname) FROM pg_class c"
                  " WHERE c.relnamespace = pg_my_temp_schema()"
                  "   AND c.relname IN ('lobby_invites', 'invite_receipts')")


def test_416s_rollback_drops_its_tables_past_a_temporary_table_of_the_same_name():
    """With a temporary lobby_invites in the session, 416's rollback still
    drops the schema's two tables and leaves the temporary one alone: it puts
    the session's temporary schema last in search_path for its transaction,
    as 416 does, and refuses a search_path that names pg_temp, changing
    nothing. Negative control: the rollback without that block drops the
    temporary table and commits with the schema's lobby_invites standing."""
    rollback = (SQL_DIR / "rollback_416_lobby_invites.sql").read_text(encoding="utf-8")
    setup = migration_text("416") + "\nCREATE TEMP TABLE lobby_invites (id UUID);\n"
    probes = (_416_HERE, _416_TEMP_HERE)
    verdict, _, got = _run(_416_over(setup, probes, sql=rollback))
    assert verdict is None and got == (None, "lobby_invites"), (verdict, got)
    bare, n = _R416_PATH_BLOCK.subn("", rollback)
    assert n == 1, "the rollback's search-path block was not found"
    verdict, _, got = _run(_416_over(setup, probes, sql=bare))
    assert verdict is None and got == ("lobby_invites", None), (
        "the rollback without its search-path block dropped the schema's lobby_invites", verdict, got)
    named = migration_text("416") + (
        "\nSELECT set_config('search_path', current_setting('search_path') || ', pg_temp', false);\n")
    verdict, same, got = _run(_416_over(named, (_416_HERE,), sql=rollback))
    assert verdict is not None and "rollback 416: search_path names pg_temp" in verdict, verdict
    assert same and got == ("invite_receipts, lobby_invites",), ("the refused rollback changed the schema", got)


def _416_real_mark():
    return "lobby invites, DDL sha256 %s" % _416_MARK.findall(migration_text("416"))[0]


_416_NOT_BOTH = "416: lobby_invites and invite_receipts are neither both absent nor both marked by this file"
_416_TAKEN = "416: a name this file creates already stands in schema"
_416_PATH_TEMP = "416: search_path names pg_temp"
_416_NO_SCHEMA = "416: search_path names no schema to create in"
# Each state 416 refuses: (the state, made before the run; the refusal's own
# text; what that text must name as found).
_416_REFUSALS = {
    "one table without the other": (
        lambda: migration_text("416") + "\nDROP TABLE invite_receipts;\n",
        _416_NOT_BOTH, "(found: invite_receipts absent, lobby_invites marked)"),
    "a table without its mark": (
        lambda: migration_text("416") + "\nCOMMENT ON TABLE lobby_invites IS NULL;\n",
        _416_NOT_BOTH, "(found: invite_receipts marked, lobby_invites unmarked)"),
    "a table with another mark": (
        lambda: migration_text("416") + "\nCOMMENT ON TABLE invite_receipts IS 'lobby invites, DDL sha256 %s';\n"
        % ("0" * 64),
        _416_NOT_BOTH, "(found: invite_receipts unmarked, lobby_invites marked)"),
    "two tables this file did not make": (
        lambda: "CREATE TABLE lobby_invites (id UUID PRIMARY KEY);\nCREATE TABLE invite_receipts (id UUID);\n",
        _416_NOT_BOTH, "(found: invite_receipts unmarked, lobby_invites unmarked)"),
    "a marked name that is not a table": (
        lambda: "CREATE VIEW lobby_invites AS SELECT 1 AS id;\n"
                "COMMENT ON VIEW lobby_invites IS '%s';\n"
                "CREATE TABLE invite_receipts (id UUID);\n"
                "COMMENT ON TABLE invite_receipts IS '%s';\n" % (_416_real_mark(), _416_real_mark()),
        _416_NOT_BOTH, "(found: invite_receipts marked, lobby_invites not a table)"),
    "an index name on another table": (
        lambda: "CREATE TABLE planted (x int);\nCREATE INDEX ix_lobby_invites_expires ON planted (x);\n",
        _416_TAKEN, "(found: ix_lobby_invites_expires)"),
    # A row (composite) type has a pg_class row (relkind 'c'), so 416 finds
    # a relation of that name and refuses it in its second branch, as not a
    # table. An enum has a pg_type row and no pg_class row, so only the taken
    # check's pg_type half finds it.
    "a row type's name": (
        lambda: "CREATE TYPE invite_receipts AS (x int);\n",
        _416_NOT_BOTH, "(found: invite_receipts not a table, lobby_invites absent)"),
    "an enum type's name": (
        lambda: "CREATE TYPE invite_receipts AS ENUM ('x');\n",
        _416_TAKEN, "(found: invite_receipts)"),
    "a search path naming pg_temp": (
        lambda: "SELECT set_config('search_path', current_setting('search_path') || ', pg_temp', false);\n",
        _416_PATH_TEMP, ", pg_temp)"),
    "a search path naming no schema": (
        lambda: "SET search_path TO m416_no_such_schema;\n",
        _416_NO_SCHEMA, "(found: m416_no_such_schema)"),
}


@pytest.mark.parametrize("state", sorted(_416_REFUSALS))
def test_416_refuses_every_state_but_absent_or_its_own_with_nothing_changed(state):
    """416 refuses each state that is neither both tables absent nor both its
    own marked tables, with its own text naming what it found, and the
    refused run changes nothing: the schema's relations, comments and
    constraints (mail_messages' kind check among them) read the same after it
    as before it."""
    setup, refusal, found = _416_REFUSALS[state]
    verdict, same, _ = _run(_416_over(setup(), ()))
    assert verdict is not None and refusal in verdict and found in verdict, verdict
    assert same, "the refused run changed the schema"


def test_489_builds_its_index_and_refuses_another_of_its_name_until_the_rollback_ran():
    """489's build is no guard block, so its check is what stands between a
    same-named index of another definition and a run that looks done: IF NOT
    EXISTS passes over such an index, the check refuses it, and the rollback
    file, then 489 again, leaves 489's own. The rollback runs twice."""
    sql = migration_text("489")
    rollback = (SQL_DIR / "rollback_489_matches_ranked_no_series_index.sql").read_text(encoding="utf-8")
    name = "idx_matches_ranked_no_series"

    async def go():
        schema = "m489r_%s" % uuid.uuid4().hex[:10]
        conn = await asyncpg.connect(DSN)

        async def definition():
            return await conn.fetchval(
                "SELECT pg_get_indexdef(to_regclass($1))", "%s.%s" % (schema, name))
        try:
            await conn.execute('CREATE SCHEMA "%s"' % schema)
            await conn.execute('SET search_path TO "%s"' % schema)
            await conn.execute(PREREQ["489"])
            await conn.execute("CREATE INDEX %s ON matches (id) WHERE is_ranked" % name)
            other = await definition()
            try:
                await _run_file(conn, sql)
                refusal = None
            except asyncpg.PostgresError as ex:
                refusal = str(ex)
            await conn.execute("ROLLBACK")
            kept = await definition()
            await _run_file(conn, rollback)
            await _run_file(conn, rollback)
            gone = await definition()
            await _run_file(conn, sql)
            return other, refusal, kept, gone, await definition()
        finally:
            await conn.execute("ROLLBACK")
            await conn.execute('DROP SCHEMA IF EXISTS "%s" CASCADE' % schema)
            await conn.close()

    other, refusal, kept, gone, built = _run(go())
    assert refusal and refusal.startswith("489: %s" % name), refusal
    assert other and kept == other, "the refused run changed the index"
    assert gone is None
    assert built.endswith("USING btree (id) WHERE (is_ranked AND (series_id IS NULL))"), built


def test_507_makes_its_one_row_and_its_rollback_takes_only_that_value_away():
    """507 on each state its header names, over a table that holds a row of
    another key, and its rollback: the rollback deletes the row while it holds
    507's time, and leaves a row that holds another."""
    sql = migration_text("507")
    rollback = (SQL_DIR / "rollback_507_min_version_hold.sql").read_text(encoding="utf-8")
    key, own, later = "min_mod_version_hold_until", "2027-01-06T08:00:00Z", "2027-02-01T08:00:00Z"

    async def steps(conn):
        async def after(text):
            await conn.execute(text)
            return dict(await conn.fetch("SELECT key, value FROM runtime_settings"))
        return [await after(text) for text in (
            sql, rollback, rollback,
            "INSERT INTO runtime_settings (key, value) VALUES ('%s', '%s')" % (key, later),
            rollback, sql)]

    other = {"another_key": "1"}
    held, further = dict(other, **{key: own}), dict(other, **{key: later})
    assert _run(_396_in_schema("m507", steps, _507_prereq())) == [
        held, other, other, further, further, held]


@pytest.mark.parametrize("number, own, kept", [("533", "standalone", "thunderstore"),
                                               ("534", "thunderstore", "standalone")])
def test_533_and_534_enter_one_row_each_and_each_rollback_takes_only_its_own_away(number, own, kept):
    """Both files enter their row, each rollback deletes its own row and leaves
    the other file's, its second run deletes nothing, and the file run again
    enters the row again."""
    rollback = (SQL_DIR / ("rollback_" + MIGRATION_FILES[number])).read_text(encoding="utf-8")

    async def steps(conn):
        async def after(text):
            await conn.execute(text)
            return sorted(r["variant"] for r in await conn.fetch("SELECT variant FROM mod_release_digests"))
        return [await after(text) for text in (
            migration_text("533"), migration_text("534"), rollback, rollback, migration_text(number))]

    both = sorted([own, kept])
    assert _run(_396_in_schema("m" + number, steps, _release_digests_prereq())) == [
        ["standalone"], both, [kept], [kept], both]


# A file that turns an accept switch on: its number, the key of its row, and the
# module of the api with the constant that reads it.
_SWITCH_FILES = {
    "521": ("movement_evidence_accept", "movement_evidence.py", "MVE_SWITCH"),
    "522": ("team_evidence_accept", "team_evidence.py", "SWITCH"),
}


@pytest.mark.parametrize("number", sorted(_SWITCH_FILES))
def test_a_switch_file_writes_1_on_every_state_and_its_rollback_only_1_to_0(number):
    """The file makes the row or sets it to 1, whatever it held. The rollback
    sets 1 to 0 and changes nothing else: no row is made, another value stays.
    Every step leaves the row of another key alone, and the key is the one that
    the api reads."""
    key, module, constant = _SWITCH_FILES[number]
    api = (SQL_DIR.parent / "api" / module).read_text(encoding="utf-8")
    assert len(re.findall('^%s = "%s"' % (constant, key), api, re.MULTILINE)) == 1, (module, constant)
    sql = migration_text(number)
    rollback = (SQL_DIR / ("rollback_" + MIGRATION_FILES[number])).read_text(encoding="utf-8")

    async def steps(conn):
        async def after(text):
            await conn.execute(text)
            return dict(await conn.fetch("SELECT key, value FROM runtime_settings"))
        return [await after(text) for text in (
            sql, sql, rollback, rollback, sql,
            "UPDATE runtime_settings SET value = 'on' WHERE key = '%s'" % key, rollback, sql,
            "DELETE FROM runtime_settings WHERE key = '%s'" % key, rollback, sql)]

    none = {"another_key": "1"}
    on, off, other = dict(none, **{key: "1"}), dict(none, **{key: "0"}), dict(none, **{key: "on"})
    assert _run(_396_in_schema("msw", steps, PREREQ[number])) == [
        on, on, off, off, on, other, other, on, none, none, on]


_SETTINGS_WITHOUT_A_KEY = ("CREATE TABLE runtime_settings (key VARCHAR(64) NOT NULL, value TEXT NOT NULL,"
                           " updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW());")


def _525_told(table, *texts):
    """`texts` run one after the other over `table` with a row of another key. For each: the other rows, whether
    no row was written, and the words of the file (a refusal's, or its NOTICE)."""
    async def steps(conn):
        heard, out = [], []
        conn.add_log_listener(lambda _conn, message: heard.append(message.message))
        rows = "SELECT xmin::text AS version, key, value FROM runtime_settings ORDER BY key, value"
        for sql in texts:
            before = await conn.fetch(rows)
            del heard[:]
            refusal = await _396_attempt(conn, sql)
            await asyncio.sleep(0)
            now = await conn.fetch(rows)
            out.append(([(r["key"], r["value"]) for r in now if r["key"] != "another_key"],
                        now == before, refusal or " ".join(heard)))
        return out
    return _run(_396_in_schema(
        "m525", steps, table + "\nINSERT INTO runtime_settings (key, value) VALUES ('another_key', '1');"))


def test_525_makes_its_one_row_and_refuses_every_other_state():
    """525 on each state its header names, and its rollback. Each says in words what it met. A refusal writes
    nothing, and a second run is one: the switch is off already."""
    sql, back = ((SQL_DIR / (front + "525_hold_new_rooms_off.sql")).read_text(encoding="utf-8")
                 for front in ("", "rollback_"))
    settings = (SQL_DIR / "242_runtime_settings.sql").read_text(encoding="utf-8")
    key = "hold_new_rooms"
    put = "INSERT INTO runtime_settings (key, value) VALUES ('%s', '%s');"
    off = [(key, "off")]

    told = _525_told(settings, sql, sql, back, back, sql)
    assert [t[:2] for t in told] == [(off, False), (off, True), ([], False), ([], True), (off, False)], told
    for (_rows, _same, words), want in zip(told, (
            "525: done: hold_new_rooms is off, since ", "525: refused: hold_new_rooms is off already, since ",
            "525 back: done: ", "525 back: this database holds no row hold_new_rooms", "525: done: ")):
        assert want in words, (want, words)

    told = _525_told(settings, put % (key, "on"), sql, back)
    assert [t[:2] for t in told[1:]] == [([(key, "on")], True)] * 2, told
    assert "525: refused: hold_new_rooms holds 'on', since " in told[1][2], told
    assert "525 back: refused: hold_new_rooms holds 'on', since " in told[2][2], told

    told = _525_told(_SETTINGS_WITHOUT_A_KEY, (put % (key, "off")) * 2, sql)
    assert told[1][:2] == (off * 2, True), told
    assert "525: refused: this database holds 2 rows hold_new_rooms" in told[1][2], told


def test_377_keeps_its_statistics_object_across_a_second_run():
    """The object census above can only see a replaced statistics object if
    one exists: 377 must leave `stx_matches_pair` after its first run and the
    SAME object (one OID) after its second, its guard issuing neither the
    `CREATE STATISTICS` nor the `ANALYZE` again."""
    applied = _run(_apply_twice("377"))
    key = ("statistics", "stx_matches_pair")
    assert key in applied.objects_first, (
        "377 left no statistics object stx_matches_pair: %r"
        % sorted(applied.objects_first))
    assert applied.objects_second.get(key) == applied.objects_first[key], (
        "377's second run replaced or removed stx_matches_pair: %r -> %r"
        % (applied.objects_first[key], applied.objects_second.get(key)))


async def _fff_over(steps):
    """The findings table of _fff_prereq in a fresh schema, then each step in
    turn: a text is executed, a callable awaited on the connection. The answers
    of the callables, in order."""
    schema = "mfff_%s" % uuid.uuid4().hex[:10]
    conn = await asyncpg.connect(DSN)
    try:
        await conn.execute('CREATE SCHEMA "%s"' % schema)
        await conn.execute('SET search_path TO "%s"' % schema)
        await conn.execute(PREREQ[fff.NUMBER])
        out = []
        for step in steps:
            if callable(step):
                out.append(await step(conn))
            else:
                await conn.execute(step)
        return out
    finally:
        try:
            await conn.execute("ROLLBACK")
        except Exception:
            pass
        try:
            await conn.execute('DROP SCHEMA IF EXISTS "%s" CASCADE' % schema)
        finally:
            await conn.close()


async def _fff_times(conn):
    """{dedup key: the first time, as UTC text}."""
    return {r["k"]: r["t"] for r in await conn.fetch(
        "SELECT dedup_key k, to_char(first_found_at AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS') t "
        "FROM seat_evidence_findings")}


async def _fff_column(conn):
    row = await conn.fetchrow(
        "SELECT data_type t, is_nullable n, column_default d FROM information_schema.columns "
        "WHERE table_schema = current_schema() AND table_name = $1 AND column_name = $2", fff.TABLE, fff.COLUMN)
    return None if row is None else (row["t"], row["n"], row["d"])


def test_first_found_is_filled_with_the_earliest_time_a_row_still_holds():
    column, times = _run(_fff_over([migration_text(fff.NUMBER), _fff_column, _fff_times]))
    assert column == ("timestamp with time zone", "NO", "now()"), column
    assert times == {"a|b|2026-11-20": "2026-11-21 09:00:00",     # changed_at, the earlier of the two
                     "card k": "2026-12-20 10:00:00",
                     "combat k": "2026-12-01 08:00:00"}, times      # computed_at, where that is the earlier


def test_first_found_is_not_written_again_by_a_second_run_after_the_details_changed():
    """Between the runs a pass writes a later computed_at and changed_at on
    every row (read back, so that a second fill would show); the second run
    leaves the first times as the first run filled them."""
    async def later(conn):
        await conn.execute("UPDATE seat_evidence_findings SET changed_at = '2026-12-21 07:00:00+00', "
                           "computed_at = '2026-12-21 07:00:00+00', details = '{\"x\": 1}'::jsonb")
        return await conn.fetchval("SELECT min(LEAST(computed_at, changed_at)) = '2026-12-21 07:00:00+00' "
                                   "FROM seat_evidence_findings")
    sql = migration_text(fff.NUMBER)
    before, moved, after = _run(_fff_over([sql, _fff_times, later, sql, _fff_times]))
    assert moved is True
    assert after == before, (before, after)
    assert before["a|b|2026-11-20"] == "2026-11-21 09:00:00", before


def test_first_found_takes_the_default_when_an_insert_does_not_name_it():
    """The api that ran before the column inserts without it: the row takes the
    time of its own transaction."""
    async def old_insert(conn):
        async with conn.transaction():
            await conn.execute("INSERT INTO seat_evidence_findings (scope, dedup_key, rule_id, rules_rev, details) "
                               "VALUES ('game', 'x|a|b', 'R9', 'r', '{}'::jsonb)")
            return await conn.fetchval("SELECT first_found_at = now() AND first_found_at = computed_at "
                                       "FROM seat_evidence_findings WHERE dedup_key = 'x|a|b'")
    assert _run(_fff_over([migration_text(fff.NUMBER), old_insert])) == [True]


def test_first_found_rollback_removes_the_column_and_the_file_applies_again():
    rollback = fff.read(fff.ROLLBACK_NAME)
    gone, again = _run(_fff_over([migration_text(fff.NUMBER), rollback, rollback, _fff_column,
                                  migration_text(fff.NUMBER), _fff_column]))
    assert gone is None
    assert again == ("timestamp with time zone", "NO", "now()"), again


@pytest.mark.parametrize("state,plant", [
    ("another type", "ALTER TABLE seat_evidence_findings ADD COLUMN first_found_at TEXT NOT NULL DEFAULT 'x'"),
    ("nullable", "ALTER TABLE seat_evidence_findings ADD COLUMN first_found_at TIMESTAMPTZ DEFAULT now()"),
    ("no default", "ALTER TABLE seat_evidence_findings ADD COLUMN first_found_at TIMESTAMPTZ; "
                   "UPDATE seat_evidence_findings SET first_found_at = now(); "
                   "ALTER TABLE seat_evidence_findings ALTER COLUMN first_found_at SET NOT NULL"),
    ("no table", "DROP TABLE seat_evidence_findings"),
], ids=["another_type", "nullable", "no_default", "no_table"])
def test_first_found_refuses_a_column_of_another_form_and_a_missing_table(state, plant):
    with pytest.raises(asyncpg.PostgresError) as e:
        _run(_fff_over([plant, migration_text(fff.NUMBER)]))
    assert str(e.value).startswith("first_found_at: "), (state, str(e.value))


@pytest.mark.parametrize("which", ["forward", "rollback"])
def test_first_found_files_open_with_the_four_bounds_and_hold_one_statement(which):
    name, verb = {"forward": (fff.NAME, "DO"), "rollback": (fff.ROLLBACK_NAME, "ALTER")}[which]
    stmts = _top_level_statements(fff.read(name))
    assert [s.split()[0].upper() for s in stmts] == ["BEGIN", "SET", "SET", "SET", "SET", verb, "COMMIT"], stmts
    assert [" ".join(s.split()) for s in stmts[1:5]] == [
        "SET LOCAL lock_timeout = '5s'", "SET LOCAL idle_in_transaction_session_timeout = '5s'",
        "SET LOCAL statement_timeout = '25s'", "SET LOCAL synchronous_commit = local"]


async def _391_column(conn):
    """(type, nullable, default, comment) of dc_events.leave_anchor_at in
    the current schema, or None when the column does not exist."""
    row = await conn.fetchrow("""
        SELECT format_type(a.atttypid, a.atttypmod) AS type,
               NOT a.attnotnull AS nullable,
               pg_get_expr(d.adbin, d.adrelid) AS default_expr,
               col_description(a.attrelid, a.attnum) AS comment
          FROM pg_attribute a
          LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
         WHERE a.attrelid = to_regclass(format('%I.dc_events', current_schema()))
           AND a.attname = 'leave_anchor_at' AND NOT a.attisdropped""")
    return None if row is None else dict(row)


def test_391_adds_a_nullable_leave_anchor_and_backfills_nothing():
    """The column 391 promises: timestamptz, nullable, no default, its
    comment present; every row that existed before it reads NULL (no
    backfill from created_at, which is the acceptance time); and the
    rollback file removes the column again."""
    async def go():
        schema = "m391c_%s" % uuid.uuid4().hex[:10]
        conn = await asyncpg.connect(DSN)
        try:
            await conn.execute('CREATE SCHEMA "%s"' % schema)
            await conn.execute('SET search_path TO "%s"' % schema)
            await conn.execute(PREREQ["391"])
            assert await _391_column(conn) is None
            await conn.execute(migration_text("391"))
            col = await _391_column(conn)
            nulls = await conn.fetchval(
                "SELECT count(*) FROM dc_events WHERE leave_anchor_at IS NULL")
            total = await conn.fetchval("SELECT count(*) FROM dc_events")
            await conn.execute(
                (SQL_DIR / "rollback_391_dc_events_leave_anchor.sql").read_text(encoding="utf-8"))
            after_rollback = await _391_column(conn)
            return col, nulls, total, after_rollback
        finally:
            try:
                await conn.execute('DROP SCHEMA IF EXISTS "%s" CASCADE' % schema)
            finally:
                await conn.close()

    col, nulls, total, after_rollback = _run(go())
    assert col is not None, "391 did not add dc_events.leave_anchor_at"
    assert col["type"] == "timestamp with time zone", col
    assert col["nullable"] is True and col["default_expr"] is None, col
    assert col["comment"] and "last server evidence" in col["comment"], col
    assert total == 2 and nulls == total, (
        "391 wrote a value into %d of %d existing rows; it must backfill nothing"
        % (total - nulls, total))
    assert after_rollback is None, "the rollback file left the column behind"


def test_391_refuses_a_same_named_column_of_another_type():
    """The post-check, with its control: a `leave_anchor_at` that already
    exists as text is accepted by the catalog guard (it only asks whether
    the name exists), so only the post-check can refuse it. The control is
    the same file over the table without the column, which must apply."""
    async def go(pre_column):
        schema = "m391t_%s" % uuid.uuid4().hex[:10]
        conn = await asyncpg.connect(DSN)
        try:
            await conn.execute('CREATE SCHEMA "%s"' % schema)
            await conn.execute('SET search_path TO "%s"' % schema)
            await conn.execute(PREREQ["391"])
            if pre_column:
                await conn.execute("ALTER TABLE dc_events ADD COLUMN leave_anchor_at TEXT")
            try:
                await conn.execute(migration_text("391"))
                verdict = None
            except Exception as ex:
                verdict = "%s: %s" % (type(ex).__name__, ex)
                # the file's own BEGIN is still open and aborted
                await conn.execute("ROLLBACK")
            return verdict, await _391_column(conn)
        finally:
            try:
                await conn.execute("ROLLBACK")
            except Exception:
                pass
            try:
                await conn.execute('DROP SCHEMA IF EXISTS "%s" CASCADE' % schema)
            finally:
                await conn.close()

    control, col = _run(go(False))
    assert control is None and col["type"] == "timestamp with time zone", (control, col)
    verdict, col = _run(go(True))
    assert verdict is not None and "391: dc_events.leave_anchor_at is text" in verdict, verdict
    assert col["type"] == "text", col


# How long 391 can hold its lock BEFORE COMMIT. lock_timeout bounds only the WAIT for the
# table lock; a first run that has it keeps ACCESS EXCLUSIVE until COMMIT, so
# a runner stopped between the DO and COMMIT would stop the table for as long
# as it stays stopped. Both files therefore open with three timeouts and hold
# exactly one statement between them and COMMIT. statement_timeout and
# idle_in_transaction_session_timeout have separate budgets and PostgreSQL 16
# has no transaction_timeout, so the hold up to COMMIT is bounded by THEIR
# SUM, held here to _391_HOLD_BOUND_S. The COMMIT's own local completion (the
# WAL flush and the transaction-status write) is outside every setting, for
# this and every PostgreSQL transaction; the fourth line keeps it local (no
# standby wait). The stated bound is 30 s plus that local completion.

_391_FILES = {
    "migration": "391_dc_events_leave_anchor.sql",
    "rollback": "rollback_391_dc_events_leave_anchor.sql",
}
_391_TIMEOUTS = (
    "SET LOCAL lock_timeout = '5s'",
    "SET LOCAL idle_in_transaction_session_timeout = '5s'",
    "SET LOCAL statement_timeout = '25s'",
    "SET LOCAL synchronous_commit = local",
)
_391_HOLD_BOUND_S = 30.0


def _391_commit_waits_locally(stmts) -> bool:
    """True when exactly one SET LOCAL synchronous_commit line sets it to
    `local`: the COMMIT (outside every timeout) then completes locally -- WAL
    flush and transaction-status write, which no setting bounds -- and never
    waits for a synchronous standby."""
    got = [s for s in stmts if s.startswith("SET LOCAL synchronous_commit")]
    return got == ["SET LOCAL synchronous_commit = local"]


def test_the_commit_wait_check_refuses_a_missing_or_other_value():
    """The negative control of the fourth line: missing, any other value
    and a duplicate all fail; only `local` passes."""
    head = ["BEGIN", "SET LOCAL lock_timeout = '5s'"]
    assert _391_commit_waits_locally(head + ["SET LOCAL synchronous_commit = local"])
    assert not _391_commit_waits_locally(head)
    for other in ("on", "remote_apply", "remote_write", "off", "'local'"):
        assert not _391_commit_waits_locally(
            head + ["SET LOCAL synchronous_commit = %s" % other]), other
    assert not _391_commit_waits_locally(
        head + ["SET LOCAL synchronous_commit = local"] * 2)
_PG_UNITS = {"us": 1e-6, "ms": 1e-3, "s": 1.0, "min": 60.0, "h": 3600.0, "d": 86400.0}


def _pg_seconds(value: str) -> float:
    """A PostgreSQL time setting in seconds; a bare number is milliseconds
    (the unit of both timeouts). 0 means unbounded, returned as inf."""
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(us|ms|s|min|h|d)?\s*", value)
    assert m, value
    n = float(m.group(1)) * _PG_UNITS[m.group(2) or "ms"]
    return float("inf") if n == 0 else n


def _391_hold_bound(stmts) -> float:
    """Seconds a run of these statements can HOLD a lock it took BEFORE
    COMMIT: its statement_timeout plus its idle_in_transaction_session_timeout,
    each read from its SET LOCAL line (missing = unbounded). The COMMIT's
    local completion (WAL flush, transaction-status write) is on top, as the
    migration states; no setting bounds it."""
    def setting(name):
        got = [re.fullmatch(r"SET LOCAL %s = '([^']*)'" % name, s) for s in stmts]
        got = [g.group(1) for g in got if g]
        assert len(got) <= 1, (name, got)
        return _pg_seconds(got[0]) if got else float("inf")
    return setting("statement_timeout") + setting("idle_in_transaction_session_timeout")


def test_the_hold_bound_check_refuses_thirty_plus_five():
    """The negative control of the sum rule: the round-1 values (30 s
    statement, 5 s idle) exceed the before-COMMIT bound; each missing line is
    unbounded."""
    head = ["BEGIN", "SET LOCAL lock_timeout = '5s'"]
    assert _391_hold_bound(head + ["SET LOCAL idle_in_transaction_session_timeout = '5s'",
                                   "SET LOCAL statement_timeout = '30s'"]) == 35.0
    assert _391_hold_bound(head + ["SET LOCAL statement_timeout = '25s'"]) == float("inf")
    assert _391_hold_bound(head + ["SET LOCAL idle_in_transaction_session_timeout = '5000'",
                                   "SET LOCAL statement_timeout = '25s'"]) == 30.0


def _top_level_statements(sql: str) -> list:
    """The file's statements in order, comments dropped, each without its
    terminating semicolon and otherwise as written (adjacent string
    literals need their newline). A semicolon inside a dollar-quoted body
    (the DO block) does not end a statement."""
    body = "\n".join(line for line in sql.splitlines()
                     if not line.lstrip().startswith("--"))
    out, cur, i, tag = [], [], 0, None
    while i < len(body):
        if tag is None:
            m = re.match(r"\$[A-Za-z0-9_]*\$", body[i:])
            if m:
                tag = m.group(0)
                cur.append(tag)
                i += len(tag)
                continue
            if body[i] == ";":
                stmt = "".join(cur).strip()
                if stmt:
                    out.append(stmt)
                cur, i = [], i + 1
                continue
            cur.append(body[i])
            i += 1
        else:
            j = body.find(tag, i)
            assert j >= 0, "unterminated %s in the file" % tag
            cur.append(body[i:j + len(tag)])
            i, tag = j + len(tag), None
    assert not " ".join("".join(cur).split()), "text after the last semicolon"
    return out


@pytest.mark.parametrize("which", sorted(_391_FILES))
def test_391_opens_with_three_timeouts_and_one_statement_before_commit(which):
    """BEGIN, the four SET LOCAL lines, ONE statement (the DO block in the
    migration, the DROP in the rollback), COMMIT -- nothing else, in that
    order. What this proves: everything before COMMIT is bounded (statement +
    idle <= 30 s) and the COMMIT waits for no standby. What it cannot prove,
    because no setting provides it: a bound on the COMMIT's local completion
    (WAL flush, transaction-status write)."""
    stmts = [" ".join(s.split()) for s in _top_level_statements(
        (SQL_DIR / _391_FILES[which]).read_text(encoding="utf-8"))]
    assert stmts[0] == "BEGIN" and stmts[-1] == "COMMIT", stmts
    n = len(_391_TIMEOUTS)
    assert tuple(stmts[1:1 + n]) == _391_TIMEOUTS, (
        "%s: the statements after BEGIN are %r; they must be exactly %r"
        % (_391_FILES[which], stmts[1:1 + n], _391_TIMEOUTS))
    assert len(stmts) == n + 3, (
        "%s: %d statements between the SET LOCAL lines and COMMIT (%r); the "
        "transaction must hold exactly one" % (_391_FILES[which], len(stmts) - n - 2,
                                               stmts[1 + n:-1]))
    if which == "migration":
        assert stmts[1 + n].startswith("DO $"), stmts[1 + n]
    else:
        assert stmts[1 + n].startswith("ALTER TABLE dc_events DROP COLUMN"), stmts[1 + n]
    assert _391_commit_waits_locally(stmts), (
        "%s: the COMMIT is outside every timeout; it must complete locally "
        "and wait for no standby (SET LOCAL synchronous_commit = local)" % _391_FILES[which])
    bound = _391_hold_bound(stmts)
    assert bound <= _391_HOLD_BOUND_S, (
        "%s: statement_timeout + idle_in_transaction_session_timeout = %ss; the "
        "two budgets are separate (PostgreSQL 16 has no transaction_timeout), so "
        "the lock can be held that long before COMMIT, over the %ss before-COMMIT "
        "bound (the COMMIT's local completion is on top)"
        % (_391_FILES[which], bound, _391_HOLD_BOUND_S))


async def _391_stopped_before_commit(which, idle_for):
    """Run the file up to (not including) COMMIT, read the three settings
    inside that transaction, then leave the session idle for `idle_for`
    seconds as a stopped runner would. Returns the settings, whether
    another session could then take ACCESS EXCLUSIVE on dc_events within
    one second, what the stopped session's next statement met, and whether
    the column exists afterwards."""
    stmts = _top_level_statements((SQL_DIR / _391_FILES[which]).read_text(encoding="utf-8"))
    assert stmts[-1] == "COMMIT", stmts
    schema = "m391i_%s" % uuid.uuid4().hex[:10]
    other = await asyncpg.connect(DSN)
    runner = await asyncpg.connect(DSN)
    try:
        await other.execute('CREATE SCHEMA "%s"' % schema)
        await other.execute('SET search_path TO "%s"' % schema)
        await runner.execute('SET search_path TO "%s"' % schema)
        await other.execute(PREREQ["391"])
        if which == "rollback":
            await other.execute(migration_text("391"))
        # Unbounded session defaults, so only the file's own SET LOCAL lines
        # can end the stopped runner (a database or role default would
        # otherwise pass this test for a file without them).
        for name in ("lock_timeout", "statement_timeout",
                     "idle_in_transaction_session_timeout"):
            await runner.execute("SET %s = 0" % name)
        await runner.execute("SET synchronous_commit = on")
        for stmt in stmts[:-1]:
            await runner.execute(stmt)
        settings = {
            name: await runner.fetchval("SHOW %s" % name)
            for name in ("lock_timeout", "idle_in_transaction_session_timeout",
                         "statement_timeout", "synchronous_commit")}
        await asyncio.sleep(idle_for)
        try:
            await other.execute(
                "BEGIN; SET LOCAL lock_timeout = '1s'; "
                "LOCK TABLE dc_events IN ACCESS EXCLUSIVE MODE; ROLLBACK;")
            lock = "taken"
        except Exception as ex:
            lock = type(ex).__name__
            await other.execute("ROLLBACK")
        try:
            await runner.fetchval("SELECT 1")
            runner_next = "answered"
        except Exception as ex:
            runner_next = type(ex).__name__
        column = await _391_column(other)
        return settings, lock, runner_next, column
    finally:
        try:
            await runner.close()
        except Exception:
            pass
        try:
            await other.execute('DROP SCHEMA IF EXISTS "%s" CASCADE' % schema)
        finally:
            await other.close()


@pytest.mark.parametrize("which", sorted(_391_FILES))
def test_391_a_runner_stopped_before_commit_loses_its_lock(which):
    """The behaviour the timeouts exist for. A runner that stops after the
    DO (or the DROP) and never sends COMMIT is ended by the server once it
    has idled 5 s, the transaction rolls back, and the table lock goes with
    it: another session takes ACCESS EXCLUSIVE inside one second, and the
    file's change is undone (the migration's column absent, the rollback's
    column still there). Without idle_in_transaction_session_timeout the
    session idles on, holding the lock, and the other session times out."""
    settings, lock, runner_next, column = _run(_391_stopped_before_commit(which, 6.5))
    assert lock == "taken", (
        "%s: after the runner idled 6.5 s inside its transaction another session "
        "still could not lock dc_events (%s); the stopped runner kept its lock"
        % (_391_FILES[which], lock))
    assert runner_next != "answered", (
        "%s: the stopped runner's session was still alive after 6.5 s idle in "
        "its transaction" % _391_FILES[which])
    assert settings == {"lock_timeout": "5s",
                        "idle_in_transaction_session_timeout": "5s",
                        "statement_timeout": "25s",
                        "synchronous_commit": "local"}, settings
    if which == "migration":
        assert column is None, "the stopped first run's column survived its rollback: %r" % column
    else:
        assert column is not None, "the stopped rollback's DROP survived its rollback"


def test_336_probe_cleanup_cannot_reach_a_same_named_ordinary_table():
    """THE CONTROL FOR THE ARM ABOVE, ON THE STATEMENT IT WAS WRITTEN FOR.

    336's post-check derives the expected constraint rendering by writing this
    file's own predicate on a throwaway table called `m336_expected_probe`,
    and drops any leftover of that name first. Unqualified, that DROP resolves
    on the search path and a database that happens to hold an ordinary table
    of the name loses it, with the deletion committed alongside the rest of
    the file. Qualified `pg_temp.`, the only relation it can reach is the one
    the post-check makes itself.

    A table of exactly that name is planted between the two runs, so the
    second run is the one that has to leave it alone. The planted table
    carries a row, because a table that is dropped and re-created by some
    later statement would otherwise read as survival.
    """
    witness = "zz_m336_inventory_witness_%s" % uuid.uuid4().hex[:8]
    applied = _run(_apply_twice(
        "336",
        between=("CREATE TABLE m336_expected_probe (kind text); "
                 "INSERT INTO m336_expected_probe VALUES ('keep me'); "
                 "CREATE TABLE public.%s (x int)" % witness),
        cleanup="DROP TABLE IF EXISTS public.%s" % witness))
    planted = [row for row in applied.relations_first
               if row[1] == "m336_expected_probe"]
    assert planted, (
        "the planted table is not in the inventory taken before the second "
        "run, so this control is rehearsing nothing: %r"
        % (sorted(applied.relations_first),))

    # THE INVENTORY'S REACH, as a positive signal rather than a claim about
    # the query. The second table is planted in `public`, which is not the
    # schema the migration runs in; an inventory narrowed to
    # `current_schema()` would be blind to every relation outside it and this
    # assertion is what says so.
    assert [row for row in applied.relations_first if row[1] == witness], (
        "the inventory did not see a relation planted outside the schema the "
        "migration runs in, so a table deleted anywhere else in the database "
        "would not be reported: %r" % (sorted(applied.relations_first)[:20],))
    gone = sorted("%s.%s (%s)" % row
                  for row in applied.relations_first - applied.relations_second)
    assert not gone, (
        "336's second run removed %s. Its probe cleanup has to be scoped to "
        "this session's temporary schema -- an unqualified name reaches "
        "whatever the search path offers." % (gone,))


async def _xids(conn, table):
    """Every transaction id a row of ``table`` carries now, as xmin or xmax,
    and '0' (no xmax); only '0' when the table does not exist yet (the first
    run creates it)."""
    if await conn.fetchval("SELECT to_regclass($1) IS NULL", table):
        return {"0"}
    rows = await conn.fetch("SELECT xmin::text AS n, xmax::text AS x FROM %s" % table)
    return {"0"} | {r["n"] for r in rows} | {r["x"] for r in rows}


async def _second_run_under_lock(number, table, holder_sql, rows=False, plant=""):
    """Apply the file, then apply it AGAIN while another session holds a lock.

    Returns ``(control, verdict, outside, held)``. ``control`` is what an
    explicitly ACCESS-EXCLUSIVE statement did under the same holder, and it is
    not decoration: without it, "the re-run completed" is exactly what this
    probe would also print if the holder had failed to take any lock at all,
    which is a check that cannot fail dressed up as a live experiment
    (#689/#342). The control runs under its own short lock_timeout so the
    proof costs milliseconds rather than the file's own five seconds.

    With ``rows`` the holder also takes the row locks an ordinary writer holds
    (_WRITER_ROWS) on every row OUTSIDE the first run's footprint: the rows
    the first run wrote or locked carry an xmin or xmax the table did not
    hold before it, and every other row -- this number's bystander included
    (_BYSTANDERS, inserted after the first run) -- is held. ``outside`` is how
    many rows that is, ``held`` how many the holder locked (None without
    ``rows``). ``plant`` is SQL run at the start of the SECOND execution only.
    The second execution runs under a session lock_timeout of 5 s, so a wait
    on the holder fails rather than hangs (333 sets none of its own).
    """
    sql = migration_text(number)
    schema = "mlock%s_%s" % (number, uuid.uuid4().hex[:8])
    doer = await asyncpg.connect(DSN)
    holder = await asyncpg.connect(DSN)
    try:
        await doer.execute('CREATE SCHEMA "%s"' % schema)
        await doer.execute('SET search_path TO "%s"' % schema)
        await holder.execute('SET search_path TO "%s"' % schema)
        if PREREQ[number].strip():
            await doer.execute(PREREQ[number])
        before = await _xids(doer, table)
        await _run_file(doer, sql)
        after = await doer.fetch("SELECT ctid::text AS c, xmin::text AS n, xmax::text AS x FROM %s"
                                 % table)
        footprint = {r["c"] for r in after if r["n"] not in before or r["x"] not in before}
        bystander = _BYSTANDERS.get((number, table))
        if bystander:
            await doer.execute(bystander[0])
        outside = [r["c"] for r in await doer.fetch("SELECT ctid::text AS c FROM %s" % table)
                   if r["c"] not in footprint]

        tx = holder.transaction()
        await tx.start()
        await holder.execute(holder_sql)
        held = await holder.fetchval(_WRITER_ROWS % table, outside) if rows else None
        try:
            # CONTROL. `ADD COLUMN IF NOT EXISTS` over a column that cannot
            # exist: it writes nothing, and it takes ACCESS EXCLUSIVE in order
            # to decide that -- which is the very property under test.
            await doer.execute(
                "BEGIN; SET LOCAL lock_timeout = '300ms'; "
                "ALTER TABLE %s ADD COLUMN IF NOT EXISTS _lock_control int; "
                "ROLLBACK;" % table)
            control = "completed"
        except Exception as ex:
            control = type(ex).__name__
        try:
            await doer.execute("ROLLBACK")
        except Exception:
            pass

        await doer.execute("SET lock_timeout = '5s'")
        try:
            await _run_file(doer, plant + sql)
            verdict = None
        except Exception as ex:
            verdict = "%s: %s" % (type(ex).__name__, ex)
        await tx.rollback()
        return control, verdict, len(outside), held
    finally:
        try:
            await doer.execute("ROLLBACK")
        except Exception:
            pass
        try:
            await doer.execute('DROP SCHEMA IF EXISTS "%s" CASCADE' % schema)
        finally:
            await doer.close()
            await holder.close()


_HOLDERS = {
    "an ordinary reader": "SELECT count(*) FROM %s",
    "an ordinary writer": "LOCK TABLE %s IN ROW EXCLUSIVE MODE",
}

# What an ordinary writer holds besides its table lock: FOR NO KEY UPDATE, the
# row lock a non-key UPDATE takes, on the rows it writes. The writer case takes
# it on every row outside the first run's footprint. A file that locks its own
# rows first and judges them after (396, 398 and 399; learning #1072 bounds
# that wait at 5 s and the hold at 25 s) locks those same rows again on a
# second run, by design: they are its footprint. A lock on any other row is
# what the writer case's row half catches.
_WRITER_ROWS = ("WITH held AS (SELECT 1 FROM %s WHERE ctid::text = ANY($1::text[]) "
                "FOR NO KEY UPDATE) SELECT count(*) FROM held")

# (number, table) -> (insert, predicate): one row per table that neither run
# writes or locks, inserted after the first run, so every writer case of these
# numbers has a row outside the footprint to hold. Their fixtures alone leave
# some tables with none: 398's and 399's faces are all targets, 397's
# provenance table starts empty, and 410 writes every proposal and audit row it
# is given. Each row is in a state both runs leave alone: 410 retires LIVE keys
# outside its manifest and supersedes PENDING proposals, so its key is retired
# already and its proposal rejected.
_BYSTANDER_KEY = "f410000000000003"
_SHOP_BYSTANDER = ("INSERT INTO shop_items (sku, kind, name, price) "
                   "VALUES ('bystander_row_lock', 'title', 'a bystander', 0)",
                   "sku = 'bystander_row_lock'")
_PROVENANCE_BYSTANDER = ("INSERT INTO shop_item_release_provenance (migration, shop_item_id, "
                         "submission_id, released_at, published_revision) "
                         "VALUES ('bystander', 0, 0, NOW(), 1)",
                         "migration = 'bystander'")
_BYSTANDERS = {
    ("397", "shop_items"): _SHOP_BYSTANDER,
    ("397", "shop_item_release_provenance"): _PROVENANCE_BYSTANDER,
    ("398", "shop_items"): _SHOP_BYSTANDER,
    ("398", "cosmetic_submissions"): (
        "INSERT INTO cosmetic_submissions (artist_steam_id, name, slot, png_data, png_bytes) "
        "SELECT artist_steam_id, 'a bystander', slot, decode('00', 'hex'), 1 "
        "FROM cosmetic_submissions ORDER BY id LIMIT 1",
        "name = 'a bystander'"),
    ("398", "shop_item_release_provenance"): _PROVENANCE_BYSTANDER,
    ("399", "shop_items"): _SHOP_BYSTANDER,
    ("410", "i18n_keys"): (
        "INSERT INTO i18n_keys (key_id, namespace, msgctxt, source_hash, retired_at) VALUES "
        "('%s', 'game', 'a bystander', repeat('1', 40), TIMESTAMPTZ '2026-08-01 10:00+00')"
        % _BYSTANDER_KEY,
        "key_id = '%s'" % _BYSTANDER_KEY),
    ("410", "i18n_entries"): (
        "INSERT INTO i18n_entries (key_id, language_code, target, state, approved_source_hash) "
        "VALUES ('%s', 'de', 'a bystander', 'approved', repeat('1', 40))" % _410_OUTSIDE_RETIRED,
        "key_id = '%s' AND language_code = 'de'" % _410_OUTSIDE_RETIRED),
    ("410", "i18n_proposals"): (
        "INSERT INTO i18n_proposals (key_id, language_code, source_hash, proposed_target, "
        "proposer_steam_id, status) VALUES ('%s', 'de', repeat('1', 40), 'a bystander', "
        "'76561190000000004', 'rejected')" % _410_OUTSIDE_RETIRED,
        "proposed_target = 'a bystander'"),
    ("410", "i18n_review_events"): (
        "INSERT INTO i18n_review_events (actor_steam_id, actor_role, language_code, key_id, "
        "action, detail) VALUES ('76561190000000004', 'moderator', 'de', NULL, 'reject', "
        "'a bystander')",
        "detail = 'a bystander'"),
}

_LOCK_CASES = [(number, table, who)
               for number in ("331", "332", "333", "336", "377", "391", "396", "397", "398", "399",
                              "401", "410", "415", "416", "449", "472", fff.NUMBER, fuf.NUMBER, "489", "520",
                              rmi.NUMBER)
               for table in TABLES[number]
               for who in sorted(_HOLDERS)]


@pytest.mark.parametrize("number,table,who", _LOCK_CASES)
def test_a_second_run_takes_no_blocking_lock(number, table, who):
    """WHAT A RE-RUN LOCKS, which is a different question from what it writes.

    Every test above measures the rows and the object OIDs a second run
    leaves, and a file can pass all of them while still stopping the table
    dead: `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` and `CREATE INDEX IF NOT
    EXISTS` each take their lock BEFORE they evaluate the existence test, so
    that spelling is a no-op only in what it writes. 331, 332 and 336 each
    carry `SET LOCAL lock_timeout = '5s'` (333 has none, and needs none --
    it establishes one table and locks nothing that was already there), so on
    a live primary the result is not a slow re-run but an aborted one -- and
    while it queues, every new reader of the table queues behind it.

    The measurement is therefore behavioural rather than a reading of the
    statements: hold the lock an ordinary request holds, re-apply the file,
    and require it to get all the way through.

    An ordinary writer holds row locks as well as its table lock, so the
    writer case also holds FOR NO KEY UPDATE on every row outside the first
    run's footprint (_WRITER_ROWS): a second run that takes a row lock there
    -- a `SELECT ... FOR UPDATE` in a guard, say -- would stop a writer of that
    row, and fails here. For 397 to 410 the rows held include a bystander
    (_BYSTANDERS), so their row half always holds at least one row; the
    planted test below proves it can fail.
    """
    holder_sql = _HOLDERS[who] % table
    rows = who == "an ordinary writer"
    control, verdict, outside, held = _run(_second_run_under_lock(number, table, holder_sql, rows))
    if rows:
        assert held == outside, (
            "the writer holder locked %r of the %d rows of %s outside the first "
            "run's footprint" % (held, outside, table))
        assert outside >= 1 or (number, table) not in _BYSTANDERS, (
            "no row of %s outside the first run's footprint to hold, bystander "
            "included: the row half would read nothing" % table)
    assert control == "LockNotAvailableError", (
        "the control did not fire: an ALTER TABLE needing ACCESS EXCLUSIVE on "
        "%s ran to completion while %s was supposed to be holding a lock on it "
        "(the control reported %r). Until that can fail, this test cannot tell "
        "a re-run that takes no lock from a holder that took none."
        % (table, who, control))
    assert verdict is None, (
        "%s re-applied while %s held a lock on %s ABORTED: %s. A re-run must "
        "not queue behind -- or in front of -- ordinary traffic on a live "
        "table: guard the statement on the catalog so it is never issued, "
        "rather than spelling it IF NOT EXISTS."
        % (MIGRATION_FILES[number], who, table, verdict))


@pytest.mark.parametrize("number,table", sorted(_BYSTANDERS))
def test_a_second_run_row_lock_outside_its_footprint_fails_the_writer_case(number, table):
    """The writer case's row half can fail, for each of the ten 397-to-410
    writer cases: plant a row lock on the bystander -- a row the first run
    neither wrote nor locked -- at the start of the second execution, and the
    writer holder stops it (LockNotAvailableError at the 5 s session
    lock_timeout). The same plant under the reader holder, which takes no row
    lock, goes through: the failure is the row lock's, not the table's."""
    assert _BYSTANDER_KEY not in _410_manifest()
    plant = "SELECT 1 FROM %s WHERE %s FOR UPDATE;\n" % (table, _BYSTANDERS[(number, table)][1])
    control, verdict, outside, held = _run(_second_run_under_lock(
        number, table, _HOLDERS["an ordinary writer"] % table, True, plant))
    assert control == "LockNotAvailableError", control
    assert held == outside and outside >= 1, (held, outside)
    assert verdict is not None and verdict.startswith("LockNotAvailableError"), verdict
    control, verdict, _, held = _run(_second_run_under_lock(
        number, table, _HOLDERS["an ordinary reader"] % table, False, plant))
    assert control == "LockNotAvailableError" and held is None, (control, held)
    assert verdict is None, ("the plant failed under the reader holder too, so the "
                             "writer case's failure is not the row lock's: %s" % verdict)


# ── The specific hazards each guard was written for ─────────────────────────

def test_331_does_not_revoke_a_later_activation():
    """THE MONEY ONE. 331's header says a later release flips the eight entry
    rungs `catalog_ready = TRUE` in the deploy that wires the progression
    hook. Replaying 331 after that release must not take them back off sale.

    The `between` block IS that later release, reduced to the one statement it
    would run.
    """
    applied = _run(_apply_twice("331", between="""
        UPDATE shop_items si SET catalog_ready = TRUE
          FROM title_ladders tl
         WHERE tl.sku = si.sku AND tl.tier = 1;
    """))
    after = {r["row_text"] for r in applied.second["shop_items"]}
    before = {r["row_text"] for r in applied.first["shop_items"]}
    assert after == before, (
        "re-running 331 changed shop_items after the activation release had "
        "flipped the entry rungs on sale -- the repair statement is acting as "
        "a revocation")


def test_331_does_not_rewrite_ladder_metadata_on_a_rerun():
    """A hand-corrected threshold must survive a replay of the file.

    Not because editing the table is the right way to move a threshold -- it
    is not, `title_ladders.TIER_THRESHOLDS` is what the API reads -- but
    because a migration that silently reimposes its own literals is a
    migration whose re-run is a write.
    """
    # 11, not an arbitrary large number: 331's own post-checks assert that
    # thresholds climb with tier inside a line, and an edit that broke that
    # would abort the second run for a reason that has nothing to do with the
    # property under test. rat tier 2 sits between 0 and 30.
    applied = _run(_apply_twice("331", between="""
        UPDATE title_ladders SET threshold = 11 WHERE sku = 'title_ladder_rat_2';
    """))
    row = [r["row_text"] for r in applied.second["title_ladders"]
           if "title_ladder_rat_2" in r["row_text"]]
    assert row and ",11)" in row[0], (
        "re-running 331 overwrote an edited title_ladders row: %s" % row)


async def _open_edition_boundary(number="332", *, between=None):
    """Apply 332 (optionally with an operator edit between the runs) and read
    the open edition's boundary back as a VALUE.

    Not out of the row-as-text fingerprint: `record::text` renders a
    timestamptz in the SESSION's timezone, so a UTC boundary comes back as
    "2026-12-20 16:00:00-08" on this seat and a substring test for the date
    Sid chose passes or fails on where the test is running. That is the shape
    of an assertion that measures the wrong thing (#342).
    """
    schema = "m332_%s" % uuid.uuid4().hex[:10]
    conn = await asyncpg.connect(DSN)
    try:
        await conn.execute('CREATE SCHEMA "%s"' % schema)
        await conn.execute('SET search_path TO "%s"' % schema)
        await conn.execute(PREREQ["332"])
        sql = migration_text("332")
        # The instant the file's own `now()` is about to be read against,
        # taken from the SERVER: the expected boundary is derived from this
        # rather than written down, and deriving it from the test runner's
        # clock would compare two different clocks.
        applied_at = await conn.fetchval("SELECT now()")
        await conn.execute(sql)
        after_first = await conn.fetchval(
            "SELECT ends_at_planned FROM pc_editions WHERE ended_at IS NULL")
        if between:
            await conn.execute(between)
        await conn.execute(sql)
        after_second = await conn.fetchval(
            "SELECT ends_at_planned FROM pc_editions WHERE ended_at IS NULL")
        return after_first, after_second, applied_at
    finally:
        try:
            await conn.execute('DROP SCHEMA IF EXISTS "%s" CASCADE' % schema)
        finally:
            await conn.close()


def test_332_does_not_rearm_an_edition_somebody_unscheduled():
    """NULL is the supported "stop the clock" state, so a replay that fills it
    in again is a replay that restarts a season nobody restarted."""
    _first, second, _at = _run(_open_edition_boundary(between="""
        UPDATE pc_editions SET ends_at_planned = NULL WHERE ended_at IS NULL;
    """))
    assert second is None, (
        "re-running 332 re-armed a deliberately cleared schedule to %s" % second)


# The season series 332 derives its anchor from: 21 Dec 2026 00:00 UTC, then
# every fourth month, which is the 21 Dec / 21 Apr / 21 Aug cadence the
# rollover in main.py walks.
_SERIES_ORIGIN = _dt.datetime(2026, 12, 21, tzinfo=_dt.timezone.utc)
_SERIES_CANDIDATES = 121          # the file's generate_series(0, 120)


def _expected_first_boundary(as_of):
    """The first member of the season series strictly after `as_of`.

    Written out in Python on purpose. The migration derives this in SQL; a
    test that pins the answer as a LITERAL is the expiry that was taken out
    of the file, put back into its gate -- from 2026-12-21 onward the shipped
    file correctly seeds 2027-04-21, and a test holding the solstice would go
    red on a migration that is right. Two independent derivations of the same
    rule disagree loudly and cost nothing while they agree.
    """
    for n in range(_SERIES_CANDIDATES):
        months = (_SERIES_ORIGIN.month - 1) + 4 * n
        candidate = _SERIES_ORIGIN.replace(
            year=_SERIES_ORIGIN.year + months // 12, month=months % 12 + 1)
        if candidate > as_of:
            return candidate
    return None


def test_332_seeds_the_first_boundary_on_a_clean_database():
    """The positive control for the negative above: on a first run the file
    must actually write a boundary, or every no-op assertion here is passing
    on a statement that does nothing at all.

    WHICH boundary is derived from the rule, not written down; see
    `_expected_first_boundary`. The properties asserted are the ones that make
    an answer right at any date: it is in the series, it is in the future, and
    it is the FIRST such member -- the one before it has already passed. A
    file that seeded the second member would satisfy the first two.
    """
    first, second, applied_at = _run(_open_edition_boundary())
    assert first is not None, "332 seeded no boundary on a clean database"
    utc = first.astimezone(_dt.timezone.utc)
    expected = _expected_first_boundary(applied_at)
    assert expected is not None, (
        "the season series is exhausted as of %s, so this test can no longer "
        "say what the file should have seeded" % applied_at)
    # In the series, stated against the value itself rather than against the
    # helper, so the two say it independently.
    assert (utc.day, utc.month, utc.hour, utc.minute) in [
        (21, 12, 0, 0), (21, 4, 0, 0), (21, 8, 0, 0)], (
        "332 seeded %s, which is not a 21 Dec / 21 Apr / 21 Aug 00:00 UTC "
        "boundary" % utc)
    assert utc > applied_at, (
        "332 seeded %s, which is not in the future as of the server's own %s"
        % (utc, applied_at))
    months = (utc.month - 1) - 4
    previous = utc.replace(year=utc.year + months // 12, month=months % 12 + 1)
    assert previous <= applied_at, (
        "332 seeded %s, but the boundary before it (%s) is also still in the "
        "future -- the file skipped a season" % (utc, previous))
    assert utc == expected, (
        "332 seeded %s; the first boundary after the server's own %s is %s"
        % (utc, applied_at, expected))
    assert second == first, "the second run moved the boundary to %s" % second


def test_332_boundary_derivation_does_not_expire():
    """The shipped series expression, EXECUTED, with its `now()` replaced by a
    date this test chooses.

    The expression is lifted out of the migration file rather than retyped:
    a copy would keep passing after the file changed, which is the whole
    failure mode (#342). It is asserted against dates on both sides of the
    original fixed boundary, because the defect this replaced was a file that
    aborted once that one date was in the past.
    """
    sql = migration_text("332")
    match = re.search(r"-- @m332-anchor-begin\n(.*?)\n-- @m332-anchor-end",
                      sql, re.S)
    assert match, ("332's boundary derivation no longer sits between the "
                   "@m332-anchor markers; the markers exist for this test and "
                   "for nothing else, so move them with the expression")
    expression = match.group(1)
    assert "now()" in expression, (
        "the extracted derivation does not read now(), so substituting an "
        "as-of date below would prove nothing about when it is evaluated")
    # The one substitution: the file asks "after now", this test asks "after a
    # date I choose". Everything else is the shipped text.
    probe = "SELECT (%s)" % expression.replace("now()", "$1")

    as_of_dates = ("2026-09-19", "2026-12-20", "2026-12-22",
                   "2027-05-01", "2031-01-05")

    async def _go():
        conn = await asyncpg.connect(DSN)
        try:
            # A DST zone on purpose. The defect this derivation was rewritten
            # to remove only shows in one: under US/Pacific the naive form
            # stepped from 2026-12-21 00:00 UTC to 2027-04-20 23:00 UTC and
            # lost the 21st. A UTC session would have hidden it.
            await conn.execute("SET TimeZone TO 'America/Los_Angeles'")
            out = {}
            for asof in as_of_dates:
                when = _dt.datetime.fromisoformat(asof).replace(
                    tzinfo=_dt.timezone.utc)
                out[asof] = await conn.fetchval(probe, when)
            return out
        finally:
            await conn.close()

    got = _run(_go())
    for asof, landed in got.items():
        assert landed is not None, (
            "the boundary series yields nothing as of %s -- a cold replay then "
            "seeds NULL or aborts, which is the expiry this derivation removed"
            % asof)
        utc = landed.astimezone(_dt.timezone.utc)
        assert utc.day == 21 and utc.month in (12, 4, 8) and utc.hour == 0, (
            "as of %s the series landed on %s, which is not a 21 Dec / 21 Apr / "
            "21 Aug 00:00 UTC boundary" % (asof, utc))
        assert utc.date().isoformat() > asof, (asof, utc)
        # The SHIPPED expression against the derivation the live test above
        # measures the migration with. Two implementations of one rule: while
        # they agree this costs nothing, and the date they would first
        # disagree on is the date one of them is wrong.
        when = _dt.datetime.fromisoformat(asof).replace(tzinfo=_dt.timezone.utc)
        assert utc == _expected_first_boundary(when), (
            "as of %s the shipped SQL lands on %s and the test-side derivation "
            "on %s; one of the two no longer states the season series"
            % (asof, utc, _expected_first_boundary(when)))
    today = got["2026-09-19"].astimezone(_dt.timezone.utc)
    assert (today.year, today.month, today.day) == (2026, 12, 21), (
        "against a FIXED as-of date of 2026-09-19 -- not against today -- the "
        "series must still land on the boundary Sid chose, 2026-12-21; it "
        "landed on %s" % today)


def test_333_does_not_reset_seeded_at_on_a_rerun():
    """`seeded_at` records when a colour was last derived from the assets. A
    re-run that touches all 67 turns it into "when somebody last ran the
    file", which is a different and useless fact."""
    applied = _run(_apply_twice("333"))
    before = {r["row_text"] for r in applied.first["pc_card_themes"]}
    after = {r["row_text"] for r in applied.second["pc_card_themes"]}
    assert before == after, "re-running 333 rewrote pc_card_themes rows"
    versions_before = {r["version"] for r in applied.first["pc_card_themes"]}
    versions_after = {r["version"] for r in applied.second["pc_card_themes"]}
    assert versions_before == versions_after, (
        "re-running 333 rewrote every row to the same values -- seeded_at was "
        "reset and the row versions moved")


def test_333_still_updates_a_row_whose_colour_actually_changed():
    """The negative control for the WHERE above: guarding the DO UPDATE must
    not turn the file into DO NOTHING, or a regenerated colour never lands."""
    applied = _run(_apply_twice("333", between="""
        UPDATE pc_card_themes SET hex = '#000000' WHERE card_name = 'Poison';
    """))
    row = [r["row_text"] for r in applied.second["pc_card_themes"]
           if r["row_text"].startswith("(Poison,")]
    assert row and "#00934C" in row[0], (
        "333 did not restore a colour that had drifted from the generator: %s"
        % row)


def test_336_does_not_rebuild_its_check_constraint():
    """The named hazard: DROP CONSTRAINT IF EXISTS + ADD CONSTRAINT takes an
    ACCESS EXCLUSIVE lock and revalidates the whole table on every run, to
    arrive at the constraint that was already there."""
    applied = _run(_apply_twice("336"))
    key = ("constraint", "bug_reports_kind_known")
    assert key in applied.objects_first, "336 did not create bug_reports_kind_known"
    assert applied.objects_first[key] == applied.objects_second[key], (
        "336 dropped and recreated bug_reports_kind_known on its second run")


def test_336_labels_existing_rows_and_admits_both_values():
    """Positive control: the column has to actually arrive, defaulted, over
    the row the prerequisite block planted."""
    async def _go():
        schema = "m336_%s" % uuid.uuid4().hex[:10]
        conn = await asyncpg.connect(DSN)
        try:
            await conn.execute('CREATE SCHEMA "%s"' % schema)
            await conn.execute('SET search_path TO "%s"' % schema)
            await conn.execute(PREREQ["336"])
            await conn.execute(migration_text("336"))
            kinds = await conn.fetch("SELECT kind FROM bug_reports")
            await conn.execute(
                "INSERT INTO bug_reports (steam_id, description, kind) "
                "VALUES ('76561190000000002', 'an automatic upload', 'auto')")
            with_auto = await conn.fetchval(
                "SELECT count(*) FROM bug_reports WHERE kind = 'auto'")
            refused = False
            try:
                await conn.execute(
                    "INSERT INTO bug_reports (steam_id, description, kind) "
                    "VALUES ('76561190000000003', 'a typo', 'atuo')")
            except asyncpg.exceptions.CheckViolationError:
                refused = True
            return [r["kind"] for r in kinds], with_auto, refused
        finally:
            try:
                await conn.execute('DROP SCHEMA IF EXISTS "%s" CASCADE' % schema)
            finally:
                await conn.close()

    kinds, with_auto, refused = _run(_go())
    assert kinds == ["report"], (
        "an existing player-filed row came out labelled %s" % kinds)
    assert with_auto == 1
    assert refused, (
        "a third kind value was accepted -- such a row falls out of both the "
        "report feed and the retention sweep, so nothing announces it and "
        "nothing ever deletes it")


def test_336_refuses_a_same_named_index_over_the_wrong_columns():
    """`CREATE INDEX IF NOT EXISTS` keeps whatever index already carries the
    name, over whatever columns.

    So a post-check that asks only whether the NAME exists passes for ever
    over an index on the wrong columns, and the retention sweep seq-scans
    `bug_reports` behind a check that says it cannot. The post-check reads
    `pg_get_indexdef` for exactly this case, and this is that case: an index
    with the right name and the wrong definition is planted first, and the
    migration has to REFUSE rather than adopt it.

    Run against a live server because `IF NOT EXISTS`'s adoption behaviour is
    the whole subject and cannot be read off the file.
    """
    async def _go():
        schema = "m336wrong_%s" % uuid.uuid4().hex[:10]
        conn = await asyncpg.connect(DSN)
        try:
            await conn.execute('CREATE SCHEMA "%s"' % schema)
            await conn.execute('SET search_path TO "%s"' % schema)
            await conn.execute(PREREQ["336"])
            # Right name, wrong columns -- and it has to be creatable before
            # `kind` exists, so it is over two columns that are already there.
            await conn.execute(
                "CREATE INDEX idx_bug_reports_kind_created "
                "ON bug_reports (status, created_at)")
            try:
                await conn.execute(migration_text("336"))
            except asyncpg.exceptions.RaiseError as ex:
                # The file opened its own BEGIN, so the RAISE leaves this
                # connection in a failed transaction and every later
                # statement -- including the cleanup below -- is refused
                # until it is ended. Rolling back here is also the positive
                # part of the result: the refusal took the whole migration
                # with it rather than leaving half of it committed.
                await conn.execute("ROLLBACK")
                return str(ex)
            return None
        finally:
            try:
                await conn.execute('DROP SCHEMA IF EXISTS "%s" CASCADE' % schema)
            finally:
                await conn.close()

    message = _run(_go())
    assert message is not None, (
        "336 applied cleanly over an index that carries the right name and "
        "indexes the wrong columns. Its post-check would then certify the "
        "retention sweep's access path on every future run without ever "
        "being able to fail.")
    assert "idx_bug_reports_kind_created" in message, message
    assert "(kind, created_at DESC)" in message, (
        "the refusal does not say what the index was supposed to be: %s"
        % message)


def _336_after_replacing(replacement_sql):
    """Apply 336, let an operator replace one of the objects it guards, apply
    336 again, and return the refusal -- or None if it applied cleanly.

    The replacement has to happen AFTER the first application, because every
    object this exercises is defined over the `kind` column 336 itself adds.
    That is also the real shape of the hazard: the guarded creations adopt
    whatever already carries the name, so it is the SECOND run that has to
    notice.
    """
    async def _go():
        schema = "m336swap_%s" % uuid.uuid4().hex[:10]
        conn = await asyncpg.connect(DSN)
        try:
            await conn.execute('CREATE SCHEMA "%s"' % schema)
            await conn.execute('SET search_path TO "%s"' % schema)
            await conn.execute(PREREQ["336"])
            await conn.execute(migration_text("336"))
            await conn.execute(replacement_sql)
            try:
                await conn.execute(migration_text("336"))
            except asyncpg.exceptions.RaiseError as ex:
                # The file opened its own BEGIN, so the RAISE leaves this
                # connection in a failed transaction until it is ended -- and
                # ending it here is also half the result: the refusal took the
                # whole migration with it.
                await conn.execute("ROLLBACK")
                return str(ex)
            return None
        finally:
            try:
                await conn.execute('DROP SCHEMA IF EXISTS "%s" CASCADE' % schema)
            finally:
                await conn.close()

    return _run(_go())


def test_336_refuses_a_check_constraint_that_admits_a_third_kind():
    """The guarded ADD CONSTRAINT adopts any constraint already carrying the
    name, so the post-check is the only thing that reads its BODY -- and it
    used to read it by asking whether the literals 'report' and 'auto'
    APPEARED. `CHECK (kind IN ('report','auto','legacy'))` satisfies that
    while admitting a third value, and a row carrying it is read by neither
    consumer: the report feed filters kind = 'report' and the retention sweep
    filters kind = 'auto', so nothing announces it and nothing ever deletes
    it -- the state the constraint exists to make impossible.

    A check that passes for the case its own message says it excludes is
    worse than no check (#342/#441), so this plants that constraint and
    requires the refusal.
    """
    message = _336_after_replacing("""
        ALTER TABLE bug_reports DROP CONSTRAINT bug_reports_kind_known;
        ALTER TABLE bug_reports ADD CONSTRAINT bug_reports_kind_known
            CHECK (kind IN ('report', 'auto', 'legacy'));
    """)
    assert message is not None, (
        "336 applied cleanly over a constraint admitting a third kind, and "
        "then announced the column healthy. A row with that kind inserts, and "
        "falls out of the report feed and of the retention sweep alike.")
    assert "bug_reports_kind_known" in message, message
    assert "legacy" in message, (
        "the refusal does not say which value it objected to: %s" % message)


def test_336_refuses_a_check_constraint_whose_body_admits_everything():
    """THE LITERALS ARE NOT THE LOGIC.

    `CHECK (kind <> 'report' OR kind <> 'auto')` quotes exactly the two values
    this column is allowed to hold and no others, so a post-check that reads
    the VALUES out of the definition and compares the set finds the set it
    expects and passes. The predicate is a tautology: no value equals both
    literals at once, so one disjunct is always true and the constraint admits
    every string there is -- including the third kind whose row the report
    feed does not announce and the retention sweep does not collect.

    Same defect as the 'legacy' case above, one level deeper: a check that
    passes for the case its own message excludes (#342/#441). The set of
    literals is a property of how the predicate is SPELLED; what this column
    needs is a property of what it ADMITS. Planted here under the name the
    guarded ADD adopts, and the second application has to refuse it.
    """
    message = _336_after_replacing("""
        ALTER TABLE bug_reports DROP CONSTRAINT bug_reports_kind_known;
        ALTER TABLE bug_reports ADD CONSTRAINT bug_reports_kind_known
            CHECK (kind <> 'report' OR kind <> 'auto');
    """)
    assert message is not None, (
        "336 applied cleanly over a constraint that admits every value, and "
        "then announced the column healthy. Its two quoted literals are the "
        "two this column allows, so a check that reads only the literals "
        "certifies a column carrying no real constraint at all.")
    assert "bug_reports_kind_known" in message, message
    assert "<>" in message, (
        "the refusal does not print the body it objected to, so a reader "
        "cannot see what was adopted: %s" % message)


def test_336_accepts_the_constraint_it_writes_itself():
    """The negative control for both refusals above.

    A post-check strict enough to reject a tautology can also be strict enough
    to reject the file's own statement -- and it would do that on the SECOND
    run of every healthy deployment, where the constraint present is the one
    the first run wrote. Dropping and re-adding exactly that body has to leave
    the re-run clean, or the two refusals prove only that the check refuses
    everything it is shown.
    """
    message = _336_after_replacing("""
        ALTER TABLE bug_reports DROP CONSTRAINT bug_reports_kind_known;
        ALTER TABLE bug_reports ADD CONSTRAINT bug_reports_kind_known
            CHECK (kind IN ('report', 'auto'));
    """)
    assert message is None, (
        "336 refused the constraint its own ADD CONSTRAINT writes, so the "
        "post-check fails on the ordinary second run of a healthy "
        "deployment: %s" % message)


def _336_over_preexisting_kind(coltype, replacement_sql=None, runs=1):
    """Apply 336 to a `bug_reports` that ALREADY carries a `kind` column of
    `coltype`, and return the refusal from the last run -- or None.

    336's `ADD COLUMN` is guarded on EXISTENCE alone, so this is a state the
    file explicitly contemplates: its own default guard is written for "a
    hand-added or partially-applied column". The column the post-check
    measures against is therefore not always the column the file would have
    added, and the type is the part of that difference the constraint
    comparison can see.
    """
    base = PREREQ["336"] + (
        "ALTER TABLE bug_reports ADD COLUMN kind %s NOT NULL "
        "DEFAULT 'report';" % coltype)

    async def _go():
        schema = "m336ty_%s" % uuid.uuid4().hex[:10]
        conn = await asyncpg.connect(DSN)
        try:
            await conn.execute('CREATE SCHEMA "%s"' % schema)
            await conn.execute('SET search_path TO "%s"' % schema)
            await conn.execute(base)
            message = None
            for attempt in range(runs):
                if attempt and replacement_sql:
                    await conn.execute(replacement_sql)
                try:
                    await conn.execute(migration_text("336"))
                    message = None
                except asyncpg.exceptions.RaiseError as ex:
                    await conn.execute("ROLLBACK")
                    message = str(ex)
                    break
            return message
        finally:
            try:
                await conn.execute('DROP SCHEMA IF EXISTS "%s" CASCADE' % schema)
            finally:
                await conn.close()

    return _run(_go())


def test_336_certifies_the_constraint_it_writes_over_a_text_kind_column():
    """THE EXPECTED RENDERING IS A PROPERTY OF THE COLUMN, NOT OF THE FILE.

    `pg_get_constraintdef` does not render one predicate one way.
    `CHECK (kind IN ('report','auto'))` comes back as
    `((kind)::text = ANY ((ARRAY[...])::text[]))` over `character varying` and
    as `(kind = ANY (ARRAY[...::text]))` over `text` -- same predicate, same
    admitted set, two strings.

    The post-check used to compare against the varchar rendering, written out
    as a constant. Over a pre-existing `text` kind that made the file REFUSE
    the constraint its own `ADD CONSTRAINT` had written seconds earlier, while
    telling the operator the name had been adopted from a constraint this file
    did not write. Both halves were wrong, and the printed remedy -- DROP
    CONSTRAINT and re-run -- reproduced the refusal for ever, because the
    re-run writes the same body again. Measured: the constraint count is 0
    immediately before each run and each run still refused.

    So the expected string is now DERIVED from this file's own predicate over
    THIS column's type, and this is the test that the derivation covers the
    type the constant did not.
    """
    message = _336_over_preexisting_kind("TEXT")
    assert message is None, (
        "336 refused its own constraint over a pre-existing text kind "
        "column, which is a state its own ADD COLUMN guard admits and its "
        "own default guard is written for: %s" % message)

    # And a second application is still clean -- the re-run is where the
    # adopted-by-name path actually runs.
    again = _336_over_preexisting_kind("TEXT", runs=2)
    assert again is None, (
        "336 applied over a text kind column once and refused on the "
        "re-run: %s" % again)


def test_336_still_refuses_a_tautological_body_over_a_text_kind_column():
    """THE NEGATIVE CONTROL FOR THE DERIVATION.

    A derived expected string is only worth having if it can still disagree.
    Derive it badly -- from whatever is in the catalog, say -- and the
    comparison becomes an identity that passes over every body there is,
    which is strictly worse than the hardcoded constant it replaced (#342).

    `CHECK (kind <> 'report' OR kind <> 'auto')` is the body that admits every
    value while quoting exactly the two allowed literals. Planted here under
    the adopted name over a `text` column, i.e. in the very state the
    derivation exists to serve, it still has to be refused.
    """
    message = _336_over_preexisting_kind("TEXT", runs=2, replacement_sql="""
        ALTER TABLE bug_reports DROP CONSTRAINT bug_reports_kind_known;
        ALTER TABLE bug_reports ADD CONSTRAINT bug_reports_kind_known
            CHECK (kind <> 'report' OR kind <> 'auto');
    """)
    assert message is not None, (
        "336 adopted a body admitting every value over a text kind column. "
        "The derivation made the comparison vacuous rather than correct.")
    assert "bug_reports_kind_known" in message, message
    assert "<>" in message, (
        "the refusal does not print the body it objected to: %s" % message)
    assert "text" in message, (
        "the refusal does not name the column type it measured the expected "
        "rendering over, so a reader cannot tell which rendering it wanted: "
        "%s" % message)
    assert "did not write" not in message, (
        "the refusal still claims the constraint was adopted from one this "
        "file did not write. That sentence has to be true in every state the "
        "check can refuse in: %s" % message)


def test_336_refuses_a_same_named_index_that_is_unique_or_partial():
    """The column list is not the whole identity of an index.

    Both of these carry the right name AND the right columns, and neither is
    the index this file means. A UNIQUE one turns two auto uploads that share
    a created_at into an INSERT failure on a live route; a partial one indexes
    a subset, so the sweep's range scan is unserved for exactly the rows it
    was built to find. `pg_get_indexdef` matched on its column list accepts
    both, which is why uniqueness and the predicate are read from the catalog
    beside it.
    """
    unique = _336_after_replacing("""
        DROP INDEX idx_bug_reports_kind_created;
        CREATE UNIQUE INDEX idx_bug_reports_kind_created
            ON bug_reports (kind, created_at DESC);
    """)
    assert unique is not None, (
        "336 adopted a UNIQUE index over (kind, created_at DESC); a second "
        "auto upload in the same instant would then fail to insert")
    assert "UNIQUE" in unique, unique

    partial = _336_after_replacing("""
        DROP INDEX idx_bug_reports_kind_created;
        CREATE INDEX idx_bug_reports_kind_created
            ON bug_reports (kind, created_at DESC) WHERE kind = 'report';
    """)
    assert partial is not None, (
        "336 adopted a PARTIAL index over (kind, created_at DESC) -- one that "
        "excludes every row the retention sweep reads")
    assert "WHERE clause" in partial, partial


_READY_ENTRY_RUNGS = (
    "SELECT count(*) FROM title_ladders tl "
    "JOIN shop_items si ON si.sku = tl.sku "
    "WHERE tl.tier = 1 AND si.catalog_ready IS TRUE")


def test_331_clears_a_rung_flipped_ready_before_the_activation_release():
    """The re-run this file's own header offers as the remedy.

    A tier-1 rung can end up `catalog_ready = TRUE` before the activation
    release: a hand edit, a half-applied activation, an operator trying the
    shop. It is then listed by /shop/items at 1000 gold for a ladder whose
    progression hook is not wired, and re-applying 331 is what is supposed to
    take it back off sale.

    Gating the repair on "has this file run before" removed that: on the
    re-run the gate was closed, nothing cleared the flag, and the post-check
    reported it as the activation release's doing. The gate is the COUNT
    instead -- eight of eight is the activation release and is left alone,
    anything less is a partial state no release produces -- so this is the
    case that must be repaired, and `test_331_does_not_revoke_a_later_
    activation` is the case that must not.
    """
    async def _go(flip_lines):
        schema = "m331ready_%s" % uuid.uuid4().hex[:10]
        conn = await asyncpg.connect(DSN)
        try:
            await conn.execute('CREATE SCHEMA "%s"' % schema)
            await conn.execute('SET search_path TO "%s"' % schema)
            await conn.execute(PREREQ["331"])
            sql = migration_text("331")
            await conn.execute(sql)
            await conn.execute(
                "UPDATE shop_items si SET catalog_ready = TRUE "
                "  FROM title_ladders tl "
                " WHERE tl.sku = si.sku AND tl.tier = 1 "
                "   AND tl.line = ANY($1::text[])", flip_lines)
            before = await conn.fetchval(_READY_ENTRY_RUNGS)
            await conn.execute(sql)
            return before, await conn.fetchval(_READY_ENTRY_RUNGS)
        finally:
            try:
                await conn.execute('DROP SCHEMA IF EXISTS "%s" CASCADE' % schema)
            finally:
                await conn.close()

    before, after = _run(_go(["rat"]))
    assert before == 1, (
        "the fixture did not put a single tier-1 rung on sale (%d), so the "
        "assertion below would be about nothing" % before)
    assert after == 0, (
        "%d tier-1 rung(s) are still catalog_ready after re-applying 331 over "
        "a rung flipped ready early. The file's header offers this re-run as "
        "the remedy, so the rung stays on sale at 1000 gold for a ladder that "
        "cannot advance." % after)


def test_332_states_its_own_bound_correctly():
    """The candidate count in 332's prose, checked against the expression.

    `generate_series` is inclusive at both ends, so the bound N yields N+1
    candidates and the last of them is 4N months past the seed. The comment
    said "40 years -- 120 candidates", which is one candidate out. Harmless
    in itself; it is the number a reader reasons with when the seed moves, and
    it sits in the same paragraph that says the derivation cannot run away.

    Both numbers are DERIVED from the shipped expression here rather than
    retyped, so moving the bound moves what this test demands (#342).
    """
    sql = migration_text("332")
    match = re.search(r"-- @m332-anchor-begin\n(.*?)\n-- @m332-anchor-end",
                      sql, re.S)
    assert match, "332's derivation no longer sits between the @m332 markers"
    series = re.search(r"generate_series\(0,\s*(\d+)\)", match.group(1))
    assert series, (
        "the derivation no longer generates its candidates with "
        "generate_series(0, N); this test reads N out of it: %s" % match.group(1))
    bound = int(series.group(1))
    assert "%d candidates" % (bound + 1) in sql, (
        "the file does not state its candidate count as %d, which is what "
        "generate_series(0, %d) produces -- it is inclusive at both ends"
        % (bound + 1, bound))
    assert "%d months" % (4 * bound) in sql, (
        "the file does not state the span of the series as %d months, which "
        "is where generate_series(0, %d) in four-month steps ends"
        % (4 * bound, bound))


# ── 396: the FAQ's FFA early-leave keys ─────────────────────────────────────
#
# 396 registers the four client keys whose English now states the FFA
# early-leave grace as the server applies it, retires the four keys 386
# registered for the same four strings in an earlier wording,
# decides the pending proposals on those 'superseded', and seeds sixteen
# pending claude-mt drafts. Rows are told apart here by role, never by a
# copied id: the 386 keys are the ones PREREQ["396"] leaves, the 396 keys the
# ones the file adds. The ids themselves are bound to the client's English,
# and 386's ids to 386's own text, in test_faq_early_leave_client.py.

_396_ROLLBACK = "rollback_396_faq_early_leave_keys.sql"
_396_LANGS = ("es", "ru", "sv", "uk")
_396_TRANSLATOR = "76561190000000002"


def _396_prereq_without_386():
    """The i18n tables alone: a database 386 never reached."""
    return "\n".join((SQL_DIR / name).read_text(encoding="utf-8")
                     for name in ("181_i18n_infrastructure.sql", "212_i18n_key_context.sql"))


async def _396_state(conn):
    """Every row of the three i18n tables in key order: the values asserted
    here, the md5 of each text, where a proposal's first carriage return
    sits (0 for none), and the row version."""
    keys = await conn.fetch("""
        SELECT key_id, namespace, retired_at IS NULL AS live, source_hash,
               sensitive, max_px, context, md5(msgctxt) AS text_md5,
               xmin::text AS version
          FROM i18n_keys ORDER BY key_id""")
    proposals = await conn.fetch("""
        SELECT key_id, language_code, source_hash, proposer_steam_id, status,
               review_note, license_assent, license_terms_rev,
               md5(proposed_target) AS text_md5,
               position(chr(13) IN proposed_target) AS cr_at, xmin::text AS version
          FROM i18n_proposals ORDER BY key_id, language_code, id""")
    entries = await conn.fetch("""
        SELECT key_id, language_code, state, md5(target) AS text_md5,
               approved_source_hash, xmin::text AS version
          FROM i18n_entries ORDER BY key_id, language_code""")
    return {"keys": {r["key_id"]: dict(r) for r in keys},
            "proposals": [dict(r) for r in proposals],
            "entries": [dict(r) for r in entries]}


async def _396_in_schema(prefix, steps, prereq=None):
    """Run `steps(conn)` in a throwaway schema holding 396's prerequisite
    (or `prereq`)."""
    schema = "%s_%s" % (prefix, uuid.uuid4().hex[:10])
    conn = await asyncpg.connect(DSN)
    try:
        await conn.execute('CREATE SCHEMA "%s"' % schema)
        await conn.execute('SET search_path TO "%s"' % schema)
        await conn.execute(PREREQ["396"] if prereq is None else prereq)
        return await steps(conn)
    finally:
        try:
            await conn.execute("ROLLBACK")
        except Exception:
            pass
        try:
            await conn.execute('DROP SCHEMA IF EXISTS "%s" CASCADE' % schema)
        finally:
            await conn.close()


async def _396_attempt(conn, sql):
    """Apply `sql`: None when it commits, else the error, after rolling back
    the transaction the file's own BEGIN left open and aborted."""
    try:
        await conn.execute(sql)
        return None
    except Exception as ex:
        await conn.execute("ROLLBACK")
        return "%s: %s" % (type(ex).__name__, ex)


def test_396_retires_the_386_keys_and_seeds_sixteen_drafts_once():
    """The first run: the four 386 keys retired with their text unchanged,
    the translator's pending proposal on one of them decided 'superseded' by
    this file, the machine entry on another left exactly as it was (version
    included), and four new live client keys, each with one pending
    claude-mt draft in es, ru, sv and uk at its own source hash, under the
    machine-v1 terms, with no carriage return in any text. The second run,
    and then a CRLF copy of the file (what a core.autocrlf checkout holds),
    change no row, version included."""
    sql = migration_text("396")

    async def steps(conn):
        before = await _396_state(conn)
        await conn.execute(sql)
        first = await _396_state(conn)
        await conn.execute(sql)
        second = await _396_state(conn)
        await conn.execute(sql.replace("\n", "\r\n"))
        crlf = await _396_state(conn)
        return before, first, second, crlf

    before, first, second, crlf = _run(_396_in_schema("m396f", steps))
    old = set(before["keys"])
    assert len(old) == 4 and all(k["live"] for k in before["keys"].values()), before["keys"]
    new = set(first["keys"]) - old
    assert len(new) == 4 and set(first["keys"]) == old | new, sorted(first["keys"])
    for key_id in sorted(old):
        was, now = before["keys"][key_id], first["keys"][key_id]
        assert not now["live"], "the 386 key %s is still live after 396" % key_id
        assert (now["source_hash"], now["text_md5"]) == (was["source_hash"], was["text_md5"]), (
            "396 changed the text of the 386 key %s" % key_id)
    for key_id in sorted(new):
        k = first["keys"][key_id]
        assert k["live"] and k["namespace"] == "client" and k["max_px"] is None, k
    translator = [p for p in first["proposals"] if p["proposer_steam_id"] == _396_TRANSLATOR]
    assert [(p["key_id"] in old, p["status"], p["review_note"]) for p in translator] == [
        (True, "superseded", "key retired by migration 396")], translator
    assert first["entries"] == before["entries"], (
        "396 wrote an entry: %r -> %r" % (before["entries"], first["entries"]))
    seeds = [p for p in first["proposals"] if p["proposer_steam_id"] == "claude-mt"]
    assert sorted((p["key_id"], p["language_code"]) for p in seeds) == sorted(
        (k, lang) for k in new for lang in _396_LANGS), seeds
    for p in seeds:
        assert (p["status"], p["review_note"]) == ("pending", None), p
        assert p["source_hash"] == first["keys"][p["key_id"]]["source_hash"], p
        assert (p["license_assent"], p["license_terms_rev"]) == (True, "machine-v1"), p
        assert p["cr_at"] == 0, p
    assert second == first, "396's second run wrote a row: %r -> %r" % (first, second)
    assert crlf == first, (
        "a CRLF copy of 396 stored different text or wrote a row: %r -> %r" % (first, crlf))


def test_396_stores_the_texts_its_values_read_and_the_client_bundles():
    """The third of 396's format guarantees: applied to its prerequisite,
    396 stores, byte for byte, as the four new keys' msgctxt the four
    sites' English (as a set) and, key by key, the text the file's key row
    reads as (m396_rows) with that row's context; and as the sixteen
    claude-mt drafts, pair by pair, the text the file's seed row reads as
    and the bundled catalogue's text for its key's English in its
    language."""
    import test_faq_early_leave_client as client
    sources = client.site_sources()
    keys, _sensitive, seeds = client.m396_rows()
    cats = client.ladder.catalogues()
    sql = migration_text("396")

    async def steps(conn):
        await conn.execute(sql)
        stored_keys = await conn.fetch(
            "SELECT key_id, msgctxt, context FROM i18n_keys WHERE key_id = ANY($1::text[]) ORDER BY key_id",
            sorted(keys))
        stored_seeds = await conn.fetch(
            "SELECT key_id, language_code, proposed_target FROM i18n_proposals "
            "WHERE proposer_steam_id = 'claude-mt' ORDER BY key_id, language_code")
        return stored_keys, stored_seeds

    stored_keys, stored_seeds = _run(_396_in_schema("m396s", steps))
    assert sorted(r["key_id"] for r in stored_keys) == sorted(keys), stored_keys
    assert sorted(r["msgctxt"] for r in stored_keys) == sorted(sources.values()), (
        "396 stored a key text that is not a site's English")
    for r in stored_keys:
        _ns, english, _hash, context = keys[r["key_id"]]
        assert r["msgctxt"] == english, "the stored text of %s is not its row's" % r["key_id"]
        assert r["context"] == context, (r["key_id"], r["context"], context)
    assert len(stored_seeds) == 16 and sorted((r["key_id"], r["language_code"]) for r in stored_seeds) == sorted(
        seeds), ("396 did not store each of the sixteen seed pairs once", [
            (r["key_id"], r["language_code"]) for r in stored_seeds])
    got = {(r["key_id"], r["language_code"]): r["proposed_target"] for r in stored_seeds}
    assert sorted(got) == sorted(seeds), sorted(got)
    for (key_id, lang), target in got.items():
        assert target == seeds[(key_id, lang)][1], "the stored %s draft of %s is not its row's" % (lang, key_id)
        assert target == cats[lang.upper()][0][keys[key_id][1]], (
            "the stored %s draft of %s is not the bundled %s text" % (lang, key_id, lang.upper()))


def test_396_refuses_to_retire_a_386_key_with_an_approved_entry():
    """340's guard, with its control. With the machine entry on a 386 key
    approved, 396 refuses and stores nothing: the 386 keys stay live, the
    translator's proposal stays pending and no 396 key exists. The control
    is the same prerequisite without the approval, which 396 applies."""
    sql = migration_text("396")
    approve = """
        UPDATE i18n_entries e
           SET state = 'approved', approved_source_hash = k.source_hash,
               approved_by_steam_id = '76561190000000003'
          FROM i18n_keys k
         WHERE k.key_id = e.key_id AND e.state = 'machine';"""

    def attempt(extra):
        async def steps(conn):
            if extra:
                await conn.execute(extra)
            before = await _396_state(conn)
            verdict = await _396_attempt(conn, sql)
            return before, verdict, await _396_state(conn)
        return _run(_396_in_schema("m396a", steps))

    _before, control, after = attempt("")
    assert control is None and len(after["keys"]) == 8, (control, sorted(after["keys"]))
    before, verdict, after = attempt(approve)
    assert [e["state"] for e in before["entries"]] == ["approved"], before["entries"]
    assert verdict and "approved entr(ies) exist on the 386 FFA grace keys" in verdict, verdict
    assert after == before, "a refused 396 stored something: %r -> %r" % (before, after)


def test_396_applies_where_386_never_ran():
    """A database 386 never reached: 396 registers its four keys and
    sixteen drafts, retires and supersedes nothing, and a second run writes
    no row."""
    sql = migration_text("396")

    async def steps(conn):
        await conn.execute(sql)
        first = await _396_state(conn)
        await conn.execute(sql)
        return first, await _396_state(conn)

    first, second = _run(_396_in_schema("m396n", steps, _396_prereq_without_386()))
    assert len(first["keys"]) == 4 and all(k["live"] for k in first["keys"].values()), first["keys"]
    assert len(first["proposals"]) == 16 and all(
        (p["status"], p["proposer_steam_id"]) == ("pending", "claude-mt")
        for p in first["proposals"]), first["proposals"]
    assert first["entries"] == [], first["entries"]
    assert second == first, "396's second run wrote a row: %r -> %r" % (first, second)


def test_396_rollback_takes_it_back_once_and_a_later_396_commits_nothing():
    """The rollback retires the four 396 keys, makes the four 386 keys live
    again, decides the sixteen pending drafts 'superseded', and leaves the
    proposal 396 superseded on a 386 key, and every entry, as they were; a
    second rollback writes no row. Applying 396 again after the rollback is
    refused at its coverage check, as 396's header says, and stores nothing."""
    sql = migration_text("396")
    rollback = (SQL_DIR / _396_ROLLBACK).read_text(encoding="utf-8")

    async def steps(conn):
        before = await _396_state(conn)
        await conn.execute(sql)
        applied = await _396_state(conn)
        await conn.execute(rollback)
        rolled = await _396_state(conn)
        await conn.execute(rollback)
        rolled_twice = await _396_state(conn)
        verdict = await _396_attempt(conn, sql)
        return before, applied, rolled, rolled_twice, verdict, await _396_state(conn)

    before, applied, rolled, rolled_twice, verdict, after = _run(
        _396_in_schema("m396r", steps))
    old = set(before["keys"])
    new = set(applied["keys"]) - old
    assert len(old) == 4 and len(new) == 4, (sorted(old), sorted(new))
    assert all(rolled["keys"][k]["live"] for k in old), rolled["keys"]
    assert not any(rolled["keys"][k]["live"] for k in new), rolled["keys"]
    seeds = [p for p in rolled["proposals"] if p["proposer_steam_id"] == "claude-mt"]
    assert len(seeds) == 16 and all(
        (p["status"], p["review_note"]) == ("superseded", "key retired by rollback_396")
        for p in seeds), seeds
    translator = [p for p in rolled["proposals"] if p["proposer_steam_id"] == _396_TRANSLATOR]
    assert [(p["status"], p["review_note"]) for p in translator] == [
        ("superseded", "key retired by migration 396")], translator
    assert rolled["entries"] == before["entries"], rolled["entries"]
    assert rolled_twice == rolled, (
        "a second rollback wrote a row: %r -> %r" % (rolled, rolled_twice))
    assert verdict and ("16 of 16 seed pairs have neither a pending proposal nor an "
                        "approved translation of the current source text") in verdict, verdict
    assert after == rolled, (
        "396 after its rollback was refused and still stored something: %r -> %r"
        % (rolled, after))


def test_396_rollback_refuses_while_a_396_key_has_an_approved_translation():
    """FAQ-R1 F4. A portal reviewer approves a translation on one of 396's
    keys after 396 is applied: the rollback then refuses and commits
    nothing, so the four 396 keys stay live, the four 386 keys stay retired,
    the sixteen drafts stay pending and the approved entry is untouched
    (version included). The control is the same database without the
    approval, where the rollback commits and retires the four 396 keys, so
    the refusal is what the approval reached and not a file that cannot
    apply."""
    sql = migration_text("396")
    rollback = (SQL_DIR / _396_ROLLBACK).read_text(encoding="utf-8")

    def attempt(approve):
        async def steps(conn):
            old = set((await _396_state(conn))["keys"])
            await conn.execute(sql)
            new = sorted(set((await _396_state(conn))["keys"]) - old)
            if approve:
                await conn.execute(
                    "INSERT INTO i18n_entries (key_id, language_code, target, state,"
                    "                          approved_source_hash, approved_by_steam_id)"
                    " SELECT key_id, 'es', 'una traduccion aprobada', 'approved',"
                    "        source_hash, '76561190000000003'"
                    "   FROM i18n_keys WHERE key_id = $1", new[0])
            before = await _396_state(conn)
            verdict = await _396_attempt(conn, rollback)
            return old, new, before, verdict, await _396_state(conn)
        return _run(_396_in_schema("m396v", steps))

    old, new, before, control, rolled = attempt(False)
    assert len(old) == 4 and len(new) == 4, (sorted(old), new)
    assert control is None, control
    assert not any(rolled["keys"][k]["live"] for k in new), rolled["keys"]
    assert all(rolled["keys"][k]["live"] for k in old), rolled["keys"]

    old, new, before, verdict, after = attempt(True)
    assert [(e["key_id"], e["state"]) for e in before["entries"]
            if e["key_id"] in new] == [(new[0], "approved")], before["entries"]
    assert all(before["keys"][k]["live"] for k in new), before["keys"]
    assert verdict and ("1 approved entr(ies) exist on the 396 FAQ early-leave keys"
                        in verdict), verdict
    assert after == before, (
        "a refused rollback_396 stored something: %r -> %r" % (before, after))


def test_396_seed_check_refuses_a_literal_that_a_crlf_checkout_reached():
    """The control for the CRLF arm above. Every literal in 396 is one line,
    which is what keeps a CRLF checkout away from the text. The same file
    with one seed's || chr(10) || joins written as real line breaks inside
    one literal still applies from an LF copy (the control: the bytes are the
    same), and from a CRLF copy that seed carries carriage returns, which its
    md5 post-check refuses, with nothing stored."""
    sql = migration_text("396")
    lines = sql.split("\n")
    rows = [i for i, line in enumerate(lines)
            if re.match(r"\('[0-9a-f]{16}', 'es', '[0-9a-f]{40}', '", line.lstrip())]
    assert len(rows) == 4, rows
    seed = lines[rows[0]]
    spread_seed, joins = re.subn(r"' \|\| ((?:chr\(10\) \|\| )+)'",
                                 lambda m: "\n" * m.group(1).count("chr(10)"), seed)
    assert joins > 0 and "chr(" not in spread_seed, "no line break joined in to spread"
    lines[rows[0]] = spread_seed
    spread = "\n".join(lines)

    def attempt(text):
        async def steps(conn):
            before = await _396_state(conn)
            verdict = await _396_attempt(conn, text)
            return verdict, before, await _396_state(conn)
        return _run(_396_in_schema("m396c", steps))

    control, _before, state = attempt(spread)
    assert control is None and sum(
        p["proposer_steam_id"] == "claude-mt" for p in state["proposals"]) == 16, control
    verdict, before, state = attempt(spread.replace("\n", "\r\n"))
    assert verdict and "15 of 16 seed texts carry their expected md5" in verdict, verdict
    assert len(state["keys"]) == 4 and not any(
        p["proposer_steam_id"] == "claude-mt" for p in state["proposals"]), state
    assert state == before, "the refused 396 left a row of the three i18n tables changed"


# One statement inside the timeouts, the same bound as 392's on the release
# notes branch: statement_timeout bounds each statement and
# idle_in_transaction_session_timeout each pause between statements, on
# separate budgets, and PostgreSQL 16 has no transaction_timeout, so their
# sum bounds how long a lock is held before COMMIT only when a single
# statement runs between the SET LOCAL lines and COMMIT: the DO block in 396
# and the DO block in its rollback. COMMIT adds its own local completion (the
# WAL flush and the transaction-status write), which no setting bounds;
# synchronous_commit = local keeps it from also waiting for a synchronous
# standby's reply.

_396_SET_LOCALS = ("SET LOCAL lock_timeout = '5s';",
                   "SET LOCAL idle_in_transaction_session_timeout = '5s';",
                   "SET LOCAL statement_timeout = '25s';",
                   "SET LOCAL synchronous_commit = local;")
_396_TIMEOUT_SUM_S = 30.0
_396_FILES = {"396": "396_faq_early_leave_keys.sql", "its rollback": _396_ROLLBACK}
_396_ONE_STATEMENT = {"396": "DO $m396$", "its rollback": "DO $r396$"}
_396_DOLLAR_TAG = re.compile(r"\$[A-Za-z0-9_]*\$")


def _396_statements(sql):
    """The file's top-level statements in order, comment lines dropped and
    whitespace flattened. A semicolon inside a dollar-quoted body (the DO
    block and every literal inside it) does not end a statement."""
    text = "\n".join(line for line in sql.replace("\r\n", "\n").split("\n")
                     if not line.lstrip().startswith("--"))
    out, cur, i, tag = [], [], 0, None
    while i < len(text):
        if tag is None:
            m = _396_DOLLAR_TAG.match(text, i)
            if m:
                tag = m.group(0)
                cur.append(tag)
                i = m.end()
            elif text[i] == ";":
                out.append(" ".join("".join(cur).split()))
                cur, i = [], i + 1
            else:
                cur.append(text[i])
                i += 1
        else:
            j = text.find(tag, i)
            assert j >= 0, "unterminated %s" % tag
            cur.append(text[i:j + len(tag)])
            i, tag = j + len(tag), None
    assert not "".join(cur).strip(), "text after the last semicolon"
    return [s for s in out if s]


def _396_seconds(value):
    """A PostgreSQL time setting in seconds (a bare number is milliseconds);
    0 means no limit and is returned as inf."""
    m = re.fullmatch(r"(\d+(?:\.\d+)?)(us|ms|s|min|h|d)?", value.strip())
    assert m, value
    n = float(m.group(1)) * {"us": 1e-6, "ms": 1e-3, "s": 1.0, "min": 60.0,
                             "h": 3600.0, "d": 86400.0}[m.group(2) or "ms"]
    return float("inf") if n == 0 else n


def _396_hold_problems(sql, one):
    """What keeps `sql` from holding a lock for at most _396_TIMEOUT_SUM_S
    plus COMMIT's local completion: [] when it is BEGIN, the four SET LOCAL
    lines of _396_SET_LOCALS in that order (synchronous_commit = local by its
    exact text), ONE statement starting with `one`, COMMIT, and its
    statement and idle timeouts sum to at most _396_TIMEOUT_SUM_S (a timeout
    that is missing or set twice counts as no limit). The local completion
    is not measured here: no setting bounds it."""
    stmts = _396_statements(sql)
    problems = []
    if stmts[:1] != ["BEGIN"] or stmts[-1:] != ["COMMIT"]:
        problems.append("not BEGIN ... COMMIT: %r ... %r" % (stmts[:1], stmts[-1:]))
    sets = [s for s in stmts if s.startswith("SET ")]
    if tuple(s + ";" for s in sets) != _396_SET_LOCALS or stmts[1:1 + len(sets)] != sets:
        problems.append("the SET lines after BEGIN are %r" % (sets,))
    inside = stmts[1 + len(sets):-1]
    if len(inside) != 1 or not inside[0].startswith(one):
        problems.append("%d statements between the SET lines and COMMIT: %r"
                        % (len(inside), [s[:40] for s in inside]))

    def setting(name):
        got = [re.fullmatch(r"SET LOCAL %s = '([^']*)'" % name, s) for s in stmts]
        got = [_396_seconds(g.group(1)) for g in got if g]
        return got[0] if len(got) == 1 else float("inf")
    bound = setting("statement_timeout") + setting("idle_in_transaction_session_timeout")
    if bound > _396_TIMEOUT_SUM_S:
        problems.append("statement plus idle timeout is %ss, over %ss"
                        % (bound, _396_TIMEOUT_SUM_S))
    return problems


@pytest.mark.parametrize("which", sorted(_396_FILES))
def test_396_and_its_rollback_run_one_statement_inside_30_s_of_timeouts_and_commit_locally(which):
    """BEGIN, the three SET LOCAL timeouts and SET LOCAL synchronous_commit =
    local, ONE statement (each file's DO block), COMMIT, and
    statement_timeout plus idle_in_transaction_session_timeout at most 30 s
    (25 s + 5 s): a lock is held for at most that plus COMMIT's local
    completion (the WAL flush and the transaction-status write)."""
    sql = (SQL_DIR / _396_FILES[which]).read_text(encoding="utf-8")
    one = _396_ONE_STATEMENT[which]
    assert _396_hold_problems(sql, one) == [], (which, _396_hold_problems(sql, one))


def test_396_hold_check_refuses_a_second_statement_thirty_plus_five_and_a_commit_level_other_than_local():
    """The control for the test above, on 396 itself: one more statement
    before COMMIT, a 30 s statement_timeout, a missing idle timeout, a
    missing synchronous_commit line and synchronous_commit = on are each
    refused, each for its own reason."""
    sql = migration_text("396")
    one = _396_ONE_STATEMENT["396"]
    assert len(_396_statements(sql)) == 7, len(_396_statements(sql))
    assert sql.count("\nCOMMIT;\n") == 1
    got = _396_hold_problems(sql.replace("\nCOMMIT;\n", "\nSELECT 1;\nCOMMIT;\n"), one)
    assert len(got) == 1 and got[0].startswith("2 statements"), got
    stmt = "SET LOCAL statement_timeout = '25s';"
    assert sql.count(stmt) == 1
    got = _396_hold_problems(sql.replace(stmt, "SET LOCAL statement_timeout = '30s';"), one)
    assert len(got) == 2 and "35.0s" in got[1], got
    idle = "SET LOCAL idle_in_transaction_session_timeout = '5s';\n"
    assert sql.count(idle) == 1
    got = _396_hold_problems(sql.replace(idle, ""), one)
    assert got and "infs" in got[-1], got
    sync = _396_SET_LOCALS[3] + "\n"
    assert sql.count(sync) == 1
    got = _396_hold_problems(sql.replace(sync, ""), one)
    assert len(got) == 1 and got[0].startswith("the SET lines after BEGIN"), got
    got = _396_hold_problems(sql.replace(sync, "SET LOCAL synchronous_commit = on;\n"), one)
    assert len(got) == 1 and "synchronous_commit = on" in got[0], got


# ── 397 to 399 and 410: what each second run is pinned to ──────────────────
#
# 397, 398 and 399 joined the four measurements above and the lock cases.
# 410 joined the constraint-and-index case, the relation case and the lock
# cases only: its upsert has no WHERE, so a second run writes a new version
# of every manifest key with a new updated_at, and its audit insert adds a
# row on every run. The tests below pin exactly what each second run does,
# and each check has its negative control.

def test_397_keeps_its_check_constraint_across_a_second_run():
    """The constraint census can only see 397's CHECK replaced if the first
    run made it: 397 must leave ck_shop_items_min_client_version after its
    first run and the SAME constraint (one OID) after its second. Whether
    the second run issues the ALTER at all is the lock cases' question."""
    applied = _run(_apply_twice("397"))
    key = ("constraint", "ck_shop_items_min_client_version")
    assert key in applied.objects_first, (
        "397 left no constraint ck_shop_items_min_client_version: %r"
        % sorted(applied.objects_first))
    assert applied.objects_second.get(key) == applied.objects_first[key], (
        "397's second run replaced or removed ck_shop_items_min_client_version: %r -> %r"
        % (applied.objects_first[key], applied.objects_second.get(key)))


# Each one a second-run defect that one of the four measurements exists to
# see, appended after the file's COMMIT, on a table the file owns.
_GENERAL_PLANTS = {
    test_a_second_run_writes_no_row: ("rewrote", "UPDATE {t} SET {c} = {c};"),
    test_a_second_run_leaves_every_row_byte_identical: (
        "changed the contents of", "UPDATE {t} SET {c} = {c} || '.';"),
    test_a_second_run_replaces_no_constraint_or_index: (
        "dropped and recreated",
        "DROP INDEX IF EXISTS planted_idx; CREATE INDEX planted_idx ON {t} ({c});"),
    test_a_second_run_removes_no_relation_from_the_database: (
        "from the database on its second run",
        "DO $$ BEGIN IF to_regclass('planted_probe') IS NULL THEN CREATE TABLE planted_probe (x int);"
        " ELSE DROP TABLE planted_probe; END IF; END $$;"),
}
_PLANT_TARGETS = {"397": ("shop_items", "name"), "398": ("shop_items", "name"),
                  "399": ("shop_items", "name"), "410": ("i18n_entries", "target")}
_PLANT_CASES = ([(number, test) for number in ("397", "398", "399") for test in _GENERAL_PLANTS]
                + [("410", test_a_second_run_replaces_no_constraint_or_index),
                   ("410", test_a_second_run_removes_no_relation_from_the_database)])


@pytest.mark.parametrize("number,test", _PLANT_CASES, ids=[
    "%s-%s" % (number, test.__name__[len("test_a_second_run_"):]) for number, test in _PLANT_CASES])
def test_the_rerun_cases_397_to_399_and_410_joined_fail_a_planted_second_run_defect(number, test, monkeypatch):
    """The negative control of each case these four numbers joined: it fails
    on a copy of the file carrying the one defect it measures, while the file
    itself passes it (the parametrized runs above)."""
    message, plant = _GENERAL_PLANTS[test]
    table, column = _PLANT_TARGETS[number]
    plant = plant.format(t=table, c=column)
    real = migration_text
    monkeypatch.setitem(globals(), "migration_text", lambda n: real(n) + "\n" + plant + "\n")
    with pytest.raises(AssertionError, match=message):
        test(number)


async def _two_runs(number, sql, state):
    """PREREQ[number], then `sql` twice, in a throwaway schema. Returns, per
    run, `state(conn)` after it and the NOTICE messages it sent."""
    schema = "m%sp_%s" % (number, uuid.uuid4().hex[:10])
    conn = await asyncpg.connect(DSN)
    heard = []
    conn.add_log_listener(lambda _conn, message: heard.append(message.message))
    try:
        await conn.execute('CREATE SCHEMA "%s"' % schema)
        await conn.execute('SET search_path TO "%s"' % schema)
        await conn.execute(PREREQ[number])
        runs = []
        for _ in range(2):
            await asyncio.sleep(0)
            del heard[:]
            await conn.execute(sql)
            await asyncio.sleep(0)
            said = list(heard)
            runs.append((await state(conn), said))
        return runs
    finally:
        try:
            await conn.execute("ROLLBACK")
        except Exception:
            pass
        try:
            await conn.execute('DROP SCHEMA IF EXISTS "%s" CASCADE' % schema)
        finally:
            await conn.close()


async def _rows(conn, tables):
    """Each table's rows as text (png_data left out), with row versions."""
    out = {}
    for table in tables:
        out[table] = [tuple(r) for r in await conn.fetch(
            "SELECT (to_jsonb(t) - 'png_data')::text, t.xmin::text FROM %s t ORDER BY 1" % table)]
    return out


# 410

_410_FIRST = "4021 keys, 1 retired, 1 superseded, 1 superseded (retired); migration 410"
_410_SECOND = "4021 keys, 0 retired, 0 superseded, 0 superseded (retired); migration 410"
_410_ACTOR = ("actor_steam_id", "actor_role", "language_code", "key_id", "action")


async def _410_state(conn):
    """Every row of the four tables 410 writes, with its row version."""
    keys = await conn.fetch("""
        SELECT key_id, namespace, msgctxt, source_hash, sensitive, max_px, context,
               retired_at, updated_at, xmin::text AS version
          FROM i18n_keys ORDER BY key_id""")
    out = {"keys": {r["key_id"]: dict(r) for r in keys}}
    for name, table, order in (("proposals", "i18n_proposals", "id"),
                               ("entries", "i18n_entries", "key_id, language_code"),
                               ("events", "i18n_review_events", "id")):
        out[name] = [dict(r) for r in await conn.fetch(
            "SELECT t.*, t.xmin::text AS version FROM %s t ORDER BY %s" % (table, order))]
    return out


def _410_second_run_problems(first, second, manifest):
    """What 410's second run may change: updated_at, forward, on each
    manifest key (and so that row's version), and one added audit row with
    _410_SECOND's text by the first row's actor. Anything else is listed."""
    problems = []
    a, b = first["keys"], second["keys"]
    if set(a) != set(b):
        problems.append("the second run added or removed a key: %r" % sorted(set(a) ^ set(b))[:5])
    moved = sorted(k for k in b if b[k] != a.get(k))
    outside = [k for k in moved if k not in manifest]
    if outside:
        problems.append("a key outside the manifest moved: %r" % outside[:5])
    still = sorted(set(manifest) - set(moved))
    if still:
        problems.append("%d manifest keys did not move: %r" % (len(still), still[:5]))
    for k in moved:
        if k not in manifest or k not in a:
            continue
        other = sorted(c for c in a[k] if c not in ("updated_at", "version") and a[k][c] != b[k][c])
        if other:
            problems.append("the manifest key %s changed %s" % (k, other))
        if not b[k]["updated_at"] > a[k]["updated_at"]:
            problems.append("the manifest key %s: updated_at did not move forward" % k)
    for k in sorted(a):
        if k not in manifest and a[k]["retired_at"] is not None and (
                k not in b or b[k]["retired_at"] != a[k]["retired_at"]):
            problems.append("the retired key %s: retired_at moved" % k)
    for name in ("proposals", "entries"):
        if second[name] != first[name]:
            problems.append("a row of %s changed" % name)
    kept, added = second["events"][:len(first["events"])], second["events"][len(first["events"]):]
    if kept != first["events"]:
        problems.append("an earlier audit row changed")
    if [e["detail"] for e in added] != [_410_SECOND]:
        problems.append("audit rows added: %r" % [e["detail"] for e in added])
    elif first["events"] and [added[0][c] for c in _410_ACTOR] != [first["events"][-1][c] for c in _410_ACTOR]:
        problems.append("the added audit row's actor differs: %r" % added[0])
    return problems


def test_410s_second_run_moves_updated_at_on_the_manifest_keys_and_nothing_else():
    """The fixture's first run does each thing a second run must skip
    (_410_prereq): it brings the retired manifest key back, retires the live
    key outside the manifest, supersedes the proposal at the old source and
    the proposal on the key it retired, and writes its audit row with those
    counts. The second run then moves updated_at, forward, on exactly the
    4021 manifest keys and on no other key; changes no other column of any
    key, so the retired keys keep their retired_at; changes no proposal and
    no entry row; and adds one audit row, '4021 keys, 0 retired, 0
    superseded, 0 superseded (retired); migration 410', by the first row's
    actor."""
    manifest = _410_manifest()
    (first, _), (second, _) = _run(_two_runs("410", migration_text("410"), _410_state))
    keys = first["keys"]
    assert [e["detail"] for e in first["events"]] == [_410_FIRST], first["events"]
    assert len(keys) == len(manifest) + 2, len(keys)
    assert all(keys[k]["retired_at"] is None for k in manifest), "a manifest key is retired after the first run"
    assert keys[_410_OUTSIDE_LIVE]["retired_at"] is not None, keys[_410_OUTSIDE_LIVE]
    assert keys[_410_OUTSIDE_RETIRED]["retired_at"] is not None, keys[_410_OUTSIDE_RETIRED]
    assert sorted((p["key_id"] == _410_OUTSIDE_LIVE, p["status"], p["review_note"])
                  for p in first["proposals"]) == [
        (False, "superseded", "source changed at key sync"),
        (True, "superseded", "key retired at key sync")], first["proposals"]
    assert len(first["entries"]) == 3, first["entries"]
    assert _410_second_run_problems(first, second, manifest) == []


def _410_plants():
    """(the problem it must raise, a defect appended after 410's COMMIT). The
    last two act only after the second run (two audit rows exist by then)."""
    changed = sorted(k for k, ns in _410_manifest().items() if ns == "client")[0]
    after_second = "DO $p$ BEGIN IF (SELECT count(*) FROM i18n_review_events) > 1 THEN %s; END IF; END $p$;"
    return (
        ("a key outside the manifest moved",
         "UPDATE i18n_keys SET updated_at = updated_at + interval '1 second' WHERE retired_at IS NOT NULL;"),
        ("retired_at moved",
         "UPDATE i18n_keys SET retired_at = retired_at + interval '1 second' WHERE retired_at IS NOT NULL;"),
        ("a row of proposals changed", "UPDATE i18n_proposals SET review_note = review_note;"),
        ("a row of entries changed", "UPDATE i18n_entries SET target = target;"),
        ("audit rows added",
         "INSERT INTO i18n_review_events (actor_steam_id, actor_role, language_code, action, detail) "
         "VALUES ('76561190000000009', 'admin', 'all', 'sync_keys', 'planted');"),
        ("changed ['msgctxt']", after_second % (
            "UPDATE i18n_keys SET msgctxt = msgctxt || '.' WHERE key_id = '%s'" % changed)),
        ("did not move forward", after_second % (
            "UPDATE i18n_keys SET updated_at = updated_at - interval '1 day' WHERE key_id = '%s'" % changed)),
    )


@pytest.mark.parametrize("message,plant", _410_plants(), ids=[m for m, _ in _410_plants()])
def test_410s_second_run_check_fails_a_planted_defect(message, plant):
    """The negative control of the test above: each defect makes
    _410_second_run_problems name it."""
    manifest = _410_manifest()
    (first, _), (second, _) = _run(_two_runs("410", migration_text("410") + "\n" + plant + "\n",
                                             _410_state))
    problems = _410_second_run_problems(first, second, manifest)
    assert any(message in p for p in problems), (message, problems)


# 398

_398_SAID = "398: post-check OK: 5 of 5 v1.41.0 faces live (flipped %d, already live %d)"


def _398_faces():
    """(submission id, shop item id) of the five faces, read out of 398's
    expected array."""
    pairs = re.findall(r"\['(\d+)', '(\d+)', 'face_[a-z_]+',", migration_text("398"))
    assert len(pairs) == 5, pairs
    return [(int(sub), int(shop)) for sub, shop in pairs]


async def _398_state(conn):
    faces = [tuple(r) for r in await conn.fetch(
        "SELECT id, catalog_ready, min_client_version FROM shop_items WHERE kind = 'face' ORDER BY id")]
    return {"rows": await _rows(conn, TABLES["398"]), "faces": faces}


def _398_second_run_problems(first, second):
    """What 398's second run may do: count the five faces as already live
    and write nothing."""
    (s1, _), (s2, said) = first, second
    problems = []
    said = [m for m in said if m.startswith("398: post-check")]
    if said != [_398_SAID % (0, 5)]:
        problems.append("the second run said %r" % said)
    for table in TABLES["398"]:
        if s2["rows"][table] != s1["rows"][table]:
            problems.append("the second run changed a row of %s" % table)
    if s2["faces"] != s1["faces"]:
        problems.append("the second run changed a face's catalog_ready or minimum: %r" % s2["faces"])
    return problems


def test_398s_second_run_counts_the_five_faces_already_live_and_reaches_neither_write():
    """From the catalog chain's d2 seed for 398 and 148's two triggers
    (_398_prereq), the first run publishes the five faces, each with
    min_client_version 1.41.0 and one provenance row. The second run counts
    the five as already live, by 398's own provenance rows, so it reaches
    neither the flip UPDATE nor the provenance INSERT: no new provenance row,
    catalog_ready and min_client_version unchanged on the five, and no row
    of the three tables changed, version included. (It locks ten rows, the
    five shop rows and the five submissions; it counts five faces.)"""
    first, second = _run(_two_runs("398", migration_text("398"), _398_state))
    s1, said1 = first
    assert [m for m in said1 if m.startswith("398: post-check")] == [_398_SAID % (5, 0)], said1
    shops = sorted(shop for _, shop in _398_faces())
    assert s1["faces"] == [(shop, True, "1.41.0") for shop in shops], s1["faces"]
    assert len(s1["rows"]["shop_item_release_provenance"]) == 5, s1["rows"]["shop_item_release_provenance"]
    assert _398_second_run_problems(first, second) == []


def _398_plants():
    """(the problem it must raise, a defect appended after 398's COMMIT). The
    first puts one face back to its pre-image after each run, so the second
    run publishes it again."""
    sub, shop = _398_faces()[0]
    placeholder = re.findall(r"placeholder\s+CONSTANT TEXT := '([^']*)';", migration_text("398"))
    assert len(placeholder) == 1, placeholder
    return (
        ("the second run said",
         "UPDATE cosmetic_submissions SET published_placement_revision = 0 WHERE id = %d; "
         "DELETE FROM shop_item_release_provenance WHERE migration = '398' AND shop_item_id = %d; "
         "UPDATE shop_items SET catalog_ready = FALSE, released_at = NULL, min_client_version = NULL, "
         "description = '%s' WHERE id = %d;" % (sub, shop, placeholder[0], shop)),
        ("the second run changed a row of shop_item_release_provenance",
         "UPDATE shop_item_release_provenance SET recorded_at = recorded_at;"),
    )


# 399

_399_SAID = "399: %d descriptions written, %d already written, %d left alone"
_399_PLANTS = (
    ("the second run said",
     "UPDATE shop_items SET description = description || '.' "
     "WHERE id = (SELECT min(id) FROM shop_items WHERE kind = 'face');"),
    ("the second run changed a row of shop_items", "UPDATE shop_items SET description = description;"),
)


async def _399_state(conn):
    texts = [tuple(r) for r in await conn.fetch(
        "SELECT id, description FROM shop_items WHERE kind = 'face' ORDER BY id")]
    return {"rows": await _rows(conn, TABLES["399"]), "texts": texts}


def _399_second_run_problems(first, second):
    """What 399's second run may do: count the 19 as already written and
    write nothing."""
    (s1, _), (s2, said) = first, second
    problems = []
    said = [m for m in said if re.match(r"399: \d+ descriptions written", m)]
    if said != [_399_SAID % (0, 19, 0)]:
        problems.append("the second run said %r" % said)
    if s2["rows"] != s1["rows"]:
        problems.append("the second run changed a row of shop_items")
    if s2["texts"] != s1["texts"]:
        problems.append("the second run changed a description")
    return problems


def test_399s_second_run_counts_the_nineteen_already_written_and_changes_no_text():
    """From the catalog chain's d2 seed for 399, its 19 faces published
    (_399_prereq), the first run writes all 19 descriptions. The second run
    counts all 19 as already holding the new text, so the UPDATE, which needs
    the old text, is never reached: no description changes and no row of
    shop_items changes, version included."""
    first, second = _run(_two_runs("399", migration_text("399"), _399_state))
    s1, said1 = first
    assert [m for m in said1 if re.match(r"399: \d+ descriptions written", m)] == [
        _399_SAID % (19, 0, 0)], said1
    assert len(s1["texts"]) == 19, s1["texts"]
    assert not [t for _, t in s1["texts"] if "Ships with the next mod update" in t], s1["texts"]
    assert _399_second_run_problems(first, second) == []


@pytest.mark.parametrize("number,index", [("398", 0), ("398", 1), ("399", 0), ("399", 1)])
def test_398s_and_399s_second_run_checks_fail_a_planted_defect(number, index):
    """The negative control of the two tests above: each defect makes the
    number's check name it."""
    if number == "398":
        plants, state, check = _398_plants(), _398_state, _398_second_run_problems
    else:
        plants, state, check = _399_PLANTS, _399_state, _399_second_run_problems
    message, plant = plants[index]
    first, second = _run(_two_runs(number, migration_text(number) + "\n" + plant + "\n", state))
    problems = check(first, second)
    assert any(message in p for p in problems), (message, problems)

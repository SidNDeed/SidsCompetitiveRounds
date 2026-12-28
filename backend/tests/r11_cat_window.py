"""Ruling FOUR-R11-A17: ONE window over test_r7_catalog_diff_pg.py (the
catalog diff), which imports the fixture below as its own module-scoped
autouse fixture. The tables live here; the module keeps the import, the
plant functions and the controls.

The window is ro_census.OpenRecorder in its set-aware mode (freeze_set). The
set: the admin DSN (CF_TEST_PG_DSN) at the admin sites of SITES, and the
databases a maker of MAKERS made in this run (CREATE DATABASE through any
connection), on the admin DSN's server and user, at the clone sites of
SITES. The rule by which a site is taken: the co_qualname of the innermost
frame whose code file is test_r7_catalog_diff_pg.py; a maker: the same,
skipping PLUMBING. Every subprocess.run start is checked before it starts:
its command line and environment (the libpq variables the URI does not
override must be absent, PGCLIENTENCODING may be UTF8), its target (a made
database, never the admin DSN), then its site (STARTS). For each member, the
first open (asyncpg) and the first start (psql, same DSN and environment)
read database, server port and system identifier, which must equal the
member and the cluster the run names at its start (read through the admin
DSN before the freeze). test_r11_rec_pg shows by census that SITES, MAKERS
and STARTS are the module's complete lists.

A run of the WHOLE module asserts the counts per site (OPEN_COUNTS,
START_COUNTS, frozen from a whole run on seat-4: admin scr_gate, CREATEDB, not
a superuser, psql and pg_dump 16.15) and the SQL files they were counted over
(COUNTED_OVER); a selection asserts the set and the sites, reports its counts
without asserting them and says that it is partial. With D2_REUSE_DB set the
chain is not built in the run: the window fails, such a run is not one the
packet cites.
"""

import asyncio
import contextlib
import hashlib
import json
import os

import pytest

import ro_census

SITES = {
    # the admin DSN: every function holding asyncpg.connect(ADMIN)
    "_template_problem": "admin", "_clone_with_oid": "admin", "_admin": "admin",
    "_whoami": "admin", "_fetchval": "admin", "_r9_databases": "admin",
    "_r10_settings": "admin", "_r10_authid_reading": "admin", "_r10_routes": "admin",
    "_r10_outside_across_drop": "admin", "_r10_inplace_bound": "admin",
    # a database the run made: asyncpg.connect(dsn), create_async_engine,
    # catalog_position.check (its monitor open, catalog_position.py)
    "_probe_problems": "clone", "_connect": "clone", "_orm": "clone",
    "_position_kept": "clone", "_measure_in": "clone", "_language": "clone",
}
MAKERS = frozenset({
    "chain", "_build.<locals>.own_clone", "route_db", "m9_db", "r10_clone", "_measure",
    "test_id_moving_seeds_are_guarded_by_their_foreign_keys",
    "test_m11_alter_behind_the_former_refusal_is_measured",
    "test_migrations_are_applied_from_the_object_store",
    "test_r9_rollback_harnesses_report_a_program_that_ends_them",
    "test_r10_outside_discounts_another_backends_drop_database",
    "test_r10_outside_inplace_bound_refusals",
    "test_zz_rollback_and_resume_files_do_not_change_mail_inbox_rev",
})
PLUMBING = frozenset({"_admin", "_clone", "_clone_with_oid", "_scratch_clone"})
STARTS = {
    "_git": "git", "_blobs": "git",
    "_build": "pg_dump", "_build.<locals>.record": "pg_dump", "_route_run": "pg_dump",
    "_build.<locals>.run": "psql", "_apply_tail": "psql",
    "test_migrations_are_applied_from_the_object_store": "psql",
    "test_zz_rollback_and_resume_files_do_not_change_mail_inbox_rev": "psql",
}
# the controls' own sites and makers: off the lists above by construction
PLANT_SITES = {"_r11_plant_admin_off_list": "admin"}
PLANT_MAKERS = frozenset({"_r11_plant_unlisted_maker"})
PLANT_STARTS = {"test_r11_cat_refuses_a_start_outside_the_set": "pg_dump",
                "test_r11_cat_refuses_a_start_whose_environment_is_not_stated": "pg_dump"}
ENV_ALLOWED = {"PGCLIENTENCODING": "UTF8"}
# frozen from the whole-module run r11-rec-cat2-whole (seat-4, 648f12d5: 158
# passed, 2 skipped, no violation; 1454 opens, 889 starts). A listed site
# absent here opened nothing in that run (catalog_position.check opens its
# monitor only when the session's own connection raises InterfaceError,
# catalog_position.py:116-119; no measured program in that run did so).
# Re-frozen at the B10 merge (W30k, ruling FOUR-R11-A23 (4)(b)): the merge's
# only backend/sql change is migration 401 and its rollback file (numbered
# files 377 -> 378, the others 22 -> 23), and the whole-module run on seat-3
# after it differs from the run before it (0bc9bd2f) at exactly four sites,
# each by what one more file costs: _build applies 401 (run: one psql start)
# and records it (record: one pg_dump start, and two _connect opens, one in
# _snap and one in _internal_not_enabled); test_zz applies
# rollback_401_contrib_match_provenance.sql (one psql start) and reads after
# it (two _connect opens, _snap and _internal_not_enabled). Neither file has
# a d2_seed prerequisite. So _connect 1114 -> 1118, record 426 -> 427, run
# 377 -> 378, test_zz 22 -> 23; every other count is unchanged.
# Re-frozen for main's 1.41.0 migration files: 392 and its rollback file, then
# 410, 411 and 412, which have no rollback file. Each numbered file costs what
# 401 costs above (one run start, one record start, two _connect opens) and the
# rollback file what rollback_401 costs (one test_zz start, two _connect
# opens); none of the five files has a d2_seed prerequisite. So _connect
# 1118 -> 1128, record 427 -> 431, run 378 -> 382, test_zz 23 -> 24; every
# other count is unchanged.
# Then one d2_seed prerequisite for rollback_384 (d2_seed_data's seed under
# that file's name): test_zz runs it right before the file, on one _connect
# open (_prereq) and no start. So _connect 1128 -> 1129; every other count is
# unchanged.
# Then 413_music_albums_delist_refund.sql, which has no rollback file and no
# d2_seed prerequisite: one numbered file at 401's cost. So _connect 1129 ->
# 1131, record 431 -> 432, run 382 -> 383; every other count is unchanged.
# Then 414_evidence_refusal_daily.sql, which has no rollback file and no
# d2_seed prerequisite: one numbered file at 401's cost. So _connect 1131 ->
# 1133, record 432 -> 433, run 383 -> 384; every other count is unchanged.
# Then migration 415 and its rollback file (written as 404, renumbered
# since), the same one-file case: on the lobby invites branch the
# whole-module run on seat-3 at c8bfcc33 (log b6-logs/pytest-C-173306)
# differed from the table before them at exactly those four sites, each by
# one file's cost, and at no other. So _connect 1133 -> 1137, record
# 433 -> 434, run 384 -> 385, test_zz 24 -> 25. Neither file has a d2_seed
# prerequisite.
# Then migration 416 and its rollback file (written as 405, renumbered
# since), the same one-file case: _build applies and records 416 (one psql
# start, one pg_dump start, two _connect opens) and test_zz applies its
# rollback and reads after it (one psql start, two _connect opens), so
# _connect 1137 -> 1141, record 434 -> 435, run 385 -> 386, test_zz 25 -> 26.
# Neither file has a d2_seed prerequisite (SEEDS names no 416 file).
# Then 417_player_bans_expires_at.sql and its rollback file, neither with a
# d2_seed prerequisite: the numbered file at 401's cost (one run start, one
# record start, two _connect opens) and the rollback file at rollback_401's
# (one test_zz start, two _connect opens). So _connect 1141 -> 1145, record
# 435 -> 436, run 386 -> 387, test_zz 26 -> 27; every other count is
# unchanged.
# Then 418_player_bans_max_one_year.sql and its rollback file, neither with a
# d2_seed prerequisite and neither with a resume file: the numbered file at
# 401's cost (one run start, one record start, two _connect opens) and the
# rollback file at rollback_401's (one test_zz start, two _connect opens). So
# _connect 1145 -> 1149, record 436 -> 437, run 387 -> 388, test_zz 27 -> 28;
# every other count is unchanged.
# Then 419_quarantine_digest_posted.sql and its rollback file, neither with a
# d2_seed prerequisite and neither with a resume file: the numbered file at
# 401's cost (one run start, one record start, two _connect opens) and the
# rollback file at rollback_401's (one test_zz start, two _connect opens). So
# _connect 1149 -> 1153, record 437 -> 438, run 388 -> 389, test_zz 28 -> 29;
# every other count is unchanged.
# Then 420_admin_actions_modlog.sql and its rollback file, neither with a
# d2_seed prerequisite and neither with a resume file: the numbered file at
# 401's cost (one run start, one record start, two _connect opens) and the
# rollback file at rollback_401's (one test_zz start, two _connect opens). So
# _connect 1153 -> 1157, record 438 -> 439, run 389 -> 390, test_zz 29 -> 30;
# every other count is unchanged.
# Then 421_oct3b_credit_held_ffa_games.sql and its rollback file, neither
# with a d2_seed prerequisite and neither with a resume file: the numbered
# file at 401's cost (one run start, one record start, two _connect opens)
# and the rollback file at rollback_401's (one test_zz start, two _connect
# opens). So _connect 1157 -> 1161, record 439 -> 440, run 390 -> 391,
# test_zz 30 -> 31; every other count is unchanged.
# Then 426_ffa_game_claims.sql and its rollback file (QAPPLY-1), neither with
# a d2_seed prerequisite (SEEDS names no 426 file) and neither with a resume
# file: the numbered file at 401's cost (one run start, one record start, two
# _connect opens) and the rollback file at rollback_401's (one test_zz start,
# two _connect opens). So _connect 1161 -> 1165, record 440 -> 441, run
# 391 -> 392, test_zz 31 -> 32; every other count is unchanged.
# Then 427_alt_signals.sql and its rollback file (CHEAT-ALT-1), neither with
# a d2_seed prerequisite (the FAQ row 427 revises is the one 110 seeds and
# 338 rewrites, both in the chain) and neither with a resume file: the
# numbered file at 401's cost (one run start, one record start, two _connect
# opens) and the rollback file at rollback_401's (one test_zz start, two
# _connect opens). So _connect 1165 -> 1169, record 441 -> 442, run
# 392 -> 393, test_zz 32 -> 33; every other count is unchanged.
# Then 429_ban_record.sql and its rollback file (BAN-RECORD-1), neither with
# a d2_seed prerequisite (SEEDS names no 429 file) and neither with a resume
# file: the numbered file at 401's cost (one run start, one record start, two
# _connect opens) and the rollback file at rollback_401's (one test_zz start,
# two _connect opens). So _connect 1165 -> 1169, record 441 -> 442, run
# 392 -> 393, test_zz 32 -> 33; every other count is unchanged.
# Then 431_ban_links.sql and its rollback file (ALT-BAN-1), neither with a
# d2_seed prerequisite (the FAQ row 431 revises is the one 427 revised, in
# the chain) and neither with a resume file: the numbered file at 401's cost
# and the rollback file at rollback_401's. So _connect 1169 -> 1173, record
# 442 -> 443, run 393 -> 394, test_zz 33 -> 34; every other count is
# unchanged.
# On the merge of main e2b485d9 into ALT-BAN-1 (25 Nov 2026) the three pairs
# stand in one chain, each at 401's and rollback_401's cost: _connect
# 1165 -> 1177, record 441 -> 444, run 392 -> 395, test_zz 32 -> 35; every
# other count is unchanged.
# Then 430_ban_sessions.sql and its rollback file (BAN-MAIL-1), neither with a
# d2_seed prerequisite (SEEDS names no 430 file) and neither with a resume
# file: the numbered file at 401's cost (one run start, one record start, two
# _connect opens) and the rollback file at rollback_401's (one test_zz start,
# two _connect opens). So _connect 1177 -> 1181, record 444 -> 445, run
# 395 -> 396, test_zz 35 -> 36; every other count is unchanged.
# Then 434_pc_trade_gold.sql and its rollback file (TRADE-GOLD-1), neither
# with a d2_seed prerequisite (SEEDS names no 434 file) and neither with a
# resume file: the numbered file at 401's cost (one run start, one record
# start, two _connect opens) and the rollback file at rollback_401's (one
# test_zz start, two _connect opens). So _connect 1169 -> 1173, record
# 442 -> 443, run 393 -> 394, test_zz 33 -> 34; every other count is
# unchanged.
# On the merge of main a07b60b5 into TRADE-GOLD-1 (27 Nov 2026) the four
# pairs 427, 429, 431 and 434 stand in one chain, each at 401's and
# rollback_401's cost: _connect 1165 -> 1181, record 441 -> 445, run
# 392 -> 396, test_zz 32 -> 36 (main's 1177, 444, 395 and 35 plus 434's
# pair); every other count is unchanged.
# On the merge of main 68c0ef63 into TRADE-GOLD-1 (29 Nov 2026) the five
# pairs 427, 429, 430, 431 and 434 stand in one chain, each at 401's and
# rollback_401's cost: _connect 1165 -> 1185, record 441 -> 446, run
# 392 -> 397, test_zz 32 -> 37 (main's 1181, 445, 396 and 36 plus 434's
# pair); every other count is unchanged.
# Then 435_admin_roster_grant.sql and its rollback file (ROSTER-GRANT-1),
# neither with a d2_seed prerequisite (SEEDS names no 435 file) and neither
# with a resume file: the numbered file at 401's cost (one run start, one
# record start, two _connect opens) and the rollback file at rollback_401's
# (one test_zz start, two _connect opens). So _connect 1185 -> 1189, record
# 446 -> 447, run 397 -> 398, test_zz 37 -> 38; every other count is
# unchanged.
# Then 428_held_report_scrub_record.sql and its rollback file (item 43),
# neither with a d2_seed prerequisite (SEEDS names no 428 file) and neither
# with a resume file: the numbered file at 401's cost (one run start, one
# record start, two _connect opens) and the rollback file at rollback_401's
# (one test_zz start, two _connect opens). So _connect 1165 -> 1169, record
# 441 -> 442, run 392 -> 393, test_zz 32 -> 33; every other count is unchanged.
# On the stack of item 43 over main 05c4a5f1 (claude/stack-1129, 29 Nov 2026)
# the seven pairs 427, 428, 429, 430, 431, 434 and 435 stand in one chain,
# each at 401's and rollback_401's cost: _connect 1165 -> 1193, record
# 441 -> 448, run 392 -> 399, test_zz 32 -> 39 (main's 1189, 447, 398 and 38
# plus 428's pair); every other count is unchanged. Computed from the cost
# rule at the merge, not measured on a seat.
# Then 432_activity_hourly.sql and its rollback file (ADMIN-OVERVIEW-1, on
# its merge of main 68c0ef63), neither with a d2_seed prerequisite (SEEDS
# names no 432 file) and neither with a resume file: the numbered file at
# 401's cost (one run start, one record start, two _connect opens) and the
# rollback file at rollback_401's (one test_zz start, two _connect opens). So
# _connect 1181 -> 1185, record 445 -> 446, run 396 -> 397, test_zz 36 -> 37;
# every other count is unchanged.
# On merge 3 of the stack (claude/stack-1129, 29 Nov 2026), ADMIN-OVERVIEW-1
# joins it: the eight pairs 427, 428, 429, 430, 431, 432, 434 and 435 stand
# in one chain, each at 401's and rollback_401's cost: _connect 1165 -> 1197,
# record 441 -> 449, run 392 -> 400, test_zz 32 -> 40 (the stack's 1193, 448,
# 399 and 39 plus 432's pair); every other count is unchanged. Computed from
# the cost rule at the merge, not measured on a seat.
# Re-frozen for ask 9 (migration 403 and its rollback file): the whole-module
# runs on seat-4 at b96de352 (chunk 04a) and at aaac659f, on that lane's own
# base, differed from the table before them at exactly the same four sites,
# each by what one more file costs (_build applies 403: one psql start, one
# pg_dump start, two _connect opens; test_zz applies
# rollback_403_report_mode_parity.sql: one psql start, two _connect opens);
# neither file has a d2_seed prerequisite. Taken onto the counts above at the
# client fold: _connect 1157 -> 1161, record 439 -> 440, run 390 -> 391,
# test_zz 30 -> 31; every other count is unchanged.
# Re-frozen for ask 4 (migration 406 and its rollback file): that lane's
# table counted one numbered file and one rollback file at the same costs,
# neither with a d2_seed prerequisite (_connect 1129 -> 1133, record
# 431 -> 432, run 382 -> 383, test_zz 24 -> 25, on its own base). Taken
# onto the counts above at the client fold: _connect 1161 -> 1165, record
# 440 -> 441, run 391 -> 392, test_zz 31 -> 32; every other count is
# unchanged.
# Re-frozen for ask 14 (migration 407 and its rollback file): that lane's
# table counted one numbered file and one rollback file at the same costs,
# neither with a d2_seed prerequisite (_connect 1129 -> 1133, record
# 431 -> 432, run 382 -> 383, test_zz 24 -> 25, on its own base). Taken
# onto the counts above at the client fold: _connect 1165 -> 1169, record
# 441 -> 442, run 392 -> 393, test_zz 32 -> 33; every other count is
# unchanged.
# On the trial join of the client fold (claude/client-fold-1125, its tip
# 27448294) with the stack's tip ff3766cd (claude/b11-trial-1201, 1 Dec 2026)
# the thirteen pairs 403, 406, 407, 420, 426, 427, 428, 429, 430, 431, 432, 434
# and 435 stand in one chain over the base 07087fe3's counts, each at 401's and
# rollback_401's cost: _connect 1157 -> 1209, record 439 -> 452, run
# 390 -> 403, test_zz 30 -> 43 (the stack's 1197, 449, 400 and 40 plus the
# fold's three pairs; the fold's 1169, 442, 393 and 33 plus the stack's ten);
# every other count is unchanged. Computed from the cost rule at the merge,
# not measured on a seat.
# On the closing commit of the stack claude/stack-1201 (2 Dec 2026), three
# pairs join it: 436_admin_roster_ban_author_key.sql (ROSTER-OWNER-1),
# 437_qclose_in_match_hold.sql (QCLOSE-1) and 438_room_exit_leaves.sql
# (LEAVE-FREE-1), each with its rollback file, none with a d2_seed
# prerequisite (SEEDS names no 436, 437 or 438 file) and none with a resume
# file: each numbered file at 401's cost (one run start, one record start,
# two _connect opens) and each rollback file at rollback_401's (one test_zz
# start, two _connect opens). So _connect 1197 -> 1209, record 449 -> 452,
# run 400 -> 403, test_zz 40 -> 43; every other count is unchanged. Computed
# from the cost rule at the closing, not measured on a seat.
# On the backend pins of client fold 7 (claude/client-fold-1125, 5 Dec 2026)
# the fold's tip f1a83592 (its pairs 403, 406 and 407) and main c1a6ba97 (the
# stack claude/stack-1201's pairs 436, 437 and 438) stand in one tree. Counted
# in that tree's backend/sql: the sixteen pairs 403, 406, 407, 420, 426, 427,
# 428, 429, 430, 431, 432, 434, 435, 436, 437 and 438 (32 files) in one chain
# over the base 07087fe3's counts, each at 401's and rollback_401's cost; SEEDS
# names none of the six newer files and none has a resume file. So _connect
# 1157 -> 1221, record 439 -> 455, run 390 -> 406, test_zz 30 -> 46; every
# other count is unchanged. Computed from the cost rule on the merged tree,
# not measured on a seat.
# On the SQL fix of landing 2 (claude/l2fix-sql-1218, 18 Dec 2026) one file
# joins: rollback_403_407_pair.sql, the one rollback of the entry that carries
# 403 and 407. It is a rollback file with no numbered file and no resume file
# of its own and no d2_seed prerequisite, at rollback_401's cost (one test_zz
# start, two _connect opens). So _connect 1221 -> 1223, test_zz 46 -> 47;
# every other count is unchanged. Computed from the cost rule, not measured on
# a seat.
# Then 444_async_lb_concede_repair.sql (TOUR-CONCEDE-1219), with no rollback
# file, no d2_seed prerequisite (SEEDS names no 444 file) and no resume file:
# the numbered file at 401's cost (one run start, one record start, two
# _connect opens) and no rollback file's. So _connect 1223 -> 1225, record
# 455 -> 456, run 406 -> 407, test_zz stays 47; every other count is
# unchanged. Computed from the cost rule and measured on a seat at teardown,
# 19 Dec.
# Then 447_rule_cheat.sql and its rollback file (the Cheats tab's server
# side), neither with a d2_seed prerequisite (SEEDS names no 447 file) and
# neither with a resume file: the numbered file at 401's cost (one run start,
# one record start, two _connect opens) and the rollback file at
# rollback_401's (one test_zz start, two _connect opens). So _connect
# 1211 -> 1215, record 453 -> 454, run 404 -> 405, test_zz 43 -> 44; every
# other count is unchanged. Computed from the cost rule and measured on a
# seat at teardown, 22 Dec.
# Then 448_admin_roster_test_account.sql and its rollback file, neither with a
# d2_seed prerequisite and neither with a resume file: a pair at 447's cost (one
# run, one record and one test_zz start, four _connect opens). So _connect
# 1215 -> 1219, record 454 -> 455, run 405 -> 406, test_zz 44 -> 45; every other
# count is unchanged. Computed from the cost rule and measured on a seat at
# teardown, 22 Dec.
# On landing 2's join with main (22 Dec 2026) both lines above stand in one tree:
# main's 447 and 448 pairs, and the client's 403, 406 and 407 pairs with
# rollback_403_407_pair.sql, over 98926126's counts. Two pairs at 447's cost and
# the client's four steps as written above: _connect 1211 -> 1233, record
# 453 -> 458, run 404 -> 409, test_zz 43 -> 49; every other count is unchanged.
# Computed from the cost rule at the join, not measured on a seat.
# Then 491_player_reports_closed.sql and its rollback file, neither with a
# d2_seed prerequisite and neither with a resume file: a pair at 447's cost (one
# run, one record and one test_zz start, four _connect opens). So _connect
# 1233 -> 1237, record 458 -> 459, run 409 -> 410, test_zz 49 -> 50; every other
# count is unchanged. Computed from the cost rule, not measured on a seat.
# Then 473_cheat_read_indexes.sql and 485_own_test_builds.sql, each with its
# rollback file, none with a d2_seed prerequisite and none with a resume file:
# two pairs at 447's cost each (one run, one record and one test_zz start, four
# _connect opens). So _connect 1237 -> 1245, record 459 -> 461, run 410 -> 412,
# test_zz 50 -> 52; every other count is unchanged. Computed from the cost rule,
# 22 Dec; not yet measured on a seat.
# Then 492_player_reports_open.sql and its rollback file, neither with a
# d2_seed prerequisite and neither with a resume file: a pair at 491's cost (one
# run, one record and one test_zz start, four _connect opens). So _connect
# 1245 -> 1249, record 461 -> 462, run 412 -> 413, test_zz 52 -> 53; every other
# count is unchanged. Computed from the cost rule, not measured on a seat.
# Then 489_matches_ranked_no_series_index.sql and its rollback
# file, neither with a d2_seed prerequisite and neither with a resume file: a pair
# at 447's cost. So _connect 1249 -> 1253, record 462 -> 463, run 413 -> 414,
# test_zz 53 -> 54; every other count is unchanged, and the newest pair stays 492's.
# Computed from the cost rule at the join, not measured on a seat.
# Then 507_min_version_hold.sql and its rollback file, neither with a d2_seed
# prerequisite and neither with a resume file: a pair at 447's cost (one run, one
# record and one test_zz start, four _connect opens). So _connect 1253 -> 1257,
# record 463 -> 464, run 414 -> 415, test_zz 54 -> 55; every other count is
# unchanged. Computed from the cost rule, not measured on a seat.
# Then 495_player_and_feed_indexes.sql with its rollback file, no d2_seed
# prerequisite and no resume file: 447's cost (one run, one record and one test_zz
# start, four _connect opens). So _connect 1257 -> 1261, record 464 -> 465, run 415 -> 416,
# test_zz 55 -> 56; every other count is unchanged, and the newest pair stays 507's.
# Computed from the cost rule, not measured on a seat.
# Then 501_region_detail_without_pings.sql, 502_indexes_once.sql,
# rollback_502_indexes_once.sql: 2 numbered (one run, one record start and two _connect
# opens each) and 1 rollback (one test_zz start and two _connect opens), none with a
# d2_seed prerequisite or a resume file. So _connect 1261 -> 1267, record 465 -> 467,
# run 416 -> 418, test_zz 56 -> 57; every other count is unchanged, and the newest pair
# stays 507's. Computed from the cost rule, not measured on a seat.
# Then 479_lifetime_other_seat_from.sql and its rollback file, neither with a
# d2_seed prerequisite and neither with a resume file: a pair at 447's cost (one
# run, one record and one test_zz start, four _connect opens). So _connect
# 1267 -> 1271, record 467 -> 468, run 418 -> 419, test_zz 57 -> 58; every other
# count is unchanged. Computed from the cost rule, not measured on a seat.
# Then 449_matches_seen_play.sql and its rollback file (R-009), neither with a
# d2_seed prerequisite and neither with a resume file: a pair at 447's cost (one
# run, one record and one test_zz start, four _connect opens). So _connect
# 1271 -> 1275, record 468 -> 469, run 419 -> 420, test_zz 58 -> 59; every other
# count is unchanged. Computed from the cost rule, not measured on a seat.
# Then 440_team_evidence.sql and its rollback file (A1-LAND, the store of the
# 2v2 and FFA evidence records), neither with a d2_seed prerequisite (SEEDS
# names no 440 file) and neither with a resume file: the numbered file at
# 401's cost (one run start, one record start, two _connect opens) and the
# rollback file at rollback_401's (one test_zz start, two _connect opens). So
# _connect 1275 -> 1279, record 469 -> 470, run 420 -> 421, test_zz 59 -> 60;
# every other count is unchanged. Computed from the cost rule at the join of the
# server lanes, not measured on a seat.
# Then 472_cheat_modes.sql and its rollback file (2v2 and FFA findings),
# neither with a d2_seed prerequisite (SEEDS names no 472 file) and neither
# with a resume file: the numbered file at 401's cost (one run start, one
# record start, two _connect opens) and the rollback file at rollback_401's
# (one test_zz start, two _connect opens). So _connect 1279 -> 1283, record
# 470 -> 471, run 421 -> 422, test_zz 60 -> 61; every other count is
# unchanged. Computed from the cost rule, not measured on a seat yet.
# Then 476_finding_first_found.sql and its rollback file, neither with a
# d2_seed prerequisite and neither with a resume file: a pair at 447's cost. So
# _connect 1283 -> 1287, record 471 -> 472, run 422 -> 423, test_zz 61 -> 62;
# every other count is unchanged. Computed from the cost rule; a whole run on a
# seat is what proves it.
# Then 475_team_evidence_games.sql and its rollback file (which game a stored
# team record belongs to, and the list of the rules that may judge it), neither
# with a d2_seed prerequisite (SEEDS names no 475 file) and neither with a
# resume file: a pair at 447's cost. So _connect 1287 -> 1291, record 472 ->
# 473, run 423 -> 424, test_zz 62 -> 63; every other count is unchanged.
# Computed from the cost rule at the join of the server lanes, not measured on
# a seat.
# Then 478_flag_unfound.sql and its rollback file, neither with a
# d2_seed prerequisite and neither with a resume file: a pair at 447's cost (one
# run, one record and one test_zz start, four _connect opens). So _connect
# 1291 -> 1295, record 473 -> 474, run 424 -> 425, test_zz 63 -> 64; every other
# count is unchanged. Computed from the cost rule, not measured on a seat.
# Then 477_movement_evidence.sql and its rollback file, a pair at the same cost:
# _connect 1295 -> 1299, record 474 -> 475, run 425 -> 426, test_zz 64 -> 65.
# Computed, not measured on a seat.
# Then 533_release_digests_v1411.sql and 534_release_digests_v1411_ts.sql, each with its
# rollback file, none with a d2_seed prerequisite and none with a resume file: two pairs
# at 447's cost each (one run, one record and one test_zz start, four _connect opens). So
# _connect 1299 -> 1307, record 475 -> 477, run 426 -> 428, test_zz 65 -> 67; every other
# count is unchanged, and the newest pair is 534's. Computed from the cost rule, not
# measured on a seat.
# Then 441_game_points.sql and its rollback file (the points total), neither
# with a d2_seed prerequisite (SEEDS names no 441 file) and neither with a
# resume file: a pair at 447's cost. In the join of the report intake batch
# with the main that holds server batch 2, the leave part and set 5: _connect 4
# more, record, run and test_zz one more each than main's; every other count is
# unchanged, and the newest pair stays main's. Computed from the cost rule at
# the join, not measured on a seat.
# Then 520_blocks_strict.sql and its rollback file, neither with a d2_seed
# prerequisite and neither with a resume file: a pair at 449's cost. So _connect
# 1311 -> 1315, record 478 -> 479, run 429 -> 430, test_zz 68 -> 69; every other
# count is unchanged. Computed from the cost rule, not measured on a seat.
# Then 521_movement_evidence_on.sql and its rollback file, neither with a d2_seed
# prerequisite and neither with a resume file: a pair at 449's cost. So _connect
# 1315 -> 1319, record 479 -> 480, run 430 -> 431, test_zz 69 -> 70; every other
# count is unchanged. Computed from the cost rule, not measured on a seat.
# Then 523_release_module_id.sql and its rollback file, neither with a d2_seed
# prerequisite and neither with a resume file: a pair at 449's cost. So _connect
# 1319 -> 1323, record 480 -> 481, run 431 -> 432, test_zz 70 -> 71; every other
# count is unchanged. Computed from the cost rule, not measured on a seat.
# Then 522_team_evidence_on.sql, rollback_522_team_evidence_on.sql:
# carried by the cost rule at the join, not measured on a seat.
# Then 518_deleted_account_open_series.sql and its rollback file, neither with a d2_seed
# prerequisite and neither with a resume file: a pair at 449's cost. So _connect
# 1327 -> 1331, record 482 -> 483, run 433 -> 434, test_zz 72 -> 73; every other
# count is unchanged. Computed from the cost rule at the join, not measured on a seat.
# Then the eight files of the reversals (442, 443, 493, 494 and their rollback files), four pairs at 449's cost:
# _connect 1331 -> 1347, record 483 -> 487, run 434 -> 438, test_zz 73 -> 77. By the cost rule, not measured on a seat.
# Then the tournament batch's four pairs (483, 487, 496, 524 and their rollback files) at 447's cost: _connect 1347 -> 1363,
# record 487 -> 491, run 438 -> 442, test_zz 77 -> 81. By the cost rule, not measured on a seat.
# Then 525_hold_new_rooms_off.sql and its rollback file, a pair at 447's cost: _connect 1363 -> 1367, record 491 -> 492,
# run 442 -> 443, test_zz 81 -> 82. By the cost rule, not measured on a seat.
# Then small batch 3's two pairs (497, 499 and their rollback files) at 447's cost: _connect 1367 -> 1375, record
# 492 -> 494, run 443 -> 445, test_zz 82 -> 84. By the cost rule, not measured on a seat.
OPEN_COUNTS = {
    "_admin": 315, "_clone_with_oid": 2, "_connect": 1375, "_fetchval": 6, "_orm": 1,
    "_probe_problems": 2, "_r10_authid_reading": 1, "_r10_inplace_bound": 1,
    "_r10_outside_across_drop": 2, "_r10_routes": 1, "_r10_settings": 2, "_r9_databases": 1,
    "_template_problem": 3, "_whoami": 3}
START_COUNTS = {
    "_apply_tail": 2, "_blobs": 1, "_build": 1, "_build.<locals>.record": 494,
    "_build.<locals>.run": 445, "_git": 2, "_route_run": 56,
    "test_migrations_are_applied_from_the_object_store": 2,
    "test_zz_rollback_and_resume_files_do_not_change_mail_inbox_rev": 84}
# What the two tables were counted over: the .sql files of backend/sql at the
# run's revision (the harness's _files: the checkout's HEAD, or D2_SQL_REV), by
# how many there are, by the newest numbered file with the files of its number,
# and by the SHA-256 of all the names, sorted, one a line. Every pair without a
# seed costs the same, so the counts alone take one pair for another (446's for
# 447's). A batch that adds a file writes this beside its counts; the refusal
# prints the run's own.
COUNTED_OVER = {
    "files": 529,
    "newest": ["534_release_digests_v1411_ts.sql", "rollback_534_release_digests_v1411_ts.sql"],
    "names_sha256": "8a80eddb945238d25ef88e7a91b7a1fd926a0ef340a371f7c1887ea072a0f994"}

REUSE_REFUSAL = ("D2_REUSE_DB is set: the chain was not built in this run, so the run is not "
                 "one the packet cites (ruling FOUR-R11-A17 (g))")


async def _cluster(admin):
    import asyncpg
    conn = await asyncpg.connect(admin)
    try:
        row = await conn.fetchrow(ro_census.IDENTITY_LINE_SQL)
        return {"database": row["database"], "port": row["port"],
                "system_identifier": str(row["system_identifier"])}
    finally:
        await conn.close()


def counted_over(numbered, others):
    """What a run over these SQL files counts, in COUNTED_OVER's form."""
    names, newest = sorted([*numbered, *others]), max(numbered)
    return {"files": len(names),
            "newest": [newest] + sorted(n for n in others if newest[:4] in n),
            "names_sha256": hashlib.sha256("".join(n + "\n" for n in names).encode()).hexdigest()}


def partial_reasons(request):
    """Why this session is not a run of the whole module ([] when it is)."""
    cfg, o = request.config, request.config.option
    why = []
    for attr, flag in (("keyword", "-k"), ("markexpr", "-m"), ("deselect", "--deselect"),
                       ("lf", "--lf"), ("stepwise", "--sw")):
        if getattr(o, attr, None):
            why.append(flag)
    if request.session.shouldfail or request.session.shouldstop:
        why.append("the session stopped early")
    here = os.path.normcase(os.path.abspath(request.module.__file__))
    base = str(cfg.invocation_params.dir)
    for a in cfg.args:
        path, sep, _rest = a.partition("::")
        if sep and os.path.normcase(os.path.abspath(os.path.join(base, path))) == here:
            why.append("a node id of the module (%s)" % a)
    return why


def window_refusal(report, partial, reuse):
    """None when the window held, else the message the run fails with."""
    if reuse:
        return REUSE_REFUSAL
    if not report["active"] or not report["starts_active"]:
        return "the catalog window was not active at its thaw: %r" % (
            {k: report[k] for k in ("active", "starts_active")},)
    if report["violations"]:
        return "the catalog window broke the open bound: %r" % (report["violations"],)
    if partial:
        return None
    if report["opens"] == 0:
        return "the catalog window recorded no open in a whole-module run"
    if OPEN_COUNTS is None or START_COUNTS is None:
        return ("the count table is not frozen; measured opens per site %s, starts per site %s"
                % (json.dumps(report["open_counts"]), json.dumps(report["start_counts"])))
    wrong = []
    if report["open_counts"] != OPEN_COUNTS or report["start_counts"] != START_COUNTS:
        wrong.append("the whole-module run's counts per site differ from the frozen table: %r" % ({
            "opens": _delta(report["open_counts"], OPEN_COUNTS),
            "starts": _delta(report["start_counts"], START_COUNTS)},))
    if report.get("counted_over") != COUNTED_OVER:
        wrong.append("the frozen table was counted over other SQL files: the run's %s, the table's %s"
                     % (json.dumps(report.get("counted_over")), json.dumps(COUNTED_OVER)))
    return "; ".join(wrong) or None


def _delta(got, want):
    return {k: (got.get(k), want.get(k)) for k in sorted(set(got) | set(want), key=str)
            if got.get(k) != want.get(k)}


def window_lines(cluster, report, partial):
    head = ("R11-CAT-WINDOW PARTIAL RUN (%s): the set and the sites asserted, the counts "
            "reported, not asserted" % ", ".join(partial)) if partial else \
        "R11-CAT-WINDOW whole-module run: the set, the sites and the counts per site asserted"
    lines = [head, "R11-CAT-RUN cluster %s" % json.dumps(cluster, sort_keys=True)]
    for line in report["id_lines"]:
        lines.append("R11-CAT-ID " + json.dumps(line, sort_keys=True, default=str))
    lines += ["R11-CAT-COUNTS opens " + json.dumps(report["open_counts"], default=str),
              "R11-CAT-COUNTS starts " + json.dumps(report["start_counts"], default=str),
              "R11-CAT-COUNTS over " + json.dumps(report["counted_over"]),
              "R11-CAT-MAKERS " + json.dumps(report["makers"], default=str),
              "R11-CAT-MEMBERS " + json.dumps(report["members"], default=str),
              "R11-CAT-ENV libpq variables present at a start: %s" % report["env_present"],
              "R11-CAT-TOTALS " + json.dumps({k: report[k] for k in (
                  "opens", "starts", "built", "planted", "active", "starts_active")}),
              "R11-CAT-VIOLATIONS " + json.dumps(report["violations"], default=str)]
    return lines


def say(request, lines):
    """Write lines to the terminal past the capture (the seat admits no -s)."""
    pm = request.config.pluginmanager
    capman, tr = pm.getplugin("capturemanager"), pm.getplugin("terminalreporter")
    if tr is None:
        return
    with capman.global_and_fixture_disabled() if capman else contextlib.nullcontext():
        tr.write_line("")
        for line in lines:
            tr.write_line(line)


@pytest.fixture(scope="module", autouse=True, name="_cat_open_window")
def _cat_open_window(request):
    mod = request.module
    if not mod.ADMIN:
        pytest.fail("CF_TEST_PG_DSN is unset: the catalog window has no admin DSN to freeze")
    psql = mod.cd.client("D2_TEST_PSQL", "psql")
    pg_dump = mod.cd.client("D2_TEST_PG_DUMP", "pg_dump")
    cluster = asyncio.run(_cluster(mod.ADMIN))
    rec = ro_census.OpenRecorder()
    rec.freeze_set(mod.ADMIN, SITES, MAKERS, PLUMBING, mod.__file__, cluster, STARTS,
                   {"psql": psql, "pg_dump": pg_dump, "git": "git"}, psql, ENV_ALLOWED)
    try:
        yield rec
        report = rec.set_report()
    finally:
        rec.thaw()
    report["counted_over"] = counted_over(*mod._files())
    partial = partial_reasons(request)
    say(request, window_lines(cluster, report, partial))
    refusal = window_refusal(report, partial, os.environ.get("D2_REUSE_DB"))
    assert refusal is None, refusal

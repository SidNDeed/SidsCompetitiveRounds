"""The aim figures that two pages share, so that both say the same of one player:
the Cheats tab's play read (admin_cheat_play.py) and the session report
(report_play.py).

ONE RECORD. an_own_volleys reads a combat record's histogram of the player's
own aim errors (`a1s`) and says None when the record lost inputs of it: a part
of a game is not shown as the game. an_hist_bound is the error that a share of
the volleys lie within (0.5: the middle; 0.8: four in five). The error is
measured against the gun's direction, to which the game adds a small upward
term (0.13 divided by the projectile speed); it is in every number here, so
they may be compared with each other, but a perfect level shot does not read 0.

THE NORMAL BAND: what aim error is normal among players. Its input is
combat_player_daily: per player and UTC day, the histogram of the aim error of
that player's own volleys (`sums.a1s`, source 'self'), one row per measurement
version. Histograms of two versions are never added together, so a band is
always of ONE version. Each player with AN_MIN_VOLLEYS volleys counts once, by
their own middle error; the band is the 10th, 50th and 90th percentile of those
middles. Without AN_MIN_PLAYERS such players, or when the read failed, the
state is `missing` and there is no number.
"""

from __future__ import annotations

import time as _an_time

import combat_measures as _an_cm

# combat_measures' a1s bins as the client fills them (plugin/CombatEvidenceCore.cs
# AIM_EDGES; a unit test holds the two equal), in milliradians: bin i holds
# AN_EDGES[i] <= error < AN_EDGES[i + 1], and the last bin is open.
AN_EDGES = (0, 5, 10, 20, 35, 50, 75, 100, 150, 200, 300, 400, 600, 800, 1200, 2000)
AN_TOP = 3142                 # the largest error the record can state (half a turn)
AN_BINS = len(AN_EDGES)
AN_COUNT_MAX = 2 ** 53        # a larger stored count is not a count

AN_DAYS = 60                  # the UTC days the band reads, today included
# The two least numbers, from a count of the stored days on 22 December 2026:
# of 73 players with a reading in 60 days, 71 have 100 volleys and 50 have 500.
AN_MIN_PLAYERS = 30           # fewer such players than this: no band
AN_MIN_VOLLEYS = 100          # a player with fewer volleys in the window is not counted
AN_PLAYERS_MAX = 5000         # players counted at most (in the order of their random ids); more are said
AN_CACHE_S = 600.0            # how long one process answers the band it read last

# Only the players with :an_least volleys leave the database (as an_band counts them: a bin that is not stored
# is 0), so the limit cuts players of the band and nobody else.
AN_SQL = ("SELECT CAST(d.subject_player_id AS text) p, ARRAY["
          + ", ".join("sum(CAST(d.sums->'a1s'->>%d AS bigint))" % i for i in range(AN_BINS))
          + "] h FROM combat_player_daily d "
          "WHERE d.source = 'self' AND d.consts_version = CAST(:an_cv AS smallint) "
          "AND d.utc_day > CAST(:an_today AS date) - CAST(:an_days AS int) AND d.utc_day <= CAST(:an_today AS date) "
          "GROUP BY d.subject_player_id HAVING sum("
          + " + ".join("COALESCE(CAST(d.sums->'a1s'->>%d AS bigint), 0)" % i for i in range(AN_BINS))
          + ") >= CAST(:an_least AS bigint) ORDER BY d.subject_player_id LIMIT CAST(:an_lim AS int)")

_an_clock = _an_time.monotonic
_AN_CACHE = {}                # measurement version -> (clock second it ends, the band)


# -- one record ----------------------------------------------------------------------

def an_count(v):
    """`v` when it is a stored count, else None."""
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= AN_COUNT_MAX else None


def an_aim_lost(caps, lost):
    """True when a record says that it lost inputs of the player's own aim set
    (combat_measures' marks), or when that cannot be read from it. `caps`,
    `lost`: the record's `caps` and `drop`."""
    if an_count(caps) is None:
        return True
    if not _an_cm.amended({"caps": caps}):
        return False
    if not isinstance(lost, list) or len(lost) != len(_an_cm.DROP_FIELDS):
        return True
    return any(n and "a1s" in _an_cm.A1_MARKS[f] for f, n in zip(_an_cm.DROP_FIELDS, lost))


def an_own_volleys(hist, summed, caps, lost):
    """(volleys per bin, volleys, volleys without sight) of the player's own
    aim in one combat record, or None when the record does not hold all of it.
    `hist`: `a1s`; `summed`: the first row of `a1sum`."""
    at = _an_cm.IX["a1sum"]
    if not isinstance(hist, list) or len(hist) != AN_BINS or any(an_count(x) is None for x in hist):
        return None
    if not isinstance(summed, list) or len(summed) != len(at):
        return None
    n, no_sight = an_count(summed[at["n"]]), an_count(summed[at["no_sight"]])
    if n is None or no_sight is None or (n > 0) != (sum(hist) > 0) or an_aim_lost(caps, lost):
        return None
    return hist, n, no_sight


def an_spreads(guns, left_out):
    """The gun's own spread (half angle, mrad) in each state the record's
    `gun_s` rows hold, [] without a row. None where the rows are a part: the
    list keeps the first states of a game and `left_out` (the record's own
    count, `omit`) says how many came behind them, so the middle of the kept
    ones is not the game's. A count that cannot be read says no better."""
    if isinstance(guns, list) and guns and (an_count(left_out) is None or left_out):
        return None
    at = _an_cm.IX["gun_s"]["spr"]
    return [e[at] for e in (guns if isinstance(guns, list) else ())
            if isinstance(e, list) and len(e) > at and an_count(e[at]) is not None]


def an_lower_middle(values):
    """The lower middle: always one of the values; None when there is none."""
    xs = sorted(values)
    return xs[(len(xs) - 1) // 2] if xs else None


def an_hist_bound(hist, share):
    """The error, in mrad, that `share` (0..1) of the histogram's volleys lie
    within: linear inside the bin that holds it, the open last bin ending at
    AN_TOP. None for an empty histogram."""
    total = sum(hist)
    if total <= 0:
        return None
    want, seen = share * total, 0
    for i, n in enumerate(hist):
        if n and seen + n >= want:
            lo = AN_EDGES[i]
            hi = AN_EDGES[i + 1] if i + 1 < AN_BINS else AN_TOP
            return round(lo + (hi - lo) * (want - seen) / n, 1)
        seen += n
    return float(AN_TOP)


# -- the normal band -------------------------------------------------------------------

def an_percentile(values, share, digits=1):
    """The `share` percentile of `values`, linear between neighbours."""
    xs = sorted(values)
    place = share * (len(xs) - 1)
    i = int(place)
    j = min(i + 1, len(xs) - 1)
    return round(xs[i] + (xs[j] - xs[i]) * (place - i), digits)


def an_answer(consts_version, state, reason, players, bounds=(None, None, None), capped=False):
    """The one shape of the band, in both pages. `players_capped`: there are
    more such players than the AN_PLAYERS_MAX counted here; None when no
    player was counted because none was read."""
    return {"state": state, "reason": reason, "consts_version": consts_version,
            "p10_mrad": bounds[0], "p50_mrad": bounds[1], "p90_mrad": bounds[2],
            "players": players, "players_capped": None if players is None else capped,
            "min_players": AN_MIN_PLAYERS, "min_volleys": AN_MIN_VOLLEYS, "days": AN_DAYS}


def an_missing(consts_version, reason, players=None, capped=False):
    return an_answer(consts_version, "missing", reason, players, capped=capped)


def an_band(hists, consts_version, capped=False):
    """The band over one histogram per player. `players` counts those with
    enough volleys, whether or not they are enough players; `capped`: more
    such players are stored than `hists` holds."""
    mids = [an_hist_bound(h, 0.5) for h in hists if sum(h) >= max(1, AN_MIN_VOLLEYS)]
    if len(mids) < max(1, AN_MIN_PLAYERS):
        return an_missing(consts_version, "few_players", len(mids), capped)
    return an_answer(consts_version, "ok", None, len(mids), [an_percentile(mids, s) for s in (0.1, 0.5, 0.9)], capped)


async def _an_rows(db, sql, params):
    from sqlalchemy import text
    return (await db.execute(text(sql), params)).mappings().all()


async def aim_normal(db, consts_version, today, *, rows=_an_rows):
    """The band of one measurement version over the AN_DAYS UTC days ending on
    the date `today`, read at most once per AN_CACHE_S in a process. `rows` is
    the caller's own statement runner (db, sql, params) when it has one; one
    that answers None says that its read failed: the band is then missing with
    the reason `not_read`, and the next request reads again."""
    held = _AN_CACHE.get(consts_version)
    if held is not None and _an_clock() < held[0]:
        return dict(held[1])
    got = await rows(db, AN_SQL, {"an_cv": consts_version, "an_today": today, "an_days": AN_DAYS,
                                  "an_least": max(1, AN_MIN_VOLLEYS), "an_lim": AN_PLAYERS_MAX + 1})
    if got is None:
        return an_missing(consts_version, "not_read")
    band = an_band([[int(n or 0) for n in r["h"]] for r in got[:AN_PLAYERS_MAX]], consts_version,
                   len(got) > AN_PLAYERS_MAX)
    _AN_CACHE[consts_version] = (_an_clock() + AN_CACHE_S, band)
    return dict(band)

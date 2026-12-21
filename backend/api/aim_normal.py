"""What aim error is normal among players: the band an aim picture is drawn
against. Two readers: the Cheats tab's play read (admin_cheat_play.py) and the
session report.

The input is combat_player_daily: per player and UTC day, the histogram of the
aim error of that player's own volleys (`sums.a1s`, source 'self'), one row
per measurement version. Histograms of two versions are never added together,
so a band is always of ONE version.

Each player counts once, by their own middle error; the band is the 10th, 50th
and 90th percentile of those middles. With fewer than AN_MIN_PLAYERS players
the state is `missing` and there is no number.
"""

from __future__ import annotations

import time as _an_time

# combat_measures' a1s bins as the client fills them (plugin/CombatEvidenceCore.cs
# AIM_EDGES; a unit test holds the two equal), in milliradians: bin i holds
# AN_EDGES[i] <= error < AN_EDGES[i + 1], and the last bin is open.
AN_EDGES = (0, 5, 10, 20, 35, 50, 75, 100, 150, 200, 300, 400, 600, 800, 1200, 2000)
AN_TOP = 3142                 # the largest error the record can state (half a turn)
AN_BINS = len(AN_EDGES)

AN_DAYS = 30                  # the UTC days the band reads, today included
AN_MIN_PLAYERS = 30           # fewer players than this: no band
AN_PLAYERS_MAX = 5000         # players read (in the order of their random ids)
AN_CACHE_S = 600.0            # how long one process answers the band it read last

AN_SQL = ("SELECT CAST(d.subject_player_id AS text) p, ARRAY["
          + ", ".join("sum(CAST(d.sums->'a1s'->>%d AS bigint))" % i for i in range(AN_BINS))
          + "] h FROM combat_player_daily d "
          "WHERE d.source = 'self' AND d.consts_version = CAST(:cv AS smallint) "
          "AND d.utc_day > CAST(:today AS date) - CAST(:days AS int) AND d.utc_day <= CAST(:today AS date) "
          "GROUP BY d.subject_player_id ORDER BY d.subject_player_id LIMIT CAST(:lim AS int)")

_an_clock = _an_time.monotonic
_AN_CACHE = {}                # measurement version -> (clock second it ends, the band)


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


def an_percentile(values, share):
    """The `share` percentile of `values`, linear between neighbours."""
    xs = sorted(values)
    at = share * (len(xs) - 1)
    i = int(at)
    j = min(i + 1, len(xs) - 1)
    return round(xs[i] + (xs[j] - xs[i]) * (at - i), 1)


def an_missing(consts_version, reason, players=None):
    return {"state": "missing", "reason": reason, "consts_version": consts_version,
            "p10_mrad": None, "p50_mrad": None, "p90_mrad": None,
            "players": players, "min_players": AN_MIN_PLAYERS, "days": AN_DAYS}


def an_band(hists, consts_version):
    """The band over one histogram per player; a player with no volley is not
    counted."""
    mids = [m for m in (an_hist_bound(h, 0.5) for h in hists) if m is not None]
    if len(mids) < AN_MIN_PLAYERS:
        return an_missing(consts_version, "few_players", len(mids))
    return {"state": "ok", "reason": None, "consts_version": consts_version,
            "p10_mrad": an_percentile(mids, 0.1), "p50_mrad": an_percentile(mids, 0.5),
            "p90_mrad": an_percentile(mids, 0.9),
            "players": len(mids), "min_players": AN_MIN_PLAYERS, "days": AN_DAYS}


async def _an_rows(db, sql, params):
    from sqlalchemy import text
    return (await db.execute(text(sql), params)).mappings().all()


async def aim_normal(db, consts_version, today, *, rows=_an_rows):
    """The band of one measurement version over the AN_DAYS UTC days ending on
    the date `today`, read at most once per AN_CACHE_S in a process. `rows` is
    the caller's own statement runner (db, sql, params) when it has one."""
    held = _AN_CACHE.get(consts_version)
    if held is not None and _an_clock() < held[0]:
        return dict(held[1])
    got = await rows(db, AN_SQL, {"cv": consts_version, "today": today, "days": AN_DAYS,
                                  "lim": AN_PLAYERS_MAX})
    band = an_band([[int(n or 0) for n in r["h"]] for r in got], consts_version)
    _AN_CACHE[consts_version] = (_an_clock() + AN_CACHE_S, band)
    return dict(band)

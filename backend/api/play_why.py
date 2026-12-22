"""Why a value of one player in one game is not there: the one set of rules for
the Cheats tab's play read (admin_cheat_play.py) and the session report
(report_play.py). A word is said only when stored columns prove it.

  mode   the game's mode records no such value
  gone   the player's own record came, and its lists were removed after the
         keeping time (lists_purged_at)
  nomod  players.steam_auth_seen_at, mod_seen_at and mod_version are all NULL:
         the mod never signed in for this account; and nothing of the game says
         otherwise
  old    the player's build in this game is known and is older than the first
         build that sends these records
  lost   that build does send them, or another record of the same player in the
         same game is stored, and this one is not

A record is only sent with the player's data consent, so "lost" says that no
record came, not why it did not.
"""

from __future__ import annotations

import re as _pw_re

PW_FIRST_BUILD = (1, 41, 0)   # the first release that sends seat, combat and card records


def pw_build(v):
    """The numbers of a dotted build text ("1.41.0", or the first piece of
    "1.41.0|..."), or None when it is not three or four dotted numbers."""
    head = v.split("|")[0].strip() if isinstance(v, str) else ""
    if not _pw_re.fullmatch(r"[0-9]{1,6}(\.[0-9]{1,6}){2,3}", head):
        return None
    return tuple(int(x) for x in head.split("."))


def pw_game_build(filed, reporter_version, other_build):
    """The build a player had in a game, or None. `filed`: this player sent the
    match report, whose own build is matches.reporter_mod_version; for the
    player who did not, it is `other_build` of the opponent's seat record."""
    return pw_build(reporter_version if filed else other_build)


def pw_record(*, ranked=True, came=False, purged=False, never=False, build=None, sibling=False):
    """The word for a value of one of the player's own records, or None.
    `ranked`: the game is a ranked 1v1, the only mode with these records;
    `came`: the record is stored; `purged`: and the value was in its removed
    lists; `never`: the mod never signed in for the account; `build`: the
    player's build in this game; `sibling`: another record of this player in
    this game is stored."""
    if not ranked:
        return "mode"
    if came:
        return "gone" if purged else None
    if sibling:
        return "lost"
    if build is None:
        return "nomod" if never else None
    return "old" if build < PW_FIRST_BUILD else "lost"


def pw_counter(*, counted=True, never=False, build=None, record=False, own_volleys=None):
    """The word for the block counters of the match report, or None. `counted`:
    the mode's table has them; `record`: any record of this player in this game
    is stored. The report stores NULL when a player's shots, blocks and keys all
    arrived as zero or not at all, so a build alone proves nothing here: only a
    combat record in which the player fired (`own_volleys`) proves that they
    did not arrive."""
    if not counted:
        return "mode"
    if own_volleys:
        return "lost"
    return "nomod" if never and build is None and not record else None

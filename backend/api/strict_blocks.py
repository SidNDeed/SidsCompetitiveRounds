"""The stricter count of successful blocks, beside the one that stands.

A game counts the blocks of its player that absorbed something. A later client
counts them a second time by a stricter rule of its own and sends that number
in a field of its own. The older count keeps its field, its columns and its
meaning, because the numbers of earlier games are compared with it.

Beside the stricter count travels the number of presses it is counted against.
blocks_activated cannot stand in for it: that one also counts the presses
between the points and leaves out those made with the mod's page open. The two
belong together, but each is stored as it came: one may be there without the
other, a count above its presses is stored too, and nothing computes a rate.

NULL means that nobody counted this way. It is never written as 0, never taken
from an older count and added to no total of a player; a 0 that was sent is a
count and stays 0. No answer shows the stored values yet.

This module reads nothing, writes nothing and imports nothing: main.py calls
it. Its names carry the prefix blkstrict_, because main.py is one namespace.
"""

# What GET /api/v1/mod-version states as `blocks_strict`: this build stores the
# count AND its presses, for 1v1 (local_/opp_blocks_strict and local_/opp_
# blocks_strict_presses of the report), 2v2 and FFA (blocks_strict and
# blocks_strict_presses of a player's telemetry). One word for both: no build
# had it with the count alone. There is no switch behind it, so it is a
# constant: a build that has the word has the fields. The columns are there
# first by the deploy order; the word does not check them.
BLKSTRICT_TAKEN = 1


def blkstrict_columns(report, reporter_is_p1):
    """{column of matches: value} for one 1v1 report: the reporter's own pair on
    the reporter's side, the other player's pair on the other side. A number of
    the other player is NULL unless that player's game published it; the two of
    a pair may come alone."""
    own, other = ("p1", "p2") if reporter_is_p1 else ("p2", "p1")
    return {own + "_blocks_strict": report.local_blocks_strict,
            other + "_blocks_strict": report.opp_blocks_strict,
            own + "_blocks_strict_presses": report.local_blocks_strict_presses,
            other + "_blocks_strict_presses": report.opp_blocks_strict_presses}

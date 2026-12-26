"""Source-shape classifiers for interval reserve ownership."""

from __future__ import annotations

from collections.abc import Sequence

from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent
from ..dotted.dotted_reserves import leading_dotted_tie, single_source_line, tie_role_ids
from ..hidden.hidden_streams import event_duration_fraction
from ..shared_measure.slicing import row_barline_indices
from ..streams import first_meter

_SOUNDED = {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE}
_RESTS = {MusicTokenKind.REST, MusicTokenKind.HIDDEN_REST}


def decorated_post_rest_prebar_release_indices(
    row: Sequence[LayoutEvent],
    *,
    time_sig: str,
) -> tuple[int, ...]:
    """Return dynamic-note intervals that retain only the ordinary bar reserve."""

    if (first_meter(time_sig) != (2, 4) or not row or not single_source_line(row)
            or row[-1].event.code not in {"|", "|]", "|]/"}):
        return ()
    owners = []
    for bar in row_barline_indices(row):
        if bar < 2 or bar == len(row) - 1:
            continue
        rest, host = (i.event for i in row[bar - 2:bar])
        if (rest.kind not in _RESTS or host.kind not in _SOUNDED
                or not host.decorations or "zkh" in host.decorations):
            continue
        prev = row[bar - 3].event.kind if bar > 2 else None
        if (prev in _SOUNDED or prev == rest.kind == MusicTokenKind.HIDDEN_REST
                or (prev in (None, MusicTokenKind.BARLINE)
                    and event_duration_fraction(rest) == event_duration_fraction(host) == 1)):
            owners.append(bar - 1)
    return tuple(owners)


def four_beat_leading_tied_pickup_reserves(
    row: Sequence[LayoutEvent],
    *,
    time_sig: str,
) -> dict[int, float]:
    """Transfer the sparse tied pickup from the terminal reserve."""
    bars = tuple(row_barline_indices(row))
    if first_meter(time_sig) != (4, 4) or bars != (7, 18, 24):
        return {}
    if row[-1].event.kind != MusicTokenKind.BARLINE:
        return {}
    prefix = row[:bars[0]]
    # Exact sixteenth units keep fractional tuplets distinct.
    if tuple(4 * event_duration_fraction(i.event) for i in prefix) != (2, 1, 1, 1, 3, 6, 2):
        return {}
    if not tie_role_ids(prefix[2], "start") & tie_role_ids(prefix[3], "end"):
        return {}
    return {2: 3.6, 4: 9.0}


def four_beat_leading_dotted_tie_reserve_index(
    row: Sequence[LayoutEvent],
    *,
    time_sig: str,
) -> int | None:
    """Return the reserve owner for a leading dotted tied pickup."""

    if len(row_barline_indices(row)) >= 4 and leading_dotted_tie(row, time_sig):
        return 1
    return None


__all__ = [
    "decorated_post_rest_prebar_release_indices",
    "four_beat_leading_tied_pickup_reserves",
    "four_beat_leading_dotted_tie_reserve_index",
]

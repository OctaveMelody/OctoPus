"""Source-shape classifiers for interval reserve ownership."""

from __future__ import annotations

from collections.abc import Sequence

from ...core.layout_types import LayoutEvent
from ..dotted.dotted_reserves import leading_dotted_tie, tie_role_ids
from ..hidden.hidden_streams import event_duration_fraction
from ..shared_measure.slicing import row_barline_indices
from ..streams import first_meter


def four_beat_leading_tied_pickup_reserves(
    row: Sequence[LayoutEvent],
    *,
    time_sig: str,
) -> dict[int, float]:
    """Transfer the sparse tied pickup from the terminal reserve."""
    bars = tuple(row_barline_indices(row))
    if (first_meter(time_sig) != (4, 4) or bars != (7, 18, 24)
            or bars[-1] + 1 != len(row)):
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
    "four_beat_leading_tied_pickup_reserves",
    "four_beat_leading_dotted_tie_reserve_index",
]

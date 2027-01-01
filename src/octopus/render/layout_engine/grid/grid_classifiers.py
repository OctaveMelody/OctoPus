"""Source-shape classifiers for shared measure grids."""

from __future__ import annotations

from collections.abc import Sequence
from itertools import pairwise

from ...core.layout_types import LayoutEvent, PageMetrics
from ..shared_measure.slicing import row_barline_indices
from ..signatures import grid_event_signature
from ..spacing.system_spacing import VOICE_GROUP_GUTTER

_COMPACT_ORIGIN = PageMetrics().note_start_x + VOICE_GROUP_GUTTER


def uses_compact_four_voice_grid(rows: Sequence[Sequence[LayoutEvent]], left: float) -> bool:
    """Select the compact shared grid at its exact four-voice note origin."""
    return len(rows) == 4 and left == _COMPACT_ORIGIN


def uses_shifted_voice_measure_grid(rows: Sequence[Sequence[LayoutEvent]]) -> bool:
    """Return whether two voices share a grid offset by one leading measure."""

    if len(rows) != 2:
        return False
    a, b = map(row_barline_indices, rows)
    if min(len(a), len(b)) < 8:
        return False

    def opening(row: Sequence[LayoutEvent], bars: list[int]) -> list[list[tuple[object, ...]]]:
        return [list(map(grid_event_signature, row[i + 1:j])) for i, j in pairwise(bars[:4])]

    return opening(rows[0], [-1, *a]) == opening(rows[1], b)


__all__ = ["uses_compact_four_voice_grid", "uses_shifted_voice_measure_grid"]

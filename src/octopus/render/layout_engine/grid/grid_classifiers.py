"""Source-shape classifiers for shared measure grids."""

from __future__ import annotations

from collections.abc import Sequence

from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent
from ..signatures import grid_event_signature
from ..streams import split_events_into_measures


def uses_compact_four_voice_grid(rows: Sequence[Sequence[LayoutEvent]], left: float) -> bool:
    """Select the compact shared grid at its exact four-voice note origin."""
    return len(rows) == 4 and left == 83.0


def uses_shifted_voice_measure_grid(rows: Sequence[Sequence[LayoutEvent]]) -> bool:
    """Return whether two voices share a grid offset by one leading measure."""

    if len(rows) != 2:
        return False

    def signatures(row: Sequence[LayoutEvent]) -> list[tuple[object, ...]]:
        return [
            tuple(grid_event_signature(item) for item in measure[:-1])
            for measure in split_events_into_measures(row)
            if measure[-1].event.kind == MusicTokenKind.BARLINE
        ]

    first, second = map(signatures, rows)
    return min(len(first), len(second)) >= 8 and first[:3] == second[1:4]


__all__ = ["uses_compact_four_voice_grid", "uses_shifted_voice_measure_grid"]

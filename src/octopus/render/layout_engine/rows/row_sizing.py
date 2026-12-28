"""Pure source-row measurement and oversized-line splitting policies."""

from __future__ import annotations

from collections.abc import Sequence

from octopus.normalization.types import MusicEvent
from octopus.parser.ast import MusicTokenKind
from octopus.render.core.layout_widths import (
    BARLINE_EXTRA_GAP,
    MEASURE_GAP,
    _is_zero_space_barline,
    compute_event_width,
)

OVERSIZED_ROW_WIDTH_THRESHOLD = 2.5


def event_bounds(event: MusicEvent, x: float, previous_barline: bool) -> tuple[float, float]:
    """Return the drawn position and the next cursor, including both barline gaps."""
    spaced = event.kind == MusicTokenKind.BARLINE and not _is_zero_space_barline(event)
    if spaced:
        x += MEASURE_GAP if previous_barline else BARLINE_EXTRA_GAP
    return x, x + compute_event_width(event) + (MEASURE_GAP if spaced else 0)


def measure_width(events: Sequence[MusicEvent], previous_barline: bool) -> float:
    width = 0.0
    for event in events:
        _, width = event_bounds(event, width, previous_barline)
        previous_barline = event.kind == MusicTokenKind.BARLINE
    return width


def split_oversized_source_line(
    events: Sequence[MusicEvent], available_width: float,
) -> list[list[MusicEvent]]:
    if measure_width(events, False) <= available_width * OVERSIZED_ROW_WIDTH_THRESHOLD:
        return [list(events)]
    chunks: list[list[MusicEvent]] = []
    start, width = 0, 0.0
    for i, event in enumerate(events):
        previous_bar = i > start and events[i - 1].kind == MusicTokenKind.BARLINE
        _, width = event_bounds(event, width, previous_bar)
        if i > start and width > available_width:
            chunks.append(list(events[start:i]))
            start = i
            _, width = event_bounds(event, 0.0, False)
    if start < len(events):
        chunks.append(list(events[start:]))
    return chunks


__all__ = [
    "OVERSIZED_ROW_WIDTH_THRESHOLD",
    "event_bounds",
    "measure_width",
    "split_oversized_source_line",
]

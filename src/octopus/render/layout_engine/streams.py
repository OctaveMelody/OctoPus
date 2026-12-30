"""Meter and measure helpers used by hidden-stream normalization."""

from __future__ import annotations

from collections.abc import Sequence
from fractions import Fraction

from octopus.normalization.types import MusicEvent
from octopus.notation import meter_parts, meter_quarter_beats
from octopus.render.core.layout_types import LayoutEvent

from ...parser.ast import MusicTokenKind


def _visual_rows(events: Sequence[LayoutEvent]) -> dict[int, list[LayoutEvent]]:
    """Group wrapped rows in paint order, independently of source lines."""
    rows: dict[int, list[LayoutEvent]] = {}
    for item in events:
        rows.setdefault(item.line, []).append(item)
    return rows


def first_meter(time_sig: str) -> tuple[int, int] | None:
    """Parse the first ``numerator/denominator`` meter token."""

    try:
        meter = time_sig.split(maxsplit=1)[0]
        numerator_text, denominator_text = meter.split("/", maxsplit=1)
    except (IndexError, ValueError):
        return None
    return meter_parts(numerator_text, denominator_text)


def full_measure_beats(time_sig: str) -> Fraction | None:
    """One full measure's length in quarter-note beats, or None if unknown."""
    try:
        numerator_text, denominator_text = time_sig.split("/")
    except (ValueError, AttributeError):
        return None
    meter = meter_parts(numerator_text, denominator_text)
    if meter is None:
        return None
    return meter_quarter_beats(*meter)


def meter_beat_duration(time_sig: str) -> Fraction:
    """Compound eighth-note meters group by dotted quarters."""
    return Fraction(3, 2) if uses_compound_meter(time_sig) else Fraction(1)


dsb_stream_beat_unit = meter_beat_duration


def uses_compound_meter(time_sig: str) -> bool:
    """Return whether a time signature uses a compound eighth-note meter."""

    meter = first_meter(time_sig)
    if meter is None:
        return False
    numerator, denominator = meter
    return denominator == 8 and numerator > 3 and numerator % 3 == 0


def restored_meter_bar_index(row: Sequence[LayoutEvent], *, repeat: bool) -> int | None:
    """Find the exact unblocked 2/4 to 4/4 restoration bar, with optional repeat."""
    changes = [i for i, item in enumerate(row) if "'p:" in item.event.code]
    restoring_bar = "|z'p:4/4'" if repeat else "|'p:4/4'"
    if [row[i].event.code for i in changes] != ["|'p:2/4'", restoring_bar] or any(
        item.block for item in row
    ):
        return None
    return changes[-1]


def split_events_into_measures[T: (MusicEvent, LayoutEvent)](events: Sequence[T]) -> list[list[T]]:
    """Include each closing bar and keep a final incomplete measure."""
    measures: list[list[T]] = []
    start = 0
    for i, item in enumerate(events, 1):
        event = item.event if isinstance(item, LayoutEvent) else item
        if event.kind == MusicTokenKind.BARLINE:
            measures.append(list(events[start:i]))
            start = i
    if start < len(events):
        measures.append(list(events[start:]))
    return measures


__all__ = [
    "dsb_stream_beat_unit",
    "first_meter",
    "full_measure_beats",
    "restored_meter_bar_index",
    "split_events_into_measures",
    "uses_compound_meter",
]

"""Meter and measure helpers used by hidden-stream normalization."""

from __future__ import annotations

from collections.abc import Sequence
from fractions import Fraction

from octopus.normalization.types import MusicEvent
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
        numerator = int(numerator_text)
        denominator = int(denominator_text)
    except (IndexError, ValueError):
        return None
    return numerator, denominator


def full_measure_beats(time_sig: str) -> Fraction | None:
    """One full measure's length in quarter-note beats, or None if unknown."""
    try:
        numerator_s, denominator_s = time_sig.split("/")
        numerator, denominator = int(numerator_s), int(denominator_s)
    except (ValueError, AttributeError):
        return None
    if denominator == 0:
        return None
    return Fraction(numerator * 4, denominator)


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
    "split_events_into_measures",
    "uses_compound_meter",
]

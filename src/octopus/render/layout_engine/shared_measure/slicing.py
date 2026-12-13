"""Shared-measure discovery, slicing, and authority selection."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from fractions import Fraction
from itertools import pairwise

from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent
from ..hidden.hidden_streams import event_duration_fraction
from .models import MeasureSlice


def row_barline_indices(row: Sequence[LayoutEvent]) -> list[int]:
    return [index for index, item in enumerate(row) if item.event.kind == MusicTokenKind.BARLINE]


def measure_barline_indices(
    rows: Sequence[Sequence[LayoutEvent]],
) -> list[list[int]]:
    """Return each row's ordered barline positions."""
    return [row_barline_indices(row) for row in rows]


def measure_spans(bars: Sequence[int]) -> list[slice]:
    return [slice(start, end) for start, end in pairwise((0, *bars))]


def timed_intervals(
    row: Sequence[LayoutEvent], span: slice
) -> list[tuple[Fraction, Fraction, int]]:
    """Keep absolute row indices but count beats from this measure's first note."""
    onset = Fraction()
    intervals = []
    start = span.start + int(row[span.start].event.kind == MusicTokenKind.BARLINE)
    for index in range(start, span.stop):
        end = onset + event_duration_fraction(row[index].event)
        intervals.append((onset, end, index))
        onset = end
    return intervals


def iter_shared_measure_slices(
    bar_indices: Sequence[Sequence[int]],
    widths: Sequence[Sequence[float]],
) -> Iterator[list[MeasureSlice]]:
    """Yield per-measure row slices while advancing each row independently."""
    measure_starts = [0 for _row in bar_indices]
    for bar_ordinal in range(len(bar_indices[0])):
        slices: list[MeasureSlice] = []
        for voice_index, indices in enumerate(bar_indices):
            end = indices[bar_ordinal]
            start = measure_starts[voice_index]
            slices.append(MeasureSlice(start, end, tuple(widths[voice_index][start:end])))
            measure_starts[voice_index] = end
        yield slices


def select_target_measure_index(slices: Sequence[MeasureSlice]) -> int:
    """Select the row with the largest current width as the measure authority."""
    return max(range(len(slices)), key=lambda index: sum(slices[index].widths))


__all__ = [
    "iter_shared_measure_slices",
    "measure_barline_indices",
    "select_target_measure_index",
]

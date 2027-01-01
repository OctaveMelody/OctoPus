"""Shared-measure discovery, slicing, and authority selection."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from fractions import Fraction
from itertools import pairwise

from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent
from ..hidden.hidden_streams import event_duration_fraction


def row_barline_indices(row: Sequence[LayoutEvent]) -> list[int]:
    return [index for index, item in enumerate(row) if item.event.kind == MusicTokenKind.BARLINE]


def shared_bar_columns(rows: Sequence[Sequence[LayoutEvent]]) -> list[int] | None:
    """Distinguish matching rows without bars from incompatible slot grids."""
    grids = {(len(row), tuple(row_barline_indices(row))) for row in rows}
    return list(grids.pop()[1]) if len(grids) == 1 else None


def common_bar_count(rows: Sequence[Sequence[LayoutEvent]]) -> int:
    """Count completed measures only when every row has the same number."""
    counts = {len(row_barline_indices(row)) for row in rows}
    return counts.pop() if len(counts) == 1 else 0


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
    bar_indices: Sequence[Sequence[int]], *, strict: bool = True,
) -> Iterator[tuple[slice, ...]]:
    """Start at each preceding barline. Non-strict sharing leaves unmatched tails alone."""
    return zip(*(measure_spans(indices) for indices in bar_indices), strict=strict)


class SharedMeasures:
    """One width pass can share a prefix even when full-grid projection is unsafe."""

    def __init__(self, rows: Sequence[Sequence[LayoutEvent]]) -> None:
        self.bars = measure_barline_indices(rows)
        self.prefix = tuple(iter_shared_measure_slices(self.bars, strict=False))
        self.complete = self.prefix if len(set(map(len, self.bars))) == 1 else ()


def select_target_measure_index(
    slices: Sequence[slice], widths: Sequence[Sequence[float]]
) -> int:
    return max(range(len(slices)), key=lambda i: sum(widths[i][slices[i]]))


__all__ = [
    "iter_shared_measure_slices",
    "measure_barline_indices",
    "select_target_measure_index",
]

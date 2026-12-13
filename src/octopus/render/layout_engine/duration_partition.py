"""Exact duration-boundary mapping for shared layout measures."""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Sequence
from fractions import Fraction
from itertools import pairwise

from ...parser.ast import MusicTokenKind as Kind
from ..core.layout_types import LayoutEvent
from .grid.grids import measure_grid_from_durations
from .hidden.hidden_streams import event_duration_fraction
from .width_partition import partition_shared_measure_widths_by_partial_boundaries


def partition_shared_measure_widths_by_duration(
    target_widths: Sequence[float],
    current_widths: Sequence[float],
    target_items: Sequence[LayoutEvent],
    current_items: Sequence[LayoutEvent],
    *,
    allow_current_rests: bool = False,
    allow_partial_boundaries: bool = False,
    prefer_leading_deficit: bool = False,
    allow_shorter_current: bool = False,
) -> list[float] | None:
    """Map exact beat boundaries once, including omitted terminal intervals."""
    bar = bool(target_items and target_items[0].event.kind == Kind.BARLINE)
    if bar != bool(current_items and current_items[0].event.kind == Kind.BARLINE):
        return None
    prefix = list(target_widths[: int(bar)])
    target, current = target_items[int(bar) :], current_items[int(bar) :]
    widths, original = target_widths[int(bar) :], current_widths[int(bar) :]
    base = {Kind.NOTE, Kind.EXTENSION}
    allowed = base | {Kind.REST, Kind.HIDDEN_REST} if allow_current_rests else base
    if any(item.event.kind not in allowed for item in (*target, *current)):
        return None
    if not allow_partial_boundaries and len(target) < len(current) + 3:
        if (len(target), len(current)) != (6, 4):
            return None
        paired = (
            all(e.event.kind == Kind.NOTE for e in target)
            and tuple(e.event.kind for e in current) == (Kind.NOTE, Kind.EXTENSION) * 2
        )
        if not paired and not (
            all(e.event.kind in base for e in target)
            and all(event_duration_fraction(e.event) == 1 for e in current)
            and sum(event_duration_fraction(e.event) for e in target) == 4
        ):
            return None
    omitted = len(target) - len(widths)
    if omitted not in (0, 1) or len(current) - len(original) != omitted:
        return None

    def boundaries(items: Sequence[LayoutEvent]) -> tuple[Fraction, ...] | None:
        def duration(item: LayoutEvent) -> Fraction | None:
            if item.event.kind == Kind.EXTENSION:
                return Fraction(1)
            return event_duration_fraction(item.event) if item.event.duration is not None else None

        grid = measure_grid_from_durations(0, map(duration, items))
        return grid.boundaries if grid else None

    source, dest = boundaries(target), boundaries(current)
    if source is None or dest is None:
        return None
    if dest[-1] != source[-1]:
        if not allow_shorter_current or dest[-1] > source[-1]:
            return None
        mapped = [0]
        for onset in dest[1:]:
            index = bisect_left(source, onset, mapped[-1] + 1)
            mapped.append(min(index, len(source) - 1))
        mapped[-1] = len(source) - 1
    elif set(dest) <= set(source):
        indices = {beat: i for i, beat in enumerate(source)}
        mapped = [indices[beat] for beat in dest]
    elif allow_partial_boundaries:
        result = partition_shared_measure_widths_by_partial_boundaries(
            widths, original, source, dest, prefer_leading_deficit=prefer_leading_deficit
        )
        return None if result is None else prefix + result
    else:
        return None
    totals = [sum(widths[i:j]) for i, j in pairwise(mapped[: len(original) + 1])]
    if dest[-1] != source[-1] and not all(totals):
        return None
    return prefix + totals


__all__ = ["partition_shared_measure_widths_by_duration"]

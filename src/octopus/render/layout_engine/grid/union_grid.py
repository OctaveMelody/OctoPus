"""Projection of unequal row slots onto one exact duration-boundary union."""

from __future__ import annotations

from collections.abc import Sequence
from itertools import pairwise

from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent
from ..profiles import LegacyIntrinsicProfile
from ..shared_measure.slicing import measure_barline_indices, measure_spans, timed_intervals


def project_union_duration_grid(
    rows: Sequence[Sequence[LayoutEvent]],
    profiles: Sequence[LegacyIntrinsicProfile],
    widths: Sequence[tuple[float, ...]],
) -> list[tuple[float, ...]]:
    """Project unequal event slots onto the union of their duration boundaries."""
    spans = [measure_spans(bars) for bars in measure_barline_indices(rows)]
    if not spans or len({len(row) for row in spans}) != 1:
        return list(widths)

    def interval_width(profile: LegacyIntrinsicProfile, index: int) -> float:
        if index < len(profile.interval_widths):
            return profile.interval_widths[index]
        return profile.terminal_width

    projected = [list(items) for items in widths]
    for ordinal, measure in enumerate(zip(*spans, strict=True)):
        timed = [timed_intervals(row, span) for row, span in zip(rows, measure, strict=True)]
        events = [
            (start, end, interval_width(profiles[i], index))
            for i, voice in enumerate(timed)
            for start, end, index in voice
        ]
        if not events or any(end <= start for start, end, _ in events):
            return list(widths)
        beats = sorted({beat for start, end, _ in events for beat in (start, end)})
        positions = {beat: i for i, beat in enumerate(beats)}
        canonical = []
        for left, right in pairwise(beats):
            exact = [width for start, end, width in events if start == left and end == right]
            candidates = exact or [
                width for start, end, width in events if start <= left and right <= end
            ]
            if not candidates:
                return list(widths)
            canonical.append(max(candidates))
        for i, span in enumerate(measure):
            replacement = [
                sum(canonical[positions[start] : positions[end]]) for start, end, _ in timed[i]
            ]
            if rows[i][span.start].event.kind == MusicTokenKind.BARLINE:
                replacement.insert(
                    0,
                    max(interval_width(profiles[j], part.start) for j, part in enumerate(measure)),
                )
            if ordinal == len(spans[0]) - 1 and replacement:
                replacement.pop()
            if len(replacement) != min(span.stop, len(projected[i])) - span.start:
                return list(widths)
            projected[i][span] = replacement
    return [tuple(items) for items in projected]


__all__ = ["project_union_duration_grid"]

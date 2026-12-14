"""Shared columns for trailing and multi-block temporary voices."""

from __future__ import annotations

from itertools import pairwise

from ...core.layout_types import LayoutEvent
from .dsb_gap_reserves import _barline_event_indices
from .dsb_multiblock_widths import compute_dsb_multiblock_widths
from .dsb_trailing_widths import _model_segment, dsb_continuation_context
from .dsb_union_common import _DENOMINATOR_EXTRA, _TERMINAL_GAP


def compute_dsb_continuation_widths(
    rows: list[list[LayoutEvent]],
) -> tuple[list[tuple[float, ...]], float, bool] | None:
    context = dsb_continuation_context(rows)
    if context is not None:
        _, anchor_ordinal = context
        outcome = _compute_union_widths(
            rows,
            # The block zone is the segment after the anchor barline.
            block_zone=anchor_ordinal + 1,
        )
        if outcome is not None:
            widths, denominator = outcome
            return [tuple(widths) for widths in widths], denominator + _DENOMINATOR_EXTRA, False
    return compute_dsb_multiblock_widths(rows)


def _compute_union_widths(
    rows: list[list[LayoutEvent]],
    *,
    block_zone: int,
) -> tuple[list[list[float]], float] | None:
    """Build the union grid zone by zone and convert it to row widths."""
    segments = [
        [list(range(a + 1, b)) for a, b in pairwise([-1, *_barline_event_indices(row)])]
        for row in rows
    ]
    positions: list[list[float]] = [[] for _ in rows]
    spans: list[float] = []
    offset = 0.0
    for ordinal in range(len(segments[0])):
        assigned: dict[tuple[int, int], float] = {}
        zone = _model_segment(
            rows,
            segments,
            ordinal,
            is_first=ordinal == 0,
            is_dsb_zone=ordinal == block_zone,
            assigned=assigned,
        )
        if zone is None:
            return None
        last, gap = zone
        for voice, points in enumerate(positions):
            points.extend(assigned[voice, i] + offset + gap for i in segments[voice][ordinal])
            if ordinal + 1 < len(segments[0]):
                # Projection owns the final barline, so only include interior bars.
                points.append(offset + gap + last + _TERMINAL_GAP)
        spans.append(gap + last + _TERMINAL_GAP)
        offset += spans[-1]
    return [[b - a for a, b in pairwise(points)] for points in positions], sum(spans)


__all__ = [
    "compute_dsb_continuation_widths",
    "dsb_continuation_context",
]

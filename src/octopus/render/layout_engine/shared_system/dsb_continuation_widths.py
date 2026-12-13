"""Shared columns for trailing and multi-block temporary voices."""

from __future__ import annotations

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
    barline_count = len(_barline_event_indices(rows[0]))

    segments_by_row: list[list[list[int]]] = []
    for row in rows:
        bars = _barline_event_indices(row)
        segments: list[list[int]] = []
        start = 0
        for bar_index in bars:
            segments.append(list(range(start, bar_index)))
            start = bar_index + 1
        segments_by_row.append(segments)

    assigned: dict[tuple[int, int], float] = {}
    zones: list[tuple[float, float]] = []
    for ordinal in range(barline_count):
        outcome = _model_segment(
            rows,
            segments_by_row,
            ordinal,
            is_first=ordinal == 0,
            is_dsb_zone=ordinal == block_zone,
            assigned=assigned,
        )
        if outcome is None:
            return None
        zones.append(outcome)

    # The trailing grid shares the same leading gap across every row.
    total = sum(gap + last + _TERMINAL_GAP for last, gap in zones)
    widths_by_row: list[list[float]] = []
    for row_index, segments in enumerate(segments_by_row):
        widths: list[float] = []
        offset = 0.0
        previous_x: float | None = None
        for ordinal, (segment, (last_column, gap)) in enumerate(zip(segments, zones, strict=True)):
            for event_index in segment:
                x = assigned[(row_index, event_index)] + offset + gap
                if previous_x is not None:
                    widths.append(x - previous_x)
                previous_x = x
            if ordinal + 1 < barline_count:
                # The final barline is pinned separately during projection.
                assert previous_x is not None  # _zone_columns rejects empty segments.
                segment_end = offset + gap + last_column + _TERMINAL_GAP
                widths.append(segment_end - previous_x)
                previous_x = segment_end
            offset += gap + last_column + _TERMINAL_GAP
        widths_by_row.append(widths)
    return widths_by_row, total


__all__ = [
    "compute_dsb_continuation_widths",
    "dsb_continuation_context",
]

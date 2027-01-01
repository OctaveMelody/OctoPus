"""Sparse compound-measure onset alignment policies."""

from __future__ import annotations

from collections.abc import Sequence

from ...core.layout_types import LayoutEvent
from ...core.layout_widths import INTRINSIC_SHORT_STEP
from ..shared_measure.slicing import measure_barline_indices


def align_sparse_compound_measure_onsets(
    rows: Sequence[Sequence[LayoutEvent]],
    reconciled_widths: Sequence[Sequence[float]],
) -> list[tuple[float, ...]]:
    """Move a shared reserve from a sparse voice's barline to its first onset."""
    adjusted = [list(widths) for widths in reconciled_widths]
    bars = measure_barline_indices(rows)
    for v, row in enumerate(rows[1:], 1):
        widths = adjusted[v]
        for primary, bar in zip(bars[0][:-1], bars[v][:-1], strict=False):
            # A dotted event must have a following slot, even with consecutive barlines.
            first = row[bar + 1].event
            if (bar + 2 < len(row) and bar + 1 < len(widths)
                    and widths[bar] >= INTRINSIC_SHORT_STEP
                    and rows[0][primary + 1].event.duration_slashes
                    and first.duration_dots and not first.duration_slashes):
                widths[bar] -= INTRINSIC_SHORT_STEP
                widths[bar + 1] += INTRINSIC_SHORT_STEP
    return [tuple(widths) for widths in adjusted]


__all__ = ["align_sparse_compound_measure_onsets"]

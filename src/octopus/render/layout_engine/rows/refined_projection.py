"""Strict duration-refinement projection across shared measure rows."""

from __future__ import annotations

from collections.abc import Sequence

from ...core.layout_types import LayoutEvent
from ..duration_partition import (
    partition_shared_measure_widths_by_duration,
)
from ..profiles import LegacyIntrinsicProfile
from ..shared_measure.slicing import measure_barline_indices, measure_spans
from ..signatures import measure_duration_boundaries


def project_refined_shared_measure_widths(
    rows: Sequence[Sequence[LayoutEvent]],
    profiles: Sequence[LegacyIntrinsicProfile],
    reconciled_widths: Sequence[Sequence[float]],
) -> list[tuple[float, ...]]:
    """Use a coarser compatible row to project widths onto a strict refinement."""
    spans = [measure_spans(bars) for bars in measure_barline_indices(rows)]
    projected_widths = [tuple(widths) for widths in reconciled_widths]
    for current_index, current_row in enumerate(rows):
        candidates: list[tuple[int, tuple[float, ...]]] = []
        for authority_index, authority_row in enumerate(rows):
            if (
                authority_index == current_index
                or len(profiles[authority_index].interval_widths)
                >= len(profiles[current_index].interval_widths)
                or len(spans[authority_index]) != len(spans[current_index])
            ):
                continue
            projected: list[float] = []
            uses_strict_refinement = False
            for source, part in zip(spans[authority_index], spans[current_index], strict=True):
                authority_items = authority_row[source]
                current_items = current_row[part]
                authority_boundaries = measure_duration_boundaries(authority_items)
                current_boundaries = measure_duration_boundaries(current_items)
                if (
                    authority_boundaries is None
                    or current_boundaries is None
                    or authority_boundaries[-1] != current_boundaries[-1]
                    or not set(authority_boundaries) <= set(current_boundaries)
                ):
                    break
                uses_strict_refinement |= set(authority_boundaries) < set(current_boundaries)
                replacement = partition_shared_measure_widths_by_duration(
                    list(reconciled_widths[authority_index][source]),
                    list(profiles[current_index].interval_widths[part]),
                    authority_items,
                    current_items,
                    allow_current_rests=True,
                    allow_partial_boundaries=True,
                )
                if replacement is None:
                    break
                projected.extend(replacement)
            else:
                if uses_strict_refinement:
                    candidates.append((len(authority_row), tuple(projected)))
        if candidates:
            projected_widths[current_index] = max(candidates, key=lambda item: item[0])[1]
    return projected_widths


__all__ = ["project_refined_shared_measure_widths"]

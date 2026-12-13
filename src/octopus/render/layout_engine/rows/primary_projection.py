"""Primary-profile width projection across parallel layout rows."""

from __future__ import annotations

from collections.abc import Sequence

from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent
from ..duration_partition import (
    partition_shared_measure_widths_by_duration,
)
from ..profiles import LegacyIntrinsicProfile
from ..shared_measure.slicing import measure_barline_indices, measure_spans


def project_primary_profile_widths(
    rows: Sequence[Sequence[LayoutEvent]],
    profiles: Sequence[LegacyIntrinsicProfile],
) -> list[tuple[float, ...]] | None:
    """Project the primary row's measure widths onto secondary voice profiles."""
    spans = [measure_spans(bars) for bars in measure_barline_indices(rows)]
    if not spans or len({len(row) for row in spans}) != 1:
        return None

    authority_row = rows[0]
    authority_widths = profiles[0].interval_widths
    result = [authority_widths]
    for voice_index, row in enumerate(rows[1:], start=1):
        projected = list(profiles[voice_index].interval_widths)
        for source, part in zip(spans[0], spans[voice_index], strict=True):
            authority_measure_widths = list(authority_widths[source])
            current_measure_widths = projected[part]
            current_measure = row[part]
            replacement = (
                authority_measure_widths
                if (
                    current_measure
                    and current_measure[-1].event.kind == MusicTokenKind.HIDDEN_REST
                    and len(authority_measure_widths) == len(current_measure_widths)
                )
                else partition_shared_measure_widths_by_duration(
                    authority_measure_widths,
                    current_measure_widths,
                    authority_row[source],
                    current_measure,
                    allow_current_rests=True,
                    allow_partial_boundaries=True,
                )
            )
            if replacement is None:
                return None
            projected[part] = replacement
        result.append(tuple(projected))
    return result


__all__ = ["project_primary_profile_widths"]

"""Ordered terminal-reserve and continuation-boundary policies."""

from __future__ import annotations

from dataclasses import replace

from ...core.layout_types import LayoutEvent
from ..grid.grid_policies import uses_parallel_second_ending_continuation_grid
from ..profiles import LegacyIntrinsicProfile
from ..reserves.interval_reserves import (
    allocate_continuation_boundary_reserve,
)
from ..rows.refined_projection import project_refined_shared_measure_widths
from .accidental_alignment import restore_open_ending_accidental_onset_reserve
from .parallel_refrain import apply_parallel_refrain_reserves


def apply_terminal_reserve_policies(
    rows: list[list[LayoutEvent]],
    profiles: list[LegacyIntrinsicProfile],
    raw_profiles: list[LegacyIntrinsicProfile],
    reconciled_widths: list[tuple[float, ...]],
    *,
    visible_lyric_profile_indices: list[int],
    uses_merged_four_row_grid: bool,
    uses_compact_four_voice_grid: bool,
) -> tuple[list[LegacyIntrinsicProfile], list[tuple[float, ...]]]:
    """Apply row-local transfers before refinement and second-ending alignment."""
    widths = list(reconciled_widths)
    profiles = list(profiles)
    if uses_merged_four_row_grid and not uses_compact_four_voice_grid:
        widths = project_refined_shared_measure_widths(rows, profiles, widths)
    if uses_parallel_second_ending_continuation_grid(rows, visible_lyric_profile_indices):
        boundary = next(
            i for row in rows for i, item in enumerate(row[:-1]) if "&dsb_a" in item.event.code
        )
        source, owner = widths[0], raw_profiles[0]
        for i, profile in enumerate(profiles):
            continuation = allocate_continuation_boundary_reserve(
                source, boundary_index=boundary, terminal_reserve=profile.terminal_width
            )
            widths[i] = continuation.interval_widths
            profiles[i] = replace(
                profile,
                terminal_width=continuation.terminal_reserve,
                final_bar_width=owner.final_bar_width,
                denominator_adjustment=owner.denominator_adjustment,
            )
    widths = restore_open_ending_accidental_onset_reserve(rows, widths)
    return profiles, apply_parallel_refrain_reserves(rows, widths)


__all__ = ["apply_terminal_reserve_policies"]

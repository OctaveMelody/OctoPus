"""Ordered terminal-reserve and continuation-boundary policies."""

from __future__ import annotations

from dataclasses import replace
from fractions import Fraction

from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent
from ..grid.authority_grids import uses_shared_dotted_generated_terminal_grid
from ..grid.grid_policies import uses_parallel_second_ending_continuation_grid
from ..profiles import LegacyIntrinsicProfile
from ..reserves.interval_reserves import (
    DottedOnsetReserveAllocation,
    allocate_continuation_boundary_reserve,
    allocate_dotted_onset_reserves,
    allocate_terminal_cadence_reserve,
    transfer_interval_reserve_to_terminal,
)
from ..rows.refined_projection import project_refined_shared_measure_widths
from ..rows.row_signatures import row_event_onsets
from ..shared_measure.slicing import row_barline_indices
from .accidental_alignment import restore_open_ending_accidental_onset_reserve
from .parallel_refrain import apply_parallel_refrain_reserves


def _dotted_reserves(
    row: list[LayoutEvent], widths: tuple[float, ...], terminal: float
) -> DottedOnsetReserveAllocation:
    # Use the first event at each onset, even at a repeated barline onset.
    onsets = row_event_onsets(row)[:-1]
    first = onsets.index(Fraction(5, 2))
    boundary = onsets.index(Fraction(23, 4))
    last = onsets.index(Fraction(7))
    opening, closing = row[first].event, row[last].event
    short_open = opening.duration_slashes == 1 and "(" in opening.code
    short_close = (
        closing.kind in {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE}
        and closing.duration_slashes == 1 and "(" in closing.code
    )
    dotted = bool(row[boundary].event.duration_dots)
    return allocate_dotted_onset_reserves(
        widths,
        retained_width_by_index={
            0: 25.2,
            first: 18.0 if short_open else 45.0,
            last: 27.0 if short_close else 18.0,
            boundary + int(dotted): 18.0,
        },
        added_width_by_index={boundary: 9.0} if dotted else {},
        terminal_reserve=terminal,
        terminal_increase=9.0,
    )


def apply_terminal_reserve_policies(
    rows: list[list[LayoutEvent]],
    profiles: list[LegacyIntrinsicProfile],
    raw_profiles: list[LegacyIntrinsicProfile],
    reconciled_widths: list[tuple[float, ...]],
    *,
    visible_lyric_profile_indices: list[int],
    uses_two_authority_dotted_grid: bool,
    uses_one_authority_terminal_grid: bool,
    uses_merged_four_row_grid: bool,
    uses_compact_four_voice_grid: bool,
) -> tuple[list[LegacyIntrinsicProfile], list[tuple[float, ...]]]:
    """Apply row-local transfers before refinement and second-ending alignment."""
    shared = uses_shared_dotted_generated_terminal_grid(rows, visible_lyric_profile_indices)
    widths = list(reconciled_widths)
    profiles = list(profiles)
    if shared or uses_two_authority_dotted_grid or uses_one_authority_terminal_grid:
        for i, (row, profile) in enumerate(zip(rows, profiles, strict=True)):
            terminal = profile.terminal_width
            if shared:
                transfer = transfer_interval_reserve_to_terminal(
                    widths[i], interval_index=row_barline_indices(rows[0])[1] + 1,
                    terminal_reserve=terminal, transfer_width=9.0,
                )
                widths[i], terminal = transfer.interval_widths, transfer.terminal_reserve
            if uses_two_authority_dotted_grid:
                allocation = _dotted_reserves(row, widths[i], terminal)
                widths[i], terminal = allocation.interval_widths, allocation.terminal_reserve
            if uses_one_authority_terminal_grid:
                start = row_barline_indices(row[:-1])[-1] + 1
                dotted = any(item.event.duration_dots for item in row[start:-1])
                cadence = allocate_terminal_cadence_reserve(
                    widths[i], interval_index=len(widths[i]) - 1, terminal_reserve=terminal,
                    interval_increase=16.2 if dotted else 12.6,
                    terminal_release=7.2 if dotted else 3.6,
                )
                widths[i], terminal = cadence.interval_widths, cadence.terminal_reserve
            profiles[i] = replace(profile, terminal_width=terminal)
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

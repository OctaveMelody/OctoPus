"""Shared lyric-authority classification and base width reconciliation."""

from __future__ import annotations

from dataclasses import dataclass, replace

from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent, PageMetrics
from ..grid.shared_grid_policies import (
    uses_four_beat_refinement_grid,
    uses_primary_modified_ending_grid,
    uses_primary_parallel_voice_denominator_grid,
    uses_primary_spanning_hook_grid,
)
from ..grid.union_grid import project_union_duration_grid
from ..profile_widths import (
    merge_shared_onset_reserves,
    reconcile_parallel_repeat_ending_widths,
    transfer_non_partitioned_terminal_reserves,
)
from ..profiles import LegacyIntrinsicProfile
from ..rows.row_signatures import (
    shared_measure_durations_match,
    shared_row_rhythm_signature,
)
from ..rows.sparse_projection import (
    project_sparse_hidden_measure_widths,
)
from ..shared_measure.reconciliation import reconcile_shared_measure_widths
from ..shared_measure.slicing import row_barline_indices
from ..streams import uses_compound_meter
from .models import LyricTextByVoice, SharedSystemClassification
from .profile_building import SharedRawProfiles


@dataclass(frozen=True)
class SharedAuthorityState:
    profiles: list[LegacyIntrinsicProfile]
    reconciled_widths: list[tuple[float, ...]]
    visible_indices: list[int]
    uses_primary_ascii_dual_verse_dsb_grid: bool
    uses_primary_lyric_parallel_grid: bool
    uses_primary_modified_ending_grid: bool
    uses_primary_parallel_voice_denominator: bool
    uses_four_beat_refinement_grid: bool


def build_shared_authority_state(
    rows: list[list[LayoutEvent]],
    profiles: list[LegacyIntrinsicProfile],
    *,
    metrics: PageMetrics,
    left: float,
    lyric_text_by_voice: LyricTextByVoice,
    primary_system_verse_count: int,
    raw: SharedRawProfiles,
    classification: SharedSystemClassification,
    preserve_compound_dual_verse_terminal_reserve: bool,
) -> SharedAuthorityState:
    """Select the rows that determine shared widths after direct projection declines.

    Combine onset reserves for matching voices, reconcile measures and handle
    sparse rows before choosing the projection denominator.
    """
    visible_indices = [
        index
        for index, row in enumerate(rows)
        if any(
            text
            for item in row
            for text in lyric_text_by_voice.get(row[0].voice, {}).get(
                (item.event.span.start.line, item.event.index), ()
            )
        )
    ]
    uses_ascii_dsb = (
        visible_indices == [0]
        and primary_system_verse_count >= 2
        and any("&dsb_a" in item.event.code for row in rows for item in row)
        and any(
            len(texts) >= 2 and any(texts[:-1]) and not texts[-1]
            for texts in lyric_text_by_voice.get(rows[0][0].voice, {}).values()
        )
        and all(
            character.isascii() or character.isspace()
            for lyric_text in lyric_text_by_voice.values()
            for texts in lyric_text.values()
            for text in texts
            for character in text
        )
    )
    uses_primary_parallel = (
        visible_indices == [0]
        and len(rows) >= 2
        and len({shared_row_rhythm_signature(row) for row in rows}) == 1
        and (
            uses_compound_meter(metrics.time_sig)
            or uses_ascii_dsb
            or any(
                "(" in item.event.code
                and ")" in row[index + 1].event.code
                and text.startswith("　")
                for row in rows
                for index, item in enumerate(row[:-1])
                for text in lyric_text_by_voice.get(row[0].voice, {}).get(
                    (item.event.span.start.line, item.event.index), ()
                )
            )
        )
    )
    uses_multi_lyric_three = (
        len(rows) == 3
        and len(visible_indices) >= 2
        and shared_measure_durations_match(rows)
    )
    uses_shifted_onset = (
        len(rows) == 2
        and left == 125.0
        and visible_indices == [0, 1]
        and shared_measure_durations_match(rows)
        and row_barline_indices(rows[0]) != row_barline_indices(rows[1])
    )
    uses_modified = uses_primary_modified_ending_grid(rows, visible_indices)
    uses_spanning = uses_primary_spanning_hook_grid(rows, visible_indices)
    uses_primary_denominator = uses_primary_parallel_voice_denominator_grid(
        rows, visible_indices
    )
    uses_four_beat = uses_four_beat_refinement_grid(rows)
    if uses_spanning:
        primary_widths = list(profiles[0].interval_widths)
        final_bar_index = max(
            (
                index
                for index, item in enumerate(rows[0][:-1])
                if item.event.kind == MusicTokenKind.BARLINE
            ),
            default=0,
        )
        if primary_widths:
            primary_widths[min(final_bar_index, len(primary_widths) - 1)] += 9.0
        profiles[0] = replace(profiles[0], interval_widths=tuple(primary_widths))
    if uses_multi_lyric_three:
        profiles = merge_shared_onset_reserves(rows, profiles)
    elif uses_shifted_onset:
        profiles = merge_shared_onset_reserves(rows, profiles, matching_durations_only=True)
    # A single bar has no inter-bar slot. Keep the original interval count
    # for the duration union, even when a dotted pair spans several notes.
    single_bar_union = (
        classification.uses_unequal_slot_duration_grid and len(row_barline_indices(rows[0])) == 1
    )
    reconciled = (
        [profile.interval_widths for profile in profiles]
        if single_bar_union
        else reconcile_shared_measure_widths(
            rows,
            profiles,
            punctuation_indices_by_row=list(raw.punctuation_indices_by_row),
            terminal_punctuation_by_row=list(raw.terminal_punctuation_by_row),
            skip_indices_by_row=list(raw.skip_indices_by_row),
            skip_connector_indices_by_row=list(raw.skip_connector_indices_by_row),
            uses_shifted_voice_grid=raw.policy.uses_shifted_voice_grid,
            uses_compact_four_voice_grid=raw.policy.uses_compact_four_voice_grid,
            uses_primary_spanning_hook_grid=uses_spanning,
            uses_primary_parallel_voice_denominator=uses_primary_denominator,
            allows_partial_boundaries=uses_multi_lyric_three or uses_modified or uses_spanning,
            allows_shorter_measure_projection=len(rows) == 3 and left == 105.0,
        )
    )

    if not preserve_compound_dual_verse_terminal_reserve:
        profiles, reconciled = transfer_non_partitioned_terminal_reserves(
            rows, profiles, reconciled
        )
    reconciled = project_sparse_hidden_measure_widths(rows, reconciled)
    if classification.uses_unequal_slot_duration_grid:
        reconciled = project_union_duration_grid(rows, profiles, reconciled)
    reconciled = reconcile_parallel_repeat_ending_widths(
        rows, reconciled, visible_lyric_profile_indices=visible_indices
    )
    return SharedAuthorityState(
        profiles=profiles,
        reconciled_widths=reconciled,
        visible_indices=visible_indices,
        uses_primary_ascii_dual_verse_dsb_grid=uses_ascii_dsb,
        uses_primary_lyric_parallel_grid=uses_primary_parallel,
        uses_primary_modified_ending_grid=uses_modified,
        uses_primary_parallel_voice_denominator=uses_primary_denominator,
        uses_four_beat_refinement_grid=uses_four_beat,
    )


__all__ = ["SharedAuthorityState", "build_shared_authority_state"]

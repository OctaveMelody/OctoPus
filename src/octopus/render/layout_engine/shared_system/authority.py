"""Resolve profile widths for shared rows after direct projection declines."""

from __future__ import annotations

from dataclasses import replace

from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent, PageMetrics
from ..grid.grid_policies import uses_parallel_second_ending_continuation_grid
from ..grid.union_grid import project_union_duration_grid
from ..intrinsic.builder import build_legacy_intrinsic_profile
from ..intrinsic.widths import _inside_dsb_block
from ..profile_widths import (
    merge_shared_onset_reserves,
    reconcile_parallel_repeat_ending_widths,
    share_matching_measure_profile_widths,
    transfer_non_partitioned_terminal_reserves,
)
from ..profiles import LegacyIntrinsicProfile
from ..reserves.interval_reserves import allocate_continuation_boundary_reserve
from ..rows.refined_projection import project_refined_shared_measure_widths
from ..rows.sparse_onsets import align_sparse_compound_measure_onsets
from ..rows.sparse_projection import project_sparse_hidden_measure_widths
from ..shared_measure.reconciliation import reconcile_shared_measure_widths
from ..shared_measure.slicing import row_barline_indices
from ..streams import uses_compound_meter
from .models import LyricTextByVoice, SharedSystemAdmission, SharedSystemClassification
from .profile_building import SharedRawProfiles


def resolve_profile_widths(
    rows: list[list[LayoutEvent]],
    raw: SharedRawProfiles,
    admission: SharedSystemAdmission,
    classification: SharedSystemClassification,
    metrics: PageMetrics,
    left: float,
    primary_system_verse_count: int,
) -> tuple[list[LegacyIntrinsicProfile], list[tuple[float, ...]], bool]:
    """Harmonize first, then resolve row authority before terminal and DSB transfers."""
    profiles, reconciled = _initial_widths(rows, raw, admission, classification, metrics, left)
    lyric_text_by_voice = admission.lyric_text_by_voice
    visible_indices = raw.visible_indices
    uses_ascii_dsb = (
        visible_indices == (0,)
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
        visible_indices == (0,)
        and len(rows) >= 2
        and classification.same_rhythm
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
    # Only one source supplies shared steps. Terminal sharing leaves raw row widths intact.
    selected = None
    if uses_ascii_dsb:
        selected = raw.profiles[0]
    elif (index := classification.ascii_row) is not None:
        selected = (
            _bilingual_profile(rows[index], lyric_text_by_voice, metrics, left)
            if len(rows) == 2 else replace(raw.profiles[index], terminal_width=18.0)
        )
    if selected is not None:
        reconciled = [selected.interval_widths] * len(rows)
        profiles = _share_terminal(profiles, selected)
    elif uses_primary_parallel:
        reconciled = [profiles[0].interval_widths] * len(rows)
    elif classification.uses_primary_compound_beat_grid and (
        rows[0][0].event.kind == MusicTokenKind.HIDDEN_REST
    ):
        reconciled = align_sparse_compound_measure_onsets(rows, reconciled)
    widths, profiles = _apply_dsb_ghost_substep_reserves(rows, profiles, reconciled)
    if admission.uses_merged_four_row_grid and not raw.policy.uses_compact_four_voice_grid:
        widths = project_refined_shared_measure_widths(rows, profiles, widths)
    if uses_parallel_second_ending_continuation_grid(rows, visible_indices):
        boundary = next(
            i for row in rows for i, item in enumerate(row[:-1]) if "&dsb_a" in item.event.code
        )
        source, owner = widths[0], raw.profiles[0]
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
    return profiles, widths, uses_primary_parallel


def _initial_widths(
    rows: list[list[LayoutEvent]], raw: SharedRawProfiles, admission: SharedSystemAdmission,
    classification: SharedSystemClassification, metrics: PageMetrics, left: float,
) -> tuple[list[LegacyIntrinsicProfile], list[tuple[float, ...]]]:
    """Merge onset reserves and project sparse measures before choosing lyric authority."""
    visible_indices = raw.visible_indices
    profiles = list(raw.profiles)
    if admission.mixed_origin_four_voice_grid:
        mixed = next(i for i, row in enumerate(rows) if row[0].x != left)
        compact = build_legacy_intrinsic_profile(
            rows[mixed], metrics=metrics, left=left, lyric_text_by_event={}
        )
        intervals = list(compact.interval_widths)
        reserve = sum(profiles[mixed].interval_widths) - sum(intervals)
        if intervals and reserve > 0:
            intervals[-1] += reserve
        profiles[mixed] = replace(compact, interval_widths=tuple(intervals))
        shared = share_matching_measure_profile_widths(rows, profiles)
        shared[mixed] = profiles[mixed]
        profiles = shared
    else:
        profiles = share_matching_measure_profile_widths(rows, profiles)
    multi_lyric_trio = (
        len(rows) == 3 and len(visible_indices) >= 2 and classification.durations_match
    )
    uses_shifted_onset = (
        len(rows) == 2 and left == 125.0 and visible_indices == (0, 1)
        and classification.durations_match
        and row_barline_indices(rows[0]) != row_barline_indices(rows[1])
    )
    if multi_lyric_trio or uses_shifted_onset:
        profiles = merge_shared_onset_reserves(
            rows, profiles, matching_durations_only=uses_shifted_onset
        )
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
            allows_partial_boundaries=multi_lyric_trio,
            allows_shorter_measure_projection=len(rows) == 3 and left == 105.0,
        )
    )

    profiles, reconciled = transfer_non_partitioned_terminal_reserves(rows, profiles, reconciled)
    reconciled = project_sparse_hidden_measure_widths(rows, reconciled)
    if classification.uses_unequal_slot_duration_grid:
        reconciled = project_union_duration_grid(rows, profiles, reconciled)
    reconciled = reconcile_parallel_repeat_ending_widths(
        rows, reconciled, visible_lyric_profile_indices=visible_indices
    )
    return profiles, reconciled


def _bilingual_profile(
    row: list[LayoutEvent], lyrics: LyricTextByVoice, metrics: PageMetrics, left: float
) -> LegacyIntrinsicProfile:
    def profile(compact: bool) -> LegacyIntrinsicProfile:
        return build_legacy_intrinsic_profile(
            row, metrics=metrics, left=left, lyric_text_by_event=dict(lyrics.get(row[0].voice, {})),
            compact_latin_bilingual=compact,
        )

    compact, full = profile(True), profile(False)
    widths = list(compact.interval_widths)
    first_bar = row_barline_indices(row)[0]
    for i, item in enumerate(row[:len(widths)]):
        if i + 1 == first_bar:
            widths[i] = max(widths[i], full.interval_widths[i])
        if "&dsb_a" in item.event.code:
            widths[i] += 14.4
    adjustment = compact.denominator_adjustment
    if (
        len(row) >= 3 and row[-2].event.kind == MusicTokenKind.HIDDEN_REST
        and row[-2].event.index < 0 and row[-1].block == "dsb-tail"
    ):
        widths[-1] = min(widths[-1], 18.0)
        adjustment -= compact.terminal_width
    return replace(compact, interval_widths=tuple(widths), denominator_adjustment=adjustment)


def _share_terminal(
    profiles: list[LegacyIntrinsicProfile], source: LegacyIntrinsicProfile
) -> list[LegacyIntrinsicProfile]:
    """Share terminal geometry without replacing individual raw widths."""
    return [
        replace(
            profile,
            terminal_width=source.terminal_width,
            final_bar_width=source.final_bar_width,
            denominator_adjustment=source.denominator_adjustment,
        )
        for profile in profiles
    ]


def _apply_dsb_ghost_substep_reserves(
    rows: list[list[LayoutEvent]],
    profiles: list[LegacyIntrinsicProfile],
    reconciled_widths: list[tuple[float, ...]],
) -> tuple[list[tuple[float, ...]], list[LegacyIntrinsicProfile]]:
    """Cap the DSB ghost step at 18 and carry its excess to preserve scale."""
    for row_index, row in enumerate(rows):
        widths = list(reconciled_widths[row_index])
        carry = 0.0
        for index in range(min(len(widths), len(row) - 2)):
            next_item = row[index + 1]
            if (
                next_item.event.kind == MusicTokenKind.HIDDEN_REST
                and next_item.event.index < 0
                and _inside_dsb_block(row, index + 1)
            ):
                delta = widths[index] - 18.0
                if delta > 0.0:
                    widths[index] = 18.0
                    carry += delta
        if carry > 0.0:
            reconciled_widths[row_index] = tuple(widths)
            profiles[row_index] = replace(
                profiles[row_index],
                denominator_adjustment=profiles[row_index].denominator_adjustment + carry,
            )
    return reconciled_widths, profiles

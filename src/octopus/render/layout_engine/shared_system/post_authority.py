"""Post-authority reserve sharing before terminal reconciliation."""

from __future__ import annotations

from dataclasses import replace

from octopus.render.layout_engine.grid.shared_grid_policies import (
    uses_two_voice_four_measure_compound_event_swap_grid,
)
from octopus.render.layout_engine.rows.sparse_onsets import (
    align_sparse_compound_measure_onsets as _align_sparse_compound_measure_onsets,
)

from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent, PageMetrics
from ..intrinsic.builder import (
    build_legacy_intrinsic_profile as _legacy_intrinsic_profile,
)
from ..intrinsic.widths import _inside_dsb_block
from ..profiles import LegacyIntrinsicProfile
from ..shared_measure.slicing import row_barline_indices
from .authority import SharedAuthorityState
from .models import LyricTextByVoice, SharedSystemClassification
from .profile_building import SharedRawProfiles


def apply_post_authority_reserves(
    rows: list[list[LayoutEvent]],
    profiles: list[LegacyIntrinsicProfile],
    raw: SharedRawProfiles,
    reconciled_widths: list[tuple[float, ...]],
    *,
    metrics: PageMetrics,
    left: float,
    lyric_text_by_voice: LyricTextByVoice,
    classification: SharedSystemClassification,
    authority: SharedAuthorityState,
) -> tuple[list[LegacyIntrinsicProfile], list[tuple[float, ...]]]:
    visible_lyric_rows = list(classification.visible_lyric_rows)
    raw_profiles = list(raw.profiles)
    if (
        classification.uses_primary_compound_beat_grid
        and not uses_two_voice_four_measure_compound_event_swap_grid(rows, visible_lyric_rows)
    ):
        reconciled_widths = _align_sparse_compound_measure_onsets(
            rows,
            reconciled_widths,
        )
    if authority.uses_primary_lyric_parallel_grid:
        reconciled_widths = [profiles[0].interval_widths for _row in rows]
    if classification.uses_two_voice_dual_verse_ascii_grid:
        authority_index = classification.dual_verse_ascii_authority_indices[0]
        authority_row = rows[authority_index]
        authority_lyrics = dict(lyric_text_by_voice.get(authority_row[0].voice, {}))

        def ascii_profile(compact: bool) -> LegacyIntrinsicProfile:
            return _legacy_intrinsic_profile(
                authority_row,
                metrics=metrics,
                left=left,
                lyric_text_by_event=authority_lyrics,
                compact_latin_bilingual=compact,
            )

        compact_profile = ascii_profile(True)
        full_profile = ascii_profile(False)
        authority_widths = list(compact_profile.interval_widths)
        first_bar_index = row_barline_indices(authority_row)[0]
        for index, item in enumerate(authority_row[: len(authority_widths)]):
            if index + 1 == first_bar_index:
                authority_widths[index] = max(
                    authority_widths[index],
                    full_profile.interval_widths[index],
                )
            if "&dsb_a" in item.event.code:
                authority_widths[index] += 14.4
        denominator_adjustment = compact_profile.denominator_adjustment
        if (
            len(authority_row) >= 3
            and authority_row[-2].event.kind == MusicTokenKind.HIDDEN_REST
            and authority_row[-2].event.index < 0
            and authority_row[-1].block == "dsb-tail"
        ):
            authority_widths[-1] = min(authority_widths[-1], 18.0)
            denominator_adjustment -= compact_profile.terminal_width
        reconciled_widths = [tuple(authority_widths)] * len(rows)
        profiles = _share_terminal(
            profiles, replace(compact_profile, denominator_adjustment=denominator_adjustment)
        )
    if classification.uses_multi_voice_ascii_mixed_rhythm_grid:
        source = raw_profiles[classification.multi_voice_ascii_authority_indices[0]]
        reconciled_widths = [source.interval_widths] * len(rows)
        profiles = _share_terminal(profiles, replace(source, terminal_width=18.0))
    if authority.uses_primary_ascii_dual_verse_dsb_grid:
        reconciled_widths = [raw_profiles[0].interval_widths] * len(rows)
        profiles = _share_terminal(profiles, raw_profiles[0])
    reconciled_widths, profiles = _apply_dsb_ghost_substep_reserves(
        rows,
        profiles,
        reconciled_widths,
    )
    return profiles, reconciled_widths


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
    """Cap the DSB ghost step at 18 and carry its excess to preserve scale (Hulunbuir p3)."""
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

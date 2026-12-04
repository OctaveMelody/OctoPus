"""Pure shared-row grid admission policies."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from octopus.render.core.layout_types import LayoutEvent

from .shared_grid_rules import (
    shared_grid_rule_matches,
    synthetic_hidden_rest_pre_barline_release_index,
)


def _compound_flags(
    uses_primary_lyric_parallel_grid: bool,
    uses_compound_aligned_two_voice_lyric_grid: bool,
) -> tuple[str, ...]:
    flags: list[str] = []
    if uses_primary_lyric_parallel_grid:
        flags.append("primary_lyric_parallel")
    if uses_compound_aligned_two_voice_lyric_grid:
        flags.append("compound_aligned_two_voice_lyric")
    return tuple(flags)


def uses_primary_modified_ending_grid(
    rows: Sequence[Sequence[LayoutEvent]],
    visible_lyric_profile_indices: Sequence[int],
) -> bool:
    """Extension terminal over a modifier-role ending note in the secondary row."""
    return shared_grid_rule_matches(
        "primary_modified_ending",
        rows,
        visible_lyric_profile_indices=visible_lyric_profile_indices,
    )



def uses_four_beat_refinement_grid(rows: Sequence[Sequence[LayoutEvent]]) -> bool:
    """Six-event quarter run measured against a four-quarter sibling measure."""
    return shared_grid_rule_matches("four_beat_refinement", [row for row in rows])



def uses_dominant_primary_lyric_grid(
    rows: Sequence[Sequence[LayoutEvent]],
    visible_lyric_profile_indices: Sequence[int],
    lyric_text_by_voice: Mapping[int, Mapping[tuple[int, int], Sequence[str]]],
) -> bool:
    """Primary-verse-dominant or lyricless-coarse-secondary aligned pair."""
    return shared_grid_rule_matches(
        "dominant_primary_lyric",
        rows,
        lyric_text_by_voice=lyric_text_by_voice,
        visible_lyric_profile_indices=visible_lyric_profile_indices,
    )



def uses_primary_parallel_voice_denominator_grid(
    rows: Sequence[Sequence[LayoutEvent]],
    visible_lyric_profile_indices: Sequence[int],
) -> bool:
    """Four-row group where the primary row's denominator owns the grid."""
    return shared_grid_rule_matches(
        "primary_parallel_voice_denominator",
        rows,
        visible_lyric_profile_indices=visible_lyric_profile_indices,
    )


def uses_primary_spanning_hook_grid(
    rows: Sequence[Sequence[LayoutEvent]],
    visible_lyric_profile_indices: Sequence[int],
) -> bool:
    """ykh/zkh primary hook over an all-rest secondary final measure."""
    return shared_grid_rule_matches(
        "primary_spanning_hook",
        rows,
        visible_lyric_profile_indices=visible_lyric_profile_indices,
    )



def uses_widest_compound_lyric_denominator(
    rows: Sequence[Sequence[LayoutEvent]],
    profile_denominators: Sequence[float],
    *,
    uses_primary_lyric_parallel_grid: bool,
    uses_compound_aligned_two_voice_lyric_grid: bool,
) -> bool:
    """Aligned compound lyric pair that owns the widest profile denominator."""
    return shared_grid_rule_matches(
        "widest_compound_lyric_denominator",
        rows,
        profile_denominators=profile_denominators,
        flags=_compound_flags(
            uses_primary_lyric_parallel_grid, uses_compound_aligned_two_voice_lyric_grid
        ),
    )



def uses_compound_tied_grace_beat_expiry(
    rows: Sequence[Sequence[LayoutEvent]],
    *,
    uses_primary_lyric_parallel_grid: bool,
    uses_compound_aligned_two_voice_lyric_grid: bool,
) -> bool:
    """Tied grace reserves expire at the next compound beat, not the barline."""
    return shared_grid_rule_matches(
        "compound_tied_grace_beat_expiry",
        rows,
        flags=_compound_flags(
            uses_primary_lyric_parallel_grid, uses_compound_aligned_two_voice_lyric_grid
        ),
    )



def uses_compound_dual_verse_lyric_profile_grid(
    rows: Sequence[Sequence[LayoutEvent]],
    visible_lyric_rows: Sequence[bool],
    *,
    uses_primary_dual_verse_compound_grid: bool,
    grid_lyric_text_by_voice: Mapping[int, Mapping[tuple[int, int], Sequence[str]]],
) -> bool:
    """Admitted rhythm-aligned compound pair whose complete lyric map owns widths."""
    return shared_grid_rule_matches(
        "compound_dual_verse_lyric_profile",
        rows,
        grid_lyric_text_by_voice=grid_lyric_text_by_voice,
        visible_lyric_rows=visible_lyric_rows,
        flags=("primary_dual_verse_compound",) if uses_primary_dual_verse_compound_grid else (),
    )



def uses_compound_dual_verse_terminal_reserve_grid(
    rows: Sequence[Sequence[LayoutEvent]],
    *,
    uses_compound_dual_verse_lyric_profile_grid: bool,
) -> bool:
    """Dual-verse owner keeps its continuation terminal reserve."""
    return shared_grid_rule_matches(
        "compound_dual_verse_terminal_reserve",
        rows,
        flags=(
            ("compound_dual_verse_lyric_profile",)
            if uses_compound_dual_verse_lyric_profile_grid
            else ()
        ),
    )



def uses_three_voice_interleaved_lyric_grid(
    rows: Sequence[Sequence[LayoutEvent]],
    lyric_text_by_voice: Mapping[int, Mapping[tuple[int, int], Sequence[str]]],
) -> bool:
    """Return whether a three-row group has the measured interleaved lyric shape.

    The event-keyed union grid is authoritative for the three-row shape with
    lyric owners on the outside rows and a lyricless middle row. Equal
    measure durations are part of the source topology; other three-row lyric
    arrangements remain on the legacy projection until separately evidenced.
    """
    return shared_grid_rule_matches(
        "three_voice_interleaved_lyric", rows, lyric_text_by_voice=lyric_text_by_voice
    )


def uses_three_voice_dotted_primary_lyric_grid(
    rows: Sequence[Sequence[LayoutEvent]],
    lyric_text_by_voice: Mapping[int, Mapping[tuple[int, int], Sequence[str]]],
) -> bool:
    """Return whether a dotted primary row owns the measured three-row grid."""
    return shared_grid_rule_matches(
        "three_voice_dotted_primary_lyric", rows, lyric_text_by_voice=lyric_text_by_voice
    )


def uses_four_voice_majority_beat_grid(
    rows: Sequence[Sequence[LayoutEvent]],
    lyric_text_by_voice: Mapping[int, Mapping[tuple[int, int], Sequence[str]]],
) -> bool:
    """One overfull four-row voice inherits the three-row beat majority."""
    return shared_grid_rule_matches(
        "four_voice_majority_beat", rows, lyric_text_by_voice=lyric_text_by_voice
    )



def uses_two_voice_terminal_duration_swap_grid(
    rows: Sequence[Sequence[LayoutEvent]], visible_lyric_rows: Sequence[bool]
) -> bool:
    """Lyric pair whose terminal measure swaps one half-beat grid event."""
    return shared_grid_rule_matches(
        "two_voice_terminal_duration_swap", rows, visible_lyric_rows=visible_lyric_rows
    )


def uses_two_voice_single_lyric_event_swap_grid(
    rows: Sequence[Sequence[LayoutEvent]], visible_lyric_rows: Sequence[bool]
) -> bool:
    """Six-measure lyric pair exchanging exactly one timed event."""
    return shared_grid_rule_matches(
        "two_voice_single_lyric_event_swap", rows, visible_lyric_rows=visible_lyric_rows
    )


def uses_two_voice_four_measure_compound_event_swap_grid(
    rows: Sequence[Sequence[LayoutEvent]], visible_lyric_rows: Sequence[bool]
) -> bool:
    """Four-measure compound pair trading two timed events in one sparse measure."""
    return shared_grid_rule_matches(
        "two_voice_four_measure_compound_event_swap", rows,
        visible_lyric_rows=visible_lyric_rows,
    )


def uses_synthetic_hidden_rest_pre_barline_release(row: Sequence[LayoutEvent]) -> bool:
    """Released alignment placeholder after a slashed note before a barline."""
    return shared_grid_rule_matches("synthetic_hidden_rest_pre_barline_release", [row])



def uses_lyric_unequal_slot_duration_grid(
    rows: Sequence[Sequence[LayoutEvent]], visible_lyric_rows: Sequence[bool]
) -> bool:
    """Dual-lyric pair whose terminal/opener marks share unequal slots."""
    return shared_grid_rule_matches(
        "lyric_unequal_slot_duration", rows, visible_lyric_rows=visible_lyric_rows
    )


def uses_single_lyric_unequal_slot_duration_grid(
    rows: Sequence[Sequence[LayoutEvent]], visible_lyric_rows: Sequence[bool]
) -> bool:
    """Single-lyric pair with equal measure totals and unequal row lengths."""
    return shared_grid_rule_matches(
        "single_lyric_unequal_slot_duration", rows, visible_lyric_rows=visible_lyric_rows
    )


def uses_single_lyric_compound_grid(
    rows: Sequence[Sequence[LayoutEvent]], visible_lyric_rows: Sequence[bool]
) -> bool:
    """Equal-length rows sharing aligned bar slots with at least two measures."""
    return shared_grid_rule_matches(
        "single_lyric_compound", rows, visible_lyric_rows=visible_lyric_rows
    )


def uses_alternating_four_voice_lyric_grid(
    rows: Sequence[Sequence[LayoutEvent]], visible_lyric_rows: Sequence[bool]
) -> bool:
    """Four alternating lyric rows sharing one eight-measure slot grid."""
    return shared_grid_rule_matches(
        "alternating_four_voice_lyric", rows, visible_lyric_rows=visible_lyric_rows
    )


__all__ = [
    *[name for name in globals() if name.startswith("uses_")],
    "synthetic_hidden_rest_pre_barline_release_index",
]

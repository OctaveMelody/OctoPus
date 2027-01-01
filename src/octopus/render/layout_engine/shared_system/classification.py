"""Shared-system row-family classification and eligibility policy."""

from __future__ import annotations

from ....parser.ast import MusicTokenKind
from ..grid.shared_grid_policies import (
    singing_rows,
    uses_lyric_unequal_slot_duration_grid,
    uses_single_lyric_unequal_slot_duration_grid,
    uses_two_voice_four_measure_compound_event_swap_grid,
    uses_two_voice_single_lyric_event_swap_grid,
)
from ..hidden.hidden_streams import event_duration_fraction
from ..rows.row_signatures import (
    ascii_lyrics,
    shared_measure_durations_match,
    shared_row_rhythm_signature,
)
from ..shared_measure.slicing import row_barline_indices, shared_bar_columns
from ..streams import uses_compound_meter
from .models import SharedSystemAdmission, SharedSystemClassification, SharedSystemRequest


def classify_shared_system(
    admission: SharedSystemAdmission,
    request: SharedSystemRequest,
    time_sig: str,
    primary_system_verse_count: int,
) -> SharedSystemClassification | None:
    """Classify the original lyric owners before any compound verse substitution."""
    rows = admission.rows
    lyric_text_by_voice = admission.lyric_text_by_voice
    aligned = len({row[0].x for row in rows if row}) == 1
    uses_directive_origin_grid = aligned and all(
        row[0].event.kind == MusicTokenKind.BARLINE and row[0].event.code.startswith("|n'p:")
        for row in rows
    )
    visible_lyric_rows = singing_rows(rows, lyric_text_by_voice, row_only=True)
    same_length = len(set(map(len, rows))) == 1
    durations_match = shared_measure_durations_match(rows)
    rhythm_signature_count = len({shared_row_rhythm_signature(row) for row in rows})
    leading_accidental = (
        len(rows) == 4 and aligned
        and all(row[0].event.code.count("(") >= 2 for row in rows)
        and sum(row[0].event.accidental is not None for row in rows) == 1
        and len({event_duration_fraction(row[0].event) for row in rows}) == 1
        and all(row[-1].event.code == "|w" for row in rows)
    )
    # Equal duration tuples already imply equal numbers of completed measures.
    common_grid = aligned and durations_match and len(row_barline_indices(rows[0])) >= 2
    single_swap = uses_two_voice_single_lyric_event_swap_grid(rows, visible_lyric_rows)
    uses_unequal_slot_duration_grid = (
        request.system_row_count == len(rows) == 2 and not same_length
        and rows[0][0].voice != rows[1][0].voice
        and (
            not any(visible_lyric_rows)
            or uses_lyric_unequal_slot_duration_grid(rows, visible_lyric_rows)
            or uses_single_lyric_unequal_slot_duration_grid(rows, visible_lyric_rows)
            or single_swap
        )
        # The admitted one-bar pair also needs the union when the last beat splits.
        and (common_grid or admission.allows_two_voice_unequal_slot_grid)
    )
    # Authority uses the whole voice. Visibility above is restricted to row hosts.
    min_verses = 2 if len(rows) == 2 else 1
    ascii_rows = [
        i for i, row in enumerate(rows)
        if (verses := lyric_text_by_voice.get(row[0].voice, {}).values())
        and any(len(t) >= min_verses and any(t) for t in verses) and ascii_lyrics(verses)
    ]
    ascii_row = None
    if same_length and len(ascii_rows) == 1 and (
        (len(rows) == 2 and rhythm_signature_count == 1)
        or (sum(visible_lyric_rows) == 1 and 1 < rhythm_signature_count < len(rows)
            and shared_bar_columns(rows) is not None)
    ):
        ascii_row = ascii_rows[0]
    compound_primary = (
        visible_lyric_rows == (True, False) and durations_match and uses_compound_meter(time_sig)
    )
    uses_primary_compound_beat_grid = (
        compound_primary and all(row[0].event.kind == MusicTokenKind.HIDDEN_REST for row in rows)
    ) or uses_two_voice_four_measure_compound_event_swap_grid(rows, visible_lyric_rows)
    uses_primary_dual_verse_compound_grid = compound_primary and primary_system_verse_count >= 2
    if len(lyric_text_by_voice) < 2:
        aligned_quartet = len(rows) == 4 and same_length and common_grid
        if not (
            admission.allows_two_voice_unequal_slot_grid
            or aligned_quartet and sum(visible_lyric_rows) <= 1
            or len(lyric_text_by_voice) == 1 and (
                uses_primary_compound_beat_grid
                or ascii_row is not None
                or single_swap
                or uses_directive_origin_grid and rhythm_signature_count == 1
            )
        ):
            return None
    flexible_origin = (
        admission.mixed_origin_four_voice_grid or admission.uses_shared_first_onset_grace_anchor
    )
    for row in rows:
        if len(row) < 2 or row[-1].event.kind != MusicTokenKind.BARLINE:
            return None
        if not flexible_origin and (row[0].x != request.left or "zkh" in row[0].event.decorations):
            return None
    return SharedSystemClassification(
        visible_lyric_rows=visible_lyric_rows,
        same_rhythm=rhythm_signature_count == 1,
        durations_match=durations_match,
        ascii_row=ascii_row,
        shared_leading_accidental_reserve=2.0 * 3.6 if leading_accidental else 0.0,
        uses_directive_origin_grid=uses_directive_origin_grid,
        uses_unequal_slot_duration_grid=uses_unequal_slot_duration_grid,
        uses_primary_compound_beat_grid=uses_primary_compound_beat_grid,
        uses_primary_dual_verse_compound_grid=uses_primary_dual_verse_compound_grid,
    )


__all__ = ["classify_shared_system"]

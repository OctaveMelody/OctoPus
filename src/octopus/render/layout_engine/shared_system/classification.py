"""Shared-system row-family classification and eligibility policy."""

from __future__ import annotations

from ....parser.ast import MusicTokenKind
from ..grid.shared_grid_policies import (
    uses_alternating_four_voice_lyric_grid,
    uses_lyric_unequal_slot_duration_grid,
    uses_single_lyric_unequal_slot_duration_grid,
    uses_two_voice_four_measure_compound_event_swap_grid,
    uses_two_voice_single_lyric_event_swap_grid,
)
from ..hidden.hidden_streams import event_duration_fraction
from ..rows.row_signatures import (
    row_lyric_profiles,
    shared_measure_durations_match,
    shared_row_rhythm_signature,
)
from ..shared_measure.slicing import row_barline_indices
from ..streams import uses_compound_meter
from .models import SharedSystemClassification, SharedSystemClassificationRequest


def classify_shared_system(
    request: SharedSystemClassificationRequest,
) -> SharedSystemClassification | None:
    """Label an admitted system with its grid family.

    Inspects row origins, lyric distribution, and signature shapes to set the flags
    the downstream reserve/projection policies branch on (visible lyric rows,
    ASCII-authority indices, dual-verse / mixed-rhythm / compound-beat grids, shared
    leading accidental reserve, ...). Returns None when the admitted shape is not
    one of the known REF grid families — the caller then uses per-voice layout.
    Every flag here corresponds to an oracle-decoded reference behavior (see the
    flag's first use site for the evidence citation)."""
    admission = request.admission
    rows = admission.rows
    lyric_text_by_voice = admission.lyric_text_by_voice
    row_origins = {row[0].x for row in rows if row}
    uses_directive_origin_grid = len(row_origins) == 1 and all(
        row[0].event.kind == MusicTokenKind.BARLINE and row[0].event.code.startswith("|n'p:")
        for row in rows
    )
    row_lyrics = [lyric_text_by_voice.get(row[0].voice, {}) for row in rows]
    visible_lyric_rows = tuple(
        any(map(any, row_lyric_profiles(row, lyrics)))
        for row, lyrics in zip(rows, row_lyrics, strict=True)
    )
    bar_slots = {tuple(row_barline_indices(row)) for row in rows}
    bar_counts = set(map(len, bar_slots))
    same_length = len({len(row) for row in rows}) == 1
    aligned = len(row_origins) == 1
    durations_match = shared_measure_durations_match(rows)
    rhythm_signature_count = len({shared_row_rhythm_signature(row) for row in rows})
    shared_leading_accidental_reserve = (
        2.0 * 3.6
        if len(rows) == 4
        and aligned
        and all(row[0].event.code.count("(") >= 2 for row in rows)
        and sum(row[0].event.accidental is not None for row in rows) == 1
        and len({event_duration_fraction(row[0].event) for row in rows}) == 1
        and all(row[-1].event.code == "|w" for row in rows)
        else 0.0
    )
    common_grid = (
        len(bar_counts) == 1 and min(bar_counts, default=0) >= 2 and aligned and durations_match
    )
    uses_lyricless_four_voice_grid = (
        len(rows) == 4 and not any(visible_lyric_rows) and same_length and common_grid
    )
    uses_alternating_cjk_four_voice_grid = uses_alternating_four_voice_lyric_grid(
        rows, visible_lyric_rows
    )
    uses_unequal_slot_duration_grid = (
        request.system_row_count == 2
        and len(rows) == 2
        and (
            not any(visible_lyric_rows)
            or uses_lyric_unequal_slot_duration_grid(rows, visible_lyric_rows)
            or uses_single_lyric_unequal_slot_duration_grid(rows, visible_lyric_rows)
            or uses_two_voice_single_lyric_event_swap_grid(rows, visible_lyric_rows)
        )
        and len({row[0].voice for row in rows}) == 2
        and not same_length
        # The admitted one-bar pair also needs the union when the last beat splits.
        and (common_grid or admission.allows_two_voice_unequal_slot_grid)
    )
    uses_single_authority_four_voice_grid = (
        len(rows) == 4
        and len(lyric_text_by_voice) == 1
        and sum(visible_lyric_rows) == 1
        and same_length
        and common_grid
    )
    # Authority uses the whole voice. Visibility above is restricted to row hosts.
    ascii_authority_indices = []
    dual_verse_ascii_authority_indices = []
    for i, lyrics in enumerate(row_lyrics):
        verses = lyrics.values()
        if not any(map(any, verses)):
            continue
        if all(c.isascii() or c.isspace() for texts in verses for text in texts for c in text):
            ascii_authority_indices.append(i)
            if any(len(texts) >= 2 and any(texts) for texts in verses):
                dual_verse_ascii_authority_indices.append(i)
    uses_two_voice_dual_verse_ascii_grid = (
        len(rows) == 2
        and len(dual_verse_ascii_authority_indices) == 1
        and rhythm_signature_count == 1
        and same_length
    )
    uses_multi_voice_ascii_mixed_rhythm_grid = (
        len(rows) >= 3
        and len(ascii_authority_indices) == 1
        and sum(visible_lyric_rows) == 1
        and same_length
        and len(bar_slots) == 1
        and 1 < rhythm_signature_count < len(rows)
    )
    uses_multi_voice_heterogeneous_authority_grid = (
        len(rows) == 3
        and sum(visible_lyric_rows) == 1
        and len(bar_counts) == 1
        and min(bar_counts, default=0) >= 2
        and not durations_match
    )
    compound = uses_compound_meter(request.metrics.time_sig)
    uses_primary_compound_beat_grid = (
        len(rows) == 2
        and compound
        and durations_match
        and visible_lyric_rows == (True, False)
        and all(row[0].event.kind == MusicTokenKind.HIDDEN_REST for row in rows)
    ) or uses_two_voice_four_measure_compound_event_swap_grid(rows, visible_lyric_rows)
    uses_primary_dual_verse_compound_grid = (
        len(rows) == 2
        and compound
        and durations_match
        and visible_lyric_rows == (True, False)
        and request.primary_system_verse_count >= 2
    )
    if len(lyric_text_by_voice) < 2:
        explicitly_supported = (
            uses_lyricless_four_voice_grid
            or uses_single_authority_four_voice_grid
            or admission.allows_two_voice_unequal_slot_grid
            or len(lyric_text_by_voice) == 1
            and (
                uses_primary_compound_beat_grid
                or uses_two_voice_dual_verse_ascii_grid
                or uses_multi_voice_ascii_mixed_rhythm_grid
                or uses_two_voice_single_lyric_event_swap_grid(rows, visible_lyric_rows)
                or uses_directive_origin_grid
                and rhythm_signature_count == 1
            )
        )
        if not explicitly_supported:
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
        dual_verse_ascii_authority_indices=tuple(dual_verse_ascii_authority_indices),
        multi_voice_ascii_authority_indices=tuple(ascii_authority_indices),
        shared_leading_accidental_reserve=shared_leading_accidental_reserve,
        uses_directive_origin_grid=uses_directive_origin_grid,
        uses_lyricless_four_voice_grid=uses_lyricless_four_voice_grid,
        uses_alternating_cjk_four_voice_grid=uses_alternating_cjk_four_voice_grid,
        uses_unequal_slot_duration_grid=uses_unequal_slot_duration_grid,
        uses_single_authority_four_voice_grid=uses_single_authority_four_voice_grid,
        uses_two_voice_dual_verse_ascii_grid=uses_two_voice_dual_verse_ascii_grid,
        uses_multi_voice_ascii_mixed_rhythm_grid=uses_multi_voice_ascii_mixed_rhythm_grid,
        uses_multi_voice_heterogeneous_authority_grid=(
            uses_multi_voice_heterogeneous_authority_grid
        ),
        uses_primary_compound_beat_grid=uses_primary_compound_beat_grid,
        uses_primary_dual_verse_compound_grid=uses_primary_dual_verse_compound_grid,
    )


__all__ = ["classify_shared_system"]

"""Build the immutable projection plan for one syllabic row."""

from __future__ import annotations

from ....parser.ast import MusicTokenKind
from ..dotted.dotted_temporary_meter import restored_meter_borrowed_cursor_indices
from ..intrinsic.terminal import uses_compact_terminal_lyric_run
from ..rows.row_signatures import row_lyric_profiles
from .grace import build_syllabic_grace_state
from .models import SyllabicProjectionPlan, SyllabicRowRequest
from .profile import build_syllabic_profile_state


def build_syllabic_projection_plan(
    request: SyllabicRowRequest,
    style_positions: tuple[float, ...],
) -> SyllabicProjectionPlan | None:
    """Select the spacing formula and collect row-wide corrections once."""
    row = request.row
    state = build_syllabic_profile_state(request)
    grace = build_syllabic_grace_state(request, state)
    if grace is None:
        return None
    profile = state.profile
    distributed = request.right - request.left + 14.0 - grace.fixed_width
    scale = request.requested_scale
    if scale is None:
        scale = distributed / grace.intrinsic_width
    if request.ragged:
        occupied = sum(profile.interval_widths) + profile.raw_terminal_width
        if request.left + occupied * scale + grace.fixed_width > request.right:
            return None

    first = row[0].event
    leading = 9.0 if "zkh" in first.decorations else grace.leading_accidental_reserve / 2.0
    row[0].x = request.left + leading * scale + grace.width_by_position.get(0, 0.0)
    row[0].style_x = style_positions[0]
    lyrics = row_lyric_profiles(row, request.lyric_text_by_event)
    ascii_lyrics = (
        sum(sum(char.isascii() for char in text) >= 3 for texts in lyrics for text in texts) >= 2
    )
    iterative = (
        ascii_lyrics
        or all(any(mark in item.event.decorations for item in row) for mark in ("bc", "zkh", "ykh"))
        or (first.code.startswith("|n['2'") and bool(request.grace_host_indices))
    )
    sounded = next(
        (
            item.event
            for item in row
            if item.event.kind in {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE}
        ),
        None,
    )
    return SyllabicProjectionPlan(
        request=request,
        profile=profile,
        grace=grace,
        style_positions=style_positions,
        distributed_width=distributed,
        leading_width=leading,
        scale=scale,
        iterative=iterative,
        bz_overlay_positions=frozenset(
            i for i, item in enumerate(row[:-1]) if item.block == "bz-placeholder"
        ),
        lyrics=lyrics,
        borrowed_positions=restored_meter_borrowed_cursor_indices(
            row, time_sig=request.metrics.time_sig
        ),
        compact_terminal=not state.uses_compound_meter
        and uses_compact_terminal_lyric_run(row, request.lyric_text_by_event),
        dotted_tail=bool(
            sounded and sounded.duration_dots and row[-2].event.kind == MusicTokenKind.EXTENSION
        ),
    )


__all__ = ["build_syllabic_projection_plan"]

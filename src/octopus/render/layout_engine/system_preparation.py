"""Prepare source-row positions, visible streams, and system spacing."""

from __future__ import annotations

from itertools import pairwise

from octopus.normalization.types import ScoreModel, SystemModel
from octopus.render.core.layout_types import PageMetrics

from .event_selection import visible_events_for_layout
from .hidden.bz_layout import bz_target_source_lines
from .lyrics.lyric_selection import source_line_groups
from .profiles import SystemSpacingProfile
from .rows.row_sizing import split_oversized_source_line
from .spacing import system_spacing as spacing
from .spacing import vertical_spacing as vertical
from .system_state import REPEAT_ENDING_CLEARANCE, _SourceRow, _SystemLayoutState


def _prepare_system_layout(
    *,
    model: ScoreModel,
    page_index: int,
    system_index: int,
    system: SystemModel,
    metrics: PageMetrics,
    current_y: float,
    visual_line: int,
    page_uses_legacy_intrinsic_grid: bool,
) -> _SystemLayoutState:
    systems = model.pages[page_index].systems
    previous = systems[system_index - 2] if system_index > 1 else None
    following = systems[system_index] if system_index < len(systems) else None
    current_y += vertical.multi_voice_terminal_mark_clearance(system, previous_system=previous)
    multi = len(system.voices) > 1
    right = float(metrics.width - metrics.margin_right + 3)
    left = metrics.note_start_x
    if multi:
        left += spacing.VOICE_GROUP_GUTTER + spacing.voice_name_column_width(system)
    visible = {
        i: visible_events_for_layout(voice.events, voice.constructs, bz_reserve_slots=not multi)
        for i, voice in enumerate(system.voices)
    }
    rows = {
        i: [
            _SourceRow(group, split_oversized_source_line(group, right - left))
            for group in source_line_groups(events)
        ]
        for i, events in visible.items()
    }
    bz_lines = frozenset(
        line
        for i, voice in enumerate(system.voices)
        for line in bz_target_source_lines(visible[i], voice.events, voice.constructs)
    )
    step = max(metrics.height_shengbu + 47, 57)
    offsets: dict[int, int] = {}
    heights: dict[int, float] = {}
    count = 1
    if multi:
        tail = vertical.multi_voice_tail_height(system, metrics, following)
        lines = tuple(sorted(system.music_line_numbers))
        chunks: dict[int, int] = {}
        for groups in rows.values():
            for group in groups:
                chunks[group.line] = max(chunks.get(group.line, 1), len(group.chunks))
        profile = SystemSpacingProfile(
            source_lines=lines,
            chunk_counts=tuple(chunks.get(line, 1) for line in lines),
            line_gaps=tuple(
                vertical.multi_voice_row_gap(system, metrics, a, b) for a, b in pairwise(lines)
            ),
            chunk_spacing=float(step),
        )
        offsets = dict(zip(lines, profile.visual_row_offsets, strict=True))
        clearance = 0.0
        for line, y in zip(lines, profile.source_line_y_offsets, strict=True):
            if line in bz_lines:
                clearance += 40.0
            heights[line] = y + clearance
        count = max(1, profile.physical_row_count)
    else:
        # A visible single voice supplies its final row height during placement.
        tail = (
            vertical._system_incoming_dsb_clearance(following)
            + spacing.system_outgoing_block_clearance(system)
            + vertical._system_outgoing_dsb_clearance(system)
        )
        if not any(visible.values()):
            tail += spacing.system_height(
                metrics,
                max((len(v.lyrics) for v in system.voices), default=0),
                single_voice=True,
                include_multi_verse_gap=False,
            )
    if page_index == 0 and system_index == 1 and (multi or not any(visible.values())):
        # First-page DSB headroom is local to the system.
        tail -= vertical.multi_voice_leading_clearance(
            system
        ) - REPEAT_ENDING_CLEARANCE * vertical._multi_voice_dsb_terminal_gap_count(system)
    return _SystemLayoutState(
        system=system,
        metrics=metrics,
        page_index=page_index,
        page_uses_legacy_intrinsic_grid=page_uses_legacy_intrinsic_grid,
        current_y=current_y,
        max_voice_y=current_y,
        voice_spacing=step,
        system_rows=count,
        system_line_start=visual_line,
        system_tail_height=tail,
        right=right,
        system_note_start_x=left,
        rows_by_voice=rows,
        bz_lines=bz_lines,
        visible_events_by_voice=visible,
        source_line_offsets=offsets,
        source_line_y_offsets=heights,
    )

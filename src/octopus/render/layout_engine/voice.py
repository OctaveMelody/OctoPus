"""Place source voice rows and allocate generated tail barlines."""

from __future__ import annotations

from octopus.normalization.types import LyricLineModel, SystemModel
from octopus.parser.ast import MusicTokenKind
from octopus.render.core.layout_types import (
    LayoutEvent,
    LayoutPage,
    PageMetrics,
    _SyntheticIndexAllocator,
)
from octopus.render.core.layout_widths import (
    BARLINE_EXTRA_GAP,
    MEASURE_GAP,
    REST_WIDTH,
    _is_zero_space_barline,
    compute_event_width,
)

from .hidden import hidden_streams as streams
from .hidden.hidden_stream_layout import _tail_layout_event
from .lyrics.lyric_selection import associate_lyrics
from .spacing import system_spacing as spacing
from .system_state import (
    DSB_GENERATED_TAIL_PLACEHOLDER_INDEX_START,
    REPEAT_ENDING_CLEARANCE,
    TERMINAL_MARK_CLEARANCE,
    _SystemLayoutState,
)
from .voice_finalization import _finalize_layout_voice


def _single_row_height(
    metrics: PageMetrics, lyrics: list[LyricLineModel], repeat: bool, incoming: bool = False
) -> float:
    return spacing.system_height(
        metrics,
        len(lyrics),
        has_annotation=spacing.lyrics_have_annotations(lyrics),
        has_extension=spacing.lyrics_have_extensions(lyrics),
        has_repeat_ending=repeat,
        incoming_repeat_ending=incoming,
        single_voice=True,
        include_multi_verse_gap=False,
    )


def _layout_system_voices(
    *,
    page_index: int,
    system: SystemModel,
    metrics: PageMetrics,
    layout: LayoutPage,
    page_uses_legacy_intrinsic_grid: bool,
    state: _SystemLayoutState,
) -> None:
    single = len(system.voices) == 1
    for i, voice in enumerate(system.voices):
        left = metrics.note_start_x if voice.voice == 0 else state.system_note_start_x
        start = len(layout.events)
        identity = streams.block_tail_identity(
            state.visible_events_by_voice[i],
            voice.events,
            voice.constructs,
        )
        lyrics = associate_lyrics(voice.music_line_numbers, voice.lyrics)
        tails: list[LayoutEvent] = []
        indices = _SyntheticIndexAllocator(DSB_GENERATED_TAIL_PLACEHOLDER_INDEX_START)
        y = state.current_y
        row = -1
        previous_repeat = False
        previous_lyrics: list[LyricLineModel] = []
        for group in state.rows_by_voice[i]:
            line = group.line
            if single:
                repeat = spacing.source_group_needs_repeat_clearance(group.events, voice.constructs)
                if row >= 0:
                    y += _single_row_height(metrics, previous_lyrics, previous_repeat, repeat)
                elif repeat:
                    y += REPEAT_ENDING_CLEARANCE
                if line in state.bz_lines or spacing.source_line_has_hidden_bz(
                    voice.constructs, line
                ):
                    y += 40.0
                previous_lyrics = lyrics.get(line, [])
                previous_repeat = repeat
            for j, chunk in enumerate(group.chunks):
                if single:
                    row += 1
                    if j:
                        y += state.voice_spacing
                    if not voice.lyrics and any(
                        event.kind != MusicTokenKind.BARLINE and "!" in (event.code or "")
                        for event in chunk
                    ):
                        y += TERMINAL_MARK_CLEARANCE
                else:
                    row = state.source_line_offsets[line] + j
                    y = (
                        state.current_y
                        + state.source_line_y_offsets[line]
                        + j * state.voice_spacing
                    )
                event_line = state.system_line_start + row
                x = left
                slot = 0
                previous_bar = False
                for event in chunk:
                    bar = event.kind == MusicTokenKind.BARLINE
                    spaced = bar and not _is_zero_space_barline(event)
                    if spaced:
                        x += MEASURE_GAP if previous_bar else BARLINE_EXTRA_GAP
                    previous_bar = bar
                    if identity.advances_slot(event, bz_reserve_slots=single):
                        slot += 1
                    layout.events.append(
                        LayoutEvent(
                            event=event,
                            x=x,
                            y=y,
                            page_index=page_index,
                            voice=i,
                            line=event_line,
                            slot=slot,
                            block=identity.block_for_event(event),
                        )
                    )
                    x += compute_event_width(event)
                    if spaced:
                        x += MEASURE_GAP
                if not chunk:
                    continue
                state.max_voice_y = max(state.max_voice_y, y)
                last = chunk[-1]
                if last.kind == MusicTokenKind.BARLINE:
                    continue
                # A DSB placeholder and its generated barline share the tail slot.
                dsb = identity.is_dsb_generated_tail_reference(last)
                if dsb:
                    placeholder = streams.empty_alignment_placeholder_event(
                        last,
                        indices.take(),
                        "{dsb-placeholder}",
                    )
                    tails.append(
                        _tail_layout_event(
                            event=placeholder,
                            x=state.right - REST_WIDTH,
                            y=y,
                            page_index=page_index,
                            voice=i,
                            line=event_line,
                            slot=slot + 1,
                            block="dsb-placeholder",
                        )
                    )
                tails.append(
                    _tail_layout_event(
                        event=streams.generated_tail_barline(last),
                        x=state.right,
                        y=y,
                        page_index=page_index,
                        voice=i,
                        line=event_line,
                        slot=slot + 1,
                        block="dsb-tail" if dsb else None,
                    )
                )
        if single:
            state.system_rows = max(1, row + 1)
            state.system_tail_height += _single_row_height(
                metrics, previous_lyrics, previous_repeat
            )
        _finalize_layout_voice(
            page_index=page_index,
            system=system,
            voice=voice,
            voice_index=i,
            voice_note_start_x=left,
            metrics=metrics,
            layout=layout,
            state=state,
            voice_event_start=start,
            tail_barlines=tails,
            lyrics_by_music_line=lyrics,
            page_uses_legacy_intrinsic_grid=page_uses_legacy_intrinsic_grid,
        )

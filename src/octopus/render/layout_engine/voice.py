"""Place source voice rows and allocate generated tail barlines."""

from __future__ import annotations

from octopus.normalization.types import LyricLineModel
from octopus.parser.ast import MusicTokenKind
from octopus.render.core.layout_types import (
    LayoutEvent,
    LayoutPage,
    PageMetrics,
    _SyntheticIndexAllocator,
)
from octopus.render.core.layout_widths import REST_WIDTH

from .hidden import hidden_streams as streams
from .lyrics.lyric_selection import associate_lyrics
from .rows.row_sizing import event_bounds
from .spacing import system_spacing as spacing
from .spacing import vertical_spacing
from .system_state import (
    DSB_GENERATED_TAIL_PLACEHOLDER_INDEX_START,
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


def _layout_system_voices(layout: LayoutPage, state: _SystemLayoutState) -> None:
    system, metrics, page_index = state.system, state.metrics, state.page_index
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
                    y += spacing.REPEAT_ENDING_CLEARANCE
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
                        y += vertical_spacing.TERMINAL_MARK_CLEARANCE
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
                    position, x = event_bounds(event, x, previous_bar)
                    previous_bar = event.kind == MusicTokenKind.BARLINE
                    if identity.advances_slot(event, bz_reserve_slots=single):
                        slot += 1
                    layout.events.append(
                        LayoutEvent(
                            event=event,
                            x=position,
                            y=y,
                            page_index=page_index,
                            voice=i,
                            line=event_line,
                            slot=slot,
                            block=identity.block_for_event(event),
                        )
                    )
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
                        last, indices.take(), "{dsb-placeholder}",
                    )
                    tails.append(LayoutEvent(
                        placeholder, state.right - REST_WIDTH, y, page_index, i, event_line,
                        slot + 1, block="dsb-placeholder",
                    ))
                tails.append(LayoutEvent(
                    streams.generated_tail_barline(last), state.right, y, page_index, i,
                    event_line, slot + 1, block="dsb-tail" if dsb else None,
                ))
        if single:
            state.system_rows = max(1, row + 1)
            state.system_tail_height += _single_row_height(
                metrics, previous_lyrics, previous_repeat
            )
        _finalize_layout_voice(
            layout, state, i, left,
            voice_event_start=start,
            tail_barlines=tails,
            lyrics_by_music_line=lyrics,
        )

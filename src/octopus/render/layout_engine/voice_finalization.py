"""Finalize voice projection, hidden streams, constructs, and tail clearance."""

from __future__ import annotations

from octopus.normalization.types import (
    LyricLineModel,
    SystemModel,
    VoiceModel,
)
from octopus.parser.ast import MusicTokenKind
from octopus.render.core.layout_types import (
    LayoutEvent,
    LayoutPage,
    PageMetrics,
)
from octopus.render.layout_engine.constructs import collect_constructs as _collect_constructs
from octopus.render.layout_engine.hidden.bz_layout import bz_spill_placeholder_owner_spans
from octopus.render.layout_engine.hidden.hidden_rest_slots import reconcile_hidden_rest_slots
from octopus.render.layout_engine.hidden.hidden_stream_layout import (
    hidden_dsb_events_for_layout,
    lower_aligned_visible_dsb_targets,
)
from octopus.render.layout_engine.streams import dsb_stream_beat_unit as _dsb_stream_beat_unit
from octopus.render.layout_engine.system_state import _SystemLayoutState
from octopus.render.layout_engine.voice_projection import _justify_voice_rows

from .lyrics import lyric_selection as selection
from .lyrics.lyrics import _legacy_lyric_text_by_event, _single_voice_owner_by_line


def _finalize_layout_voice(
    *,
    page_index: int,
    system: SystemModel,
    voice: VoiceModel,
    voice_index: int,
    voice_note_start_x: float,
    metrics: PageMetrics,
    layout: LayoutPage,
    state: _SystemLayoutState,
    voice_event_start: int,
    tail_barlines: list[LayoutEvent],
    lyrics_by_music_line: dict[int, list[LyricLineModel]],
    page_uses_legacy_intrinsic_grid: bool,
) -> None:
    laid_out = layout.events[voice_event_start:]
    bz_spill_placeholder_spans = bz_spill_placeholder_owner_spans(
        state.visible_events_by_voice.get(voice_index, []),
        voice.events,
        voice.constructs,
        laid_out,
    )
    raw = {
        construct.host_event_index: str(construct.value)
        for construct in voice.constructs
        if construct.kind == "grace" and construct.host_event_index is not None
    }
    state.shared_grace_raw_by_voice[voice_index] = raw
    legacy_source_lines = (
        selection.legacy_intrinsic_source_lines(lyrics_by_music_line)
        if len(system.voices) == 1 or voice_note_start_x == metrics.note_start_x
        else (
            frozenset(item.event.span.start.line for item in laid_out)
            if laid_out
            and laid_out[-1].event.code == "|j"
            and len({item.event.span.start.line for item in laid_out}) == 1
            else frozenset()
        )
    )
    legacy_source_lines = selection.include_interior_music_source_lines(
        legacy_source_lines,
        laid_out,
        include_lyricless=page_uses_legacy_intrinsic_grid,
    )
    legacy_source_lines = selection.include_trailing_cross_row_hook_source_lines(
        legacy_source_lines,
        laid_out,
    )
    if len(system.voices) == 1:
        legacy_source_lines = selection.include_terminal_hidden_rest_source_lines(
            legacy_source_lines,
            laid_out,
            lyrics_by_music_line,
        )
    intrinsic_tail_lines = frozenset(
        group.line
        for group in state.rows_by_voice[voice_index]
        if group.events[-1].kind in {MusicTokenKind.EXTENSION, MusicTokenKind.HIDDEN_REST}
        and "ykh" in group.events[-1].decorations
    )
    legacy_source_lines |= intrinsic_tail_lines
    active = [line for line in voice.lyrics if line.tokens]
    shared = (
        len(system.voices) >= 2
        and bool(active)
        and all(map(selection.is_supported_legacy_lyric_line, active))
    )
    text: dict[tuple[int, int], tuple[str, ...]] = {}
    if shared or legacy_source_lines:
        gaps: dict[tuple[int, int], int] = {}
        text = _legacy_lyric_text_by_event(
            metrics,
            layout.header,
            laid_out,
            lyrics_by_music_line,
            source_voice_owner_by_line=_single_voice_owner_by_line(system),
            gaps=gaps if shared else None,
        )
        if shared:
            state.shared_lyric_text_by_voice[voice_index] = text
            state.shared_lyric_gap_by_voice[voice_index] = gaps
    projected_tails = [
        tail
        for tail in tail_barlines
        if (line_number := tail.event.span.start.line) in legacy_source_lines
        and (line_number in intrinsic_tail_lines or tail.event.kind == MusicTokenKind.BARLINE)
    ]
    _justify_voice_rows(
        [*laid_out, *projected_tails],
        metrics,
        note_start_x=voice_note_start_x,
        grace_host_indices=frozenset(raw),
        grace_raw_by_host=raw,
        reserves_lyric_dotted_notes=len(system.voices) > 1 and voice.voice == 0,
        bz_spill_placeholder_spans=bz_spill_placeholder_spans,
        legacy_intrinsic_source_lines=legacy_source_lines,
        numbered_lyric_source_lines=selection.numbered_lyric_source_lines(lyrics_by_music_line),
        legacy_lyric_text_by_event=text if legacy_source_lines else {},
    )
    hidden_events = hidden_dsb_events_for_layout(
        voice.events,
        voice.constructs,
        [*laid_out, *tail_barlines],
        page_index=page_index,
        voice=voice_index,
        beat_unit=_dsb_stream_beat_unit(metrics.time_sig),
        metrics=metrics,
        bz_legacy_slots=len(system.voices) == 1,
    )
    lower_aligned_visible_dsb_targets(
        voice.events,
        voice.constructs,
        laid_out,
        tail_barlines,
    )
    layout.hidden_events.extend(hidden_events)
    _collect_constructs(
        layout,
        voice.constructs,
        voice.events,
        laid_out,
        hidden_events,
    )
    layout.events.extend(tail_barlines)
    reconcile_hidden_rest_slots(
        layout.events,
        laid_out,
        tail_barlines,
        system=system,
        time_sig=metrics.time_sig,
    )

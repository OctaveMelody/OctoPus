"""Coordinate voice layout, shared projection, braces, and lyrics for a system."""

from __future__ import annotations

from fractions import Fraction
from itertools import accumulate, pairwise

from octopus.normalization.types import ScoreModel, SystemModel
from octopus.parser.ast import MusicTokenKind
from octopus.render.core.layout_types import (
    GEOMETRY_EPSILON,
    LayoutEvent,
    LayoutPage,
    PageMetrics,
)
from octopus.render.core.source_timing import source_onsets
from octopus.render.layout_engine.group_projection import project_voice_groups
from octopus.render.layout_engine.hidden.hidden_stream_layout import reproject_temporary_events
from octopus.render.layout_engine.hidden.hidden_streams import event_duration_fraction
from octopus.render.layout_engine.legacy_cell_projection import (
    reproject_legacy_cell_rows,
)
from octopus.render.layout_engine.lyric_rows import (
    _last_visible_row_lyric_events,
    _layout_empty_standalone_lyric_spacers,
)
from octopus.render.layout_engine.lyrics.lyric_selection import (
    associate_lyrics as _associate_lyrics,
)
from octopus.render.layout_engine.lyrics.lyrics import (
    _layout_lyrics,
)
from octopus.render.layout_engine.parallel_sustain import align_parallel_sustain_sentinel_rows
from octopus.render.layout_engine.rows.row_projection import project_short_plain_rows
from octopus.render.layout_engine.rows.row_signatures import shared_measure_durations_match
from octopus.render.layout_engine.shared_system.hidden_projection import (
    reproject_hidden_dsb_events,
)
from octopus.render.layout_engine.shared_system.models import SharedSystemRequest
from octopus.render.layout_engine.shared_system.parallel_refrain import (
    align_parallel_refrain_rows,
)
from octopus.render.layout_engine.streams import split_events_into_measures
from octopus.render.layout_engine.streams import uses_compound_meter as _uses_compound_meter
from octopus.render.layout_engine.system_lyric_authority import (
    _collect_system_lyric_authorities,
)
from octopus.render.layout_engine.system_preparation import _prepare_system_layout
from octopus.render.layout_engine.visibility import is_synthetic_hidden_rest_placeholder
from octopus.render.layout_engine.voice import _layout_system_voices
from octopus.render.layout_engine.voice_braces import (
    collect_voice_braces as _collect_voice_braces,
)


def _layout_system(
    *,
    model: ScoreModel,
    page_index: int,
    system_index: int,
    system: SystemModel,
    metrics: PageMetrics,
    layout: LayoutPage,
    page_uses_legacy_intrinsic_grid: bool,
    current_y: float,
    visual_line: int,
    previous_visible_lyric_events: list[LayoutEvent],
) -> tuple[float, int, list[LayoutEvent]]:
    system_event_start = len(layout.events)
    hidden_event_start = len(layout.hidden_events)
    lyric_start = len(layout.lyrics)

    def stamp_metadata() -> None:
        for event in layout.events[system_event_start:]:
            event.system_index = system_index
        for event in layout.hidden_events[hidden_event_start:]:
            event.system_index = system_index
        for lyric in layout.lyrics[lyric_start:]:
            if lyric.source_spans:
                lyric.system_index = system_index

    state = _prepare_system_layout(
        model=model,
        page_index=page_index,
        system_index=system_index,
        system=system,
        metrics=metrics,
        current_y=current_y,
        visual_line=visual_line,
    )
    if not any(state.visible_events_by_voice.values()):
        _layout_empty_standalone_lyric_spacers(layout, system, previous_visible_lyric_events)
        stamp_metadata()
        return (
            state.current_y + state.system_tail_height,
            visual_line,
            previous_visible_lyric_events,
        )
    _layout_system_voices(
        page_index=page_index,
        system=system,
        metrics=metrics,
        layout=layout,
        page_uses_legacy_intrinsic_grid=page_uses_legacy_intrinsic_grid,
        state=state,
    )
    system_note_start_x = state.system_note_start_x
    system_layout_events = layout.events[system_event_start:]
    system_hidden_events = layout.hidden_events[hidden_event_start:]
    # The shared-grid width must see the same lyric association the reference
    # renders: every C line attaches to the nearest preceding music line of
    # the whole system, stacking as verses on that row (oracle-verified
    # 2026-07-25 on AuldLangSyne-Choir p1 grids 0-1 and Edelweiss-Choir p3:
    # C1+C5 render under one Q row and drive its overflow, while the per-voice
    # model assignment Cn->Qn puts them on the wrong grid rows).
    lyrics = sorted(
        (lyric for voice in system.voices for lyric in voice.lyrics),
        key=lambda lyric: lyric.span.start.offset,
    )
    associations = _associate_lyrics(system.music_line_numbers, lyrics)
    grid_lyric_text_by_voice, system_verse_count, uses_ascii_dual_verse_dsb_system = (
        _collect_system_lyric_authorities(
            system, metrics, layout, state, system_layout_events, associations,
        )
    )
    request = SharedSystemRequest(
        events=system_layout_events,
        left=system_note_start_x,
        lyric_text_by_voice=state.shared_lyric_text_by_voice,
        lyric_gap_by_voice=state.shared_lyric_gap_by_voice,
        grace_raw_by_voice=state.shared_grace_raw_by_voice,
        system_row_count=state.system_rows,
        grid_lyric_text_by_voice=grid_lyric_text_by_voice,
        hidden_events=system_hidden_events,
    )
    protect_lyrics = _uses_compound_meter(metrics.time_sig) or uses_ascii_dual_verse_dsb_system
    shared_projection_plans = project_voice_groups(
        request, metrics, system.voice_groups, system_verse_count, protect_lyrics,
    )
    align_parallel_sustain_sentinel_rows(system_layout_events)
    align_parallel_refrain_rows(system_layout_events)
    reproject_hidden_dsb_events(system_hidden_events, shared_projection_plans)
    reproject_legacy_cell_rows(
        system_layout_events,
        left=system_note_start_x,
        right=state.right,
    )
    if len(system.voices) == 1 or (
        all(not voice.lyrics and voice.voice != 0 for voice in system.voices)
    ):
        project_short_plain_rows(
            system_layout_events, left=system_note_start_x, right=state.right,
            marks=layout.marks, multi_voice=len(system.voices) > 1,
            lyric_text_by_voice=grid_lyric_text_by_voice,
        )
    else:
        for voice_index, voice in enumerate(system.voices):
            if voice.voice == 0:
                project_short_plain_rows(
                    [item for item in system_layout_events if item.voice == voice_index],
                    left=metrics.note_start_x, right=state.right,
                    lyric_text_by_voice=grid_lyric_text_by_voice,
                )
        for group in system.voice_groups:
            if len(group.rows) < 2 or any(row.voice == 0 for row in group.rows):
                continue
            source_lines = {row.source_line for row in group.rows}
            project_short_plain_rows(
                [item for item in system_layout_events
                 if item.event.span.start.line in source_lines],
                left=system_note_start_x, right=state.right, marks=layout.marks,
                multi_voice=True, lyric_text_by_voice=grid_lyric_text_by_voice,
            )
    for group in system.voice_groups:
        if group.is_multi_voice:
            _align_measures([
                [i for i in system_layout_events if i.event.span.start.line == line]
                for line in group.source_lines
            ], system_hidden_events)
    reproject_temporary_events(
        system, system_layout_events, system_hidden_events,
        page_index=page_index, metrics=metrics,
    )
    system_line_start = state.system_line_start
    _collect_voice_braces(
        layout,
        system,
        system_layout_events,
        system_note_start_x,
    )
    _layout_lyrics(
        layout,
        system,
        system_line_start,
        state.system_rows,
        associations,
    )
    stamp_metadata()
    current_y = state.max_voice_y + state.system_tail_height
    previous_visible_lyric_events = _last_visible_row_lyric_events(
        layout,
        system_line_start,
        state.system_rows,
    )
    visual_line += state.system_rows
    return current_y, visual_line, previous_visible_lyric_events


def _align_measures(rows: list[list[LayoutEvent]], hidden: list[LayoutEvent]) -> None:
    """Share measure boundaries and place equal written onsets in one column."""
    barline, spacer = MusicTokenKind.BARLINE, MusicTokenKind.HIDDEN_REST
    if any(not r or r[-1].event.kind != barline or len({i.line for i in r}) != 1 for r in rows):
        return
    # A zero-width opener and a padded opener specify different first-note positions.
    if len({row[0].x == row[1].x for row in rows
            if len(row) > 1 and row[0].event.kind == barline}) > 1:
        return
    parts = [split_events_into_measures(row) for row in rows]
    if len(set(map(len, parts))) != 1:
        return
    blocked = any(i.block for row in rows for i in row)
    # Only generated padding can complete unequal measures for alignment.
    fixed = blocked or any(
        not shared_measure_durations_match(mm)
        and (len(rows) != 2 or not any(
            len(m) > 1 and is_synthetic_hidden_rest_placeholder(m[-2].event) for m in mm
        ))
        for mm in zip(*parts, strict=True)
    )
    for measure in zip(*parts, strict=True):
        if min(map(len, measure)) < 2 or any(
            i.block not in (None, "dsb-tail") for m in measure for i in m
        ):
            continue
        # One interior spacer reserves a gap without advancing the musical onset.
        gaps = [
            (m[j - 1], item, m[j + 1]) for m in measure
            for j, item in enumerate(m[:-2]) if item.event.kind == spacer
        ]
        if gaps:
            if blocked or any(m[0].event.kind == spacer for m in measure) or any(
                a.event.kind == spacer or b.event.kind == spacer or event_duration_fraction(i.event)
                for a, i, b in gaps
            ):
                continue
            measure = tuple([i for i in m[:-2] if i.event.kind != spacer] + m[-2:] for m in measure)
        left = max(m[0].x for m in measure)
        right = max(m[-1].x for m in measure)
        # Reuse established boundaries. Unequal voices can have distinct entries.
        if fixed and any(left - m[0].x > GEOMETRY_EPSILON or right - m[-1].x > GEOMETRY_EPSILON
                         for m in measure):
            continue
        timelines = [source_onsets(m) for m in measure]
        end = max(line[-1][0] for line in timelines)
        by_time: dict[Fraction, list[LayoutEvent]] = {}
        for line in timelines:
            bar, pad = line[-1][1], line[-2][1]
            line[-1] = end, bar
            if pad.event.kind == spacer and pad.x == bar.x:
                line[-2] = end, pad
            for beat, item in line:
                by_time.setdefault(beat, []).append(item)
        # A temporary row can follow existing columns only if every onset is covered.
        overlays = [
            source_onsets([i for i in hidden if i.block == "dsb-hidden"
                           and (i.voice, i.line, i.slot) == (m[0].voice, m[0].line, m[0].slot)])
            for m in measure if m[-1].block == "dsb-tail"
        ]
        if any(not line or line[-1][1].event.kind != barline or line[-1][0] != end
               or any(o not in by_time or i.event.kind in (barline, spacer) for o, i in line[:-1])
               for line in overlays):
            continue
        visible = ([i.x for i in col if i.event.kind != spacer] for col in by_time.values())
        if not any(xs and max(xs) - min(xs) > GEOMETRY_EPSILON for xs in visible):
            for line in overlays:
                for o, item in line[:-1]:
                    item.x = next((i.x for i in by_time[o] if i.event.kind != spacer), item.x)
            continue
        for line in overlays:
            for o, item in line[:-1]:
                by_time[o].append(item)
        beats = sorted(by_time)
        columns = {beat: i for i, beat in enumerate(beats)}
        # Share each existing gap across the onset intervals it covers.
        steps = [0.0] * (len(beats) - 1)
        for line in timelines:
            for (a, x), (b, y) in pairwise(line):
                i, j = columns[a], columns[b]
                for k in range(i, j):
                    steps[k] = max(steps[k], (y.x - x.x) / (j - i))
        if right <= left or not steps or min(steps) <= 0:
            continue
        # Keep the narrowest original gap when the union still has room for it.
        width = right - left
        minimum = min(y.x - x.x for m in measure for x, y in pairwise(m))
        if min(steps) * width < minimum * sum(steps):
            floor = min(minimum, width / len(steps))
            surplus = [max(0.0, step - floor) for step in steps]
            scale = (width - floor * len(steps)) / (sum(surplus) or 1)
            steps = [floor + extra * scale for extra in surplus]
        unit = width / sum(steps)
        for beat, pos in zip(beats, accumulate(steps, initial=0.0), strict=True):
            for item in by_time[beat]:
                item.x = left + unit * pos
        for previous, gap, following in gaps:
            gap.x = (previous.x + following.x) / 2

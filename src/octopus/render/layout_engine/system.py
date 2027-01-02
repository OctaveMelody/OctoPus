"""Coordinate voice layout, shared projection, braces, and lyrics for a system."""

from __future__ import annotations

from fractions import Fraction
from functools import partial
from itertools import accumulate, chain, pairwise

from octopus.parser.ast import MusicTokenKind
from octopus.render.core.layout_types import GEOMETRY_EPSILON, LayoutEvent, LayoutPage
from octopus.render.core.source_timing import project_source_onset, source_onsets

from .group_projection import project_voice_groups
from .hidden.hidden_stream_layout import reproject_temporary_events
from .hidden.hidden_streams import event_duration_fraction
from .lyrics.lyric_selection import _source_rows, associate_lyrics
from .lyrics.lyrics import _layout_empty_standalone_lyric_spacers, _layout_lyrics
from .parallel_sustain import align_parallel_sustain_sentinel_rows
from .rows.row_projection import project_short_plain_rows
from .rows.row_signatures import row_event_onsets, shared_measure_durations_match
from .shared_system.hidden_projection import reproject_hidden_dsb_events
from .shared_system.models import SharedSystemRequest
from .streams import split_events_into_measures
from .streams import uses_compound_meter as _uses_compound_meter
from .system_lyric_authority import _collect_system_lyric_authorities
from .system_state import _SystemLayoutState
from .visibility import is_synthetic_hidden_rest_placeholder as is_padding
from .voice import _layout_system_voices
from .voice_braces import collect_voice_braces as _collect_voice_braces


def _layout_system(
    layout: LayoutPage, state: _SystemLayoutState, system_index: int, carry: list[LayoutEvent],
) -> list[LayoutEvent]:
    """Place one prepared system and pass its final lyric hosts to the next."""
    system, metrics = state.system, state.metrics
    lyrics = sorted(
        (lyric for voice in system.voices for lyric in voice.lyrics),
        key=lambda lyric: lyric.span.start.offset,
    )
    if not any(state.visible_events_by_voice.values()):
        _layout_empty_standalone_lyric_spacers(layout, lyrics, carry)
        return carry
    start, hidden_start = len(layout.events), len(layout.hidden_events)
    lyric_start = len(layout.lyrics)
    _layout_system_voices(layout, state)
    events = layout.events[start:]
    hidden = layout.hidden_events[hidden_start:]
    # Projection moves these events in place. Keep source rows distinct from visual chunks.
    by_line = _source_rows(events)
    # Each C line belongs to the nearest preceding Q line, even across voice numbers.
    associations = associate_lyrics(system.music_line_numbers, lyrics)
    grid_lyrics, verses, ascii_dual = _collect_system_lyric_authorities(
        layout, state, events, by_line, associations,
    )
    left, voices = state.system_note_start_x, system.voices
    request = SharedSystemRequest(
        events=events, left=left, hidden_events=hidden, system_row_count=state.system_rows,
        lyric_text_by_voice=state.shared_lyric_text_by_voice,
        lyric_gap_by_voice=state.shared_lyric_gap_by_voice,
        grace_raw_by_voice=state.shared_grace_raw_by_voice,
        grid_lyric_text_by_voice=grid_lyrics,
    )
    compound = _uses_compound_meter(metrics.time_sig)
    groups = system.voice_groups
    plans = project_voice_groups(request, metrics, groups, verses, compound or ascii_dual)
    align_parallel_sustain_sentinel_rows(events)
    reproject_hidden_dsb_events(hidden, plans)
    short = partial(project_short_plain_rows, right=state.right, lyric_text_by_voice=grid_lyrics)
    if len(voices) == 1 or all(v.voice != 0 and not v.lyrics for v in voices):
        short(events, left=left, marks=layout.marks, multi_voice=len(voices) > 1)
    else:
        for i, voice in enumerate(voices):
            if voice.voice == 0:
                short([e for e in events if e.voice == i], left=metrics.note_start_x)
        for group in groups:
            if len(group.rows) >= 2 and all(row.voice != 0 for row in group.rows):
                lines = set(group.source_lines)
                members = [e for e in events if e.event.span.start.line in lines]
                short(members, left=left, marks=layout.marks, multi_voice=True)
    pending: list[tuple[_Timeline, _Timeline]] = []
    for group in groups:
        if group.is_multi_voice:
            rows = [by_line.get(line, []) for line in group.source_lines]
            _align_measures(rows, hidden, compound, pending, lyricless=not lyrics)
    reproject_temporary_events(
        system, events, hidden,
        page_index=state.page_index, metrics=metrics,
    )
    for line, grid in pending:
        for o, item in line:
            item.x = project_source_onset(o, item.event.kind, grid)[0]
    _collect_voice_braces(layout, system, events, left)
    _layout_lyrics(layout, system, by_line, associations)
    for item in chain(events, hidden):
        item.system_index = system_index
    for lyric in layout.lyrics[lyric_start:]:
        if lyric.source_spans:
            lyric.system_index = system_index
    last = max((item.line for item in events), default=None)
    return [item for item in events if item.line == last]


_Timeline = list[tuple[Fraction, LayoutEvent]]


def _share_interior_onset(a: list[LayoutEvent], b: list[LayoutEvent]) -> bool:
    return not set(row_event_onsets(a)[1:-1]).isdisjoint(row_event_onsets(b)[1:-1])


def _align_measures(
    rows: list[list[LayoutEvent]], hidden: list[LayoutEvent], compound: bool,
    pending: list[tuple[_Timeline, _Timeline]], *, lyricless: bool,
) -> None:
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
    blocks = {i.block for row in rows for i in row if i.block}
    measures = list(zip(*parts, strict=True))
    padded = {n for n, mm in enumerate(measures) if any(
        len(m) > 1 and is_padding(m[-2].event) for m in mm
    )}
    # Plain pairs can share written bars without manufacturing time or an editor slot.
    plain = len(rows) == 2 and lyricless and not (compound or blocks or hidden) and all(
        len(m) > 1 and m[-1].event.code == "|" and all(
            not (i.event.accidental or i.event.grace_reservation or i.event.decorations)
            and (i.event.kind != spacer or i is m[-2] and is_padding(i.event))
            for i in m[:-1]
        ) for row in parts for m in row
    )
    # An opening attack alone cannot establish shared boundaries in unequal measures.
    fixed = bool(blocks - {"dsb-tail"}) or any(
        (len(rows) != 2 or n not in padded) and not shared_measure_durations_match(mm)
        and (not plain or not _share_interior_onset(mm[0], mm[1]))
        for n, mm in enumerate(measures)
    )
    # Only complete leading measures with matching written boundaries can borrow peer columns.
    leading: dict[int, list[_Timeline]] = {}
    for row in rows:
        upper = [i for i in hidden if i.block == "dsb-hidden"
                 and i.event.span.start.line == row[0].event.span.start.line
                 and i.event.span.start.offset < row[0].event.span.start.offset]
        for n, block in enumerate(split_events_into_measures(upper)):
            if (n >= len(measures) or block[-1].event.kind != barline
                    or not shared_measure_durations_match([block, *measures[n]])):
                break
            leading.setdefault(n, []).append(source_onsets(block))
    for n, measure in enumerate(measures):
        simple = not compound
        for row in measure:
            if meter := row[-1].event.code.partition("'p:")[2]:
                compound = _uses_compound_meter(meter.partition("'")[0])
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
            if blocks or any(m[0].event.kind == spacer for m in measure) or any(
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
        # Match complete temporary rows to the final visible onset grid.
        overlays = [
            source_onsets([i for i in hidden if i.block == "dsb-hidden"
                           and (i.voice, i.line, i.slot) == (m[0].voice, m[0].line, m[0].slot)])
            for m in measure if m[-1].block == "dsb-tail"
        ]
        overlays.extend(leading.get(n, []))
        if any(not line or line[-1][1].event.kind != barline or line[-1][0] != end
               or any(o >= end or i.event.kind in (barline, spacer) for o, i in line[:-1])
               for line in overlays):
            continue
        beats = sorted(by_time)
        visible = {o: [i for i in by_time[o] if i.event.kind != spacer] for o in beats}
        if overlays:
            grid = [(o, i) for o, items in visible.items() for i in items]
            pending.extend((line, grid) for line in overlays)
        xs = [[i.x for i in items] for items in visible.values() if items]
        equal = all(max(col) - min(col) <= GEOMETRY_EPSILON for col in xs)
        ordered = (col[0] for col in xs)
        if equal and (not (plain or n in padded or n in leading)
                      or all(x + GEOMETRY_EPSILON < y for x, y in pairwise(ordered))):
            continue
        columns = {beat: i for i, beat in enumerate(beats)}
        # Share each existing gap across the onset intervals it covers.
        steps = [0.0] * (len(beats) - 1)
        written = steps.copy()
        spans: set[int] = set()
        closing_rest = None
        runs: set[int] = set()
        for line in timelines:
            count = 0
            for (a, x), (b, y) in pairwise(line):
                i, j = columns[a], columns[b]
                exact = event_duration_fraction(x.event) == b - a
                count = count + 1 if exact and j == i + 1 and b - a == Fraction(1, 4) else 0
                if j == i + 1:
                    written[i] = max(written[i], y.x - x.x)
                    if count >= 4 and simple and b % 1 == 0:
                        runs.add(i - 1)
                elif (exact and j == i + 2 and 2 * beats[i + 1] == a + b
                      and x.event.kind in (MusicTokenKind.NOTE, MusicTokenKind.REST)):
                    spans.add(i)
                    if y.event.kind == barline and x.event.kind == MusicTokenKind.REST:
                        closing_rest = i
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
        # Move excess after a written subdivision without squeezing accidentals.
        for i in sorted(spans):
            gap = written[i]
            if i in runs and abs(steps[i - 2] - steps[i - 1]) < GEOMETRY_EPSILON:
                gap = max(gap, steps[i - 1])
            elif i != closing_rest:
                continue
            if 0 < gap < steps[i]:
                steps[i + 1] += steps[i] - gap
                steps[i] = gap
        # A silent final column needs no gap to the bar when restoring onset order.
        if equal and all(is_padding(i.event) for i in by_time[beats[-2]]):
            steps[-1] = 0.0
        unit = width / sum(steps)
        for beat, pos in zip(beats, accumulate(steps, initial=0.0), strict=True):
            for item in by_time[beat]:
                item.x = left + unit * pos
        for previous, gap, following in gaps:
            gap.x = (previous.x + following.x) / 2

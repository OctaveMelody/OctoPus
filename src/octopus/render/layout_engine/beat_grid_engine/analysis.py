"""Partition voice events into floating or exact onset-based beat grids."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from fractions import Fraction
from itertools import chain, islice

from octopus.normalization.types import MusicEvent
from octopus.parser.ast import MusicTokenKind
from octopus.render.layout_engine.beat_grid_engine.grace import (
    grace_requires_host_timing,
)
from octopus.render.layout_engine.beat_grid_engine.lyrics import (
    _associated_overflow,
    lyric_overflow,
)
from octopus.render.layout_engine.beat_grid_engine.spacing import (
    duration_beats,
    duration_fraction,
)
from octopus.render.layout_engine.beat_grid_engine.types import (
    SYLLABLE_KINDS,
    TIMED_KINDS,
    BeatShape,
    Line,
    LyricTextByEvent,
    Measure,
    _ExactGridItem,
    _ExactLine,
    _ExactMeasure,
)


def analyze_line(events: Sequence[MusicEvent], overflows: Sequence[float]) -> Line:
    """Return a line's measures for an event stream.

    ``overflows`` holds one overflow per lyric syllable (in order); the
    syllable-consuming events index into it sequentially.
    """
    measures: Line = []
    beats: Measure = []
    lyrics = iter(overflows)
    elapsed = 0.0
    previous = None
    boundary = ""
    for event in events:
        if event.kind == MusicTokenKind.BARLINE:
            if beats:
                measures.append(beats)
            beats, elapsed, boundary = [], 0.0, ""
        elif event.kind in TIMED_KINDS:
            natural = int(elapsed + 1e-9)
            if not beats or boundary == "^" or (boundary != "~" and natural != previous):
                beats.append([])
            overflow = next(lyrics, 0.0) if event.kind in SYLLABLE_KINDS else 0.0
            beats[-1].append((event, overflow))
            previous = natural
            elapsed += duration_beats(event)
            boundary = (event.raw or "")[-1:]
    if beats:
        measures.append(beats)
    return measures


def analyze_line_with_lyric_text(
    events: Sequence[MusicEvent], lyric_text_by_event: LyricTextByEvent
) -> Line:
    """Use the widest associated verse, respecting skips and annotations."""

    def width(event: MusicEvent) -> float:
        texts = lyric_text_by_event.get((event.span.start.line, event.index), ())
        return max(map(lyric_overflow, texts), default=0.0)

    return analyze_line(events, [width(e) for e in events if e.kind in SYLLABLE_KINDS])


def _analyze_line_exact(
    events: Sequence[MusicEvent], lyric_text_by_event: LyricTextByEvent
) -> _ExactLine:
    """Analyze one row while retaining exact musical onsets."""
    measures: _ExactLine = []
    beats: _ExactMeasure = []
    elapsed = absolute = Fraction()
    previous = None
    boundary = ""
    for event in events:
        if event.kind == MusicTokenKind.BARLINE:
            # Preserve a leading empty measure for the opening barline.
            if beats or not measures:
                measures.append(beats)
            beats, elapsed, boundary = [], Fraction(), ""
            continue
        if event.kind not in TIMED_KINDS:
            continue
        duration = duration_fraction(event)
        natural = elapsed // 1
        # A pitched note crossing out of a partial beat anchors to the next one.
        if (
            event.kind == MusicTokenKind.NOTE
            and elapsed.denominator != 1
            and elapsed + duration > natural + 1
        ):
            natural += 1
        if not beats or boundary == "^" or (boundary != "~" and natural != previous):
            beats.append([])
        # Exact ties retain their host beat even across later natural boundaries.
        if boundary != "~":
            previous = natural
        tied = (event.code or "").endswith("~")
        beats[-1].append(
            _ExactGridItem(event, _associated_overflow(event, lyric_text_by_event), absolute, tied)
        )
        elapsed += duration
        absolute += duration
        boundary = "~" if tied else "^" if (event.raw or "").endswith("^") else ""
    if beats:
        measures.append(beats)
    return measures


def singleton_exact_beat_columns(
    events: Sequence[MusicEvent],
) -> tuple[MusicEvent, ...] | None:
    """Return each exact beat column's sole source event when ownership is complete.

    The exact analyzer partitions timed events but does not model joint tuplet
    ownership. Such measures therefore remain ineligible for single-owner
    column decisions, including tuplets opened before the measured slice.
    """
    if any(
        event.kind == MusicTokenKind.TUPLET_START
        or any(":tuplet:" in role for role in event.construct_roles)
        or grace_requires_host_timing(event)
        for event in events
    ):
        return None
    timed = tuple(event for event in events if duration_fraction(event) > 0)
    if not timed or any(event.kind not in TIMED_KINDS for event in timed):
        return None

    measures = _analyze_line_exact(events, {})
    if len(measures) != 1 or not measures[0] or any(len(beat) != 1 for beat in measures[0]):
        return None
    owners = tuple(beat[0].event for beat in measures[0])
    if len(owners) != len(timed) or {id(event) for event in owners} != {
        id(event) for event in timed
    }:
        return None
    return owners


def four_voice_majority_beat_shape(
    rows: Sequence[Sequence[MusicEvent]],
) -> BeatShape | None:
    """Return the majority beat partition for one measured four-row shape.

    A source row can have the same timed-event counts as its siblings while a
    fractional duration makes one local beat boundary fall later.  The
    reference keeps the three-row majority partition for that topology.  This
    helper only recognizes the narrow, lossless form: four rows, three equal
    exact shapes, one shape with one additional beat in one measure, and equal
    timed-event counts per measure.  It returns no shape for any other rhythm.
    """
    if len(rows) != 4 or any(not row for row in rows):
        return None
    shapes = Counter(
        tuple(tuple(map(len, measure)) for measure in _analyze_line_exact(row, {})) for row in rows
    )
    if len(shapes) != 2:
        return None
    (majority, count), (outlier, _) = shapes.most_common()
    if count != 3 or len(majority) != len(outlier):
        return None
    differences = []
    for main, other in zip(majority, outlier, strict=True):
        if sum(main) != sum(other):
            return None
        if len(main) != len(other):
            differences.append(len(other) - len(main))
    return majority if differences == [1] else None


def _repartition_exact_lines(
    exact_lines: Sequence[_ExactLine], target_shape: BeatShape
) -> list[_ExactLine]:
    """Apply a validated majority beat partition without changing event order."""
    repartitioned: list[_ExactLine] = []
    for line in exact_lines:
        if len(line) != len(target_shape):
            return list(exact_lines)
        new_line: _ExactLine = []
        for measure, target_beats in zip(line, target_shape, strict=True):
            if sum(map(len, measure)) != sum(target_beats):
                return list(exact_lines)
            items = chain.from_iterable(measure)
            new_line.append([list(islice(items, n)) for n in target_beats])
        repartitioned.append(new_line)
    return repartitioned

"""Complete, source-driven placement of temporary accompaniment streams."""

from __future__ import annotations

from fractions import Fraction
from itertools import chain

from octopus.normalization.types import MusicEvent, SemanticConstruct
from octopus.parser.ast import MusicTokenKind
from octopus.render.core.layout_types import LayoutEvent, PageMetrics
from octopus.render.core.layout_widths import MEASURE_GAP, NOTE_WIDTH
from octopus.render.layout_engine.streams import split_events_into_measures

from .hidden_streams import (
    bz_gap_owners,
    bz_spans,
    event_duration_fraction,
    target_slot_at_or_after_onset,
)


def bz_target_source_lines(
    visible_events: list[MusicEvent],
    events: tuple[MusicEvent, ...],
    constructs: tuple[SemanticConstruct, ...],
) -> frozenset[int]:
    """Find melody rows that need room above them for a BZ stream."""
    result: set[int] = set()
    for block, measure_count, _ in bz_spans(events, constructs):
        following = [
            event for event in visible_events
            if event.span.start.offset >= block.source_span.end.offset
        ]
        for measure in split_events_into_measures(following)[:measure_count]:
            result.update(event.span.start.line for event in measure)
    return frozenset(result)


def bz_spill_placeholder_owner_spans(
    visible_events: list[MusicEvent],
    events: tuple[MusicEvent, ...],
    constructs: tuple[SemanticConstruct, ...],
    laid_out: list[LayoutEvent],
) -> frozenset[tuple[int, int]]:
    """Find source owners of BZ placeholders beyond every overlay target measure.

    Placeholder insertion follows the first half of each hidden stream's visible
    events on the source line. The overlay itself covers as many following
    measures as the hidden stream contains. Only owners outside all such covered
    measures are eligible for reserve transfer.
    """
    candidates: set[int] = set()
    covered: set[int] = set()
    for block, measures, count in bz_spans(events, constructs):
        if not count or block.end_event_index is None:
            continue
        candidates.update(bz_gap_owners(visible_events, block, count, source_only=True))
        covered.update(
            item.event.index for measure in _target_measures(block, laid_out)[:measures]
            for item in measure if item.event.index >= 0
        )
    spill = candidates - covered
    spans = {e.index: e.span for e in visible_events if e.index in spill} if spill else {}
    return frozenset((span.start.offset, span.end.offset) for span in spans.values())


def layout_bz_events(
    block: SemanticConstruct,
    hidden: list[MusicEvent],
    laid_out: list[LayoutEvent],
    *,
    page_index: int,
    voice: int,
    metrics: PageMetrics,
    preserve_legacy_slots: bool = True,
) -> list[LayoutEvent]:
    """Retain every BZ event, preserving established complete-slot placement."""
    targets = _target_measures(block, laid_out)
    hidden_measures = split_events_into_measures(hidden)
    if not targets or not hidden_measures:
        return []
    result: list[LayoutEvent] = []
    block_index = 0
    single = len(hidden_measures) == 1
    # Preserve excess accompaniment measures on the final available host span.
    if len(hidden_measures) > len(targets):
        last = len(targets) - 1
        hidden_measures[last:] = [list(chain.from_iterable(hidden_measures[last:]))]
    for index, (measure, target) in enumerate(zip(hidden_measures, targets, strict=False)):
        slots = [i for i in target if i.event.kind != MusicTokenKind.BARLINE]
        previous_target = targets[index - 1][-1] if index > 0 else None
        empty_left = (
            previous_target.x + MEASURE_GAP
            if previous_target is not None and previous_target.line == target[0].line
            else metrics.note_start_x
        )
        closing = measure[-1].kind == MusicTokenKind.BARLINE
        count = len(measure) - int(closing)
        legacy = (
            preserve_legacy_slots
            and single
            and bool(slots)
            and count <= len(slots)
            and all(item.line == slots[0].line for item in slots)
            and slots[0].event.span.start.line == block.source_span.end.line
            and slots[0].event.raw != "{bz-host-placeholder}"
        )
        if legacy:
            positions = [(item.x, item) for item in slots[:count]]
            if closing and target[-1].event.kind == MusicTokenKind.BARLINE:
                positions.append((target[-1].x, target[-1]))
            elif closing:
                measure = measure[:-1]
        else:
            positions = _duration_positions(measure, target, metrics, empty_left=empty_left)
        measure_start = len(result)
        for event, (x, anchor) in zip(measure, positions, strict=True):
            block_index += event.kind != MusicTokenKind.BARLINE
            result.append(LayoutEvent(
                event, x, anchor.y - 40.0, page_index, voice, anchor.line, anchor.slot,
                block="bz-hidden", block_index=block_index,
            ))
        _assign_stream_slots(result[measure_start:], target, legacy=legacy)
    return result


def _target_measures(
    block: SemanticConstruct, laid_out: list[LayoutEvent],
) -> list[list[LayoutEvent]]:
    events = sorted(
        (i for i in laid_out if i.event.span.start.offset >= block.source_span.end.offset),
        key=lambda item: (item.line, item.x, item.slot),
    )
    # Only the final generated row end can serve as a source boundary.
    return split_events_into_measures([
        item for i, item in enumerate(events)
        if i + 1 == len(events) or item.event.index >= 0
        or item.event.kind != MusicTokenKind.BARLINE
    ])


def _duration_positions(
    events: list[MusicEvent], target: list[LayoutEvent], metrics: PageMetrics,
    *, empty_left: float,
) -> list[tuple[float, LayoutEvent]]:
    tail = target[-1] if target[-1].event.kind == MusicTokenKind.BARLINE else None
    if all(event.kind == MusicTokenKind.BARLINE for event in events):
        anchor = tail or target[-1]
        return [(anchor.x, anchor)] * len(events)
    bare_target = bool(tail and len(target) == 1)
    notes = target[:-1] if tail and not bare_target else target
    musical = [item for item in notes if item.block != "bz-placeholder"] or notes
    duration = sum((event_duration_fraction(event) for event in events), Fraction(0))
    if duration <= 0:
        duration = Fraction(len(events))
    right = tail.x if tail else min(
        float(metrics.width - metrics.margin_right + 3), notes[-1].x + NOTE_WIDTH
    )
    anchors: list[tuple[Fraction, float, LayoutEvent]] = []
    onset = Fraction(0)
    for item in musical:
        anchors.append((onset, item.x, item))
        onset += event_duration_fraction(item.event)
    target_duration = onset if onset > 0 else Fraction(1)
    if bare_target or all(item.event.raw == "{bz-host-placeholder}" for item in musical):
        left = empty_left if bare_target or musical[0].x >= right else musical[0].x
        left = max(metrics.note_start_x, min(left, right - NOTE_WIDTH))
        anchors = [(Fraction(0), left, musical[0])]
    anchors.append((target_duration, right, tail or notes[-1]))
    result: list[tuple[float, LayoutEvent]] = []
    onset = Fraction(0)
    for event in events:
        target_onset = onset * target_duration / duration
        if event.kind == MusicTokenKind.BARLINE and target_onset == target_duration and tail:
            result.append((tail.x, tail))
            continue
        segment = next(
            (index for index in range(len(anchors) - 1)
             if anchors[index + 1][0] > target_onset),
            len(anchors) - 2,
        )
        start, end = anchors[segment:segment + 2]
        width = end[0] - start[0]
        ratio = float((target_onset - start[0]) / width) if width > 0 else 0.0
        segment_right = (
            float(metrics.width - metrics.margin_right + 3)
            if end[2].line != start[2].line
            else end[1]
        )
        result.append((start[1] + ratio * (segment_right - start[1]), start[2]))
        onset += event_duration_fraction(event)
    return result


def _assign_stream_slots(
    hidden: list[LayoutEvent], target: list[LayoutEvent], *, legacy: bool,
) -> None:
    # Preserve the established one-quarter stream flush groups independently
    # from geometric interpolation and the renderer's explicit beam overrides.
    onset = Fraction(0)
    slots: list[tuple[Fraction, int]] = []
    for item in target:
        if item.event.kind != MusicTokenKind.BARLINE and item.block != "bz-placeholder":
            slots.append((onset, item.slot))
        if legacy or item.block != "bz-placeholder":
            onset += event_duration_fraction(item.event)
    group_slot: int | None = None
    bucket: int | None = None
    onset = Fraction(0)
    for item in hidden:
        if item.event.kind == MusicTokenKind.BARLINE:
            item.stream_slot = target[-1].slot
            group_slot, bucket = None, None
        else:
            current_bucket = int(onset // 1)
            if bucket != current_bucket:
                group_slot = target_slot_at_or_after_onset(slots, onset, default=item.slot)
                bucket = current_bucket
            item.stream_slot = group_slot
        onset += event_duration_fraction(item.event)

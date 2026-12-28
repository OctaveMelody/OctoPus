"""Hidden BZ/DSB stream layout coordination."""

from __future__ import annotations

from fractions import Fraction
from itertools import accumulate

from octopus.normalization.types import MusicEvent, SemanticConstruct, SystemModel
from octopus.parser.ast import MusicTokenKind
from octopus.render.core.layout_types import LayoutEvent, PageMetrics
from octopus.render.core.layout_widths import NOTE_WIDTH, event_duration_weight
from octopus.render.core.roles import hidden_slur_opener
from octopus.render.layout_engine.constructs import first_barline_after as _first_barline_after
from octopus.render.layout_engine.intrinsic.builder import build_legacy_intrinsic_profile
from octopus.render.layout_engine.spacing.system_spacing import DSB_INCOMING_CLEARANCE
from octopus.render.layout_engine.streams import dsb_stream_beat_unit, split_events_into_measures

from .bz_layout import layout_bz_events
from .hidden_streams import align_dsb_measure, block_events, outer_bz_constructs
from .leading_dsb import (
    is_leading_dsb_construct,
    layout_leading_dsb_events,
    leading_dsb_targets,
    lower_leading_dsb_targets,
    position_leading_dsb,
    upper_row,
)


def hidden_dsb_events_for_layout(
    events: tuple[MusicEvent, ...],
    constructs: tuple[SemanticConstruct, ...],
    laid_out: list[LayoutEvent],
    *,
    page_index: int,
    voice: int,
    beat_unit: Fraction,
    metrics: PageMetrics,
    bz_legacy_slots: bool = True,
) -> list[LayoutEvent]:
    source_by_index = {event.index: event for event in events}
    visible = {item.event.index for item in laid_out}
    hidden_events: list[LayoutEvent] = []
    bz_blocks = outer_bz_constructs(constructs)
    for construct in constructs:
        if construct.kind != "block" or construct.value not in {None, "bz", "dsb"}:
            continue
        if construct.value == "bz" and construct not in bz_blocks:
            continue
        hidden_block_events = [
            e for e in block_events(construct, source_by_index) if e.index not in visible
        ]
        if not any(e.kind != MusicTokenKind.BARLINE for e in hidden_block_events):
            continue

        if construct.value == "bz":
            hidden_events.extend(layout_bz_events(
                construct, hidden_block_events, laid_out,
                page_index=page_index, voice=voice, metrics=metrics,
                preserve_legacy_slots=bz_legacy_slots,
            ))
            continue

        if is_leading_dsb_construct(construct, (item.event for item in laid_out), constructs):
            hidden_events.extend(layout_leading_dsb_events(
                construct, hidden_block_events, laid_out, page_index=page_index, voice=voice,
            ))
            continue

        aligned = _measure_aligned_hidden_dsb_events(
            construct, hidden_block_events, laid_out, page_index=page_index, voice=voice,
            beat_unit=beat_unit, metrics=metrics,
        )
        if aligned:
            hidden_events.extend(aligned)
            continue

        # An incomplete pairing still needs the entire upper melody, even a single note.
        start, end = construct.start_event_index, construct.end_event_index
        if start is None or end is None:
            continue
        origin = construct.source_span.start
        anchor = next((
            i for i in reversed(laid_out) if 0 <= i.event.index < start
            and i.event.span.start.line == origin.line and i.event.span.start.offset < origin.offset
        ), None)
        if anchor is None:
            continue
        tail = _first_barline_after(end, laid_out)
        right = tail.x if tail else next((
            i.x + NOTE_WIDTH for i in reversed(laid_out) if i.event.index > end
            and i.event.kind != MusicTokenKind.BARLINE and _after_block(i, construct)
        ), None)
        if right is None or right <= anchor.x:
            continue
        notes = [e for e in hidden_block_events if e.kind != MusicTokenKind.BARLINE]
        items = upper_row(notes, anchor, page_index, voice)
        weights = [event_duration_weight(i) for i in [anchor, *items]]
        total = sum(weights)
        if total <= 0:
            continue
        _position_upper(items, anchor.x, right - anchor.x, weights[:-1], total)
        hidden_events.extend(items)
    return hidden_events


def lower_aligned_visible_dsb_targets(
    events: tuple[MusicEvent, ...],
    constructs: tuple[SemanticConstruct, ...],
    laid_out: list[LayoutEvent],
    generated_tails: list[LayoutEvent],
) -> None:
    """Lower visible measures paired with an already-positioned upper DSB stream."""

    source_by_index = {event.index: event for event in events}
    shifted_items: set[int] = set()

    def lower(item: LayoutEvent) -> None:
        if id(item) not in shifted_items:
            item.y += DSB_INCOMING_CLEARANCE
            shifted_items.add(id(item))

    for construct in constructs:
        if construct.kind != "block" or construct.value not in {None, "dsb"}:
            continue
        hidden_block_events = block_events(construct, source_by_index)
        if not any(e.kind != MusicTokenKind.BARLINE for e in hidden_block_events):
            continue
        if is_leading_dsb_construct(construct, (item.event for item in laid_out), constructs):
            lower_leading_dsb_targets(construct, hidden_block_events, laid_out, shifted_items)
            continue
        hidden_measures = split_events_into_measures(hidden_block_events)
        target_measures = _following_visible_measures_after_construct(construct, laid_out)
        if len(target_measures) < len(hidden_measures):
            continue
        for upper, lower_row in zip(hidden_measures, target_measures, strict=False):
            keep_bar = construct.value == "dsb" and (
                len(hidden_measures) == 1 or upper[-1].kind != MusicTokenKind.BARLINE
            )
            for item in lower_row:
                if not keep_bar or item.event.kind != MusicTokenKind.BARLINE:
                    lower(item)
        if hidden_measures[-1][-1].kind != MusicTokenKind.BARLINE:
            for item in generated_tails:
                if (
                    item.block in {"dsb-placeholder", "dsb-tail"} and item.event.index < 0
                    and item.event.span.start.line == construct.source_span.end.line
                ):
                    lower(item)


def _measure_aligned_hidden_dsb_events(
    construct: SemanticConstruct,
    hidden_block_events: list[MusicEvent],
    laid_out: list[LayoutEvent],
    *,
    page_index: int,
    voice: int,
    beat_unit: Fraction,
    metrics: PageMetrics,
) -> list[LayoutEvent]:
    measures = split_events_into_measures(hidden_block_events)
    targets = _following_visible_measures_after_construct(construct, laid_out)
    if len(targets) < len(measures):
        return []
    result: list[LayoutEvent] = []
    for measure, target in zip(measures, targets, strict=False):
        width = target[-1].x - target[0].x
        if width <= 0:
            return []
        host = target[0]
        items = upper_row(measure, host, page_index, voice)
        weights = [event_duration_weight(i) for i in items[:-1]]
        total = sum(weights)
        if total <= 0:
            return []
        _justify_hidden_measure(items, host.x, width, weights, total, metrics)
        align_dsb_measure(items, target, beat_unit)
        result.extend(items)
    return result


def reproject_temporary_events(
    system: SystemModel,
    laid_out: list[LayoutEvent],
    hidden_events: list[LayoutEvent],
    *,
    page_index: int,
    metrics: PageMetrics,
) -> None:
    """Follow finalized host columns in place, one voice at a time."""
    if not hidden_events:
        return
    for voice_index, voice in enumerate(system.voices):
        hidden = [item for item in hidden_events if item.voice == voice_index]
        if not hidden:
            continue
        visible = [item for item in laid_out if item.voice == voice_index]
        tails = {
            (i.line, i.slot): i.x for i in visible
            if i.event.kind == MusicTokenKind.BARLINE and i.event.index < 0
            and i.block is None and i.projection_kind == "ordinary"
        }
        existing = {i.event.index: i for i in hidden if i.block == "dsb-hidden"}
        for construct in voice.constructs:
            if construct.kind != "block" or construct.value not in {None, "dsb"}:
                continue
            items = [existing[index] for index in construct.event_indices if index in existing]
            if is_leading_dsb_construct(construct, (i.event for i in visible), voice.constructs):
                if targets := leading_dsb_targets(construct, visible):
                    leading = [i for i in items
                               if i.event.span.start.line == construct.source_span.start.line]
                    leading.sort(key=lambda i: i.event.span.start.offset)
                    position_leading_dsb(leading, targets, initial=False)
            lines = {
                i.line for i in items if i.event.kind == MusicTokenKind.BARLINE
                and i.stream_slot is not None and tails.get((i.line, i.stream_slot), i.x) != i.x
            }
            if not lines:
                continue
            projected = _measure_aligned_hidden_dsb_events(
                construct, [item.event for item in items], visible,
                page_index=page_index, voice=voice_index,
                beat_unit=dsb_stream_beat_unit(metrics.time_sig), metrics=metrics,
            )
            for item in projected:
                if item.line in lines and (original := existing.get(item.event.index)) is not None:
                    original.x = item.x

        existing = {i.event.index: i for i in hidden if i.block == "bz-hidden"}
        for block in outer_bz_constructs(voice.constructs):
            events = [existing[i].event for i in block.event_indices if i in existing]
            projected = layout_bz_events(
                block, events, visible,
                page_index=page_index, voice=voice_index, metrics=metrics,
                preserve_legacy_slots=len(system.voices) == 1,
            )
            for replacement in projected:
                item = existing[replacement.event.index]
                item.x, item.y = replacement.x, replacement.y
                item.line, item.slot = replacement.line, replacement.slot
                item.stream_slot = replacement.stream_slot


def _position_upper(
    items: list[LayoutEvent], left: float, width: float, steps: list[float], total: float,
) -> None:
    unit = width / total
    for item, step in zip(items, steps, strict=True):
        left += step * unit
        item.x = left


def _justify_hidden_measure(
    items: list[LayoutEvent], left: float, width: float, weights: list[float],
    total: float, metrics: PageMetrics,
) -> None:
    if len(items) >= 4 and hidden_slur_opener(items[0].event, items[1].event):
        profile = build_legacy_intrinsic_profile(
            items, metrics=metrics, left=left, lyric_text_by_event={}
        )
        intervals = profile.interval_widths[1:]
        denominator = profile.denominator_for(intervals)
        if len(intervals) == len(items) - 3 and denominator > 0:
            _position_upper(items[:-1], left, width + 14.0, [0.0, 0.0, *intervals], denominator)
            items[-1].x = left + width
            return
    unit = width / total
    offsets = accumulate((weight * unit for weight in weights), initial=0.0)
    for item, offset in zip(items, offsets, strict=True):
        item.x = left + offset


def _after_block(item: LayoutEvent, construct: SemanticConstruct) -> bool:
    start, end = item.event.span.start, construct.source_span.end
    return start.line == end.line and start.offset >= end.offset


def _following_visible_measures_after_construct(
    construct: SemanticConstruct,
    laid_out: list[LayoutEvent],
) -> list[list[LayoutEvent]]:
    if construct.end_event_index is None:
        return []
    return split_events_into_measures([
        item for item in laid_out if _after_block(item, construct) and (
            item.event.index > construct.end_event_index
            or (item.event.index < 0 and (
                item.block in {"dsb-placeholder", "dsb-tail"}
                or item.event.kind == MusicTokenKind.BARLINE
            ))
        )
    ])


__all__ = [
    "hidden_dsb_events_for_layout",
    "lower_aligned_visible_dsb_targets",
]

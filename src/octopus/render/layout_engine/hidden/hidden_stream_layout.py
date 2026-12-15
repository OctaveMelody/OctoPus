"""Hidden BZ/DSB stream layout coordination."""

from __future__ import annotations

from fractions import Fraction
from itertools import pairwise
from math import fsum

from octopus.normalization.types import MusicEvent, SemanticConstruct, SystemModel
from octopus.parser.ast import MusicTokenKind
from octopus.render.core.layout_types import LayoutEvent, PageMetrics
from octopus.render.core.layout_widths import NOTE_WIDTH, event_duration_weight
from octopus.render.layout_engine.constructs import first_barline_after as _first_barline_after
from octopus.render.layout_engine.intrinsic.builder import build_legacy_intrinsic_profile
from octopus.render.layout_engine.rows.row_projection import (
    justify_measure_by_duration as _justify_measure_by_duration,
)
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
        construct_events = [
            event for event in hidden_block_events if event.kind != MusicTokenKind.BARLINE
        ]
        if not construct_events:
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

        anchor = _previous_visible_event(construct.start_event_index, construct, laid_out)
        tail = _first_barline_after(construct.end_event_index, laid_out)
        right = tail.x if tail else _synthetic_tail_x(construct, laid_out)
        if anchor is None or right is None or right <= anchor.x:
            continue
        # Interpolate from the preceding main-voice event, including its width.
        items = [
            LayoutEvent(e, 0.0, anchor.y - 28.0, page_index, voice, anchor.line, anchor.slot,
                        block="dsb-hidden")
            for e in construct_events
        ]
        weights = [event_duration_weight(anchor), *(event_duration_weight(i) for i in items)]
        total = sum(weights)
        if total <= 0:
            continue
        x = anchor.x
        unit = (right - anchor.x) / total
        for item, weight in zip(items, weights[:-1], strict=True):
            x += weight * unit
            item.x = x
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
        items = [
            LayoutEvent(event, 0.0, host.y - 28.0, page_index, voice, host.line, host.slot,
                        block="dsb-hidden")
            for event in measure
        ]
        for prev, item in pairwise(items):
            item.x = prev.x + event_duration_weight(prev)
        if items[-1].x <= items[0].x:
            return []
        _justify_hidden_measure(items, host.x, width, metrics=metrics)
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
        for construct in voice.constructs:
            if not is_leading_dsb_construct(
                construct, (i.event for i in visible), voice.constructs
            ):
                continue
            if targets := leading_dsb_targets(construct, visible):
                indices = set(construct.event_indices)
                leading = sorted(
                    (i for i in hidden if i.event.index in indices
                     and i.event.span.start.line == construct.source_span.start.line),
                    key=lambda i: i.event.span.start.offset,
                )
                position_leading_dsb(leading, targets, initial=False)

        tails = {
            (i.line, i.slot): i.x for i in visible
            if i.event.kind == MusicTokenKind.BARLINE and i.event.index < 0
            and i.block is None and i.projection_kind == "ordinary"
        }
        existing = {i.event.index: i for i in hidden if i.block == "dsb-hidden"}
        barlines = {
            i.event.index for i in existing.values()
            if i.event.kind == MusicTokenKind.BARLINE and i.stream_slot is not None
            and tails.get((i.line, i.stream_slot), i.x) != i.x
        }
        for construct in voice.constructs:
            if (
                construct.kind != "block" or construct.value not in {None, "dsb"}
                or barlines.isdisjoint(construct.event_indices)
            ):
                continue
            items = [existing[index] for index in construct.event_indices if index in existing]
            lines = {item.line for item in items if item.event.index in barlines}
            projected = _measure_aligned_hidden_dsb_events(
                construct, [item.event for item in items], visible,
                page_index=items[0].page_index, voice=voice_index,
                beat_unit=dsb_stream_beat_unit(metrics.time_sig), metrics=metrics,
            )
            for item in projected:
                if item.line in lines and (original := existing.get(item.event.index)) is not None:
                    original.x = item.x

        source = {event.index: event for event in voice.events}
        existing = {i.event.index: i for i in hidden if i.block == "bz-hidden"}
        for block in outer_bz_constructs(voice.constructs):
            events = [source[index] for index in block.event_indices if index in existing]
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


def _justify_hidden_measure(
    items: list[LayoutEvent],
    left: float,
    target_width: float,
    *,
    metrics: PageMetrics,
) -> None:
    """Project a hidden measure, excluding a suppressed leading sentinel."""

    natural_width = items[-1].x - items[0].x
    if _has_suppressed_leading_sentinel(items):
        profile = build_legacy_intrinsic_profile(
            items, metrics=metrics, left=left, lyric_text_by_event={}
        )
        visible_intervals = profile.interval_widths[1:]
        denominator = fsum((
            *visible_intervals, profile.terminal_width, profile.final_bar_width,
            profile.denominator_adjustment,
        ))
        if len(visible_intervals) == len(items) - 3 and denominator > 0:
            scale = (target_width + 14.0) / denominator
            items[0].x = left
            items[1].x = left
            cursor = left
            for item, width in zip(items[2:-1], visible_intervals, strict=True):
                cursor += width * scale
                item.x = cursor
            items[-1].x = left + target_width
            return
    _justify_measure_by_duration(items, left, target_width / natural_width)


def _has_suppressed_leading_sentinel(items: list[LayoutEvent]) -> bool:
    if len(items) < 4:
        return False
    first, second = items[:2]
    return (
        first.event.kind == MusicTokenKind.HIDDEN_REST
        and first.event.code.startswith("8")
        and second.event.kind == MusicTokenKind.NOTE
        and (
            any(
                ":slur:" in role and role.endswith(":start")
                for role in (*first.event.construct_roles, *second.event.construct_roles)
            )
            or "(" in second.event.code
        )
    )


def _following_visible_measures_after_construct(
    construct: SemanticConstruct,
    laid_out: list[LayoutEvent],
) -> list[list[LayoutEvent]]:
    if construct.end_event_index is None:
        return []
    following = [
        item
        for item in laid_out
        if (
            item.event.index > construct.end_event_index
            or (item.event.index < 0 and item.block in {"dsb-placeholder", "dsb-tail"})
            or (item.event.index < 0 and item.event.kind == MusicTokenKind.BARLINE)
        )
        and item.event.span.start.line == construct.source_span.end.line
        and item.event.span.start.offset >= construct.source_span.end.offset
    ]
    return split_events_into_measures(following)


def _synthetic_tail_x(construct: SemanticConstruct, laid_out: list[LayoutEvent]) -> float | None:
    if construct.end_event_index is None:
        return None
    for item in reversed(laid_out):
        event = item.event
        if (
            event.index > construct.end_event_index
            and event.span.start.line == construct.source_span.end.line
            and event.span.start.offset >= construct.source_span.end.offset
            and event.kind != MusicTokenKind.BARLINE
        ):
            return item.x + NOTE_WIDTH
    return None


def _previous_visible_event(
    event_index: int | None,
    construct: SemanticConstruct,
    laid_out: list[LayoutEvent],
) -> LayoutEvent | None:
    if event_index is None:
        return None
    return next((
        item for item in reversed(laid_out)
        if 0 <= item.event.index < event_index
        and item.event.span.start.line == construct.source_span.start.line
        and item.event.span.start.offset < construct.source_span.start.offset
    ), None)


__all__ = [
    "hidden_dsb_events_for_layout",
    "lower_aligned_visible_dsb_targets",
]

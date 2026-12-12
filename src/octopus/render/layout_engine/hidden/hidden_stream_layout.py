"""Hidden BZ/DSB stream layout coordination."""

from __future__ import annotations

from fractions import Fraction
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
from octopus.render.layout_engine.rows.row_projection import (
    split_row_into_measures as _split_row_into_measures,
)
from octopus.render.layout_engine.spacing.system_spacing import DSB_INCOMING_CLEARANCE
from octopus.render.layout_engine.streams import dsb_stream_beat_unit, split_events_into_measures

from .bz_layout import layout_bz_events
from .hidden_streams import align_dsb_measure, block_events, outer_bz_constructs
from .leading_dsb import (
    is_leading_dsb_construct,
    layout_leading_dsb_events,
    lower_leading_dsb_targets,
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
        for hidden_measure, target_measure in zip(
            hidden_measures,
            target_measures,
            strict=False,
        ):
            for item in target_measure:
                identity = id(item)
                if identity in shifted_items:
                    continue
                if (
                    item.event.kind == MusicTokenKind.BARLINE
                    and construct.value == "dsb"
                    and (
                        len(hidden_measures) == 1
                        or hidden_measure[-1].kind != MusicTokenKind.BARLINE
                    )
                ):
                    continue
                item.y += DSB_INCOMING_CLEARANCE
                shifted_items.add(identity)
        if hidden_measures[-1][-1].kind != MusicTokenKind.BARLINE:
            for item in generated_tails:
                identity = id(item)
                if (
                    identity in shifted_items
                    or item.block not in {"dsb-placeholder", "dsb-tail"}
                    or item.event.index >= 0
                    or item.event.span.start.line != construct.source_span.end.line
                ):
                    continue
                item.y += DSB_INCOMING_CLEARANCE
                shifted_items.add(identity)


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
        items = _natural_hidden_measure_layout(
            measure, target[0], page_index=page_index, voice=voice,
        )
        if items[-1].x <= items[0].x:
            return []
        _justify_hidden_measure(items, target[0].x, width, metrics=metrics)
        align_dsb_measure(items, target, beat_unit)
        result.extend(items)
    return result


def reproject_dsb_at_generated_row_ends(
    system: SystemModel,
    laid_out: list[LayoutEvent],
    hidden_events: list[LayoutEvent],
    metrics: PageMetrics,
) -> None:
    """Reproject overlays when plain-row layout moves their generated barline."""
    if not hidden_events:
        return
    tails = {
        (item.voice, item.line, item.slot): item
        for item in laid_out
        if item.event.kind == MusicTokenKind.BARLINE and item.event.index < 0
        and item.block is None and item.projection_kind == "ordinary"
    }
    if not tails:
        return
    by_voice: dict[int, dict[int, LayoutEvent]] = {}
    affected: dict[int, set[int]] = {}
    for item in hidden_events:
        if item.block != "dsb-hidden":
            continue
        by_voice.setdefault(item.voice, {})[item.event.index] = item
        if item.event.kind != MusicTokenKind.BARLINE or item.stream_slot is None:
            continue
        tail = tails.get((item.voice, item.line, item.stream_slot))
        if tail is not None and item.x != tail.x:
            affected.setdefault(item.voice, set()).add(item.event.index)
    for voice_index, barlines in affected.items():
        existing = by_voice[voice_index]
        visible = [item for item in laid_out if item.voice == voice_index]
        for construct in system.voices[voice_index].constructs:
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
            items,
            metrics=metrics,
            left=left,
            lyric_text_by_event={},
        )
        visible_intervals = profile.interval_widths[1:]
        denominator = fsum(
            (
                *visible_intervals,
                profile.terminal_width,
                profile.final_bar_width,
                profile.denominator_adjustment,
            )
        )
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
    return [measure for measure in _split_row_into_measures(following) if measure]


def _natural_hidden_measure_layout(
    events: list[MusicEvent],
    target: LayoutEvent,
    *,
    page_index: int,
    voice: int,
) -> list[LayoutEvent]:
    items: list[LayoutEvent] = []
    x = 0.0
    for event in events:
        items.append(LayoutEvent(
            event, x, target.y - 28.0, page_index, voice, target.line, target.slot,
            block="dsb-hidden",
        ))
        x += event_duration_weight(items[-1])
    return items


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

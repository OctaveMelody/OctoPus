"""Source-onset projection for temporary voices beginning a music row."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from fractions import Fraction

from octopus.normalization.types import MusicEvent, SemanticConstruct
from octopus.parser.ast import MusicTokenKind
from octopus.render.core.layout_types import LayoutEvent
from octopus.render.core.source_timing import (
    duration_fraction,
    project_source_onset,
    source_onsets,
)
from octopus.render.layout_engine.spacing.system_spacing import DSB_INCOMING_CLEARANCE


def is_leading_dsb_construct(
    construct: SemanticConstruct,
    visible_events: Iterable[MusicEvent],
    constructs: Sequence[SemanticConstruct],
) -> bool:
    """A sole row-leading block has no preceding main-stream musical anchor.

    Nested block ownership remains on the established layout path. An outer
    block includes its children's events, so treating both as independent
    leading streams would duplicate notes and advance their onsets twice.
    """
    return (
        construct.kind == "block"
        and construct.value in {None, "dsb"}
        and construct.source_span.start.line == construct.source_span.end.line
        and not any(
            other.kind == "block" and other is not construct
            and set(other.event_indices).intersection(construct.event_indices)
            for other in constructs
        )
        and not any(
            event.span.start.line == construct.source_span.start.line
            and event.span.start.offset < construct.source_span.start.offset
            for event in visible_events
        )
    )


def leading_dsb_targets(
    construct: SemanticConstruct, laid_out: Sequence[LayoutEvent]
) -> list[LayoutEvent]:
    """Return only written host events, excluding legacy spacing placeholders."""
    return sorted(
        (
            item for item in laid_out
            if item.event.index >= 0
            and item.event.span.start.line == construct.source_span.end.line
            and item.event.span.start.offset >= construct.source_span.end.offset
        ),
        key=lambda item: item.event.span.start.offset,
    )


def upper_row(
    events: Sequence[MusicEvent], host: LayoutEvent, page_index: int, voice: int,
) -> list[LayoutEvent]:
    return [
        LayoutEvent(e, 0.0, host.y - DSB_INCOMING_CLEARANCE, page_index, voice,
                    host.line, host.slot, block="dsb-hidden")
        for e in events
    ]


def layout_leading_dsb_events(
    construct: SemanticConstruct,
    hidden_events: Sequence[MusicEvent],
    laid_out: Sequence[LayoutEvent],
    *,
    page_index: int,
    voice: int,
) -> list[LayoutEvent]:
    targets = leading_dsb_targets(construct, laid_out)
    if not targets:
        return []
    items = upper_row(hidden_events, targets[0], page_index, voice)
    position_leading_dsb(items, targets, initial=True)
    return items


def position_leading_dsb(
    items: Sequence[LayoutEvent], targets: Sequence[LayoutEvent], *, initial: bool
) -> None:
    """Keep the original host identity when final columns move."""
    timeline = source_onsets(targets)
    for onset, item in source_onsets(items):
        x, target, exact = project_source_onset(onset, item.event.kind, timeline)
        item.x = x
        item.stream_slot = target.slot
        item.onset_slot = target.slot if exact else None
        item.onset_aligned = exact
        if initial:
            item.slot, item.line = target.slot, target.line
        else:
            item.projection_kind = target.projection_kind
            item.projection_scale = target.projection_scale


def lower_leading_dsb_targets(
    construct: SemanticConstruct,
    hidden_events: Sequence[MusicEvent],
    laid_out: Sequence[LayoutEvent],
    shifted_items: set[int],
) -> None:
    """Lower the covered source interval; an unfinished measure adds no time."""
    duration = sum((duration_fraction(event) for event in hidden_events), Fraction())
    closes_on_barline = bool(hidden_events) and hidden_events[-1].kind == MusicTokenKind.BARLINE
    targets = leading_dsb_targets(construct, laid_out)
    for onset, item in source_onsets(targets):
        # An open upper stream never owns the terminal host separator.
        bar = item.event.kind == MusicTokenKind.BARLINE
        if bar and item is targets[-1] and not closes_on_barline:
            continue
        covered = onset < duration or (closes_on_barline and bar and onset == duration)
        if covered and id(item) not in shifted_items:
            item.y += DSB_INCOMING_CLEARANCE
            shifted_items.add(id(item))

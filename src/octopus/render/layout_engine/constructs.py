"""Semantic-construct projection into layout objects."""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterable
from dataclasses import replace

from octopus.normalization.types import MusicEvent, SemanticConstruct
from octopus.render.core.layout_types import (
    LayoutConstruct,
    LayoutEvent,
    LayoutGrace,
    LayoutHairpinMark,
    LayoutMark,
    LayoutPage,
)

from ...parser.ast import MusicTokenKind
from ..svg_engine.slur_style import slur_uses_path as _slur_uses_path
from .hidden.leading_dsb import is_leading_dsb_construct
from .parenthesis_chains import project_parenthesis_chains


def collect_constructs(
    layout: LayoutPage,
    constructs: tuple[SemanticConstruct, ...],
    source_events: tuple[MusicEvent, ...],
    laid_out: list[LayoutEvent],
    hidden_events: list[LayoutEvent],
) -> None:
    by_index = {item.event.index: item for item in [*laid_out, *hidden_events]}
    source_by_index = {event.index: event for event in source_events}
    openers: list[int] | None = None
    if layout.metrics.lianyinxian_type != "2":
        constructs = project_parenthesis_chains(constructs, source_events, by_index)
    brackets = tuple(construct for construct in constructs if construct.kind == "bracket")
    for block in (construct for construct in constructs if construct.kind == "block"):
        _collect_block(layout, block, by_index, laid_out, constructs)

    for construct in constructs:
        if construct.render_suppressed:
            # Middle member of a shared-endpoint chain displaced by an
            # EOL-dangling outer span: the model keeps it for role and
            # signature stability, but layout (lanes, emission) must not see
            # it — the reference engraver never draws it.
            continue
        if construct.kind in {"tie", "slur", "tuplet", "bracket"}:
            _collect_line_construct(layout, construct, by_index)
            continue
        if construct.host_event_index is None or construct.start_event_index is None:
            continue
        host = by_index.get(construct.host_event_index)
        event = source_by_index.get(construct.start_event_index)
        if host is None or event is None:
            continue
        if construct.kind == "grace":
            layout.graces.append(LayoutGrace(host, event.raw, event.children))
        elif construct.kind in {"annotation", "decoration"}:
            mark = _mark_event_for_construct(event, construct)
            bracket = (
                _ending_label_bracket(construct, brackets, source_by_index)
                if mark.kind == MusicTokenKind.ANNOTATION else None
            )
            if bracket is not None and bracket.start_event_index is not None:
                anchor = by_index.get(bracket.start_event_index)
                if anchor is not None:
                    layout.marks.append(LayoutMark(
                        anchor, mark, "ending-label", ending_plus_count=bracket.ending_plus_count,
                    ))
                    continue
            # A detached opener between the host and modifier (1(.&f) lifts the mark.
            if openers is None:
                openers = sorted(
                    i for i, e in source_by_index.items() if e.kind == MusicTokenKind.SPAN_START
                )
            pos = bisect_right(openers, construct.host_event_index)
            upper = pos < len(openers) and openers[pos] < construct.start_event_index
            layout.marks.append(LayoutMark(host, mark, "above", starts_upper_span=upper))
        elif construct.kind == "modifier" and construct.value in {"<", ">"}:
            if construct.value == ">":
                boundary = min(
                    (item for item in laid_out if item.event.index > event.index),
                    key=lambda item: (item.slot, item.x, item.event.index), default=None,
                )
            else:
                boundary = _opening_hairpin_boundary(
                    host, event, constructs, by_index, source_events,
                )
            if boundary is not None:
                layout.hairpin_marks.append(LayoutHairpinMark(host, construct.value, boundary))


def _collect_block(
    layout: LayoutPage,
    block: SemanticConstruct,
    by_index: dict[int, LayoutEvent],
    laid_out: list[LayoutEvent],
    constructs: tuple[SemanticConstruct, ...],
) -> None:
    block_name = block.value or "dsb"
    block_count = 0
    for event_index in block.event_indices:
        item = by_index.get(event_index)
        if item is None:
            continue
        if item.event.kind != MusicTokenKind.BARLINE:
            block_count += 1
        if item.block not in {"bz-hidden", "dsb-hidden", "dsb-hidden-tail"}:
            item.block = block_name
            item.block_index = block_count
    tail = first_barline_after(block.end_event_index, laid_out)
    if tail is not None and not is_leading_dsb_construct(
        block, (item.event for item in laid_out), constructs
    ):
        tail.block = f"{block_name}-tail"
    start = by_index.get(block.start_event_index) if block.start_event_index is not None else None
    end = (
        by_index.get(block.end_event_index) if block.end_event_index is not None else None
    ) or tail
    if (
        end is not None
        and end.block == "bz-hidden"
        and end.event.kind == MusicTokenKind.BARLINE
        and tail is not None
    ):
        end = tail
    if start is not None and end is not None:
        layout.constructs.append(
            LayoutConstruct(
                "block",
                start,
                end,
                layout.metrics.lianyinxian_type,
                construct_id=block.construct_id,
            )
        )


def _collect_line_construct(
    layout: LayoutPage,
    construct: SemanticConstruct,
    by_index: dict[int, LayoutEvent],
) -> None:
    def endpoint(index: int | None) -> LayoutEvent | None:
        return by_index.get(index) if index is not None else None

    logical_start = endpoint(construct.start_event_index)
    logical_end = endpoint(construct.end_event_index)
    if logical_start is None or logical_end is None:
        return
    start = endpoint(construct.visual_start_event_index) or logical_start
    end = endpoint(construct.visual_end_event_index) or logical_end
    kind = {"bracket": "ending", "tie": "slur"}.get(construct.kind, construct.kind)
    layout_construct = LayoutConstruct(
        kind,
        start,
        end,
        layout.metrics.lianyinxian_type,
        source_kind=construct.kind,
        source_text=construct.source_text,
        construct_id=construct.construct_id,
        logical_start=logical_start,
        logical_end=logical_end,
        visual_only=construct.visual_only,
        semantic_parent_id=construct.semantic_parent_id,
        visual_start_event_index=construct.visual_start_event_index,
        visual_end_event_index=construct.visual_end_event_index,
        ending_plus_count=construct.ending_plus_count,
        ending_is_first_segment=construct.ending_is_first_segment,
        ending_is_last_segment=construct.ending_is_last_segment,
        ending_explicit_close=construct.ending_explicit_close,
        ending_reserves_clearance=construct.ending_reserves_clearance,
        inside_dangling_span=construct.inside_dangling_span,
        ending_open_start=construct.ending_open_start,
        tuplet_count=int(construct.value) if kind == "tuplet" and construct.value else 3,
    )
    layout.constructs.append(layout_construct)


def retarget_unresolved_endpoint_starts(layout: LayoutPage) -> None:
    """Repair endpoint starts after the final shared-grid coordinates settle."""

    if not layout.unresolved_span_states:
        return
    # Read every decision from the original anchors before replacing any starts.
    replacements = layout.constructs.copy()
    for index, item in enumerate(layout.constructs):
        if item.source_kind != "slur" or _slur_uses_path(item):
            continue
        start = item.start.event.span.start
        voice = layout.source_voice_by_line.get(start.line)
        if voice is None:
            continue
        for state in layout.unresolved_span_states:
            opener = state.source_span.start
            if (
                state.page_index != layout.page_index or state.family != "span"
                or state.source_voice != voice or opener.line != start.line
                or opener.offset >= start.offset
            ):
                continue
            if not any(
                c.start.event.span.start.line == start.line
                and opener.offset < c.start.event.span.start.offset < start.offset
                and _slur_uses_path(c)
                for c in layout.constructs
            ):
                continue
            anchor = next((
                e for e in layout.events if e.event.span.start.line == start.line
                and e.event.span.start.offset > state.source_span.end.offset
                and e.event.kind in {
                    MusicTokenKind.NOTE, MusicTokenKind.REST, MusicTokenKind.RHYTHM_NOTE,
                    MusicTokenKind.HIDDEN_REST, MusicTokenKind.BARLINE, MusicTokenKind.EXTENSION,
                }
            ), None)
            if anchor is not None:
                replacements[index] = replace(item, start=anchor)
                break
    layout.constructs[:] = replacements


def _opening_hairpin_boundary(
    host: LayoutEvent,
    marker: MusicEvent,
    constructs: tuple[SemanticConstruct, ...],
    by_index: dict[int, LayoutEvent],
    source_events: tuple[MusicEvent, ...],
) -> LayoutEvent | None:
    """Find the source-owned endpoint for a detached opening modifier."""

    closing = next((e for e in source_events if e.index > marker.index and ">" in e.raw), None)
    if closing is not None:
        for event in reversed(source_events):
            if (
                event.index < closing.index and event.index in by_index
                and event.kind != MusicTokenKind.BARLINE
            ):
                return by_index[event.index]

    end = max((
        c.end_event_index for c in constructs
        if c.kind in {"tie", "slur"} and c.semantic_parent_id is None
        and c.start_event_index is not None and c.end_event_index is not None
        and c.start_event_index <= marker.index < c.end_event_index
    ), default=None)
    return by_index.get(end) if end is not None and end != host.event.index else None


def first_barline_after(
    event_index: int | None,
    laid_out: list[LayoutEvent],
) -> LayoutEvent | None:
    if event_index is None:
        return None
    return next(
        (
            item
            for item in laid_out
            if item.event.index > event_index and item.event.kind == MusicTokenKind.BARLINE
        ),
        None,
    )


def _mark_event_for_construct(event: MusicEvent, construct: SemanticConstruct) -> MusicEvent:
    if event.kind != MusicTokenKind.GRACE_GROUP:
        return event
    kind = {
        "annotation": MusicTokenKind.ANNOTATION,
        "decoration": MusicTokenKind.DECORATION,
    }.get(construct.kind)
    if kind is None:
        return event
    value = construct.value or event.value or event.raw
    return replace(event, kind=kind, raw=value, value=value, code=value, render_code=value)


def _ending_label_bracket(
    annotation: SemanticConstruct,
    brackets: Iterable[SemanticConstruct],
    source_by_index: dict[int, MusicEvent],
) -> SemanticConstruct | None:
    for bracket in brackets:
        if not (
            bracket.source_span.start.offset <= annotation.source_span.start.offset
            and annotation.source_span.end.offset <= bracket.source_span.end.offset
        ):
            continue
        first_visible = _first_event_after_bracket_start(bracket, source_by_index)
        if (
            first_visible is not None
            and annotation.source_span.end.offset <= first_visible.span.start.offset
        ):
            return bracket
    return None


def _first_event_after_bracket_start(
    bracket: SemanticConstruct,
    source_by_index: dict[int, MusicEvent],
) -> MusicEvent | None:
    events = [
        event
        for event_index in bracket.event_indices
        if (event := source_by_index.get(event_index)) is not None
        and event.span.start.offset > bracket.source_span.start.offset
    ]
    return min(events, key=lambda event: event.span.start.offset, default=None)

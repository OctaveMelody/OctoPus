"""Event, hidden-event, accessory, and audio SVG stream rendering."""

from __future__ import annotations

from ...parser.ast import MusicTokenKind
from ..core.elements import RenderElement
from ..core.layout_types import LayoutEvent, LayoutMark, LayoutPage
from . import event_policy as policy
from .marks import _inline_time_signature_elements, _meter_marks


def _render_event_elements(layout: LayoutPage) -> list[RenderElement]:
    previous = policy.previous_visible_musical_by_layout_event(layout)
    meters = _meter_marks(layout)
    return [
        element
        for item in (*layout.events, *layout.hidden_events)
        for element in _event_item_elements(layout, item, meters, previous)
    ]


def _event_item_elements(
    layout: LayoutPage,
    item: LayoutEvent,
    marks_by_host: dict[tuple[int, int, int], LayoutMark],
    previous_musical_by_event_id: dict[int, LayoutEvent | None],
) -> list[RenderElement]:
    event = item.event
    if policy.is_suppressed_dsb_hidden_slur_rest(layout, item):
        return []
    if event.kind not in {
        MusicTokenKind.NOTE,
        MusicTokenKind.REST,
        MusicTokenKind.RHYTHM_NOTE,
        MusicTokenKind.HIDDEN_REST,
        MusicTokenKind.BARLINE,
        MusicTokenKind.EXTENSION,
    }:
        return []
    elements: list[RenderElement] = []
    element = _render_event_element(layout, item, previous_musical_by_event_id)
    if element is not None:
        elements.append(element)
    if item.block == "bz" and item.block_index > 0 and item.block_index % 2 == 0:
        elements.append(_render_bz_placeholder_element(item))
    mark = marks_by_host.get((item.voice, item.line, item.slot))
    if mark is not None:
        elements.extend(_inline_time_signature_elements(mark, layout))
    return elements


def _should_suppress_hidden_extension_glyph(
    layout: LayoutPage,
    item: LayoutEvent,
) -> bool:
    event = item.event
    if not (
        event.kind == MusicTokenKind.EXTENSION
        and event.index >= 0
        and event.raw == "-"
        and event.code == "-"
        and event.source_code == "-"
        and event.span.start.offset >= 0
        and event.span.end.offset == event.span.start.offset + 1
    ):
        return False
    if item.block == "bz-hidden":
        return True
    if item.block != "dsb-hidden":
        return False

    # Equal nearest offsets have ambiguous ownership. Keep the glyph in that case.
    previous = None
    latest = -1
    for candidate in layout.hidden_events:
        offset = candidate.event.span.start.offset
        if (
            candidate.event.index < 0
            or not 0 <= offset < event.span.start.offset
            or offset < latest
        ):
            continue
        previous = candidate if offset > latest else None
        latest = offset
    if previous is None:
        return False
    block_construct_ids = {
        construct.construct_id
        for construct in layout.constructs
        if construct.kind == "block" and construct.construct_id is not None
    }
    current_construct_ids = set(event.construct_ids) & block_construct_ids
    previous_construct_ids = set(previous.event.construct_ids) & block_construct_ids

    return (
        item.block == previous.block == "dsb-hidden"
        and len(current_construct_ids) == 1
        and current_construct_ids == previous_construct_ids
        and item.voice == previous.voice
        and item.source_voice == previous.source_voice
        and item.page_index == previous.page_index
        and item.system_index == previous.system_index
        and item.line == previous.line
        and item.y == previous.y
        and item.x == previous.x
    )


def _render_event_element(
    layout: LayoutPage,
    item: LayoutEvent,
    previous_musical_by_event_id: dict[int, LayoutEvent | None],
) -> RenderElement | None:
    event = item.event
    if _should_suppress_hidden_extension_glyph(layout, item):
        return None
    glyph_id = policy.event_glyph_id(layout, item)
    if glyph_id is None:
        return None
    hidden = item.block in {"bz-hidden", "dsb-hidden", "dsb-hidden-tail"}
    bar = event.kind == MusicTokenKind.BARLINE
    if bar and (hidden or item.block in {"bz", "bz-tail", "dsb-tail"}):
        if hidden and _visible_tail_for_hidden_block_endpoint(layout, item) is not None:
            return None
        # A visible closing bar retains its address but carries no sound or time.
        notepos = None if hidden or item.block == "bz" else item.address.notepos
        code = audio = time = None
    else:
        notepos = f"{item.page_index}__" if hidden else item.address.notepos
        code = policy.event_render_code(layout, item)
        if bar and not code:
            code = None
        audio = policy.effective_event_audio(layout, item, previous_musical_by_event_id)
        time = event.time
    return RenderElement(
        glyph_id=glyph_id,
        code=code,
        time=time,
        audio=audio,
        x=item.x,
        y=float(int(item.y)),
        notepos=notepos,
        source_event_index=event.index if event.index >= 0 else None,
        layer="event",
        construct_ids=event.construct_ids,
        synthetic=event.index < 0,
    )


def _render_bz_placeholder_element(item: LayoutEvent) -> RenderElement:
    return RenderElement(
        glyph_id="shuzi_b_",
        code="",
        time="1",
        audio="",
        x=item.x,
        y=float(int(item.y + 40)),
        notepos="placeholder",
        source_event_index=item.event.index if item.event.index >= 0 else None,
        layer="bz-placeholder",
        construct_ids=item.event.construct_ids,
        synthetic=True,
    )


def _visible_tail_for_hidden_block_endpoint(
    layout: LayoutPage,
    hidden_endpoint: LayoutEvent,
) -> LayoutEvent | None:
    if not policy.is_hidden_block_endpoint_barline(layout, hidden_endpoint):
        return None
    hidden_construct_ids = set(hidden_endpoint.event.construct_ids)
    hidden_barline_count = sum(
        1
        for item in layout.hidden_events
        if item.block in {"dsb-hidden", "dsb-hidden-tail"}
        and item.event.kind == MusicTokenKind.BARLINE
        and hidden_construct_ids.intersection(item.event.construct_ids)
    )
    if hidden_barline_count != 1:
        return None
    return next(
        (
            item
            for item in layout.events
            if item.event.kind == MusicTokenKind.BARLINE
            and item.line == hidden_endpoint.line
            and item.slot == hidden_endpoint.stream_slot
        ),
        None,
    )


__all__ = [
    "_event_item_elements",
    "_render_event_elements",
    "_visible_tail_for_hidden_block_endpoint",
]

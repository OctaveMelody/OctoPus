"""Event, hidden-event, accessory, and audio SVG stream rendering."""

from __future__ import annotations

from ...normalization.brackets import is_visible_music_token as is_visible_event
from ...parser.ast import MusicTokenKind
from ..core.elements import RenderElement
from ..core.layout_types import LayoutEvent, LayoutMark, LayoutPage
from . import event_policy as policy
from .marks import _inline_time_signature_elements, _marks_by_host


def _render_event_elements(layout: LayoutPage) -> list[RenderElement]:
    previous = policy.previous_visible_musical_by_layout_event(layout)
    meters, _, _ = _marks_by_host(layout, meters_only=True)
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
    if not is_visible_event(item.event) or policy.is_suppressed_dsb_hidden_slur_rest(layout, item):
        return []
    event = item.event
    elements: list[RenderElement] = []

    def emit(
        glyph: str, code: str | None, time: str | None, audio: str | None,
        notepos: str | None, *, placeholder: bool = False,
    ) -> None:
        elements.append(RenderElement(
            glyph, code, time, audio, item.x, item.y + (40 if placeholder else 0), notepos,
            source_event_index=event.index if event.index >= 0 else None,
            layer="bz-placeholder" if placeholder else "event",
            construct_ids=event.construct_ids, synthetic=placeholder or event.index < 0,
            notepos_first=event.kind == MusicTokenKind.BARLINE and not placeholder,
        ))

    glyph = policy.event_glyph_id(layout, item)
    if glyph and not _should_suppress_hidden_extension_glyph(layout, item):
        hidden = item.block in {"bz-hidden", "dsb-hidden", "dsb-hidden-tail"}
        bar = event.kind == MusicTokenKind.BARLINE
        if bar and (hidden or item.block in {"bz", "bz-tail", "dsb-tail"}):
            if not hidden or _visible_tail_for_hidden_block_endpoint(layout, item) is None:
                # Visible closing bars keep their address but carry no sound or time.
                address = None if hidden or item.block == "bz" else item.address.notepos
                emit(glyph, None, None, None, address)
        else:
            code = policy.event_render_code(layout, item)
            audio = policy.effective_event_audio(layout, item, previous_musical_by_event_id)
            address = f"{item.page_index}__" if hidden else item.address.notepos
            emit(glyph, None if bar and not code else code, event.time, audio, address)
    if item.block == "bz" and item.block_index > 0 and item.block_index % 2 == 0:
        emit("shuzi_b_", "", "1", "", "placeholder", placeholder=True)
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
        and event.raw == event.code == event.source_code == "-"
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
        if candidate.event.index >= 0 and max(0, latest) <= offset < event.span.start.offset:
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


def _visible_tail_for_hidden_block_endpoint(
    layout: LayoutPage,
    hidden_endpoint: LayoutEvent,
) -> LayoutEvent | None:
    if not policy.is_hidden_block_endpoint_barline(layout, hidden_endpoint):
        return None
    ids = set(hidden_endpoint.event.construct_ids)
    if sum(
        item.block in {"dsb-hidden", "dsb-hidden-tail"}
        and item.event.kind == MusicTokenKind.BARLINE
        and not ids.isdisjoint(item.event.construct_ids)
        for item in layout.hidden_events
    ) != 1:
        return None
    return next((
        item for item in layout.events if item.event.kind == MusicTokenKind.BARLINE
        and item.line == hidden_endpoint.line and item.slot == hidden_endpoint.stream_slot
    ), None)


__all__ = [
    "_event_item_elements",
    "_render_event_elements",
    "_visible_tail_for_hidden_block_endpoint",
]

"""Emit visible score events, accessories, lyrics, and duration lines."""

from __future__ import annotations

from octopus.render.core.elements import SvgElement
from octopus.render.core.layout_types import LayoutEvent, LayoutPage

from ...parser.ast import MusicTokenKind
from ..duration import duration_line_elements as _duration_line_elements
from .accessories import (
    event_augmentation_dot_item_elements,
    event_decoration_item_elements,
    event_deferred_accidental_item_elements,
    event_dynamic_decoration_item_elements,
    event_pitch_accessory_item_elements,
)
from .construct_stream import (
    _block_construct_elements_by_event,
    _early_construct_elements,
    _late_construct_elements,
    _late_ending_construct_elements,
)
from .duration_lines import hairpin_line_elements as _hairpin_line_elements
from .event_policy import previous_visible_musical_by_layout_event
from .event_stream import _event_item_elements
from .graces import _grace_elements_by_host
from .lyrics import lyrics_by_host as _lyrics_by_host
from .marks import _marks_by_host, _meter_marks
from .types import GraceRenderPlan

_HIDDEN_VISUAL_ACCESSORY_BLOCKS = frozenset({"bz-hidden", "dsb-hidden", "dsb-hidden-tail"})


def _score_stream_elements(
    layout: LayoutPage,
    grace_plan: GraceRenderPlan,
) -> tuple[list[SvgElement], list[SvgElement]]:
    """Render once. Definitions visit visible accessory groups before hidden ones."""
    elements: list[SvgElement] = []
    lyrics_by_host = _lyrics_by_host(layout)
    decoration_marks_by_host, local_marks_by_host = _marks_by_host(layout)
    graces_by_host = _grace_elements_by_host(grace_plan)
    block_constructs_after_event = _block_construct_elements_by_event(layout)
    previous = previous_visible_musical_by_layout_event(layout)
    meters = _meter_marks(layout)
    hidden_by_line: dict[int, list[LayoutEvent]] = {}
    for item in layout.hidden_events:
        if item.block not in {"bz-hidden", "dsb-hidden", "dsb-hidden-tail"}:
            continue
        hidden_by_line.setdefault(item.line, []).append(item)
    for line_events in hidden_by_line.values():
        line_events.sort(key=_hidden_stream_sort_key)
    emitted_hidden_event_ids: set[int] = set()

    def emit_event(item: LayoutEvent) -> None:
        elements.extend(_event_item_elements(layout, item, meters, previous))
        elements.extend(block_constructs_after_event.get(id(item), ()))

    def emit_hidden_events(hidden_items: list[LayoutEvent]) -> None:
        for item in hidden_items:
            emitted_hidden_event_ids.add(id(item))
            emit_event(item)

    event_order = {id(item): index for index, item in enumerate(layout.events)}
    ordered_events = sorted(
        layout.events, key=lambda item: (item.line, item.slot, item.voice, event_order[id(item)])
    )
    for item in ordered_events:
        host_key = (item.voice, item.line, item.slot)
        line_hidden = hidden_by_line.get(item.line, [])
        ready_hidden = [
            hidden_item
            for hidden_item in line_hidden
            if id(hidden_item) not in emitted_hidden_event_ids
            and _hidden_event_ready_for_stream(hidden_item, item)
        ]
        ready_hidden = _extend_ready_bz_hidden_group(
            line_hidden,
            ready_hidden,
            emitted_hidden_event_ids,
        )
        emit_hidden_events(ready_hidden)
        emit_event(item)
        elements.extend(lyrics_by_host.pop(host_key, ()))
    emit_hidden_events(
        [item for item in layout.hidden_events if id(item) not in emitted_hidden_event_ids]
    )

    elements.extend(_early_construct_elements(layout))
    elements.extend(_duration_line_elements(layout))
    visible_items = [(item, False, idx) for idx, item in enumerate(ordered_events)]
    hidden_items = [(item, True, idx) for idx, item in enumerate(layout.hidden_events)]
    hidden_visual = [
        entry for entry in hidden_items if entry[0].block in _HIDDEN_VISUAL_ACCESSORY_BLOCKS
    ]
    hidden_visual.sort(key=_accessory_stream_sort_key)
    visual_items = _merge_hidden_visual_items(visible_items, hidden_visual)
    visual_items.extend(
        entry for entry in hidden_items if entry[0].block not in _HIDDEN_VISUAL_ACCESSORY_BLOCKS
    )
    # Use occurrence indices so repeated notes keep distinct accessory groups.
    prefix = elements.copy()
    groups: dict[tuple[bool, int], list[SvgElement]] = {}
    for item, hidden, index in visual_items:
        host = (item.voice, item.line, item.slot)
        group = event_pitch_accessory_item_elements(item, item.event)
        group.extend(event_decoration_item_elements(item, item.event, phase="opening"))
        group.extend(event_augmentation_dot_item_elements(item, item.event))
        if not hidden:
            group.extend(decoration_marks_by_host.get(host, ()))
        group.extend(event_decoration_item_elements(item, item.event, phase="deferred"))
        group.extend(event_deferred_accidental_item_elements(item, item.event))
        if not hidden:
            group.extend(graces_by_host.get(host, ()))
        groups[hidden, index] = group
        elements.extend(group)
    for _, hidden, index in visible_items + hidden_items:
        prefix.extend(groups[hidden, index])
    suffix = _late_construct_elements(layout)
    for item, _is_hidden, _index in visual_items:
        host_key = (item.voice, item.line, item.slot)
        if not _is_hidden:
            suffix.extend(local_marks_by_host.get(host_key, ()))
        suffix.extend(event_dynamic_decoration_item_elements(item, item.event))
    suffix.extend(_late_ending_construct_elements(layout))
    # Hairpins close the body: the reference emits every wedge after all late
    # dynamics, marks, and ending fragments (verified on CITL p2, Edelweiss
    # All p1 and Hulunbuir p4 — the last hairpin line is the final body
    # element before the custom group).
    suffix.extend(_hairpin_line_elements(layout))
    return elements + suffix, prefix + suffix


def _hidden_stream_sort_key(item: LayoutEvent) -> tuple[int, float, float, int]:
    if item.stream_slot is not None:
        return (item.stream_slot, item.x, item.y, item.event.index)
    return (10_000_000, item.x, item.y, item.event.index)


def _extend_ready_bz_hidden_group(
    line_events: list[LayoutEvent],
    ready_hidden: list[LayoutEvent],
    emitted_hidden_event_ids: set[int],
) -> list[LayoutEvent]:
    """Keep a ready BZ musical segment contiguous before its visible twin."""

    def musical(item: LayoutEvent) -> bool:
        return item.block == "bz-hidden" and item.event.kind != MusicTokenKind.BARLINE

    if not any(musical(i) and id(i) in emitted_hidden_event_ids for i in line_events):
        return ready_hidden
    ready = {id(i) for i in ready_hidden}
    extending = False
    for item in line_events:
        if not musical(item):
            if extending:
                break
        elif id(item) in ready:
            extending = True
        elif extending and id(item) not in emitted_hidden_event_ids:
            ready_hidden.append(item)
            ready.add(id(item))
    return ready_hidden


def _accessory_stream_sort_key(
    item: tuple[LayoutEvent, bool, int],
) -> tuple[float, float, int, int, int, int, int]:
    event, is_hidden, ordinal = item
    stream_position = (
        event.stream_slot if is_hidden and event.stream_slot is not None else event.slot
    )
    return (
        event.y,
        event.x,
        int(not is_hidden),
        event.line,
        stream_position,
        event.voice,
        ordinal,
    )


def _merge_hidden_visual_items(
    visible_items: list[tuple[LayoutEvent, bool, int]],
    hidden_items: list[tuple[LayoutEvent, bool, int]],
) -> list[tuple[LayoutEvent, bool, int]]:
    """Interleave hidden visual-row items without reordering visible source rows."""

    merged: list[tuple[LayoutEvent, bool, int]] = []
    hidden_index = 0
    for visible_item in visible_items:
        visible_key = _accessory_stream_sort_key(visible_item)
        while (
            hidden_index < len(hidden_items)
            and _accessory_stream_sort_key(hidden_items[hidden_index]) <= visible_key
        ):
            merged.append(hidden_items[hidden_index])
            hidden_index += 1
        merged.append(visible_item)
    merged.extend(hidden_items[hidden_index:])
    return merged


def _hidden_event_ready_for_stream(hidden_item: LayoutEvent, visible_item: LayoutEvent) -> bool:
    if hidden_item.stream_slot is not None:
        if hidden_item.event.kind == MusicTokenKind.BARLINE:
            return (
                visible_item.event.kind == MusicTokenKind.BARLINE
                and hidden_item.stream_slot <= visible_item.slot
            )
        return hidden_item.stream_slot <= visible_item.slot
    return hidden_item.x <= visible_item.x

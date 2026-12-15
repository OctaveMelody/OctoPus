"""Emit visible score events, accessories, lyrics, and duration lines."""

from __future__ import annotations

from collections import deque
from collections.abc import Iterator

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
from .lyrics import lyrics_by_host as _lyrics_by_host
from .marks import _marks_by_host, _meter_marks
from .types import GraceRenderPlan

_HIDDEN_VISUAL_ACCESSORY_BLOCKS = frozenset({"bz-hidden", "dsb-hidden", "dsb-hidden-tail"})


def _score_stream_elements(
    layout: LayoutPage,
    grace_plan: GraceRenderPlan,
) -> tuple[list[SvgElement], list[SvgElement]]:
    """Build main voices first. Resolve overlap order separately from glyph discovery."""
    lyrics_by_host = _lyrics_by_host(layout)
    decoration_marks_by_host, local_marks_by_host = _marks_by_host(layout)
    blocks = _block_construct_elements_by_event(layout)
    previous = previous_visible_musical_by_layout_event(layout)
    meters = _meter_marks(layout)
    visible = sorted(layout.events, key=lambda i: (i.line, i.slot, i.voice))
    events = visible + layout.hidden_events
    notes: list[list[SvgElement]] = []
    groups: list[list[SvgElement]] = []
    marks: list[list[SvgElement]] = []
    for index, item in enumerate(events):
        main = index < len(visible)
        host = (item.voice, item.line, item.slot)
        note: list[SvgElement] = list(_event_item_elements(layout, item, meters, previous))
        note.extend(blocks.get(id(item), ()))
        if main:
            note.extend(lyrics_by_host.pop(host, ()))
        notes.append(note)

        group = event_pitch_accessory_item_elements(item, item.event)
        group.extend(event_decoration_item_elements(item, item.event, phase="opening"))
        group.extend(event_augmentation_dot_item_elements(item, item.event))
        if main:
            group.extend(decoration_marks_by_host.get(host, ()))
        group.extend(event_decoration_item_elements(item, item.event, phase="deferred"))
        group.extend(event_deferred_accidental_item_elements(item, item.event))
        late = list(local_marks_by_host.get(host, ())) if main else []
        if main:
            group.extend(grace_plan.by_host.get(host, ()))
        late.extend(event_dynamic_decoration_item_elements(item, item.event))
        groups.append(group)
        marks.append(late)

    prefix = [e for i in _note_order(events, len(visible)) for e in notes[i]]
    prefix.extend(_early_construct_elements(layout))
    prefix.extend(_duration_line_elements(layout))
    order = list(_accessory_order(events, len(visible)))
    suffix = _late_construct_elements(layout)
    suffix.extend(e for i in order for e in marks[i])
    suffix.extend(_late_ending_construct_elements(layout))
    suffix.extend(_hairpin_line_elements(layout))
    body = prefix + [e for i in order for e in groups[i]] + suffix
    return body, prefix + [e for group in groups for e in group] + suffix


def _note_order(events: list[LayoutEvent], count: int) -> Iterator[int]:
    """Paint overlapping temporary notes before the host and bars at their own boundary."""
    def musical(i: int) -> bool:
        return events[i].block == "bz-hidden" and events[i].event.kind != MusicTokenKind.BARLINE

    rows: dict[int, list[int]] = {}
    for i in range(count, len(events)):
        if events[i].block in _HIDDEN_VISUAL_ACCESSORY_BLOCKS:
            rows.setdefault(events[i].line, []).append(i)
    for row in rows.values():
        row.sort(key=lambda i: _hidden_stream_sort_key(events[i]))
    emitted: set[int] = set()
    for index, host in enumerate(events[:count]):
        row = rows.get(host.line, [])
        ready = [i for i in row if i not in emitted and _ready(events[i], host)]
        # Once a BZ run has started, finish its next contiguous segment together.
        if ready and any(i in emitted and musical(i) for i in row):
            start = next((n for n, i in enumerate(row) if i in ready and musical(i)), len(row))
            for i in row[start:]:
                if not musical(i):
                    break
                if i not in emitted and i not in ready:
                    ready.append(i)
        emitted.update(ready)
        yield from ready
        yield index
    yield from (i for i in range(count, len(events)) if i not in emitted)


def _ready(item: LayoutEvent, host: LayoutEvent) -> bool:
    if item.stream_slot is None:
        return item.x <= host.x
    return item.stream_slot <= host.slot and (
        item.event.kind != MusicTokenKind.BARLINE or host.event.kind == MusicTokenKind.BARLINE
    )


def _hidden_stream_sort_key(item: LayoutEvent) -> tuple[int, float, float, int]:
    slot = item.stream_slot if item.stream_slot is not None else 10_000_000
    return slot, item.x, item.y, item.event.index


def _accessory_order(events: list[LayoutEvent], count: int) -> Iterator[int]:
    """Merge raised rows without sorting the main voices by physical position."""
    def key(i: int) -> tuple[float, float, int, int, int]:
        item = events[i]
        slot = item.stream_slot if item.stream_slot is not None else item.slot
        return item.y, item.x, item.line, slot, item.voice

    visual: list[int] = []
    other: list[int] = []
    for i in range(count, len(events)):
        (visual if events[i].block in _HIDDEN_VISUAL_ACCESSORY_BLOCKS else other).append(i)
    pending = deque(sorted(visual, key=key))
    for i in range(count):
        while pending and key(pending[0])[:2] <= (events[i].y, events[i].x):
            yield pending.popleft()
        yield i
    yield from pending
    yield from other

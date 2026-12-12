"""Place temporary voices on the same onset grid as their visible rows."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction
from types import MappingProxyType

from octopus.render.core.layout_types import LayoutEvent
from octopus.render.layout_engine.grid.beat_grid import (
    GridEventKey,
    SharedGridRow,
    project_shared_grid,
)

from ....parser.ast import MusicTokenKind
from ..shared_measure.slicing import row_barline_indices
from .models import DsbShadowGridProjection, LyricTextByVoice

DSB_BOUNDARY_RESERVE = Fraction(20)
MIXED_CLOSE_CARRY = Fraction(25, 2)
HIDDEN_ACCIDENTAL_RELEASE = Fraction(5)
MIXED_PLACEHOLDER_AFTER_HIDDEN = Fraction(5)


@dataclass(frozen=True, slots=True)
class _Block:
    row: list[LayoutEvent]
    hidden: tuple[LayoutEvent, ...]
    anchor_index: int
    start: int
    bars: int
    close: int


def _blocks(
    rows: list[list[LayoutEvent]], hidden_events: tuple[LayoutEvent, ...], *, trailing: bool
) -> tuple[list[_Block], int] | None:
    if len(rows) < 2 or not hidden_events or any(not row for row in rows):
        return None
    owners = {(row[0].voice, row[0].line): row for row in rows}
    if len(owners) != len(rows) or any(
        item.event.grace_reservation for row in rows for item in row
    ):
        return None
    counts = {len(row_barline_indices(row)) for row in rows}
    if len(counts) != 1 or min(counts) < 3:
        return None
    final = counts.pop() - 1
    groups: dict[tuple[int, int, tuple[str, ...]], list[LayoutEvent]] = defaultdict(list)
    for item in hidden_events:
        owner = (item.voice, item.line)
        if not trailing and (owner not in owners or item.event.index < 0):
            continue
        ids = tuple(key for key in item.event.construct_ids if ":block:" in key)
        if item.block == "dsb-hidden" and ids:
            groups[(*owner, ids)].append(item)
    if not groups or (trailing and len(groups) != 1):
        return None

    by_owner: dict[tuple[int, int], list[tuple[LayoutEvent, ...]]] = defaultdict(list)
    for (voice, line, _), items in groups.items():
        by_owner[voice, line].append(tuple(sorted(items, key=lambda i: i.event.span.start.offset)))

    blocks = []
    for owner, row in owners.items():
        streams = by_owner[owner]
        if trailing and not streams:
            continue
        streams.sort(key=lambda stream: stream[0].event.span.start.offset)
        anchors = [
            (ordinal, index)
            for ordinal, index in enumerate(row_barline_indices(row))
            if "&dsb_a" in (row[index].event.code or "")
        ]
        if len(anchors) != len(streams):
            return None
        for (start, index), stream in zip(anchors, streams, strict=True):
            bars = len(row_barline_indices(stream))
            close = start + bars + int(stream[-1].event.kind != MusicTokenKind.BARLINE)
            if not bars or close > final:
                return None
            blocks.append(_Block(row, stream, index, start, bars, close))
    return (blocks, final) if blocks else None


def build_complete_midrow_dsb_shadow_grid(
    rows: list[list[LayoutEvent]], hidden_events: tuple[LayoutEvent, ...]
) -> DsbShadowGridProjection | None:
    result = _blocks(rows, hidden_events, trailing=False)
    if result is None:
        return None
    blocks, final = result
    if any(b.close != b.start + 1 or b.close >= final for b in blocks):
        return None
    return _project(rows, blocks, final, {})


def build_coherent_mixed_dsb_shadow_grid(
    rows: list[list[LayoutEvent]], hidden_events: tuple[LayoutEvent, ...]
) -> DsbShadowGridProjection | None:
    result = _blocks(rows, hidden_events, trailing=False)
    if result is None:
        return None
    blocks, final = result
    if len({b.bars for b in blocks}) < 2 or len({b.close for b in blocks}) != 1:
        return None
    return _project(rows, blocks, final, {}, mixed=True)


def _project(
    rows: list[list[LayoutEvent]],
    blocks: list[_Block],
    final: int,
    lyrics: LyricTextByVoice,
    *,
    mixed: bool = False,
    trailing: bool = False,
) -> DsbShadowGridProjection | None:
    """Each block contributes a voice prefix and its own timed notes to the union."""
    starts = {
        b.start
        for b in blocks
        if trailing or b.anchor_index or not (b.row[0].event.code or "").startswith("|n")
    }
    if mixed and not starts:
        return None
    closes = {b.close for b in blocks if b.close < final}
    visible = [
        SharedGridRow(row[0].voice, tuple(i.event for i in row), lyrics.get(row[0].voice, {}))
        for row in rows
    ]
    first_voice = max(row.voice_index for row in visible) + 1
    shadows = [
        SharedGridRow(
            voice,
            tuple(i.event for i in block.row[: block.anchor_index + 1])
            + tuple(i.event for i in block.hidden),
            lyrics.get(block.row[0].voice, {}),
        )
        for voice, block in enumerate(blocks, first_voice)
    ]
    projection = project_shared_grid((*visible, *shadows))
    if not projection.barline_x_offsets:
        return None

    # Opening space follows the anchor. Closing space precedes the barline.
    # Unequal streams with an internal common close carry a single fixed offset.
    def adjustment(ordinal: int, *, after: bool = False) -> Fraction:
        if mixed and closes and ordinal >= blocks[0].close:
            return MIXED_CLOSE_CARRY
        openings = sum(start < ordinal + int(after) for start in starts)
        return DSB_BOUNDARY_RESERVE * (openings + sum(end <= ordinal for end in closes))

    barlines = tuple(adjustment(n) for n in range(len(projection.barline_x_offsets)))
    visible_offsets = {}
    accidentals = set()
    for row in visible:
        ordinal = -1
        for event in row.events:
            if event.kind == MusicTokenKind.BARLINE:
                ordinal += 1
                continue
            key = GridEventKey.for_event(event, row.voice_index)
            visible_offsets[key] = adjustment(ordinal, after=True)
            if event.accidental is not None:
                accidentals.add(projection.event_x_offsets[key])

    offsets: dict[tuple[int, int, int], Fraction] = {}
    pins = set()
    overrides = {}
    for block, shadow in zip(blocks, shadows, strict=True):
        owner = block.row[0]
        ordinal = block.start
        release = False
        previous_slot = None
        anchor = block.row[block.anchor_index]
        for item in block.hidden:
            event = item.event
            address = (owner.voice, owner.line, event.index)
            if event.kind == MusicTokenKind.BARLINE:
                ordinal += 1
                if ordinal == final:
                    pins.add(address)
                    if mixed:
                        continue
                offsets[address] = projection.barline_x_offsets[ordinal] + barlines[ordinal]
                release = False
            elif (
                not mixed and item is block.hidden[0] and (anchor.event.code or "").startswith("|n")
            ):
                offsets[address] = projection.barline_x_offsets[ordinal] + barlines[ordinal]
            else:
                key = GridEventKey.for_event(event, shadow.voice_index)
                natural = projection.event_x_offsets[key]
                release = event.accidental is None and (
                    natural in accidentals or release and item.stream_slot == previous_slot
                )
                offset = natural + adjustment(ordinal, after=True)
                offsets[address] = offset - HIDDEN_ACCIDENTAL_RELEASE if release else offset
                if event.kind == MusicTokenKind.EXTENSION:
                    release = False
            previous_slot = item.stream_slot

        if mixed:
            placeholders = [item for item in block.row if item.block == "dsb-placeholder"]
            if len(placeholders) > 1:
                return None
            if placeholders:
                last = next(
                    (i for i in reversed(block.hidden) if i.event.kind != MusicTokenKind.BARLINE),
                    None,
                )
                if last is None:
                    return None
                key = GridEventKey.for_event(placeholders[0].event, placeholders[0].voice)
                origin = offsets[owner.voice, owner.line, last.event.index]
                overrides[key] = origin + MIXED_PLACEHOLDER_AFTER_HIDDEN
    return DsbShadowGridProjection(
        projection=projection,
        visible_event_adjustments=MappingProxyType(visible_offsets),
        barline_adjustments=barlines,
        hidden_event_offsets=MappingProxyType(offsets),
        total_reserve=adjustment(final, after=True),
        hidden_event_right_pins=frozenset(pins),
        visible_event_offsets=MappingProxyType(overrides),
    )


__all__ = [
    "DSB_BOUNDARY_RESERVE",
    "MIXED_CLOSE_CARRY",
    "HIDDEN_ACCIDENTAL_RELEASE",
    "MIXED_PLACEHOLDER_AFTER_HIDDEN",
    "build_coherent_mixed_dsb_shadow_grid",
    "build_complete_midrow_dsb_shadow_grid",
]

"""Hidden-rest slot compatibility reconciliation."""

from __future__ import annotations

from fractions import Fraction
from itertools import accumulate, pairwise
from typing import Any

from ....normalization.types import MusicEvent, SystemModel, VoiceModel
from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent
from ...core.layout_widths import REST_WIDTH
from ..beat_grid_engine.analysis import singleton_exact_beat_columns
from ..streams import first_meter, meter_beat_duration, split_events_into_measures
from ..visibility import (
    is_bz_placeholder_event as _is_bz_placeholder_event,
)
from .hidden_rest_signatures import (
    _HIDDEN_REST_ROW_SIGNATURES,
    event_shape,
)
from .hidden_streams import (
    event_duration_fraction,
)
from .hidden_streams import (
    hidden_rest_placeholder_event as _hidden_rest_placeholder_event,
)


def reconcile_hidden_rest_slots(
    layout_events: list[LayoutEvent],
    laid_out: list[LayoutEvent],
    tail_barlines: list[LayoutEvent],
    *,
    system: SystemModel | None = None,
    time_sig: str,
) -> None:
    row_events: dict[tuple[int, int, int], list[LayoutEvent]] = {}
    for item in [*laid_out, *tail_barlines]:
        row_events.setdefault((item.page_index, item.voice, item.line), []).append(item)

    layout_indexes = {id(item): index for index, item in enumerate(layout_events)}
    insertions: list[tuple[int, LayoutEvent]] = []
    for row in row_events.values():
        row.sort(key=lambda item: item.slot)
        index = 1
        while index < len(row):
            item = row[index]
            if item.event.kind != MusicTokenKind.BARLINE or not _needs_hidden_rest_before_barline(
                row, index, system, time_sig=time_sig
            ):
                index += 1
                continue

            row_tail = index == len(row) - 1
            placeholder = LayoutEvent(
                event=_hidden_rest_placeholder_event(item.event, -200000 - len(insertions)),
                x=item.x - REST_WIDTH if row_tail else item.x,
                y=item.y,
                page_index=item.page_index,
                voice=item.voice,
                line=item.line,
                slot=item.slot,
                block=item.block,
            )
            insertions.append((layout_indexes[id(item)], placeholder))
            row.insert(index, placeholder)
            for shifted in row[index + 1 :]:
                shifted.slot += 1
            index += 2
    # Preserve the original indices even when the voices are interleaved.
    for pos, rest in sorted(insertions, key=lambda pair: pair[0], reverse=True):
        layout_events.insert(pos, rest)


_Events = tuple[MusicEvent, ...]


def _timed(events: _Events) -> _Events:
    return tuple(e for e in events if event_duration_fraction(e) > 0)


def _single_attack(events: _Events) -> bool:
    timed = _timed(events)
    return len(timed) == 1 and timed[0].kind in {MusicTokenKind.NOTE, MusicTokenKind.REST}


def _needs_hidden_rest_before_barline(
    row: list[LayoutEvent],
    barline_index: int,
    system: SystemModel | None = None,
    *,
    time_sig: str,
) -> bool:
    previous = row[barline_index - 1]
    if previous.event.kind == MusicTokenKind.HIDDEN_REST:
        return False
    if _is_bz_placeholder_event(previous.event):
        return False
    if system is not None and _needs_hidden_rest_for_sustain_alignment(
        system, row, barline_index, time_sig=time_sig
    ):
        return True
    return _hidden_rest_slot_signature(row, barline_index) in _HIDDEN_REST_ROW_SIGNATURES


def _needs_hidden_rest_for_sustain_alignment(
    system: SystemModel,
    row: list[LayoutEvent],
    barline_index: int,
    *,
    time_sig: str,
) -> bool:
    target = row[barline_index]
    if target.event.index < 0 or not 0 <= target.voice < len(system.voices):
        return False
    prefix = row[: barline_index + 1]
    if any(i.block is not None for i in prefix):
        return False
    voice = system.voices[target.voice]
    line = target.event.span.start.line
    measures = _source_measures(voice, line)
    idx = next((j for j, (_, bar) in enumerate(measures) if bar.index == target.event.index), None)
    if idx is None or _region_has_hidden_or_block(voice, measures[: idx + 1]):
        return False
    groups = [
        g
        for g in system.voice_groups
        if g.is_multi_voice
        and any(a.voice == voice.voice and a.source_line == line for a in g.rows)
    ]
    if len(groups) != 1:
        return False
    rows = groups[0].rows
    current = measures[idx][0]
    previous = tuple(_measure_duration(e) for e, _ in measures[:idx])
    siblings: dict[Fraction, list[_Events]] = {}
    for address in rows:
        if address.voice == voice.voice:
            continue
        sibling = next((v for v in system.voices if v.voice == address.voice), None)
        if sibling is None:
            continue
        other = _source_measures(sibling, address.source_line)
        if len(other) <= idx or _region_has_hidden_or_block(sibling, other[: idx + 1]):
            continue
        if tuple(_measure_duration(e) for e, _ in other[:idx]) == previous:
            events = other[idx][0]
            siblings.setdefault(_measure_duration(events), []).append(events)
    if not siblings:
        return False
    longest = max(siblings)
    peers = siblings[longest]
    measure_meter = _resolved_measure_meter(measures, idx, time_sig, system, rows)
    # Earlier generated slots consume no time and allow repeated syncopation.
    if len(rows) == 2 and _syncopated_pair(current, peers[0], measure_meter):
        return True
    if any(i.event.kind == MusicTokenKind.HIDDEN_REST for i in prefix):
        return False
    if longest - _measure_duration(current) != 1:
        return idx > 0 and any(
            _held_notes_align_against_syncopated_opening(current, e, measure_meter)
            or _has_terminal_held_prefix_and_slashed_sibling_tail(current, e, previous)
            for e in peers
        )
    if idx == 0 and not any(_opening_measure_has_spare_slot(current, e) for e in peers):
        return False
    if len(groups[0].rows) != 2:
        return True
    # Exactly one other row. Both single attacks and equal beat columns align already.
    peer = peers[0]
    if _single_attack(current) and _single_attack(peer):
        return False
    a, b = singleton_exact_beat_columns(current), singleton_exact_beat_columns(peer)
    return a is None or b is None or len(a) != len(b)


def _syncopated_pair(current: _Events, sibling: _Events, meter: str) -> bool:
    """The other voice crosses beat one with a quarter between shorter attacks."""
    own, peer = _timed(current), _timed(sibling)
    note, hold = MusicTokenKind.NOTE, MusicTokenKind.EXTENSION
    if not own or own[0].kind != note or len(peer) < 3 or peer[0].kind != note:
        return False
    a, b = (tuple(map(event_duration_fraction, line)) for line in (own, peer))
    if b[:2] != (0.5, 1) or peer[2].kind != note:
        return False
    if first_meter(meter) == (2, 4):
        return (
            a in {(1, 1), (1.5, 0.5)} and b[2:] == (0.5,)
            and peer[1].kind in {note, MusicTokenKind.REST}
        )
    # In common time the final beat must split against a held note.
    return (
        first_meter(meter) == (4, 4) and sum(a) == sum(b) == 4
        and a[:2] == (1, 1) and peer[1].kind == note and Fraction(2) in accumulate(b)
        and ((a[-2:] == (0.5, 0.5) and peer[-1].kind == hold)
             or (b[-2:] == (0.5, 0.5) and own[-1].kind == hold))
    )


def _held_notes_align_against_syncopated_opening(
    current_events: _Events,
    sibling_events: _Events,
    time_sig: str,
) -> bool:
    """Reserve an extra slot for a first-beat crossing with aligned closing holds."""
    current, sibling = _timed(current_events), _timed(sibling_events)
    note, hold = MusicTokenKind.NOTE, MusicTokenKind.EXTENSION
    attacks = [j for j, e in enumerate(current) if e.kind == note]
    if len(attacks) != 2 or attacks[0] != 0 or attacks[1] < 2:
        return False
    close = attacks[1]
    # The sibling opens with one extra attack. Both closing notes must be held.
    if len(current) <= close + 1 or len(sibling) <= close + 2:
        return False
    if any(e.kind != note for e in sibling[: close + 2]):
        return False
    if any(
        e.kind != hold for e in (*current[1:close], *current[close + 1 :], *sibling[close + 2 :])
    ):
        return False
    # Written durations are in quarter-note units in both simple and compound meter.
    meter = first_meter(time_sig) if time_sig else (4, 4)
    if meter is None or min(meter) <= 0:
        return False
    measure_length = Fraction(4 * meter[0], meter[1])
    beat = meter_beat_duration(time_sig)
    ends = tuple(accumulate(event_duration_fraction(e) for e in sibling[: close + 1]))
    return (
        ends[-1] == _measure_duration(current[:close])
        and event_duration_fraction(current[close]) == event_duration_fraction(sibling[close + 1])
        and _measure_duration(current) == _measure_duration(sibling) == measure_length
        and any(start < beat < end for start, end in pairwise(ends[:-1]))
    )


def _inline_meter(code: str) -> str | None:
    value = code.partition("'p:")[2].partition("'")[0]
    return value if value and first_meter(value) is not None else None


def _resolved_measure_meter(
    measures: list[tuple[_Events, MusicEvent]],
    idx: int,
    time_sig: str,
    system: SystemModel,
    addresses: tuple[Any, ...],
) -> str:
    """Resolve the meter at the target measure from prior inline barline labels."""
    meter = time_sig
    row_measures: list[list[tuple[_Events, MusicEvent]]] = [list(measures)]
    for address in addresses:
        sibling = next((v for v in system.voices if v.voice == address.voice), None)
        if sibling is not None:
            row_measures.append(_source_measures(sibling, address.source_line))
    for measure_index in range(idx):
        for row_measure in row_measures:
            if measure_index >= len(row_measure):
                continue
            barline = row_measure[measure_index][1].code or ""
            inline = _inline_meter(barline)
            if inline is not None:
                meter = inline
    return meter


def _opening_measure_has_spare_slot(
    current_events: _Events,
    sibling_events: _Events,
) -> bool:
    current_slots = [event_duration_fraction(e) for e in _timed(current_events)]
    sibling_slots = [event_duration_fraction(e) for e in _timed(sibling_events)]
    if len(sibling_slots) > len(current_slots):
        return True
    # With a quarter-note sibling grid, subdividing the last shared beat can
    # make the slot counts equal while leaving a final sibling beat unoccupied.
    if len(sibling_slots) < 2 or any(duration != 1 for duration in sibling_slots):
        return False
    prefix = sibling_slots[:-2]
    return current_slots[: len(prefix)] == prefix and sum(current_slots[len(prefix) :]) == 1


def _source_measures(
    voice: VoiceModel,
    source_line: int,
) -> list[tuple[_Events, MusicEvent]]:
    row = [event for event in voice.events if event.span.start.line == source_line]
    return [
        (tuple(measure[:-1]), measure[-1]) for measure in split_events_into_measures(row)
        if measure[-1].kind == MusicTokenKind.BARLINE
    ]


def _measure_duration(events: _Events) -> Fraction:
    return sum((event_duration_fraction(event) for event in events), Fraction())


def _region_has_hidden_or_block(
    voice: VoiceModel,
    measures: list[tuple[_Events, MusicEvent]],
) -> bool:
    events = [event for measure, barline in measures for event in (*measure, barline)]
    indexes = {event.index for event in events}
    return any(event.kind == MusicTokenKind.HIDDEN_REST for event in events) or any(
        construct.kind == "block" and indexes.intersection(construct.event_indices)
        for construct in voice.constructs
    )


def _has_terminal_held_prefix_and_slashed_sibling_tail(
    current_events: _Events,
    sibling_events: _Events,
    preceding_durations: tuple[Fraction, ...],
) -> bool:
    timed = _timed(current_events)
    if (
        len(timed) < 3
        or timed[0].kind != MusicTokenKind.NOTE
        or timed[-1].kind != MusicTokenKind.REST
        or event_duration_fraction(timed[-1]) != 1
        or any(e.kind != MusicTokenKind.EXTENSION for e in timed[1:-1])
    ):
        return False
    if (sum(preceding_durations, Fraction()) + _measure_duration(current_events)).denominator != 1:
        return False
    ignored = {MusicTokenKind.ANNOTATION, MusicTokenKind.DECORATION}
    prefix = [e for e in current_events if e.kind not in ignored]
    sibling = [e for e in sibling_events if e.kind not in ignored]
    tail = sibling[len(prefix) :]
    return (
        bool(tail)
        and all(
            a.kind == b.kind and event_duration_fraction(a) == event_duration_fraction(b)
            for a, b in zip(prefix, sibling, strict=False)
        )
        and all(e.kind == MusicTokenKind.NOTE and e.duration_slashes != 0 for e in tail)
        and 0 < _measure_duration(tuple(tail)) < 1
    )


def _hidden_rest_slot_signature(
    row: list[LayoutEvent],
    barline_index: int,
) -> tuple[int, tuple[str, ...]]:
    barline_ordinal = sum(
        1 for item in row[: barline_index + 1] if item.event.kind == MusicTokenKind.BARLINE
    )
    return barline_ordinal, _row_slot_signature_shapes(row)


def _row_slot_signature_shapes(row: list[LayoutEvent]) -> tuple[str, ...]:
    return tuple(
        event_shape(item.event)
        for item in row
        if not (item.event.index < 0 and item.event.kind == MusicTokenKind.HIDDEN_REST)
    )


__all__ = ["reconcile_hidden_rest_slots"]

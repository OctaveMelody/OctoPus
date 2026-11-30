"""Hidden-rest slot compatibility reconciliation."""

from __future__ import annotations

from fractions import Fraction
from itertools import accumulate, pairwise

from ....normalization.types import MusicEvent, SystemModel, VoiceModel
from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent
from ...core.layout_widths import REST_WIDTH
from ..beat_grid_engine.analysis import singleton_exact_beat_columns
from ..streams import first_meter, meter_beat_duration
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
    placeholder_index = -200000
    for row in row_events.values():
        row.sort(key=lambda item: item.slot)
        index = 1
        while index < len(row):
            item = row[index]
            if item.event.kind != MusicTokenKind.BARLINE:
                index += 1
                continue
            if not _needs_hidden_rest_before_barline(row, index, system, time_sig=time_sig):
                index += 1
                continue

            row_tail = index == len(row) - 1
            placeholder = LayoutEvent(
                event=_hidden_rest_placeholder_event(item.event, placeholder_index),
                x=item.x - REST_WIDTH if row_tail else item.x,
                y=item.y,
                page_index=item.page_index,
                voice=item.voice,
                line=item.line,
                slot=item.slot,
                block=item.block,
            )
            placeholder_index -= 1
            row.insert(index, placeholder)
            layout_index = layout_indexes[id(item)]
            layout_events.insert(layout_index, placeholder)
            for event_id, event_layout_index in layout_indexes.items():
                if event_layout_index >= layout_index:
                    layout_indexes[event_id] = event_layout_index + 1
            layout_indexes[id(placeholder)] = layout_index

            for shifted in row[index + 1 :]:
                shifted.slot += 1
            index += 2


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
    if target.event.index < 0:
        return False
    source_line = target.event.span.start.line
    if not 0 <= target.voice < len(system.voices):
        return False
    current_voice = system.voices[target.voice]
    source_voice = current_voice.voice
    current_measures = _source_measures(current_voice, source_line)
    measure_index = next(
        (
            index
            for index, (_events, barline) in enumerate(current_measures)
            if barline.index == target.event.index
        ),
        None,
    )
    if measure_index is None:
        return False
    if any(
        item.event.kind == MusicTokenKind.HIDDEN_REST or item.block is not None
        for item in row[: barline_index + 1]
    ):
        return False

    current_region = current_measures[: measure_index + 1]
    current_events = current_measures[measure_index][0]
    if _region_has_hidden_or_block(current_voice, current_region):
        return False
    previous_durations = tuple(
        _measure_duration(events) for events, _barline in current_measures[:measure_index]
    )
    current_duration = _measure_duration(current_events)
    matching_groups = [
        group
        for group in system.voice_groups
        if group.is_multi_voice
        and any(
            address.voice == source_voice and address.source_line == source_line
            for address in group.rows
        )
    ]
    if len(matching_groups) != 1:
        return False

    group = matching_groups[0]
    eligible_siblings: list[tuple[Fraction, tuple[MusicEvent, ...]]] = []
    for address in group.rows:
        if address.voice == source_voice:
            continue
        sibling_voice = next(
            (voice for voice in system.voices if voice.voice == address.voice), None
        )
        if sibling_voice is None:
            continue
        sibling_measures = _source_measures(sibling_voice, address.source_line)
        if len(sibling_measures) <= measure_index:
            continue
        sibling_region = sibling_measures[: measure_index + 1]
        sibling_events = sibling_measures[measure_index][0]
        if _region_has_hidden_or_block(sibling_voice, sibling_region):
            continue
        if tuple(
            _measure_duration(events)
            for events, _barline in sibling_measures[:measure_index]
        ) != previous_durations:
            continue
        eligible_siblings.append((_measure_duration(sibling_events), sibling_events))

    if not eligible_siblings:
        return False
    maximum_duration = max(duration for duration, _events in eligible_siblings)
    maximum_siblings = [
        events for duration, events in eligible_siblings if duration == maximum_duration
    ]
    if maximum_duration - current_duration == 1:
        if measure_index == 0 and not any(
            _opening_measure_has_spare_slot(current_events, events)
            for events in maximum_siblings
        ):
            return False
        if len(group.rows) == 2:
            current_timed = tuple(
                event
                for event in current_events
                if event_duration_fraction(event) > 0
            )
            sibling_timed = tuple(
                tuple(
                    event
                    for event in events
                    if event_duration_fraction(event) > 0
                )
                for _duration, events in eligible_siblings
            )
            if (
                len(current_timed) == 1
                and current_timed[0].kind in {MusicTokenKind.NOTE, MusicTokenKind.REST}
                and all(
                    len(events) == 1
                    and events[0].kind in {MusicTokenKind.NOTE, MusicTokenKind.REST}
                    for events in sibling_timed
                )
            ):
                return False
            current_columns = singleton_exact_beat_columns(current_events)
            if current_columns is not None and all(
                (sibling_columns := singleton_exact_beat_columns(events)) is not None
                and len(sibling_columns) == len(current_columns)
                for _duration, events in eligible_siblings
            ):
                return False
        return True
    return measure_index > 0 and any(
        _held_notes_align_against_syncopated_opening(current_events, events, time_sig)
        or _has_terminal_held_prefix_and_slashed_sibling_tail(
            current_events,
            events,
            previous_durations,
        )
        for events in maximum_siblings
    )


def _held_notes_align_against_syncopated_opening(
    current_events: tuple[MusicEvent, ...],
    sibling_events: tuple[MusicEvent, ...],
    time_sig: str,
) -> bool:
    """Reserve a sibling's extra slot before the barline when the closing hold aligns."""
    def rhythm(events: tuple[MusicEvent, ...]) -> tuple[tuple[MusicTokenKind, Fraction], ...]:
        return tuple(
            (event.kind, duration)
            for event in events
            if (duration := event_duration_fraction(event)) > 0
        )

    current = rhythm(current_events)
    sibling = rhythm(sibling_events)
    note, hold = MusicTokenKind.NOTE, MusicTokenKind.EXTENSION
    if not current or not sibling or any(
        kind not in {note, hold} for kind, _duration in (*current, *sibling)
    ):
        return False

    current_attacks = [index for index, (kind, _duration) in enumerate(current) if kind == note]
    sibling_attacks = [index for index, (kind, _duration) in enumerate(sibling) if kind == note]
    if (
        len(current_attacks) != 2
        or current_attacks[0] != 0
        or current_attacks[1] < 2
        or current[-1][0] != hold
        or not sibling_attacks
        or sibling[-1][0] != hold
    ):
        return False

    current_close = current_attacks[1]
    sibling_close = sibling_attacks[-1]
    sibling_opening = sibling[:sibling_close]
    # Reconciliation adds one written slot, so the openings must differ by one slot.
    if len(sibling_opening) != current_close + 1 or any(
        kind != note for kind, _duration in sibling_opening
    ):
        return False

    # Written durations are in quarter-note units in both simple and compound meter.
    meter = first_meter(time_sig) if time_sig else (4, 4)
    if meter is None or min(meter) <= 0:
        return False
    measure_length = Fraction(4 * meter[0], meter[1])
    beat = meter_beat_duration(time_sig)
    opening = sum((duration for _kind, duration in current[:current_close]), Fraction())
    sibling_ends = tuple(accumulate(duration for _kind, duration in sibling_opening))
    current_held_end = sum((duration for _kind, duration in current[current_close:]), opening)
    sibling_held_end = sum((duration for _kind, duration in sibling[sibling_close:]), opening)
    # The crossing belongs to an interior attack, with a note on either side.
    return (
        sibling_ends[-1] == opening
        and current[current_close][1] == sibling[sibling_close][1]
        and current_held_end == sibling_held_end == measure_length
        and any(start < beat < end for start, end in pairwise(sibling_ends[:-1]))
    )


def _opening_measure_has_spare_slot(
    current_events: tuple[MusicEvent, ...],
    sibling_events: tuple[MusicEvent, ...],
) -> bool:
    current_slots = [
        duration for event in current_events if (duration := event_duration_fraction(event)) > 0
    ]
    sibling_slots = [
        duration for event in sibling_events if (duration := event_duration_fraction(event)) > 0
    ]
    if len(sibling_slots) > len(current_slots):
        return True
    # With a quarter-note sibling grid, subdividing the last shared beat can
    # make the slot counts equal while leaving a final sibling beat unoccupied.
    if len(sibling_slots) < 2 or any(duration != 1 for duration in sibling_slots):
        return False
    prefix = sibling_slots[:-2]
    return current_slots[:len(prefix)] == prefix and sum(current_slots[len(prefix):]) == 1


def _source_measures(
    voice: VoiceModel,
    source_line: int,
) -> list[tuple[tuple[MusicEvent, ...], MusicEvent]]:
    measures: list[tuple[tuple[MusicEvent, ...], MusicEvent]] = []
    current: list[MusicEvent] = []
    for event in voice.events:
        if event.span.start.line != source_line:
            continue
        if event.kind == MusicTokenKind.BARLINE:
            measures.append((tuple(current), event))
            current = []
        else:
            current.append(event)
    return measures


def _measure_duration(events: tuple[MusicEvent, ...]) -> Fraction:
    return sum((event_duration_fraction(event) for event in events), Fraction())


def _region_has_hidden_or_block(
    voice: VoiceModel,
    measures: list[tuple[tuple[MusicEvent, ...], MusicEvent]],
) -> bool:
    events = [event for measure, barline in measures for event in (*measure, barline)]
    indexes = {event.index for event in events}
    return any(event.kind == MusicTokenKind.HIDDEN_REST for event in events) or any(
        construct.kind == "block" and indexes.intersection(construct.event_indices)
        for construct in voice.constructs
    )


def _has_terminal_held_prefix_and_slashed_sibling_tail(
    current_events: tuple[MusicEvent, ...],
    sibling_events: tuple[MusicEvent, ...],
    preceding_durations: tuple[Fraction, ...],
) -> bool:
    current_timed = [
        event for event in current_events if event_duration_fraction(event) > 0
    ]
    if (
        len(current_timed) < 3
        or current_timed[0].kind != MusicTokenKind.NOTE
        or current_timed[-1].kind != MusicTokenKind.REST
        or event_duration_fraction(current_timed[-1]) != 1
        or not all(event.kind == MusicTokenKind.EXTENSION for event in current_timed[1:-1])
    ):
        return False
    current_end = sum(preceding_durations, Fraction()) + _measure_duration(current_events)
    if current_end.denominator != 1:
        return False

    ignored_decoration_kinds = {
        MusicTokenKind.ANNOTATION,
        MusicTokenKind.DECORATION,
    }
    current_prefix = [
        event for event in current_events if event.kind not in ignored_decoration_kinds
    ]
    sibling_sequence = [
        event for event in sibling_events if event.kind not in ignored_decoration_kinds
    ]
    prefix_size = len(current_prefix)
    if len(sibling_sequence) <= prefix_size:
        return False
    if tuple(
        (event.kind, event_duration_fraction(event)) for event in sibling_sequence[:prefix_size]
    ) != tuple(
        (event.kind, event_duration_fraction(event)) for event in current_prefix
    ):
        return False

    tail = sibling_sequence[prefix_size:]
    if any(
        event.kind != MusicTokenKind.NOTE or event.duration_slashes == 0
        for event in tail
    ):
        return False
    tail_duration = sum(
        (event_duration_fraction(event) for event in tail), Fraction()
    )
    return 0 < tail_duration < 1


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

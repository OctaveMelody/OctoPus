"""Hidden-rest slot compatibility reconciliation."""

from __future__ import annotations

from collections.abc import Iterable
from fractions import Fraction
from itertools import accumulate, pairwise

from ....normalization.types import MusicEvent, SystemModel, VoiceGroupModel, VoiceModel
from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent
from ...core.layout_widths import REST_WIDTH
from ...core.roles import construct_ids_for_role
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

    # Plan padding in slot order without changing the source row's addresses.
    before: dict[int, LayoutEvent] = {}
    for row in row_events.values():
        row.sort(key=lambda item: item.slot)
        start = len(before)
        for index, item in enumerate(row[1:], 1):
            index += len(before) - start
            if item.event.kind == MusicTokenKind.BARLINE and _needs_hidden_rest_before_barline(
                row, index, system, time_sig=time_sig
            ):
                rest = LayoutEvent(
                    _hidden_rest_placeholder_event(item.event, -200000 - len(before)),
                    item.x - REST_WIDTH if item is row[-1] else item.x, item.y,
                    item.page_index, item.voice, item.line, item.slot, block=item.block,
                )
                before[id(item)] = rest
                row.insert(index, rest)
        if len(before) > start:
            offset = 0
            for item in row:
                offset += id(item) in before
                item.slot += offset
    if before:
        for pos in reversed(range(len(layout_events))):
            if (padding := before.get(id(layout_events[pos]))) is not None:
                layout_events.insert(pos, padding)


_Events = tuple[MusicEvent, ...]
_Measures = list[tuple[_Events, MusicEvent]]


def _timed(events: _Events) -> _Events:
    return tuple(e for e in events if event_duration_fraction(e) > 0)


def _single_attack(events: _Events) -> bool:
    timed = _timed(events)
    return len(timed) == 1 and timed[0].kind in {MusicTokenKind.NOTE, MusicTokenKind.REST}


def _response_entry(events: _Events) -> bool:
    """Rest on beat one, divide beat two, then hold through beat four."""
    own = _timed(events)
    return (
        len(own) == 5 and own[0].kind == MusicTokenKind.REST
        and event_duration_fraction(own[0]) == 1
        and all(e.kind == MusicTokenKind.NOTE for e in own[1:4])
        and _measure_duration(own[1:3]) == 1
        and event_duration_fraction(own[3]) == 1
        and own[4].kind == MusicTokenKind.EXTENSION
        and event_duration_fraction(own[4]) == 1
    )


def _response_peer(events: _Events) -> bool:
    """A two-beat hold followed by a divided third beat and two final attacks."""
    peer = _timed(events)
    return (
        len(peer) == 6 and peer[0].kind == MusicTokenKind.NOTE
        and peer[1].kind == MusicTokenKind.EXTENSION
        and _measure_duration(peer[:2]) == 2
        and all(e.kind == MusicTokenKind.NOTE for e in peer[2:])
        and _measure_duration(peer[2:4]) == 1
        and event_duration_fraction(peer[4]) <= 1
        and _measure_duration(peer) != 4
    )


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
    if system is not None and (
        _needs_hidden_rest_for_sustain_alignment(system, row, barline_index, time_sig=time_sig)
        or _needs_pickup_phrase_slot(system, row, barline_index, time_sig)
    ):
        return True
    return _hidden_rest_slot_signature(row, barline_index) in _HIDDEN_REST_ROW_SIGNATURES


def _source_group(system: SystemModel, voice: int, line: int) -> VoiceGroupModel | None:
    groups = [
        group for group in system.voice_groups
        if group.is_multi_voice
        and any(a.voice == voice and a.source_line == line for a in group.rows)
    ]
    return groups[0] if len(groups) == 1 else None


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
    voice = system.voices[target.voice]
    line = target.event.span.start.line
    measures = _source_measures(voice, line)
    idx = next((j for j, (_, bar) in enumerate(measures) if bar.index == target.event.index), None)
    if idx is None:
        return False
    group = _source_group(system, voice.voice, line)
    if group is None:
        return False
    rows = group.rows
    current = measures[idx][0]
    response = (
        len(rows) == 2 and idx > 0 and target.event.code == "|" and target.block is None
        and _response_entry(current)
    )
    prefix_clear = not any(i.block is not None for i in prefix) and not (
        _region_has_hidden_or_block(voice, measures[: idx + 1])
    )
    if not prefix_clear and not response:
        return False
    previous = tuple(_measure_duration(e) for e, _ in measures[:idx])
    siblings: dict[Fraction, list[_Events]] = {}
    row_measures = [measures]
    for address in rows:
        sibling = next((v for v in system.voices if v.voice == address.voice), None)
        if sibling is None:
            continue
        other = (
            measures if sibling is voice and address.source_line == line
            else _source_measures(sibling, address.source_line)
        )
        # All rows can carry meter changes, even when they cannot be duration peers.
        row_measures.append(other)
        if address.voice == voice.voice or len(other) <= idx:
            continue
        if tuple(_measure_duration(e) for e, _ in other[:idx]) != previous:
            continue
        # Only the response can tolerate an authored hidden rest further back.
        if (
            response and address.source_line != line and previous[-1] == 4
            and other[idx][1].code == "|" and _response_peer(other[idx][0])
            and first_meter(_resolved_measure_meter([measures, other], idx, time_sig)) == (4, 4)
            and not _region_has_hidden_or_block(voice, measures[idx - 1 : idx + 1])
            and not _region_has_hidden_or_block(sibling, other[idx - 1 : idx + 1])
        ):
            return True
        if not prefix_clear or _region_has_hidden_or_block(sibling, other[: idx + 1]):
            continue
        events = other[idx][0]
        siblings.setdefault(_measure_duration(events), []).append(events)
    if not siblings:
        return False
    longest = max(siblings)
    peers = siblings[longest]
    measure_meter = _resolved_measure_meter(row_measures, idx, time_sig)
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
    if len(rows) != 2:
        return True
    # Exactly one other row. Both single attacks and equal beat columns align already.
    peer = peers[0]
    if _single_attack(current) and _single_attack(peer):
        return False
    a, b = singleton_exact_beat_columns(current), singleton_exact_beat_columns(peer)
    return a is None or b is None or len(a) != len(b)


def _pickup_measures(voice: VoiceModel, line: int) -> list[_Events]:
    """Keep authored barlines and the unclosed final measure on this source line."""
    events = tuple(e for e in voice.events if e.span.start.line == line)
    if not events or events[-1].kind == MusicTokenKind.BARLINE:
        return []
    if _events_have_hidden_or_block(voice, events):
        return []
    return [tuple(measure) for measure in split_events_into_measures(events)]


def _sounded(events: _Events) -> bool:
    return bool(events) and events[0].kind == MusicTokenKind.NOTE and all(
        event.kind in {MusicTokenKind.NOTE, MusicTokenKind.EXTENSION} for event in events
    )


def _rest_entry(events: _Events) -> bool:
    """An eighth rest and three attacks fill two beats. A slur joins the last pair."""
    return (
        len(events) >= 4 and events[0].kind == MusicTokenKind.REST
        and all(e.kind == MusicTokenKind.NOTE for e in events[1:4])
        and all(event_duration_fraction(e) == Fraction(1, 2) for e in events[:4])
        and bool(construct_ids_for_role(events[2], "slur", "start")
                 & construct_ids_for_role(events[3], "slur", "end"))
    )


def _pickup_ending(written: _Events, tail: _Events, generated: bool) -> bool:
    """Only a repeated entry also pads the generated ending."""
    if not written or not tail or written[0].kind != MusicTokenKind.REST:
        return False
    if not _sounded(written[1:]):
        return False
    if _rest_entry(written):
        return (
            _measure_duration(written) in (Fraction(7, 2), 4)
            and _rest_entry(tail)
            and tail[-1].kind == MusicTokenKind.NOTE
            and event_duration_fraction(tail[-1]) == Fraction(3, 2)
            and tail[-1].duration_dots == 1
        )
    # A slur crosses the written bar and closes together with a tie on the final eighth.
    return (
        not generated and _measure_duration(written) == 4
        and all(event_duration_fraction(e) == 1 for e in written)
        and _sounded(tail) and event_duration_fraction(tail[-1]) == Fraction(1, 2)
        and bool(construct_ids_for_role(written[1], "slur", "start")
                 & construct_ids_for_role(tail[-1], "slur", "end"))
        and any(
            construct_ids_for_role(e, "tie", "start")
            & construct_ids_for_role(tail[-1], "tie", "end") for e in tail[:-1]
        )
    )


def _needs_pickup_phrase_slot(
    system: SystemModel, row: list[LayoutEvent], barline_index: int, time_sig: str,
) -> bool:
    target = row[barline_index]
    if (
        row[-1].event.index >= 0 or row[-1].event.kind != MusicTokenKind.BARLINE
        or first_meter(time_sig) != (4, 4) or not 0 <= target.voice < len(system.voices)
        or any(item.block is not None for item in row)
    ):
        return False
    voice = system.voices[target.voice]
    line = target.event.span.start.line
    measures = _pickup_measures(voice, line)
    if len(measures) < 3:
        return False
    pickup, written, tail = measures[-3:]
    generated = target is row[-1]
    if not generated and target.event.index != written[-1].index:
        return False
    opening, ending = _timed(pickup), _timed(tail)
    if (
        pickup[-1].code != "|" or written[-1].code != "|"
        or len(opening) != 1 or opening[0].kind != MusicTokenKind.REST
        or _measure_duration(opening) != Fraction(1, 2)
        or _measure_duration(ending) != Fraction(7, 2)
        or not _pickup_ending(_timed(written), ending, generated)
    ):
        return False
    last = next((i.event for i in reversed(row) if event_duration_fraction(i.event) > 0), None)
    if last is None or last.index != ending[-1].index:
        return False

    group = _source_group(system, voice.voice, line)
    if group is None:
        return False
    # Compare source rows, since distinct lines in a group can share a voice number.
    voices = {v.voice: v for v in system.voices}
    if any(a.voice not in voices for a in group.rows):
        return False
    if any(
        _inline_meter(e.code) for a in group.rows for e in voices[a.voice].events
        if e.span.start.line == a.source_line and e.kind == MusicTokenKind.BARLINE
    ):
        return False
    preceding = tuple(map(_measure_duration, measures[:-3]))
    for a in group.rows:
        if a.source_line == line:
            continue
        peer = _pickup_measures(voices[a.voice], a.source_line)
        if len(peer) != len(measures) or tuple(map(_measure_duration, peer[:-3])) != preceding:
            continue
        start, middle, end = peer[-3:]
        if (
            start[-1].code == middle[-1].code == "|"
            and _measure_duration(start) == Fraction(1, 2) and _sounded(_timed(start))
            and _measure_duration(middle) == 4
            and _measure_duration(end) == Fraction(7, 2) and _sounded(_timed(end))
        ):
            return True
    return False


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
    row_measures: list[_Measures],
    idx: int,
    time_sig: str,
) -> str:
    """Resolve the meter at the target measure from prior inline barline labels."""
    meter = time_sig
    for measure_index in range(idx):
        for row_measure in row_measures:
            if measure_index < len(row_measure):
                meter = _inline_meter(row_measure[measure_index][1].code or "") or meter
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
) -> _Measures:
    row = [event for event in voice.events if event.span.start.line == source_line]
    return [
        (tuple(measure[:-1]), measure[-1]) for measure in split_events_into_measures(row)
        if measure[-1].kind == MusicTokenKind.BARLINE
    ]


def _measure_duration(events: _Events) -> Fraction:
    return sum((event_duration_fraction(event) for event in events), Fraction())


def _region_has_hidden_or_block(
    voice: VoiceModel,
    measures: _Measures,
) -> bool:
    return _events_have_hidden_or_block(
        voice, (event for measure, barline in measures for event in (*measure, barline))
    )


def _events_have_hidden_or_block(voice: VoiceModel, events: Iterable[MusicEvent]) -> bool:
    events = tuple(events)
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
    ordinal = sum(item.event.kind == MusicTokenKind.BARLINE for item in row[: barline_index + 1])
    return ordinal, tuple(
        event_shape(item.event) for item in row
        if not (item.event.index < 0 and item.event.kind == MusicTokenKind.HIDDEN_REST)
    )


__all__ = ["reconcile_hidden_rest_slots"]
